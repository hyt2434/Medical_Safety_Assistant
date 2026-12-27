import { profileFixture } from './profile-fixture';
import { test, expect } from './coverage';
import type { Page } from '@playwright/test';
import type { IntakeDetails, SafetyFinding } from '../src/api';
import { fixture, login } from './intake-fixture';

// G8.3, HTTP fixtures shaped like stored Module 3 rows: how each kind of result is shown, not whether it is right.
const WORKFLOW = '99999999-9999-4999-8999-999999999999', sha = 'a'.repeat(64);
const ids = [1, 2, 3].map(n => `22222222-2222-4222-8222-00000000000${n}`);
const drugs = [['Hatacil 500', 'Clarithromycin'], ['DOMESIM 20 mg', 'Simvastatin'], ['Paracetamol 500mg', 'Paracetamol']];
const entry = (n: number, extra = {}) => ({ entry_version_id: ids[n], confirmed: true,
  medication: { name_raw: drugs[n][0], strength_raw: '500mg', dosage_form_raw: 'Viên nén', dose_raw: '1 viên', ...extra } });
const medicine = (n: number, source_name: string | null = drugs[n][1]) => ({ entry_version_id: ids[n], name: drugs[n][0], ingredient: drugs[n][1], source_name });
const ENGLISH = 'DDInter source interaction for an approved target combination; applicability and incomplete coverage require review';
function ddi(severity: string, level: string, a = 0, b = 1, finding_type = 'DDI'): SafetyFinding {
  return { finding_type, severity, source_severity: level, explanation: ENGLISH, medicines: [medicine(b, b === 2 ? 'Acetaminophen' : undefined), medicine(a)], // Stored order is not list order.
   
    evidence: { rule_id: 'existing-module3-dataset-lookup', limitations: ['Loaded interaction coverage is not exhaustive'],
      component_refs: [{ entry_version_id: ids[a] }, { entry_version_id: ids[b] }],
      sources: [{ source_severity: level, artifact_sha256: sha, locator: { uri: 'https://ddinter2.scbdd.com/code_J.csv', filename: 'ddinter_downloads_code_J.csv', csv_record_1_based: 42 },
        record: { mechanism: null, management: null, raw_source_row: { Level: level, Drug_A: drugs[a][1], Drug_B: b === 2 ? 'Acetaminophen' : drugs[b][1], DDInterID_A: 'DDInter1', DDInterID_B: 'DDInter2' } } }] } };
}
const duplicate = (): SafetyFinding => ({ finding_type: 'DUPLICATE_INGREDIENT', severity: 'UNKNOWN', source_severity: null, explanation: 'Possible duplicate exposure',
  medicines: [{ ...medicine(0), ingredient: 'Paracetamol', source_name: null }, medicine(2, null)],
  evidence: { rule_id: 'same-local-ingredient-id', limitations: [], sources: [{ csv: 'ingredients.csv', source_id: 'LI_1', artifact_sha256: sha, source_attributes: { accepted_normalized_name: 'Paracetamol' } }] } });
const unresolved = (n: number, limitations: string[] = []): SafetyFinding => ({ finding_type: 'UNRESOLVED', severity: 'UNKNOWN', source_severity: null,
  explanation: 'Identity/mapping coverage is incomplete; all source mappings remain retained', medicines: [{ entry_version_id: ids[n], name: drugs[n][0], ingredient: null, source_name: null }],
  evidence: { rule_id: 'identity-coverage', component_refs: [], sources: [], limitations } });

type Setup = { findings?: SafetyFinding[]; ddiStatus?: string; duplicateStatus?: string; execution?: string; entries?: ReturnType<typeof entry>[];
  matches?: string[]; assessed?: boolean; limitations?: string[]; voiceFails?: boolean };
