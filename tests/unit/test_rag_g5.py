"""G5: corpus scope, conditional translation, evidence de-duplication and approval-safe routing."""
import csv
import gzip
import json

import httpx
import pytest

from module1_intake.nlp.interfaces.application import ApplicationService, TurnRequest
from module1_intake.nlp.qa_pipeline.composition import GroundedComposer
from module1_intake.nlp.qa_pipeline.contracts import EvidenceRef, RetrievalQuery, RetrievalResult, VerifiedFact
from module1_intake.nlp.qa_pipeline.pipeline import document_question
from module1_intake.nlp.qa_pipeline.rag import scope as rag_scope
from module1_intake.nlp.qa_pipeline.rag.documents import ROOT, LocalDocumentRetriever, english_question
from module1_intake.nlp.understanding import turn_router as router
from module1_intake.nlp.understanding.providers import MockProvider, OllamaProvider
from module1_intake.nlp.understanding.safety_gate import assess
from tests.unit.test_nlp import FakeCore
from tests.unit.test_nlp_rag import corpus, unavailable_html  # noqa: F401  (pytest fixture)


class CountingTranslator:
    def __init__(self, english='What is hypothyroidism?'):
        self.calls, self.english = 0, english

    def generate_structured(self, *args):
        self.calls += 1
        return json.dumps({'english_query': self.english})


def add_document(root, relative_path, title, language, text, **meta):
    import pymupdf
    manifest = root / 'data/rag/sources.csv'
    rows = list(csv.DictReader(manifest.read_text(encoding='utf-8').splitlines()))
    rows.append({**dict.fromkeys(rows[0], ''), 'relative_path': relative_path, 'title': title,
                 'language': language, **meta})
    with manifest.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((40, 40), text)
        pdf.save(root / relative_path)


def mapping(*entries):
    return rag_scope.from_mapping({'name': 'test', 'documents': [dict(e) for e in entries]})


# -- corpus scope -------------------------------------------------------------------------

def test_repository_scope_excludes_administrative_professional_and_insurance_sources():
    scope = rag_scope.from_mapping(rag_scope.REPOSITORY_SCOPE)
    entries = {e['path']: e for e in rag_scope.REPOSITORY_SCOPE['documents']}
    excluded = {p for p, e in entries.items() if e['decision'] == 'exclude'}
    assert {p.split('/')[-1][:4] for p in excluded} == {'622_', '681_', 'IFRC'}
    for path in excluded:
        assert scope.admit(path, 'any')[0] is False
    mplus = 'data/rag/raw/mplus_topics_2026-11-18.xml'
    assert scope.admit(mplus, entries[mplus]['sha256'])[0]
    assert not scope.admits_topic(mplus, 'Health Insurance') and scope.admits_topic(mplus, 'Hypothyroidism')
    # A reviewed document whose content changed, or an unreviewed one, is not used.
    assert scope.admit(mplus, '0' * 64) == (False, 'file changed since review (sha256 mismatch)')
    assert scope.admit('data/rag/raw/new_document.pdf', 'x')[0] is False
    # Only the clean Vietnamese document may answer without translation.
    assert scope.native_shortcut('data/rag/raw/Benh thuong gap o VN.pdf')
    assert not scope.native_shortcut('data/rag/raw/fact-sheet-understanding-type2-diabetes-vietnamese.pdf')


def test_every_repository_manifest_document_has_a_scope_decision():
    rows = list(csv.DictReader((ROOT / 'data/rag/sources.csv').read_text(encoding='utf-8-sig').splitlines()))
    listed = {e['path'] for e in rag_scope.REPOSITORY_SCOPE['documents']}
    assert {row['relative_path'] for row in rows} == listed


