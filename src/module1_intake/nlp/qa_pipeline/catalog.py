"""Read-only Core catalog lookup for chat questions (G3, decision D14).

The index is built once per published build from the CSV snapshot that the build
was imported from, after checking each file's sha256 against the immutable build
manifest. It holds reference data only (no owner/patient state) and answers
deterministically: no model call, no document retrieval.

Product scope: all 10,670 catalog products are indexed for name matching, but
details are shown only for the 8,741 accepted products (identity established and
level-2 qualified). Indications: only owner-reported approved product-label
records from the approval overlay, shown verbatim with their qualifiers and cut
before any dosing/contraindication heading. Ingredient-level guideline
associations are never presented as product indications. Dosage, side effects
and contraindications are never answered.
"""
from collections import defaultdict
import csv
from dataclasses import dataclass, field
from functools import cached_property
import hashlib
import io
import json
import logging
from pathlib import Path
import re
import unicodedata

from ..presentation import messages_vi as M
from ..presentation.renderer import chips_block, medication_card, render_answer, sources_block
from ..understanding.medicine_names import VI_SYLLABLE, asked_about, is_class_name, own_words, tokens as word_tokens, unknown_names
from ..understanding.validation import fold
from .contracts import Answer, EvidenceRef
from shared.resource_cache import FileStateCache

ROOT = Path(__file__).resolve().parents[4]
DATASETS = ROOT / 'data/datasets'
MANIFESTS = ROOT / 'artifacts/core_db_v4/manifests'
DEFAULT_BUILD = '7152caa91a77734080ad9d25d1807a6f156fa642135a100debabd2749d70ac23'
ACCEPTED_STATE = 'SOURCE_REGISTERED_PRODUCT_ESTABLISHED'
# Owner decision (G3 stabilization): only complete verbatim label passages are shown; passages flagged
# as possibly incomplete stay in the dataset/overlay but are temporarily withheld from answers.
DISPLAYABLE = {'VERBATIM_LABEL_TEXT'}
FAMILY_LIMIT = 30
MAX_NAMED = 3  # Medications answered in one reply.
# Passages are never shortened (that could drop conditions/qualifications); longer ones are withheld.
MAX_INDICATION_CHARS = 3000
# Folded words that must never be read as a drug name on their own.
STOP = set('''
thuoc vien uong dung nhung nguoi khong duoc nhieu truoc trong thanh phan luong chung tuong biet benh huyet
nhan dang ngay sang trua chieu toi thang tuan hoat chat bao nhieu khoe sao the nao giup minh muon hoi cho
voi chua tri dieu kiem tra danh sach xac nhan huong dan cong dung chi dinh lieu tac phu chong extra plus forte
siro kem nuoc dau goi tiem ong ngam xit nho mat mui hong bot cao mieng tre em lon gia vitamin calci canxi
'''.split())
QUALIFIER = re.compile(r'\b(\d+(?:[.,]\d+)?)\s*(mg|mcg|µg|g|ml|iu|ui|%)\b', re.I)
# A following DOSAGE section heading ends the indication section. Only a real heading counts: at a line
# start (or after a sentence end) and followed by a colon/line break, so cross-references such as
# "(xem mục 8. Cảnh báo và thận trọng)" or "xem phần Cách dùng, liều dùng" never cut a sentence.
HEADING = re.compile(r'(?:^|\n|[.;]\s+)(?:\d+\s*[.)]\s*)?(?:lieu(?: luong)?(?: va cach dung| dung)?(?: va cach dung)?'
                     r'|cach dung(?: va lieu(?: dung| luong)?)?|qua lieu)[ \t\r]*(?::|\n)', re.I)  # OCR text uses CRLF


def indication_display(raw, display_policy):
    """(text, None) for a displayable passage, or (None, reason) when it is withheld."""
    if display_policy not in DISPLAYABLE:
        return None, 'POSSIBLY_INCOMPLETE'
    folded = aligned_fold(raw)
    cut = next((m.start() for m in HEADING.finditer(folded) if m.start() > 20), None)
    if cut is not None and raw[cut] in '.;':
        cut += 1  # Keep the sentence-final punctuation of the indication section.
    text = raw[:cut] if cut else raw
    text = '\n'.join(' '.join(line.split()) for line in text.splitlines() if line.strip())
    if not text:
        return None, 'EMPTY_AFTER_SECTION_BOUNDARY'
    if len(text) > MAX_INDICATION_CHARS:
        return None, 'TOO_LONG_FOR_CHAT'
    return text, None


