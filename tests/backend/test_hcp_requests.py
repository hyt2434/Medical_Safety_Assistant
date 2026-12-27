"""Review requests: what a patient may send, who may open a case, and what the case shows."""
from contextlib import nullcontext
from unittest.mock import MagicMock, Mock
from uuid import uuid4

import pytest

from apps.backend.api.app import app
from apps.backend.api.routes.domains import domain_repository
from module4_hcp.service import HcpService
from shared.db.errors import DomainConflict
from tests.backend.test_rbac import client, login

IDS = {name: str(uuid4()) for name in ('hcp', 'assessment', 'schedule', 'case')}
SAFETY = {'kind': 'SAFETY', 'assessment_id': IDS['assessment'], 'hcp_id': IDS['hcp'], 'consent': True}
SCHEDULE = {'kind': 'SCHEDULE', 'schedule_id': IDS['schedule'], 'hcp_id': IDS['hcp'], 'consent': True}


@pytest.fixture
def service(monkeypatch):
    """The routes with real sign-in and permissions; every service method is a double."""
    double = Mock()
    app.dependency_overrides[domain_repository] = object
    monkeypatch.setattr('apps.backend.api.routes.hcp.HcpService', lambda repo: double)
    yield double
    app.dependency_overrides.pop(domain_repository, None)


# --- Routes ----------------------------------------------------------------

@pytest.mark.parametrize('body', [SAFETY, SCHEDULE, {**SCHEDULE, 'times': ['08:00', '20:00'], 'dose_raw': '1 viên', 'timezone': 'Asia/Ho_Chi_Minh'}])
def test_a_patient_can_send_a_complete_request(client, service, body):
    service.create.return_value = {'id': IDS['case']}
    login(client)
    response = client.post('/api/v1/hcp/cases', json=body)
    assert (response.status_code, response.json()) == (201, {'id': IDS['case']})
    sent = service.create.call_args.kwargs
    assert (sent['kind'], str(sent['hcp_id']), sent['times']) == (body['kind'], IDS['hcp'], body.get('times'))


@pytest.mark.parametrize('body', [
    {**SAFETY, 'consent': False}, {**SAFETY, 'consent': 1}, {**SAFETY, 'consent': 'true'},
    {**SAFETY, 'assessment_id': None}, {**SAFETY, 'schedule_id': IDS['schedule']}, {**SAFETY, 'times': ['08:00']},
    {**SCHEDULE, 'schedule_id': None}, {**SCHEDULE, 'times': []}, {**SCHEDULE, 'dose_raw': 'x' * 501}, {**SCHEDULE, 'timezone': 'Mars/Base'}])
def test_an_incomplete_request_or_implied_consent_is_refused(client, service, body):
    login(client)
    assert client.post('/api/v1/hcp/cases', json=body).status_code == 422
    service.create.assert_not_called()


@pytest.mark.parametrize('length,status', [(0, 422), (1, 201), (5000, 201), (5001, 422)])
def test_message_length_limits(client, service, length, status):
    service.message.return_value = {}
    login(client)
    assert client.post(f'/api/v1/hcp/cases/{IDS["case"]}/messages', json={'text': 'a' * length}).status_code == status
    assert service.message.called is (status == 201)


def test_each_role_sees_only_its_own_list(client, service):
    service.cases.return_value = service.providers.return_value = []
    login(client)
    assert [client.get(f'/api/v1/hcp/{path}').status_code for path in ('cases/mine', 'providers', 'cases')] == [200, 200, 403]
    service.cases.assert_called_once_with(mine=True)
    login(client, 'multi', 'Multi-role-2026')
    client.post('/api/auth/switch-context', json={'context': 'hcp'})
    assert [client.get(f'/api/v1/hcp/{path}').status_code for path in ('cases', 'cases/mine', 'providers')] == [200, 403, 403]
    service.cases.assert_called_with()


def test_a_case_of_someone_else_is_not_shown(client, monkeypatch):
    """Uses the real repository dependency, because it turns the refusal into the 403."""
    boundary = 'apps.backend.api.routes.domains.'
    monkeypatch.setattr(boundary + 'core_owner', lambda account: account)
    monkeypatch.setattr(boundary + 'core_database_dsn', lambda: 'configured')
    monkeypatch.setattr(boundary + 'psycopg.connect', MagicMock())
    monkeypatch.setattr(HcpService, 'detail', Mock(side_effect=PermissionError('Case access denied')))
    login(client)
    response = client.get(f'/api/v1/hcp/cases/{IDS["case"]}')
    assert response.status_code == 403 and IDS['case'] not in response.text


@pytest.mark.parametrize('dsn,environment,preview', [('', 'development', True), ('', 'production', False), ('configured', 'development', False)])
def test_sample_data_is_offered_only_without_a_database_outside_production(client, monkeypatch, dsn, environment, preview):
    login(client)
    monkeypatch.setattr('shared.auth.settings.core_database_dsn', lambda: dsn)
    monkeypatch.setenv('AUTH_ENV', environment)
    assert client.get('/api/v1/hcp/capabilities').json() == {'preview': preview}


# --- Service ---------------------------------------------------------------

