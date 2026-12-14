"""Priority controls for genuine Telegram owner messages, never model/tool input.

A room has one serial turn, but may have many waiters and two delivery paths
(push and polling). Fence by Telegram message ID, not by cancelling the lock's
waiters. Only the explicit owner-DM 'везде' scope crosses peer boundaries.
"""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
import logging

import curve_memory
import telegram_quote as tq
from name_addressing import address_text
from room_access import genuine_profile_event

log = logging.getLogger('nikita')
STATE = 'telegram_owner_controls_v1'


@dataclass
class Turn:
    mid: int
    actor: int
    topic: int | None
    task: asyncio.Task
    ctx: dict | None = None
    stopping: bool = False
    preparing: dict | None = None  # verified text-source metadata, never dialogue or bearer tokens

    @property
    def job(self):
        ctx = self.ctx or {}
        job = ctx.get('reading') or ctx.get('curve_task')
        return job if job and job.store.live.get(job.key) is job else None

    def interrupt(self, action):
        # Do not cancel a journal's parent mid-finally. Task.stop cancels the
        # child, seals unsafe operations and flushes its original checkpoint.
        job = self.job
        if action == 'stop': self.preparing = None
        if self.ctx:
            self.ctx['image_cancel'].set()
        if job:
            job.stop(action)
        elif not self.stopping:
            self.task.cancel()
        self.stopping = True
        if action == 'pause' and job and job.reason == 'pause' and not job.data['blocked']:
            return dict(id=job.id, scope=job.key, actor=self.actor, topic=self.topic)
        if action == 'pause' and self.ctx is None:
            return self.preparing


def command(event, owner, aliases=()):
    if not owner or type(event.sender_id) is not int or event.sender_id != owner:
        return None
    msg = event.message
    private = event.chat_id == owner and event.is_private
    if not (private or (event.chat_id < 0 and event.is_group)):
        return None
    if (not genuine_profile_event(event) or msg.id != event.id or msg.sender_id != owner
            or msg.chat_id != event.chat_id or getattr(msg, 'media', None)
            or getattr(msg, 'noforwards', False)):
        return None
    text = (msg.raw_text or '').strip()
    if not text or len(text) > 160 or len(text.splitlines()) != 1 or address_text(msg).text.strip() != text:
        return None
    words = ' '.join(text.casefold().split()).rstrip(curve_memory.TASK_PUNCT)
    everywhere = private and words.endswith(' везде')
    if everywhere:
        words = words[:-len(' везде')]
    parsed = curve_memory.command(words, aliases)
    if not parsed and words in ('стоп', 'пауза', 'продолжай'):
        parsed = (curve_memory.TASK_WORDS[words], None)
    if not parsed:
        return None
    action, ident = parsed
    if action not in ('stop', 'pause', 'resume', 'status') or (everywhere and ident):
        return None
    return action, ident, everywhere


