"""G8.4: Whisper prompt guard, catalog name hints, and the voice draft lifecycle around emergencies and commands."""
import math
from types import SimpleNamespace as NS
from uuid import uuid4

import numpy as np
import pytest

from module1_intake import api
from module1_intake.nlp.interfaces.application import (
    ApplicationService, ConfirmationRequest, TurnRequest, VoiceDraftRequest, VoiceEditRequest,
)
from module1_intake.nlp.models import Intent
from module1_intake.nlp.presentation import messages_vi as M
from module1_intake.nlp.understanding.providers import MockProvider
from module1_intake.voice import ASRResult, VoiceInputError, WhisperASR, transcribe_voice
from module1_intake.voice.asr import PROMPT_VI
from module1_intake.voice.name_hints import (
    NameIndex, name_hints, separate_repeated_number, spoken_command,
)
from tests.unit.module1_intake.test_voice_chatbot import TEXT, VoiceCore, draft_args, preview, submit

NAMES = ['Vascam', 'Ibu Hera 400', 'Hatacil 500', 'DOMESIM 20 mg', 'Panadol Extra', 'Domperidon', 'Vacoprid 50',
         'Cecorte 30', 'Opsumit', 'Ozempic', 'Atorvastatin', 'Metformin', 'Sorofen 400']


# --- Whisper prompt guard ----------------------------------------------------
class TwoReadings:
    """One text with the prompt, another without it."""
    def __init__(self, prompted, plain, no_speech=0.1):
        self.texts, self.no_speech, self.calls = {True: prompted, False: plain}, no_speech, []

    def transcribe(self, samples, **options):
        self.calls.append(options['initial_prompt'])
        text = self.texts[options['initial_prompt'] is not None]
        return iter([NS(start=0, end=2, text=text, avg_logprob=math.log(.7), no_speech_prob=self.no_speech)] if text else []), None


def heard(prompted, plain, language='vi-VN', **kw):
    model = TwoReadings(prompted, plain, **kw)
    asr = WhisperASR(model=model)
    asr._decode = lambda _: np.full(16000, .1, np.float32)
    try:
        result = asr.transcribe(b'x', language)
        return result.text, result.unsure_numbers
    except VoiceInputError as error:
        return error.code, ()


def test_prompt_contains_no_medicine_name():
    from module1_intake.nlp.qa_pipeline.catalog import load_index
    assert load_index().mentions(PROMPT_VI) == []


@pytest.mark.parametrize('prompted,plain', [
    ('Thuốc 20mg, viên nang, mỗi sáng 1 viên.', 'Mà ghi lìm yêu mô sân mà sân nên ta ní phim'),
    ('Tôi đang uống 300mg, viên nang, mỗi tối 2 viên.', 'Hỡi xíu mũ, mi pháp nén đi'),
    ('Tôi uống thuốc 5mg.', "Tôi uống thuốc Ader's Fadin 5, 5 mg."),  # The prompted reading lost the name.
    ('Tôi uống thuốc 20, 500mg.', 'tôi uống thuốc đô mô bôn 500mg'),
    ('Bác sĩ kê cho tôi 200mg, viên nén.', 'Bác sĩ cây cho tồi Milurid 200 mg, viên nén.'),
])
def test_invented_prompt_text_is_replaced_by_what_was_heard(prompted, plain):
    assert heard(prompted, plain)[0] == plain


@pytest.mark.parametrize('prompted,plain', [('Xác nhận.', 'Sắc Nhân'), ('Không rõ.', 'không gió'), ('Viên nang.', 'Việt Nam'), ('5mg.', 'Năm mý lý găm!')])
def test_short_answers_that_agree_are_kept(prompted, plain):
    assert heard(prompted, plain) == (prompted, ())


def test_noise_gives_no_text_and_other_languages_get_no_prompt():
    assert heard('Tôi đang uống Vascam 5mg.', '')[0] == 'Tôi đang uống Vascam 5mg.'
    assert heard('Hủy yêu cầu.', 'Hãy subscribe cho kênh', no_speech=.8)[0] == 'NO_SPEECH_DETECTED'
    assert heard('Thuốc 20mg, viên nang.', '')[0] == 'NO_SPEECH_DETECTED'
    assert heard('', 'I take aspirin', language='en-US')[0] == 'I take aspirin'


