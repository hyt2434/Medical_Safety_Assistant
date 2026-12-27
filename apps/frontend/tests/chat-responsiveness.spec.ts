import { test, expect } from './coverage';
import type { Page, Route } from '@playwright/test';
import { login } from './intake-fixture';

// G4 responsiveness with a mocked intake API: pending reply wording, stopping the wait, a single
// submission per question, friendly provider failures, and history/medication cards kept.
const workflow = '11111111-1111-4111-8111-111111111111';
type Message = { id: string; role: string; text_content: string; input_source: string; display_blocks?: unknown[] };

function review(revision: number, assistant = '', blocks: unknown[] = []) {
  return { workflow_id: workflow, revision, state: 'COLLECTING', assistant_message: assistant, entries: [],
           route: null, display_blocks: blocks, missing_blockers: [], error_code: null, qa_results: [] };
}

const card = { type: 'medication_card', name: 'Panadol Extra', dosage_form: 'Viên nén', ingredients: 'paracetamol, caffeine',
               strength: 'paracetamol 500mg; caffeine 65mg', registration: 'VD-1', manufacturer: 'Nhà sản xuất A',
               source: 'Danh mục thuốc đăng ký', content_review: 'PENDING_QUALIFIED_CLINICAL_REVIEW' };

async function mockChat(page: Page, answer: (route: Route, text: string, call: number) => Promise<void>, assistant = 'warming') {
  const state = { revision: 1, posts: [] as string[], keys: [] as string[], messages: [
    { id: 'm1', role: 'USER', text_content: 'Panadol Extra là thuốc gì?', input_source: 'TEXT' },
    { id: 'm2', role: 'ASSISTANT', text_content: 'Panadol Extra có hoạt chất: paracetamol, caffeine.', input_source: 'TEXT', display_blocks: [card] },
  ] as Message[] };
  const finished = new Set<string>();
  const details = (key: string | null) => ({ turn: key ? { key, status: finished.has(key) ? 'completed' : 'unknown',
    workflow_id: workflow, revision: state.revision } : null, review: review(state.revision), conversation_id: 'c1', messages: state.messages, entry_sources: {}, assessment: null });
  await page.route('**/api/reference/medications?*', route => route.fulfill({ json: { medications: [], dataset_build: null } }));
  await page.route('**/api/v1/intake/**', async route => {
    const request = route.request(); const path = new URL(request.url()).pathname;
    if (path.endsWith('/capabilities')) return route.fulfill({ json: { persistent_intake: true, assistant } });
    if (request.method() === 'GET') {
      if (path.endsWith('/details')) return route.fulfill({ json: details(new URL(request.url()).searchParams.get('request_key')) });
      if (path.endsWith('/voice')) return route.fulfill({ json: { workflow_id: workflow, revision: state.revision, error_code: null, retry_allowed: true, draft: null } });
      return route.fulfill({ json: review(state.revision) });
    }
    if (path.endsWith('/workflows')) return route.fulfill({ json: review(state.revision) });
    if (path.endsWith('/messages')) {
      const text = request.postDataJSON().text as string;
      state.posts.push(text); state.keys.push(request.postDataJSON().request_key as string);
      return answer(route, text, state.posts.length);
    }
    throw new Error('Unexpected intake request ' + path);
  });
  return { state, reply: (text: string, assistantText: string, blocks: unknown[] = []) => {
    state.revision += 1;
    finished.add(state.keys.at(-1)!);
    state.messages.push({ id: `u${state.revision}`, role: 'USER', text_content: text, input_source: 'TEXT' },
                        { id: `a${state.revision}`, role: 'ASSISTANT', text_content: assistantText, input_source: 'TEXT', display_blocks: blocks });
    return review(state.revision, assistantText, blocks);
  } };
}

async function openChat(page: Page) {
  await login(page);
  await page.goto('/chat');
  const log = page.getByRole('log', { name: 'Hội thoại đã lưu' });
  return log;
}

