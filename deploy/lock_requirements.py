"""Regenerate the hashed Linux dependency locks for the backend image.

    python deploy/lock_requirements.py

Resolution runs in the pinned Linux Python image (never on the host interpreter), with
binary wheels only, the natively validated versions as constraints and a fixed
--exclude-newer cut-off, so the same inputs give the same locks. The repository is
mounted read-only; only the two lock files in deploy/ are written.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PYTHON_IMAGE = 'python:3.14-slim-trixie@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0'
UV = 'uv==0.14.0'
EXCLUDE_NEWER = '2026-12-24T00:00:00Z'
LOCKS = {  # output -> input, both relative to the repository root
    'deploy/requirements-linux-py314.lock': 'deploy/requirements-runtime.in',
    'deploy/requirements-linux-py314-test.lock': 'requirements.txt',
}


def main():
    common = ('--python-version 3.14 --python-platform x86_64-manylinux_2_28 --only-binary :all: '
              f'--generate-hashes --exclude-newer {EXCLUDE_NEWER} -c deploy/constraints-validated.txt '
              "--custom-compile-command 'python deploy/lock_requirements.py' -q")
    steps = [f'pip install -q --root-user-action=ignore --disable-pip-version-check {UV}']
    steps += [f'uv pip compile {source} {common} -o /out/{Path(target).name}' for target, source in LOCKS.items()]
    with tempfile.TemporaryDirectory(prefix='msa-lock-') as out:
        command = ['docker', 'run', '--rm', '-v', f'{ROOT}:/src:ro', '-v', f'{out}:/out', '-w', '/src',
                   PYTHON_IMAGE, 'sh', '-ec', ' && '.join(steps)]
        subprocess.run(command, check=True, env={**os.environ, 'MSYS_NO_PATHCONV': '1'})
        for target in LOCKS:
            # Byte copy: the locks are LF on every checkout (.gitattributes).
            shutil.copyfile(Path(out) / Path(target).name, ROOT / target)
            print('Wrote', target)


if __name__ == '__main__':
    sys.exit(main())