def test_a_number_the_readings_disagree_on_is_reported():
    # Measured in G8.4: the prompt turned a spoken 5 mg into 500 mg and dropped the name.
    assert heard('Tôi uống thuốc 500, 500mg.', 'Tôi uống thuốc Adidas Vadin 5, 5 mg.') == ('Tôi uống thuốc Adidas Vadin 5, 5 mg.', ('5', '500'))
    assert heard('Tôi đang uống Candovas 8, 8mg', 'Tôi đang uống Candovas 8.8mg') == ('Tôi đang uống Candovas 8, 8mg', ('8', '8.8'))
    for prompted, plain in (('X 2mg, 1 viên', 'X hai milligram, một viên'), ('X 250mg', 'X hai trăm năm mươi mg'), ('X 15, 15mg', 'X mười lăm, mười lăm mg'),
                            ('X 205mg', 'X hai trăm lẻ năm mg'), ('X 0,5mg', 'X 0.5 mg'), ('X 120, 120mg', 'X một trăm hai mươi, một trăm hai mươi mg')):
        assert heard('Tôi uống ' + prompted, 'Tôi uống ' + plain)[1] == ()
    out = transcribe_voice(b'x', engine=NS(transcribe=lambda *_: ASRResult('X 5mg', .9, ('5', '500'))))
    assert out['unsure_numbers'] == ['5', '500']


# --- Name hints ----------------------------------------------------------------
@pytest.fixture(scope='module')
def index():
    return NameIndex(NAMES)


@pytest.mark.parametrize('text,part,first', [
    ('Tôi đang uống và scam 5mg, viên nén, mỗi sáng 1 viên.', 'và scam', 'Vascam'),
    ('Tôi đang uống và scam mũi sáng một viên.', 'và scam', 'Vascam'),
    ('Bác sĩ cây cho tồi và culprit 50-50mg, viên nén bao phim.', 'và culprit', 'Vacoprid'),
    ('Mẹ tôi dùng xe cót 30-30mg, buổi trưa 2 viên.', 'xe cót', 'Cecorte'),
    ('Tôi đang uống derma sim 20mg, viên nén.', 'derma sim', 'DOMESIM'),
])
def test_misheard_name_offers_the_registered_name(index, text, part, first):
    [hint] = name_hints(text, index)
    assert (hint.heard, hint.options[0], hint.in_catalog) == (part, first, False)
    assert text[hint.start:hint.end] == hint.heard


def test_name_as_registered_is_reported_and_an_unknown_one_gets_no_option(index):
    known, unknown = name_hints('Tôi đang uống Domperidon 10mg, buổi sáng và Quxbrik 5mg, buổi tối.', index)
    assert known.in_catalog and known.options == ()
    assert unknown.heard.endswith('Quxbrik') and not unknown.in_catalog and unknown.options == ()


@pytest.mark.parametrize('text', ['Tôi quên uống thuốc tối qua.', 'Thuốc này uống trước hay sau khi ăn?', 'Viên nén bao phim.', '5mg',
                                  'Tôi bị khó thở và nổi mê đây.', 'Tôi uống thuốc huyết áp mỗi sáng.', 'Bác sĩ kê cho tôi thuốc đau dạ dày và thuốc hạ mỡ máu.', 'Tôi uống cà phê mỗi sáng.', 'Tôi uống nước ép bưởi với thuốc này.', ''])
def test_no_hint_without_a_medicine_name(index, text):
    assert name_hints(text, index) == []


def test_options_never_carry_a_number_and_hints_change_nothing(index):
    text = 'Tôi đang uống hata so 500, 500mg.'
    hints = name_hints(text, index)
    assert not any(ch.isdigit() for h in hints for o in h.options for ch in o)
    assert text == 'Tôi đang uống hata so 500, 500mg.'


def test_repeated_number_is_separated_and_real_ranges_stay():
    assert separate_repeated_number('Ibu Hera 400-400mg và X 5 - 5 mg') == 'Ibu Hera 400, 400mg và X 5, 5 mg'
    for text in ('500-1000mg', '1.5-5mg', '2-2 viên', '15-5mg'):
        assert separate_repeated_number(text) == text


def test_only_a_near_command_is_offered():
    assert spoken_command('Sắc Nhân') == 'Xác nhận' and spoken_command('Hồi yếu cầu!') == 'Hủy yêu cầu'
    for text in ('Xác nhận.', 'Không có', 'Vascam', 'Tôi không xác nhận đâu nhé', ''):
        assert spoken_command(text) is None


# --- Voice draft lifecycle -------------------------------------------------------
class Catalog:
    """Just what the hints read."""
    class index:
        products = {}
        ingredient_label = {}


@pytest.fixture
def app(monkeypatch):
    class Spoken:
        text = TEXT

        def transcribe(self, audio, language):
            return ASRResult(self.text, .9)
    speech = Spoken()
    monkeypatch.setattr(api, '_asr', speech)
    repo = VoiceCore()
    service = ApplicationService(repo, MockProvider())
    current = service.start(task=Intent.ADD_MEDICATION)
    current = service.send(TurnRequest(workflow_id=current.workflow_id, revision=current.revision, text=TEXT))
    assert current.state == 'AWAITING_CONFIRMATION'
    return repo, service, current, speech


def say(service, current, speech, text):
    speech.text = text
    return preview(service, current)


