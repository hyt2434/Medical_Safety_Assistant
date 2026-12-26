"""Which corpus documents may answer chatbot knowledge questions (G5).

The corpus manifest (data/rag/sources.csv), the raw files and the cached index stay
unchanged: scope only decides which already-indexed passages retrieval may use.

The repository scope is an allowlist pinned to file content: a listed document is
used only while its SHA-256 matches the reviewed file, and a document added to the
manifest is not used until it is reviewed and listed here. Out of scope:

* administrative / insurance / legal procedure documents (no medication evidence),
* material written for professionals rather than patients,
* US-specific insurance and health-system topics inside MedlinePlus.

``native_shortcut`` marks Vietnamese documents whose extracted text reads in order.
Only those may answer a Vietnamese question without a translated cross-language
search. A multi-column PDF whose extraction interleaves columns stays searchable
after translation, but never as the sole evidence source.

Configuration (environment):
  NLP_RAG_SCOPE=all            use every manifest document (previous behaviour)
  NLP_RAG_SCOPE_FILE=<json>    a scope file with the same structure as REPOSITORY_SCOPE
Without either, the repository corpus uses REPOSITORY_SCOPE; any other corpus root
(test fixtures, a separately configured corpus) uses every document unless a scope
is passed explicitly.
"""
from dataclasses import dataclass, field
import json
import logging
import os
import re
from pathlib import Path

logger = logging.getLogger(__name__)

US_ADMINISTRATIVE_TOPICS = ('Health Insurance', 'Medicare', 'Medicaid', 'Health Statistics', 'Health Facilities',
                            'Choosing a Doctor or Health Care Service', 'Patient Rights', 'Advance Directives',
                            'Managed Care')  # G5 review: US insurance plans answered a BHYT question (ADM-01)

# Administrative / legal questions (insurance procedures, Vietnamese legal documents). The approved scope
# excludes the administrative sources, so such a question has no admissible evidence: it is abstained
# deterministically instead of being answered from related clinical or US material.
ADMINISTRATIVE_QUESTION = re.compile(
    r'\b(?:thu tuc|ho so|giay to|bao hiem y te|bhyt|the bao hiem|vien phi|thong tu|nghi dinh|quyet dinh so'
    r'|van ban phap|dieu luat|luat (?:kham|duoc|bao hiem)|cap lai the|chi tra|thanh toan bao hiem)\b')

