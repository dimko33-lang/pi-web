"""Isolated ChatGPT/Codex image client. No shell, Telegram, arbitrary URLs or API keys."""
import asyncio
import base64
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import hashlib
import io
import json
import logging
import math
import os
from pathlib import Path
import pwd
import re
import socket
import subprocess
import struct
import time
import uuid
import warnings

import aiohttp
from PIL import Image, ImageEnhance, ImageOps

STATE = Path('/var/lib/nikita-image')
AUTH_FILES = {'plus': STATE / 'auth.json', 'pro': STATE / 'auth.pro.json'}
OWNER_AUTH_SOCKET = '/run/pi-owner-auth.sock'
SOCKET = Path('/run/nikita-image/worker.sock')
IMAGE_URL = 'https://chatgpt.com/backend-api/codex/images/generations'
EDIT_URL = 'https://chatgpt.com/backend-api/codex/images/edits'
USAGE_URL = 'https://chatgpt.com/backend-api/wham/usage'
INPUT_LIMIT = 5_000_000
REQUEST_LIMIT = 7_000_000
TOKEN_URL = 'https://auth.openai.com/oauth/token'
CLIENT_ID = 'app_EMoamEEZ73f0CkXaXp7hrann'
RAW_LIMIT = 32 * 1024 * 1024
ERROR_BODY_LIMIT = 16 * 1024
PHOTO_LIMIT = 9 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 20_000_000
log = logging.getLogger('nikita-image')


class ImageError(Exception):
    """Sanitized error suitable for returning over private IPC."""


# Error fields are untrusted: even an identifier can contain an account ID or prompt.
# Only public categories and known diagnostic templates cross the journal/IPC boundary.
ERROR_REASONS = {
    'content_policy_violation': 'The request was blocked by the image safety policy.',
    'moderation_blocked': 'The request was blocked by image moderation.',
    'image_content_policy_violation': 'The request was blocked by the image safety policy.',
    'policy_violation': 'The request was blocked by the OpenAI policy.',
    'safety_violation': 'The request was blocked by the image safety policy.',
    'image_generation_user_error': 'OpenAI reported a problem with the image request.',
    'invalid_request_error': 'OpenAI reported an invalid image request.',
    'invalid_value': 'OpenAI reported an invalid parameter value.',
    'unsupported_value': 'OpenAI does not support the parameter value.',
    'invalid_parameter': 'OpenAI reported an invalid parameter.',
    'unsupported_parameter': 'OpenAI does not support the parameter.',
    'unknown_parameter': 'OpenAI did not recognize the parameter.',
    'missing_required_parameter': 'OpenAI reported a missing required parameter.',
    'literal_error': 'OpenAI rejected a value outside the allowed values.',
    'value_error': 'OpenAI reported a validation error.',
    'invalid_prompt': 'OpenAI reported an invalid image prompt.',
    'invalid_image': 'OpenAI reported an invalid input image.',
    'invalid_image_format': 'OpenAI does not accept the input image format.',
    'invalid_image_size': 'OpenAI does not accept the image size.',
    'image_parse_error': 'OpenAI could not decode the input image.',
    'image_too_large': 'The input image exceeds the OpenAI size limit.',
    'request_too_large': 'The request exceeds the OpenAI size limit.',
    'model_not_found': 'The requested model was not found or is inaccessible to this account.',
    'model_not_supported': 'OpenAI does not support this model for the operation.',
    'unsupported_model': 'OpenAI does not support this model for the operation.',
    'organization_verification_required': 'OpenAI requires organization verification for this operation.',
    'insufficient_quota': 'OpenAI reported insufficient quota.',
    'usage_limit_reached': 'The OpenAI usage limit has been reached.',
    'rate_limit_exceeded': 'The OpenAI rate limit has been exceeded.',
    'authentication_error': 'OpenAI rejected the account authentication.',
    'invalid_api_key': 'OpenAI rejected the credential.',
    'permission_error': 'OpenAI denied permission for the operation.',
    'permission_denied': 'OpenAI denied permission for the operation.',
    'access_denied': 'OpenAI denied access to the operation.',
    'account_deactivated': 'OpenAI reported that the account is deactivated.',
    'server_error': 'OpenAI reported a server error.',
    'internal_server_error': 'OpenAI reported an internal server error.',
    'service_unavailable': 'The OpenAI image service is unavailable.',
}
ERROR_PARAMS = frozenset(('model', 'quality', 'size', 'background', 'complexity', 'prompt',
                          'image', 'images', 'image_url', 'input_fidelity', 'output_format', 'n'))
