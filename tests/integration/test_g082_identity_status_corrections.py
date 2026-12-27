"""G8.2 through real Core persistence: published catalog, official DDInter, scripted extraction.

Runs only on the marked isolated database (MODULE2_TEST_DSN). Reference data is read, never written.
"""
from uuid import uuid4

import pytest

from module1_intake.nlp.interfaces.application import (
    ApplicationService, ConfirmationRequest, EntryEditRequest, TurnRequest, WorkflowActionRequest)
from module1_intake.nlp.models import Intent, Medication, Understanding
from module1_intake.nlp.understanding.providers import MockProvider
from tests.integration.test_module1_sources_real_e2e import case, ddinter, postgres_repo
from tests.integration.test_module3_real_e2e import findings

VASCAM = Medication(name_raw='Vascam', strength_raw='5mg', dosage_form_raw='viên nén',
                    evidence_text='Vascam 5mg, viên nén')
IBU = Medication(name_raw='Ibu Hera', strength_raw='400mg', dosage_form_raw='viên nén bao phim',
                 evidence_text='Ibu Hera 400mg, viên nén bao phim')


def service(case, *outputs):
    repo, build, _, dataset = case
    return ApplicationService(repo, MockProvider([o.model_dump_json() for o in outputs]), dataset_build=build,
                              dataset=dataset, data_context='SYNTHETIC_TEST')


def say(app, current, text):
    return app.send(TurnRequest(workflow_id=current.workflow_id, revision=current.revision, text=text))


def confirm(app, current):
    assert current.state == 'AWAITING_CONFIRMATION', current.assistant_message
    current = app.confirm(ConfirmationRequest(workflow_id=current.workflow_id, revision=current.revision,
                                              request_key=uuid4(), explicit_confirmation=True))
    assert current.state == 'COMPLETED'
    return current


def assess(app, current):
    return app.execute(WorkflowActionRequest(workflow_id=current.workflow_id, revision=current.revision,
                                             request_key=uuid4(), action='ASSESS', explicit_request=True))


def ddi(repo, current):
    if current.assessment_id is None:   # fewer than two medicines to compare: nothing was assessed or stored
        assert not repo._all('SELECT id FROM msa.safety_findings WHERE user_id=%s', (repo.owner,))
        return []
    return [f for f in findings(repo, repo._owned('safety_assessments', current.assessment_id)) if f['finding_type'] == 'DDI']


def two_medicines(case, *more):
    app = service(case, Understanding(medications=[VASCAM, IBU]), *more)
    current = app.start(task=Intent.ADD_MEDICATION)
    current = say(app, current, 'Vascam 5mg, viên nén; Ibu Hera 400mg, viên nén bao phim')
    for _ in range(4):
        if current.state == 'AWAITING_CONFIRMATION':
            break
        current = say(app, current, 'không rõ')
    return app, current


def entry(current, name):
    return next(e for e in current.entries if e.medication.name_raw.startswith(name))


