"""Personal medicine cabinet (UC-19): the boxes a patient keeps at home.

An item is an inventory record. It never becomes a confirmed medication entry, an
assessment input or a reminder.
"""
from datetime import datetime, timedelta
import os
from zoneinfo import ZoneInfo

from shared.db.errors import DomainConflict

EXPIRING_DAYS = 30
SELECT = '''SELECT c.id,c.medication_name_raw,c.expires_on,c.use_status,c.product_id,
    m.brand_name AS product_name,m.manufacturer
    FROM msa.medication_cabinet_items c
    LEFT JOIN msa_ref.medications m ON m.id=c.product_id AND m.dataset_build=c.reference_build
    WHERE c.user_id=%s AND c.removed_at IS NULL'''


def local_today():
    return datetime.now(ZoneInfo('Asia/Ho_Chi_Minh')).date()


def expiry_status(expires_on, today):
    """A box can be used through its expiry date."""
    if expires_on is None:
        return 'UNKNOWN'
    if expires_on < today:
        return 'EXPIRED'
    return 'EXPIRING' if expires_on <= today + timedelta(days=EXPIRING_DAYS) else 'VALID'


class CabinetService:
    def __init__(self, repo):
        self.repo = repo

    def list(self):
        with self.repo.domain_transaction():
            rows = self.repo._all(SELECT + ' ORDER BY c.expires_on NULLS LAST,c.medication_name_raw,c.id', (self.repo.owner,))
        today = local_today()
        return {'items': [self._view(row, today) for row in rows]}

    def add(self, name, product_id=None, expires_on=None, use_status='UNKNOWN'):
        with self.repo.domain_transaction():
            build = self._build(product_id) if product_id else None
            row = self.repo.add_cabinet_item(name, product_id=product_id, reference_build=build,
                                             expires_on=expires_on, use_status=use_status)
            return self._read(row['id'])

    def update(self, item_id, name, product_id=None, expires_on=None, use_status='UNKNOWN'):
        with self.repo.domain_transaction():
            current = self._active(item_id)
            # An unchanged link keeps the catalog build it was made with.
            build = (current['reference_build'] if product_id == current['product_id']
                     else self._build(product_id) if product_id else None)
            self.repo._one('''UPDATE msa.medication_cabinet_items SET medication_name_raw=%s,product_id=%s,
                reference_build=%s,expires_on=%s,use_status=%s WHERE id=%s AND user_id=%s RETURNING id''',
                (name, product_id, build, expires_on, use_status, item_id, self.repo.owner))
            return self._read(item_id)

    def remove(self, item_id):
        with self.repo.domain_transaction():
            self._active(item_id)
            self.repo._one('''UPDATE msa.medication_cabinet_items SET removed_at=now()
                WHERE id=%s AND user_id=%s RETURNING id''', (item_id, self.repo.owner))

    def _active(self, item_id):
        row = self.repo._owned('medication_cabinet_items', item_id, lock=True)
        if row['removed_at'] is not None:
            raise DomainConflict('The cabinet item was already removed')
        return row

    def _read(self, item_id):
        return self._view(self.repo._one(SELECT + ' AND c.id=%s', (self.repo.owner, item_id)), local_today())

    def _build(self, product_id):
        build = os.environ.get('CORE_REFERENCE_BUILD')
        if not build or not self.repo._one('SELECT id FROM msa_ref.medications WHERE id=%s AND dataset_build=%s',
                                           (product_id, build)):
            raise DomainConflict('The product is not in the active catalog')
        return build

    @staticmethod
    def _view(row, today):
        return {**{key: row[key] for key in ('id', 'expires_on', 'use_status', 'product_id', 'product_name', 'manufacturer')},
                'name': row['medication_name_raw'], 'expiry_status': expiry_status(row['expires_on'], today)}
