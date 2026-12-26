"""G8.6A: deterministic crash boundaries. Never uses a live DB or model."""
from copy import deepcopy
from uuid import uuid4

import pytest

from module1_intake.nlp.interfaces.application import (
    ApplicationService, ConfirmationRequest, TurnRequest, WorkflowActionRequest,
)
from module1_intake.nlp.integration.persistence import TurnConflict
from module1_intake.nlp.models import Intent
from module1_intake.nlp.understanding.providers import MockProvider
from tests.unit.test_nlp import FakeCore
from tests.unit.test_nlp_module2_flow import confirmed_service

TEXT = 'Tôi đang uống Panadol 500 mg dạng viên nén, ngày 2 lần mỗi lần 1 viên'
SECOND = 'Tôi đang uống Beta 250 mg dạng viên nén'


def turn(review, text=TEXT, key=None):
    return TurnRequest(workflow_id=review.workflow_id, revision=review.revision,
                       request_key=key or uuid4(), text=text)


def setup():
    core = FakeCore()
    app = ApplicationService(core, MockProvider())
    return core, app, app.start(task=Intent.ADD_MEDICATION)


def cut(monkeypatch, repo, operation):
    original = getattr(repo, operation)

    def interrupted(*args, **kwargs):
        result = original(*args, **kwargs)
        if operation != 'append_message' or args[1] == 'ASSISTANT':
            raise ConnectionError('injected after ' + operation)
        return result

    monkeypatch.setattr(repo, operation, interrupted)


def messages(repo, role):
    return [r for r in repo.tables['conversation_messages'].values() if r['role'] == role]


@pytest.mark.parametrize('operation', ['receive_turn', 'record_input', 'record_extraction',
                                       'create_item', 'append_message', 'transition_workflow'])
def test_recover_partial_turn_without_duplicate_writes(monkeypatch, operation):
    core, app, start = setup()
    request = turn(start, TEXT + '; ' + SECOND)
    with monkeypatch.context() as patch:
        cut(patch, core, operation)
        with pytest.raises(ConnectionError):
            app.send(request)
    assert app.resume(start.workflow_id) == start
    assert len(messages(core, 'USER')) == 1
    assert not any(core.tables.get(t) for t in ('intake_inputs', 'intake_extractions', 'intake_items',
                                               'medication_entry_versions'))
    recovery = ApplicationService(core, MockProvider())
    status = recovery.details(start.workflow_id, request.request_key)
    assert status['turn']['status'] == 'pending'
    assert status['pending_message'] == {'revision': start.revision, 'text': request.text}
    result = recovery.send(request)
    assert result.state == 'AWAITING_CONFIRMATION' and result.revision == start.revision + 1
    assert [e.medication.name_raw for e in result.entries] == ['Panadol', 'Beta']
    assert len(messages(core, 'USER')) == 1
    saved = deepcopy(core.tables)
    assert recovery.send(request) == result and core.tables == saved
    assert len(saved['intake_inputs']) == len(saved['intake_extractions']) == 1
    assert next(iter(saved['intake_inputs'].values()))['message'] == messages(core, 'USER')[0]['id']
    assert len(saved['intake_items']) == len(saved['medication_entry_versions']) == 2
    assert all(not row['confirmed_at'] for row in saved['medication_entry_versions'].values())
    assert set(saved['medication_entry_versions']) == set(
        recovery.bot.store.workflow(start.workflow_id)['context']['entry_version_ids'])


def test_pending_add_blocks_confirmation_and_assessment_but_not_emergency(monkeypatch):
    core, app, start = setup()
    first = app.send(turn(start))
    add = turn(first, SECOND)
    with monkeypatch.context() as patch:
        cut(patch, core, 'receive_turn')
        with pytest.raises(ConnectionError):
            app.send(add)
    confirm = ConfirmationRequest(workflow_id=first.workflow_id, revision=first.revision,
                                  request_key=uuid4(), explicit_confirmation=True)
    assess = WorkflowActionRequest(workflow_id=first.workflow_id, revision=first.revision,
                                   request_key=uuid4(), action='ASSESS', explicit_request=True)
    for op in (lambda: app.confirm(confirm), lambda: app.send(turn(first, 'xác nhận')), lambda: app.execute(assess)):
        with pytest.raises(TurnConflict) as exc:
            op()
        assert exc.value.code == 'TURN_RECOVERY_REQUIRED'
    assert app.send(turn(first, 'Tôi đang khó thở')).next_action == 'SEEK_EMERGENCY_CARE'
    assert not core.keys and not core.tables.get('safety_assessments')
    both = app.send(add)
    assert len(both.entries) == 2
    with pytest.raises(ValueError, match='Stale'):
        app.confirm(confirm)
    confirmed = app.send(turn(both, 'xác nhận'))
    assert confirmed.state == 'COMPLETED' and len(core.keys) == 2


