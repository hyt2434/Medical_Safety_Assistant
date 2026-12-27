"""Server coverage of the system tests by layer.

Copy the data files of coverage.py (.coverage*) of each layer into one folder per layer:

    artifacts/coverage/layers/A   web application (scripts/coverage_server.py during the browser and API tests)
    artifacts/coverage/layers/B   first start, creation of the databases, import of the reference data
    artifacts/coverage/layers/C   command-line tools
    artifacts/coverage/layers/D   database and integration tests

Then run:  python tests/coverage_layers.py [folder]
The script prints statement, method and branch coverage of each layer and of A, A+B, A+B+C and A+B+C+D,
and writes one JSON report for each of them into the folder. The exclusions are those of .coveragerc.
"""
import json
import sys
from pathlib import Path

import coverage

ROOT = Path(__file__).resolve().parents[1]


def measure(folder, name, files):
    data = folder / f'{name}.cov'
    report = folder / f'{name}.json'
    cov = coverage.Coverage(config_file=str(ROOT / '.coveragerc'), data_file=str(data))
    cov.erase()
    cov.combine([str(f) for f in files], keep=True, strict=True)
    cov.save()
    cov.json_report(outfile=str(report))
    result = json.loads(report.read_text(encoding='utf-8'))
    totals = result['totals']
    methods = [f['summary'] for file in result['files'].values() for method, f in file.get('functions', {}).items()
               if method and f['summary']['num_statements']]
    return ((totals['covered_lines'], totals['num_statements']),
            (sum(m['covered_lines'] > 0 for m in methods), len(methods)),
            (totals['covered_branches'], totals['num_branches']))


def main():
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / 'artifacts/coverage/layers').resolve()
    layers = {p.name: sorted(p.glob('.coverage*')) for p in sorted(folder.iterdir()) if p.is_dir()}
    layers = {name: files for name, files in layers.items() if files}
    if not layers:
        raise SystemExit(f'No .coverage* files below {folder}')
    names = list(layers)
    jobs = [(name, layers[name]) for name in names]
    jobs += [('+'.join(names[:n]), [f for name in names[:n] for f in layers[name]]) for n in range(2, len(names) + 1)]
    print(f'{"Layer":10}{"Statements":>24}{"Methods":>22}{"Branches":>22}')
    for name, files in jobs:
        cells = [f'{done}/{total} {100 * done / total:.1f}%' for done, total in measure(folder, name, files)]
        print(f'{name:10}{cells[0]:>24}{cells[1]:>22}{cells[2]:>22}')


if __name__ == '__main__':
    main()
