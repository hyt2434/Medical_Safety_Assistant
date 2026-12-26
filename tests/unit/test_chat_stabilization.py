"""G3 stabilization regressions: persisted warnings/chips, medication classes, overlay fail-safe,
withheld indication passages. Synthetic conversations, in-memory FakeCore, read-only snapshot."""
import shutil

import pytest

from module1_intake.nlp.interfaces.application import ApplicationService, TurnRequest
from module1_intake.nlp.presentation import messages_vi as M
from module1_intake.nlp.qa_pipeline import catalog as catalog_module
from module1_intake.nlp.qa_pipeline.catalog import CatalogIndex, CatalogLookup, indication_display, load_index
from module1_intake.nlp.understanding import turn_router as router
from module1_intake.nlp.understanding.providers import MockProvider
from module1_intake.nlp.understanding.safety_gate import assess
from tests.unit.test_nlp import FakeCore

try:
    INDEX = load_index()
except (OSError, ValueError):
    INDEX = None
needs_snapshot = pytest.mark.skipif(INDEX is None, reason='Published catalog snapshot unavailable')


def service(catalog=True):
    repo = FakeCore()
    app = ApplicationService(repo, MockProvider(), catalog=CatalogLookup(INDEX) if catalog else None)
    return repo, app, app.start()


def say(app, response, text):
    return app.send(TurnRequest(workflow_id=response.workflow_id, revision=response.revision, text=text))


def assistant_messages(repo):
    rows = sorted(repo.tables['conversation_messages'].values(), key=lambda r: r.get('sequence_no', 0))
    return [r for r in rows if r['role'] == 'ASSISTANT']


# -- Tier 2 warnings and chips survive in history -------------------------------------------
def test_tier2_warning_on_intake_turn_is_persisted_in_history():
    repo, app, r = service(catalog=False)
    r = say(app, r, 'Tôi đang mang thai, đang uống Panadol 500mg, dạng viên nén, mỗi sáng 1 viên')
    assert r.route == router.LEGACY
    stored = assistant_messages(repo)
    notices = [m for m in stored if m['text_content'].startswith('⚠️ Lưu ý') and 'phụ nữ mang thai' in m['text_content']]
    assert notices, [m['text_content'][:60] for m in stored]
    blocks = notices[-1]['metadata']['display_blocks']
    assert blocks[0]['type'] == 'warning' and blocks[0]['level'] == 'caution'
    # History stores the notice after the reply it qualifies: its wording must not point "below".
    assert 'dưới đây' not in notices[-1]['text_content']
    assert stored.index(notices[-1]) > 0


@needs_snapshot
def test_tier2_warning_on_read_only_turn_is_in_the_stored_text():
    repo, app, r = service()
    r = say(app, r, 'Tôi đang mang thai, Panadol Extra uống mấy viên?')
    assert r.route == router.MED_LIMIT
    last = assistant_messages(repo)[-1]
    assert 'phụ nữ mang thai' in last['text_content']
    assert any(b['type'] == 'warning' for b in last['metadata']['display_blocks'])


@needs_snapshot
def test_suggestion_chips_are_persisted_with_the_message():
    repo, app, r = service()
    r = say(app, r, 'Panadol là thuốc gì?')
    last = assistant_messages(repo)[-1]
    chips = [b for b in last['metadata']['display_blocks'] if b['type'] == 'chips']
    assert chips and 'Panadol Extra là thuốc gì?' in chips[0]['options']


def test_emergency_block_is_persisted_for_the_115_action():
    repo, app, r = service(catalog=False)
    say(app, r, 'Tôi lỡ uống 20 viên paracetamol')
    last = assistant_messages(repo)[-1]
    assert '115' in last['text_content']
    assert any(b['type'] == 'warning' and b['level'] == 'emergency' for b in last['metadata']['display_blocks'])
    assert 'medication_entry_versions' not in repo.tables


# -- Medication classes ---------------------------------------------------------------------
@pytest.mark.parametrize('text', ['Thuốc kháng sinh dùng để làm gì?', 'Kháng sinh là gì?',
                                  'Thuốc hạ sốt có những loại nào?', 'Nhóm NSAID gồm thuốc nào?'])
def test_medication_class_questions_get_a_template_without_claims(text):
    repo, app, r = service(catalog=INDEX is not None)
    r = say(app, r, text)
    assert r.route == router.MED_CLASS
    answer = r.qa_results[0]
    assert answer.coverage == 'MEDICATION_CLASS_NOT_COVERED' and not answer.evidence_refs
    assert 'nhóm thuốc' in r.assistant_message and 'chưa tìm thấy' not in r.assistant_message
    assert answer.facts[0]['answered'] is False


@pytest.mark.parametrize('text, route', [
    ('Tôi bị sốt, nên uống thuốc hạ sốt nào?', router.REFUSE_SCOPE),   # choosing a drug stays refused
    ('Liều kháng sinh cho trẻ?', router.MED_LIMIT),                     # dose questions stay refused
])
def test_class_wording_does_not_bypass_scope_limits(text, route):
    assert router.route(text, safety=assess(text), catalog_available=True, document_question=True).route == route


