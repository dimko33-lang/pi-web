"""Trusted, closed registry for Alexandria. No paths, ACLs or peers from tool arguments."""
from pathlib import Path
from typing import NamedTuple
from types import MappingProxyType

ROOT=Path(__file__).resolve().parent
DATA=Path('/opt/tg-agent/alexandria-data')


class Source(NamedTuple):
    peer:int
    key:str
    title:str
    revision:str
    kind:str
    aliases:tuple
    roles:tuple

    @property
    def index(self):return ROOT/(self.key+'.sqlite3')
    @property
    def seed(self):return ROOT/(self.key+'-features.sqlite3')
    @property
    def live(self):return DATA/(self.key+'-live.sqlite3')
    @property
    def extra(self):return DATA/(self.key+'-details.sqlite3')
    @property
    def studies(self):return DATA/(self.key+'-studies.sqlite3')


def _revision(key):
    import re, stat
    f = ROOT/(key+'.sha256')
    try:
        info = f.lstat()
    except FileNotFoundError:
        return ''
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022
            or info.st_size > 66 or info.st_nlink != 1):
        return ''
    value = f.read_bytes().strip()
    return value.decode('ascii') if re.fullmatch(rb'[a-f0-9]{64}', value) else ''


ROOM=Source(-@@PROJECT_PEER@@,'room','Room',_revision('room'),
    'public_supergroup',('room','рум'),('channel','channel_owner'))
LIGHTCONE=Source(-@@LC_PEER@@,'lightcone','Light Con',_revision('lightcone'),
    'private_supergroup',('lightcone','lightcon','лайткон'),('lightcone',))


def _ready(s):
    if s.peer >= -(10**12) or not s.revision:
        return False
    try:
        for path in (s.index,s.seed):
            info=path.lstat()
            if path.is_symlink() or not path.is_file() or info.st_uid != 0 or info.st_mode & 0o022 or info.st_nlink!=1:
                return False
    except OSError:
        return False
    return True


GROUPS=MappingProxyType({s.peer:s for s in (ROOM,LIGHTCONE) if _ready(s)})


def source(peer):
    if type(peer) is not int or peer not in GROUPS:raise PermissionError('Unregistered archive')
    return GROUPS[peer]
