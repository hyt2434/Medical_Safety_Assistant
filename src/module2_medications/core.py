"""Module 2 projection of the published Core V4 reference; no reference writes."""
from copy import copy, deepcopy
import json
import re
from difflib import SequenceMatcher

from shared.db.identification_adapter import CoreMedicationReference as CoreReferenceAdapter
from shared.db.identification_adapter import run_identification
from shared.db.intake_adapter import assert_latest_entry, entry_medication
from shared.intake_contracts import Module2Handoff
from shared.dav_import.normalize import parse_strength
from module3_interactions.engine import valid_id

from .compatible import (bare_name, bracketed_ingredient, compatible_form, compatible_route, compatible_strength,
                         ingredient_key, ingredient_names, registered_doses, route_key, same_ingredients)
from .product_index import ProductIndex, definition, read_products, shared_index
from .text import (brand_key, clean, key, normalized_form, registration, strength_signature,
                   comparable_strength, complete_strength_signature, review_name_compatible, ocr_name_key,
                   split_name_strength, strength_numbers)

STRENGTH_VARIANT = 'STRENGTH_VARIANT_REVIEW_ONLY'
# G8.6B: found through a shorter description than the registered one. Always the user's choice, never automatic.
COMPATIBLE = 'COMPATIBLE_FIELDS_REVIEW_ONLY'
NAME_AND_INGREDIENT = 'NAME_WITH_INGREDIENT_REVIEW_ONLY'
INGREDIENT_NAME = 'INGREDIENT_NAME_REVIEW_ONLY'
TOO_MANY_BY_INGREDIENT = 'INGREDIENT_NAME_TOO_MANY_PRODUCTS_PROVIDE_BRAND_NAME'
# The brand written is also the name of an ingredient ("Loratadin"): many people mean the ingredient, not that brand.
BRAND_IS_INGREDIENT = 'BRAND_NAME_IS_ALSO_AN_INGREDIENT_NAME'
MATCHER_VERSION = 'module2-core-v4-normalized-v4'
MAX_REVIEW_CANDIDATES = 20


