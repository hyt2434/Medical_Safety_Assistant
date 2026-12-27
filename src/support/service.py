"""Technical support tickets: reporting (UC-16) and handling (UC-17)."""
from shared.auth.directory import account_names, active_role_accounts
from shared.db.errors import DomainConflict

METADATA = 'id,subject,status,created_at,updated_at,requester_user_id,assigned_support_user_id'
STAFF_STATUSES = ('IN_PROGRESS', 'AWAITING_USER', 'RESOLVED')


class SupportService:
    def __init__(self, repo):
        self.repo = repo

    def report(self, subject, description):
        r = self.repo
        with r.domain_transaction():
            ticket = r._insert('msa.support_tickets', requester_user_id=r.owner, subject=subject)
            r._insert('msa.support_messages', ticket_id=ticket['id'], author_user_id=r.owner, content=description)
        return self._views([ticket])[0]

    def mine(self):
        return self._list('requester_user_id=%s', (self.repo.owner,))

    def queue(self):
        """Tickets assigned to the signed-in support member."""
        return self._list('assigned_support_user_id=%s', (self.repo.owner,))

    def all(self):
        """Ticket metadata for assignment; the conversation stays with the requester and the assignee."""
        return {'tickets': self._list('true'), 'staff': self._staff()}

    def detail(self, ticket_id):
        r = self.repo
        with r.domain_transaction():
            ticket, staff = self._participant(ticket_id)
            rows = r._all('SELECT id,author_user_id,content,created_at FROM msa.support_messages WHERE ticket_id=%s ORDER BY created_at,id', (ticket_id,))
        names = account_names([row['author_user_id'] for row in rows])
        return {**self._views([ticket])[0], 'role': 'STAFF' if staff else 'REQUESTER', 'messages': [
            {'id': row['id'], 'author': names.get(str(row['author_user_id'])), 'mine': row['author_user_id'] == r.owner,
             'content': row['content'], 'created_at': row['created_at']} for row in rows]}

    def reply(self, ticket_id, text, status=None):
        r = self.repo
        with r.domain_transaction():
            ticket, staff = self._participant(ticket_id, lock=True)
            if ticket['status'] == 'CLOSED':
                raise DomainConflict('Closed ticket accepts no message')
            if staff:
                target = status or 'IN_PROGRESS'
                if target not in STAFF_STATUSES:
                    raise DomainConflict('Support cannot set this status')
            elif status:
                raise DomainConflict('Only support sets the status with a reply')
            else:  # An answer, or a report that the fix did not help, returns the ticket to the queue.
                target = 'IN_PROGRESS' if ticket['status'] in ('AWAITING_USER', 'RESOLVED') else ticket['status']
            r._insert('msa.support_messages', ticket_id=ticket_id, author_user_id=r.owner, content=text)
            r._one('UPDATE msa.support_tickets SET status=%s WHERE id=%s RETURNING id', (target, ticket_id))
        return self.detail(ticket_id)

    def close(self, ticket_id):
        r = self.repo
        with r.domain_transaction():
            ticket, staff = self._participant(ticket_id, lock=True)
            if staff:
                raise PermissionError('Only the requester closes a ticket')
            if ticket['status'] != 'CLOSED':
                r._one("UPDATE msa.support_tickets SET status='CLOSED' WHERE id=%s RETURNING id", (ticket_id,))
        return self.detail(ticket_id)

    def assign(self, ticket_id, staff_id):
        r = self.repo
        if not any(str(person['id']) == str(staff_id) for person in self._staff(staff_id)):
            raise DomainConflict('Choose an active support member')
        with r.domain_transaction():
            ticket = r._one(f'SELECT {METADATA} FROM msa.support_tickets WHERE id=%s FOR UPDATE', (ticket_id,))
            if ticket is None:
                raise PermissionError('Ticket access denied')
            if ticket['status'] == 'CLOSED':
                raise DomainConflict('Closed ticket cannot be assigned')
            if ticket['requester_user_id'] == staff_id:
                raise DomainConflict('Choose a support member other than the requester')
            if ticket['assigned_support_user_id'] != staff_id:
                ticket = r._one(f'UPDATE msa.support_tickets SET assigned_support_user_id=%s WHERE id=%s RETURNING {METADATA}', (staff_id, ticket_id))
        return self._views([ticket])[0]

    def _staff(self, user_id=None):
        r = self.repo
        people = active_role_accounts('technical_support', user_id)
        with r.domain_transaction():
            linked = {str(row['id']) for row in r._all('SELECT id FROM identity.users WHERE id::text=ANY(%s)', ([str(uid) for uid, _ in people],))}
        return [{'id': uid, 'full_name': name} for uid, name in people if str(uid) in linked]

    def _participant(self, ticket_id, *, lock=False):
        """The ticket and whether the signed-in account handles it (otherwise it reported it)."""
        r = self.repo
        ticket = r._one(f'SELECT {METADATA} FROM msa.support_tickets WHERE id=%s' + (' FOR UPDATE' if lock else ''), (ticket_id,))
        if ticket and ticket['requester_user_id'] == r.owner:
            return ticket, False
        if ticket and ticket['assigned_support_user_id'] == r.owner and 'operations.queue' in r.permissions:
            return ticket, True
        raise PermissionError('Ticket access denied')

    def _list(self, condition, params=()):
        r = self.repo
        with r.domain_transaction():
            rows = r._all(f'SELECT {METADATA} FROM msa.support_tickets WHERE {condition} ORDER BY updated_at DESC,id', params)
        return self._views(rows)

    @staticmethod
    def _views(rows):
        names = account_names([row[key] for row in rows for key in ('requester_user_id', 'assigned_support_user_id') if row[key]])
        return [{**{key: row[key] for key in ('id', 'subject', 'status', 'created_at', 'updated_at')},
                 'code': 'SUP-' + str(row['id'])[:8].upper(), 'requester': names.get(str(row['requester_user_id'])),
                 'assignee_id': row['assigned_support_user_id'],
                 'assignee': names.get(str(row['assigned_support_user_id']))} for row in rows]
