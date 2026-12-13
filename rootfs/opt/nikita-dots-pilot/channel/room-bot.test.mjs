import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { EventEmitter } from 'node:events';
import { loadRoomBot, publicText, publicStageText } from './room-bot.mjs';

test('Fixed-room Bot API publication validates the recipient and sender, without redirects or fallback sends',async t=>{
  const dir=mkdtempSync(join(tmpdir(),'nd-room-'));t.after(()=>rmSync(dir,{recursive:true,force:true}));
  const id='1234567', token=id+':'+('f'.repeat(35)), peer='-1002000000010';
  writeFileSync(join(dir,'dots-telegram.token'),token,{mode:0o600});
  let requests=0,mode='ok';
  const lab='-1002000000011';
  const send=loadRoomBot(dir,{homeChat:peer,chatAllowed:p=>p===peer||p===lab},(options,reply)=>{
    const req=new EventEmitter();req.destroy=()=>req.emit('close');
    req.end=data=>{
      requests++;
      assert.equal(options.hostname,'api.telegram.org');assert.equal(options.method,'POST');
      assert.equal(options.path,`/bot${token}/sendMessage`);
      const target=mode.startsWith('reply')?lab:peer;
      assert.deepEqual(JSON.parse(data),{chat_id:target,text:'Public note',link_preview_options:{is_disabled:true},
        ...(mode.startsWith('reply')?{reply_parameters:{message_id:7,allow_sending_without_reply:false}}:{})});
      const res=new EventEmitter();res.statusCode=mode==='redirect'?302:mode==='reply-deleted'?400:200;
      res.destroy=()=>res.emit('close');reply(res);
      res.emit('data',Buffer.from(JSON.stringify({ok:true,result:{message_id:4,chat:{id:Number(target)},
        from:{id:Number(id),is_bot:true,username:mode==='wrong'?'other_bot':'@@DOTS_HANDLE@@'},
        ...(['reply-ok','reply-cross'].includes(mode)?{reply_to_message:{message_id:7,chat:{id:Number(mode==='reply-cross'?peer:target)}}}:{})}})));
      res.emit('end');req.emit('close');
    };
    return req;
  });
  assert.equal(await send('Public note',peer,null),'4');
  mode='wrong';assert.equal(await send('Public note',peer,null),null);
  mode='redirect';assert.equal(await send('Public note',peer,null),null);
  mode='reply-ok';assert.equal(await send('Public note',lab,'7'),'4');
  for(const fail of ['reply-missing','reply-deleted','reply-cross']){
    mode=fail;assert.equal(await send('Public note',lab,'7'),null);
  }
  for(const chat of [undefined,'-1002000000012'])assert.equal(await send('Public note',chat,'7'),null);
  assert.equal(await send('Public note',lab),null);
  assert.equal(await send('Public note',lab,null),null);
  assert.equal(requests,7);
  assert.equal(publicText('Substantive public note\nand its second paragraph.'),true);
  assert.equal(publicText('Authorization: Bearer synthetic'),false);
  assert.equal(publicText(`token ${token}`),false);
  assert.equal(publicStageText('Открытая публикация: https://example.org/article'),true);
  for(const sample of ['Contact citizen@example.test','Tel +1 (555) 234-5678','https://admin.internal/example',
                        'https://example.test/download?sig=private','Traceback (most recent call last):'])
    assert.equal(publicStageText(sample),false);
});
