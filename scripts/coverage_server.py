"""Run the API under coverage during system tests and stop it cleanly (PA5 c.3).

Playwright starts this instead of apps/backend/app.py when E2E_API_COVERAGE=1
(apps/frontend/playwright.config.ts). A forced kill would lose the coverage data,
so the server stops itself: Playwright's global teardown creates the stop file,
uvicorn finishes its requests and exits, and the data is saved under
artifacts/coverage/backend-system/ (one file per run; scripts/test-system.ps1 combines them).

    python scripts/coverage_server.py --port 8014 --stop-file artifacts/coverage/backend-system/stop
"""
import argparse
import os
from pathlib import Path
import sys
import threading
import time

import coverage

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / 'artifacts' / 'coverage' / 'backend-system'


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--stop-file', type=Path, required=True)
    args = parser.parse_args()
    stop_file = args.stop_file.resolve()
    saved = stop_file.with_name(stop_file.name + '.saved')
    stop_file.unlink(missing_ok=True)
    saved.unlink(missing_ok=True)
    OUTPUT.mkdir(parents=True, exist_ok=True)

    # Playwright supplies this relative to apps/backend. Preserve that meaning
    # before changing cwd for coverage's repository-relative source paths.
    if os.environ.get('AUTH_DB_PATH'):
        os.environ['AUTH_DB_PATH'] = str(Path(os.environ['AUTH_DB_PATH']).resolve())

    # Same settings and paths as the unit-test coverage, so both reports are comparable.
    os.chdir(ROOT)
    sys.path[:0] = [str(ROOT), str(ROOT / 'src')]
    measured = coverage.Coverage(config_file=str(ROOT / '.coveragerc'),
                                 data_file=str(OUTPUT / '.coverage'), data_suffix=True)
    measured.start()
    import uvicorn
    from apps.backend.api.app import app

    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=args.port))

    def watch():
        while not server.should_exit:
            if stop_file.exists():
                server.should_exit = True
                return
            time.sleep(0.3)

    threading.Thread(target=watch, daemon=True).start()
    try:
        server.run()
    finally:
        measured.stop()
        measured.save()
        saved.write_text('saved', encoding='utf-8')  # tells the global teardown the data is on disk


if __name__ == '__main__':
    main()
