"""G4: cancel-and-retry of a chat turn on real PostgreSQL (session advisory lock + request key).

Opt-in, exclusively on the separate marked NLP test database (same guard as test_nlp_v4).
A retry that races the still-running original is refused as "in progress"; a retry after the
original finished returns it without a second user message, answer or model call.
"""
import os
import re
import threading
from uuid import uuid4

import psycopg
from psycopg.conninfo import conninfo_to_dict
import pytest

from module1_intake.nlp.interfaces.application import ApplicationService, TurnRequest
from module1_intake.nlp.models import Medication, Understanding
from module1_intake.nlp.understanding.providers import MockProvider
from shared.db import CoreRepository
from tests.db_cleanup import isolated_core_owner

MARKER = 'Medication Safety Assistant Core V4 isolated test'


@pytest.fixture(scope='module')
def dsn():
    value = os.environ.get('NLP_TEST_DSN')
    if not value:
        pytest.skip('NLP_TEST_DSN not configured; isolated PostgreSQL integration only')
    options = conninfo_to_dict(value)
    if (options.get('host') not in {'localhost', '127.0.0.1', '::1'} or
            not re.fullmatch(r'msa_core_test_v4(?:nlp|system)[a-z0-9]*checks', options.get('dbname', ''))):
        pytest.fail('Refusing database: dedicated loopback NLP/system ...checks database required')
    with psycopg.connect(value, autocommit=True) as db:
        marker = db.execute("SELECT shobj_description(oid,'pg_database') FROM pg_database "
                            "WHERE datname=current_database()").fetchone()[0]
        if marker != MARKER:
            pytest.fail('Refusing unmarked database')
    return value


class BlockingProvider(MockProvider):
    """Holds the first extraction until released, like a slow model the user stopped waiting for."""
    def __init__(self, responses):
        super().__init__(responses)
        self.entered, self.release = threading.Event(), threading.Event()

    def infer(self, text, context):
        self.entered.set()
        assert self.release.wait(30)
        return super().infer(text, context)


def extraction():
    medication = Medication(name_raw='Panadol', strength_raw='500mg', evidence_text='Tôi đang uống Panadol 500mg')
    return Understanding(medications=[medication]).model_dump_json()


def counts(db, conversation):
    return db.execute("SELECT role, count(*) FROM msa.conversation_messages WHERE conversation_id=%s "
                      "GROUP BY role ORDER BY role", (conversation,)).fetchall()


def test_retry_during_and_after_a_cancelled_turn_never_duplicates_it(dsn):
    with psycopg.connect(dsn, autocommit=True) as first_db, psycopg.connect(dsn, autocommit=True) as retry_db:
        with isolated_core_owner(first_db) as owner:
            provider = BlockingProvider([extraction()])
            original = ApplicationService(CoreRepository(first_db, authenticated_owner=owner), provider)
            retry_provider = MockProvider([])  # Any model call on the retry path fails the test below.
            retry = ApplicationService(CoreRepository(retry_db, authenticated_owner=owner), retry_provider)
            start = original.start()
            conversation = original.bot.store.workflow(start.workflow_id)['conversation_id']
            turn = TurnRequest(workflow_id=start.workflow_id, revision=start.revision, request_key=uuid4(),
                               text='Tôi đang uống Panadol 500mg')
            result = {}
            worker = threading.Thread(target=lambda: result.setdefault('reply', original.send(turn)))
            worker.start()
            try:
                assert provider.entered.wait(30)
                in_flight = counts(retry_db, conversation)  # The original stored its user message already.
                # The client gave up waiting and resent: the original still holds the turn.
                with pytest.raises(ValueError, match='already in progress'):
                    retry.send(turn)
                assert counts(retry_db, conversation) == in_flight  # The refused retry wrote nothing.
            finally:
                provider.release.set()
                worker.join(30)
            stored = counts(retry_db, conversation)
            replay = retry.send(turn)  # Resent after the original finished (stale revision for the client).
            assert counts(retry_db, conversation) == stored and dict(stored)['USER'] == 1
            assert replay.revision == result['reply'].revision and retry_provider.calls == 0
            keys = retry_db.execute("SELECT metadata->>'request_key' FROM msa.conversation_messages "
                                    "WHERE conversation_id=%s AND role='USER'", (conversation,)).fetchall()
            assert keys == [(str(turn.request_key),)]


@pytest.mark.parametrize('stage', ['receive_turn', 'record_input', 'record_extraction', 'create_item',
                                   'append_message', 'transition_workflow'])
