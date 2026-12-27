import { readFileSync } from 'node:fs';
import { test, expect } from './coverage';
import type { Page } from '@playwright/test';
import type { IntakeDetails, IntakeReview } from '../src/api';
import { fixture, login } from './intake-fixture';

// G9.4: replies recorded from the real service (PostgreSQL, public catalogue, DDInter, no model; synthetic patient, renumbered
// ids). The test checks what the browser shows and sends for them, not how the server understood the messages.
type Step = { text: string | null; conversation_id: string; review: IntakeReview; messages: IntakeDetails['messages'] };
const steps: Step[] = JSON.parse(readFileSync(new URL('./chat-check.recording.json', import.meta.url), 'utf-8'));

async function replay(page: Page, from: number) {
  const state = { step: from, sent: [] as string[], confirmed: 0 };
  const details = () => {
    const now = steps[state.step];
    const messages = steps.slice(0, state.step + 1).filter(step => step.conversation_id === now.conversation_id).flatMap(step => step.messages);
    return { review: now.review, conversation_id: now.conversation_id, messages, entry_sources: {}, assessment: null };
  };
  let turn: { key: string; status: string; workflow_id: string; revision: number } | null = null;
  await page.route('**/api/v1/intake/**', route => {
    const request = route.request(), path = new URL(request.url()).pathname, now = steps[state.step].review;
    if (path.endsWith('/capabilities')) return route.fulfill({ json: { persistent_intake: true } });
    if (path.endsWith('/details')) return route.fulfill({ json: { ...details(), turn } });
    if (path.endsWith('/voice')) return route.fulfill({ json: { workflow_id: now.workflow_id, revision: now.revision, error_code: null, retry_allowed: true, draft: null } });
    if (path.endsWith('/confirm')) state.confirmed += 1;
    if (!path.endsWith('/messages')) return route.fulfill({ json: now });
    const body = request.postDataJSON(), next = steps[state.step + 1];
    expect([body.workflow_id, body.revision, body.text]).toEqual([now.workflow_id, now.revision, next.text]);
    state.sent.push(body.text); state.step += 1;
    turn = { key: body.request_key, status: 'completed', workflow_id: next.review.workflow_id, revision: next.review.revision };
    return route.fulfill({ json: next.review });
  });
  await login(page);
  await page.evaluate(async workflow => { const me = await (await fetch('/api/auth/me')).json();
    sessionStorage.setItem('msa-intake-workflow:' + me.account.id, workflow); }, steps[from].review.workflow_id);
  await page.goto('/chat');
  return state;
}
const type = async (page: Page, text: string) => { await page.getByLabel('Tin nhắn', { exact: true }).fill(text); await page.getByRole('button', { name: 'Gửi tin nhắn' }).click(); };
const suggestion = (page: Page, name: string) => page.getByLabel('Gợi ý câu hỏi').getByRole('button', { name, exact: true });

for (const [device, viewport] of [['desktop', { width: 1366, height: 768 }], ['phone', { width: 390, height: 844 }]] as const) {
  test(`a check and its follow-up questions stay in the chat (${device})`, { tag: ['@UC-04', '@UC-05'] }, async ({ page }) => {
    await page.setViewportSize(viewport);
    await fixture(page);
    const state = await replay(page, 0), log = page.getByRole('log');
    await type(page, 'Kiểm tra tương tác giúp tôi.');
    await expect(log).toContainText('Bạn đang dùng những thuốc nào?');
    await type(page, 'Clopida, Ometift và Vascam');
    await expect(log).toContainText('Khớp với danh mục: Clopida, 75mg');
    await expect(page.getByRole('link', { name: 'Xem trang kết quả' })).toHaveCount(0);  // Nothing is checked before the confirmation.
    await suggestion(page, 'Xác nhận và kiểm tra').click();
    await expect(log).toContainText('Có 1 cảnh báo cần hỏi bác sĩ hoặc dược sĩ sớm.');
    await expect(page.getByRole('link', { name: 'Xem trang kết quả' })).toHaveAttribute('href', '/results');
    await type(page, 'Hai thuốc này có nguy hiểm không?');
    await expect(log).toContainText('Bạn đang hỏi về hai thuốc nào?');
    await suggestion(page, 'Clopida và Ometift có sao không?').click();
    await suggestion(page, 'Tại sao các thuốc này tương tác?').click();
    await expect(log).toContainText('Dữ liệu đang dùng không nêu cơ chế');
    await page.reload();  // The suggestions are stored with the answer.
    await expect(suggestion(page, 'Tôi cần làm gì tiếp theo?')).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await type(page, 'Tôi bị co giật');
    await expect(page.locator('a[href="tel:115"]')).toBeVisible();
    await expect(page.getByLabel('Gợi ý câu hỏi')).toHaveCount(0);
    await expect(page.getByRole('link', { name: 'Xem trang kết quả' })).toHaveCount(0);
    expect(state.sent).toHaveLength(7); expect(state.confirmed).toBe(0);
  });
}

test('a new chat continues with the list confirmed before, in its own conversation', { tag: ['@UC-04', '@UC-05'] }, async ({ page }) => {
  await fixture(page);
  await replay(page, 8);
  await type(page, 'Kiểm tra tương tác giúp tôi.');
  const log = page.getByRole('log');
  await expect(log).toContainText('Đây là danh sách bạn đã xác nhận ngày');
  await expect(suggestion(page, 'Xác nhận và kiểm tra')).toBeVisible();
  await expect(page.getByText('Chưa xác minh được lượt gửi này')).toHaveCount(0);
  await type(page, 'xác nhận');
  await expect(log).toContainText('Đã lưu danh sách thuốc và kiểm tra tương tác.');
  await expect(page.getByLabel('Tin nhắn', { exact: true })).toHaveValue('');
});
