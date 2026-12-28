"""G9.5.1: emergencies when the model is away, slow or wrong; what a relative's words may write; "xác nhận" before any review."""

import httpx
import pytest

from module1_intake.nlp.interfaces.application import ApplicationService
from module1_intake.nlp.presentation import messages_vi as M
from module1_intake.nlp.qa_pipeline.catalog import CatalogLookup
from module1_intake.nlp.understanding import danger_scorer, turn_router as router
from module1_intake.nlp.understanding.providers import InferenceError, OllamaProvider
from tests.unit.test_chat_stabilization import INDEX, needs_snapshot, say, service
from tests.unit.test_g095_conversation import chips, recorded, talk, warned
from tests.unit.test_nlp import FakeCore

pytestmark = needs_snapshot
ODD = 'bé nhà em cứ thẫn thờ sao ấy'  # No rule has these words.


def answer(provider, *texts):
    app = ApplicationService(FakeCore(), provider, catalog=CatalogLookup(INDEX))
    r = app.start()
    for text in texts:
        r = say(app, r, text)
    return r


def ollama(reply, **options):
    return OllamaProvider('m', transport=httpx.MockTransport(reply), **options)


def refused(request):
    raise httpx.ConnectError('refused')


def too_slow(request):
    raise httpx.ReadTimeout('slow')


@pytest.mark.parametrize('failure', [refused, too_slow])
@pytest.mark.parametrize('text', ['mẹ tôi đang co giật', 'ba toi khong tho duoc', 'bé trợn ngược rồi cứng đờ ra', 'em không muốn sống nữa'])
def test_the_emergency_answer_needs_no_model(failure, text):
    asked = []

    def reply(request):
        asked.append(request)
        return failure(request)
    r = answer(ollama(reply), text)
    assert r.route == router.EMERGENCY and '115' in r.assistant_message and not asked


@pytest.mark.parametrize('failure', [refused, too_slow])
@pytest.mark.parametrize('score, route, line', [('ALONE', True, True), ('ASKS', False, True), (None, False, False)])
def test_a_doubt_no_model_can_settle_is_judged_on_the_side_of_caution(monkeypatch, failure, score, route, line):
    monkeypatch.setattr(danger_scorer, 'score', lambda text: ('neurological', getattr(danger_scorer, score) if score else 0.0))
    r = answer(ollama(failure), ODD)
    assert (r.route == router.EMERGENCY) is route and ('115' in r.assistant_message) is line


def test_an_optional_look_that_takes_too_long_is_not_waited_for_again():
    waits = []

    def reply(request):
        waits.append(request.extensions['timeout']['read'])
        raise httpx.ReadTimeout('slow')
    provider = ollama(reply, timeout=60, cooldown=30)
    for within in (15, 15, None):
        with pytest.raises(InferenceError):
            provider.generate_structured('s', {}, {}, within=within)
    assert waits == [15, 60]  # The second look was skipped; a call the turn needs keeps its own time.


@pytest.mark.parametrize('text, danger', [('mẹ tôi hết khó thở rồi, hôm qua đi viện về', 'BREATHING'), ('tôi bị ê ẩm ngực sau khi hít đất', 'CHEST'), ('ông em bị liệt nửa người 5 năm nay rồi', 'STROKE')])
def test_the_model_does_not_bring_back_a_sign_the_rules_read_as_over_or_explained(text, danger):
    assert warned(danger, text)[1].route != router.EMERGENCY


def test_the_model_still_adds_another_sign_beside_one_that_is_over():
    assert warned('BLEEDING', 'mẹ tôi hết khó thở rồi mà giờ cứ thẫn thờ sao ấy')[1].route == router.EMERGENCY


@pytest.mark.parametrize('text', ['xác nhận', 'Rồi, xác nhận'])
def test_confirming_before_any_review_is_explained_and_saves_nothing(text):
    repo, r = talk(text)
    assert M.NOTHING_TO_CONFIRM in r.assistant_message and r.state != 'COMPLETED' and not recorded(repo)


def test_a_relatives_medicine_never_enters_the_list_with_the_users_own():
    repo, r = talk('Tôi uống Coversyl 5mg, bà nội tôi uống Aspirin 81mg')
    assert not recorded(repo) and chips(r) == [M.CHIP_RECORD_MINE.format(name='Coversyl 5mg')]
    repo, app, r = service()
    r = say(app, say(app, r, 'Tôi uống Coversyl 5mg, bà nội tôi uống Aspirin 81mg'), chips(r)[0] if chips(r) else M.CHIP_RECORD_MINE.format(name='Coversyl 5mg'))
    assert set(recorded(repo)) == {'Coversyl'}


@pytest.mark.parametrize('text', ['Thôi, kiểm tra tương tác giúp tôi', 'mà thôi, kiểm tra giúp mình nhé'])
def test_back_to_the_check_after_other_talk(text):
    from module1_intake.nlp.understanding import check_talk
    assert check_talk.only_asks_check(check_talk.read(text, ()))
    assert not check_talk.asks_check(check_talk.read('thôi khỏi kiểm tra', ()))
