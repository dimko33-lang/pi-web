"""Temporary Room-only ASR receipts. Never log audio, prompt contents or hashes."""
import hashlib
import json
import logging
from pathlib import Path
import re
import stat
import time

_FLAG = Path('/run/pi-tg-room-asr-trace')
_ROOM = -@@PROJECT_PEER@@
_TTL = 3600
_LOG = logging.getLogger(__name__)
_WIRE = re.compile(rb'^Room ASR wire source_id=(\d+) audio_id=(\d+) kind=(current|quoted|error) present=([01])$', re.M)


class VoiceTrace:
    def __init__(self, source_id, audio_id, quoted):
        self.source_id = source_id
        self.audio_id = audio_id
        self.quoted = quoted
        self.receipt = None

    def emit(self, stage, **fields):
        _LOG.info('Room ASR source_id=%d audio_id=%d quoted=%s stage=%s%s', self.source_id,
                  self.audio_id, self.quoted, stage, ''.join(f' {k}={v}' for k, v in fields.items()))

    def seal(self, block, *, recognized):
        data = block.encode('utf-8')
        self.receipt = dict(source=self.source_id, audio=self.audio_id,
                            kind=('quoted' if self.quoted else 'current') if recognized else 'error',
                            length=len(data), digest=hashlib.sha256(data).hexdigest())
        self.emit('audio_context', outcome=self.receipt['kind'], block_bytes=len(data))


def start_trace(peer, source, audio, quoted):
    if peer != _ROOM or not all(type(v) is int and v > 0 for v in (source, audio)):
        return None
    try:
        flag = _FLAG.lstat()
        if (flag.st_uid == 0 and stat.S_ISREG(flag.st_mode) and not flag.st_mode & 0o022
                and 0 <= time.time() - flag.st_mtime < _TTL):
            return VoiceTrace(source, audio, quoted)
    except OSError:
        pass
    return None


def trace_voice_gate(event, reason):
    trace = start_trace(event.chat_id, event.id, event.id, False)
    if trace:
        from voice_notes import is_voice
        if is_voice(event.message):
            trace.emit('admission', outcome=reason)


def configure_wire_trace(env, traces):
    env.pop('PI_ROOM_ASR_RECEIPTS', None)
    receipts = [trace.receipt for trace in traces if trace.receipt]
    if receipts:
        env['PI_ROOM_ASR_RECEIPTS'] = json.dumps(receipts)


def report_wire(traces, result, code):
    if not traces:
        return
    hits = {(int(s), int(a), k.decode()): p == b'1' for s, a, k, p in _WIRE.findall(result.stderr)}
    for trace in traces:
        if trace.receipt:
            kind = trace.receipt['kind']
            trace.emit('provider_input', kind=kind,
                       present=hits.get((trace.source_id, trace.audio_id, kind), 'unobserved'),
                       settled=result.settled, pi_exit=code)
