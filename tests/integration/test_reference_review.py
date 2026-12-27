"""UC-14 reference data review on real PostgreSQL through the API; see test_schedule_proposals.py for the setup.

Needs an imported reference build. Decisions belong to the temporary reviewers and are removed with them.
"""
from concurrent.futures import ThreadPoolExecutor
import os
from types import SimpleNamespace

from fastapi.testclient import TestClient
from psycopg.rows import dict_row
import pytest

from apps.backend.api import deps
from apps.backend.api.app import app
from reference_review import service
from tests.db_cleanup import isolated_core_owner
from tests.integration.test_module2_core import postgres_repo

BASE = '/api/v1/reference-review'


@pytest.fixture
def desk(postgres_repo, monkeypatch):
    db, actor = postgres_repo.db, {}
    read = db.cursor(row_factory=dict_row).execute
    build = read('SELECT dataset_build FROM msa_ref.ddinter_mappings GROUP BY 1 ORDER BY count(*) DESC LIMIT 1').fetchone()
    if not build:
        pytest.skip('An imported reference build is required')
    build = build['dataset_build']
    medicine = read('''SELECT m.source_medication_id AS id,m.brand_name FROM msa_ref.medications m
        JOIN msa_ref.medication_ingredients c ON c.medication_id=m.id JOIN msa_ref.ddinter_mappings d ON d.component_id=c.id
        WHERE m.dataset_build=%s AND NOT EXISTS (SELECT FROM msa.dataset_review_decisions r WHERE r.source_record_id=m.source_medication_id)
        ORDER BY 1 LIMIT 1''', (build,)).fetchone()

    def session(msa_session=None):
        return {'account': {'id': str(actor['id'])}, 'contextPermissions': actor['permissions']}
    app.dependency_overrides[deps.current_session] = session
    monkeypatch.setattr(deps, 'current_session', session)
    monkeypatch.setenv('AUTH_ALLOWED_ORIGINS', 'http://127.0.0.1:5173')
    monkeypatch.setenv('CORE_DB_DSN', os.environ.get('MODULE2_APP_TEST_DSN') or os.environ['MODULE2_TEST_DSN'])
    monkeypatch.setenv('CORE_REFERENCE_BUILD', build)
    monkeypatch.setattr(service, 'account_names', lambda ids: {str(value): 'Synthetic name' for value in ids})
    client = TestClient(app, headers={'origin': 'http://127.0.0.1:5173'})

    def sign_in(user, *permissions):
        actor.update(id=user, permissions=list(permissions))
    with isolated_core_owner(db) as other:
        try:
            yield SimpleNamespace(client=client, read=read, build=build, medicine=medicine, sign_in=sign_in, reviewer=postgres_repo.owner, other=other)
        finally:
            app.dependency_overrides.clear()
            client.close()


def test_decision_updates_status_and_history_but_not_the_reference(desk):
    def reference():
        return desk.read("SELECT md5(string_agg(m::text,'' ORDER BY id)) AS h FROM msa_ref.ddinter_mappings m WHERE dataset_build=%s", (desk.build,)).fetchone()
    before, url = reference(), f"{BASE}/records/{desk.medicine['id']}"
    desk.sign_in(desk.reviewer, 'catalog.review', 'catalog.edit')
    summary = desk.client.get(BASE + '/summary').json()
    record = desk.client.get(url).json()
    assert record['subject']['decision'] is None and record['subject']['source']['locator'].startswith('medications.csv#')
    mapped = next(item for item in record['components'] if item['mapping'])

    def decide(subject, decision, expected=201):
        response = desk.client.post(url + '/decisions', json={'subject_type': subject['type'], 'subject_id': subject['id'], 'decision': decision,
            'reason': 'Đối chiếu tổng hợp', 'dataset_build': desk.build, 'seen_decision_id': subject['decision_id']})
        assert response.status_code == expected, response.text
        return response.json()
    after = decide(record['subject'], 'PROPOSE_CORRECTION')
    assert after['subject']['decision'] == 'PROPOSE_CORRECTION'
    decide(record['subject'], 'ACCEPT', 409)  # The page still shows the record before the first decision.
    assert decide(mapped['mapping']['subject'], 'REJECT')['history'][0]['decision'] == 'REJECT'
    assert decide(after['subject'], 'ACCEPT')['subject']['decision'] == 'ACCEPT'

    now = desk.client.get(BASE + '/summary').json()
    assert (now['accepted'], now['unreviewed']) == (summary['accepted'] + 1, summary['unreviewed'] - 1)
    found = desk.client.get(BASE + '/records', params={'q': desk.medicine['brand_name'], 'status': 'ACCEPT'}).json()
    assert [row['id'] for row in found['records']] == [desk.medicine['id']] and found['total'] == 1
    history = desk.client.get(BASE + '/history').json()['decisions'][:3]
    assert [row['decision'] for row in history] == ['ACCEPT', 'REJECT', 'PROPOSE_CORRECTION']
    assert {row['medication_id'] for row in history} == {desk.medicine['id']} and history[1]['ingredient'] == mapped['name']
    assert reference() == before


def test_filters_find_medicines_with_an_unmapped_ingredient(desk):
    desk.sign_in(desk.reviewer, 'catalog.review')
    everything = desk.client.get(BASE + '/records').json()
    unmapped = desk.client.get(BASE + '/records', params={'unmapped': True}).json()
    assert 0 < unmapped['total'] < everything['total'] and all(row['unmapped'] for row in unmapped['records'])
    assert len(everything['records']) == everything['page_size']
    second = desk.client.get(BASE + '/records', params={'page': 2}).json()['records']
    assert not {row['id'] for row in second} & {row['id'] for row in everything['records']}


def test_two_reviewers_cannot_decide_on_the_same_view(desk):
    url, answers = f"{BASE}/records/{desk.medicine['id']}/decisions", []
    body = {'subject_type': 'MEDICATION', 'subject_id': desk.medicine['id'], 'decision': 'ACCEPT', 'reason': 'Tổng hợp', 'dataset_build': desk.build}
    desk.sign_in(desk.reviewer, 'catalog.review', 'catalog.edit')
    with ThreadPoolExecutor(2) as pool:
        answers = sorted(response.status_code for response in pool.map(lambda _: desk.client.post(url, json=body), range(2)))
    assert answers == [201, 409]


def test_reading_permission_alone_cannot_decide(desk):
    body = {'subject_type': 'MEDICATION', 'subject_id': desk.medicine['id'], 'decision': 'ACCEPT', 'reason': 'x', 'dataset_build': desk.build}
    url = f"{BASE}/records/{desk.medicine['id']}/decisions"
    desk.sign_in(desk.other, 'catalog.review')
    assert desk.client.post(url, json=body).status_code == 403
    desk.sign_in(desk.other, 'patient.workspace')
    assert desk.client.get(BASE + '/history').status_code == 403
