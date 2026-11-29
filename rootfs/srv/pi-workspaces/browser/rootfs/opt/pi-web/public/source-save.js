(() => {
  'use strict';
  // Keep the user's click attached to a native attachment download. The server
  // supplies the archive filename; do not buffer private backups in a Blob.
  const link = document.createElement('a');
  link.className = 'us-save';
  link.textContent = 'Save';
  link.title = 'Download a private recovery backup';
  link.href = '/api/project/download/source';
  link.download = '';
  link.style.textDecoration = 'none';
  function mount() {
    const usage = document.getElementById('chatUsage');
    const model = usage?.querySelector('.us-model');
    if (usage && link.parentNode !== usage) usage.insertBefore(link, model || usage.firstChild);
  }
  new MutationObserver(mount).observe(document.body, { childList: true, subtree: true });
  mount();
})();