def key(text):
    """Comparable name key: folded, punctuation-light, numbers and units kept."""
    value = fold(str(text or '')).lower()
    value = re.sub(r'[-‐‑–—_]', ' ', value)
    value = re.sub(r'[^a-z0-9%./+ ]', ' ', value)
    return ' '.join(t.strip('./+') for t in value.split() if t.strip('./+'))


_ASKED_PREFIX = re.compile(r'\bco ')


def _word_char(ch):
    return ch.isalnum() or ch == '_'  # Same as the re module's \w for str patterns.


def asked_ingredient(keys, folded):
    """First key (in ``keys`` order) matching ``\\bco (?:chua )?<key>\\b`` in the folded question.

    Equivalent to ``re.search(rf'\\bco (?:chua )?{re.escape(k)}\\b', folded)`` per key, but scans the
    text once instead of compiling one pattern per catalog ingredient on every request.
    """
    starts = []
    for match in _ASKED_PREFIX.finditer(folded):
        starts.append(match.end())
        if folded.startswith('chua ', match.end()):
            starts.append(match.end() + 5)
    if not starts:
        return None
    for k in keys:
        if ' ' in k or len(k) < 4:
            continue
        for start in starts:
            end = start + len(k)
            if folded.startswith(k, start) and \
                    _word_char(k[-1]) != (end < len(folded) and _word_char(folded[end])):
                return k
    return None


def aligned_fold(text):
    """Per-character fold that keeps string length, so folded indexes map back."""
    return ''.join((fold(c) or c)[:1] for c in text)


def _ingredient_names(raw):
    """Ingredient names from the registry text, without strengths or container prefixes."""
    value = re.sub(r'\([^)]*\)', ' ', raw or '')
    names = []
    for part in re.split(r'[,;+]|\s+và\s+', value):
        part = re.split(r'\bchứa\b:?', part)[-1]
        part = QUALIFIER.sub(' ', part)
        part = re.sub(r'\b\d+(?:[.,]\d+)?\b', ' ', part)
        part = ' '.join(part.replace(':', ' ').split()).strip(' .')
        if 3 <= len(part) and len(part.split()) <= 4:
            names.append(part)
    return names


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


_PER_UNIT = re.compile(r'moi (?:lo|vien|ong|goi|ml|chai|tuyp)')  # "mỗi lọ chứa …" of a composition is no ingredient ("chừng nào mới lo?").


@dataclass(frozen=True)
class Mention:
    kind: str            # product | family | ingredient
    key: str
    surface: str
    product_ids: tuple[str, ...]
    start: int = 0       # token index in the query


@dataclass
class Product:
    id: str
    brand_name: str
    dosage_form: str | None
    manufacturer: str | None
    registration_token: str | None
    decision_context: str | None
    strength: str | None
    ingredients: str | None
    packaging: str | None
    accepted: bool
    identity_state: str
    needs_label_check: bool
    ingredient_keys: tuple[str, ...] = ()
    label_indications: list = field(default_factory=list)
    withheld_indications: list = field(default_factory=list)  # Approved but not shown: (indication_id, reason).
    guideline_documents: set = field(default_factory=set)

    def view(self, build):
        decision = f' (QĐ {self.decision_context.upper()})' if self.decision_context else ''
        manufacturer = (self.manufacturer or '').split('(')[0].strip() or None
        return {'brand_name': self.brand_name, 'dosage_form': self.dosage_form, 'ingredients': self.ingredients,
                'strength': self.strength, 'registration_token': self.registration_token, 'manufacturer': manufacturer,
                'packaging': self.packaging, 'needs_label_check': self.needs_label_check,
                'source_label': M.CATALOG_SOURCE.format(decision=decision)}


