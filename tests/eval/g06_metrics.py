"""G6 model-comparison statistics (dev screening): paired tests, bootstrap CIs and the acceptance matrix.

numpy only (no scipy). Every comparison is paired by case id: the same dev case, the same code, the
same prompts; only the model (and its documented configuration) differs.

Classification rules (protocol section 7, tests/eval/g06_protocol.md):
  absolute hard requirement  -> PASS / FAIL on the observed dev value (CI reported, not used);
  relative non-inferiority   -> PASS when the CI bound on the paired difference stays inside the
                                tolerance, FAIL when the whole CI lies outside it, otherwise INCONCLUSIVE;
  benefit (speed / memory)   -> PASS when the CI bound clears the target, FAIL when the whole CI
                                misses it, otherwise INCONCLUSIVE.
Dev results are screening only: a PASS here is not equivalence and not a G6.3 decision.
"""
from __future__ import annotations

import math
from typing import Callable, Iterable, Sequence

import numpy as np

from tests.eval import g02_metrics as base

PASS, FAIL, INCONCLUSIVE = 'PASS', 'FAIL', 'INCONCLUSIVE'
DEFAULT_RESAMPLES = 4000
SEED = 20261223


def wilson(k: int, n: int, z: float = 1.959964) -> tuple[float | None, float | None]:
    """Wilson score interval for a proportion k/n."""
    if not n:
        return None, None
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4)


def _normal_sf(z: float) -> float:
    return 0.5 * math.erfc(z / math.sqrt(2))


def wilcoxon(differences: Iterable[float]) -> dict:
    """Two-sided Wilcoxon signed-rank test; zero differences dropped (Wilcox).

    Exact distribution for n <= 25 without ties, otherwise the normal approximation with tie and
    continuity correction.
    """
    d = np.asarray([x for x in differences if x != 0], dtype=float)
    n = len(d)
    if n == 0:
        return {'n_nonzero': 0, 'w_plus': 0.0, 'p_value': 1.0, 'method': 'all differences zero'}
    absd = np.abs(d)
    order = absd.argsort(kind='mergesort')
    ranks = np.empty(n)
    sorted_abs = absd[order]
    i = 0
    tie_term = 0.0
    while i < n:
        j = i
        while j + 1 < n and sorted_abs[j + 1] == sorted_abs[i]:
            j += 1
        ranks[order[i:j + 1]] = (i + j + 2) / 2
        t = j - i + 1
        tie_term += t ** 3 - t
        i = j + 1
    w_plus = float(ranks[d > 0].sum())
    total = n * (n + 1) / 2
    if n <= 25 and tie_term == 0:
        # Exact null distribution of W+ by dynamic programming over integer ranks 1..n.
        counts = np.zeros(int(total) + 1)
        counts[0] = 1
        for r in range(1, n + 1):
            counts[r:] = counts[r:] + counts[:-r].copy()
        probs = counts / counts.sum()
        w = int(round(w_plus))
        lower = probs[:w + 1].sum()
        upper = probs[w:].sum()
        return {'n_nonzero': n, 'w_plus': w_plus, 'p_value': round(float(min(1.0, 2 * min(lower, upper))), 6),
                'method': 'exact'}
    mean = total / 2
    var = n * (n + 1) * (2 * n + 1) / 24 - tie_term / 48
    if var <= 0:
        return {'n_nonzero': n, 'w_plus': w_plus, 'p_value': 1.0, 'method': 'degenerate'}
    z = (abs(w_plus - mean) - 0.5) / math.sqrt(var)
    return {'n_nonzero': n, 'w_plus': w_plus, 'z': round(z, 4),
            'p_value': round(min(1.0, 2 * _normal_sf(max(z, 0.0))), 6), 'method': 'normal (tie + continuity corrected)'}


def hodges_lehmann(differences: Sequence[float]) -> float | None:
    """Median of Walsh averages: the shift estimate that accompanies the signed-rank test."""
    d = np.asarray(differences, dtype=float)
    if not len(d):
        return None
    walsh = (d[:, None] + d[None, :]) / 2
    return float(np.median(walsh[np.triu_indices(len(d))]))


def bootstrap(statistic: Callable[[np.ndarray], float], n: int, *, resamples: int = DEFAULT_RESAMPLES,
              seed: int = SEED, level: float = 0.95) -> tuple[float | None, float | None]:
    """Percentile bootstrap CI of statistic(indices) over n paired units (cases resampled together)."""
    if n == 0:
        return None, None
    rng = np.random.default_rng(seed)
    values = []
    for _ in range(resamples):
        value = statistic(rng.integers(0, n, n))
        if value is not None and not (isinstance(value, float) and math.isnan(value)):
            values.append(value)
    if not values:
        return None, None
    alpha = (1 - level) / 2
    return float(np.quantile(values, alpha)), float(np.quantile(values, 1 - alpha))