class CoreMedicationReference(CoreReferenceAdapter):
    """Extend the shared adapter with Module 2 normalization and source projections.

    One instance pins one immutable published build and belongs to one request: it holds the caller's repository
    and explicit product choice. The product tables are read-only and may be shared (``shared=True``,
    product_index.shared_index); neither source rows nor historical review flags are rewritten or filtered.
    """
    def __init__(self, repo, dataset_build, *, selected_product=None, shared=False):
        super().__init__(repo, dataset_build)  # Refuses a build that is not published now.
        ledger = repo._one("SELECT obj_description('msa_ref'::regnamespace,'pg_namespace') AS ledger")
        self.build_metadata = json.loads(ledger['ledger'])['builds'][dataset_build]
        self._shared, self._index = shared, None
        self._select(selected_product)

    def _select(self, selected_product):
        if selected_product and selected_product.get('dataset_build') != self.build:
            raise ValueError('Manual selection belongs to a different catalog build')
        self.selected_product = deepcopy(selected_product)

    def selecting(self, selected_product):
        """The same build and tables, within the same request, for one explicitly chosen product."""
        other = copy(self)
        other._index = self.index
        other._select(selected_product)
        return other

    @property
    def index(self):
        if self._index is None:
            self._index = (shared_index(self.repo, self.build, self.build_metadata) if self._shared else None) \
                or ProductIndex(read_products(self.repo, self.build))
        return self._index

    def _review_names(self, query):
        if not 4 <= len(query) <= 120:
            return []
        possible = set(self.index.ocr_names.get(ocr_name_key(query), ()))
        for token in {query, *(query[:i] + query[i + 1:] for i in range(len(query)))}:
            possible.update(self.index.deletions.get(token, ()))
            if token in self.index.names:
                possible.add(token)
        return sorted((n for n in possible if review_name_compatible(query, n)),
                      key=lambda n: (-SequenceMatcher(None, query, n).ratio(), n))

    def _strength_variants(self, name, strength, exclude, *, near=False):
        """G8.2: products whose brand is the supplied name plus (or minus) their own strength number.

        "Hatacil" + 500mg finds "Hatacil 500"; "Domesim 20mg" finds "DOMESIM 20 mg". Numbers the user wrote in
        the name must be the ones in the candidate's name or be its registered strength; every other word must
        be identical. The caller still checks strength, form and all other supplied fields, and these rows are
        only ever offered for an explicit user choice. ``near`` instead lists strength-numbered products whose
        name differs by one spelling edit; it is used only when a strength was supplied to check them against.
        """
        base, numbers = split_name_strength(name)
        stated = strength_numbers(strength)
        if len(base) < 3 or not re.search(r'[^\W\d_]', base):
            return []

        def compatible(row, own):
            registered = strength_numbers((row['product_details'].get('source_identity_definition') or {}).get('strength'))
            if not registered and own and stated and own != stated:
                return False  # No registered strength to compare later: the name's own amounts must agree.
            return not numbers or numbers == own or (not own and numbers <= registered)
        bases = self._near_bases(base)[:5] if near else [base]
        return [row for other in bases for row, own in self.index.bases.get(other, ())
                if (own or not near) and compatible(row, own) and str(row['id']) not in exclude]

    def _near_bases(self, base):
        first = base[0]  # The first letter is kept: this is a review shortlist, not a spelling corrector.
        return sorted((b for b in self.index.bases if b[0] == first and abs(len(b) - len(base)) <= 1
                       and b != base and review_name_compatible(base, b)),
                      key=lambda b: (-SequenceMatcher(None, base, b).ratio(), b))

    def _bracketed(self, name, strength):
        """G8.6B: "Panadol (paracetamol)" or "Paracetamol (Panadol)": the product, if it does contain that ingredient."""
        parts = bracketed_ingredient(name)
        for brand, ingredient in (parts, parts[::-1]) if parts else ():
            names, doses = ingredient_names(ingredient), re.search(r'\d\s*(?:mg|mcg|g)\b', ingredient, re.I)
            wanted = brand_key(brand)
            rows = list(self.index.names.get(wanted, ()))
            rows += self._strength_variants(wanted, strength, {str(r['id']) for r in rows})
            found = [r for r in rows if names and same_ingredients(names[0], ingredient_names(definition(r).get('ingredients')))
                     and not (doses and compatible_strength(ingredient, self._doses(r)) is False)]
            if found:
                return found
        return []

    def _names_an_ingredient(self, name):
        """True when a brand name, with or without its own strength number, is only the name of an ingredient."""
        return bool({ingredient_key(name), ingredient_key(split_name_strength(brand_key(name))[0])} & self.index.ingredients)

    def _by_ingredient(self, name):
        parts = [ingredient_key(x) for x in re.split(r'[+/;,]|\bvà\b', name)]
        return self.index.generics.get(frozenset(parts), ()) if all(len(p) >= 4 for p in parts) else ()

    @staticmethod
    def _doses(row):
        stated = definition(row)
        return registered_doses(stated.get('strength') if clean(stated.get('strength')) else stated.get('ingredients'))

    def _strength_check(self, given, stated, row, kind):
        """(verdict, exact) for one supplied strength: 'match', 'unresolved', 'missing' or 'conflict'.

        ``exact`` is the comparison that may identify a product; everything else is a review candidate, or is
        accepted for the one product the user explicitly chose.
        """
        registered, count = definition(row).get('strength'), row['component_count']
        expected = self.index.source_strengths[str(row['id'])]
        given = comparable_strength(given, definition(row).get('ingredients'), count)
        comparable = clean(registered) and all(complete_strength_signature(s, count) for s in (expected, given))
        if comparable and expected == given:
            return 'match', True
        if clean(registered) and key(stated) == key(registered):
            return 'match', False  # The registered text itself, though its meaning cannot be compared.
        doses = compatible_strength(stated, self._doses(row))
        if doses is not None:
            return ('match' if doses else 'conflict'), False
        if comparable:
            return 'conflict', False
        if not clean(registered):
            own = split_name_strength(brand_key(row['brand_name']))[1] if kind in {NAME_AND_INGREDIENT, INGREDIENT_NAME} else ()
            return ('conflict' if own and strength_numbers(stated) != own else 'missing'), False
        if kind in {STRENGTH_VARIANT, NAME_AND_INGREDIENT, INGREDIENT_NAME} \
                and not strength_numbers(stated) <= strength_numbers(registered):
            return 'conflict', False  # Not comparable exactly, and the amounts already disagree.
        return 'unresolved', False

    def lookup(self, fields):
        if not isinstance(fields, dict):
            raise ValueError('Medication input must be an object')
        result = {'identification_status': 'UNRESOLVED', 'lookup_method': 'CORE_V4_NORMALIZED_EXACT',
                  'candidates': [], 'suggestions': [], 'issues': [], 'limitations': [],
                  'complete_identity': False, 'dataset_build': self.build,
                  'reference_build_metadata': deepcopy(self.build_metadata),
                  'reference_kind': 'Core_V4', 'current_authorization': 'UNKNOWN',
                  'identity_verification_scope': 'approved_reference_identity_not_clinical'}
        # All provided aliases are constraints; contradictory aliases never win by precedence.
        specs = (
            ('name_raw', 'brand_name', brand_key), ('strength_raw', 'strength', strength_signature),
            ('dosage_form_raw', 'dosage_form', normalized_form), ('route_raw', 'route', route_key),
            ('registration_token', 'registration_number', registration),
            ('manufacturer', 'manufacturer_raw', key),
        )
        supplied = {}
        for primary, alias, normalize in specs:
            values = [fields[n] for n in (primary, alias) if clean(fields.get(n))]
            if any(not isinstance(v, str) for v in values):
                raise ValueError('Identity fields must be strings or null')
            if values:
                normalized = [normalize(v) for v in values]
                if any(v != normalized[0] for v in normalized):
                    result['issues'].append('CONFLICTING_INPUT_' + primary.upper())
                supplied[primary] = normalized[0]
        result['normalized_input'] = deepcopy(supplied)
        if result['issues']:
            result['identification_status'] = 'REVIEW_REQUIRED'
            return result
        if 'registration_token' in supplied and supplied['registration_token'] is None:
            result['issues'].append('REGISTRATION_UNREADABLE')
            return result
        mode, variants = 'EXACT', []
        stated = clean(fields.get('strength_raw')) or clean(fields.get('strength'))
        stated_form = clean(fields.get('dosage_form_raw')) or clean(fields.get('dosage_form'))
        if 'name_raw' in supplied and supplied['name_raw'] not in self.index.names:
            # Module 1 sometimes repeats the strength and form inside the name; the same words are not a new name.
            bare = bare_name(fields.get('name_raw') or fields.get('brand_name'), stated, stated_form)
            if bare and brand_key(bare) in self.index.names:
                supplied['name_raw'] = brand_key(bare)
        stated_route = clean(fields.get('route_raw')) or clean(fields.get('route'))
        by_name = 'name_raw' in supplied and 'registration_token' not in supplied
        if 'name_raw' not in supplied and 'registration_token' not in supplied:
            result['issues'].append('BRAND_OR_REGISTRATION_REQUIRED')
            if 'strength_raw' not in supplied or supplied['strength_raw'][0] == 'raw' or 'dosage_form_raw' not in supplied:
                return result
            mode = 'ATTRIBUTES_REVIEW_ONLY'
            allowed = self.index.forms.get(supplied['dosage_form_raw'], set())
            rows = [r for r in self.index.strengths.get(supplied['strength_raw'], []) if str(r['id']) in allowed]
            if len(rows) > 20 and set(supplied) == {'strength_raw', 'dosage_form_raw'}:
                result['review_candidate_count'] = len(rows)
                result['issues'].append('MISSING_ANCHOR_TOO_MANY_CANDIDATES_PROVIDE_NAME')
                result['limitations'] = list(result['issues'])
                return result
        else:
            rows = (self.index.names.get(supplied['name_raw'], []) if 'name_raw' in supplied else
                    self.index.registrations.get(supplied['registration_token'], []))
            if by_name and not self.selected_product:
                variants = self._strength_variants(supplied['name_raw'], stated, {str(r['id']) for r in rows})
            if not rows and by_name:
                names = self._review_names(supplied['name_raw'])
                mode = 'SIMILAR_NAME_REVIEW_ONLY'
                rows = [row for name in names[:5] for row in self.index.names[name]]
                if len(names) > 5:
                    result['issues'].append('SIMILAR_NAME_RESULTS_LIMITED_TO_FIVE_NAME_GROUPS')
                offered = {str(r['id']) for r in variants}
                rows = [r for r in rows if str(r['id']) not in offered]
                if not rows and not variants and not self.selected_product and \
                        supplied.get('strength_raw', ('raw',))[0] != 'raw':
                    variants = self._strength_variants(supplied['name_raw'], stated, set(), near=True)
            elif not rows and 'name_raw' in supplied and 'registration_token' in supplied:
                rows = [r for r in self.index.registrations.get(supplied['registration_token'], [])
                        if review_name_compatible(supplied['name_raw'], brand_key(r['brand_name']))]
                mode = 'SIMILAR_NAME_REVIEW_ONLY'
        # The published build is immutable. Shortlisting by an exact required
        # anchor avoids rescanning the catalog; all qualifiers still apply below.
        if self.selected_product:
            # Explicit source selection narrows candidates; it cannot override
            # contradictory form fields or skip ingredient/mapping verification.
            rows = [r for r in rows if r['source_medication_id'] == self.selected_product['source_medication_id']
                    and str(r['id']) == self.selected_product['medication_id']]
            result['manual_selection'] = deepcopy(self.selected_product)
        attribute_matches = 0

        def candidate(row, kind):
            details = row['product_details']
            identity = definition(row)
            actual = {'name_raw': row['brand_name'], 'strength_raw': identity.get('strength'),
                      'dosage_form_raw': row.get('dosage_form'), 'route_raw': row.get('route'),
                      'registration_token': details.get('registration_token'),
                      'manufacturer': row.get('manufacturer')}
            missing, unresolved, compatible = [], [], []
            for primary, alias, normalize in specs:
                if primary not in supplied:
                    continue
                value = actual[primary]
                if primary == 'strength_raw':
                    verdict, exact = self._strength_check(supplied[primary], stated, row, kind)
                    if verdict == 'conflict':
                        return None
                    if verdict != 'match':
                        (missing if verdict == 'missing' else unresolved).append(primary)
                    elif not exact:
                        compatible.append(primary)
                elif primary == 'route_raw' and (not clean(value) or normalize(value) != supplied[primary]):
                    fits = compatible_route(stated_route, value, row.get('dosage_form'))
                    if fits is False or fits is None and clean(value):
                        return None
                    (missing if fits is None else compatible).append(primary)
                elif not clean(value):
                    missing.append(primary)
                elif primary == 'name_raw' and kind not in {'EXACT', 'ATTRIBUTES_REVIEW_ONLY'}:
                    unresolved.append(primary)
                elif normalize(value) != supplied[primary]:
                    if primary != 'dosage_form_raw' or not compatible_form(stated_form, value):
                        return None
                    compatible.append(primary)
            # A name/registration anchor must actually match, never match an unknown value.
            if any(n in missing for n in ('name_raw', 'registration_token') if n in supplied):
                return None
            product = {**deepcopy(identity), 'brand_name': row['brand_name'],
                       'dosage_form': row.get('dosage_form'), 'route': row.get('route'),
                       'manufacturer': row.get('manufacturer'),
                       'registration_number': details.get('registration_token')}
            return {
                'id': str(row['id']), 'candidate_key': str(row['id']),
                'source_medication_id': row['source_medication_id'], 'dataset_build': self.build,
                'product': product, 'product_details': deepcopy(details),
                'component_count': row.get('component_count'), 'missing_qualifiers': missing,
                'unresolved_qualifiers': unresolved, 'compatible_qualifiers': compatible,
                'match_kind': COMPATIBLE if compatible and kind == 'EXACT' else kind,
                'establishes_identity': False,
                'source_locator': deepcopy(row['source_locator']),
                'source_evidence': [deepcopy(row['source_locator'])],
                'synthetic_fixture': bool(self.build_metadata.get('synthetic'))}

        for row, kind in [*((r, mode) for r in rows), *((r, STRENGTH_VARIANT) for r in variants)]:
            item = candidate(row, kind)
            if item is None:
                continue
            if mode == 'ATTRIBUTES_REVIEW_ONLY':
                attribute_matches += 1
                if attribute_matches > MAX_REVIEW_CANDIDATES:
                    continue
            result['candidates'].append(item)
        if mode == 'ATTRIBUTES_REVIEW_ONLY' and attribute_matches > MAX_REVIEW_CANDIDATES:
            result['review_candidate_count'] = attribute_matches
            result['candidates'] = []
            result['issues'].append('MISSING_ANCHOR_TOO_MANY_CANDIDATES_PROVIDE_NAME')
        if not result['candidates'] and by_name and not self.selected_product:
            # G8.6B: nothing under the name as written. Read it as "brand (ingredient)", then as an ingredient name.
            name = clean(fields.get('name_raw')) or clean(fields.get('brand_name'))
            for mode, found in ((NAME_AND_INGREDIENT, self._bracketed(name, stated)), (INGREDIENT_NAME, self._by_ingredient(name))):
                items = [item for row in found if (item := candidate(row, mode))]
                if mode == INGREDIENT_NAME and len(items) > MAX_REVIEW_CANDIDATES:
                    result['review_candidate_count'] = len(items)
                    result['issues'].append(TOO_MANY_BY_INGREDIENT)
                    result['limitations'] = list(result['issues'])
                    return result
                if items:
                    result['candidates'] = items
                    break
        # An exact brand that is only an ingredient's name never identifies the product: the other products of that
        # ingredient that fit what was written are listed beside it (when they are few enough to read).
        generic = by_name and not self.selected_product and any(
            c['match_kind'] in {'EXACT', COMPATIBLE} and self._names_an_ingredient(c['product']['brand_name'])
            for c in result['candidates'])
        if generic:
            offered = {c['id'] for c in result['candidates']}
            name = clean(fields.get('name_raw')) or clean(fields.get('brand_name'))
            others = [item for row in self._by_ingredient(split_name_strength(brand_key(name))[0] or name)
                      if str(row['id']) not in offered and (item := candidate(row, INGREDIENT_NAME))]
            if len(offered) + len(others) <= MAX_REVIEW_CANDIDATES:
                result['candidates'] += others
            else:
                result['review_candidate_count'] = len(offered) + len(others)
            result['issues'].append(BRAND_IS_INGREDIENT)
        # G8.2: an exact name (if any) is listed first but is never chosen silently when another registered
        # product differs from what was written only by its strength number. G8.6B: nor when a product was
        # found through a shorter form or strength than the registered one, even if it is the only one.
        result['candidates'].sort(key=lambda c: c['match_kind'] != 'EXACT')
        if self.selected_product:
            kinds = set()  # The explicit choice settles a compatible (never a contradictory) description.
            if mode not in {'EXACT', 'ATTRIBUTES_REVIEW_ONLY'} and result['candidates']:
                kinds.add(mode)
        else:
            kinds = {c['match_kind'] for c in result['candidates']} - {'EXACT'}
        review = list(dict.fromkeys(k for k in (mode, COMPATIBLE, STRENGTH_VARIANT, INGREDIENT_NAME) if k in kinds))
        if review:
            if not any(c['match_kind'] == 'EXACT' for c in result['candidates']):
                result['lookup_method'] = 'CORE_V4_' + review[0]
            result['issues'].extend(dict.fromkeys(review))
            result['suggestions'] = [{'candidate_key': c['candidate_key'], 'brand_name': c['product']['brand_name'],
                                     'status': 'REVIEW_REQUIRED', 'establishes_identity': False}
                                    for c in result['candidates']]
        if not result['candidates']:
            result['issues'].append('NO_CANDIDATE_SATISFIES_SUPPLIED_IDENTITY')
            return result
        if len(result['candidates']) > 1:
            result['issues'].append('MULTIPLE_PRODUCT_CANDIDATES')
        if any(c['missing_qualifiers'] for c in result['candidates']):
            result['issues'].append('SUPPLIED_QUALIFIER_MISSING_IN_REFERENCE')
        if any('strength_raw' in c['unresolved_qualifiers'] for c in result['candidates']):
            result['issues'].append('STRENGTH_SEMANTICS_REVIEW_REQUIRED')
        if fields.get('uncertain_fields') or fields.get('uncertainty_issues') or fields.get('uncertainty_raw'):
            result['issues'].append('MODULE1_IDENTITY_UNCERTAINTY')
        result['complete_identity'] = not result['issues']
        if result['complete_identity']:
            result['candidates'][0]['establishes_identity'] = True
        result['identification_status'] = 'VERIFIED' if result['complete_identity'] else 'REVIEW_REQUIRED'
        result['limitations'] = list(result['issues'])
        return result

    def mapped_ingredients(self, candidate):
        """Keep every relational component, ingredient record and mapping row."""
        rows = self.repo._all('''SELECT c.*, row_to_json(i) AS ingredient_record
            FROM msa_ref.medication_ingredients c LEFT JOIN msa_ref.ingredients i
              ON i.id=c.ingredient_id AND i.dataset_build=c.dataset_build
            WHERE c.medication_id=%s AND c.dataset_build=%s ORDER BY c.ordinal''',
            (candidate['id'], self.build))
        mappings = self.repo._all('''SELECT d.* FROM msa_ref.ddinter_mappings d
            JOIN msa_ref.medication_ingredients c ON c.id=d.component_id AND c.dataset_build=d.dataset_build
            WHERE c.medication_id=%s AND d.dataset_build=%s ORDER BY d.id''',
            (candidate['id'], self.build))
        ingredients = []
        for row in rows:
            ingredient = deepcopy(row['ingredient_record'])
            targets = [deepcopy(m) for m in mappings if str(m['component_id']) == str(row['id'])]
            # UUIDs in public/persisted evidence are strings, while every other source value survives.
            for mapping in targets:
                mapping['id'], mapping['component_id'] = str(mapping['id']), str(mapping['component_id'])
            ids = sorted({m['target_id'] for m in targets if valid_id(m['target_id'])})
            names = {m['source_locator'].get('source_attributes', {}).get('source_name') for m in targets}
            names.discard(None)
            complete = bool(targets) and all(valid_id(m['target_id']) for m in targets)
            status = 'VERIFIED' if complete and len(ids) == 1 else 'REVIEW_REQUIRED' if targets else 'UNRESOLVED'
            strength = (row.get('strength_basis') or {}).get('expression_raw')
            ingredients.append({
                'component_id': str(row['id']), 'source_component_id': row['source_component_id'],
                'dataset_build': self.build, 'ordinal': row['ordinal'], 'ingredient_record': ingredient,
                'component_record': {k: str(v) if k in {'id', 'medication_id', 'ingredient_id'} and v is not None
                                     else deepcopy(v) for k, v in row.items() if k != 'ingredient_record'},
                'original_ingredient': row['ingredient_text_raw'],
                'normalized_ingredient': (ingredient or {}).get('name_normalized') or
                                         (ingredient or {}).get('name_original') or row.get('ingredient_name_raw'),
                'source_form_declaration': row.get('chemical_form_raw'),
                'strength_raw': strength, 'strength': parse_strength(strength),
                'extraction_status': 'PARSED', 'extraction_issues': [],
                # Core preserves the source target name inside the mapping locator; no dictionary guess.
                'ddinter_generic_name': next(iter(names)) if len(names) == 1 and status == 'VERIFIED' else None,
                'ddinter_id': ids[0] if status == 'VERIFIED' else None,
                'candidate_ddinter_ids': ids, 'ddinter_mappings': targets, 'mapping_status': status,
                'match_method': 'APPROVED_CORE_V4_COMPONENT_MAPPINGS',
                'unresolved_reason': None if status == 'VERIFIED' else
                                     'MULTIPLE_OR_INCOMPLETE_CORE_TARGETS' if targets else 'NO_CORE_MAPPING',
                'evidence': [deepcopy(row['source_locator']),
                             *([deepcopy(ingredient['source_locator'])] if ingredient else []),
                             *[deepcopy(m['source_locator']) for m in targets],
                             *[deepcopy(e) for m in targets for e in m['retrieval_evidence']]]})
        complete = bool(rows) and candidate['component_count'] == len(rows)
        extracted = [{k: deepcopy(i[k]) for k in ('ordinal', 'original_ingredient', 'normalized_ingredient',
                      'strength_raw', 'strength', 'source_form_declaration', 'extraction_status')}
                     | {'issues': deepcopy(i['extraction_issues'])} for i in ingredients]
        return ingredients, {'original_text': candidate.get('product', {}).get('ingredients'),
                             'original_strength': candidate.get('product', {}).get('strength'),
                             'ingredients': extracted, 'status': 'PARSED' if complete else 'REVIEW_REQUIRED',
                             'issues': [] if complete else ['CORE_COMPONENT_COVERAGE_INCOMPLETE']}


