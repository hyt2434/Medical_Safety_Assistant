"""G8.2: numbered brands, generic ambiguity, stop/resume status and corrections without inference.

Scripted or recorded model outputs and the published catalog files; no Ollama, no database, no clinical validation."""
from collections import Counter
import csv
from functools import lru_cache
import json
from pathlib import Path

import pytest

from module1_intake.nlp.dialogue_management.manager import Chatbot
from module1_intake.nlp.models import Medication, Understanding
from module1_intake.nlp.presentation import messages_vi as M
from module1_intake.nlp.qa_pipeline.catalog import CatalogLookup, DEFAULT_BUILD, key, load_index
from module1_intake.nlp.understanding.brand_names import restore_brand_names
from module1_intake.nlp.understanding.corrections import parse_correction, parse_status
from module1_intake.nlp.understanding.providers import MockProvider
from module1_intake.nlp.understanding.safety_gate import SafetyAssessment
from module1_intake.nlp.understanding.turn_router import route
from module1_intake.nlp.understanding.validation import (EvidenceError, align_medication_evidence,
                                                          validate_understanding)
from module2_medications.core import CoreMedicationReference
from module2_medications.service import identify, module3_input
from module2_medications.text import brand_key, split_name_strength
from tests.unit.test_nlp import FakeCore

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = json.loads((ROOT / 'tests/fixtures/g082/cases.json').read_text(encoding='utf-8'))


class CatalogRows:
    """The published catalog files behind the repository read boundary (no database)."""
    def __init__(self, rows):
        self.rows = rows

    def _one(self, sql, params=()):
        return {'ok': True} if 'published' in sql else {'ledger': json.dumps({'builds': {DEFAULT_BUILD: {}}})}

    def _all(self, sql, params=()):
        return self.rows if 'SELECT * FROM msa_ref.medications' in sql else []


@lru_cache(maxsize=1)
def catalog_rows():
    csv.field_size_limit(10 ** 9)

    def read(name):
        with open(ROOT / 'data/datasets' / name, encoding='utf-8-sig', newline='') as stream:
            yield from csv.DictReader(stream)
    components = Counter(r['medication_id'] for r in read('medication_ingredients.csv'))
    return [{'id': r['id'], 'source_medication_id': r['id'], 'dataset_build': DEFAULT_BUILD, 'brand_name': r['brand_name'],
             'dosage_form': r['dosage_form'] or None, 'manufacturer': r['manufacturer'] or None, 'route': None,
             'component_count': components[r['id']], 'source_locator': {},
             'product_details': {'registration_token': r['registration_token'] or None,
                                 'source_identity_definition': json.loads(r['identity_definition'] or '{}')}}
            for r in read('medications.csv')]


@pytest.fixture(scope='module')
def reference():
    return CoreMedicationReference(CatalogRows(catalog_rows()), DEFAULT_BUILD)


def names(result):
    return [c['product']['brand_name'].strip() for c in result['candidates']]


# -- Module 2: numbered brands and generic ambiguity --------------------------------------------------------
@pytest.mark.parametrize('case', FIXTURE['identification'], ids=lambda c: c['id'])
def test_catalog_aware_candidates_are_offered_never_chosen(reference, case):
    name, strength, form = case['input']
    result = reference.lookup({'name_raw': name, 'strength_raw': strength, 'dosage_form_raw': form})
    assert result['identification_status'] == case['status'], result['issues']
    assert set(case['offered']) <= set(names(result))
    assert not set(case.get('not_offered', ())) & set(names(result))
    if not case['offered']:
        assert result['candidates'] == []
    if case['status'] != 'VERIFIED':
        assert not result['complete_identity'] and not any(c['establishes_identity'] for c in result['candidates'])


