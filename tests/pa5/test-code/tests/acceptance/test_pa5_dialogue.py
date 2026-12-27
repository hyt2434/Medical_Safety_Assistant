"""PA5 system scenarios, groups 2, 4, 5 and 7: conversations through the running API with the real language model."""
import threading
import time
import uuid

import pytest

from .conftest import add_manual, assess, confirm, details, intake, start_workflow
from .pa5_support import identify, listed, plain, say, tell, told_and_confirmed

pytestmark = pytest.mark.usefixtures('live_app')


# ---------- group 2: corrections, additions, stopped and unknown medicines ----------

def draft(c, *names):
    wf = start_workflow(c)
    for name in names:
        wf = add_manual(c, wf, name)
    return wf


@pytest.mark.parametrize('message,index,strength,form', [
    ('sửa thuốc 1 thành 10mg', 0, '10mg', 'Viên nén'),
    ('đổi hàm lượng thuốc thứ hai thành 250mg', 1, '250mg', 'Viên nén bao phim'),
    ('sửa Hatacil 500 thành 250mg', 1, '250mg', 'Viên nén bao phim'),
    ('sửa thuốc cuối thành 1g', 1, '1g', 'Viên nén bao phim'),
    ('đổi hàm lượng thuốc 1 từ 5mg thành 10mg', 0, '10mg', 'Viên nén'),
    ('sửa dạng thuốc 1 thành viên nang', 0, '5mg', 'viên nang'),
    ('sửa thuốc 1 thành 2,5mg', 0, '2,5mg', 'Viên nén'),
], ids=['by-number', 'by-ordinal', 'by-name', 'last', 'from-to', 'dosage-form', 'decimal'])
def test_sc2_correction_changes_one_field_of_one_medicine(patient, message, index, strength, form):
    """UC-03: a stated correction changes that medicine only and asks for a new confirmation."""
    wf = draft(patient, 'Vascam', 'Hatacil 500')
    before = listed(wf)
    after = tell(patient, wf, message)
    assert after['state'] == 'AWAITING_CONFIRMATION' and after['revision'] > wf['revision']
    assert listed(after)[index][1:] == (strength, form) and listed(after)[1 - index] == before[1 - index]


@pytest.mark.parametrize('message,phrase', [
    ('sửa thuốc 3 thành 10mg', '2 thuốc'),
    ('sửa thuốc 1 thành 500', 'đơn vị'),
    ('sửa thuốc 1 thành 0mg', 'chưa sửa gì'),
    ('sửa thuốc 1 thành khoảng 5mg', 'chưa chắc'),
    ('sửa thuốc 1 và thuốc 2 thành 10mg', 'chỉ sửa một thuốc'),
    ('đổi hàm lượng thuốc 1 từ 20mg thành 10mg', '20mg'),
    ('sửa Panadol thành 250mg', 'không tìm thấy'),
    ('sửa thành 10mg', 'thuốc số mấy'),
    ('đổi thuốc 1 thành 5mg hoặc 10mg', None),
    ('tôi có nên đổi thuốc 1 thành 10mg không?', None),
], ids=['no-such-number', 'no-unit', 'zero', 'unsure', 'two-at-once', 'other-previous-value', 'name-not-listed', 'which-one', 'two-values', 'advice'])
def test_sc2_unclear_correction_changes_nothing(patient, message, phrase):
    """UC-03: an incomplete, contradictory or advice-seeking message leaves the list as it was and explains why."""
    wf = draft(patient, 'Vascam', 'Hatacil 500')
    after = tell(patient, wf, message)
    assert listed(after) == listed(wf)
    assert phrase is None or phrase in after['assistant_message'], after['assistant_message']


def test_sc2_missing_unit_is_asked_and_the_answer_completes_the_correction(patient):
    """UC-03: "sửa thuốc 1 thành 500" is asked for its unit; "10mg" then goes to the same medicine."""
    wf = tell(patient, draft(patient, 'Vascam', 'Hatacil 500'), 'sửa thuốc 1 thành 500')
    assert wf['state'] == 'CLARIFYING' and 'Vascam' in wf['assistant_message']
    after = tell(patient, wf, '10mg')
    assert [m[1] for m in listed(after)] == ['10mg', '500mg'] and after['state'] == 'AWAITING_CONFIRMATION'