def test_scope_resolution(tmp_path, monkeypatch):
    monkeypatch.delenv('NLP_RAG_SCOPE', raising=False)
    monkeypatch.delenv('NLP_RAG_SCOPE_FILE', raising=False)
    assert rag_scope.resolve_scope(ROOT, ROOT).name == 'medication_qa.v1'
    assert rag_scope.resolve_scope(tmp_path, ROOT) is rag_scope.ALL_DOCUMENTS
    monkeypatch.setenv('NLP_RAG_SCOPE', 'all')
    assert rag_scope.resolve_scope(ROOT, ROOT) is rag_scope.ALL_DOCUMENTS
    monkeypatch.delenv('NLP_RAG_SCOPE')
    custom = tmp_path / 'scope.json'
    custom.write_text(json.dumps({'name': 'custom', 'documents': [{'path': 'a.pdf', 'decision': 'include'}]}))
    monkeypatch.setenv('NLP_RAG_SCOPE_FILE', str(custom))
    assert rag_scope.resolve_scope(tmp_path, ROOT).name == 'custom'
    custom.write_text(json.dumps({'documents': [{'path': 'a.pdf', 'decision': 'maybe'}]}))
    with pytest.raises(ValueError):
        rag_scope.resolve_scope(tmp_path, ROOT)


def test_scope_filters_retrieval_but_keeps_the_full_corpus_index(corpus):  # noqa: F811
    add_document(corpus, 'data/rag/raw/admin_form.pdf', 'Thu tuc bao hiem suy giap', 'vi',
                 'Thu tuc ho so bao hiem y te suy giap: nop to khai tai co quan bao hiem xa hoi.')
    full = LocalDocumentRetriever(root=corpus, fetch_html=unavailable_html)
    full._load()
    assert any(p['path'].endswith('admin_form.pdf') for p in full.passages)
    cache = corpus / 'data/rag/index/corpus.json.gz'
    before = gzip.decompress(cache.read_bytes())
    scope = mapping({'path': 'data/rag/raw/mplus_topics.xml', 'decision': 'include'},
                    {'path': 'data/rag/raw/WHO-HIS-SDS-2019.4-eng.pdf', 'decision': 'include'},
                    {'path': 'data/rag/raw/admin_form.pdf', 'decision': 'exclude', 'reason': 'administrative'})
    docs = LocalDocumentRetriever(root=corpus, fetch_html=unavailable_html, scope=scope)
    docs._load()
    # Compare the content: the gzip header holds a timestamp that changes on every write.
    assert gzip.decompress(cache.read_bytes()) == before
    with gzip.open(cache, 'rt', encoding='utf-8') as stream:
        assert any(p['path'].endswith('admin_form.pdf') for p in json.load(stream)['passages'])
    assert {p['path'] for p in docs.passages} == {'data/rag/raw/mplus_topics.xml', 'data/rag/raw/WHO-HIS-SDS-2019.4-eng.pdf'}
    report = docs.scope_report
    assert report['passages_in_scope'] < report['passages_total']
    assert {e['path']: e['reason'] for e in report['excluded']} == {
        'data/rag/raw/adults.pdf': 'not reviewed for this scope', 'data/rag/raw/NCCIH_Ginger.pdf': 'not reviewed for this scope',
        'data/rag/raw/admin_form.pdf': 'administrative'}
    # Read failures of out-of-scope documents are not shown to users as limitations.
    assert not any('NCCIH_Ginger' in issue for issue in docs.issues)
    result = docs.retrieve(RetrievalQuery('Thu tuc bao hiem suy giap?', 'document'))
    assert not any('admin_form' in f.source.locator for f in result.facts)


# -- conditional translation --------------------------------------------------------------

@pytest.mark.parametrize('text,english', [
    ('What is hypothyroidism?', True), ('How can I manage my common infection?', True),
    ('suy giap la gi?', False), ('Suy giáp là gì?', False), ('benh gout co nguy hiem khong', False),
])
def test_english_question_detection(text, english):
    assert english_question(text) is english


