"""UC-13 summary sharing: HTTP contract with real Auth and grant rules over a mocked repository.

Access, expiry and revocation run on real PostgreSQL in tests/integration/test_sharing.py.
"""
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock
from uuid import uuid4

import pytest

from apps.backend.api.app import app
from apps.backend.api.routes.domains import domain_repository
from module4_hcp.service import HcpService
from patient_record import sharing
from patient_record.sharing import SharingService
from shared.db.errors import DomainConflict
from tests.backend.test_rbac import client, login

SHARES, PATIENTS = '/api/v1/summary-shares', '/api/v1/hcp/patients'
AT = datetime(2026, 12, 20, 3, tzinfo=timezone.utc)
HCP = uuid4()
SECTIONS = [{'key': 'profile', 'title': 'Hồ sơ', 'text': 'A\nB'}, {'key': 'medications', 'title': 'Thuốc', 'text': 'C'}]


@pytest.fixture
def repo(monkeypatch):
    repo = Mock(owner=uuid4())
    repo.domain_transaction = nullcontext
    repo._all.return_value = []
    repo._owned.return_value = {'summary_content': {'sections': SECTIONS}}
    repo.share_summary.return_value = {'id': uuid4(), 'granted_at': AT, 'expires_at': None, 'consent_evidence': {}}
    monkeypatch.setattr(HcpService, 'providers', lambda self, hcp_id=None: [{'id': HCP}] if hcp_id == HCP else [])
    monkeypatch.setattr(sharing, 'account_names', lambda ids: {str(value): 'Synthetic name' for value in ids})
    app.dependency_overrides[domain_repository] = lambda: repo
    yield repo
    app.dependency_overrides.pop(domain_repository, None)


def body(**changes):
    return {'summary_id': str(uuid4()), 'hcp_id': str(HCP), 'sections': ['profile'], 'expires_in_days': 30, 'consent': True, **changes}


@pytest.mark.parametrize('days', [None, 1, 365])
def test_share_grants_only_chosen_sections_until_the_chosen_time(client, repo, days):
    login(client)
    request = body(sections=['medications', 'medications'], expires_in_days=days)
    response = client.post(SHARES, json=request)
    assert response.status_code == 201, response.text
    assert set(response.json()) == {'id', 'granted_at', 'expires_at'}
    summary, hcp, consent = repo.share_summary.call_args.args
    assert (str(summary), hcp, consent['schema']) == (request['summary_id'], HCP, 'consent.v1')
    options = repo.share_summary.call_args.kwargs
    assert options['sections'] == ['medications']
    if days is None:
        assert options['expires_at'] is None
    else:
        assert abs(options['expires_at'] - datetime.now(timezone.utc) - timedelta(days=days)) < timedelta(minutes=1)


def test_new_share_replaces_the_active_one_of_the_same_clinician(repo):
    old = uuid4()
    repo._all.return_value = [{'id': old}]
    SharingService(repo).share(uuid4(), HCP, ['profile'], None, True)
    repo.revoke_access.assert_called_once_with(old, summary=True)


@pytest.mark.parametrize('hcp,sections,consent,reason', [
    (uuid4(), ['profile'], True, 'active linked'), (HCP, ['profile', 'other'], True, 'sections'),
    (HCP, [], True, 'sections'), (HCP, ['profile'], False, 'consent')])
def test_unavailable_recipient_section_or_consent_creates_no_access(repo, hcp, sections, consent, reason):
    with pytest.raises(DomainConflict, match=reason):
        SharingService(repo).share(uuid4(), hcp, sections, None, consent)
    repo.share_summary.assert_not_called()
    repo.revoke_access.assert_not_called()


@pytest.mark.parametrize('changes', [{'consent': False}, {'sections': []}, {'sections': ['']}, {'expires_in_days': 0},
                                     {'expires_in_days': 366}, {'hcp_id': 'x'}, {'user_id': str(uuid4())}])
def test_invalid_request_is_refused(client, repo, changes):
    login(client)
    assert client.post(SHARES, json=body(**changes)).status_code == 422
    repo.share_summary.assert_not_called()


def test_patient_list_names_recipient_and_shared_titles(client, repo):
    login(client)
    repo._all.return_value = [{'id': uuid4(), 'hcp_id': HCP, 'summary_id': uuid4(), 'version': 2, 'sections': ['profile'],
        'granted_at': AT, 'expires_at': None, 'revoked_at': None, 'status': 'ACTIVE', 'shared': SECTIONS[:1]}]
    [row] = client.get(SHARES).json()
    assert (row['hcp_name'], row['sections'], row['status'], row['version']) == ('Synthetic name', ['Hồ sơ'], 'ACTIVE', 2)
    assert 'shared' not in row


def test_revoke_returns_only_the_revocation(client, repo):
    login(client)
    share = uuid4()
    repo.revoke_access.return_value = {'id': share, 'revoked_at': AT, 'consent_evidence': {}}
    assert set(client.post(f'{SHARES}/{share}/revoke').json()) == {'id', 'revoked_at'}
    repo.revoke_access.assert_called_once_with(share, summary=True)


def test_clinician_reads_shared_lines_without_record_references(client, repo):
    login(client, 'an', 'An-hcp-2026')
    patient, share = uuid4(), uuid4()
    repo._all.return_value = [{'id': share, 'user_id': patient, 'granted_at': AT, 'expires_at': None}]
    repo.shared_summary.return_value = {'as_of': '2026-12-20', 'sections': [{**SECTIONS[0], 'source_keys': ['x']}]}
    [row] = client.get(PATIENTS).json()
    assert (row['id'], row['full_name']) == (str(patient), 'Synthetic name')
    assert client.get(f'{PATIENTS}/{patient}/summary').json() == {
        'as_of': '2026-12-20', 'sections': [{'key': 'profile', 'title': 'Hồ sơ', 'lines': ['A', 'B']}]}
    repo.shared_summary.assert_called_once_with(share)


def test_no_active_grant_shows_nothing(repo):
    with pytest.raises(PermissionError):
        SharingService(repo).patient_summary(uuid4())
    repo.shared_summary.assert_not_called()


def test_each_side_needs_its_own_role(client, repo):
    def patient_side():
        return {client.get(SHARES).status_code, client.post(SHARES, json=body()).status_code,
                client.post(f'{SHARES}/{uuid4()}/revoke').status_code}

    def clinician_side():
        return {client.get(PATIENTS).status_code, client.get(f'{PATIENTS}/{uuid4()}/summary').status_code}
    assert patient_side() == clinician_side() == {401}
    login(client)
    assert clinician_side() == {403}
    login(client, 'an', 'An-hcp-2026')
    assert patient_side() == {403}
    login(client, 'ha', 'Ha-admin-2026')
    assert patient_side() == clinician_side() == {403}
    repo._all.assert_not_called()
