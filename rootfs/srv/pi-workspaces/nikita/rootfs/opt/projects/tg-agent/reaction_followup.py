"""One optional, same-chat follow-up to an attributable Telegram 👎."""
import logging
import time

from telethon import events, functions, types, utils

log = logging.getLogger('nikita')
REPLY_TEXT = 'Позвольте возмутиться: я же старалась. 🙂'


def _thumbs_down(reaction):
    return isinstance(reaction, types.ReactionEmoji) and reaction.emoticon == '👎'


def _unread_thumb(reactions, account_id):
    """The user-account update is a snapshot, not an actor + add/remove event.

    Use the uniquely newest, unread, named reaction; counts alone prove nothing.
    Be conservative about partial snapshots and snapshots containing our own vote.
    """
    if (not reactions or reactions.min or reactions.reactions_as_tags
            or not reactions.recent_reactions
            or any(r.chosen_order is not None for r in reactions.results)
            or not any(r.count > 0 and _thumbs_down(r.reaction) for r in reactions.results)):
        return None
    recent = reactions.recent_reactions
    if any(r.date is None for r in recent):
        return None
    latest = max(recent, key=lambda r: r.date)
    if (not latest.unread or latest.my or not _thumbs_down(latest.reaction)
            or not isinstance(latest.peer_id, types.PeerUser)
            or latest.peer_id.user_id <= 0 or latest.peer_id.user_id == account_id
            or sum(r.date == latest.date for r in recent) != 1):
        return None
    # Do not wake up an old unread reaction on replay or on unrelated changes.
    if not -10 <= time.time() - latest.date.timestamp() <= 60:
        return None
    return latest.peer_id.user_id, latest.date


def _sent_id(result, random_id):
    if isinstance(result, types.UpdateShortSentMessage):
        return result.id
    updates = [result.update] if isinstance(result, types.UpdateShort) else getattr(result, 'updates', ())
    return next((u.id for u in updates if isinstance(u, types.UpdateMessageID)
                 and u.random_id == random_id), None)


class ReactionFollowup:
    def __init__(self, client, account_id, db, allowed):
        self.client, self.account_id, self.db, self.allowed = client, account_id, db, allowed
        with db:
            db.execute('''CREATE TABLE IF NOT EXISTS reaction_followups (
                account INTEGER NOT NULL, chat INTEGER NOT NULL, source INTEGER NOT NULL,
                sent INTEGER, PRIMARY KEY (account, chat, source), UNIQUE (account, chat, sent))''')

    def register(self):
        self.client.add_event_handler(self.handle, events.Raw(types.UpdateMessageReactions))

    async def handle(self, update):
        if (not isinstance(update, types.UpdateMessageReactions) or update.saved_peer_id is not None
                or not isinstance(update.peer, (types.PeerUser, types.PeerChat, types.PeerChannel))):
            return
        chat = utils.get_peer_id(update.peer)
        mid = update.msg_id
        candidate = _unread_thumb(update.reactions, self.account_id)
        if (not candidate or mid <= 0 or chat in (0, self.account_id)
                or (chat > 0 and candidate[0] != chat) or not self.allowed(chat)):
            return
        key = self.account_id, chat, mid
        if self.db.execute('''SELECT 1 FROM reaction_followups WHERE account=? AND chat=?
                              AND (source=? OR sent=?)''', (*key, mid)).fetchone():
            return
        peer = await self.client.get_input_entity(chat)
        if utils.get_peer_id(peer) != chat:
            return
        msg = await self.client.get_messages(peer, ids=mid)
        if (not isinstance(msg, types.Message) or msg.id != mid or msg.peer_id != update.peer
                or not msg.out or msg.fwd_from or msg.saved_peer_id is not None or msg.message == REPLY_TEXT
                or (msg.from_id != types.PeerUser(self.account_id)
                    and not (chat > 0 and msg.from_id is None))
                or _unread_thumb(msg.reactions, self.account_id) != candidate):
            return
        reply = msg.reply_to
        if not isinstance(reply, types.MessageReplyHeader) or reply.reply_to_peer_id not in (None, update.peer):
            reply = None
        parent = reply.reply_to_msg_id if reply else None
        if not self.allowed(chat):  # settings/access may have changed during the reads
            return
        top = update.top_msg_id or (reply.reply_to_top_id if reply else None)
        if not top and reply and reply.forum_topic:
            top = reply.reply_to_msg_id
        request = functions.messages.SendMessageRequest(
            peer=peer, message=REPLY_TEXT, no_webpage=True, silent=True,
            reply_to=types.InputReplyToMessage(mid, top_msg_id=top if top != mid else None),
        )
        # Recheck the child guard in the write itself: an in-flight reply may have
        # received its ID during the fetch. With no ID, a reply to that attempted
        # source is ambiguous, including after an edit or a restart.
        # Commit before sending: no retry after a timeout, cancellation or crash.
        with self.db:
            claimed = self.db.execute('''INSERT INTO reaction_followups (account, chat, source)
                SELECT :account, :chat, :mid WHERE NOT EXISTS (
                    SELECT 1 FROM reaction_followups WHERE account=:account AND chat=:chat
                    AND (sent=:mid OR (source=:parent AND sent IS NULL)))
                ON CONFLICT (account, chat, source) DO NOTHING''',
                dict(account=self.account_id, chat=chat, mid=mid, parent=parent)).rowcount
        if not claimed:
            return
        try:
            # If Telethon retries internally, it serializes this same request/random_id.
            result = await self.client(request)
        except Exception:
            log.exception('Reaction follow-up delivery unconfirmed chat=%s source=%s; not retrying', chat, mid)
            return
        sent = _sent_id(result, request.random_id)
        if sent and sent != mid:
            with self.db:
                self.db.execute('UPDATE reaction_followups SET sent=? WHERE account=? AND chat=? AND source=?',
                                (sent, *key))
        else:
            log.warning('Reaction follow-up returned no message ID chat=%s source=%s; not retrying', chat, mid)
