"""Schedule change proposals on real PostgreSQL (PA4 defects B005, B006 and B007).

Requires an existing marked MODULE2_TEST_DSN with the current migrations. Set
MODULE2_APP_TEST_DSN as well to run the API as the restricted application role.
The assessment is explicitly synthetic; only the session and provider directory are injected.
"""
from datetime import datetime, timedelta, timezone
import os
from uuid import uuid4

from fastapi.testclient import TestClient
import psycopg
import pytest

from apps.backend.api import deps
from apps.backend.api.app import app
from module4_hcp.service import HcpService
from shared.db import DomainRepository
from shared.db.intake_adapter import persist_module1
from shared.db.repository import empty_checks
from tests.db_cleanup import isolated_core_owner
from tests.integration.test_module2_core import postgres_repo


class Care:
    """A patient with one confirmed schedule at 08:00, a completed assessment and a clinician."""
    def __init__(self, core, hcp, client, actor):
        self.core, self.hcp, self.client, self.actor = core, hcp, client, actor
        intake = core.create_intake(core.create_conversation()['id'])
        raw = 'Synthetic medication, one tablet at 08:00'
        self.entry = persist_module1(core, intake['id'], raw.encode(), {'medications': [{
            'name_raw': 'Synthetic medication', 'dose_raw': 'one tablet',
            'administrations': [{'timing_raw': '08:00', 'dose_raw': 'one tablet'}], 'evidence_text': raw}]},
            modality='TEXT', input_payload={'schema': 'input.v4', 'digest_basis': 'ORIGINAL_BYTES', 'text': raw},
            extractor_name='EXPLICIT_SYNTHETIC_FIXTURE', extractor_version='proposals.v1')['entries'][0]
        self.confirm_and_assess(self.entry)
        self.schedule = self.ok(client.post('/api/v1/reminders/schedules', json={
            'entry_version_id': str(self.entry['id']), 'times': ['08:00'], 'dose_raw': 'one tablet',
            'timezone': 'Asia/Ho_Chi_Minh', 'confirm': True}), 201)

    @staticmethod
    def ok(response, status=200):
        assert response.status_code == status, response.text
        return response.json()

    def confirm_and_assess(self, entry):
        self.core.confirm_entry(entry['id'], entry['content_digest'], uuid4(), explicit_confirmation=True)
        snapshot = self.core.create_snapshot([(entry['id'], None)], data_context='SYNTHETIC_TEST')
        attempt = self.core.start_assessment(snapshot['id'], {'ddinter': {'synthetic': True}, 'engine_config': {}, 'limitations': ['Synthetic']})
        checks = empty_checks()
        for check in checks.values():
            if isinstance(check, dict):
                check.update(execution='COMPLETED', coverage='NOT_APPLICABLE')
        return self.core.finish_assessment(attempt['id'], checks)

    def as_patient(self):
        self.actor.update(id=self.core.owner, permissions=['patient.workspace'])

    def as_hcp(self):
        self.actor.update(id=self.hcp, permissions=['clinical.case_review'])

    def propose(self, **content):
        return self.client.post('/api/v1/hcp/cases', json={
            'kind': 'SCHEDULE', 'schedule_id': self.schedule['id'], 'hcp_id': str(self.hcp), 'consent': True, **content})

    def decide(self, case, decision):
        self.as_hcp()
        self.ok(self.client.post(f"/api/v1/hcp/cases/{case['id']}/review", json={'decision': decision, 'notes': 'Synthetic review'}), 201)
        self.as_patient()

    def remind(self, schedule_id, enabled):
        return self.client.put(f'/api/v1/reminders/schedules/{schedule_id}/reminder', json={'enabled': enabled})

    def activate(self, schedule_id):
        return self.client.post(f'/api/v1/reminders/schedules/{schedule_id}/activate')

    def approve_and_activate(self, **content):
        """One medicine has no pair to assess, so its reminder needs an approved schedule."""
        case = self.ok(self.propose(**content), 201)
        self.decide(case, 'APPROVED')
        self.ok(self.activate(case['schedule_id']))
        self.schedule = self.listed()[0]
        assert self.schedule['id'] == case['schedule_id'] and self.schedule['reminder_enabled']

    def listed(self):
        return self.ok(self.client.get('/api/v1/reminders/schedules'))


