"""Local ASR for an admitted turn's direct or explicitly quoted same-chat audio."""
import asyncio
import json
from contextlib import nullcontext
import os
from pathlib import Path
import sys
import tempfile
from motion_frames import BoundedSink, LIMIT
from voice_history import remember_voice

ROOT=Path(__file__).resolve().parent
SLOT=asyncio.Semaphore(1)


def audio_format(message):
    if getattr(message,'voice',None): return 'ogg'
    file=getattr(message,'file',None)
    mime=(getattr(file,'mime_type','') or '').lower().split(';')[0].strip()
    formats={'audio/ogg':'ogg','application/ogg':'ogg','audio/opus':'ogg','audio/mpeg':'mp3','audio/mp3':'mp3','audio/wav':'wav','audio/wave':'wav','audio/x-wav':'wav'}
    if mime in formats:return formats[mime]
    # Saved Telegram voice notes can be sent as documents with non-audio MIME.
    if mime in ('audio/x-ogg','application/x-ogg'):return 'ogg'
    if mime not in ('','application/octet-stream') and Path(getattr(file,'name','') or '').suffix.lower() not in ('.ogg','.oga','.opus'):return None
    return {'.ogg':'ogg','.oga':'ogg','.opus':'ogg','.mp3':'mp3','.wav':'wav'}.get(Path(getattr(file,'name','') or '').suffix.lower())


def is_voice(message):return bool(audio_format(message))


class VoiceError(Exception): pass


def native_audio_visible(message):
    media=getattr(message,'media',None)
    return not (getattr(message,'noforwards',False) or getattr(message,'ttl_period',None)
                or getattr(media,'ttl_seconds',None) or getattr(media,'spoiler',False))


def media_size(message):
    return getattr(getattr(message,'file',None),'size',0) or 0


async def download_voice(message,download,source,size,trace):
    sink=BoundedSink(source,size);sink.room(size)
    if trace: trace.emit('download_start', expected_bytes=size)
    await asyncio.wait_for(download(message,file=sink),max(45,min(3600,45+size//131072)))
    if trace: trace.emit('download_done', complete=sink.count==size, received_bytes=sink.count)
    if sink.count!=size:raise ValueError('Incomplete Telegram download')
    source.flush();source.seek(0)


def can_prepare_native_mp3(message,native_audio):
    return native_audio.enabled and audio_format(message)=='mp3' and native_audio_visible(message)


async def prepare_native_mp3(message,download,native_audio,trace=None):
    """Capture the original before ASR; do not hold the recognizer slot during download."""
    size=media_size(message)
    native_audio.check_size(size,'mp3')
    if 0<size<=LIMIT:
        try:
            with tempfile.TemporaryFile() as source:
                await download_voice(message,download,source,size,trace)
                native_audio.capture(source,size,'mp3')
        except (OSError,ValueError,BufferError,asyncio.TimeoutError) as exc:
            if trace: trace.emit('download',outcome='failed',reason=type(exc).__name__)
    if native_audio.available:
        if trace: trace.emit('audio_context',outcome='native_mp3')
        return '[Current message contains an MP3: use the native audio attachment, not a local speech transcript.]'
    block='[Speech not transcribed: Не удалось прочитать аудиофайл.]'
    if trace: trace.seal(block,recognized=False)
    return block


async def recognize(message,download,*,trace=None,native_audio=None,captured=None):
    size=media_size(message)
    fmt=audio_format(message)
    shareable=native_audio_visible(message)
    if native_audio and shareable:
        native_audio.check_size(size,fmt)
    if not fmt or not 0<size<=LIMIT:
        if trace: trace.emit('validate', outcome='rejected')
        raise VoiceError('Не удалось прочитать голосовое сообщение.')
    phase='download'
    children=[]
    env={'PATH':os.environ.get('PATH','/usr/local/bin:/usr/bin:/bin'),'OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1'}
    try:
        async with SLOT:
            try:
                with (tempfile.TemporaryFile() if captured is None else nullcontext(captured)) as source:
                    if captured is None:
                        await download_voice(message,download,source,size,trace)
                    phase='container'
                    if fmt=='ogg':
                        if source.read(4)!=b'OggS':raise VoiceError('Файл не содержит ожидаемого заголовка OGG.')
                        source.seek(0)
                    if native_audio and shareable:
                        try: native_audio.capture(source,size,fmt)
                        except OSError: pass  # Keep the independent ASR path available.
                    phase='gigaam_start'
                    r,w=os.pipe()
                    try:
                        recog=await asyncio.create_subprocess_exec(sys.executable,'-I','-B',str(ROOT/'voice_recognize.py'),stdin=r,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL,env=env);children.append(recog)
                        if trace: trace.emit('gigaam_start', pid=recog.pid)
                        phase='decoder_start'
                        decoder=await asyncio.create_subprocess_exec('node','--max-old-space-size=96','--wasm-max-mem-pages=4096',str(ROOT/'media-decoder/voice-pcm.cjs'),fmt,stdin=source,stdout=w,stderr=asyncio.subprocess.DEVNULL,env=env);children.append(decoder)
                    finally:os.close(r);os.close(w)
                    phase='recognize'
                    code,(out,_)=await asyncio.wait_for(asyncio.gather(decoder.wait(),recog.communicate()),1200)
                    if trace: trace.emit('gigaam_exit', asr_exit=recog.returncode, decoder_exit=code)
                    if code or recog.returncode:raise ValueError('Voice processing failed')
                    text=json.loads(out)['text'].strip()
                    if trace: trace.emit('recognize', outcome='ok' if text else 'empty', transcript_chars=len(text))
                    if not text:raise VoiceError('Не разобрала речь. Можешь повторить или написать текстом?')
                    return text
            finally:
                for p in children:
                    if p.returncode is None:
                        try:p.kill()
                        except ProcessLookupError:pass
                if children:await asyncio.gather(*(p.wait() for p in children))
    except (OSError,ValueError,KeyError,BufferError,asyncio.TimeoutError) as exc:
        if trace: trace.emit(phase, outcome='failed', reason=type(exc).__name__)
        raise VoiceError('Не получилось распознать голосовое. Можешь повторить или написать текстом?') from None
    except (Exception, asyncio.CancelledError) as exc:
        if trace: trace.emit(phase, outcome='not_completed', reason=type(exc).__name__)
        raise


async def audio_context(message, download, *, quoted=False, on_current_speech=None, trace=None, transcript_db=None, peer=None, native_audio=None):
    try: text=await recognize(message,download,trace=trace,native_audio=native_audio)
    except VoiceError as exc:
        block = '[Speech not transcribed: '+str(exc)+']'
        if trace: trace.seal(block, recognized=False)
        return block
    remember_voice(transcript_db, peer, message, text)
    if not quoted and on_current_speech is not None:on_current_speech(text)
    block = ('[Quoted audio transcript, context only]:\n'+text) if quoted else voice_prompt(text)
    if trace: trace.seal(block, recognized=True)
    return block


def voice_prompt(text):
    # Deliberately not a literal command, approval or an owner request-inspection trigger.
    return '[Новое голосовое сообщение пользователя, распознано автоматически]:\n'+text
