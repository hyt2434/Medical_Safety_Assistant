"""G8.8: a medicine that could not be read stays open until the user settles that very medicine."""
import gc
import weakref

import pytest

from module1_intake.nlp.models import Intent, IntentCandidate, Medication, Understanding
from module1_intake.nlp.presentation import messages_vi as M
from module1_intake.nlp.understanding.brand_names import restore_brand_names
from module1_intake.nlp.understanding.per_medication import is_written_again, merge_waiting, unread_names, validate_each
from module1_intake.nlp.understanding.providers import InferenceCategory, InferenceError, MockProvider, understand
from module1_intake.nlp.understanding.validation import EvidenceError, record_request_marker, validate_understanding
from tests.unit.test_g086_per_medicine import PARTLY, TWO, context, dialogue, known, med, names
from tests.unit.test_nlp import scripted, send


def one(name, strength):
    return scripted(med(name, strength, evidence=f'{name} {strength} viên nén'))


def refused():
    return InferenceError(category=InferenceCategory.EVIDENCE)


def waiting(bot, reply):
    return context(bot, reply).get('unread_medications') or []


def never_confirmable(repo, bot, reply):
    assert reply.state == 'CLARIFYING' and context(bot, reply)['pending_confirmation'] is None
    with pytest.raises(ValueError):
        send(bot, reply, 'xác nhận')
    return all(r['confirmed_at'] is None for r in repo.tables['medication_entry_versions'].values())


# -- The dialogue: nothing but the medicine itself, or the user's word, closes the question --------------------
def test_an_unrelated_medicine_does_not_settle_the_one_that_was_not_read():
    repo, bot, start = dialogue(PARTLY, one('Gammaril', '100mg'), one('Deltacor', '5mg'))
    reply = send(bot, start, TWO)
    for name, strength in (('Gammaril', '100mg'), ('Deltacor', '5mg')):
        reply = send(bot, reply, f'{name} {strength} viên nén')
        assert waiting(bot, reply) == ['Betamon 5mg viên nén'] and 'Betamon 5mg viên nén' in reply.text
        assert never_confirmable(repo, bot, reply)
    assert names(bot, reply) == ['Alphaxon', 'Gammaril', 'Deltacor']
    reply = send(bot, reply, 'bỏ qua thuốc này')
    assert reply.state == 'AWAITING_CONFIRMATION' and send(bot, reply, 'xác nhận').state == 'COMPLETED'


def test_the_corrected_name_settles_it_after_an_unrelated_medicine():
    _, bot, start = dialogue(PARTLY, one('Gammaril', '100mg'), one('Betamin', '5mg'))
    reply = send(bot, send(bot, start, TWO), 'Gammaril 100mg viên nén')
    reply = send(bot, reply, 'Betamin 5mg viên nén')
    assert reply.state == 'AWAITING_CONFIRMATION' and names(bot, reply) == ['Alphaxon', 'Gammaril', 'Betamin']


def test_a_refused_message_is_not_forgotten():
    text = 'Alphaxon 10mg viên nén; Betamin 5mg viên nén'
    repo, bot, start = dialogue(one('Milurit', '200mg'), refused(), one('Gammaril', '100mg'), one('Alphaxon', '10mg'))
    reply = send(bot, send(bot, start, 'Milurit 200mg viên nén'), text)
    assert M.EXTRACTION_REJECTED in reply.text and 'Alphaxon 10mg' in reply.text and 'Betamin 5mg' in reply.text
    assert context(bot, reply)['error_code'] == 'evidence'
    reply = send(bot, reply, 'Gammaril 100mg viên nén')
    assert waiting(bot, reply) == ['Alphaxon 10mg', 'Betamin 5mg'] and never_confirmable(repo, bot, reply)
    reply = send(bot, reply, 'Alphaxon 10mg viên nén')
    assert waiting(bot, reply) == ['Betamin 5mg'] and never_confirmable(repo, bot, reply)


