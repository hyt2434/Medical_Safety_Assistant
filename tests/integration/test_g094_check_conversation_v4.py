"""G9.4 on real PostgreSQL, the real catalogue and the real DDInter files: a safety check from the first word to the follow-up questions.

Opt-in (MODULE2_TEST_DSN), like the other real-data tests. The provider refuses every call, so each turn here is answered
without the language model. Medicines are products of the public catalogue; the patients are synthetic and removed.
"""
from uuid import uuid4

import pytest

from module1_intake.nlp.interfaces.application import ApplicationService, ConfirmationRequest, TurnRequest
from module1_intake.nlp.models import Intent
from module1_intake.nlp.presentation import messages_vi as M
from module1_intake.nlp.qa_pipeline.catalog import CatalogLookup, load_index
from module1_intake.nlp.understanding.providers import MockProvider
from shared.db import CoreRepository
from tests.db_cleanup import isolated_core_owner
from tests.integration.test_module2_core import postgres_repo  # noqa: F401 (guarded fixture)
from tests.integration.test_module3_real_e2e import ddinter  # noqa: F401
from tests.unit.test_g086_per_medicine import med
from tests.unit.test_nlp import scripted

TWO = 'Tôi đang uống Clopida 75mg viên nén bao phim và Ometift 20mg viên nang cứng, kiểm tra tương tác giúp tôi'
THREE = 'Tôi đang uống Clopida, Ometift và Vascam, kiểm tra tương tác giúp tôi'


class NoModel:
    name = 'no-model'

    def infer(self, *args, **kwargs):
        raise AssertionError('This turn needs no language model')
    generate_structured = infer


@pytest.fixture(scope='module')
def catalog():
    return CatalogLookup(load_index())


@pytest.fixture
def patient(postgres_repo, ddinter, catalog):  # noqa: F811
    db = postgres_repo.db
    build = next((r[0] for r in db.execute('''SELECT dataset_build FROM msa_ref.medications WHERE msa.published(dataset_build)
        GROUP BY dataset_build HAVING count(*)=10670''')), None)
    if build is None:
        pytest.skip('No published real reference build in this test database')
    with isolated_core_owner(db) as owner:
        yield Patient(db, owner, build, ddinter, catalog)


class Patient:
    """One patient; every message is a new request, as in the web application."""
    def __init__(self, db, owner, build, dataset, catalog):
        self.db, self.owner, self.values = db, owner, dict(dataset_build=build, dataset=dataset, catalog=catalog, data_context='SYNTHETIC_TEST')
        self.new()

    def app(self, **values):
        return ApplicationService(CoreRepository(self.db, authenticated_owner=self.owner), NoModel(), **{**self.values, **values})

    def new(self):
        self.reply = self.app().start(task=Intent.ADD_MEDICATION)

    def request(self, text):
        return TurnRequest(workflow_id=self.reply.workflow_id, revision=self.reply.revision, text=text, request_key=uuid4())

    def say(self, *texts):
        for text in texts:
            self.reply = self.app().send(self.request(text))
        return self.reply.assistant_message

    def count(self, table):
        return self.db.execute(f'SELECT count(*) FROM msa.{table} WHERE user_id=%s', (self.owner,)).fetchone()[0]

    @property
    def checks(self):
        return self.count('safety_assessments')

    @property
    def names(self):
        return [e.medication.name_raw for e in self.reply.entries]

    @property
    def chips(self):
        return [o for b in self.reply.display_blocks if b['type'] == 'chips' for o in b['options']]


