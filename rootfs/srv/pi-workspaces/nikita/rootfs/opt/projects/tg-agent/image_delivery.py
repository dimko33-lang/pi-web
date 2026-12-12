"""Generate one photo and reply only to the pinned genuine Telegram source message."""
import asyncio
import base64
from datetime import datetime, timezone
import hashlib
import io
import json
import logging
import math
from pathlib import Path
import re
import time

log = logging.getLogger('nikita')
SOCKET = '/run/nikita-image/worker.sock'
MAX_PHOTO = 9 * 1024 * 1024
MAX_RESPONSE = 13 * 1024 * 1024
QUOTA_KEY = 'image_quota_threshold_percent'


class QuotaConfirmationRequired(Exception):
    pass


async def image_rpc(request, timeout):
    reader, writer = await asyncio.wait_for(asyncio.open_unix_connection(SOCKET, limit=MAX_RESPONSE), 3)
    try:
        writer.write(json.dumps(request, ensure_ascii=False).encode() + b'\n')
        await writer.drain()
        raw = await asyncio.wait_for(reader.readline(), timeout)
        if len(raw) > MAX_RESPONSE:
            raise ValueError('Image service returned an oversized response')
        return json.loads(raw)
    finally:
        writer.close()
        await writer.wait_closed()


async def request_photo(prompt):
    data = await image_rpc(prompt if isinstance(prompt, dict) else {'prompt': prompt}, 265)
    if data.get('confirmation_required') is True:
        raise QuotaConfirmationRequired(data['usage'])
    if data.get('ok') is not True:
        raise ValueError(str(data.get('error') or 'Image generation failed')[:500])
    photo = base64.b64decode(data['image_base64'], validate=True)
    if not 0 < len(photo) <= MAX_PHOTO or not photo.startswith(b'\xff\xd8') or data.get('mime_type') != 'image/jpeg':
        raise ValueError('Image service returned an invalid photo')
    if hashlib.sha256(photo).hexdigest() != data.get('sha256'):
        raise ValueError('Image service photo checksum mismatch')
    return photo, {key: data[key] for key in ('width', 'height', 'sha256')}


def threshold_for(runtime):
    return runtime.state(runtime.bot.OWNER_ID).get(QUOTA_KEY)


async def quota_snapshot(account=None):
    request = {'operation': 'usage'}
    if account is not None:
        request['account'] = account
    try:
        response = await image_rpc(request, 24 if account is not None else 12)
        if isinstance(response, dict) and response.get('ok') is True:
            usage = response.get('usage')
            if isinstance(usage, dict) and (account is None or usage.get('account') == account):
                return usage
    except (ValueError, OSError, TimeoutError):
        pass
    return {'available': False, 'scope': 'shared_codex', 'windows': [],
            **({'account': account} if account is not None else {})}


async def read_quota(runtime, *, both=False):
    if both:
        plus, pro = await asyncio.gather(quota_snapshot('plus'), quota_snapshot('pro'))
        result = {'scope': 'shared_codex', 'accounts': {'plus': plus, 'pro': pro}}
    else:
        result = await quota_snapshot()
    return {**result, 'threshold_percent': threshold_for(runtime)}


def quota_command(state, event):
    message = event.message
    text = (message.raw_text or '').strip().split(maxsplit=1)
    if not text or text[0] != '/image_limit' or getattr(message, 'fwd_from', None) or getattr(message, 'media', None):
        return None
    if len(text) == 2:
        value = text[1]
        if value == 'off':
            state.set(QUOTA_KEY, None)
        elif re.fullmatch(r'(?:100|[1-9]?[0-9])', value):
            state.set(QUOTA_KEY, int(value))
        else:
            return 'Укажи процент остатка от 0 до 100: /image_limit 10. Выключить: /image_limit off.'
    value = state.get(QUOTA_KEY)
    return ('Порог не задан. Чтобы включить подтверждение, напиши, например, /image_limit 10.'
        if value is None else f'Порог: {value}% остатка общего лимита Codex. При таком остатке и ниже (или если счётчик недоступен) спрошу подтверждение.')


