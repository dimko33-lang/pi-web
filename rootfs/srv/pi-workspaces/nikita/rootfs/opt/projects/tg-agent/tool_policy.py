"""One capability manifest for Pi registration, invocation and broker authorization.

Common capabilities never confer cross-conversation data or administration rights.
Unknown future roles inherit only the common set; existing admission gates still apply.
"""
import json
from pathlib import Path

POLICY = json.loads(Path('/usr/local/lib/pi-tools/policy.json').read_text())


def tools_for_grants(*grants):
    # The shared registry also serves other runtimes. Nikita exposes one native reader.
    return frozenset(tool for grant in grants if grant for tool in POLICY[grant]) - {
        'lightcone_archive', 'debri_archive', 'telegram_read', 'telegram_search', 'telegram_recall',
    }


def telegram_role_grants(role):
    return {
        'owner': ('telegram_operator', 'telegram_access_admin'),
        'channel_owner': ('telegram_operator',),
    }.get(role, ())


def role_for(uid, channel, actor_id, owner_id, public_chat_id, lightcone_id, debri_ids, curvelab_id):
    if not uid:return 'guest'  # An unbound slot is not a peer.
    if not channel:
        return 'owner' if owner_id and uid == owner_id else 'guest'
    if uid in (-curvelab_id, @@LAKE_PEER@@, @@ARRI_PEER@@):  # Project groups never inherit owner tools.
        return 'public_research'
    if uid == -lightcone_id:
        return 'lightcone'
    if uid in tuple(-value for value in debri_ids):
        return 'debri'
    # Administration is never inherited by a newly authorized group.
    if uid == -public_chat_id and owner_id and actor_id == owner_id:
        return 'channel_owner'
    return 'channel' if uid == -public_chat_id else 'guest'
