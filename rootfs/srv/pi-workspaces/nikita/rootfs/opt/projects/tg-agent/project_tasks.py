"""One owner Reply authorizes one immutable plan. Pending work never survives a restart."""
import asyncio
import os
import re
import secrets
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path

GATES = Path('/run/nikita-owner-json')  # panel-owned; Telegram has no write access
TTL = 600
YES = re.compile(r'(?:да(?:[, ]+давай делаем)?|давай делаем|approve)[.!]?', re.I)
STORAGE = {
    'none': 'No host operation.',
    'inspect': 'Inspect only the configured project volume: mount status and free bytes.',
    'ensure': 'Start the fixed project mount unit if unmounted, then check mount status and free bytes.',
}


def epoch(profile, peer):
    if profile not in ('piwep', 'curvelab') or type(peer) is not int or peer >= 0:
        return None
    try:
        value = (GATES / f'task-gate.{profile}.{peer}').read_bytes()
        return value.decode('ascii') if re.fullmatch(b'[a-f0-9]{32}', value) else None
    except OSError:
        return None


def text(value, limit, *, multiline=False):
    if not isinstance(value, str) or not value.strip() or len(value.encode()) > limit:
        raise ValueError('Invalid project task text')
    if any((unicodedata.category(c)[0] == 'C' or c in '\u2028\u2029') and not (multiline and c == '\n') for c in value):
        raise ValueError('Use visible plain text in an approval preview')
    return value


class Declined(ValueError):
    """Safe receipt generated locally, never raw backend stderr."""


@dataclass(frozen=True)
class Plan:
    profile: str
    peer: int
    source: int
    epoch: str
    storage: str
    script: str
    preview: str
    expires: float


class Tasks:
    def __init__(self):
        self.pending = {}  # at most one offered plan per eligible peer
        self.claims = {}   # one-use, root-runner-only callbacks; never returned to the model

    async def propose(self, runtime, ctx, params):
        profile, peer, version = ctx['project_gate']
        source = ctx['image_target']['reply_to']
        if ctx.get('task_offered') or epoch(profile, peer) != version:
            raise ValueError('Proposal expired or already shown in this turn')
        if set(params) - {'summary', 'storage', 'script'} or not isinstance(params.get('storage'), str) or params['storage'] not in STORAGE:
            raise ValueError('Unsupported project plan')
        summary = text(params.get('summary'), 320)
        storage = params['storage']
        script = text(params['script'], 2300, multiline=True) if 'script' in params else ''
        if script.strip().startswith('@') or not script and storage == 'none':
            raise ValueError('Provide a workspace script or a supported storage task; release verbs are not accepted')
        label = 'Room' if profile == 'piwep' else 'CurveLab'
        preview = (f'{label} · Project task\n{summary}\n\nHost: {STORAGE[storage]}'
                   + ('\n\nProject sandbox script (not host root):\n' + script if script else '')
                   + '\n\nOwner: reply directly to this plan with «Да, давай делаем». Valid for 10 minutes, once.')
        plan = Plan(profile, peer, source, version, storage, script, preview, time.monotonic() + TTL)
        ctx['task_offered'] = True
        self.pending.pop(peer, None)
        sent = await runtime.client.send_message(peer, preview, reply_to=source, parse_mode=None, link_preview=False)
        if not sent.out or sent.chat_id != peer or sent.raw_text != preview or epoch(profile, peer) != version:
            raise ValueError('Plan delivery not verified; do not retry automatically')
        self.pending[peer] = (sent.id, plan)
        return {'pending': True, 'executed': False, 'message': sent.id}

    def matching(self, event, owner):
        msg = event.message
        pair = self.pending.get(event.chat_id)
        return bool(owner and pair and event.is_group and not event.out and event.sender_id == owner
                    and not getattr(msg, 'fwd_from', None) and not getattr(msg, 'via_bot_id', None)
                    and not getattr(msg, 'media', None) and not getattr(msg, 'edit_date', None)
                    and msg.reply_to_msg_id == pair[0] and YES.fullmatch((event.raw_text or '').strip()))

    def redeem(self, token):
        plan = self.claims.pop(token, None) if isinstance(token, str) else None
        if not plan or time.monotonic() >= plan.expires or epoch(plan.profile, plan.peer) != plan.epoch:
            raise ValueError('No current confirmed project task')
        # No script, path, service name or shell argument crosses into the host operation.
        return {k: getattr(plan, k) for k in ('profile','peer','epoch','storage')}

    async def confirm(self, runtime, event, enabled):
        if not self.matching(event, runtime.bot.OWNER_ID):
            return False
        peer = event.chat_id
        mid, plan = self.pending.pop(peer)  # before any await: concurrent replies cannot claim twice
        def live():
            return enabled() and time.monotonic() < plan.expires and epoch(plan.profile, peer) == plan.epoch
        lines = []
        try:
            original = await event.get_reply_message()
            if not (live() and original and original.out and original.id == mid and original.chat_id == peer
                    and not original.edit_date and original.raw_text == plan.preview):
                raise Declined('Plan changed, expired, or disabled. Nothing started; request a new plan.')
            if plan.storage != 'none':
                token = secrets.token_hex(32)
                self.claims[token] = plan
                try:
                    info = await runtime.project_request({'approved_project_storage':token}, timeout=45)
                finally:
                    self.claims.pop(token, None)
                if type(info.get('mounted')) is not bool:
                    raise ValueError('Storage result not confirmed; no retry.')
                lines.append(f"Project volume: {'mounted' if info['mounted'] else 'not mounted'}.")
                if type(info.get('freeBytes')) is int:
                    lines.append(f"Free: {info['freeBytes']} bytes.")
                if not info['mounted'] and plan.script:
                    raise Declined('The project script was not started: its volume is not mounted.')
            if plan.script:
                if not live():
                    raise Declined('Permission ended; the project script was not started.')
                result = await runtime.project_command(plan.script, self_dev=plan.profile == 'piwep')
                if type(result.get('exit')) is not int:
                    raise ValueError('Script result not confirmed; no retry.')
                lines.append(f"Project script exit: {result['exit']}.")
                # Project output can contain private data/control text; do not echo it into the group.
            receipt = ' '.join(lines)
        except Declined as exc:
            receipt = ' '.join([*lines, str(exc)])
        except (OSError, ValueError, asyncio.TimeoutError):
            receipt = ' '.join([*lines, 'Task incomplete or unconfirmed. No automatic retry; check current project state.'])
        await runtime.client.send_message(peer, receipt, reply_to=event.id, parse_mode=None, link_preview=False)
        return True