function details({ findings = [], ddiStatus = 'INTERACTION_DETECTED', duplicateStatus = 'NO_DUPLICATE_IN_ASSESSED_SCOPE', execution = 'COMPLETED',
  entries = [entry(0), entry(1)], matches = entries.map(() => 'SELECTED'), assessed = true, limitations = [] }: Setup): IntakeDetails {
  const pair = (status: string) => [{ entry_version_ids: ids.slice(0, 2), status }];
  return { conversation_id: 'c', messages: [], entry_sources: {},
    review: { workflow_id: WORKFLOW, revision: 5, state: 'COMPLETED', assistant_message: 'Đã xong', entries, assessment_id: assessed ? 'assessment-1' : null,
      identification_results: assessed ? entries.map((item, n) => ({ core_match_status: matches[n], candidates: [], confirmation_evidence: { entry_version_id: item.entry_version_id },
        ingredients: matches[n] === 'SELECTED' ? [{ normalized_ingredient: drugs[n][1], strength_raw: `${drugs[n][1]} 500mg`, mapping_status: 'VERIFIED' }] : [] })) : [],
      qa_results: assessed || limitations.length ? [{ text: 'Câu trả lời đã lưu.', status: assessed ? 'PARTIAL' : 'UNAVAILABLE', coverage: 'UNASSESSED', limitations, evidence_refs: [{ locator: 'msa.x/1' }] }] : [] },
    // "schema" is a string in the stored document, next to the two checks.
    assessment: assessed ? { execution_status: execution, findings, check_results: { schema: 'check-results.v4' as never,
      ddi: { execution, coverage: 'PARTIAL', limitations: ['Loaded interaction coverage is not exhaustive'], pair_results: pair(ddiStatus) },
      duplicate_ingredient: { execution: 'COMPLETED', coverage: 'ASSESSED', limitations: [], pair_results: pair(duplicateStatus) } } } : null };
}
async function open(page: Page, setup: Setup, width = 1366) {
  await page.setViewportSize({ width, height: 900 });
  await fixture(page);
  const state = { details: details(setup) };
  await page.route(`**/api/v1/intake/workflows/${WORKFLOW}/details`, route => route.fulfill({ json: state.details }));
  await page.route(`**/api/v1/intake/workflows/${WORKFLOW}/voice`, route => route.fulfill(setup.voiceFails ? { status: 503, json: { error: { message: 'Máy chủ đang bận' } } }
    : { json: { workflow_id: WORKFLOW, revision: 5, error_code: null, retry_allowed: true, draft: null } }));
  await login(page);
  await page.evaluate(async workflow => { const me = await (await fetch('/api/auth/me')).json();
    sessionStorage.setItem('msa-intake-workflow:' + me.account.id, workflow); }, WORKFLOW);
  await page.goto('/results');
  await expect(page.getByRole('region', { name: 'Thông tin chưa được xét' })).toBeVisible();
  return state;
}
const results = (page: Page) => page.getByRole('region', { name: 'Kết quả tương tác thực tế' });
/** Everything a person can read with every detail opened, except DDInter's own words, which are marked as English. */
async function readable(page: Page) {
  await page.locator('main details').evaluateAll(all => all.forEach(item => { (item as HTMLDetailsElement).open = true; }));
  return page.locator('main').evaluate(main => {
    const hidden = [...main.querySelectorAll<HTMLElement>('[lang=en], code')]; hidden.forEach(item => { item.style.display = 'none'; });
    const text = (main as HTMLElement).innerText; hidden.forEach(item => { item.style.display = ''; }); return text; });
}
const LEAK = /\b[A-Z]+_[A-Z_]{2,}\b|\b(?:SELECTED|AMBIGUOUS|COMPLETED|FAILED|PARTIAL|UNASSESSED|ASSESSED|UNKNOWN|UNAVAILABLE|MAJOR|MODERATE|MINOR|schema|undefined|null|coverage|interaction|identity|mapping|locator)\b|[{}[\]]/;
const SAFE_CLAIM = /không có tương tác|có thể dùng chung|dùng chung được|\ban toàn khi dùng/i;