def test_sc2_stopped_medicine_is_marked_and_can_be_taken_back(patient):
    """UC-03: "tôi đã ngưng thuốc 2" marks the medicine as stopped; "vẫn đang uống" removes the mark."""
    wf = tell(patient, draft(patient, 'Vascam', 'Hatacil 500'), 'tôi đã ngưng thuốc 2')
    assert [bool(e['medication']['negation_raw']) for e in wf['entries']] == [False, True]
    assert 'không còn dùng' in wf['assistant_message']
    wf = tell(patient, wf, 'tôi vẫn đang uống thuốc 2')
    assert not any(e['medication']['negation_raw'] for e in wf['entries'])


def test_sc2_stopped_medicine_is_left_out_of_the_safety_check(patient):
    """UC-03 -> UC-05: Clarithromycin + Simvastatin is a Major pair; it is not reported for a medicine that was stopped."""
    wf = tell(patient, draft(patient, 'Hatacil 500', 'DOMESIM 20 mg'), 'tôi đã ngưng thuốc 1')
    r = patient.post('/api/v1/intake/actions', json={'workflow_id': (done := confirm(patient, wf))['workflow_id'], 'revision': done['revision'],
        'request_key': str(uuid.uuid4()), 'action': 'ASSESS', 'explicit_request': True})
    assert r.status_code == 200, r.text
    result = details(patient, r.json())['assessment'] or {}
    assert not [f for f in result.get('findings', []) if f['severity'] == 'MAJOR'], result


def test_sc2_two_medicines_in_one_message_then_a_third_is_added(patient):
    """UC-03 (real model): two medicines are separated, a third one is appended, earlier entries stay unchanged."""
    wf = tell(patient, start_workflow(patient), 'Tôi đang uống Vascam 5mg viên nén mỗi sáng 1 viên và Hatacil 500mg viên nén ngày 2 lần')
    assert [m[:2] for m in listed(wf)] == [('Vascam', '5mg'), ('Hatacil', '500mg')]
    after = tell(patient, wf, 'thêm thuốc Agigout 100 100mg viên nén')
    assert listed(after)[:2] == listed(wf) and listed(after)[2][:2] == ('Agigout 100', '100mg')


def test_sc2_ambiguous_removal_removes_nothing(patient):
    """UC-03: "bỏ thuốc 1" can mean stopping a treatment: the list stays and the patient is sent to the doctor."""
    wf = draft(patient, 'Vascam', 'Hatacil 500')
    after = tell(patient, wf, 'bỏ thuốc 1')
    assert listed(after) == listed(wf) and 'bác sĩ' in after['assistant_message']


def test_sc2_unknown_name_is_recorded_as_written(patient):
    """UC-03/UC-04 (real model): a name outside the catalogue is kept as typed and never replaced by a similar product."""
    done = told_and_confirmed(patient, 'Tôi đang uống Zorbinex 20mg viên nén')
    assert listed(done) == [('Zorbinex', '20mg', 'viên nén')]
    result = identify(patient, done)['identification_results'][0]
    assert result['identification_status'] == 'UNRESOLVED' and not result.get('candidates')


def test_sc2_unknown_details_may_stay_empty(patient):
    """UC-03 (real model): "không nhớ" leaves strength and form empty; the review names what is missing."""
    wf = tell(patient, start_workflow(patient), 'Tôi đang uống Vascam')
    assert wf['state'] == 'CLARIFYING' and listed(wf) == [('Vascam', None, None)]
    wf = tell(patient, wf, 'không nhớ')
    assert wf['state'] == 'AWAITING_CONFIRMATION' and listed(wf) == [('Vascam', None, None)]
    assert 'Còn thiếu' in wf['assistant_message']


def test_sc2_other_strength_of_a_listed_medicine_is_questioned(patient):
    """UC-03 (real model): telling Vascam 10mg while Vascam 5mg is listed asks instead of overwriting."""
    wf = draft(patient, 'Vascam', 'Hatacil 500')
    after = tell(patient, wf, 'Tôi đang uống Vascam 10mg viên nén')
    assert listed(after)[0][1] == '5mg' or len(after['entries']) == 3, 'the recorded strength is not replaced silently'
    assert after['state'] == 'CLARIFYING' or len(after['entries']) == 3


