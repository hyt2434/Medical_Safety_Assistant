import { test, expect } from './coverage';
import type { Page } from '@playwright/test';
import type { DisplayBlock, IntakeReview, VoiceHint, VoicePreview } from '../src/api';
import { login } from './intake-fixture';

// G8.4, HTTP fixtures: what the browser does with a transcript. Recognition itself is measured with real Whisper elsewhere.
// The microphone is Chrome's simulated device.
test.use({ permissions: ['microphone'], launchOptions: { ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}), args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] } });
const WORKFLOW = '77777777-7777-4777-8777-777777777777';
type Heard = { text: string; raw?: string; hints?: VoiceHint[]; emergency?: string; confidence?: number; unsure?: string[] } | { error: string };
const scam: VoiceHint = { kind: 'NAME', heard: 'và scam', in_catalog: false, options: ['Vascam', 'Vascan'] };

async function backend(page: Page, heard: Heard[]) {
  let review: IntakeReview = { workflow_id: WORKFLOW, revision: 1, state: 'COLLECTING', assistant_message: 'Xin chào', entries: [], missing_blockers: [], qa_results: [] };
  let voice: VoicePreview = { workflow_id: WORKFLOW, revision: 1, error_code: null, retry_allowed: true, draft: null };
  const messages: { id: string; role: string; text_content: string; input_source: string; display_blocks?: DisplayBlock[] }[] = [];
  const calls: { path: string; body: Record<string, unknown> }[] = [];
  let drafts = 0;
  const turn = (text: string, source: string) => {
    const emergency = /khó thở/.test(text);
    messages.push({ id: 'u' + messages.length, role: 'USER', text_content: text, input_source: source });
    messages.push({ id: 'a' + messages.length, role: 'ASSISTANT', input_source: 'TEXT', text_content: emergency ? 'Hãy gọi ngay 115' : 'Đã nhận: ' + text,
      display_blocks: emergency ? [{ type: 'warning', level: 'emergency', text: 'Hãy gọi ngay 115' }] : [] });
    review = { ...review, revision: review.revision + 1 };
  };
  await page.route('**/api/v1/intake/**', async route => {
    const path = new URL(route.request().url()).pathname, name = path.split('/intake/')[1];
    if (name === 'capabilities') return route.fulfill({ json: { persistent_intake: true, assistant: 'ready' } });
    if (name.endsWith('/details')) return route.fulfill({ json: { review, conversation_id: 'c', messages, entry_sources: {}, assessment: null } });
    if (route.request().method() === 'GET') return route.fulfill({ json: { ...voice, revision: review.revision } });
    const body = route.request().postDataJSON() || {}; calls.push({ path: name, body });
    if (name === 'workflows') return route.fulfill({ json: review });
    expect(body.revision).toBe(review.revision);
    if (name === 'voice') {
      const next = heard.shift()!;
      if ('error' in next) return route.fulfill({ json: { ...voice, revision: review.revision, error_code: next.error } });
      review = { ...review, revision: review.revision + 1 };
      voice = { ...voice, revision: review.revision, hints: next.hints || [], emergency_text: next.emergency || null,
        draft: { draft_id: `draft-${++drafts}`, raw_transcript: next.raw || next.text, text: next.text, confidence_score: next.confidence ?? .8, language: 'vi-VN', unsure_numbers: next.unsure || [] } };
      return route.fulfill({ json: voice });
    }
    if (name === 'voice/edit') { review = { ...review, revision: review.revision + 1 }; voice = { ...voice, draft: { ...voice.draft!, text: String(body.text) } }; return route.fulfill({ json: { ...voice, revision: review.revision } }); }
    if (name === 'voice/discard') { review = { ...review, revision: review.revision + 1 }; voice = { ...voice, draft: null }; return route.fulfill({ json: { ...voice, revision: review.revision } }); }
    if (name === 'voice/submit') { expect(body.explicit_confirmation).toBe(true); turn(voice.draft!.text, 'VOICE'); voice = { ...voice, draft: null }; return route.fulfill({ json: review }); }
    if (name === 'messages') {
      if (voice.draft && !/khó thở/.test(String(body.text))) return route.fulfill({ status: 409, json: { detail: 'Review, edit, submit or discard the pending voice draft first' } });
      turn(String(body.text), 'TEXT'); return route.fulfill({ json: review });
    }
    throw new Error('Unexpected ' + path);
  });
  await login(page); await page.goto('/chat');
  await page.getByRole('button', { name: 'Nhập bằng giọng nói', exact: true }).click();
  return { calls, sent: () => calls.filter(call => call.path === 'voice/submit').length };
}
const box = (page: Page) => page.getByLabel('Bản chép lời để gửi', { exact: true });
const typed = (page: Page) => page.getByLabel('Tin nhắn', { exact: true });
async function speak(page: Page) {
  await page.getByLabel('Tải âm thanh', { exact: true }).setInputFiles({ name: 'a.wav', mimeType: 'audio/wav', buffer: Buffer.from('fixture') });
  await page.getByRole('button', { name: 'Chuyển thành văn bản', exact: true }).click();
}

