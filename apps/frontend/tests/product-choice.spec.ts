import { test, expect } from './coverage';
import { fixture, login } from './intake-fixture';

// G8.2, HTTP fixtures: the browser contract for offered products and stopped medicines, not matcher accuracy.
const build = 'b'.repeat(64);
const candidate = (n: number, brand: string, strength: string) => ({ source_medication_id: `catalog-${n}`, dataset_build: build,
  product: { brand_name: brand, strength, dosage_form: 'Viên nang', manufacturer: `Nhà sản xuất ${n} (Địa chỉ dài)`, registration_number: `SDK-${n}` } });

async function confirmed(page: import('@playwright/test').Page, medication: Record<string, unknown>, status: string, candidates: unknown[], extra: Record<string, unknown> = {}) {
  const state = await fixture(page, { name_raw: 'Lenalimid', strength_raw: '5 mg', dosage_form_raw: 'Viên nang', ...medication });
  await page.route('**/api/v1/intake/actions', async route => {
    const review = state.review;
    review.identification_results = review.entries.filter(entry => !entry.medication.negation_raw).map(entry => ({
      core_match_status: status, candidates, confirmation_evidence: { entry_version_id: entry.entry_version_id }, ...extra }));
    await route.fulfill({ json: review });
  });
  await login(page); await page.goto('/intake');
  // The page ignores a photo chosen before its first load finishes; a person could not click it either.
  await expect(page.getByRole('button', { name: 'Chọn ảnh', exact: true })).toBeEnabled();
  await page.getByLabel('Chọn ảnh toa thuốc', { exact: true }).setInputFiles({ name: 'toa.png', mimeType: 'image/png',
    buffer: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64') });
  await page.getByRole('button', { name: 'Đọc thông tin từ ảnh', exact: true }).click();
  await page.getByRole('button', { name: 'Tiếp tục xác nhận', exact: false }).click();
  return state;
}
async function confirmAndAssess(page: import('@playwright/test').Page) {
  await page.getByRole('checkbox', { name: 'Tôi đã đối chiếu danh sách với toa gốc.' }).check();
  await page.getByRole('button', { name: 'Xác nhận danh sách', exact: true }).click();
  await page.getByRole('button', { name: 'Nhận diện và đánh giá tương tác', exact: true }).click();
}

test('offered products are readable, never preselected, and need a choice plus a new confirmation (HTTP fixtures)', { tag: ["@UC-02", "@F-02.1"] }, async ({ page }) => {
  const offered = [candidate(1, 'Lenalimid 5', '5 mg'), candidate(2, 'Lenalimid 5 mg', '5 mg'),
    ...[3, 4, 5, 6, 7, 8].map(n => candidate(n, `Lenalimid số ${n}`, '5 mg'))];
  const state = await confirmed(page, {}, 'AMBIGUOUS', offered);
  await confirmAndAssess(page);
  const section = page.getByRole('region', { name: 'Nhận diện thuốc 1', exact: true });
  await expect(section).toContainText('Chưa xác định được đúng thuốc');
  await expect(section.getByRole('radio')).toHaveCount(6);
  await expect(section.locator('input:checked')).toHaveCount(0);
  await expect(section.getByRole('radio').first()).toHaveAccessibleName(/Lenalimid 5.*5 mg, Viên nang.*Nhà sản xuất 1.*SĐK: SDK-1/);
  await expect(section).not.toContainText('Địa chỉ dài', { useInnerText: true });
  await section.getByRole('button', { name: 'Xem thêm 2 sản phẩm' }).click();
  await expect(section.getByRole('radio')).toHaveCount(8);
  const save = page.getByRole('button', { name: 'Dùng sản phẩm đã chọn và xác nhận lại', exact: true });
  await expect(save).toBeDisabled();
  await section.getByRole('radio', { name: /Lenalimid 5 mg/ }).check();
  await save.click();
  await expect(page).toHaveURL('/verify');
  await expect(page.getByRole('button', { name: 'Xác nhận danh sách', exact: true })).toBeDisabled();
  const edit = state.calls.filter(call => call.path.endsWith('/entries/edit'));
  expect(edit).toHaveLength(1);
  expect(edit[0].body).toMatchObject({ source_medication_id: 'catalog-2', dataset_build: build,
    medication: { name_raw: 'Lenalimid 5 mg', strength_raw: '5 mg', dosage_form_raw: 'Viên nang', dose_raw: '1 viên' } });
  expect(state.calls.findIndex(call => call.path.endsWith('/revise'))).toBeLessThan(state.calls.indexOf(edit[0]));
});

test('an unmatched medicine says it was not checked (HTTP fixtures)', { tag: ["@UC-03", "@F-03.1"] }, async ({ page }) => {
  await confirmed(page, {}, 'NO_MATCH', []);
  await confirmAndAssess(page);
  const section = page.getByRole('region', { name: 'Nhận diện thuốc 1', exact: true });
  await expect(section).toContainText('Không tìm thấy');
  await expect(section).toContainText('chưa được kiểm tra tương tác');
  await expect(section.getByRole('radio')).toHaveCount(0);
});

test('an ingredient name with too many products asks for the brand name (HTTP fixtures)', { tag: ["@UC-02", "@F-02.1"] }, async ({ page }) => {
  await confirmed(page, {}, 'NO_MATCH', [], { issues: ['INGREDIENT_NAME_TOO_MANY_PRODUCTS_PROVIDE_BRAND_NAME'], review_candidate_count: 57 });
  await confirmAndAssess(page);
  const section = page.getByRole('region', { name: 'Nhận diện thuốc 1', exact: true });
  await expect(section).toContainText('tên hoạt chất và có 57 sản phẩm phù hợp');
  await expect(section).toContainText('chưa được kiểm tra tương tác');
  await expect(section).not.toContainText('Không tìm thấy thuốc khớp');
});

test('one offered product still needs a choice and shows its registered form (HTTP fixtures)', { tag: ["@UC-02", "@F-02.1"] }, async ({ page }) => {
  const only = candidate(1, 'Lenalimid', '5 mg'); only.product.dosage_form = 'Viên nang cứng tan trong ruột';
  const state = await confirmed(page, {}, 'AMBIGUOUS', [only], { issues: ['COMPATIBLE_FIELDS_REVIEW_ONLY'] });
  await confirmAndAssess(page);
  const section = page.getByRole('region', { name: 'Nhận diện thuốc 1', exact: true });
  await expect(section.getByRole('radio')).toHaveCount(1);
  await expect(section.locator('input:checked')).toHaveCount(0);
  await expect(section).toContainText('Viên nang cứng tan trong ruột');
  await expect(page.getByRole('button', { name: 'Dùng sản phẩm đã chọn và xác nhận lại', exact: true })).toBeDisabled();
  expect(state.calls.filter(call => call.path.endsWith('/entries/edit'))).toHaveLength(0);
});

test('a stopped medicine stays visible as stopped before and after reload (HTTP fixtures)', { tag: ["@UC-02"] }, async ({ page }) => {
  await confirmed(page, { negation_raw: 'đã ngừng' }, 'SELECTED', []);
  const table = page.getByRole('region', { name: 'Đối chiếu thuốc', exact: true });
  await expect(table).toContainText('Không còn dùng, sẽ không kiểm tra tương tác');
  await page.reload();
  await expect(table).toContainText('Không còn dùng, sẽ không kiểm tra tương tác');
  await page.goto('/intake');
  await expect(page.getByRole('form', { name: 'Thuốc 1' })).toContainText('Không còn dùng');
});