SAFE_ERROR_SENTENCES = (
    'Your request was rejected as a result of our safety system.',
    'Your request was rejected by the safety system.',
    'Request rejected by moderation.',
    'The request was blocked by the content policy.',
    "You've reached the daily limit for image generation.",
    'Invalid image quality.', 'Unsupported image quality.',
    'Invalid image size.', 'Unsupported image size.',
    'Invalid image format.', 'Unsupported image format.',
    'Invalid input image.', 'The input image is too large.',
    'Invalid request.', 'Bad Request', 'Unauthorized', 'Forbidden', 'Too Many Requests',
    'Internal Server Error', 'Service Unavailable',
)
# Preserve useful validation text about public settings, not the server's arbitrary values.
_IMAGE_SETTING = r"(?:quality|size|background|complexity|model)"
_IMAGE_VALUE = r"(?:auto|low|medium|high|xhigh|max|opaque|transparent|gpt-image-2(?:\.6-(?:sunburst|flare))?|1024x1024|1024x1536|1536x1024)"
_QUOTED_SETTING = rf"(?:'{_IMAGE_SETTING}'|\"{_IMAGE_SETTING}\")"
_QUOTED_VALUE = rf"(?:'{_IMAGE_VALUE}'|\"{_IMAGE_VALUE}\")"
_CHOICE_LIST = rf"{_QUOTED_VALUE}(?:(?:, (?:and |or )?| (?:and|or) ){_QUOTED_VALUE}){{0,8}}"
SAFE_VALIDATION = re.compile(
    rf"(?:Invalid value(?: for {_QUOTED_SETTING})?: {_QUOTED_VALUE}\. Supported values are: {_CHOICE_LIST}\.?"
    rf"|Unsupported value: {_QUOTED_VALUE} is not supported with the {_QUOTED_VALUE} model\."
    rf"(?: Only the default \({_QUOTED_VALUE}\) value is supported\.)?"
    rf"|Input should be {_CHOICE_LIST}\.?"
    rf"|Invalid (?:value for )?{_QUOTED_SETTING}\.?"
    rf"|Unsupported parameter: {_QUOTED_SETTING}\.?"
    rf"|Invalid {_IMAGE_SETTING}: {_QUOTED_VALUE}\.?"
    rf"|{_QUOTED_SETTING} must be (?:one of: )?{_CHOICE_LIST}\.?)",
    re.ASCII | re.IGNORECASE,
)


def public_label(value, allowed):
    if value is None or value == '':
        return None
    if isinstance(value, str) and value in allowed:
        return value
    return '[redacted]'


def public_message(value):
    if not isinstance(value, str) or not value:
        return None
    text = ' '.join(value.split())
    for sentence in SAFE_ERROR_SENTENCES:
        if text.casefold() == sentence.casefold() or (
                sentence.endswith('.') and text.casefold().startswith(sentence.casefold() + ' ')):
            return sentence
    if len(text) <= 300 and SAFE_VALIDATION.fullmatch(text):
        return text
    return None


class ProviderImageError(ImageError):
    """Only public diagnostics from a generation/edit response; no raw body or headers."""

    def __init__(self, status, code, error_type, param, description, body_state):
        self.status, self.code, self.error_type, self.param = status, code, error_type, param
        self.description, self.body_state = description, body_state
        fields = [f'HTTP {status}']
        for name, value in (('code', code), ('type', error_type), ('param', param)):
            if value and value != '[redacted]':
                fields.append(f'{name}={value}')
        reason = description or ERROR_REASONS.get(code) or ERROR_REASONS.get(error_type)
        if not reason:
            reason = {401: 'OpenAI rejected the account authentication.',
                      403: 'OpenAI denied access to the image operation.',
                      429: 'OpenAI rate-limited the image request.'}.get(status)
        super().__init__('OpenAI image request failed (' + '; '.join(fields) + '): ' + (
            reason or 'No shareable error details were returned.'))


