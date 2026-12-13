import { accounts, selected, label, accountSwitches, refreshOpenAIAccount } from './account-nav.js?v=3';
import { createProfilePicker } from './profile-picker.js?v=2';
import { initFullscreenControl } from './fullscreen-control.js?v=1';

'use strict';
(() => {
  initFullscreenControl(document.querySelector('#profile-fullscreen'), { onUnavailable: () => {
    const notice = document.querySelector('#fullscreen-status');
    notice.textContent = 'Full screen is unavailable in this browser. On iPhone, add this page to your Home Screen for a standalone view.';
    notice.hidden = false;
  } });
  // Clicking outside an editor returns its scroll gestures to the page.
  // Keyboard focus and native touch scrolling remain browser-managed.
  document.addEventListener('pointerdown', event => {
    const active = document.activeElement;
    if (active instanceof HTMLTextAreaElement && active !== event.target) active.blur();
  });
  let list, account, prefix, endpoint;
  const fields = ['textOutput', 'voiceOutput', 'piOn', 'model', 'thinking', 'replyMode', 'systemPrompt', 'character', 'customPrompt', 'customOn', 'basePrompt', 'baseOn', 'toolsOn',
    'tail', 'tailOn', 'personLimit', 'memoryLimit', 'backgroundLimit'];
  const webFields = ['piOn','model','thinking','systemPrompt','character','customPrompt','customOn','basePrompt','baseOn','toolsOn','tail','tailOn','memory','memoryLimit'];
  const selfFields = ['nikitaOn','nikitaCharacter','nikitaRules'];
  const hasVoicePreset = item => item.kind === 'private' || item.kind === 'group';
  const profileFields = editor => (editor.item.kind === 'web' ? webFields : fields.concat(editor.item.kind === 'group' ? ['personOn', 'groupOn', 'backgroundOn'] : ['memory'], hasVoicePreset(editor.item) ? ['voicePreset'] : [])).concat(selfFields, editor.item.publicNotesAvailable ? ['publicNotes'] : []);
  const fingerprintOf = item => JSON.stringify(item.settings, (key, value) => key === 'root' ? undefined : value);
  const status = document.querySelector('#status');
  const editors = new Map();
  const metadataCache = new Map();
  let revision = 0, pending = 0, syncing = false, writes = Promise.resolve();
  const editDelay = 450;
  let catalog = [], addressingNames = null;
  // Share the tab order, not the account's catalog labels.
  const order = ['web', 'piwep', 'curvelab', 'arri', 'lightcone', 'lake', 'moisimeiz',
    'salon_nikita', 'owner_dm', 'guest_dm', 'individual_dm', 'individual_2_dm'];
  const slot = item => /^dm_\d+$/.test(item.id) && item.kind === 'private'
    ? ({'Personal DM 1':'individual_dm', 'Personal DM 2':'individual_2_dm'}[item.label] || item.id) : item.id;
  const rank = item => {
    const index = order.indexOf(slot(item));
    return index === -1 ? order.length : index;
  };
  const request = async (url, body) => {
    const response = await fetch(url, { cache: 'no-store', ...(body ? {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
    } : {}) });
    const data = await response.json();
    if (!response.ok) throw Object.assign(Error(data.error || 'Request failed'), { status: response.status });
    return data;
  };
  const message = (element, text, error = false) => {
    element.textContent = text; element.classList.toggle('error', error);
  };
  const metadataFor = (editor, model) => {
    const web = editor.item.kind === 'web';
    const url = endpoint + '/thinking?' + new URLSearchParams({ model, ...(web ? {scope:'web'} : {}) });
    if (web) return request(url);
    if (!metadataCache.has(url)) {
      metadataCache.set(url, request(url).catch(error => { metadataCache.delete(url); throw error; }));
    }
    return metadataCache.get(url);
  };
  const updateReplyHint = editor => {
    if (editor.item.kind === 'web') return;
    const mode = editor.form.elements.replyMode.value;
    const privateConversation = editor.item.kind === 'private' || editor.item.kind === 'private_default';
    let text;
    if (mode === 'off') text = 'Does not reply to conversation messages. Control commands remain available.';
    else if (privateConversation) text = 'Replies to incoming private messages. No tag, reply or name is needed; each person keeps a separate history.';
    else if (mode === 'all') text = 'Replies to every incoming message in this chat, without needing a tag, reply or name.';
    else if (mode === 'mentions') text = 'Replies only to exact Telegram @mentions. A reply without a tag does not trigger it.';
    else if (mode === 'addressed') {
      const names = addressingNames === null ? 'Name triggers are unavailable.'
        : addressingNames.length ? 'Also: ' + addressingNames.map(name => '“' + name + '”').join(', ') + ' (whole words, any case).'
        : 'No name triggers are configured.';
      text = 'Bot @mentions or replies to its messages. ' + names + ' For name mentions, checks context and may stay silent.';
    } else text = 'Replies to an exact Telegram @mention of the bot or a reply to one of its messages.';
    const hint = editor.section.querySelector('[data-reply-hint]');
    if (hint.textContent !== text) hint.textContent = text;
  };
  const currentSettings = editor => Object.fromEntries(profileFields(editor).map(name => {
    const input = editor.form.elements[name];
    return [name, input.type === 'checkbox' ? input.checked : input.type === 'number' ? input.valueAsNumber : input.value];
  }));
  const selectProfile = (id, push = false) => {
    if (id === 'individual_2') id = 'individual_2_dm';
    if (id === 'individual') id = 'individual_dm';
    if (!editors.has(id)) {
      id = [...editors.values()].find(e => slot(e.item) === id ||
        (/^dm_\d+$/.test(id) && e.item.kind === 'private' && e.item.chatId === Number(id.slice(3))))?.item.id
        || (editors.has('piwep') ? 'piwep' : editors.keys().next().value);
    }
    if (!id) return;
    for (const [key, editor] of editors) {
      if (!editor.section.hidden && key !== id) flushEditor(editor);
      editor.section.hidden = key !== id;
      if (key === id) editor.tab.setAttribute('aria-current', 'page');
      else editor.tab.removeAttribute('aria-current');
    }
    const url = new URL(location.href); url.searchParams.set('chat', id);
    const host = window.frameElement && parent.piScreenHost;
    if (host) { history.replaceState(null, '', url); host.profileUrl(window,url,push); }
    else history[push?'pushState':'replaceState'](null,'',url);
  };
  const updateThinking = async (editor, selected) => {
    const generation = ++editor.metadataGeneration;
    editor.form.elements.thinking.disabled = true;
    try {
      const model = editor.form.elements.model.value;
      const metadata = await metadataFor(editor, model);
      if (generation !== editor.metadataGeneration || editor.form.elements.model.value !== model) return;
      const labels = ['openai/gpt-6.3-astra','openai-key/gpt-6.3-astra'].includes(model)
        ? {low:'Low', medium:'Medium', high:'High', xhigh:'XHigh', max:'Max'}
        : {medium:'Med', minimal:'Min', xhigh:'XHi', high:'High', low:'Low', off:'Off'};
      editor.form.elements.thinking.replaceChildren(...metadata.levels.map(level => new Option(labels[level.toLowerCase()] ?? level, level)));
      editor.form.elements.thinking.value = metadata.levels.includes(selected) ? selected : metadata.level;
      editor.form.elements.thinking.disabled = false;
      return true;
    } catch (error) {
      if (generation === editor.metadataGeneration) message(editor.feedback, error.message, true);
      return false;
    }
  };
  function fill(editor, item) {
    if (item.kind === 'web' && item.revision < editor.item.revision) return;
    editor.item = item;
    updateReplyHint(editor);
    const scope = editor.section.querySelector('[data-memory-scope]');
    scope.textContent = item.settings.memoryResetAt > 0
      ? 'History: since the last New Chat.'
      : item.kind === 'web' ? 'History: all retained messages, within the saved limits.'
      : 'History: messages still visible in Telegram, within the saved limits.';
    editor.section.querySelector('.scope').textContent = item.independent ? 'Independent settings' : 'Inherits current defaults; Nikita’s own text is local to this profile';
    editor.tab.textContent = item.label;
    editor.section.querySelector('h2').textContent = item.label;
    for (const button of editor.form.querySelectorAll('[data-action]')) button.disabled = !item.historyAvailable;
    const notes = editor.form.elements.publicNotes;
    if (notes) {
      notes.disabled = !item.publicNotesAvailable;
      if (notes.disabled) notes.checked = false;
    }
    if (item.id === 'owner_dm') {
      for (const button of editor.section.querySelectorAll('[data-arm],[data-clear]')) button.disabled = !item.inspectionAvailable;
    }
    if (editor.root) {
      const project = typeof item.projectTaskGate === 'boolean';
      editor.root.disabled = item.kind === 'web' ? !item.rootAvailable : !project;
      editor.root.setAttribute('aria-pressed', String(project ? item.projectTaskGate : item.settings.root === true));
    }
    const fingerprint = fingerprintOf(item);
    if (editor.dirty) {
      if (fingerprint !== editor.baseline) {
        editor.conflict = true;
        message(editor.feedback, 'Changed in another tab or device. Your draft is kept here; copy it before reloading.', true);
      }
      return;
    }
    if (fingerprint === editor.baseline) return;
    editor.baseline = fingerprint; editor.conflict = false;
    if (!catalog.some(model => model.id === item.settings.model)
        && ![...editor.form.elements.model.options].some(option => option.value === item.settings.model)) {
      editor.form.elements.model.add(new Option(item.settings.model, item.settings.model));
    }
    const legacy = [...editor.form.elements.replyMode.options].find(option => option.value === 'mentions');
    if (item.settings.replyMode === 'mentions' && !legacy) editor.form.elements.replyMode.add(new Option('Tag', 'mentions'));
    else if (item.settings.replyMode !== 'mentions' && legacy) legacy.remove();
    for (const name of profileFields(editor)) {
      if (name === 'thinking') continue;
      const input = editor.form.elements[name];
      if (input.type === 'checkbox') input.checked = item.settings[name];
      else {
        const value = String(item.settings[name] ?? (name === 'personLimit' ? 0 : ''));
        if (input.value !== value) input.value = value;
      }
    }
    updateReplyHint(editor);
    for (const picker of editor.pickers) picker.refresh();
    editor.metadata = updateThinking(editor, item.settings.thinking);
  }
  let reference;
  function addShowControls(form, id) {
    for (const [toggle, name] of Object.entries({piOn: 'pi', baseOn: 'basePrompt', systemPrompt: 'character', customOn: 'customPrompt', nikitaOn: 'nikita', tailOn: 'tail'})) {
      const heading = form.elements[toggle].closest('.field-heading');
      const label = heading.textContent.trim();
      const area = name === 'pi' ? form.querySelector('[data-pi-reference]') :
        name === 'nikita' ? form.querySelector('[data-nikita-instructions]') : form.elements[name];
      area.id = 'block-' + id + '-' + name;
      const button = document.createElement('button'); button.type = 'button';
      button.className = 'instruction-show'; button.setAttribute('aria-controls', area.id);
      heading.append(button);
      const key = 'profiles.show.' + (account.key===list.original?'':account.key+'.') + id + '.' + name;
      const display = open => {
        area.hidden = !open; button.setAttribute('aria-expanded', String(open));
        button.textContent = open ? 'Hide' : 'Show';
        button.setAttribute('aria-label', button.textContent + ' ' + label + ' text');
        if (open && name === 'pi') {
          const pre = area.querySelector('pre'); pre.textContent = 'Loading…';
          reference ??= request(endpoint + '/pi-reference').catch(error => { reference = null; throw error; });
          reference.then(data => { pre.textContent = data.text; }, error => { pre.textContent = error.message; });
        }
      };
      let initial = false; try { initial = localStorage.getItem(key) === '1'; } catch {}
      display(initial);
      button.addEventListener('click', () => { display(area.hidden); try { localStorage.setItem(key, area.hidden ? '0' : '1'); } catch {} });
    }
  }
  function addRequestInspector(section) {
    const details = document.createElement('details'); details.className = 'request-inspector';
    details.innerHTML = '<summary>Request JSON</summary><p>One test in My DM. Turn off Tools, Dialogue and Response style; send a new message containing only ok. Expires after 10 minutes.</p><button type="button" data-arm>Capture next ok</button> <button type="button" data-clear>Clear</button><p role="status"></p><pre></pre>';
    section.append(details);
    const api = prefix+'/inspection', status = details.querySelector('[role=status]'), pre = details.querySelector('pre');
    let seq = 0, busy = false;
    const update = async action => {
      if (busy || !details.open || section.hidden || document.hidden || details.querySelector('[data-arm]').disabled) return;
      busy = true; const id = ++seq;
      try {
        const data = await request(api, action ? {action} : undefined);
        if (id !== seq || !details.open) return;
        status.textContent = ({armed:'Waiting for the next ok in My DM.',captured:'Captured before sending to the provider.',off:'Not recording.'})[data.state];
        pre.textContent = data.state === 'captured' ? JSON.stringify(data.body,null,2) : '';
      } catch (error) { status.textContent = error.message; pre.textContent = ''; } finally { busy = false; }
    };
    details.querySelector('[data-arm]').onclick = () => update('arm'); details.querySelector('[data-clear]').onclick = () => update('clear');
    details.ontoggle = () => { if (details.open) void update(); else { seq++; pre.textContent = ''; } };
    setInterval(() => { if (details.open && !document.hidden && !window.frameElement?.inert && !section.hidden) void update(); else pre.textContent = ''; }, 2000);
  }
  function createEditor(item) {
    const section = document.querySelector('#profile-template').content.firstElementChild.cloneNode(true);
    section.dataset.profile = item.id;
    if (item.id === 'owner_dm') addRequestInspector(section);
    const web = item.kind === 'web';
    const privateConversation = web || item.kind === 'private' || item.kind === 'private_default';
    section.querySelector('.identity').textContent = web ? 'Your Pi web conversation.' : item.kind === 'private_default'
      ? 'Shared defaults; each person keeps a separate conversation and history.'
      : privateConversation ? 'Your private Telegram conversation.' : 'Telegram ' + (item.chatIds || [item.chatId]).join(' / ');
    const form = section.querySelector('form');
    accountSwitches(form,list.accounts,account.key,web ? null : slot(item),
      text=>message(form.querySelector('[data-account-error]'),text,Boolean(text)));
    const voicePreset = form.elements.voicePreset;
    if (!hasVoicePreset(item)) voicePreset.parentElement.remove();
    else {
      if (account.key === 'dim') voicePreset.setAttribute('aria-label', 'Dim voice preset');
      voicePreset.parentElement.title = 'Choose the speaking voice for this conversation';
      for (const option of voicePreset.options) option.textContent = 'Voice: ' + option.textContent;
    }
    // A disconnected slot keeps its controls. Only the server can authorize them.
    const original = account.key === list.original;
    if (!original || web || item.kind === 'private_default') form.elements.publicNotes.closest('label').remove();
    let root;
    if (web) {
      for (const name of ['textOutput','voiceOutput']) form.elements[name].closest('label').remove();
      form.elements.replyMode.closest('.profile-picker-field').hidden = true;
      for (const button of form.querySelectorAll('[data-action]')) button.remove();
      section.querySelector('[data-reset-hint]').hidden = true;
    }
    if (web || (original && item.kind === 'group' && ['piwep','curvelab'].includes(item.id))) {
      root = document.createElement('button'); root.type = 'button'; root.className = 'toggle';
      root.dataset.profileRoot = ''; root.textContent = 'Root'; root.title = web ? 'Host administration for Web only' : 'Owner-approved project tasks; no host shell';
      (form.querySelector('[data-openai-account=plus]') || form.querySelector('.format-switches').lastElementChild)?.after(root);
    }
    const toolbar = document.createElement('div'); toolbar.className = 'profile-toolbar';
    form.prepend(toolbar);
    addShowControls(form, item.id);
    toolbar.append(form.querySelector('.grid'), form.elements.toolsOn.closest('.field-heading'), form.querySelector('.memory-grid'), form.querySelector('.actions'));
    const replyHint = section.querySelector('[data-reply-hint]');
    replyHint.id = 'reply-hint-' + item.id;
    form.elements.replyMode.setAttribute('aria-describedby', replyHint.id);
    const pickers = [...toolbar.querySelectorAll('.profile-picker > select')].map(createProfilePicker);
    if (privateConversation) {
      form.elements.groupOn.closest('.number-slot').title = 'Earlier messages in this private conversation';
      form.elements.groupOn.name = 'memory'; // The existing DM gate, not a group-wide switch.
      form.querySelector('[data-dialogue-label]').textContent = web ? 'Memory' : 'Dialogue';
    }
    for (const slot of form.querySelectorAll('.number-slot')) {
      const toggle = slot.querySelector('[type=checkbox]'), count = slot.querySelector('[type=number]');
      if (privateConversation && slot.hasAttribute('data-group-only')) {
        slot.hidden = toggle.disabled = count.disabled = true;
        continue;
      }
      count.id = `${item.id}-${count.name}`;
      toggle.setAttribute('aria-controls', count.id);
      if (web) {
        count.min = '100'; count.max = '200'; count.step = '100';
        section.querySelector('[data-memory-help]').textContent = 'Keep up to 100 or 200 recent dialogue messages. Turning Memory off keeps saved history but does not attach it to new requests.';
        continue;
      }
      toggle.addEventListener('change', () => {
        // Pausing keeps the displayed count. A never-used window starts at one.
        if (toggle.checked && !(count.valueAsNumber > 0)) { count.value = '1'; count.focus(); count.select(); }
      });
      count.addEventListener('input', () => { if (count.validity.valid) toggle.checked = count.valueAsNumber > 0; });
      count.addEventListener('focus', () => count.select());
    }
    if (web) section.querySelector('[data-reset-hint]').textContent = 'New Chat starts a fresh Web chat context. Old Chat reopens retained Web chat history within the saved limit.';
    if (item.kind === 'private_default') section.querySelector('[data-reset-hint]').textContent =
      'New Chat starts a fresh context separately for every guest. Old Chat reopens messages still visible in each guest\'s own Telegram conversation, within the enabled Dialogue window. People never share history. Neither action deletes messages or cancels active replies.';
    for (const model of catalog) {
      const label = model.label || model.name || model.id;
      form.elements.model.add(new Option(label, model.id));
    }
    const tab = document.createElement('a'); tab.className = 'nav-button'; tab.textContent = item.label;
    tab.dataset.profileTab = item.id;
    tab.href = '/profiles?account='+account.key+'&chat=' + encodeURIComponent(item.id);
    tab.addEventListener('click', event => {
      if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault(); selectProfile(item.id, true);
    });
    const editor = { section, form, tab, item, pickers, root, feedback: form.querySelector('.feedback'),
      baseline: null, dirty: false, conflict: false, edits: 0, metadataGeneration: 0 };
    if (root) root.onclick = () => enqueue(async () => {
      const value = root.getAttribute('aria-pressed') !== 'true';
      try {
        apply(await request(endpoint + '/' + encodeURIComponent(item.id), {action:web ? 'root' : 'projectTaskGate', value}));
        message(editor.feedback, '');
      } catch (error) { message(editor.feedback, error.message, true); }
    });
    form.elements.model.addEventListener('change', () => { editor.metadata = updateThinking(editor, form.elements.thinking.value); });
    form.elements.replyMode.addEventListener('change', () => { updateReplyHint(editor); });
    const isText = input => input instanceof HTMLTextAreaElement || input.type === 'number';
    function edited(debounce) {
      editor.dirty = true; editor.edits++;
      if (editor.conflict) return;
      if (debounce) {
        clearTimeout(editor.timer);
        editor.timer = setTimeout(() => flushEditor(editor), editDelay);
      } else flushEditor(editor);
    }
    form.addEventListener('input', event => {
      if (isText(event.target) && !event.isComposing) edited(true);
    });
    form.addEventListener('change', event => { if (!isText(event.target)) edited(false); });
    form.addEventListener('compositionend', event => { if (isText(event.target)) edited(true); });
    form.addEventListener('submit', event => { event.preventDefault(); flushEditor(editor); });
    const historyButtons = [...form.querySelectorAll('[data-action]')];
    for (const button of historyButtons) button.addEventListener('click', () => {
      historyButtons.forEach(control => { control.disabled = true; });
      clearTimeout(editor.timer);
      enqueue(async () => {
        try {
          if (!editor.dirty || await persist(editor, 'save')) await persist(editor, button.dataset.action);
        } finally { historyButtons.forEach(control => { control.disabled = !editor.item.historyAvailable; }); }
      });
    });
    document.querySelector('#profile-tabs').insertBefore(tab,document.querySelector('#back-to-chat'));
    document.querySelector('#profiles').append(section);
    editors.set(item.id, editor);
    return editor;
  }
  let profileRefreshedAt=0;
  function apply(data) {
    profileRefreshedAt=Date.now();
    if (data.revision < revision) return;
    revision = data.revision;
    addressingNames = Array.isArray(data.addressingNames) ? data.addressingNames : null;
    document.querySelector('#title').textContent = label(account); document.title = label(account);
    const dim = account.key === 'dim';
    document.querySelector('#salon-notes').href = dim ? '/nikita/?account=dim' : '/nikita/';
    for (const item of [...data.profiles].sort((a,b) => rank(a) - rank(b))) {
      fill(editors.get(item.id) || createEditor(item), item);
    }
    selectProfile(new URL(location.href).searchParams.get('chat'));
  }
  // Revisions belong to the whole account, so all profile writes share one queue.
  function enqueue(run) {
    pending++;
    writes = writes.then(run).finally(() => { pending--; });
  }
  function flushEditor(editor) {
    clearTimeout(editor.timer);
    if (!editor.dirty || editor.conflict || editor.queued) return;
    editor.queued = true;
    enqueue(async () => {
      editor.queued = false;
      if (editor.dirty) await persist(editor, 'save');
    });
  }
  const flushEdits = () => { for (const editor of editors.values()) flushEditor(editor); };
  async function persist(editor, action) {
    if (editor.conflict) return false;
    try {
      let settings;
      if (action === 'save') {
        let metadata, ready;
        do { metadata = editor.metadata; ready = await metadata; } while (metadata !== editor.metadata);
        if (!ready) return false;
        if (!editor.form.checkValidity()) throw Error('Memory windows must be whole numbers from 0 to 500.');
        settings = currentSettings(editor);
        if (Object.entries(settings).every(([key, value]) => value === editor.item.settings[key])) {
          editor.dirty = false;
          message(editor.feedback, '');
          return true;
        }
      }
      const edits = editor.edits, baseline = editor.baseline;
      const write = () => request(endpoint + '/' + encodeURIComponent(editor.item.id), {
        action, revision: editor.item.kind === 'web' ? editor.item.revision : revision, settings
      });
      let data;
      try { data = await write(); }
      catch (error) {
        if (error.status !== 409) throw error;
        const latest = await request(endpoint);
        apply(latest);
        if (editor.conflict) return false;
        // Retry only when another profile changed; never overwrite this one.
        if (editor.baseline !== baseline) throw Error('This conversation changed elsewhere. Try again.');
        data = await write();
      }
      if (action === 'save' && edits === editor.edits) editor.dirty = false;
      // Acknowledge our own write without replacing text typed while it was in flight.
      if (editor.dirty) editor.baseline = fingerprintOf(data.profiles.find(item => item.id === editor.item.id));
      apply(data);
      message(editor.feedback, action === 'reset' ? 'Fresh context started.' : action === 'restore'
        ? 'Retained history restored.' : '');
      return true;
    } catch (error) { message(editor.feedback, error.message, true); return false; }
  }
  async function sync() {
    if (pending || syncing || document.hidden || window.frameElement?.inert) return;
    syncing = true;
    try { const data = await request(endpoint); if (!pending) { apply(data); message(status, ''); } }
    catch (error) { message(status, error.message, true); }
    finally { syncing = false; }
  }
  async function start() {
    try {
      list=await accounts;account=list.accounts.find(a=>a.key===selected(list));if(!account)throw Error('Unknown account');
      prefix='/api/telegram/accounts/'+account.key;endpoint=prefix+'/profiles';
      const [data, models] = await Promise.all([request(endpoint), request('/api/chat/models')]);
      catalog = models.models; apply(data); message(status, data.profiles.length ? '' : 'No conversations registered.');
      void refreshOpenAIAccount();
      window.addEventListener('pi-screen-show',()=>{ if(Date.now()-profileRefreshedAt>4500)void sync(); void refreshOpenAIAccount(); });
      window.addEventListener('focus',refreshOpenAIAccount);
      setInterval(() => { void sync(); }, 5000);
      document.addEventListener('visibilitychange', () => {
        if (document.hidden) flushEdits();
        else { void sync(); void refreshOpenAIAccount(); }
      });
    } catch (error) { message(status, error.message, true); }
  }
  window.addEventListener('popstate', () => { selectProfile(new URL(location.href).searchParams.get('chat')); });
  window.addEventListener('pi-screen-hide', flushEdits);
  window.addEventListener('beforeunload', event => {
    if (pending || [...editors.values()].some(editor => editor.dirty)) {
      flushEdits(); event.preventDefault(); event.returnValue = '';
    }
  });
  void start();
})();