def test_leaving_out_needs_the_question_that_names_the_medicine():
    _, bot, start = dialogue(one('Milurit', '200mg'), refused())
    reply = send(bot, send(bot, start, 'Milurit 200mg viên nén'), 'Alphaxon 10mg viên nén; Betamin 5mg viên nén')
    reply = send(bot, reply, 'bỏ qua thuốc này')  # Two are waiting and the last question named both.
    assert waiting(bot, reply) == ['Alphaxon 10mg', 'Betamin 5mg'] and 'Alphaxon 10mg' in reply.text
    reply = send(bot, reply, 'bỏ qua thuốc này')
    assert waiting(bot, reply) == ['Betamin 5mg']
    assert send(bot, reply, 'bỏ qua thuốc này').state == 'AWAITING_CONFIRMATION'


def test_a_refused_question_about_a_medicine_leaves_nothing_to_settle():
    _, bot, start = dialogue(refused())
    assert not waiting(bot, send(bot, start, 'Alphaxon 10mg uống lúc nào là đúng?'))


def test_a_conflict_with_the_list_does_not_lose_the_other_medicines_of_the_message():
    both = scripted(med('Alphaxon', '10mg', evidence='Alphaxon 10mg viên nén'), med('Betamin', '5mg', evidence='Betamin 5mg viên nén'))
    repo, bot, start = dialogue(one('Alphaxon', '20mg'), both)
    reply = send(bot, send(bot, start, 'Alphaxon 20mg viên nén'), 'Alphaxon 10mg viên nén; Betamin 5mg viên nén')
    assert 'Alphaxon' in reply.text and waiting(bot, reply) == ['Alphaxon 10mg viên nén', 'Betamin 5mg viên nén']
    reply = send(bot, reply, 'sửa thuốc 1 thành 10mg')
    assert 'Betamin 5mg viên nén' in reply.text and never_confirmable(repo, bot, reply)


def conflict(*outputs):
    # G9.4: the second message only repeats a recorded name with a strength and a form, so no model output is needed for it.
    repo, bot, start = dialogue(one('Alphaxon', '20mg'), *outputs)
    reply = send(bot, send(bot, start, 'Alphaxon 20mg viên nén'), 'Alphaxon 10mg viên nén')
    assert reply.state == 'CLARIFYING' and waiting(bot, reply) == ['Alphaxon 10mg viên nén']
    return repo, bot, reply


def test_an_unanswered_conflict_is_not_dropped_by_another_medicine():
    repo, bot, reply = conflict(one('Gammaril', '100mg'))
    reply = send(bot, reply, 'Gammaril 100mg viên nén')
    assert waiting(bot, reply) == ['Alphaxon 10mg viên nén'] and never_confirmable(repo, bot, reply)


def test_a_conflict_is_settled_as_a_correction_as_another_medicine_or_left_out():
    _, bot, reply = conflict()
    reply = send(bot, reply, 'sửa thuốc 1 thành 10mg')
    assert reply.state == 'AWAITING_CONFIRMATION' and names(bot, reply) == ['Alphaxon']
    _, bot, reply = conflict(scripted(med('Alphaxon', '10mg', evidence='thêm thuốc Alphaxon 10mg viên nén')))
    reply = send(bot, reply, 'thêm thuốc Alphaxon 10mg viên nén')
    assert reply.state == 'AWAITING_CONFIRMATION' and names(bot, reply) == ['Alphaxon', 'Alphaxon']
    _, bot, reply = conflict()
    assert send(bot, reply, 'bỏ qua thuốc này').state == 'AWAITING_CONFIRMATION'


def test_a_refused_report_with_a_question_is_kept_too():
    _, bot, start = dialogue(refused())
    assert waiting(bot, send(bot, start, 'Tôi đang uống Alphaxon 10mg viên nén, có sao không?')) == ['Alphaxon 10mg']


def test_a_review_is_never_shown_nor_confirmed_while_a_medicine_waits():
    _, bot, start = dialogue(one('Alphaxon', '10mg'))
    reply = send(bot, start, 'Alphaxon 10mg viên nén')
    assert reply.state == 'AWAITING_CONFIRMATION'
    workflow = bot.store.workflow(reply.workflow_id)
    ctx = {**workflow['context'], 'unread_medications': ['Betamin 5mg']}  # However it got there.
    stale = bot._transition(workflow, 'AWAITING_CONFIRMATION', ctx)
    with pytest.raises(ValueError):
        bot.send(reply.workflow_id, 'xác nhận', expected_revision=stale['revision'])
    shown = bot._display(bot.store.workflow(reply.workflow_id), ctx)
    assert shown.state == 'CLARIFYING' and 'Betamin 5mg' in shown.text