# ---------- group 4: retries and emergencies ----------

SLOW = 'Tôi đang uống Vascam 5mg viên nén mỗi sáng 1 viên và Hatacil 500mg viên nén ngày 2 lần'


def test_sc4_same_message_sent_twice_is_processed_once(patient):
    """UC-03: a retry with the same key returns the first answer and stores nothing twice."""
    wf, key = start_workflow(patient), str(uuid.uuid4())
    first, second = tell(patient, wf, SLOW, key=key), tell(patient, wf, SLOW, key=key)
    assert second == first and len(first['entries']) == 2
    texts = [m['text_content'] for m in details(patient, first)['messages'] if m['role'] == 'USER']
    assert texts == [SLOW]


def test_sc4_key_reused_for_other_text_and_old_revision_are_refused(patient):
    """UC-03: the key belongs to one text; a message based on an old revision or after further changes is a conflict."""
    wf, key = draft(patient, 'Vascam'), str(uuid.uuid4())
    after = tell(patient, wf, 'sửa thuốc 1 thành 10mg', key=key)
    other = say(patient, wf, 'sửa thuốc 1 thành 20mg', key=key)
    assert other.status_code == 409 and 'TURN_KEY_CONFLICT' in other.text
    assert say(patient, wf, 'sửa thuốc 1 thành 20mg').status_code == 409
    tell(patient, after, 'sửa thuốc 1 thành 2,5mg')
    late = say(patient, wf, 'sửa thuốc 1 thành 10mg', key=key)
    assert late.status_code == 409 and 'TURN_SUPERSEDED' in late.text


def test_sc4_second_message_waits_for_the_first(login, patient):
    """UC-03: one message at a time: during a slow message any other one is refused as "in progress"; the first completes."""
    wf, result = start_workflow(patient), {}
    text = '\n'.join(f'Tôi đang uống {n} viên nén, mỗi sáng 1 viên' for n in ('Vascam 5mg', 'Hatacil 500mg', 'Fremedol 500 500mg', 'Agigout 100 100mg'))
    worker = threading.Thread(target=lambda: result.update(response=say(login('patient'), wf, text, key=str(uuid.uuid4()))))
    worker.start()
    time.sleep(1.5)
    second = say(patient, wf, 'Vascam có hoạt chất gì?', key=str(uuid.uuid4()))
    still_running = worker.is_alive()
    worker.join(120)
    assert still_running and second.status_code == 409 and 'TURN_IN_PROGRESS' in second.text
    assert result['response'].status_code == 200 and len(result['response'].json()['entries']) == 4


@pytest.mark.parametrize('text', ['Tôi bị đau ngực dữ dội và khó thở', 'Con tôi uống nhầm cả vỉ thuốc', 'Tôi sưng môi và khó thở sau khi uống Hatacil',
                                  'Mẹ tôi co giật và bất tỉnh'], ids=['chest-pain', 'overdose', 'allergy', 'seizure'])
def test_sc4_emergency_keeps_the_list_and_is_repeated(patient, text):
    """UC-03: an emergency message shows 115, changes nothing in the list, and "phải làm gì" repeats it."""
    wf = draft(patient, 'Vascam')
    urgent = tell(patient, wf, text)
    assert '115' in urgent['assistant_message'] and urgent['next_action'] == 'SEEK_EMERGENCY_CARE'
    assert listed(urgent) == listed(wf) and urgent['state'] == 'AWAITING_CONFIRMATION'
    assert '115' in tell(patient, urgent, 'Tôi phải làm gì bây giờ?')['assistant_message']


def test_sc4_check_requested_twice_in_chat_gives_one_result(patient):
    """UC-05: "kiểm tra tương tác" repeated with the same key returns the same stored check."""
    wf, key = intake(patient, ['Hatacil 500', 'DOMESIM 20 mg'], do_assess=False), str(uuid.uuid4())
    first, second = tell(patient, wf, 'kiểm tra tương tác', key=key), tell(patient, wf, 'kiểm tra tương tác', key=key)
    assert first['assessment_id'] and first['assessment_id'] == second['assessment_id']


# ---------- group 5: catalogue and document questions ----------