def _input_evidence(repo, row, intake_id):
    """Keep original and corrected input provenance separate from reference evidence."""
    item = repo._owned('intake_items', row['item_id'])
    source_extraction = row.get('source_extraction_id')
    extractions, inputs = {}, {}
    for identity in (item['extraction_id'], source_extraction):
        if identity is None:
            continue
        extraction = repo._owned('intake_extractions', identity)
        inp = repo._owned('intake_inputs', extraction['input_id'])
        if str(inp['session_id']) != str(intake_id):
            raise ValueError('Source extraction belongs to a different intake')
        extractions[str(identity)] = {k: deepcopy(extraction[k]) for k in (
            'id', 'input_id', 'attempt_no', 'extractor_name', 'extractor_version', 'status', 'result', 'errors') if k in extraction}
        inputs[str(inp['id'])] = {k: deepcopy(inp[k]) for k in (
            'id', 'session_id', 'message_id', 'modality', 'content_type', 'payload_or_locator', 'input_digest') if k in inp}
    return json.loads(json.dumps({'item_id': str(item['id']), 'origin_evidence': deepcopy(item.get('origin_evidence')),
        'source_extraction_id': str(source_extraction) if source_extraction is not None else None,
        'issues': [] if source_extraction is not None else ['CURRENT_SOURCE_EXTRACTION_NOT_RECORDED'],
        'inputs': list(inputs.values()), 'extractions': list(extractions.values())}, default=str))


