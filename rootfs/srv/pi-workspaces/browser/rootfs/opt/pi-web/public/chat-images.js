/* Tool-returned images remain visible even when tool details are hidden. */
(function (global) {
  'use strict';
  let viewer, fullImage, transcript, scrollTop;
  function showImage(preview) {
    if (!viewer) {
      viewer = document.createElement('dialog');
      viewer.className = 'chat-image-viewer';
      viewer.setAttribute('aria-label', 'Image viewer');
      fullImage = document.createElement('img');
      fullImage.tabIndex = 0;
      fullImage.draggable = false;
      fullImage.setAttribute('role', 'button');
      viewer.append(fullImage);
      document.body.append(viewer);
      viewer.addEventListener('click', event => {
        event.stopPropagation();
        if (event.target !== fullImage || viewer.hasAttribute('data-original')) viewer.close();
        else viewer.setAttribute('data-original', '');
      });
      viewer.addEventListener('keydown', event => {
        if (event.key === 'Escape') {
          event.preventDefault();
          event.stopPropagation(); // Do not stop a running chat turn or leave fullscreen.
          viewer.close();
        } else if (event.target === fullImage && (event.key === 'Enter' || event.key === ' ')) {
          event.preventDefault();
          fullImage.click();
        }
      });
      viewer.addEventListener('close', () => {
        if (viewer.open) return;
        fullImage.removeAttribute('src');
        transcript?.scrollTo({ top: scrollTop, behavior: 'instant' });
      });
      window.addEventListener('pi-screen-hide', () => { if (viewer.open) viewer.close(); });
    }
    if (viewer.open) return;
    transcript = preview.closest('#chatMsgs');
    scrollTop = transcript?.scrollTop;
    const background = getComputedStyle(transcript || document.body).backgroundColor;
    viewer.style.backgroundColor = background === 'rgba(0, 0, 0, 0)' ? '' : background;
    viewer.removeAttribute('data-original');
    fullImage.alt = preview.alt;
    fullImage.src = preview.currentSrc || preview.src;
    viewer.showModal();
    viewer.scrollTop = viewer.scrollLeft = 0;
  }
  function render(block, tool) {
    const parent = block.parentElement;
    let gallery = Array.from(parent.children).find(node => node.dataset.imageToolId === String(tool.id));
    const urlPattern = document.body.dataset.projectWindow === 'curvelab'
      ? /^\/curvelab\/api\/chat\/images\/[a-f0-9]{64}\.(png|jpg|webp)$/
      : /^\/api\/chat\/images\/[a-f0-9]{64}\.(png|jpg|webp)$/;
    const images = (tool.images || []).filter(image => urlPattern.test(image.url || '')).slice(0, 4);
    const signature = JSON.stringify(images);
    if (!images.length) { gallery?.remove(); return; }
    if (gallery?.dataset.signature === signature) return;
    if (!gallery) {
      gallery = document.createElement('div'); gallery.className = 'chat-tool-images';
      gallery.dataset.imageToolId = String(tool.id); block.after(gallery);
    }
    gallery.dataset.signature = signature; gallery.replaceChildren();
    for (const image of images) {
      const figure = document.createElement('figure');
      const label = image.target === 'chat' ? 'Chat screenshot' : image.target === 'curvelab' ? 'CurveLab test preview' : 'Tool image';
      const at = Number(image.capturedAt);
      const description = label + (image.source === 'agent-browser' ? ' · Agent browser' : '') +
        (Number.isFinite(at) && at > 0 ? ' · ' + new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' }).format(at) : '');
      const link = document.createElement('a'); link.href = image.url; link.target = '_blank'; link.rel = 'noopener';
      link.title = description + ' · View image'; link.setAttribute('aria-label', link.title);
      const img = document.createElement('img'); img.alt = label; img.loading = 'lazy'; img.decoding = 'async'; img.src = image.url;
      img.onerror = () => { img.remove(); link.textContent = 'Image unavailable. Open the original to check access.'; };
      link.addEventListener('click', event => {
        if (!img.isConnected || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        showImage(img);
      });
      link.append(img); figure.append(link); gallery.append(figure);
    }
  }
  global.PiWebChatImages = { render };
})(window);
