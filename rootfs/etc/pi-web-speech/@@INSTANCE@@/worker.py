"""Socket-activated local worker. Only this unit can read the systemd Google credential."""
import base64
import io
import json
import os
from pathlib import Path
import re
import sys
import urllib.request as http
from urllib.error import HTTPError, URLError
import wave

MODEL='gemini-3.8-flash-tts'
URL='https://generativelanguage.googleapis.com/v1beta/interactions'
MAX_CHARS=1500
MAX_INPUT_BYTES=4*MAX_CHARS  # Allow every Unicode code point at the character limit.
class NoRedirect(http.HTTPRedirectHandler):
    def redirect_request(self,*args): return None


class SpeechPayloadError(ValueError):
    """Fixed diagnostic category, never an upstream payload or message."""


def speech_pcm(item):
    # Gemini 3.8 unary responses default to WAV. Legacy responses can be raw
    # L16. Normalize both to the same 24 kHz mono s16le socket contract.
    fields=item.get('mime_type','audio/wav').lower().replace(' ','').split(';')
    if fields[0] not in ('audio/wav','audio/l16'): raise SpeechPayloadError('unsupported_audio_type')
    params={}
    for field in fields[1:]:
        name, sep, value=field.partition('=')
        if not sep or name in params or name not in ('rate','channels','codec'):
            raise SpeechPayloadError('unsupported_audio_parameters')
        params[name]=value
    if params.get('rate','24000' if fields[0]=='audio/wav' else '')!='24000' or params.get('channels','1')!='1' or params.get('codec','pcm')!='pcm':
        raise SpeechPayloadError('unsupported_audio_parameters')
    data=base64.b64decode(item['data'],validate=True)
    if fields[0]=='audio/l16':
        return data, 'pcm_codec_tag' if 'codec' in params else 'legacy_l16'
    with wave.open(io.BytesIO(data),'rb') as src:
        n=src.getnframes()
        if (src.getnchannels(),src.getsampwidth(),src.getframerate(),src.getcomptype())!=(1,2,24000,'NONE') or not 0<n<=24000*180:
            raise SpeechPayloadError('invalid_provider_wav')
        pcm=src.readframes(n)
        if len(pcm)!=n*2: raise SpeechPayloadError('truncated_provider_wav')
    return pcm,'provider_wav'

# Plain UTF-8 remains the original Gacrux protocol. A literal chat message cannot start with 0xff.
CHARON_HEADER = b'\xffcharon-elder\x00'
CHARON_STYLE = ('Speak these exact Russian words to one person in a quiet room. An older man with a settled, '
                'low middle register, like an elder monk in everyday conversation. Be attentive and unhurried, '
                'with clear words, short natural pauses and gentle falling endings. Keep your face at rest: '
                'no audible smile. No chanting, preaching, stage whisper, artificial tremor or theatrical gravel. '
                'Do not add a greeting, blessing or any words of your own.\n\n')


def decode_request(data):
    preset = 'gacrux'
    if data.startswith(CHARON_HEADER):
        preset = 'charon-elder'; data = data[len(CHARON_HEADER):]
    elif data.startswith(b'\xffpoetry\x00'):
        preset = 'gacrux-poem'; data = data[len(b'\xffpoetry\x00'):]
    if len(data)>MAX_INPUT_BYTES: raise ValueError('Too long')
    return data.decode('utf-8'), preset  # Unknown binary frames fail closed, including on older workers.


