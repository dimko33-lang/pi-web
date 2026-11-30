"""Owner-gated Salon projections. No Telegram connection, database writes or exports."""
import http.server, json, socket, socketserver, sqlite3
from pathlib import Path

ROOT = Path('/var/lib/nikita-salon-history')
BINDINGS = Path('/etc/nikita-history-views.json')
SECTIONS = {'individual', 'individual_2', 'guest_dm', 'salon_nikita', 'moisimeiz'}

def rows(section):
    bindings = json.loads(BINDINGS.read_bytes())
    if section in ('individual', 'individual_2', 'guest_dm'):
        prefixes = {k: f'{bindings[k]}-' for k in ('individual', 'individual_2') if bindings.get(k)}
        path = ROOT/'guest_dm/messages.json'
        if not path.exists(): return []
        return [m for m in json.loads(path.read_bytes()) if next((k for k, prefix in prefixes.items() if m['key'].startswith(prefix)), 'guest_dm') == section]
    peer = bindings[section]
    if not peer: return []
    db = Path('/opt/tg-agent/users')/str(abs(int(peer)))/'conversation.sqlite3'
    if not db.exists(): return []
    with sqlite3.connect(db.as_uri()+'?mode=ro', uri=True, timeout=2) as conn:
        # Local dialogue history has sequence numbers, not Telegram timestamps or permalinks.
        return [{'key':f'local-{i}', 'original':{'id':i}, 'text':text} for i,text in conn.execute("SELECT id,text FROM history WHERE role='assistant' ORDER BY id DESC")]

from html import escape
import re
from urllib.parse import urlsplit, parse_qs

PUB = Path('/var/lib/nikita-publications')
SHELL = Path('/var/www/nikita-site/index.html')

def article(headers):
    page = urlsplit(headers['X-Note-Uri'])
    args = parse_qs(page.query, keep_blank_values=True)
    match = re.fullmatch(r'/nikita/(\d{4}-\d{2}-\d{2}/[a-z0-9-]+)/', page.path)
    owner = headers.get('X-Note-Owner') == '1'
    if match and 'a' in args:
        token = headers.get('X-Note-Token', '')
        if args['a'] != [token] or not re.fullmatch('[0-9a-f]{32}', token): raise FileNotFoundError
        source = PUB/'.article-links'/match[1]/(token+'.json')
    elif owner and (match or page.path == '/nikita/'):
        rows = json.loads((PUB/'index.owner.json').read_bytes())
        key = next((r['id'] for r in rows if (r['slug'] == match[1] if match else [r['id']] == args.get('p'))), '')
        if not re.fullmatch('[a-f0-9]{24}', key): raise FileNotFoundError
        source = PUB/(key+'.json')
    else: raise FileNotFoundError
    doc = json.loads(source.read_bytes())
    # Escaped Markdown is lossless (including LaTeX and fenced code), never executable.
    article_html = '<article id="answer" class="message"><h1>'+escape(doc['title'])+'</h1><div style="white-space:pre-wrap">'+escape(doc['body'])+'</div></article>'
    shell = SHELL.read_text().replace('<p id="status" role="status">Loading…</p>', '<p id="status" role="status" hidden></p>')
    return shell.replace('<article id="answer" class="message" hidden></article>', article_html, 1).encode()

class Handler(http.server.BaseHTTPRequestHandler):
    def note(self):
        try: data = article(self.headers)
        except FileNotFoundError: self.send_error(404); return
        except (OSError, ValueError, TypeError, KeyError): self.send_error(503); return
        self.send_response(200); self.send_header('Content-Type','text/html; charset=utf-8'); self.send_header('Content-Length',str(len(data))); self.end_headers()
        if self.command != 'HEAD': self.wfile.write(data)
    def do_HEAD(self):
        if self.headers.get('X-Note-Uri'): self.note()
        else: self.send_error(405)
    def log_message(self,*args): pass
    def do_GET(self):
        if self.headers.get('X-Note-Uri'): self.note(); return
        section = self.path.removeprefix('/')
        if section not in SECTIONS: self.send_error(404); return
        try: data = json.dumps(rows(section),ensure_ascii=False).encode()
        except (OSError, ValueError, sqlite3.Error, KeyError): self.send_error(503); return
        self.send_response(200); self.send_header('Content-Type','application/json'); self.send_header('Cache-Control','private, no-store'); self.send_header('Content-Length',str(len(data))); self.end_headers(); self.wfile.write(data)

if __name__=='__main__':
    server=socketserver.UnixStreamServer('/unused',Handler,bind_and_activate=False); server.socket.close(); server.socket=socket.socket(fileno=3); server.serve_forever()
