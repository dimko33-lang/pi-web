"""Native Telegram math replies with bounded, lossless chunks and source-message binding."""
import re
import secrets
import logging

log = logging.getLogger('nikita')


def math_nodes(value):
    if hasattr(value, 'to_dict'):
        value = value.to_dict()
    if isinstance(value, dict):
        return int(value.get('_') in ('TextMath', 'PageBlockMath')) + sum(math_nodes(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return sum(math_nodes(v) for v in value)
    return 0
from telethon.extensions import html as entity_html
from telethon.tl import functions, types

# Prevent answer content from closing the disclosure wrapper or creating controls.
DISCLOSURE_TAG = re.compile(r'<(?=/?(?:details|summary|tg-button(?:-row)?)\b)', re.I)

FENCES = re.compile(r'(```[^\n]*\n.*?```|~~~[^\n]*\n.*?~~~)', re.S)
CODE = re.compile(FENCES.pattern + r'|(`+)[^`\n]*?\2', re.S)
MATH = re.compile(r'\\\(.*?\\\)|\\\[.*?\\\]|(?<!\\)\$\$.*?(?<!\\)\$\$|(?<![\\$])\$[^\n$]+?(?<!\\)\$', re.S)


def _math_markdown(text):
    """Normalize only math outside fenced code, without truncating the source."""
    parts, found, start = [], False, 0
    for code in list(CODE.finditer(text)) + [None]:
        end = code.start() if code is not None else len(text)
        plain = text[start:end]
        found = found or bool(MATH.search(plain))
        plain = re.sub(r'\\\[(.*?)\\\]', lambda m: '\n$$\n' + m[1].strip() + '\n$$\n', plain, flags=re.S)
        plain = re.sub(r'\\\((.*?)\\\)', lambda m: '$' + m[1] + '$', plain, flags=re.S)
        parts.append(plain)
        if code is not None:
            parts.append(code.group())
            start = code.end()
    return ''.join(parts) if found else None


def collapsed_markdown(text):
    """Use native collapsible details around a structured Markdown quotation."""
    markdown = _math_markdown(text)
    if markdown is None:
        markdown = text
    protected = sorted([*CODE.finditer(markdown), *MATH.finditer(markdown)], key=lambda m: m.start())
    chunks, start = [], 0
    for span in protected:
        if span.start() < start:
            continue
        chunks.extend((DISCLOSURE_TAG.sub('&lt;', markdown[start:span.start()]), span.group()))
        start = span.end()
    chunks.append(DISCLOSURE_TAG.sub('&lt;', markdown[start:]))
    quote = '\n'.join('> ' + line if line else '>' for line in ''.join(chunks).split('\n'))
    return '<details><summary>Развернуть ответ</summary>\n\n' + quote + '\n\n</details>'


def article_markdown(text):
    """Keep the existing bounded single-article contract for explicit tools/edits."""
    result = _math_markdown(text)
    if result is not None and not 1 <= len(result) <= 30000:
        raise ValueError('Native article must be 1..30000 characters')
    return result


def article_parts(text, limit=28000, *, force=False):
    """Split native math replies without cutting formulas, fences or UTF-16 characters.

    None means no math, or one indivisible block exceeds the native limit: keep the
    full source in ordinary chat messages rather than lose it or publish elsewhere.
    """
    if limit < 2:
        raise ValueError('Article limit must be at least two UTF-16 units')
    markdown = _math_markdown(text)
    if markdown is None:
        if not force:
            return None
        markdown = text
    protected, pos = [], 0
    for fence in CODE.finditer(markdown):
        protected.extend((match.start(), match.end()) for match in MATH.finditer(markdown, pos, fence.start()))
        protected.append((fence.start(), fence.end()))
        pos = fence.end()
    protected.extend((match.start(), match.end()) for match in MATH.finditer(markdown, pos))
    parts, start, block = [], 0, 0
    while start < len(markdown):
        end, used = start, 0
        while end < len(markdown):
            width = 2 if ord(markdown[end]) > 0xffff else 1
            if used + width > limit:
                break
            used += width
            end += 1
        if end == len(markdown):
            if not markdown[start:end].strip():
                return None
            parts.append(markdown[start:end])
            break
        while block < len(protected) and protected[block][1] <= start:
            block += 1
        for left, right in protected[block:]:
            if left >= end:
                break
            if left < end < right:
                end = left
                break
        if end <= start:
            return None
        # Prefer a paragraph boundary outside protected math/code. Never strip text.
        boundary = markdown.rfind('\n\n', start, end)
        while boundary > start:
            cut = boundary + 2
            if not any(left < cut < right for left, right in protected[block:] if left < cut):
                end = cut
                break
            boundary = markdown.rfind('\n\n', start, boundary)
        if not markdown[start:end].strip():
            return None
        parts.append(markdown[start:end])
        start = end
    return parts


def rich_markdown(rich):
    """Render complete Telegram text blocks; never slice their serialised representation."""
    if rich.part:
        raise ValueError('Telegram returned only a Rich Message preview')

    def link(label, url):
        url = url.replace(' ', '%20').replace('<', '%3C').replace('>', '%3E').replace('\r', '%0D').replace('\n', '%0A')
        return f'[{label}](<{url}>)' if url else label

    def fence(text, minimum=1):
        return '`' * max(minimum, 1 + max((len(m.group()) for m in re.finditer(r'`+', text)), default=0))

    styles = {'TextBold': ('**', '**'), 'TextItalic': ('*', '*'), 'TextStrike': ('~~', '~~'),
              'TextUnderline': ('<u>', '</u>'), 'TextSubscript': ('<sub>', '</sub>'),
              'TextSuperscript': ('<sup>', '</sup>'), 'TextSpoiler': ('||', '||'), 'TextMarked': ('==', '==')}

    def inline(node):
        if node is None or isinstance(node, types.TextEmpty): return ''
        if isinstance(node, str): return node
        if isinstance(node, types.TextMath): return '$' + node.source + '$'
        if isinstance(node, types.TextConcat): return ''.join(map(inline, node.texts))
        if isinstance(node, types.TextCustomEmoji): return node.alt
        if isinstance(node, types.TextImage): return '[Изображение]'
        if isinstance(node, types.TextWithEntities): return entity_html.unparse(node.text, node.entities)
        content = inline(getattr(node, 'text', None))
        if isinstance(node, types.TextFixed):
            marks = fence(content)
            pad = ' ' if content.startswith('`') or content.endswith('`') else ''
            return f'{marks}{pad}{content}{pad}{marks}'
        if isinstance(node, types.TextUrl): return link(content, node.url)
        if isinstance(node, types.TextEmail): return link(content, 'mailto:' + node.email)
        if isinstance(node, types.TextPhone): return link(content, 'tel:' + node.phone)
        if isinstance(node, types.TextMentionName): return link(content, f'tg://user?id={node.user_id}')
        start, end = styles.get(type(node).__name__, ('', ''))
        return start + content + end if content else ''

    def blocks(items): return '\n\n'.join(map(block, items))

    def caption(node):
        if not node: return ''
        return '\n'.join(filter(None, (inline(getattr(node, 'text', None)), inline(getattr(node, 'credit', None)))))

    def block(node):
        kind = type(node).__name__
        text = inline(getattr(node, 'text', None))
        if kind.startswith('PageBlockHeading') and kind[-1] in '123456': return '#' * int(kind[-1]) + ' ' + text
        if kind in ('PageBlockTitle', 'PageBlockHeader'): return '# ' + text
        if kind in ('PageBlockSubtitle', 'PageBlockSubheader', 'PageBlockKicker'): return '## ' + text
        if kind == 'PageBlockMath': return '$$\n' + node.source + '\n$$'
        if kind == 'PageBlockPreformatted':
            marks = fence(node.text, 3)
            return marks + node.language + '\n' + node.text + '\n' + marks
        if kind in ('PageBlockBlockquote', 'PageBlockBlockquoteBlocks', 'PageBlockPullquote'):
            body = blocks(node.blocks) if hasattr(node, 'blocks') else text
            tail = caption(node.caption) if isinstance(node.caption, types.PageCaption) else inline(node.caption)
            quote = '\n'.join('> ' + line if line else '>' for line in (body + ('\n\n' + tail if tail else '')).split('\n'))
            if getattr(node, 'collapsed', False):
                return '<details><summary>Цитата</summary>\n\n' + quote + '\n\n</details>'
            return quote
        if kind == 'PageBlockDetails':
            state = ' open' if node.open else ''
            return f'<details{state}><summary>{inline(node.title)}</summary>\n\n{blocks(node.blocks)}\n\n</details>'
        if kind in ('PageBlockList', 'PageBlockOrderedList'):
            lines = []
            for i, item in enumerate(node.items, 1):
                mark = (getattr(item, 'num', None) or str(i)).rstrip('.') + '.' if kind == 'PageBlockOrderedList' else '-'
                value = blocks(item.blocks) if hasattr(item, 'blocks') else inline(item.text)
                lines.append(mark + ' ' + value.replace('\n', '\n' + ' ' * (len(mark) + 1)))
            return '\n'.join(lines)
        if kind == 'PageBlockTable':
            title = inline(node.title)
            rows = [[inline(cell.text).replace('|', r'\|').replace('\n', '<br>') for cell in row.cells] for row in node.rows]
            if rows: rows.insert(1, ['---'] * len(rows[0]))
            return '\n'.join(([title] if title else []) + ['| ' + ' | '.join(row) + ' |' for row in rows])
        if kind == 'PageBlockDivider': return '---'
        if kind == 'PageBlockAnchor': return ''
        if kind == 'PageBlockAuthorDate': return inline(node.author)
        if kind == 'PageBlockCover': return block(node.cover)
        if kind == 'PageBlockButtonRow': return ' '.join(map(inline, node.buttons))
        if kind == 'PageBlockRelatedArticles':
            return '\n'.join([inline(node.title), *(link(item.title or item.url, item.url) + (' — ' + item.description if item.description else '') for item in node.articles)])
        if kind in ('PageBlockParagraph', 'PageBlockFooter', 'PageBlockThinking'): return text
        header = f'[{kind.removeprefix("PageBlock")}: нет текстового представления]' if not text else text
        url = getattr(node, 'url', None)
        if url: header = link(header, url)
        nested = getattr(node, 'blocks', getattr(node, 'items', []))
        return '\n\n'.join(filter(None, (header, blocks(nested), caption(getattr(node, 'caption', None)))))

    return blocks(rich.blocks)


def rich_text(value):
    """Readable native article content, not metadata or executable instructions."""
    if hasattr(value, 'to_dict'):
        value = value.to_dict()
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return ''.join(rich_text(v) for v in value)
    if not isinstance(value, dict):
        return ''
    kind = value.get('_', '')
    if kind == 'TextMath':
        return '$' + value.get('source', '') + '$'
    if kind == 'PageBlockMath':
        return '\n$$' + value.get('source', '') + '$$\n'
    if 'texts' in value:
        return rich_text(value['texts'])
    if 'text' in value:
        result = rich_text(value['text'])
        return result + ('\n' if kind.startswith('PageBlock') else '')
    return '\n'.join(rich_text(value[k]) for k in ('blocks', 'items', 'caption', 'title') if k in value)


def message_text(message):
    plain = getattr(message, 'raw_text', None) or getattr(message, 'message', None) or ''
    from circle_transcripts import lookup
    return plain or rich_text(getattr(message, 'rich_message', None)) or lookup(message)


def rich_mentions(value, user_id):
    if hasattr(value, 'to_dict'):
        value = value.to_dict()
    if isinstance(value, dict):
        return (value.get('_') == 'TextMentionName' and value.get('user_id') == user_id) or any(rich_mentions(v, user_id) for v in value.values())
    if isinstance(value, list):
        return any(rich_mentions(v, user_id) for v in value)
    return False


def sent_id(updates):
    for update in getattr(updates, 'updates', []) or []:
        message = getattr(update, 'message', None)
        if message is not None and getattr(message, 'out', False) and getattr(message, 'id', None):
            return message.id
    return None


async def send_article_reply(client, chat_id, reply_id, markdown):
    peer = await client.get_input_entity(chat_id)
    result = await client(functions.messages.SendMessageRequest(
        peer=peer, message='', no_webpage=True, random_id=secrets.randbits(63),
        reply_to=types.InputReplyToMessage(reply_to_msg_id=reply_id),
        rich_message=types.InputRichMessageMarkdown(markdown=markdown)))
    delivered_id = sent_id(result)
    if delivered_id is not None:
        try:
            verified = await client.get_messages(chat_id, ids=delivered_id)
            rich = getattr(verified, 'rich_message', None)
            log.info('Native article read-back sent_id=%s rich=%s math_nodes=%s reply_to=%s', delivered_id, bool(rich), math_nodes(rich), getattr(verified, 'reply_to_msg_id', None))
        except Exception:
            log.warning('Native article submitted sent_id=%s; read-back unavailable, not retrying send', delivered_id)
    return delivered_id


async def edit_article(client, chat_id, message_id, markdown):
    peer = await client.get_input_entity(chat_id)
    await client(functions.messages.EditMessageRequest(
        peer=peer, id=message_id, message='', no_webpage=True,
        rich_message=types.InputRichMessageMarkdown(markdown=markdown)))
    verified = await client.get_messages(chat_id, ids=message_id)
    if not verified or not verified.out or not getattr(verified, 'rich_message', None):
        raise ValueError('Edit not verified as a native Telegram article; do not retry automatically')
    log.info('Native article edit read-back message_id=%s math_nodes=%s reply_to=%s', message_id, math_nodes(verified.rich_message), getattr(verified, 'reply_to_msg_id', None))
    return verified
