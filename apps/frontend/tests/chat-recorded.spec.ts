import { test, expect } from './coverage';
import type { Page } from '@playwright/test';
import { existsSync, readFileSync } from 'node:fs';
import { login } from './intake-fixture';

// Replays HTTP responses recorded from the real backend (tests/eval/record_chat_e2e.py: production
// routes, ApplicationService, safety gate, router, catalog snapshot, Vietnamese presentation; in-memory
// FakeCore; deterministic MockProvider extraction). Checks the browser against real wording and blocks,
// not model accuracy. Skipped unless E2E_CHAT_RECORDING points to a recording.
type Step = { kind: 'start' | 'message' | 'confirm'; text: string | null; review: Record<string, unknown> & { revision: number; workflow_id: string }; details: unknown };
const recording = process.env.E2E_CHAT_RECORDING;
const steps: Step[] = recording && existsSync(recording) ? JSON.parse(readFileSync(recording, 'utf-8')).steps : [];

async function replay(page: Page, slow = new Set<number>()) {
  const state = { step: -1, sent: [] as string[] };
  await page.route('**/api/reference/medications?*', route => route.fulfill({ json: { medications: [], dataset_build: null } }));
  await page.route('**/api/v1/intake/**', async route => {
    const request = route.request(); const path = new URL(request.url()).pathname;
    const current = steps[Math.max(state.step, 0)];
    if (path.endsWith('/capabilities')) return route.fulfill({ json: { persistent_intake: true } });
    if (request.method() === 'GET') {
      if (path.endsWith('/details')) return route.fulfill({ json: current.details });
      if (path.endsWith('/voice')) return route.fulfill({ json: { workflow_id: current.review.workflow_id, revision: current.review.revision, error_code: null, retry_allowed: true, draft: null } });
      if (/\/workflows\/[^/]+$/.test(path)) return route.fulfill({ json: current.review });
    }
    const body = request.postDataJSON() || {};
    if (path.endsWith('/workflows') && state.step < 0) { state.step = 0; return route.fulfill({ json: steps[0].review }); }
    const next = steps[state.step + 1];
    expect(body.revision).toBe(current.review.revision);
    expect(body.workflow_id).toBe(current.review.workflow_id);
    if (path.endsWith('/messages')) {
      expect(next.kind).toBe('message'); expect(body.text).toBe(next.text); state.sent.push(body.text);
    } else if (path.endsWith('/confirm')) {
      expect(next.kind).toBe('confirm'); expect(body.explicit_confirmation).toBe(true); expect(body.request_key).toBeTruthy();
    } else throw new Error('Unexpected intake request ' + path);
    state.step += 1;
    if (slow.has(state.step)) await new Promise(resolve => setTimeout(resolve, 1200));
    return route.fulfill({ json: next.review });
  });
  return state;
}

async function ask(page: Page, text: string) {
  await page.getByLabel('Tin nhắn', { exact: true }).fill(text);
  await page.getByRole('button', { name: 'Gửi tin nhắn', exact: true }).click();
}

async function noHorizontalOverflow(page: Page) {
  const [scroll, width] = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth]);
  expect(scroll).toBeLessThanOrEqual(width + 1);
}

