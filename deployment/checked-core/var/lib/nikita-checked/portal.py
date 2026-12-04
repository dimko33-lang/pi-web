"""Prepare the candidate's existing owner-review router/UI only, leaving profile settings/features untouched."""
from pathlib import Path
from layout import HERE,P,copy_code,sha
MAIN=P/'server/main.ts';JS=P/'public/conversation-profiles.js';ROUTER=P/'server/core-review.ts'
def files():
 old=HERE/'before';new=HERE/'candidate';rel=lambda p:p.relative_to('/')
 m=(old/rel(MAIN)).read_text();target=(new/rel(MAIN)).read_text();line="import { coreReviewRouter } from './core-review.ts';";assert target.count(line)==1 and line not in m
 marker="const privatePanel=Boolean(process.env.PI_WEB_PASSWORD || process.env.PI_WEB_PASSWORD_HASH);";assert m.count(marker)==1;start=target.index('if (privatePanel) app.use(\'/api/core-review\'');end=target.index('));',start)+3
 m=line+'\n'+m.replace(marker,marker+'\n'+target[start:end]);s=(old/rel(JS)).read_text();latest=(new/rel(JS)).read_text();start=latest.index('  async function coreReview(id)');end=latest.index('  void start();',start);assert s.count('  void start();')==1
 return {MAIN:m.encode(),JS:s.replace('  void start();',latest[start:end]+'  void start();').encode(),ROUTER:(new/rel(ROUTER)).read_bytes()}
