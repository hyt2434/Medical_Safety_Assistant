"""Testing agents (PA5 c.1): generate, run and report the unit tests of one component each.

    python tests/agents/run.py                        run every agent
    python tests/agents/run.py --runner pytest        only the backend agents (or: vitest)
    python tests/agents/run.py --agent hcp            one agent (repeat for more)
    python tests/agents/run.py --list                 agents, their files and tests
    python tests/agents/run.py --prompt hcp           print the generation prompt
    python tests/agents/run.py --generate hcp --with "<command>"
                                                      send the prompt to a coding agent, then run

An agent is a definition in definitions/<name>.toml. Every test file and every source file
belongs to exactly one agent, so running all agents runs the whole unit suite once.
Reports: artifacts/agents/index.html, and report.json + index.html for each agent.
How generated tests are reviewed: README.md in this folder.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import datetime
from fnmatch import fnmatch
import hashlib
import html
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import time
import tomllib
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUTPUT = ROOT / 'artifacts' / 'agents'
BACKEND = ROOT / 'artifacts' / 'coverage' / 'backend'  # Same place as before: read by coverage_summary.py and CI.
VITEST = ROOT / 'artifacts' / 'coverage' / 'frontend-unit' / 'coverage-summary.json'
RESULTS = ROOT / 'artifacts' / 'test-results'
TARGET = 80
KINDS = ('statements', 'functions', 'branches')
TEST_FOLDERS = ('tests/', 'db/tests/')


# --- Definitions -----------------------------------------------------------

def files(patterns, exclude=()):
    found = {p.relative_to(ROOT).as_posix() for pattern in patterns for p in ROOT.glob(pattern) if p.is_file()}
    return sorted(found - set(exclude))


def load():
    agents = {}
    for path in sorted((HERE / 'definitions').glob('*.toml')):
        agent = tomllib.loads(path.read_text(encoding='utf-8'))
        agents[path.stem] = {'note': '', 'alone': [], **agent, 'id': path.stem,
                             'sources': files(agent['sources'], agent.get('exclude', ())), 'tests': files(agent['tests']),
                             'missing': [p for p in agent['sources'] + agent['tests'] if not files([p])]}
    return agents


def ownership_problems(agents):
    """Files without an agent, or with two. Nothing may drop out of the unit run unnoticed."""
    from coverage import Coverage
    omitted = Coverage(config_file=str(ROOT / '.coveragerc')).get_option('run:omit')
    source = [f for f in files(['src/**/*.py', 'apps/backend/api/**/*.py']) if not any(fnmatch(f, pattern) for pattern in omitted)]
    tests = files(['tests/unit/**/test_*.py', 'tests/backend/**/test_*.py',
                   'apps/frontend/src/**/*.test.ts', 'apps/frontend/src/**/*.test.tsx'])
    problems = [f'{a["id"]}: nothing matches {p}' for a in agents.values() for p in a['missing']]
    for key, expected in (('sources', source), ('tests', tests)):
        for name in expected:
            owners = [a['id'] for a in agents.values() if name in a[key]]
            if len(owners) != 1:
                problems.append(f'{name}: ' + ('owned by ' + ', '.join(owners) if owners else 'no agent owns it'))
    return problems


# --- Generation ------------------------------------------------------------

def least_covered(agent, limit=15):
    path = BACKEND / 'coverage.json'
    if agent['runner'] != 'pytest' or not path.exists():
        return ['- No earlier run on this machine.'] if agent['runner'] == 'pytest' else ['- See artifacts/coverage/frontend-unit/index.html.']
    found = []
    for name, record in read_coverage(path).items():
        if name in agent['sources']:
            found += [(f['summary']['missing_lines'], name, function) for function, f in record['functions'].items()
                      if function and f['summary']['missing_lines']]
    return [f'- `{name}` `{function}`: {missing} statements not run' for missing, name, function in sorted(found, reverse=True)[:limit]] or ['- None.']


def prompt(agent):
    def listed(names):
        return '\n'.join(f'- `{n}`' for n in names)
    text = (HERE / 'prompt.md').read_text(encoding='utf-8')
    for key, value in {'title': agent['title'], 'sources': listed(agent['sources']), 'tests': listed(agent['tests']),
                       'focus': agent['focus'].strip(), 'gaps': '\n'.join(least_covered(agent))}.items():
        text = text.replace('{' + key + '}', value)
    return text


def is_test(name):
    return name.startswith(TEST_FOLDERS) and not name.startswith('tests/agents/') or '.test.ts' in name


def snapshot():
    """Content of every tracked or new file, to see what a generation step really changed."""
    names = subprocess.run(['git', 'ls-files', '-z', '--cached', '--others', '--exclude-standard'], cwd=ROOT,
                           capture_output=True, check=True).stdout.decode('utf-8').split('\0')
    return {n: hashlib.sha256((ROOT / n).read_bytes()).hexdigest() for n in names if n and (ROOT / n).is_file()}


def generate(agent, command):
    """Run the coding agent with the prompt on its standard input. Only test files may change."""
    folder = OUTPUT / agent['id']
    folder.mkdir(parents=True, exist_ok=True)
    text = prompt(agent)
    (folder / 'prompt.md').write_text(text, encoding='utf-8')
    before = snapshot()
    parts = shlex.split(command, posix=os.name != 'nt')
    parts = [p.strip('"') for p in parts]
    parts[0] = shutil.which(parts[0]) or parts[0]
    with (folder / 'generation.log').open('wb') as log:
        code = subprocess.run(parts, input=text.encode('utf-8'), stdout=log, stderr=subprocess.STDOUT, cwd=ROOT).returncode
    after = snapshot()
    changed = sorted(n for n in before.keys() | after.keys() if before.get(n) != after.get(n))
    outside = [n for n in changed if not is_test(n)]
    result = {'agent': agent['id'], 'at': now(), 'command': command, 'exit_code': code, 'changed': changed, 'not_allowed': outside}
    write_json(folder / 'generation.json', result)
    print(f'Generated: {", ".join(changed) or "no file changed"}')
    if code:
        raise SystemExit(f'The coding agent ended with exit code {code}. See {folder / "generation.log"}.')
    if outside:
        raise SystemExit('Stopped: the coding agent changed files that are not tests: ' + ', '.join(outside) + '. Look at them before you keep or undo them.')


# --- Running ---------------------------------------------------------------

def now():
    return datetime.datetime.now().astimezone().isoformat(timespec='seconds')


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def execute(command, log, cwd=ROOT, **environment):
    started = time.monotonic()
    with log.open('ab') as out:
        code = subprocess.run(command, stdout=out, stderr=subprocess.STDOUT, cwd=cwd, env={**os.environ, **environment}).returncode
    return code, time.monotonic() - started


def pytest_command(tests, folder, name):
    return [sys.executable, '-X', 'utf8', '-m', 'pytest', *tests, '-q', '-rfEs', '-p', 'no:cacheprovider', '--junitxml', str(folder / f'{name}.xml'),
            '--html', str(folder / f'{name}.html'), '--self-contained-html']


def run_tests(agent):
    """Run the tests of one agent and return the exit code and the time."""
    folder = OUTPUT / agent['id']
    log = folder / 'output.log'
    if agent['runner'] == 'vitest':
        code, seconds = execute([shutil.which('npm') or 'npm', 'run', 'test:unit'], log, ROOT / 'apps' / 'frontend')
        if (RESULTS / 'frontend-unit.xml').exists():
            shutil.copy(RESULTS / 'frontend-unit.xml', folder / 'tests.xml')
    else:
        tests = [t for t in agent['tests'] if t not in agent['alone']]
        code, seconds = execute([*pytest_command(tests, folder, 'tests'), '--cov', '--cov-report='], log,
                                COVERAGE_FILE=str(folder / '.coverage'))
    print(f'{agent["id"]}: {"passed" if code == 0 else "FAILED"} in {seconds:.0f} s', flush=True)
    return code, seconds


def run_alone(agent):
    if not agent['alone']:
        return 0, 0
    folder = OUTPUT / agent['id']
    code, seconds = execute(pytest_command(agent['alone'], folder, 'tests-alone'), folder / 'output.log')
    print(f'{agent["id"]}, timing tests: {"passed" if code == 0 else "FAILED"} in {seconds:.0f} s', flush=True)
    return code, seconds


# --- Reports ---------------------------------------------------------------

def cases(folder):
    """Name, file and result of every test case, from the JUnit files."""
    found = []
    for path in (folder / 'tests.xml', folder / 'tests-alone.xml'):
        if not path.exists():
            continue
        for case in ET.parse(path).iter('testcase'):
            problem = next((child for child in case if child.tag in ('failure', 'error', 'skipped')), None)
            owner = case.get('classname', '')
            if path.name == 'tests.xml' and owner.endswith(('.ts', '.tsx')):
                script, name = 'apps/frontend/' + owner, case.get('name')
            else:
                parts = owner.split('.')
                depth = next((n for n in range(len(parts), 0, -1) if (ROOT / ('/'.join(parts[:n]) + '.py')).is_file()), len(parts))
                script, name = '/'.join(parts[:depth]) + '.py', '::'.join([*parts[depth:], case.get('name', '')])
            found.append({'name': name, 'script': script, 'result': {'failure': 'failed', 'error': 'error', 'skipped': 'skipped'}[problem.tag]
                          if problem is not None else 'passed', 'seconds': round(float(case.get('time') or 0), 3),
                          'reason': (problem.get('message') or '')[:300] if problem is not None else ''})
    return found


def ratio(covered, total):
    return {'covered': covered, 'total': total, 'pct': round(100 * covered / total, 1) if total else None}


def python_measure(records):
    """Same rules as scripts/coverage_summary.py: a function counts when one of its statements ran."""
    total = [r['summary'] for r in records]
    functions = [f['summary'] for r in records for name, f in r.get('functions', {}).items() if name and f['summary']['num_statements']]
    return {'statements': ratio(sum(s['covered_lines'] for s in total), sum(s['num_statements'] for s in total)),
            'functions': ratio(sum(1 for s in functions if s['covered_lines']), len(functions)),
            'branches': ratio(sum(s.get('covered_branches', 0) for s in total), sum(s.get('num_branches', 0) for s in total))}


def read_coverage(path):
    return {name.replace('\\', '/'): record for name, record in json.loads(path.read_text(encoding='utf-8'))['files'].items()}


def coverage(*arguments):
    subprocess.run([sys.executable, '-m', 'coverage', *arguments], cwd=ROOT, check=True, stdout=subprocess.DEVNULL)


def component_coverage(agent, everything):
    """Coverage of the agent's files: from its own tests, and from all backend tests when they ran."""
    if agent['runner'] == 'vitest':
        data = {Path(name).resolve().relative_to(ROOT).as_posix(): value for name, value in json.loads(VITEST.read_text(encoding='utf-8')).items()
                if name != 'total'}
        own = {name: {k: ratio(data[name][k]['covered'], data[name][k]['total']) for k in KINDS} for name in agent['sources'] if name in data}
        total = {k: ratio(sum(f[k]['covered'] for f in own.values()), sum(f[k]['total'] for f in own.values())) for k in KINDS}
        return total, total, [{'file': name, 'own': f, 'all': f} for name, f in own.items()]
    folder = OUTPUT / agent['id']
    data = str(folder / '.coverage')
    coverage('json', '-q', f'--data-file={data}', '-o', str(folder / 'coverage.json'))
    coverage('html', '-q', f'--data-file={data}', '-d', str(folder / 'coverage'), '--include=' + ','.join(agent['sources']))
    own = read_coverage(folder / 'coverage.json')
    names = [n for n in agent['sources'] if n in own and own[n]['summary']['num_statements']]
    return (python_measure([own[n] for n in names]), python_measure([everything[n] for n in names]) if everything else None,
            [{'file': n, 'own': python_measure([own[n]]), 'all': python_measure([everything[n]]) if everything else None} for n in names])


