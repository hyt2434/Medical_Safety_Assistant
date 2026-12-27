"""UC-13 summary sharing on real PostgreSQL through the API; see test_schedule_proposals.py for the setup."""
from datetime import datetime, timedelta, timezone
import os
from uuid import uuid4

import psycopg
import pytest

from module4_hcp.service import evidence
from patient_record import sharing
from shared.db import DomainRepository
from tests.integration.test_module2_core import postgres_repo
from tests.integration.test_schedule_proposals import care
from tests.integration.test_summaries import confirm

SHARES, PATIENTS = '/api/v1/summary-shares', '/api/v1/hcp/patients'


@pytest.fixture
def shared(care, monkeypatch):
    monkeypatch.setattr(sharing, 'account_names', lambda ids: {str(value): 'Synthetic name' for value in ids})
    care.summary = care.ok(confirm(care.client, care.ok(care.client.post('/api/v1/summaries/draft'))), 201)
    return care


def share(care, *sections, days=30, **changes):
    return care.client.post(SHARES, json={'summary_id': care.summary['id'], 'hcp_id': str(care.hcp), 'sections': list(sections),
                                          'expires_in_days': days, 'consent': True, **changes})


def visible(care):
    """What the clinician sees: the listed patients and the summary status code."""
    care.as_hcp()
    listed = [row['id'] for row in care.ok(care.client.get(PATIENTS))]
    response = care.client.get(f'{PATIENTS}/{care.core.owner}/summary')
    care.as_patient()
    return listed, response


def test_clinician_sees_only_shared_sections_until_revoked(shared):
    care, owner = shared, str(shared.core.owner)
    listed, response = visible(care)
    assert owner not in listed and response.status_code == 403, 'a saved summary is private'
    grant = care.ok(share(care, 'medications'), 201)
    listed, response = visible(care)
    content = care.ok(response)
    assert listed == [owner] and set(content) == {'as_of', 'sections'}
    assert content['as_of'] == care.summary['as_of']
    assert [section['key'] for section in content['sections']] == ['medications']

    replaced = care.ok(share(care, 'safety', 'profile', days=None), 201)
    assert [section['key'] for section in care.ok(visible(care)[1])['sections']] == ['profile', 'safety']
    rows = care.ok(care.client.get(SHARES))
    assert [(row['id'], row['status']) for row in rows] == [(replaced['id'], 'ACTIVE'), (grant['id'], 'REVOKED')]
    assert rows[0]['sections'] == ['Thông tin sức khỏe', 'Kiểm tra an toàn thuốc'] and rows[0]['expires_at'] is None

    first = care.ok(care.client.post(f"{SHARES}/{replaced['id']}/revoke"))
    assert care.ok(care.client.post(f"{SHARES}/{replaced['id']}/revoke")) == first
    listed, response = visible(care)
    assert listed == [] and response.status_code == 403


def test_expired_share_is_hidden_from_the_clinician_only(shared):
    care = shared
    core = DomainRepository(care.core.db, authenticated_actor=care.core.owner)
    now = datetime.now(timezone.utc)
    with core.domain_transaction():
        core._insert('msa.summary_shares', user_id=core.owner, summary_id=care.summary['id'], hcp_id=care.hcp, scope='FULL',
                     allowed_sections=[], consent_evidence=evidence('consent.v1', care.summary['id'], 'synthetic'),
                     granted_at=now - timedelta(days=2), expires_at=now - timedelta(days=1))
    listed, response = visible(care)
    assert listed == [] and response.status_code == 403
    [row] = care.ok(care.client.get(SHARES))
    assert row['status'] == 'EXPIRED' and len(row['sections']) == 4


def test_failed_share_keeps_the_earlier_access(shared):
    care = shared
    grant = care.ok(share(care, 'medications'), 201)
    assert share(care, 'medications', 'unknown').status_code == 409
    assert share(care, 'medications', hcp_id=str(uuid4())).status_code == 409
    [row] = care.ok(care.client.get(SHARES))
    assert (row['id'], row['status']) == (grant['id'], 'ACTIVE')


def test_only_the_owner_shares_and_revokes(shared):
    care = shared
    grant = care.ok(share(care, 'medications'), 201)
    owner = care.actor['id']
    care.actor['id'] = care.hcp
    assert share(care, 'medications', hcp_id=str(owner)).status_code in (403, 409)
    assert care.client.post(f"{SHARES}/{grant['id']}/revoke").status_code == 403
    assert care.ok(care.client.get(SHARES)) == [], 'grants received as a clinician are not the patient list'
    care.actor['id'] = owner
    assert visible(care)[0] == [str(owner)]
    care.actor.update(id=owner, permissions=['clinical.case_review'])
    assert care.ok(care.client.get(PATIENTS)) == [], 'another clinician sees nothing'


def test_database_hides_grants_from_other_roles(shared):
    dsn = os.environ.get('MODULE2_APP_TEST_DSN')
    if not dsn:
        pytest.skip('row policies need MODULE2_APP_TEST_DSN')
    shared.ok(share(shared, 'medications'), 201)
    with psycopg.connect(dsn, autocommit=True) as db:
        def rows(actor, *permissions):
            repo = DomainRepository(db, authenticated_actor=actor, permissions=permissions)
            return len(repo._all('SELECT id FROM msa.summary_shares WHERE user_id=%s', (shared.core.owner,)))
        assert rows(shared.hcp, 'clinical.case_review') == 1
        assert rows(shared.hcp, 'patient.workspace') == 0
        assert rows(uuid4(), 'clinical.case_review') == 0
