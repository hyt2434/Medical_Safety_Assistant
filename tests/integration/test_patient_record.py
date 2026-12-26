"""Patient-owned records on real PostgreSQL through the API.

Requires an existing marked MODULE2_TEST_DSN with the current migrations. Set
MODULE2_APP_TEST_DSN as well to run the API as the restricted application role.
"""
import os

from fastapi.testclient import TestClient
import pytest

from apps.backend.api import deps
from apps.backend.api.app import app
from tests.db_cleanup import isolated_core_owner
from tests.integration.test_module2_core import postgres_repo


@pytest.fixture
def api(postgres_repo, monkeypatch):
    """A client signed in as `actor`; `other` is a second patient."""
    core = postgres_repo
    actor = {'id': core.owner}

    def session(msa_session=None):
        return {'account': {'id': str(actor['id'])}, 'contextPermissions': ['patient.workspace']}
    with isolated_core_owner(core.db) as other:
        app.dependency_overrides[deps.current_session] = session
        monkeypatch.setattr(deps, 'current_session', session)
        monkeypatch.setenv('AUTH_ALLOWED_ORIGINS', 'http://127.0.0.1:5173')
        monkeypatch.setenv('CORE_DB_DSN', os.environ.get('MODULE2_APP_TEST_DSN') or os.environ['MODULE2_TEST_DSN'])
        client = TestClient(app, headers={'origin': 'http://127.0.0.1:5173'})
        try:
            yield client, actor, other, core
        finally:
            app.dependency_overrides.clear()
            client.close()


def test_profile_versions_are_retained_and_private(api):
    client, actor, other, core = api
    url = '/api/v1/profile/'

    def save(category, version=None, **content):
        return client.put(url + category, json={'version': version, 'confirm': True, **content})
    first = save('allergies', state='KNOWN', items=[{'text': 'Penicillin'}, {'text': 'Tôm', 'uncertain': True}])
    assert first.status_code == 200, first.text
    first = first.json()
    assert save('allergies', state='UNKNOWN', items=[]).status_code == 409
    second = save('allergies', first['version'], state='NONE_REPORTED', items=[]).json()
    uses = save('medication_use', state='KNOWN', items=[
        {'text': 'Aspirin', 'use_status': 'DISCONTINUED', 'start_date': '2026-01-01', 'end_date': '2026-02-01', 'source': 'DOCUMENT'}])
    assert uses.status_code == 200, uses.text
    profile = client.get('/api/v1/profile').json()
    assert profile['allergies'] == second and second['state'] == 'NONE_REPORTED'
    assert profile['medication_use']['items'][0]['end_date'] == '2026-02-01'
    assert profile['conditions']['state'] == 'NOT_PROVIDED'
    rows = core._all('SELECT text_raw,uncertainty_raw FROM msa.patient_health_facts WHERE user_id=%s AND fact_type=%s ORDER BY source_fact_index',
                     (core.owner, 'ALLERGY'))
    assert [tuple(row.values()) for row in rows] == [('Penicillin', None), ('Tôm', 'UNCERTAIN')]
    use = core._one('SELECT medication_name_raw,use_status FROM msa.patient_medication_uses WHERE user_id=%s', (core.owner,))
    assert use == {'medication_name_raw': 'Aspirin', 'use_status': 'DISCONTINUED'}
    actor['id'] = other
    assert {record['state'] for record in client.get('/api/v1/profile').json().values()} == {'NOT_PROVIDED'}
    assert save('allergies', second['version'], state='UNKNOWN', items=[]).status_code == 409
