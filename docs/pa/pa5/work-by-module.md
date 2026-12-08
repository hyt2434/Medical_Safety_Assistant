# PA5 — Công việc theo module (Group 02)

Tài liệu này liệt kê toàn bộ việc cần làm để hoàn thành PA5, sắp xếp theo **12 module chức năng** và **5 mảng chung** (test, tài liệu, thuyết trình).
Mỗi phần ghi: ai phụ trách, hiện trạng, cần làm gì, test cần viết, issue và hạn, phải chờ việc nào.

- Hạn chót của từng việc nằm trong milestone theo ngày trên GitHub (`PA5 · dd/mm`).
- Mỗi issue có mục *Depends on* cho biết phải chờ việc nào xong trước.
- Tài liệu liên quan:
  - [`project-status.md`](project-status.md): tình trạng hiện tại, viết dễ hiểu.
  - [`PA5-Plan.md`](PA5-Plan.md): kế hoạch tổng.
  - [`vv/01-project-audit.md`](vv/01-project-audit.md): bản audit kỹ thuật có dẫn chứng.

| Thành viên | GitHub |
|---|---|
| Hoàng Yến Trang | `hyt2434` |
| Cao Hoàng Long | `DRAGON-1312` |
| Lỗ Chí Thành | `thanh12388h` |

## Tổng quan

| # | Module | Phụ trách | Trạng thái | Issue |
|---|---|---|---|---|
| 1 | Đăng nhập, phân quyền, tài khoản | Trang | Một phần | #106, #109, #115 |
| 2 | Nhập thuốc: gõ tay và giọng nói | Thành | Hoàn thành | #116 |
| 3 | Nhập thuốc từ ảnh đơn thuốc (OCR) | Trang | Hoàn thành, còn rủi ro lưu ảnh | #109, #118 |
| 4 | NLP và chatbot | Long | Một phần | #107, #117 |
| 5 | Nhận diện thuốc và dữ liệu tham chiếu (Module 2) | Long | Một phần | #95, #104, #117 |
| 6 | Đánh giá tương tác thuốc (Module 3) | Long | Chưa kiểm được trên máy hiện tại | #95, #117 |
| 7 | Bác sĩ xem xét ca, HCP Review (Module 4) | Trang | Hoàn thành, còn 1 lỗi | #108, #109, #118 |
| 8 | Nhắc thuốc và theo dõi uống thuốc (Module 5) | Thành | Hoàn thành, còn 2 lỗi | #108, #116 |
| 9 | Hồ sơ sức khỏe bệnh nhân | Thành | Chưa tích hợp | #99 |
| 10 | Lịch sử, tóm tắt sức khỏe và chia sẻ | Long, Trang | Chưa tích hợp | #101, #102, #103 |
| 11 | Tủ thuốc cá nhân | Thành | Chưa tích hợp | #100 |
| 12 | Hỗ trợ kỹ thuật (ticket) | Trang | Chưa có backend | #105 |

**Ba việc phải xong đúng ngày 09/12**, vì gần như mọi việc khác đều chờ chúng:
- **#95** (Long): bộ dữ liệu test nhỏ.
- **#96** (Trang): công cụ đo coverage.
- **#98** (Thành): danh sách feature.

---

# A. Các module chức năng

## Module 1 · Đăng nhập, phân quyền, tài khoản (UC-01, UC-15, UC-20) · Trang

**Hiện trạng:** đăng nhập, khóa tài khoản, giới hạn số lần nhập sai mật khẩu, 5 vai trò, admin cấp và thu hồi vai trò đều đã chạy thật.

**Cần làm:**
1. **Tài khoản cá nhân (UC-20):**
   - Người dùng xem và sửa thông tin của mình.
   - Đổi mật khẩu phải nhập mật khẩu cũ. Đổi xong thì mọi phiên đăng nhập cũ hết hiệu lực.
2. **Quản lý tài khoản (UC-15):**
   - Admin tạo, khóa, mở khóa tài khoản.
   - Mọi thao tác được ghi vào nhật ký bảo mật. Admin không được tự khóa chính mình.