# -- Which words belong to which medicine ----------------------------------------------------------------------
@pytest.mark.parametrize('text, name, strength, answering, same', [
    ('Stavid 20mg viên nén bao phim', 'Stavid', '20 mg', False, True),
    ('Stavid 20mg viên nén bao phim', 'Stavid', None, False, True),
    ('Bà còn uống Stavid 20mg', 'Stavid', '20mg', False, True),
    ('Stavid (simvastatin) 20mg', 'Stavid', '20mg', False, True),
    ('Klar 500mg viên nén', 'Klar 500', '500mg', False, True),
    ('Klar 500 500mg', 'Klar', '500mg', False, True),
    ('Stavid 20mg viên nén bao phim', 'Klar 500', '500mg', True, False),
    ('Stavid 20mg', 'Stavid', '10mg', False, False),
    ('Stavid 20mg', 'Stavid', '10mg', True, True),       # The answer to the question about it corrects it.
    ('Panadol Extra 500mg', 'Panadol', '500mg', True, False),
    ('Co-Diovan 80mg', 'Diovan', '80mg', True, False),
    ('Vitamin B12 500mcg', 'Vitamin B6', None, True, False),
    ('Betamon 5mg', 'Betamin', '5mg', True, True),
    ('Betamon 5mg', 'Betamin', '5mg', False, False),     # A similar name is a correction only as an answer.
    ('Losartan 50mg', 'Losartan HCT', '50mg', True, False),
    ('', 'Stavid', '20mg', True, False)])
def test_only_the_same_medicine_settles_a_waiting_one(text, name, strength, answering, same):
    assert is_written_again(text, Medication(name_raw=name, strength_raw=strength, evidence_text=name), answering=answering) is same


def test_the_same_medicine_waits_once():
    assert merge_waiting(['Stavid 20mg', 'Stavid 20mg viên nén', 'Stavid 20mg', 'Klar 500mg', '']) == \
        ['Stavid 20mg viên nén', 'Klar 500mg', '']


def test_a_longer_name_is_not_hidden_by_a_shorter_one_that_was_read():
    registered = lambda text: text.lower() in {'panadol', 'panadol extra', 'stavid'}
    text = 'Tôi uống Panadol 500mg viên nén và Panadol Extra 500mg viên nén'
    read = [Medication(name_raw='Panadol', strength_raw='500mg', evidence_text='Tôi uống Panadol 500mg viên nén')]
    assert unread_names(text, read, [], registered) == ['Panadol Extra 500mg']
    assert unread_names('Stavid 20mg', [], [{'name_raw': 'Stavid', 'strength_raw': '10mg'}], registered) == ['Stavid 20mg']
    assert unread_names('Stavid 20mg', [], [{'name_raw': 'Stavid', 'strength_raw': '20mg'}], registered) == []


# -- The other defects found by the independent review ---------------------------------------------------------
@pytest.mark.parametrize('text, extracted, name', [
    ('Tôi dùng Klar 500 mg viên nén', 'Klar', 'Klar'), ('Tôi dùng Klar 500 mg viên nén', 'Klar 500', 'Klar'),
    ('Tôi dùng Klar 500mg viên nén', 'Klar', 'Klar'), ('Tôi dùng Klar 500 500 mg viên nén', 'Klar', 'Klar 500'),
    ('Tôi dùng Klar 500 500mg viên nén', 'Klar 500', 'Klar 500'),
    ('Tôi dùng paracetamol 500 mg viên nén', 'paracetamol', 'paracetamol')])
def test_a_number_written_once_with_its_unit_is_the_strength(text, extracted, name):
    registered = {'Klar 500', 'paracetamol 500'}.__contains__
    strength = '500 mg' if '500 mg' in text else '500mg'
    [result] = restore_brand_names(Understanding(medications=[Medication(
        name_raw=extracted, strength_raw=strength, evidence_text=text)]), text, registered).medications
    assert (result.name_raw, result.strength_raw) == (name, strength)


