"""Pi models.json request-time command. Only its parent Pi should consume credential stdout."""
import json, os, pwd, socket, sys

def main(op):
    if op not in ('openai','openai-key','deepseek','catalog','openrouter','moonshotai'): raise ValueError()
    if os.geteuid()==0:  # Explicit panel root mode still connects as the browser UID.
        u=pwd.getpwnam('pi-browser');os.setgroups([]);os.setgid(u.pw_gid);os.setuid(u.pw_uid)
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(28);s.connect('/run/pi-owner-auth.sock');s.sendall((op+'\n').encode());s.shutdown(socket.SHUT_WR)
        raw=s.makefile('rb').readline(65537)
    if len(raw)>65536: raise ValueError()
    result=json.loads(raw)
    if 'error' in result: raise ValueError()
    if op=='catalog':
        if set(result)!={'types','openaiChat'}: raise ValueError()
        print(json.dumps(result));return
    value=result['value']
    if not isinstance(value,str) or not value or '\n' in value or '\r' in value: raise ValueError()
    print(value)

if __name__=='__main__':
    try: main(sys.argv[1])
    except Exception: sys.exit('Terminal Pi authorization unavailable. Check /login on the server.')