class CatalogIndex:
    """Immutable per-build reference index from a hash-verified CSV snapshot."""

    def __init__(self, build, products, sha256s):
        self.build, self.products, self.sha256s = build, products, sha256s
        self.indication_status = 'AVAILABLE'
        self.by_name, self.by_first, self.by_ingredient = defaultdict(list), defaultdict(list), defaultdict(list)
        self.ingredient_label = {}
        latin_words = set()
        for product in products.values():
            name = key(product.brand_name)
            if not name:
                continue
            self.by_name[name].append(product.id)
            first = name.split()[0]
            if len(first) >= 5 and first not in STOP and not first[0].isdigit():
                self.by_first[first].append(product.id)
                if not re.search(r'[^\x00-\x7f]', product.brand_name.split()[0]):
                    latin_words.add(first)
            if product.accepted:
                for ingredient in product.ingredient_keys:
                    self.by_ingredient[ingredient].append(product.id)
        for product in products.values():
            for raw in _ingredient_names(product.ingredients):
                self.ingredient_label.setdefault(key(raw), raw.strip())
        # Typo vocabulary: Latin-script drug words only (not Vietnamese syllables).
        vocabulary = {w for w in latin_words if w not in self.by_ingredient} | {
            k for k in self.by_ingredient if ' ' not in k and len(k) >= 5}
        self.deletions = defaultdict(set)
        for word in vocabulary:
            if 5 <= len(word) <= 30:
                self.deletions[word].add(word)
                for i in range(len(word)):
                    self.deletions[word[:i] + word[i + 1:]].add(word)

    # -- loading -------------------------------------------------------------
    @classmethod
    def from_snapshot(cls, build=DEFAULT_BUILD, *, datasets=DATASETS, manifests=MANIFESTS):
        manifest = json.loads((Path(manifests) / f'{build}.json').read_bytes())
        sha256s = {}
        actual = _sha256(Path(datasets) / 'medications.csv')
        if actual != manifest['files']['medications']['sha256']:
            raise ValueError(f'medications.csv differs from catalog build {build[:12]}')
        sha256s['medications'] = actual
        products = {}
        with open(Path(datasets) / 'medications.csv', encoding='utf-8-sig', newline='') as stream:
            for row in csv.DictReader(stream):
                definition = json.loads(row['identity_definition'] or '{}')
                flags = json.loads(row['retained_review_flags'] or '[]')
                ingredients = definition.get('ingredients') or None
                products[row['id']] = Product(
                    id=row['id'], brand_name=row['brand_name'].strip(), dosage_form=row['dosage_form'] or None,
                    manufacturer=row['manufacturer'] or None, registration_token=row['registration_token'] or None,
                    decision_context=definition.get('decision_context') or None, strength=definition.get('strength') or None,
                    ingredients=ingredients, packaging=row['packaging'] or None,
                    accepted=row['identity_state'] == ACCEPTED_STATE and row['level2_qualified'] == 'true',
                    identity_state=row['identity_state'],
                    needs_label_check=any(('INGREDIENT' in f or 'DOSAGE' in f or 'STRENGTH' in f) for f in flags),
                    ingredient_keys=tuple(dict.fromkeys(key(n) for n in _ingredient_names(ingredients) if key(n))))
        # Indications are optional: a missing/invalid source or approval overlay disables only indication
        # answers (fail closed: nothing is shown as approved), never identity/ingredient lookups.
        try:
            indications = cls._load_indications(products, build, manifest, datasets)
            sha256s['medication_indications'] = indications
            status = 'AVAILABLE'
        except (OSError, ValueError, KeyError) as error:
            for product in products.values():
                product.label_indications.clear()
                product.withheld_indications.clear()
                product.guideline_documents.clear()
            status = 'UNAVAILABLE'
            logging.getLogger(__name__).warning('Indication data disabled: %s', type(error).__name__)
        index = cls(build, products, sha256s)
        index.indication_status = status
        return index

    @staticmethod
    def _load_indications(products, build, manifest, datasets):
        from shared.db.indication_approvals import load_overlay  # Lazy: keeps psycopg off chat import paths.
        actual = _sha256(Path(datasets) / 'medication_indications.csv')
        if actual != manifest['files']['medication_indications']['sha256']:
            raise ValueError(f'medication_indications.csv differs from catalog build {build[:12]}')
        approvals = load_overlay(datasets, expected_source_sha256=actual)
        data = (Path(datasets) / 'medication_indications.csv').read_bytes().decode('utf-8-sig')
        for row in csv.DictReader(io.StringIO(data, newline='')):
            product = products.get(row['medication_id'])
            approval = approvals[row['id']]
            if product is None or approval['medication_id'] != row['medication_id']:
                raise ValueError('Indication mapping differs from the catalog: ' + row['id'])
            qualifications = json.loads(row['source_qualifications'])
            if (row['assertion_kind'] == 'LABEL_INDICATION_TEXT_CANDIDATE' and approval['approved_product_indication'] == 'true'
                    and approval['approval_scope'] == 'PRODUCT_LABEL_INDICATION'
                    and product.accepted):  # Product identity must be established before label text is attributed to it.
                text, reason = indication_display(row['text_raw'], approval['display_policy'])
                if text is None:
                    product.withheld_indications.append((row['id'], reason))
                    continue
                product.label_indications.append({
                    'indication_id': row['id'], 'text_raw': row['text_raw'], 'display_text': text,
                    'display_policy': approval['display_policy'], 'approval_scope': approval['approval_scope'],
                    'polarity': approval['polarity'], 'approval_basis': approval['approval_basis'],
                    'record_sha256': approval['base_record_sha256'], 'page': qualifications.get('physical_page_1_based')})
            elif row['assertion_kind'] == 'RETAINED_GUIDELINE_ASSOCIATION_CANDIDATE':
                reference = qualifications.get('evidence_reference') or {}
                if reference.get('document_number'):
                    product.guideline_documents.add(reference['document_number'])
        return actual

    # -- matching ------------------------------------------------------------
    def mentions(self, text):
        tokens = key(text).split()
        written = [text[w.start:w.end] for w in word_tokens(text)[1]] if text.isascii() is False else []
        found, i = [], 0
        while i < len(tokens):
            match = None
            for n in range(min(8, len(tokens) - i), 0, -1):
                span = ' '.join(tokens[i:i + n])
                if n == 1 and (len(span) < 4 or span in STOP or span.isdigit()):
                    continue
                if span in self.by_ingredient and not _PER_UNIT.fullmatch(span) and (n > 1 or span not in self.by_name or len(self.by_ingredient[span]) > 1):
                    match = Mention('ingredient', span, self.ingredient_label.get(span, span), tuple(self.by_ingredient[span]), i)
                elif span in self.by_name and not (n == 1 and self._ordinary_word(written, tokens, i, self.by_name[span])):
                    match = Mention('product', span, self.products[self.by_name[span][0]].brand_name, tuple(self.by_name[span]), i)
                if match:
                    i += n
                    break
            if match is None and tokens[i] in self.by_first and tokens[i] not in STOP and not self._ordinary_word(written, tokens, i, self.by_first[tokens[i]]):
                ids = self.by_first[tokens[i]]
                if len(ids) <= FAMILY_LIMIT:
                    match = Mention('family', tokens[i], tokens[i].capitalize(), tuple(ids), i)
                i += 1
            elif match is None:
                i += 1
            if match and not any(m.key == match.key for m in found):
                found.append(match)
        return found

    def _ordinary_word(self, written, tokens, i, ids):
        """"Đốm trắng" is not the product "Trang": a Vietnamese word written with its accents names only a product spelled the same way."""
        if len(written) != len(tokens) or not VI_SYLLABLE.match(tokens[i]) or written[i].isascii():
            return False
        marks = lambda word: sorted(unicodedata.normalize('NFD', word.lower()))
        return all(marks(self.products[p].brand_name.split()[0]) != marks(written[i]) for p in ids)

    @cached_property
    def ordinary_words(self):
        """Words of makers, salts and forms: a Latin word that is not a product name of its own."""
        return frozenset(word for p in self.products.values() for text in (p.manufacturer, p.ingredients, p.dosage_form)
                         for word in key(text).split()) - set(self.by_first)

    def unknown_names(self, text, mentions):
        return unknown_names(text, mentions, ordinary=self.ordinary_words, is_class=is_class_name)

    def suggestions(self, text, limit=3):
        """Conservative one-edit suggestions for unknown Latin-script words; never auto-selected."""
        from module2_medications.text import review_name_compatible
        results = []
        words = re.findall(r"[A-Za-z][A-Za-z0-9-]{4,29}", text)
        for word in words:
            query = key(word)
            if not query or query in STOP or query in self.by_name or query in self.by_ingredient or query in self.by_first:
                continue
            possible = set(self.deletions.get(query, ()))
            for i in range(len(query)):
                possible |= self.deletions.get(query[:i] + query[i + 1:], set())
            matches = sorted(w for w in possible if w != query and review_name_compatible(query, w))
            names = []
            for w in matches:
                if w in self.by_ingredient:
                    names.append(self.ingredient_label.get(w, w))
                else:
                    family = sorted({self.products[p].brand_name for p in self.by_first.get(w, []) if self.products[p].accepted})
                    names.extend(family if family and len(family) <= limit else [w.capitalize()])
            if names:
                results.append((word, list(dict.fromkeys(names))[:limit]))
        return results

    def accepted(self, ids):
        return [self.products[i] for i in ids if self.products[i].accepted]


