"""Ownership and retention of the images and readings kept for each OCR run.

Every run folder holds prescription photos, so it records who uploaded them and when they
expire (`owner.json`). Expired runs are deleted when the API starts and after new uploads.
Folders without `owner.json` (older runs, test evidence) are never deleted automatically.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import logging
import os
from pathlib import Path
import shutil
import threading
from uuid import UUID

logger = logging.getLogger(__name__)
OWNER_FILE = 'owner.json'
DEFAULT_DAYS = 30
PURGE_INTERVAL = timedelta(hours=1)
_lock = threading.Lock()
_last_purge: dict[Path, datetime] = {}


def retention_days() -> int:
    raw = os.environ.get('OCR_RETENTION_DAYS') or str(DEFAULT_DAYS)
    if not raw.isdecimal() or not 1 <= int(raw) <= 3650:
        raise ValueError('OCR_RETENTION_DAYS must be a whole number of days from 1 to 3650')
    return int(raw)


def create_run(folder: Path, *, owner: str | None, now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    expires_at = now + timedelta(days=retention_days())
    folder.mkdir(parents=True, exist_ok=False)
    (folder / OWNER_FILE).write_text(json.dumps({'schema': 'ocr-run-owner.v1', 'owner': owner,
        'created_at': now.isoformat(), 'expires_at': expires_at.isoformat()}), encoding='utf-8')
    if owner is not None:
        purge_if_due(folder.parent, now=now)


def _metadata(folder: Path) -> dict | None:
    try:
        UUID(folder.name)
        value = json.loads((folder / OWNER_FILE).read_text(encoding='utf-8'))
        return value if value.get('schema') == 'ocr-run-owner.v1' else None
    except (OSError, ValueError, AttributeError):
        return None


def _remove(folder: Path) -> bool:
    try:
        # A link must never lead the deletion outside the run folder.
        if folder.is_symlink() or folder.is_junction():
            return False
        shutil.rmtree(folder)
        return True
    except OSError as error:
        logger.warning('Could not delete OCR run %s: %s', folder.name, type(error).__name__)
        return False


def delete_run(root: Path, run_id: UUID, *, owner: str) -> bool:
    """Delete one run. False when it does not exist or belongs to someone else."""
    folder = Path(root) / str(UUID(str(run_id)))
    metadata = _metadata(folder)
    if metadata is None or not owner or metadata.get('owner') != owner:
        return False
    return _remove(folder)


def purge_expired(root: Path, *, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    removed = 0
    if not Path(root).is_dir():
        return removed
    for folder in Path(root).iterdir():
        metadata = _metadata(folder)
        if metadata is None:
            continue
        try:
            expired = datetime.fromisoformat(metadata['expires_at']) <= now
        except (KeyError, TypeError, ValueError):
            continue
        if expired and _remove(folder):
            removed += 1
    return removed


def purge_if_due(root: Path, *, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    with _lock:
        last = _last_purge.get(Path(root))
        if last is not None and now - last < PURGE_INTERVAL:
            return 0
        _last_purge[Path(root)] = now
    return purge_expired(root, now=now)