def test_sent_emergency_leaves_no_draft_and_the_review_can_still_be_confirmed(app):
    repo, service, current, speech = app
    view = say(service, current, speech, 'Tôi bị đau ngực và khó thở.')
    assert '115' in view.emergency_text and view.hints == []  # Help is visible before anything is sent.
    result = submit(service, view)
    assert result.route == 'EMERGENCY' and '115' in result.assistant_message and result.state == 'AWAITING_CONFIRMATION'
    assert service.resume_voice(result.workflow_id).draft is None
    last = list(repo.tables['conversation_messages'].values())[-1]
    assert last['role'] == 'ASSISTANT' and '115' in last['text_content']
    current = service.resume(result.workflow_id)
    done = service.confirm(ConfirmationRequest(workflow_id=current.workflow_id, revision=current.revision,
                                               request_key=uuid4(), explicit_confirmation=True))
    assert done.state == 'COMPLETED'


@pytest.mark.parametrize('text,emergency', [('Bố tôi bị có dật và ngất xịu.', True), ('Bố tôi bị co rật', True), ('Tôi bị xưng môi', True), ('mẹ tôi ngất siêu', True),
    ('Bố tôi bị co giật', True), ('Tôi không bị co dật', False), ('Tôi có đạt được không', False), ('Tôi có rất nhiều thuốc', False), ('Tôi đi siêu thị mua thuốc', False)])
def test_misheard_emergency_signs_count_only_for_the_emergency_screen(text, emergency):
    assert ApplicationService._assess_spoken(text).emergency is emergency


def test_typed_emergency_is_answered_while_a_transcript_waits(app):
    _, service, current, speech = app
    view = say(service, current, speech, 'Tôi đang uống Vascam 5mg')
    result = service.send(TurnRequest(workflow_id=view.workflow_id, revision=view.revision, text='Tôi bị khó thở'))
    assert result.route == 'EMERGENCY'
    waiting = service.resume_voice(view.workflow_id)
    assert waiting.draft == view.draft
    with pytest.raises(ValueError):
        service.send(TurnRequest(workflow_id=view.workflow_id, revision=waiting.revision, text='Panadol là thuốc gì?'))


def test_spoken_confirmation_confirms_only_the_review_on_screen(app):
    repo, service, current, speech = app
    view = say(service, current, speech, 'Xác nhận.')
    assert service.resume(current.workflow_id).state == 'AWAITING_CONFIRMATION'  # Hearing it is not enough.
    done = submit(service, view)
    assert done.state == 'COMPLETED' and service.resume_voice(done.workflow_id).draft is None
    spoken = [m for m in repo.tables['conversation_messages'].values() if m['text_content'] == 'xác nhận']
    assert spoken[-1]['metadata']['input_source'] == 'VOICE'


def test_misheard_confirmation_is_offered_and_never_applied(app):
    _, service, current, speech = app
    view = say(service, current, speech, 'Sắc Nhân')
    assert view.draft.text == 'Sắc Nhân' and [(h.kind, h.options) for h in view.hints] == [('COMMAND', ['Xác nhận'])]


def test_draft_steps_do_not_repeat_the_review_in_the_conversation(app):
    repo, service, current, speech = app
    before = len(repo.tables['conversation_messages'])
    view = say(service, current, speech, 'Tôi đang uống Vascam 5mg')
    view = service.edit_voice(VoiceEditRequest(**draft_args(view), text='Tôi đang uống Vascam 10mg'))
    view = service.discard_voice(VoiceDraftRequest(**draft_args(view)))
    assert len(repo.tables['conversation_messages']) == before and view.revision == current.revision + 3
    assert service.resume(current.workflow_id).entries == current.entries


def test_hints_use_the_catalog_and_a_broken_catalog_keeps_the_transcript(app):
    _, service, current, speech = app

    class Product:
        brand_name = 'Vascam'
    service.catalog = Catalog()
    service.catalog.index = type('Index', (), {'products': {'1': Product()}, 'ingredient_label': {}})()
    view = say(service, current, speech, 'Tôi đang uống và scam 5-5mg')
    assert view.draft.raw_transcript == 'Tôi đang uống và scam 5-5mg' and view.draft.text == 'Tôi đang uống và scam 5, 5mg'
    assert [(h.heard, h.options) for h in view.hints] == [('và scam', ['Vascam'])]
    service.catalog.index = None
    assert service.resume_voice(view.workflow_id).draft == view.draft and service.resume_voice(view.workflow_id).hints == []


def test_a_full_stop_does_not_hide_an_unknown_answer():
    from module1_intake.nlp.dialogue_management.manager import _is_unknown
    assert all(map(_is_unknown, ('Không rõ.', 'không nhớ!', ' Không biết ')))
    assert not _is_unknown('Không rõ tên thuốc.')


@pytest.mark.parametrize('words,state', [('Hủy yêu cầu.', 'CANCELLED'), ('Huy Yêu Cầu', 'CANCELLED'), ('Tôi xác nhận.', 'COMPLETED')])
def test_spoken_commands_work_with_the_full_stop_whisper_adds(app, words, state):
    _, service, current, speech = app
    assert submit(service, say(service, current, speech, words)).state == state
