"""Functional coverage: features tested by passing system tests / all features (PA5 c.3).

The features are in tests/system/features.toml. Each Playwright test names the features it
tests with tags (@UC-03 @F-03.1). This script reads the JSON result of a run and writes
artifacts/coverage/functional.json and functional.md with the scenario-to-feature matrix.

    python scripts/functional_coverage.py [playwright.json ...]

The default is every playwright*.json in artifacts/test-results. A feature is covered when at least one
of its scenarios passed. Skipped scenarios do not count, and failed ones are listed.
@real-api marks scenarios that use the real API without simulated responses.
"""
from collections import Counter
import json
from pathlib import Path
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]
FEATURES = ROOT / 'tests' / 'system' / 'features.toml'
OUTPUT = ROOT / 'artifacts' / 'coverage'


def features():
    data = tomllib.loads(FEATURES.read_text(encoding='utf-8'))
    status = data.pop('status')
    return status, {uc: {'name': item['name'], 'flows': {f'F-{uc[3:]}.{n}': flow for n, flow in enumerate(item['flows'])}}
                    for uc, item in data.items()}


def scenarios(report):
    """Every test of a Playwright JSON report with its tags and its final result."""
    def walk(suite, titles):
        for spec in suite.get('specs', []):
            states = {test['status'] for test in spec['tests']}
            result = 'failed' if 'unexpected' in states else 'skipped' if states <= {'skipped'} else 'passed'
            yield {'file': spec['file'].replace('\\', '/'), 'title': ' > '.join([*titles, spec['title']]),
                   'tags': [tag.lstrip('@') for tag in spec['tags']], 'result': result}
        for child in suite.get('suites', []):
            yield from walk(child, [*titles, child['title']])
    for suite in report['suites']:
        yield from walk(suite, [])


def tag_problems(model, found):
    """A wrong tag would change the percentage without anybody noticing."""
    known = {flow: uc for uc, item in model.items() for flow in item['flows']}
    problems = []
    for test in found:
        ucs = {t for t in test['tags'] if t.startswith('UC-')}
        flows = {t for t in test['tags'] if t.startswith('F-')}
        name = f'{test["file"]}: {test["title"]}'
        if not ucs and 'UI' not in test['tags']:
            problems.append(f'{name}: has no @UC tag (@UI is for checks of the whole interface)')
        problems += [f'{name}: unknown tag @{tag}' for tag in sorted((ucs - set(model)) | (flows - set(known)))]
        problems += [f'{name}: @{flow} needs @{known[flow]}' for flow in sorted(flows & set(known)) if known[flow] not in ucs]
    return problems


def measure(model, found):
    rows = []
    for uc, item in model.items():
        for flow, name in item['flows'].items():
            tests = [t for t in found if flow in t['tags']]
            count = Counter(t['result'] for t in tests)
            real = any(t['result'] == 'passed' and 'real-api' in t['tags'] for t in tests)
            rows.append({'uc': uc, 'feature': flow, 'name': name, 'covered': bool(count['passed']), 'real_api': real,
                         'passed': count['passed'], 'failed': count['failed'], 'skipped': count['skipped'],
                         'scenarios': [f'{t["file"]}: {t["title"]} ({t["result"]})' for t in tests]})
    return rows


def share(part, whole):
    return f'{100 * part / whole:.1f}% ({part}/{whole})'


def markdown(status, model, found, rows):
    results = Counter(t['result'] for t in found)
    lines = ['# Functional coverage', '', f'Feature list: {status}', '',
             f'- Features covered: {share(sum(r["covered"] for r in rows), len(rows))}',
             f'- Covered with the real API: {share(sum(r["real_api"] for r in rows), len(rows))}',
             f'- Scenarios: {results["passed"]} passed, {results["failed"]} failed, {results["skipped"]} skipped', '',
             '| Use case | Features covered | Scenarios passed | Failed | Skipped |', '|---|---|---|---|---|']
    for uc, item in model.items():
        own = [r for r in rows if r['uc'] == uc]
        count = Counter(t['result'] for t in found if uc in t['tags'])
        lines.append(f'| {uc} {item["name"]} | {sum(r["covered"] for r in own)}/{len(own)} | {count["passed"]} | {count["failed"]} | {count["skipped"]} |')
    lines += ['', '| Feature | Name | Covered | Real API | Scenarios |', '|---|---|---|---|---|']
    for r in rows:
        tests = '<br>'.join(s.replace('|', '\\|') for s in r['scenarios']) or 'none'
        lines.append(f'| {r["feature"]} | {r["name"]} | {"yes" if r["covered"] else "no"} | {"yes" if r["real_api"] else "no"} | {tests} |')
    return '\n'.join(lines) + '\n'


def main(paths):
    status, model = features()
    paths = paths or sorted((ROOT / 'artifacts' / 'test-results').glob('playwright*.json'))
    if not paths:
        raise SystemExit('No Playwright results. Run scripts/test-system.ps1 first.')
    found = [test for path in paths for test in scenarios(json.loads(Path(path).read_text(encoding='utf-8')))]
    if problems := tag_problems(model, found):
        raise SystemExit('Wrong tags in the system tests:\n- ' + '\n- '.join(problems))
    rows = measure(model, found)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    text = markdown(status, model, found, rows)
    (OUTPUT / 'functional.md').write_text(text, encoding='utf-8')
    (OUTPUT / 'functional.json').write_text(json.dumps({'status': status, 'features': rows, 'scenarios': found}, ensure_ascii=False, indent=2), encoding='utf-8')
    print(text.split('\n| Feature |')[0])
    print('Not covered: ' + (', '.join(f'{r["feature"]} {r["name"]}' for r in rows if not r['covered']) or 'none'))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main(sys.argv[1:])