for (const [type, severity, level, badge, says] of [
  ['DDI', 'CONTRAINDICATED', 'Contraindicated', 'Chống chỉ định', 'xếp mức chống chỉ định'],
  ['DDI', 'MAJOR', 'Major', 'Nghiêm trọng', 'xếp mức nghiêm trọng'],
  ['DDI', 'MODERATE', 'Moderate', 'Trung bình', 'xếp mức trung bình'],
  ['DDI', 'MINOR', 'Minor', 'Nhẹ', 'xếp mức nhẹ'],
  ['DDI', 'UNKNOWN', 'Unknown', 'Chưa rõ mức độ', 'không có nghĩa là nhẹ hay an toàn'],
  ['SOURCE_CONFLICT', 'UNKNOWN', 'Major', 'Nguồn chưa thống nhất', 'không tự chọn một mức'],
  ['SOMETHING_NEW', 'UNKNOWN', 'Major', 'Cần xem lại', 'không có nghĩa là an toàn'],
] as const) test(`a ${type} ${severity} finding names both medicines, its level, next steps and source`, { tag: ["@UC-03", "@F-03.0"] }, async ({ page }) => {
  await open(page, { findings: [ddi(severity, level, 0, 1, type)] });
  const card = results(page).getByRole('article', { name: `Cảnh báo 1: ${badge}, Hatacil 500 và DOMESIM 20 mg` });
  await expect(card.locator('header .badge')).toHaveText(badge);
  await expect(card.locator('.safety-pair')).toContainText('Hatacil 500');
  await expect(card.locator('.safety-pair')).toContainText('DOMESIM 20 mg');
  await expect(card).toContainText('Hoạt chất: Clarithromycin');
  await expect(card).toContainText(says);
  await expect(card).toContainText('không tự ngừng thuốc và không tự đổi liều');
  await expect(card.getByRole('link', { name: '115' })).toHaveCount(['CONTRAINDICATED', 'MAJOR'].includes(severity) || type === 'SOURCE_CONFLICT' ? 1 : 0);
  await card.getByText('Nguồn và bằng chứng').click();
  await expect(card.locator('dl')).toContainText(level);
  await expect(card.locator('dl')).toContainText('bản ghi số 42');
  await expect(card.locator('dl')).toContainText(sha);
  await expect(card.getByRole('link', { name: 'ddinter_downloads_code_J.csv' })).toHaveAttribute('href', 'https://ddinter2.scbdd.com/code_J.csv');
  const text = await readable(page);
  expect(text).not.toMatch(LEAK); expect(text).not.toMatch(SAFE_CLAIM);
});

test('the most important warnings come first and a duplicate is not shown as an unrated interaction', { tag: ["@UC-03", "@F-03.0"] }, async ({ page }) => {
  await open(page, { entries: [entry(0), entry(1), entry(2)], findings: [ddi('MINOR', 'Minor'), unresolved(1, ['NO_MAPPING_RECORD_FOR_COMPONENT']), ddi('UNKNOWN', 'Unknown', 1, 2), duplicate(),
    ddi('MODERATE', 'Moderate', 0, 2), ddi('MAJOR', 'Major')] });
  await expect(results(page).locator('article header .badge')).toHaveText(['Nghiêm trọng', 'Trung bình', 'Trùng hoạt chất', 'Chưa rõ mức độ', 'Nhẹ']);
  await expect(results(page).getByRole('heading', { level: 2 })).toHaveText('Có 1 cảnh báo cần hỏi bác sĩ hoặc dược sĩ sớm');
  const twin = results(page).getByRole('article', { name: /Trùng hoạt chất, Hatacil 500 và Paracetamol 500mg/ });
  await expect(twin).toContainText('Cả hai thuốc đều có Paracetamol');
  await expect(twin).not.toContainText('Chưa rõ mức độ');
  await expect(results(page).getByRole('article', { name: /Chưa rõ mức độ/ })).toContainText('Paracetamol (DDInter gọi là Acetaminophen)');
  await expect(page.getByRole('region', { name: 'Phần chưa kiểm tra được' })).toContainText('DOMESIM 20 mg: Có hoạt chất chưa có dữ liệu tương tác');
  const order = await page.evaluate(() => { const find = (selector: string) => document.querySelector(selector)!;
    return Boolean(find('.safety-finding').compareDocumentPosition(find('.confirmation-table')) & Node.DOCUMENT_POSITION_FOLLOWING); });
  expect(order).toBe(true);
  expect(await readable(page)).not.toMatch(LEAK);
});

