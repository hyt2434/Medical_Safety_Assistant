# Medication Safety Assistant

Vietnamese medication intake, reference lookup and interaction assessment. Intake
confirmation verifies transcription; it does not establish medication identity or
clinical safety.

## Release v0.4.0 (PA4)

Course project of Group 02 (Introduction to Software Engineering, University of
Science, VNU-HCM). The current release is
[v0.4.0](https://github.com/hyt2434/Medical_Safety_Assistant/releases/tag/v0.4.0).

Implemented end to end (web UI → REST API → PostgreSQL):

- UC-01 Sign In, UC-15 Manage User Accounts and Roles
- UC-02 Enter and Confirm Medication Information (manual, OCR image, voice), UC-03 Check Medication Safety
- UC-04 Arrange HCP Review, UC-05 Review Medication Safety Case
- UC-06 to UC-09 Medication reminders, dose status and adherence history
- UC-11 Ask a Medication Question (needs the optional local model)

Quick start (Windows, Python 3.14, Node.js 24, PostgreSQL 17+):

```powershell
.\scripts\setup.ps1                                   # .venv + Python/OCR dependencies
cd apps\frontend; npm ci; cd ..\..                    # web client dependencies
.\.venv\Scripts\python.exe db\setup_system.py --apply # once, after setting DB_* in apps/backend/.env
.\.venv\Scripts\python.exe scripts\preview-ui.py      # UI http://127.0.0.1:5173, API :8000
```

Demo accounts (synthetic): patient `mai.demo@example.com` / `Mai-patient-2026`,
HCP `an.demo@example.com` / `An-hcp-2026`, admin `ha.demo@example.com` / `Ha-admin-2026`.
Step-by-step demo scenarios, the test plan, test cases and test report are in
[`docs/pa/pa4/`](docs/pa/pa4/). Live acceptance tests: `.\scripts\run-acceptance.ps1 -Fast`
while the app is running.

## Chạy UI và API

UI dùng `apps/frontend`; API dùng `apps/backend/api`,
Auth dùng `src/shared/auth`, module nghiệp vụ dùng `src/`. Bản backend cũ trong
`apps/backend/src` đã được hợp nhất, không chạy song song hai bộ API.

Tại gốc worktree, chạy bằng Python đã cài `requirements.txt`:

```powershell
python scripts/preview-ui.py
```

Lệnh mở frontend tại `http://127.0.0.1:5173`, backend tại cổng 8000; `Ctrl+C`
dừng cả hai. Có thể chọn `--port` và `--api-port` nếu cổng đang bận. Mặc định dùng
cấu hình database trong `apps/backend/.env`. Thêm `--isolated-auth` để dùng riêng
SQLite `artifacts/auth/ui-preview.sqlite` và tắt Core cho bản xem UI độc lập.
Chạy `npm.cmd ci` trong `apps/frontend` trước nếu chưa có dependencies.

Tài khoản local để kiểm tra: `mai.demo@example.com` / `Mai-patient-2026`.
Các tài khoản HCP/admin và role khác nằm trong [backend README](apps/backend/README.md).

Kiểm tra `/login` → `/dashboard` → `/intake` hoặc `/chat`, cùng các trang HCP/admin.
Để **lưu bản nháp thật**, cấu hình PostgreSQL bằng `DB_*` hoặc `DATABASE_URL`,
rồi chạy `python db/setup_system.py --apply` một lần. Lệnh sao lưu, bổ sung Core
vào cùng database Auth/OCR, nhập danh mục, liên kết UUID và cập nhật `.env`.
Chi tiết ở [hướng dẫn database chung](db/README.md#unified-local-deployment).
Tesseract cần cho OCR, Qwen/Ollama cho NLP, Whisper cho Voice và DDInter index
cho đánh giá tương tác. Thiếu DDInter không chặn lưu bản nháp nhưng chưa thể
đánh giá. HCP review (Module 4) và lịch nhắc (Module 5) đã chạy thật trên
PostgreSQL; hồ sơ sức khỏe, tóm tắt sức khỏe và ticket hỗ trợ vẫn là prototype.

Trong Intake: chọn nguồn → nhập/upload → sửa và **Lưu thay đổi** từng thuốc →
đồng ý xác nhận → **Xác nhận danh sách** → **Nhận diện và đánh giá tương tác**.
Gợi ý tên thuốc/cách trình bày chỉ thay form sau khi người dùng chọn; có thể
hoàn tác trước khi lưu. Sau khi lưu, Core giữ phiên bản entry mới, không dùng
lịch sử chỉnh sửa trong sessionStorage của prototype cũ.

Kiểm thử UI: `npm.cmd run test:e2e` trong `apps/frontend`; đặt `E2E_PYTHON`
đến Python có dependencies. Auth test dùng SQLite riêng; Intake thường dùng
HTTP fixtures để kiểm tra hợp đồng UI/API. Bài `intake-real.spec.ts` chỉ chạy
khi có đủ database test và model thật, xem [hướng dẫn frontend](apps/frontend/README.md).

| Path | Responsibility |
| --- | --- |
| `apps/frontend/` | Canonical React/TypeScript UI, Auth client and OCR review flow. |
| `apps/backend/` | Auth/RBAC and Core V4 Intake HTTP API. |
| `src/module1_intake/` | Intake adapters, OCR and the layered NLP MVP V2. |
| `src/module2_medications/` | Medication identification and reference services. |
| `src/module3_interactions/` | Interaction assessment and official-source adapters. |
| `src/module4_hcp/`, `src/module5_reminders/` | HCP review cases and medication reminders (schedules, doses, adherence). |
| `src/shared/` | Shared intake contracts, import utilities and Core V4 application adapters. |
| `db/` | Canonical Core Database V4 migrations, management tools, contracts and DB tests. |
| `data/` | Approved original/processed medication data and documentation; preserve source bytes. |
| `docs/` | Project requirements, design and management; `docs/pa/` holds submission sources and deliverables. |
| `tests/` | Unit, integration and end-to-end coverage; DB-specific tests remain in `db/tests/`. |
| `scripts/` | Shared setup, data provisioning, CLI and test utilities. |
| `artifacts/` | Ignored local runtimes, databases, caches, manifests and development evidence. |

Start with the [NLP setup and launchers](src/module1_intake/nlp/README.md),
[frontend DTO/API contract](src/module1_intake/nlp/API.md), and
[Core V4 setup](db/README.md). NLP uses structured-first Q&A and local BM25 document
retrieval. Backend/UI adapters import `module1_intake.nlp.interfaces.application`;
implementation imports use the canonical layer folders. Root compatibility
wrappers have been removed; launchers live in `scripts/nlp/`.

Run the [canonical React frontend](apps/frontend/README.md) with `npm ci` and
`npm run dev` from `apps/frontend/`. The original team-authored
[React PA1 prototype](docs/pa/pa1/react-prototype/README.md) remains independently
runnable with its unique speech/chat behavior, assets and tests. Historical UI
implementations under `docs/pa/` belong to their submissions. The backend launcher
is `apps/backend/app.py`; reusable Python business modules live in root `src/`.
See [backend setup and Core bindings](apps/backend/README.md). Reports build from their own directories
and use canonical assets under `docs/design/` and `docs/pa/pa1/ui-prototype/screenshots/`.
Historical 35/64-table database diagrams describe earlier designs; Core V4 lives in `db/`.
`src/shared/schema.sql` is the separate SQLite DAV import staging schema.

Offline NLP regression command, from the repository root with `.venv` ready:

```powershell
& ./scripts/nlp/test_mvp.ps1 -Dsn ''
```

Persisted tests require an explicitly marked isolated database. Keep local DSNs,
credentials, environments and runtime evidence out of Git. The six approved CSVs
live only under `data/datasets/` and are versioned; other local datasets stay ignored.
See the [cleanup verification and known blockers](docs/management/repository-cleanup-2026-11-10.md).
