"""Record real backend HTTP responses for the recorded-chat browser test (no DB, no network).

The FastAPI app answers every step through the production routes, ApplicationService, safety gate,
router, read-only catalog snapshot and presentation layer. Persistence is the in-memory FakeCore and
free-text extraction uses the deterministic MockProvider (no Ollama): this records the browser
contract and real Vietnamese wording, not model accuracy.

  .venv/Scripts/python.exe tests/eval/record_chat_e2e.py <output.json>
Then: E2E_CHAT_RECORDING=<output.json> npx playwright test tests/chat-recorded.spec.ts
"""
from copy import deepcopy
import json
import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]
from fastapi.testclient import TestClient  # noqa: E402
from apps.backend.api.app import app  # noqa: E402
from apps.backend.api.routes import intake as routes  # noqa: E402
from module1_intake.nlp.interfaces.application import ApplicationService  # noqa: E402
from module1_intake.nlp.qa_pipeline.catalog import snapshot_lookup  # noqa: E402
from module1_intake.nlp.understanding.providers import MockProvider  # noqa: E402
from tests.unit.test_nlp import FakeCore  # noqa: E402


class RecordingCore(FakeCore):
    """FakeCore plus the conversation-history read used by details() (append order = sequence)."""
    def _all(self, query, params=()):
        if 'LIMIT 100' in query and 'FROM msa.conversation_messages' in query:
            rows = [r for r in self.tables.get('conversation_messages', {}).values()
                    if r['conversation_id'] == params[0] and r['user_id'] == params[1]][-100:]
            # Core V4 stores a metadata object on every message (message.v4); FakeCore may hold None.
            return [{k: deepcopy(r.get(k)) for k in ('id', 'role', 'text_content')}
                    | {'metadata': deepcopy(r.get('metadata') or {}), 'created_at': None}
                    for r in rows]
        return super()._all(query, params)

    def _owned(self, table, identity, **kw):
        row = super()._owned(table, identity, **kw)
        if table == 'intake_inputs':  # Core V4 column name; FakeCore keeps the payload under 'payload'.
            row.setdefault('payload_or_locator', row.get('payload') or {})
        return row

# (kind, text). Texts must match what the browser test types or clicks.
SCRIPT = [
    ('message', 'Xin chào, bạn giúp được gì?'),
    ('message', 'Panadol là thuốc gì?'),                    # Ambiguous name -> suggestion chips.
    ('message', 'Panadol Extra là thuốc gì?'),              # Sent by clicking the chip.
    ('message', 'Dotidin 10 dùng để làm gì?'),
    ('message', 'Thuốc kháng sinh dùng để làm gì?'),
    ('message', 'Tôi đang mang thai, đang uống Panadol 500mg, dạng viên nén, mỗi sáng 1 viên'),
    ('confirm', None),
    ('message', 'Panadol Extra có hoạt chất gì?'),          # Read-only answer after COMPLETED.
    ('message', 'Tôi lỡ uống 20 viên paracetamol 500mg'),
]


def main(output):
    service = ApplicationService(RecordingCore(), MockProvider(), catalog=snapshot_lookup())

    def existing():
        yield service
    app.dependency_overrides[routes.current_application] = existing
    client = TestClient(app)
    headers = {'Origin': 'http://127.0.0.1:5173'}
    try:
        review = client.post('/api/v1/intake/workflows', headers=headers, json={}).raise_for_status().json()
        wid = review['workflow_id']
        steps = [{'kind': 'start', 'text': None, 'review': review,
                  'details': client.get(f'/api/v1/intake/workflows/{wid}/details').raise_for_status().json()}]
        for kind, text in SCRIPT:
            if kind == 'message':
                review = client.post('/api/v1/intake/messages', headers=headers, json={
                    'workflow_id': wid, 'revision': review['revision'], 'text': text}).raise_for_status().json()
            else:
                review = client.post('/api/v1/intake/confirm', headers=headers, json={
                    'workflow_id': wid, 'revision': review['revision'], 'request_key': str(uuid4()),
                    'explicit_confirmation': True}).raise_for_status().json()
            details = client.get(f'/api/v1/intake/workflows/{wid}/details').raise_for_status().json()
            steps.append({'kind': kind, 'text': text, 'review': review, 'details': details})
            print(kind, review.get('state'), review.get('route'), (review.get('assistant_message') or '')[:70].replace('\n', ' '))
    finally:
        app.dependency_overrides.clear()
    Path(output).write_text(json.dumps({'source': 'ApplicationService+FakeCore+MockProvider', 'steps': steps},
                                       ensure_ascii=False, indent=1, default=str), encoding='utf-8')


if __name__ == '__main__':
    main(sys.argv[1])
