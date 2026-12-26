"""UC-19 medicine cabinet: HTTP contract with real Auth, and the service over a mocked repository."""
from contextlib import nullcontext
from datetime import date, timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest

from apps.backend.api.app import app
from apps.backend.api.routes.domains import domain_repository
from patient_record import cabinet
from patient_record.cabinet import CabinetService, expiry_status
from shared.db.errors import DomainConflict
from tests.backend.test_rbac import client, login

TODAY = date(2026, 12, 27)


def row(**changes):
    return {'id': uuid4(), 'medication_name_raw': 'Paracetamol 500 mg', 'expires_on': None, 'use_status': 'CURRENT',
            'product_id': None, 'product_name': None, 'manufacturer': None, 'reference_build': None,
            'removed_at': None, **changes}


@pytest.fixture
def repo(monkeypatch):
    monkeypatch.setattr(cabinet, 'local_today', lambda: TODAY)
    monkeypatch.setenv('CORE_REFERENCE_BUILD', 'build-2')
    repo = Mock(owner=uuid4())
    repo.domain_transaction = nullcontext
    repo._one.return_value = repo._owned.return_value = repo.add_cabinet_item.return_value = row()
    repo._all.return_value = [row(expires_on=TODAY)]
    app.dependency_overrides[domain_repository] = lambda: repo
    yield repo
    app.dependency_overrides.pop(domain_repository, None)


def written(repo):
    return [c.args for c in repo._one.call_args_list if c.args[0].startswith('UPDATE')]


@pytest.mark.parametrize('days,status', [(-1, 'EXPIRED'), (0, 'EXPIRING'), (30, 'EXPIRING'), (31, 'VALID'), (None, 'UNKNOWN')])
def test_expiry_status_boundaries(days, status):
    assert expiry_status(None if days is None else TODAY + timedelta(days=days), TODAY) == status


def test_patient_lists_adds_updates_and_removes(client, repo):
    login(client)
    [item] = client.get('/api/v1/cabinet').json()['items']
    assert item['name'] == 'Paracetamol 500 mg' and item['expiry_status'] == 'EXPIRING'
    assert 'reference_build' not in item and 'removed_at' not in item
    added = client.post('/api/v1/cabinet', json={'name': '  Panadol ', 'expires_on': '2027-01-31'})
    assert added.status_code == 201, added.text
    assert repo.add_cabinet_item.call_args.args == ('Panadol',)
    assert repo.add_cabinet_item.call_args.kwargs == {'product_id': None, 'reference_build': None,
                                                      'expires_on': date(2027, 1, 31), 'use_status': 'UNKNOWN'}
    identity = uuid4()
    changed = client.put(f'/api/v1/cabinet/{identity}', json={'name': 'Panadol', 'use_status': 'DISCONTINUED'})
    assert changed.status_code == 200, changed.text
    assert client.delete(f'/api/v1/cabinet/{identity}').status_code == 204
    update, removal = written(repo)
    assert update[1] == ('Panadol', None, None, None, 'DISCONTINUED', identity, repo.owner)
    assert 'removed_at=now()' in removal[0] and removal[1] == (identity, repo.owner)


def test_link_uses_the_active_catalog_and_an_unchanged_link_keeps_its_build(repo):
    product = uuid4()
    CabinetService(repo).add('Panadol', product_id=product)
    assert repo.add_cabinet_item.call_args.kwargs['reference_build'] == 'build-2'
    repo._owned.return_value = row(product_id=product, reference_build='build-1')
    CabinetService(repo).update(uuid4(), 'Panadol', product_id=product)
    CabinetService(repo).update(uuid4(), 'Panadol', product_id=uuid4())
    assert [args[1][2] for args in written(repo)] == ['build-1', 'build-2']


@pytest.mark.parametrize('build', ['build-2', ''])
def test_unknown_product_or_missing_catalog_is_a_conflict(client, repo, monkeypatch, build):
    monkeypatch.setenv('CORE_REFERENCE_BUILD', build)
    repo._one.return_value = None
    with pytest.raises(DomainConflict, match='active catalog'):
        CabinetService(repo).add('Panadol', product_id=uuid4())
    repo.add_cabinet_item.assert_not_called()


def test_removed_item_cannot_be_changed_or_removed_again(repo):
    repo._owned.return_value = row(removed_at=TODAY)
    with pytest.raises(DomainConflict, match='already removed'):
        CabinetService(repo).update(uuid4(), 'Panadol')
    with pytest.raises(DomainConflict, match='already removed'):
        CabinetService(repo).remove(uuid4())
    assert written(repo) == []


@pytest.mark.parametrize('body', [
    {}, {'name': '   '}, {'name': 'x' * 201}, {'name': 'A', 'expires_on': '31/12/2026'},
    {'name': 'A', 'expires_on': '1999-12-31'}, {'name': 'A', 'use_status': 'EXPIRED'},
    {'name': 'A', 'product_id': 'not-an-id'}, {'name': 'A', 'user_id': str(uuid4())},
    {'name': 'A', 'reference_build': 'other'}])
def test_invalid_input_is_refused(client, repo, body):
    login(client)
    assert client.post('/api/v1/cabinet', json=body).status_code == 422
    assert client.put(f'/api/v1/cabinet/{uuid4()}', json=body).status_code == 422
    repo.add_cabinet_item.assert_not_called()


def test_only_a_signed_in_patient_has_access(client, repo):
    calls = [('GET', ''), ('POST', ''), ('PUT', f'/{uuid4()}'), ('DELETE', f'/{uuid4()}')]

    def statuses():
        return {client.request(method, '/api/v1/cabinet' + path, json={'name': 'A'} if method in ('POST', 'PUT') else None).status_code
                for method, path in calls}
    assert statuses() == {401}
    for account, password in [('an', 'An-hcp-2026'), ('ha', 'Ha-admin-2026')]:
        login(client, account, password)
        assert statuses() == {403}
    repo._owned.assert_not_called()
