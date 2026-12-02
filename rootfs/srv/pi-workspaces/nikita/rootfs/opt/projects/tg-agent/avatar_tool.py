"""Preview and append a generated photo to the current Telegram account's gallery."""
import asyncio
import base64
import io
import logging

from telethon.tl.functions.photos import UploadProfilePhotoRequest

from image_delivery import QuotaConfirmationRequired, image_operation, request_photo, threshold_for

log = logging.getLogger('nikita')
MAX_PREVIEWS = 2


def avatar_allowed(ctx, owner, piweb):
    if ctx.get('self_dev') or ctx.get('tools_enabled') is False:
        return False
    target = ctx.get('image_target') or {}
    mid = target.get('reply_to')
    if type(mid) is not int or mid <= 0:
        return False
    if ctx.get('channel'):
        sender = ctx.get('actor_id')
        return (ctx['uid'] == -piweb and target.get('chat_id') == piweb
                and type(sender) is int and sender > 0 and ctx.get('group_ideas') == 'edit')
    request = ctx.get('owner_request') or {}
    return (ctx['uid'] == owner and target.get('chat_id') == owner
            and request.get('message_id') == mid and request.get('forwarded') is False)


def square_jpeg(raw):
    # The offline workshop imports routing without the live worker's Pillow ABI.
    from PIL import Image, ImageOps
    with Image.open(io.BytesIO(raw)) as image:
        if image.format != 'JPEG' or not all(1 <= n <= 4096 for n in image.size):
            raise ValueError('The portrait is not a supported JPEG')
        square = ImageOps.fit(ImageOps.exif_transpose(image).convert('RGB'), (768, 768), Image.Resampling.LANCZOS)
        output = io.BytesIO()
        square.save(output, 'JPEG', quality=91)
        return output.getvalue()


def claim_install(db, peer, source):
    # One high-water mark per allowed peer; replay and ambiguous writes never re-append.
    with db:
        db.execute('CREATE TABLE IF NOT EXISTS avatar_updates (peer INTEGER PRIMARY KEY, source INTEGER NOT NULL)')
        return db.execute('''INSERT INTO avatar_updates (peer, source) VALUES (?, ?)
            ON CONFLICT(peer) DO UPDATE SET source=excluded.source WHERE excluded.source>avatar_updates.source''',
            (peer, source)).rowcount == 1


async def own_avatar(runtime, ctx, params, piweb):
    owner = runtime.bot.OWNER_ID
    cancelled = ctx.get('image_cancel')

    def require_current():
        if (not avatar_allowed(ctx, owner, piweb) or not runtime.bridge_allowed(ctx)
                or cancelled is None or cancelled.is_set()):
            raise ValueError('Avatar changes are only available in a current PiWeb or owner DM turn')

    require_current()
    action = params.get('action')
    if action == 'preview' and set(params) == {'action', 'prompt'}:
        attempts = ctx.get('avatar_previews', 0)
        if attempts >= MAX_PREVIEWS or ctx.get('avatar_attempted'):
            raise ValueError('At most two portrait previews per turn, before attempting installation')
        prompt, _ = image_operation(runtime, ctx, {'prompt':params['prompt']}, 'generate')
        request = {'prompt': 'Create one square Telegram profile portrait of Nikita. Compose for a circular crop. No lettering or watermarks. Portrait brief: ' + prompt}
        if len(request['prompt']) > 4000:
            raise ValueError('Portrait brief is too long')
        threshold = threshold_for(runtime)
        if threshold is not None:
            request['quota'] = {'threshold_percent':threshold, 'confirmed':False}
        ctx['avatar_previews'] = attempts + 1
        try:
            raw, _ = await request_photo(request)
        except QuotaConfirmationRequired:
            raise ValueError('The existing image quota guard blocked this preview; no portrait was generated. Do not bypass it.') from None
        require_current()
        portrait = await asyncio.to_thread(square_jpeg, raw)
        require_current()
        candidates = ctx.setdefault('avatar_candidates', [])
        candidates.append(portrait)
        return {'content': [
            {'type':'text', 'text':f'Avatar candidate {len(candidates)}. Preview only; nothing sent or installed. Use this number to install it in this turn if you choose it.'},
            {'type':'image', 'mimeType':'image/jpeg', 'data':base64.b64encode(portrait).decode('ascii')},
        ]}
    if action != 'install' or set(params) != {'action', 'candidate'}:
        raise ValueError('Use preview with a portrait brief, or install with a current preview number')
    number = params['candidate']
    candidates = ctx.get('avatar_candidates', ())
    if type(number) is not int or not 1 <= number <= len(candidates):
        raise ValueError('Select a portrait already previewed in this turn')
    if ctx.get('avatar_attempted'):
        raise ValueError('An avatar installation was already attempted this turn; do not retry')
    target = ctx['image_target']
    async with runtime.avatar_lock, asyncio.timeout(50):
        require_current()
        db = runtime.state(owner).db
        if not claim_install(db, target['chat_id'], target['reply_to']):
            raise ValueError('This message already attempted an avatar installation; do not retry')
        ctx['avatar_attempted'] = True
        try:
            prior = await runtime.client.get_profile_photos('me', limit=1)
            photo = io.BytesIO(candidates[number - 1])
            uploaded = await runtime.client.upload_file(photo, file_name='nikita-avatar.jpg')
            require_current()
            # Absent bot/fallback/video parameters target only the signed-in account's own main gallery.
            result = await runtime.client(UploadProfilePhotoRequest(file=uploaded), flood_sleep_threshold=0)
            latest = await runtime.client.get_profile_photos('me', limit=2)
            if (not latest or latest[0].id != result.photo.id or (prior and
                    (len(latest) < 2 or latest[1].id != prior[0].id)) or latest.total != prior.total + 1):
                raise ValueError('The gallery did not confirm an append')
        except Exception as exc:
            log.warning('Own avatar update not verified type=%s; not retrying', type(exc).__name__)
            raise ValueError('Could not verify the avatar change. Check the profile; do not retry automatically.') from None
    log.info('Own avatar appended and verified')
    return {'verified':True, 'installed':True, 'previous_photo_retained':bool(prior)}
