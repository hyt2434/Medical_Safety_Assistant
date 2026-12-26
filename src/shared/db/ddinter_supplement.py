"""G8.6C: the owner-approved DDInter mapping supplement.

``ddinter_mappings.csv`` (5,675 rows) is never rewritten: published builds pin its sha256. The 661 reviewed name
proposals are kept as they were reviewed in ``ddinter_mapping_review.csv`` and expanded, one row per product
ingredient, into ``ddinter_mappings_supplement.csv`` with the same columns. ``ddinter_mapping_approval.json``
records the approval of both files and pins their hashes.

Basis: the project owner confirmed that qualified experts reviewed and approved all existing mappings and all
candidates of the review set. No reviewer identity, date or signature was supplied, and the record says so.

Approval is about the medicine names. It does not replace the technical checks here: a row that fails one is not
activated but written to ``ddinter_mapping_quarantine.csv`` with the reason. No interaction is ever inferred: a
mapping only says which DDInter entry an ingredient is.

The approval record pins the three files it approves. The quarantine list is not an approved file, so its hash is
pinned here (``QUARANTINE_SHA256``): writing it into the record would give the unchanged mappings a new build id.
After an expert decision changes the list, update that constant in the same reviewed change.

  python -m shared.db.ddinter_supplement --write    # regenerate deterministically (needs data/DDInter)
  python -m shared.db.ddinter_supplement --verify   # check the files (and the DDInter source when present)
"""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import unicodedata

ROOT = Path(__file__).resolve().parents[3]
DATASETS, DDINTER = ROOT / 'data/datasets', ROOT / 'data/DDInter'
SOURCE, REVIEW, SUPPLEMENT, QUARANTINE, APPROVAL = (
    'ddinter_mappings.csv', 'ddinter_mapping_review.csv', 'ddinter_mappings_supplement.csv',
    'ddinter_mapping_quarantine.csv', 'ddinter_mapping_approval.json')
RULE_VERSION = 'g86c.mapping-supplement.v1'
QUARANTINE_SHA256 = '14c4a6bacaa288840586212b79a94e6ad5c4ced1656b0c5f3a023cfe58062020'
RECORDED_ON = '2026-12-26'  # Date this record was written, not a review date.
APPROVED = 'APPROVED_OWNER_CONFIRMED_EXPERT_REVIEW'
STATUS = 'OWNER_CONFIRMED_EXPERT_APPROVED_NAME'
REVIEWER = {'reviewer_identity': 'NOT_PROVIDED', 'review_date': 'NOT_PROVIDED', 'signed_evidence': 'NOT_PROVIDED',
            'independent_verification': 'NOT_PERFORMED'}
QUARANTINE_COLUMNS = ('state', 'reason', 'detail', 'medication_id', 'component_id', 'catalog_name', 'dosage_form',
                      'ddinter_id', 'ddinter_name', 'candidate_id')

# DDInter keeps a separate entry for some routes: "Gentamicin (topical)" beside "Gentamicin".
ROUTES = {'topical': r'\b(?:boi|xoa|ngoai da|dung ngoai|dau goi|lotion|mieng dan|cao dan|dan)\b|\bgel\b(?! uong)|^kem\b|^thuoc kem\b',
          'ophthalmic': r'\bmat\b', 'nasal': r'\bmui\b', 'otic': r'\btai\b'}
# One entry per cation, Vietnamese and English spellings. A mapping may drop a salt, never exchange the metal.
CATIONS = {word: metal for metal, words in {
    'sodium': 'natri sodium', 'potassium': 'kali potassium', 'calcium': 'calci calcium canxi',
    'magnesium': 'magnesi magnesium magie', 'zinc': 'kem zinc', 'aluminium': 'nhom aluminium aluminum',
    'iron': 'sat iron ferrous ferric', 'bismuth': 'bismuth', 'copper': 'dong copper cupric', 'lithium': 'lithi lithium',
    'manganese': 'mangan manganese', 'barium': 'bari barium', 'selenium': 'selen selenium'}.items() for word in words.split()}
SALT_RULES = {'bỏ tên muối/hydrat', 'bỏ tên ester', 'bỏ tên muối ở cả hai phía', 'bảng tên đồng nghĩa (cần nguồn)'}


def fold(value):
    text = unicodedata.normalize('NFD', (value or '').lower().replace('đ', 'd'))
    return ''.join(c for c in text if not unicodedata.combining(c))


def name_key(value):
    return fold(value).strip()


