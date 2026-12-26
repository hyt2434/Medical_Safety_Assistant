import { test, expect, type Page, type Route } from '@playwright/test';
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
  const details = () => ({ review: review(state.revision), conversation_id: 'c1', messages: state.messages, entry_sources: {}, assessment: null });
  await page.route('**/api/reference/medications?*', route => route.fulfill({ json: { medications: [], dataset_build: null } }));
  await page.route('**/api/v1/intake/**', async route => {
    const request = route.request(); const path = new URL(request.url()).pathname;
    if (path.endsWith('/capabilities')) return route.fulfill({ json: { persistent_intake: true, assistant } });
    if (request.method() === 'GET') {
      if (path.endsWith('/details')) return route.fulfill({ json: details() });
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

test('pending reply, stop waiting, single submission and preserved history', async ({ page }) => {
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

test('provider failure is explained in Vietnamese and the question stays editable', async ({ page }) => {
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

test('cancel then resend the same question returns the late server answer once (same request key)', async ({ page }) => {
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

test('a deterministic answer does not report the model as ready', async ({ page }) => {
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
