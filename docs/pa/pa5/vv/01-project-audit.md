# PA5 V&V — 01. Đánh giá hiện trạng dự án (Stage 1–2)

- Ngày: 2026-12-08. Phiên bản đánh giá: `main` @ `3d0d3f22` (release v0.4.0 cộng các commit tài liệu sau đó).
- Phương pháp: đọc tĩnh source code, migration, cấu hình, test và tài liệu; đọc hai workbook PA4. **Không chạy test và không khởi động ứng dụng trong đợt này.** Vì vậy mọi nhận định về hành vi lúc chạy đều phải được xác nhận lại bằng test (#112, #120).
- Nhãn trạng thái dùng trong tài liệu: COMPLETE, PARTIAL, NOT IMPLEMENTED, NOT INTEGRATED, BLOCKED, UNVERIFIED.

## 1. Kiến trúc thực tế
- Backend: FastAPI và uvicorn (`apps/backend/app.py`). App gồm 7 router: auth, admin, ocr, reference, intake, hcp, reminders (`apps/backend/api/app.py:40-46`), tổng cộng 54 endpoint.
- Auth DB: SQLAlchemy và Alembic (`db/auth/migrations/versions/001–005`), dùng SQLite hoặc PostgreSQL.
- Core DB: PostgreSQL, schema `msa` và `msa_ref`, truy cập bằng psycopg 3 với SQL thuần (`src/shared/db/repository.py`). Migration `db/migrations/001–005`, có row-level security và trigger bảo vệ.
- Frontend: React, TypeScript và Vite (`apps/frontend`). Route khai báo tại `apps/frontend/src/App.tsx:384-470`.
- Phụ thuộc ngoài: tesseract.js chạy qua Node (OCR), faster-whisper (voice), Ollama/Qwen (NLP), chỉ mục DDInter (đánh giá tương tác thuốc).
- `apps/backend/src/` không được git theo dõi và chỉ chứa file cache cũ: đây là code chết.

## 2. Ma trận hoàn thành module

| UC | UI | Backend / API | DB | Test hiện có | Trạng thái | Bằng chứng |
|---|---|---|---|---|---|---|
| UC-01 Sign In | Thật | `routes/auth.py`, `src/shared/auth/*` | auth 001–005 | backend, acceptance, Playwright | COMPLETE | `sessions.py`, `throttle.py`, `passwords.py` |
| UC-02 Nhập & xác nhận thuốc | Thật | `routes/intake.py`, `routes/ocr.py` | `msa.intake_*`, `medication_entry_versions` | nhiều | COMPLETE; lúc chạy cần Tesseract và Whisper | `001_v4.sql:276-405` |
| UC-03 Kiểm tra an toàn | Thật | ASSESS qua `/intake/actions` | `safety_assessments`, `safety_findings` | lỗi do thiếu data | BLOCKED: không có `data/DDInter` trong workspace (B001) | `official_ddinter/dataset.py:193`, `application.py:543-545` |
| UC-04, UC-05 HCP review | Thật | `routes/hcp.py`, `src/module4_hcp/service.py` | `review_*` và RLS | có | COMPLETE; còn B007 | `003_system_domains.sql:100-158` |
| UC-06..UC-09 Nhắc thuốc, liều, tuân thủ | Thật | `routes/reminders.py`, `src/module5_reminders` | schedules, reminder_settings, dose_records | có | COMPLETE cho phần trong app; chưa có cơ chế gửi thông báo thật; còn B005, B006 | `domain_repository.py:3-4` |
| UC-10 Lịch sử thuốc & an toàn | Dữ liệu demo | Không có API | Dữ liệu có sẵn | — | NOT INTEGRATED | `pages/Flows.tsx` |
| UC-11 Hỏi đáp thuốc | Thật | `/intake/messages` | bảng hội thoại | một phần | PARTIAL: trả lời thông tin thuốc bị tắt; intent tóm tắt và nhắc thuốc trả NOT_IMPLEMENTED | `routes/intake.py:102`, `application.py:158-168`, `qa_pipeline/pipeline.py:49` |
| UC-12 Tạo tóm tắt sức khỏe | Demo (`useDemo`) | Có hàm repository, không có route | `patient_health_summaries` | chỉ có DB test | NOT INTEGRATED | `repository.py:299-351`, `Flows.tsx:335` |
| UC-13 Chia sẻ tóm tắt | Demo (`useLocalRecords`) | Có `share_summary`, không có route | `summary_shares` | — | NOT INTEGRATED | `domain_repository.py:104-119`, `Flows.tsx:390` |
| UC-14 Rà soát dữ liệu tham chiếu | Demo | Không có route; permission `catalog.*` chưa được dùng | `msa_ref.*` | — | NOT INTEGRATED | `rbac.py:5-11` |
| UC-15 Quản lý tài khoản & vai trò | Thật | grant, revoke, audit | auth | có | PARTIAL: chưa có API tạo, khóa, mở khóa hoặc sửa tài khoản | `routes/admin.py`, `core_owner.py:53` |
| UC-16, UC-17 Ticket hỗ trợ | Demo (`demoTickets`) | Không có code Python | `support_tickets`, `support_messages` và RLS | — | NOT IMPLEMENTED (backend) | `003:228-244`, `state.tsx:12,255` |
| UC-18 Hồ sơ sức khỏe | Demo (`state.profile`) | Chỉ có hàm repository | `patient_health_sources`, `patient_health_facts` | — | NOT INTEGRATED | `repository.py:278`, `domain_repository.py:162` |
| UC-19 Tủ thuốc cá nhân | Không có | Có `add_cabinet_item`, không có route | `medication_cabinet_items` | — | NOT IMPLEMENTED | `domain_repository.py:41` |
| UC-20 Tài khoản cá nhân | Một phần | Chỉ có `GET /api/auth/me` | auth | — | PARTIAL | `routes/auth.py:68` |

Bốn mức tích hợp được phân biệt như sau:
- Các luồng UC-01→02→03→04/05 và UC-06..09 đi hết web UI → REST → PostgreSQL. PA4 có test thật cho các luồng này.
- UC-10, 12, 13, 14, 18 và 19 mới dừng ở tầng DB và repository, chưa nối API và UI.
- UC-16 và 17 chỉ có bảng DB và màn hình demo.

## 3. Bảo mật và RBAC (đánh giá tĩnh)

Các điểm đã có:
- Mỗi request đọc lại session từ DB, và quyền được tính lại từ các grant còn hiệu lực (`api/deps.py:11-17`, `sessions.py:72-86`).
- Định danh bệnh nhân lấy từ session, không lấy từ request. Mọi ID đi qua `_owned()` (`repository.py:67-72`), `msa.can_access_case` (`004:20-29`) và RLS.
- **Không tìm thấy IDOR trực tiếp.** Cần xác nhận bằng test âm (#111, #120).
- Mật khẩu dùng PBKDF2-SHA256 với 600k vòng lặp, so sánh constant-time, có chống dò email theo thời gian. Token ngẫu nhiên, chỉ lưu hash SHA-256. Cookie HttpOnly, SameSite=Lax. Login có rate limit.

Các rủi ro tìm thấy:

| ID | Mức | Mô tả | Bằng chứng | Issue |
|---|---|---|---|---|
| SEC-1 | Medium | Setup local kết nối bằng user `postgres` (superuser) nên RLS không có hiệu lực; chỉ còn kiểm tra ở tầng ứng dụng | `settings.py:15-27`, `setup_system.py:85-104`, `db/docs/CONTRACT.md:95-96` | #109 |
| SEC-2 | Medium | OCR lưu ảnh đơn thuốc và kết quả OCR vào `data/local/module1/runs/` mà không gắn chủ sở hữu và không có chính sách xóa | `ocr/application/service.py:37,66-70,182` | #109 |
| SEC-3 | Low | Việc HCP tự review case của chính mình chỉ bị chặn bởi trigger DB; code Python không kiểm `assigned_hcp_id` | `module4_hcp/service.py:111-116`, `004:150` | #109 |
| BUG-4 | Low | `ReminderService.activate` không kiểm `reviewed_content_digest` | `module5_reminders/service.py:97-104` | #109 |
| BUG-5 | Low | `ValueError` bị trả về 500 ở `domains.py` nhưng 409 ở `intake.py` | `routes/domains.py:34-35`, `routes/intake.py:107-108` | #109 |
| BUG-6 | Low | Biến môi trường `NLP_OLLAMA_URL` và `NLP_OLLAMA_TIMEOUT` không được dùng | `providers.py:165` | #107 |
| — | Info | Các permission `catalog.*`, `operations.*`, `staff.directory` được khai báo nhưng chưa endpoint nào dùng | `rbac.py:5-11` | #104, #105 |

Defect còn mở từ PA4 (`PA4-Group02-Test-Report.xlsx`):
- B001: thiếu dữ liệu tham chiếu (#95).
- B002, B003.
- B005, B006, B007: đề xuất lịch nhắc (#108).
- B014: các chức năng prototype (#99–#106).

## 4. Hạ tầng kiểm thử

| Bộ test | Số test | Ghi chú |
|---|---|---|
| `tests/unit` | 367 | Có mock; một số file đọc dữ liệu trong `data/` |
| `tests/backend` | 151 | Phần lớn chạy offline |
| `tests/integration` | 98 | Đa số chỉ chạy khi đặt biến môi trường |
| `tests/acceptance` | 94 | Cần app đang chạy; bật bằng `ACCEPTANCE_LIVE=1` |
| `db/tests` | 72 | Cần PostgreSQL |
| Playwright `apps/frontend/tests` | 43 | Mock API bằng `page.route` |
| Playwright `apps/frontend/tests-live` | 13 | Chạy trên app thật |

- Lần chạy gần nhất (`artifacts/g11-d-python.log`): 644 pass, 8 fail, 85 error, 12 skip. Các error do thiếu `data/DDInter/official.manifest.json`.
- PA4 test case: 114 TC, gồm 72 Pass, 0 Fail, 42 Not run.

Khoảng trống so với PA5:
- Chưa có công cụ coverage nào (pytest-cov, `.coveragerc`, istanbul, c8, vitest). → #96
- Chưa có một lệnh duy nhất chạy toàn bộ unit test. `run-acceptance.ps1` trỏ tới `.venv` trong khi repo dùng `venv/`. → #97
- Frontend chưa có unit test. → #118
- Chỉ UC-01, 02 và 05 có ≥5 kịch bản Playwright; UC-19 chưa có kịch bản nào. → #120
- Chưa có CI (không có thư mục `.github/`).
- Đánh số UC trong `docs/design/use-cases/plantuml/README.md` lệch so với UC-01..UC-20. → #98

## 5. Lịch sử Git (2026-12-08)
- Mọi commit trên các nhánh feature đều đã có bản tương đương trong `dev` (`git cherry origin/dev <branch>` cho kết quả 0). Lý do: history đã được viết lại trước release v0.4.0.
- Đã merge cả 19 nhánh local vào `dev`:
  - `Voice-ManualInput`, `docs/pa4-submission` và `run-test` tạo merge commit. Mọi conflict được giải quyết theo bản của `dev`, nên cây thư mục không thay đổi.
  - `integration/ui-intake-dev` đã nằm sẵn trong `Voice-ManualInput`, nên không cần merge commit riêng.
  - Các nhánh còn lại đã nằm trọn trong `dev` (Already up to date).

## 6. Kết luận Stage 2
**NOT READY** cho đánh giá PA5. Lý do:
1. 9 UC (UC-10, 12, 13, 14, 16, 17, 18, 19 và phần còn thiếu của UC-15/UC-20) chưa có backend tích hợp.
2. UC-03 bị chặn vì thiếu dữ liệu.
3. Chưa đo được coverage.
4. Số kịch bản system test chưa đạt 5 cho mỗi UC.

Lộ trình khắc phục: [`../PA5-Plan.md`](../PA5-Plan.md), issue #95–#130.