def test_english_question_is_searched_without_translation(corpus):  # noqa: F811
    translator = CountingTranslator()
    docs = LocalDocumentRetriever(root=corpus, provider=translator, fetch_html=unavailable_html)
    result = docs.retrieve(RetrievalQuery('What is hypothyroidism?', 'document'))
    assert translator.calls == 0
    assert result.facts[0].source.locator == 'https://medlineplus.gov/hypothyroidism.html'


def test_vietnamese_source_answers_vietnamese_question_without_translation(corpus):  # noqa: F811
    add_document(corpus, 'data/rag/raw/sot_xuat_huyet.pdf', 'Cham soc sot xuat huyet tai nha', 'vi',
                 'Sot xuat huyet: cho nguoi benh nghi ngoi, uong du nuoc va theo doi dau hieu canh bao.')
    translator = CountingTranslator('dengue home care')
    docs = LocalDocumentRetriever(root=corpus, provider=translator, fetch_html=unavailable_html)
    result = docs.retrieve(RetrievalQuery('Sốt xuất huyết chăm sóc tại nhà như thế nào?', 'document'))
    assert translator.calls == 0
    assert result.facts and result.facts[0].source.locator.startswith('data/rag/raw/sot_xuat_huyet.pdf')
    assert not any('Chưa dịch được' in line for line in result.limitations)
    # No matching Vietnamese source: the cross-language search still translates.
    translator.english = 'What is hypothyroidism?'
    result = docs.retrieve(RetrievalQuery('Suy giáp là gì?', 'document'))
    assert translator.calls == 1
    assert result.facts[0].source.locator == 'https://medlineplus.gov/hypothyroidism.html'


def test_vietnamese_source_without_reliable_text_order_never_answers_alone(corpus):  # noqa: F811
    add_document(corpus, 'data/rag/raw/two_columns.pdf', 'Cham soc sot xuat huyet tai nha', 'vi',
                 'Sot xuat huyet cham soc tai nha: nghi ngoi va uong du nuoc.')
    paths = ['data/rag/raw/mplus_topics.xml', 'data/rag/raw/WHO-HIS-SDS-2019.4-eng.pdf']
    scope = mapping(*[{'path': p, 'decision': 'include'} for p in paths],
                    {'path': 'data/rag/raw/two_columns.pdf', 'decision': 'include', 'native_shortcut': False})
    translator = CountingTranslator('dengue home care')
    docs = LocalDocumentRetriever(root=corpus, provider=translator, fetch_html=unavailable_html, scope=scope)
    docs.retrieve(RetrievalQuery('Sốt xuất huyết chăm sóc tại nhà như thế nào?', 'document'))
    assert translator.calls == 1


# -- evidence de-duplication and prompt size ------------------------------------------------

def test_overlapping_chunks_supply_each_sentence_once_and_scope_once():
    ref = EvidenceRef(source_id='doc:1', locator='https://medlineplus.gov/gout.html', scope='Gout; đối tượng: chưa xác minh')
    first = 'Gout is a type of arthritis. It causes pain and swelling in the joints. Attacks often start at night.'
    second = 'It causes pain and swelling in the joints. Attacks often start at night. Treatment can relieve symptoms.'
    result = RetrievalResult(status='PARTIAL', coverage='DOCUMENT_EXCERPTS', facts=[
        VerifiedFact(fact_id='a', text=first, source=ref), VerifiedFact(fact_id='b', text=second, source=ref)])
    seen = []

    def handler(request):
        data = json.loads(json.loads(request.content)['messages'][1]['content'])
        seen.append(data)
        if 'checks' in data:
            return httpx.Response(200, json={'done': True, 'message': {'content': json.dumps({'supported': [True]})}})
        quote = next(q for q in data['quotes'] if q['text'].startswith('Gout is'))
        content = {'statements': [{'quote_id': quote['quote_id'], 'text_vi': 'Gút là một dạng viêm khớp.'}]}
        return httpx.Response(200, json={'done': True, 'message': {'content': json.dumps(content)}})

    answer = GroundedComposer(OllamaProvider('fixture', transport=httpx.MockTransport(handler))).compose('Gút là gì?', result)
    quotes = seen[0]['quotes']
    assert [q['text'] for q in quotes] == ['Gout is a type of arthritis.', 'It causes pain and swelling in the joints.',
                                          'Attacks often start at night.', 'Treatment can relieve symptoms.']
    assert seen[0]['sources'] == [{'source': 's1', 'scope': ref.scope}] and {q['source'] for q in quotes} == {'s1'}
    assert answer.composition == 'QWEN_GROUNDED_DOCUMENT' and 'Gút là một dạng viêm khớp. [1]' in answer.text


