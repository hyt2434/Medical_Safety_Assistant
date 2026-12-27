"""PA5 system scenarios, groups 8 and 9: accounts, permissions, sessions; invalid and unusual recordings."""
import base64
import io
import math
import random
import struct
import uuid
import wave
from pathlib import Path

import pytest

from .conftest import client, confirm, create_schedule, entry_ids, intake, provider_id, start_workflow, add_manual
from .pa5_support import listed, tell

pytestmark = pytest.mark.usefixtures('live_app')
VOICE = Path(__file__).resolve().parents[2] / 'data/samples/voice'


# ---------- group 8: accounts, permissions, sessions ----------

PATIENT, HCP, SUPPORT, REVIEWER, ADMIN = 'patient', 'hcp', 'support', 'reviewer', 'admin'
AREAS = {  # path -> the only demo roles that may read it
    '/api/v1/reminders/schedules': {PATIENT}, '/api/v1/hcp/cases/mine': {PATIENT}, '/api/v1/history': {PATIENT},
    '/api/v1/cabinet': {PATIENT}, '/api/v1/profile': {PATIENT}, '/api/v1/summary-shares': {PATIENT},
    '/api/v1/hcp/cases': {HCP}, '/api/v1/hcp/patients': {HCP}, '/api/v1/support/queue': {SUPPORT}, '/api/v1/support/assignments': {ADMIN},
    '/api/v1/reference-review/records': {REVIEWER}, '/api/admin/accounts': {ADMIN}, '/api/admin/audit': {ADMIN},
}


@pytest.fixture(scope='session')
def routes():
    """Only paths that exist in the published API description are checked, so a renamed path cannot pass as "refused"."""
    import httpx
    from .conftest import API
    response = httpx.get(API + '/openapi.json', timeout=30)
    return set(response.json()['paths']) if response.status_code == 200 else None


@pytest.mark.parametrize('path', AREAS)
def test_sc8_each_area_is_open_only_to_its_roles(login, routes, path):
    """UC-02: every role is tried on every area; the others get 403 and a visitor without a session gets 401."""
    assert routes is None or path in routes, f'{path} is not in the API'
    allowed = {role for role in (PATIENT, HCP, SUPPORT, REVIEWER, ADMIN) if login(role).get(path).status_code == 200}
    refused = {login(role).get(path).status_code for role in {PATIENT, HCP, SUPPORT, REVIEWER, ADMIN} - allowed}
    assert allowed == AREAS[path] and refused <= {403}
    with client() as visitor:
        assert visitor.get(path).status_code == 401


def new_account(admin, role='patient'):
    email = f'sc8.{uuid.uuid4().hex[:10]}@example.com'
    r = admin.post('/api/admin/accounts', json={'email': email, 'fullName': 'Người Dùng Thử', 'roleCode': role})
    assert r.status_code == 201, r.text
    return r.json()['id'], email, r.json()['temporaryPassword']


def sign_in(email, password):
    c = client()
    r = c.post('/api/auth/login', json={'email': email, 'password': password})
    c.me = r.json() if r.status_code == 200 else None
    return c, r.status_code


def test_sc8_password_change_ends_other_sessions(admin):
    """UC-01: after a password change the old password and a second open session stop working."""
    _, email, password = new_account(admin)
    (first, _), (second, _) = sign_in(email, password), sign_in(email, password)
    assert second.get('/api/auth/me').status_code == 200
    changed = first.post('/api/auth/password', json={'currentPassword': password, 'newPassword': 'Mat-khau-moi-2026'})
    assert changed.status_code == 200, changed.text
    assert second.get('/api/auth/me').status_code == 401 and first.get('/api/auth/me').status_code == 200
    assert sign_in(email, password)[1] == 401 and sign_in(email, 'Mat-khau-moi-2026')[1] == 200


def test_sc8_locked_account_loses_its_open_session(admin):
    """UC-15: locking an account ends its session at once and refuses sign-in; unlocking restores sign-in."""
    identity, email, password = new_account(admin)
    c, _ = sign_in(email, password)
    lock = lambda value: admin.put(f'/api/admin/accounts/{identity}/lock', json={'locked': value})
    assert lock(True).status_code == 200, lock(True).text
    assert c.get('/api/auth/me').status_code in (401, 403) and c.post('/api/v1/intake/workflows').status_code in (401, 403)
    assert sign_in(email, password)[1] in (401, 403)
    assert lock(False).status_code == 200 and sign_in(email, password)[1] == 200