def test_g086_committed_inbox_and_atomic_recovery_on_fresh_connection(dsn, stage, monkeypatch):
    """Use a disposable client connection only. Never interrupt the database service."""
    from module1_intake.nlp.models import Intent

    with psycopg.connect(dsn, autocommit=True) as observer, isolated_core_owner(observer) as owner:
        with psycopg.connect(dsn, autocommit=True) as db:
            repo = CoreRepository(db, authenticated_owner=owner)
            app = ApplicationService(repo, MockProvider())
            start = app.start(task=Intent.ADD_MEDICATION)
            conversation = app.bot.store.workflow(start.workflow_id)['conversation_id']
            request = TurnRequest(workflow_id=start.workflow_id, revision=start.revision, request_key=uuid4(),
                text='Tôi đang uống Panadol 500 mg dạng viên nén; Tôi đang uống Beta 250 mg dạng viên nén')
            original = getattr(repo, stage)

            def stop(*args, **kwargs):
                result = original(*args, **kwargs)
                if stage != 'append_message' or args[1] == 'ASSISTANT':
                    db.close()
                    raise ConnectionError(stage)
                return result

            monkeypatch.setattr(repo, stage, stop)
            with pytest.raises((ConnectionError, psycopg.Error)):
                app.send(request)
            assert db.closed

        restored = ApplicationService(CoreRepository(observer, authenticated_owner=owner), MockProvider())
        def physical():
            return observer.execute("""SELECT count(DISTINCT i.id),count(DISTINCT e.id),
                count(DISTINCT t.id),count(DISTINCT v.id)
                FROM msa.conversation_messages m LEFT JOIN msa.intake_inputs i ON i.message_id=m.id
                LEFT JOIN msa.intake_extractions e ON e.input_id=i.id
                LEFT JOIN msa.intake_items t ON t.extraction_id=e.id
                LEFT JOIN msa.medication_entry_versions v ON v.item_id=t.id
                WHERE m.conversation_id=%s AND m.user_id=%s AND m.metadata->>'request_key'=%s""",
                (conversation, owner, str(request.request_key))).fetchone()
        assert dict(counts(observer, conversation))['USER'] == 1
        assert physical() == (0, 0, 0, 0)
        assert restored.details(start.workflow_id, request.request_key)['turn']['status'] == 'pending'
        reply = restored.send(request)
        assert reply.state == 'AWAITING_CONFIRMATION' and reply.revision == start.revision + 1
        assert [item.medication.name_raw for item in reply.entries] == ['Panadol', 'Beta']
        assert restored.send(request) == reply
        assert physical() == (1, 1, 2, 2)
        assert dict(counts(observer, conversation))['USER'] == 1
        assert restored.details(start.workflow_id, request.request_key)['turn']['status'] == 'completed'


def test_the_medicine_talked_about_is_stored_with_the_answer(dsn):
    """G9 (B026): the context is read back from the stored answer, also in a new request on a new connection."""
    from module1_intake.nlp.interfaces.application import ConfirmationRequest
    from module1_intake.nlp.models import Intent
    from module1_intake.nlp.qa_pipeline.catalog import CatalogLookup, load_index
    catalog = CatalogLookup(load_index())
    text = 'Tôi đang uống Panadol 500mg viên nén'
    medication = Medication(name_raw='Panadol', strength_raw='500mg', dosage_form_raw='viên nén', evidence_text=text)
    with psycopg.connect(dsn, autocommit=True) as db, isolated_core_owner(db) as owner:
        def app(*replies):
            return ApplicationService(CoreRepository(db, authenticated_owner=owner), MockProvider(list(replies)), catalog=catalog)

        def say(response, words, *replies):
            return app(*replies).send(TurnRequest(workflow_id=response.workflow_id, revision=response.revision, text=words))

        r = say(app().start(task=Intent.ADD_MEDICATION), text, Understanding(medications=[medication]).model_dump_json())
        assert r.state == 'AWAITING_CONFIRMATION', r.assistant_message
        r = app().confirm(ConfirmationRequest(workflow_id=r.workflow_id, revision=r.revision,
                                               request_key=uuid4(), explicit_confirmation=True))
        assert r.state == 'COMPLETED'
        assert 'Vascam' in say(r, 'Vascam là thuốc gì?').assistant_message
        r = app().resume(r.workflow_id)
        assert 'Vascam' in say(r, 'Nó dùng để làm gì?').assistant_message
        r = app().resume(r.workflow_id)
        other = say(r, 'Zorbinex dùng để làm gì?').assistant_message
        assert 'Zorbinex' in other and 'Vascam' not in other
