"""Downloading the official DDInter files: only the offered files, from the official site, never over existing evidence.
The site is replaced by synthetic pages; no test uses the network."""
import hashlib
import io
import json

import pytest

from module3_interactions.official_ddinter import acquire as module

BASE = module.BASE
PAGES = {
    'download/': '<a href="/static/ddinter_downloads_code_A.csv">A</a> <a href="/static/ddinter_downloads_code_B.csv">B</a> <a href="/about/">About</a>',
    'statistics/': '<p>1,200 approved drug entries, 1,100 distinct drugs and 30,000 DDI records</p>',
    'terms/': '<p>Creative Commons Attribution-NonCommercial-ShareAlike 4.0</p>',
    'static/ddinter_downloads_code_B.csv': 'synthetic,B\n',
}


class Response(io.BytesIO):
    def __init__(self, url, text, status=200):
        super().__init__(text.encode())
        self.url, self.status, self.headers = url, status, {'Content-Type': 'text/plain'}

    def geturl(self):
        return self.url


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A project with the file that was downloaded earlier, and the pages of the site; `requested` lists the downloads."""
    evidence = tmp_path / 'data/reference/provenance/module2_api_quicktest/ingredient_ddinter_poc/evidence'
    evidence.mkdir(parents=True)
    (evidence / 'ddinter_downloads_code_A.csv').write_bytes(b'synthetic,A\n')
    (evidence / 'approved_download_manifest.json').write_text(json.dumps({
        'filename': 'ddinter_downloads_code_A.csv', 'sha256': hashlib.sha256(b'synthetic,A\n').hexdigest(),
        'source_url': BASE + 'static/ddinter_downloads_code_A.csv', 'completed_at_utc': '2026-10-01T00:00:00+00:00'}))
    pages, requested = dict(PAGES), []

    def urlopen(request, timeout):
        path = request.full_url.removeprefix(BASE)
        requested.append(path)
        answer = pages[path]
        return answer if isinstance(answer, Response) else Response(request.full_url, answer)
    monkeypatch.setattr(module, 'urlopen', urlopen)
    return tmp_path, pages, requested


def test_offered_files_are_saved_with_their_source_and_the_earlier_file_is_reused(project):
    root, _, requested = project
    manifest = module.acquire(root, root / 'collection')
    assert requested == ['download/', 'statistics/', 'terms/', 'static/ddinter_downloads_code_B.csv']
    assert manifest == json.loads((root / 'collection/manifest.json').read_text(encoding='utf-8'))
    assert manifest['published_statistics'] == {'drug_entries': 1200, 'distinct_drugs': 1100, 'ddi_records': 30000}
    first, second = manifest['artifacts']
    assert first['acquisition'] == 'reused_existing_original_bytes' and second['acquisition'] == 'official_download_page_hyperlink'
    for artifact in (first, second):
        saved = (root / 'collection' / artifact['filename']).read_bytes()
        assert artifact['sha256'] == hashlib.sha256(saved).hexdigest() and artifact['bytes'] == len(saved)
        assert artifact['license']['name'] == 'CC BY-NC-SA 4.0'


def test_a_changed_earlier_file_stops_before_any_request(project):
    root, _, requested = project
    next(root.rglob('ddinter_downloads_code_A.csv')).write_bytes(b'changed')
    with pytest.raises(ValueError, match='hash mismatch'):
        module.acquire(root, root / 'collection')
    assert requested == [] and not (root / 'collection').exists()


@pytest.mark.parametrize('page,content,message', [
    ('download/', '<a href="https://example.com/ddinter_downloads_code_B.csv">B</a>', 'Unexpected CSV hyperlink'),
    ('download/', '<a href="/static/other.csv">B</a>', 'Unexpected CSV hyperlink'),
    ('download/', '<a href="/one/ddinter_downloads_code_B.csv">B</a><a href="/two/ddinter_downloads_code_B.csv">B</a>', 'Conflicting'),
    ('download/', '<a href="/about/">About</a>', 'No explicit official CSV'),
    ('download/', '<a href="/moved/ddinter_downloads_code_A.csv">A</a>', 'differs from current official hyperlink'),
    ('terms/', '<p>All rights reserved</p>', 'license wording changed'),
    ('statistics/', '<p>Many records</p>', 'statistics format changed'),
])
def test_a_changed_site_stops_without_a_manifest(project, page, content, message):
    root, pages, _ = project
    pages[page] = content
    with pytest.raises(ValueError, match=message):
        module.acquire(root, root / 'collection')
    assert not (root / 'collection/manifest.json').exists()


@pytest.mark.parametrize('url,status,message', [
    ('https://example.com/file.csv', 200, 'off-site redirect'),
    ('http://ddinter2.scbdd.com/file.csv', 200, 'off-site redirect'),
    (BASE + 'file.csv', 204, 'HTTP 200'),
])
def test_a_redirect_or_an_error_answer_saves_nothing(project, url, status, message):
    root, pages, _ = project
    pages['static/ddinter_downloads_code_B.csv'] = Response(url, 'other content', status)
    with pytest.raises(ValueError, match=message):
        module.acquire(root, root / 'collection')
    assert not (root / 'collection/ddinter_downloads_code_B.csv').exists()


def test_existing_source_files_are_never_replaced(project):
    root, _, requested = project
    target = root / 'saved.csv'
    target.write_text('original')
    with pytest.raises(ValueError, match='immutable'):
        module._request(BASE + 'download/', target)
    assert target.read_text() == 'original' and requested == []
