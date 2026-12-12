"""Read an explicitly published article or an existing owner/capability view. No Telegram history."""
import http.server, json, socket, socketserver
from pathlib import Path
from html import escape
import hashlib, re
from urllib.parse import urlsplit, parse_qs

from markdown_it import MarkdownIt

PUB = Path('/var/lib/nikita-publications')
PUBLIC = Path('/etc/pi-web-instance/public-notes.json')
MARKDOWN = MarkdownIt('commonmark', {'html': False}).enable(['table', 'strikethrough']).disable('image')
SHELL = Path('/var/www/nikita-site/index.html')
ORIGIN = 'https://@@SITE_HOST@@'
SLUG = r'\d{4}-\d{2}-\d{2}/[a-z0-9]+(?:-[a-z0-9]+)*'
IDENTITY = r'[0-9a-f]{24}'
TOKEN = r'[0-9a-f]{32}'
HIDDEN = '@@HIDDEN_NOTE@@'  # Already suppressed by the owner reader.
ROBOTS = '  <meta name="robots" content="noindex,nofollow,noarchive">\n'
TEX = re.compile(r'\$\$[\s\S]+?\$\$|\\\[[\s\S]+?\\\]|\$[^\n$]+?\$(?!\$)|\\\([^\n]+?\\\)')


def math_source(state, silent):
    m=TEX.match(state.src,state.pos,state.posMax)
    if not m: return False
    if not silent: state.push('math_source','span',0).content=m[0]
    state.pos=m.end()
    return True


def render_math_source(renderer, tokens, idx, options, env):
    return '<span class="math-source">'+escape(tokens[idx].content)+'</span>'


MARKDOWN.inline.ruler.before('escape','math_source',math_source)
MARKDOWN.add_render_rule('math_source',render_math_source)


def load_json(path, limit):
    if path.is_symlink(): raise FileNotFoundError
    with path.open('rb') as f: content = f.read(limit + 1)
    if len(content) > limit: raise ValueError('Publication exceeds size limit')
    return json.loads(content)


def read_catalog():
    rows = load_json(PUB/'index.owner.json', 8_000_000)
    if not isinstance(rows, list): raise ValueError('Invalid publication index')
    return [r for r in rows if isinstance(r,dict) and isinstance(r.get('id'),str)
            and re.fullmatch(IDENTITY,r['id']) and isinstance(r.get('slug'),str)
            and re.fullmatch(SLUG,r['slug'])]


def public_rows():
    rows = load_json(PUBLIC, 1_000_000)
    if not isinstance(rows, list): raise ValueError('Invalid public manifest')
    ids, slugs = set(), set()
    for r in rows:
        if (not re.fullmatch(IDENTITY,r['id']) or r['id']==HIDDEN
                or not re.fullmatch(SLUG,r['slug']) or not re.fullmatch(r'[0-9a-f]{64}',r['sha256'])
                or r['id'] in ids or r['slug'] in slugs):
            raise ValueError('Invalid public manifest row')
        ids.add(r['id']); slugs.add(r['slug'])
    # The legacy manifest wins. A new publication must have both the writer's
    # index receipt and the matching disposition inside that immutable article.
    try: catalog = read_catalog()
    except (OSError,ValueError,TypeError): catalog = []  # Keep the independent legacy set readable.
    for r in catalog:
        digest=r.get('publicSha256')
        if (r['id']==HIDDEN or r['id'] in ids or r['slug'] in slugs or not isinstance(digest,str)
                or not re.fullmatch(r'[0-9a-f]{64}',digest) or 'share' in r):
            continue
        ids.add(r['id']); slugs.add(r['slug'])
        rows.append(dict(id=r['id'],slug=r['slug'],sha256=digest,automatic=True))
    return rows