def test_a_check_takes_three_messages_and_one_confirmation(patient):
    assert patient.say('Kiểm tra tương tác giúp tôi.') == M.CHECK_WHICH_MEDICINES
    review = patient.say('Clopida 75mg và Ometift 20mg')
    assert patient.reply.state == 'AWAITING_CONFIRMATION' and patient.names == ['Clopida', 'Ometift'] and patient.checks == 0
    assert 'Khớp với danh mục: Clopida, 75mg' in review and patient.chips == [M.CHIP_CONFIRM_CHECK]
    request = patient.request('xác nhận')
    reply = patient.app().send(request)
    assert reply.state == 'COMPLETED' and reply.assessment_id and reply.action_authorized and patient.checks == 1
    assert reply.assistant_message.startswith(M.CHECK_SAVED + '\n' + M.CHECK_URGENT.format(count=1)) and 'nghiêm trọng' in reply.assistant_message
    assert patient.app().send(request) == reply and patient.checks == 1  # The same message again: the stored answer.
    details = patient.app().details(reply.workflow_id)
    assert {'type': 'chips', 'options': [M.CHIP_WHY, M.CHIP_NEXT]} in details['messages'][-1]['display_blocks']
    assert [m['text_content'] for m in details['messages'] if m['role'] == 'USER'][-1] == 'xác nhận'


@pytest.mark.parametrize('text', ['kiểm tra tương tác', 'Hai thuốc này có nguy hiểm không?', 'Tại sao hai thuốc này tương tác?', 'ok kiểm tra đi', 'Clopida và Ometift'])
def test_nothing_is_checked_or_confirmed_without_an_explicit_confirmation(patient, text):
    patient.say(TWO, text)
    assert patient.reply.state == 'AWAITING_CONFIRMATION' and patient.checks == 0
    assert not patient.reply.action_authorized and patient.count('medication_entry_versions') == 2
    patient.say('Xác nhận và kiểm tra')
    assert patient.checks == 1


@pytest.mark.parametrize('broken', ['module1_intake.nlp.interfaces.application.ApplicationService.execute',
                                    'module1_intake.nlp.interfaces.application.assess_confirmed_snapshot'])
def test_a_check_that_was_cut_off_is_finished_by_the_same_message(patient, broken, monkeypatch):
    patient.say(TWO)
    request = patient.request('xác nhận')
    with monkeypatch.context() as patch:
        patch.setattr(broken, lambda *a, **k: (_ for _ in ()).throw(ConnectionError('cut off')))
        with pytest.raises(ConnectionError):
            patient.app().send(request)
    # The list is confirmed, nothing is assessed, and the open message is offered again after a reload.
    details = patient.app().details(request.workflow_id)
    assert details['review']['state'] == 'COMPLETED' and patient.checks == 0
    assert details['pending_message'] == {'text': 'xác nhận', 'revision': request.revision}
    with pytest.raises(ValueError):
        patient.app().send(TurnRequest(workflow_id=request.workflow_id, revision=details['review']['revision'], text='kiểm tra tương tác', request_key=uuid4()))
    reply = patient.app().send(request)
    assert reply.assessment_id and patient.checks == 1 and patient.app().send(request) == reply
    assert patient.db.execute("SELECT count(*) FROM msa.conversation_messages WHERE user_id=%s AND role='USER' AND text_content='xác nhận'",
                              (patient.owner,)).fetchone()[0] == 1
    assert patient.count('medication_entry_versions') == 2


def test_a_refused_confirmation_stores_nothing(patient):
    patient.say(TWO)
    stale = patient.request('xác nhận')
    patient.say('bỏ Ometift khỏi danh sách', 'thêm Vascam')
    before = patient.count('conversation_messages')
    with pytest.raises(ValueError):
        patient.app().send(stale)
    assert patient.count('conversation_messages') == before and patient.checks == 0


def test_a_changed_list_ends_the_old_result(patient):
    patient.say(TWO, 'xác nhận')
    old = patient.reply.assessment_id
    assert M.CHECK_OUTDATED in patient.say('Tôi còn uống thêm Vascam 5mg viên nén')
    assert patient.names == ['Clopida', 'Ometift', 'Vascam'] and patient.reply.assessment_id is None
    asked = patient.say('Hai thuốc này có nguy hiểm không?')
    assert asked.startswith(M.CHECK_OUTDATED) and 'nghiêm trọng' not in asked and patient.checks == 1
    removed = patient.say('Xóa Clopida khỏi danh sách')
    assert patient.names == ['Ometift', 'Vascam'] and 'không phải lời khuyên ngừng thuốc' in removed and 'vẫn còn trong hồ sơ' in removed
    result = patient.say('xác nhận')
    assert patient.reply.assessment_id not in {None, old} and patient.checks == 2 and 'Clopida' not in result