def test_correction_and_receipt_failures_rollback(monkeypatch):
    core, app, start = setup()
    review = app.send(turn(start))
    correction = turn(review, 'Đổi hàm lượng thuốc 1 thành 250 mg')
    for stage in ['correct_entry', 'receipt']:
        with monkeypatch.context() as patch:
            if stage == 'correct_entry':
                cut(patch, core, stage)
            else:
                original = core.append_message

                def append(*args, **kwargs):
                    row = original(*args, **kwargs)
                    if (row.get('metadata') or {}).get('turn_done'):
                        raise ConnectionError('receipt')
                    return row
                patch.setattr(core, 'append_message', append)
            with pytest.raises(ConnectionError):
                app.send(correction)
        assert len(core.tables['medication_entry_versions']) == 1
        assert app.resume(start.workflow_id).entries == review.entries
    corrected = app.send(correction)
    assert len(corrected.entries) == 1 and '250' in corrected.entries[0].medication.strength_raw
    assert len(core.tables['medication_entry_versions']) == 2


def test_conflict_legacy_foreign_owner_and_lock(monkeypatch):
    core, app, start = setup()
    req = turn(start)
    with monkeypatch.context() as patch:
        patch.setattr(core, '_one', lambda *args: {'locked': False})
        with pytest.raises(TurnConflict, match='already in progress'):
            app.send(req)
    assert not messages(core, 'USER')
    app.send(req)
    before = deepcopy(core.tables)
    with pytest.raises(TurnConflict) as err:
        app.send(turn(start, SECOND, req.request_key))
    assert err.value.code == 'TURN_KEY_CONFLICT' and before == core.tables
    with monkeypatch.context() as patch:
        patch.setattr(core, 'owner', uuid4())
        with pytest.raises(PermissionError):
            app.send(req)
    core, app, start = setup()
    old = turn(start)
    core.append_message(app.bot.store.workflow(start.workflow_id)['conversation_id'], 'USER', TEXT,
                        {'request_key': str(old.request_key)})
    with pytest.raises(TurnConflict) as err:
        app.send(old)
    assert err.value.code == 'TURN_RECOVERY_REQUIRED' and not core.tables.get('intake_items')


def test_readonly_replay_after_100_messages_and_stale_review():
    core, app, start = setup()
    review = app.send(turn(start))
    side = turn(review, 'Xin chào')
    answer = app.send(side)
    assert answer.revision == review.revision
    for _ in range(101):
        core.append_message(messages(core, 'USER')[0]['conversation_id'], 'SYSTEM', 'unrelated')
    before = deepcopy(core.tables)
    assert app.send(side) == answer and before == core.tables
    assert app.details(review.workflow_id, side.request_key)['turn']['status'] == 'completed'
    app.send(turn(review, SECOND))
    with pytest.raises(TurnConflict) as err:
        app.send(side)
    assert err.value.code == 'TURN_SUPERSEDED'


def test_revision_child_and_text_confirmation_replay():
    core, app, start = setup()
    review = app.send(turn(start))
    confirm = turn(review, 'xác nhận')
    done = app.send(confirm)
    assert app.send(confirm) == done and len(core.keys) == 1
    correction = turn(done, 'Đổi hàm lượng thuốc 1 thành 250 mg')
    child = app.send(correction)
    before = deepcopy(core.tables)
    assert child.workflow_id != done.workflow_id
    assert app.send(correction) == child and before == core.tables
    assert app.details(done.workflow_id, correction.request_key)['turn']['workflow_id'] == str(child.workflow_id)


