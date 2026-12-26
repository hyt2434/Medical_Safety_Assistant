"""G8.6D: read-only lookup tables over the products of one published Core build.

Building them takes seconds and tens of megabytes; one lookup takes under a millisecond. A build is immutable and
named by the hash of its content, so one ProductIndex per (database, build) is shared by every request of the
process. It holds published product rows only: no repository, connection, owner, session, query or user choice.
Those stay in the per-request CoreMedicationReference, which must copy whatever it returns.
"""
from collections import defaultdict
import hashlib
import json
from types import MappingProxyType

from shared.resource_cache import ImmutableCache

from .compatible import ingredient_key, ingredient_names
from .text import (brand_key, comparable_strength, normalized_form, ocr_name_key, registration, split_name_strength,
                   strength_signature)

INDEX_VERSION = 'product-index.v3'  # Part of the shared key: change it with the way the tables are built.
UNUSED_COLUMNS = frozenset({'indications', 'priorities'})  # Large JSON columns no product lookup reads.


def definition(row):
    return row['product_details'].get('source_identity_definition') or {}


def _frozen(table, kind=tuple):
    return MappingProxyType({k: kind(v) for k, v in table.items()})


class ProductIndex:
    __slots__ = ('products', 'names', 'registrations', 'strengths', 'forms', 'deletions', 'ocr_names',
                 'source_strengths', 'bases', 'generics', 'ingredients')

    def __init__(self, rows):
        names, registrations, strengths, bases, generics = (defaultdict(list) for _ in range(5))
        forms, deletions, ocr_names, source_strengths = defaultdict(set), defaultdict(set), defaultdict(set), {}
        known = set()
        products = tuple({k: v for k, v in row.items() if k not in UNUSED_COLUMNS} for row in rows)
        for row in products:
            identity, stated = str(row['id']), definition(row)
            name = brand_key(row['brand_name'])
            names[name].append(row)
            base, numbers = split_name_strength(name, stated.get('strength') or '')
            if base:
                bases[base].append((row, frozenset(numbers)))  # G8.2: name without its strength number.
            ingredients = frozenset(map(ingredient_key, ingredient_names(stated.get('ingredients'))))
            known |= ingredients
            if ingredients and len(ingredients) == row['component_count']:
                generics[ingredients].append(row)  # G8.6B: products of exactly these ingredients, for review only.
            token = registration(row['product_details'].get('registration_token'))
            if token is not None:
                registrations[token].append(row)
            original = strength_signature(stated.get('strength'))
            signature = comparable_strength(original, stated.get('ingredients'), row['component_count'])
            source_strengths[identity] = signature
            if signature[0] != 'raw':
                strengths[signature].append(row)
                if original != signature:
                    strengths[original].append(row)
            if row.get('dosage_form'):
                forms[normalized_form(row['dosage_form'])].add(identity)
        for name in names:
            if 4 <= len(name) <= 120:
                ocr_names[ocr_name_key(name)].add(name)
                for i in range(len(name)):
                    deletions[name[:i] + name[i + 1:]].add(name)
        self.products = products
        self.names, self.registrations, self.strengths, self.bases, self.generics = map(
            _frozen, (names, registrations, strengths, bases, generics))
        self.forms, self.deletions, self.ocr_names = (_frozen(t, frozenset) for t in (forms, deletions, ocr_names))
        self.source_strengths = MappingProxyType(source_strengths)
        self.ingredients = frozenset(k for k in known if len(k) >= 4)  # Every ingredient name of the build (G8.6).


def read_products(repo, build):
    return repo._all('SELECT * FROM msa_ref.medications WHERE dataset_build=%s ORDER BY id', (build,))


_SHARED = ImmutableCache(maxsize=2)  # The active build, and the previous one while a switch completes.


def shared_index(repo, build, build_metadata):
    """The process-wide index of ``build``, or None when the repository is not a real database connection.

    The caller has just checked, on its own connection, that the build is published. The key names the database
    and the recorded build entry (which holds the file hashes), so another database, another build or a changed
    build entry never meets an older index. No credentials enter the key.
    """
    info = getattr(getattr(repo, 'db', None), 'info', None)
    try:
        database = (info.host, info.port, info.dbname)
    except AttributeError:
        return None  # In-memory repositories (tests, tools) index their own rows.
    entry = hashlib.sha256(json.dumps(build_metadata, sort_keys=True, default=str).encode('utf-8')).hexdigest()

    def load():
        rows = read_products(repo, build)
        if not rows:
            raise ValueError('The published reference build has no products')
        return ProductIndex(rows)
    return _SHARED.get((INDEX_VERSION, *database, build, entry), load)


def shared_builds():
    """How many indexes this process has built (monitoring and tests)."""
    return _SHARED.builds


def clear_shared():
    _SHARED.clear()