def provider_image_error(status, payload, body_state):
    entry = payload
    for _ in range(2):
        if not isinstance(entry, dict):
            break
        if isinstance(entry.get('error'), str):
            error = entry['error']
            entry = {**entry, 'code': entry.get('code') or (error if error in ERROR_REASONS else None),
                     'message': entry.get('message') or error}
            break
        nested = entry.get('error', entry.get('detail'))
        if nested is None:
            break
        entry = nested
    if isinstance(entry, list) and len(entry) == 1:
        entry = entry[0]
    if isinstance(entry, str):
        entry = {'message': entry}
    if not isinstance(entry, dict):
        entry = {}
    code = public_label(entry.get('code'), ERROR_REASONS)
    error_type = public_label(entry.get('type'), ERROR_REASONS)
    param = entry.get('param')
    location = entry.get('loc')
    if param is None and isinstance(location, list) and len(location) == 2 and location[0] == 'body':
        param = location[1]
    param = public_label(param, ERROR_PARAMS)
    message = entry.get('message', entry.get('msg'))
    description = public_message(message)
    if body_state == 'json':
        body_state = 'sanitized' if description else 'withheld' if message else 'no_description'
    return ProviderImageError(status, code, error_type, param, description, body_state)


async def read_image_error(response):
    body = bytearray()
    try:
        async with asyncio.timeout(2):
            async for chunk in response.content.iter_chunked(4096):
                if len(body) + len(chunk) > ERROR_BODY_LIMIT:
                    return provider_image_error(response.status, None, 'oversized')
                body.extend(chunk)
    except (aiohttp.ClientError, TimeoutError):
        return provider_image_error(response.status, None, 'unreadable')
    try:
        payload = json.loads(body)
    except (ValueError, RecursionError):
        return provider_image_error(response.status, None, 'non_json' if body else 'empty')
    return provider_image_error(response.status, payload, 'json')


def input_image(encoded):
    if not isinstance(encoded, str) or len(encoded) > (INPUT_LIMIT + 2) // 3 * 4:
        raise ImageError('Source image exceeds 5 MB')
    try:
        raw = base64.b64decode(encoded, validate=True)
        if not 0 < len(raw) <= INPUT_LIMIT:
            raise ValueError('Invalid source size')
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as source:
                if source.format not in ('PNG', 'JPEG', 'WEBP') or source.width * source.height > Image.MAX_IMAGE_PIXELS:
                    raise ValueError('Unsupported source')
                if getattr(source, 'n_frames', 1) != 1:
                    raise ValueError('Animated source')
                source.load()
                return ImageOps.exif_transpose(source).convert('RGB')
    except Exception as exc:
        raise ImageError('Source must be a readable static JPEG, PNG or WebP, up to 5 MB and 20 million pixels') from exc


def quota_policy(data):
    if not isinstance(data, dict):
        return data, None, False, None
    data = dict(data)
    policy = data.pop('quota', {})
    if not isinstance(policy, dict) or set(policy) - {'threshold_percent', 'confirmed', 'expected_account'}:
        raise ImageError('Invalid quota policy')
    threshold = policy.get('threshold_percent')
    confirmed = policy.get('confirmed', False)
    expected = policy.get('expected_account')
    if ((threshold is not None and (type(threshold) is not int or not 0 <= threshold <= 100))
            or type(confirmed) is not bool
            or (confirmed and expected not in ('plus', 'pro')) or (not confirmed and expected is not None)):
        raise ImageError('Invalid quota policy')
    return data, threshold, confirmed, expected


async def active_account():
    async def lookup():
        reader, writer = await asyncio.open_unix_connection(OWNER_AUTH_SOCKET, limit=256)
        try:
            writer.write(b'image-slot\n')
            await writer.drain()
            writer.write_eof()
            result = json.loads(await reader.readline())
            if not isinstance(result, dict) or set(result) != {'account'} or result['account'] not in ('plus', 'pro'):
                raise ValueError('Invalid selector response')
            return result['account']
        finally:
            writer.close()
            await writer.wait_closed()
    try:
        return await asyncio.wait_for(lookup(), 5)
    except (OSError, ValueError, TimeoutError) as exc:
        raise ImageError('Active OpenAI account unavailable; no image was generated') from exc


