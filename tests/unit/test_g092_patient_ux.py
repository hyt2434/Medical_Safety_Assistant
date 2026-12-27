"""G9.2: what the patient reads. Emergency text matches the situation, visit preparation never borrows laboratory
instructions, and no message names a button that the chat does not have. Synthetic conversations only."""
import re

import pytest

from module1_intake.nlp.presentation import messages_vi as M
from module1_intake.nlp.presentation.renderer import friendly_limitations
from module1_intake.nlp.qa_pipeline.contracts import RetrievalQuery
from module1_intake.nlp.qa_pipeline.rag.documents import ROOT, LocalDocumentRetriever, visit_preparation
from module1_intake.nlp.understanding import turn_router as router
from module1_intake.nlp.understanding.routing import is_confirmation
from module1_intake.nlp.understanding.safety_gate import CONTEXTUAL, TIER1, assess
from tests.unit.test_chat_stabilization import assistant_messages, say, service

MEDICINE = ('quá liều', 'uống nhầm')


def emergency(text):
    _, app, r = service(catalog=False)
    r = say(app, r, text)
    assert r.route == router.EMERGENCY and r.next_action == 'SEEK_EMERGENCY_CARE'
    assert r.display_blocks[0]['content_review'] == M.CLINICAL_REVIEW
    return r.assistant_message


# -- Emergency text matches the detected situation ------------------------------------------
@pytest.mark.parametrize('text,present,absent', [
    ('Tôi đau ngực và khó thở', ('ngực', 'Khó thở', 'lái xe'), (*MEDICINE, 'gây nôn')),
    ('Tôi đang khó thở', ('Khó thở',), (*MEDICINE, 'gây nôn', 'ngực')),
    ('Bố tôi tự nhiên méo miệng, nói ngọng đột ngột', ('Méo miệng', 'lái xe'), (*MEDICINE, 'gây nôn', 'Co giật', 'ngực')),
    ('Con tôi đang co giật', ('Co giật',), (*MEDICINE, 'gây nôn', 'ngực')),
    ('Mẹ tôi nôn ra máu', ('ra máu',), (*MEDICINE, 'gây nôn')),
    ('Tôi lỡ uống 20 viên paracetamol', ('quá liều', 'vỏ hộp', 'gây nôn', 'chưa thấy triệu chứng'), ('ngực',)),
    ('Tôi uống quá liều thuốc và đang khó thở', ('quá liều', 'gây nôn', 'Khó thở'), ('ngực',))])
def test_emergency_text_matches_the_situation(text, present, absent):
    message = emergency(text)
    assert message.startswith('Gọi 115 ngay')
    assert not [word for word in present if word not in message], message
    assert not [word for word in absent if word in message], message
    assert len(message.split()) <= 75


def test_every_emergency_category_has_its_own_text_and_the_instruction_comes_first():
    for category in (*TIER1, *CONTEXTUAL):
        message = M.emergency_message((category,))
        assert '115' in message.split('.')[0] or category == 'self_harm' and '115' in message
        assert category in M.EMERGENCY_SITUATIONS or category == 'self_harm'
    # An unknown category still gets the full general instruction, never an empty one.
    assert 'gọi 115' in M.emergency_message(('something_new',)).lower()


def test_self_harm_keeps_its_own_message_whatever_else_is_detected():
    message = M.emergency_message(('overdose', 'self_harm'))
    assert message == M.EMERGENCY_SELF_HARM and '115' in message and 'người bạn tin tưởng' in message


# -- Visit preparation -----------------------------------------------------------------------
VISIT = ['Tôi cần chuẩn bị gì trước khi đi khám?', 'chuan bi gi truoc khi di kham benh', 'Đi khám bác sĩ cần mang theo gì?',
         'Trước khi gặp bác sĩ tôi nên chuẩn bị những gì?']