def document(row, *, public=False):
    doc=load_json(PUB/(row['id']+'.json'), 4_000_000)
    if not isinstance(doc,dict) or doc.get('id')!=row['id'] or not all(isinstance(doc.get(k),str) for k in ('title','body','created')):
        raise ValueError('Invalid article')
    if public:
        digest=hashlib.sha256(json.dumps(doc,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        if digest!=row['sha256'] or (row.get('automatic') and doc.get('publicSlug')!=row['slug']):
            raise FileNotFoundError
    return doc


def public_catalog(rows):
    visible=[]
    for row in rows:
        try: doc=document(row,public=True)
        except (FileNotFoundError,ValueError): continue
        visible.append({**{k: doc[k] for k in ('id','title','created')},'slug':row['slug']})
    return sorted(visible,key=lambda r:r['created'],reverse=True)


def uri(row):
    return '/nikita/'+row['slug']+'/'


def shell():
    return SHELL.read_text().replace('Loading…</p>', '</p>').replace(
        'id="status" role="status">','id="status" role="status" hidden>')


def article_html(doc, *, canonical=None):
    html = shell().replace('<title>nikita</title>', '<title>'+escape(doc['title'])+' — nikita</title>', 1)
    if canonical:
        source_url='/nikita/data/'+doc['id']+'.json'
        links=('<link rel="canonical" href="'+escape(canonical,quote=True)+'">\n'
               '<link rel="alternate" type="application/json" title="Original Markdown" href="'+source_url+'">\n')
        html = html.replace(ROBOTS, '').replace('</head>',links+'</head>',1)
        # Preserve formula source (including backslashes) in the no-JS document.
        # Rich client rendering starts from the original Markdown, not reparsed HTML.
        rendered=MARKDOWN.render(doc['body'])
        if not re.match(r'^\s*#{1,6}\s',doc['body']):
            rendered='<h1>'+escape(doc['title'])+'</h1>'+rendered
        rendered += '<template id="note-source"><span>'+escape(doc['title'])+'</span><span>'+escape(doc['body'])+'</span></template>'
        rendered += '<p id="note-original"><a href="'+source_url+'">Исходный Markdown и данные графиков (JSON)</a></p>'
    else:
        rendered='<h1>'+escape(doc['title'])+'</h1><div style="white-space:pre-wrap">'+escape(doc['body'])+'</div>'
    return html.replace('<article id="answer" class="message" hidden></article>',
        '<article id="answer" class="message">'+rendered+'</article>',1).encode()


def catalog_html(rows):
    html=shell().replace(ROBOTS,'').replace('<section id="list" hidden><ul id="publications"></ul></section>',
        '<section id="list"><ul id="publications">'+''.join(
          '<li><a href="'+escape(uri(row),quote=True)+'">'+escape(str(row.get('title','')))+'</a></li>' for row in rows)+
        '</ul></section>',1)
    return html.encode()


def response(headers):
    raw=headers.get('X-Note-Uri','')
    page=urlsplit(raw)
    if page.scheme or page.netloc or not page.path.startswith('/nikita/') or len(raw)>2048:
        raise FileNotFoundError
    query=parse_qs(page.query,keep_blank_values=True,max_num_fields=16)
    owner=headers.get('X-Note-Owner')=='1'
    scope=headers.get('X-Note-Scope','')
    index=page.path in ('/nikita/','/nikita/index.html')
    match=re.fullmatch('/nikita/('+SLUG+')/?',page.path)
    data=re.fullmatch('/nikita/data/('+IDENTITY+r')\.json',page.path)
    field, value = None, None
    if match: field,value='slug',match[1]
    elif data: field,value='id',data[1]
    elif index and 'p' in query:
        if len(query['p'])!=1 or not re.fullmatch(IDENTITY,query['p'][0]): raise FileNotFoundError
        field,value='id',query['p'][0]
    rows=public_rows()
    if not field:
        if scope=='panel' or 'a' in query: raise FileNotFoundError
        if scope=='alias' and index: return 301,'Location',ORIGIN+'/nikita/',True
        if index: return 200,'text/html; charset=utf-8',catalog_html(public_catalog(rows)),True
        if page.path=='/nikita/data/index.json':
            return 200,'application/json; charset=utf-8',json.dumps(public_catalog(rows),ensure_ascii=False).encode(),True
        raise FileNotFoundError
    key=next((r for r in rows if r[field]==value),None)
    if key:
        doc=document(key,public=True)
        if data and scope: return 301,'Location',ORIGIN+page.path,True
        if not data and (scope or page.path!=uri(key) or page.query): return 301,'Location',ORIGIN+uri(key),True
        if data:
            return 200,'application/json; charset=utf-8',json.dumps({k:doc[k] for k in ('id','title','created','body')},ensure_ascii=False).encode(),True
        return 200,'text/html; charset=utf-8',article_html(doc,canonical=ORIGIN+uri(key)),True
    if scope: raise FileNotFoundError  # Alias origins never grant private access.
    if not owner:
        token=headers.get('X-Note-Token','')
        if not match or query.get('a')!=[token] or not re.fullmatch(TOKEN,token): raise FileNotFoundError
        linked=PUB/'.article-links'/match[1]/(token+'.json')
        if linked.is_symlink(): raise FileNotFoundError
        doc=load_json(linked,4_000_000)
    elif data:
        doc=document({'id':value})
    else:
        key=next((r for r in read_catalog() if r[field]==value),None)
        if not key: raise FileNotFoundError
        doc=document(key)
    if data: return 200,'application/json; charset=utf-8',json.dumps(doc,ensure_ascii=False).encode(),False
    return 200,'text/html; charset=utf-8',article_html(doc),False


class Handler(http.server.BaseHTTPRequestHandler):
    def note(self):
        try: status, mime, body, public = response(self.headers)
        except FileNotFoundError: self.send_error(404); return
        except (OSError,ValueError,TypeError,KeyError): self.send_error(503); return
        self.send_response(status)
        if public: self.send_header('X-Note-Public','1')
        if mime=='Location':
            self.send_header('Location',body); self.send_header('Content-Length','0'); self.end_headers(); return
        self.send_header('Content-Type',mime); self.send_header('Content-Length',str(len(body))); self.end_headers()
        if self.command!='HEAD': self.wfile.write(body)
    def do_HEAD(self): self.note()
    def do_GET(self): self.note()
    def log_message(self,*args): pass


if __name__=='__main__':
    server=socketserver.UnixStreamServer('/unused',Handler,bind_and_activate=False)
    server.socket.close(); server.socket=socket.socket(fileno=3); server.serve_forever()
