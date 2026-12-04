import assert from 'node:assert/strict';
import { existsSync, mkdtempSync, readdirSync, readFileSync, writeFileSync, rmSync, statSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const root = mkdtempSync(join(tmpdir(), 'ai-lab-pi-office-'));
process.env.HERMES_HOME = root;
process.env.AI_MODEL_LAB_ROOT = resolve('.');
process.env.AI_MODEL_LAB_PYTHON = 'python3';
process.env.AI_MODEL_LAB_MODEL_ALIAS = 'blend-q4';
process.env.AI_MODEL_LAB_API_URL = 'http://127.0.0.1:8081/v1';
process.env.AI_MODEL_LAB_WORKSPACE = process.cwd();
process.env.AI_MODEL_LAB_NETWORK_MODE = 'online';
const { default: extension, publishOfficeEvent } = await import(pathToFileURL(resolve('extensions/pi-office-bridge.js')).href);
const events = new Map();
const mcpServers = [];
extension({
  on(type, fn) { events.set(type, fn); },
  registerMcpServer(name, config) { mcpServers.push({ name, config }); },
});
assert.equal(mcpServers.length, 1);
assert.equal(mcpServers[0].name, 'ai_model_lab_tools');
assert.equal(mcpServers[0].config.args[0], resolve('agent_tools_mcp.py'));
assert.equal(mcpServers[0].config.env.AI_MODEL_LAB_MODEL_ALIAS, 'blend-q4');
const session = { sessionManager: { getSessionId: () => 'session-123' } };
const send = (type, payload = {}, ctx = session) => events.get(type)(payload, ctx);
const list = () => readdirSync(join(root, 'pixel-office', 'inbox')).filter(f => f.endsWith('.json'));
const read = () => list().sort().map(f => {
  const text = readFileSync(join(root, 'pixel-office', 'inbox', f), 'utf8');
  const record = JSON.parse(text);
  assert.equal(record.version, 1);
  assert.equal(record.event.platform, 'pi');
  assert.equal(record.epoch, 'initial');
  assert.equal(record.event.session_id, 'pi:session-123');
  assert.match(record.writer_id, /^[a-f0-9]{32}$/);
  assert.match(record.created_ns, /^\d{19,20}$/);
  assert.equal(statSync(join(root, 'pixel-office', 'inbox', f)).mode & 0o777, 0o600);
  return record.event;
});

assert.equal(existsSync(join(root, 'pixel-office', 'inbox')), false); // factory does not publish
assert.ok(events.has('agent_settled'));
assert.ok(events.has('tool_call'));
const approvals = [];
const denied = await events.get('tool_call')({
  toolName: 'mcp__ai_model_lab_tools__skillspector_scan',
  input: { target: 'skills/example' },
}, {
  hasUI: true,
  ui: { confirm: async (title, message) => { approvals.push({ title, message }); return false; } },
});
assert.equal(denied.block, true);
assert.equal(approvals.length, 1);
assert.match(approvals[0].message, /OSV.dev/);
const allowed = await events.get('tool_call')({
  toolName: 'mcp__ai_model_lab_tools__open_code_review',
  input: { repo_path: '.' },
}, { hasUI: true, ui: { confirm: async () => { throw new Error('OCR must not prompt'); } } });
assert.equal(allowed, undefined);
await send('session_start');
await send('agent_start');
await send('tool_execution_start', { toolName: 'read', toolCallId: 'tool-1', args: { path: '/secrets/.env' } });
await send('tool_execution_end', { toolName: 'read', toolCallId: 'tool-1', isError: false, durationMs: 82, result: { content: 'PRIVATE' } });
await send('ui_prompt_start', { title: 'Sensitive approval title' });
await send('ui_prompt_end');
await send('agent_settled', { aborted: false });
await send('session_shutdown', { reason: 'quit' });
const out = read();
assert.deepEqual(out.map(e => e.event), ['session_start','session_busy','tool_start','tool_end','input_request','input_response','session_idle','session_end']);
assert.equal(out[3].duration_ms, 82);
assert.equal(out[3].status, 'completed');
assert.equal(out[4].request_id, out[5].request_id);
const encoded = JSON.stringify(out);
assert.ok(!encoded.includes('PRIVATE') && !encoded.includes('/secrets') && !encoded.includes('Sensitive'));

// Pi emits multiple settle/agent runs; bridge does not mark idle on agent_end.
assert.equal(events.has('agent_end'), false);
assert.equal(read().length, 8);
// On switch, a new session is observed with its own identity.
await send('session_start', {}, { sessionManager: { getSessionId: () => 'session-new' } });
const newer = list().sort().map(f => JSON.parse(readFileSync(join(root, 'pixel-office', 'inbox', f),'utf8')).event);
assert.equal(newer.at(-1).session_id, 'pi:session-new');

// Reset epoch observed atomically before next event.
writeFileSync(join(root, 'pixel-office', 'event-epoch'), JSON.stringify({ version: 1, reset: true, epoch: 'reset-123' }));
const at = publishOfficeEvent({ event: 'session_start', session_id: 'pi:test' });
assert.equal(JSON.parse(readFileSync(at, 'utf8')).epoch, 'reset-123');
rmSync(root, { recursive: true, force: true });
console.log('Pi Office Bridge event contract: OK');
