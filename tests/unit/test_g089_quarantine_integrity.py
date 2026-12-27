"""G8.9: the list of held and doubtful DDInter mappings cannot change unnoticed, and stays open for the experts."""
from collections import Counter
import json
import shutil

import pytest

from shared.db import ddinter_supplement as supplement
from shared.db import importer

DATA, REVIEW_LIST = supplement.DATASETS, supplement.ROOT / 'data/ddinter-route-review.csv'
pytestmark = pytest.mark.skipif(not (DATA / supplement.APPROVAL).is_file(), reason='Approved datasets absent')


@pytest.fixture
def copy(tmp_path):
    for name in (supplement.SOURCE, supplement.REVIEW, supplement.SUPPLEMENT, supplement.QUARANTINE, supplement.APPROVAL):
        shutil.copyfile(DATA / name, tmp_path / name)
    return tmp_path


@pytest.mark.parametrize('change', [
    lambda data: data.replace(b'"QUARANTINED"', b'"ACTIVE_FLAGGED"', 1),  # A held row released.
    lambda data: data[:data.rstrip().rindex(b'\n') + 1],                  # A flagged row dropped.
    lambda data: data.replace(b'DDInter237', b'DDInter238', 1),           # Another target.
    lambda data: data.replace(b'\n', b'\r\n')])                           # Converted line endings.
def test_a_changed_quarantine_list_stops_the_import(copy, change):
    path = copy / supplement.QUARANTINE
    changed = change(path.read_bytes())
    assert changed != path.read_bytes()
    supplement.load(copy)
    path.write_bytes(changed)
    with pytest.raises(ValueError, match='pinned hash'):
        supplement.load(copy)
    path.unlink()
    with pytest.raises(FileNotFoundError):
        supplement.load(copy)


def test_the_list_must_agree_with_the_approval_record():
    record = json.loads((DATA / supplement.APPROVAL).read_text(encoding='utf-8'))
    assert len(supplement.quarantine_rows(DATA, record)) == 93
    record['quarantine']['not_activated'] = 4
    with pytest.raises(ValueError, match='disagrees with the approval'):
        supplement.quarantine_rows(DATA, record)


def test_the_check_changes_no_mapping_and_no_build():
    from module1_intake.nlp.qa_pipeline.catalog import DEFAULT_BUILD
    assert importer.build_manifest(DATA)[0] == DEFAULT_BUILD


def test_flagged_rows_describe_the_active_mapping_and_fifty_rows_wait_for_an_expert():
    record = json.loads((DATA / supplement.APPROVAL).read_text(encoding='utf-8'))
    listed = {r['component_id']: r for r in supplement.quarantine_rows(DATA, record)}
    active = {r['component_id']: r['candidate_target_identifier'] for r in supplement.read_csv(DATA / supplement.SOURCE)}
    assert all(active[i] == r['ddinter_id'] for i, r in listed.items() if r['state'] == 'ACTIVE_FLAGGED')
    waiting = supplement.read_csv(REVIEW_LIST)
    assert Counter(r['state'] for r in waiting) == {'ACTIVE_FLAGGED': 45, 'QUARANTINED': 5}
    for row in waiting:
        source = listed[row['component_id']]
        assert (row['state'], row['medication_id'], row['current_ddinter_id']) == (
            source['state'], source['medication_id'], source['ddinter_id'])