3. **Bảo mật:** app kết nối database bằng tài khoản thường thay cho `postgres`, để lớp chặn dữ liệu trong database có hiệu lực.

**Test cần viết:**
- Sai mật khẩu nhiều lần thì bị chặn.
- Tài khoản bị khóa thì không đăng nhập được.
- Người không phải admin gọi API admin thì bị từ chối.
- Phiên hết hạn thì bị từ chối.

**Issue và hạn:** #106 (14/12), #109 (11/12), unit test #115 (16/12).

## Module 2 · Nhập thuốc bằng gõ tay và giọng nói (UC-02) · Thành

**Hiện trạng:** đã chạy thật:
- Tìm thuốc trong danh mục, gợi ý khi gõ sai chính tả.
- Chuyển giọng nói thành chữ bằng Whisper.
- Quy trình nháp → xác nhận → phiên bản mới khi sửa.

**Cần làm:**
1. Không cần thêm chức năng mới.
2. Chuẩn bị máy demo:
   - Tải sẵn model Whisper. Nếu chạy chậm, giảm `WHISPER_MODEL_SIZE` xuống `base`.
   - Chuẩn bị vài file WAV mẫu ngắn.
3. Viết unit test, dùng bản giả lập (mock) của Whisper.

**Test cần viết:**
- Gõ sai chính tả vẫn ra gợi ý đúng.
- File âm thanh rỗng hoặc quá dài.
- Không có model Whisper.
- Sửa sau khi xác nhận tạo phiên bản mới.

**Issue và hạn:** unit test #116 (17/12).

## Module 3 · Nhập thuốc từ ảnh đơn thuốc, OCR (UC-02) · Trang

**Hiện trạng:** đã chạy thật: nhận dạng tiếng Việt và tiếng Anh, đọc được nhiều kiểu đơn (bảng, danh sách đánh số, hóa đơn), sửa và lưu từng thuốc.

**Cần làm:**
1. **Ảnh đơn thuốc phải có chủ:**
   - Lưu kèm người tải lên.
   - Đặt quy định xóa sau một thời gian.
   - Chỉ chủ ảnh được truy cập.
2. Chuẩn bị bộ ảnh đơn thuốc **giả** đã thử trước để demo.

**Test cần viết:**
- Ảnh không đọc được.
- Ảnh sai định dạng.
- Ảnh quá lớn.
- Vai trò không được phép gọi OCR (hỗ trợ kỹ thuật, admin) bị từ chối.

**Issue và hạn:** #109 (11/12), unit test #118 (17/12).

## Module 4 · NLP và chatbot (UC-02 kênh chat, UC-11) · Long

**Hiện trạng:**
- Chatbot tiếng Việt hiểu được câu nói về thuốc và hỏi lại khi thiếu thông tin.
- Phần trả lời thông tin thuốc đang bị tắt.
- Model `qwen3.5:9b` quá nặng để demo.

**Cần làm:**
1. Nối chatbot với dữ liệu tham chiếu để **bật lại phần trả lời thông tin thuốc** (`apps/backend/api/routes/intake.py:102`).
2. Đọc địa chỉ và timeout của Ollama từ biến môi trường (`OllamaProvider.from_env`).
3. **Thử một model nhỏ hơn**, đo thời gian trả lời trên máy demo, rồi báo nhóm để quyết định.
4. Khi không có model, chatbot phải chuyển sang đề nghị nhập tay. Phần này đã có, chỉ cần test lại.

**Test cần viết:**
- Câu hỏi về thuốc có trong danh mục và không có trong danh mục.
- Ollama tắt.
- Quá thời gian chờ.
- Câu không liên quan đến thuốc.

**Issue và hạn:** #107 (10/12), unit test #117 (17/12).

## Module 5 · Nhận diện thuốc và dữ liệu tham chiếu, Module 2 (UC-02, UC-03, UC-14) · Long

**Hiện trạng:**
- Đối chiếu thuốc với danh mục đã chạy.
- Màn hình người rà soát dữ liệu còn dùng dữ liệu giả.
- Test hỏng vì thiếu thư mục dữ liệu không có trong Git (lỗi B001).

