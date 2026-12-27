"""Saving the one official synonym (Aspirin): only from the exact statement on the official page, and only once."""
import hashlib
import json

import pytest

from module3_interactions.official_ddinter import synonyms as module

PAGE = '<h1>Drugs Information: Acetylsalicylic acid</h1><p>ID DDInter20</p><p>Also known as _Aspirin_, acetylsalicylic acid</p>'


@pytest.fixture
def collection(tmp_path, monkeypatch):
    prior = tmp_path / 'data/reference/provenance/module2_api_quicktest/ingredient_ddinter_poc/evidence/ddinter_public_record.json'
    prior.parent.mkdir(parents=True)
    prior.write_text(json.dumps({'records': [{'ddinter_id': 'DDInter990001', 'name': 'Synthetic', 'synonyms': []}]}))
    folder = tmp_path / 'collection'
    folder.mkdir()

    def download(url, target):
        target.write_text(PAGE, encoding='utf-8')
        return {'filename': target.name, 'source_url': url, 'sha256': hashlib.sha256(target.read_bytes()).hexdigest()}
    monkeypatch.setattr(module, '_request', download)
    return tmp_path, folder


def test_the_synonym_is_added_to_the_earlier_records_with_its_source(collection):
    root, folder = collection
    saved = json.loads(module.capture_official_synonyms(root, folder).read_text(encoding='utf-8'))
    assert [record['ddinter_id'] for record in saved['records']] == ['DDInter990001', 'DDInter20']
    assert saved['records'][1]['synonyms'][0]['name'] == 'Aspirin'
    assert saved['source_artifacts'][1]['sha256'] == hashlib.sha256((folder / 'DDInter20.html').read_bytes()).hexdigest()
    with pytest.raises(ValueError, match='immutable'):
        module.capture_official_synonyms(root, folder)


def test_a_page_saved_by_an_interrupted_run_is_not_downloaded_again(collection, monkeypatch):
    root, folder = collection
    (folder / 'DDInter20.html').write_text(PAGE, encoding='utf-8')
    monkeypatch.setattr(module, '_request', lambda *_: pytest.fail('must not download again'))
    module.capture_official_synonyms(root, folder)
    assert 'reuse' in json.loads((folder / 'DDInter20.response.json').read_text(encoding='utf-8'))['acquisition']


@pytest.mark.parametrize('old,new', [('Acetylsalicylic acid', 'Another drug'), ('DDInter20', 'DDInter21'), ('_Aspirin_', 'Synthetic')])
def test_a_changed_statement_saves_no_synonym(collection, old, new):
    root, folder = collection
    (folder / 'DDInter20.html').write_text(PAGE.replace(old, new), encoding='utf-8')
    with pytest.raises(ValueError, match='statement changed'):
        module.capture_official_synonyms(root, folder)
    assert not (folder / 'official_synonyms.json').exists()
