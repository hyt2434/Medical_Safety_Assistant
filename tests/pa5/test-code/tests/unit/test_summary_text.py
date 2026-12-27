"""PA5: the wording of the patient health summary (UC-12)."""
from datetime import date, datetime, timezone

import pytest

from patient_record import summary

EMPTY = {key: {'state': 'NOT_PROVIDED', 'items': [], 'updated_at': None} for key in summary.CATEGORIES}


def test_missing_allergies_are_stated_but_optional_groups_are_not():
    lines = summary._profile_lines(EMPTY)
    assert lines == ['Dị ứng: Chưa khai báo', 'Bệnh nền: Chưa khai báo']


def test_declared_items_keep_source_period_and_doubt():
    item = {'text': 'Loral 5 mg', 'source': 'DOCUMENT', 'uncertain': True, 'use_status': 'DISCONTINUED', 'start_date': '2026-05-01', 'end_date': '2026-06-01'}
    profile = {**EMPTY, 'medication_use': {'state': 'KNOWN', 'items': [item], 'updated_at': datetime(2026, 12, 26, 18, tzinfo=timezone.utc)}}
    lines = summary._profile_lines(profile)
    assert 'Thuốc đã và đang dùng: Loral 5 mg (đã ngừng, từ 01/05/2026, đến 01/06/2026, theo giấy tờ y tế, chưa chắc chắn)' in lines
    assert lines[-1] == 'Cập nhật 27/12/2026'  # Vietnam date


def test_medicine_line_leaves_out_what_is_unknown():
    row = {'medication_fields': {'name_raw': None, 'strength_raw': '5mg'}, 'confirmed_at': date(2026, 12, 27)}
    assert summary._medicine_line(row) == 'Thuốc chưa rõ tên 5mg (xác nhận 27/12/2026)'


def check(**changes):
    return {'finished_at': '2026-12-27', 'execution_status': 'COMPLETED', 'coverage': 'ASSESSED', 'outdated': False, **changes}


@pytest.mark.parametrize('assessment,findings,missing,expected', [
    (None, [], [], 'Chưa kiểm tra an toàn thuốc'),
    (check(), [], [], 'Chưa thấy cảnh báo, điều này không có nghĩa là an toàn'),
    (check(coverage='PARTIAL'), [], [], 'Chưa kiểm tra đủ do thiếu dữ liệu'),
    (check(execution_status='FAILED'), [], [], 'Lần kiểm tra bị lỗi, kết quả chưa đầy đủ'),
    (check(outdated=True), [], [], 'Danh sách thuốc đã thay đổi sau lần kiểm tra này'),
    (check(), [], ['Loral'], 'Chưa được kiểm tra: Loral'),
    (check(), [{'severity': 'MAJOR', 'finding_type': 'DDI', 'names': ['Hatacil 500', None]}], [], 'Nghiêm trọng: tương tác thuốc (Hatacil 500, Thuốc chưa rõ tên)')])
def test_safety_section_never_claims_safety(assessment, findings, missing, expected):
    assert expected in summary._safety_lines(assessment, findings, missing)


def test_adherence_counts_every_due_dose():
    assert 'Không có lần uống nào' in summary._adherence_lines([])[0]
    lines = summary._adherence_lines([{'status': s} for s in ('TAKEN', 'TAKEN', 'SKIPPED', 'MISSED', 'PENDING')])
    assert lines == ['30 ngày qua: đã uống 2/5 lần đến hạn', 'Bỏ qua: 1 lần', 'Quên hoặc chưa ghi nhận: 2 lần']