def test_sc8_expired_session_is_refused_and_a_new_sign_in_works(admin):
    """UC-01: a session past its end time is refused (the end time is moved in the isolated test database)."""
    import os
    if not os.environ.get('PA5_TEST_DSN'):
        pytest.skip('PA5_TEST_DSN not set: moving a session end time needs the isolated database')
    import psycopg
    identity, email, password = new_account(admin)
    c, _ = sign_in(email, password)
    wf = start_workflow(c)
    with psycopg.connect(os.environ['PA5_TEST_DSN'], autocommit=True) as db:
        moved = db.execute("UPDATE public.auth_sessions SET expires_at = now() - interval '1 minute' WHERE user_id = %s", (identity,)).rowcount
    assert moved == 1
    assert c.get('/api/auth/me').status_code == 401
    assert c.get(f"/api/v1/intake/workflows/{wf['workflow_id']}").status_code == 401
    again, status = sign_in(email, password)
    assert status == 200 and again.get(f"/api/v1/intake/workflows/{wf['workflow_id']}").json()['workflow_id'] == wf['workflow_id']


def test_sc8_records_of_another_patient_do_not_exist(admin, patient):
    """UC-03/UC-06/UC-08: a second patient is refused another patient's conversation, history and schedule."""
    _, email, password = new_account(admin)
    other, _ = sign_in(email, password)
    start_workflow(other)  # an ordinary patient with records of their own
    wf = intake(patient, ['Fremedol 500'], do_assess=False)
    schedule = create_schedule(patient, entry_ids(wf)['Fremedol 500'], ['08:00', '20:00'])
    assert schedule.status_code == 201, schedule.text
    assert other.get(f"/api/v1/intake/workflows/{wf['workflow_id']}").status_code == 404
    assert other.get(f"/api/v1/intake/workflows/{wf['workflow_id']}/details").status_code == 404
    assert other.get(f"/api/v1/history/medications/{entry_ids(wf)['Fremedol 500']}").status_code in (403, 404)
    assert other.put(f"/api/v1/reminders/schedules/{schedule.json()['id']}/reminder", json={'enabled': True}).status_code in (403, 404, 409)
    assert create_schedule(other, entry_ids(wf)['Fremedol 500'], ['08:00']).status_code in (403, 404, 409)
    assert other.post('/api/v1/intake/messages', json={'workflow_id': wf['workflow_id'], 'revision': wf['revision'], 'text': 'xác nhận'}).status_code == 404
    assert 'Fremedol' not in str(other.get('/api/v1/history').json()) + str(other.get('/api/v1/reminders/schedules').json())


def test_sc8_request_reaches_only_the_chosen_hcp(login, admin, patient, hcp):
    """UC-10/UC-11: a second HCP neither sees nor answers the request; the chosen one answers once; the patient reads it."""
    _, email, password = new_account(admin, 'hcp')
    colleague, _ = sign_in(email, password)
    done = intake(patient, ['Hatacil 500', 'DOMESIM 20 mg'])
    sent = patient.post('/api/v1/hcp/cases', json={'kind': 'SAFETY', 'assessment_id': done['assessment_id'],
                                                 'hcp_id': provider_id(patient, hcp), 'consent': True})
    assert sent.status_code == 201, sent.text
    url = f"/api/v1/hcp/cases/{sent.json()['id']}"
    review = {'decision': 'APPROVED', 'notes': 'Đã xem.'}
    assert colleague.get(url).status_code in (403, 404) and colleague.post(url + '/review', json=review).status_code in (403, 404)
    assert sent.json()['id'] not in str(colleague.get('/api/v1/hcp/cases').json())
    assert patient.post(url + '/review', json=review).status_code == 403
    answered = hcp.post(url + '/review', json={'decision': 'CHANGES_REQUESTED', 'notes': 'Bạn dùng thuốc này từ khi nào?'})
    assert answered.status_code == 201, answered.text
    assert 'từ khi nào' in str(patient.get(url).json())
    assert hcp.post(url + '/review', json=review).status_code == 409, 'one outcome per request'