@pytest.fixture
def care(postgres_repo, monkeypatch):
    core = postgres_repo
    actor = {'id': core.owner, 'permissions': ['patient.workspace']}

    def session(msa_session=None):
        return {'account': {'id': str(actor['id'])}, 'contextPermissions': actor['permissions']}
    with isolated_core_owner(core.db) as hcp:
        app.dependency_overrides[deps.current_session] = session
        monkeypatch.setattr(deps, 'current_session', session)
        monkeypatch.setenv('AUTH_ALLOWED_ORIGINS', 'http://127.0.0.1:5173')
        monkeypatch.setenv('CORE_DB_DSN', os.environ.get('MODULE2_APP_TEST_DSN') or os.environ['MODULE2_TEST_DSN'])
        monkeypatch.setattr(HcpService, 'providers', lambda self, hcp_id=None: [{'id': str(hcp), 'full_name': 'Synthetic HCP'}])
        client = TestClient(app, headers={'origin': 'http://127.0.0.1:5173'})
        try:
            yield Care(core, hcp, client, actor)
        finally:
            app.dependency_overrides.clear()
            client.close()


def test_b005_proposal_carries_new_times_and_dose_until_activated(care):
    case = care.ok(care.propose(times=['21:00', '09:00'], dose_raw='half a tablet', timezone='UTC'), 201)
    care.as_hcp()
    reviewed = care.ok(care.client.get(f"/api/v1/hcp/cases/{case['id']}"))['schedule']
    assert reviewed['schedule_details'] == {'schema': 'schedule.v1', 'times': ['09:00', '21:00'], 'dose_raw': 'half a tablet'}
    assert reviewed['timezone'] == 'UTC'
    care.as_patient()
    [listed] = care.listed()
    assert listed['id'] == care.schedule['id'] and listed['schedule_details']['times'] == ['08:00']
    assert listed['pending_proposal']['schedule_details']['times'] == ['09:00', '21:00']
    care.decide(case, 'CHANGES_REQUESTED')
    assert care.activate(case['schedule_id']).status_code == 409
    current, reviewed = care.listed()
    assert current['id'] == care.schedule['id'] and 'pending_proposal' not in current
    assert reviewed['id'] == case['schedule_id'] and reviewed['review_decision'] == 'CHANGES_REQUESTED'
    # Resending the reviewed proposal starts from its content; only the time changes.
    care.approve_and_activate(schedule_id=case['schedule_id'], times=['10:00'])
    [listed] = care.listed()
    assert listed['schedule_details'] == {'schema': 'schedule.v1', 'times': ['10:00'], 'dose_raw': 'half a tablet'}
    assert listed['verification_status'] == 'HCP_VERIFIED' and listed['timezone'] == 'UTC'


def test_activation_switches_reminders_from_the_old_schedule_to_the_new_one(care):
    care.approve_and_activate()
    old = care.schedule['id']
    care.approve_and_activate(times=['10:00'])
    patient = DomainRepository(care.core.db, authenticated_actor=care.core.owner)
    with patient.domain_transaction():
        enabled = patient._all('SELECT schedule_id FROM msa.reminder_settings WHERE user_id=%s AND enabled', (patient.owner,))
    assert [str(row['schedule_id']) for row in enabled] == [care.schedule['id']]
    response = care.remind(old, True)
    assert response.status_code == 409 and 'replaced' in response.text


def test_replaced_schedule_cannot_be_enabled_directly_in_the_database(care):
    care.approve_and_activate()
    old = care.schedule['id']
    care.approve_and_activate(times=['10:00'])
    patient = DomainRepository(care.core.db, authenticated_actor=care.core.owner)
    with patient.domain_transaction():
        assessment = patient._one('SELECT last_assessment_id AS id FROM msa.reminder_settings WHERE schedule_id=%s', (old,))['id']
    with pytest.raises(psycopg.errors.RaiseException, match='replaced'):
        patient.set_reminder(old, enabled=True, assessment=assessment,
                             preferences={'schema': 'notification-preferences.v1', 'channel': 'IN_APP'})


