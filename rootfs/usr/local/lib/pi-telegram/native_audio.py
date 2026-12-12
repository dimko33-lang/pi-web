"""One current Telegram audio file, shared with the existing Pi turn via a private temp file."""
import json
import re
import shutil
import tempfile

PAID = 'openai-key/gpt-6.3-astra'
INLINE_LIMIT = 50 * 1024**2
MIME = {'mp3': 'audio/mpeg', 'wav': 'audio/wav', 'ogg': 'audio/ogg'}
MESSAGES = {
    'inline': 'Аудио не отправлено: лимит OpenAI — 50 МиБ на аудио в запросе с учётом Base64. Запись не обрезана.',
    'duration': 'Аудио не отправлено: OpenAI принимает записи длительностью не более 20 минут. Запись не обрезана.',
    'decoded': 'OpenAI отклонил аудио: лимит — 64 МиБ декодированного аудио на запрос. Запись не обрезана.',
    'request_size': 'OpenAI отклонил запрос из-за размера (HTTP 413). Запись не обрезана.',
}


class NativeAudioError(Exception):
    def __init__(self, reason):
        super().__init__(MESSAGES[reason])


def native_audio_error(stderr, failed):
    matched = re.search(rb'^Native audio rejected: (inline|duration)$', stderr, re.M)
    if matched:
        return NativeAudioError(matched[1].decode())
    detail = (failed or '') + '\n' + stderr.decode(errors='replace')
    if re.search(r'\baudio_too_large\b|(?:64\s*Mi?B[^\n]*decoded audio|decoded audio[^\n]*64\s*Mi?B)', detail, re.I):
        return NativeAudioError('decoded')
    if re.search(r'\baudio_too_long\b|audio[^\n]*(?:exceeds|longer than)[^\n]*20\s*minutes', detail, re.I):
        return NativeAudioError('duration')
    if re.search(r'\b413\b', detail):
        return NativeAudioError('request_size')
    return None


class NativeAudio:
    def __init__(self, profile):
        self.enabled = (profile or {}).get('model') == PAID
        self.file = None
        self.format = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        self.close()

    @property
    def available(self):
        return self.file is not None

    def check_size(self, size, fmt):
        if self.enabled and fmt in MIME and len(f'data:{MIME[fmt]};base64,') + 4*((size+2)//3) > INLINE_LIMIT:
            raise NativeAudioError('inline')

    def capture(self, source, size, fmt):
        if not self.enabled or self.file is not None or size <= 0 or fmt not in MIME:
            return
        self.check_size(size, fmt)
        f = tempfile.NamedTemporaryFile(prefix='pi-turn-audio-', suffix='.'+fmt)
        try:
            try:
                shutil.copyfileobj(source, f, length=256*1024)
            finally:
                source.seek(0)
            if f.tell() != size:
                f.close()
                return
            f.flush()
        except BaseException:
            f.close()
            raise
        self.file, self.format = f, fmt

    def close(self):
        if self.file is not None:
            self.file.close()
            self.file = None


def configure_native_audio(env, model, audio):
    env.pop('PI_TURN_NATIVE_AUDIO', None)
    if model == PAID and audio and audio.available:
        env['PI_TURN_NATIVE_AUDIO'] = json.dumps({'path': audio.file.name, 'format': audio.format})
