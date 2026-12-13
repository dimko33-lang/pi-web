import type { ExtensionAPI } from '@earendil-works/pi-coding-agent';
import { request } from 'node:http';
import { writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { publicBrowser, registerBrowser, registerDelivery, webAttachment } from './browser.ts';
import { bindRegistry, scopedTools, toolsForGrants } from './registry.ts';

// Private chat capture remains a separate authorization scope, with its native per-turn capability.
function captureChat(signal?: AbortSignal): Promise<any> {
  const url = new URL(process.env.PI_WEB_VISION_ENDPOINT!);
  if (url.protocol !== 'http:' || url.hostname !== '127.0.0.1' || url.pathname !== '/api/vision/capture') throw Error('Invalid local vision endpoint');
  const deadline = AbortSignal.timeout(35_000);
  return new Promise((resolve,reject) => {
    const req = request(url,{method:'POST',signal:signal ? AbortSignal.any([signal,deadline]) : deadline,
      headers:{Authorization:'Bearer '+process.env.PI_WEB_VISION_TOKEN,'Content-Type':'application/json'}}, res => {
      const chunks:Buffer[] = []; let size = 0;
      res.on('error',reject);
      res.on('data',chunk => {
        if ((size += chunk.length) > 12*1024*1024) req.destroy(Error('Chat screenshot exceeds its byte budget'));
        else chunks.push(chunk);
      });
      res.on('end',() => {
        try {
          const result = JSON.parse(Buffer.concat(chunks).toString('utf8'));
          if (res.statusCode !== 200 || result.error) throw Error(result.error || 'Chat capture failed');
          resolve(result);
        } catch (error) { reject(error); }
      });
    });
    req.on('error',reject); req.end('{"target":"chat"}');
  });
}

export default function(pi: ExtensionAPI) {
  const chat = !!(process.env.PI_WEB_VISION_TOKEN && process.env.PI_WEB_VISION_ENDPOINT);
  const hosted = chat || process.env.PI_SCOPED_TOOLS !== undefined;
  const allowed = hosted ? scopedTools() : new Set(toolsForGrants('public_browser','turn_artifact'));
  // The host extension does not replace the terminal's local/native tool configuration.
  const permits = hosted ? bindRegistry(pi, allowed) : (name: string) => allowed.has(name);
  if (!permits('browser')) return;
  const socket = process.env.PI_BROWSER_SOCKET || '/run/nikita-web/worker.sock';
  const recovery = process.env.PI_WEB_TASK_RECOVERY === '1';
  const result = registerBrowser(pi,chat && !recovery ? ['public','chat'] : ['public'],(args,signal) => {
    if (recovery && (args.operation !== 'read' || Object.keys(args).some(key=>key!=='operation' && key!=='url'))) {
      throw Error('Task recovery allows public reads only');
    }
    return args.target === 'chat' ? captureChat(signal) : publicBrowser(socket,args,signal);
  });
  if (recovery) return;
  if (!permits('deliver_file')) return;
  registerDelivery(pi,async ({artifactId},signal) => {
    signal?.throwIfAborted();
    const artifact = result.take(artifactId);
    if (hosted) return webAttachment(artifact);
    const extension = artifact.mimeType === 'image/png' ? 'png' : 'jpg';
    const name = `browser-${artifactId}.${extension}`;
    await writeFile(join(process.cwd(),name),Buffer.from(artifact.data,'base64'),{flag:'wx',mode:0o600,signal});
    return {content:[{type:'text',text:`File saved in the current workspace: ${name}`}],details:{attachment:{name}}};
  });
}
