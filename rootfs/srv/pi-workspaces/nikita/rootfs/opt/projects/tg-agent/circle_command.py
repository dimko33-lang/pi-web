"""Admission for explicit circle requests in configured demo groups only."""
import re

_COMMAND = re.compile(r'/circle(?:[ \t\r\n]+(.*))?', re.DOTALL)
# A bare noun in ordinary conversation (a hobby club or a drawing) is not a request.
_WORD = re.compile(r'(?:(?:ника|никита)[,!:—\s]+)?(?:ответь\s+кружком(?:\s*[:,—-]\s*|\s+|$)|кружок\s*:\s*)(.*)', re.I | re.S)


def circle_request(*, peer, demo_peers, text, incoming, is_group, addressable_text=None):
    """Return None for normal routing, '' for usage, otherwise the user's prompt.

    The caller supplies bound numeric Telegram peer IDs, never display names or
    usernames supplied in message text. Admission is independent of sender role;
    ordinary group tool permissions must still apply to the resulting turn.
    """
    if not incoming or not is_group or peer not in demo_peers or not isinstance(text, str):
        return None
    def match_command(body):
        return _COMMAND.fullmatch(body) or _WORD.fullmatch(body.strip())

    # Preserve the original prompt, but don't recognize a pasted quote as a command.
    if addressable_text is not None and addressable_text != text and not match_command(addressable_text):
        return None
    match = match_command(text)
    return (match.group(1) or '').strip() if match else None
