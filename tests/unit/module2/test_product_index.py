"""G8.6D: the shared product index is built once, read-only, patient-free and never outlives its build. No database."""
from copy import deepcopy
import gc
import json
import threading
import time
from types import MappingProxyType, SimpleNamespace

import pytest

from module2_medications import core, product_index
from module2_medications.core import CoreMedicationReference
from module2_medications.product_index import ProductIndex, clear_shared, shared_builds
from shared.resource_cache import ImmutableCache
from tests.unit.module2.test_core import BUILD, OTHER_BUILD, ReferenceRows, component, confirmed, mapping, product


class Database(ReferenceRows):
    """The same rows behind something that looks like a real connection, so the index may be shared."""
    def __init__(self, products, components=(), mappings=(), *, name='core', owner='owner-a', **options):
        super().__init__(products, components, mappings, **options)
        self.db = SimpleNamespace(info=SimpleNamespace(host='db', port=5432, dbname=name))
        self.owner = owner

    @property
    def scans(self):
        return sum('SELECT * FROM msa_ref.medications' in sql for sql, _ in self.queries)


@pytest.fixture(autouse=True)
def fresh():
    clear_shared()
    yield
    clear_shared()


def shared(repo, build=BUILD, **options):
    return CoreMedicationReference(repo, build, shared=True, **options)


def choice(row):
    return {'dataset_build': row['dataset_build'], 'medication_id': row['id'],
            'source_medication_id': row['source_medication_id']}


def test_one_index_serves_every_request_and_every_chosen_product():
    rows = [product(), product('Khác', '10mg')]
    before, first, second = shared_builds(), Database(rows), Database(rows, owner='owner-b')
    reference = shared(first)
    chosen = [reference.selecting(choice(r)) for r in rows]
    assert [c.lookup({'name_raw': r['brand_name']})['candidates'][0]['id'] for c, r in zip(chosen, rows)] == [r['id'] for r in rows]
    assert shared(second).lookup(confirmed())['complete_identity']
    assert shared_builds() - before == 1 and (first.scans, second.scans) == (1, 0)
    # An explicit choice belongs to its own medicine only.
    assert reference.selected_product is None and [c.selected_product for c in chosen] == [choice(r) for r in rows]


def test_the_index_holds_no_request_or_patient_object():
    med = product()
    med.update(indications=[{'id': 'x'}], priorities=[])
    repo = Database([med], owner='patient-secret-id')
    index = shared(repo).selecting(choice(med)).index
    seen, stack = set(), [index]
    while stack:
        item = stack.pop()
        if id(item) in seen or isinstance(item, type) or callable(item):
            continue
        seen.add(id(item))
        assert item is not repo and item is not repo.db and item != 'patient-secret-id'
        assert isinstance(item, (ProductIndex, MappingProxyType, dict, list, tuple, frozenset, str, int, bool, type(None))), type(item)
        stack.extend(gc.get_referents(item))
    assert set(index.products[0]) == set(med) - {'indications', 'priorities'}


def test_shared_tables_are_read_only_and_answers_are_copies():
    med = product()
    index = shared(Database([med])).index
    for name in ('names', 'registrations', 'strengths', 'forms', 'deletions', 'ocr_names', 'source_strengths', 'bases'):
        with pytest.raises(TypeError):
            getattr(index, name)['x'] = ()
        assert all(isinstance(v, (tuple, frozenset)) for v in getattr(index, name).values())
    expected = shared(Database([med])).lookup(confirmed())
    damaged = shared(Database([med])).lookup(confirmed())
    damaged['candidates'][0]['product_details']['source_identity_definition']['strength'] = '1mg'
    damaged['candidates'][0]['source_locator'].clear()
    assert shared(Database([med])).lookup(confirmed()) == expected


def test_a_withdrawn_build_is_refused_even_when_its_index_is_ready():
    repo = Database([product()])
    assert shared(repo).lookup(confirmed())['complete_identity']
    repo.published = False
    with pytest.raises(ValueError, match='not published'):
        shared(repo)


def test_builds_databases_and_changed_build_entries_never_share_an_index(monkeypatch):
    local, other = product('Alphaxon'), product('Betamil', build=OTHER_BUILD)
    repo = Database([local, other])
    assert not shared(repo).lookup({'name_raw': 'Betamil'})['candidates']
    assert shared(repo, OTHER_BUILD).lookup({'name_raw': 'Betamil'})['candidates']
    elsewhere = Database([product('Gammavir')], name='another_database')
    assert shared(elsewhere).lookup({'name_raw': 'Gammavir'})['candidates']
    before, changed = shared_builds(), Database([local])
    entry = {'builds': {BUILD: {'synthetic': True, 'published': True, 'files': {'medications': 'new'}}}}
    monkeypatch.setattr(changed, '_one', lambda sql, params=(): {'ok': True} if 'published' in sql else {'ledger': json.dumps(entry)})
    shared(changed).index
    assert shared_builds() - before == 1
    assert len(product_index._SHARED) <= 2


