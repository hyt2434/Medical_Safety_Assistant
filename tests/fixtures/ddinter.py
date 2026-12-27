"""Small synthetic DDInter collection for offline unit tests (issue #95).

The identifiers, names and severity levels below are test inputs, not DDInter content:
never use them as clinical evidence. The files are generated once per test process, go
through the same `build_index` and hash checks as the real collection, and are marked
`synthetic_fixture`. The real collection is tested only when it is installed
(tests/research_data.py).
"""
import atexit
import csv
from functools import lru_cache
import json
import shutil
import tempfile

from module3_interactions.engine import BoundedDataset, HEADERS
from module3_interactions.official_ddinter.dataset import build_index
from shared.dav_import.common import file_hash
from shared.paths import ProjectPath as Path

NAMES = {
    1: 'Abacavir', 14: 'Acetaminophen', 20: 'Acetylsalicylic acid', 58: 'Aluminum hydroxide',
    474: 'Dapagliflozin', 582: 'Dolutegravir', 636: 'Empagliflozin', 825: 'Glimepiride',
    1070: 'Linagliptin', 1164: 'Metformin', 1263: 'Naltrexone', 1679: 'Sitagliptin',
    **{n: f'Synthetic drug {n}' for n in (7, 8, 725, 852, 884, 1008, 1033, 1348, 1398, 1785)},
}
SYNONYMS = {14: 'Paracetamol', 20: 'Aspirin'}

# One file per offered category. 58-582 is repeated in A and B on purpose (duplicate source rows).
# Pairs the tests expect to be absent: 14-582, 1164-1679, 1-14, 1263-1348.
PAIRS = {
    'A': [(1, 1263, 'Moderate'), (1, 1348, 'Moderate'), (58, 582, 'Major'), (14, 20, 'Minor'),
          (1164, 636, 'Moderate'), (1679, 474, 'Minor'), (1070, 825, 'Moderate')],
    'B': [(582, 725, 'Major'), (58, 582, 'Major')],
    'D': [(1008, 7, 'Major')],
    'H': [(8, 1398, 'Major')],
    'L': [(1, 1033, 'Major')],
    'P': [(852, 8, 'Major')],
    'R': [(884, 8, 'Major')],
    'V': [(582, 1785, 'Major')],
}
ROW_COUNT = sum(map(len, PAIRS.values()))
PAIR_COUNT = len({frozenset(pair[:2]) for pairs in PAIRS.values() for pair in pairs})


def row(a, b, level):
    return dict(zip(HEADERS, (f'DDInter{a}', NAMES[a], f'DDInter{b}', NAMES[b], level)))


def _write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def write_csv(path, rows):
    with path.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=HEADERS)
        writer.writeheader()
        writer.writerows(rows)


def write_collection(folder, extra=()):
    """Write the CSV files, manifest, synonym record and index; return the folder.

    `extra` adds rows (made with dict(zip(HEADERS, ...))) to the last file.
    """
    folder = Path(folder)
    artifacts = []
    for category, pairs in PAIRS.items():
        path = folder / f'ddinter_downloads_code_{category}.csv'
        write_csv(path, [row(*pair) for pair in pairs] + (list(extra) if category == 'V' else []))
        artifacts.append({'filename': path.name, 'sha256': file_hash(path), 'source_url': 'synthetic://' + path.name})
    _write_json(folder / 'manifest.json', {
        'schema_version': 'ddinter.official_collection.v1', 'synthetic_fixture': True, 'artifacts': artifacts,
        'published_statistics': {'ddi_records': PAIR_COUNT + len(extra), 'drug_entries': len(NAMES) + 2 * len(extra),
                                 'distinct_drugs': len(NAMES) + 2 * len(extra)},
        'all_explicit_csv_hyperlinks_acquired': False, 'license': {'name': 'Synthetic engineering fixture'}})
    synonyms = folder / 'official_synonyms.json'
    # build_index accepts a synonym only with this URL form; the record itself is synthetic.
    _write_json(synonyms, {'synthetic_fixture': True, 'source_artifacts': [], 'records': [
        {'ddinter_id': f'DDInter{n}', 'name': NAMES[n], 'synonyms': [
            {'name': name, 'verification': 'explicit_official_record_synonym',
             'source_url': f'https://ddinter2.scbdd.com/server/drug-detail/DDInter{n}/'}]}
        for n, name in SYNONYMS.items()]})
    build_index(folder, folder / 'official.sqlite', public_record=synonyms)
    return folder


@lru_cache(maxsize=None)
def collection():
    """The shared read-only collection. Tests that change files must call write_collection."""
    folder = tempfile.mkdtemp(prefix='msa-ddinter-')
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    return write_collection(folder)


def sample_rows():
    """Ten distinct pairs, the size of the bounded sample."""
    pairs = {frozenset(p[:2]): p for pairs in PAIRS.values() for p in pairs}
    return [row(*pair) for pair in list(pairs.values())[:10]]


def bounded_sample():
    """The bounded ten-row dataset; DDInter14 always has its synonym."""
    evidence = {'kind': 'synthetic_endpoint', 'source_url': 'synthetic://bounded-sample'}
    return BoundedDataset(sample_rows(), {'loaded_rows': 10, 'synthetic_fixture': True,
        'source_url': 'synthetic://bounded-sample', 'csv_sha256': '0' * 64},
        {'DDInter14': {'name': NAMES[14], 'synonyms': [SYNONYMS[14]], 'evidence': evidence}})


def review_required_candidate():
    """A Module 2 candidate whose ingredient is mapped but whose product is not reviewed yet."""
    return {'status': 'REVIEW_REQUIRED', 'local_medication': {'brand_name': 'Fixture Para'},
        'local_review_issues': ['PRODUCT_NOT_REVIEWED'],
        'source_evidence': [{'locator': 'synthetic://module2-candidate', 'sha256': '0' * 64}],
        'ingredients': [{'source_ingredient_name': 'Paracetamol', 'source_strength': '500mg', 'ddinter': {
            'name': NAMES[14], 'ddinter_id': 'DDInter14', 'status': 'VERIFIED_SYNONYM',
            'evidence': [{'locator': 'synthetic://module2-candidate'}]}}]}
