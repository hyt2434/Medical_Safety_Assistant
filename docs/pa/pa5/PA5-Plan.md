# PA5 — Kế hoạch hoàn thiện dự án (Group 02)

Đề bài: [`PA5.pdf`](PA5.pdf) — trình bày 8:00 ngày 29/12/2026, nộp bài 31/12/2026, tổng 170 điểm.
Mọi task là issue trên GitHub, nằm trên board *Medical Safety Assistant*. Mỗi issue thuộc một milestone theo **ngày hạn chót** (`PA5 · dd/mm (Thứ)`); mô tả issue ghi rõ người phụ trách và mục *Depends on* (các issue phải xong trước), đồng thời được gắn quan hệ *blocked by* trong ô Relationships.
Tình trạng đồ án giải thích dễ hiểu: [`project-status.md`](project-status.md). Bản kỹ thuật có dẫn chứng: [`vv/01-project-audit.md`](vv/01-project-audit.md).

| Thành viên | GitHub | Phụ trách chính |
|---|---|---|
| Hoàng Yến Trang | `hyt2434` | PM, OCR, UI, HCP, DevOps, RBAC, coverage, tracking |
| Cao Hoàng Long | `DRAGON-1312` | NLP, chatbot, safety/DDInter, reference data, database |
| Lỗ Chí Thành | `thanh12388h` | Voice, manual input, reminders, health profile, QA, test report |

## Đề bài yêu cầu gì và issue nào đáp ứng

| Mục PA5 | Điểm | Cần nộp / cần đạt | Issue |
|---|---|---|---|
| a. Implementation | (chấm ở demo) | Mọi chức năng đã được triển khai trước khi test | #99–#109 |
| b. Test case, thực thi, report | 15 | ≥3 TC mỗi UC; Actual Result, Status, Tester, Date thật; report có số UC, số TC, pass, fail, số defect | #111, #112, #113 |
| c.1 Unit test bằng testing agents | 30 (chung c) | Agent cho các component chính; có mock; ca normal, BVA và lỗi; chạy bằng 1 lệnh ghi trong README | #114–#119 |
| c.2 System/UI test | | ≥5 kịch bản mỗi UC; functional coverage ≥80% | #98, #120, #121 |
| c.3 Coverage | | Statement ≥80% cho cả unit và system test; có method và branch coverage | #96, #97, #119, #121 |
| c.4 Báo cáo automated testing | | 1 tài liệu: agents, test case, mapping feature, coverage kèm ảnh chụp | #122 |
| d. Execution & Tracking | 20 | Board, issue, PR, review, release | #124, #126 |
| e. Weekly report | 5 | Task chi tiết, có người phụ trách | #125 |
| f. Thuyết trình + vấn đáp | 100 | 15–20 slide, mỗi người nói ≥2 phút, demo, trả lời câu hỏi cá nhân | #127, #128, #129 |
| Nộp bài | — | `PA5-Group02.zip`, README; nếu >10 MB thì nộp link Drive | #130 |

## Thứ tự làm việc

Mỗi nhóm việc phụ thuộc vào nhóm trước đó. Đừng bắt đầu viết test hàng loạt khi nhóm 0 chưa xong.

### 0. Nền tảng (P0, chặn mọi việc khác)
- #95 Fixture dữ liệu tham chiếu offline, để unit test không cần thư mục `data/` (đóng B001) — **Long**
- #96 Công cụ coverage: coverage.py có branch, vitest + v8, istanbul cho system test; đo baseline — **Trang**
- #97 Lệnh chạy test duy nhất (`scripts/test-unit.ps1`, `scripts/test-system.ps1`) và mục Testing trong README — **Trang**
- #98 Danh sách feature F-xx tách từ UC-01..UC-20, ma trận kịch bản ↔ feature — **Thành**
- #139 CI tối giản bằng GitHub Actions: unit test có coverage, build frontend, Playwright chế độ SQLite riêng; `dev` chỉ nhận PR khi CI xanh và có 1 review. Không làm CD/deploy. Làm sau #95–#97 — **Trang**

### 1. Hoàn thiện chức năng (mục a)
Mỗi issue gồm: API có kiểm quyền và chỉ trả dữ liệu của chính người dùng, lưu vào bảng PostgreSQL có sẵn, UI gọi API thật thay cho dữ liệu demo, unit test, và test từ chối truy cập (bệnh nhân khác, sai vai trò, chưa đăng nhập).