test('a similar name is offered, changes the text only when chosen, and can be undone', { tag: ["@UC-02", "@F-02.1"] }, async ({ page }) => {
  const state = await backend(page, [{ text: 'Tôi đang uống và scam 5mg', hints: [scam] }]);
  await speak(page);
  await expect(box(page)).toHaveValue('Tôi đang uống và scam 5mg');
  await page.getByRole('button', { name: 'Vascam', exact: true }).click();
  await expect(box(page)).toHaveValue('Tôi đang uống Vascam 5mg');
  await page.getByRole('button', { name: 'Hoàn tác', exact: true }).click();
  await expect(box(page)).toHaveValue('Tôi đang uống và scam 5mg');
  await page.getByRole('button', { name: 'Vascam', exact: true }).click();
  expect(state.sent()).toBe(0);  // Choosing a name sends nothing.
  await page.getByText('Nội dung nghe được').click();
  await expect(page.getByTestId('raw-transcript')).toHaveText('Tôi đang uống và scam 5mg');
  await page.getByRole('button', { name: 'Xác nhận và gửi', exact: true }).click();
  await expect(page.getByText('Đã nhận: Tôi đang uống Vascam 5mg')).toBeVisible();
  await expect(box(page)).toHaveCount(0); await expect(typed(page)).toBeEnabled();
});

