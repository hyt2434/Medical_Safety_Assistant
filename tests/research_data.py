"""Research datasets that are not in git (PA4 defect B001; scripts/provision-data.ps1).

Tests that read them are skipped, with the reason, when the data is not installed.
Set MSA_REQUIRE_RESEARCH_DATA=1 (scripts/test-unit.ps1 -ResearchData) to make a
missing dataset fail instead, e.g. on a machine that is expected to have it.
"""
import os
import unittest

import pytest

from shared.paths import PROJECT_ROOT

# Full official DDInter collection and its SQLite index (module 2 terminology, module 3).
DDINTER = PROJECT_ROOT / 'data/DDInter/official.manifest.json'
# Bounded ten-row DDInter sample with its provenance (module 3 engine tests).
DDINTER_SAMPLE = PROJECT_ROOT / 'data/reference/provenance/module2_api_quicktest/ingredient_ddinter_poc/evidence/csv_first10_inspection.json'

# Curated product facts of the module 2/3 regression tests.
CURATED_FACTS = (PROJECT_ROOT / 'data/reference/provenance/real_medication_e2e/runs/integration_fix_20261013_001'
                 / 'curated_product_facts.json')


def missing(path):
    """The skip reason when path is absent and absence is allowed, else None."""
    if path.exists() or os.environ.get('MSA_REQUIRE_RESEARCH_DATA') == '1':
        return None
    return f'research dataset not installed: {path.relative_to(PROJECT_ROOT).as_posix()} (scripts/provision-data.ps1)'


def require(path):
    """For unittest setUpClass/setUp: skip the class when the dataset is absent."""
    reason = missing(path)
    if reason:
        raise unittest.SkipTest(reason)


def needs(path):
    """Decorator for pytest test functions that read the dataset."""
    reason = missing(path)
    return pytest.mark.skipif(reason is not None, reason=reason or '')