def test_action_interrupted_after_independent_work_reuses_input_and_key(monkeypatch):
    core, app, confirmed = confirmed_service()
    req = turn(confirmed, 'Nhận diện các thuốc đã xác nhận')
    with monkeypatch.context() as patch:
        cut(patch, core, 'append_message')
        with pytest.raises(ConnectionError):
            app.send(req)
    action_input = messages(core, 'USER')[-1]
    key = action_input['metadata']['action_request_key']
    answer = app.send(req)
    assert answer.executed_action == 'IDENTIFY'
    assert app.send(req) == answer
    changed = ApplicationService(core, MockProvider(), dataset_build='changed')
    with pytest.raises(TurnConflict) as error:
        changed.send(req)
    assert error.value.code == 'TURN_SUPERSEDED'
    assert sum((m.get('metadata') or {}).get('action_request_key') == key
               for m in messages(core, 'USER')) == 1


def test_caution_and_inference_failure_are_terminal_results_not_blank_replays():
    core, app, start = setup()
    caution = turn(start, 'Tôi đang mang thai, đang uống Panadol 500mg, dạng viên nén, mỗi sáng 1 viên')
    result = app.send(caution)
    assert app.send(caution) == result
    blocks = [b for m in messages(core, 'ASSISTANT') for b in (m.get('metadata') or {}).get('display_blocks', [])]
    assert sum(b.get('level') == 'caution' for b in blocks) == 1
    core, _, start = setup()
    provider = MockProvider([])
    app = ApplicationService(core, provider)
    request = turn(start)
    failed = app.send(request)
    calls = provider.calls
    assert failed.error_code and not failed.entries
    assert app.send(request) == failed and provider.calls == calls
    assert app.details(start.workflow_id, request.request_key)['turn']['error_code'] == failed.error_code


def test_emergency_only_is_enforced_even_if_prior_request_just_finished():
    core, app, start = setup()
    first = app.send(turn(start))
    before = deepcopy(core.tables)
    with pytest.raises(TurnConflict):
        app.send(turn(first, SECOND), emergency_only=True)
    assert core.tables == before
    request = turn(first, 'Tôi đang khó thở')
    answer = app.send(request, emergency_only=True)
    assert answer.next_action == 'SEEK_EMERGENCY_CARE'
    assert app.send(request, emergency_only=True) == answer


def test_unit_joins_only_intake_writes_and_rolls_back_on_failure():
    from contextlib import contextmanager
    from psycopg.pq import TransactionStatus
    from shared.db import CoreRepository

    events = []

    class Connection:
        autocommit = True

        def __init__(self):
            self.info = self
            self.transaction_status = TransactionStatus.IDLE

        def execute(self, query, *args):
            pass

        @contextmanager
        def transaction(self):
            events.append('begin')
            self.transaction_status = TransactionStatus.INTRANS
            try:
                yield
            except BaseException:
                events.append('rollback')
                raise
            else:
                events.append('commit')
            finally:
                self.transaction_status = TransactionStatus.IDLE

    repo = CoreRepository(Connection(), authenticated_owner=uuid4())
    repo._message = lambda *args: events.append(args[1])
    with pytest.raises(ConnectionError):
        with repo.intake_unit():
            repo.receive_turn(None, TEXT, {})
            assert events == ['begin', 'USER', 'commit']
            repo.append_message(None, 'ASSISTANT', 'review')
            repo.append_message(None, 'SYSTEM', 'receipt')
            with pytest.raises(RuntimeError, match='outer transaction'):
                with repo.transaction():
                    pytest.fail('A warning must never join an intake write')
            raise ConnectionError()
    assert events == ['begin', 'USER', 'commit', 'begin', 'ASSISTANT', 'SYSTEM', 'rollback']
    with repo.intake_unit():
        repo.append_message(None, 'ASSISTANT', 'review')
        repo.append_message(None, 'SYSTEM', 'receipt')
    assert events[-4:] == ['begin', 'ASSISTANT', 'SYSTEM', 'commit']


def test_same_key_is_scoped_to_workflow_even_when_conversation_is_shared():
    core, app, start = setup()
    first = turn(start)
    result = app.send(first)
    confirmed = app.send(turn(result, 'xác nhận'))
    revision = app.revise(confirmed.workflow_id, expected_revision=confirmed.revision)
    assert app.bot.store.workflow(revision.workflow_id)['conversation_id'] == app.bot.store.workflow(start.workflow_id)['conversation_id']
    request = turn(revision, 'Xin chào', first.request_key)
    reply = app.send(request)
    assert reply.workflow_id == revision.workflow_id
    assert app.send(request) == reply
    assert len([r for r in messages(core, 'USER') if r['metadata'].get('request_key') == str(first.request_key)]) == 2
