(() => {
  'use strict';
  let dialog;
  const pending = [];
  function showNext() {
    if (!dialog || dialog.open || !pending.length) return;
    const { message, error } = pending.shift();
    dialog.classList.toggle('is-error', error);
    dialog.querySelector('.notice-message').textContent = message;
    dialog.showModal();
  }
  function show(message, error = false) {
    pending.push({ message: String(message), error });
    if (!dialog) {
      dialog = document.createElement('dialog');
      dialog.className = 'pi-web-notice';
      dialog.setAttribute('aria-label', 'Chat notification');
      const text = document.createElement('p');
      text.className = 'notice-message';
      text.id = 'pi-web-notice-message';
      dialog.setAttribute('aria-describedby', text.id);
      const close = document.createElement('button');
      close.type = 'button';
      close.textContent = 'Close';
      close.autofocus = true;
      close.addEventListener('click', () => dialog.close());
      dialog.append(text, close);
      dialog.addEventListener('close', showNext);
      document.body.append(dialog);
    }
    showNext();
  }
  window.PiWebNotice = { show };
})();