def test_sc8_support_ticket_stays_between_requester_and_assignee(login, admin, patient):
    """UC-14: another patient gets 404, an unassigned staff member cannot answer, assignment opens it, closing ends it."""
    _, email, password = new_account(admin)
    other, _ = sign_in(email, password)
    support = login('support')
    created = patient.post('/api/v1/support/tickets', json={'subject': 'Không mở được lịch', 'description': 'Trang lịch báo lỗi.'})
    assert created.status_code == 201, created.text
    url = f"/api/v1/support/tickets/{created.json()['id']}"
    answer = {'text': 'Bạn thử tải lại trang nhé.', 'status': 'AWAITING_USER'}
    assert other.get(url).status_code in (403, 404) and other.post(url + '/messages', json={'text': 'x'}).status_code in (403, 404)
    assert support.post(url + '/messages', json=answer).status_code in (403, 404), 'not assigned yet'
    assign = {'staff_id': support.me['account']['id']}
    assert patient.put(url + '/assignee', json=assign).status_code == 403 and support.put(url + '/assignee', json=assign).status_code == 403
    assert admin.put(url + '/assignee', json={'staff_id': patient.me['account']['id']}).status_code in (404, 409, 422), 'a patient is not staff'
    assert admin.put(url + '/assignee', json=assign).status_code == 200
    replied = support.post(url + '/messages', json=answer)
    assert replied.status_code == 201, replied.text
    assert patient.get(url).json()['status'] == 'AWAITING_USER' and 'tải lại trang' in str(patient.get(url).json())
    closed = patient.post(url + '/close')
    assert closed.status_code == 200 and patient.get(url).json()['status'] == 'CLOSED'
    assert patient.post(url + '/messages', json={'text': 'Vẫn lỗi'}).status_code == 409


# ---------- group 9: recordings ----------

def wav(seconds, sample=lambda t: 0.0, rate=16000):
    buffer = io.BytesIO()
    with wave.open(buffer, 'wb') as out:
        out.setnchannels(1); out.setsampwidth(2); out.setframerate(rate)
        out.writeframes(b''.join(struct.pack('<h', int(max(-1, min(1, sample(n / rate))) * 32000)) for n in range(int(seconds * rate))))
    return buffer.getvalue()


def speak(c, payload, wf=None, language='vi-VN'):
    wf = wf or start_workflow(c)
    payload = payload if isinstance(payload, str) else base64.b64encode(payload).decode()
    return c.post('/api/v1/intake/voice', json={'workflow_id': wf['workflow_id'], 'revision': wf['revision'], 'audio_payload': payload, 'language': language})


SPEECH = (VOICE / 'panadol_vi_tts.wav').read_bytes()
BAD = {
    'not-audio': (b'this is not audio', 'INVALID_AUDIO'), 'empty': ('', 'INVALID_AUDIO'), 'bad-base64': ('%%%not-base64%%%', 'INVALID_AUDIO'),
    'header-only': (SPEECH[:44], None), 'damaged-webm': (b'\x1aE\xdf\xa3' + b'\x00\x9f' * 300, 'INVALID_AUDIO'),
    'silence': (wav(2), 'NO_SPEECH_DETECTED'), 'too-long': (wav(31, lambda t: 0.2 * math.sin(2 * math.pi * 220 * t)), 'AUDIO_TOO_LONG'),
    'over-15-mb': (b'\0' * (15 * 1024 * 1024 + 1), 'INVALID_AUDIO'),
}


@pytest.mark.parametrize('name', BAD)
def test_sc9_unusable_recording_gives_a_reason_and_no_text(patient, name):
    """UC-03: a damaged, empty, silent, too long or too large recording gives an error code, no draft and a retry."""
    payload, code = BAD[name]
    r = speak(patient, payload)
    assert r.status_code == 200, r.text
    assert r.json()['draft'] is None and r.json()['retry_allowed'] is True and r.json()['error_code']
    assert code is None or r.json()['error_code'] == code