def usage_snapshot(data):
    result = {'available': False, 'scope': 'shared_codex', 'windows': []}
    quota = data.get('rate_limit') if isinstance(data, dict) else None
    if not isinstance(quota, dict):
        return result
    windows = []
    for name in ('primary_window', 'secondary_window'):
        row = quota.get(name)
        if row is None:
            continue
        used = row.get('used_percent') if isinstance(row, dict) else None
        if type(used) is not int or not 0 <= used <= 100:
            return result
        reset = row.get('reset_at')
        if reset is not None and (type(reset) is not int or not time.time() < reset <= 253402300799):
            return result
        seconds = row.get('limit_window_seconds')
        windows.append({'window': name, 'remaining_percent': 100 - used,
            'window_seconds': seconds if type(seconds) is int and seconds > 0 else None, 'resets_at': reset})
    result.update(windows=windows, available=bool(windows))
    return result


def validate_request(data):
    if isinstance(data, dict) and data.get('operation') in ('edit', 'adjust'):
        operation = data['operation']
        allowed = {'operation', 'image_base64', 'prompt'} if operation == 'edit' else {'operation', 'image_base64', 'saturation', 'contrast', 'exposure'}
        if set(data) - allowed or not {'operation', 'image_base64'} <= set(data):
            raise ImageError('Invalid image operation parameters')
        encoded = data['image_base64']
        if not isinstance(encoded, str) or not 0 < len(encoded) <= (INPUT_LIMIT + 2) // 3 * 4:
            raise ImageError('Source image exceeds 5 MB')
        if operation == 'edit':
            validate_request({'prompt': data.get('prompt')})
        else:
            for field, low, high in (('saturation', 0, 2), ('contrast', .5, 1.5), ('exposure', -2, 2)):
                value = data.get(field, 0 if field == 'exposure' else 1)
                if type(value) not in (float, int) or not math.isfinite(value) or not low <= value <= high:
                    raise ImageError('Invalid adjustment: ' + field)
        return data
    if not isinstance(data, dict) or set(data) != {'prompt'}:
        raise ImageError('Only an image description is accepted')
    prompt = data['prompt']
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 4000:
        raise ImageError('Image description must contain 1 to 4000 characters')
    return prompt.strip()


def photo_result(data):
    """Decode provider output once and return a bounded, normalized Telegram photo."""
    items = data.get('data') if isinstance(data, dict) else None
    if not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], dict):
        raise ImageError('The image provider returned no single image')
    encoded = items[0].get('b64_json')
    if not isinstance(encoded, str) or len(encoded) > RAW_LIMIT:
        raise ImageError('The image provider returned invalid image data')
    try:
        raw = base64.b64decode(encoded, validate=True)
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as source:
                if source.format not in ('PNG', 'JPEG', 'WEBP') or source.width * source.height > Image.MAX_IMAGE_PIXELS:
                    raise ValueError('Unsupported image')
                source.load()
                image = source.convert('RGB')
        image.thumbnail((4096, 4096))
        output = io.BytesIO()
        image.save(output, format='JPEG', quality=95, optimize=True)
        raw = output.getvalue()
        if len(raw) > PHOTO_LIMIT:
            raise ValueError('Photo too large')
        return {'ok': True, 'mime_type': 'image/jpeg', 'width': image.width, 'height': image.height,
                'image_base64': base64.b64encode(raw).decode('ascii'), 'sha256': hashlib.sha256(raw).hexdigest()}
    except Exception as exc:
        raise ImageError('The image provider returned an unreadable or oversized image') from exc


