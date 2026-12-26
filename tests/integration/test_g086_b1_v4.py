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


@pytest.mark.parametrize('settle', ['skip', 'manual'])
def test_an_unread_medicine_is_kept_until_the_user_settles_it(dsn, settle):  # noqa: F811
    with psycopg.connect(dsn, autocommit=True) as db, isolated_core_owner(db) as owner:
        build = product = brand = None
        if settle == 'manual':
            row = db.execute('''SELECT dataset_build, source_medication_id, brand_name FROM msa_ref.medications m
                WHERE msa.published(dataset_build) AND coalesce(brand_name, '') <> '' ORDER BY source_medication_id LIMIT 1''').fetchone()
            if row is None:
                pytest.skip('No published reference build in this test database')
            build, product, brand = row
        first = ApplicationService(CoreRepository(db, authenticated_owner=owner), MockProvider([OUTPUT]))
        start = first.start(task=Intent.ADD_MEDICATION)
        request = turn(start, TEXT)
        reply = first.send(request)
        assert [e.medication.name_raw for e in reply.entries] == ['Alphaxon']
        assert reply.state == 'CLARIFYING' and 'Betamon 5mg viên nén' in reply.assistant_message

        with psycopg.connect(dsn, autocommit=True) as other:  # A restarted server: only the database remembers.
            app = ApplicationService(CoreRepository(other, authenticated_owner=owner), MockProvider(), dataset_build=build)
            assert app.bot.store.workflow(reply.workflow_id)['context']['unread_medications'] == ['Betamon 5mg viên nén']
            assert app.send(request) == reply  # The same message again returns the stored answer.
            with pytest.raises(ValueError):
                app.confirm(ConfirmationRequest(workflow_id=reply.workflow_id, revision=reply.revision, request_key=uuid4(),
                                                explicit_confirmation=True))
            assert versions(other, owner) == (1, 0)
            if settle == 'skip':
                settled = app.send(turn(reply, 'bỏ qua thuốc này'))
            else:
                settled = app.save_manual(ManualInputRequest(workflow_id=reply.workflow_id, revision=reply.revision,
                    source_medication_id=product, medication=Medication(name_raw=brand, strength_raw='5mg',
                    dosage_form_raw='viên nén', evidence_text=brand)))
            assert settled.state == 'AWAITING_CONFIRMATION' and len(settled.entries) == (1 if settle == 'skip' else 2)
            assert 'unread_medications' not in {k for k, v in app.bot.store.workflow(reply.workflow_id)['context'].items() if v}
            done = app.confirm(ConfirmationRequest(workflow_id=settled.workflow_id, revision=settled.revision, request_key=uuid4(),
                                                   explicit_confirmation=True))
            assert done.state == 'COMPLETED' and versions(other, owner) == (len(settled.entries),) * 2