def test_a_single_offered_product_is_not_handed_to_the_interaction_check(reference):
    result = identify({'name_raw': 'Agigout', 'strength_raw': '300mg', 'dosage_form_raw': 'viên nén',
                       'transcription_status': 'USER_CONFIRMED_TRANSCRIPTION'}, reference)
    assert names(result) == ['Agigout 300'] and result['ready_for_identifier_handoff'] is False
    assert module3_input(result, 'm1', ['p1'])['identity_status'] == 'REVIEW_REQUIRED'


def test_an_explicit_product_choice_is_exact_and_adds_no_variants():
    row = next(r for r in catalog_rows() if r['brand_name'].strip() == 'Levofloxacin' and r['dosage_form'] == 'Viên nén bao phim')
    chosen = {'dataset_build': DEFAULT_BUILD, 'medication_id': row['id'], 'source_medication_id': row['source_medication_id']}
    result = CoreMedicationReference(CatalogRows(catalog_rows()), DEFAULT_BUILD, selected_product=chosen).lookup(
        {'name_raw': 'Levofloxacin', 'strength_raw': '500mg', 'dosage_form_raw': 'viên nén bao phim'})
    assert result['identification_status'] == 'VERIFIED' and [c['id'] for c in result['candidates']] == [row['id']]


def test_every_numbered_brand_of_the_catalog(reference):
    """Whole catalog: without its number a product is offered (never selected); with a wrong strength it is not;
    with its full name the selected product, if any, is that product."""
    checked = missing = 0
    for row in catalog_rows():
        strength = row['product_details']['source_identity_definition'].get('strength') or ''
        base, own = split_name_strength(brand_key(row['brand_name']), strength)
        if not own or len(base) < 3:
            continue
        checked += 1
        fields = {'name_raw': base, 'strength_raw': strength or None, 'dosage_form_raw': row['dosage_form']}
        bare = reference.lookup(fields)
        missing += row['id'] not in {c['id'] for c in bare['candidates']}
        assert bare['identification_status'] != 'VERIFIED', row['brand_name']
        wrong = reference.lookup({**fields, 'strength_raw': '7777mg'})
        assert row['id'] not in {c['id'] for c in wrong['candidates']}, row['brand_name']
        full = reference.lookup({**fields, 'name_raw': row['brand_name']})
        if full['identification_status'] == 'VERIFIED':
            assert [c['id'] for c in full['candidates']] == [row['id']], row['brand_name']
    assert checked > 5000 and missing <= 5  # The few left hold a pack volume beside the strength in the name.


@pytest.mark.parametrize('name,strength,expected', [
    ('hatacil 500', '500mg', 'hatacil'), ('vitamin b 12', '125mg', 'vitamin b 12'), ('glucophage xr 750', '750mg', 'glucophage xr'),
    ('paralmax 650 eu', '650mg', 'paralmax eu'), ('janumet 50mg/850mg', '', 'janumet'), ('series 7', '', 'series 7')])
def test_only_the_registered_strength_is_taken_out_of_a_name(name, strength, expected):
    assert split_name_strength(name, strength)[0] == expected


# -- Module 1: the brand as the user wrote it ---------------------------------------------------------------
@pytest.mark.parametrize('case', FIXTURE['qwen_names'], ids=lambda c: c['name'] + '/' + str(c['strength']))
def test_recorded_model_names_are_read_back_from_the_source(case):
    index = load_index(DEFAULT_BUILD)
    name, strength, form = case['got']
    value = Understanding(medications=[Medication(name_raw=name, strength_raw=strength, dosage_form_raw=form, evidence_text=case['text'])])
    [med] = restore_brand_names(value, case['text'], lambda text: bool(index.by_name.get(key(text)))).medications
    assert (med.name_raw, med.strength_raw, med.dosage_form_raw) == (case['name'], case['strength'], form)
    assert med.name_raw in case['text']