test('no record in the source is never shown as safe', { tag: ["@UC-03", "@F-03.1"] }, async ({ page }) => {
  await open(page, { ddiStatus: 'NO_RECORD_IN_LOADED_SUBSET' });
  await expect(results(page)).toContainText('Chưa thấy cảnh báo trong phần đã kiểm tra');
  await expect(results(page)).toContainText('Chưa thấy cảnh báo không có nghĩa là an toàn.');
  await page.getByText('Xem từng cặp thuốc đã đối chiếu').click();
  await expect(results(page)).toContainText('Không thấy bản ghi trong DDInter; chưa thể kết luận là an toàn');
  await expect(results(page).locator('.badge--success, .safety-summary--success')).toHaveCount(0);
  const text = await readable(page); expect(text).not.toMatch(LEAK); expect(text).not.toMatch(SAFE_CLAIM);
});

test('a pair that could not be checked says so and says why', { tag: ["@UC-03", "@F-03.1"] }, async ({ page }) => {
  await open(page, { ddiStatus: 'UNASSESSED', duplicateStatus: 'UNASSESSED', matches: ['SELECTED', 'AMBIGUOUS'], findings: [unresolved(1), unresolved(0, ['NO_MAPPING_RECORD_FOR_COMPONENT'])] });
  await expect(results(page).getByRole('heading', { level: 2 })).toHaveText('Chưa kiểm tra được tương tác giữa các thuốc này');
  await expect(results(page).getByRole('article')).toHaveCount(0);
  await expect(page.getByRole('region', { name: 'Phần chưa kiểm tra được' })).toHaveText(/Hatacil 500: Có hoạt chất chưa có dữ liệu.*DOMESIM 20 mg: Chưa xác định được đúng sản phẩm trong danh mục\. Chọn hoặc sửa lại thuốc 2/s);
  expect(await readable(page)).not.toMatch(LEAK);
});

test('an interrupted check keeps the warnings it found and says more may be missing', { tag: ["@UC-03", "@F-03.4"] }, async ({ page }) => {
  await open(page, { execution: 'FAILED', findings: [ddi('MAJOR', 'Major')] });
  await expect(results(page).getByRole('article')).toHaveCount(1);
  await expect(results(page)).toContainText('Lần kiểm tra bị gián đoạn');
  await expect(results(page)).toContainText('Có thể còn cảnh báo chưa hiện ra');
  expect(await readable(page)).not.toMatch(LEAK);
});

test('one current medicine and missing data are explained as not checked', { tag: ["@UC-03", "@F-03.1"] }, async ({ page }) => {
  const state = await open(page, { assessed: false, entries: [entry(0), entry(1, { negation_raw: 'đã ngừng' })] });
  await expect(page.locator('.result-banner')).toContainText('Cần ít nhất 2 thuốc còn đang dùng');
  await expect(page.locator('.result-banner')).toContainText('Chưa kiểm tra không có nghĩa là an toàn');
  state.details = details({ assessed: false, limitations: ['UNAVAILABLE: a published Core build and, for assessment, an existing Module 3 dataset are required.'] });
  await page.reload();
  await expect(page.locator('.result-banner')).toContainText('Hệ thống chưa có dữ liệu tương tác thuốc');
  await expect(results(page)).toHaveCount(0);
  expect(await readable(page)).not.toMatch(LEAK);
});

test('the profile reminder does not cover warnings on the results page', { tag: ["@UC-03"] }, async ({ page }) => {
  await profileFixture(page);
  await open(page, { findings: [ddi('MAJOR', 'Major')] });
  await page.evaluate(() => { for (const key of Object.keys(localStorage)) if (key.startsWith('profile-reminder:')) localStorage.removeItem(key); });
  await page.reload();
  await expect(results(page).getByRole('article')).toBeVisible();
  await expect(page.getByRole('dialog')).toHaveCount(0);
});