**Cần làm:**
1. **Làm đầu tiên:** tạo bộ dữ liệu test nhỏ, tự tạo, trong `tests/fixtures/` để test chạy được ở mọi máy.
2. **Rà soát dữ liệu tham chiếu (UC-14):**
   - API cho người rà soát: hàng đợi, xem chi tiết, quyết định ghép hoặc không ghép, lịch sử.
   - Bắt buộc quyền `catalog.review` / `catalog.edit`.
   - Thay dữ liệu giả ở các trang `/reviewer/...`.

**Test cần viết:**
- Tên thuốc khớp đúng, khớp gần đúng, không khớp.
- Người không phải reviewer gọi API rà soát thì bị từ chối.

**Issue và hạn:** #95 (09/12), #104 (14/12), unit test #117 (17/12).

## Module 6 · Đánh giá tương tác thuốc, Module 3 (UC-03) · Long

**Hiện trạng:** code đã có, nhưng máy hiện tại không có dữ liệu DDInter nên chưa chạy được.

**Cần làm:**
1. Dùng bộ dữ liệu của #95 để test chạy được.
2. Chuẩn bị **dữ liệu DDInter đầy đủ cho máy demo**. Kiểm tra giấy phép sử dụng trước khi đưa vào bài nộp.
3. Đảm bảo khi thiếu dữ liệu thì hệ thống báo "chưa đánh giá được", **không bao giờ báo "an toàn"**.

**Test cần viết:**
- Hai thuốc có tương tác.
- Hai thuốc không có tương tác.
- Thuốc không có trong dữ liệu.
- Thiếu dữ liệu.

**Issue và hạn:** #95 (09/12), unit test #117 (17/12).

## Module 7 · Bác sĩ xem xét ca, HCP Review, Module 4 (UC-04, UC-05) · Trang

**Hiện trạng:** đã chạy thật: bệnh nhân gửi ca, bác sĩ nhắn tin trong ca và ghi kết luận.

