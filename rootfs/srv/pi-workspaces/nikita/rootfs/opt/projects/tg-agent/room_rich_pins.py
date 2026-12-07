"""Room navigation records: own, source-verified Rich Messages with an immutable ID."""
import copy
import hashlib
import re
import secrets
from urllib.parse import urlsplit

from telethon import errors, functions, types, utils
from telethon.tl.tlobject import TLObject
from name_addressing import address_text
from profile_turn import verified_owner_source
from rich_replies import _math_markdown, rich_markdown, rich_text

MAIN = '@@MAIN_PIN_TITLE@@'
KEY = 'room_main_rich_pin'
MAX_TEXT = 30000  # Leave headroom below the native Rich Message limit.
CREATE = re.compile(r'\b(?:создай|создать|опубликуй|опубликовать|заведи|create|publish)\b', re.I)
EDIT = re.compile(r'\b(?:добавь|добавить|обнови|обновить|исправь|исправить|измени|изменить|дополни|дополнить|замени|заменить|update|append|edit|replace)\b', re.I)
MAIN_REF = re.compile(r'(?:главн[а-яё]*\s+(?:закреп|запис)[а-яё]*|\bmain\s+(?:pin|record)\b)', re.I)


def text_units(text):
    return len(text.encode('utf-16-le')) // 2


def first_line(rich):
    if rich and rich.blocks:
        return rich_text(rich.blocks[0]).strip()
    return ''


def heading(block):
    kind = type(block).__name__
    if kind == 'PageBlockDetails': return rich_text(block.title).strip(), 2
    if kind.startswith('PageBlockHeading') and kind[-1] in '123456':
        return rich_text(block).strip(), int(kind[-1])
    if kind in ('PageBlockTitle', 'PageBlockHeader'): return rich_text(block).strip(), 1
    if kind == 'PageBlockSubheader': return rich_text(block).strip(), 2
    return '', 10


def walk(value):
    if isinstance(value, (tuple,list)):
        for item in value:
            yield from walk(item)
    elif isinstance(value, TLObject):
        yield value
        for item in vars(value).values():
            yield from walk(item)


def revision(rich):
    digest = hashlib.sha256()
    # File references may rotate; the actual media identities must not change.
    for tag, items in ((b'block',rich.blocks),(b'photo',rich.photos),(b'document',rich.documents)):
        digest.update(tag)
        for item in items if tag == b'block' else sorted(items,key=lambda value:value.id):
            data = bytes(item) if tag == b'block' else str(item.id).encode()
            digest.update(len(data).to_bytes(4,'big')); digest.update(data)
    digest.update(bytes((bool(rich.rtl),)))
    return digest.hexdigest()


def make_edit(rich, section, text, *, old=None, url=None, latex=None):
    new = copy.deepcopy(rich)
    blocks = new.blocks
    matches = [(index, level) for index,(title,level) in enumerate(map(heading,blocks))
               if index and title.casefold()==section.casefold()]
    if len(matches) != 1: raise ValueError('Укажи точный заголовок одного раздела текущей записи.')
    index, level = matches[0]; current = blocks[index]
    end = next((i for i in range(index+1,len(blocks)) if heading(blocks[i])[1]<=level),len(blocks))
    inside = isinstance(current,types.PageBlockDetails)
    if old is not None:
        found = [n for n in walk(current.blocks if inside else blocks[index+1:end]) if isinstance(n,types.TextPlain) and old in n.text]
        if len(found)!=1 or found[0].text.count(old)!=1:
            raise ValueError('Исходный фрагмент должен совпадать ровно один раз в одном текстовом блоке выбранного раздела.')
        found[0].text=found[0].text.replace(old,text,1)
    else:
        label=types.TextPlain(text)
        paragraph=types.PageBlockParagraph(types.TextUrl(label,url,0) if url else label)
        addition=[paragraph]+([types.PageBlockMath(latex)] if latex else [])
        if inside: current.blocks.extend(addition)
        else: blocks[end:end]=addition
    if text_units(rich_markdown(new)) > MAX_TEXT:
        raise ValueError('Главная запись достигла лимита Rich Messages. Сократи раздел и оставь ссылку на отдельную публикацию.')
    return new


def native_input(rich):
    # Do not round-trip the article through Markdown: it would lose the embedded media.
    return types.InputRichMessage(blocks=rich.blocks, rtl=rich.rtl, noautolink=True,
        photos=[utils.get_input_photo(item) for item in rich.photos] or None,
        documents=[utils.get_input_document(item) for item in rich.documents] or None)


