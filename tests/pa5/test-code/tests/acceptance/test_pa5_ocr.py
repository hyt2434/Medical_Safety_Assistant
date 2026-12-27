"""PA5 system scenarios, group 1: prescription photos and receipts through the running API (real Tesseract)."""
import json
import uuid

import pytest

from .conftest import confirm, details, start_workflow
from .pa5_support import PAGES, TITLE, digits, generated, identify, listed, page, plain, tell, upload

pytestmark = pytest.mark.usefixtures('live_app')
GENERATED = [(layout, profile) for layout in ('numbered', 'table', 'grid') for profile in ('scan', 'phone_mild', 'phone_small', 'phone_hard')]


def parsed_of(response):
    assert response.status_code == 200, response.text
    run = response.json()['extraction_run']
    assert run['status'] == 'COMPLETED'
    return run['raw_output']['parsed']


def matching(printed, medicines):
    """The extracted medicine for each printed name (name and strength may share one field)."""
    return [next((m for m in medicines if plain(name) in plain((m.get('product_raw') or '') + (m.get('name_raw') or ''))), None)
            for name, _, _ in printed]


def warned(parsed):
    return bool((parsed.get('review_guidance') or {}).get('message') or parsed['warnings'])


@pytest.mark.parametrize('name', PAGES)
def test_sc1_clear_page_is_read_completely(patient, name):
    """UC-07: every printed name, strength and quantity is extracted; a missing cell is marked, not guessed."""
    data, printed = page(name)
    parsed = parsed_of(upload(patient, data))
    found = matching(printed, parsed['medications'])
    assert len(parsed['medications']) == len(printed) and all(found), parsed['medications']
    for (medicine, strength, quantity), row in zip(printed, found):
        assert strength in (row.get('strength_raw') or row['product_raw']).replace(' ', ''), row
        if quantity:
            assert digits(row['quantity_raw']) == quantity, row
        else:
            assert digits(row.get('quantity_raw')) is None and 'quantity_raw' in row['uncertain_fields'], row
    assert warned(parsed), 'every reading asks the patient to compare it with the paper'


def test_sc1_unreadable_doses_are_never_filled_in(patient):
    """UC-07: the page shows "Sáng: ~~" and "Chiều: ??"; both stay empty and are marked for review."""
    parsed = parsed_of(upload(patient, page('numbered-unclear-dose')[0]))
    vascam, hatacil = parsed['medications']
    morning = next(a for a in vascam['administrations'] if a['timing_raw'] == 'Sáng')
    afternoon = next(a for a in hatacil['administrations'] if a['timing_raw'] == 'Chiều')
    assert morning['dose_raw'] is None and morning['issue'] and afternoon['dose_raw'] is None and afternoon['issue']
    assert vascam['schedule_requires_review'] and hatacil['schedule_requires_review']


@pytest.mark.parametrize('layout,profile', GENERATED, ids=[f'{a}-{b}' for a, b in GENERATED])
def test_sc1_photo_never_adds_a_medicine_silently(patient, layout, profile):
    """UC-07: on scans and photos, no medicine is invented, and an incomplete reading carries a warning."""
    data, printed = generated(layout, profile, f'pa5-{layout}-{profile}')
    parsed = parsed_of(upload(patient, data))
    names = [plain(n) for n, _, _ in printed]
    extra = [m['name_raw'] for m in parsed['medications']
             if m.get('name_raw') and not any(n in plain(m['product_raw']) or plain(m['name_raw']) in n for n in names)
             and not m['uncertain_fields']]
    assert not extra, f'{extra} are not printed on the page'
    if not all(matching(printed, parsed['medications'])):
        assert warned(parsed), 'the patient is told that the reading may be incomplete'


@pytest.mark.parametrize('layout', ['numbered', 'table', 'grid'])
def test_sc1_scan_reads_names_and_strengths(patient, layout):
    """UC-07: a flat scan gives every printed medicine with its strength, or marks the strength as uncertain."""
    data, printed = generated(layout, 'scan', f'pa5-{layout}-scan')
    parsed = parsed_of(upload(patient, data))
    found = matching(printed, parsed['medications'])
    missing = [p[0] for p, row in zip(printed, found) if row is None]
    assert not missing, f'not read: {missing}'
    for (name, strength, _), row in zip(printed, found):
        if strength:
            assert plain(strength) in plain(row['product_raw']) or 'strength_raw' in row['uncertain_fields'], row