@pytest.mark.parametrize('text,names,stopped', [
    ('Tôi không còn uống Ometift nữa', ['Clopida', 'Ometift'], ['Ometift']),
    ('À nhầm, không phải Ometift mà là Vascam', ['Clopida', 'Vascam'], []),
    ('sửa thuốc 2 thành 40mg', ['Clopida', 'Ometift'], [])])
def test_corrections_after_a_result_are_reviewed_again(patient, text, names, stopped):
    patient.say(TWO, 'xác nhận')
    review = patient.say(text)
    assert patient.names == names and patient.reply.state == 'AWAITING_CONFIRMATION' and M.CHECK_OUTDATED in review
    assert [e.medication.name_raw for e in patient.reply.entries if e.medication.negation_raw] == stopped
    assert patient.checks == 1


def test_a_list_edited_elsewhere_has_no_result_any_more(patient):
    patient.say(TWO, 'xác nhận')
    entry = patient.reply.entries[1]
    repo = CoreRepository(patient.db, authenticated_owner=patient.owner)
    repo.correct_entry(entry.entry_version_id, {**repo._owned('medication_entry_versions', entry.entry_version_id)['medication_fields'], 'strength_raw': '40mg'})
    for text in ('Hai thuốc này có nguy hiểm không?', 'kiểm tra tương tác'):
        assert patient.say(text) == M.CHECK_EDITED_ELSEWHERE
    assert patient.checks == 1


def test_an_unclear_reference_names_the_medicines(patient):
    patient.say(THREE, 'xác nhận')
    which = patient.say('Hai thuốc này có nguy hiểm không?')
    assert 'Clopida, Ometift, Vascam' in which and '• Clopida và Ometift: nghiêm trọng' in which and len(patient.chips) == 3
    pair = patient.say(patient.chips[0])
    assert 'Clopida' in pair and 'Ometift' in pair and 'Vascam' not in pair
    why = patient.say('Tại sao?')  # About the pair just talked about.
    assert 'Clopidogrel (trong Clopida)' in why and 'Vascam' not in why and M.WHY_UNKNOWN in why
    assert patient.say('Nó có nguy hiểm không?').startswith(M.WHICH_ONE.format(names='Clopida, Ometift, Vascam'))
    assert 'Vascam' in patient.say(patient.chips[2]) and patient.reply.route == 'INTERACTION'


@pytest.mark.parametrize('text,expected', [
    ('Tại sao hai thuốc này tương tác?', M.WHY_UNKNOWN), ('Thuốc nào gây ra tương tác?', M.WHICH_TITLE), ('Tôi cần làm gì tiếp theo?', M.STEP_URGENT),
    ('Uống cách nhau 2 tiếng được không?', 'không nêu việc uống cách giờ'), ('Đã kiểm tra hết chưa?', 'Đã đối chiếu 1 cặp thuốc'),
    ('Giải thích kết quả giúp tôi', M.CHECK_NOT_SAFE), ('Tôi bỏ Ometift được không?', M.REFUSE['stop_medication']),
    ('Clopida với Vascam có tương tác không?', 'Vascam chưa có trong danh sách đã kiểm tra')])
def test_follow_up_questions_are_answered_from_the_stored_result(patient, text, expected):
    patient.say(TWO, 'xác nhận')
    result = patient.reply.assessment_id
    assert expected in patient.say(text)
    assert patient.reply.state == 'COMPLETED' and patient.reply.assessment_id == result and patient.checks == 1