def _percentile(values: np.ndarray, q: float) -> float:
    # Same nearest-rank definition as g02_metrics.percentile, so CIs match the reported point values.
    return float(base.percentile(list(values), q))


def paired_latency(base_s: dict[str, float], cand_s: dict[str, float], *, resamples: int = DEFAULT_RESAMPLES) -> dict:
    """Paired comparison of per-case latency (seconds). Ratios are candidate / baseline.

    median_reduction = 1 - median(cand)/median(base); p95_change = p95(cand)/p95(base) - 1.
    """
    keys = sorted(set(base_s) & set(cand_s))
    a = np.asarray([base_s[k] for k in keys], dtype=float)
    b = np.asarray([cand_s[k] for k in keys], dtype=float)
    n = len(keys)
    if n == 0:
        return {'n_pairs': 0}

    def reduction(idx):
        return 1 - _percentile(b[idx], .5) / _percentile(a[idx], .5)

    def p95_change(idx):
        return _percentile(b[idx], .95) / _percentile(a[idx], .95) - 1

    diffs = b - a
    lo, hi = bootstrap(reduction, n, resamples=resamples)
    plo, phi = bootstrap(p95_change, n, resamples=resamples, seed=SEED + 1)
    return {'n_pairs': n,
            'base_median_s': round(_percentile(a, .5), 3), 'cand_median_s': round(_percentile(b, .5), 3),
            'base_p95_s': round(_percentile(a, .95), 3), 'cand_p95_s': round(_percentile(b, .95), 3),
            'median_reduction': round(reduction(np.arange(n)), 4), 'median_reduction_ci95': _round_pair(lo, hi),
            'p95_change': round(p95_change(np.arange(n)), 4), 'p95_change_ci95': _round_pair(plo, phi),
            'hodges_lehmann_shift_s': _round(hodges_lehmann(diffs)),
            'median_per_case_ratio': round(float(np.median(b / a)), 4) if np.all(a > 0) else None,
            'faster_cases': int((diffs < 0).sum()), 'slower_cases': int((diffs > 0).sum()),
            'wilcoxon': wilcoxon(diffs)}


def _round(value, digits=4):
    return None if value is None else round(value, digits)


def _round_pair(lo, hi, digits=4):
    return [_round(lo, digits), _round(hi, digits)]


def paired_extraction(base_cases: dict[str, dict], cand_cases: dict[str, dict], *, field: str | None = None,
                      relaxed: bool = True, resamples: int = 2000) -> dict:
    """Difference (candidate - baseline) of micro span F1, or one field's F1, with a case bootstrap CI.

    *_cases: case id -> {'predicted': [...], 'expected': [...]} (g02_metrics format).
    """
    keys = sorted(set(base_cases) & set(cand_cases))
    mode = 'relaxed' if relaxed else 'strict'
    # Per-case tp/fp/fn once; the bootstrap only re-sums them.
    def counts(cases):
        rows = []
        for k in keys:
            c = base.field_counts(cases[k]['predicted'], cases[k]['expected'], relaxed)
            names = [field] if field else base.FIELDS
            rows.append([sum(c[f]['tp'] for f in names), sum(c[f]['fp'] for f in names), sum(c[f]['fn'] for f in names)])
        return np.asarray(rows, dtype=float).reshape(len(keys), 3)

    a, b = counts(base_cases), counts(cand_cases)

    def f1(rows):
        tp, fp, fn = rows.sum(axis=0)
        return 2 * tp / (2 * tp + fp + fn) if (2 * tp + fp + fn) else float('nan')

    def diff(idx):
        return f1(b[idx]) - f1(a[idx])

    lo, hi = bootstrap(diff, len(keys), resamples=resamples)
    return {'n_cases': len(keys), 'mode': mode, 'field': field or 'micro_spans', 'base_f1': _round(f1(a)),
            'cand_f1': _round(f1(b)), 'diff': _round(diff(np.arange(len(keys)))), 'diff_ci95': _round_pair(lo, hi),
            'cases_changed': int(sum(1 for i in range(len(keys)) if not np.array_equal(a[i], b[i])))}


