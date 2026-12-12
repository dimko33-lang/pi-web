import http.server, os, re, secrets, socket, socketserver, time
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

owner_cfg=Path(os.environ['CREDENTIALS_DIRECTORY'],'salon').read_text()
owner_secret=re.search(r'^ "([0-9a-f]{64})" 1;',owner_cfg,re.M)[1]
owner_cookie=f'n33owner={owner_secret}; Path=/nikita/; HttpOnly; Secure; SameSite=Lax'
tickets={}
class Handler(http.server.BaseHTTPRequestHandler):
 def log_message(self,*args): pass
 def do_GET(self):
  global tickets
  now=time.monotonic(); tickets={k:v for k,v in tickets.items() if v>now}
  u=urlsplit(self.path); dest=None; ck=None
  if u.path=='/issue/hub' and len(tickets)<512:
   token=secrets.token_urlsafe(32); tickets[token]=now+30;dest='https://@@SITE_HOST@@/nikita/_enter?t='+token
  elif u.path=='/consume':
   if tickets.pop(parse_qs(u.query).get('t',[''])[0],None):
    dest='/nikita/';ck=owner_cookie
  self.send_response(303 if dest else 403);self.send_header('Cache-Control','no-store');self.send_header('Referrer-Policy','no-referrer');self.send_header('Content-Length','0')
  if dest:self.send_header('Location',dest)
  if ck:self.send_header('Set-Cookie',ck)
  self.end_headers()
s=socketserver.UnixStreamServer('/unused',Handler,bind_and_activate=False);s.socket.close();s.socket=socket.socket(fileno=3);s.serve_forever()
