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

To install and run the project, follow [Installation and running](#installation-and-running) below.
Step-by-step demo scenarios, the test plan, test cases and test report are in
[`docs/pa/pa4/`](docs/pa/pa4/). The current PA5 status is explained in
[`docs/pa/pa5/project-status.md`](docs/pa/pa5/project-status.md) (Vietnamese) and the work plan in
[`docs/pa/pa5/PA5-Plan.md`](docs/pa/pa5/PA5-Plan.md).

## Installation and running

All commands are for **Windows PowerShell**, run from the repository root unless a step says otherwise.
If PowerShell blocks scripts, run `Set-ExecutionPolicy -Scope Process Bypass` in that window.
If it blocks `npm`, use `npm.cmd` instead.

### 1. Requirements

| Software | Version | Needed for |
| --- | --- | --- |
| Git | any | Cloning the repository |
| Python (with the `py` launcher) | 3.14 | Backend API, business modules, tests |
| Node.js + npm | 24 (22 or later works for the web client) | Web client, OCR engine (tesseract.js) |
| PostgreSQL, including the client tools (`pg_dump`) | 17 or later | Full system: intake, HCP review, reminders |
| Google Chrome or Microsoft Edge | current | Using the app; Playwright UI tests |

Optional components. The app still starts without them, and the matching function reports that it is unavailable:

| Component | Used by | How to provide it |
| --- | --- | --- |
| Ollama with model `qwen3.5:9b` | Chatbot and free-text intake (UC-02 chat, UC-11) | Install Ollama, run `ollama pull qwen3.5:9b`, keep Ollama running on `127.0.0.1:11434`. Another model can be set with `NLP_OLLAMA_MODEL` in `apps/backend/.env`. |
| faster-whisper | Voice intake (UC-02) | Installed by `setup.ps1`. The model (`WHISPER_MODEL_SIZE`, default `small`) is downloaded on first use. `WHISPER_DEVICE=auto` falls back to CPU. |
| Tesseract models (Vietnamese, English) | OCR intake (UC-02) | Already in `src/module1_intake/ocr/node/ocr/tessdata`; nothing to do. |
| DDInter interaction index | Safety check (UC-03) | Not in Git. Place `official.sqlite` and `official.manifest.json` in `data/DDInter/`, or set `MSA_DDINTER_INDEX` to the index file. See `scripts/provision-data.ps1` (run `Get-Help .\scripts\provision-data.ps1 -Detailed`) for how to build it. |

### 2. Get the code and install dependencies

```powershell
git clone https://github.com/hyt2434/Medical_Safety_Assistant.git
cd Medical_Safety_Assistant
.\scripts\setup.ps1                        # creates .venv, installs Python and OCR (Node) dependencies
cd apps\frontend; npm.cmd ci; cd ..\..     # web client dependencies
Copy-Item apps\backend\.env.example apps\backend\.env      # backend settings (never commit .env)
Copy-Item apps\frontend\.env.example apps\frontend\.env    # web client settings
```

### 3a. Quick preview without PostgreSQL

This mode uses a separate SQLite sign-in database and turns the clinical Core database off.
Sign-in, roles, administration and all screens work. Intake, HCP review and reminders need step 3b; until then they report that the database is not configured, and the HCP pages show sample data.

```powershell
.\.venv\Scripts\python.exe scripts\preview-ui.py --isolated-auth
```

### 3b. Full system with PostgreSQL

1. Create an empty database, for example with pgAdmin or:
   ```powershell
   createdb -U postgres medical_safety_assistant
   ```
2. In `apps/backend/.env`, comment out `AUTH_DB_PATH` and set the connection:
   ```ini
   DB_HOST=127.0.0.1
   DB_PORT=5432
   DB_NAME=medical_safety_assistant
   DB_USER=postgres
   DB_PASSWORD=<your local password>
   ```
3. Check the configuration, then set up the database once:
   ```powershell
   .\.venv\Scripts\python.exe db\setup_system.py           # read-only check
   .\.venv\Scripts\python.exe db\setup_system.py --apply   # backup, migrations, catalog import
   ```
   `--apply` backs up the database with `pg_dump` first. It then creates the `identity`, `msa` and `msa_ref` schemas, imports the medication catalog, and writes `DATABASE_MODE=unified` and `CORE_REFERENCE_BUILD` into `.env`.
   Details are in [db/README.md](db/README.md#unified-local-deployment).
4. Start the web client and the API together:
   ```powershell
   .\.venv\Scripts\python.exe scripts\preview-ui.py
   ```

`Ctrl+C` stops both. If a port is busy, use `--port <web port>` and `--api-port <API port>`.
The `postgres` superuser is acceptable for a local demo only. A deployed system must connect with a non-superuser role so that row-level security applies.

### 4. Open the application

| Address | What it is |
| --- | --- |
| http://127.0.0.1:5173 | Web client |
| http://127.0.0.1:8000/health | API health check |
| http://127.0.0.1:8000/docs | API documentation (OpenAPI) |

Demo accounts (synthetic data only). The API creates them at start-up when `AUTH_SEED_DEMO=1`, which is the default in `.env.example`:

| E-mail | Password | Role |
| --- | --- | --- |
| `mai.demo@example.com` | `Mai-patient-2026` | Patient |
| `an.demo@example.com` | `An-hcp-2026` | Health-care professional (HCP) |
| `huy.demo@example.com` | `Huy-review-2026` | Medical reviewer |
| `khoa.demo@example.com` | `Khoa-support-2026` | Technical support |
| `ha.demo@example.com` | `Ha-admin-2026` | Administrator |
| `multi.demo@example.com` | `Multi-role-2026` | HCP and medical reviewer (chooses a context) |
| `locked.demo@example.com` | `Locked-patient-2026` | Locked patient (sign-in is refused) |

### 5. Start the API and the web client separately (optional)

Use two terminals instead of `preview-ui.py`:

```powershell
# Terminal 1, repository root
.\.venv\Scripts\python.exe apps\backend\app.py --port 8000 --no-reload
# Terminal 2
cd apps\frontend; npm.cmd run dev
```

If Vite moves to another port, add that origin to `AUTH_ALLOWED_ORIGINS` in `apps/backend/.env` and restart the API.

### 6. Run the tests

| Tests | Command | Notes |
| --- | --- | --- |
| Backend and unit tests | `.\.venv\Scripts\python.exe -m pytest tests/backend tests/unit -q` | Module 2/3 tests need the reference data (PA4 defect B001, issue #95). |
| UI tests (Playwright, isolated) | `cd apps\frontend; npm.cmd run build; npm.cmd run test:e2e` | Starts its own API on port 8014 and web client on 5184 with a separate SQLite database. |
| Live acceptance (API + UI) | `.\scripts\run-acceptance.ps1 -Fast` | Needs the full system from step 3b running. Reports go to `artifacts/acceptance/`. |

The single-command unit and system test runners with code coverage are planned for PA5 (issues #96, #97).

### 7. Troubleshooting

| Symptom | Fix |
| --- | --- |
| `Port ... is occupied` | Stop the previous preview or pass `--port` / `--api-port`. |
| Intake, HCP or reminder pages report that the database is unavailable (HTTP 503) | Complete step 3b, then restart the API. |
| A save or sign-in is refused with HTTP 403 when using another port | Add the web client's address to `AUTH_ALLOWED_ORIGINS` and restart the API. |
| The chatbot asks you to type the medicines manually | Ollama is not running or the model is not pulled (see the optional components). |
| The safety check reports that assessment is unavailable | The DDInter index is missing (see the optional components). |
| `Install PostgreSQL client tools (pg_dump)` | Add the PostgreSQL `bin` folder to `PATH` or install the client tools. |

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
