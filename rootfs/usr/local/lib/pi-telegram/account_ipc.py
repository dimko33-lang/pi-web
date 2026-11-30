"""Account service bootstrap and browser-only history IPC. No polling or login."""
import asyncio
from contextlib import closing
import json, os, pwd, socket, sqlite3, struct
from pathlib import Path


def service_config(key, registry, credential_dir):
    accounts=json.loads(registry.read_bytes())
    matches=[a for a in accounts if a['key']==key]
    if len(matches)!=1: raise ValueError('Unknown or ambiguous service account')
    a=matches[0]; root=Path(a['state']).resolve(); panel=Path(a['data']).parent
    if (pwd.getpwuid(os.getuid()).pw_name!=a['user'] or Path.cwd().resolve()!=root
        or Path(os.environ['PI_TG_STATE']).resolve()!=root or Path(os.environ['PI_TG_PANEL']).resolve()!=panel.resolve()
        or Path(os.environ['HOME']).resolve()!=(root/'home').resolve()):
        raise ValueError('Service identity or account paths do not match registry')
    ident=json.loads((credential_dir/'account').read_bytes())['account_id']
    if type(ident) is not int or ident<=0: raise ValueError('Missing enrolled identity')
    return a,ident


async def verify_session(client, expected):
    if not await client.is_user_authorized(): raise ValueError('Unenrolled Telegram session')
    me=await client.get_me()
    if not me or me.bot or me.id!=expected: raise ValueError('Telegram identity mismatch')
    return me


def inherited_socket():
    if int(os.environ.get('LISTEN_PID',0))!=os.getpid() or os.environ.get('LISTEN_FDS')!='1':
        raise ValueError('Expected one service-owned history socket')
    sock=socket.socket(fileno=3)
    if sock.family!=socket.AF_UNIX or not sock.getsockopt(socket.SOL_SOCKET,socket.SO_ACCEPTCONN):
        sock.close();raise ValueError('Invalid history listener')
    return sock


def history_handler(rt, current_peers, browser_uid):
    async def handle(reader,writer):
        try:
            so=writer.get_extra_info('socket');_,uid,_=struct.unpack('3i',so.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
            if uid!=browser_uid: return
            q=json.loads(await asyncio.wait_for(reader.readline(),2));peer=q['peer'];before=q['before']
            peers=current_peers();profile=q.get('profile');order=q.get('order','desc')
            if type(peer) is not int or not peer or type(before) is not int or not 0<=before<2**63 or peer not in peers: return
            if profile is not None and (not isinstance(profile,str) or peers.get(peer)!=profile or order not in ('desc','asc')): return
            # The original owner dialog is the separately supplied State in Frankfurt.
            # For the bound account OWNER_ID=0, so a DM uses dm-<id>, never the owner DB.
            f=(rt.root/'assistant.sqlite3' if peer==rt.bot.OWNER_ID else rt.root/'users'/rt.receipt_directory(peer)/'conversation.sqlite3')
            rows=[];more=False
            if f.is_file():
                with closing(sqlite3.connect(f.as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
                    asc=profile is not None and order=='asc'; direction,op=('ASC','>') if asc else ('DESC','<')
                    # Legacy JSON keeps its preview contract. The reader gets complete rows, bounded by the existing socket budget.
                    text='text' if profile is not None else 'substr(text,1,16000)';size=0
                    for row in db.execute(f"SELECT id,role,{text} FROM history WHERE role IN ('user','assistant','assistant_article') AND (?=0 OR id{op}?) ORDER BY id {direction} LIMIT 21",(before,before)):
                        if len(rows)==20:more=True;break
                        if profile is not None:
                            size+=len(json.dumps(row,ensure_ascii=False).encode())+2
                            if size>1700000:
                                if not rows: raise ValueError('History row exceeds socket budget')
                                more=True;break
                        rows.append(row)
            out={'rows':rows}
            if profile is not None:out['next']=rows[-1][0] if more else None
            writer.write(json.dumps(out,ensure_ascii=False).encode()+b'\n');await writer.drain()
        except (KeyError,ValueError,TypeError,TimeoutError,sqlite3.Error,OSError):pass
        finally: writer.close();await writer.wait_closed()
    return handle