def combine(agents):
    """Overall backend coverage and one JUnit file, where the summary script and CI expect them."""
    BACKEND.mkdir(parents=True, exist_ok=True)
    data = str(BACKEND / '.coverage')
    coverage('combine', '--keep', f'--data-file={data}', *(str(OUTPUT / a['id'] / '.coverage') for a in agents))
    for kind, target in (('json', 'coverage.json'), ('xml', 'coverage.xml'), ('html', 'html')):
        coverage(kind, '-q', f'--data-file={data}', '-d' if kind == 'html' else '-o', str(BACKEND / target))
    suites = ET.Element('testsuites', name='backend unit tests')
    for agent in agents:
        for path in sorted((OUTPUT / agent['id']).glob('tests*.xml')):
            for suite in ET.parse(path).iter('testsuite'):
                suite.set('name', agent['id'])
                suites.append(suite)
    ET.ElementTree(suites).write(RESULTS / 'backend-unit.xml', encoding='utf-8', xml_declaration=True)
    return read_coverage(BACKEND / 'coverage.json')


def commit():
    head = subprocess.run(['git', 'rev-parse', '--short=8', 'HEAD'], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(['git', 'status', '--porcelain'], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    return head + (' with local changes' if dirty else '')


def report(agent, code, seconds, everything, version):
    folder = OUTPUT / agent['id']
    found = cases(folder)
    count = {r: sum(1 for c in found if c['result'] == r) for r in ('passed', 'failed', 'error', 'skipped')}
    measured, problem = (None, None, []), ''
    try:
        measured = component_coverage(agent, everything)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        problem = f'No coverage: {type(error).__name__}: {error}'
    own, whole, per_file = measured
    best = whole or own
    pct = best and best['statements']['pct']
    result = {'agent': agent['id'], 'title': agent['title'], 'runner': agent['runner'], 'at': now(), 'commit': version, 'seconds': round(seconds, 1),
              'ok': code == 0 and bool(count['passed']) and not problem, 'tests': {**count, 'total': len(found)}, 'target': TARGET,
              'target_reached': pct is not None and pct >= TARGET, 'coverage_own_tests': own, 'coverage_all_tests': whole,
              'note': agent['note'], 'problem': problem, 'files': per_file, 'cases': found}
    write_json(folder / 'report.json', result)
    (folder / 'index.html').write_text(agent_page(result), encoding='utf-8')
    return result


STYLE = '''body{font:15px/1.5 system-ui,sans-serif;max-width:1100px;margin:32px auto;padding:0 16px;color:#1c2b2a}
table{border-collapse:collapse;width:100%;margin:12px 0 28px}th,td{text-align:left;padding:7px 10px;border-bottom:1px solid #d8e0df;vertical-align:top}
th{background:#eef3f2}td.n{text-align:right;white-space:nowrap}.failed,.error,.low{color:#a4262c;font-weight:600}.skipped{color:#6a5a16}a{color:#0b6b60}
td{overflow-wrap:anywhere}'''


def page(title, body):
    return f'<!doctype html><html lang="en"><meta charset="utf-8"><title>{html.escape(title)}</title><style>{STYLE}</style><h1>{html.escape(title)}</h1>{body}</html>'


def cell(measure, kind, *, target=False):
    value = measure and measure[kind]
    if not value or value['pct'] is None:
        return '<td class="n">n/a</td>'
    low = target and value['pct'] < TARGET
    return f'<td class="n{" low" if low else ""}">{value["pct"]}% ({value["covered"]}/{value["total"]})</td>'


def table(headers, rows):
    return '<table><tr>' + ''.join(f'<th>{h}</th>' for h in headers) + '</tr>' + ''.join(f'<tr>{r}</tr>' for r in rows) + '</table>'


def agent_page(r):
    links = [('coverage/index.html', 'Covered lines')] if r['runner'] == 'pytest' else [('../../coverage/frontend-unit/index.html', 'Covered lines')]
    links += [('output.log', 'Test output'), ('report.json', 'Data')]
    t = r['tests']
    rows = [(name, r[key]) for name, key in (('Own tests', 'coverage_own_tests'), ('All unit tests', 'coverage_all_tests')) if r[key]]
    body = f'<p><a href="../index.html">All agents</a></p><p>Commit {r["commit"]}, {r["at"]}, {r["seconds"]} s.</p>'
    body += f'<p>{t["passed"]} passed, {t["failed"] + t["error"]} failed, {t["skipped"]} skipped.</p>'
    body += ''.join(f'<p>{html.escape(x)}</p>' for x in (r['note'], r['problem']) if x)
    body += '<p>' + ', '.join(f'<a href="{a}">{b}</a>' for a, b in links) + '</p>'
    body += '<h2>Coverage</h2>' + table(['Measured with', 'Statement', 'Function', 'Branch'],
                                       [f'<td>{n}</td>' + ''.join(cell(m, k, target=k == 'statements') for k in KINDS) for n, m in rows])
    body += table(['File', 'Statement', 'Function', 'Branch'],
                  [f'<td>{f["file"]}</td>' + ''.join(cell(f['all'] or f['own'], k) for k in KINDS) for f in r['files']])
    body += '<h2>Test cases</h2>' + table(['Name', 'Script', 'Result', 'Seconds'], [
        f'<td>{html.escape(c["name"])}{"<br><small>" + html.escape(c["reason"]) + "</small>" if c["reason"] else ""}</td><td>{c["script"]}</td>'
        f'<td class="{c["result"]}">{c["result"]}</td><td class="n">{c["seconds"]}</td>' for c in r['cases']])
    return page(r['title'], body)


def overview(agents):
    """Index of the last report of every agent. Each row names its own commit and time."""
    reports = [json.loads(p.read_text(encoding='utf-8')) for a in agents if (p := OUTPUT / a / 'report.json').exists()]
    write_json(OUTPUT / 'summary.json', [{k: v for k, v in r.items() if k not in ('cases', 'files')} for r in reports])
    lines = ['| Agent | Passed | Failed | Skipped | Statement, own tests | Statement, all unit tests | Function | Branch |', '|---|---|---|---|---|---|---|---|']
    rows = []
    for r in reports:
        t, own = r['tests'], r['coverage_own_tests']
        whole = r['coverage_all_tests'] or own
        pct = lambda m, k: 'n/a' if not m or m[k]['pct'] is None else f"{m[k]['pct']}%"
        lines.append(f"| {r['agent']} | {t['passed']} | {t['failed'] + t['error']} | {t['skipped']} | {pct(own, 'statements')} | {pct(whole, 'statements')} | {pct(whole, 'functions')} | {pct(whole, 'branches')} |")
        rows.append(f'<td><a href="{r["agent"]}/index.html">{html.escape(r["title"])}</a></td><td class="n">{t["passed"]}</td>'
                    f'<td class="n{" failed" if t["failed"] + t["error"] else ""}">{t["failed"] + t["error"]}</td><td class="n">{t["skipped"]}</td>'
                    + cell(own, 'statements') + cell(whole, 'statements', target=True) + cell(whole, 'functions') + cell(whole, 'branches')
                    + f'<td>{r["commit"]}<br><small>{r["at"]}</small></td>')
    low = [r for r in reports if not r['target_reached']]
    if low:
        lines += ['', f'Below {TARGET}% statements:', *(f"- {r['agent']}: {r['problem'] or r['note'] or 'no reason recorded'}" for r in low)]
    text = '\n'.join(lines)
    (OUTPUT / 'summary.md').write_text(text + '\n', encoding='utf-8')
    body = '<p>One agent tests one component. Coverage counts only the files of that component.</p>' + table(
        ['Agent', 'Passed', 'Failed', 'Skipped', 'Statement, own tests', 'Statement, all unit tests', 'Function', 'Branch', 'Run'], rows)
    if low:
        body += f'<h2>Below {TARGET}% statements</h2><ul>' + ''.join(
            f'<li>{html.escape(r["title"])}: {html.escape(r["problem"] or r["note"] or "no reason recorded")}</li>' for r in low) + '</ul>'
    (OUTPUT / 'index.html').write_text(page('Testing agents', body), encoding='utf-8')
    return text


def run(agents, chosen, jobs):
    version = commit()
    RESULTS.mkdir(parents=True, exist_ok=True)
    for agent in chosen:
        folder = OUTPUT / agent['id']
        for old in ('tests.xml', 'tests-alone.xml', 'tests.html', 'tests-alone.html', 'output.log', '.coverage', 'coverage.json', 'report.json'):
            (folder / old).unlink(missing_ok=True)
        folder.mkdir(parents=True, exist_ok=True)
    os.environ['PYTHONPATH'] = str(ROOT / 'src')
    backend = [a for a in chosen if a['runner'] == 'pytest']
    if backend:  # tests/unit/conftest.py writes the catalog manifest once; do it before several agents start together.
        subprocess.run([sys.executable, '-m', 'pytest', '--collect-only', '-q', '-p', 'no:cacheprovider', 'tests/unit/module5'], cwd=ROOT,
                       check=True, stdout=subprocess.DEVNULL)
    with ThreadPoolExecutor(jobs) as pool:
        first = list(pool.map(run_tests, chosen))
    last = [run_alone(a) for a in chosen]
    everything = None
    if backend and len(backend) == sum(a['runner'] == 'pytest' for a in agents.values()) and all((OUTPUT / a['id'] / '.coverage').exists() for a in backend):
        everything = combine(backend)
    reports = [report(a, one[0] or two[0], one[1] + two[1], everything, version) for a, one, two in zip(chosen, first, last)]
    print('\n' + overview(agents) + f'\n\nReport: {OUTPUT / "index.html"}')
    failed = [r['agent'] for r in reports if not r['ok']]
    if failed:
        print('Failed agents: ' + ', '.join(failed))
    return 1 if failed else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--agent', action='append', default=[], metavar='NAME')
    parser.add_argument('--runner', choices=['pytest', 'vitest'])
    parser.add_argument('--jobs', type=int, default=min(4, os.cpu_count() or 1), help='agents that run at the same time (default: %(default)s)')
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--prompt', metavar='NAME')
    parser.add_argument('--generate', metavar='NAME')
    parser.add_argument('--with', dest='command', metavar='COMMAND', help='coding agent that reads the prompt from standard input')
    args = parser.parse_args()
    agents = load()
    names = [*args.agent, *filter(None, (args.prompt, args.generate))]
    if unknown := [n for n in names if n not in agents]:
        parser.error(f'unknown agent {", ".join(unknown)}; choose from {", ".join(agents)}')
    if bool(args.generate) != bool(args.command):
        parser.error('--generate and --with are used together')
    if args.jobs < 1:
        parser.error('--jobs must be at least 1')
    if args.list:
        for a in agents.values():
            print(f'{a["id"]} ({a["runner"]}): {a["title"]}; {len(a["sources"])} source files, {len(a["tests"])} test files')
        return 0
    if args.prompt:
        print(prompt(agents[args.prompt]))
        return 0
    if args.generate:
        generate(agents[args.generate], args.command)
        agents = load()
        args.agent = [args.generate]
    if problems := ownership_problems(agents):
        print('Agent definitions do not match the repository:\n- ' + '\n- '.join(problems))
        return 2
    chosen = [a for a in agents.values() if (not args.agent or a['id'] in args.agent) and args.runner in (None, a['runner'])]
    return run(agents, chosen, args.jobs)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