test('allergy and pregnancy are disclosed as not assessed on results and profile', { tag: ["@UC-03", "@F-03.2"] }, async ({ page }) => {
  await open(page, { findings: [ddi('MAJOR', 'Major')] });
  const scope = page.getByRole('region', { name: 'Thông tin chưa được xét' });
  await expect(scope).toContainText('Hệ thống chưa xét dị ứng và thai kỳ');
  await expect(scope).toContainText('đúng cả khi bạn đã ghi các thông tin đó trong hồ sơ');
  await page.goto('/profile');
  await expect(page.getByText('Hệ thống chưa dùng thông tin này khi kiểm tra tương tác thuốc.')).toBeVisible();
});

test('saved warnings stay visible when only the voice transcript cannot be loaded', { tag: ["@UC-03", "@F-03.4"] }, async ({ page }) => {
  await open(page, { findings: [ddi('MAJOR', 'Major')], voiceFails: true });
  await expect(results(page).getByRole('article')).toHaveCount(1);
  await expect(page.getByRole('alert')).toContainText('Máy chủ đang bận');
});

test('a new result is brought into view, and a later error does not hide saved warnings', { tag: ["@UC-03", "@F-03.0", "@F-03.4"] }, async ({ page }) => {
  const state = await open(page, { assessed: false });
  const assessed = details({ findings: [ddi('MAJOR', 'Major')] });
  await page.route('**/api/v1/intake/actions', route => { state.details = assessed; return route.fulfill({ json: assessed.review }); });
  const assess = page.getByRole('button', { name: 'Nhận diện và đánh giá tương tác', exact: true });
  await assess.click();
  const title = results(page).getByRole('heading', { level: 2 });
  await expect(title).toBeFocused(); await expect(title).toBeInViewport();
  await page.unroute('**/api/v1/intake/actions');
  await page.route('**/api/v1/intake/actions', route => route.fulfill({ status: 503, json: { error: { message: 'Máy chủ đang bận' } } }));
  await assess.click();
  await expect(page.getByRole('alert')).toContainText('Máy chủ đang bận');
  await expect(results(page)).toContainText('Đây là kết quả đã lưu trước đó');
  await expect(results(page).getByRole('article')).toHaveCount(1);
});

for (const width of [320, 390, 768, 1366]) test(`the results fit a ${width}px screen without sideways scrolling`, { tag: ["@UC-03"] }, async ({ page }, testInfo) => {
  const long = entry(1, { name_raw: 'Tên thuốc rất dài '.repeat(4) + 'ABCDEFGHIJKLMNOPQRSTUVWXYZABCDEFGHIJ' });
  await open(page, { entries: [entry(0), long, entry(2)], findings: [ddi('MAJOR', 'Major'), duplicate()] }, width);
  await readable(page);
  await page.screenshot({ path: testInfo.outputPath(`results-${width}.png`), fullPage: true });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  const overflow = await page.locator('.safety-results, .safety-results *, .confirmation-scroll, .confirmation-scroll *').evaluateAll(all => all.filter(item => item.scrollWidth > item.clientWidth + 1
    && getComputedStyle(item).display !== 'inline' && !item.closest('svg, .sr-only')).map(item => item.className || item.tagName));
  expect(overflow).toEqual([]);
  const tops = await page.locator('.safety-pair').first().locator('> div').evaluateAll(all => all.map(item => Math.round(item.getBoundingClientRect().top)));
  expect(tops[0] === tops[1]).toBe(width > 700);
});

test('a health profile change after the check is stated next to the saved warnings', { tag: ["@UC-03", "@F-03.2", "@UC-18"] }, async ({ page }) => {
  const state = await open(page, { findings: [ddi('MAJOR', 'Major')] });
  await expect(results(page)).not.toContainText('Hồ sơ sức khỏe đã thay đổi');
  state.details.assessment!.profile_changed = true;
  await page.reload();
  await expect(results(page)).toContainText('Hồ sơ sức khỏe đã thay đổi sau lần kiểm tra này');
  await expect(results(page)).toContainText('Hãy báo thay đổi cho bác sĩ hoặc dược sĩ');
  await expect(results(page).getByRole('article')).toHaveCount(1);
});