def test_a_name_never_reaches_into_another_medication_or_over_a_comma():
    known = {'loral', 'loral 10', 'loral 10 agigout'}.__contains__
    text = 'Loral, 10 viên và Agigout 300mg'
    value = Understanding(medications=[Medication(name_raw='Loral', evidence_text='Loral, 10 viên'),
                                       Medication(name_raw='Agigout', strength_raw='300mg', evidence_text='Agigout 300mg')])
    assert [m.name_raw for m in restore_brand_names(value, text, lambda t: known(key(t))).medications] == ['Loral', 'Agigout']


# -- corrections --------------------------------------------------------------------------------------------
@pytest.mark.parametrize('case', FIXTURE['corrections'], ids=lambda c: c['text'])
def test_closed_correction_wordings(case):
    found = parse_correction(case['text'])
    expected = {'kind': 'EDIT', 'entry': None, 'name': None, 'strength': None, 'form': None, 'problem': None, 'previous': None}
    expected.update({k: v for k, v in case.items() if k != 'text'})
    assert found is not None and vars(found) == expected


@pytest.mark.parametrize('text', FIXTURE['not_corrections'])
def test_other_wordings_still_go_to_inference_or_refusal(text):
    assert parse_correction(text) is None


def _start(*meds, provider=None, catalog=None, state='AWAITING_CONFIRMATION'):
    """A reviewed draft of the given (name, strength, form) entries, with a provider that fails if called again."""
    text = '; '.join(f'{n} {s}, {f}' for n, s, f in meds)
    first = Understanding(medications=[Medication(name_raw=n, strength_raw=s, dosage_form_raw=f, evidence_text=f'{n} {s}, {f}')
                                       for n, s, f in meds]).model_dump_json()
    provider = MockProvider([first, *(provider or [])])
    repo = FakeCore()
    bot = Chatbot(repo, provider, catalog=catalog)
    start = bot.start()
    reply = bot.send(start.workflow_id, text, expected_revision=start.revision)
    assert reply.state == state, reply.text
    return bot, repo, reply, provider


def _entries(repo, reply):
    ids = repo._owned('workflow_instances', reply.workflow_id)['context']['entry_version_ids']
    return [repo._owned('medication_entry_versions', i)['medication_fields'] for i in ids]


def _say(bot, reply, text):
    return bot.send(reply.workflow_id, text, expected_revision=reply.revision)


TWO = (('Loral', '10mg', 'viên nén'), ('Agigout 300', '300mg', 'viên nén'))


@pytest.mark.parametrize('text,index,field,value', [
    ('Sửa thuốc 1 thành 5mg', 0, 'strength_raw', '5mg'), ('Đổi hàm lượng thuốc thứ hai thành 250mg', 1, 'strength_raw', '250mg'),
    ('Sửa thuốc cuối cùng thành 100 mg.', 1, 'strength_raw', '100 mg'), ('Sửa dạng thuốc 1 thành siro', 0, 'dosage_form_raw', 'siro'),
    ('Sửa hàm lượng Loral thành 5mg', 0, 'strength_raw', '5mg'), ('Sửa hàm lượng Agigout thành 100mg', 1, 'strength_raw', '100mg')])
def test_correction_changes_one_field_without_inference(text, index, field, value):
    bot, repo, reply, provider = _start(*TWO)
    before = _entries(repo, reply)
    after_reply = _say(bot, reply, text)
    after = _entries(repo, after_reply)
    assert provider.calls == 1 and after_reply.state == 'AWAITING_CONFIRMATION' and after_reply.revision > reply.revision
    for i, (old, new) in enumerate(zip(before, after, strict=True)):
        changed = {k for k in old if old[k] != new.get(k)} - {'evidence_text'}
        assert changed == ({field} if i == index else set())
    assert after[index][field] == value and value in after_reply.text


