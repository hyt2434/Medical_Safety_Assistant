"""PA5 system scenarios, group 3: first start of the application.

Needs a server that was just started with NLP_WARMUP=1 and without data/rag/index/corpus.json.gz
(PA5_FIRST_START=missing) or with a damaged one (PA5_FIRST_START=damaged).
"""
import gzip
import json
import os
from pathlib import Path

import pytest

from .conftest import start_workflow
from .pa5_support import tell, wait_for

STATE = os.environ.get('PA5_FIRST_START', '')
INDEX = Path(__file__).resolve().parents[2] / 'data/rag/index/corpus.json.gz'
pytestmark = [pytest.mark.usefixtures('live_app'), pytest.mark.skipif(not STATE, reason='PA5_FIRST_START not set: needs a freshly started server')]


def index():
    try:
        with gzip.open(INDEX, 'rt', encoding='utf-8') as stream:
            return json.load(stream)
    except (OSError, ValueError):
        return None


def test_sc3_application_answers_while_it_is_warming_up(patient):
    """UC-03: right after the start, sign-in, catalogue questions and emergency advice work before the index exists."""
    assert patient.get('/api/v1/intake/capabilities').json()['assistant'] in ('warming', 'ready')
    wf = start_workflow(patient)
    assert 'amlodipine' in tell(patient, wf, 'Vascam có hoạt chất gì?')['assistant_message']
    assert '115' in tell(patient, start_workflow(patient), 'Tôi bị đau ngực dữ dội và khó thở')['assistant_message']


def test_sc3_index_is_built_from_the_documents(patient):
    """UC-03: the first start reads all source documents and stores a complete index."""
    saved = wait_for(index, 240, 1)
    assert saved['issues'] == [] and len(saved['passages']) > 1000
    assert len({p['path'] for p in saved['passages']}) >= 10


def test_sc3_assistant_becomes_ready_and_cites_documents(patient):
    """UC-03: after warm-up the assistant reports "ready" and a health question cites the new index."""
    wait_for(lambda: patient.get('/api/v1/intake/capabilities').json()['assistant'] == 'ready', 240, 1)
    answer = tell(patient, start_workflow(patient), 'Bệnh tiểu đường loại 2 là gì?')
    assert answer['evidence_refs'] and '[1]' in answer['assistant_message']
