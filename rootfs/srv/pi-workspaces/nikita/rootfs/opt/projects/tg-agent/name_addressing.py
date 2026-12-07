"""Conservative Telegram address candidates, not a decision to answer."""
from dataclasses import dataclass
import re
import unicodedata

from telethon import types
from telethon.helpers import add_surrogate, del_surrogate

_NAME_FORMATS = {
    'никита': 'profile', 'никит': 'profile', 'никитка': 'profile', 'никитушка': 'profile',
    'ника': 'voice', 'ники': 'circle',
}

_HIDDEN = '\ufffc'  # not whitespace: masking must not create a new sentence start
_LITERAL = re.compile(
    r'^[ \t]{0,3}>[^\n]*'                      # pasted Markdown quote
    r'|(`{3,}|~{3,})[\s\S]*?(?:\1|\Z)'    # fenced code, even if unclosed
    r'|`[^`\n]*`|«[^»]*»|„[^“]*“|“[^”]*”|‘[^’]*’|"[^"]*"'
    r"|(?<!\w)'[^'\n]*'(?!\w)"
    r'|(?:\bhttps?://|\b(?:t|telegram)\.me/)[^\s<>«»"\'`]+', re.M | re.I,
)
_HIDDEN_ENTITIES = (types.MessageEntityBlockquote, types.MessageEntityCode, types.MessageEntityPre,
                    types.MessageEntityUrl, types.MessageEntityTextUrl, types.MessageEntityEmail)
_MENTION_NAMES = (types.MessageEntityMentionName, types.InputMessageEntityMentionName)
_RICH_ENTITIES = {t.__name__: t for t in (*_HIDDEN_ENTITIES, types.MessageEntityMentionName)}
_HIDDEN_RICH = frozenset(('PageBlockBlockquote', 'PageBlockBlockquoteBlocks', 'PageBlockPullquote',
                          'PageBlockPreformatted', 'PageBlockMath', 'TextFixed', 'TextMath',
                          'TextUrl', 'TextAutoUrl', 'TextEmail', 'TextAutoEmail'))


@dataclass(frozen=True)
class AddressText:
    text: str = ''
    user_ids: frozenset[int] = frozenset()

    def mentions(self, user_id, username):
        return user_id in self.user_ids or bool(username and re.search(
            r'(?<![\w@])@' + re.escape(username) + r'(?!\w)', self.text, re.I))


def _hide(text):
    # Keep line boundaries even if a Telegram blockquote entity includes its final newline.
    return '\n'.join(_HIDDEN * len(line) for line in text.split('\n'))


def _plain_address_text(text, entities=(), *, named_title=None):
    # Entity offsets are UTF-16 code units, including astral emoji before the entity.
    text = add_surrogate(text)
    chars = list(text)
    for e in entities:
        if isinstance(e, _HIDDEN_ENTITIES):
            end = e.offset + e.length
            chars[e.offset:end] = _hide(text[e.offset:end])
    def hide_literal(m):
        value = m[0]
        # A caller may allow one fixed title in typographic quotes, not an instruction.
        if (named_title and value[0]+value[-1] in ('«»', '""', '“”', '„“')
                and value[1:-1].casefold() == named_title.casefold()):
            return value
        return _hide(value)
    text = _LITERAL.sub(hide_literal, ''.join(chars))
    chars = list(text)
    ids = set()
    for e in entities:
        if isinstance(e, _MENTION_NAMES):
            end = e.offset + e.length
            span = text[e.offset:end]
            user_id = getattr(e.user_id, 'user_id', e.user_id)
            if span and _HIDDEN not in span and type(user_id) is int:
                ids.add(user_id)
            # A linked display name is not an ordinary, untagged vocative.
            chars[e.offset:end] = _hide(span)
    return AddressText(del_surrogate(''.join(chars)), frozenset(ids))


def _rich_runs(node):
    """Project rich content into plain runs with local UTF-16 mention offsets."""
    if isinstance(node, (tuple, list)):
        for child in node:
            yield from _rich_runs(child)
        return
    if isinstance(node, str):
        yield node, ()
        return
    if hasattr(node, 'to_dict'):
        node = node.to_dict()
    if not isinstance(node, dict):
        return
    kind = node.get('_', '')
    if kind in _HIDDEN_RICH:
        yield _HIDDEN + ('\n' if kind.startswith('PageBlock') else ''), ()
        return
    if kind == 'TextMentionName':
        # Retain the target, but the display label itself is never an alias.
        yield '\u2063', (types.MessageEntityMentionName(0, 1, node['user_id']),)
        return
    if kind == 'TextWithEntities':
        # The parent to_dict() converted the entities to dictionaries as well.
        entities = tuple(_RICH_ENTITIES[e['_']](**{k: v for k, v in e.items() if k != '_'})
                         for e in node.get('entities', ()) if e.get('_') in _RICH_ENTITIES)
        yield node.get('text', ''), entities
        return
    if 'texts' in node or 'text' in node:
        yield from _rich_runs(node.get('texts', node.get('text')))
        if kind.startswith('PageBlock'):
            yield '\n', ()
        return
    for k in ('blocks', 'items', 'caption', 'title'):
        if k in node:
            yield from _rich_runs(node[k])
            yield '\n', ()