def identify_confirmed(repo, handoff: Module2Handoff, *, dataset_build):
    """Consume the unchanged Module 1 DTO and persist through the existing Core adapter.

    Validate the whole DTO before matching any entry. The NLP compatibility
    handoff delegates here so there is one authoritative identification boundary.
    """
    from .service import identify

    intake = repo._owned('intake_sessions', handoff.intake_id)
    if str(intake['conversation_id']) != str(handoff.conversation_id):
        raise ValueError('Handoff conversation differs from its owned intake')
    entries = []
    seen = set()
    for item in handoff.entries:
        if item.entry_version_id in seen:
            raise ValueError('Duplicate handoff entry')
        seen.add(item.entry_version_id)
        row = repo._owned('medication_entry_versions', item.entry_version_id)
        sources = repo._all('''SELECT p.session_id FROM msa.intake_items i
            JOIN msa.intake_extractions x ON x.id=i.extraction_id
            JOIN msa.intake_inputs p ON p.id=x.input_id WHERE i.id=%s AND i.user_id=%s''',
            (row['item_id'], repo.owner))
        if not sources or str(sources[0]['session_id']) != str(handoff.intake_id):
            raise ValueError('Handoff entry belongs to a different intake')
        assert_latest_entry(repo, row)
        if row['confirmed_at'] is None or row['content_digest'] != item.content_digest:
            raise ValueError('Handoff is stale or unconfirmed')
        if entry_medication(row) != item.medication:
            raise ValueError('Handoff fields differ from confirmed Core version')
        if not item.medication.negation_raw:
            entries.append(row)
    if not entries:
        return []
    entries = [(row, _input_evidence(repo, row, handoff.intake_id)) for row in entries]
    # G8.6D: one publication check and one shared read-only product index for the whole request.
    reference = CoreMedicationReference(repo, dataset_build, shared=True)
    prepared = []
    for row, input_evidence in entries:
        current = next((x for x in input_evidence['extractions']
                        if x['id'] == str(row.get('source_extraction_id'))), None)
        inp = next((x for x in input_evidence['inputs'] if current and x['id'] == current['input_id']), None)
        selection = None
        if inp and inp['modality'] == 'MANUAL' and inp['payload_or_locator'].get('input_source') == 'MANUAL':
            manual = inp['payload_or_locator'].get('manual_fields', {})
            selection = manual.get('selected_product')
            if selection and manual.get('medication') != entry_medication(row).model_dump(mode='json'):
                raise ValueError('Manual selection form differs from confirmed entry')
        prepared.append((row, input_evidence, reference.selecting(selection) if selection else reference))
    results = []
    for row, input_evidence, reference in prepared:
        fields = {**deepcopy(row['medication_fields']), 'transcription_status': 'USER_CONFIRMED_TRANSCRIPTION'}
        identity = identify(fields, reference)
        crosswalk = {c['candidate_key']: c['id'] for c in identity['candidates']}
        match, _ = run_identification(repo, row['id'], dataset_build=dataset_build,
            reference=reference, accepted_source_crosswalk=crosswalk, matcher_version=MATCHER_VERSION)
        identity['confirmation_evidence'] = {'entry_version_id': str(row['id']),
                                              'content_digest': row['content_digest']}
        identity['input_evidence'] = input_evidence
        results.append((match, identity))
    return results
