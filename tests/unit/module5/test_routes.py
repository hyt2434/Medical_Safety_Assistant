"""The reminder API: what it accepts, what it refuses before anything is stored, and what it returns."""
from contextlib import nullcontext
from datetime import datetime, timezone
from unittest.mock import Mock
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from apps.backend.api.routes import reminders
from apps.backend.api.routes.domains import domain_repository

URL = '/api/v1/reminders'
ENTRY, SCHEDULE = '11111111-1111-4111-8111-111111111111', '22222222-2222-4222-8222-222222222222'
BODY = {'entry_version_id': ENTRY, 'times': ['08:00'], 'dose_raw': '1 viên', 'timezone': 'Asia/Ho_Chi_Minh', 'confirm': True}
DOSE = {'schedule_id': SCHEDULE, 'scheduled_for': '2020-11-28T08:00:00+07:00', 'status': 'TAKEN'}


@pytest.fixture
def repo():
    repo = Mock(owner='patient')
    repo.domain_transaction = nullcontext
    repo._all.return_value = []
    repo._one.return_value = None
    repo._owned.return_value = {'id': ENTRY, 'item_id': 'item', 'version_no': 1, 'confirmed_at': datetime(2020, 11, 1, tzinfo=timezone.utc)}
    repo.save_schedule.return_value = {'id': SCHEDULE, 'content_digest': 'digest'}
    repo.confirm_schedule.return_value = {'id': SCHEDULE, 'verification_status': 'PATIENT_CONFIRMED'}
    return repo


@pytest.fixture
def client(repo):
    """Only the reminder routes, for a signed-in patient. Permissions are tested in tests/backend/test_rbac.py."""
    app = FastAPI()
    app.include_router(reminders.router)
    app.dependency_overrides[domain_repository] = lambda: repo
    for dependency in reminders.router.dependencies:
        app.dependency_overrides[dependency.dependency] = lambda: None
    return TestClient(app)


def stored_schedule(**changes):
    return {'id': SCHEDULE, 'item_id': 'item', 'name': 'Synthetic medicine', 'timezone': 'Asia/Ho_Chi_Minh',
            'schedule_details': {'times': ['08:00'], 'dose_raw': '1 viên'}, 'verification_status': 'PATIENT_CONFIRMED',
            'created_at': datetime(2020, 11, 1, tzinfo=timezone.utc), 'verified_at': datetime(2020, 11, 1, tzinfo=timezone.utc), **changes}


def test_a_confirmed_schedule_is_saved_with_its_times_in_order(client, repo):
    response = client.post(URL + '/schedules', json={**BODY, 'times': ['20:00', '08:00'], 'dose_raw': '  1 viên '})
    assert response.status_code == 201 and response.json() == {'id': SCHEDULE, 'verification_status': 'PATIENT_CONFIRMED'}
    entry, details, zone = repo.save_schedule.call_args.args
    assert (entry, zone) == (UUID(ENTRY), 'Asia/Ho_Chi_Minh')
    assert (details['times'], details['dose_raw']) == (['08:00', '20:00'], '1 viên')


@pytest.mark.parametrize('change', [
    {'times': ['00:00', '23:59']},
    {'times': [f'{hour:02}:30' for hour in range(24)]},
    {'dose_raw': 'x'},
    {'dose_raw': 'x' * 500},
])
def test_values_at_the_limit_are_accepted(client, change):
    assert client.post(URL + '/schedules', json={**BODY, **change}).status_code == 201


@pytest.mark.parametrize('change', [
    {'times': []},
    {'times': ['24:00']},
    {'times': ['23:60']},
    {'times': ['8:00']},
    {'times': ['08:00', '08:00']},
    {'times': [f'{hour:02}:30' for hour in range(24)] + ['12:00']},
    {'dose_raw': ''},
    {'dose_raw': '   '},
    {'dose_raw': 'x' * 501},
    {'timezone': ''},
    {'timezone': 'Asia'},
    {'timezone': 'Nowhere/City'},
    {'confirm': False},
    {'confirm': 'true'},
    {'confirm': 1},
    {'entry_version_id': 'not-an-id'},
    {'user_id': 'another-patient'},
])
def test_an_invalid_schedule_is_refused_before_anything_is_read_or_saved(client, repo, change):
    assert client.post(URL + '/schedules', json={**BODY, **change}).status_code == 422
    assert repo.mock_calls == []


@pytest.mark.parametrize('days,status', [(0, 422), (1, 200), (366, 200), (367, 422)])
@pytest.mark.parametrize('path', ['history', 'adherence'])
def test_the_period_is_one_day_to_one_year(client, path, days, status):
    assert client.get(f'{URL}/{path}', params={'days': days}).status_code == status


def test_a_patient_without_medicines_sees_empty_lists_and_no_rate(client):
    for path in ('entries', 'schedules', 'today', 'history'):
        assert client.get(f'{URL}/{path}').json() == []
    assert client.get(URL + '/adherence').json() == {'days': 7, 'taken': 0, 'total_due': 0, 'rate': None}


def test_today_lists_the_doses_of_the_stored_schedule(client, repo):
    repo._all.side_effect = lambda query, params: [stored_schedule()] if 'medication_schedules' in query else []
    [dose] = client.get(URL + '/today').json()
    assert (dose['schedule_id'], dose['time'], dose['dose_raw'], dose['status']) == (SCHEDULE, '08:00', '1 viên', 'PENDING')


def test_a_past_dose_is_recorded(client, repo):
    repo._all.return_value = [stored_schedule()]
    repo.record_dose.return_value = {'id': 'dose', 'dose_status': 'TAKEN'}
    response = client.post(URL + '/doses', json=DOSE)
    assert response.status_code == 201 and response.json() == {'id': 'dose', 'dose_status': 'TAKEN'}
    schedule, scheduled_for, status = repo.record_dose.call_args.args
    assert (schedule, status) == (UUID(SCHEDULE), 'TAKEN')
    assert scheduled_for == datetime(2020, 11, 28, 1, tzinfo=timezone.utc)


@pytest.mark.parametrize('change', [
    {'scheduled_for': '2020-11-28T08:00:00'},
    {'scheduled_for': 'morning'},
    {'status': 'PENDING'},
    {'status': 'taken'},
    {'schedule_id': 'not-an-id'},
    {'recorded_by': 'another-patient'},
])
def test_an_invalid_dose_is_refused_before_anything_is_read_or_saved(client, repo, change):
    assert client.post(URL + '/doses', json={**DOSE, **change}).status_code == 422
    assert repo.mock_calls == []


@pytest.mark.parametrize('body', [{}, {'enabled': 'yes'}, {'enabled': 1}, {'enabled': None}])
def test_a_reminder_is_switched_only_by_a_clear_yes_or_no(client, repo, body):
    assert client.put(f'{URL}/schedules/{SCHEDULE}/reminder', json=body).status_code == 422
    assert repo.mock_calls == []


def test_a_reminder_can_be_switched_off(client, repo):
    repo._owned.return_value = {**stored_schedule(), 'entry_version_id': ENTRY}
    repo.set_reminder.return_value = {'enabled': False}
    response = client.put(f'{URL}/schedules/{SCHEDULE}/reminder', json={'enabled': False})
    assert response.status_code == 200 and response.json() == {'enabled': False}
    assert repo.set_reminder.call_args.args == (UUID(SCHEDULE),) and repo.set_reminder.call_args.kwargs['enabled'] is False