class Generator:
    def __init__(self, auth_file=None):
        self.auth_file = auth_file
        self.lock = asyncio.Lock()
        self.refresh_task = None

    async def read_json(self, session, url, payload, headers, timeout):
        async with session.post(url, json=payload, headers=headers, allow_redirects=False,
                                timeout=aiohttp.ClientTimeout(total=timeout)) as response:
            if response.status != 200:
                if url in (IMAGE_URL, EDIT_URL):
                    raise await read_image_error(response)
                # Do not read, log or return the OAuth endpoint's error body.
                if response.status in (401, 403):
                    raise ImageError('Image account authorization failed; the owner must reconnect ChatGPT')
                if response.status == 429:
                    raise ImageError('The image account is rate-limited; try a new request later')
                if response.status == 400:
                    raise ImageError('The image provider rejected this request; try a different description')
                raise ImageError('The image provider is unavailable (HTTP ' + str(response.status) + ')')
            chunks = bytearray()
            async for chunk in response.content.iter_chunked(65536):
                chunks.extend(chunk)
                if len(chunks) > RAW_LIMIT:
                    raise ImageError('Image response exceeds the size limit')
            data = json.loads(chunks)
            if (url in (IMAGE_URL, EDIT_URL) and isinstance(data, dict) and not data.get('data')
                    and isinstance(data.get('error'), (dict, str)) and data['error']):
                raise provider_image_error(response.status, data, 'json')
            return data

    async def credentials(self, session, force_refresh=False, *, auth_file=None):
        auth_file = auth_file or self.auth_file
        saved = json.loads(auth_file.read_text())
        if saved.get('auth_mode') != 'chatgpt' or saved.get('OPENAI_API_KEY'):
            raise ImageError('Only the configured ChatGPT subscription login is permitted')
        tokens = saved['tokens']
        provenance = tokens.get('oauth_provenance', {})
        if provenance.get('issuer', 'https://auth.openai.com') != 'https://auth.openai.com' or provenance.get('client_id', CLIENT_ID) != CLIENT_ID:
            raise ImageError('Unexpected ChatGPT authorization provider')
        access = tokens['access_token']
        part = access.split('.')[1]
        claims = json.loads(base64.urlsafe_b64decode(part + '=' * (-len(part) % 4)))
        if force_refresh or claims.get('exp', 0) < time.time() + 120:
            try:
                renewed = await self.read_json(session, TOKEN_URL,
                    {'client_id': CLIENT_ID, 'grant_type': 'refresh_token', 'refresh_token': tokens['refresh_token']},
                    {'Content-Type': 'application/json'}, 45)
            except ImageError as exc:
                raise ImageError('ChatGPT login renewal failed; ask the owner to reconnect the image account') from exc
            if not isinstance(renewed.get('access_token'), str) or not renewed['access_token']:
                raise ImageError('ChatGPT token renewal failed; reconnect the account')
            updated_tokens = {**tokens, **{key: renewed[key] for key in ('access_token', 'refresh_token', 'id_token')
                                        if isinstance(renewed.get(key), str) and renewed[key]}}
            saved = {**saved, 'tokens': updated_tokens, 'last_refresh': datetime.now(timezone.utc).isoformat()}
            temporary = auth_file.with_name('auth-' + uuid.uuid4().hex + '.tmp')
            try:
                descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(descriptor, 'w') as output:
                    json.dump(saved, output)
                    output.flush()
                    os.fsync(output.fileno())
                os.replace(temporary, auth_file)
            finally:
                temporary.unlink(missing_ok=True)
            tokens = updated_tokens
            access = tokens['access_token']
            log.info('ChatGPT credentials renewed')
        return access, tokens.get('account_id')

    async def read_usage(self, session, headers):
        try:
            async with session.get(USAGE_URL, headers=headers, allow_redirects=False,
                                   timeout=aiohttp.ClientTimeout(total=6)) as response:
                if response.status == 200:
                    body = bytearray()
                    async for chunk in response.content.iter_chunked(8192):
                        body.extend(chunk)
                        if len(body) > 65536:
                            break
                    else:
                        snapshot = usage_snapshot(json.loads(body))
                        if snapshot['available']:
                            return snapshot
        except (aiohttp.ClientError, TimeoutError, ValueError, RecursionError):
            pass
        return usage_snapshot(None)

    async def usage(self, account=None):
        try:
            async with self.session(usage_account=account) as (session, headers, account):
                return {**await self.read_usage(session, headers), 'account': account}
        except (ImageError, OSError, aiohttp.ClientError, ValueError, KeyError, TimeoutError):
            return usage_snapshot(None)

    async def process_request(self, request, threshold=None, confirmed=False, expected_account=None):
        image = input_image(request['image_base64'])
        if request['operation'] == 'edit':
            image.thumbnail((4096, 4096))
            output = io.BytesIO()
            image.save(output, format='JPEG', quality=97)
            return await self.generate(request['prompt'], base64.b64encode(output.getvalue()).decode(),
                                       threshold=threshold, confirmed=confirmed, expected_account=expected_account)
        # Deterministic color correction: no provider, no credentials, no geometry edits.
        image = ImageEnhance.Color(image).enhance(request.get('saturation', 1))
        image = ImageEnhance.Contrast(image).enhance(request.get('contrast', 1))
        exposure = request.get('exposure', 0)
        if exposure:
            def channel(value):
                s = value / 255
                linear = s / 12.92 if s <= .04045 else ((s + .055) / 1.055) ** 2.4
                linear = min(1, linear * 2 ** exposure)
                s = linear * 12.92 if linear <= .0031308 else 1.055 * linear ** (1 / 2.4) - .055
                return round(s * 255)
            image = image.point([channel(v) for v in range(256)] * 3)
        output = io.BytesIO()
        image.save(output, format='PNG')
        return photo_result({'data': [{'b64_json': base64.b64encode(output.getvalue()).decode()}]})

    @asynccontextmanager
    async def session(self, expected_account=None, *, usage_account=None):
        try:
            await asyncio.wait_for(self.lock.acquire(), 30)
        except TimeoutError as exc:
            raise ImageError('Image generator is busy; try a new request later') from exc
        try:
            # Pin the account and its refresh destination for the whole operation, not per HTTP call.
            if usage_account is not None and usage_account not in AUTH_FILES:
                raise ImageError('Invalid quota account')
            slot = (usage_account or await active_account()) if self.auth_file is None else None
            if expected_account is not None and slot != expected_account:
                raise ImageError('OpenAI account changed; request the image again')
            path = AUTH_FILES[slot] if slot is not None else self.auth_file
            if slot is not None and not path.is_file():
                raise ImageError('The active OpenAI account has no Codex image login; ask the owner to connect it')
            async with aiohttp.ClientSession(trust_env=False) as session:
                # A cancellation must not interrupt refresh after the server rotates its token.
                credential = self.credentials(session, auth_file=path) if slot is not None else self.credentials(session)
                self.refresh_task = asyncio.create_task(credential)
                try:
                    access, provider_account_id = await asyncio.shield(self.refresh_task)
                except asyncio.CancelledError:
                    await self.refresh_task
                    raise
                finally:
                    self.refresh_task = None
                headers = {'Authorization': 'Bearer ' + access, 'Content-Type': 'application/json',
                           'originator': 'codex_cli_rs', 'User-Agent': 'nikita-image/1.0'}
                if provider_account_id:
                    headers['ChatGPT-Account-Id'] = provider_account_id
                yield session, headers, slot
        finally:
            self.lock.release()

    async def generate(self, prompt, image_base64=None, *, threshold=None, confirmed=False, expected_account=None):
        async with self.session(expected_account) as (session, headers, account):
            # Same account, same lock, immediately before the only paid operation.
            usage = {**await self.read_usage(session, headers), 'account': account}
            if threshold is not None and not confirmed and (
                    not usage['available'] or any(w['remaining_percent'] <= threshold for w in usage['windows'])):
                return {'ok': False, 'confirmation_required': True, 'usage': usage}
            headers['x-codex-image-turn-id'] = str(uuid.uuid4())
            payload = {'model': 'gpt-image-2', 'prompt': prompt,
                       'background': 'opaque', 'quality': 'high', 'size': 'auto'}
            if image_base64 is not None:
                payload['images'] = [{'image_url': 'data:image/jpeg;base64,' + image_base64}]
            data = await self.read_json(session, EDIT_URL if image_base64 is not None else IMAGE_URL,
                                        payload, headers, 180)
            return {**photo_result(data), 'account': account}