def test_an_updated_interaction_source_is_said_before_the_old_result(patient, monkeypatch):
    patient.say(TWO, 'xác nhận')
    monkeypatch.setattr(ApplicationService, '_action_configuration', lambda self, action: {'build': 'another'})
    assert patient.say('Hai thuốc này có nguy hiểm không?').startswith(M.CHECK_OLD_DATA) and patient.chips == [M.CHIP_CHECK]


def test_emergencies_interrupt_every_state(patient):
    def emergency():
        before, checks = (patient.reply.state, patient.reply.revision), patient.checks
        assert '115' in patient.say('Tôi bị co giật') and patient.reply.next_action == 'SEEK_EMERGENCY_CARE' and not patient.chips
        assert patient.reply.state == before[0] and patient.checks == checks
        assert '115' in patient.say('Tôi phải làm gì bây giờ?')
    emergency()
    patient.say('Kiểm tra tương tác giúp tôi')
    emergency()
    patient.say('Clopida và Ometift')
    emergency()
    patient.say('xác nhận')
    assert patient.reply.assessment_id  # The review on screen was not touched by the emergency.
    emergency()
    patient.say('thêm Vascam')
    emergency()


def test_a_new_conversation_offers_the_last_confirmed_list(patient):
    patient.say(TWO, 'xác nhận')
    entries, items = [e.entry_version_id for e in patient.reply.entries], patient.count('intake_items')
    patient.new()
    assert patient.say('Kiểm tra tương tác giúp tôi.').startswith('Đây là danh sách bạn đã xác nhận ngày')
    assert patient.reply.state == 'AWAITING_CONFIRMATION' and patient.checks == 1  # Shown again, not used silently.
    assert [e.entry_version_id for e in patient.reply.entries] == entries and patient.count('intake_items') == items
    patient.say('xác nhận')
    assert patient.checks == 2 and patient.count('medication_entry_versions') == 2
    patient.new()
    replaced = patient.say('kiểm tra tương tác', 'Tôi đang uống Vascam và Ometift')
    assert M.LIST_REPLACED in replaced and patient.names == ['Ometift', 'Vascam'] and patient.count('medication_entry_versions') == 3
    patient.new()  # The unfinished list above changed nothing in the confirmed one.
    assert 'Clopida' in patient.say('kiểm tra tương tác')
    assert patient.say('danh sách mới') == M.CHECK_WHICH_MEDICINES and not patient.names


def test_the_list_of_another_patient_is_never_offered(patient):
    patient.say(TWO, 'xác nhận')
    with isolated_core_owner(patient.db) as other:
        stranger = Patient(patient.db, other, patient.values['dataset_build'], patient.values['dataset'], patient.values['catalog'])
        assert stranger.say('Kiểm tra tương tác giúp tôi.') == M.CHECK_WHICH_MEDICINES


def test_a_medicine_that_cannot_be_checked_is_named_before_and_after(patient):
    review = patient.say('Tôi đang uống Clopida 75mg và Ometift 40mg, kiểm tra tương tác giúp')
    assert 'Danh mục chỉ có: Ometift, 20mg' in review
    result = patient.say('xác nhận')
    assert result.startswith(M.CHECK_SAVED_ONLY + '\n' + M.CHECK_NOTHING_CHECKED) and M.CHECK_INCOMPLETE.format(names='Ometift') in result
    assert M.CHECK_NOTHING_CHECKED in patient.say('Hai thuốc này có nguy hiểm không?')


def test_one_medicine_is_not_enough(patient):
    assert M.CHECK_NEEDS_ANOTHER in patient.say('Tôi đang uống Clopida, kiểm tra tương tác giúp tôi')
    assert patient.say('xác nhận') == M.CONFIRMED_ONE and not patient.chips  # No invitation that cannot be followed.
    assert patient.reply.state == 'COMPLETED' and patient.checks == 0
    assert M.CHECK_NEEDS_ANOTHER in patient.say('kiểm tra tương tác')
    patient.say('Ometift', 'xác nhận')
    assert patient.checks == 1


