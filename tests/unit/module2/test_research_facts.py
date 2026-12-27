"""Hand-reviewed product facts: evidence is checked on load, and a match must be exact."""
from copy import deepcopy
from hashlib import sha256
import json
from unittest.mock import Mock

import pytest

from module2_medications.curated import CuratedFactReference
from module2_medications.research import ResearchSupplementReference


@pytest.fixture
def facts(tmp_path):
    """Builds a reference file with invented products; `edit` changes it before it is saved."""
    proof = tmp_path / 'proof.txt'
    proof.write_text('invented evidence', encoding='utf-8')

    def product(number, **changes):
        return {'product': {'brand_name': 'Synthetic Brand', 'registration_number': f'VD-1111{number}-11', 'strength': '500 mg', 'dosage_form': 'Viên nén',
                            'manufacturer': 'Synthetic Works', 'ingredients': [], 'source_product_code': f'code-{number}', **changes},
                'fact_review': {'status': 'SOURCE_SUPPORTED', 'reviewer': 'Synthetic reviewer', 'reviewed_at': '2026-12-01'},
                'source_evidence': [{'locator': 'line 1', 'source_url': 'https://example.test/', 'path': str(proof), 'sha256': sha256(proof.read_bytes()).hexdigest()}]}

    def build(*products, edit=None, name='facts.json'):
        data = {'schema_version': 'module2.curated_product_facts.v1', 'use_assessment': {'decision': 'LOCAL_FACTS_ONLY', 'source_basis': 'synthetic'},
                'products': deepcopy(list(products))}
        if edit:
            edit(data)
        path = tmp_path / name
        path.write_text(json.dumps(data), encoding='utf-8')
        return path
    build.product = product
    return build


@pytest.mark.parametrize('medication,status,issue', [
    ({'brand_name': 'synthetic brand', 'registration_number': 'VD-11111-11'}, 'VERIFIED', None), ({'name_raw': 'Synthetic Brand', 'strength_raw': '250 mg'}, 'VERIFIED', None),
    ({'brand_name': 'Synthetic Brand'}, 'REVIEW_REQUIRED', 'MULTIPLE_PRODUCT_CANDIDATES'),
    ({'brand_name': 'Synthetic Brand', 'strength': '750 mg'}, 'UNRESOLVED', 'NO_CANDIDATE_SATISFIES_SUPPLIED_IDENTITY'),
    ({'brand_name': 'Synthetic Bran'}, 'UNRESOLVED', 'NO_CANDIDATE_SATISFIES_SUPPLIED_IDENTITY'), ({'registration_number': 'VD-99999-99'}, 'UNRESOLVED', 'NO_CANDIDATE_SATISFIES_SUPPLIED_IDENTITY'),
    ({}, 'UNRESOLVED', 'BRAND_OR_REGISTRATION_REQUIRED'), ({'registration_number': '??'}, 'UNRESOLVED', 'REGISTRATION_UNREADABLE'),
    ({'brand_name': 'Synthetic Brand', 'synthetic_fixture': True}, 'UNRESOLVED', 'SYNTHETIC_INPUT_NOT_SUPPORTED')])
def test_only_one_exact_product_is_verified(facts, medication, status, issue):
    reference = CuratedFactReference(facts(facts.product(1), facts.product(2, strength='250 mg')))
    result = reference.lookup(medication)
    assert result['identification_status'] == status and result['issues'] == ([issue] if issue else [])
    assert result['clinical_verified'] is False and result['current_authorization'] == 'UNKNOWN'


def first(data):
    return data['products'][0]


@pytest.mark.parametrize('edit,message', [
    (lambda d: d.update(schema_version='v0'), 'Unsupported'), (lambda d: d.update(use_assessment={}), 'factual-use'),
    (lambda d: d.update(products=[]), 'limited to four'), (lambda d: d.update(products=d['products'] * 5), 'limited to four'),
    (lambda d: d.update(products=d['products'] * 2), 'Duplicate registration'), (lambda d: first(d)['fact_review'].update(reviewer=''), 'explicit source review'),
    (lambda d: first(d).update(source_evidence=[]), 'with evidence'), (lambda d: first(d)['product'].update(synthetic_fixture=True), 'with evidence'),
    (lambda d: first(d)['source_evidence'][0].update(locator=''), 'locator'), (lambda d: first(d)['source_evidence'][0].update(sha256='0' * 64), 'hash mismatch')])
def test_a_fact_file_without_valid_evidence_is_refused(facts, edit, message):
    with pytest.raises(ValueError, match=message):
        CuratedFactReference(facts(facts.product(1), edit=edit))


@pytest.fixture
def supplement(facts, tmp_path):
    def build(codes=('code-1', 'code-2'), base=None, **changes):
        for number in (1, 2):
            facts(facts.product(number), name=f'{number}.json')
        manifest = {'schema_version': 'module2.research_supplement.v1', 'batch': 1, 'scope': 'diabetes_DDI_research',
                    'shards': [{'path': f'{n}.json', 'source_product_code': code} for n, code in enumerate(codes, 1)], **changes}
        path = tmp_path / 'supplement.json'
        path.write_text(json.dumps(manifest), encoding='utf-8')
        return ResearchSupplementReference(path, base=base)
    return build


def test_a_product_code_separates_two_presentations_with_one_name(supplement):
    base = Mock()
    base.lookup.return_value = {'candidates': []}
    reference = supplement(base=base)
    name = {'brand_name': 'Synthetic Brand'}
    assert reference.lookup(name)['identification_status'] == 'REVIEW_REQUIRED'
    base.lookup.assert_called_once_with(name)
    exact = reference.lookup({**name, 'source_product_code': 'code-2'})
    assert exact['identification_status'] == 'VERIFIED' and exact['candidates'][0]['product']['source_product_code'] == 'code-2'
    assert reference.lookup({**name, 'source_product_code': 'code-3'})['issues'] == ['NO_CANDIDATE_SATISFIES_SUPPLIED_IDENTITY']
    reference.close()
    base.close.assert_called_once_with()


@pytest.mark.parametrize('changes,message', [
    ({'schema_version': 'v0'}, 'Unsupported'), ({'batch': 9}, 'declared batch'), ({'scope': 'other'}, 'declared batch'), ({'codes': ('code-1', 'code-9')}, 'does not match'),
    ({'shards': [{'path': '1.json', 'source_product_code': 'code-1'}] * 2}, 'Unique source presentation')])
def test_a_supplement_that_does_not_match_its_shards_is_refused(supplement, changes, message):
    with pytest.raises(ValueError, match=message):
        supplement(**changes)


@pytest.mark.parametrize('evidence,message', [({'path': 'x'}, 'retained source'), ({'source_url': 'https://example.test/', 'path': None, 'sha256': '0' * 64}, 'hash mismatch')])
def test_an_equivalence_needs_its_unchanged_source(supplement, tmp_path, evidence, message):
    if 'sha256' in evidence:
        evidence = {**evidence, 'path': str(tmp_path / 'proof.txt')}
    (tmp_path / 'reviewed_equivalences.json').write_text(json.dumps([{'evidence': [evidence]}]), encoding='utf-8')
    with pytest.raises(ValueError, match=message):
        supplement().terminology(Mock())
