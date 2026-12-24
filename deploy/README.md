# Docker deployment: database, initializer, backend

Native Windows development is unchanged (`apps/backend/.env`, `db/setup_system.py`). This folder
and the root `compose.yaml` are a separate deployment with its own PostgreSQL 18.

## First start

```powershell
python deploy/make_env.py          # creates ./.env with random passwords; never overwrites
# optional: python deploy/make_env.py --demo   (synthetic demo accounts, local demos only)
docker compose up -d --build
docker compose logs db-init        # "db-init: ready: ..." on success
```

`db-init` runs on every `up` and exits; the backend starts only after it succeeded. An up-to-date
database takes about 2–3 s (hash checks only); a fresh one about 12 s.

## What db-init does

| Step | Detail |
|---|---|
| Guard | PostgreSQL 18, container data directory, deployment marker on the database. A database that already holds objects without the marker is never adopted. |
| Roles | `msa_owner` (owns schemas, migrations, imports; NOSUPERUSER, BYPASSRLS so the SECURITY DEFINER access functions keep working). `msa_app` (backend; NOSUPERUSER, NOBYPASSRLS, owns nothing). Created once; never altered; passwords never reset. |
| Lock | One initializer at a time (advisory lock); sessions left by a killed run are ended. |
| Backup | Verified `pg_dump` (custom format, PostgreSQL 18 client) into the `db_backups` volume before migrations or a new import change a populated database. |
| Auth | Alembic migrations, role catalog, opt-in demo accounts (`AUTH_SEED_DEMO=1`). |
| Core V4 | Identity registry, migrations, reference import, Auth identity links: one transaction, rolled back on any failure. Skipped when the dataset hashes match the published `CORE_REFERENCE_BUILD`. |
| Grants | The runtime role's privileges are re-derived each run, then self-checked (no ownership, no CREATE/TEMP, reference data read-only, row security hides patient rows without an owner context). |
| DDInter | Verified with the application's own seal check, copied to `releases/<content hash>` in the `ddinter` volume, re-verified, then `current` is switched atomically. The previous release is kept. |

Exit codes: 0 ready, 2 configuration error, 3 refused (incompatible schema, changed datasets,
DDInter source failing verification, wrong password), 1 other failure.

## Operations

- **Stop / restart:** `docker compose down` keeps every volume. `down -v` deletes all patient data and backups.
- **Backups:** `docker compose run --rm db-init sh -c "ls -l /var/backups/msa"`. Manual backup:
  `docker compose exec postgres pg_dump -U postgres -Fc msa > msa.dump`.
- **New datasets:** after review, set the new `CORE_REFERENCE_BUILD` in `.env` and run `docker compose up -d`.
  db-init refuses datasets that do not match the pinned build.
- **New DDInter release:** replace the files in `MSA_DDINTER_SOURCE_DIR` and run `docker compose up -d`.
  A release failing verification is refused and the running copy stays in service.
  Without any DDInter copy, interaction checks report UNAVAILABLE (`MSA_DDINTER_REQUIRED=1` refuses to start).
- **Password change:** `docker compose exec postgres psql -U postgres -d msa -c "\password msa_app"`,
  then update `.env` and `docker compose up -d`. db-init reports a mismatch instead of resetting passwords.
- **Images:** `tieubach-db-init` (initializer + `pg_dump` 18) and `tieubach-backend` (runtime) come from
  `deploy/backend.Dockerfile`. Neither contains datasets, DDInter, `.env` or credentials.
