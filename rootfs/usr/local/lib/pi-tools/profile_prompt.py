"""One profile instruction builder for Telegram and Web; no transport or account authority."""
import json
import sys


def system_text(profile, fallback='', addressing=''):
    parts = []
    if profile.get('baseOn', True):
        base = profile.get('basePrompt', fallback)
        if base:
            parts.append(base)
    character = profile.get('character', '').strip()
    if profile.get('systemPrompt', True) and character:
        parts.append('Shared character instructions:\n' + character)
    custom = profile.get('customPrompt', '').strip()
    if profile.get('customOn', True) and custom:
        parts.append('Manner instructions. These are required in every reply and take precedence over any default tone:\n' + custom)
    if addressing:
        parts.append(addressing)
    return '\n\n'.join(parts)


def style_text(note):
    return '\n\n[Приписка владельца, не сообщение и не просьба ответить на неё: ' + note + ']' if note else ''


if __name__ == '__main__':
    profile = json.loads(sys.stdin.buffer.read(256 * 1024))
    note = profile.get('tail', '').strip() if profile.get('tailOn') else ''
    print(json.dumps({'system': system_text(profile), 'style': style_text(note)}, ensure_ascii=False))