@pytest.fixture
def repo(monkeypatch):
    repo = Mock(owner='patient', domain_transaction=nullcontext)
    repo.create_case.return_value = {'id': 'case'}
    repo.assign_case.return_value = {'id': 'case', 'status': 'ASSIGNED'}
    monkeypatch.setattr(HcpService, 'providers', lambda self, hcp_id=None: [{'id': 'hcp'}] if hcp_id == 'hcp' else [])
    monkeypatch.setattr('module5_reminders.service.lock_medication', lambda r, schedule: 'item')
    monkeypatch.setattr('module5_reminders.service.latest_assessment', lambda r, entry: 'newest assessment')
    return repo


def schedule_request(repo, **changes):
    """Rows read for a schedule request: a waiting case, the newest entry, its completed assessment."""
    rows = {'waiting': None, 'entry': {'id': 'entry', 'confirmed_at': 'yesterday'}, 'assessment': {'id': 'a'}, **changes}
    repo._one.side_effect = [rows['waiting'], rows['entry'], rows['assessment']]
    repo._owned.return_value = {'schedule_details': {'times': ['08:00'], 'dose_raw': '1 viên'}, 'timezone': 'Asia/Ho_Chi_Minh'}
    repo.save_schedule.return_value = {'id': 'proposal'}


def test_a_proposed_schedule_keeps_what_the_patient_did_not_change(repo):
    schedule_request(repo)
    assert HcpService(repo).create('SCHEDULE', 'hcp', True, schedule_id='current', times=['09:00'])['status'] == 'ASSIGNED'
    repo.save_schedule.assert_called_once_with('entry', {'times': ['09:00'], 'dose_raw': '1 viên'}, 'Asia/Ho_Chi_Minh', origin='PROPOSED_CHANGE')
    repo.create_case.assert_called_once_with('SCHEDULE', assessment='newest assessment', schedule='proposal')
    case, clinician, consent = repo.grant_case_access.call_args.args
    assert (case, clinician, consent['schema']) == ('case', 'hcp', 'consent.v1')


@pytest.mark.parametrize('changes,message', [
    ({'waiting': {'id': 'other'}}, 'still waiting'), ({'entry': {'id': 'entry', 'confirmed_at': None}}, 'Confirm the latest'),
    ({'assessment': None}, 'Completed assessment for this exact medication')])
def test_a_schedule_request_that_is_not_ready_saves_nothing(repo, changes, message):
    schedule_request(repo, **changes)
    with pytest.raises(DomainConflict, match=message):
        HcpService(repo).create('SCHEDULE', 'hcp', True, schedule_id='current')
    assert not (repo.save_schedule.called or repo.create_case.called or repo.grant_case_access.called)


@pytest.mark.parametrize('arguments,status,message', [
    (('SAFETY', 'hcp', 'yes', 'a'), 'COMPLETED', 'consent'), (('SAFETY', 'stranger', True, 'a'), 'COMPLETED', 'active linked'),
    (('SAFETY', 'hcp', True, None), 'COMPLETED', 'completed assessment'), (('SAFETY', 'hcp', True, 'a'), 'RUNNING', 'completed assessment')])
def test_a_safety_request_needs_consent_a_clinician_and_a_finished_check(repo, arguments, status, message):
    repo._owned.return_value = {'execution_status': status}
    with pytest.raises(DomainConflict, match=message):
        HcpService(repo).create(*arguments)
    assert not (repo.create_case.called or repo.grant_case_access.called)


@pytest.mark.parametrize('status,outcome,allowed', [('OPEN', None, True), ('CLOSED', None, False), ('CANCELLED', None, False), ('OPEN', {'id': 'o'}, False)])
def test_only_an_undecided_request_can_be_withdrawn(repo, status, outcome, allowed):
    repo._owned.return_value = {'status': status}
    repo._one.side_effect = lambda query, params: {'status': 'CANCELLED'} if query.startswith('UPDATE') else outcome
    if allowed:
        assert HcpService(repo).withdraw('case') == {'status': 'CANCELLED'}
    else:
        with pytest.raises(DomainConflict, match='still waiting'):
            HcpService(repo).withdraw('case')
        assert not any(c.args[0].startswith('UPDATE') for c in repo._one.call_args_list)


def test_case_detail_needs_access_and_leaves_missing_parts_empty(repo):
    repo._one.return_value = None
    with pytest.raises(PermissionError):
        HcpService(repo).detail('case')
    repo._all.assert_not_called()
    repo._one.return_value, repo._all.return_value = {'schedule_id': None, 'safety_assessment_id': None}, []
    shown = HcpService(repo).detail('case')
    assert shown['schedule'] is None and shown['assessment'] is None
    assert [shown[k] for k in ('medications', 'findings', 'messages', 'outcomes')] == [[]] * 4


@pytest.mark.parametrize('mine,column', [(True, 'c.user_id=%s'), (False, 'c.assigned_hcp_id=%s')])
def test_lists_are_limited_to_the_signed_in_user(repo, mine, column):
    HcpService(repo).cases(mine=mine)
    query, params = repo._all.call_args.args
    assert column in query and 'can_access_case' in query and params == ('patient',)


def test_a_message_is_trimmed_and_never_blank(repo):
    HcpService(repo).message('case', '  Cảm ơn  ')
    repo.case_message.assert_called_once_with('case', 'Cảm ơn')
    with pytest.raises(DomainConflict, match='blank'):
        HcpService(repo).message('case', ' \n ')
