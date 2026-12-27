"""UC-10 history: HTTP contract with real Auth, and the service over a mocked repository.

The queries run on real PostgreSQL in tests/integration/test_history.py.
"""
from contextlib import nullcontext
from datetime import date, datetime, timezone
from unittest.mock import Mock
from uuid import uuid4

import pytest

from apps.backend.api.app import app
from apps.backend.api.routes.domains import domain_repository
from patient_record.history import HistoryService
from tests.backend.test_rbac import client, login

AT = datetime(2026, 12, 20, 3, tzinfo=timezone.utc)
URL = '/api/v1/history'


@pytest.fixture
def repo():
    repo = Mock(owner=uuid4())
    repo.domain_transaction = nullcontext
    repo._one.return_value = {'n': 0}
    repo._all.return_value = []
    app.dependency_overrides[domain_repository] = lambda: repo
    yield repo
    app.dependency_overrides.pop(domain_repository, None)


def test_filters_and_page_become_query_values(client, repo):
    login(client)
    repo._one.return_value = {'n': 41}
    response = client.get(URL, params={'kind': 'ASSESSMENT', 'q': ' Pana% ', 'start': '2026-12-01', 'end': '2026-12-20',
                                       'page': 3, 'page_size': 20})
    assert response.json() == {'items': [], 'total': 41, 'page': 3, 'page_size': 20}
    values = repo._all.call_args.args[1]
    assert values == {'owner': repo.owner, 'kind': 'ASSESSMENT', 'name': 'Pana%', 'start': date(2026, 12, 1),
                      'stop': date(2026, 12, 21), 'zone': 'Asia/Ho_Chi_Minh', 'size': 20, 'offset': 40}


def test_no_filter_returns_the_first_page(client, repo):
    login(client)
    assert client.get(URL).json() == {'items': [], 'total': 0, 'page': 1, 'page_size': 20}
    values = repo._all.call_args.args[1]
    assert (values['kind'], values['name'], values['start'], values['stop'], values['offset']) == (None, None, None, None, 0)


@pytest.mark.parametrize('params', [
    {'kind': 'DOSE'}, {'page': 0}, {'page': 10001}, {'page_size': 0}, {'page_size': 101}, {'start': '20/12/2026'},
    {'end': '9999-12-31'}, {'q': 'x' * 121}, {'start': '2026-12-02', 'end': '2026-12-01'}])
def test_invalid_filters_are_refused(client, repo, params):
    login(client)
    assert client.get(URL, params=params).status_code == 422
    repo._all.assert_not_called()


def test_medication_shows_only_patient_fields(repo):
    row = {'id': uuid4(), 'confirmed_at': AT, 'outdated': False,
           'medication_fields': {'name_raw': 'Panadol', 'strength_raw': '500 mg', 'dose_raw': None, 'evidence_text': 'source'}}
    repo._owned.return_value = {'item_id': uuid4()}
    repo._all.return_value = [row]
    [version] = HistoryService(repo).medication(row['id'])['versions']
    assert version == {'id': row['id'], 'confirmed_at': AT, 'outdated': False, 'name': 'Panadol',
                       'strength': '500 mg', 'dose': None, 'instructions': None}


@pytest.mark.parametrize('finished', [AT, None])
def test_assessment_keeps_coverage_and_limitations(repo, finished):
    check = {'execution': 'COMPLETED', 'coverage': 'PARTIAL', 'limitations': ['Synthetic'], 'scope': {}, 'pair_results': [], 'error': None}
    repo._owned.return_value = {'id': 'a', 'snapshot_id': 's', 'finished_at': finished, 'started_at': AT,
                                'execution_status': 'COMPLETED', 'check_results': {'schema': 'checks.v4', 'ddi': check}}
    repo._one.return_value = {'names': ['Panadol'], 'outdated': True, 'changed': True}
    result = HistoryService(repo).assessment('a')
    assert result['at'] == AT and result['outdated'] is True and result['profile_changed'] is True and result['names'] == ['Panadol']
    assert result['checks'] == {'ddi': {'execution': 'COMPLETED', 'coverage': 'PARTIAL', 'limitations': ['Synthetic']}}


def test_record_of_another_patient_is_denied(client, repo):
    login(client)
    def denied():
        try:
            yield repo
        except PermissionError:
            from fastapi import HTTPException
            raise HTTPException(403, 'Resource access denied') from None
    app.dependency_overrides[domain_repository] = denied
    repo._owned.side_effect = PermissionError
    for kind in ('medications', 'assessments'):
        assert client.get(f'{URL}/{kind}/{uuid4()}').status_code == 403
        assert client.get(f'{URL}/{kind}/not-an-id').status_code == 422


def test_only_a_signed_in_patient_has_access_and_nothing_can_be_written(client, repo):
    paths = [URL, f'{URL}/medications/{uuid4()}', f'{URL}/assessments/{uuid4()}']
    assert {client.get(path).status_code for path in paths} == {401}
    for account, password in [('an', 'An-hcp-2026'), ('ha', 'Ha-admin-2026')]:
        login(client, account, password)
        assert {client.get(path).status_code for path in paths} == {403}
    login(client)
    assert {client.request(method, URL).status_code for method in ('POST', 'PUT', 'DELETE')} == {405}
    repo._all.assert_not_called()