@pytest.mark.parametrize('kind', ['tone', 'noise'])
def test_sc9_sound_without_speech_never_becomes_a_medicine(patient, kind):
    """UC-03 (real Whisper): a tone or noise may give an error or a draft to review, but nothing enters the list."""
    noise = random.Random(5)
    sound = (lambda t: 0.3 * math.sin(2 * math.pi * 440 * t)) if kind == 'tone' else (lambda t: noise.uniform(-0.2, 0.2))
    wf = start_workflow(patient)
    assert speak(patient, wav(3, sound), wf).status_code == 200
    assert patient.get(f"/api/v1/intake/workflows/{wf['workflow_id']}").json()['entries'] == []


@pytest.mark.parametrize('cut', ['data-uri', 'cut-in-half'])
def test_sc9_browser_format_and_interrupted_recording(patient, cut):
    """UC-03 (real Whisper): the browser's data URI is accepted; half a recording gives a draft that must be reviewed."""
    payload = 'data:audio/wav;base64,' + base64.b64encode(SPEECH).decode() if cut == 'data-uri' else SPEECH[:len(SPEECH) // 2]
    r = speak(patient, payload)
    assert r.status_code == 200, r.text
    assert r.json()['draft'] or r.json()['error_code'] == 'NO_SPEECH_DETECTED'
    assert patient.get(f"/api/v1/intake/workflows/{r.json()['workflow_id']}").json()['entries'] == []


@pytest.mark.parametrize('sample', ['sample1.wav', 'sample2.wav', 'sample3.wav'])
def test_sc9_unreviewed_draft_blocks_typing_until_it_is_decided(patient, sample):
    """UC-03 (real Whisper): a transcript waits for review; typing is refused, emergency text is not; discarding frees the chat."""
    r = speak(patient, (VOICE / sample).read_bytes()).json()
    assert r['draft'] and r['draft']['raw_transcript'].strip(), r
    assert patient.post('/api/v1/intake/messages', json={'workflow_id': r['workflow_id'], 'revision': r['revision'], 'text': 'cảm ơn'}).status_code == 409
    draft = {'workflow_id': r['workflow_id'], 'revision': r['revision'], 'draft_id': r['draft']['draft_id']}
    assert patient.post('/api/v1/intake/voice/submit', json={**draft, 'explicit_confirmation': False}).status_code in (409, 422)
    assert patient.post('/api/v1/intake/voice/edit', json={**draft, 'draft_id': str(uuid.uuid4()), 'text': 'x'}).status_code == 409
    assert patient.post('/api/v1/intake/voice/edit', json={**draft, 'text': '   '}).status_code == 409
    gone = patient.post('/api/v1/intake/voice/discard', json=draft)
    assert gone.status_code == 200 and gone.json()['draft'] is None
    assert tell(patient, {'workflow_id': r['workflow_id'], 'revision': gone.json()['revision']}, 'cảm ơn')['entries'] == []


def test_sc9_spoken_emergency_is_answered_before_review(patient):
    """UC-03 (real Whisper): an edited transcript with an emergency sign shows 115 without waiting for submission."""
    r = speak(patient, SPEECH).json()
    edited = patient.post('/api/v1/intake/voice/edit', json={'workflow_id': r['workflow_id'], 'revision': r['revision'],
        'draft_id': r['draft']['draft_id'], 'text': 'Mẹ tôi bị co dật và bất tỉnh'}).json()
    assert '115' in edited['emergency_text']


def test_sc9_recording_is_refused_for_a_confirmed_list(patient):
    """UC-03: a confirmed list does not take a new recording; the list stays unchanged."""
    wf = confirm(patient, add_manual(patient, start_workflow(patient), 'Vascam'))
    assert speak(patient, SPEECH, wf).status_code == 409
    assert listed(patient.get(f"/api/v1/intake/workflows/{wf['workflow_id']}").json())[0][0] == 'Vascam'


def test_sc9_misheard_name_gets_catalogue_hints(patient):
    """UC-03 (real Whisper): a transcript with a name close to a registered product offers the registered spelling."""
    r = speak(patient, SPEECH).json()
    edited = patient.post('/api/v1/intake/voice/edit', json={'workflow_id': r['workflow_id'], 'revision': r['revision'],
        'draft_id': r['draft']['draft_id'], 'text': 'Tôi đang uống Hatasil 500mg, mỗi sáng một viên'}).json()
    assert any('hatacil' in str(h['options']).lower() for h in edited['hints']), edited['hints']
