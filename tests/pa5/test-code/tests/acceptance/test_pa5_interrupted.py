"""PA5 system scenario, group 4: the server stops while it processes a message.

A second server process on the same isolated database is started and ended by this test; the conversation continues
on the server under test. Needs PA5_CRASH_PORT and the database settings of the server under test.
"""
import os
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import httpx
import pytest

from .conftest import ORIGIN, start_workflow
from .pa5_support import listed, say, tell, wait_for

PORT = os.environ.get('PA5_CRASH_PORT', '')
pytestmark = [pytest.mark.usefixtures('live_app'), pytest.mark.skipif(not PORT, reason='PA5_CRASH_PORT not set: needs the database settings of the server')]
TEXT = 'Tôi đang uống Vascam 5mg viên nén mỗi sáng 1 viên và Hatacil 500mg viên nén ngày 2 lần'


@pytest.fixture
def interrupted(patient):
    """A conversation whose message was received, but whose server ended before the answer."""
    root = Path(__file__).resolve().parents[2]
    server = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'apps.backend.api.app:app', '--host', '127.0.0.1', '--port', PORT], cwd=root,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={**os.environ, 'PYTHONPATH': 'src'})
    try:
        url = f'http://127.0.0.1:{PORT}'
        for _ in range(120):
            try:
                if httpx.get(url + '/health', timeout=2).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.5)
        wf, key = start_workflow(patient), str(uuid.uuid4())
        other = httpx.Client(base_url=url, headers={'Origin': ORIGIN}, cookies=dict(patient.cookies), timeout=60)
        body = {'workflow_id': wf['workflow_id'], 'revision': wf['revision'], 'text': TEXT, 'request_key': key}

        def send():
            try:
                other.post('/api/v1/intake/messages', json=body)
            except httpx.HTTPError:
                pass  # the server ended before answering: this is the situation under test
        worker = threading.Thread(target=send)
        worker.start()
        url = f"/api/v1/intake/workflows/{wf['workflow_id']}/details"
        wait_for(lambda: patient.get(url, params={'request_key': key}).json().get('pending_turn') == key, 40, 0.1)  # received, not answered
        assert worker.is_alive(), 'the message was answered before the server could be ended'
    finally:
        server.kill()
        server.wait(10)
    worker.join(30)
    time.sleep(1)
    return wf, key


def test_sc4_message_survives_a_server_stop(patient, interrupted):
    """UC-03: after a stop, other messages are held back, an emergency is answered, and the retry completes the message once."""
    wf, key = interrupted
    held = say(patient, wf, 'Vascam có hoạt chất gì?', key=str(uuid.uuid4()))
    assert held.status_code == 409 and 'TURN_RECOVERY_REQUIRED' in held.text
    plain_text = say(patient, wf, 'Vascam có hoạt chất gì?', key=str(uuid.uuid4()), emergency_only=True)
    assert plain_text.status_code == 409
    urgent = say(patient, wf, 'Tôi bị đau ngực dữ dội và khó thở', key=str(uuid.uuid4()), emergency_only=True)
    assert urgent.status_code == 200 and '115' in urgent.json()['assistant_message'], urgent.text
    changed = say(patient, wf, TEXT + ' nữa', key=key)
    assert changed.status_code == 409 and 'TURN_KEY_CONFLICT' in changed.text
    done = tell(patient, wf, TEXT, key=key)
    assert [m[:2] for m in listed(done)] == [('Vascam', '5mg'), ('Hatacil', '500mg')]
    details = patient.get(f"/api/v1/intake/workflows/{wf['workflow_id']}/details", params={'request_key': key}).json()
    assert [m['text_content'] for m in details['messages'] if m['role'] == 'USER'].count(TEXT) == 1, 'the message is stored once'
