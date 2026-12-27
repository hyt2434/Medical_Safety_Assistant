"""Process-wide, patient-free resources for the intake API (G4).

Shared here: the hash-verified DDInter dataset, the Ollama provider (pooled HTTP client) and the
local RAG corpus. The catalog index is cached by catalog.load_index per build, and the Module 2 product
tables by module2_medications.product_index per published build. Repositories, services, workflows, conversations and any owner data are created per request and never cached.

Each resource is rebuilt only when its source files change (shared.resource_cache), and concurrent
first requests share one initialization. Optional warm-up (NLP_WARMUP=1) runs in background threads:
startup never waits for it, and deterministic routes work while it runs or if Ollama is down.
"""
from copy import deepcopy
import logging
import os
from pathlib import Path
import threading
import time

from shared.resource_cache import FileStateCache

logger = logging.getLogger(__name__)
_RESOURCES = FileStateCache(maxsize=8)
_PROVIDERS = {}  # Provider configuration -> provider; one pooled HTTP client per configuration.
_PROVIDERS_LOCK = threading.Lock()
_WARMUP_LOCK = threading.Lock()
_WARMUP = {'state': 'disabled'}


def _dataset_files():
    from module3_interactions.official_ddinter.dataset import PROJECT_ROOT
    index = Path(os.environ.get('MSA_DDINTER_INDEX') or PROJECT_ROOT / 'data/DDInter/official.sqlite').resolve()
    # The seal, collection manifest, eight CSVs, page and synonym snapshots all live beside the index.
    return index, (index.parent,)


def reference_dataset():
    """The DDInter dataset, hash-verified once per file state instead of on every request.

    Same contract as before: a missing or mismatched dataset disables assessment (None) and never
    prevents saving an intake draft.
    """
    from module3_interactions.official_ddinter.dataset import OfficialDataset
    index, files = _dataset_files()
    try:
        return _RESOURCES.get(('official_dataset', str(index)), files, OfficialDataset)
    except (OSError, ValueError, KeyError):
        return None


def _provider_config():
    return (os.environ.get('NLP_OLLAMA_MODEL', 'qwen3.5:9b'),
            os.environ.get('NLP_OLLAMA_URL', 'http://127.0.0.1:11434'),
            float(os.environ.get('NLP_OLLAMA_TIMEOUT', '60')),
            os.environ.get('NLP_OLLAMA_KEEP_ALIVE', '30m'),
            os.environ.get('NLP_OLLAMA_CONNECT_TIMEOUT', '3'),
            os.environ.get('NLP_OLLAMA_COOLDOWN', '10'))


def provider():
    from module1_intake.nlp.understanding.providers import OllamaProvider
    config = _provider_config()
    with _PROVIDERS_LOCK:
        if config not in _PROVIDERS:
            model, url, timeout, keep_alive, connect, cooldown = config
            _PROVIDERS[config] = OllamaProvider(model, base_url=url, timeout=timeout, keep_alive=keep_alive,
                                                connect_timeout=float(connect), cooldown=float(cooldown))
        return _PROVIDERS[config]


def _corpus_files():
    from module1_intake.nlp.qa_pipeline.rag import documents
    root = Path(documents.ROOT).resolve()
    raw = root / 'data/rag/raw'
    folders = [raw] + ([Path(entry.path) for entry in os.scandir(raw) if entry.is_dir()] if raw.is_dir() else [])
    return root, (root / 'data/rag/sources.csv', *folders)


def chat_resources():
    """(provider, document retriever) shared by requests; the corpus index is per process.

    The retriever is rebuilt when the corpus manifest or raw files change; no query/answer cache.
    """
    from module1_intake.nlp.qa_pipeline.rag.documents import LocalDocumentRetriever
    shared = provider()
    root, files = _corpus_files()
    documents = _RESOURCES.get(('documents', id(shared), str(root)), files,
                               lambda: LocalDocumentRetriever(provider=shared))
    return shared, documents


