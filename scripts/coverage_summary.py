"""Summarize statement, function (method) and branch coverage of every report (PA5 c.3).

Reads the reports that the test commands write under artifacts/coverage/:
  backend/coverage.json               coverage.py JSON (pytest --cov)
  backend-database/coverage.json      coverage.py JSON of the tests on PostgreSQL (scripts/test_database.py)
  backend-combined/coverage.json      both of the above together
  backend-system/coverage.json        coverage.py JSON of the API during system tests
  frontend-unit/coverage-summary.json vitest + V8 (npm run test:unit)
  frontend-system/coverage-summary.json  Playwright + istanbul + nyc
Missing reports are listed as "not run". Writes summary.json and summary.md next to them.

coverage.py reports statements and branches but no function percentage. Its JSON
report lists every function with its own statements; a function counts as covered
when at least one of its statements ran (the same rule istanbul uses for frontend
functions). Module-level code (the "" entry) is not a function.

    python scripts/coverage_summary.py
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COVERAGE = ROOT / 'artifacts' / 'coverage'


def ratio(covered, total):
    return {'covered': covered, 'total': total, 'pct': round(100 * covered / total, 1) if total else None}


def python_report(path):
    data = json.loads(path.read_text(encoding='utf-8'))
    totals = data['totals']
    functions = [summary for record in data['files'].values()
                 for name, summary in record.get('functions', {}).items() if name]
    if not functions and data['files']:
        raise SystemExit(f'{path} has no per-function data; coverage.py 7.18 or newer is required (requirements.txt).')
    counted = [f['summary'] for f in functions if f['summary']['num_statements']]
    return {'statements': ratio(totals['covered_lines'], totals['num_statements']),
            'functions': ratio(sum(1 for s in counted if s['covered_lines']), len(counted)),
            'branches': ratio(totals.get('covered_branches', 0), totals.get('num_branches', 0)),
            'files': len(data['files'])}


def istanbul_report(path):
    data = json.loads(path.read_text(encoding='utf-8'))
    total = data['total']
    return {key: ratio(total[key]['covered'], total[key]['total']) for key in ('statements', 'functions', 'branches')} | {
        'files': len(data) - 1}


REPORTS = [
    ('Backend unit (pytest)', COVERAGE / 'backend' / 'coverage.json', python_report),
    ('Backend tests on PostgreSQL', COVERAGE / 'backend-database' / 'coverage.json', python_report),
    ('Backend unit + PostgreSQL', COVERAGE / 'backend-combined' / 'coverage.json', python_report),
    ('Backend under system tests', COVERAGE / 'backend-system' / 'coverage.json', python_report),
    ('Frontend unit (vitest)', COVERAGE / 'frontend-unit' / 'coverage-summary.json', istanbul_report),
    ('Frontend system (Playwright)', COVERAGE / 'frontend-system' / 'coverage-summary.json', istanbul_report),
]


def cell(value):
    return 'n/a' if value['pct'] is None else f"{value['pct']}% ({value['covered']}/{value['total']})"


def main():
    results = {}
    for name, path, read in REPORTS:
        results[name] = read(path) if path.exists() else None
    lines = ['| Report | Statement | Function | Branch |', '|---|---|---|---|']
    for name, value in results.items():
        lines.append(f'| {name} | not run | not run | not run |' if value is None else
                     f"| {name} | {cell(value['statements'])} | {cell(value['functions'])} | {cell(value['branches'])} |")
    table = '\n'.join(lines)
    COVERAGE.mkdir(parents=True, exist_ok=True)
    (COVERAGE / 'summary.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
    (COVERAGE / 'summary.md').write_text(table + '\n', encoding='utf-8')
    print(table)


if __name__ == '__main__':
    main()
