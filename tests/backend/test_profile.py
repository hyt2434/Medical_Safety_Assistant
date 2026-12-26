"""UC-18 health profile: HTTP contract with real Auth, and the service over a mocked repository."""
from contextlib import nullcontext
from datetime import datetime, timezone
from unittest.mock import Mock
from uuid import uuid4

import pytest

from apps.backend.api.app import app
from apps.backend.api.routes.domains import domain_repository
from patient_record.profile import CATEGORIES, URI, ProfileService
from shared.db.errors import DomainConflict
from tests.backend.test_rbac import client, login

ITEM = {'text': 'Penicillin', 'source': 'SELF', 'uncertain': False}


def source(category='allergies', facts=None, identity=None):
    return {'id': identity or uuid4(), 'created_at': datetime(2026, 12, 27, tzinfo=timezone.utc),
            'source_locator': {'uri': URI + category},
            'source_content': {'facts': facts or [{'field': category, 'value': ITEM}]}}


def repository(*rows):
    repo = Mock(owner=uuid4())
    repo.domain_transaction = nullcontext
    repo._all.return_value = list(rows)
    repo._insert.side_effect = lambda table, **values: {**source(), **values}
    repo.project_health_fact.return_value = {'id': 'fact'}
    return repo


@pytest.fixture
def repo():
    repo = repository()
    app.dependency_overrides[domain_repository] = lambda: repo
    yield repo
    app.dependency_overrides.pop(domain_repository, None)


def body(**changes):
    return {'state': 'KNOWN', 'items': [ITEM], 'version': None, 'confirm': True, **changes}


def test_categories_without_a_source_are_not_provided():
    row = source()
    profile = ProfileService(repository(row)).get()
    assert set(profile) == set(CATEGORIES)
    assert profile['allergies'] == {'state': 'KNOWN', 'items': [ITEM], 'version': row['id'], 'updated_at': row['created_at']}
    assert profile['conditions'] == {'state': 'NOT_PROVIDED', 'items': [], 'version': None, 'updated_at': None}


@pytest.mark.parametrize('state,uncertainty', [('NONE_REPORTED', None), ('UNKNOWN', 'UNKNOWN')])
def test_none_and_unknown_are_kept_apart_and_project_no_fact(state, uncertainty):
    repo = repository()
    saved = ProfileService(repo).save('allergies', state, [], None, True)
    [fact] = repo._insert.call_args.kwargs['source_content']['facts']
    assert fact == {'field': 'allergies', 'value': {'state': state}, 'text_raw': None, 'uncertainty': uncertainty}
    assert saved['state'] == state and saved['items'] == []
    repo.project_health_fact.assert_not_called()


def test_saving_appends_a_patient_confirmed_version():
    current = source()
    repo = repository(current)
    items = [ITEM, {**ITEM, 'text': 'Tôm', 'uncertain': True}]
    ProfileService(repo).save('allergies', 'KNOWN', items, str(current['id']), True)
    values = repo._insert.call_args.kwargs
    assert values['supersedes_source_id'] == current['id'] and values['user_id'] == repo.owner
    assert values['origin'] == 'PATIENT_REPORTED' and values['verification_status'] == 'PATIENT_CONFIRMED'
    assert values['source_locator']['actor_id'] == str(repo.owner)
    assert [f['uncertainty'] for f in values['source_content']['facts']] == [None, 'UNCERTAIN']
    assert [c.args[1:] for c in repo.project_health_fact.call_args_list] == [(0, 'ALLERGY'), (1, 'ALLERGY')]


def test_medicine_use_is_also_stored_as_a_separate_record():
    repo = repository()
    item = {**ITEM, 'text': 'Aspirin', 'use_status': 'DISCONTINUED', 'start_date': '2026-01-01', 'end_date': None}
    ProfileService(repo).save('medication_use', 'KNOWN', [item], None, True)
    assert repo._insert.call_args.args == ('msa.patient_medication_uses',)
    assert repo._insert.call_args.kwargs == {'user_id': repo.owner, 'health_fact_id': 'fact',
        'medication_name_raw': 'Aspirin', 'use_status': 'DISCONTINUED', 'start_date': '2026-01-01', 'end_date': None}


@pytest.mark.parametrize('version', [None, uuid4()])
def test_stale_version_is_a_conflict_without_writes(version):
    repo = repository(source())
    with pytest.raises(DomainConflict, match='changed elsewhere'):
        ProfileService(repo).save('allergies', 'KNOWN', [ITEM], version, True)
    repo._insert.assert_not_called()


def test_first_save_with_a_version_is_a_conflict_and_confirmation_is_required():
    repo = repository()
    with pytest.raises(DomainConflict):
        ProfileService(repo).save('allergies', 'KNOWN', [ITEM], uuid4(), True)
    with pytest.raises(DomainConflict, match='confirmation'):
        ProfileService(repo).save('allergies', 'KNOWN', [ITEM], None, False)
    repo._insert.assert_not_called()


def test_patient_reads_and_saves_through_the_api(client, repo):
    login(client)
    assert client.get('/api/v1/profile').json()['allergies']['state'] == 'NOT_PROVIDED'
    response = client.put('/api/v1/profile/allergies', json=body(items=[{'text': '  Penicillin '}]))
    assert response.status_code == 200, response.text
    assert response.json()['items'] == [ITEM]


@pytest.mark.parametrize('path,changes', [
    ('allergies', {'items': []}),
    ('allergies', {'state': 'NONE_REPORTED'}),
    ('allergies', {'state': 'NOT_PROVIDED', 'items': []}),
    ('allergies', {'confirm': False}),
    ('allergies', {'items': [{'text': '   '}]}),
    ('allergies', {'items': [{'text': 'x' * 301}]}),
    ('allergies', {'items': [ITEM] * 51}),
    ('allergies', {'items': [{**ITEM, 'use_status': 'CURRENT'}]}),
    ('allergies', {'user_id': str(uuid4())}),
    ('medication_use', {}),
    ('medication_use', {'items': [{**ITEM, 'use_status': 'CURRENT', 'end_date': '2026-01-01'}]}),
    ('medication_use', {'items': [{**ITEM, 'use_status': 'UNKNOWN', 'start_date': '2026-02-01', 'end_date': '2026-01-01'}]}),
    ('unknown_category', {}),
])
def test_invalid_input_is_refused_before_saving(client, repo, path, changes):
    login(client)
    assert client.put(f'/api/v1/profile/{path}', json=body(**changes)).status_code == 422
    repo._insert.assert_not_called()


def test_only_a_signed_in_patient_has_access(client, repo):
    assert client.get('/api/v1/profile').status_code == 401
    assert client.put('/api/v1/profile/allergies', json=body()).status_code == 401
    for account, password in [('an', 'An-hcp-2026'), ('ha', 'Ha-admin-2026')]:
        assert login(client, account, password).status_code == 200
        assert client.get('/api/v1/profile').status_code == 403
        assert client.put('/api/v1/profile/allergies', json=body()).status_code == 403
    repo._insert.assert_not_called()