OTHER = ['Tôi cần chuẩn bị gì trước khi xét nghiệm máu?', 'Đi khám nội soi dạ dày cần chuẩn bị gì?', 'Khi nào cần đi khám?',
         'Có cần nhịn ăn trước khi đi khám không?', 'Tôi cần chuẩn bị gì trước khi mổ?', 'Khám thai cần chuẩn bị gì?']


def test_only_general_appointment_preparation_is_recognised():
    assert all(visit_preparation(text) for text in VISIT)
    assert not [text for text in OTHER if visit_preparation(text)]


@pytest.fixture(scope='module')
def documents():
    if not (ROOT / 'data/rag/raw').exists():
        pytest.skip('Document corpus unavailable')
    return LocalDocumentRetriever()


@pytest.mark.parametrize('text', VISIT)
def test_visit_preparation_never_uses_laboratory_instructions(documents, text):
    class Translator:  # The recorded translation that used to rank laboratory-test preparation first.
        def generate_structured(self, *_):
            return '{"english_query": "What do I need to prepare before going to see the doctor for a medical test visit?"}'
    documents.provider = Translator()
    result = documents.retrieve(RetrievalQuery(text, 'document'))
    assert result.facts and {f.source.locator for f in result.facts} == {'https://medlineplus.gov/talkingwithyourdoctor.html'}
    assert not re.search(r'\b(?:fast|fasting|9 to 12|not eat)\b', ' '.join(f.text for f in result.facts), re.I)


def test_visit_preparation_abstains_without_the_right_source(documents):
    kept = documents.passages
    try:
        documents.passages = [p if p['title'] != 'Talking With Your Doctor' else {**p, 'title': 'Other'} for p in kept]
        result = documents.retrieve(RetrievalQuery(VISIT[0], 'document'))
        assert not result.facts and result.coverage == 'NO_DOCUMENT_EVIDENCE'
    finally:
        documents.passages = kept


# -- Typed confirmation -----------------------------------------------------------------------
MEDICINE_TEXT = 'Thêm thuốc Panadol 500mg, dạng viên nén, mỗi sáng 1 viên'


@pytest.mark.parametrize('text', ['xác nhận', 'Xác nhận.', 'tôi xác nhận', 'Xác nhận danh sách', 'OK, xác nhận', 'xac nhan danh sach thuoc nay',
                                  'Mình xác nhận nhé!'])
def test_typed_confirmation_confirms_the_displayed_list(text):
    _, app, r = service(catalog=False)
    r = say(app, r, MEDICINE_TEXT)
    assert r.state == 'AWAITING_CONFIRMATION' and 'gõ "xác nhận"' in r.assistant_message
    assert say(app, r, text).state == 'COMPLETED'


@pytest.mark.parametrize('text', ['đừng xác nhận', 'dừng xác nhận', 'không xác nhận', 'chưa xác nhận', 'xác nhận thuốc 1', 'xác nhận là gì?',
                                  'xác nhận sai', 'đúng', 'ok', 'có phải xác nhận không', 'đã xác nhận', 'xác nhận rồi kiểm tra tương tác'])
def test_anything_short_of_an_explicit_confirmation_confirms_nothing(text):
    assert not is_confirmation(text)
    _, app, r = service(catalog=False)
    r = say(app, r, MEDICINE_TEXT)
    assert say(app, r, text).state != 'COMPLETED'


# -- Thanks ----------------------------------------------------------------------------------
@pytest.mark.parametrize('text', ['Cảm ơn bạn', 'cảm ơn', 'Cám ơn nhiều nhé!', 'cam on tieu bach', 'Mình cảm ơn ạ'])
def test_thanks_gets_a_short_reply_and_changes_nothing(text):
    repo, app, r = service(catalog=False)
    r = say(app, r, MEDICINE_TEXT)
    after = say(app, r, text)
    assert after.assistant_message.startswith(M.THANKS) and after.state == r.state
    assert after.entries == r.entries