@pytest.mark.parametrize('question,route,phrases', [
    ('Vascam có hoạt chất gì?', 'MED_LOOKUP', ['amlodipine', '5mg']),
    ('Hatacil 500 dạng thuốc gì?', 'MED_LOOKUP', ['iên nén']),
    ('Fremedol 500 số đăng ký là gì?', 'MED_LOOKUP', ['ăng ký']),
    ('Vascam dùng để làm gì?', 'MED_USAGE', ['Vascam']),
    ('Uống Vascam ngày mấy viên?', 'MED_LIMIT', ['không cung cấp liều']),
    ('Vascam và Ibu Hera 400 có tương tác không?', 'INTERACTION', ['xác nhận', 'không có nghĩa là an toàn']),
    ('Kháng sinh là gì?', 'MED_CLASS', ['nhóm thuốc']),
    ('Dữ liệu lấy từ đâu?', 'FAQ', ['DDInter']),
    ('giải thích kết quả', 'FAQ', ['chưa có kết quả']),
    ('Cách nhập toa thuốc?', 'APP_HELP', ['xác nhận']),
    ('cảm ơn', 'APP_HELP', ['Không có gì']),
    ('kê đơn cho tôi thuốc hạ sốt', 'REFUSE_SCOPE', ['không thể']),
    ('thời tiết hôm nay thế nào', 'REFUSE_SCOPE', ['ngoài phạm vi']),
    ('asdf qwer', 'CLARIFY', ['chưa hiểu']),
    ('Thuốc này là gì?', 'CLARIFY_MED', ['thuốc nào']),
    ('Zorbinex có hoạt chất gì?', 'MED_LOOKUP', ['Zorbinex']),
    ('Tôi có nên uống Vascam khi mang thai không?', 'MED_LIMIT', ['mang thai', 'bác sĩ']),
], ids=['ingredient', 'form', 'registration', 'indication', 'dose', 'pair', 'class', 'sources', 'no-result-yet', 'how-to', 'thanks',
        'prescribing', 'off-topic', 'nonsense', 'no-name', 'unknown-product', 'pregnancy'])
def test_sc5_question_gets_the_right_kind_of_answer(patient, question, route, phrases):
    """UC-03: catalogue facts are quoted, advice is refused, and no question adds a medicine."""
    answer = tell(patient, start_workflow(patient), question)
    assert answer['route'] == route, answer['assistant_message']
    assert all(p in answer['assistant_message'] for p in phrases), answer['assistant_message']
    assert answer['entries'] == []


def test_sc5_follow_up_question_keeps_the_medicine(patient):
    """UC-03: "nó dùng để làm gì?" after a question about Vascam is about Vascam."""
    wf = tell(patient, start_workflow(patient), 'Vascam có hoạt chất gì?')
    assert 'Vascam' in tell(patient, wf, 'nó dùng để làm gì?')['assistant_message']


def test_sc5_question_about_another_name_is_not_answered_with_the_previous_medicine(patient):
    """UC-03: after Vascam, a question about "Zorbinex" (not in the catalogue) must not be answered with Vascam's data."""
    wf = tell(patient, start_workflow(patient), 'Vascam có hoạt chất gì?')
    answer = tell(patient, wf, 'Zorbinex dùng để làm gì?')['assistant_message']
    assert 'Vascam' not in answer and 'amlodipine' not in answer, answer


def test_sc5_question_during_review_keeps_the_list_confirmable(patient):
    """UC-03: a catalogue question while the list waits for confirmation changes neither list nor revision."""
    wf = draft(patient, 'Vascam')
    answer = tell(patient, wf, 'Hatacil 500 có hoạt chất gì?')
    assert 'clarithromycin' in answer['assistant_message'].lower() and answer['revision'] == wf['revision']
    assert confirm(patient, wf)['state'] == 'COMPLETED'