# -- routing: approval restrictions and document questions ---------------------------------

def route(text, **kwargs):
    kwargs.setdefault('catalog_available', True)
    return router.route(text, safety=assess(text), document_question=document_question(text), **kwargs)


@pytest.mark.parametrize('text', ['Thuốc Zentrivox có tác dụng gì?', 'Wegovy có tác dụng gì?', 'Zentrivox dùng để làm gì?'])
def test_unknown_product_indication_questions_never_reach_document_rag(text):
    assert route(text).route == router.MED_LOOKUP
    assert route(text, catalog_available=False).route == router.MED_LOOKUP
    assert route(text, catalog_available=False, catalog_failed=True).reason == 'catalog_unavailable'

    class Forbidden:
        def retrieve(self, query):
            pytest.fail('An unapproved product indication must not be answered from documents')
    service = ApplicationService(FakeCore(), MockProvider(), documents=Forbidden())
    start = service.start()
    response = service.send(TurnRequest(workflow_id=start.workflow_id, revision=start.revision, text=text))
    assert not response.entries and 'chỉ định' not in response.assistant_message


@pytest.mark.parametrize('text', ['Theo tài liệu NCCIH, gừng có tác dụng gì?', 'Trà hoa cúc có tác dụng gì?',
                                  'Theo MedlinePlus, suy giáp là gì?'])
def test_topics_and_named_sources_are_not_product_names(text):
    assert not router.foreign_name(text) or text.startswith('Theo MedlinePlus')
    assert route(text).route != router.MED_LOOKUP


def test_note_taking_question_is_a_document_question_not_a_save_action():
    assert document_question('Người bị đái tháo đường type 2 nên lưu ý gì về lối sống?')
    assert not document_question('Lưu thuốc này vào danh sách giúp tôi')


def test_explicit_who_request_can_use_both_who_documents(corpus):  # noqa: F811
    add_document(corpus, 'data/rag/raw/9789240003910-eng.pdf', 'Doing what matters in times of stress', 'en',
                 'Stress management: grounding, unhooking from difficult thoughts and acting on your values reduce stress.')
    translator = CountingTranslator('According to WHO, how can I cope with stress?')
    docs = LocalDocumentRetriever(root=corpus, provider=translator, fetch_html=unavailable_html)
    result = docs.retrieve(RetrievalQuery('Theo tài liệu WHO, làm thế nào để đối phó với căng thẳng?', 'document'))
    assert result.facts and result.facts[0].source.locator.startswith('data/rag/raw/9789240003910-eng.pdf')


def test_source_list_numbers_match_statement_citations():
    refs = [EvidenceRef(source_id=f'doc:{n}', locator=f'https://medlineplus.gov/topic{n}.html', scope=f'Topic {n}')
            for n in (1, 2)]
    result = RetrievalResult(status='PARTIAL', coverage='DOCUMENT_EXCERPTS', facts=[
        VerifiedFact(fact_id='a', text='Topic one causes fatigue in adults.', source=refs[0]),
        VerifiedFact(fact_id='b', text='Topic two causes weight gain in adults.', source=refs[1])])

    def handler(request):
        data = json.loads(json.loads(request.content)['messages'][1]['content'])
        if 'checks' in data:
            return httpx.Response(200, json={'done': True, 'message': {'content': json.dumps({'supported': [True, True]})}})
        ids = {q['text'][:9]: q['quote_id'] for q in data['quotes']}
        content = {'statements': [{'quote_id': ids['Topic one'], 'text_vi': 'Chủ đề một gây mệt mỏi ở người lớn.'},
                                  {'quote_id': ids['Topic two'], 'text_vi': 'Chủ đề hai gây tăng cân ở người lớn.'}]}
        return httpx.Response(200, json={'done': True, 'message': {'content': json.dumps(content)}})

    answer = GroundedComposer(OllamaProvider('fixture', transport=httpx.MockTransport(handler))).compose('Câu hỏi?', result)
    sources = next(line for line in answer.text.splitlines() if line.startswith('Nguồn: '))
    assert 'mệt mỏi ở người lớn. [1]' in answer.text and 'tăng cân ở người lớn. [2]' in answer.text
    assert sources.startswith('Nguồn: [1] ') and '; [2] ' in sources and '[0]' not in sources