test('pending reply, stop waiting, single submission and preserved history', { tag: ["@UC-11", "@F-11.0"] }, async ({ page }) => {
  let release: (() => void) | null = null;
  const mock = await mockChat(page, async (route, text, call) => {
    if (call === 1) {  // Never answered: the user stops waiting.
      await new Promise<void>(resolve => { release = resolve; });
      return route.abort().catch(() => undefined);
    }
    await new Promise(resolve => setTimeout(resolve, 1500));
    return route.fulfill({ json: mock.reply(text, 'Dotidin 10 có hoạt chất famotidin.') });
  });
  const log = await openChat(page);
  const input = page.getByLabel('Tin nhắn', { exact: true });
  const send = page.getByRole('button', { name: 'Gửi tin nhắn', exact: true });

  await input.fill('Ibuprofen với aspirin có tương tác không?');
  await send.dblclick();
  // Another submit while the first is in flight (e.g. Enter) must not send the question twice.
  await page.locator('form.chat-compose').evaluate(form => (form as HTMLFormElement).requestSubmit());
  const pending = log.getByRole('status');
  await expect(pending).toContainText('Tiểu Bạch đang khởi động');
  await expect(log.locator('.chat-message.user.pending')).toContainText('Ibuprofen với aspirin');
  await expect(input).toBeDisabled();
  await expect(pending).toContainText('đối chiếu nguồn', { timeout: 10000 });  // Wording follows the elapsed time.
  expect(mock.state.posts).toHaveLength(1);

  await page.getByRole('button', { name: 'Dừng chờ' }).click();
  await expect(page.getByRole('alert')).toContainText('Đã dừng chờ câu trả lời');
  await expect(input).toHaveValue('Ibuprofen với aspirin có tương tác không?');  // Typed text kept.
  await expect(log.getByRole('region', { name: 'Thẻ thuốc: Panadol Extra' })).toBeVisible();  // History kept.
  (release as (() => void) | null)?.();

  await input.fill('Dotidin 10 có hoạt chất gì?');
  await send.click();
  await expect(log.getByRole('status')).toContainText('Tiểu Bạch');
  await expect(log).toContainText('Dotidin 10 có hoạt chất famotidin.');
  await expect(log.getByRole('status')).toHaveCount(0);
  await expect(input).toHaveValue('');
  await expect(log.getByRole('region', { name: 'Thẻ thuốc: Panadol Extra' })).toBeVisible();
  expect(mock.state.posts).toEqual(['Ibuprofen với aspirin có tương tác không?', 'Dotidin 10 có hoạt chất gì?']);
});

test('provider failure is explained in Vietnamese and the question stays editable', { tag: ["@UC-11"] }, async ({ page }) => {
  const mock = await mockChat(page, route => route.fulfill({ status: 503, json: { detail: 'Core hiện chưa sẵn sàng' } }), 'ready');
  const log = await openChat(page);
  const input = page.getByLabel('Tin nhắn', { exact: true });
  await input.fill('Theo MedlinePlus, suy giáp là gì?');
  await page.getByRole('button', { name: 'Gửi tin nhắn', exact: true }).click();
  await expect(page.getByRole('alert')).toContainText('Core hiện chưa sẵn sàng. Câu hỏi của bạn vẫn còn trong ô nhập');
  await expect(input).toHaveValue('Theo MedlinePlus, suy giáp là gì?');
  await expect(input).toBeEnabled();
  await expect(log).toContainText('Panadol Extra có hoạt chất');
  expect(mock.state.posts).toHaveLength(1);
});

test('cancel then resend the same question returns the late server answer once (same request key)', { tag: ["@UC-11"] }, async ({ page }) => {
  let finish: (() => void) | null = null;
  const processed = new Set<string>();
  const mock = await mockChat(page, async (route, text, call) => {
    const key = mock.state.keys[call - 1];
    if (call === 1) {
      // The server keeps working after the tab stops waiting, then stores the answer.
      await new Promise<void>(resolve => { finish = resolve; });
      mock.reply(text, 'Ibuprofen và aspirin: xem cảnh báo tương tác.');
      processed.add(key);
      return route.abort().catch(() => undefined);
    }
    if (processed.has(key)) return route.fulfill({ json: review(mock.state.revision) });  // Replay: nothing stored.
    return route.fulfill({ json: mock.reply(text, 'Dotidin 10 có hoạt chất famotidin.') });
  }, 'ready');
  const log = await openChat(page);
  const input = page.getByLabel('Tin nhắn', { exact: true });
  const send = page.getByRole('button', { name: 'Gửi tin nhắn', exact: true });
  const question = 'Ibuprofen với aspirin có tương tác không?';

  await input.fill(question);
  await send.click();
  await expect(log.getByRole('status')).toContainText('Tiểu Bạch');
  await page.getByRole('button', { name: 'Dừng chờ' }).click();
  await expect(page.getByRole('alert')).toContainText('Đã dừng chờ câu trả lời');
  (finish as (() => void) | null)?.();
  // The late answer appears by itself (quiet reload) and the stale notice goes away.
  await expect(log).toContainText('Ibuprofen và aspirin: xem cảnh báo tương tác.', { timeout: 10000 });
  await expect(page.getByRole('alert')).toHaveCount(0);

  await send.click();  // The question is still in the box: the user resends it.
  await expect(input).toHaveValue('');
  expect(mock.state.keys[1]).toBe(mock.state.keys[0]);
  await expect(log.getByText('Ibuprofen và aspirin: xem cảnh báo tương tác.')).toHaveCount(1);
  expect(mock.state.messages.filter(m => m.role === 'USER' && m.text_content === question)).toHaveLength(1);

  await input.fill('Dotidin 10 có hoạt chất gì?');
  await send.click();
  await expect(log).toContainText('Dotidin 10 có hoạt chất famotidin.');
  expect(new Set(mock.state.keys).size).toBe(2);  // A different question is a new submission.
});

