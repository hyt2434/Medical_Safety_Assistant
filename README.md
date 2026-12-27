# Medication Safety Assistant

A web application that helps Vietnamese patients enter their medications (by typing, photo or voice), look up reference information and check for drug interactions, with review by health-care professionals and medication reminders.

Intake confirmation only checks that the medications were transcribed correctly. It does not confirm the identity of a medication or that it is clinically safe.

Course project of Group 02, Introduction to Software Engineering, University of Science, VNU-HCM.

## Contents

- [Features](#features)
- [Installation and running](#installation-and-running)
- [Using the app](#using-the-app)
- [Project structure](#project-structure)
- [More documentation](#more-documentation)
- [Developer notes](#developer-notes)

## Features

The current release is [v0.4.0](https://github.com/hyt2434/Medical_Safety_Assistant/releases/tag/v0.4.0) (PA4). These features work end to end (web client → REST API → PostgreSQL):

- UC-01 Sign In, UC-15 Manage User Accounts and Roles
- UC-02 Enter and Confirm Medication Information (manual, OCR image, voice), UC-03 Check Medication Safety
- UC-04 Arrange HCP Review, UC-05 Review Medication Safety Case
- UC-06 to UC-09 Medication reminders, dose status and adherence history
- UC-11 Ask a Medication Question (needs the optional local model)

The health profile, health summary and support ticket screens are still prototypes. The current PA5 status is in [`docs/pa/pa5/project-status.md`](docs/pa/pa5/project-status.md) (in Vietnamese).

## Installation and running

For Windows 10/11 and PowerShell. Run every command from the repository folder unless a step says otherwise.

- **Steps 1–5** (about 15 minutes) are enough to start the app, sign in and open every screen.
- **Step 6** adds the PostgreSQL database, which saving medications, HCP review and reminders need.
- **Step 7** adds the optional AI and data parts.

> If PowerShell refuses to run a script, run `Set-ExecutionPolicy -Scope Process Bypass` in the same window first.
> If it refuses `npm`, type `npm.cmd` instead.

### Step 1. Install the tools

| Tool | Version | Download | Check that it works |
| --- | --- | --- | --- |
| Git | any | <https://git-scm.com> | `git --version` |
| Python | 3.14, installed with the **py launcher** | <https://www.python.org/downloads/> | `py -3 --version` |
| Node.js (includes npm) | 24 (22 or later also works) | <https://nodejs.org> | `node --version` |
| PostgreSQL, with the command-line tools | 17 or later (**only needed for step 6**) | <https://www.postgresql.org/download/windows/> | `psql --version` |
| Chrome or Edge | current | | |

### Step 2. Get the code

```powershell
git clone https://github.com/hyt2434/Medical_Safety_Assistant.git
cd Medical_Safety_Assistant
```

### Step 3. Backend (Python API)

```powershell
.\scripts\setup.ps1
Copy-Item apps\backend\.env.example apps\backend\.env
```

- `setup.ps1` creates the Python environment `.venv`, installs `requirements.txt` and installs the OCR engine's Node packages. The first run takes a few minutes.
- `apps\backend\.env` holds your local settings. Each setting is explained inside the file, and the defaults work as they are. Never commit it.

### Step 4. Frontend (web client)

```powershell
cd apps\frontend
npm.cmd ci
Copy-Item .env.example .env
cd ..\..
```

### Step 5. Start the app (no database yet)

```powershell
.\.venv\Scripts\python.exe scripts\preview-ui.py --isolated-auth
```

Open <http://127.0.0.1:5173> and sign in with `mai.demo@example.com` / `Mai-patient-2026`. Press `Ctrl+C` in the terminal to stop.

In this mode, sign-in uses a small SQLite file that is created automatically, so every screen opens. Saving medications, HCP review and reminders report that the database is not configured until you complete step 6.

### Step 6. Database (PostgreSQL)

1. Create an empty database, in pgAdmin (*Databases → Create → Database*) or with:
   ```powershell
   createdb -U postgres medical_safety_assistant
   ```
   If `createdb` is not found, add PostgreSQL's `bin` folder to `PATH`, for example `C:\Program Files\PostgreSQL\17\bin`.
2. Open `apps\backend\.env` and fill in two values in section *1. Database*:
   ```ini
   DB_HOST=127.0.0.1
   DB_PASSWORD=<your PostgreSQL password>
   ```
   The other values (`DB_PORT=5432`, `DB_NAME=medical_safety_assistant`, `DB_USER=postgres`) already match a default PostgreSQL installation. Change them only if yours differ.
   If you copied `.env` from an older version and it still has a line `AUTH_DB_PATH=...`, delete that line or copy `.env.example` again. While that line is there, the app keeps using SQLite.
3. Check the settings, then set up the database (only once):
   ```powershell
   .\.venv\Scripts\python.exe db\setup_system.py           # check only, changes nothing
   .\.venv\Scripts\python.exe db\setup_system.py --apply   # sets up the database
   ```
   `--apply` does the following:
   - Backs up the database with `pg_dump`.
   - Creates the tables.
   - Imports the medication catalog.
   - Creates the restricted database role the app uses.
   - Writes the remaining settings into `.env`.

   Details are in [db/README.md](db/README.md#unified-local-deployment).
4. Start the app with the database. This is the same command as step 5, without `--isolated-auth`:
   ```powershell
   .\.venv\Scripts\python.exe scripts\preview-ui.py
   ```

`DB_USER` (usually `postgres`) is used only by this set-up command. The app signs in as the restricted role `msa_app`, which the command creates and saves in `.env` as `DB_APP_USER` and `DB_APP_PASSWORD`, so that row-level security applies. Databases set up before this change keep using `DB_USER` until you run the command again.

### Step 7. Optional AI and data parts

Without these parts the app still runs; the matching feature only reports that it is unavailable. Their settings are in section *2* of `apps\backend\.env`.

| Feature | What to do |
| --- | --- |
| Chatbot and free-text intake (UC-02 chat, UC-11) | Install [Ollama](https://ollama.com), run `ollama pull qwen3.5:9b` (a download of several GB), and keep Ollama running. To use a smaller model, set `NLP_OLLAMA_MODEL` in `apps\backend\.env`. |
| Voice intake (UC-02) | Nothing to install. The Whisper model (`WHISPER_MODEL_SIZE`, default `small`) downloads the first time voice is used. The model runs on the GPU when possible, otherwise on the CPU. |
| Image (OCR) intake (UC-02) | Nothing to do. The Vietnamese and English models are already in the repository. |
| Medication safety check (UC-03) | The DDInter interaction index is not in Git. Copy the whole delivered folder (17 files, listed in [deploy/README.md](deploy/README.md)) to `data\DDInter\`; the index and its sources are checked by hash. To build the index yourself, see `Get-Help .\scripts\provision-data.ps1 -Detailed`. |

### Every time you start

| What you want | Command |
| --- | --- |
| App without a database | `.\.venv\Scripts\python.exe scripts\preview-ui.py --isolated-auth` |
| App with PostgreSQL (after step 6) | `.\.venv\Scripts\python.exe scripts\preview-ui.py` |
| API and web client in two terminals | Terminal 1: `.\.venv\Scripts\python.exe apps\backend\app.py --port 8000 --no-reload`<br>Terminal 2: `cd apps\frontend; npm.cmd run dev` |

`preview-ui.py` starts the API and the web client together.

| Address | What it is |
| --- | --- |
| <http://127.0.0.1:5173> | Web client |
| <http://127.0.0.1:8000/health> | API health check |
| <http://127.0.0.1:8000/docs> | API documentation |

### Demo accounts

All accounts use synthetic data only. The API creates them at start-up while `AUTH_SEED_DEMO=1`, which is the default.

| E-mail | Password | Role |
| --- | --- | --- |
| `mai.demo@example.com` | `Mai-patient-2026` | Patient |
| `an.demo@example.com` | `An-hcp-2026` | Health-care professional (HCP) |
| `huy.demo@example.com` | `Huy-review-2026` | Medical reviewer |
| `khoa.demo@example.com` | `Khoa-support-2026` | Technical support |
| `ha.demo@example.com` | `Ha-admin-2026` | Administrator |
| `multi.demo@example.com` | `Multi-role-2026` | HCP and medical reviewer (chooses a context) |
| `locked.demo@example.com` | `Locked-patient-2026` | Locked patient (sign-in is refused) |

### Run the tests

Before the first run: steps 3 and 4 are done (the Python environment `.venv` or `venv` has `requirements.txt` installed, and `npm.cmd install` has run in `apps\frontend`), and Chrome or Edge is installed. No database, AI model or running app is needed. Run the commands from the repository folder.

| Tests | Command | What runs | Results and coverage |
| --- | --- | --- | --- |
| Unit tests | `.\scripts\test-unit.ps1` | pytest `tests/unit` + `tests/backend`, then vitest (`apps/frontend/src/**/*.test.ts(x)`), all with coverage | `artifacts\test-results\backend-unit.html`, `artifacts\coverage\backend\html\index.html`, `artifacts\coverage\frontend-unit\index.html` |
| System (UI) tests | `.\scripts\test-system.ps1` | Playwright starts its own API (port 8014, separate SQLite auth database) and web client (port 5184); coverage of the API and of the browser code | `artifacts\test-results\playwright-report\index.html`, `artifacts\coverage\backend-system\html\index.html`, `artifacts\coverage\frontend-system\index.html` |
| Live acceptance (API + UI) | `.\scripts\run-acceptance.ps1 -Fast` | Against the full system from step 6, already running | `artifacts\acceptance\` |

- Both test commands end with a table of statement, function and branch coverage, also saved in `artifacts\coverage\summary.md`. How each number is computed: [docs/pa/pa5/vv/02-coverage-baseline.md](docs/pa/pa5/vv/02-coverage-baseline.md).
- `test-unit.ps1 -BackendOnly` or `-FrontendOnly` runs one side; `test-system.ps1 -Grep "OCR"` runs only the UI tests whose title matches.
- Module 2 and 3 unit tests use a small synthetic DDInter collection (`tests/fixtures/ddinter.py`), so they run on a clean clone. The checks of the real datasets (`data\DDInter`, `data\reference`; not in Git) are opt-in: without the data they are skipped with the missing path; with it, `test-unit.ps1 -ResearchData` runs them and fails if a dataset is missing. To get the real DDInter files, see [deploy/README.md](deploy/README.md).
- Frontend unit coverage is currently 0% because no frontend unit tests exist yet. A successful empty Vitest run does not mean the frontend has unit-test coverage.
- `test_performance.py::test_latency` checks the 20 ms p95 limit of medicine-name suggestions and can fail under coverage or machine load; the runner keeps this failure and returns a nonzero exit code (timings in `backend-unit.html`). It is skipped on the CI runner, whose timing is not stable; the hit rate (`test_hit_rate`) is checked everywhere.
- Seven older backend OCR tests read saved OCR output under `data/local/` (gitignored, never shared) and are skipped when those files are absent.
- `intake-real.spec.ts` is skipped unless dedicated test databases are set up.
- A system test run takes about 7 minutes; the unit tests about 6.
- If PowerShell refuses to run scripts, use `powershell -ExecutionPolicy Bypass -File .\scripts\test-unit.ps1` (same for the other scripts).

#### Continuous integration

Every pull request into `dev` or `main`, and every push to `dev`, runs [.github/workflows/ci.yml](.github/workflows/ci.yml) on GitHub Actions (Ubuntu, Python 3.14, Node 24). It calls the same scripts as above:

| Job | Runs | Artifact to download |
| --- | --- | --- |
| Backend unit tests | `scripts/test-unit.ps1 -BackendOnly` | `backend-unit-coverage`: HTML, JSON and `coverage.xml` coverage, pytest report |
| Frontend build, unit and system tests | `npm run build`, `scripts/test-unit.ps1 -FrontendOnly`, `scripts/test-system.ps1` | `frontend-system-coverage`: Playwright report, browser and API coverage |

- The coverage table of each job appears on the run's *Summary* page; the artifacts are under *Artifacts* on the same page and are kept for 14 days.
- CI needs no database, AI model or research dataset. Live acceptance tests stay manual on the demo machine.
- Team rule: merge a pull request into `dev` only when both jobs pass and another member has approved it.
- The scripts also run on Linux and macOS with PowerShell 7 (`pwsh`); they look for the interpreter in `.venv/bin` as well as `.venv\Scripts`.

### Troubleshooting

| Problem | Fix |
| --- | --- |
| `py` is not recognized | Reinstall Python and keep the *py launcher* option selected. |
| `Install frontend dependencies first` | Run step 4. |
| `Port ... is occupied` | Stop the previous run, or pass `--port <web port>` and `--api-port <API port>` to `preview-ui.py`. |
| Intake, HCP or reminder pages say the database is unavailable (HTTP 503) | Complete step 6: `DB_HOST` and `DB_PASSWORD` filled in, no `AUTH_DB_PATH` line in `.env`, `setup_system.py --apply` run once. Then restart without `--isolated-auth`. |
| Sign-in or saving is refused with HTTP 403 on another web port | Add that address, for example `http://127.0.0.1:5174`, to `AUTH_ALLOWED_ORIGINS` in `apps\backend\.env`, then restart. |
| The chatbot asks you to type the medicines yourself | Ollama is not running, or the model has not been pulled (step 7). |
| The safety check says that assessment is unavailable | The DDInter index is missing (step 7). |
| `Install PostgreSQL client tools (pg_dump)` | Add PostgreSQL's `bin` folder to `PATH`. |

## Using the app

The web client's screens are in Vietnamese. A typical patient flow, signed in as `mai.demo@example.com`:

1. Open **Intake** (`/intake`) and choose a source: manual entry, photo (OCR) or voice. The chat page (`/chat`) is another way to enter medicines.
2. Check each medicine, correct it if needed, and click **Lưu thay đổi** (*Save changes*).
3. Agree to the confirmation statement and click **Xác nhận danh sách** (*Confirm list*).
4. Click **Nhận diện và đánh giá tương tác** (*Identify and assess interactions*) to run the safety check.

A few things to know:
- Medicine name and format suggestions change the form only after you pick one, and you can undo them before saving.
- Every save keeps a new version of the entry in the database.
- Sign in with the HCP, reviewer or administrator accounts to see the HCP review and administration pages.

## Project structure

| Path | What it contains |
| --- | --- |
| `apps/frontend/` | Web client (React + TypeScript + Vite) |
| `apps/backend/` | REST API (FastAPI). `app.py` starts it; the routes are in `apps/backend/api/` |
| `src/shared/auth/` | Sign-in, accounts and roles |
| `src/module1_intake/` | Medication intake: OCR, voice and text understanding (NLP) |
| `src/module2_medications/` | Medication identification and reference information |
| `src/module3_interactions/` | Interaction assessment (DDInter) |
| `src/module4_hcp/` | HCP review cases |
| `src/module5_reminders/` | Reminders, dose status and adherence |
| `src/shared/` | Code shared by the modules |
| `db/` | Database migrations, set-up tool and database tests |
| `tests/` | Unit, integration and end-to-end tests |
| `scripts/` | Set-up, start, data and test scripts |
| `data/` | Approved medication data and its documentation |
| `docs/` | Requirements, design, management and course submissions (`docs/pa/`) |
| `artifacts/` | Local databases, caches and test output. Ignored by Git |

## More documentation

| Topic | Where |
| --- | --- |
| Web client | [apps/frontend/README.md](apps/frontend/README.md) |
| API and backend settings | [apps/backend/README.md](apps/backend/README.md) |
| Database | [db/README.md](db/README.md) |
| Text understanding (NLP) | [src/module1_intake/nlp/README.md](src/module1_intake/nlp/README.md), and its API in [API.md](src/module1_intake/nlp/API.md) |
| Demo scenarios, test plan, test cases and test report (PA4) | [docs/pa/pa4/](docs/pa/pa4/) |
| PA5 work plan (in Vietnamese) | [docs/pa/pa5/PA5-Plan.md](docs/pa/pa5/PA5-Plan.md) |
| Original PA1 prototype (runs on its own) | [docs/pa/pa1/react-prototype/README.md](docs/pa/pa1/react-prototype/README.md) |

## Developer notes

- Run the offline NLP regression from the repository folder, with `.venv` ready:
  ```powershell
  & ./scripts/nlp/test_mvp.ps1 -Dsn ''
  ```
- Tests that write to a database only run against a database that is explicitly marked as an isolated test database.
- Never commit `.env` files, passwords, connection strings, local datasets or files under `artifacts/`.
- Only the six approved CSV files in `data/datasets/`, their approval overlays and the approved DDInter supplement are versioned. Other datasets stay on your machine.
- The current database design (Core V4) is in `db/`. The older 35- and 64-table diagrams in `docs/` describe earlier designs. `src/shared/schema.sql` is a separate SQLite schema, used only to stage imports of DAV (Drug Administration of Vietnam) data.
- Repository clean-up notes and known blockers are in [docs/management/repository-cleanup-2026-11-10.md](docs/management/repository-cleanup-2026-11-10.md).