REPOSITORY_SCOPE = {
    'name': 'medication_qa.v1',
    'administrative_questions': 'exclude',
    'documents': [
        {'path': 'data/rag/raw/mplus_topics_2026-11-18.xml', 'decision': 'include',
         'sha256': '6943e975d74d503d1f1e5ad64ecbad783848d162758b5cfad99fcc516e3ef605',
         'reason': 'MedlinePlus consumer health-topic summaries (English)',
         'exclude_topics': list(US_ADMINISTRATIVE_TOPICS)},
        {'path': 'data/rag/raw/WHO-HIS-SDS-2019.4-eng.pdf', 'decision': 'include',
         'sha256': '4cf62d0ef95d4c114752a934023eae52e3c6211459b28447f11a1dcb6c5c2a3e',
         'reason': 'WHO 5 Moments for Medication Safety (patients and caregivers)'},
        {'path': 'data/rag/raw/acetaminophen-pregnancy.pdf', 'decision': 'include',
         'sha256': '71047540626e83f9716692044819f2e744e0ba9d8c6ab175d6340856ea5c395a',
         'reason': 'MotherToBaby fact sheet; pregnancy/breastfeeding population is enforced by metadata'},
        {'path': 'data/rag/raw/NCCIH_Ginger.pdf', 'decision': 'include',
         'sha256': '19744cba87a0f695cdc96ca7e35b0c258220a1d4c41cf1c7b210c57ecd08d0ec',
         'reason': 'NCCIH herb safety (official HTML text replaces the scanned PDF)'},
        {'path': 'data/rag/raw/MedlinePlus_Lab_Results.pdf', 'decision': 'include',
         'sha256': 'e409e24b3f9740c0640516cb7452ce9d8c0a934b47c2cb93e053e770540245bd',
         'reason': 'MedlinePlus: understanding lab results (official HTML text)'},
        {'path': 'data/rag/raw/Benh thuong gap o VN.pdf', 'decision': 'include', 'native_shortcut': True,
         'sha256': '8db82bb3b3cafa717e4ff063701a8958d9a6d2d0633332ad214c9fa86b336743',
         'reason': 'HCDC dengue home care (Vietnamese, text extracts in reading order)'},
        {'path': 'data/rag/raw/fact-sheet-understanding-type2-diabetes-vietnamese.pdf', 'decision': 'include',
         'native_shortcut': False,
         'sha256': '98b8bdf3678ebd305469c812bcab19df12a43c8531c92d7ef50e77efab2d68ae',
         'reason': 'NDSS type 2 diabetes (Vietnamese); two-column extraction interleaves sentences'},
        {'path': 'data/rag/raw/Benh thuong gap.pdf', 'decision': 'include',
         'sha256': '336f1bf7b002a87d359a13c606063cc3986eba39a9283c876c8a975343ab1c1e',
         'reason': 'UKHSA common infections leaflet; adults 16+ enforced by metadata'},
        {'path': 'data/rag/raw/9789240003910-eng.pdf', 'decision': 'include',
         'sha256': '5413685924bf3041a4b1fdd14bcad9a640dac2cf823c6e840ade5862400ef5c2',
         'reason': 'WHO stress-management guide for the public'},
        {'path': 'data/rag/raw/all-about-your-radiology-report.pdf', 'decision': 'include',
         'sha256': '8c35eb7e82e6bf5c40acac7719c134989e431773076c0bee3e6c9e31e081fde8',
         'reason': 'RadiologyInfo patient guide to reading a radiology report'},
        {'path': 'data/rag/raw/622_Quyet_dinh-2555-QD-BYT_504562452d.pdf', 'decision': 'exclude',
         'reason': 'Administrative procedures for health insurance and health finance; no medication evidence'},
        {'path': 'data/rag/raw/681_Thong-tu-52-2025-TT-BYT_eecbca4c81.pdf', 'decision': 'exclude',
         'reason': 'Legal list of communicable diseases and mandatory vaccination scopes; regulatory text '
                   'whose table extraction is garbled; legal validity is not verified by the corpus'},
        {'path': 'data/rag/raw/IFRC International First Aid, Resuscitation and Education Guidelines 2025.pdf',
         'decision': 'exclude',
         'reason': 'Written for first-aid programme designers and trainers (professional audience); '
                   'emergencies are escalated by the safety gate, not answered from documents'},
    ],
}


@dataclass(frozen=True)
class DocumentScope:
    name: str
    documents: dict = field(default_factory=dict)  # relative_path -> entry
    allowlist: bool = True
    answers_administrative: bool = True

    def admit(self, path, checksum):
        """(admitted, reason) for a manifest document and its file checksum."""
        if not self.allowlist:
            return True, 'scope: all documents'
        entry = self.documents.get(path)
        if entry is None:
            return False, 'not reviewed for this scope'
        if entry.get('decision') != 'include':
            return False, entry.get('reason') or 'excluded'
        if entry.get('sha256') and entry['sha256'] != checksum:
            return False, 'file changed since review (sha256 mismatch)'
        return True, entry.get('reason', '')

    def admits_topic(self, path, title):
        return title not in set(self.documents.get(path, {}).get('exclude_topics', ()))

    def native_shortcut(self, path):
        """May this Vietnamese document answer without a translated search?"""
        if not self.allowlist:
            return True
        return bool(self.documents.get(path, {}).get('native_shortcut'))


ALL_DOCUMENTS = DocumentScope('all', allowlist=False)


def from_mapping(data):
    entries = {}
    for entry in data.get('documents', []):
        if not isinstance(entry, dict) or not isinstance(entry.get('path'), str):
            raise ValueError('Invalid RAG scope entry')
        if entry.get('decision') not in {'include', 'exclude'}:
            raise ValueError('RAG scope decision must be include or exclude')
        entries[entry['path']] = entry
    if data.get('administrative_questions', 'include') not in {'include', 'exclude'}:
        raise ValueError('RAG scope administrative_questions must be include or exclude')
    return DocumentScope(str(data.get('name') or 'custom'), entries,
                         answers_administrative=data.get('administrative_questions', 'include') == 'include')


def resolve_scope(root, repository_root):
    choice = os.environ.get('NLP_RAG_SCOPE', '').strip().lower()
    if choice == 'all':
        return ALL_DOCUMENTS
    path = os.environ.get('NLP_RAG_SCOPE_FILE')
    if path:
        return from_mapping(json.loads(Path(path).read_text(encoding='utf-8')))
    if Path(root).resolve() == Path(repository_root).resolve():
        return from_mapping(REPOSITORY_SCOPE)
    return ALL_DOCUMENTS
