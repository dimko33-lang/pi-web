"""Bound-account transport from Nika-Test. No client construction, login, or startup side effects.
One account per process. Reuse Frankfurt's turn, storage, broker and delivery implementations.
"""
from contextvars import ContextVar
from pathlib import Path
import json
from telethon import utils
import agent_runtime as ar
import conversation_profiles as profiles


def bindings(account, panel):
    try:
        saved = json.loads((panel/'data/conversation-profiles.json').read_bytes())
    except FileNotFoundError:
        saved = {}
    out = {}
    for key, peer in {**account['initial'], **saved.get('bindings', {})}.items():
        if peer is None:
            continue
        if type(peer) is not int or not peer or peer in out:
            raise ValueError('Invalid peer binding')
        if key in saved.get('profiles', {}):
            out[peer] = key
    for peer in account.get('allowedPrivatePeers', []):
        if type(peer) is not int or peer <= 0:
            raise ValueError('Invalid private peer')
        if 'guest_dm' in saved.get('profiles', {}):
            out.setdefault(peer, 'guest_dm')
    return out


class BoundRuntime(ar.Runtime):
    def __init__(self, bot, client, account, own, boot):
        if bot.OWNER_ID != 0 or type(own) is not int or own <= 0:
            raise ValueError('Bound account cannot inherit Frankfurt owner privileges')
        self.panel = Path(account['data']).parent
        if self.panel != profiles.PANEL or self.panel/'data' != Path(account['data']) or Path(account['state']).resolve() != bot.HERE:
            raise ValueError('Account service paths do not match registry')
        self.account, self.own, self.boot = account, own, boot
        self.peers = bindings(account, self.panel)
        self.peer = ContextVar('bound_peer', default=0)
        self.named = ContextVar('bound_dm_named', default=False)
        profiles.configure_bound_profiles(self.peers)
        # Each service gets its own Python process, never mix these with a legacy listener.
        ar.AUTHORIZED_CHATS = tuple(profiles.CHAT_PROFILES)
        grant = account.get('projectPeers', {}).get('piwep')
        ar.PUBLIC_CHAT_ID = profiles.CHAT_ID = grant if grant and self.peers.get(grant)=='piwep' else 0
        import piweb_recall
        piweb_recall.PI_WEB = ar.PUBLIC_CHAT_ID
        ar.LIGHTCONE_CHAT_ID = ar.DEBRI_CHANNEL_ID = ar.DEBRI_CHAT_ID = ar.LAKE_CHAT_ID = 0
        ar.CURVELAB_CHAT_ID = ar.ARRI_CHAT_ID = ar.SIMEIZ_CHAT_ID = ar.SALON_CHAT_ID = 0
        profiles.SALON_CHAT_ID = profiles.CURVELAB_CHAT_ID = profiles.SIMEIZ_CHAT_ID = 0
        super().__init__(bot, client, bot.State(':memory:'))
        self.catch_up = False

    mention_fallback = None
    poem_voice_peer = None

    def uses_name_formats(self, peer):
        return peer == ar.PUBLIC_CHAT_ID

    def use_profile_voice(self, by_name):
        return True

    def state_key(self, uid):
        peer = self.peer.get()
        if not peer or abs(peer) != uid:
            raise ValueError('No pinned source peer')
        return peer

    @staticmethod
    def receipt_directory(peer):
        return 'dm-'+str(peer) if peer>0 else str(-peer)

    def peer_directory(self, uid):
        return self.receipt_directory(self.state_key(uid))

    def current_key(self, peer):
        key = self.peers.get(peer)
        return key if key and bindings(self.account, self.panel).get(peer)==key else None

    def bridge_allowed(self, ctx):
        peer = -ctx['uid'] if ctx.get('channel') else ctx['uid']
        return bool(self.current_key(peer)) and (peer<0 or self.access.allowed(peer))

    def inspection_dm(self, uid, channel):
        return not channel and self.current_key(self.state_key(uid)) == 'owner_dm'

    def tool_role(self, uid, channel, actor_id):
        return 'channel' if channel and -uid == ar.PUBLIC_CHAT_ID else 'guest'

    def project_runner(self, uid, channel):
        return False  # The source Dim account has no project-runner grant.

    async def dispatch(self, ctx, action, params):
        peer = -ctx['uid'] if ctx.get('channel') else ctx['uid']
        key = self.current_key(peer)
        if not key or not isinstance(params, dict):
            raise ValueError('Inactive conversation')
        profile = profiles.read_profile(key, self.panel)
        if not profile or not profile.get('toolsOn', True):
            raise ValueError('Tools disabled')
        if action in ('telegram_send','telegram_draft','manage_access','restart_assistant'):
            raise ValueError('No administrative grant')
        if action=='telegram_search' and params.get('channel') is not None:
            raise ValueError('Current conversation only')
        if action=='telegram_read':
            ref, msg = self.bot.telegram_ref(params['chat']) if params.get('chat') is not None else (peer,None)
            if ref!=peer or msg is not None: raise ValueError('Current numeric peer only')
            params = dict(params, chat=peer)
        tok = self.peer.set(peer)
        try: return await super().dispatch(ctx,action,params)
        finally: self.peer.reset(tok)

    async def run_agent(self,*args,**kwargs):
        if self.named.get(): kwargs['addressed_candidate'] = True
        return await super().run_agent(*args,**kwargs)

    async def incoming(self, e):
        peer, actor = e.chat_id, e.sender_id
        if peer not in self.peers or e.out or actor in (None,0,self.own): return
        if not (peer==actor and e.is_private if peer>0 else e.is_group): return
        key = self.current_key(peer)
        if not key or int(e.date.timestamp())<self.boot: return
        other = getattr(getattr(e.message,'reply_to',None),'reply_to_peer_id',None)
        if other and utils.get_peer_id(other)!=peer: return
        profile = profiles.read_profile(key,self.panel)
        if not profile or profile['replyMode']=='off':
            ar.trace_voice_gate(e, 'skipped_replies_off' if profile else 'skipped_no_profile')
            return
        named = False
        if peer>0 and profile['replyMode']!='all':
            mode = profile['replyMode']; text = e.raw_text or ''
            if not await self.lightcone_addressed(e,text,allow_reply=mode!='mentions'):
                if mode!='addressed':
                    ar.trace_voice_gate(e, 'skipped_not_addressed')
                    return
                try:names=json.loads((self.panel/'data/addressing.json').read_bytes())['names']
                except FileNotFoundError:names=[]
                named=profiles.name_addressed(text,names)
                if not named:
                    ar.trace_voice_gate(e, 'skipped_not_addressed')
                    return
        tok, name = self.peer.set(peer), self.named.set(named)
        try:
            if peer<0: await self.handle_channel(e)
            else: await self.handle(e)
        finally: self.named.reset(name); self.peer.reset(tok)