@pytest.mark.parametrize('text,expected', [
    ('Sửa thuốc 5 thành 5mg', 'không có thuốc số 5'), ('Sửa thuốc 1 thành 5', 'cần có đơn vị'),
    ('Sửa thuốc 1 thành 5mg hoặc 20mg', 'nhiều hàm lượng'), ('Sửa thuốc 1 thành 5mg và thuốc 2 thành 100mg', 'chỉ sửa một thuốc'),
    ('Sửa hàm lượng Norvasc thành 5mg', 'không tìm thấy'), ('Sửa thành 5mg', 'thuốc số mấy'),
    ('Sửa thuốc 1 từ 20mg thành 5mg', 'đang ghi hàm lượng là 10mg'),
    ('Đổi thuốc 1 thành 20mg', 'sửa thông tin đã ghi hay muốn thay đổi thuốc'), ('Tăng thuốc 1 lên 20mg', M.REFUSE['dose_change'])])
def test_ambiguous_invalid_or_treatment_changes_edit_nothing(text, expected):
    bot, repo, reply, provider = _start(*TWO)
    before = _entries(repo, reply)
    answer = _say(bot, reply, text)
    assert expected in answer.text and provider.calls == 1
    assert _entries(repo, answer) == before


def test_correction_dialogue_across_turns_then_confirm():
    bot, repo, reply, provider = _start(*TWO)
    reply = _say(bot, reply, 'Sửa thuốc 2 thành 100')       # no unit: asked for this entry
    assert reply.state == 'CLARIFYING'
    reply = _say(bot, reply, '100mg')
    assert _entries(repo, reply)[1]['strength_raw'] == '100mg' and 'Agigout 300' in reply.text
    assert 'có thể không khớp hàm lượng mới 100mg' in reply.text
    reply = _say(bot, reply, 'Sửa thuốc 2 thành 300mg')
    assert 'không khớp' not in reply.text
    reply = _say(bot, reply, 'Sửa thuốc 1 thành 5mg')
    reply = _say(bot, reply, 'xác nhận')
    assert reply.state == 'COMPLETED' and provider.calls == 1
    assert [e['strength_raw'] for e in _entries(repo, reply)] == ['5mg', '300mg']


def test_a_refused_correction_never_blocks_the_review():
    bot, repo, reply, provider = _start(*TWO)
    before = _entries(repo, reply)
    reply = _say(bot, reply, 'Sửa thuốc 1 thành 5mg hoặc 20mg')
    assert reply.state == 'CLARIFYING'
    for _ in range(5):
        reply = _say(bot, reply, 'Tăng thuốc 1 lên 20mg')
        assert reply.state == 'AWAITING_CONFIRMATION' and M.REFUSE['dose_change'] in reply.text and 'Agigout 300' in reply.text
    reply = _say(bot, reply, 'không rõ')
    assert reply.state == 'AWAITING_CONFIRMATION' and M.REFUSE['dose_change'] not in reply.text
    reply = _say(bot, reply, 'xác nhận')
    assert reply.state == 'COMPLETED' and _entries(repo, reply) == before and provider.calls == 1


def test_a_refused_correction_keeps_asking_for_the_missing_detail():
    bot, repo, reply, provider = _start(('Loral', '10mg', 'viên nén'), ('Vascam', None, 'viên nén'), state='CLARIFYING')
    reply = _say(bot, reply, 'Tăng thuốc 1 lên 20mg')
    assert reply.state == 'CLARIFYING' and M.REFUSE['dose_change'] in reply.text and 'Hàm lượng thuốc số 2' in reply.text
    reply = _say(bot, reply, '5mg')
    assert [e['strength_raw'] for e in _entries(repo, reply)] == ['10mg', '5mg'] and reply.state == 'AWAITING_CONFIRMATION'