def test_a_choice_from_another_build_is_refused():
    with pytest.raises(ValueError, match='different catalog build'):
        shared(Database([product()])).selecting({**choice(product()), 'dataset_build': OTHER_BUILD})


def test_an_in_memory_repository_is_never_shared():
    before = shared_builds()
    for name in ('Một', 'Hai'):  # The same synthetic build id with different rows.
        assert shared(ReferenceRows([product(name)])).lookup({'name_raw': name})['candidates']
    assert shared_builds() == before


def test_concurrent_first_requests_build_once_and_keep_their_own_choice():
    rows = [product(f'Thuốc {n}', f'{n + 1}mg') for n in range(12)]
    gate, wrong, repos = threading.Barrier(12), [], [Database(rows, owner=f'owner-{n}') for n in range(12)]
    before = shared_builds()

    def request(n):
        gate.wait()
        reference = shared(repos[n]).selecting(choice(rows[n]))
        for _ in range(20):
            result = reference.lookup({'name_raw': rows[n]['brand_name'], 'strength_raw': f'{n + 1}mg'})
            if [c['id'] for c in result['candidates']] != [rows[n]['id']] or result['manual_selection'] != choice(rows[n]):
                wrong.append(n)
    threads = [threading.Thread(target=request, args=(n,)) for n in range(12)]
    [t.start() for t in threads]
    [t.join(20) for t in threads]
    assert not wrong and shared_builds() - before == 1 and sum(r.scans for r in repos) == 1


def test_a_failed_build_is_not_remembered():
    repo = Database([product()])
    original, repo._all = repo._all, lambda *a: (_ for _ in ()).throw(ConnectionError('database restarted'))
    with pytest.raises(ConnectionError):
        shared(repo).index
    repo._all = lambda *a: []
    with pytest.raises(ValueError, match='no products'):  # An empty answer is not an index either.
        shared(repo).index
    repo._all = original
    assert shared(repo).lookup(confirmed())['complete_identity']


def test_immutable_cache_waits_per_key_and_stays_bounded():
    cache, started, release = ImmutableCache(maxsize=2), threading.Event(), threading.Event()

    def slow():
        started.set()
        release.wait(5)
        return 'slow'
    thread = threading.Thread(target=lambda: cache.get('slow', slow))
    thread.start()
    started.wait(5)
    began = time.perf_counter()
    assert cache.get('fast', lambda: 'fast') == 'fast' and time.perf_counter() - began < 1  # Not blocked by the other key.
    release.set()
    thread.join(5)
    assert cache.get('slow', lambda: 'again') == 'slow' and cache.builds == 2
    cache.get('third', lambda: 3)
    assert len(cache) == 2 and cache.get('fast', lambda: 'rebuilt') == 'rebuilt' and not cache._building


def test_confirmed_identification_uses_one_index_for_all_medicines(monkeypatch):
    """identify_confirmed: N hand-picked medicines used to rebuild the index N times."""
    rows = [product(f'Thuốc {n}') for n in range(5)]
    comps = [component(r) for r in rows]
    repo, built = Database(rows, comps, [mapping(c) for c in comps]), []
    entries = [{'id': f'e{n}', 'item_id': f'i{n}', 'source_extraction_id': f'x{n}', 'confirmed_at': True, 'content_digest': 'd',
                'medication_fields': {'name_raw': r['brand_name']}} for n, r in enumerate(rows)]
    medication = SimpleNamespace(negation_raw=None, model_dump=lambda mode: {})
    monkeypatch.setattr(repo, '_owned', lambda table, key: next((e for e in entries if e['id'] == key), {'conversation_id': 'c'}), raising=False)
    fallback = repo._all
    monkeypatch.setattr(repo, '_all', lambda sql, params=(): [{'session_id': 's'}] if 'p.session_id' in sql else fallback(sql, params))
    monkeypatch.setattr(core, 'assert_latest_entry', lambda *a: None)
    monkeypatch.setattr(core, 'entry_medication', lambda row: medication)
    monkeypatch.setattr(core, '_input_evidence', lambda repo, row, intake: {'extractions': [{'id': row['source_extraction_id'], 'input_id': row['id']}],
        'inputs': [{'id': row['id'], 'modality': 'MANUAL', 'payload_or_locator': {'input_source': 'MANUAL', 'manual_fields': {
            'medication': {}, 'selected_product': choice(rows[int(row['id'][1:])])}}}]})
    monkeypatch.setattr(core, 'run_identification', lambda repo, identity, reference, **k: (built.append(reference.selected_product), None))
    handoff = SimpleNamespace(intake_id='s', conversation_id='c', entries=[
        SimpleNamespace(entry_version_id=e['id'], content_digest='d', medication=medication) for e in entries])
    before = shared_builds()
    results = core.identify_confirmed(repo, handoff, dataset_build=BUILD)
    assert built == [choice(r) for r in rows] and all(identity['complete_identity'] for _, identity in results)
    assert shared_builds() - before == 1 and repo.scans == 1
    assert sum('published' in sql for sql, _ in repo.queries) <= 1
