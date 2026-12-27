import { test, expect } from './coverage';
import { fixture, login } from './intake-fixture';

test('new prescription starts empty and the next OCR does not append to the old draft', { tag: ["@UC-02", "@F-02.0"] }, async ({ page }) => {
  const state = await fixture(page); await login(page); await page.goto('/intake');
  const upload = () => page.getByLabel('Chọn ảnh toa thuốc', { exact: true }).setInputFiles('public/assets/prescription-sample.png');
  await upload(); await page.getByRole('button', { name: 'Đọc thông tin từ ảnh', exact: true }).click();
  await expect(page.getByLabel('Tên thuốc #1', { exact: true })).toBeVisible();
  const oldId = state.review.workflow_id;
  await page.getByRole('button', { name: 'Nhập toa mới', exact: true }).click();
  await page.getByRole('button', { name: 'Giữ toa hiện tại', exact: true }).click();
  await expect(page.getByLabel('Tên thuốc #1', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Nhập toa mới', exact: true }).click();
  await page.getByRole('button', { name: 'Bắt đầu toa mới', exact: true }).click();
  await expect(page.getByLabel('Tên thuốc #1', { exact: true })).toHaveCount(0);
  expect(state.review.workflow_id).not.toBe(oldId);
  await upload(); await page.getByRole('button', { name: 'Đọc thông tin từ ảnh', exact: true }).click();
  await expect(page.getByLabel('Tên thuốc #1', { exact: true })).toBeVisible();
  await expect(page.getByLabel('Tên thuốc #2', { exact: true })).toHaveCount(0);
  await page.reload();
  await expect(page.getByLabel('Tên thuốc #1', { exact: true })).toBeVisible();
  expect(state.review.entries).toHaveLength(1);
});

test('OCR explains recognized text with unsupported structure instead of claiming no text', { tag: ["@UC-02", "@F-02.2"] }, async ({ page }) => {
  const state = await fixture(page);
  await page.route('**/api/v1/intake/workflows/*/ocr', route => route.fulfill({ json: {
    review: state.review, ocr: { medication_entries: [], extraction_run: { raw_output: {
      ocr: { text: 'Literal OCR text' }, parsed: { review_guidance: {
        message: 'Đã đọc được chữ nhưng chưa tách được danh sách thuốc. Hãy chọn vùng thuốc.'
      } }
    } } }
  } }));
  await login(page); await page.goto('/intake');
  await page.getByLabel('Chọn ảnh toa thuốc', { exact: true }).setInputFiles('public/assets/prescription-sample.png');
  await page.getByRole('button', { name: 'Đọc thông tin từ ảnh', exact: true }).click();
  await expect(page.getByRole('alert')).toContainText('Đã đọc được chữ nhưng chưa tách được danh sách thuốc');
  await expect(page.getByLabel('Tên thuốc #1', { exact: true })).toHaveCount(0);
});

test('OCR evidence shows where each field was read and flags unclear words (HTTP fixtures)', { tag: ["@UC-02", "@F-02.1"] }, async ({ page }) => {
  const box = (top: number) => ({ left: 100, top, right: 400, bottom: top + 40 });
  await fixture(page, {}, { ocr: { image_input: { full_normalized_size: [1024, 1536] } }, parsed: { medications: [{ field_evidence: {
    name_raw: { box: box(200), min_confidence: 91, low_confidence: false, match: 'exact' },
    strength_raw: { box: box(260), min_confidence: 52, low_confidence: true, match: 'exact' },
  } }] } });
  await login(page); await page.goto('/intake');
  await page.getByLabel('Chọn ảnh toa thuốc', { exact: true }).setInputFiles('public/assets/prescription-sample.png');
  await page.getByRole('button', { name: 'Đọc thông tin từ ảnh', exact: true }).click();
  const nameCrop = page.getByRole('img', { name: 'Ảnh gốc của Tên thuốc #1', exact: true });
  // Only what needs attention is open: the unclear strength and the missing form. The clear name is plain text.
  await expect(page.getByRole('img', { name: 'Ảnh gốc của Hàm lượng #1', exact: true })).toBeVisible();
  await expect(page.getByLabel('Dạng thuốc #1', { exact: true })).toBeVisible();
  await expect(page.getByLabel('Tên thuốc #1', { exact: true })).toHaveCount(0);
  await expect(page.locator('.read-fields')).toContainText('Panadol Viên Sui');
  await page.getByRole('button', { name: 'Sửa các mục này', exact: true }).click();
  await expect(nameCrop).toBeVisible();
  await expect(page.getByRole('img', { name: 'Ảnh gốc của Dạng thuốc #1', exact: true })).toHaveCount(0);
  // The crop is cut in the browser from the user's own file; no page image is requested from the server.
  expect(await nameCrop.locator('img').getAttribute('src')).toMatch(/^blob:/);
  const strength = page.getByLabel('Hàm lượng #1', { exact: true });
  await expect(strength).toHaveClass(/is-low-confidence/);
  await expect(strength).toHaveAccessibleDescription(/không rõ/);
  await expect(page.getByLabel('Tên thuốc #1', { exact: true })).not.toHaveClass(/is-low-confidence/);
  await strength.fill('500 mg');
  await expect(strength).not.toHaveClass(/is-low-confidence/);
  await page.getByRole('button', { name: 'Nhập toa mới', exact: true }).click();
  await page.getByRole('button', { name: 'Bắt đầu toa mới', exact: true }).click();
  await expect(nameCrop).toHaveCount(0);
});

test('OCR without field evidence shows no crops (HTTP fixtures)', { tag: ["@UC-02"] }, async ({ page }) => {
  await fixture(page); await login(page); await page.goto('/intake');
  await page.getByLabel('Chọn ảnh toa thuốc', { exact: true }).setInputFiles('public/assets/prescription-sample.png');
  await page.getByRole('button', { name: 'Đọc thông tin từ ảnh', exact: true }).click();
  await expect(page.getByLabel('Tên thuốc #1', { exact: true })).toBeVisible();
  await expect(page.getByRole('img', { name: /^Ảnh gốc của/ })).toHaveCount(0);
  await expect(page.getByLabel('Hàm lượng #1', { exact: true })).not.toHaveClass(/is-low-confidence/);
});

test('persisted OCR edits, revision and confirmation precede explicit safety requests (HTTP fixtures)',{ tag: ["@UC-02", "@F-02.0", "@F-02.3", "@UC-03", "@F-03.1"] }, async({page})=>{
  const state=await fixture(page);await login(page);await page.goto('/intake');
  await page.getByLabel('Chọn ảnh toa thuốc',{exact:true}).setInputFiles('public/assets/prescription-sample.png');
  await page.getByRole('button',{name:'Đọc thông tin từ ảnh',exact:true}).click();
  await expect(page.getByRole('button',{name:'Xác nhận danh sách',exact:true})).toHaveCount(0);
  await page.getByRole('button',{name:'Tiếp tục xác nhận',exact:false}).click();
  await expect(page).toHaveURL('/verify');
  await page.getByText('Sửa thông tin thuốc',{exact:true}).click();
  const pane=page.getByRole('region',{name:'Bản nháp đã lưu trên máy chủ'});
  const confirm=pane.getByRole('button',{name:'Xác nhận danh sách',exact:true});
  await expect(confirm).toBeDisabled();
  await page.getByLabel('Tên thuốc #1',{exact:true}).fill('Panadol Viên Sủi');
  await page.getByLabel('Dạng thuốc #1',{exact:true}).fill('Viên sủi');
  await page.getByLabel('Liều mỗi lần #1',{exact:true}).fill('một viên');
  await page.getByRole('button',{name:'Lưu thay đổi thuốc 1',exact:true}).click();
  await pane.getByRole('checkbox').check();await expect(confirm).toBeEnabled();
  await page.getByLabel('Thời điểm #1',{exact:true}).fill('mỗi sáng sau ăn');await expect(confirm).toBeDisabled();
  expect(state.calls.some(c=>c.path.endsWith('/confirm')||c.path.endsWith('/actions'))).toBe(false);
  await page.getByRole('button',{name:'Lưu thay đổi thuốc 1',exact:true}).click();
  await pane.getByRole('checkbox').check();await confirm.dblclick();
  await expect(page.getByRole('button',{name:'Nhận diện và đánh giá tương tác',exact:true})).toBeEnabled();
  expect(state.calls.filter(c=>c.path.endsWith('/confirm'))).toHaveLength(1);
  expect(state.calls.filter(c=>c.path.endsWith('/actions'))).toHaveLength(0);
  await page.getByRole('button',{name:'Nhận diện và đánh giá tương tác',exact:true}).click();
  await expect(page.getByRole('region',{name:'Kết quả tương tác thực tế'})).toContainText('Kiểm tra chưa đầy đủ');
  await expect(page.getByRole('region',{name:'Kết quả tương tác thực tế'})).toContainText('không có nghĩa là an toàn');
  await page.getByRole('button',{name:'Sửa danh sách đã xác nhận',exact:true}).click();
  await expect(page.getByRole('region',{name:'Kết quả tương tác thực tế'})).toHaveCount(0);
  await page.getByLabel('Liều mỗi lần #1',{exact:true}).fill('hai viên');
  await page.getByRole('button',{name:'Lưu thay đổi thuốc 1',exact:true}).click();
  expect(state.review.entries[0].confirmed).toBe(false);
  expect(state.review.entries[0].medication.administrations?.[0].timing_raw).toBe('mỗi sáng sau ăn');
});

test('crop coordinates reach Core OCR without exposing engine diagnostics (HTTP fixtures)',{ tag: ["@UC-02", "@F-02.0"] }, async({page})=>{
  const state=await fixture(page);await login(page);await page.goto('/intake');
  await page.getByLabel('Chọn ảnh toa thuốc',{exact:true}).setInputFiles('public/assets/prescription-sample.png');
  await page.getByText('Chọn vùng cần đọc',{exact:false}).click();
  await page.getByRole('button',{name:'Điều chỉnh bằng bàn phím',exact:true}).click();
  await page.getByLabel('Phải',{exact:true}).fill('62');
  await page.getByRole('button',{name:'Đọc thông tin từ ảnh',exact:true}).click();
  await expect(page.getByLabel('Tên thuốc #1',{exact:true})).toHaveValue('Panadol Viên Sui');
  expect(state.crop).toContain('name="region"');expect(state.crop).toContain('"right":0.62');
  await expect(page.getByText('engine-private-diagnostic',{exact:false})).toHaveCount(0);
});

test('manual catalog preserves second product and build through form edits; double click sends once (HTTP fixtures)',{ tag: ["@UC-02", "@F-02.0"] }, async({page})=>{
  const state=await fixture(page);await login(page);await page.goto('/intake?mode=manual');
  await page.getByLabel('Tìm thuốc trong danh mục',{exact:true}).fill('Lenalimid');
  await expect(page.getByRole('button',{name:/^Chọn Lenalimid/})).toHaveCount(2);
  await expect(page.getByRole('button',{name:'Lưu thuốc vào bản nháp',exact:true})).toHaveCount(0);
  await page.getByRole('button',{name:'Chọn Lenalimid — catalog-2',exact:true}).click();
  await page.getByLabel('Hàm lượng theo nhãn',{exact:true}).fill('10 mg');
  await page.getByLabel('Liều mỗi lần',{exact:true}).fill('một viên');
  await page.getByRole('button',{name:'Lưu thuốc vào bản nháp',exact:true}).dblclick();
  await expect(page.getByLabel('Tên thuốc #1',{exact:true})).toHaveValue('Lenalimid');
  const saved=state.calls.filter(c=>c.path.endsWith('/manual'));
  expect(saved).toHaveLength(1);expect(saved[0].body.source_medication_id).toBe('catalog-2');expect(saved[0].body.dataset_build).toBe('b'.repeat(64));
  await page.getByLabel('Liều mỗi lần #1',{exact:true}).fill('hai viên');
  await page.getByRole('button',{name:'Lưu thay đổi thuốc 1',exact:true}).click();
  await expect.poll(()=>state.review.entries[0].medication.dose_raw).toBe('hai viên');
  expect(state.calls.at(-1)!.body.source_medication_id).toBe('catalog-2');
  expect(state.calls.some(c=>c.path.endsWith('/actions'))).toBe(false);
});

test('Voice retains editable transcript after invalid audio and submits the reviewed text (HTTP fixtures)',{ tag: ["@UC-02", "@F-02.0", "@F-02.2"] }, async({page})=>{
  const state=await fixture(page);await login(page);await page.goto('/chat');await page.getByRole('button',{name:'Nhập bằng giọng nói',exact:true}).click();
  await page.getByLabel('Tải âm thanh',{exact:true}).setInputFiles({name:'fixture.wav',mimeType:'audio/wav',buffer:Buffer.from('HTTP fixture, not real audio')});
  await page.getByRole('button',{name:'Chuyển thành văn bản',exact:true}).click();
  await expect(page.getByTestId('raw-transcript')).toHaveText('Panadone năm trăm miligam');
  await page.getByLabel('Bản chép lời để gửi',{exact:true}).fill('Panadol 500 mg, hai viên');
  await page.getByLabel('Tải âm thanh',{exact:true}).setInputFiles({name:'empty.wav',mimeType:'audio/wav',buffer:Buffer.alloc(0)});
  await page.getByRole('button',{name:'Chuyển thành văn bản',exact:true}).click();
  await expect(page.getByRole('alert')).toContainText('Không đọc được tệp âm thanh này');
  await expect(page.getByLabel('Bản chép lời để gửi',{exact:true})).toHaveValue('Panadol 500 mg, hai viên');
  await page.getByRole('button',{name:'Xác nhận và gửi',exact:true}).dblclick();
  await expect(page.getByLabel('Bản chép lời để gửi',{exact:true})).toHaveCount(0);
  await page.goto('/intake');
  await expect(page.getByLabel('Liều mỗi lần #1',{exact:true})).toHaveValue('hai viên');
  expect(state.calls.filter(c=>c.path.endsWith('/voice/submit'))).toHaveLength(1);
  expect(state.calls.some(c=>c.path.endsWith('/confirm')||c.path.endsWith('/actions'))).toBe(false);
});

test('chat renders backend QA and does not create a local medication draft; expiry clears medical UI (HTTP fixtures)',{ tag: ["@UC-11", "@F-11.0"] }, async({page})=>{
  const state=await fixture(page);await login(page);await page.goto('/chat');
  await page.getByLabel('Tin nhắn',{exact:true}).fill('Thuốc X có hàm lượng bao nhiêu?');
  await page.getByRole('button',{name:'Gửi tin nhắn',exact:true}).click();
  await expect(page.getByRole('region',{name:'Câu trả lời có nguồn'})).toContainText('Phạm vi dữ liệu: Chưa đánh giá');
  await expect(page.getByRole('region',{name:'Câu trả lời có nguồn'})).not.toContainText(/UNASSESSED|UNAVAILABLE/);
  await expect(page.getByLabel('Tên thuốc #1',{exact:true})).toHaveCount(0);
  expect(state.review.entries).toHaveLength(0);
  await page.route('**/api/v1/intake/messages',route=>route.fulfill({status:401,json:{error:{message:'Phiên đã hết hạn'}}}));
  await page.getByLabel('Tin nhắn',{exact:true}).fill('Bổ sung thông tin');
  await page.getByRole('button',{name:'Gửi tin nhắn',exact:true}).click();
  await expect(page.getByLabel('Email',{exact:true})).toBeVisible();
  await expect(page.getByRole('region',{name:'Bản nháp đã lưu trên máy chủ'})).toHaveCount(0);
});

test('API failures and denied microphone retain input and never display sample safety results (HTTP fixtures)',{ tag: ["@UC-02", "@F-02.2"] }, async({page})=>{
  await page.addInitScript(()=>{Object.defineProperty(navigator,'mediaDevices',{value:{getUserMedia:()=>Promise.reject(new DOMException('denied','NotAllowedError'))}})});
  await fixture(page);await login(page);await page.goto('/chat');await page.getByRole('button',{name:'Nhập bằng giọng nói',exact:true}).click();
  await page.getByRole('button',{name:'Thu âm',exact:true}).click();
  await expect(page.getByRole('alert')).toContainText('Microphone');
  await page.goto('/chat');
  await page.getByLabel('Tin nhắn',{exact:true}).fill('Dữ liệu chưa gửi được');
  await page.route('**/api/v1/intake/messages',route=>route.fulfill({status:503,json:{error:{message:'Máy chủ đang bận'}}}));
  await page.getByRole('button',{name:'Gửi tin nhắn',exact:true}).click();
  await expect(page.getByRole('alert')).toContainText('Máy chủ đang bận');
  await expect(page.getByLabel('Tin nhắn',{exact:true})).toHaveValue('Dữ liệu chưa gửi được');
  await expect(page.getByRole('region',{name:'Kết quả tương tác thực tế'})).toHaveCount(0);
});