def test_routing_reaches_the_dialogue_and_never_bypasses_refusals():
    safe = SafetyAssessment()
    for text in ('Đổi hàm lượng thuốc 2 thành 250mg', 'Sửa thuốc 1 thành 10mg', 'đã ngừng thuốc 2'):
        assert route(text, safety=safe, state='AWAITING_CONFIRMATION', has_entries=True).route == 'LEGACY'
    assert route('Đổi liều thuốc 1 thành 10mg', safety=safe, has_entries=True).refusal == 'dose_change'
    assert route('Tăng thuốc 1 lên 10mg', safety=safe, state='COMPLETED', has_entries=True).refusal == 'dose_change'
    assert route('Có nên đổi thuốc 1 sang thuốc khác không?', safety=safe, has_entries=True).route == 'REFUSE_SCOPE'


# -- usage status --------------------------------------------------------------------------------------------
@pytest.mark.parametrize('case', FIXTURE['statuses'], ids=lambda c: c['text'])
def test_bare_status_wordings(case):
    found = parse_status(case['text'])
    assert found is not None and (found.stopped, found.entry) == (case['stopped'], case.get('entry'))


@pytest.mark.parametrize('text', FIXTURE['not_statuses'])
def test_doubtful_or_named_status_wordings_go_to_inference(text):
    assert parse_status(text) is None


@pytest.mark.parametrize('case', FIXTURE['status_sentences'], ids=lambda c: c['id'])
def test_status_is_read_from_the_medication_sentence(case):
    """The model quotes only the name (recorded behaviour in G8.1); the whole sentence decides the status."""
    output = Understanding(medications=[Medication(name_raw='Loral', evidence_text=case['evidence'])]).model_dump_json()
    bot, repo, reply, _ = _start(*TWO, provider=[output])
    if case['was']:
        reply = _say(bot, reply, 'đã ngừng thuốc 1')
        assert _entries(repo, reply)[0]['negation_raw'] == 'đã ngừng'
    reply = _say(bot, reply, case['text'])
    loral, other = _entries(repo, reply)
    assert bool(loral['negation_raw']) is case['stopped'], reply.text
    assert other['negation_raw'] is None and other['uncertain_fields'] == []
    asked = M.STATUS_CLARIFY.format(number=1, name='Loral') in reply.text
    assert asked is case.get('asked', False), reply.text
    if asked:
        reply = _say(bot, reply, 'vẫn đang dùng')
        loral, other = _entries(repo, reply)
        assert loral['negation_raw'] is None and 'negation_raw' not in loral['uncertain_fields']
        assert reply.state == 'AWAITING_CONFIRMATION' and other['negation_raw'] is None


@pytest.mark.parametrize('text,was,stopped', [
    ('Bác sĩ cho dùng lại Loral, hiện tôi đang uống', True, False), ('Loral tôi đang uống lại', True, False),
    ('Loral thì tôi đã ngừng rồi', False, True),
    # Another name or value beside the status: the nameless output is not completed, nothing changes.
    ('Tôi đang uống Norvasc thay Loral', True, True), ('Tôi đang uống Loral và Agigout 300', True, True),
    ('Tôi đang uống Loral 20mg', True, True)])
def test_status_without_a_name_from_the_model_goes_to_the_medicine_the_user_named(text, was, stopped):
    """qwen3.5:9b quoted the sentence but left name_raw null (recorded in G8.2 live checks)."""
    output = Understanding(medications=[Medication(evidence_text=text)]).model_dump_json()
    bot, repo, reply, _ = _start(*TWO, provider=[output, output])
    if was:
        reply = _say(bot, reply, 'đã ngừng thuốc 1')
    before = _entries(repo, reply)
    reply = _say(bot, reply, text)
    after = _entries(repo, reply)
    assert bool(after[0]['negation_raw']) is stopped and after[1] == before[1] and len(after) == 2
    assert {k: v for k, v in after[0].items() if k in ('name_raw', 'strength_raw', 'dosage_form_raw')} == \
        {k: v for k, v in before[0].items() if k in ('name_raw', 'strength_raw', 'dosage_form_raw')}