def render(text,key,open_url,*,preset='gacrux',receipt=None):
    if not text.strip() or len(text)>MAX_CHARS: raise ValueError('Short speech required')
    voice='Gacrux'
    style='Say these exact words in Russian to one adult standing opposite you. This is an ordinary conversation, not a reading. Use your comfortable middle register. State the first thought plainly and finish it. Take one quiet beat before the last clause. Let the final stressed syllable settle downwards. Your face is at rest: no audible smile, no coaxing, no disdain to perform. The irony is in the wording; leave it there.\n\n'
    if preset=='charon-elder': voice,style='Charon',CHARON_STYLE
    elif preset=='gacrux-poem':
        style=('Режиссёрская ремарка (не произносить): Читай тихо, доверительно, немного отстранённо. '
               'Словно стихи неожиданно всплывают в памяти. Не декламируй. Не подчёркивай рифму. '
               'Позволяй себе неровный темп, задумчивые паузы, естественное дыхание. Иногда почти переходи на шёпот. '
               'Не старайся звучать красиво.\n\nПроизнеси только следующий текст, без вступления:\n\n')
    elif preset!='gacrux': raise ValueError('Unknown voice preset')
    # This model reads transcript text verbatim. Keep the original direction
    # separate and opt out of server-side interaction state explicitly.
    payload={'model':MODEL,'store':False,'input':[{'type':'user_input','content':[
        {'type':'text','text':text,'annotations':[{'type':'speech_metadata','style':style.rstrip()}]}
    ]}],'response_format':{'type':'audio','mime_type':'audio/wav'},
        'generation_config':{'speech_config':[{'voice':voice}]}}
    req=http.Request(URL,data=json.dumps(payload).encode(),headers={'Content-Type':'application/json','x-goog-api-key':key})
    with open_url(req,timeout=48) as response: raw=response.read(12*1024**2+1)
    if len(raw)>12*1024**2: raise ValueError('Oversize reply')
    j=json.loads(raw);blocks=[]; formats=set()
    for step in j.get('steps',[]):
        if step.get('type')!='model_output': continue
        for item in step.get('content',[]):
            if item.get('type')!='audio': continue
            data, kind=speech_pcm(item)
            blocks.append(data); formats.add(kind)
    pcm=b''.join(blocks)
    if len(pcm)%2 or not 0<len(pcm)<=24000*2*180: raise SpeechPayloadError('invalid_audio_size')
    if receipt is not None: receipt['wire']='+'.join(sorted(formats))
    out=io.BytesIO()
    with wave.open(out,'wb') as dst:dst.setparams((1,2,24000,0,'NONE',''));dst.writeframes(pcm)
    return out.getvalue()

def main():
    stage='request'
    try:
        text,preset=decode_request(sys.stdin.buffer.read(MAX_INPUT_BYTES+len(CHARON_HEADER)+1))
        stage='credentials'
        key=(Path(os.environ['CREDENTIALS_DIRECTORY'])/'google-key').read_text().strip()
        if not re.fullmatch(r'[A-Za-z0-9_.-]{20,128}',key): raise ValueError('Invalid credential format')
        stage='synthesis'
        opener=http.build_opener(http.ProxyHandler({}),NoRedirect())
        receipt={}
        wav=render(text,key,opener.open,preset=preset,receipt=receipt)
        stage='output'
        sys.stdout.buffer.write(wav)
        sys.stdout.buffer.flush()
        print(f'Speech ready model={MODEL} preset={preset} wire={receipt["wire"]} wav_bytes={len(wav)}',file=sys.stderr)
    except Exception as exc:
        # Log only fixed categories and a numeric status. Never the request,
        # credential, exception string, provider headers, or response body.
        if isinstance(exc,HTTPError): outcome=f'google_http status={exc.code}'
        elif isinstance(exc,(TimeoutError,URLError)):
            outcome='google_timeout' if isinstance(exc,TimeoutError) or isinstance(exc.reason,TimeoutError) else 'google_network'
        elif isinstance(exc,SpeechPayloadError): outcome=str(exc)
        elif isinstance(exc,(ValueError,KeyError,IndexError,TypeError,wave.Error)): outcome='invalid_payload'
        elif isinstance(exc,OSError): outcome='io_error'
        else: outcome='unexpected_error'
        print(f'Speech failed model={MODEL} stage={stage} outcome={outcome}',file=sys.stderr)
        return 1
    return 0


if __name__=='__main__':
    sys.exit(main())
