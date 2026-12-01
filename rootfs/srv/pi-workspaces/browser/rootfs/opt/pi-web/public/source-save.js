(() => {
  'use strict';
  // Keep the user's click attached to a native attachment download. The server
  // supplies the archive filename; do not buffer private backups in a Blob.
  const link = document.createElement('a');
  link.className = 'us-save';
  link.textContent = 'Backup';
  link.title = 'Download a private recovery backup';
  link.href = '/api/project/download/source';
  link.download = '';
  link.style.textDecoration = 'none';
  const marker = 'pi_save_ready';
  const clearMarker = () => { document.cookie = `${marker}=; Path=/; Max-Age=0; Secure; SameSite=Strict`; };
  let pending = false;
  link.addEventListener('click', event => {
    if (pending) { event.preventDefault(); return; }
    clearMarker();
    pending = true;
    link.textContent = 'Preparing…';
    link.setAttribute('aria-disabled', 'true');
    const deadline = Date.now() + 310000;
    const poll = setInterval(() => {
      const ready = document.cookie.split('; ').includes(`${marker}=1`);
      if (!ready && Date.now() < deadline) return;
      clearInterval(poll);
      pending = false;
      link.textContent = 'Backup';
      link.removeAttribute('aria-disabled');
      if (!ready) window.PiWebNotice?.show('Download not confirmed. Check your browser downloads.');
    }, 400);
  });
  function mount() {
    const usage = document.getElementById('chatUsage');
    const model = usage?.querySelector('.us-model');
    if (model && link.parentNode !== usage) usage.insertBefore(link, model);
  }
  new MutationObserver(mount).observe(document.body, { childList: true, subtree: true });
  mount();
})();
