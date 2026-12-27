// node --experimental-transform-types --test tests/g086-recovery.unit.mjs
import { afterEach, test } from 'node:test';
import assert from 'node:assert/strict';
import { acknowledge, chatDraft, clearChat, submission, track } from '../src/chatRecovery.ts';
import { watchSession } from '../src/sessionRecovery.ts';
import { api, ApiError, invalidateRequests, RequestStopped } from '../src/api.ts';

const data = new Map();
globalThis.sessionStorage = {
  getItem: key => data.get(key) ?? null,
  setItem: (key, value) => data.set(key, value),
  removeItem: key => data.delete(key),
};
globalThis.window = new EventTarget();
const originalFetch = globalThis.fetch;
afterEach(() => { clearChat(); data.clear(); globalThis.fetch = originalFetch; });

test('remount preserves unsent text and retry identity, never writes clinical text to storage', () => {
  const draft = chatDraft('patient-A');
  draft.text = 'Panadol 500 mg';
  assert.equal(chatDraft('patient-A').text, draft.text);
  const sent = submission(draft, 'w1', 2, draft.text);
  assert.ok(sent);
  const restored = chatDraft('patient-A');
  assert.equal(submission(restored, 'w1', 3, restored.text), sent);
  assert.equal(sent.revision, 2);
  assert.equal(submission(restored, 'w1', 3, 'other'), null);
  assert.ok(!JSON.stringify([...data]).includes('Panadol'));
  assert.equal(JSON.parse(data.get('patient-A:pending')).key, sent.key);
  restored.text = 'a later edit';
  acknowledge(restored, sent);
  assert.equal(restored.text, 'a later edit');
  assert.ok(!data.has('patient-A:pending'));
  assert.notEqual(submission(restored, 'w1', 3, sent.text).key, sent.key);
});

test('a committed POST cannot acquire a fresh key while GET fails, rejected inference keeps the draft', () => {
  const draft = chatDraft('patient-A');
  draft.text = 'Alpha';
  const sent = submission(draft, 'w1', 1, draft.text);
  sent.accepted = true;
  assert.equal(submission(chatDraft('patient-A'), 'w1', 2, 'Alpha'), sent);
  sent.errorCode = 'PROVIDER';
  acknowledge(draft, sent);
  assert.equal(draft.text, 'Alpha');
  assert.equal(draft.pending, null);
});

test('identity switch and expiry purge memory and ignore late callbacks', () => {
  const old = chatDraft('A');
  old.text = 'private';
  const pending = submission(old, 'w', 1, old.text);
  assert.equal(chatDraft('B').text, '');
  assert.equal(old.text, '');
  assert.equal(old.pending, null);
  track(old, pending);
  assert.equal(data.size, 0);
  assert.equal(chatDraft('A').text, '');
  clearChat();
  assert.equal(chatDraft('A').pending, null);
});

test('storage blocked still retains the draft and request in the current tab', () => {
  const storage = globalThis.sessionStorage;
  try {
    globalThis.sessionStorage = undefined;
    const draft = chatDraft('no-storage');
    draft.text = 'Alpha';
    const sent = submission(draft, 'w1', 1, draft.text);
    assert.equal(chatDraft('no-storage').pending, sent);
    assert.equal(chatDraft('no-storage').text, 'Alpha');
  } finally { globalThis.sessionStorage = storage; }
});

test('only a current 401 expires the session, never a transient failure or late response', async () => {
  let expired = 0;
  window.addEventListener('auth:expired', () => expired++);
  for (const status of [500, 502, 503, 504, 403]) {
    globalThis.fetch = async () => new Response('', { status });
    await assert.rejects(api('/protected'), ApiError);
  }
  globalThis.fetch = async () => { throw new TypeError('offline'); };
  await assert.rejects(api('/protected'), TypeError);
  globalThis.fetch = async () => new Response('', { status: 401 });
  const stale = api('/protected');
  invalidateRequests();
  await assert.rejects(stale, RequestStopped);
  assert.equal(expired, 0);
  await assert.rejects(api('/protected'), ApiError);
  assert.equal(expired, 1);
});

test('timeout includes reading the body after headers', async () => {
  globalThis.fetch = async (_, {signal}) => ({ status: 200, ok: true,
    json: () => new Promise((_, reject) => signal.addEventListener('abort', () => reject(new Error('aborted')))) });
  await assert.rejects(api('/protected', {timeoutMs: 10}), e => e instanceof RequestStopped && e.reason === 'timeout');
});

test('35 seconds offline masks the workspace, restores the same session and never auto-submits', async t => {
  t.mock.timers.enable({apis: ['setTimeout', 'setInterval']});
  Object.assign(window, { setTimeout, clearTimeout, setInterval, clearInterval });
  const draft = chatDraft('A');
  draft.text = 'unsent';
  let online = true, status = 'loading', checks = 0, expired = 0;
  const stop = watchSession({
    active: () => status !== 'loading', revision: () => 1,
    async check() { checks++; if (!online) throw new ApiError(503, 'offline'); return 'A'; },
    ready(user) { assert.equal(user, 'A'); status = 'ready'; },
    expired() { expired++; clearChat(); },
    offline() { status = 'recovering'; },
  });
  await Promise.resolve();
  online = false;
  for (let second = 1; second <= 35; second++) {
    t.mock.timers.tick(1000);
    await Promise.resolve();
    assert.equal(status, second < 30 ? 'ready' : 'recovering');
    assert.equal(chatDraft('A').text, 'unsent');
  }
  online = true;
  t.mock.timers.tick(5000);
  await Promise.resolve();
  assert.equal(status, 'ready');
  assert.ok(checks >= 3 && checks <= 6);
  assert.equal(expired, 0);
  assert.equal(chatDraft('A').text, 'unsent');
  stop();
});

test('cold session retries after a network error, stops on 401 and ignores stale success', async t => {
  t.mock.timers.enable({apis: ['setTimeout', 'setInterval']});
  Object.assign(window, { setTimeout, clearTimeout, setInterval, clearInterval });
  let revision = 0, calls = 0, ready = 0, expired = 0, resolve;
  const stop = watchSession({
    active: () => ready > 0 && expired === 0, revision: () => revision,
    async check() {
      calls++;
      if (calls === 1) throw new TypeError('network');
      if (calls === 3) return new Promise(done => { resolve = done; });
      if (calls === 4) throw new ApiError(401, 'expired');
      return 'same';
    },
    ready() { ready++; }, expired() { expired++; revision++; }, offline() {},
  });
  await Promise.resolve();
  t.mock.timers.tick(1000);
  await Promise.resolve();
  assert.equal(ready, 1);
  window.dispatchEvent(new Event('focus'));
  window.dispatchEvent(new Event('online'));
  assert.equal(calls, 3);
  revision++;
  resolve('old identity');
  await new Promise(done => setImmediate(done));
  assert.equal(ready, 1);
  window.dispatchEvent(new Event('focus'));
  await Promise.resolve();
  assert.equal(expired, 1);
  t.mock.timers.tick(60000);
  assert.equal(calls, 4);
  stop();
});