GENERATOR = Generator()


async def handle(reader, writer):
    task = disconnected = None
    started = time.monotonic()
    job = uuid.uuid4().hex
    try:
        peer = writer.get_extra_info('socket').getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        _, uid, _ = struct.unpack('3i', peer)
        peer_user = pwd.getpwuid(uid).pw_name
        if uid != 0 and peer_user not in ('pi-nikita', 'pi-tg-dim'):
            raise ImageError('Not authorized')
        line = await asyncio.wait_for(reader.readline(), 5)
        if len(line) > REQUEST_LIMIT:
            raise ImageError('Image request is too large')
        body = json.loads(line)
        status_only = isinstance(body, dict) and body.get('operation') == 'usage'
        if status_only:
            account = body.get('account')
            if set(body) != {'operation'}:
                if set(body) != {'operation', 'account'} or account not in ('plus', 'pro'):
                    raise ImageError('Invalid quota account')
                if uid != 0 and peer_user != 'pi-nikita':
                    raise ImageError('Not authorized to inspect another account')
            task = asyncio.create_task(GENERATOR.usage(account))
        else:
            data, threshold, confirmed, expected_account = quota_policy(body)
            request = validate_request(data)
            signature = request if isinstance(request, str) else json.dumps(request, sort_keys=True)
            log.info('Image job started id=%s operation=%s description_sha256=%s', job,
                     request.get('operation') if isinstance(request, dict) else 'generate',
                     hashlib.sha256(signature.encode()).hexdigest())
            task = asyncio.create_task(GENERATOR.process_request(request, threshold, confirmed, expected_account)
                                       if isinstance(request, dict) else GENERATOR.generate(request, threshold=threshold,
                                           confirmed=confirmed, expected_account=expected_account))
        disconnected = asyncio.create_task(reader.read(1))
        done, _ = await asyncio.wait((task, disconnected), return_when=asyncio.FIRST_COMPLETED)
        if disconnected in done:
            raise asyncio.CancelledError()
        result = await task
        if status_only:
            result = {'ok': True, 'usage': result}
        elif result.get('confirmation_required'):
            log.info('Image job paused id=%s reason=quota_confirmation', job)
        else:
            log.info('Image job completed id=%s account=%s width=%s height=%s sha256=%s seconds=%.2f',
                     job, result.get('account'), result['width'], result['height'], result['sha256'], time.monotonic() - started)
    except asyncio.CancelledError:
        log.info('Image job cancelled id=%s', job)
        writer.close()
        return
    except ProviderImageError as exc:
        result = {'ok': False, 'error': str(exc)}
        log.warning('Image job failed id=%s http_status=%d provider_code=%s provider_type=%s '
                    'provider_param=%s body_state=%s provider_description=%s', job, exc.status,
                    exc.code or '-', exc.error_type or '-', exc.param or '-', exc.body_state,
                    json.dumps(exc.description) if exc.description else '-')
    except ImageError as exc:
        result = {'ok': False, 'error': str(exc)}
        log.warning('Image job failed id=%s reason=%s', job, str(exc))
    except Exception as exc:
        result = {'ok': False, 'error': 'Image service failed; no photo was delivered'}
        log.warning('Image job failed id=%s type=%s', job, type(exc).__name__)
    finally:
        for pending in (task, disconnected):
            if pending and not pending.done():
                pending.cancel()
        await asyncio.gather(*(p for p in (task, disconnected) if p), return_exceptions=True)
        if task and task.cancelled():
            writer.close()
    try:
        writer.write(json.dumps(result).encode() + b'\n')
        await writer.drain()
    except (ConnectionError, BrokenPipeError):
        pass
    finally:
        writer.close()
        await writer.wait_closed()


async def main():
    SOCKET.unlink(missing_ok=True)
    server = await asyncio.start_unix_server(handle, str(SOCKET), limit=REQUEST_LIMIT + 1)
    SOCKET.chmod(0o660)
    subprocess.run(['/usr/bin/setfacl','-m','u:pi-tg-dim:--x',str(SOCKET.parent)],check=True)
    subprocess.run(['/usr/bin/setfacl','-m','u:pi-tg-dim:rw-',str(SOCKET)],check=True)
    log.info('Image worker ready')
    async with server:
        await server.serve_forever()


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    asyncio.run(main())
