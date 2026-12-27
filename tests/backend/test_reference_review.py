"""UC-14 reference data review: HTTP contract with real Auth over a mocked repository.

Queries, the reviewer guard and stale decisions run on real PostgreSQL in tests/integration/test_reference_review.py.
"""
from contextlib import nullcontext
from datetime import datetime, timezone
from unittest.mock import Mock
from uuid import uuid4

import pytest

from apps.backend.api.app import app
from apps.backend.api.routes.domains import account_repository
from reference_review import service
from shared.db.errors import DomainConflict
from tests.backend.test_rbac import client, login

BASE, BUILD = '/api/v1/reference-review', 'a' * 64
RECORD, DECIDE = BASE + '/records/PC_1', BASE + '/records/PC_1/decisions'
AT = datetime(2026, 12, 27, 3, tzinfo=timezone.utc)
BODY = {'subject_type': 'MEDICATION', 'subject_id': 'PC_1', 'decision': 'ACCEPT', 'reason': 'Khớp nguồn', 'dataset_build': BUILD}


def locator(csv, record_id):
    return {'csv': csv, 'source_id': record_id, 'source_ref': {'record_sha256': 'b' * 64}}


def decision(**changes):
    return {'id': uuid4(), 'subject_type': 'MEDICATION', 'source_record_id': 'PC_1', 'decision': 'REJECT', 'reason': 'Sai',
            'decided_at': AT, 'reviewer_user_id': uuid4(), 'dataset_build': BUILD, **changes}


@pytest.fixture
def repo(monkeypatch):
    repo = Mock(owner=uuid4(), permissions=('catalog.review', 'catalog.edit'), decisions=[])
    repo.domain_transaction = nullcontext
    repo._one.return_value = {'id': uuid4(), 'brand_name': 'Synthetic', 'dosage_form': 'Viên', 'route': None, 'manufacturer': 'M',
                              'registration': 'VD-1', 'source_locator': locator('medications.csv', 'PC_1'), 'n': 1}
    components = [{'source_component_id': 'CC_1', 'ingredient_name_raw': 'A', 'ingredient_text_raw': 'A 5mg',
                   'source_locator': locator('medication_ingredients.csv', 'CC_1'), 'source_mapping_id': 'DD_1', 'target_id': 'DDInter1',
                   'mapping_locator': locator('ddinter_mappings.csv', 'DD_1'), 'target_name': 'A'},
                  {'source_component_id': 'CC_2', 'ingredient_name_raw': 'B', 'ingredient_text_raw': 'B', 'target_id': None,
                   'source_locator': locator('medication_ingredients.csv', 'CC_2'), 'source_mapping_id': None,
                   'mapping_locator': None, 'target_name': None}]
    repo._all.side_effect = lambda query, params=(): components if 'c.ingredient_text_raw' in query else repo.decisions
    monkeypatch.setattr(service, 'account_names', lambda ids: {str(value): 'Synthetic name' for value in ids})
    monkeypatch.setenv('CORE_REFERENCE_BUILD', BUILD)
    app.dependency_overrides[account_repository] = lambda: repo
    yield repo
    app.dependency_overrides.pop(account_repository, None)


def reviewer(client):
    login(client, 'huy', 'Huy-review-2026')


def test_record_shows_ingredients_mapping_source_and_latest_status(client, repo):
    reviewer(client)
    repo.decisions = [decision(), decision(decision='ACCEPT'), decision(decision='ACCEPT', source_record_id='CC_1', subject_type='COMPONENT', dataset_build='c' * 64)]
    body = client.get(RECORD).json()
    assert body['subject'] | {'decision_id': None} == {'type': 'MEDICATION', 'id': 'PC_1', 'decision': 'REJECT', 'decision_id': None,
        'source': {'locator': 'medications.csv#PC_1', 'sha256': 'b' * 64}}
    first, second = body['components']
    assert first['mapping']['target_id'] == 'DDInter1' and second['mapping'] is None
    assert first['subject']['decision'] is None, 'a decision on another build is history, not a status'
    assert [row['current_build'] for row in body['history']] == [True, True, False]


