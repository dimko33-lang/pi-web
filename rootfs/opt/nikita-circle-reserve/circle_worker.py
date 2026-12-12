"""One WAV in, validated MP4 out. systemd owns the socket and session limit."""
import asyncio
import logging
import struct
import sys
import tempfile
from pathlib import Path
from circle_render import render


async def main(set_stage):
    wave = sys.stdin.buffer.read(4 * 1024**2 + 1)
    if not 44 < len(wave) <= 4 * 1024**2:
        raise ValueError('Invalid speech payload size')
    with tempfile.TemporaryDirectory() as folder:
        source, target = (Path(folder) / n for n in ('speech.wav', 'circle.mp4'))
        source.write_bytes(wave)
        set_stage('anam_render')
        duration = await render(source, target)
        set_stage('output')
        data = target.read_bytes()
        if len(data) > 40 * 1024**2:
            raise ValueError('Oversize circle')
        sys.stdout.buffer.write(struct.pack('!II', len(data), round(duration * 1000)) + data)
        sys.stdout.buffer.flush()
        print(f'Anam circle ready duration_ms={round(duration * 1000)} size={len(data)}',file=sys.stderr,flush=True)


def run():
    # The SDK can log signed URLs and provider payloads. Emit only local receipts.
    logging.disable(logging.CRITICAL)
    stage='input'
    def set_stage(value):
        nonlocal stage
        stage=value
    def kind(exc):
        if isinstance(exc,BaseExceptionGroup): return '+'.join(sorted({kind(e) for e in exc.exceptions}))
        if type(exc).__name__=='AuthenticationError': return 'authentication'
        if isinstance(exc,TimeoutError): return 'timeout'
        if isinstance(exc,ValueError): return 'invalid_media'
        if isinstance(exc,ImportError): return 'dependency'
        if isinstance(exc,OSError): return 'io'
        return 'render_error'
    try:
        asyncio.run(main(set_stage))
    except Exception as exc:
        print(f'Anam circle failed stage={stage} outcome={kind(exc)}',file=sys.stderr,flush=True)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(run())