def test_stop_then_resume_by_number_keeps_every_other_value():
    bot, repo, reply, provider = _start(*TWO)
    original = _entries(repo, reply)
    reply = _say(bot, reply, 'thuốc thứ hai đã ngừng rồi')
    first, second = _entries(repo, reply)
    assert first == original[0] and second['negation_raw'] and M.REVIEW_NEGATED in reply.text
    reply = _say(bot, reply, 'vẫn đang uống thuốc 2')
    first, second = _entries(repo, reply)
    assert first == original[0]
    assert {k: v for k, v in second.items() if k != 'evidence_text'} == {k: v for k, v in original[1].items() if k != 'evidence_text'}
    assert M.STATUS_RESUMED.format(names='Agigout 300') in reply.text and provider.calls == 1


def test_a_status_without_a_medicine_is_asked_when_several_are_recorded():
    bot, repo, reply, _ = _start(*TWO)
    before = _entries(repo, reply)
    reply = _say(bot, reply, 'tôi đã ngừng rồi')
    assert '1. Loral' in reply.text and '2. Agigout 300' in reply.text and _entries(repo, reply) == before


def test_short_name_of_a_numbered_entry_is_that_entry():
    output = Understanding(medications=[Medication(name_raw='Agigout', evidence_text='Tôi đã ngừng Agigout')]).model_dump_json()
    bot, repo, reply, _ = _start(*TWO, provider=[output])
    reply = _say(bot, reply, 'Tôi đã ngừng Agigout')
    entries = _entries(repo, reply)
    assert [e['name_raw'] for e in entries] == ['Loral', 'Agigout 300']
    assert entries[0]['negation_raw'] is None and entries[1]['negation_raw'] == 'đã ngừng'


def test_short_name_of_two_recorded_strengths_is_asked():
    output = Understanding(medications=[Medication(name_raw='Agigout', evidence_text='Tôi đã ngừng Agigout')]).model_dump_json()
    bot, repo, reply, _ = _start(('Agigout 100', '100mg', 'viên nén'), ('Agigout 300', '300mg', 'viên nén'), provider=[output])
    before = _entries(repo, reply)
    reply = _say(bot, reply, 'Tôi đã ngừng Agigout')
    assert '1. Agigout 100; 2. Agigout 300' in reply.text and _entries(repo, reply) == before


def test_another_strength_of_a_recorded_brand_is_another_medicine():
    new = Understanding(medications=[Medication(name_raw='Agigout', strength_raw='100mg', dosage_form_raw='viên nén',
                                                evidence_text='Tôi cũng uống Agigout 100mg viên nén')]).model_dump_json()
    bot, repo, reply, _ = _start(*TWO, provider=[new])
    reply = _say(bot, reply, 'Tôi cũng uống Agigout 100mg viên nén')
    assert [e['strength_raw'] for e in _entries(repo, reply)] == ['10mg', '300mg', '100mg']


def test_chat_uses_the_catalog_only_to_read_names_back():
    text = 'Tôi đang uống Getcil 100, 100mg, viên nén bao phim'
    output = Understanding(medications=[Medication(name_raw='Getcil', strength_raw='100mg', dosage_form_raw='viên nén bao phim',
                                                   evidence_text=text)]).model_dump_json()
    repo = FakeCore()
    bot = Chatbot(repo, MockProvider([output]), catalog=CatalogLookup(load_index(DEFAULT_BUILD)))
    start = bot.start()
    [entry] = _entries(repo, _say(bot, start, text))
    assert (entry['name_raw'], entry['strength_raw']) == ('Getcil 100', '100mg')


# One sentence, two medicines, and the model quotes the whole sentence for both (qwen3.5:9b, 10 of 10 live tries).
SHARED_SENTENCE = 'Tôi đang uống Hatacil 500, 500mg, viên nén bao phim, sáng 1 viên và DOMESIM 20 mg, 20mg, viên nén bao phim, tối 1 viên'