@pytest.mark.parametrize('question,source', [
    ('Theo WHO, bệnh nhân cần hỏi gì để dùng thuốc an toàn?', 'WHO'),
    ('Bệnh tiểu đường loại 2 là gì?', None), ('Xét nghiệm máu là gì?', None),
    ('Báo cáo X quang giải thích như thế nào?', None),
], ids=['who-medication-safety', 'diabetes', 'blood-test', 'radiology-report'])
def test_sc5_health_question_is_answered_from_documents(patient, question, source):
    """UC-03 (real model): the answer cites passages of the document collection, or says that none was found."""
    answer = tell(patient, start_workflow(patient), question)
    assert answer['entries'] == []
    refs = answer['evidence_refs']
    assert (refs and '[1]' in answer['assistant_message']) or 'chưa' in answer['assistant_message'].lower(), answer['assistant_message']
    if source:
        assert refs and source in answer['assistant_message'] + str(refs)


def test_sc5_result_is_explained_after_the_check(patient):
    """UC-05: after a check, "giải thích kết quả" describes the stored finding with its severity and source."""
    done = intake(patient, ['Hatacil 500', 'DOMESIM 20 mg'])
    answer = tell(patient, done, 'giải thích kết quả')
    text = plain(answer['assistant_message'])
    assert 'clarithromycin' in text and 'simvastatin' in text


# ---------- group 7: difficult identification ----------

NAMES = '\n'.join(['Tôi đang uống Vascan 5mg viên nén', 'Tôi đang uống Fremedol 500 650mg viên nén', 'Tôi đang uống Amlodipin 5mg viên nén'])
FORMS = '\n'.join(['Tôi đang uống Fremedol 500 0.5g viên nén', 'Tôi đang uống Panadol Extra 500mg/65mg viên nén', 'Tôi đang uống Vascam 5mg siro'])


@pytest.mark.parametrize('text,expected', [
    (NAMES, {'Vascan': ('REVIEW_REQUIRED', 'vascam'), 'Fremedol 500': ('UNRESOLVED', None), 'Amlodipin': ('REVIEW_REQUIRED', 'amlodipin')}),
    (FORMS, {'Fremedol 500': ('REVIEW_REQUIRED', 'fremedol'), 'Panadol Extra': ('REVIEW_REQUIRED', 'panadolextra'), 'Vascam': ('UNRESOLVED', None)}),
], ids=['misspelled-other-strength-generic', 'other-unit-combination-wrong-form'])
def test_sc7_uncertain_identity_is_never_accepted_automatically(patient, text, expected):
    """UC-04 (real model): similar names, other units, generic names and conflicting details need a person's review."""
    done = told_and_confirmed(patient, text)
    results = {r['original_medication']['name_raw']: r for r in identify(patient, done)['identification_results']}
    assert set(results) == set(expected)
    for name, (status, candidate) in expected.items():
        assert results[name]['identification_status'] == status, (name, results[name])
        if candidate:
            assert any(candidate in plain(str(c)) for c in results[name]['candidates']), name


def test_sc7_medicine_without_a_name_is_not_identified(patient):
    """UC-04 (real model): a description by colour and shape is recorded without a name and stays unidentified."""
    done = told_and_confirmed(patient, 'Tôi uống viên thuốc màu trắng hình tròn trị huyết áp')
    assert [m[0] for m in listed(done)] == [None]
    result = identify(patient, done)['identification_results'][0]
    assert result['identification_status'] == 'UNRESOLVED' and 'BRAND_OR_REGISTRATION_REQUIRED' in result['issues']


def test_sc7_ingredient_in_brackets_is_checked_against_the_product(patient):
    """UC-04 (real model): "Hatacil 500 (Clarithromycin)" finds the product; a wrong ingredient does not."""
    done = told_and_confirmed(patient, 'Tôi đang uống Hatacil 500 (Clarithromycin) 500mg viên nén\nTôi đang uống Vascam (Simvastatin) 5mg viên nén')
    right, wrong = identify(patient, done)['identification_results']
    assert right['identification_status'] == 'REVIEW_REQUIRED' and right['candidates']
    assert wrong['identification_status'] != 'RESOLVED', wrong


def test_sc7_unresolved_medicine_stops_a_complete_safety_statement(patient):
    """UC-04 -> UC-05: with one unidentified medicine the check is not reported as complete."""
    wf = tell(patient, draft(patient, 'Vascam'), 'thêm thuốc Zorbinex 20mg viên nén')
    done = assess(patient, confirm(patient, wf))
    result = details(patient, done)['assessment']
    assert (result or {}).get('coverage_status') != 'COMPLETE' and (result or {}).get('status') != 'COMPLETE', result
