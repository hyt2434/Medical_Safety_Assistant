"""Create the Docker deployment .env from .env.example with fresh random passwords.

    python deploy/make_env.py [--output PATH] [--demo]

Never overwrites an existing file and never prints the generated passwords.
"""
import argparse
from pathlib import Path
import secrets
import sys

ROOT = Path(__file__).resolve().parents[1]
SECRETS = ('POSTGRES_SUPERUSER_PASSWORD', 'MSA_DB_OWNER_PASSWORD', 'MSA_DB_APP_PASSWORD')


def render(template, *, demo=False, token=lambda: secrets.token_urlsafe(32)):
    lines, seen = [], set()
    for line in template.splitlines():
        key = line.split('=', 1)[0] if '=' in line and not line.lstrip().startswith('#') else None
        if key in SECRETS:
            line = f'{key}={token()}'
            seen.add(key)
        elif key == 'AUTH_SEED_DEMO' and demo:
            line = 'AUTH_SEED_DEMO=1'
        lines.append(line)
    if seen != set(SECRETS):
        raise ValueError('.env.example is missing a password entry: ' + ', '.join(sorted(set(SECRETS) - seen)))
    return '\n'.join(lines) + '\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--output', type=Path, default=ROOT / '.env')
    parser.add_argument('--demo', action='store_true', help='enable the synthetic demo accounts')
    args = parser.parse_args(argv)
    content = render((ROOT / '.env.example').read_text(encoding='utf-8'), demo=args.demo)
    try:
        with args.output.open('x', encoding='utf-8', newline='\n') as stream:
            stream.write(content)
    except FileExistsError:
        print(f'{args.output} already exists; left unchanged.', file=sys.stderr)
        return 1
    print(f'Created {args.output} with new random passwords (not shown).')
    return 0


if __name__ == '__main__':
    sys.exit(main())