def test_b006_current_schedule_stays_usable_while_a_proposal_waits(care):
    care.approve_and_activate()
    care.ok(care.propose(), 201)
    care.ok(care.remind(care.schedule['id'], False))
    care.ok(care.remind(care.schedule['id'], True))
    assert care.listed()[0]['reminder_enabled']


def test_b007_second_request_waits_for_the_first_decision(care):
    first = care.ok(care.propose(), 201)
    for schedule in (first['schedule_id'], care.schedule['id']):
        again = care.propose(schedule_id=schedule)
        assert again.status_code == 409 and 'waiting for a decision' in again.text
    assert len(care.ok(care.client.get('/api/v1/hcp/cases/mine'))) == 1
    # The database refuses it as well, for example when two requests arrive together.
    patient = DomainRepository(care.core.db, authenticated_actor=care.core.owner)
    with pytest.raises(psycopg.errors.RaiseException, match='waiting for a decision'):
        with patient.domain_transaction():
            row = patient.save_schedule(care.entry['id'], {'schema': 'schedule.v1', 'times': ['11:00'], 'dose_raw': 'one tablet'},
                                        'UTC', origin='PROPOSED_CHANGE')
            patient.create_case('SCHEDULE', schedule=row['id'])
    care.decide(first, 'REJECTED')
    care.ok(care.propose(times=['10:00']), 201)


def test_waiting_request_can_be_withdrawn_only_by_its_patient_before_a_decision(care):
    first = care.ok(care.propose(times=['09:00']), 201)
    url = f"/api/v1/hcp/cases/{first['id']}/withdraw"
    care.as_hcp()
    assert care.client.post(url).status_code == 403
    care.as_patient()
    assert care.ok(care.client.post(url))['status'] == 'CANCELLED'
    [listed] = care.listed()
    assert 'pending_proposal' not in listed
    assert care.client.post(url).status_code == 409
    care.as_hcp()
    assert care.client.get(f"/api/v1/hcp/cases/{first['id']}").status_code == 403
    care.as_patient()
    second = care.ok(care.propose(times=['10:00']), 201)
    care.decide(second, 'APPROVED')
    assert care.client.post(f"/api/v1/hcp/cases/{second['id']}/withdraw").status_code == 409


def test_older_approval_cannot_replace_a_newer_active_schedule(care):
    first = care.ok(care.propose(times=['09:00']), 201)
    care.decide(first, 'APPROVED')
    care.approve_and_activate(times=['10:00'])
    assert care.activate(first['schedule_id']).status_code == 409
    care.ok(care.activate(care.schedule['id']))  # Repeating the current activation is harmless.
    assert [row['id'] for row in care.listed()] == [care.schedule['id']]


def test_proposal_uses_the_newest_confirmed_medication_version(care):
    revised = care.core.correct_entry(care.entry['id'], care.entry['medication_fields'])
    assert care.propose(times=['09:00']).status_code == 409  # Not confirmed yet.
    care.confirm_and_assess(revised)
    case = care.ok(care.propose(times=['09:00']), 201)
    [listed] = care.listed()
    assert listed['id'] == care.schedule['id']
    assert listed['pending_proposal']['entry_version_id'] == str(revised['id'])
    care.decide(case, 'APPROVED')
    care.ok(care.activate(case['schedule_id']))
    assert [row['id'] for row in care.listed()] == [case['schedule_id']]


@pytest.mark.parametrize('content', [{'times': []}, {'times': ['9:00']}, {'times': ['09:00', '09:00']},
                                     {'dose_raw': ' '}, {'timezone': 'Mars/Olympus'}])
def test_invalid_proposal_content_is_refused(care, content):
    assert care.propose(**content).status_code == 422
