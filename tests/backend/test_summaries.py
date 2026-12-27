"""UC-12 health summary: wording rules, HTTP contract with real Auth, and confirmation over a mocked repository.

Drafting runs on real PostgreSQL in tests/integration/test_summaries.py.
"""
from contextlib import nullcontext
from datetime import datetime, timezone
from unittest.mock import Mock
from uuid import uuid4

import pytest

from apps.backend.api.app import app
from apps.backend.api.routes.domains import domain_repository
from patient_record import summary
from patient_record.summary import CATEGORIES, NoSummaryData, SummaryService
from shared.db.errors import DomainConflict
from tests.backend.test_rbac import client, login

AT = datetime(2026, 12, 20, 18, tzinfo=timezone.utc)  # 21/12 in Vietnam
URL = '/api/v1/summaries'
SOURCE = {'key': 'assessment', 'kind': 'ASSESSMENT', 'id': str(uuid4()), 'digest': 'a' * 64, 'scope': ''}
SNAPSHOT = {'key': 'checked-medicines', 'kind': 'SNAPSHOT', 'id': str(uuid4()), 'digest': 'b' * 64, 'scope': ''}


def record(state='NOT_PROVIDED', items=(), updated_at=None):
    return {'state': state, 'items': list(items), 'version': None, 'updated_at': updated_at}


def assessment(**changes):
    return {'finished_at': AT, 'execution_status': 'COMPLETED', 'coverage': 'ASSESSED', 'outdated': False, 'profile_changed': False, **changes}


def saved(**changes):
    return {'id': uuid4(), 'version_no': 1, 'confirmed_at': AT, 'workflow_id': uuid4(), 'confirmation_digest': 'c' * 64,
            'source_manifest': {'sources': [SOURCE, SNAPSHOT]},
            'summary_content': {'as_of': '2026-12-21', 'limitations': [], 'sections': [
                {'key': 'profile', 'title': 'Thông tin sức khỏe', 'text': 'A\nB', 'source_keys': []}]}, **changes}


@pytest.fixture
def repo(monkeypatch):
    repo = Mock(owner=uuid4())
    repo.domain_transaction = nullcontext
    repo._one.return_value = None
    repo._all.return_value = []
    repo._owned.return_value = {'context': {'draft': {'source_manifest': {'sources': [SOURCE, SNAPSHOT]}}}}
    repo.confirm_summary.return_value = saved()
    monkeypatch.setattr(SummaryService, '_build', lambda self: ({}, {'sources': [SNAPSHOT, SOURCE]}))
    app.dependency_overrides[domain_repository] = lambda: repo
    yield repo
    app.dependency_overrides.pop(domain_repository, None)


def body(**changes):
    return {'workflow_id': str(uuid4()), 'draft_revision': 2, 'digest': 'c' * 64, 'request_key': str(uuid4()), 'confirm': True, **changes}


def test_profile_lines_keep_source_uncertainty_and_missing_answers():
    profile = {key: record() for key in CATEGORIES}
    profile['allergies'] = record('KNOWN', [{'text': 'Penicillin', 'source': 'CLINICIAN', 'uncertain': True}], AT)
    profile['medication_use'] = record('KNOWN', [{'text': 'Aspirin', 'source': 'SELF', 'uncertain': False,
        'use_status': 'DISCONTINUED', 'start_date': '2026-05-02', 'end_date': None}])
    profile['lifestyle'] = record('NONE_REPORTED')
    assert summary._profile_lines(profile) == [
        'Dị ứng: Penicillin (bác sĩ cho biết, chưa chắc chắn)', 'Bệnh nền: Chưa khai báo',
        'Thuốc đã và đang dùng: Aspirin (đã ngừng, từ 02/05/2026, tự khai)', 'Gia đình và lối sống: Không có',
        'Cập nhật 21/12/2026']


@pytest.mark.parametrize('changes,missing,expected', [
    ({}, [], 'Chưa thấy cảnh báo, điều này không có nghĩa là an toàn'),
    ({'coverage': 'PARTIAL'}, [], 'Chưa kiểm tra đủ do thiếu dữ liệu'),
    ({'coverage': 'UNASSESSED'}, [], 'Chưa kiểm tra đủ do thiếu dữ liệu'),
    ({'execution_status': 'FAILED', 'coverage': 'PARTIAL'}, [], 'Lần kiểm tra bị lỗi, kết quả chưa đầy đủ'),
    ({'outdated': True}, [], 'Danh sách thuốc đã thay đổi sau lần kiểm tra này'),
    ({'profile_changed': True}, [], 'Thông tin sức khỏe đã thay đổi sau lần kiểm tra này'),
    ({}, ['Panadol'], 'Chưa được kiểm tra: Panadol')])