def cations(value):
    """Metals of the name itself. A bracket states the salt used to make it ("Ceftriaxon (dưới dạng ceftriaxon natri)")."""
    value = unicodedata.normalize('NFC', (value or '').lower())
    while (shorter := re.sub(r'\([^()]*\)|\[[^\[\]]*\]', ' ', value)) != value:
        value = shorter
    words = re.findall(r'[^\W\d_]+', value.split('(')[0])
    return {CATIONS[fold(w)] for w in words if fold(w) in CATIONS and w != 'kem'}  # "kem" is a cream, "kẽm" is zinc.


def read_csv(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def write_csv(rows, columns):
    stream = io.StringIO(newline='')
    writer = csv.DictWriter(stream, fieldnames=columns, lineterminator='\n', quoting=csv.QUOTE_ALL)
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode('utf-8')


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def source_entries(directory):
    """{DDInter id: (name, file, 1-based record, file sha256, column A or B)} from the original CSV files."""
    entries = {}
    for path in sorted(Path(directory).glob('ddinter_downloads_code_*.csv')):
        digest = sha256(path.read_bytes())
        for number, row in enumerate(read_csv(path), 1):
            for side in 'AB':
                identity, name = row['DDInterID_' + side], row['Drug_' + side]
                if entries.setdefault(identity, (name, path.name, number, digest, side))[0] != name:
                    raise ValueError('One DDInter ID has two names: ' + identity)
    return entries


def qualifier(name):
    match = re.search(r'\((topical|ophthalmic|nasal|otic)\)', name)
    return match[1] if match else None


def siblings(names):
    """{id: {route: sibling name}} for entries that DDInter splits by route."""
    groups = defaultdict(list)
    for identity, name in names.items():
        groups[fold(re.sub(r'\s*\([^)]*\)', '', name)).strip()].append((identity, name))
    return {i: {qualifier(n): n for j, n in group if j != i and qualifier(n)} for group in groups.values() for i, _ in group}


def route_problem(target, name, dosage_form, routes):
    """A product used on the skin, eye, nose or ear must not stand on another route's entry when DDInter has its own."""
    form = fold(dosage_form)
    own = qualifier(name)
    if own and form and not re.search(ROUTES[own], form):
        return 'TARGET_ROUTE_DIFFERS_FROM_PRODUCT', f'DDInter entry "{name}", product form "{dosage_form}"'
    for route, sibling in routes.get(target, {}).items():
        if route != own and re.search(ROUTES[route], form):
            return 'DDINTER_HAS_AN_ENTRY_FOR_THIS_ROUTE', f'"{sibling}" exists beside "{name}"'
    return None


def expand(directory=DATASETS, ddinter=DDINTER):
    """(supplement rows, quarantine rows, flagged existing rows). Reads only; the order of files decides nothing."""
    directory = Path(directory)
    review, existing = read_csv(directory / REVIEW), read_csv(directory / SOURCE)
    medications = {r['id']: r for r in read_csv(directory / 'medications.csv')}
    components = read_csv(directory / 'medication_ingredients.csv')
    entries = source_entries(ddinter)
    names = {i: e[0] for i, e in entries.items()}
    routes = siblings(names)
    catalog_sha256 = sha256(json.dumps(sorted(names.items()), ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
    mapped, header = {r['component_id'] for r in existing}, list(existing[0])
    by_name = defaultdict(list)
    for component in components:
        if component['id'] not in mapped:
            by_name[name_key(component['original_name_candidate'])].append(component)
    rows, quarantined, seen = [], [], {}

    def hold(reason, detail, candidate, component=None):
        quarantined.append(dict.fromkeys(QUARANTINE_COLUMNS, '') | {
            'state': 'QUARANTINED', 'reason': reason, 'detail': detail, 'candidate_id': candidate['candidate_id'],
            'catalog_name': component['original_name_candidate'] if component else candidate['catalog_name'],
            'medication_id': component['medication_id'] if component else '', 'component_id': component['id'] if component else '',
            'dosage_form': medications[component['medication_id']]['dosage_form'] if component else '',
            'ddinter_id': candidate['ddinter_id'], 'ddinter_name': candidate['ddinter_name']})

    for candidate in review:
        target, matches = candidate['ddinter_id'], by_name[name_key(candidate['catalog_name'])]
        problem = candidate_problem(candidate, entries, matches, seen)
        seen[name_key(candidate['catalog_name'])] = target
        if problem:
            hold(*problem, candidate)
            continue
        name, filename, number, digest, side = entries[target]
        for component in matches:
            problem = route_problem(target, name, medications[component['medication_id']]['dosage_form'], routes)
            if problem:
                hold(*problem, candidate, component)
                continue
            label = component['original_name_candidate']
            identity = sha256(f"{RULE_VERSION}|{component['id']}|{target}".encode())[:24]
            evidence = [{
                'query': label, 'query_role': 'ORIGINAL_LOCAL_LABEL', 'source_name': name,
                'source_name_kind': 'OFFICIAL_CATALOG_LABEL',
                'source_proof': {'kind': 'official_csv_endpoint', 'filename': filename, 'csv_sha256': digest,
                                 'csv_record_1_based': number, 'id_column': 'DDInterID_' + side, 'name_column': 'Drug_' + side,
                                 'review_scope': 'drug_entity_only',
                                 'source_url': 'https://ddinter2.scbdd.com/static/media/download/' + filename},
                'review': {'file': REVIEW, 'candidate_id': candidate['candidate_id'], 'rule': candidate['rule'],
                           'approval_status': APPROVED}}]
            rows.append(dict.fromkeys(header, '') | {
                'id': 'DDS_' + identity, 'source_record_id': component['source_record_id'], 'rule_version': RULE_VERSION,
                'source_ref': json.dumps({'id': 'DDS_' + identity, 'record_sha256': sha256(
                    json.dumps(candidate, ensure_ascii=False, sort_keys=True).encode('utf-8')),
                    'relation': 'owner_approved_mapping_review'}, separators=(',', ':')),
                'medication_id': component['medication_id'], 'component_id': component['id'],
                'mapping_set_id': 'DSS_' + identity, 'candidate_target_identifier': target,
                'candidate_catalog_sha256': catalog_sha256, 'source_name': name, 'status': STATUS,
                'accepted': 'true', 'accepted_target_id': target, 'operative': 'true',
                'retrieval_evidence': json.dumps(evidence, ensure_ascii=False, separators=(',', ':')),
                'transformation_status': 'EXPANDED_FROM_APPROVED_NAME'})
    # Existing rows stay active: they are approved and served today. Route doubts are listed for the experts.
    labels = {c['id']: c['original_name_candidate'] for c in components}
    flagged = []
    for row in existing:
        target, form = row['candidate_target_identifier'], medications[row['medication_id']]['dosage_form']
        problem = ('TARGET_NOT_IN_LOCAL_SOURCE', '') if names.get(target) != row['source_name'] \
            else route_problem(target, names[target], form, routes)
        if problem:
            flagged.append(dict(zip(QUARANTINE_COLUMNS, (
                'ACTIVE_FLAGGED', *problem, row['medication_id'], row['component_id'], labels[row['component_id']], form,
                target, row['source_name'], ''))))
    rows.sort(key=lambda r: r['id'])
    quarantined.sort(key=lambda r: (r['candidate_id'], r['component_id']))
    flagged.sort(key=lambda r: r['component_id'])
    return header, rows, quarantined, flagged


def candidate_problem(candidate, entries, matches, seen):
    name, target, label = candidate['catalog_name'], candidate['ddinter_id'], candidate['ddinter_name']
    entry = entries.get(target)
    if entry is None or entry[0] != label:
        return 'TARGET_NOT_IN_LOCAL_SOURCE', f'{target} is "{entry[0] if entry else None}" in the local files'
    if seen.get(name_key(name), target) != target:
        return 'ONE_NAME_WITH_SEVERAL_TARGETS', 'another reviewed row has a different target'
    if name_key(name) in seen:
        return 'DUPLICATE_CANDIDATE', 'the name was already reviewed'
    if (len(matches), len({c['medication_id'] for c in matches})) != (int(candidate['components']), int(candidate['products'])):
        return 'CATALOG_CHANGED_SINCE_REVIEW', f"{len(matches)} components now, {candidate['components']} reviewed"
    ours, theirs = cations(name), cations(label)
    if ours != theirs and not (not theirs and candidate['rule'] in SALT_RULES | {'tên đã có ánh xạ ở component khác', 'gấp chính tả + đảo "acid"'}) \
            and not (theirs < ours and candidate['rule'] == 'bỏ tên muối ở cả hai phía'):
        return 'CATION_DIFFERS', f'{sorted(ours)} is not {sorted(theirs)}'
    if re.search(r';|\+(?!\s*avicel)', name) and not re.search(r'\([^)]*(?:;|\+)[^)]*\)', name):
        return 'SEVERAL_INGREDIENTS_IN_ONE_NAME', name
    return None


def approval_record(directory, supplement, quarantined, flagged, review):
    directory = Path(directory)
    return {
        'schema': 'ddinter-mapping-approval.v1', 'recorded_on': RECORDED_ON, 'approval_status': APPROVED,
        'basis': 'Project owner confirmed that qualified experts reviewed and approved all 5,675 existing DDInter '
                 'mappings and all 661 mapping candidates of the review set', **REVIEWER,
        'files': {SOURCE: {'sha256': sha256((directory / SOURCE).read_bytes()), 'records': 5675},
                  REVIEW: {'sha256': sha256((directory / REVIEW).read_bytes()), 'records': len(review)},
                  SUPPLEMENT: {'sha256': sha256(supplement), 'records': supplement.count(b'\n') - 1}},
        'reconciliation': f'{SOURCE} keeps its historical columns status, accepted=false, operative=false and '
                          'unresolved_reason. They record how the rows were retrieved, before review, and are '
                          'provenance only. This record is the current approval of every row of that exact file.',
        'quarantine': {'file': QUARANTINE, 'not_activated': len(quarantined), 'active_but_flagged': len(flagged),
                       'reasons': dict(sorted(Counter(r['state'] + ':' + r['reason'] for r in quarantined + flagged).items()))},
        'scope': 'Which DDInter entry an ingredient is. Interactions, severities and coverage come from DDInter only.'}


def generate(directory=DATASETS, ddinter=DDINTER):
    header, rows, quarantined, flagged = expand(directory, ddinter)
    supplement = write_csv(rows, header)
    record = approval_record(directory, supplement, quarantined, flagged, read_csv(Path(directory) / REVIEW))
    return {SUPPLEMENT: supplement, QUARANTINE: write_csv(quarantined + flagged, QUARANTINE_COLUMNS),
            APPROVAL: (json.dumps(record, ensure_ascii=False, indent=1) + '\n').encode('utf-8')}


def quarantine_rows(directory, record):
    """The held and flagged rows, after checking that the list is the reviewed one and agrees with the approval."""
    data = (Path(directory) / QUARANTINE).read_bytes()
    if sha256(data) != QUARANTINE_SHA256:
        raise ValueError('File differs from its pinned hash: ' + QUARANTINE)
    rows = list(csv.DictReader(io.StringIO(data.decode('utf-8'), newline='')))
    states, reasons = Counter(r['state'] for r in rows), Counter(r['state'] + ':' + r['reason'] for r in rows)
    expected = record['quarantine']
    if states != {'QUARANTINED': expected['not_activated'], 'ACTIVE_FLAGGED': expected['active_but_flagged']} \
            or reasons != expected['reasons']:
        raise ValueError('The quarantine list disagrees with the approval record')
    return rows


def load(directory=DATASETS):
    """(rows, supplement bytes, approval record, approval sha256) after checking the files against the approval."""
    directory = Path(directory)
    raw = (directory / APPROVAL).read_bytes()
    record = json.loads(raw)
    if record['approval_status'] != APPROVED or any(record.get(k) != v for k, v in REVIEWER.items()):
        raise ValueError('Unexpected DDInter approval record; reviewer details must not be fabricated')
    for name, expected in record['files'].items():
        data = (directory / name).read_bytes()
        if sha256(data) != expected['sha256']:
            raise ValueError('File differs from its approval record: ' + name)
        if name == SUPPLEMENT:
            supplement = data
    rows = list(csv.DictReader(io.StringIO(supplement.decode('utf-8'), newline='')))
    existing = read_csv(directory / SOURCE)
    if len(rows) != record['files'][SUPPLEMENT]['records'] or list(rows[0]) != list(existing[0]):
        raise ValueError('Unexpected DDInter supplement shape')
    known = {r['component_id'] for r in existing}
    added = [r['component_id'] for r in rows]
    if len(set(added)) != len(added) or known & set(added) or {r['id'] for r in rows} & {r['id'] for r in existing}:
        raise ValueError('An ingredient would have more than one DDInter mapping')
    listed = quarantine_rows(directory, record)
    held = {r['component_id'] for r in listed if r['state'] == 'QUARANTINED'}
    if held & (known | set(added)):
        raise ValueError('A quarantined ingredient is active')
    return rows, supplement, record, sha256(raw)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--write', action='store_true')
    parser.add_argument('--verify', action='store_true')
    args = parser.parse_args(argv)
    if args.write:
        for name, data in generate().items():
            (DATASETS / name).write_bytes(data)
    rows, _, record, _ = load()
    if DDINTER.is_dir():
        for name, data in generate().items():
            if (DATASETS / name).read_bytes() != data:
                raise SystemExit('Not reproducible from the review and the DDInter files: ' + name)
    print(json.dumps({'supplement_rows': len(rows), 'targets': len({r['candidate_target_identifier'] for r in rows}),
                      'quarantine': record['quarantine']}, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