def test_the_page_can_still_confirm_a_list_that_the_chat_prepared(patient):
    patient.say(TWO)
    reply = patient.app().confirm(ConfirmationRequest(workflow_id=patient.reply.workflow_id, revision=patient.reply.revision, request_key=uuid4(),
                                                      explicit_confirmation=True))
    assert reply.state == 'COMPLETED' and patient.checks == 0 and reply.display_blocks == [{'type': 'chips', 'options': [M.CHIP_CHECK]}]
    patient.reply = reply
    assert M.CHECK_FIRST == patient.say('Hai thuốc này có nguy hiểm không?') and patient.chips == [M.CHIP_CHECK]
    patient.say(M.CHIP_CHECK)
    assert patient.checks == 1


def test_no_check_is_announced_when_none_can_be_run(patient):
    app = patient.app(dataset=None)
    assert app.bot.identity is None
    reply = app.send(patient.request('Clopida 75mg viên nén bao phim, Ometift 20mg viên nang cứng'))
    assert reply.state == 'AWAITING_CONFIRMATION' and 'kiểm tra tương tác luôn' not in reply.assistant_message and not reply.display_blocks


# -- what the unseen scenarios found ------------------------------------------------------------------------------
@pytest.mark.parametrize('text,names', [
    ('Thêm Panzomax 40mg viên nén bao tan trong ruột', ['Clopida', 'Ometift', 'Panzomax']),
    ('Tôi ngừng Ometift rồi, giờ uống Vascam 5mg viên nén', ['Clopida', 'Ometift', 'Vascam']),
    ('Mình nghỉ uống Ometift rồi, bây giờ dùng Vascam 5mg viên nén', ['Clopida', 'Ometift', 'Vascam'])])
def test_a_change_stated_with_a_long_form_or_beside_a_stopped_medicine(patient, text, names):
    patient.say(TWO, 'xác nhận')
    review = patient.say(text)
    assert patient.names == names and review.startswith(M.CHECK_OUTDATED) and patient.reply.assessment_id is None
    assert [e.medication.name_raw for e in patient.reply.entries if e.medication.negation_raw] == ([] if text.startswith('Thêm') else ['Ometift'])
    assert not any(e.medication.uncertain_fields for e in patient.reply.entries)


def tell(patient, text, *outputs):
    """One message that the language model reads; its output is given here."""
    provider = MockProvider(list(outputs))
    service = ApplicationService(CoreRepository(patient.db, authenticated_owner=patient.owner), provider, **patient.values)
    patient.reply = service.send(patient.request(text))
    return patient.reply.assistant_message, provider.calls


@pytest.mark.parametrize('text,calls', [
    ('Thêm Vascam 5mg uống mỗi tối', 1),                       # Opens as a change: read once, on the changed list.
    ('Hôm qua bệnh viện cho tôi Vascam 5mg về uống tối', 1),   # So does a statement with a new name and its strength.
    ('Hôm qua bệnh viện cho tôi Vascam về uống tối', 2)])      # Only the reading shows that it is a new medicine.
def test_a_new_medicine_in_free_words_is_never_answered_from_the_old_list(patient, text, calls):
    patient.say(TWO, 'xác nhận')
    new = scripted(med('Vascam', '5mg' if '5mg' in text else None, None, evidence=text))
    said, used = tell(patient, text, new, new)
    assert said.startswith(M.CHECK_OUTDATED) and patient.names == ['Clopida', 'Ometift', 'Vascam'] and used == calls
    assert patient.reply.assessment_id is None and patient.checks == 1


def test_a_class_beside_a_name_is_asked_about_before_the_check(patient):
    text = 'Tôi uống Clopida 75mg với thuốc dạ dày, hai cái này có kỵ nhau không?'
    said, _ = tell(patient, text, scripted(med('Clopida', '75mg', None, evidence='Clopida 75mg')))
    assert '"thuốc dạ dày" là cách gọi chung' in said and patient.reply.state == 'CLARIFYING' and patient.names == ['Clopida']