@pytest.mark.parametrize('kind,record_id', [('MEDICATION', 'PC_1'), ('COMPONENT', 'CC_2'), ('DDINTER_MAPPING', 'DD_1')])
def test_decision_stores_the_reviewer_reason_and_source(client, repo, kind, record_id):
    reviewer(client)
    response = client.post(DECIDE, json={**BODY, 'subject_type': kind, 'subject_id': record_id, 'reason': ' Khớp nguồn '})
    assert response.status_code == 201, response.text
    saved = repo._insert.call_args.kwargs
    assert (saved['subject_type'], saved['source_record_id'], saved['reason']) == (kind, record_id, 'Khớp nguồn')
    assert saved['reviewer_user_id'] == repo.owner and saved['dataset_build'] == BUILD
    assert saved['evidence']['sources'][0]['locator'].endswith('#' + record_id)


@pytest.mark.parametrize('change', [{'reason': ' '}, {'reason': 'x' * 2001}, {'decision': 'APPROVED'}, {'subject_type': 'PRIORITY'},
    {'dataset_build': 'short'}, {'seen_decision_id': 'x'}, {'reviewer_user_id': str(uuid4())}, {'evidence': {}}])
def test_invalid_decision_stores_nothing(client, repo, change):
    reviewer(client)
    assert client.post(DECIDE, json={**BODY, **change}).status_code == 422
    repo._insert.assert_not_called()


@pytest.mark.parametrize('change,existing', [({'dataset_build': 'd' * 64}, False), ({'subject_id': 'PC_2'}, False),
    ({'subject_type': 'COMPONENT', 'subject_id': 'CC_9'}, False), ({}, True), ({'seen_decision_id': str(uuid4())}, True),
    ({'seen_decision_id': str(uuid4())}, False)])
def test_a_changed_record_must_be_reloaded(repo, change, existing):
    repo.decisions = [decision()] if existing else []
    with pytest.raises(DomainConflict):
        service.ReferenceReviewService(repo, BUILD).decide('PC_1', **{**BODY, **change})
    repo._insert.assert_not_called()


def test_a_later_decision_replaces_the_one_that_was_seen(client, repo):
    reviewer(client)
    repo.decisions = [decision()]
    assert client.post(DECIDE, json={**BODY, 'seen_decision_id': str(repo.decisions[0]['id'])}).status_code == 201


def test_unknown_record_and_missing_build(client, repo, monkeypatch):
    reviewer(client)
    repo._one.return_value = None
    assert client.get(RECORD).status_code == 404 and client.post(DECIDE, json=BODY).status_code == 404
    monkeypatch.delenv('CORE_REFERENCE_BUILD')
    assert client.get(RECORD).status_code == 503


@pytest.mark.parametrize('query', ['?page=0', '?page=10001', '?status=NEW', '?q=' + 'x' * 121])
def test_invalid_filters_are_rejected(client, repo, query):
    reviewer(client)
    assert client.get(BASE + '/records' + query).status_code == 422


def test_search_text_is_matched_literally(client, repo):
    reviewer(client)
    repo._one.return_value = {'n': 0}
    assert client.get(BASE + '/records', params={'q': '100%_', 'status': 'ACCEPT', 'unmapped': True}).json()['records'] == []
    assert '%100\\%\\_%' in repo._one.call_args.args[1]


PATHS = [('GET', BASE + '/summary'), ('GET', BASE + '/records'), ('GET', RECORD), ('POST', DECIDE), ('GET', BASE + '/history')]


@pytest.mark.parametrize('name,password', [('mai', 'Mai-patient-2026'), ('an', 'An-hcp-2026'), ('khoa', 'Khoa-support-2026'), ('ha', 'Ha-admin-2026')])
def test_other_roles_and_signed_out_users_are_denied(client, repo, name, password):
    for method, path in PATHS:
        assert client.request(method, path, json=BODY if method == 'POST' else None).status_code == 401, path
    login(client, name, password)
    for method, path in PATHS:
        assert client.request(method, path, json=BODY if method == 'POST' else None).status_code == 403, path
    repo._insert.assert_not_called()