def test_sc1_page_enters_the_list_is_corrected_and_checked(patient):
    """UC-07 -> UC-03 -> UC-04: photo, correction of one field, confirmation, identification; the source stays IMAGE."""
    r = upload(patient, page('numbered-days')[0], wf=start_workflow(patient))
    assert r.status_code == 200, r.text
    wf = r.json()['review']
    assert [m[:2] for m in listed(wf)] == [('Vascam', '5mg'), ('Hatacil', '500mg')]
    entry = wf['entries'][1]
    r = patient.post('/api/v1/intake/ocr/edit', json={'workflow_id': wf['workflow_id'], 'revision': wf['revision'],
        'entry_version_id': entry['entry_version_id'], 'medication': {**entry['medication'], 'name_raw': 'Hatacil 500', 'dosage_form_raw': 'viên nén bao phim'}})
    assert r.status_code == 200, r.text
    wf = r.json()
    assert listed(wf)[1] == ('Hatacil 500', '500mg', 'viên nén bao phim')
    while wf['state'] != 'AWAITING_CONFIRMATION':
        wf = tell(patient, wf, 'viên nén' if 'Dạng' in wf['assistant_message'] else 'không rõ')
    wf = confirm(patient, wf)
    sources = details(patient, wf)['entry_sources']
    assert sources[wf['entries'][1]['entry_version_id']]['input_source'] == 'OCR', 'the source of the photo entry is kept'
    results = identify(patient, wf)['identification_results']
    assert [r['original_medication']['name_raw'] for r in results] == ['Vascam', 'Hatacil 500']
    stale = patient.post('/api/v1/intake/ocr/edit', json={'workflow_id': wf['workflow_id'], 'revision': wf['revision'],
        'entry_version_id': entry['entry_version_id'], 'medication': entry['medication']})
    assert stale.status_code == 409, 'a confirmed list is not changed through the photo form'


def test_sc1_selected_region_reads_only_that_part(patient):
    """UC-07: a selection over the second medicine returns that medicine only and says that the rest was not read."""
    region = json.dumps({'left': 0.04, 'top': 0.36, 'right': 0.98, 'bottom': 0.52})
    parsed = parsed_of(upload(patient, page('numbered-days')[0], region=region))
    assert 'vascam' not in plain(json.dumps(parsed['medications'], ensure_ascii=False))
    assert any('vùng đã chọn' in w for w in parsed['warnings'])


def test_sc1_page_without_medicines_gives_guidance_only(patient):
    """UC-07: text without a medicine list, and a blank page, produce guidance and no medicine."""
    from PIL import Image, ImageDraw, ImageFont
    from apps.backend.scripts.ocr_synthetic import font_path
    from .pa5_support import png
    letter = Image.new('RGB', (1000, 500), 'white')
    ImageDraw.Draw(letter).text((60, 80), 'Giấy hẹn tái khám\nThứ hai, phòng số 4', font=ImageFont.truetype(font_path('arial.ttf'), 34), fill='black')
    for image, reason in ((letter, 'STRUCTURE_NOT_RECOGNIZED'), (Image.new('RGB', (900, 600), 'white'), 'NO_TEXT_DETECTED')):
        parsed = parsed_of(upload(patient, png(image)))
        assert parsed['medications'] == [] and parsed['review_guidance']['reason'] == reason


def test_sc1_photo_can_be_deleted_only_by_its_owner(login, patient):
    """UC-07/UC-02: another account cannot delete the stored photo; the owner can, once."""
    run = upload(patient, page('quantity-column')[0]).json()['extraction_run']['extraction_run_id']
    assert login('multi').delete(f'/api/v1/ocr/extractions/{run}').status_code in (403, 404)
    assert patient.delete(f'/api/v1/ocr/extractions/{run}').status_code == 204
    assert patient.delete(f'/api/v1/ocr/extractions/{run}').status_code == 404
    assert patient.delete(f'/api/v1/ocr/extractions/{uuid.uuid4()}').status_code == 404


def test_sc1_bad_region_and_bad_files_are_refused(patient):
    """UC-07: invalid selection 422, corrupted image 422, unsupported type 415."""
    good = page('quantity-column')[0]
    assert upload(patient, good, region='{"left": 0.9, "top": 0.1, "right": 0.2, "bottom": 0.4}').status_code == 422
    assert upload(patient, good, region='not json').status_code == 422
    assert upload(patient, good[:400]).status_code == 422
    assert upload(patient, b'%PDF-1.7', mime='application/pdf', name='toa.pdf').status_code == 415
