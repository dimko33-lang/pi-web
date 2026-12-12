"""Private spool for original Telegram video from an admitted message or its direct reply."""
import asyncio
import json
import logging
from pathlib import Path
import re
import tempfile

from telethon.errors import RPCError
from motion_frames import BoundedSink
from native_audio import PAID

# Documented Files API upper bound; OpenAI still validates the original.
FILES_MAX = 512 * 1024**2
log = logging.getLogger(__name__)
MIME = {
    'mp4':'video/mp4', 'mov':'video/quicktime', 'webm':'video/webm', 'mkv':'video/x-matroska',
    'm4v':'video/x-m4v', 'avi':'video/x-msvideo', 'mpeg':'video/mpeg', 'mpg':'video/mpeg',
    'ogv':'video/ogg', '3gp':'video/3gpp', '3g2':'video/3gpp2',
    'wmv':'video/x-ms-wmv', 'flv':'video/x-flv', 'mts':'video/mp2t', 'm2ts':'video/mp2t',
}
MESSAGES = {
    'size': 'Видео не отправлено: лимит OpenAI Files — 512 МБ на файл. Запись не обрезана.',
    'invalid': 'Не удалось прочитать оригинал видео. Кадры вместо него не отправлялись.',
    'protected': 'Защищённое, исчезающее или скрытое видео не загружается в OpenAI.',
    'disk': 'Не хватает временного места для оригинала видео. Запись не обрезана.',
    'auth': 'OpenAI не разрешил работу с видео для Astra Key. Проверь ключ и права проекта.',
    'rate': 'OpenAI ограничил частоту запросов. Видео не обрезано и не заменено кадрами.',
    'upload': 'Не удалось загрузить оригинал видео в OpenAI. Кадры вместо него не отправлялись.',
    'read': 'OpenAI не смог прочитать оригинал через video_read. Запись не обрезана и не заменена кадрами.',
    'audio': 'OpenAI отклонил звук: превышен лимит 64 МиБ декодированного аудио на запрос. Запись не обрезана.',
    'provider': 'OpenAI не завершил запрос с оригиналом видео. Кадры вместо него не отправлялись.',
    'timeout': 'Не удалось дождаться обработки оригинала видео. Запись не обрезана и не заменена кадрами.',
}


class NativeVideoError(Exception):
    def __init__(self, reason):
        super().__init__(MESSAGES[reason])


def native_video_source(message):
    file = getattr(message,'file',None)
    mime = (getattr(file,'mime_type','') or '').lower().split(';')[0].strip()
    ext = Path(getattr(file,'name','') or '').suffix[1:].lower()
    if not re.fullmatch(r'video/[a-z0-9][a-z0-9.+-]{0,80}',mime):
        mime = MIME.get(ext)
        if not mime and not getattr(message,'video',None): return None
        mime = mime or 'application/octet-stream'
    if not re.fullmatch(r'[a-z0-9]{1,16}',ext):
        ext = next((ext for ext,typ in MIME.items() if typ==mime),'')
    return mime,ext


def video_diagnostics(stderr):
    fields = ('stage','result','http','request_id','type','code','param','error','frames','audio')
    marker = b'Native video diagnostic '
    for line in stderr.splitlines():
        if not line.startswith(marker) or len(line)>2400: continue
        try:
            record = json.loads(line[len(marker):])
            if not isinstance(record,dict) or record.get('stage') not in ('files_upload','responses','video_read','files_delete'):
                continue
            yield {k:record[k] for k in fields if k in record and type(record[k]) in (str,int,bool)}
        except (ValueError,TypeError):
            continue


def native_video_error(stderr, failure=None, *, failed=False):
    mark = re.search(rb'^Native video rejected: ([a-z]+)$',stderr,re.M)
    if mark and mark[1].decode() in MESSAGES:
        return NativeVideoError(mark[1].decode())
    if not failed: return None
    statuses = re.findall(rb'^Native video response status=(\d+)$',stderr,re.M)
    status = statuses[-1] if statuses else next((str(d['http']).encode() for d in reversed(list(video_diagnostics(stderr)))
                                                 if d['stage']=='responses' and type(d.get('http')) is int),None)
    detail = (failure or '') + '\n' + stderr.decode(errors='replace')
    if re.search(r'\baudio_too_large\b|64\s*Mi?B[^\n]*decoded audio|decoded audio[^\n]*64\s*Mi?B',detail,re.I):
        return NativeVideoError('audio')
    if status in (b'401',b'403') or re.search(r'no API key|authorization unavailable|invalid.api.key',detail,re.I):
        return NativeVideoError('auth')
    return NativeVideoError({b'413':'size', b'429':'rate', b'400':'read', b'422':'read'}.get(status,'provider'))


def report_video_transport(video, message_id, stderr):
    if video and video.available:
        codes = re.findall(rb'^Native video response status=(\d{3})$',stderr,re.M)
        log.info('Native video source_id=%s attached=%s http=%s delete_deferred=%s', message_id,
                 b'\nNative video attached\n' in stderr, codes[-1].decode() if codes else 'unobserved',
                 b'\nNative video cleanup deferred to file expiry\n' in stderr)
        for entry in video_diagnostics(stderr):
            write = log.warning if entry.get('result')=='failed' else log.info
            write('Native video provider source_id=%s %s',message_id,json.dumps(entry,ensure_ascii=True,separators=(',',':')))


class NativeVideo:
    def __init__(self, profile):
        self.enabled = (profile or {}).get('model') == PAID
        self.files = []
        self.sources = []

    @property
    def available(self):
        return bool(self.files)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        for file in self.files:
            file.close()
        self.files.clear()
        self.sources.clear()

    async def capture(self, message, download, hint, *, quoted=False):
        media = getattr(message,'media',None)
        if (getattr(message,'noforwards',False) or getattr(getattr(message,'chat',None),'noforwards',False)
                or getattr(message,'ttl_period',None) or getattr(media,'ttl_seconds',None) or getattr(media,'spoiler',False)):
            raise NativeVideoError('protected')
        size = getattr(getattr(message,'file',None),'size',0) or 0
        if size > FILES_MAX: raise NativeVideoError('size')
        if size <= 0: raise NativeVideoError('invalid')
        mime,ext = hint
        try:
            f = tempfile.NamedTemporaryFile(prefix='pi-turn-video-', suffix=('.'+ext if ext else ''))
            try:
                sink = BoundedSink(f,size)
                sink.room(size)
                await download(message,file=sink)
                if sink.count!=size: raise ValueError('Incomplete Telegram download')
                f.flush()
            except BaseException:
                f.close()
                raise
        except BufferError: raise NativeVideoError('disk') from None
        except asyncio.TimeoutError: raise NativeVideoError('timeout') from None
        except (ValueError,OSError,RPCError): raise NativeVideoError('invalid') from None
        self.files.append(f)
        self.sources.append({'path':f.name,'mime':mime,'extension':ext,'quoted':quoted})
        return ('[Reply target contains an original video attachment.]' if quoted else
                '[Current message contains an original video attachment.]')


def configure_native_video(env, model, video):
    env.pop('PI_TURN_NATIVE_VIDEO',None)
    if model==PAID and video and video.available:
        env['PI_TURN_NATIVE_VIDEO'] = json.dumps(video.sources)
