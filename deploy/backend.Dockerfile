# Medication Safety Assistant backend (FastAPI + OCR + Whisper CPU). Build from the repository root:
#   docker build -f deploy/backend.Dockerfile -t tieubach-backend .
# The default (last) stage is the production runtime. The "test" stage adds only the test
# packages; tests, data and models are never copied and are mounted when needed.
# Base images are pinned by digest; Python packages by hash (deploy/requirements-linux-py314.lock).

ARG PYTHON_IMAGE=python:3.14-slim-trixie@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0
ARG NODE_IMAGE=node:24-trixie-slim@sha256:fc3d17e5f2086c620cceb5410af6a7b1e44e6e3079865fbd991101784c896fe6
ARG POSTGRES_IMAGE=postgres:18@sha256:5bf055c7e002b432aea71501b03b09c53097f68e4456a87529efb48637fae579

FROM ${NODE_IMAGE} AS node

# OCR engine packages (tesseract.js and the vie/eng weights) from the committed lockfile.
# The only install script is a donation banner (opencollective-postinstall).
FROM ${NODE_IMAGE} AS ocr-deps
WORKDIR /ocr
COPY src/module1_intake/ocr/node/ocr/package.json src/module1_intake/ocr/node/ocr/package-lock.json ./
RUN npm ci --omit=dev --ignore-scripts --no-audit --no-fund && npm cache clean --force

# Binary wheels only, every file hash-checked, no resolver at build time.
FROM ${PYTHON_IMAGE} AS python-deps
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1 PIP_ROOT_USER_ACTION=ignore
COPY deploy/requirements-linux-py314.lock /tmp/requirements.lock
RUN python -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-deps --require-hashes --only-binary=:all: -r /tmp/requirements.lock \
 && /opt/venv/bin/pip check \
 && /opt/venv/bin/pip uninstall --yes --quiet pip

FROM ${PYTHON_IMAGE} AS app
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONPATH=/app:/app/src \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    LANG=C.UTF-8 \
    XDG_CACHE_HOME=/var/cache/msa \
    HF_HOME=/var/cache/msa/huggingface \
    WHISPER_DEVICE=cpu \
    WHISPER_COMPUTE_TYPE=int8
RUN groupadd --system --gid 10001 msa \
 && useradd --system --uid 10001 --gid msa --home-dir /nonexistent --no-create-home --shell /usr/sbin/nologin msa
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=python-deps /opt/venv /opt/venv
WORKDIR /app
COPY apps/backend/api apps/backend/api
COPY db db
COPY src src
COPY --from=ocr-deps /ocr/node_modules src/module1_intake/ocr/node/ocr/node_modules
COPY deploy/prepare_ocr_models.py deploy/prepare_ocr_models.py
# Root-owned, read-only code with precompiled bytecode and prepared OCR models; only the
# data, artifact and cache folders below are writable by the runtime user.
RUN python deploy/prepare_ocr_models.py \
 && rm -rf /app/deploy \
 && python -m compileall -q -j 0 /app/apps /app/db /app/src \
 && mkdir -p /app/data/local /app/data/rag/index /app/artifacts /var/cache/msa/huggingface \
 && chown -R msa:msa /app/data /app/artifacts /var/cache/msa
USER msa:msa
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD ["python", "-c", "import urllib.request as r; r.urlopen('http://127.0.0.1:8000/health', timeout=4)"]
# One worker: model clients, reference indexes and warm-up state are per process.
# Uvicorn trusts X-Forwarded-* only from FORWARDED_ALLOW_IPS (default 127.0.0.1).
CMD ["uvicorn", "apps.backend.api.app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]

# Test image: runtime plus pytest; mount tests/ and pytest.ini read-only to run them.
FROM app AS test
USER root
COPY deploy/requirements-linux-py314-test.lock /tmp/requirements-test.lock
# The runtime venv has no pip; the base interpreter's pip installs into it.
RUN PIP_ROOT_USER_ACTION=ignore /usr/local/bin/python -m pip --python /opt/venv/bin/python install \
      --no-cache-dir --disable-pip-version-check --no-deps --require-hashes --only-binary=:all: \
      -r /tmp/requirements-test.lock \
 && rm /tmp/requirements-test.lock
USER msa:msa

# PostgreSQL 18 pg_dump/pg_restore for db-init's pre-migration backups (Debian trixie ships only
# client 17, which refuses an 18 server). Taken from the same pinned server image, with the shared
# libraries they need in a private folder so the Python image's own libraries are never replaced.
FROM ${POSTGRES_IMAGE} AS pg-client
RUN mkdir -p /opt/pgclient/bin /opt/pgclient/lib \
 && cp /usr/lib/postgresql/18/bin/pg_dump /usr/lib/postgresql/18/bin/pg_restore /opt/pgclient/bin/ \
 && ldd /opt/pgclient/bin/pg_dump /opt/pgclient/bin/pg_restore | awk '$3 ~ /^\// {print $3}' | sort -u \
    | grep -vE '/(libc|libm|libresolv|libpthread|libdl)\.so' | xargs -r cp -L -t /opt/pgclient/lib/ \
 && for tool in pg_dump pg_restore; do \
      printf '#!/bin/sh\nLD_LIBRARY_PATH=/opt/pgclient/lib exec /opt/pgclient/bin/%s "$@"\n' "$tool" > /opt/pgclient/$tool; \
      chmod 0755 /opt/pgclient/$tool; done

# One-shot database initializer (compose service db-init). Same code as the backend plus the
# initializer and the PostgreSQL client; no server, datasets or credentials are included.
FROM app AS db-init
USER root
COPY --from=pg-client /opt/pgclient /opt/pgclient
COPY deploy/db_init.py /app/deploy/db_init.py
RUN ln -s /opt/pgclient/pg_dump /usr/local/bin/pg_dump \
 && ln -s /opt/pgclient/pg_restore /usr/local/bin/pg_restore \
 && pg_dump --version | grep -q ' 18\.' \
 && python -m compileall -q /app/deploy \
 && mkdir -p /srv/ddinter /var/backups/msa \
 && chown msa:msa /srv/ddinter /var/backups/msa
ENV PGGSSENCMODE=disable
USER msa:msa
HEALTHCHECK NONE
CMD ["python", "/app/deploy/db_init.py"]

FROM app AS runtime
