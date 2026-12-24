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
