"""Uploaded prescription photos have an owner and are deleted when they expire (SEC-2)."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from apps.backend.api.routes import ocr as ocr_route
from module1_intake.ocr.application import retention
from tests.backend.test_rbac import client, login

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def run(root, owner='patient-a', now=NOW):
    folder = root / str(uuid4())
    retention.create_run(folder, owner=owner, now=now)
    (folder / 'original.png').write_bytes(b'synthetic image')
    return folder


@pytest.fixture(autouse=True)
def fresh_state(monkeypatch):
    monkeypatch.setattr(retention, '_last_purge', {})
    monkeypatch.delenv('OCR_RETENTION_DAYS', raising=False)


def test_only_expired_owned_runs_are_deleted(tmp_path):
    expired, recent = run(tmp_path), run(tmp_path, now=NOW + timedelta(minutes=5))
    legacy, unrelated = tmp_path / str(uuid4()), tmp_path / 'notes'
    legacy.mkdir(), unrelated.mkdir()
    (unrelated / 'owner.json').write_text('{"schema": "ocr-run-owner.v1", "expires_at": "2000-01-01T00:00:00+00:00"}')
    assert retention.purge_expired(tmp_path, now=NOW + timedelta(days=30)) == 1
    assert not expired.exists()
    assert recent.exists() and legacy.exists() and unrelated.exists()


def test_new_upload_purges_at_most_once_per_interval(tmp_path):
    first = run(tmp_path)
    later = NOW + timedelta(days=40)
    second = run(tmp_path, now=later)
    assert not first.exists() and second.exists()
    third = tmp_path / str(uuid4())
    retention.create_run(third, owner='patient-a', now=NOW)  # Already expired when created.
    run(tmp_path, now=later + timedelta(minutes=1))
    assert third.exists()
    run(tmp_path, now=later + timedelta(hours=2))
    assert not third.exists()


@pytest.mark.parametrize('value', ['0', '-1', 'abc', '99999'])
def test_invalid_retention_setting_is_refused(monkeypatch, value):
    monkeypatch.setenv('OCR_RETENTION_DAYS', value)
    with pytest.raises(ValueError, match='OCR_RETENTION_DAYS'):
        retention.retention_days()


def test_owner_can_delete_only_own_run(client, monkeypatch, tmp_path):
    monkeypatch.setattr(ocr_route.service, 'artifact_root', tmp_path)
    foreign = run(tmp_path, owner='someone-else')
    path = '/api/v1/ocr/extractions/'
    assert client.delete(path + foreign.name).status_code == 401
    account = login(client).json()['account']['id']
    own = run(tmp_path, owner=str(account))
    assert client.delete(path + foreign.name).status_code == 404 and foreign.exists()
    assert client.delete(path + str(uuid4())).status_code == 404
    assert client.delete(path + own.name).status_code == 204 and not own.exists()


def test_upload_passes_the_signed_in_account_as_owner(client, monkeypatch):
    seen = {}

    def extract(_path, **options):
        seen.update(options)
        raise ocr_route.OcrError('stop after checking the owner')
    monkeypatch.setattr(ocr_route.service, 'extract', extract)
    account = login(client).json()['account']['id']
    response = client.post('/api/v1/ocr/extractions', files={'file': ('a.png', b'x', 'image/png')})
    assert response.status_code == 422 and seen == {'owner': str(account)}
