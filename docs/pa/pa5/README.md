# Tiểu Bạch – Medication Safety Assistant (PA5, Group 02)

Tiểu Bạch is a web application that helps Vietnamese patients record the medicines they take, check the list for known interactions, ask a health-care professional (HCP) to review it, and follow a reminder schedule. The screens are in Vietnamese.

It is a course prototype. A confirmed list means that the medicines were written down correctly. A result without warnings does not mean that the medicines are safe together. Use synthetic data only.

**Version tested in PA5 (baseline):** branch `dragon/chatbot-optimization`, commit `a1f7228`. All instructions, results and coverage values in this file belong to this version, unless another version is named.

**Regression version:** branch `dev`, commit `41783be`, with the corrections of pull request #183. We repeated the 152 test cases and checked the corrected defects on this version. Coverage was not measured again. `dev` is not the baseline plus the corrections: it has other changes, and pull request #172 is not merged. See [section 11](#11-regression-version-dev-41783be).

## Documents in this folder

| Document | File | Source |
|---|---|---|
| Test Plan | [PA5-Group02-Test-Plan.pdf](test-plan/PA5-Group02-Test-Plan.pdf) | `test-plan/main.tex` |
| Test cases: 152 cases; baseline 148 passed, 4 failed; regression results in separate columns | [PA5-Group02-Test-Cases.xlsx](test-cases/PA5-Group02-Test-Cases.xlsx) | – |
| Test report and bug report | [PA5-Group02-Test-Report.xlsx](test-report/PA5-Group02-Test-Report.xlsx) | – |
| Automated Testing Report | [PA5-Group02-Automated-Testing-Report.pdf](automated-testing/PA5-Group02-Automated-Testing-Report.pdf) | `automated-testing/main.tex` |
| Results, coverage per file and screenshots | [automated-testing/evidence/](automated-testing/evidence/) | – |
| Regression results on `dev` `41783be` | [regression-41783be/](automated-testing/evidence/regression-41783be/) | – |
| Test code that was added in PA5 | [tests/pa5/](../../../tests/pa5/README.md) | – |

The reports name an archive `evidence/test-code.zip`. In this repository its 53 files are in `tests/pa5/test-code/` instead. The console logs of the testing agents (`evidence/agents/*.log`) are not in Git.

To build a PDF, run `latexmk -xelatex -output-directory=build main.tex` in `test-plan` or `automated-testing`.

## Contents

