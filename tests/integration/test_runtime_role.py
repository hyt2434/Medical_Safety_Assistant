"""db/setup_system.py on real PostgreSQL: the API role is restricted and row security applies (SEC-1).

Requires UNIFIED_POSTGRES_TEST_DSN (administrator, marked loopback test database that
tests/integration/test_unified_system.py has already installed).
"""
import os
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
import pytest

from tests.db_cleanup import isolated_core_owner


def test_setup_creates_a_restricted_role_that_only_sees_its_own_rows():
    dsn = os.environ.get('UNIFIED_POSTGRES_TEST_DSN')
    if not dsn:
        pytest.skip('UNIFIED_POSTGRES_TEST_DSN is required')
    options = conninfo_to_dict(dsn)
    assert options.get('host') in ('localhost', '127.0.0.1', '::1')
    from db.manage import TEST_MARKER
    from db.setup_system import install_runtime_role
    from shared.db import DomainRepository
    name = 'msa_test_' + uuid4().hex[:12]
    with psycopg.connect(dsn, autocommit=True) as admin:
        assert admin.execute("SELECT shobj_description(oid,'pg_database') FROM pg_database WHERE datname=current_database()").fetchone()[0] == TEST_MARKER
        build = admin.execute("SELECT dataset_build FROM msa_ref.medications LIMIT 1").fetchone()[0]
        try:
            role, report = install_runtime_role(admin, dsn, build, name=name)
            assert report['status'] == 'created' and report['rls_tables_checked'] > 0
            again, report = install_runtime_role(admin, dsn, build, name=name, password=role.app_password)
            assert report['status'] == 'existing'
            with pytest.raises(RuntimeError, match='already exists'):
                install_runtime_role(admin, dsn, build, name=name)
            with isolated_core_owner(admin) as mine, isolated_core_owner(admin) as other:
                with psycopg.connect(again.conninfo('app'), autocommit=True) as app:
                    # The query has no user filter on purpose: only row security limits what it returns.
                    everything = 'SELECT user_id FROM msa.medication_cabinet_items WHERE user_id = ANY(%s)'
                    both = ([mine, other],)
                    DomainRepository(app, authenticated_actor=other).add_cabinet_item('Synthetic medicine')
                    assert DomainRepository(app, authenticated_actor=mine)._all(everything, both) == []
                    assert len(DomainRepository(app, authenticated_actor=other)._all(everything, both)) == 1
                    # The administrator bypasses row security, which is why the API must not use it.
                    assert len(DomainRepository(admin, authenticated_actor=mine)._all(everything, both)) == 1
                    with pytest.raises(psycopg.Error):
                        DomainRepository(app, authenticated_actor=mine)._insert(
                            'msa.medication_cabinet_items', user_id=other, medication_name_raw='Synthetic')
                    with pytest.raises(psycopg.errors.InsufficientPrivilege):
                        app.execute('CREATE TABLE public.not_allowed(id int)')
        finally:
            if admin.execute('SELECT 1 FROM pg_roles WHERE rolname=%s', (name,)).fetchone():
                admin.execute(sql.SQL('DROP OWNED BY {}').format(sql.Identifier(name)))
                admin.execute(sql.SQL('DROP ROLE {}').format(sql.Identifier(name)))
