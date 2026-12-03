"""Deliver a scoped, verified browser artifact without exposing media paths."""
import asyncio
import base64
import hashlib
import io
import logging
import re
import secrets
import time

ARTIFACT_BYTES = 16 * 1024 * 1024


def remember_artifact(ctx, capture):
    data = base64.b64decode(capture['data'], validate=True)
    digest = hashlib.sha256(data).hexdigest()
    if (capture['id'] != digest or capture['mimeType'] != 'image/jpeg' or not 4 <= len(data) <= 720000
            or not data.startswith(b'\xff\xd8\xff') or not data.endswith(b'\xff\xd9')):
        raise ValueError('Invalid JPEG from the browser worker')
    artifacts = ctx.setdefault('browser_artifacts', {})
    if sum(len(item[1]) for item in artifacts.values()) + len(data) > ARTIFACT_BYTES:
        raise ValueError('This turn has reached its retained artifact byte budget')
    artifact_id = secrets.token_hex(16)
    artifacts[artifact_id] = (digest, data)
    return artifact_id


def take_artifact(ctx, artifact_id):
    if type(artifact_id) is not str or not re.fullmatch(r'[a-f0-9]{32}', artifact_id):
        raise ValueError('Invalid artifact ID')
    artifact = ctx.get('browser_artifacts', {}).pop(artifact_id, None)
    if not artifact:
        raise ValueError('Artifact is not available in this turn. Do not retry an uncertain delivery.')
    return artifact


def show_artifact(ctx, artifact_id):
    digest, data = take_artifact(ctx, artifact_id)
    return {'id':digest, 'data':base64.b64encode(data).decode(), 'mimeType':'image/jpeg'}


async def deliver_artifact(runtime, ctx, artifact_id, *, original=False):
    peer, source = (ctx['image_target'][key] for key in ('chat_id', 'reply_to'))
    digest, data = take_artifact(ctx, artifact_id)
    db = runtime.state(ctx['uid']).db
    # Keep the existing per-peer ledger; a timeout or crash is never a reason to resend.
    with db:
        db.execute('''CREATE TABLE IF NOT EXISTS preview_deliveries (
            source INTEGER NOT NULL, digest TEXT NOT NULL, attempted_at INTEGER NOT NULL,
            PRIMARY KEY (source, digest))''')
        if not db.execute('INSERT OR IGNORE INTO preview_deliveries VALUES (?, ?, ?)',
                          (source, digest, int(time.time()))).rowcount:
            raise ValueError('This file already has an upload claim; do not retry it.')
    with io.BytesIO(data) as file:
        file.name = 'browser-screenshot.jpg'
        try:
            sent = await asyncio.wait_for(runtime.client.send_file(peer, file, reply_to=source,
                caption=None, parse_mode=None, force_document=original), 20)
            if getattr(sent, 'chat_id', None) != peer or not getattr(sent, 'id', None):
                return {'delivered':False, 'uncertain':True, 'retry':False}
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logging.getLogger(__name__).warning('Browser artifact delivery not verified: %s', type(error).__name__)
            return {'delivered':False, 'uncertain':True, 'retry':False}
    logging.getLogger(__name__).info('Browser artifact delivered source_id=%s sent_id=%s chat=%s sha256=%s',
                                     source, sent.id, peer, digest)
    return {'delivered':True, 'message_id':sent.id, 'media':'document' if original else 'photo'}