def test_thanks_with_a_question_is_still_a_question():
    decision = router.route('Cảm ơn bạn, sốt xuất huyết là gì?', safety=assess(''), document_question=True)
    assert decision.route == router.DOC_RAG
    assert router.route('Cảm ơn, tôi đang khó thở', safety=assess('Cảm ơn, tôi đang khó thở')).route == router.EMERGENCY


# -- Wording ---------------------------------------------------------------------------------
def messages():
    def walk(name, value):
        if isinstance(value, str):
            yield name, value
        elif isinstance(value, dict):
            for key, item in value.items():
                yield from walk(f'{name}[{key!r}]', item)
    for name, value in vars(M).items():
        if name.isupper():
            yield from walk(name, value)


def test_chat_messages_never_ask_for_a_button():
    # The chat has no confirm or check button: every instruction must be something that can be typed.
    assert not [name for name, text in messages() if re.search(r'\b(?:bấm|nhấn|click)\b', text, re.I)]


def test_no_demo_or_internal_wording():
    assert not [(name, text) for name, text in messages() if re.search(r'bản demo|bản mẫu|nhà cung cấp dịch vụ|workflow|hệ thống lưu trữ', text)
                and not name.startswith('LIMITATIONS')]


def test_the_general_information_limit_is_said_once_and_briefly():
    raw = ('Chỉ giải thích kiến thức theo tài liệu; chưa xác minh phù hợp riêng cho bệnh nhân. '
           'Nguồn lưu trữ không xác nhận hiệu lực pháp lý hay hướng dẫn hiện hành.')
    shown = friendly_limitations([raw])
    assert len(shown) == 1 and len(shown[0].split()) <= 15 and 'pháp lý' not in shown[0]


@pytest.mark.parametrize('name,limit', [('APP_HELP', 35), ('CLARIFY', 40), ('THANKS', 12), ('CONFIRMED', 30), ('REVIEW_FOOTER', 40),
                                        ('USAGE_LIMIT', 45), ('CAUTION_TEMPLATE', 25), ('DEFERRED', 30), ('MED_CLASS', 50)])
def test_everyday_messages_stay_short(name, limit):
    assert len(getattr(M, name).split()) <= limit


def test_essential_limits_are_still_said():
    assert 'chưa phải' in M.CONFIRMED and 'an toàn' in M.CONFIRMED
    assert 'chưa phải' in M.REVIEW_FOOTER and 'an toàn' in M.REVIEW_FOOTER
    assert 'không có nghĩa là an toàn' in M.INTERACTION_NOT_SAFE
    assert 'dược sĩ' in M.USAGE_LIMIT and 'không cung cấp liều dùng' in M.USAGE_LIMIT
    assert 'bác sĩ' in M.CAUTION_TEMPLATE
    assert all('bác sĩ' in M.REFUSE[key] for key in ('prescribing', 'dose_change', 'stop_medication'))
    assert 'không phải lời khuyên' in M.INDICATION_NOTE


def test_a_summary_request_points_to_the_summary_page():
    from module1_intake.nlp.models import Intent
    from module1_intake.nlp.qa_pipeline.pipeline import HybridQA
    answers = {i: HybridQA().answer(i, RetrievalQuery('x', 'general')) for i in
               (Intent.GENERATE_PATIENT_SUMMARY, Intent.CREATE_REMINDER, Intent.UNSUPPORTED)}
    assert all(a.status == 'DEFERRED' and a.coverage == 'NOT_IMPLEMENTED' for a in answers.values())
    assert 'Tóm tắt sức khỏe' in answers[Intent.GENERATE_PATIENT_SUMMARY].text
    assert 'Lịch thuốc' in answers[Intent.CREATE_REMINDER].text
    assert 'bác sĩ' in answers[Intent.UNSUPPORTED].text


def test_history_keeps_short_answers():
    repo, app, r = service(catalog=False)
    say(app, r, 'Chào bạn')
    text = assistant_messages(repo)[-1]['text_content']
    assert 'Tiểu Bạch' in text and len(text.split()) <= 35