**Cần làm:**
1. Chặn gửi trùng yêu cầu khi yêu cầu cũ chưa xử lý (lỗi B007, nằm trong #108).
2. Thêm kiểm tra trong code: bác sĩ không được tự duyệt ca của chính mình. Hiện việc này chỉ bị chặn ở database.
3. Màn hình bác sĩ xem tóm tắt được chia sẻ (thuộc Module 10, #103).

**Test cần viết:**
- Bác sĩ không được giao ca mà vẫn mở ca.
- Bệnh nhân A xem ca của bệnh nhân B.
- Gửi trùng yêu cầu.

**Issue và hạn:** #108 (13/12), #109 (11/12), unit test #118 (17/12).

## Module 8 · Nhắc thuốc và theo dõi uống thuốc, Module 5 (UC-06..UC-09) · Thành

**Hiện trạng:**
- Đã chạy thật: lịch uống thuốc, ghi đã uống / bỏ qua / quên, tỉ lệ tuân thủ 7 ngày.
- Còn lỗi B005, B006.
- Thông báo chỉ hiện trong ứng dụng.

**Cần làm:**
1. **Migration 006** (làm cùng Long):
   - Đề xuất đổi lịch phải mang được nội dung mới (B005).
   - Bật lại được lịch hiện tại (B006).
2. Kích hoạt lịch phải kiểm tra bản đã được bác sĩ duyệt (Trang làm trong #109).
3. Ghi rõ trong slide: chưa gửi thông báo ra điện thoại, đây là giới hạn ngoài phạm vi môn học.

**Test cần viết:**
- Liều đúng giờ, trễ trong khoảng cho phép, trễ quá khoảng cho phép.
- Đổi ngày, đổi múi giờ.
- Sửa liều đã ghi.

**Issue và hạn:** #108 (13/12), unit test #116 (17/12).

## Module 9 · Hồ sơ sức khỏe bệnh nhân (UC-18) · Thành · chưa tích hợp

**Hiện trạng:** đã có bảng trong database và hàm lưu; chưa có API; trang `/profile` dùng dữ liệu giả.

**Cần làm:**
1. API xem và sửa hồ sơ của chính bệnh nhân, dùng `record_health_source` và `project_health_fact` có sẵn.
2. Lưu dị ứng, bệnh nền, các trạng thái "không rõ" và "chưa cung cấp", và nguồn thông tin (bệnh nhân tự khai hay đã được xác nhận).
3. Nối trang `/profile` vào API thật.

**Test cần viết:**
- Hồ sơ trống.
- Dữ liệu sai định dạng.
- Trùng mục.
- Bệnh nhân khác xem hồ sơ thì bị từ chối.

**Issue và hạn:** #99 (11/12).
**Ai đang chờ:** Long cần việc này xong để làm tóm tắt (#102).

## Module 10 · Lịch sử, tóm tắt sức khỏe và chia sẻ (UC-10, UC-12, UC-13) · Long và Trang · chưa tích hợp

**Hiện trạng:** đã có bảng và các hàm tạo tóm tắt, xác nhận, chia sẻ, thu hồi; chưa có API; các trang dùng dữ liệu giả.

**Cần làm:**
1. **Lịch sử (Long, #101, hạn 11/12):** API chỉ đọc, liệt kê thuốc đã xác nhận, kết quả an toàn và kết luận bác sĩ của chính bệnh nhân. Có lọc và phân trang.
2. **Tạo tóm tắt (Long, #102, hạn 13/12):** gom hồ sơ, thuốc, cảnh báo an toàn và tỉ lệ tuân thủ thành một bản tóm tắt. Bệnh nhân xác nhận trước khi dùng.
3. **Chia sẻ (Trang, #103, hạn 15/12):** bệnh nhân chia sẻ tóm tắt cho bác sĩ, có hạn dùng và thu hồi được. Bác sĩ có màn hình xem riêng.

**Test cần viết:**
- Tạo tóm tắt khi thiếu dữ liệu.
- Chia sẻ đã hết hạn.
- Chia sẻ đã bị thu hồi.
- Bác sĩ không được chia sẻ mà vẫn xem.

**Thứ tự bắt buộc:** #99 và #101 → #102 → #103.

## Module 11 · Tủ thuốc cá nhân (UC-19) · Thành · chưa tích hợp

**Hiện trạng:** đã có bảng `medication_cabinet_items` và hàm thêm thuốc; chưa có API và màn hình.

**Cần làm:**
1. API thêm, xem, sửa hạn dùng, xóa thuốc trong tủ; có thể liên kết với thuốc trong danh mục.
2. Làm trang mới và thêm vào menu của bệnh nhân.
3. Nếu bị trễ, chỉ làm thêm và xem. UC-19 vốn là "tính năng tương lai" từ PA3.

**Test cần viết:**
- Thuốc đã hết hạn.
- Thêm trùng.
- Bệnh nhân khác xem tủ thuốc thì bị từ chối.

**Issue và hạn:** #100 (12/12).

## Module 12 · Hỗ trợ kỹ thuật, ticket (UC-16, UC-17) · Trang · chưa có backend

**Hiện trạng:** đã có bảng và phân quyền trong database; chưa có dòng code backend nào; giao diện dùng `demoTickets`.

**Cần làm:**
1. Người dùng (mọi vai trò) tạo ticket báo lỗi và xem ticket của mình.
2. Nhân viên hỗ trợ xem hàng đợi, nhận xử lý, trả lời, đổi trạng thái (quyền `operations.queue` / `operations.assign`).
3. Thay `demoTickets` trong `apps/frontend/src/state.tsx` bằng gọi API thật.

**Test cần viết:**
- Người thường xem ticket của người khác thì bị từ chối.
- Ticket đã đóng mà vẫn trả lời.
- Người không phải nhân viên hỗ trợ mở hàng đợi thì bị từ chối.

**Issue và hạn:** #105 (12/12).

---

# B. Các mảng chung

## B1 · Hạ tầng test và CI · Trang

1. **#96 (09/12)** Cài công cụ đo coverage: Python có đo nhánh, vitest cho frontend, istanbul cho system test. Đo con số ban đầu.
2. **#97 (10/12)** Viết lệnh `scripts/test-unit.ps1` và `scripts/test-system.ps1`; ghi vào README.
3. **#139 (11/12)** CI bằng GitHub Actions, sau khi #95–#97 xong: PR vào `dev` phải có 2 dấu xanh. Chỉ làm CI, không làm CD.
4. **#114 (15/12)** Khung testing agent `tests/agents/`. Mỗi agent ứng với một component và gồm: file cần test, prompt sinh test, lệnh chạy, báo cáo.
5. **#119 (18/12)** Tổng hợp coverage unit ≥80% (dòng lệnh, hàm, nhánh) và chụp màn hình báo cáo.

## B2 · Unit test theo module (mục c.1 của PA5) · mỗi người phần của mình

Yêu cầu chung cho mọi test:
- Có assertion rõ ràng.
- Đủ 3 loại ca: bình thường, biên, lỗi.
- Giả lập (mock) database và các model AI.

| Issue | Người | Hạn | Module |
|---|---|---|---|
| #115, #118 | Trang | 16–17/12 | Module 1, 3, 7, 12, tầng API, tiện ích frontend |
| #116 | Thành | 17/12 | Module 2, 8, 9, 11 |
| #117 | Long | 17/12 | Module 4, 5, 6, 10 |

## B3 · Test case thủ công và test report (mục b) · Thành chủ trì

1. **#98 (09/12)** Danh sách feature `F-xx` tách từ UC-01..UC-20, cộng bảng kịch bản ↔ feature.
2. **#111 (15/12)** Workbook test case PA5: dùng lại 114 test case của PA4, thêm test case cho chức năng mới và test case bảo mật. Ai làm UC nào thì viết test case cho UC đó.
3. **#112 (21/12)** Chạy **toàn bộ** test case và ghi kết quả thật. Chia UC:
   - Trang: UC-01, 04, 05, 13, 15, 16, 17, 20.
   - Long: UC-03, 10, 11, 12, 14.
   - Thành: UC-02, 06, 07, 08, 09, 18, 19.
4. **#113 (22/12)** Test report: số UC, số test case, pass, fail, số defect, danh sách lỗi.
5. **#123 (23/12)** Test Plan v3.0.

## B4 · System test tự động bằng Playwright (mục c.2) · cả nhóm, Trang điều phối

1. **#120 (20/12)** Mỗi người viết ≥5 kịch bản cho mỗi UC của mình.
   - Chạy trên backend thật với dữ liệu giả.
   - Tên test có tag `@UC-xx @F-xx`.
2. **#121 (21/12)** Trang chạy toàn bộ có đo coverage; tính độ phủ chức năng ≥80%.

## B5 · Tài liệu, tracking, thuyết trình, nộp bài

| Việc | Người | Hạn |
|---|---|---|
| #110 Cập nhật tài liệu kiến trúc và RBAC | Trang | 16/12 |
| #126 Release v0.5.0 và README | Trang | 22/12 |
| #122 Automated Testing Report (mỗi người viết phần mình) | Trang chủ trì | 23/12 |
| #124 Báo cáo Tracking (board, issue, PR, contributors) | Trang | 24/12 |
| #125 Weekly report | Thành tổng hợp | 24/12 |
| #127 Slide 15–20 trang, chia phần nói | Long chủ trì | 25/12 |
| #128 Kịch bản demo, dữ liệu demo, video dự phòng | Thành | 25/12 |
| #129 Hỏi đáp và học chéo: mỗi người hiểu module của người khác | Cả nhóm | 27/12 |
| #130 Đóng gói `PA5-Group02.zip` | Trang | 28/12 |

---

# C. Quy tắc chung

1. Mỗi issue làm trên một nhánh riêng tạo từ `dev`. PR có dòng `Closes #số`, nhờ một người khác review rồi mới merge.
2. Không ghi Pass cho test chưa chạy. Mọi con số trong báo cáo phải trỏ được tới log hoặc report.
3. Chỉ dùng dữ liệu giả. Không commit dữ liệu bệnh nhân thật, mật khẩu hay secret.
4. Commit chỉ đứng tên người làm; không thêm dòng `Co-Authored-By` của công cụ AI.
5. Cập nhật trạng thái issue và board khi xong từng phần. Điểm tracking chấm dựa trên lịch sử này.