test('the user can refuse every suggestion and send the words as heard', { tag: ["@UC-02", "@F-02.0"] }, async ({ page }) => {
  await backend(page, [{ text: 'Tôi đang uống và scam 5mg', hints: [scam, { kind: 'NAME', heard: 'Domperidon', in_catalog: true, options: [] }] }]);
  await speak(page);
  await page.getByRole('button', { name: 'Không phải các tên này', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Vascam', exact: true })).toHaveCount(0);
  await expect(page.getByText('chưa thấy tên này trong danh mục')).toBeVisible();
  await expect(box(page)).toHaveValue('Tôi đang uống và scam 5mg');
  await page.getByRole('button', { name: 'Xác nhận và gửi', exact: true }).click();
  await expect(page.getByText('Đã nhận: Tôi đang uống và scam 5mg')).toBeVisible();
});

test('a misheard command is offered as a choice, never applied', { tag: ["@UC-02", "@F-02.1"] }, async ({ page }) => {
  const state = await backend(page, [{ text: 'Sắc Nhân', confidence: .4, hints: [{ kind: 'COMMAND', heard: 'Sắc Nhân', in_catalog: false, options: ['Xác nhận'] }] }]);
  await speak(page);
  await expect(page.getByText('Mình nghe chưa rõ câu này.')).toBeVisible();
  await expect(box(page)).toHaveValue('Sắc Nhân'); expect(state.sent()).toBe(0);
  await page.getByRole('button', { name: 'Xác nhận', exact: true }).click();
  await expect(box(page)).toHaveValue('Xác nhận');
});

test('emergency words show 115 before anything is sent, and the chat is free afterwards', { tag: ["@UC-11", "@F-11.4"] }, async ({ page }) => {
  const state = await backend(page, [{ text: 'Tôi bị khó thở', emergency: '🚨 Hãy gọi ngay 115.' }]);
  await speak(page);
  await expect(page.locator('.voice-review').getByRole('alert')).toContainText('115');
  await expect(page.locator('.voice-review a[href="tel:115"]')).toBeVisible(); expect(state.sent()).toBe(0);
  await page.getByRole('button', { name: 'Xác nhận và gửi', exact: true }).click();
  await expect(page.locator('.chat-message a[href="tel:115"]')).toBeVisible();
  await expect(typed(page)).toBeEnabled();
});

test('typing stays possible while a transcript waits: emergencies are answered, the edited transcript is kept', { tag: ["@UC-02", "@F-02.0", "@UC-11", "@F-11.4"] }, async ({ page }) => {
  await backend(page, [{ text: 'Tôi đang uống và scam 5mg', hints: [scam] }]);
  await speak(page); await box(page).fill('Tôi đang uống Vascam 5mg buổi tối');
  await typed(page).fill('Panadol là gì?'); await typed(page).locator('..').getByRole('button', { name: 'Gửi tin nhắn', exact: true }).click();
  await expect(page.locator('.intake-workspace .notice [role=alert]').first()).toContainText('Bạn còn bản chép lời chưa gửi');
  await expect(typed(page)).toHaveValue('Panadol là gì?'); await expect(box(page)).toHaveValue('Tôi đang uống Vascam 5mg buổi tối');
  await typed(page).fill('Tôi bị khó thở'); await page.getByRole('button', { name: 'Gửi tin nhắn', exact: true }).click();
  await expect(page.locator('.chat-message a[href="tel:115"]')).toBeVisible();
  await expect(box(page)).toHaveValue('Tôi đang uống Vascam 5mg buổi tối');
});

test('another recording replaces the transcript without losing the edited one', { tag: ["@UC-02", "@F-02.0"] }, async ({ page }) => {
  await backend(page, [{ text: 'Câu thứ nhất' }, { error: 'NO_SPEECH_DETECTED' }, { text: 'Câu thứ hai' }]);
  await speak(page); await box(page).fill('Câu thứ nhất đã sửa');
  await speak(page);
  await expect(page.getByRole('alert').filter({ hasText: 'Chưa nghe rõ lời nói' })).toContainText('Bản chép lời hiện tại được giữ nguyên');
  await expect(page.locator('main')).not.toContainText('NO_SPEECH_DETECTED');
  await expect(box(page)).toHaveValue('Câu thứ nhất đã sửa');
  await page.getByRole('button', { name: 'Chuyển thành văn bản', exact: true }).click();
  await expect(box(page)).toHaveValue('Câu thứ hai');
  await page.getByRole('button', { name: 'Dùng lại bản chép trước', exact: true }).click();
  await expect(box(page)).toHaveValue('Câu thứ nhất đã sửa');
  await page.getByRole('button', { name: 'Bỏ bản chép lời này', exact: true }).click();
  await expect(box(page)).toHaveCount(0); await expect(typed(page)).toBeEnabled();
});

test('numbers heard two ways are pointed out and the text is left alone', { tag: ["@UC-02", "@F-02.1"] }, async ({ page }) => {
  await backend(page, [{ text: 'Tôi uống thuốc 5, 5mg', unsure: ['5', '500'] }, { text: 'Tôi uống thuốc 5mg' }]);
  await speak(page);
  await expect(page.locator('.voice-low')).toContainText('5 hay 500'); await expect(box(page)).toHaveValue('Tôi uống thuốc 5, 5mg');
  await speak(page); await expect(box(page)).toHaveValue('Tôi uống thuốc 5mg'); await expect(page.locator('.voice-low')).toHaveCount(0);
});

test('a strength the catalog does not have for that name is pointed out, and nothing is changed', { tag: ["@UC-02", "@F-02.1"] }, async ({ page }) => {
  const heard = 'Tôi đang uống và coprit 10mg';
  await backend(page, [{ text: heard, hints: [{ kind: 'NAME', heard: 'và coprit', in_catalog: false, options: ['Vacoprid', 'Vascam'], other_strengths: { Vacoprid: ['37.5', '50'] } }] },
    { text: 'Tôi uống Vacoprid 10mg', hints: [{ kind: 'NAME', heard: 'Vacoprid', in_catalog: true, options: [], other_strengths: { Vacoprid: ['50'] } }] }]);
  await speak(page);
  await expect(page.getByText('Danh mục chỉ có')).toHaveCount(0);  // Nothing about a name the user has not chosen.
  await page.getByRole('button', { name: 'Vacoprid', exact: true }).click();
  await expect(page.getByText('Danh mục chỉ có Vacoprid loại 37,5mg, 50mg. Hãy xem lại tên và hàm lượng trên hộp thuốc.')).toBeVisible();
  await expect(box(page)).toHaveValue('Tôi đang uống Vacoprid 10mg');
  await page.getByRole('button', { name: 'Hoàn tác', exact: true }).click();
  await page.getByRole('button', { name: 'Vascam', exact: true }).click();
  await expect(page.getByText('Danh mục chỉ có')).toHaveCount(0);
  await speak(page);
  await expect(page.getByText('Danh mục chỉ có Vacoprid loại 50mg.')).toBeVisible(); await expect(box(page)).toHaveValue('Tôi uống Vacoprid 10mg');
});

for (const width of [320, 390, 1366]) test(`the transcript review fits a ${width}px screen`, { tag: ["@UC-02"] }, async ({ page }) => {
  await page.setViewportSize({ width, height: 844 });
  await backend(page, [{ text: 'Tôi đang uống và scam 5mg', hints: [scam, { kind: 'NAME', heard: 'Superlongunknownmedicinename', in_catalog: false, options: [] }], raw: 'x' }]);
  await speak(page); await expect(page.getByRole('button', { name: 'Vascam', exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  // Nothing of the review hides inside a scrolling box.
  expect(await page.locator('#chat-voice').evaluate(box => { const panel = box.closest('.chat-panel')!; return box.scrollHeight <= box.clientHeight + 1 && panel.scrollHeight <= panel.clientHeight + 1; })).toBe(true);
  await page.getByRole('button', { name: 'Xác nhận và gửi', exact: true }).scrollIntoViewIfNeeded();
  await expect(page.getByRole('button', { name: 'Xác nhận và gửi', exact: true })).toBeInViewport();
  if (process.env.G84_SHOTS) await page.screenshot({ path: `${process.env.G84_SHOTS}/review_${width}.png` });
});

test('audio the browser cannot read is explained in Vietnamese', { tag: ["@UC-02", "@F-02.2"] }, async ({ page }) => {
  const state = await backend(page, [{ text: 'Câu thứ nhất' }]);
  await page.getByLabel('Tải âm thanh', { exact: true }).setInputFiles({ name: 'ngan.webm', mimeType: 'audio/webm', buffer: Buffer.from('abc') });
  await page.getByRole('button', { name: 'Chuyển thành văn bản', exact: true }).click();
  await expect(page.getByText('Không đọc được âm thanh này')).toBeVisible(); await expect(page.locator('main')).not.toContainText('Unable to decode');
  expect(state.calls.filter(call => call.path === 'voice')).toHaveLength(0);
});

test('a cancelled recording is dropped and the next one works', { tag: ["@UC-02"] }, async ({ page }) => {
  const state = await backend(page, [{ text: 'Xác nhận' }]);
  await page.getByRole('button', { name: 'Thu âm', exact: true }).click(); await page.waitForTimeout(400);
  await page.getByRole('button', { name: 'Hủy thu âm', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Thu âm', exact: true })).toBeVisible();
  await expect(page.getByText('Đã thu âm')).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Chuyển thành văn bản', exact: true })).toBeDisabled();
  await page.getByRole('button', { name: 'Thu âm', exact: true }).click(); await page.waitForTimeout(1500);
  await page.getByRole('button', { name: 'Dừng thu âm', exact: true }).click(); await page.getByText('Đã thu âm').waitFor();
  await page.getByRole('button', { name: 'Chuyển thành văn bản', exact: true }).click();
  await expect(box(page)).toHaveValue('Xác nhận'); await expect(page.getByText('Đã thu âm')).toHaveCount(0);
  expect(state.calls.filter(call => call.path === 'voice')).toHaveLength(1);
});