def test_offered_product_is_assessed_only_after_choice_and_new_confirmation(case):
    repo, build, _, dataset = case
    app, current = two_medicines(case)
    current = assess(app, confirm(app, current))
    vascam, ibu = current.identification_results
    assert vascam['core_match_status'] == 'SELECTED'
    assert ibu['core_match_status'] == 'AMBIGUOUS' and not ibu['ready_for_identifier_handoff']
    assert ddi(repo, current) == [], 'an unchosen product must never produce or hide a finding'

    offered = [c for c in ibu['candidates'] if c['product']['brand_name'] == 'Ibu Hera 400']
    assert offered and all('Ibu Hera' in c['product']['brand_name'] for c in ibu['candidates'])
    choice = offered[0]
    # The browser's sequence: reopen the confirmed list, save the chosen product, confirm again.
    current = app.revise(current.workflow_id, expected_revision=current.revision)
    old = entry(current, 'Ibu Hera')
    current = app.edit_entry(EntryEditRequest(workflow_id=current.workflow_id, revision=current.revision,
        entry_version_id=old.entry_version_id, source_medication_id=choice['source_medication_id'], dataset_build=build,
        medication=old.medication.model_copy(update={'name_raw': choice['product']['brand_name'],
                                                     'dosage_form_raw': choice['product']['dosage_form']})))
    assert current.state != 'COMPLETED' and not entry(current, 'Ibu Hera 400').confirmed
    with pytest.raises(ValueError, match='confirmation'):
        assess(app, current)
    current = assess(app, confirm(app, current))
    chosen = next(i for i in current.identification_results if i['original_medication']['name_raw'] == 'Ibu Hera 400')
    assert chosen['core_match_status'] == 'SELECTED'
    assert chosen['identified_candidate']['source_medication_id'] == choice['source_medication_id']
    found = ddi(repo, current)
    targets = [set(i['verified_ddinter_ids']) for i in current.identification_results]
    pair, = [(a, b) for a in targets[0] for b in targets[1]]
    source = dataset.lookup(*pair)
    assert source['original_level'] == 'Moderate'
    assert [f['source_severity'] for f in found] == ['Moderate']
    assert any(set(s['target_ids']) == set(pair) for s in found[0]['evidence']['sources'])


def test_stopped_then_resumed_medicine_survives_reload_and_controls_assessment(case):
    repo, build, _, dataset = case
    app, current = two_medicines(case)
    before = entry(current, 'Vascam').medication
    current = say(app, current, 'Tôi đã ngừng thuốc 2')
    assert entry(current, 'Ibu Hera').medication.negation_raw and entry(current, 'Vascam').medication == before
    reloaded = service(case)
    assert reloaded.resume(current.workflow_id).entries == current.entries
    stopped = assess(reloaded, confirm(reloaded, current))
    assert len(stopped.entries) == 2, 'the stopped medicine stays on the list'
    assert len(stopped.identification_results) == 1 and ddi(repo, stopped) == []

    again = reloaded.revise(stopped.workflow_id, expected_revision=stopped.revision)
    assert entry(again, 'Ibu Hera').medication.negation_raw, 'the stopped status is kept when the list is reopened'
    again = say(reloaded, again, 'Tôi đã uống lại thuốc 2')
    assert entry(again, 'Ibu Hera').medication.negation_raw is None
    assert entry(again, 'Ibu Hera').medication.strength_raw == '400mg'
    assert again.state != 'COMPLETED' and not entry(again, 'Ibu Hera').confirmed
    assert service(case).resume(again.workflow_id).entries == again.entries
    resumed = assess(reloaded, confirm(reloaded, again))
    assert len(resumed.identification_results) == 2, 'a resumed medicine reaches identification again'


def test_corrections_are_persisted_without_inference_and_invalid_ones_change_nothing(case):
    app, current = two_medicines(case)   # no further scripted output: any extra inference call would fail
    ibu = entry(current, 'Ibu Hera').medication
    current = say(app, current, 'Sửa thuốc 1 thành 10mg')
    assert entry(current, 'Vascam').medication.strength_raw == '10mg' and entry(current, 'Ibu Hera').medication == ibu
    current = say(app, current, 'Đổi hàm lượng thuốc thứ hai thành 200mg')
    saved = [e.medication for e in current.entries]
    assert [m.strength_raw for m in saved] == ['10mg', '200mg']
    assert service(case).resume(current.workflow_id).entries == current.entries
    for text in ('Sửa thuốc 5 thành 10mg', 'Sửa hàm lượng thuốc 1 thành 0mg', 'Tăng thuốc 1 lên 20mg'):
        current = say(app, current, text)
        assert [e.medication for e in current.entries] == saved and not any(e.confirmed for e in current.entries), text
    current = service(case).resume(current.workflow_id)
    assert [e.medication for e in current.entries] == saved
