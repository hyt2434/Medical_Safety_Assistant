"""UC-12 health summary on real PostgreSQL through the API; see test_schedule_proposals.py for the setup."""
from uuid import uuid4

from tests.integration.test_module2_core import postgres_repo
from tests.integration.test_patient_record import api
from tests.integration.test_schedule_proposals import care

URL = '/api/v1/summaries'


def confirm(client, draft, **changes):
    return client.post(URL + '/confirm', json={**{key: draft[key] for key in ('workflow_id', 'draft_revision', 'digest')},
                                               'request_key': str(uuid4()), 'confirm': True, **changes})


def lines(content, key):
    return next(section['lines'] for section in content['sections'] if section['key'] == key)


def test_draft_confirm_and_new_version(care):
    client, ok = care.client, care.ok
    draft = ok(client.post(URL + '/draft'))
    assert draft['gaps'] == ['Dị ứng: chưa khai báo', 'Bệnh nền: chưa khai báo']
    assert lines(draft, 'medications')[0].startswith('Synthetic medication, one tablet (xác nhận ')
    assert lines(draft, 'safety')[1:] == ['Chưa thấy cảnh báo, điều này không có nghĩa là an toàn']
    assert ok(client.get(URL)) == {'latest': None, 'outdated': False, 'versions': []}, 'a draft is not a saved summary'

    ok(client.put('/api/v1/profile/allergies', json={'state': 'KNOWN', 'items': [{'text': 'Penicillin'}], 'version': None, 'confirm': True}))
    assert confirm(client, draft).status_code == 409, 'records changed after the draft'
    second = ok(client.post(URL + '/draft'))
    assert second['workflow_id'] == draft['workflow_id'] and second['draft_revision'] > draft['draft_revision']
    assert confirm(client, {**second, 'digest': draft['digest']}).status_code == 409
    key = str(uuid4())
    first = ok(confirm(client, second, request_key=key), 201)
    assert ok(confirm(client, second, request_key=key), 201) == first
    assert first['version'] == 1 and lines(first, 'profile')[0] == 'Dị ứng: Penicillin (tự khai)'
    assert ok(client.get(URL)) == {'latest': first, 'outdated': False,
                                   'versions': [{key: first[key] for key in ('id', 'version', 'confirmed_at')}]}

    ok(client.put('/api/v1/profile/conditions', json={'state': 'NONE_REPORTED', 'items': [], 'version': None, 'confirm': True}))
    assert ok(client.get(URL))['outdated'] is True
    latest = ok(confirm(client, ok(client.post(URL + '/draft'))), 201)
    assert latest['version'] == 2 and latest['gaps'] == []
    assert [row['version'] for row in ok(client.get(URL))['versions']] == [2, 1]
    assert ok(client.get(f"{URL}/{first['id']}")) == first, 'the earlier version is unchanged'
    conversations = care.core._all("SELECT DISTINCT conversation_id FROM msa.workflow_instances WHERE user_id=%s AND workflow_type='PATIENT_SUMMARY'",
                                   (care.core.owner,))
    assert len(conversations) == 1

    care.actor['id'] = care.hcp
    assert client.get(f"{URL}/{first['id']}").status_code == 403
    assert confirm(client, second).status_code == 403
    assert ok(client.get(URL))['latest'] is None


def test_changed_medicine_is_shown_as_waiting_and_unchecked(care):
    core = care.core
    old = core._owned('medication_entry_versions', care.entry['id'])
    revised = core.correct_entry(old['id'], {**old['medication_fields'], 'strength_raw': '5 mg'})
    care.ok(care.client.put('/api/v1/profile/allergies', json={'state': 'UNKNOWN', 'items': [], 'version': None, 'confirm': True}))
    draft = care.ok(care.client.post(URL + '/draft'))
    assert lines(draft, 'medications') == ['Chưa có thuốc đã xác nhận', '1 thuốc đang chờ xác nhận, chưa đưa vào bản này']
    assert 'Danh sách thuốc đã thay đổi sau lần kiểm tra này' in lines(draft, 'safety')
    core.confirm_entry(revised['id'], revised['content_digest'], uuid4(), explicit_confirmation=True)
    draft = care.ok(care.client.post(URL + '/draft'))
    assert lines(draft, 'medications')[0].startswith('Synthetic medication 5 mg')


def test_patient_without_records_gets_no_draft(api):
    client, actor, other, core = api
    response = client.post(URL + '/draft')
    assert response.status_code == 409 and response.json()['error']['code'] == 'NO_SUMMARY_DATA'
    assert core._one("SELECT count(*) AS n FROM msa.workflow_instances WHERE user_id=%s AND workflow_type='PATIENT_SUMMARY'", (core.owner,))['n'] == 0