def confirmation_key(runtime, event):
    message = event.message
    if (getattr(message, 'fwd_from', None) or getattr(message, 'media', None)
            or getattr(getattr(message, 'reply_to', None), 'reply_to_peer_id', None)
            or (message.raw_text or '').strip().casefold() not in ('да', 'нет')):
        return None
    key = (event.chat_id, message.reply_to_msg_id)
    return key if key in runtime.image_confirmations else None


async def confirm_image(runtime, event, profile):
    key = confirmation_key(runtime, event)
    if key is None:
        return False
    deadline, sender, ctx, request, prompt, operation = runtime.image_confirmations[key]
    if ctx is None or event.sender_id != sender or event.id <= key[1]:
        return True
    # Keep a bounded receipt so repeated Replies never fall through to the model.
    runtime.image_confirmations[key] = (deadline, sender, None, None, None, None)
    if (deadline <= time.monotonic() or (profile and (profile.get('replyMode') == 'off'
            or not profile.get('toolsOn', True))) or not runtime.bridge_allowed(ctx)):
        await runtime.client.send_message(event.chat_id, 'Подтверждение уже недействительно. Если нужно, попроси заново.', reply_to=event.id)
    elif event.message.raw_text.strip().casefold() == 'нет':
        await runtime.client.send_message(event.chat_id, 'Не рисую.', reply_to=event.id)
    else:
        state = runtime.state(ctx['uid'])
        with state.db:
            claimed = state.db.execute("UPDATE image_deliveries SET status='generating', updated=? WHERE chat_id=? AND source_id=? AND status='awaiting_confirmation'",
                (time.time(), event.chat_id, ctx['image_target']['reply_to'])).rowcount
        if claimed:
            try:
                await deliver_image(runtime, ctx, request, prompt, request_photo, operation, threshold_for(runtime), confirmed=True)
            except Exception as exc:
                text = ('Аккаунт OpenAI переключился. Попроси сгенерировать изображение заново.'
                        if isinstance(exc, ValueError) and str(exc) == 'OpenAI account changed; request the image again'
                        else 'Не удалось подтвердить доставку картинки. Автоматически не повторяю.')
                await runtime.client.send_message(event.chat_id, text, reply_to=event.id)
    return True


async def ask_image_confirmation(runtime, ctx, request, prompt, operation, usage, threshold):
    chat, source = (ctx['image_target'][key] for key in ('chat_id', 'reply_to'))
    sender = ctx.get('actor_id') if ctx.get('channel') else chat
    if type(sender) is not int or sender <= 0:
        raise ValueError('Quota confirmation requires an identifiable Telegram sender; no image was generated')
    account = usage.get('account')
    if account not in ('plus', 'pro'):
        raise ValueError('Quota confirmation requires an active OpenAI account; no image was generated')
    if usage['available']:
        windows = '; '.join(f"{w['remaining_percent']}% (сброс " +
            (datetime.fromtimestamp(w['resets_at'], timezone.utc).strftime('%d.%m %H:%M UTC') if w['resets_at'] is not None else 'не указан') + ')'
            for w in usage['windows'])
        text = f'Остаток общего лимита Codex: {windows}. Порог: {threshold}%.'
    else:
        text = 'Счётчик общего лимита Codex недоступен. Остаток и время сброса неизвестны.'
    text += '\n\nРисовать? Ответь «да» или «нет» именно на это сообщение в течение 5 минут.'
    ctx['image_warning'] = True  # Never send a second model-written reply after attempting the warning.
    sent = await asyncio.wait_for(runtime.client.send_message(chat, text, reply_to=source, parse_mode=None), 12)
    if type(getattr(sent, 'id', None)) is not int:
        raise ValueError('Could not confirm delivery of the quota warning; no image was generated')
    pending = runtime.image_confirmations
    now = time.monotonic()
    for key in [key for key, entry in pending.items() if entry[0] <= now]:
        del pending[key]
    if len(pending) >= 8:
        del pending[next(iter(pending))]
    # Hold the exact validated request for confirmation, never a new model-issued command.
    saved = {k: ctx[k] for k in ('uid', 'channel', 'image_target')}
    saved['image_cancel'] = asyncio.Event()
    saved['image_quota_account'] = account
    pending[(chat, sent.id)] = (now + 300, sender, saved, request, prompt, operation)
    return {'sent': False, 'confirmation_required': True}


