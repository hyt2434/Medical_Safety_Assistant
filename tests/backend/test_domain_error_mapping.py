"""Stale or conflicting record states are 409 on domain routes; programming errors stay 500 (BUG-5)."""
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

from fastapi import HTTPException
import psycopg
import pytest

from apps.backend.api.routes import domains
from shared.db.repository import CoreRepository


def status_of(monkeypatch, error):
    """The HTTP status the shared dependency gives to an error raised by a route."""
    owner = uuid4()
    monkeypatch.setattr(domains, 'core_owner', lambda _id: owner)
    monkeypatch.setattr(domains, 'core_database_dsn', lambda: 'unit-test')
    connection = MagicMock(autocommit=True)
    connection.__enter__.return_value = connection
    monkeypatch.setattr(psycopg, 'connect', lambda *a, **k: connection)
    session = {'account': {'id': 'x'}, 'contextPermissions': ['patient.workspace']}
    dependency = domains.domain_repository(session)
    next(dependency)
    with pytest.raises(HTTPException) as caught:
        dependency.throw(error)
    return caught.value.status_code


def core(**methods):
    repo = CoreRepository(SimpleNamespace(autocommit=True), authenticated_owner=uuid4())
    repo.transaction = nullcontext
    for name, value in methods.items():
        setattr(repo, name, value)
    return repo


def conflict(action):
    with pytest.raises(ValueError) as caught:
        action()
    return caught.value


def test_core_state_conflicts_are_409(monkeypatch):
    workflow = {'revision': 2, 'workflow_type': 'PATIENT_SUMMARY', 'context': {}}
    repo = core(_owned=lambda *a, **k: workflow)
    errors = [
        conflict(lambda: repo.transition_workflow(uuid4(), 'COLLECTING', expected_revision=1)),
        conflict(lambda: repo.transition_workflow(uuid4(), 'COMPLETED', expected_revision=2)),
        conflict(lambda: repo.confirm_entry(uuid4(), 'digest', uuid4(), explicit_confirmation=False)),
    ]
    assert [status_of(monkeypatch, error) for error in errors] == [409, 409, 409]


def test_unexpected_value_error_stays_500(monkeypatch):
    assert status_of(monkeypatch, ValueError('bug')) == 500