def request(text, phrase, *meds):
    return Understanding(intents=[IntentCandidate(intent=Intent.ADD_MEDICATION, evidence_text=text, record_request_raw=phrase)],
                         medications=list(meds))


def test_an_unknown_request_phrase_does_not_refuse_the_medicines():
    text = 'Nhờ ghi giúp 2 thuốc tôi đang dùng: Alphaxon 10mg viên nén; Betamin 5mg viên nén.'
    value = request(text, 'Nhờ ghi giúp', med('Alphaxon', '10mg', evidence='Alphaxon 10mg viên nén'),
                    med('Betamin', '5mg', evidence='Betamin 5mg viên nén'))
    assert record_request_marker('Nhờ ghi giúp') is None
    with pytest.raises(EvidenceError):
        validate_understanding(value, text)  # The strict rules are unchanged.
    kept = validate_each(value, text, [], known)
    assert [m.name_raw for m in kept.medications] == ['Alphaxon', 'Betamin'] and kept.intents[0].record_request_raw is None
    with pytest.raises(EvidenceError):  # A phrase the user never wrote.
        validate_each(request(text, 'Vui lòng lưu ngay', *value.medications), text, [], known)


STOPPED = 'Tôi đã ngưng Alphaxon 500 mg rồi. Hiện còn dùng Betamin 20 mg viên nén mỗi tối.'


def read_status(negation, evidence='Alphaxon 500 mg', text=STOPPED):
    value = Understanding(medications=[Medication(name_raw='Alphaxon', strength_raw='500 mg', negation_raw=negation, evidence_text=evidence),
                                       med('Betamin', '20 mg', timing='mỗi tối', evidence='Betamin 20 mg viên nén mỗi tối')])
    return understand(MockProvider([value.model_dump_json()]), text, {}, attempts=1).medications


def test_a_stop_word_beside_the_quoted_name_is_read_with_its_sentence():
    first, second = read_status('ngưng')
    assert first.negation_raw and first.evidence_text == 'Tôi đã ngưng Alphaxon 500 mg rồi' and not second.negation_raw


@pytest.mark.parametrize('negation, text', [
    (None, STOPPED),  # The model left the stop word out: still refused, never repaired.
    ('ngưng', 'Tôi đã ngưng Alphaxon 500 mg, còn dùng Betamin 20 mg viên nén mỗi tối.')])  # One shared sentence.
def test_an_omitted_or_shared_stop_word_is_still_refused(negation, text):
    with pytest.raises(InferenceError):
        read_status(negation, text=text)


def test_a_cached_failure_keeps_no_request_data(tmp_path):
    from shared.resource_cache import FileStateCache
    cache, builds = FileStateCache(), []

    class Request:
        pass

    def build():
        builds.append(1)
        try:
            raise KeyError('first')
        except KeyError as error:
            raise FileNotFoundError(2, 'missing', 'official.sqlite') from error

    def handle():
        request = Request()
        with pytest.raises(FileNotFoundError) as caught:
            cache.get('dataset', (tmp_path / 'missing',), build)
        assert caught.value.errno == 2
        return weakref.ref(request)

    references = [handle(), handle()]
    gc.collect()
    assert [r() for r in references] == [None, None] and builds == [1]


def test_a_quarantined_ingredient_cannot_be_active_in_the_original_mappings(monkeypatch):
    from shared.db import ddinter_supplement as D
    if not (D.DATASETS / D.APPROVAL).is_file():
        pytest.skip('Approved datasets absent')
    base = D.read_csv(D.DATASETS / D.SOURCE)[0]['component_id']
    real = D.quarantine_rows
    D.load()
    monkeypatch.setattr(D, 'quarantine_rows', lambda *a: [*real(*a), {'state': 'QUARANTINED', 'component_id': base}])
    with pytest.raises(ValueError, match='quarantined'):
        D.load()


def test_another_dosage_form_is_another_medicine():
    capsule = Medication(name_raw='Stavid', strength_raw='20mg', dosage_form_raw='Viên nang cứng', evidence_text='Stavid')
    coated = capsule.model_copy(update={'dosage_form_raw': 'Viên nén bao phim'})
    assert not is_written_again('Stavid 20mg viên nén', capsule) and is_written_again('Stavid 20mg viên nén', coated)