# -- process-wide cache (reference data only) --------------------------------
# One index per (build, snapshot files): a build's contents are hash-pinned, so an index is rebuilt
# only when the configured build or its dataset/manifest files change. A failure is remembered for
# the same file state (no re-reading or re-hashing per turn) and retried once the files change.
_CACHE = FileStateCache(maxsize=2)


def load_index(build=DEFAULT_BUILD, **paths):
    datasets, manifests = Path(paths.get('datasets', DATASETS)), Path(paths.get('manifests', MANIFESTS))
    cache_key = (build, tuple(sorted((k, str(v)) for k, v in paths.items())))
    return _CACHE.get(cache_key, (datasets, manifests / f'{build}.json'),
                      lambda: CatalogIndex.from_snapshot(build, **paths))


class CatalogLookup:
    """Deterministic answers over a CatalogIndex. Holds no owner or session state."""
    available = True

    def __init__(self, index=None, *, build=DEFAULT_BUILD, loader=load_index):
        self._index, self._build, self._loader = index, build, loader

    @property
    def index(self):
        if self._index is None:
            self._index = self._loader(self._build)
        return self._index

    def mentions(self, text):
        return self.index.mentions(text)

    def suggestions(self, text):
        return self.index.suggestions(text)

    def unknown_names(self, text, mentions):
        return self.index.unknown_names(text, mentions)

    asked = staticmethod(asked_about)

    # -- evidence ------------------------------------------------------------
    def _ref(self, product):
        view = product.view(self.index.build)
        return EvidenceRef(source_id=product.id, locator='msa_ref.medications/' + product.id,
                           sha256=self.index.sha256s['medications'],
                           scope=view['source_label'] + ' | Core build ' + self.index.build[:12])

    def _fact(self, product, kind='catalog_product'):
        return {'kind': kind, 'source_medication_id': product.id, 'brand_name': product.brand_name,
                'accepted_product': product.accepted, 'identity_state': product.identity_state,
                'ingredients': product.ingredients, 'strength': product.strength, 'dosage_form': product.dosage_form,
                'registration_token': product.registration_token, 'dataset_build': self.index.build}

    def _answer(self, lines, *, products=(), refs=(), facts=(), blocks=(), status='WORKING',
                coverage='CORE_CATALOG_IDENTITY', limitations=(), chips=()):
        refs = list(refs) or [self._ref(p) for p in products]
        blocks = [*blocks, *[b for b in [chips_block(chips), sources_block(refs)] if b]]
        return Answer(text=render_answer(lines, list(limitations), refs), status=status, coverage=coverage,
                      limitations=list(limitations),
                      evidence_refs=refs, facts=list(facts) or [self._fact(p) for p in products],
                      display_blocks=blocks, candidates=[{'brand_name': p.brand_name, 'source_medication_id': p.id,
                                                          'dosage_form': p.dosage_form} for p in products][:5])

    @staticmethod
    def _label(product):
        detail = ', '.join(v for v in (product.strength, product.dosage_form) if v)
        return product.brand_name + (f' ({detail})' if detail else '')

    def resolve(self, mention):
        """Accepted products for a mention, plus whether unaccepted matches exist."""
        products = sorted(self.index.accepted(mention.product_ids), key=lambda p: (p.brand_name.lower(), p.id))
        return products, len(products) < len(mention.product_ids)

    # -- answers -------------------------------------------------------------
    def unavailable(self):
        return Answer(text=M.LOOKUP_UNAVAILABLE, status='UNAVAILABLE', coverage='CATALOG_UNAVAILABLE')

    def not_found(self, query, suggestions=()):
        if suggestions:
            word, names = suggestions[0]
            text = M.LOOKUP_SUGGEST.format(query=word, names=', '.join(names))
            return Answer(text=text, status='PARTIAL', coverage='CATALOG_SPELLING_SUGGESTION',
                          facts=[{'kind': 'spelling_suggestion', 'query': word, 'suggestions': names,
                                  'auto_selected': False}],
                          display_blocks=[b for b in [chips_block([f'{n} là thuốc gì?' for n in names])] if b])
        text = M.LOOKUP_NOT_FOUND.format(query=query) if query else M.LOOKUP_NO_NAME
        return Answer(text=text, status='UNAVAILABLE', coverage='CATALOG_NO_MATCH',
                      facts=[{'kind': 'catalog_no_match', 'query': query, 'dataset_build': self.index.build}])

    def _choose(self, products, title, *, question='là thuốc gì?'):
        lines = [title] + [f'• {self._label(p)}' + (f' — hoạt chất: {p.ingredients}' if p.ingredients else '')
                           for p in products[:5]]
        if len(products) > 5:
            lines.append(M.LOOKUP_MORE.format(count=len(products) - 5))
        lines.append(M.LOOKUP_PICK)
        return self._answer(lines, products=products[:5], status='PARTIAL', coverage='CATALOG_CANDIDATES',
                            chips=[f'{p.brand_name} {question}' for p in products[:4]])

    def _details(self, product, kind, text):
        view = product.view(self.index.build)
        name = product.brand_name
        folded = key(text)
        lines = []
        asked = asked_ingredient(self.index.by_ingredient, folded)
        if asked:
            label = self.index.ingredient_label.get(asked, asked)
            lines.append((M.HAS_INGREDIENT if asked in product.ingredient_keys else M.HAS_NOT_INGREDIENT)
                         .format(name=name, ingredient=label))
        elif kind == 'ingredients' and product.ingredients:
            lines.append(f'{name} có hoạt chất: {product.ingredients}.')
        elif kind == 'prescription':
            lines.append(M.NO_PRESCRIPTION_DATA.format(name=self._label(product)))
        elif kind == 'strength' and product.strength:
            lines.append(f'Hàm lượng của {name}: {product.strength}.')
        elif kind == 'dosage_form' and product.dosage_form:
            lines.append(f'{name} có dạng thuốc: {product.dosage_form}.')
        elif kind == 'registration' and product.registration_token:
            lines.append(f'Số đăng ký của {name}: {product.registration_token}.')
        elif kind == 'manufacturer' and view['manufacturer']:
            lines.append(f'{name} do {view["manufacturer"]} sản xuất.')
        else:
            lines.append(M.LOOKUP_ONE.format(name=self._label(product)))
        for template, value in ((M.INGREDIENTS_LINE, product.ingredients), (M.STRENGTH_LINE, product.strength),
                                (M.FORM_LINE, product.dosage_form), (M.REGISTRATION_LINE, product.registration_token),
                                (M.MANUFACTURER_LINE, view['manufacturer'])):
            if value:
                lines.append('• ' + template.format(value=value))
        if product.needs_label_check:
            lines.append(M.REVIEW_FLAG_NOTE)
        given = [m.group(0) for m in QUALIFIER.finditer(text)]
        if given and product.strength and not all(key(g).replace(' ', '') in key(product.strength).replace(' ', '') for g in given):
            lines.append(M.STRENGTH_MISMATCH.format(given=', '.join(given), catalog=product.strength))
        return lines

    def _several(self, mentions, text, unknown, answer_one, question):
        """One reply for every medicine asked about; a name without an answer is said, never skipped (B023)."""
        asked = self.asked(mentions, text)
        several = len(asked) + len(unknown) > 1
        answer = self._together([answer_one(m, own_words(m, mentions, text) if several else text) for m in asked[:MAX_NAMED]])
        left = asked[MAX_NAMED:]
        if not left and not unknown:
            return answer
        names = [self._name(m) for m in left]
        notes, offered = self.unknown_notice(unknown)
        chips = [f'{name} {question}' for name in [*names, *offered]]
        facts = [*([{'kind': 'names_not_answered', 'names': list(unknown), 'reason': 'NOT_IN_CATALOG'}] if unknown else []),
                 *([{'kind': 'names_not_answered', 'names': names, 'reason': 'LATER'}] if left else [])]
        text = '\n\n'.join(filter(None, [notes, answer.text, M.NAMES_LEFT.format(count=MAX_NAMED, names=', '.join(names)) if left else '']))
        blocks = [b for b in answer.display_blocks if b['type'] != 'chips']
        chips += [o for b in answer.display_blocks if b['type'] == 'chips' for o in b['options']]
        return answer.model_copy(update={'text': text, 'status': 'PARTIAL', 'facts': [*answer.facts, *facts],
                                         'display_blocks': [*blocks, *(b for b in [chips_block(chips)] if b)]})

    def _name(self, mention):
        products, _ = self.resolve(mention)
        return products[0].brand_name if mention.kind != 'ingredient' and len(products) == 1 else mention.surface

    def unknown_notice(self, unknown):
        """(text, names to offer) for names the catalogue does not know. An offered name is never chosen for the user."""
        if not unknown:
            return '', []
        vague = [name for name in unknown if is_class_name(name)]  # "vitamin", "thuốc huyết áp": the name on the box is asked for.
        unknown = [name for name in unknown if name not in vague]
        kind = M.NAMES_VAGUE.format(names=', '.join(f'"{name}"' for name in vague)) if vague else ''
        if not unknown:
            return kind, []
        offered = list(dict.fromkeys(name for _, names in self.suggestions(' '.join(unknown)) for name in names))[:3]
        text = (kind + '\n' if kind else '') + M.NAMES_UNKNOWN.format(names=', '.join(f'"{name}"' for name in unknown))
        return text + (' ' + M.NAMES_SUGGEST.format(names=', '.join(offered)) if offered else ''), offered

    @staticmethod
    def _together(answers):
        """One reply for several medications, each with its own answer and one list of sources."""
        if len(answers) == 1:
            return answers[0]
        refs = [ref for answer in answers for ref in answer.evidence_refs]
        blocks = [b for answer in answers for b in answer.display_blocks]
        chips = [option for b in blocks if b['type'] == 'chips' for option in b['options']]
        same = {answer.coverage for answer in answers}
        return Answer(text='\n\n'.join(answer.text for answer in answers),
                      status='WORKING' if all(answer.status == 'WORKING' for answer in answers) else 'PARTIAL',
                      coverage=same.pop() if len(same) == 1 else 'SEVERAL_MEDICATIONS', evidence_refs=refs,
                      limitations=list(dict.fromkeys(v for answer in answers for v in answer.limitations)),
                      facts=[fact for answer in answers for fact in answer.facts],
                      candidates=[c for answer in answers for c in answer.candidates],
                      display_blocks=[*(b for b in blocks if b['type'] not in ('chips', 'sources')),
                                      *(b for b in (chips_block(chips), sources_block(refs)) if b)])

    def lookup(self, mentions, kind, text, unknown=()):
        if not mentions:
            return self.not_found(None)
        return self._several(mentions, text, unknown, lambda m, words: self._lookup_one(m, kind, words),
                             'có hoạt chất gì?' if kind == 'ingredients' else 'là thuốc gì?')

    def _lookup_one(self, mention, kind, text):
        products, hidden = self.resolve(mention)
        if mention.kind == 'ingredient':
            title = M.INGREDIENT_INTRO.format(name=mention.surface, count=len(products))
            lines = [title] + [f'• {self._label(p)}' for p in products[:5]]
            if len(products) > 5:
                lines.append(M.LOOKUP_MORE.format(count=len(products) - 5))
            return self._answer(lines, products=products[:5], coverage='CORE_CATALOG_INGREDIENT',
                                facts=[{'kind': 'catalog_ingredient', 'ingredient': mention.surface,
                                        'accepted_product_count': len(products), 'dataset_build': self.index.build}])
        if not products:
            return Answer(text=M.LOOKUP_UNVERIFIED.format(name=mention.surface), status='PARTIAL',
                          coverage='CATALOG_IDENTITY_NOT_ESTABLISHED',
                          facts=[{'kind': 'catalog_unaccepted_match', 'query': mention.surface,
                                  'source_medication_ids': list(mention.product_ids), 'dataset_build': self.index.build}])
        if len(products) > 1:
            same = mention.kind == 'product'
            title = (f'Có {len(products)} sản phẩm cùng tên {mention.surface} trong danh mục:' if same else
                     M.LOOKUP_MANY.format(count=len(products), query=mention.surface))
            return self._choose(products, title)
        product = products[0]
        lines = self._details(product, kind, text)
        cards = [medication_card(product.view(self.index.build))]
        return self._answer(lines, products=[product], blocks=cards)

    def _indication_lines(self, product):
        lines, refs, facts = [], [], []
        for indication in product.label_indications:
            lines.append(f"“{indication['display_text']}”")  # Complete verbatim section, never shortened.
            refs.append(EvidenceRef(source_id=indication['indication_id'],
                                    locator=f"msa_ref.medications/{product.id}#indication={indication['indication_id']}",
                                    sha256=indication['record_sha256'],
                                    scope=product.view(self.index.build)['source_label'] + ' — phần Chỉ định trên nhãn'))
            facts.append({'kind': 'approved_label_indication', 'indication_id': indication['indication_id'],
                          'source_medication_id': product.id, 'approval_basis': indication['approval_basis'],
                          'display_policy': indication['display_policy'], 'polarity': indication['polarity'],
                          'displayed_partially': False, 'page': indication['page']})
        return lines, refs, facts

    def usage(self, mentions, text, unknown=()):
        if not mentions:
            return self.not_found(None)
        return self._several(mentions, text, unknown, lambda m, _: self._usage_one(m), 'dùng để làm gì?')

    def _usage_one(self, mention):
        products, _ = self.resolve(mention)
        if mention.kind == 'ingredient':
            return self._answer([M.INDICATION_INGREDIENT.format(name=mention.surface)], products=[], refs=[],
                                facts=[{'kind': 'indication_requires_product', 'ingredient': mention.surface}],
                                status='PARTIAL', coverage='INDICATION_REQUIRES_PRODUCT')
        if not products:
            return Answer(text=M.LOOKUP_UNVERIFIED.format(name=mention.surface), status='PARTIAL',
                          coverage='CATALOG_IDENTITY_NOT_ESTABLISHED')
        if len(products) > 1:
            return self._choose(products, M.LOOKUP_MANY.format(count=len(products), query=mention.surface),
                                question='dùng để làm gì?')
        product = products[0]
        lines, refs, facts = self._indication_lines(product)
        if lines:
            header = M.INDICATION_HEADER.format(name=product.brand_name)
            return self._answer([header, *lines, M.INDICATION_NOTE], products=[product], refs=refs,
                                facts=[self._fact(product), *facts], coverage='APPROVED_LABEL_INDICATION',
                                blocks=[medication_card(product.view(self.index.build))])
        if self.index.indication_status != 'AVAILABLE':
            lines, coverage = [M.INDICATION_UNAVAILABLE.format(name=product.brand_name)], 'INDICATION_DATA_UNAVAILABLE'
        elif product.withheld_indications:
            lines, coverage = [M.INDICATION_WITHHELD.format(name=product.brand_name)], 'APPROVED_INDICATION_WITHHELD'
        else:
            lines, coverage = [M.INDICATION_NONE.format(name=product.brand_name)], 'NO_APPROVED_LABEL_INDICATION'
        if product.ingredients:
            lines.append('• ' + M.INGREDIENTS_LINE.format(value=product.ingredients))
        if product.guideline_documents:
            lines.append(M.INDICATION_GUIDELINE_NOTE.format(count=len(product.guideline_documents)))
        return self._answer(lines, products=[product], status='PARTIAL', coverage=coverage,
                            facts=[self._fact(product), {'kind': 'no_approved_label_indication', 'source_medication_id': product.id,
                                   'indication_data': self.index.indication_status,
                                   'withheld': [{'indication_id': i, 'reason': r} for i, r in product.withheld_indications],
                                   'guideline_documents': sorted(product.guideline_documents)}])

    def limit(self, mentions, text='', unknown=()):
        """No dose, maximum or side effect is ever given; the medicines asked about are named with their ingredients."""
        lines, products = [M.USAGE_LIMIT], []
        asked = self.asked(mentions, text)
        for mention in asked:
            found, _ = self.resolve(mention)
            product = found[0] if mention.kind != 'ingredient' and len(found) == 1 and found[0].ingredients else None
            if product:
                products.append(product)
            if len(asked) + len(unknown) > 1:
                lines.append(f'• {self._name(mention)}' + (f': {product.ingredients}' if product else ''))
            elif product:
                lines += [M.USAGE_ASKED.format(name=self._name(mention)), '• ' + M.INGREDIENTS_LINE.format(value=product.ingredients)]
            else:
                lines.append(M.USAGE_ASKED.format(name=self._name(mention)))  # The medicine asked about is always named.
        notice, _ = self.unknown_notice(unknown)
        return self._answer([*([notice] if notice else []), *lines], products=products, status='PARTIAL', coverage='USAGE_ADVICE_NOT_PROVIDED',
                            limitations=[M.USAGE_ADVICE_LIMITATION],
                            facts=[{'kind': 'usage_advice_not_provided'}, *[self._fact(p) for p in products],
                                   *([{'kind': 'names_not_answered', 'names': list(unknown), 'reason': 'NOT_IN_CATALOG'}] if unknown else [])])

    def interaction(self, mentions, unknown=()):
        names = list(dict.fromkeys(self._name(m) for m in mentions))
        lines, chips = [], []
        if len(names) >= 2:
            say = M.CHIP_USING.format(names=' và '.join(names))
            lines, chips = [M.INTERACTION_NAMED.format(count=len(names), names=', '.join(names), say=say)], [say]
        elif not unknown:
            lines = [M.INTERACTION_ONE.format(name=names[0])]
        every, vague = unknown, [name for name in unknown if is_class_name(name)]
        unknown = [name for name in unknown if name not in vague]
        if vague:
            known = f'{M.RECOGNISED.format(name=names[0])} ' if len(names) == 1 and not unknown else ''
            lines.append(known + M.NAMES_VAGUE.format(names=', '.join(f'"{name}"' for name in vague)))
        if unknown:
            quoted = ', '.join(f'"{name}"' for name in unknown)
            offered = self.unknown_notice(unknown)[1]
            lines.append(M.INTERACTION_UNKNOWN.format(names=quoted, pair=('cặp ' if len(names) == len(unknown) == 1 else 'các cặp của ') + (
                f'{names[0]} với {quoted}' if len(names) == len(unknown) == 1 else 'thuốc này')))
            if offered:
                lines.append(M.NAMES_SUGGEST.format(names=', '.join(offered)))
        return Answer(text='\n'.join([*lines, M.INTERACTION_NOT_SAFE]), status='PARTIAL', coverage='INTERACTION_REQUIRES_CONFIRMED_LIST',
                      facts=[{'kind': 'named_interaction_request', 'medications': names, 'assessed': False},
                             *([{'kind': 'names_not_answered', 'names': list(every), 'reason': 'NOT_IN_CATALOG'}] if every else [])],
                      display_blocks=[b for b in [chips_block(chips)] if b])


def snapshot_lookup(build=None):
    """Lookup over the default (or configured) published build's verified snapshot."""
    import os
    return CatalogLookup(build=build or os.environ.get('CORE_REFERENCE_BUILD') or DEFAULT_BUILD)
