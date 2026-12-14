"""Bounded, offline HTML -> plain text. No browser, script execution or URL fetching."""
from html.parser import HTMLParser
import re
import resource
import sys


class Extractor(HTMLParser):
    hidden = {'script', 'style', 'head', 'template', 'noscript', 'svg', 'iframe', 'object', 'form', 'nav'}
    blocks = {'p', 'div', 'ul', 'ol', 'li', 'blockquote', 'pre', 'section', 'article', 'tr', 'hr', 'summary'}
    headings = {'h1', 'h2', 'h3', 'h4', 'h5', 'h6'}

    def __init__(self):
        super().__init__()
        self.out = []
        self.skip = []
        self.pre = False
        self.replies = 0
        self.nodes = 0

    def handle_starttag(self, tag, attrs):
        self.nodes += 1
        if self.nodes > 200000:
            raise ValueError('HTML too complex')
        if tag in self.hidden:
            self.skip.append(tag)
        if self.skip:
            return
        if tag in self.headings:
            self.out.append('\n' + '#' * int(tag[1]) + ' ')
        elif tag in self.blocks or tag == 'br':
            self.out.append('\n')
        if tag == 'pre':
            self.pre = True
        if tag == 'li':
            self.out.append('• ')
        if tag == 'p' and 'who' in (dict(attrs).get('class') or '').split():
            self.replies += 1
            self.out.append(f'[Реплика {self.replies}] ')

    def handle_endtag(self, tag):
        if self.skip:
            if self.skip[-1] == tag:
                self.skip.pop()
            return
        if tag == 'pre':
            self.pre = False
        if tag in self.blocks or tag in self.headings:
            self.out.append('\n')
        elif tag in ('td', 'th'):
            self.out.append('\t')

    def handle_data(self, text):
        if not self.skip:
            self.out.append(text if self.pre else re.sub(r'\s+', ' ', text))

    def text(self):
        if self.skip:
            raise ValueError('Unclosed non-text element')
        lines = (line.rstrip() for line in ''.join(self.out).splitlines())
        return '\n'.join(line for line in lines if line).strip()


if __name__ == '__main__':
    resource.setrlimit(resource.RLIMIT_CPU, (5, 6))
    if sys.platform.startswith('linux'):
        resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    raw = sys.stdin.buffer.read(5000001)
    if len(raw) > 5000000:
        raise ValueError('Too large')
    parser = Extractor()
    parser.feed(raw.decode('utf-8-sig'))
    parser.close()
    sys.stdout.buffer.write(parser.text().encode('utf-8'))