# -- Indication display policy --------------------------------------------------------------
def test_possibly_incomplete_passages_are_withheld():
    assert indication_display('Điều trị đau đầu ở người lớn.', 'VERBATIM_LABEL_TEXT_POSSIBLY_INCOMPLETE') == (
        None, 'POSSIBLY_INCOMPLETE')
    assert indication_display('x' * 3001, 'VERBATIM_LABEL_TEXT') == (None, 'TOO_LONG_FOR_CHAT')


def test_cross_references_do_not_cut_qualifications():
    raw = ('Điều trị viêm khớp ở người lớn, dựa trên đánh giá nguy cơ (xem mục 8. Cảnh báo và thận trọng khi dùng thuốc). '
           'Không dùng cho trẻ em dưới 15 tuổi.\n4. Liều lượng và cách dùng:\nNgày 1 viên.')
    text, reason = indication_display(raw, 'VERBATIM_LABEL_TEXT')
    assert reason is None
    assert 'Cảnh báo và thận trọng' in text and 'Không dùng cho trẻ em dưới 15 tuổi.' in text
    assert 'Ngày 1 viên' not in text  # The dosage section is not part of the indication.
    crlf, _ = indication_display('Đau và viêm khớp, cơ và dây chằng. \r\nLIỀU LƯỢNG VÀ CÁCH DÙNG \r\nBôi 2 – 3 lần/ngày.', 'VERBATIM_LABEL_TEXT')
    assert crlf == 'Đau và viêm khớp, cơ và dây chằng.'  # OCR CRLF headings are recognised too.


@needs_snapshot
def test_withheld_indication_is_explained_not_reported_missing():
    product = next(p for p in INDEX.products.values()
                   if p.accepted and p.withheld_indications and not p.label_indications)
    answer = CatalogLookup(INDEX).usage([catalog_module.Mention('product', product.brand_name.lower(),
                                                                product.brand_name, (product.id,))], '')
    assert answer.coverage == 'APPROVED_INDICATION_WITHHELD' and '“' not in answer.text
    assert M.INDICATION_WITHHELD.split('{name}')[0] in answer.text


# -- Overlay fail-safe ----------------------------------------------------------------------
@needs_snapshot
@pytest.mark.parametrize('damage', ['missing', 'invalid'])
def test_bad_overlay_disables_only_indications(tmp_path, damage):
    source = catalog_module.DATASETS
    for name in ('medications.csv', 'medication_indications.csv'):
        shutil.copy(source / name, tmp_path / name)
    if damage == 'invalid':
        lines = (source / 'medication_indications_approvals.csv').read_text(encoding='utf-8').splitlines()
        (tmp_path / 'medication_indications_approvals.csv').write_text(
            '\n'.join([lines[0], lines[1].replace('"UNASSESSED"', '"POSITIVE"'), *lines[2:]]) + '\n', encoding='utf-8')
    index = CatalogIndex.from_snapshot(INDEX.build, datasets=tmp_path)
    assert index.indication_status == 'UNAVAILABLE'
    assert not any(p.label_indications for p in index.products.values())  # Fail closed: nothing shown as approved.
    lookup = CatalogLookup(index)
    identity = lookup.lookup(lookup.mentions('Panadol Extra là thuốc gì?'), 'general', '')
    assert 'paracetamol' in identity.text  # Unrelated lookups keep working.
    usage = lookup.usage(lookup.mentions('Dotidin 10 dùng để làm gì?'), '')
    assert usage.coverage == 'INDICATION_DATA_UNAVAILABLE' and '“' not in usage.text


# -- Provenance of deterministic application help (regression found on real PostgreSQL) -----
@pytest.mark.parametrize('text', ['cách thêm thuốc', 'Xin chào', 'Nguồn dữ liệu ở đâu?'])
def test_application_help_keeps_its_provenance(text):
    repo, app, r = service(catalog=False)
    r = say(app, r, text)
    assert r.route in (router.APP_HELP, router.FAQ) and r.qa_results[0].status == 'WORKING'
    assert r.evidence_refs and all(ref.source_id == 'module1-help-v2' for ref in r.evidence_refs)
    assert all('not clinical guidance' in ref.scope for ref in r.evidence_refs)


@needs_snapshot
def test_medication_card_is_persisted_and_marked_pending_clinical_review():
    repo, app, r = service()
    r = say(app, r, 'Panadol Extra là thuốc gì?')
    stored = assistant_messages(repo)[-1]['metadata']['display_blocks']
    cards = [b for b in stored if b['type'] == 'medication_card']
    assert cards and cards[0]['name'] == 'Panadol Extra' and cards[0]['ingredients']
    assert cards[0]['content_review'] == M.CLINICAL_REVIEW  # Never presented as clinically validated.
    assert 'indication' not in cards[0]  # Identity only; label indications stay in the cited text.
