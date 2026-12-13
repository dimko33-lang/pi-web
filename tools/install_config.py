"""Fresh-instance inputs. Identity and credentials are never part of the display catalog."""
import ipaddress
import json
import re
import secrets
from prepare import bindings, load, META

TG='/srv/pi-workspaces/nikita/rootfs/opt/projects/tg-agent'
B='/srv/pi-workspaces/browser/rootfs'
APP=B+'/opt/pi-web'
DATA='/srv/pi-workspaces/nikita/rootfs/opt/pi-web/data'
STATE='/var/lib/pi-web-installer'
VERSION='0.16.2-rc.8'
RELEASE='/opt/pi-web-release-'+VERSION
DEFAULTS=META/'reference-defaults.json'

def domain_name(domain,ip):
    if not domain:
        try:addr=ipaddress.IPv4Address(ip)
        except ValueError:raise ValueError('Set PI_WEB_DOMAIN or PI_WEB_PUBLIC_IP for this server') from None
        if not addr.is_global:raise ValueError('Public IPv4 or an explicit PI_WEB_DOMAIN required')
        domain=str(addr).replace('.','-')+'.sslip.io'
    if len(domain)>190 or '.' not in domain or not all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',p) for p in domain.split('.')):raise ValueError('Invalid base DNS name')
    return domain