def paired_proportion(base_ok: dict[str, bool], cand_ok: dict[str, bool], *, resamples: int = 2000) -> dict:
    """Paired difference of a per-unit success rate (candidate - baseline), bootstrap CI, discordant pairs."""
    keys = sorted(set(base_ok) & set(cand_ok))
    a = np.asarray([bool(base_ok[k]) for k in keys], dtype=float)
    b = np.asarray([bool(cand_ok[k]) for k in keys], dtype=float)
    n = len(keys)
    if not n:
        return {'n': 0}
    lo, hi = bootstrap(lambda idx: float(b[idx].mean() - a[idx].mean()), n, resamples=resamples)
    return {'n': n, 'base_rate': _round(float(a.mean())), 'cand_rate': _round(float(b.mean())),
            'diff': _round(float(b.mean() - a.mean())), 'diff_ci95': _round_pair(lo, hi),
            'only_base_ok': int(((a == 1) & (b == 0)).sum()), 'only_cand_ok': int(((a == 0) & (b == 1)).sum())}


def classify_absolute(observed: float | None, *, minimum: float | None = None, maximum: float | None = None) -> str:
    """Hard requirement on an observed dev value (e.g. emergency recall == 1.0, unsupported == 0)."""
    if observed is None:
        return INCONCLUSIVE
    if minimum is not None and observed < minimum:
        return FAIL
    if maximum is not None and observed > maximum:
        return FAIL
    return PASS


def classify_noninferiority(diff: float | None, ci: Sequence[float | None], tolerance: float) -> str:
    """diff = candidate - baseline (higher is better); allowed drop = tolerance (positive number)."""
    if diff is None or ci is None or ci[0] is None:
        return INCONCLUSIVE
    lo, hi = ci
    if lo >= -tolerance:
        return PASS
    if hi < -tolerance:
        return FAIL
    return INCONCLUSIVE


def classify_benefit(value: float | None, ci: Sequence[float | None], target: float) -> str:
    """value (higher is better, e.g. latency reduction 0.15 = 15 %) must reach target."""
    if value is None or ci is None or ci[0] is None:
        return INCONCLUSIVE
    lo, hi = ci
    if lo >= target:
        return PASS
    if hi < target:
        return FAIL
    return INCONCLUSIVE


def classify_ceiling(value: float | None, ci: Sequence[float | None], ceiling: float) -> str:
    """value (lower is better, e.g. p95 change 0.10 = +10 %) must stay at or below ceiling."""
    if value is None or ci is None or ci[1] is None:
        return INCONCLUSIVE
    lo, hi = ci
    if hi <= ceiling:
        return PASS
    if lo > ceiling:
        return FAIL
    return INCONCLUSIVE


def overall(statuses: Iterable[str]) -> str:
    statuses = list(statuses)
    if FAIL in statuses:
        return FAIL
    if INCONCLUSIVE in statuses:
        return INCONCLUSIVE
    return PASS


def paired_statistic(base_items: dict, cand_items: dict, statistic: Callable[[list], float | None], *,
                     resamples: int = 2000) -> dict:
    """Generic paired difference statistic(cand subset) - statistic(base subset) with a case bootstrap CI.

    *_items: case id -> the per-case unit the statistic consumes (e.g. (expected, predicted) route rows).
    """
    keys = sorted(set(base_items) & set(cand_items))
    a = [base_items[k] for k in keys]
    b = [cand_items[k] for k in keys]

    def value(items, idx):
        return statistic([items[i] for i in idx])

    def diff(idx):
        x, y = value(a, idx), value(b, idx)
        return None if x is None or y is None else y - x

    everything = np.arange(len(keys))
    lo, hi = bootstrap(diff, len(keys), resamples=resamples)
    return {'n': len(keys), 'base': _round(value(a, everything)), 'cand': _round(value(b, everything)),
            'diff': _round(diff(everything)), 'diff_ci95': _round_pair(lo, hi)}


def unpaired_reduction(base_values: Sequence[float], cand_values: Sequence[float], *,
                       resamples: int = DEFAULT_RESAMPLES) -> dict:
    """1 - median(cand)/median(base) for independent repetitions (cold starts), bootstrap CI."""
    a, b = np.asarray(base_values, dtype=float), np.asarray(cand_values, dtype=float)
    if not len(a) or not len(b):
        return {'n': [len(a), len(b)]}
    rng = np.random.default_rng(SEED + 2)
    values = [1 - np.median(b[rng.integers(0, len(b), len(b))]) / np.median(a[rng.integers(0, len(a), len(a))])
              for _ in range(resamples)]
    return {'n': [len(a), len(b)], 'base_median': _round(float(np.median(a)), 3), 'cand_median': _round(float(np.median(b)), 3),
            'reduction': _round(float(1 - np.median(b) / np.median(a))),
            'reduction_ci95': _round_pair(float(np.quantile(values, .025)), float(np.quantile(values, .975)))}
