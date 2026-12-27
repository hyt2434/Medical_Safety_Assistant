"""G8.6 B1 on real PostgreSQL: a medicine that could not be read is stored, survives a new connection and blocks confirmation.

Opt-in, exclusively on the separate marked NLP test database (same guard as test_chat_retry_v4).
"""
from uuid import uuid4

import psycopg
import pytest

from module1_intake.nlp.interfaces.application import ApplicationService, ConfirmationRequest, ManualInputRequest, TurnRequest
from module1_intake.nlp.models import Intent, Medication, Understanding
from module1_intake.nlp.understanding.providers import MockProvider
from shared.db import CoreRepository
from tests.db_cleanup import isolated_core_owner
from tests.integration.test_chat_retry_v4 import dsn  # noqa: F401 (guarded fixture)

TEXT = 'Tôi đang uống Alphaxon 10mg viên nén; Betamon 5mg viên nén'
# The model quotes the second medicine correctly but gives it a name the user did not write.
OUTPUT = Understanding(medications=[
    Medication(name_raw='Alphaxon', strength_raw='10mg', dosage_form_raw='viên nén', evidence_text='Tôi đang uống Alphaxon 10mg viên nén'),
    Medication(name_raw='Zetacol', strength_raw='5mg', dosage_form_raw='viên nén', evidence_text='Betamon 5mg viên nén')]).model_dump_json()


def turn(reply, text):
    return TurnRequest(workflow_id=reply.workflow_id, revision=reply.revision, request_key=uuid4(), text=text)


def versions(db, owner):
    return db.execute('SELECT count(*), count(confirmed_at) FROM msa.medication_entry_versions WHERE user_id=%s', (owner,)).fetchone()


def confirm(app, reply):
    return app.confirm(ConfirmationRequest(workflow_id=reply.workflow_id, revision=reply.revision, request_key=uuid4(),
                                           explicit_confirmation=True))


def by_hand(app, reply, product):
    return app.save_manual(ManualInputRequest(workflow_id=reply.workflow_id, revision=reply.revision,
        source_medication_id=product[0], medication=Medication(name_raw=product[1], strength_raw='5mg',
        dosage_form_raw='viên nén', evidence_text=product[1])))


@pytest.mark.parametrize('settle', ['skip', 'same medicine by hand'])
def test_an_unread_medicine_is_kept_until_the_user_settles_it(dsn, settle):  # noqa: F811
    with psycopg.connect(dsn, autocommit=True) as db, isolated_core_owner(db) as owner:
        rows = db.execute('''SELECT dataset_build, source_medication_id, brand_name FROM msa_ref.medications
            WHERE msa.published(dataset_build) AND brand_name ~ '^[A-Z][a-z]{5,11}$' ORDER BY source_medication_id LIMIT 60''').fetchall()
        if not rows:
            pytest.skip('No published reference build in this test database')
        build, (same, other_product) = rows[0][0], (rows[0][1:], next(r[1:] for r in rows if r[2][0] != rows[0][2][0]))
        waiting = f'{same[1]} 5mg viên nén'
        output = OUTPUT.replace('Betamon 5mg viên nén', waiting)
        first = ApplicationService(CoreRepository(db, authenticated_owner=owner), MockProvider([output]))
        start = first.start(task=Intent.ADD_MEDICATION)
        request = turn(start, TEXT.replace('Betamon 5mg viên nén', waiting))
        reply = first.send(request)
        assert [e.medication.name_raw for e in reply.entries] == ['Alphaxon']
        assert reply.state == 'CLARIFYING' and waiting in reply.assistant_message

        with psycopg.connect(dsn, autocommit=True) as other:  # A restarted server: only the database remembers.
            app = ApplicationService(CoreRepository(other, authenticated_owner=owner), MockProvider(), dataset_build=build)
            stored = lambda: app.bot.store.workflow(reply.workflow_id)['context'].get('unread_medications')
            assert stored() == [waiting] and app.send(request) == reply  # The same message again: the stored answer.
            with pytest.raises(ValueError):
                confirm(app, reply)
            # G8.8: another medicine added by hand is no answer about this one.
            added = by_hand(app, reply, other_product)
            assert added.state == 'CLARIFYING' and stored() == [waiting] and not added.action_authorized
            assert [e.medication.name_raw for e in added.entries] == ['Alphaxon', other_product[1]]
            assert waiting in added.missing_blockers[0]['question']
            with pytest.raises(ValueError):
                confirm(app, added)
            seen = app.resume(reply.workflow_id)  # A page reload.
            assert seen.state == 'CLARIFYING' and waiting in seen.missing_blockers[0]['question']
            assert versions(other, owner) == (2, 0)

            settled = app.send(turn(added, 'bỏ qua thuốc này')) if settle == 'skip' else by_hand(app, added, same)
            assert settled.state == 'AWAITING_CONFIRMATION' and len(settled.entries) == (2 if settle == 'skip' else 3)
            assert not stored() and not settled.missing_blockers
            done = confirm(app, settled)
            assert done.state == 'COMPLETED' and versions(other, owner) == (len(settled.entries),) * 2


def test_every_waiting_medicine_is_shown_after_a_reload(dsn):  # noqa: F811
    with psycopg.connect(dsn, autocommit=True) as db, isolated_core_owner(db) as owner:
        text = 'Tôi đang uống Alphaxon 10mg viên nén; Betamon 5mg viên nén; Gammarin 20mg viên nén'
        value = Understanding.model_validate_json(OUTPUT)
        value.medications.append(Medication(name_raw='Zetafen', strength_raw='20mg', dosage_form_raw='viên nén', evidence_text='Gammarin 20mg viên nén'))
        app = ApplicationService(CoreRepository(db, authenticated_owner=owner), MockProvider([value.model_dump_json()]))
        reply = app.send(turn(app.start(task=Intent.ADD_MEDICATION), text))
        questions = [b['question'] for b in app.resume(reply.workflow_id).missing_blockers]
        assert len(questions) == 2 and 'Betamon' in questions[0] and 'Gammarin 20mg viên nén' in questions[1]