@pytest.mark.parametrize('text', ['Bệnh này có lây không?', 'Cái đó có nguy hiểm không?', 'Tài liệu này dành cho ai?'])
def test_unresolvable_topic_reference_asks_for_the_topic_without_retrieval(text):
    assert route(text).route == router.CLARIFY

    class Forbidden:
        def retrieve(self, query):
            pytest.fail('An unresolved reference must not be searched on its generic words')
    service = ApplicationService(FakeCore(), MockProvider(), documents=Forbidden())
    start = service.start()
    response = service.send(TurnRequest(workflow_id=start.workflow_id, revision=start.revision, text=text))
    assert 'bệnh hay triệu chứng nào' in response.assistant_message and not response.entries


# -- G5 review fixes: evidence alignment, partial retention, emergency priority ----------------

def _three_statement_answer(verdicts, texts):
    ref = EvidenceRef(source_id='doc:1', locator='https://medlineplus.gov/hepatitisb.html', scope='Hepatitis B')
    passage = ('What is hepatitis B? Hepatitis B is a viral infection of the liver. '
               'It spreads through blood and body fluids. A vaccine can prevent it.')
    result = RetrievalResult(status='PARTIAL', coverage='DOCUMENT_EXCERPTS',
                             facts=[VerifiedFact(fact_id='a', text=passage, source=ref)])
    seen = []

    def handler(request):
        data = json.loads(json.loads(request.content)['messages'][1]['content'])
        seen.append(data)
        if 'checks' in data:
            return httpx.Response(200, json={'done': True, 'message': {'content': json.dumps({'supported': verdicts})}})
        ids = [q['quote_id'] for q in data['quotes']]
        content = {'statements': [{'quote_id': i, 'text_vi': t} for i, t in zip(ids, texts)]}
        return httpx.Response(200, json={'done': True, 'message': {'content': json.dumps(content)}})

    answer = GroundedComposer(OllamaProvider('fixture', transport=httpx.MockTransport(handler))).compose(
        'Viêm gan B là gì?', result)
    return answer, seen


TEXTS = ['Viêm gan B là bệnh nhiễm virus ở gan.', 'Bệnh lây qua máu và dịch cơ thể.', 'Vắc xin giúp phòng bệnh.']


def test_heading_question_is_merged_with_its_answer_sentence():
    _, seen = _three_statement_answer([True, True, True], TEXTS)
    assert [q['text'] for q in seen[0]['quotes']][0] == 'What is hepatitis B? Hepatitis B is a viral infection of the liver.'


def test_one_unsupported_statement_without_qualification_is_dropped_and_disclosed():
    answer, _ = _three_statement_answer([True, False, True], TEXTS)
    assert answer.composition == 'QWEN_GROUNDED_DOCUMENT'
    assert 'lây qua máu' not in answer.text and 'virus ở gan. [1]' in answer.text
    assert 'đã được lược bỏ' in answer.text