class OwnerControl:
    def __init__(self, state, lightcone_peer):
        self.state = state
        self.lightcone_peer = lightcone_peer
        self.rules = state.get(STATE) or {}
        self.active = {}  # signed peer -> actual Telegram turn, including pre-Pi work
        self.waiting = {}  # (peer, source) -> gate for the one already-admitted handler
        self.held = set()
        self.frozen = set()
        self.released = {}  # identity of the original event, not a bypass for a poll duplicate

    def wake_head(self, peer):
        # Only the oldest waiter may compete for the room lock. Waking every
        # handler together could let a later message pass a parked earlier one.
        if peer not in self.frozen:
            for (chat, _), gate in self.waiting.items():
                if chat == peer:
                    gate.set()
                    break

    @asynccontextmanager
    async def serial(self, event, lock, *, parkable):
        """Keep existing waiters, not copies of Telegram messages. Never wait for
        resume while holding the room lock, a model slot or the typing indicator.
        """
        key = event.chat_id, event.id
        if not parkable:
            async with lock:
                yield False
            return
        if key in self.waiting:
            yield None  # same-connection poll racing a push
            return
        gate = self.waiting[key] = asyncio.Event()
        self.wake_head(event.chat_id)
        try:
            while True:
                await gate.wait()
                await lock.acquire()
                if gate.is_set(): break
                lock.release()  # pause arrived while waiting for the lock
            try:
                self.waiting.pop(key)
                parked = key in self.held
                if parked:
                    self.held.remove(key)
                    self.released[id(event)] = event.chat_id
                yield parked
            finally:
                self.released.pop(id(event), None)
                lock.release()
        finally:
            if self.waiting.get(key) is gate:
                self.waiting.pop(key)
                self.held.discard(key)
            self.wake_head(event.chat_id)

    def hold_queue(self, peer):
        self.frozen.add(peer)
        for key, gate in self.waiting.items():
            if key[0] == peer:
                self.held.add(key)
                gate.clear()

    def release_queue(self, peer, *, discard=False):
        if not discard and self.paused(peer): return
        if peer is None: self.frozen.clear()
        else: self.frozen.discard(peer)
        if not discard:
            self.wake_head(peer)
            return
        for key, gate in self.waiting.items():
            if peer is None or key[0] == peer:
                self.held.discard(key)
                gate.set()
        for k, chat in list(self.released.items()):
            if peer is None or chat == peer: self.released.pop(k)

    def begin(self, event, topic, actor=None):
        task = asyncio.current_task()
        self.active[event.chat_id] = Turn(event.id, actor or event.sender_id, topic, task)
        return task

    def paused(self, peer):
        return bool(self.rules.get(str(peer), {}).get('paused') or self.rules.get('all', {}).get('paused'))

    def before_global_fence(self, event):
        # Telegram channel IDs are not comparable across peers. Use the
        # server timestamp (one-second resolution) only for a global fence.
        rule = self.rules.get('all')
        if not rule:
            return False
        if event.chat_id == rule['owner']:
            return event.id <= rule['mid']
        return event.message.date.timestamp() <= rule['through']

    def blocked(self, event):
        local = self.rules.get(str(event.chat_id), {})
        return (self.paused(event.chat_id) or self.before_global_fence(event)
                or (event.id <= local.get('through', 0) and id(event) not in self.released))

    def current_resume(self, event):
        local = self.rules.get(str(event.chat_id), {})
        return (local.get('resume_mid', local.get('through')) == event.id and not self.paused(event.chat_id)
                and not self.before_global_fence(event))

    def keep_retry(self, event, ref):
        # A failed read-only turn must not re-pause the room or replace a newer stop.
        if self.current_resume(event):
            self.rules[str(event.chat_id)]['checkpoint'] = ref
            self.state.set(STATE, self.rules)

    async def apply(self, runtime, event, parsed):
        """No await before the dedup claim, queue fence and cancellation signal.

        None: use the existing personal command path. Empty string: silent.
        A checkpoint reference is consumed exclusively by the read-only resume path.
        """
        action, ident, everywhere = parsed
        peer = event.chat_id
        local = self.rules.get(str(peer), {})
        global_rule = self.rules.get('all', {})
        if event.id <= local.get('resume_mid', local.get('through', 0)) or self.before_global_fence(event):
            return ''
        if global_rule.get('paused') and not everywhere:
            if peer > 0 and not runtime.state(peer).seen(event.id):
                return 'Общая пауза. Напиши «Никита, продолжай везде».'
            return ''
        turn = self.active.get(peer)
        job = turn.job if turn else None
        saved = local.get('checkpoint')
        if turn and not turn.stopping and action in ('stop', 'pause'):
            saved = None  # a stale retry ID must never select an unrelated active turn
        retry = action == 'resume' and not everywhere and not local.get('paused')
        parent = tq.parent_id(event.message) if retry and peer < 0 else None
        by_reply = parent is not None and parent != runtime.task_topic(event.message)
        if not by_reply and ident and ident not in (job.id if job else None, (saved or {}).get('id')):
            return None  # an explicit number must never fall back to a different person's work
        if retry and not (saved or by_reply):
            return None
        if action == 'status' and not everywhere and not (turn or saved or local.get('paused')):
            return None
        if runtime.state(abs(peer)).seen(event.id):
            return ''
        if action == 'status':
            if everywhere:
                return 'Общая пауза.' if global_rule.get('paused') else f'Активных запросов в Telegram: {len(self.active)}.'
            if local.get('paused'):
                return 'Чат на паузе. Продолжить: «Продолжай». Отменить оставшиеся вопросы: «Стоп».'
            if saved and not turn:
                return 'Задача прервалась без ответа. Чтобы повторить, напиши «Продолжай».'
            task_id = f' · задача {job.id}' if job else ''
            return 'Останавливаюсь.' if turn.stopping else f'В работе запрос №{turn.mid}{task_id}.'
        if action == 'resume' and everywhere and not global_rule.get('paused'):
            return 'Общей паузы нет.'
        if retry:
            if turn:
                return 'Сейчас уже идёт работа. Дождись её завершения или напиши «Стоп».'
            if by_reply:
                saved = await runtime.reply_checkpoint(event, ident)
                if self.blocked(event) or self.rules.get(str(peer), {}) != local or peer in self.active:
                    return ''
                if not saved:
                    return 'Не нашла прерванной задачи для этого сообщения. Ответь на исходный вопрос или задай его заново.'
        if action == 'resume' and not everywhere and saved and saved['topic'] != runtime.task_topic(event.message):
            return 'Продолжи в той теме, где была поставлена задача.'
        if everywhere:
            self.rules['all'] = dict(owner=peer, mid=event.id, through=event.message.date.timestamp(),
                                     paused=action == 'pause')
        elif retry:
            # Explicit retry does not discard other incoming messages or move the queue fence.
            self.rules[str(peer)] = dict(through=local.get('through', 0), paused=False, resume_mid=event.id)
        else:
            self.rules[str(peer)] = dict(through=event.id, paused=action == 'pause')
        self.state.set(STATE, self.rules)
        log.info('Owner Telegram control chat=%s source_id=%s action=%s all=%s', peer, event.id, action, everywhere)
        if action == 'resume':
            if everywhere:
                return 'Общая пауза снята. Старые запросы не повторяю. Отдельные паузы в чатах сохранены.'
            return saved or ('Пауза снята. Перехожу к ожидающим вопросам.'
                             if any(chat == peer for chat, _ in self.held) else 'Пауза снята. Жду новых запросов.')

        if not everywhere and action == 'pause':
            self.hold_queue(peer)
        else:
            self.release_queue(None if everywhere else peer, discard=True)
        targets = list(self.active.items()) if everywhere else [(peer, turn)]
        for target, current in targets:
            if not current or (not everywhere and action == 'stop' and current.mid > event.id):
                continue
            if target == self.lightcone_peer and getattr(runtime, 'lc_queue', None):
                runtime.lc_queue.forget(current.mid)
            ref = current.interrupt(action)
            if not everywhere and ref:
                saved = ref
        if everywhere:
            if action == 'pause':
                return 'Telegram на паузе. Возобновить приём новых запросов: «Никита, продолжай везде».'
            return 'Останавливаю текущие запросы во всех чатах Telegram. Старую очередь не продолжу.'
        if action == 'pause':
            if saved:
                self.rules[str(peer)]['checkpoint'] = saved
                self.state.set(STATE, self.rules)
            count = sum(chat == peer for chat, _ in self.held)
            status = 'Текущий вопрос на паузе.' if saved else 'Чат на паузе.'
            if turn and not saved:
                status += ' Текущий запрос нельзя безопасно возобновить.'
            if count: status += f' Ждут ответа: {count}.'
            return status + ' Снять паузу: «Продолжай».'
        if saved and saved.get('id') and not job:
            # Exact reference only; never choose an arbitrary paused task by author.
            await runtime.curve_tasks.control(saved['scope'], 'stop', saved['id'])
        return 'Останавливаю работу в этом чате. Очередь сброшена. Уже сделанное не отменяется.'
