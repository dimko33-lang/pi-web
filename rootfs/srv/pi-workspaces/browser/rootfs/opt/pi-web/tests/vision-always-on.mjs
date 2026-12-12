import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import http from 'node:http';
import { once } from 'node:events';
import { createVision } from '../server/vision.ts';
import { createChatImages } from '../server/chat-images.ts';

const temporary = await fs.mkdtemp(path.join(os.tmpdir(), 'pi-web-capture-'));
const server = http.createServer((req, res) => {
  if (req.url === '/api/chat/history') { res.setHeader('Content-Type', 'application/json'); return res.end('{"messages":[]}'); }
  res.end('<!doctype html><title>Chat capture fixture</title><div id="drawerChat"><h1>Visible screenshot fixture</h1><div id="chatMsgs"></div><textarea id="chatInput"></textarea></div><script>fetch("/api/chat/history")</script>');
});
server.listen(0, '127.0.0.1'); await once(server, 'listening');
try {
  const vision = createVision({ origin: 'http://127.0.0.1:' + server.address().port });
  const turn = vision.beginTurn('authenticated-cookie');
  const authorized = cookie => cookie === 'authenticated-cookie';
  const image = await vision.screenshot(turn.token, 'chat', authorized);
  const bytes = Buffer.from(image.data, 'base64');
  assert.equal(bytes.subarray(1, 4).toString(), 'PNG');
  const store = createChatImages(temporary);
  const previews = store.fromResult({ content: [{ type: 'image', data: image.data, mimeType: image.mimeType }], details: { capture: image } });
  assert.equal(previews.length, 1, 'Captured PNG must enter the existing visible chat-image pipeline');
  assert.equal(previews[0].target, 'chat');
  await assert.rejects(vision.screenshot(turn.token, 'chat', () => false), /authenticated/);
  await assert.rejects(vision.screenshot(turn.token, 'editor', authorized), /target/);
  vision.endTurn(turn.token);
  await assert.rejects(vision.screenshot(turn.token, 'chat', authorized), /active turn/);
  console.log('Automatic capture: real browser PNG without an enable step, visible chat preview, authentication, target restriction and turn revocation passed. No model calls.');
} finally {
  await new Promise(resolve => server.close(resolve));
  await fs.rm(temporary, { recursive: true, force: true });
}