def records(state):
    state.db.execute('''CREATE TABLE IF NOT EXISTS image_deliveries (
        chat_id INTEGER NOT NULL, source_id INTEGER NOT NULL, prompt_sha256 TEXT NOT NULL,
        status TEXT NOT NULL, sent_id INTEGER, updated REAL NOT NULL,
        PRIMARY KEY(chat_id, source_id))''')
    state.db.commit()


def update(state, chat, source, status, sent_id=None):
    with state.db:
        state.db.execute('UPDATE image_deliveries SET status=?, sent_id=?, updated=? WHERE chat_id=? AND source_id=?',
                         (status, sent_id, time.time(), chat, source))


def image_operation(runtime, ctx, params, operation):
    if operation == 'generate':
        if set(params) != {'prompt'} or not isinstance(params.get('prompt'), str) or not 0 < len(params['prompt'].strip()) <= 4000:
            raise ValueError('Only a description of 1 to 4000 characters is accepted')
        return params['prompt'].strip(), params['prompt'].strip()
    if operation not in ('edit', 'adjust'):
        raise ValueError('Unknown image operation')
    allowed = {'prompt', 'source'} if operation == 'edit' else {'source', 'saturation', 'contrast', 'exposure'}
    if set(params) - allowed:
        raise ValueError('Invalid image operation parameters')
    source = params.get('source', 1)
    sources = ctx.get('image_sources', ())
    if type(source) is not int or not 1 <= source <= len(sources):
        raise ValueError('No such source image in this message or its same-chat Reply. Ask the user to attach a photo or Reply to it.')
    request = {'operation': operation}
    if operation == 'edit':
        prompt = params.get('prompt')
        if not isinstance(prompt, str) or not 0 < len(prompt.strip()) <= 4000:
            raise ValueError('Image edit description must contain 1 to 4000 characters')
        request['prompt'] = prompt.strip()
        description = '[Edited source image ' + str(source) + '] ' + prompt.strip()
    else:
        for field, low, high in (('saturation', 0, 2), ('contrast', .5, 1.5), ('exposure', -2, 2)):
            value = params.get(field, 0 if field == 'exposure' else 1)
            if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
                raise ValueError('Invalid adjustment: ' + field)
            request[field] = value
        description = '[Color-adjusted source image ' + str(source) + '] ' + json.dumps({k:v for k,v in request.items() if k != 'operation'})
    # Sources are pinned by the transport, never supplied as model paths/URLs/IDs.
    root = (runtime.workspace(ctx['uid']) / 'uploads').resolve()
    path = Path(sources[source - 1])
    if path.is_symlink() or not path.resolve().is_relative_to(root):
        raise ValueError('Source image is outside this conversation uploads')
    with path.open('rb') as stream:
        raw = stream.read(5_000_001)
    if not 0 < len(raw) <= 5_000_000:
        raise ValueError('Source image must be at most 5 MB')
    request['image_base64'] = base64.b64encode(raw).decode()
    return request, description


async def generate_and_reply(runtime, ctx, params, generator=request_photo, operation='generate'):
    if ctx.get('tools_enabled') is False:
        raise ValueError('Tools are disabled for this conversation')
    target = ctx.get('image_target')
    cancelled = ctx.get('image_cancel')
    if not isinstance(target, dict) or cancelled is None or cancelled.is_set():
        raise ValueError('No active Telegram request for photo delivery')
    chat, source = target.get('chat_id'), target.get('reply_to')
    expected_chat = -ctx['uid'] if ctx.get('channel') else ctx['uid']
    if chat != expected_chat or type(source) is not int or source <= 0:
        raise ValueError('Invalid photo reply target')
    if not ctx.get('channel') and not runtime.access.allowed(ctx['uid']):
        raise ValueError('Private conversation access was revoked')
    request, prompt = image_operation(runtime, ctx, params, operation)
    state = runtime.state(ctx['uid'])
    records(state)
    previous = state.db.execute('SELECT status,sent_id FROM image_deliveries WHERE chat_id=? AND source_id=?', (chat, source)).fetchone()
    if previous:
        status, sent_id = previous
        if status == 'sent':
            return {'sent': True, 'already_sent': True, 'chat_id': chat, 'message_id': sent_id}
        raise ValueError('This request already attempted image generation; no automatic repeat. Send a new message to try again.')
    with state.db:
        state.db.execute('INSERT INTO image_deliveries VALUES (?,?,?,?,NULL,?)',
            (chat, source, hashlib.sha256(prompt.encode()).hexdigest(), 'generating', time.time()))
    ctx['image_attempted'] = True
    threshold = threshold_for(runtime) if operation != 'adjust' else None
    return await deliver_image(runtime, ctx, request, prompt, generator, operation, threshold)


