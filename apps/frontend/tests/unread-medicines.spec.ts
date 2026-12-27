import { test, expect } from './coverage';
import type { IntakeDetails } from '../src/api';
import { fixture, login } from './intake-fixture';

// G8.8, HTTP fixture shaped like the intake API: medicines that could not be read stay visible and block confirmation.
const WORKFLOW = '99999999-9999-4999-8999-999999999999';
const asked = 'Mình đã ghi các thuốc đọc được, nhưng chưa ghi được phần này: "Stavid 20mg viên nén bao phim". Bạn viết lại riêng thuốc đó.';
const alsoWaiting = 'Chưa ghi được: "Azamun 50mg viên nén bao phim". Viết lại thuốc này, hoặc gõ "bỏ qua thuốc này" khi được hỏi.';
const entry = (n: number, name_raw: string, strength_raw: string) => ({ entry_version_id: `22222222-2222-4222-8222-00000000000${n}`, confirmed: false,
  medication: { name_raw, strength_raw, dosage_form_raw: 'viên nén' } });

test('every unread medicine stays listed after a reload and the list cannot be confirmed', { tag: ["@UC-02", "@F-02.1", "@F-02.3"] }, async ({ page }) => {
  await fixture(page);
  const confirmed: string[] = [];
  page.on('request', request => { if (request.url().endsWith('/intake/confirm')) confirmed.push(request.url()); });
  // The state after another medicine (Klar 500) was added by hand.
  const details = { conversation_id: 'c', messages: [], entry_sources: {}, assessment: null, review: { workflow_id: WORKFLOW, revision: 6, state: 'CLARIFYING',
    assistant_message: asked, entries: [entry(1, 'Norvasc', '5mg'), entry(2, 'Klar 500', '500mg')], qa_results: [],
    missing_blockers: [{ field_key: 'unread_medication', question: asked }, { field_key: 'unread_medication', question: alsoWaiting }] } } as unknown as IntakeDetails;
  await page.route(`**/api/v1/intake/workflows/${WORKFLOW}/details`, route => route.fulfill({ json: details }));
  await page.route(`**/api/v1/intake/workflows/${WORKFLOW}/voice`, route => route.fulfill({ json: { workflow_id: WORKFLOW, revision: 6, error_code: null, retry_allowed: true, draft: null } }));
  await login(page);
  await page.evaluate(async workflow => { const me = await (await fetch('/api/auth/me')).json();
    sessionStorage.setItem('msa-intake-workflow:' + me.account.id, workflow); }, WORKFLOW);
  for (const visit of ['open', 'reload']) {
    if (visit === 'open') await page.goto('/verify'); else await page.reload();
    await expect(page.getByText(asked).first()).toBeVisible();
    await expect(page.getByText(alsoWaiting)).toBeVisible();
    await expect(page.getByRole('checkbox', { name: /Tôi đã đối chiếu danh sách/ })).toBeDisabled();
    await expect(page.getByRole('button', { name: 'Xác nhận danh sách' })).toBeDisabled();
  }
  expect(confirmed).toEqual([]);
});