for (const [name, viewport] of [['desktop', { width: 1366, height: 860 }], ['mobile', { width: 390, height: 844 }]] as const) {
  test.describe(`recorded backend chat (${name})`, () => {
    test.skip(!steps.length, 'Set E2E_CHAT_RECORDING to a recording from tests/eval/record_chat_e2e.py');
    test.use({ viewport });
    test.setTimeout(90000);

    test('Vietnamese answers, chips, warnings, loading, confirmation and persisted history', { tag: ["@UC-11", "@F-11.0", "@F-11.1", "@F-11.2", "@F-11.4", "@UC-02", "@F-02.0"] }, async ({ page }) => {
      const emergencyStep = steps.findIndex(step => step.text?.includes('20 viên'));
      const state = await replay(page, new Set([emergencyStep]));
      await login(page);
      await page.goto('/chat');
      const log = page.getByRole('log', { name: 'Hội thoại đã lưu' });
      const chips = page.getByRole('group', { name: 'Gợi ý câu hỏi' }).or(page.locator('[aria-label="Gợi ý câu hỏi"]'));

      await ask(page, 'Xin chào, bạn giúp được gì?');
      await expect(log).toContainText('Mình là Tiểu Bạch');
      await expect(chips.getByRole('button', { name: 'Panadol Extra có hoạt chất gì?' })).toBeVisible();

      // Ambiguous name: candidates plus chips; chips survive a reload because they are stored per message.
      await ask(page, 'Panadol là thuốc gì?');
      await expect(log).toContainText('Mình tìm thấy 2 sản phẩm có tên "Panadol"');
      await page.reload();
      await expect(chips.getByRole('button', { name: 'Panadol Extra là thuốc gì?' })).toBeVisible();
      await chips.getByRole('button', { name: 'Panadol Extra là thuốc gì?' }).click();
      await expect(log).toContainText('paracetamol 500mg; caffeine 65mg');
      await expect(log).toContainText('Hoạt chất: paracetamol, caffeine');
      // Catalog identity card from the medication_card block: restates catalog fields, review pending.
      const card = log.getByRole('region', { name: 'Thẻ thuốc: Panadol Extra' }).last();
      await expect(card).toBeVisible();
      await expect(card.getByRole('definition').first()).toHaveText('paracetamol, caffeine');
      await expect(card).toContainText('Số đăng ký');
      await expect(card).toContainText('chưa thẩm định lâm sàng');
      await expect(card).toContainText('Nguồn: Danh mục thuốc đăng ký');
      await noHorizontalOverflow(page);

      await page.reload();  // Cards are stored with the message, like chips and warnings.
      await expect(log.getByRole('region', { name: 'Thẻ thuốc: Panadol Extra' }).first()).toBeVisible();

      await ask(page, 'Dotidin 10 dùng để làm gì?');
      await expect(log).toContainText('phần Chỉ định ghi');
      await expect(log).toContainText('không phải lời khuyên dùng thuốc cho bạn');

      await ask(page, 'Thuốc kháng sinh dùng để làm gì?');
      await expect(log).toContainText('là tên một nhóm thuốc, không phải tên một sản phẩm cụ thể');
      await expect(log).not.toContainText('điều trị nhiễm');

      // Tier 2 caution stays in history after reload, next to the draft summary.
      await ask(page, 'Tôi đang mang thai, đang uống Panadol 500mg, dạng viên nén, mỗi sáng 1 viên');
      await expect(log).toContainText('Mình đã ghi nhận 1 thuốc');
      await page.reload();
      await expect(log.getByText('⚠️ Lưu ý: với phụ nữ mang thai', { exact: false })).toBeVisible();
      await expect(log).not.toContainText('dưới đây');
      await noHorizontalOverflow(page);

      // HCP-style explicit confirmation: checkbox + button, never automatic.
      await page.goto('/verify');
      const confirm = page.getByRole('button', { name: 'Xác nhận danh sách', exact: true });
      await expect(confirm).toBeDisabled();
      await page.getByRole('checkbox', { name: 'Tôi đã đối chiếu danh sách với toa gốc.' }).check();
      await confirm.click();
      await expect.poll(() => steps[state.step].kind).toBe('confirm');

      // Read-only questions keep working after COMPLETED.
      await page.goto('/chat');
      await ask(page, 'Panadol Extra có hoạt chất gì?');
      await expect(log).toContainText('Panadol Extra có hoạt chất: paracetamol, caffeine');

      // Loading state: input locked while the request is in flight; emergency action after it lands.
      await page.getByLabel('Tin nhắn', { exact: true }).fill('Tôi lỡ uống 20 viên paracetamol 500mg');
      await page.getByRole('button', { name: 'Gửi tin nhắn', exact: true }).click();
      await expect(page.getByLabel('Tin nhắn', { exact: true })).toBeDisabled();
      const call = log.getByRole('alert').filter({ hasText: 'Gọi 115' });
      await expect(call).toBeVisible();
      await expect(call).toHaveAttribute('href', 'tel:115');
      await expect(log).toContainText('Không tự gây nôn');
      await page.reload();
      await expect(log.getByRole('alert').filter({ hasText: 'Gọi 115' })).toBeVisible();
      await noHorizontalOverflow(page);

      expect(state.step).toBe(steps.length - 1);
      expect(state.sent).toHaveLength(steps.filter(step => step.kind === 'message').length);
    });
  });
}