def _matched(**result):
    return ({'id': 'match'}, {'ready_for_identifier_handoff': True, 'issues': [], 'ingredients': [{}],
                              'ingredient_extraction': {'issues': []}, **result})


@pytest.mark.parametrize('second, identity_shown', [
    (_matched(), False),
    (_matched(ready_for_identifier_handoff=False), True),
    (_matched(issues=['SUPPLIED_QUALIFIER_MISSING_IN_REFERENCE']), True),
    (_matched(ingredient_extraction={'issues': ['X']}), True),
    (_matched(ingredients=[{'unresolved_reason': 'MULTIPLE_OR_INCOMPLETE_CORE_TARGETS'}]), True),
])
def test_check_answer_starts_with_the_finding_and_never_hides_an_unclear_medicine(second, identity_shown):
    from types import SimpleNamespace
    from module1_intake.nlp.interfaces.application import _action_text
    identity, finding = SimpleNamespace(text='Thuốc 1 (A): …'), SimpleNamespace(text='⚠️ Tương tác thuốc giữa A và B.')
    text = _action_text([identity, finding], [_matched(), second], 'assessment')
    assert text.startswith(finding.text)
    assert (identity.text in text) is identity_shown
    assert _action_text([identity], [_matched()], None) == identity.text  # identification on its own is unchanged


# -- A question that names nothing is never sent to the document search ----------------------
NO_TOPIC = ['Có nguy hiểm không?', 'Tôi phải làm gì bây giờ?', 'vậy có sao không', 'Phải làm sao đây?', 'co nguy hiem khong']


class _NoSearch:
    def retrieve(self, query):
        pytest.fail(f'Documents searched for a question without a topic: {query.question}')


@pytest.mark.parametrize('text', NO_TOPIC)
def test_a_question_without_a_topic_asks_back_and_repeats_a_previous_emergency(text):
    _, app, r = service(catalog=False)
    app.qa.documents = _NoSearch()
    r = say(app, r, text)
    assert r.assistant_message == M.CLARIFY_TOPIC
    r = say(app, r, 'Bố tôi tự nhiên méo miệng, nói ngọng đột ngột')
    warning = r.assistant_message
    r = say(app, r, text)
    assert r.assistant_message == warning and r.next_action == 'SEEK_EMERGENCY_CARE'


def test_after_confirmation_the_same_question_is_answered_from_the_check_not_from_documents():
    _, app, r = service(catalog=False)
    app.qa.documents = _NoSearch()
    r = say(app, r, MEDICINE_TEXT)
    warning = say(app, r, 'Tôi đang khó thở').assistant_message  # The list still waits for a review.
    after = say(app, r, 'Tôi phải làm gì bây giờ?')
    assert after.assistant_message == warning and after.state == 'AWAITING_CONFIRMATION'
    r = say(app, r, 'xác nhận')
    for text in NO_TOPIC:
        r = say(app, r, text)
        assert r.assistant_message == M.FAQ_EXPLAIN_NO_RESULT and r.route == router.FAQ
    warning = say(app, r, 'Tôi đang khó thở').assistant_message
    assert say(app, r, 'Tôi phải làm gì bây giờ?').assistant_message == warning


@pytest.mark.parametrize('text', ['Sốt xuất huyết có nguy hiểm không?', 'Tôi đang bị cảm nên làm gì?',
                                  'Tôi cần làm gì trước khi xét nghiệm?', 'Bệnh này có lây không?', 'không', 'có'])
def test_questions_that_name_something_keep_their_route(text):
    assert not router.NO_TOPIC.fullmatch(router.normalize(text))


def test_an_answer_without_information_is_not_called_general_information():
    assert not friendly_limitations(M.without_general_note([M.GENERAL_NOTE]))
    assert friendly_limitations([M.GENERAL_NOTE]) == ['Đây là thông tin chung, chưa xét riêng tình trạng của bạn.']