def new_instance(domain,override=None):
    schema=load(META/'bindings.json')
    hosts={'SITE_HOST':domain,'SITE_WWW':'www.'+domain,'PANEL_HOST':'panel.'+domain,'EDITOR_HOST':'editor.'+domain,'EDITOR_WWW':'www.editor.'+domain,'ARRI_HOST':'static.'+domain,'PUBLIC_HOST':'pi.'+domain,'FORMER_PANEL_HOST':'panel.'+domain}
    raw={}
    for k,t in schema.items():
        if t in ('derived','venv-instance','host-regex'):continue
        if t=='host':v=hosts[k]
        elif t=='integer':v=None
        elif t.startswith('hex'):v=secrets.token_hex(int(t[3:])//2)
        elif t=='secret64':v=secrets.token_hex(32)
        elif t=='identifier':v='-'
        else:raise ValueError('Unexpected binding kind: '+t)
        raw[k]=v
    if override is not None and not isinstance(override,dict):raise ValueError('Invalid private bindings')
    values=dict(override or {})
    private={k:values.pop(k,None) for k in ('PERSONAL_DM_ID','SECOND_DM_ID')}
    also=values.pop('DOTS_ALSO',[])
    if set(values)-set(raw):raise ValueError('Unknown private binding')
    raw.update(values)
    # Validate the IDs together but do not render named DM IDs into code.
    bindings({**schema,**dict.fromkeys(private,'integer')},{**raw,**private})
    diary=(raw['DIARY_OWNER'],raw['DIARY_REPO'])
    if diary!=('-','-') and not all(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,99}',part) for part in diary):
        raise ValueError('Provide both GitHub diary components or neither')
    if raw['DOTS_HANDLE']!='-' and not re.fullmatch('[a-z][a-z0-9_]{3,28}bot',raw['DOTS_HANDLE']):
        raise ValueError('Expected a lowercase Telegram bot username without @')
    # A group binding alone never subscribes the Dots bridge to that group.
    groups={e['binding'] for e in load(DEFAULTS)['accounts']['nikita']['catalog'] if e['kind']=='group'}
    if not isinstance(also,list) or not all(isinstance(k,str) and k in groups-{'PROJECT_PEER'} and raw[k] for k in also) or len(also)!=len(set(also)):
        raise ValueError('DOTS_ALSO requires distinct bound group names')
    home=raw['PROJECT_PEER'] if raw['DOTS_HANDLE']!='-' else None
    if also and not home:raise ValueError('Additional chats require PROJECT_PEER and DOTS_HANDLE')
    if home and any(not re.fullmatch('100[0-9]{7,15}',peer) for peer in [home,*(raw[k] for k in also)]):
        raise ValueError('Dots requires full Telegram channel peers')
    dots={'home':'-'+home if home else None,'also':['-'+raw[k] for k in also]}
    names=[raw[k] for k in hosts if k!='FORMER_PANEL_HOST']
    if len(names)!=len(set(names)):raise ValueError('TLS virtual hosts must be distinct')
    return {'bindings':raw,'private':private,'dots':dots,'panelPassword':secrets.token_urlsafe(32),
            'entryKey':secrets.token_urlsafe(32),'editorPassword':secrets.token_urlsafe(32)}

def catalog(cfg,account='nikita'):
    entries=load(DEFAULTS)['accounts'][account]['catalog']
    peers={**cfg['bindings'],**cfg['private']}
    for e in entries:
        peer=peers.get(e.pop('binding',None))
        e['chatId']=(-1 if e['kind']=='group' else 1)*int(peer) if peer else None
        if e['id'] in ('individual_dm','individual_2_dm') and peer:e['id']='dm_'+peer
    return entries

def seeds(cfg):
    """Only new-instance state. Public Notes are verified payload, not empty seeds."""
    out={}; source=load(DEFAULTS); inst='/etc/pi-web-instance'
    def put(p,s,mode=0o600,u='root',g='root'):
        out[p]=((s if isinstance(s,str) else json.dumps(s,ensure_ascii=False))+'\n',mode,u,g)
    put('/etc/opt/nikita-dots-chats.json',cfg['dots'],0o640,'root','www-data')
    put(B+'/etc/pi-web.env','PI_WEB_PASSWORD='+cfg['panelPassword'])
    put(B+'/etc/site-entry.json',{'key':cfg['entryKey'],'apps':[{'path':'/','url':'http://127.0.0.1:5670/','key':cfg['panelPassword'],'cookie':'cl_sid','check':'/api/settings'}]},0o640,'root','pi-browser')
    # Load AFTER the EnvironmentFile reset in 95-browser-admin.conf.
    put('/etc/systemd/system/pi-nikita.service.d/99-instance-catalog.conf','[Service]\nEnvironmentFile=/etc/pi-web-instance/profile-catalog.env',0o644)
    slots=json.dumps(catalog(cfg),ensure_ascii=False,separators=(',',':'))
    if "'" in slots or '\n' in source['title']:raise ValueError('Unsafe environment catalog')
    put(inst+'/profile-catalog.env',"PI_WEB_CONVERSATION_TITLE="+source['title']+"\nPI_WEB_CONVERSATION_PROFILES='"+slots+"'")
    out[B+'/etc/browser-system.txt']=('',0o640,'root','pi-browser')
    out[B+'/opt/ENVIRONMENT.md']=('',0o644,'root','root')
    put(APP+'/data/sessions.json',{},0o600,'pi-browser','pi-browser')
    put('/var/lib/pi-browser-admin/state.json',{'root':False})
    for n in source['roleFiles']:out[TG+'/'+n]=('',0o640,'pi-nikita','pi-nikita')
    for file,key in [('browser-model.txt','browserModel'),('browser-thinking.json','browserThinking'),('browser-settings.json','browserSettings')]:
        put(APP+'/data/'+file,source[key],0o600,'pi-browser','pi-browser')
    dim='/var/lib/pi-telegram-accounts/dim';ds=dim+'/state';dp=dim+'/panel';du='pi-tg-dim'
    out[dp+'/working-rules.md']=('',0o640,'root',du)
    registry=[]
    for key,user,state,data,base,inspection in [('nikita','pi-nikita','/opt/tg-agent',DATA,TG+'/working-rules.md','/run/nikita-owner-json'),('dim',du,ds,dp+'/data',dp+'/working-rules.md','/run/pi-tg-panel-dim')]:
        a=source['accounts'][key];slots=catalog(cfg,key);original=key=='nikita'
        registry.append(dict(key=key,label=a['label'],original=original,user=user,state=state,data=data,base=base,identity=inst+'/'+key+'-identity.json',inspection=inspection,initial={},catalog=[] if original else slots))
        profiles={slot['id']:a['profiles'][entry['id']] for slot,entry in zip(slots,a['catalog'])}
        modes={str(slot['chatId']):a['addressModes'][entry['id']] for slot,entry in zip(slots,a['catalog']) if slot['chatId'] and entry['id'] in a['addressModes']}
        config={'version':1,'revision':0,'profiles':profiles}
        if not original:config['bindings']={}
        for name,value in [('model.txt',a['model']),('settings.json',a['settings']),('chat-thinking.json',a['thinking']),('addressing.json',{'names':a['addressNames'],'chatModes':modes}),('conversation-profiles.json',config)]:
            if original and name!='conversation-profiles.json':
                put(data+'/'+name,value,0o600)  # Read-only ACLs are applied by the installer.
            else:
                put(data+'/'+name,value,0o640,'pi-browser',user)
    put(inst+'/telegram-accounts.json',registry,0o640,'root','pi-browser')
    put('/etc/curvelab-editor.env','PORT=5080\nEDITOR_BASE_PATH=/\nEDITOR_PUBLIC_VIEW=0\nEDITOR_PASSWORD='+cfg['editorPassword'])
    for role,home,user in [('browser',B+'/root','pi-browser'),('nikita',TG+'/home','pi-nikita'),('dim',ds+'/home',du)]:
        providers=source['modelMetadata'][role]
        for k,meta in providers.items():
            if k not in ('openai','openai-key','deepseek','moonshotai','openrouter'):raise ValueError('Unknown auth provider')
            meta['apiKey']='!/usr/bin/python3 -I /usr/local/lib/pi-owner-auth/client.py '+k
        put(home+'/.pi/agent/models.json',{'providers':providers},0o600,user,user)
    return out
