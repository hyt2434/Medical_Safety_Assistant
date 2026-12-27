"""PA5 system scenarios, group 6: the language model is unavailable, too slow or answers nonsense.

Simulated failures: the running application is real, the model server is pa5_model_stub. Start the application with
NLP_OLLAMA_URL=$PA5_MODEL_STUB NLP_OLLAMA_TIMEOUT=3 NLP_OLLAMA_COOLDOWN=1 (see README of the PA5 test package).
"""
import time

import pytest

from .conftest import add_manual, assess, confirm, details, findings, start_workflow
from .pa5_model_stub import URL, Stub
from .pa5_support import listed, tell

pytestmark = [pytest.mark.usefixtures('live_app'), pytest.mark.skipif(not URL, reason='PA5_MODEL_STUB not set: needs a server that uses the stub')]
REPORT = 'Tôi đang uống Vascam 5mg viên nén mỗi sáng 1 viên'
BAD_ANSWERS = ['not-json', 'wrong-schema', 'invented', 'blank', 'cut-off', 'no-message', 'error-body', 'html', 'http-500', 'http-404', 'too-large', 'timeout']


@pytest.fixture
def model():
    stub = Stub()
    time.sleep(1.2)  # the cooldown after an unreachable server
    yield stub
    stub.stop()


@pytest.mark.parametrize('mode', BAD_ANSWERS)
def test_sc6_bad_model_answer_records_no_medicine(patient, model, mode):
    """UC-03: nothing is recorded from a failed or invalid answer; the patient is told, and the message is kept."""
    model.start(mode)
    wf = tell(patient, start_workflow(patient), REPORT)
    assert model.calls >= 1
    assert wf['entries'] == [] and wf['error_code'], wf
    assert wf['state'] in ('CLARIFYING', 'COLLECTING') and wf['assistant_message']
    assert 'Warfarin' not in wf['assistant_message']
    assert REPORT in [m['text_content'] for m in details(patient, wf)['messages'] if m['role'] == 'USER']


def test_sc6_model_server_not_running(patient, model):
    """UC-03: with no model server the answer comes at once, later messages do not wait again, and typing still works."""
    started = time.monotonic()
    wf = tell(patient, start_workflow(patient), REPORT)
    assert wf['entries'] == [] and wf['error_code'] in ('connectivity', 'timeout'), wf['error_code']
    assert patient.get('/api/v1/intake/capabilities').json()['assistant'] == 'unavailable'
    again = tell(patient, start_workflow(patient), REPORT)
    assert again['entries'] == [] and time.monotonic() - started < 10


def test_sc6_work_without_the_model_continues(patient, model):
    """UC-03/UC-05: without the model, the form, corrections, catalogue questions, emergency advice and the check still work."""
    wf = start_workflow(patient)
    for name in ('Hatacil 500', 'DOMESIM 20 mg'):
        wf = add_manual(patient, wf, name)
    assert 'clarithromycin' in tell(patient, wf, 'Hatacil 500 có hoạt chất gì?')['assistant_message'].lower()
    assert '115' in tell(patient, wf, 'Tôi bị đau ngực dữ dội và khó thở')['assistant_message']
    wf = tell(patient, wf, 'sửa thuốc 1 thành 250mg')
    assert listed(wf)[0][1] == '250mg'
    wf = tell(patient, wf, 'sửa thuốc 1 thành 500mg')
    done = assess(patient, confirm(patient, wf))
    assert 'MAJOR' in [severity for _, severity in findings(patient, done)]


def test_sc6_same_message_succeeds_after_the_model_returns(patient, model):
    """UC-03: a message that failed is accepted when sent again after the model server is back."""
    import json
    wf = tell(patient, start_workflow(patient), REPORT)
    assert wf['entries'] == []
    time.sleep(1.2)
    model.start('empty-list')
    good = json.dumps({'medications': [{'name_raw': 'Vascam', 'strength_raw': '5mg', 'dosage_form_raw': 'viên nén', 'dose_raw': '1 viên', 'evidence_text': REPORT}]})
    model.answer = lambda: (200, json.dumps({'done': True, 'done_reason': 'stop', 'message': {'content': good}}).encode())
    wf = tell(patient, wf, REPORT)
    assert [m[:2] for m in listed(wf)] == [('Vascam', '5mg')], wf['assistant_message']


@pytest.mark.parametrize('mode', ['stopped', 'not-json', 'http-500'])
def test_sc6_document_question_without_the_model(patient, model, mode):
    """UC-03: a health question without the model gives quoted passages or says that no answer can be written; never free text."""
    if mode != 'stopped':
        model.start(mode)
    answer = tell(patient, start_workflow(patient), 'Bệnh tiểu đường loại 2 là gì?')
    assert answer['entries'] == [] and answer['assistant_message']
    result = answer['qa_results'][0]
    assert result['status'] in ('PARTIAL', 'UNAVAILABLE') or answer['evidence_refs'], result


def test_sc6_request_after_confirmation_without_the_model(patient, model):
    """UC-05: a chat request for the check that needs the model is refused politely; the check button still works."""
    wf = start_workflow(patient)
    for name in ('Fremedol 500', 'LOPECOL'):
        wf = add_manual(patient, wf, name)
    wf = confirm(patient, wf)
    answer = tell(patient, wf, 'kiểm tra tương tác giúp tôi')
    assert answer['state'] == 'COMPLETED' and answer['assistant_message']
    assert 'DUPLICATE' in str(findings(patient, assess(patient, wf)))