def test_safety_lines_never_hide_a_limit(changes, missing, expected):
    lines = summary._safety_lines(assessment(**changes), [], missing)
    assert lines[0] == 'Kiểm tra ngày 21/12/2026' and expected in lines
    if changes.get('coverage'):
        assert not any('Chưa thấy cảnh báo' in line for line in lines)


def test_findings_are_named_and_no_assessment_is_stated():
    finding = {'severity': 'MAJOR', 'finding_type': 'DDI', 'names': ['Clopidogrel', '']}
    lines = summary._safety_lines(assessment(), [finding], [])
    assert lines[1:] == ['Nghiêm trọng: tương tác thuốc (Clopidogrel, Thuốc chưa rõ tên)']
    assert summary._safety_lines(None, [], []) == ['Chưa kiểm tra an toàn thuốc']


def test_adherence_separates_skipped_and_unrecorded_doses():
    doses = [{'status': status} for status in ('TAKEN', 'TAKEN', 'SKIPPED', 'MISSED', 'PENDING')]
    assert summary._adherence_lines(doses) == ['30 ngày qua: đã uống 2/5 lần đến hạn', 'Bỏ qua: 1 lần', 'Quên hoặc chưa ghi nhận: 2 lần']
    assert summary._adherence_lines(doses[:1]) == ['30 ngày qua: đã uống 1/1 lần đến hạn']
    assert summary._adherence_lines([]) == ['Không có lần uống nào đến hạn trong 30 ngày qua']


def test_confirm_extends_the_latest_summary_with_the_checked_medicines(client, repo):
    login(client)
    latest = {'id': uuid4()}
    repo._one.side_effect = [None, latest]
    request = body()
    response = client.post(URL + '/confirm', json=request)
    assert response.status_code == 201, response.text
    assert response.json()['sections'] == [{'key': 'profile', 'title': 'Thông tin sức khỏe', 'lines': ['A', 'B']}]
    call = repo.confirm_summary.call_args
    assert [str(value) for value in call.args] == [request['workflow_id'], request['digest'], '2', request['request_key']]
    assert call.kwargs == {'explicit_confirmation': True, 'supersedes': latest['id'],
                           'snapshot': SNAPSHOT['id'], 'assessment': SOURCE['id']}


def test_repeated_confirmation_returns_the_saved_summary_once(repo):
    row = repo._one.return_value = saved()
    service = SummaryService(repo)
    assert service.confirm(row['workflow_id'], 2, row['confirmation_digest'], uuid4(), True)['id'] == row['id']
    with pytest.raises(DomainConflict, match='reused'):
        service.confirm(uuid4(), 2, row['confirmation_digest'], uuid4(), True)
    repo.confirm_summary.assert_not_called()


@pytest.mark.parametrize('context', [{}, {'draft': {'source_manifest': {'sources': [SOURCE]}}}])
def test_changed_records_or_missing_draft_need_a_new_draft(repo, context):
    repo._owned.return_value = {'context': context}
    with pytest.raises(DomainConflict, match='create the draft again'):
        SummaryService(repo).confirm(uuid4(), 2, 'c' * 64, uuid4(), True)
    repo.confirm_summary.assert_not_called()


def test_overview_reports_newer_records(client, repo, monkeypatch):
    login(client)
    assert client.get(URL).json() == {'latest': None, 'outdated': False, 'versions': []}
    row = saved()
    repo._all.return_value, repo._owned.return_value = [row], row
    assert client.get(URL).json()['outdated'] is False
    repo._owned.return_value = {**row, 'source_manifest': {'sources': [SOURCE]}}
    assert client.get(URL).json()['outdated'] is True


def test_no_data_has_its_own_error_code(client, repo, monkeypatch):
    login(client)
    monkeypatch.setattr(SummaryService, '_build', Mock(side_effect=NoSummaryData('nothing')))
    response = client.post(URL + '/draft')
    assert response.status_code == 409 and response.json()['error']['code'] == 'NO_SUMMARY_DATA'
    repo.create_workflow.assert_not_called()


@pytest.mark.parametrize('changes', [{'confirm': False}, {'digest': 'x'}, {'draft_revision': 0}, {'workflow_id': '1'}, {'content': {}}])
def test_invalid_confirmation_is_refused(client, repo, changes):
    login(client)
    assert client.post(URL + '/confirm', json=body(**changes)).status_code == 422
    repo.confirm_summary.assert_not_called()


def test_only_a_signed_in_patient_has_access(client, repo):
    def statuses():
        return {client.get(URL).status_code, client.get(f'{URL}/{uuid4()}').status_code,
                client.post(URL + '/draft').status_code, client.post(URL + '/confirm', json=body()).status_code}
    assert statuses() == {401}
    for account, password in [('an', 'An-hcp-2026'), ('ha', 'Ha-admin-2026')]:
        login(client, account, password)
        assert statuses() == {403}
    repo._all.assert_not_called()