async def execute(runtime, ctx, peer, params, before_change):
    if not ctx.get('channel') or ctx['image_target']['chat_id']!=peer or peer!=-ctx['uid']:
        raise ValueError('Запись доступна только в её собственном чате.')
    operation=params.get('operation'); title=MAIN
    fields=set(params)-{'operation'}
    if (operation=='read' and fields or operation=='create' and fields!={'text'} or
        operation=='edit' and (not {'message_id','revision','section','text'}<=fields or fields-{'message_id','revision','section','text','old','url','latex'}) or
        operation not in ('read','create','edit')):
        raise ValueError('Допустимы read, create и edit; редактирование требует ID, ревизию и раздел из свежего чтения.')
    key=title.casefold()
    state=runtime.state(ctx['uid']); record=state.get(KEY)
    if record and record['peer']!=peer: raise ValueError('Сохранённая привязка повреждена.')
    client=runtime.client
    identity=await client.get_me(input_peer=True); me=identity.user_id

    def store(mid=None):
        state.set(KEY,{'peer':peer,'id':mid})

    def own(message, mid):
        return bool(message and message.id==mid and message.chat_id==peer and message.out and message.sender_id==me and not message.fwd_from)

    async def get(mid):
        message=await client.get_messages(peer,ids=mid)
        if not own(message,mid) or not message.rich_message:
            raise ValueError('Сохранённая публикация удалена, недоступна или принадлежит другому аккаунту. Новую не создаю.')
        rich=await runtime.bot.read_complete_rich(client,peer,message,lambda m: own(m,mid))
        if first_line(rich).casefold()!=key:
            raise ValueError('Заголовок сохранённой публикации не совпадает. Запись не меняю.')
        return message,rich

    async def has_title():
        # Read-only: do not adopt, move or edit a pin that the tool did not create.
        async for message in client.iter_messages(peer,filter=types.InputMessagesFilterPinned):
            if not message or message.chat_id!=peer: continue
            first=first_line(getattr(message,'rich_message',None)) or (message.message or '').partition('\n')[0].strip()
            if first.casefold()==key: return True
        return False

    def meta(message, rich):
        return {'found':True,'title':title,'message_id':message.id,'pinned':bool(message.pinned),
                'revision':revision(rich),'url':f'https://t.me/c/{utils.resolve_id(peer)[0]}/{message.id}'}

    if operation=='read':
        ctx.pop('room_pin_snapshot',None)
        if not record:
            if await has_title(): raise ValueError('В Room уже закреплена запись с таким заголовком, но она не привязана к этому инструменту. Не трогаю её.')
            ctx['room_pin_snapshot']=(key,None,None)
            return {'found':False,'title':title}
        if not record['id']: raise ValueError('Создание ранее не подтверждено; повтор может дать дубль. Проверь Room вручную.')
        message,rich=await get(record['id']); result=meta(message,rich)
        ctx['room_pin_snapshot']=(key,message.id,result['revision'])
        return {**result,'text':rich_markdown(rich),'sections':[heading(b)[0] for b in rich.blocks[1:] if heading(b)[0]],
                'attachments':len(rich.photos)+len(rich.documents)}

    if not runtime.room_pin_owner(ctx) or any(ctx.get(name) for name in ('ideas_edit_attempted','article_attempted',
             'image_attempted','image_sent','file_delivered','file_delivery_uncertain','group_delivery')):
        raise ValueError('Изменение требует прямого запроса владельца Room; одна попытка без других отправок.')
    request=ctx['owner_request']
    if operation=='edit':
        source=await verified_owner_source(runtime,ctx)
        intent=address_text(source,named_title=MAIN).text
        mid=record['id'] if record else None
        reply_peer=getattr(getattr(source,'reply_to',None),'reply_to_peer_id',None)
        direct_reply=(mid is not None and request.get('reply_id')==getattr(source,'reply_to_msg_id',None)==mid
                      and (reply_peer is None or utils.get_peer_id(reply_peer)==peer))
        named_id=mid is not None and re.search(r'(?:№|#)[^\S\n]*' + str(mid) + r'(?!\w)',intent)
        if not (EDIT.search(intent) and (key in intent.casefold() or MAIN_REF.search(intent) or named_id or direct_reply)):
            raise ValueError('Попроси правку вне цитаты и кода: назови главную запись, её номер или ответь на неё. Цитата может быть материалом.')
    else:
        intent=request['text']
        if not (CREATE.search(intent) and (key in intent.casefold() or MAIN_REF.search(intent))):
            raise ValueError('В текущем сообщении владелец должен прямо попросить создать эту запись.')
        await runtime.verify_room_pin_owner(ctx)
    text=params['text']
    if type(text) is not str or not text.strip() or '\x00' in text or text_units(text)>MAX_TEXT:
        raise ValueError('Нужен непустой текст в пределах лимита Telegram Rich Messages.')
    target=await client.get_input_entity(peer)

    def mutate():
        before_change()
        ctx['ideas_edit_attempted']=True
        ctx['room_pin_attempted']=True

    if operation=='create':
        if record or ctx.get('room_pin_snapshot')!=(key,None,None) or await has_title():
            raise ValueError('Сначала прочитай запись. Если ID уже закреплён за записью, создание запрещено.')
        perm=await client.get_permissions(peer,'me')
        if not (perm.is_creator or perm.pin_messages): raise ValueError('Telegram не разрешает этому аккаунту закреплять сообщения в Room.')
        markdown='# '+title+'\n\n'+(_math_markdown(text) or text)
        if text_units(markdown)>MAX_TEXT: raise ValueError('Сократи главную запись, оставь ссылки на подробности.')
        nonce=secrets.randbits(63)
        mutate(); store()
        outcome=await client(functions.messages.SendMessageRequest(peer=target,message='',no_webpage=True,random_id=nonce,
            rich_message=types.InputRichMessageMarkdown(markdown=markdown)))
        updates=getattr(outcome,'updates',[]) or []
        ids={u.id for u in updates if isinstance(u,types.UpdateMessageID) and u.random_id==nonce}
        if not ids:
            ids={m.id for u in updates if (m:=getattr(u,'message',None)) and own(m,m.id)}
        if len(ids)!=1: raise ValueError('Telegram не подтвердил ID. Новое создание заблокировано.')
        mid=ids.pop(); store(mid)
        await get(mid)  # Verify authorship, chat, Rich Message and title before pinning this exact ID.
        await client(functions.messages.UpdatePinnedMessageRequest(peer=target,id=mid,silent=True))
        message,rich=await get(mid)
        if not message.pinned: raise ValueError('Публикация отправлена, но Telegram не подтвердил закреп. Дубль не создаю.')
        ctx['room_pin_verified']=True
        return {**meta(message,rich),'verified':True,'created':True}

    mid=params['message_id']; rev=params['revision']; section=params['section']; old=params.get('old'); url=params.get('url'); latex=params.get('latex')
    if (type(mid) is not int or type(rev) is not str or not record or record['id']!=mid or
        ctx.get('room_pin_snapshot')!=(key,mid,rev) or type(section) is not str or not 1<=len(section)<=160 or
        ('old' in params and (type(old) is not str or not 1<=len(old)<=3000 or url is not None or latex is not None)) or
        ('url' in params and (type(url) is not str or not 1<=len(url)<=2048 or any(ord(c)<33 or ord(c)==127 for c in url))) or
        ('latex' in params and (type(latex) is not str or not 1<=len(latex)<=2000 or '\x00' in latex))):
        raise ValueError('Нужна свежая привязка ID и ревизии, заголовок раздела и допустимый патч.')
    if url:
        parsed=urlsplit(url)
        if parsed.scheme not in ('https','http') or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError('Для ссылки нужен обычный HTTP(S) URL.')
    message,rich=await get(mid)
    if not message.pinned or revision(rich)!=rev:
        raise ValueError('Запись изменилась или больше не закреплена. Прочитай её снова; ничего не отправлено.')
    updated=make_edit(rich, section.strip(), text, old=old, url=url, latex=latex)
    want=revision(updated)
    if want==rev:
        ctx.update(ideas_edit_attempted=True,room_pin_attempted=True,room_pin_verified=True)
        return {**meta(message,rich),'verified':True,'changed':False}
    patch=native_input(updated)
    mentioned=sorted({n.user_id for n in walk(updated.blocks)
                     if isinstance(n,(types.TextMentionName,types.MessageEntityMentionName))})
    if mentioned:
        patch.users=[utils.get_input_user(await client.get_input_entity(types.PeerUser(uid))) for uid in mentioned]
    mutate()
    try:
        await client(functions.messages.EditMessageRequest(peer=target,id=mid,message='',no_webpage=True,rich_message=patch))
    except errors.MessageNotModifiedError:
        pass  # The result below is the only success criterion.
    edited,actual=await get(mid)
    if not edited.pinned or revision(actual)!=want:
        raise ValueError('Telegram не подтвердил изменение того же закрепа или сохранность его блоков и вложений. Не повторяю.')
    ctx['room_pin_snapshot']=(key,mid,want)
    ctx['room_pin_verified']=True
    return {**meta(edited,actual),'verified':True,'changed':True}
