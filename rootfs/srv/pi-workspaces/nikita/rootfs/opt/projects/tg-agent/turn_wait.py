"""Read Pi's JSON stream to completion. The watchdog measures silence, not turn duration."""
import asyncio
from dataclasses import dataclass, field
import json
import os
import re
import signal
from typing import Optional

DEFAULT_IDLE_SECONDS = 1200


def idle_seconds():
    value = os.environ.get('NIKITA_PI_IDLE_SECONDS', str(DEFAULT_IDLE_SECONDS))
    if not value.isascii() or not value.isdecimal() or len(value) > 7:
        raise ValueError('NIKITA_PI_IDLE_SECONDS must be 0–9999999 seconds (0 disables the watchdog)')
    return int(value)


class PiIdleTimeout(TimeoutError):
    def __init__(self, seconds):
        self.seconds = seconds
        super().__init__(f'Pi produced no progress for {seconds:g} seconds. This request was stopped.')


# Native Pi errors may echo arguments or page data. Translate only known messages into log codes.
_BROWSER_ERRORS = {
    'Tool not permitted in this conversation': 'policy_denied',
    'Tools are disabled for this conversation': 'tools_off',
    'Tool browser not found': 'not_registered',
    'Invalid scoped screenshot request': 'scope_arguments',
    'A current project grant is required for worktree previews': 'project_grant',
    'The browser scope ended or access expired': 'scope_expired',
    'Provide a public URL and include script only for evaluate': 'public_arguments',
    'Invalid browser operation': 'worker_arguments',
    'Invalid URL': 'url_invalid',
    'Only public HTTP(S) URLs without credentials are allowed': 'url_scheme_or_credentials',
    'Only standard web ports are allowed': 'url_port',
    'Private/local network addresses are not allowed': 'egress_denied',
    'Public browser network policy is not loaded': 'egress_unavailable',
    'Invalid viewport': 'viewport',
    'No HTTP response from the public page': 'navigation_no_response',
    'Only text/HTML pages are supported, not file downloads': 'content_type',
    'Browser job cancelled or timed out': 'worker_cancel_or_timeout',
    'Web job unavailable, busy, or timed out; do not claim successful verification.': 'worker_unavailable',
    'Browser operation failed or exceeded its time budget.': 'chromium_failed_or_timeout',
    'Chromium could not start': 'chromium_launch',
    'Browser DNS lookup failed': 'dns_failed',
    'Browser navigation timed out': 'navigation_timeout',
    'Browser navigation failed': 'navigation_failed',
    'Page JavaScript timed out': 'evaluate_timeout',
    'Page JavaScript failed; new network requests are blocked during evaluate': 'evaluate_failed',
    'Browser screenshot timed out': 'screenshot_timeout',
    'Browser screenshot failed': 'screenshot_failed',
    'Browser returned invalid image bytes': 'invalid_image',
    'Invalid JPEG from the browser worker': 'invalid_jpeg',
    'Screenshot exceeds the image byte budget; use a smaller viewport': 'image_budget',
    'This turn has reached its retained artifact byte budget': 'artifact_budget',
    'Tool output too large': 'response_budget',
    'Tool timeout': 'bridge_timeout',
    'Cancelled': 'cancelled',
    'Operation aborted': 'aborted',
    'Нет доступа.': 'bridge_denied',
}


def browser_error_code(parts):
    text = next((p.get('text') for p in parts if isinstance(p, dict) and p.get('type') == 'text'), '')
    if not isinstance(text, str):
        return 'unclassified'
    for prefix, code in (
        ('Validation failed for tool "browser":', 'pi_argument_validation'),
        ('Identical tool call repeated without new input.', 'no_progress'),
        ('The active model does not accept images.', 'vision_unavailable'),
        ('No readable page content appeared before the deadline.', 'no_readable_content'),
        ('connect ENOENT ', 'bridge_socket_missing'),
        ('connect ECONNREFUSED ', 'bridge_socket_refused'),
        ('connect EACCES ', 'bridge_socket_denied'),
    ):
        if text.startswith(prefix):
            return code
    if re.fullmatch(r'Website returned HTTP [45][0-9]{2}', text):
        return 'http_' + text[-3:]
    return _BROWSER_ERRORS.get(text, 'unclassified')


