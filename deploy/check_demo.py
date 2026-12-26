"""Check a running demo stack through its web address: sign-in, catalog and two known interactions.

    python deploy/check_demo.py [http://127.0.0.1:8080]

Uses the synthetic patient account and leaves two test lists in that demo database. Standard library only.
Warfarin has a DDInter mapping only in reference build 7152caa9, so a pass also shows that this build is in use.
"""
import http.cookiejar
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid

CASES = [  # (brand, strength, form) twice, level in DDInter
    (('Klar 500', '500mg', 'Viên nén bao phim'), ('Stavid', '20mg', 'Viên nén bao phim'), 'MAJOR'),
    (('A.T Warfarin 1 mg', '1mg', 'Viên nén'), ('Aspirin DWP 75mg', '75mg', 'Viên nén'), 'MAJOR'),
]


def main():
    base = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:8080').rstrip('/')
    if not re.fullmatch(r'http://(?:127\.0\.0\.1|localhost):\d+', base):
        sys.exit('Only a demo on this computer can be checked.')
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(method, path, body=None):
        request = urllib.request.Request(base + path, method=method, headers={'Content-Type': 'application/json', 'Origin': base},
                                         data=None if body is None else json.dumps(body).encode())
        try:
            with opener.open(request, timeout=60) as reply:
                return json.loads(reply.read() or b'null')
        except urllib.error.HTTPError as error:
            sys.exit(f'FAIL {method} {path}: HTTP {error.code} {error.read().decode(errors="replace")[:300]}')
        except urllib.error.URLError as error:
            sys.exit(f'FAIL {base} cannot be reached: {error.reason}')

    call('POST', '/api/auth/login', {'email': 'mai.demo@example.com', 'password': 'Mai-patient-2026'})
    print('OK   sign-in')
    failed = False
    for first, second, level in CASES:
        state = call('POST', '/api/v1/intake/workflows', {})
        workflow = state['workflow_id']
        step = lambda path, extra: call('POST', '/api/v1/intake/' + path, {'workflow_id': workflow, 'revision': state['revision'], **extra})
        for name, strength, form in (first, second):
            catalog = call('GET', '/api/reference/medications?' + urllib.parse.urlencode({'q': name}))
            products = [p['source_medication_id'] for p in catalog['medications'] if (p['brand_name'], p['dosage_form']) == (name, form)]
            if len(products) != 1:
                sys.exit(f'FAIL {name}: {len(products)} catalog products found, expected 1 (reference build {catalog.get("dataset_build")})')
            state = step('manual', {'source_medication_id': products[0], 'medication': {'name_raw': name, 'strength_raw': strength, 'dosage_form_raw': form,
                                                   'evidence_text': name, 'administrations': []}})
        state = step('confirm', {'request_key': str(uuid.uuid4()), 'explicit_confirmation': True})
        state = step('actions', {'request_key': str(uuid.uuid4()), 'action': 'ASSESS', 'explicit_request': True})
        assessment = call('GET', f'/api/v1/intake/workflows/{workflow}/details')['assessment']
        found = [f['severity'] for f in (assessment or {}).get('findings', []) if f['finding_type'] == 'DDI']
        ok = found == [level]
        failed |= not ok
        print('OK  ' if ok else 'FAIL', f'{first[0]} + {second[0]}: {", ".join(found) or "no interaction found"} (expected {level})')
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