def _rich_address_text(rich):
    runs, entities, offset = [], [], 0
    for text, local in _rich_runs(rich):
        runs.append(text)
        for e in local:
            e.offset += offset  # local entities are synthesized from the rich projection
            entities.append(e)
        offset += len(add_surrogate(text))
    return _plain_address_text(''.join(runs), entities)


def address_text(message, *, named_title=None):
    """Only the current author's addressable text; never Reply/forward context."""
    if getattr(message, 'fwd_from', None):
        return AddressText()
    plain = getattr(message, 'raw_text', None) or getattr(message, 'message', None) or ''
    rich = _rich_address_text(getattr(message, 'rich_message', None))
    if plain:
        surface = _plain_address_text(plain, getattr(message, 'entities', None) or (), named_title=named_title)
        return AddressText(surface.text, surface.user_ids | rich.user_ids)
    return rich


# Recognize vocative boundaries instead of arbitrary whole words. Use a short
# list of cues for chat spelling without commas, not a Russian grammar parser.
_CALL_PREFIX = re.compile(r'(?:^|[.!?…\n])\s*(?:[👋🙋]\ufe0f?\s*)?'
                          r'(?:(?:а|о|эй|ну|слушай|привет|здравствуй|дорогой|дорогая)\s+)*$')
_LEFT_SEPARATOR = re.compile(r'(?:[,—–]|\s-)\s*$')
_RIGHT_SEPARATOR = re.compile(r'^[^\S\n]*(?:[,.;!?…\n]|$)')
_COLON_DASH = re.compile(r'^\s*[:—–-]\s*')
_DIRECT_START = re.compile(r'^\s*(?:а\s+)?(?:ты|тебе|тебя|тобой|твой|вы|вам|вас|'
                           r'как\s+(?:ты|вы|тебе|вам|думаешь|думаете|дела)|что\s+(?:думаешь|думаете|скажешь|скажете|ты|вы)|'
                           r'можешь|можете|скажи|скажите|'
                           r'подскажи|ответь|расскажи|посмотри|помоги|объясни|проверь|привет|здравствуй|'
                           r'спасибо|можно\s+(?:вопрос|спросить))\b(?!-)')
_DIRECT_END = re.compile(r'\b(?:думаешь|считаешь|скажешь|можешь|поможешь|думаете|скажете|спасибо)\s+$')
_RELATIVE = re.compile(r'^\s*,\s*котор(?:ый|ая|ое|ые|ого|ой|ому|ым|ых|ыми|ую)\b')


def _vocative(left, right):
    if _RELATIVE.match(right):
        return False
    cue = _DIRECT_START.match(right)
    if _CALL_PREFIX.search(left):
        dash = _COLON_DASH.match(right)
        if dash:
            right = right[dash.end():]
            return not right or bool(_DIRECT_START.match(right))
        return bool(_RIGHT_SEPARATOR.match(right) or cue)
    if _LEFT_SEPARATOR.search(left):
        return bool(_RIGHT_SEPARATOR.match(right) or _COLON_DASH.match(right) or cue)
    return bool(_DIRECT_END.search(left) and _RIGHT_SEPARATOR.match(right))


@dataclass(frozen=True)
class NameAddress:
    candidate: bool = False
    format: str | None = None


def name_address(text, names=(), *, name_formats=True):
    """Match configured aliases and built-ins without mistaking inflection for a mode.

    No mode override for conflicting delivery names. Ambiguous vocatives (e.g.
    self-introductions or lists) still need the contextual model check.
    """
    def normalize(value):
        return unicodedata.normalize('NFC', value).casefold()

    text = normalize(text)
    formats = _NAME_FORMATS if name_formats else {}
    # An @handle is a Telegram identity check, never a configurable vocative.
    aliases = formats.keys() | {normalize(name.strip()) for name in names if name.strip() and '@' not in name}
    matches = set()
    for alias in aliases:
        for hit in re.finditer(r'(?<![\w@#/-])' + re.escape(alias) + r'(?![\w/]|-\w)', text):
            if _vocative(text[:hit.start()], text[hit.end():]):
                matches.add(formats.get(alias))
    return NameAddress(bool(matches), next(iter(matches)) if len(matches) == 1 else None)
