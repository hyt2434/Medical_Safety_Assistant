# Docker deployment (Windows): web app, API, database

This runs the whole application in Docker on one Windows PC: the web app and API behind nginx on
<http://127.0.0.1:8080>, PostgreSQL 18 and a one-shot database initializer. Qwen runs in Ollama on the
same PC, outside Docker. Native development (`apps/backend/.env`, `npm run dev`) is separate and unchanged.

Use synthetic data only. The clinical content is pending qualified clinical review.

All commands are PowerShell. Unless a step says otherwise, run them in the repository folder (the one that
contains `compose.yaml`).

## 1. Requirements

| Item | Needed |
|---|---|
| Windows | 10 22H2 or 11, 64-bit, virtualization enabled in the BIOS |
| Memory | 16 GB minimum. Docker uses about 1.5 GB when idle (up to ~2.5 GB). Ollama with Qwen 9B reserves about 12 GB. On a 16 GB PC, close other large programs (browsers with many tabs, local database servers, games) or replies become very slow. |
| GPU | NVIDIA with 8 GB+ VRAM recommended for Qwen 9B. Without one, Qwen runs on the CPU and is much slower. |
| Disk | At least 20 GB free: images ~2.4 GB, Docker build cache ~3 GB per clean build (it grows with rebuilds; `docker builder prune` frees it), data volumes ~1 GB, Qwen model 6.6 GB |
| Software | [Git](https://git-scm.com/download/win), [Docker Desktop](https://www.docker.com/products/docker-desktop/) (WSL 2 engine; tested with 29.5 and Compose 5.1), [Python 3.10+](https://www.python.org/downloads/) (only to run `make_env.py`; standard library only), [Ollama](https://ollama.com/download) (tested with 0.40) |
| Internet | Needed for the first build (base images, npm and pip packages) and the first voice use (Whisper model, ~0.5 GB, then kept in a volume) |

Check that the tools are installed:

```powershell
git --version; docker version; docker compose version; python --version; ollama --version
```

`docker version` must show a **Server** section. If it does not, start Docker Desktop and wait for
"Engine running".

## 2. Get the code

Clone into a short folder such as `C:\src`. The repository contains a few deep paths, so long paths must be
enabled for this clone:

```powershell
New-Item -ItemType Directory -Force C:\src | Out-Null
cd C:\src
git clone -c core.longpaths=true -b dragon/chatbot-optimization https://github.com/hyt2434/Medical_Safety_Assistant.git tb
cd C:\src\tb
```

Use the branch your team lead names. The Docker deployment lives on `dragon/chatbot-optimization` until it is
merged into `main`; after the merge, drop `-b dragon/chatbot-optimization`.

Check that a reference document was checked out byte for byte. The retrieval allowlist pins every document's
SHA-256:

```powershell
(Get-FileHash .\data\rag\raw\mplus_topics_2026-11-18.xml -Algorithm SHA256).Hash
# 6943E975D74D503D1F1E5AD64ECBAD783848D162758B5CFAD99FCC516E3EF605
```

A different hash means Git converted line endings. Update the checkout (`git pull`), make sure
`.gitattributes` contains `/data/rag/raw/* -text`, then run
`Remove-Item .\data\rag\raw\mplus_topics_2026-11-18.xml; git checkout -- data/rag/raw`.

## 3. External files (not in Git)

| What | Where it goes | Without it |
|---|---|---|
| Approved DDInter release: the **whole folder** as delivered, 17 files (`official.sqlite`, `official.manifest.json`, `official_synonyms.json`, `manifest.json`, `ddinter_public_record.json`, the 8 `ddinter_downloads_code_*.csv` files and 4 `.html` page snapshots) | `data\DDInter\` in the repository folder, or any folder named by `MSA_DDINTER_SOURCE_DIR` in `.env` | The app runs, but every "Check interactions" request is refused with "dữ liệu tham chiếu chưa sẵn sàng" (reference data not ready) and no result is shown. It never reports "no interaction". |
| Qwen model | Ollama on this PC: `ollama pull qwen3.5:9b` | Chat answers that need Qwen say the assistant is temporarily unavailable. Manual entry, the catalog, reminders and interaction checks still work. |

Copy DDInter (replace `D:\delivery\DDInter` with the folder you received), then check it:

```powershell
New-Item -ItemType Directory -Force .\data\DDInter | Out-Null
Copy-Item "D:\delivery\DDInter\*" .\data\DDInter\ -Force
(Get-ChildItem .\data\DDInter -File).Count          # 17
(Get-FileHash .\data\DDInter\official.sqlite -Algorithm SHA256).Hash
# 357C8F48681AEEA222F1085A2BE87D33099619F7B3403E459330788C799F3A8E
```

`data\DDInter\` is ignored by Git, so it is never committed. The initializer re-verifies every file against the
release's own seal before using it. A modified or incomplete folder is refused (exit code 3), and the
previously verified copy stays in service. To make a missing DDInter a startup error instead of a refusal of
each interaction check, set `MSA_DDINTER_REQUIRED=1` in `.env`.

## 4. First start

```powershell
ollama pull qwen3.5:9b                 # once, 6.6 GB; keep Ollama running (it listens on 127.0.0.1 only)
python deploy\make_env.py --demo       # creates .env with random passwords; --demo adds the demo accounts
docker compose up -d --build           # first time ~5-10 min (downloads and builds), later ~30 s
docker compose ps                      # postgres, backend, frontend "healthy"
docker compose logs db-init            # last line: "db-init: ready: ... DDInter READY" (or UNAVAILABLE)
Start-Process http://127.0.0.1:8080
```

`make_env.py` never overwrites an existing `.env` and never prints passwords. Keep `.env` private and never
commit it (Git ignores it). Without `--demo`, no accounts exist, because there is no self-registration.

**Demo accounts** (synthetic data only) are listed in the main [README](../README.md#demo-accounts). For example,
`mai.demo@example.com` / `Mai-patient-2026` is a patient, `an.demo@example.com` / `An-hcp-2026` is a health
professional, and `ha.demo@example.com` / `Ha-admin-2026` is an administrator who grants and revokes roles. To
turn demo accounts on later, set `AUTH_SEED_DEMO=1` in `.env` and run `docker compose up -d`.

The first voice message downloads the Whisper model (~0.5 GB) and takes a minute longer.

## 5. Daily use

```powershell
docker compose up -d        # start (Docker Desktop and Ollama must be running)
docker compose stop         # stop; everything is kept
docker compose down         # stop and remove the containers; all data is kept
```

After `git pull`, rebuild with `docker compose up -d --build`. The initializer runs on every start (3-5 s when
nothing changed). Before it changes a database that already holds data, it saves a backup (section 7).
Restarting Docker Desktop or Windows does not lose data, and the stack starts again by itself when Docker
Desktop starts.

## 6. Health checks

```powershell
docker compose ps                                     # all "healthy"
curl.exe -s http://127.0.0.1:8080/healthz             # ok
docker compose logs --tail 20 backend                 # errors, if any
docker compose exec backend python -c "import urllib.request as u; print(u.urlopen('http://host.docker.internal:11434/api/version', timeout=5).read().decode())"
```

The last command checks that the API reaches Ollama on the host. It prints `{"version":"..."}`. Only
`127.0.0.1:8080` is published, so PostgreSQL, the API and Ollama are not reachable from other computers.

## 7. Backup and recovery

The initializer keeps a verified backup (`pg_dump`, custom format) in the `db_backups` volume each time it is
about to migrate or re-import a database that already holds data. To make a manual backup to a file on this PC
(kept outside the repository, so a dump of patient data can never be committed):

```powershell
$b = "$env:USERPROFILE\tieubach-backups"; New-Item -ItemType Directory -Force $b | Out-Null
docker compose exec postgres pg_dump -U postgres -Fc -f /tmp/msa.dump msa
docker compose cp postgres:/tmp/msa.dump "$b\msa-$(Get-Date -Format yyyyMMdd-HHmm).dump"
docker compose exec postgres rm /tmp/msa.dump
```

To restore a backup file (this replaces all current data in the database):

```powershell
docker compose stop frontend backend
docker compose cp "$env:USERPROFILE\tieubach-backups\<file>.dump" postgres:/tmp/restore.dump
docker compose exec postgres pg_restore --clean --if-exists -f /tmp/restore.sql /tmp/restore.dump
docker compose exec postgres psql -U postgres -d msa -q -1 -v ON_ERROR_STOP=1 -c "DROP SCHEMA IF EXISTS msa, msa_ref, identity CASCADE" -f /tmp/restore.sql
docker compose exec postgres rm /tmp/restore.dump /tmp/restore.sql
docker compose up -d
```

`NOTICE` lines are normal. The schemas are dropped first because a backup made before a migration does not know the
functions that migration added. Everything runs in one transaction: if a line starts with `ERROR`, nothing was changed.
The last command applies the newer migrations again. To stay on the older version, check out its code first.

To list the initializer's automatic backups, run `docker compose run --rm db-init ls -l /var/backups/msa`.

To copy one of them out:

```powershell
docker compose run --rm -v "$env:USERPROFILE\tieubach-backups:/out" db-init cp /var/backups/msa/<name> /out/
```

Then restore it as above.

## 8. Troubleshooting

| Symptom | Fix |
|---|---|
| "cannot connect to the Docker daemon" or `docker version` has no Server section | Start Docker Desktop and wait for "Engine running". |
| `git clone` says "Filename too long" | Clone again with `-c core.longpaths=true` (section 2), into a short folder such as `C:\src`. |
| Port 8080 already in use | In `.env`, set `TIEUBACH_HTTP_PORT=8081` **and** `AUTH_ALLOWED_ORIGINS=http://127.0.0.1:8081,http://localhost:8081`, then run `docker compose up -d`. |
| `docker compose up` fails and `db-init` exited with code 2 | `.env` is missing a value or a password is too short. Run `docker compose logs db-init`. |
| `db-init` exited with code 3 | Refused: wrong password for an existing database, datasets that do not match `CORE_REFERENCE_BUILD`, or a DDInter folder that fails verification (for example, a file is missing). The log names the cause, and nothing was changed. Fix the cause and run `docker compose up -d`. |
| Chat says the assistant is unavailable | Start Ollama (Start menu → Ollama), check that `ollama list` shows `qwen3.5:9b`, and run the Ollama check in section 6. The next message reconnects by itself. |
| "Check interactions" says "dữ liệu tham chiếu chưa sẵn sàng" | DDInter is missing or was refused. Run `docker compose logs db-init`, copy DDInter (section 3), then run `docker compose up -d`. A restart is not needed. |
| Replies or "Check interactions" take minutes | Memory is short. Close other large programs and check Task Manager → Memory. |
| An action fails once with "Core hiện chưa sẵn sàng" or a server error | Known issue: the Docker VM clock sometimes steps back a few milliseconds, and the database refuses that write. Nothing is saved twice. Reload the page, check whether the change is there, and only then repeat it. |
| Sign-in fails with "Nguồn yêu cầu không được phép" | Open the app at exactly the address in `AUTH_ALLOWED_ORIGINS` (default `http://127.0.0.1:8080`, not `localhost:8081` or a LAN address). |
| `backend` restarts or is unhealthy | Run `docker compose logs --tail 50 backend`. After `git pull`, rebuild with `docker compose up -d --build`. |

## 9. Cleanup without losing data

```powershell
docker compose down               # containers removed, data kept
docker compose down --rmi local   # also removes this project's images (rebuilt next time)
docker builder prune              # frees the build cache only
```

**Never** run `docker compose down -v`, `docker volume rm`, `docker volume prune` or
`docker system prune --volumes` unless you mean to delete all data and backups. The data lives in the
volumes `tieubach_pgdata`, `tieubach_db_backups`, `tieubach_ddinter`, `tieubach_user_files`,
`tieubach_artifacts`, `tieubach_rag_index` and `tieubach_cache` (`docker volume ls`).

## 10. A separate demo beside an existing installation

Use this to try a new version or new reference data without touching the database you already use. The demo has
its own project name, passwords, port and volumes. Nothing below reads or changes the normal stack, its `.env`
or a native database in `apps/backend/.env`. Put DDInter in place first (section 3).

```powershell
python deploy\make_env.py --demo --output .env.demo     # random passwords, demo accounts; Git ignores the file
(Get-Content .env.demo) -replace '^TIEUBACH_HTTP_PORT=.*','TIEUBACH_HTTP_PORT=18090' `
  -replace '^AUTH_ALLOWED_ORIGINS=.*','AUTH_ALLOWED_ORIGINS=http://127.0.0.1:18090' `
  -replace '^MSA_DDINTER_REQUIRED=.*','MSA_DDINTER_REQUIRED=1' `
  -replace '^TIEUBACH_IMAGE_TAG=.*','TIEUBACH_IMAGE_TAG=demo' | Set-Content .env.demo -Encoding ascii

docker compose -p tieubach_demo --env-file .env.demo up -d --build --wait
docker compose -p tieubach_demo --env-file .env.demo logs db-init     # "ready: build 7152caa91a77 ... DDInter READY"
```

Check the imported data and two known interactions, then open <http://127.0.0.1:18090>:

```powershell
docker compose -p tieubach_demo --env-file .env.demo exec postgres psql -U postgres -d msa -Atc "select (select count(*) from msa_ref.medications), (select count(*) from msa_ref.medication_ingredients), (select count(*) from msa_ref.ingredients), (select count(*) from msa_ref.ddinter_mappings)"
# 10670|12899|1940|9029
python deploy\check_demo.py http://127.0.0.1:18090       # three lines starting with OK
```

Stop it with `docker compose -p tieubach_demo --env-file .env.demo stop`. To delete the demo **and its data**, run
`docker compose -p tieubach_demo --env-file .env.demo down -v`. Always include `-p tieubach_demo`: without it the
command deletes the data of the normal stack.

## Reference: what runs

| Service | Image | Published | Role |
|---|---|---|---|
| `frontend` | `tieubach-frontend` (`deploy/frontend.Dockerfile`) | `127.0.0.1:8080` only | nginx (uid 101, read-only): compiled web app, SPA fallback, `/api` proxy |
| `backend` | `tieubach-backend` (`deploy/backend.Dockerfile`) | no | FastAPI on `backend:8000`, reachable only from nginx |
| `db-init` | `tieubach-db-init` | no | one-shot initializer, runs on every `up`; the backend starts only after it succeeds |
| `postgres` | `postgres:18` | no | internal `db` network only |

Ollama stays on the host (`127.0.0.1:11434`), and the backend reaches it through `host.docker.internal`. When
Ollama is stopped, the stack keeps running and the assistant reports `unavailable`.

The backend mounts these tracked folders read-only: `data/datasets`, `data/rag/raw` and `data/rag/sources.csv`.
The retrieval index, uploaded files, catalog manifests, the DDInter copy and the Whisper model are kept in
volumes. The images contain no datasets, DDInter files, `.env` or credentials.

nginx (`deploy/nginx/nginx.conf`):

- forwards `/api/` paths, cookies and headers unchanged, and overwrites `X-Forwarded-For` with the real peer;
- allows 22 MB uploads (voice 21 MB and images 11 MB at the API);
- waits up to 300 s for slow local inference;
- marks every API response `no-store`;
- caches hashed `/assets/*` for a year and serves `index.html` (`no-cache`) for any other path;
- logs requests without their query strings.

### What db-init does

| Step | Detail |
|---|---|
| Guard | Checks for PostgreSQL 18, the container data directory and the deployment marker on the database. A database that already holds objects without the marker is never adopted. |
| Roles | `msa_owner` owns the schemas and runs migrations and imports (NOSUPERUSER; BYPASSRLS, so the SECURITY DEFINER access functions keep working). `msa_app` is used by the API (NOSUPERUSER, NOBYPASSRLS, owns nothing). Roles are created once, and their passwords are never reset. |
| Lock | One initializer at a time (advisory lock). Sessions left by a killed run are ended. |
| Backup | A verified `pg_dump` into the `db_backups` volume before migrations or a new import change a populated database. |
| Auth | Alembic migrations, role catalog, opt-in demo accounts (`AUTH_SEED_DEMO=1`). |
| Core V4 | Identity registry, migrations, reference import, catalog manifest and Auth identity links, all in one transaction that is rolled back on any failure. Skipped when the dataset hashes match `CORE_REFERENCE_BUILD`. |
| Grants | The runtime role's privileges are re-derived on each run, then self-checked. |
| DDInter | Verified with the application's seal check, copied to `releases/<content hash>` in the `ddinter` volume, re-verified, then switched atomically. The previous release is kept. |

Exit codes: 0 ready, 2 configuration error, 3 refused, 1 other failure.

- **Password change** (rarely needed): run `docker compose exec postgres psql -U postgres -d msa -c "\password msa_app"`.
  Type the new password twice, put it in `.env` as `MSA_DB_APP_PASSWORD`, and run `docker compose up -d`.
- **New datasets:** after review, set the new `CORE_REFERENCE_BUILD` in `.env` and run `docker compose up -d`.
- **From build `463cd6c5…` to `7152caa9…` (G8.6C, more DDInter mappings):** the old build keeps working until you
  change `CORE_REFERENCE_BUILD`. After the change, `docker compose up -d` imports the new build beside the old one
  and backs up the database first. Unconfirmed drafts with a product picked from the old build must pick it again.
- **New DDInter release:** replace the files in `data\DDInter` (or `MSA_DDINTER_SOURCE_DIR`) and run `docker compose up -d`.