def both(text, first, second):
    """Validated medicines when each (name, strength, dose, time) carries the same whole-sentence evidence."""
    form = 'viên nén bao phim' if 'viên nén bao phim' in text else None
    meds = [Medication(name_raw=n, strength_raw=s, dosage_form_raw=form, dose_raw=d, evidence_text=text,
                       administrations=[{'timing_raw': t}] if t else []) for n, s, d, t in (first, second)]
    return validate_understanding(align_medication_evidence(Understanding(medications=meds), text), text).medications


@pytest.mark.parametrize('text, first, second', [
    (SHARED_SENTENCE, ('Hatacil 500', '500mg', '1 viên', 'sáng'), ('DOMESIM 20 mg', '20mg', '1 viên', 'tối')),
    # recorded: the number of the name is quoted inside the strength
    ('Tôi đang uống Fremedol 500, 500mg, viên nén bao phim, sáng 1 viên và LOPECOL 500mg, viên nén bao phim, tối 1 viên',
     ('Fremedol', '500, 500mg', '1 viên', 'sáng'), ('LOPECOL', '500mg', '1 viên', 'tối')),
    ('Tôi uống Loral 10mg và Vascam 5mg', ('Loral', '10mg', None, None), ('Vascam', '5mg', None, None)),
])
def test_a_sentence_quoted_for_two_medicines_is_divided_at_the_second_name(text, first, second):
    one, two = both(text, first, second)
    assert (one.name_raw, one.strength_raw, two.name_raw, two.strength_raw) == (first[0], first[1], second[0], second[1])
    assert second[0] not in one.evidence_text and first[0] not in two.evidence_text
    assert one.evidence_text in text and two.evidence_text in text
    assert both(text, second, first)[0].name_raw == second[0]  # The model's order is kept.


@pytest.mark.parametrize('text, first, second', [
    # swapped strengths or times: each value must stand beside its own name
    (SHARED_SENTENCE, ('Hatacil 500', '20mg', '1 viên', 'sáng'), ('DOMESIM 20 mg', '500mg', '1 viên', 'tối')),
    (SHARED_SENTENCE, ('Hatacil 500', '500mg', '1 viên', 'tối'), ('DOMESIM 20 mg', '20mg', '1 viên', 'sáng')),
    # one time that may belong to both
    ('Tôi uống Loral 10mg và Vascam 5mg mỗi sáng 1 viên', ('Loral', '10mg', None, None), ('Vascam', '5mg', '1 viên', 'sáng')),
    # stopped, former, doubtful, alternative or replaced medicines
    ('Tôi uống Loral 10mg và đã ngừng uống Vascam 5mg', ('Loral', '10mg', None, None), ('Vascam', '5mg', None, None)),
    ('Trước đây tôi uống Loral 10mg và Vascam 5mg', ('Loral', '10mg', None, None), ('Vascam', '5mg', None, None)),
    ('Hình như tôi uống Loral 10mg và Vascam 5mg', ('Loral', '10mg', None, None), ('Vascam', '5mg', None, None)),
    ('Tôi uống Loral 10mg hoặc Vascam 5mg', ('Loral', '10mg', None, None), ('Vascam', '5mg', None, None)),
    ('Tôi uống Loral 10mg thay bằng Vascam 5mg', ('Loral', '10mg', None, None), ('Vascam', '5mg', None, None)),
    # a name written twice, or a detail the model left out
    ('Tôi uống Loral 10mg và Vascam 5mg, Loral buổi tối', ('Loral', '10mg', None, None), ('Vascam', '5mg', None, None)),
    ('Tôi uống Loral 10mg 2 viên và Vascam 5mg', ('Loral', '10mg', None, None), ('Vascam', '5mg', None, None)),
])
def test_an_unclear_shared_sentence_is_still_refused(text, first, second):
    with pytest.raises(EvidenceError):
        both(text, first, second)