test('a deterministic answer does not report the model as ready', { tag: ["@UC-11", "@F-11.0"] }, async ({ page }) => {
  const mock = await mockChat(page, async (route, text, call) => {
    if (call === 2) await new Promise(resolve => setTimeout(resolve, 1500));
    return route.fulfill({ json: mock.reply(text, 'Xin chào, mình là Tiểu Bạch.') });
  }, 'warming');
  const log = await openChat(page);
  const input = page.getByLabel('Tin nhắn', { exact: true });
  const send = page.getByRole('button', { name: 'Gửi tin nhắn', exact: true });
  await input.fill('Xin chào');
  await send.click();
  await expect(input).toHaveValue('');
  await input.fill('Tôi đang uống Panadol 500mg');
  await send.click();
  // Still warming according to the server: the first-answer wording is kept.
  await expect(log.getByRole('status')).toContainText('Tiểu Bạch đang khởi động');
});


// G8.6A. Drive the real Guard, session refresh timer and chat component with API failures.
test('35 s outage preserves a verified unsent draft without a login redirect or automatic POST', { tag: ["@UC-11"] }, async ({ page }) => {
  const mock = await mockChat(page, route => route.abort());
  await login(page);
  await page.clock.install();
  await page.goto('/chat');
  const input = page.locator('#chat-input');
  const text = 'Tôi đang uống Vascam 5mg';
  await expect(input).toBeEnabled();
  await input.fill(text);
  await expect(input).toHaveValue(text);
  // Freeze the clock: only runFor moves it, so a slow machine cannot reach the 30 s session check early.
  await page.clock.pauseAt(await page.evaluate(() => Date.now() + 1000));
  let down = true, blocked = 0;
  await page.route('**/api/auth/me', route => {
    if (!down) return route.continue();
    blocked++;
    return route.fulfill({status: 503, json: {detail: 'offline'}});
  });
  for (const ms of [5000, 15000]) {
    await page.clock.runFor(ms);
    await expect(input).toHaveValue(text);
  }
  await page.clock.runFor(13000);
  await expect(page.getByText(/Chưa kiểm tra được phiên/)).toBeVisible();
  await expect(page).toHaveURL(/\/chat$/);
  expect(blocked).toBeGreaterThan(0);
  await page.clock.runFor(2000);
  down = false;
  await page.clock.runFor(15000);
  await expect(input).toBeEnabled();
  await expect(input).toHaveValue(text);
  await expect(page).toHaveURL(/\/chat$/);
  expect(mock.state.posts).toHaveLength(0);
});

test('initial network loss retries session validation, real expiry purges the draft', { tag: ["@UC-11"] }, async ({ page }) => {
  await mockChat(page, route => route.abort());
  await login(page);
  let state = 'offline';
  await page.route('**/api/auth/me', route => state === 'offline' ? route.abort()
    : state === 'expired' ? route.fulfill({status: 401, json: {detail:'expired'}}) : route.continue());
  await page.goto('/chat');
  await expect(page.getByText(/Chưa kiểm tra được phiên/)).toBeVisible();
  await expect(page).toHaveURL(/\/chat$/);
  state = 'online';
  await page.evaluate(() => window.dispatchEvent(new Event('online')));
  const input = page.locator('#chat-input');
  await expect(input).toBeEnabled();
  await input.fill('private unsent draft');
  await expect(input).toHaveValue('private unsent draft');
  state = 'expired';
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await expect(page).toHaveURL(/\/login$/);
  await expect(input).toHaveCount(0);
  expect(await page.evaluate(() => JSON.stringify(sessionStorage))).not.toContain('private unsent draft');
});

for (const failure of ['details', 'voice']) {
  test('POST committed but GET ' + failure + ' fails: reload uses GET only', { tag: ["@UC-11"] }, async ({ page }) => {
    const mock = await mockChat(page, async (route, text) =>
      route.fulfill({json: mock.reply(text, 'Đã nhận thông tin')}));
    await openChat(page);
    let fail = true;
    await page.route('**/api/v1/intake/workflows/**', route => {
      const path = new URL(route.request().url()).pathname;
      return fail && path.endsWith('/' + failure) && mock.state.posts.length
        ? route.fulfill({status:503, json:{detail:'offline'}}) : route.fallback();
    });
    const input = page.locator('#chat-input');
    await input.fill('Panadol 500 mg');
    await page.getByRole('button', {name: 'Gửi tin nhắn', exact: true}).click();
    await expect(page.getByRole('alert')).toBeVisible();
    await expect(input).toHaveValue('Panadol 500 mg');
    fail = false;
    await page.getByRole('button', {name: 'Tải lại bản đã lưu'}).click();
    await expect(input).toHaveValue('');
    await expect(page.getByRole('log')).toContainText('Đã nhận thông tin');
    expect(mock.state.posts).toHaveLength(1);
  });
}