async def deliver_image(runtime, ctx, request, prompt, generator, operation, threshold, *, confirmed=False):
    target, cancelled = ctx['image_target'], ctx['image_cancel']
    chat, source = target['chat_id'], target['reply_to']
    state = runtime.state(ctx['uid'])
    data = request
    if operation != 'adjust' and (threshold is not None or confirmed):
        quota = {'threshold_percent': threshold, 'confirmed': confirmed}
        if confirmed:
            quota['expected_account'] = ctx.get('image_quota_account')
        data = {**(request if isinstance(request, dict) else {'prompt': request}), 'quota': quota}
    task = asyncio.create_task(generator(data))
    stopping = asyncio.create_task(cancelled.wait())
    phase = 'generating'
    try:
        done, _ = await asyncio.wait((task, stopping), return_when=asyncio.FIRST_COMPLETED)
        if stopping in done or cancelled.is_set():
            raise asyncio.CancelledError()
        try:
            photo, metadata = await task
        except QuotaConfirmationRequired as exc:
            if confirmed or not runtime.bridge_allowed(ctx):
                raise ValueError('No valid quota confirmation; no image was generated') from None
            update(state, chat, source, 'awaiting_confirmation')
            return await ask_image_confirmation(runtime, ctx, request, prompt, operation, exc.args[0], threshold)
        if not ctx.get('channel') and not runtime.access.allowed(ctx['uid']):
            raise ValueError('Private conversation access was revoked')
        if cancelled.is_set():
            raise asyncio.CancelledError()
        phase = 'sending'
        update(state, chat, source, phase)
        buffer = io.BytesIO(photo)
        buffer.name = 'generated-image.jpg' if operation == 'generate' else 'edited-image.jpg'
        # No path, destination or reply ID is accepted from the model; never resend on ambiguity.
        sending = asyncio.create_task(runtime.client.send_file(chat, buffer, reply_to=source,
            force_document=False, caption='', parse_mode=None))
        task = sending
        done, _ = await asyncio.wait((sending, stopping), timeout=60, return_when=asyncio.FIRST_COMPLETED)
        if sending not in done:
            if cancelled.is_set():
                raise asyncio.CancelledError()
            raise TimeoutError('Telegram photo delivery timed out')
        sent = await sending
        if type(getattr(sent, 'id', None)) is not int:
            raise ValueError('Telegram did not confirm a photo message')
        update(state, chat, source, 'sent', sent.id)
        result = {'sent': True, 'chat_id': chat, 'message_id': sent.id,
                  'width': metadata['width'], 'height': metadata['height']}
        ctx['image_sent'] = result
        log.info('Generated image delivered chat=%s source_id=%s sent_id=%s sha256=%s', chat, source, sent.id, metadata['sha256'])
        return result
    except asyncio.CancelledError:
        update(state, chat, source, 'uncertain' if phase == 'sending' else 'cancelled')
        raise
    except Exception as exc:
        update(state, chat, source, 'uncertain' if phase == 'sending' else 'failed')
        if phase == 'sending':
            log.warning('Image delivery uncertain chat=%s source_id=%s type=%s; not retrying', chat, source, type(exc).__name__)
            raise ValueError('Photo delivery could not be confirmed. It may already be visible; do not resend automatically.') from exc
        raise
    finally:
        for pending in (task, stopping):
            if not pending.done():
                pending.cancel()
        await asyncio.gather(task, stopping, return_exceptions=True)
