"""Routing, corpus sharing and privacy guards for the measured chat path."""
from concurrent.futures import ThreadPoolExecutor
import time

import pytest

from apps.backend.api import resources
from apps.backend.api.routes.intake import chat_resources
from module1_intake.nlp.interfaces.application import ApplicationService, TurnRequest
from module1_intake.nlp.models import Intent
from module1_intake.nlp.qa_pipeline.composition import GroundedComposer
from module1_intake.nlp.qa_pipeline.pipeline import document_question
from module1_intake.nlp.qa_pipeline.rag.documents import LocalDocumentRetriever
from module1_intake.nlp.understanding.providers import MockProvider
from tests.unit.test_nlp import FakeCore


@pytest.mark.parametrize('text', ['Xin chào, bạn giúp được gì?', 'Xin chào', 'Bạn có thể làm gì?'])
def test_help_never_uses_model_or_corpus(text):
    class Forbidden:
        def generate_structured(self, *args):
            pytest.fail('Application help must not call model')
        def retrieve(self, *args):
            pytest.fail('Application help must not search medical corpus')
    provider = MockProvider([])
    service = ApplicationService(FakeCore(), provider, documents=Forbidden(), composer=GroundedComposer(Forbidden()))
    initial = service.start()
    result = service.send(TurnRequest(workflow_id=initial.workflow_id, revision=initial.revision, text=text))
    assert result.active_intents == [Intent.APP_HELP]
    assert result.qa_results[0].coverage == 'APPLICATION_FUNCTIONALITY'
    assert not result.entries and not result.action_authorized and provider.calls == 0


@pytest.mark.parametrize('text', [
    'Tôi đang uống Panadol 500mg, dạng viên nén, mỗi sáng 1 viên.',
    'Xin chào, tôi đang uống Panadol 500mg.',
    'Theo WHO, hai thuốc tôi đang dùng có tương tác không?',
])
def test_medication_turns_never_enter_document_rag(text):
    assert not document_question(text)


def test_corpus_load_publishes_once_across_threads(monkeypatch):
    documents = LocalDocumentRetriever()
    loads = []
    def load():
        if documents.passages is None:
            time.sleep(0.01)  # Release GIL to expose a duplicate build without the lock.
            loads.append(1)
            documents.passages = []
    monkeypatch.setattr(documents, '_load_once', load)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda _: documents._load(), range(12)))
    assert loads == [1]


def test_failed_shared_index_build_can_retry(monkeypatch):
    documents = LocalDocumentRetriever()
    def fail():
        documents.passages = []
        raise OSError('Unreadable corpus')
    monkeypatch.setattr(documents, '_load_once', fail)
    with pytest.raises(OSError):
        documents._load()
    assert documents.passages is None


def test_http_resources_share_corpus_without_sharing_owner_state(monkeypatch):
    monkeypatch.setenv('NLP_OLLAMA_MODEL', 'qwen3.5:9b')
    resources.clear_caches()
    try:
        provider, documents = chat_resources()
        assert chat_resources() == (provider, documents)
        assert documents.provider is provider
        a = ApplicationService(FakeCore(), provider, documents=documents)
        b = ApplicationService(FakeCore(), provider, documents=documents)
        assert a.repo is not b.repo and a.repo.owner != b.repo.owner
        assert not hasattr(documents, 'question') and not hasattr(documents, 'answers')
    finally:
        resources.clear_caches()