@dataclass
class PiReply:
    text: str = ''
    failed: Optional[str] = None
    settled: bool = False
    stderr: bytes = b''
    used_tools: bool = False
    stop_reason: str = 'none'
    assistant_messages: int = 0
    tool_errors: int = 0
    terminated_tools: int = 0
    browser_errors: dict = field(default_factory=dict)
    tool_calls: dict = field(default_factory=dict)

    def observe_tool(self, event):
        start = event['type'] == 'tool_execution_start'
        self.used_tools = True
        failed = not start and event.get('isError') is True
        self.tool_errors += int(failed)
        result = event.get('result')
        if not start and isinstance(result, dict) and result.get('terminate') is True:
            self.terminated_tools += 1
        name = event.get('toolName')
        if name not in ('browser', 'deliver_file'):
            return
        counts = self.tool_calls.setdefault(name, dict(calls=0, results=0, errors=0, text=0, images=0))
        if start:
            counts['calls'] += 1
        else:
            counts['results'] += 1
            counts['errors'] += int(failed)
            parts = result.get('content') if isinstance(result, dict) else None
            if isinstance(parts, list):
                counts['text'] += sum(p.get('type') == 'text' for p in parts if isinstance(p, dict))
                counts['images'] += sum(p.get('type') == 'image' for p in parts if isinstance(p, dict))
            if failed and name == 'browser':
                code = browser_error_code(parts if isinstance(parts, list) else ())
                self.browser_errors[code] = self.browser_errors.get(code, 0) + 1

    def outcome(self, code, *, silence=None, accepted=False, delivery_uncertain=False):
        if delivery_uncertain:
            return 'delivery_uncertain'
        if code or self.failed or not self.settled:
            return 'pi_error'
        if self.text == silence:
            return 'intentional_silence'
        if self.text:
            return 'answered'
        if accepted:
            return 'tool_delivery'
        return 'tool_error' if self.tool_errors else 'empty_reply'


async def reap_pi(proc):
    """The caller gives Pi a dedicated process group. Also reap descendants on cancellation."""
    try: os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError: pass
    async def drain(stream):
        if stream is not None:
            while await stream.read(65536): pass
    await asyncio.gather(drain(proc.stdout), drain(proc.stderr), proc.wait())


async def collect_pi(proc, prompt, *, idle=None, on_event=None):
    """Consume stdout while writing stdin/draining stderr. Only the scoped web sink sees deltas."""
    seconds = idle_seconds() if idle is None else idle

    async def progress(awaitable):
        try:
            return await asyncio.wait_for(awaitable, seconds or None)
        except asyncio.TimeoutError as exc:
            raise PiIdleTimeout(seconds) from exc

    async def write_prompt():
        try:
            proc.stdin.write(prompt.encode()); await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass  # Use the child's actual exit status/diagnostic.
        finally:
            proc.stdin.close()

    async def stderr_tail():
        tail = b''
        if proc.stderr is not None:
            while chunk := await proc.stderr.read(8192):
                tail = (tail + chunk)[-4000:]
        return tail

    writer = asyncio.create_task(write_prompt()); errors = asyncio.create_task(stderr_tail())
    result = PiReply()
    try:
        while line := await progress(proc.stdout.readline()):
            event = json.loads(line)
            kind = event.get('type')
            if on_event and (kind in ('tool_execution_start', 'tool_execution_update', 'tool_execution_end') or
                    (kind == 'message_update' and event.get('assistantMessageEvent', {}).get('type') in ('text_delta','thinking_delta','thinking_start'))):
                # Forward Pi's I/O events, never provider request/response payloads.
                output = {k:event[k] for k in ('type','toolCallId','toolName','args','result','partialResult',
                    'isError','durationMs') if k in event}
                if kind == 'message_update':
                    part = event['assistantMessageEvent']
                    output['assistantMessageEvent'] = {'type':part['type'], 'delta':part.get('delta', '')}
                await on_event(output)
            if kind in ('tool_execution_start', 'tool_execution_end'):
                result.observe_tool(event)
            if kind == 'message_end' and event.get('message', {}).get('role') == 'assistant':
                result.assistant_messages += 1
                message = event['message']; content = message.get('content', [])
                reason = message.get('stopReason')
                result.stop_reason = reason if reason in ('stop', 'length', 'toolUse', 'error', 'aborted') else 'unknown'
                if any(c.get('type') == 'toolCall' for c in content): result.used_tools = True
                if reason in ('error', 'aborted'):
                    result.failed = message.get('errorMessage') or 'Model failed'
                elif not any(c.get('type') == 'toolCall' for c in content):
                    result.failed = None
                    text = '\n'.join(c['text'] for c in content if c.get('type') == 'text').strip()
                    if message.get('stopReason') == 'length':
                        text = (text + '\n\n[The model reached its output limit. Ask to continue.]').strip()
                    if text: result.text = text
            elif event.get('type') == 'agent_settled':
                result.settled = not event.get('aborted', False)
        await progress(writer); await progress(proc.wait()); result.stderr = await progress(errors)
        return result
    finally:
        for task in (writer, errors):
            if not task.done(): task.cancel()
        await asyncio.gather(writer, errors, return_exceptions=True)


def runner_client(ticket):
    """Lend the existing Pi pipes to the existing socket runner without relaying model data."""
    import array
    import socket
    import sys

    with socket.socket(socket.AF_UNIX) as conn:
        conn.connect('/run/curvelab-runner.sock')
        header = json.dumps({'pi_turn': ticket}).encode() + b'\n'
        count = conn.sendmsg([header], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array('i', (0, 1, 2)))])
        conn.sendall(header[count:])
        result = json.loads(conn.makefile('rb').readline(512))
    if not isinstance(result, dict) or type(result.get('exit')) is not int:
        print('Isolated Pi launch unavailable', file=sys.stderr)
        return 1
    return result['exit'] if 0 <= result['exit'] <= 255 else 1


if __name__ == '__main__':
    import sys

    raise SystemExit(runner_client(sys.argv[1]))