for (const status of [500, 502, 503, 504, 200]) {
  test('ambiguous ' + status + ' keeps the same key through remount and unrelated messages', { tag: ["@UC-11"] }, async ({ page }) => {
    const mock = await mockChat(page, async (route, text, call) => {
      if (call === 1) {
        mock.state.messages.push({id:'orphan', role:'USER', text_content:text, input_source:'TEXT'});
        return route.fulfill({status, body:'{', contentType:'application/json'});
      }
      mock.state.messages = mock.state.messages.filter(m => m.id !== 'orphan');
      return route.fulfill({json:mock.reply(text,'Đã lưu đúng lượt')});
    });
    await openChat(page);
    const input = page.locator('#chat-input');
    await input.fill('Panadol 500 mg');
    await page.getByRole('button',{name:'Gửi tin nhắn', exact:true}).click();
    await expect(page.getByRole('alert')).toBeVisible();
    mock.state.messages.push({id:'routing', role:'SYSTEM', text_content:'routing', input_source:'TEXT'});
    await page.waitForTimeout(3200);
    await expect(page.getByRole('alert')).toBeVisible();
    await expect(input).toHaveValue('Panadol 500 mg');
    await page.evaluate(() => window.dispatchEvent(new Event('auth:refresh')));
    await page.locator('a[href="/dashboard"]').first().click();
    await page.locator('a[href="/chat"]').first().click();
    await expect(input).toHaveValue('Panadol 500 mg');
    await page.getByRole('button',{name:'Gửi tin nhắn', exact:true}).click();
    await expect(input).toHaveValue('');
    expect(mock.state.keys).toEqual([mock.state.keys[0], mock.state.keys[0]]);
    await expect(page.getByRole('log').getByText('Đã lưu đúng lượt')).toHaveCount(1);
  });
}


test('reload recovers the durable pending message and reuses the original key', { tag: ["@UC-11"] }, async ({page}) => {
  const text = 'Tôi đang uống Panadol 500 mg dạng viên nén';
  const mock = await mockChat(page, async (route, body, attempt) => {
    if (attempt === 1) return route.fulfill({status: 503, json:{detail:'offline'}});
    return route.fulfill({json:mock.reply(body,'Chờ xác nhận')});
  });
  await openChat(page);
  await page.route('**/api/v1/intake/workflows/**', route => {
    const request = route.request();
    if (!new URL(request.url()).pathname.endsWith('/details') || mock.state.keys.length !== 1) return route.fallback();
    const key = mock.state.keys[0];
    return route.fulfill({json:{ review:review(1), messages:mock.state.messages, entry_sources:{}, assessment:null,
      conversation_id:'c1', pending_turn:key, pending_message:{text,revision:1}, turn:{key,status:'pending'} }});
  });
  const input = page.locator('#chat-input');
  await input.fill(text);
  await page.getByRole('button',{name:'Gửi tin nhắn',exact:true}).click();
  await expect(page.getByRole('alert')).toBeVisible();
  expect(await page.evaluate(() => JSON.stringify(sessionStorage))).not.toContain(text);
  await page.reload();
  await expect(input).toHaveValue(text);
  expect(mock.state.posts).toHaveLength(1);
  await page.getByRole('button',{name:'Thử lại tin trước'}).click();
  await expect(input).toHaveValue('');
  expect(mock.state.keys).toEqual([mock.state.keys[0],mock.state.keys[0]]);
});

test('retry capabilities, secondary chat form and cancel use keyed submissions', { tag: ["@UC-11"] }, async ({page}) => {
  const mock = await mockChat(page, async (route,text) => route.fulfill({json:mock.reply(text,'Đã nhận')}));
  await login(page);
  await page.route('**/api/v1/intake/capabilities', route => route.fulfill({json:{persistent_intake:false}}), {times:1});
  await page.goto('/intake?mode=chat');
  await page.getByRole('button',{name:'Thử kết nối lại'}).click();
  const input = page.getByLabel('Tin nhắn',{exact:true});
  await input.fill('Xin chào');
  await page.getByRole('button',{name:'Gửi tin nhắn',exact:true}).click();
  await expect(input).toHaveValue('');
  await page.getByRole('button',{name:'Hủy yêu cầu hiện tại'}).click();
  await expect.poll(() => mock.state.posts.length).toBe(2);
  expect(mock.state.posts).toEqual(['Xin chào','hủy yêu cầu']);
  expect(mock.state.keys.every(key => /^[a-f0-9-]{36}$/.test(key))).toBeTruthy();
  expect(new Set(mock.state.keys).size).toBe(2);
});
