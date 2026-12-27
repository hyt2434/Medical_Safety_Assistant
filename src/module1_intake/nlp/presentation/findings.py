"""Display view of stored Module 3 findings: which medicines each one is about, in Vietnamese.

Read-only. Severity, type and evidence are shown as Module 3 stored them; nothing is assessed,
re-graded or left out here. A medicine or ingredient that cannot be resolved stays None.
"""
from . import messages_vi as M

# Order of display only. An unrated interaction comes before a minor one: unrated is not mild.
ORDER = ('CONTRAINDICATED', 'MAJOR', 'SOURCE_CONFLICT', 'MODERATE', 'DUPLICATE_INGREDIENT', 'UNKNOWN', 'MINOR')


def kind(finding):
    """The display group: the stored severity for an interaction, the finding type for everything else."""
    return finding['severity'] if finding['finding_type'] == 'DDI' else finding['finding_type']


def _rank(finding):
    group = kind(finding)
    return ORDER.index(group) if group in ORDER else len(ORDER)


def _source_names(evidence):
    names = {}
    for source in evidence.get('sources') or []:
        row = (source.get('record') or {}).get('raw_source_row') or {}
        for side in 'AB':
            if row.get(f'DDInterID_{side}') and row.get(f'Drug_{side}'):
                names[row[f'DDInterID_{side}']] = row[f'Drug_{side}']
    return names


def with_medicines(repo, findings):
    """The findings, most important first, each with medicines=[{entry_version_id, name, ingredient, source_name}].

    source_name is what DDInter calls the ingredient (e.g. Acetaminophen for Paracetamol)."""
    findings = sorted(findings, key=_rank)
    if not findings:
        return []
    links = repo._all('''SELECT l.finding_id,l.entry_version_id,v.medication_fields->>'name_raw' AS name
        FROM msa.finding_entries l JOIN msa.medication_entry_versions v ON v.id=l.entry_version_id AND v.user_id=l.user_id
        WHERE l.finding_id=ANY(%s) AND l.user_id=%s ORDER BY l.entry_version_id''', ([f['id'] for f in findings], repo.owner))
    refs = [r for f in findings for r in f['evidence'].get('component_refs') or []]
    ingredients = {str(r['id']): r['ingredient_name_raw'] for r in repo._all(
        'SELECT id,ingredient_name_raw FROM msa_ref.medication_ingredients WHERE id=ANY(%s::uuid[])',
        ([r['component_id'] for r in refs],))}
    targets = {str(r['id']): (str(r['component_id']), r['target_id']) for r in repo._all(
        'SELECT id,component_id,target_id FROM msa_ref.ddinter_mappings WHERE id=ANY(%s::uuid[])',
        ([m for f in findings for m in f['evidence'].get('mapping_ids') or []],))}
    shown = []
    for finding in findings:
        evidence = finding['evidence']
        names = {str(r['entry_version_id']): r['name'] for r in links if r['finding_id'] == finding['id']}
        source_names = _source_names(evidence)
        medicines = []
        for ref in evidence.get('component_refs') or [{'entry_version_id': entry} for entry in names]:
            component = ref.get('component_id')
            mapped = [targets[m][1] for m in evidence.get('mapping_ids') or [] if targets.get(m, (None,))[0] == component]
            medicines.append({'entry_version_id': ref['entry_version_id'], 'name': names.get(ref['entry_version_id']),
                              'ingredient': ingredients.get(component),
                              'source_name': next((source_names[t] for t in mapped if t in source_names), None)})
        shown.append({**finding, 'medicines': medicines})
    return shown


def _medicine(medicine):
    name = medicine['name'] or M.FINDING_MEDICINE_UNKNOWN
    ingredient = medicine['ingredient'] or medicine['source_name']
    return f'{name} ({ingredient})' if ingredient and ingredient.lower() != name.lower() else name


def finding_text(finding):
    """One readable line. The stored English explanation stays in the structured data."""
    medicines = M.FINDING_JOIN.join(_medicine(m) for m in finding['medicines']) or M.FINDING_MEDICINE_UNKNOWN
    if finding['finding_type'] == 'UNRESOLVED':
        return M.FINDING_UNRESOLVED.format(medicines=medicines)
    template = {'DDI': M.FINDING, 'DUPLICATE_INGREDIENT': M.FINDING_DUPLICATE,
                'SOURCE_CONFLICT': M.FINDING_CONFLICT}.get(finding['finding_type'], M.FINDING_OTHER)
    return template.format(medicines=medicines, severity=M.SEVERITY.get(finding['severity'], M.SEVERITY['UNKNOWN']))