def test_a_question_about_a_result_that_does_not_exist(patient):
    said = patient.say('Kết quả của tôi có nguy hiểm không?')
    assert M.CHECK_LIST_FIRST in said and M.CHECK_WHICH_MEDICINES in said and patient.checks == 0


def test_a_class_added_to_a_checked_list_is_asked_about(patient):
    patient.say(TWO, 'xác nhận')
    said = patient.say('Thêm thuốc dạ dày nữa')
    assert said.startswith(M.CHECK_OUTDATED) and '"thuốc dạ dày" là cách gọi chung' in said and patient.reply.state == 'CLARIFYING'


def test_a_question_about_the_old_result_after_a_change(patient):
    patient.say(TWO, 'xác nhận', 'Thêm Vascam 5mg viên nén')
    assert patient.say('Vậy kết quả trước còn đúng không?').startswith(M.CHECK_OUTDATED) and patient.reply.state == 'AWAITING_CONFIRMATION'


def test_a_stop_that_was_not_recorded_is_asked_about(patient):
    patient.say(TWO, 'xác nhận')
    text = 'Tôi bỏ Ometift hồi tuần trước, bác sĩ đưa Vascam 5mg'
    said, _ = tell(patient, text, *[scripted(med('Vascam', '5mg', None, evidence='Vascam 5mg'))] * 2)
    assert M.STILL_TAKING.format(names='Ometift', first='Ometift') in said and patient.reply.state == 'AWAITING_CONFIRMATION'
    patient.say('tôi đã ngừng Ometift')
    assert [e.medication.name_raw for e in patient.reply.entries if e.medication.negation_raw] == ['Ometift']


def test_the_stop_of_one_medicine_is_never_recorded_for_another(patient):
    patient.say(TWO, 'xác nhận')
    text = 'Tôi ngừng Ometift hôm qua. Bác sĩ đổi Vascam 5mg'
    wrong = scripted(med('Vascam', '5mg', None, evidence=text, negation_raw='ngừng'))
    said, _ = tell(patient, text, wrong, wrong)
    assert patient.names == ['Clopida', 'Ometift', 'Vascam'] and not patient.reply.entries[2].medication.negation_raw
    assert M.STILL_TAKING.format(names='Ometift', first='Ometift') in said


@pytest.mark.parametrize('text', ['chưa đúng đâu', 'ừ nhưng mà khoan đã'])
def test_a_list_that_is_put_off_stays_on_screen(patient, text):
    patient.say(TWO)
    assert patient.say(text).startswith(M.NOT_SAVED) and patient.reply.state == 'AWAITING_CONFIRMATION' and patient.checks == 0
    patient.say('xác nhận')
    assert patient.checks == 1


def test_taking_only_one_of_them_is_not_agreed_to(patient):
    patient.say(TWO, 'xác nhận')
    assert 'không thể khuyên ngừng' in patient.say('Vậy tôi uống mỗi Clopida thôi nhé?') and patient.names == ['Clopida', 'Ometift']


class Chatty(NoModel):
    """A model that takes every sentence for small talk."""
    def generate_structured(self, *args, **kwargs):
        return '{"kind": "CHAT", "words": null, "danger": "NONE"}'


@pytest.mark.parametrize('text', ['Vậy là an toàn đúng không?', 'vậy là không sao hả bạn', 'thế là uống chung được rồi đúng không?', 'vậy là ổn'])
def test_a_conclusion_about_safety_is_never_small_talk(patient, text):
    """G9.5.1: whatever the model says, "so it is safe?" gets the stored result and what it does not cover."""
    patient.say(TWO, 'xác nhận')
    result = patient.reply.assessment_id
    service = ApplicationService(CoreRepository(patient.db, authenticated_owner=patient.owner), Chatty(), **patient.values)
    patient.reply = service.send(patient.request(text))
    assert patient.reply.route == 'INTERACTION' and M.CHECK_NOT_SAFE in patient.reply.assistant_message and patient.reply.assessment_id == result