def _timed(components, name, operation):
    started = time.perf_counter()
    try:
        operation()
        components[name] = {'ok': True, 's': round(time.perf_counter() - started, 3)}
    except Exception as error:  # Warm-up is best effort; requests initialize lazily on failure.
        components[name] = {'ok': False, 's': round(time.perf_counter() - started, 3), 'error': type(error).__name__}


def _warm_catalog():
    from module1_intake.nlp.qa_pipeline.catalog import snapshot_lookup
    snapshot_lookup(os.environ.get('CORE_REFERENCE_BUILD')).index


def _warm_corpus():
    chat_resources()[1]._load()


def _warm_products():
    """Build the Module 2 product tables on a separate read-only connection, closed before use."""
    from shared.auth.settings import core_database_dsn
    build, dsn = os.environ.get('CORE_REFERENCE_BUILD'), core_database_dsn()
    if not build or not dsn:
        return
    import psycopg
    from psycopg.rows import dict_row
    from module2_medications.core import CoreMedicationReference
    with psycopg.connect(dsn, row_factory=dict_row, autocommit=True,
                         options='-c default_transaction_read_only=on') as connection:
        CoreMedicationReference(_ReferenceReader(connection), build, shared=True).index


class _ReferenceReader:
    """The two read helpers the reference needs, without an owner."""
    def __init__(self, connection):
        self.db = connection

    def _one(self, query, params=()):
        return self.db.execute(query, params).fetchone()

    def _all(self, query, params=()):
        return self.db.execute(query, params).fetchall()


def _run_warmup():
    started = time.perf_counter()
    components = {}
    # Model loading happens in the Ollama process (GPU) and is independent of the Python-side
    # reference data, so both run in parallel.
    model = threading.Thread(target=_timed, args=(components, 'model', lambda: provider().warm_up()),
                             name='nlp-warmup-model', daemon=True)
    model.start()
    for name, operation in (('catalog', _warm_catalog), ('dataset', reference_dataset), ('corpus', _warm_corpus),
                            ('products', _warm_products)):
        _timed(components, name, operation)
    model.join()
    with _WARMUP_LOCK:
        _WARMUP.update(state='ready' if components.get('model', {}).get('ok') else 'degraded',
                       components=components, total_s=round(time.perf_counter() - started, 3))
    logger.info('Intake warm-up %s in %.1fs', _WARMUP['state'], _WARMUP['total_s'])


def start_warmup():
    """Start opt-in background warm-up (NLP_WARMUP=1); returns immediately."""
    if os.environ.get('NLP_WARMUP', '0') != '1':
        return None
    with _WARMUP_LOCK:
        if _WARMUP.get('state') == 'warming':
            return None
        _WARMUP.clear()
        _WARMUP.update(state='warming', components={})
    thread = threading.Thread(target=_run_warmup, name='nlp-warmup', daemon=True)
    thread.start()
    return thread


def warmup_status():
    with _WARMUP_LOCK:
        return deepcopy(_WARMUP)


def assistant_state():
    """Coarse model availability for the UI: ready, warming, unavailable or unknown."""
    with _WARMUP_LOCK:
        warming = _WARMUP.get('state') == 'warming'
    with _PROVIDERS_LOCK:
        current = _PROVIDERS.get(_provider_config())
    if current is not None and current.state in ('ready', 'unavailable', 'warming'):
        return current.state
    return 'warming' if warming else 'unknown'


def shutdown():
    with _PROVIDERS_LOCK:
        providers = list(_PROVIDERS.values())
    for item in providers:
        item.close()


def clear_caches():
    """Tests only: forget shared resources (closing pooled clients)."""
    shutdown()
    with _PROVIDERS_LOCK:
        _PROVIDERS.clear()
    _RESOURCES.clear()
    from module2_medications.product_index import clear_shared
    clear_shared()
    with _WARMUP_LOCK:
        _WARMUP.clear()
        _WARMUP.update(state='disabled')
