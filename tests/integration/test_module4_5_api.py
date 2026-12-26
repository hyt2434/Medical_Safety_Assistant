"""Real PostgreSQL domain API flow; only server session and provider directory are injected.

Requires an existing marked MODULE2_TEST_DSN with the current migrations. Set
MODULE2_APP_TEST_DSN as well to run the API as the restricted application role. No reference
CSV or inference services are needed: the assessment is explicitly synthetic.
"""
from contextlib import ExitStack
from datetime import datetime, timezone, timedelta
import os
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from apps.backend.api.app import app
from apps.backend.api import deps
from apps.backend.api.routes.domains import domain_repository
from module4_hcp.service import HcpService
from shared.db import DomainRepository
from shared.db.repository import empty_checks
from shared.db.intake_adapter import persist_module1
from tests.integration.test_module2_core import postgres_repo
from tests.db_cleanup import isolated_core_owner


def test_review_activation_doses_access_and_atomic_rollback(postgres_repo, monkeypatch):
    core = postgres_repo
    with ExitStack() as stack:
        hcp = stack.enter_context(isolated_core_owner(core.db))
        other = stack.enter_context(isolated_core_owner(core.db))
        actor = {'id': core.owner, 'permissions': ['patient.workspace']}
        def session(msa_session=None):
            return {'account': {'id': str(actor['id'])}, 'contextPermissions': actor['permissions']}
        app.dependency_overrides[deps.current_session] = session
        monkeypatch.setattr(deps, 'current_session', session)
        monkeypatch.setenv('AUTH_ALLOWED_ORIGINS', 'http://127.0.0.1:5173')
        monkeypatch.setenv('CORE_DB_DSN', os.environ.get('MODULE2_APP_TEST_DSN') or os.environ['MODULE2_TEST_DSN'])
        monkeypatch.setattr(HcpService, 'providers', lambda self, hcp_id=None: [{'id': str(hcp), 'full_name': 'Synthetic HCP'}])
        client = TestClient(app, headers={'origin': 'http://127.0.0.1:5173'})
        try:
            intake = core.create_intake(core.create_conversation()['id'])
            # Advance only the application clock for due-dose checks; database
            # timestamps remain real and precede this next-minute occurrence.
            occurrence = (datetime.now(timezone.utc) + timedelta(minutes=2)).replace(second=0, microsecond=0)
            clock = occurrence.strftime('%H:%M')
            import module5_reminders.service as reminders_module
            class DoseClock(datetime):
                @classmethod
                def now(cls, tz=None):
                    return (occurrence + timedelta(seconds=1)).astimezone(tz or timezone.utc)
            monkeypatch.setattr(reminders_module, 'datetime', DoseClock)
            raw = f'Synthetic medication, one tablet at {clock}'
            saved = persist_module1(core, intake['id'], raw.encode(), {'medications': [{
                'name_raw': 'Synthetic medication', 'dose_raw': 'one tablet',
                'administrations': [{'timing_raw': clock, 'dose_raw': 'one tablet'}], 'evidence_text': raw}]},
                modality='TEXT', input_payload={'schema': 'input.v4', 'digest_basis': 'ORIGINAL_BYTES', 'text': raw},
                extractor_name='EXPLICIT_SYNTHETIC_FIXTURE', extractor_version='module45.v1')
            entry = saved['entries'][0]
            unconfirmed = client.post('/api/v1/reminders/schedules', json={
                'entry_version_id': str(entry['id']), 'times': [clock], 'dose_raw': 'one tablet',
                'timezone': 'UTC', 'confirm': True})
            assert unconfirmed.status_code == 409
            assert 'must be confirmed' in unconfirmed.text
            core.confirm_entry(entry['id'], entry['content_digest'], uuid4(), explicit_confirmation=True)
            snapshot = core.create_snapshot([(entry['id'], None)], data_context='SYNTHETIC_TEST')
            attempt = core.start_assessment(snapshot['id'], {'ddinter': {'synthetic': True}, 'engine_config': {}, 'limitations': ['Synthetic API test']})
            assert client.post('/api/v1/hcp/cases', json={'kind': 'SAFETY', 'assessment_id': str(attempt['id']),
                'hcp_id': str(hcp), 'consent': True}).status_code == 409
            checks = empty_checks()
            for check in checks.values():
                if isinstance(check, dict):
                    check.update(execution='COMPLETED', coverage='NOT_APPLICABLE')
            assessment = core.finish_assessment(attempt['id'], checks)
            response = client.get('/api/v1/reminders/entries')
            assert response.status_code == 200, response.text
            assert response.json()[0]['id'] == str(entry['id'])
            body = {'entry_version_id': str(entry['id']), 'times': [clock], 'dose_raw': 'one tablet', 'timezone': 'UTC', 'confirm': True}
            # An invalid transcription must roll back the draft as well as confirmation.
            assert client.post('/api/v1/reminders/schedules', json={**body, 'times': [(occurrence + timedelta(hours=6)).strftime('%H:%M')]}).status_code == 409
            assert client.get('/api/v1/reminders/schedules').json() == []
            response = client.post('/api/v1/reminders/schedules', json=body)
            assert response.status_code == 201, response.text
            schedule = response.json()
            assert client.post('/api/v1/reminders/schedules', json=body).status_code == 409
            assert client.post('/api/v1/reminders/doses', json={'schedule_id': schedule['id'],
                'scheduled_for': (occurrence - timedelta(days=1)).isoformat(), 'status': 'TAKEN'}).status_code == 409
            response = client.put('/api/v1/reminders/schedules/'+schedule['id']+'/reminder', json={'enabled': True})
            assert response.status_code == 409 and response.json()['code'] == 'HCP_REVIEW_REQUIRED'
            response = client.post('/api/v1/hcp/cases', json={'kind': 'SCHEDULE', 'schedule_id': schedule['id'], 'hcp_id': str(hcp), 'consent': True})
            assert response.status_code == 201, response.text
            case = response.json(); case_url = '/api/v1/hcp/cases/'+case['id']
            assert case['schedule_id'] != schedule['id']
            listed = client.get('/api/v1/reminders/schedules').json()
            assert listed[0]['id'] == schedule['id']
            assert listed[0]['pending_proposal']['id'] == case['schedule_id']
            # A pending proposal must keep the verified ancestor's doses usable.
            pending_doses = client.get('/api/v1/reminders/today').json()
            assert len(pending_doses) == 1 and pending_doses[0]['schedule_id'] == schedule['id']
            assert client.post('/api/v1/reminders/doses', json={
                'schedule_id': schedule['id'], 'scheduled_for': pending_doses[0]['scheduled_for'],
                'status': 'TAKEN',
            }).status_code == 201
            assert client.get('/api/v1/reminders/history?days=1').json()[0]['status'] == 'TAKEN'
            assert client.post(case_url+'/review', json={'decision': 'APPROVED', 'notes': 'Patient cannot approve'}).status_code == 403
            actor.update(id=other, permissions=['clinical.case_review'])
            assert client.get(case_url).status_code == 403
            assert client.get('/api/v1/hcp/cases').json() == []
            actor.update(id=hcp)
            assert len(client.get('/api/v1/hcp/cases').json()) == 1
            assert client.post(case_url+'/messages', json={'text': 'Reviewed synthetic instructions'}).status_code == 201
            response = client.post(case_url+'/review', json={'decision': 'APPROVED', 'notes': 'Synthetic review of exact schedule and assessment'})
            assert response.status_code == 201, response.text
            assert client.get(case_url).json()['status'] == 'OPEN'
            assert client.post(case_url+'/review', json={'decision': 'REJECTED', 'notes': 'Cannot replace existing outcome'}).status_code == 409
            assert len(client.get(case_url).json()['outcomes']) == 1
            actor.update(id=core.owner, permissions=['patient.workspace'])
            newer = core.start_assessment(snapshot['id'], {'ddinter': {'synthetic': True}, 'engine_config': {}, 'limitations': ['Newer assessment']})
            core.finish_assessment(newer['id'], checks)
            response = client.post('/api/v1/reminders/schedules/'+case['schedule_id']+'/activate')
            assert response.status_code == 200, response.text
            assert client.get(case_url).json()['status'] == 'CLOSED'
            actor.update(id=hcp, permissions=['clinical.case_review'])
            assert client.post(case_url+'/review', json={'decision': 'REJECTED', 'notes': 'Cannot review twice'}).status_code == 409
            actor.update(id=core.owner, permissions=['patient.workspace'])
            schedule = client.get('/api/v1/reminders/schedules').json()[0]
            assert schedule['verification_status'] == 'HCP_VERIFIED' and schedule['reminder_enabled']
            # A newer assessment must not replace the assessment that authorized this schedule.
            reminder_url = '/api/v1/reminders/schedules/'+schedule['id']+'/reminder'
            assert client.put(reminder_url, json={'enabled': False}).status_code == 200
            response = client.put(reminder_url, json={'enabled': True})
            assert response.status_code == 200, response.text
            assert response.json()['last_assessment_id'] == str(assessment['id'])
            when = occurrence.isoformat()
            dose = {'schedule_id': schedule['id'], 'scheduled_for': when, 'status': 'TAKEN'}
            response = client.post('/api/v1/reminders/doses', json=dose)
            assert response.status_code == 201, response.text
            record = response.json()
            assert client.post('/api/v1/reminders/doses', json={**dose, 'status': 'SKIPPED'}).status_code == 409
            assert client.post('/api/v1/reminders/doses', json={**dose, 'status': 'SKIPPED', 'supersedes': record['id']}).status_code == 201
            # A waiting proposal leaves the active schedule as it is; repeating its activation changes nothing.
            response = client.post('/api/v1/hcp/cases', json={'kind': 'SCHEDULE', 'schedule_id': schedule['id'], 'hcp_id': str(hcp), 'consent': True})
            assert response.status_code == 201, response.text
            assert client.post('/api/v1/reminders/schedules/'+schedule['id']+'/activate').status_code == 200
            patient = DomainRepository(core.db, authenticated_actor=core.owner)
            with patient.transaction():
                grant = patient._one('SELECT id FROM msa.review_case_permissions WHERE case_id=%s', (case['id'],))
            patient.revoke_access(grant['id'])
            actor.update(id=hcp, permissions=['clinical.case_review'])
            assert client.get(case_url).status_code == 403
            assert client.post(case_url+'/messages', json={'text': 'Access revoked'}).status_code == 403
            actor.update(id=core.owner, permissions=['patient.workspace'])
            response = client.post('/api/v1/hcp/cases', json={'kind': 'SAFETY', 'assessment_id': str(assessment['id']), 'hcp_id': str(hcp), 'consent': True})
            assert response.status_code == 201, response.text
            # A new entry version must not bypass the existing item's active schedule.
            revised = core.correct_entry(entry['id'], entry['medication_fields'])
            core.confirm_entry(revised['id'], revised['content_digest'], uuid4(), explicit_confirmation=True)
            stale = client.post('/api/v1/reminders/schedules', json=body)
            assert stale.status_code == 409 and 'newest' in stale.text
            duplicate = client.post('/api/v1/reminders/schedules', json={**body, 'entry_version_id': str(revised['id'])})
            assert duplicate.status_code == 409 and 'active schedule already exists' in duplicate.text
        finally:
            app.dependency_overrides.clear()
            client.close()


def test_domain_composition_keeps_core_outer_transaction_guard(postgres_repo):
    repo = DomainRepository(postgres_repo.db, authenticated_actor=postgres_repo.owner)
    with repo.domain_transaction():
        cabinet = repo.add_cabinet_item('Explicit synthetic transaction fixture')
        with pytest.raises(RuntimeError, match='outer transaction'):
            repo.create_conversation()
    with repo.transaction():
        assert repo._owned('medication_cabinet_items', cabinet['id'])
        with pytest.raises(RuntimeError, match='outer transaction'):
            repo.add_cabinet_item('Must not persist in arbitrary outer transaction')
    assert repo.create_conversation()['user_id'] == repo.owner
