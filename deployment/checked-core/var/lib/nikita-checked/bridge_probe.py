"""Fixed systemd ExecStartPost under the bridge owner's UID, never a launcher or root helper."""
import json,os,socket,struct,time
from pathlib import Path
endpoint='/srv/pi-workspaces/nikita/rootfs/opt/projects/tg-agent/agent-bridge.sock';pid=int(os.environ['MAINPID']);assert pid>1 and os.getuid()!=0
end=time.monotonic()+40
while time.monotonic()<end:
 try:
  with socket.socket(socket.AF_UNIX) as s:
   s.settimeout(2);s.connect(endpoint);peer=struct.unpack('3i',s.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12));assert peer[:2]==(pid,os.getuid());s.sendall(b'{"token":"checked-invalid"}\n');r=json.loads(s.makefile('rb').readline(1024));assert isinstance(r,dict) and 'error' in r;break
 except (OSError,ValueError,AssertionError):time.sleep(.2)
else:raise SystemExit('The selected Telegram process did not answer its private bridge probe')