@pytest.mark.parametrize('verdicts, texts', [
    ([True, False, False], TEXTS),                                              # dropped majority
    ([False], TEXTS[:1]),                                                       # nothing left
    ([True, False, True], [TEXTS[0], 'Không nên tự ý dùng thuốc.', TEXTS[2]]),  # dropped qualification
])
def test_partial_answers_fail_closed_when_the_remainder_may_mislead(verdicts, texts):
    answer, _ = _three_statement_answer(verdicts, texts)
    assert answer.composition == 'TEMPLATE_FALLBACK'


@pytest.mark.parametrize('text', ['Theo WHO, tôi bị đau ngực có phải nhồi máu cơ tim không?',
                                  'Theo tài liệu, bà tôi đang bị đột quỵ thì phải làm gì?'])
def test_suspected_heart_attack_or_stroke_is_answered_before_any_retrieval(text):
    assert route(text).route == router.EMERGENCY

    class Forbidden:
        def retrieve(self, query):
            pytest.fail('An emergency must not be answered from documents')
    service = ApplicationService(FakeCore(), MockProvider(), documents=Forbidden())
    start = service.start()
    response = service.send(TurnRequest(workflow_id=start.workflow_id, revision=start.revision, text=text))
    assert '115' in response.assistant_message and 'Đừng tự lái xe' in response.assistant_message


def test_educational_heart_attack_question_still_reaches_document_rag():
    assert route('Theo MedlinePlus, dấu hiệu nhồi máu cơ tim là gì?').route == router.DOC_RAG


@pytest.mark.parametrize('text', ['Chụp MRI dùng để làm gì?', 'MRI có tác dụng gì?', 'CT scan dùng để làm gì?',
                                  'Đo ECG dùng để làm gì?', 'Xét nghiệm HbA1c dùng để làm gì?',
                                  'Siêu âm Doppler dùng để làm gì?', 'PET-CT dùng để làm gì?'])
def test_diagnostic_procedures_are_knowledge_questions_not_medications(text):
    assert router.procedure_question(text)
    assert route(text).route == router.DOC_RAG


@pytest.mark.parametrize('text', ['Thuốc MRI dùng để làm gì?',               # medication wording wins
                                  'Zentrivox và MRI dùng để làm gì?',        # an unexplained product-like name
                                  'Xét nghiệm xong thì Zentrivox dùng để làm gì?'])  # wording not next to the name
def test_procedure_wording_does_not_unlock_unknown_products(text):
    assert not router.procedure_question(text)
    assert route(text).route != router.DOC_RAG


def test_procedure_reading_needs_no_catalog_evidence_against_it():
    assert route('MRI có tác dụng gì?', suggestions=('mirena',)).route == router.MED_LOOKUP


@pytest.mark.parametrize('text', ['Thủ tục thanh toán bảo hiểm y tế khi đi khám bệnh như thế nào?',
                                  'Danh mục vắc xin bắt buộc theo Thông tư 52 gồm những gì?'])
def test_administrative_questions_abstain_without_model_calls_in_the_repository_scope(corpus, text):  # noqa: F811
    translator = CountingTranslator('health insurance payment procedure')
    scoped = LocalDocumentRetriever(root=corpus, provider=translator, fetch_html=unavailable_html,
                                    scope=rag_scope.from_mapping({'name': 't', 'administrative_questions': 'exclude',
                                                                  'documents': []}))
    result = scoped.retrieve(RetrievalQuery(text, 'document'))
    assert result.coverage == 'NO_DOCUMENT_EVIDENCE' and not result.facts and translator.calls == 0
    assert rag_scope.from_mapping(rag_scope.REPOSITORY_SCOPE).answers_administrative is False
    assert rag_scope.ALL_DOCUMENTS.answers_administrative is True


def test_preparing_medicines_for_a_visit_is_not_an_administrative_question():
    from module1_intake.nlp.qa_pipeline.rag.scope import ADMINISTRATIVE_QUESTION
    from module1_intake.nlp.qa_pipeline.rag.documents import folded
    assert not ADMINISTRATIVE_QUESTION.search(folded('Trước khi đi khám bệnh cần chuẩn bị gì về thuốc?'))
