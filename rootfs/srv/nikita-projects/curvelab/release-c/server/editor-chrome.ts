// Deployment-owned controls are not built into portable editor HTML.
const chatLink = process.env.EDITOR_CHAT_URL || '';
if (chatLink && !/^https:\/\/t\.me\/(?:\+[A-Za-z0-9_-]+|[A-Za-z][A-Za-z0-9_]{4,})$/.test(chatLink)) {
  throw new Error('Invalid EDITOR_CHAT_URL');
}

export function renderEditorChrome(html: string) {
  return html.replace('<!-- editor-chat-link -->', chatLink
    ? `<a class="tb-btn tb-chat" id="btnChatLink" href="${chatLink}" target="_blank" rel="noopener noreferrer">Chat</a>` : '');
}