| Issue | UC | Nội dung | Người làm |
|---|---|---|---|
| #99 | UC-18 | Hồ sơ sức khỏe bệnh nhân | Thành |
| #100 | UC-19 | Tủ thuốc cá nhân | Thành |
| #101 | UC-10 | Lịch sử thuốc và kết quả an toàn | Long |
| #102 | UC-12 | Tạo tóm tắt sức khỏe | Long |
| #103 | UC-13 | Chia sẻ tóm tắt cho HCP, màn hình xem của HCP | Trang |
| #104 | UC-14 | Rà soát dữ liệu tham chiếu thuốc (reviewer) | Long |
| #105 | UC-16, UC-17 | Ticket hỗ trợ: báo lỗi và xử lý | Trang |
| #106 | UC-20, UC-15 | Tài khoản cá nhân; admin tạo, khóa, mở khóa tài khoản | Trang |
| #107 | UC-11 | Bật trả lời thông tin thuốc, đọc cấu hình Ollama từ env | Long |
| #108 | UC-04, UC-07 | Migration 006 cho đề xuất lịch nhắc (B005, B006, B007) | Thành + Long |
| #109 | — | Sửa lỗi bảo mật từ audit (SEC-1..3, BUG-4, BUG-5) | Trang |
| #110 | — | Cập nhật tài liệu kiến trúc và RBAC đã lỗi thời | Trang |

### 2. Test case thủ công (mục b)
- #111 Workbook test case PA5: dùng lại 114 TC của PA4, thêm TC cho chức năng mới và TC bảo mật/RBAC. Thành giữ file; ai làm UC nào thì viết TC cho UC đó.
- #112 Chạy TOÀN BỘ test case, ghi kết quả thật, lưu bằng chứng vào `docs/pa/pa5/evidence/`.
  - Trang: UC-01, 04, 05, 13, 15, 16, 17, 20
  - Long: UC-03, 10, 11, 12, 14
  - Thành: UC-02, 06, 07, 08, 09, 18, 19
- #113 Workbook test report (summary, bug report, screenshots) — **Thành**

### 3. Unit test bằng testing agents (mục c.1)
Một testing agent ứng với một component. Agent gồm prompt sinh test cho AI coding agent, lệnh chạy pytest hoặc vitest cho riêng component đó, và báo cáo JSON/HTML có kết quả và coverage. Mọi agent chạy được không cần thao tác tay.
Mỗi hàm được test cần có assertion rõ ràng và đủ ba loại ca: normal, biên (BVA) và lỗi. DB, Ollama, Whisper và Tesseract đều được mock.

| Issue | Component | Người làm |
|---|---|---|
| #114 | Khung agent và runner `tests/agents/` | Trang |
| #115 | Auth/RBAC, Admin, tầng API routes | Trang |
| #116 | Intake manual/voice, Reminders/Adherence, Cabinet/Profile | Thành |
| #117 | NLP/Chatbot, Module 2, Module 3, Summary/History, repositories | Long |
| #118 | OCR, HCP review, tiện ích frontend (vitest) | Trang |
| #119 | Tổng hợp coverage unit ≥80% (statement, method, branch) | Trang |

### 4. System/UI test (mục c.2, c.3)
- #120 Playwright ≥5 kịch bản mỗi UC, chạy trên backend thật, PostgreSQL và dữ liệu demo tổng hợp. Tên test gắn tag `@UC-xx @F-xx`. Chia UC như #112.
- #121 Chạy system test có coverage cho server và trình duyệt; tính functional coverage — **Trang**

### 5. Báo cáo và tracking (mục c.4, d, e)
- #122 Automated Testing Report (một `main.tex`, nội dung mới tô xanh) — Trang chủ trì, mỗi người viết phần agent và UC của mình
- #123 Test Plan v3.0 — **Thành**
- #124 Project Execution & Tracking PA5 — **Trang**
- #125 Weekly report — mỗi người cập nhật phần của mình, Thành tổng hợp
- #126 Release v0.5.0 và README — **Trang**

### 6. Thuyết trình và vấn đáp (mục f, 100 điểm)
- #127 Slide 15–20 trang — Long chủ trì, cả nhóm cùng làm
- #128 Kịch bản demo, dữ liệu demo seed, video dự phòng — **Thành**
- #129 Ngân hàng câu hỏi và buổi học chéo — cả nhóm
- #130 Gói nộp bài — **Trang**

Giảng viên sẽ hỏi mỗi người về phần **người khác** làm. Ai cũng phải giải thích được mọi module, các quyết định thiết kế, code và kết quả test.

## Quy tắc chung
1. Mỗi issue làm trên một nhánh riêng, mở PR vào `dev`, có một thành viên khác review rồi mới merge. `dev` chỉ vào `main` khi ra release.
2. Không ghi Pass cho test chưa chạy. Mọi con số trong báo cáo (số test, coverage) phải trỏ được tới file log hoặc report.
3. Chỉ dùng dữ liệu tổng hợp. Không commit dữ liệu bệnh nhân thật, mật khẩu hay secret.
4. Mọi tài liệu PA5 theo quy ước cũ: một `main.tex` cho mỗi tài liệu, nội dung mới tô xanh, thêm dòng revision; giữ nguyên ID UC-01..UC-20 và tên module.
5. Cập nhật trạng thái issue và board mỗi khi làm xong một phần. Điểm tracking (20) chấm dựa trên lịch sử này.
