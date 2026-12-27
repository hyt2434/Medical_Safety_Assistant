"""Personal account (UC-20) and account administration (UC-15).

Every change revalidates the session, and for administrators the permission, inside its write transaction.
"""
import secrets
from datetime import timedelta
from uuid import uuid4

import psycopg
from sqlalchemy import delete, func, select

from shared.auth.db import initialize, transaction
from shared.auth.models import AuthSession, Role, User, UserRole
from shared.auth.passwords import hash_password, verify_password
from shared.auth.rbac import permissions_for
from shared.auth.sessions import (SESSION_HOURS, audit, grant_is_active, now, open_roles, public_account, resolve_session,
                                  token_hash)
from shared.auth.settings import core_database_dsn

PASSWORD_MIN, PASSWORD_MAX = 10, 128
_ALPHABET = 'abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789'  # No look-alike characters.


class AccountError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def password_problem(password, email):
    """Why a new password is refused, or None."""
    if not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
        return f'Mật khẩu cần từ {PASSWORD_MIN} đến {PASSWORD_MAX} ký tự'
    if not any(c.isalpha() for c in password) or not any(c.isdigit() for c in password):
        return 'Mật khẩu cần có cả chữ và số'
    if email.split('@')[0].lower() in password.lower():
        return 'Mật khẩu không được chứa tên email của bạn'
    return None


def temporary_password():
    while True:
        value = ''.join(secrets.choice(_ALPHABET) for _ in range(14))
        if any(c.isdigit() for c in value) and any(c.isalpha() for c in value):
            return value


def _signed_in(db, token):
    resolved = resolve_session(db, token)
    if not resolved:
        raise AccountError(401, 'UNAUTHORIZED', 'Phiên đăng nhập hết hạn')
    return resolved


def update_name(token, full_name):
    initialize()
    with transaction() as db:
        session, user, roles = _signed_in(db, token)
        if user.full_name != full_name:
            user.full_name = full_name
            audit(db, user.user_id, 'account.updated', target=user.user_id)
        return public_account(user, roles, session.active_context, db)


def change_password(token, current, new):
    """Store the new password, end every session of the account and return (account, replacement token)."""
    initialize()
    denied = None
    with transaction() as db:
        session, user, roles = _signed_in(db, token)
        if not verify_password(current, user.password_hash):
            # Returned after the commit, so the failed attempt stays in the audit log.
            audit(db, user.user_id, 'account.password_denied', target=user.user_id, success=False)
            denied = AccountError(422, 'WRONG_PASSWORD', 'Mật khẩu hiện tại không đúng')
        else:
            problem = 'Mật khẩu mới phải khác mật khẩu hiện tại' if new == current else password_problem(new, user.email)
            if problem:
                raise AccountError(422, 'WEAK_PASSWORD', problem)
            context, replacement = session.active_context, secrets.token_urlsafe(32)
            user.password_hash = hash_password(new)
            db.expunge(session)
            db.execute(delete(AuthSession).where(AuthSession.user_id == user.user_id))
            db.add(AuthSession(token_hash=token_hash(replacement), user_id=user.user_id,
                               expires_at=(now() + timedelta(hours=SESSION_HOURS)).isoformat(), active_context=context))
            audit(db, user.user_id, 'account.password_changed', target=user.user_id)
            return public_account(user, roles, context, db), replacement
    raise denied


def _administrator(db, token):
    # The lock that also serializes role grants, so two administrators cannot lock each other at once.
    if db.bind.dialect.name == 'postgresql':
        db.connection().exec_driver_sql('SELECT pg_advisory_xact_lock(74031822)')
    session, actor, _ = _signed_in(db, token)
    if 'admin.accounts' not in permissions_for([session.active_context] if session.active_context else [], db):
        raise AccountError(403, 'FORBIDDEN', 'Không có quyền quản lý tài khoản')
    return actor


def _target(db, user_id):
    user = db.get(User, str(user_id))
    if user is None:
        raise AccountError(404, 'NOT_FOUND', 'Không tìm thấy tài khoản')
    return user


def _link_core(identity):
    """Create the Core identity first: a failure then leaves no account that cannot use its own data."""
    dsn = core_database_dsn()
    if not dsn:
        return
    try:
        with psycopg.connect(dsn, connect_timeout=5) as core:
            core.execute('INSERT INTO identity.users(id) VALUES (%s) ON CONFLICT(id) DO NOTHING', (identity,))
    except psycopg.Error:
        raise AccountError(503, 'UNAVAILABLE', 'Chưa tạo được tài khoản vì cơ sở dữ liệu không phản hồi. Vui lòng thử lại.') from None


def create_account(token, *, email, full_name, role_code):
    """Return (account id, temporary password). The password is not stored in readable form."""
    initialize()
    password, identity = temporary_password(), str(uuid4())
    with transaction() as db:
        actor = _administrator(db, token)
        if db.scalar(select(User.user_id).where(func.lower(User.email) == email)):
            raise AccountError(409, 'EMAIL_TAKEN', 'Email này đã có tài khoản')
        role = db.scalar(select(Role).where(Role.role_code == role_code))
        _link_core(identity)
        db.add(User(user_id=identity, email=email, password_hash=hash_password(password), full_name=full_name, account_status='active'))
        db.flush()
        db.add(UserRole(user_id=identity, role_id=role.role_id, granted_at=now()))
        audit(db, actor.user_id, 'account.created', target=identity)
        audit(db, actor.user_id, 'role.grant', 'user_role', f'{identity}:{role_code}')
    return identity, password


def set_locked(token, user_id, locked):
    initialize()
    with transaction() as db:
        actor, user = _administrator(db, token), _target(db, user_id)
        if locked and user.user_id == actor.user_id:
            raise AccountError(409, 'OWN_ACCOUNT', 'Bạn không thể khóa tài khoản của chính mình')
        if locked and 'admin' in open_roles(user.user_id, db):
            grants = db.scalars(select(UserRole).join(Role).join(User, User.user_id == UserRole.user_id).where(
                Role.role_code == 'admin', User.account_status == 'active', UserRole.user_id != user.user_id,
                UserRole.expires_at.is_(None)))
            if not any(grant_is_active(grant, now()) for grant in grants):
                raise AccountError(409, 'LAST_ADMIN', 'Cần còn ít nhất một quản trị viên không có thời hạn')
        status = 'locked' if locked else 'active'
        if user.account_status != status:
            user.account_status = status
            if locked:
                db.execute(delete(AuthSession).where(AuthSession.user_id == user.user_id))
            audit(db, actor.user_id, 'account.locked' if locked else 'account.unlocked', target=user.user_id)


def reset_password(token, user_id):
    """Replace a forgotten password with a temporary one and end the account's sessions."""
    initialize()
    password = temporary_password()
    with transaction() as db:
        actor, user = _administrator(db, token), _target(db, user_id)
        if user.user_id == actor.user_id:
            raise AccountError(409, 'OWN_ACCOUNT', 'Hãy đổi mật khẩu của bạn ở trang Tài khoản')
        user.password_hash = hash_password(password)
        db.execute(delete(AuthSession).where(AuthSession.user_id == user.user_id))
        audit(db, actor.user_id, 'account.password_reset', target=user.user_id)
    return password