1. [Features](#1-features)
2. [Prerequisites](#2-prerequisites)
3. [Installation with Docker](#3-installation-with-docker)
4. [Native installation on Windows](#4-native-installation-on-windows)
5. [Datasets and models](#5-datasets-and-models)
6. [Starting and stopping](#6-starting-and-stopping)
7. [Demo accounts](#7-demo-accounts)
8. [Running the tests](#8-running-the-tests)
9. [Coverage reports](#9-coverage-reports)
10. [Known limitations and troubleshooting](#10-known-limitations-and-troubleshooting)
11. [Regression version: dev 41783be](#11-regression-version-dev-41783be)

## 1. Features

| Role | What the user can do | Use cases |
|---|---|---|
| Everyone | Sign in, choose a workspace, change name and password, report a technical problem | UC-01, UC-16, UC-20 |
| Patient | Enter medicines by hand, from a prescription image, by voice or in the chat, then review and confirm the list | UC-02 |
| Patient | Check the list for interactions and duplicate ingredients, with the severity and the source | UC-03 |
| Patient | Ask an HCP to review a result or a schedule | UC-04 |
| Patient | Create reminders, change them, record doses, read the adherence rate | UC-06 to UC-09 |
| Patient | Read the medication history, ask the assistant, create and share a health summary, keep a health profile and a medicine cabinet | UC-10 to UC-13, UC-18, UC-19 |
| HCP | Review assigned cases, exchange messages, record an outcome, read shared summaries | UC-05, UC-13 |
| Medical reviewer | Check catalogue records and record decisions | UC-14 |
| Administrator | Create and lock accounts, grant roles, read the audit log, assign tickets | UC-15, UC-17 |
| Technical support | Answer tickets and change their status | UC-17 |

## 2. Prerequisites

| Item | Docker installation | Native installation |
|---|---|---|
| Operating system | Windows 10 22H2 or 11, 64-bit | Windows 10 or 11, 64-bit |
| Memory | 16 GB (the language model uses up to 12 GB) | 16 GB with the language model, 8 GB without it |
| Free disk space | 20 GB | 10 GB, plus 7 GB for the language model |
| Software | Git, Docker Desktop, Python 3.10 or later, Ollama | Git, Python 3.14, Node.js 24, PostgreSQL 17 or later, Ollama |
| Browser | Chrome or Edge | Chrome or Edge |

An NVIDIA graphics card with 8 GB of memory makes chat answers much faster. It is not required.

## 3. Installation with Docker

Run every command in PowerShell. The complete guide is `deploy/README.md` in the repository.

```powershell
New-Item -ItemType Directory -Force C:\src | Out-Null
cd C:\src
git clone -c core.longpaths=true -b dragon/chatbot-optimization https://github.com/hyt2434/Medical_Safety_Assistant.git tb
cd tb
git switch --detach a1f7228            # the version that was tested in PA5

# Interaction data: copy the 17 files of the DDInter package (see section 5)
New-Item -ItemType Directory -Force .\data\DDInter | Out-Null
Copy-Item "<unzipped package>\DDInter\*" .\data\DDInter\ -Force
(Get-ChildItem .\data\DDInter -File).Count     # 17
(Get-FileHash .\data\DDInter\official.sqlite).Hash
# 357C8F48681AEEA222F1085A2BE87D33099619F7B3403E459330788C799F3A8E

ollama pull qwen3.5:9b                 # once, 6.6 GB
python deploy\make_env.py --demo       # writes .env with random passwords and enables the demo accounts
docker compose up -d --build           # the first build takes 5 to 10 minutes
docker compose ps                      # postgres, backend and frontend must be "healthy"
```

Open <http://127.0.0.1:8080>.

## 4. Native installation on Windows

```powershell
git clone -c core.longpaths=true -b dragon/chatbot-optimization https://github.com/hyt2434/Medical_Safety_Assistant.git
cd Medical_Safety_Assistant
git switch --detach a1f7228                                # the version that was tested in PA5
.\scripts\setup.ps1                                        # Python environment and OCR packages
Copy-Item apps\backend\.env.example apps\backend\.env
cd apps\frontend
npm.cmd ci
Copy-Item .env.example .env
cd ..\..
```

To save data you also need the database:

1. Create an empty database: `createdb -U postgres medical_safety_assistant`.
2. In `apps\backend\.env`, set `DB_HOST=127.0.0.1` and `DB_PASSWORD`. If the computer has an NVIDIA card but no CUDA 12 libraries, also set `WHISPER_DEVICE=cpu` (see [section 10](#10-known-limitations-and-troubleshooting)).
3. Run `.\.venv\Scripts\python.exe db\setup_system.py --apply` once.

## 5. Datasets and models

| Item | In the repository | How to get it | Without it |
|---|---|---|---|
| Medicine catalogue (`data/datasets/`) | Yes | Comes with the clone | – |
| Reference articles for answers (`data/rag/`) | Yes | Comes with the clone | – |
| DDInter interaction index (`data/DDInter/`, 17 files) | No | Use the separate package `PA5-Group02-DDInter-dataset.zip` of Group 02 (13 MB) as described below | The safety check says it is unavailable |
| Language model `qwen3.5:9b` | No | `ollama pull qwen3.5:9b` | The chat asks the user to enter medicines by hand |
| Speech model (faster-whisper `small`) | No | Downloaded on the first voice message, about 0.5 GB | Voice input reports that it is unavailable |
| OCR models (Tesseract, Vietnamese and English) | Yes | Comes with the clone | – |

### DDInter data

- **Source:** [DDInter 2.0](https://ddinter2.scbdd.com/), downloaded on 13 October 2026 from its [download page](https://ddinter2.scbdd.com/download/).
- **Licence:** [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/), as stated on the terms page of DDInter. Sharing is allowed for non-commercial use, with attribution and under the same licence. Group 02 converted the CSV files into a search index and added a list of synonyms.
- **How to get it:** the package is not in the repository. Ask Group 02 for access. Please do not use it for commercial or medical purposes.
- **A new download is not enough.** The application checks the SHA-256 of every file and refuses a different copy. The tool that builds the index also needs records that are not in the repository.

| Files (17) | Content |
|---|---|
| `ddinter_downloads_code_A.csv`, `_B`, `_D`, `_H`, `_L`, `_P`, `_R`, `_V` | Original downloads (8 files) |
| `download.html`, `statistics.html`, `terms.html`, `DDInter20.html` | Saved pages that prove the source and the licence |
| `ddinter_public_record.json`, `manifest.json` | Record of the download with the SHA-256 of each file |
| `official.sqlite`, `official.manifest.json`, `official_synonyms.json` | Search index, its record and the synonyms, made by Group 02 |

The package also contains `LICENSE-AND-SOURCE.txt` and `SHA256SUMS.txt`. Copy the files as in section 3, also for a native installation.

## 6. Starting and stopping

| Task | Docker | Native |
|---|---|---|
| Start | `docker compose up -d` | `.\.venv\Scripts\python.exe scripts\preview-ui.py` |
| Open | <http://127.0.0.1:8080> | <http://127.0.0.1:5173> |
| Stop, keep the data | `docker compose stop` | `Ctrl+C` in the terminal |
| Remove the containers, keep the data | `docker compose down` | – |
| Try the screens without a database | – | `.\.venv\Scripts\python.exe scripts\preview-ui.py --isolated-auth` |

## 7. Demo accounts

These accounts hold synthetic data. They exist only when the demo setting `AUTH_SEED_DEMO=1` is on.

| E-mail | Password | Role |
|---|---|---|
| `mai.demo@example.com` | `Mai-patient-2026` | Patient |
| `an.demo@example.com` | `An-hcp-2026` | HCP |
| `huy.demo@example.com` | `Huy-review-2026` | Medical reviewer |
| `khoa.demo@example.com` | `Khoa-support-2026` | Technical support |
| `ha.demo@example.com` | `Ha-admin-2026` | Administrator |
| `multi.demo@example.com` | `Multi-role-2026` | HCP and medical reviewer |
| `locked.demo@example.com` | `Locked-patient-2026` | Locked patient (sign-in is refused) |

## 8. Running the tests

### 8.1 Preparation

Do the native installation first (section 4). The unit tests do not need the database. The PA5 test files are not part of commit `a1f7228`. Take them from `tests/pa5/test-code/` of this branch and copy them over the checkout of `a1f7228`:

```powershell
git fetch origin
git restore --source=origin/dragon/pa5-testing-documentation -- tests/pa5     # origin/dev after the merge
Copy-Item tests\pa5\test-code\* . -Recurse -Force
cd apps\frontend
npm.cmd install --no-save jsdom@26 @testing-library/react@16 @testing-library/dom@10 @testing-library/user-event@14
cd ..\..
```

Do not copy the files over `dev`. They test the behaviour of `a1f7228`; [tests/pa5/README.md](../../../tests/pa5/README.md) explains the differences.

### 8.2 Tests without a database or a model

| Tests | Command | Needs |
|---|---|---|
| **All unit tests** (server and web client) | `.\scripts\test-unit.ps1` | Nothing else |
| Unit tests of one side | `.\scripts\test-unit.ps1 -BackendOnly` or `-FrontendOnly` | Nothing else |
| Testing agents: generate, run and report the unit tests of each component | `.\.venv\Scripts\python.exe tests\unit\agents\agent.py --all` | Nothing else |
| One testing agent | `.\.venv\Scripts\python.exe tests\unit\agents\agent.py A06` (`--list` shows all) | Nothing else |
| **Browser tests with prepared answers** | `.\scripts\test-system.ps1` | Chrome or Edge |

"Nothing else" means that no server, database or model is needed. Tests that read DDInter or local sample files are skipped with a reason when the files are missing. We checked this on a new clone without DDInter and without the OCR packages: 2,651 server tests passed, 36 were skipped, none failed, and the statement coverage was 81.9%. The official run with DDInter reached 82.5% (2,658 passed, 29 skipped).

If only Edge or Chrome is installed, name the browser for the voice tests before `test-system.ps1`:

```powershell
$env:CHROME_PATH = 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
```

### 8.3 Live test cases of the workbook

These tests need the complete application: database, DDInter, Ollama and the speech model. The cases create their own synthetic patients and sign in very often. Use a **separate test database**, and set `AUTH_SEED_DEMO=1`, `AUTH_LOGIN_ACCOUNT_LIMIT=1000` and `AUTH_LOGIN_IP_LIMIT=2000` in `apps\backend\.env` for this installation only. Start the application (section 6), then:

```powershell
cd apps\frontend
$env:LIVE_URL = 'http://127.0.0.1:5173'

# 1. Prepare the data of TC09-01
npx playwright test -c playwright.pa5.config.ts pa5-00-prepare.spec.ts

# 2. Wait at least 65 minutes. Keep the same database.

# 3. Run the test cases and save the results
$env:PLAYWRIGHT_JSON_OUTPUT_NAME = 'live-results.json'
npx playwright test -c playwright.pa5.config.ts "pa5-0[1-6]-.*\.spec\.ts" --reporter=list,json
```

- One use case: add `-g "@UC-03"`. TC09-07 uses the dose of the UC-08 cases, so run UC-08 and UC-09 together: `-g "@UC-08|@UC-09"`.
- `pa5-07-defects.spec.ts` reproduces open defects. It is not part of the workbook; run it separately.
- Five cases run with pytest and are part of `test-unit.ps1`: TC01-05, TC06-02, TC09-02, TC09-05 and TC15-06. TC08-05 is part of `test-system.ps1`.

### 8.4 API acceptance and scenario tests

Run them in the repository folder while the application is running. The terminal needs the same database variables as the server.

```powershell
$env:ACCEPTANCE_LIVE = '1'
$env:ACCEPTANCE_API = 'http://127.0.0.1:8000'
$env:ACCEPTANCE_ORIGIN = 'http://127.0.0.1:5173'
.\.venv\Scripts\python.exe -m pytest tests\acceptance
```

Some groups need one more setting. Without it they are skipped.

| Test file | Setting |
|---|---|
| `test_pa5_access_voice.py` (expired session) | `PA5_TEST_DSN`: administrator connection to the test database |
| `test_pa5_interrupted.py` | `PA5_CRASH_PORT=8027`: a free port. The test starts and stops its own second server |
| `test_pa5_startup.py` | `PA5_FIRST_START=missing` or `damaged`. Delete or damage `data\rag\index\corpus.json.gz` (keep a copy), then start the server with `NLP_WARMUP=1` and run the file at once |
| `test_pa5_faults.py` | `PA5_MODEL_STUB=http://127.0.0.1:11999`. Start the server with `NLP_WARMUP=1`, `NLP_OLLAMA_URL=http://127.0.0.1:11999`, `NLP_OLLAMA_TIMEOUT=3`, `NLP_OLLAMA_CONNECT_TIMEOUT=1` and `NLP_OLLAMA_COOLDOWN=1` |

`test_auth16` in `test_auth.py` checks the default sign-in limit. Run it on a server without the two raised limits.

## 9. Coverage reports

The two test scripts measure coverage every time and end with a table of statement, method and branch coverage.

| Report | File |
|---|---|
| Summary table | `artifacts\coverage\summary.md` |
| Server, unit tests | `artifacts\coverage\backend\html\index.html` |
| Web client, unit tests | `artifacts\coverage\frontend-unit\index.html` |
| Server, browser tests with prepared answers | `artifacts\coverage\backend-system\html\index.html` |
| Web client, browser tests with prepared answers | `artifacts\coverage\frontend-system\index.html` |
| Testing agents | `artifacts\agents\index.md` |

**Server coverage of the running application.** Start the server with the coverage script instead of `preview-ui.py`:

```powershell
$env:PYTHONPATH = 'src'
.\.venv\Scripts\python.exe scripts\coverage_server.py --port 8024 --stop-file artifacts\coverage\backend-system\stop
```

Start the web client in a second terminal. Set `VITE_COVERAGE=true` for Vite and also in the terminal that runs Playwright:

```powershell
cd apps\frontend
$env:VITE_COVERAGE = 'true'; $env:FRONTEND_PORT = '5194'; $env:API_PROXY_URL = 'http://127.0.0.1:8024'
npx vite --host 127.0.0.1 --strictPort
```

Set `AUTH_ALLOWED_ORIGINS=http://127.0.0.1:5194` for the server and `LIVE_URL=http://127.0.0.1:5194` for Playwright. After the tests:

```powershell
New-Item -ItemType File artifacts\coverage\backend-system\stop      # the server saves its data and ends
while (-not (Test-Path artifacts\coverage\backend-system\stop.saved)) { Start-Sleep 1 }
New-Item -ItemType Directory -Force artifacts\coverage\layers\A | Out-Null
Move-Item artifacts\coverage\backend-system\.coverage.* artifacts\coverage\layers\A\
```

Move the data **before** you run `test-system.ps1`, because that script deletes the folder `backend-system`.

**Coverage by layer.** Collect the data files of each layer in `artifacts\coverage\layers\A` (web application), `B` (first start and data import), `C` (command-line tools) and `D` (database and integration tests). For pytest or a command, set `COVERAGE_FILE` and use `coverage run`, for example:

```powershell
$env:COVERAGE_FILE = "$PWD\artifacts\coverage\layers\C\.coverage.cli"
.\.venv\Scripts\python.exe -m coverage run --rcfile=.coveragerc -m pytest tests\integration\test_command_line_tools.py
.\.venv\Scripts\python.exe tests\coverage_layers.py
```

The last command prints the coverage of every layer and of their combinations, and writes a JSON report for each. PA5 results for the server:

| Scope | Statements | Methods | Branches |
|---|---|---|---|
| Web application only (A) | 66.7% (9,956 of 14,927) | 76.5% | 49.6% |
| System tests: A, first start (B) and command line (C) | 82.3% (12,291 of 14,927) | 89.7% | 67.0% |
| Extended suite: A, B, C and integration tests (D) | 86.3% (12,877 of 14,927) | 93.8% | 72.5% |

The web application alone is below the 80% target. The value of 82.3% meets it only if the first start and the command-line tools count as part of the system. The Automated Testing Report explains the scopes and lists the files that `.coveragerc` excludes.

## 10. Known limitations and troubleshooting

**Limitations of the baseline `a1f7228`** (for the corrected defects see [section 11](#11-regression-version-dev-41783be))

- Interaction checks use DDInter, which does not contain every interaction. The application says so next to each result.
- Reading a prescription image can miss a medicine or mix two lines (B022, B025). Compare the number of medicines and every field with the prescription.
- The assistant can store a vague statement such as "blood-pressure medicine" as a medicine name in the draft (defect B015). Check the list before you confirm it.
- The assistant can answer a question about an unknown name with the data of the previous medicine (B026). Check which medicine the answer names.
- The dose history cannot be filtered by medicine (B016).
- Reminders appear inside the application only. There are no push or e-mail notifications.
- Reminder timing, speech recognition and the language model were tested on one Windows computer.
- All open defects are listed in the [Test Report workbook](test-report/PA5-Group02-Test-Report.xlsx).

**Troubleshooting**

| Problem | What to do |
|---|---|
| Each unit test that uses temporary files takes about 30 seconds, because creating a symbolic link is slow on the computer | Run `$env:PYTEST_ADDOPTS = '-p tests.unit.agents.nosymlink'` before the test script |
| Voice input never finishes on a computer with an NVIDIA card (B017) | Set `WHISPER_DEVICE=cpu` in `apps\backend\.env` and restart |
| PowerShell refuses to run a script | Run `Set-ExecutionPolicy -Scope Process Bypass` in the same window |
| Pages say that the database is unavailable | Complete the three database steps in section 4 and start without `--isolated-auth` |
| The safety check is unavailable | Copy the DDInter files (section 5) |
| The chat asks you to type the medicines | Start Ollama and pull the model (section 5) |
| Chat answers are very slow | Close other large programs; the model needs up to 12 GB of memory |
| Sign-in returns 403 on another port | Add the address to `AUTH_ALLOWED_ORIGINS` in `.env` and restart |
| `Port ... is occupied` | Stop the earlier run, or start with `--port` and `--api-port` |

## 11. Regression version: dev 41783be

| Result | Baseline `a1f7228` | `dev` `41783be`, scripts unchanged | `dev` `41783be`, after changes of screen texts |
|---|---|---|---|
| Test cases passed | 148 of 152 | 125 of 152 | 150 of 152 |
| Failed | 4 | 20 | 2 |
| Not run | 0 | 7 | 0 |

The third column shows the results after documented script adaptations. Most failures of the first run come from different screen texts on `dev`. We changed only these texts in the scripts and repeated the cases. TC09-06 was repeated with two medicines, because `dev` shows the filter only then. TC11-04 (B015) and TC10-05 (a page that is not part of `dev`) still fail.

| Defects (26) | Baseline | `dev` `41783be` |
|---|---|---|
| Closed | 14 | 20 |
| Partially fixed | 0 | 2 (B023, B025) |
| Open | 12 | 4 (B015, B019, B022, B026) |

- **Installation:** as in sections 3 to 6, but check out `41783be` from the branch `dev` instead of `a1f7228`.
- **Tests:** in a checkout of `41783be`, copy only these files from [tests/pa5/test-code/](../../../tests/pa5/README.md) to the same paths: `apps/frontend/playwright.pa5.config.ts`, `apps/frontend/tests-live/`, `tests/acceptance/` and `tests/integration/test_image_command.py`. Do not copy the unit tests; they belong to `a1f7228`. Then unpack [regression-tests.zip](automated-testing/evidence/regression-41783be/regression-tests.zip) in the same folder. It contains the changed scripts and the new scenarios. [label-adaptations.diff](automated-testing/evidence/regression-41783be/label-adaptations.diff) shows every changed line, and [retry-history.json](automated-testing/evidence/regression-41783be/retry-history.json) lists every run, also the failed ones.
- **Voice input:** `WHISPER_DEVICE=auto` now works on Windows without the CUDA libraries (B017). Do not set `cuda` on such a computer: the recognition still hangs. We could not test a computer with a complete CUDA installation.
- **Prescription images:** still compare every medicine with the prescription. A tilted table can lose a medicine (B025).
- **Details:** Automated Testing Report, section "Post-Testing Defect Resolution and Regression Testing"; Test Report workbook, sheet "Regression summary"; Test Cases workbook, sheet "Regression cycle".
