"""UC-10 history on real PostgreSQL through the API; see test_schedule_proposals.py for the setup."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

from tests.integration.test_module2_core import postgres_repo
from tests.integration.test_schedule_proposals import care

URL = '/api/v1/history'


def test_history_lists_filters_pages_and_marks_outdated_results(care):
    listed = lambda **params: care.ok(care.client.get(URL, params=params))
    before = listed()
    assert [item['kind'] for item in before['items']] == ['ASSESSMENT', 'MEDICATION'] and before['total'] == 2
    assert not any(item['outdated'] for item in before['items'])
    assessment, medication = before['items']
    assert assessment['names'] == medication['names'] == ['Synthetic medication']
    assert assessment['finding_count'] == 0 and assessment['severity'] is None and assessment['coverage'] == 'NOT_APPLICABLE'

    case = care.ok(care.propose(times=['21:00']), 201)
    waiting = care.ok(care.client.get(f"{URL}/assessments/{assessment['id']}"))
    assert [(r['status'], r['decision']) for r in waiting['reviews']] == [('OPEN', None)]
    care.decide(case, 'REJECTED')
    [review] = listed(kind='REVIEW')['items']
    assert (review['status'], review['notes'], review['names']) == ('REJECTED', 'Synthetic review', ['Synthetic medication'])
    assert review['assessment_id'] == assessment['id']
    detail = care.ok(care.client.get(f"{URL}/assessments/{assessment['id']}"))
    assert detail['findings'] == [] and detail['reviews'][0]['decision'] == 'REJECTED'
    assert set(detail['checks']) == {'ddi', 'duplicate_ingredient'}

    assert listed(q='SYNTHETIC')['total'] == 3 and listed(q='%')['total'] == 0
    today = datetime.now(ZoneInfo('Asia/Ho_Chi_Minh')).date()
    assert listed(start=today - timedelta(days=1), end=today)['total'] == 3
    assert listed(end=today - timedelta(days=2))['total'] == 0 and listed(start=today + timedelta(days=1))['total'] == 0
    pages = [listed(page=page, page_size=2) for page in (1, 2, 3)]
    assert [len(page['items']) for page in pages] == [2, 1, 0] and {page['total'] for page in pages} == {3}
    assert len({item['id'] for page in pages for item in page['items']}) == 3

    core = care.core
    old = core._owned('medication_entry_versions', care.entry['id'])
    revised = core.correct_entry(old['id'], {**old['medication_fields'], 'strength_raw': '5 mg'})
    assert all(item['outdated'] for item in listed()['items'])
    assert listed(kind='MEDICATION')['total'] == 1, 'an unconfirmed version is not history'
    core.confirm_entry(revised['id'], revised['content_digest'], uuid4(), explicit_confirmation=True)
    versions = care.ok(care.client.get(f"{URL}/medications/{old['id']}"))['versions']
    assert [(v['strength'], v['outdated']) for v in versions] == [('5 mg', False), (None, True)]


def test_findings_are_ordered_by_severity_and_private(care):
    core = care.core
    snapshot = core.create_snapshot([(care.entry['id'], None)], data_context='SYNTHETIC_TEST')
    attempt = core.start_assessment(snapshot['id'], {'ddinter': {'synthetic': True}, 'engine_config': {}, 'limitations': ['Synthetic']})
    evidence = {'schema': 'finding-evidence.v4', 'rule_id': 'synthetic', 'rule_version': '1', 'sources': [], 'component_refs': [], 'limitations': []}
    for key, kind in (('a', 'UNRESOLVED'), ('b', 'COVERAGE_LIMITATION')):
        core.record_finding(attempt['id'], key, kind, 'UNKNOWN', 'Synthetic ' + key, evidence, [care.entry['id']] if key == 'a' else [])
    [running] = care.ok(care.client.get(URL, params={'kind': 'ASSESSMENT', 'page_size': 1}))['items']
    assert (running['id'], running['status'], running['finding_count'], running['severity']) == (str(attempt['id']), 'RUNNING', 2, 'UNKNOWN')
    detail = care.ok(care.client.get(f"{URL}/assessments/{attempt['id']}"))
    assert [(f['finding_type'], f['names']) for f in detail['findings']] == [('UNRESOLVED', ['Synthetic medication']), ('COVERAGE_LIMITATION', [])]
    care.actor['id'] = care.hcp
    assert care.ok(care.client.get(URL))['total'] == 0
    assert care.client.get(f"{URL}/assessments/{attempt['id']}").status_code == 403
    assert care.client.get(f"{URL}/medications/{care.entry['id']}").status_code == 403


def test_a_health_profile_change_marks_the_earlier_results(care):
    def save(category, state, *items, version=None):
        return care.ok(care.client.put(f'/api/v1/profile/{category}', json={
            'state': state, 'items': [{'text': text} for text in items], 'version': version, 'confirm': True}))
    def marked():
        return {item['id']: item['profile_changed'] for item in care.ok(care.client.get(URL, params={'kind': 'ASSESSMENT'}))['items']}
    def check():
        snapshot = care.core.create_snapshot([(care.entry['id'], None)], data_context='SYNTHETIC_TEST')
        knowledge = {'ddinter': {'synthetic': True}, 'engine_config': {}, 'limitations': ['Synthetic']}
        return str(care.core.start_assessment(snapshot['id'], knowledge)['id'])
    [first] = marked()
    assert marked() == {first: False}
    allergies = save('allergies', 'KNOWN', 'Penicillin')
    assert marked() == {first: True}
    assert care.ok(care.client.get(f'{URL}/assessments/{first}'))['profile_changed'] is True
    second = check()
    assert marked() == {first: True, second: False}, 'a later check already follows the change'
    allergies = save('allergies', 'KNOWN', 'Penicillin', version=allergies['version'])
    assert marked() == {first: True, second: False}, 'the same content is not a change'
    save('allergies', 'NONE_REPORTED', version=allergies['version'])
    assert marked() == {first: True, second: True}
    assert not any(item['profile_changed'] for item in care.ok(care.client.get(URL, params={'kind': 'MEDICATION'}))['items'])
