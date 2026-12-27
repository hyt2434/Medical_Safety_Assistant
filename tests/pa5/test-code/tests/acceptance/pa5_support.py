"""Shared helpers of the PA5 system scenarios (synthetic pages, chat turns, workflow OCR)."""
import io
import random
import re
import time
import unicodedata
import uuid

from PIL import Image, ImageDraw, ImageFont

from .conftest import confirm, start_workflow

TITLE = [(60, [(430, 'ĐƠN THUỐC')]), (120, [(80, 'Họ tên: Trần Thị Bình    Tuổi: 60')])]
TWO = [('Vascam', '5mg', '14'), ('Hatacil', '500mg', '10')]

# Page layouts drawn for the tests: name -> (rows, printed medicines as (name, strength, quantity)).
PAGES = {
    'numbered-days': (TITLE + [
        (220, [(80, '1. Vascam 5mg'), (850, 'x7 ngày = 14 viên')]), (270, [(125, 'Sáng: 1 viên   Tối: 1 viên')]),
        (320, [(125, 'Cách dùng: uống sau ăn')]), (420, [(80, '2. Hatacil 500mg'), (850, 'x5 ngày = 10 viên')]),
        (470, [(125, 'Sáng: 1 viên   Chiều: 1 viên')]), (520, [(125, 'Cách dùng: uống trước ăn')]),
        (640, [(80, 'Lời dặn: tái khám sau 7 ngày')])], TWO),
    'numbered-unclear-dose': (TITLE + [
        (220, [(80, '1. Vascam 5mg'), (850, 'x7 ngày = 14 viên')]), (270, [(125, 'Sáng: ~~   Tối: 1 viên')]),
        (420, [(80, '2. Hatacil 500mg (Clarithromycin'), (850, 'x5 ngày = 10 viên')]), (465, [(125, '500mg)')]),
        (515, [(125, 'Sáng: 1 viên   Chiều: ??')]), (640, [(80, 'Lời dặn: tái khám sau 7 ngày')])], TWO),
    'quantity-table': (TITLE + [
        (200, [(80, 'STT'), (190, 'Tên thuốc - Hoạt chất'), (850, 'Số lượng')]),
        (280, [(80, '1/'), (190, 'Vascam 5mg (Amlodipin)'), (830, 'X'), (880, '14 viên')]),
        (330, [(190, 'Ngày uống 2 lần, mỗi lần 1 viên')]),
        (420, [(80, '2/'), (190, 'Hatacil 500mg (Clarithromycin)'), (830, 'X'), (880, '10 viên')]),
        (470, [(190, 'Ngày uống 2 lần, sáng 1 viên, tối 1 viên')]), (580, [(80, 'Cộng khoản: 2')]),
        (660, [(80, 'Ghi chú: tái khám')])], TWO),
    'quantity-column': (TITLE + [
        (200, [(190, 'Thuốc và cách dùng'), (850, 'Số lượng')]),
        (280, [(80, '1/'), (190, 'Vascam 5mg'), (850, 'X14'), (930, 'viên')]), (330, [(190, 'Ngày uống 2 lần, mỗi lần 1 viên')]),
        (420, [(80, '2/'), (190, 'Hatacil 500mg'), (850, 'X10'), (930, 'viên')]), (470, [(190, 'Ngày uống 2 lần, mỗi lần 1 viên')]),
        (600, [(80, 'Lời dặn: tái khám')])], TWO),
    'receipt-missing-cell': ([
        (60, [(380, 'BẢNG KÊ THU TIỀN')]),
        (170, [(80, 'Tên hàng hóa'), (560, 'ĐVT'), (690, 'SL'), (800, 'Đơn giá'), (1000, 'Thành tiền')]),
        (240, [(80, 'I. Thuốc')]), (310, [(80, 'Vascam 5mg'), (560, 'Viên'), (800, '1.000'), (1000, '30.000')]),
        (365, [(80, 'Số lô: A12')]),
        (440, [(80, 'Hatacil 500mg'), (560, 'Viên'), (690, '14'), (800, '2.000'), (1000, '28.000')]),
        (495, [(80, 'Số lô: B34'), (400, 'HSD: 30/06/2028')]), (590, [(80, 'Tổng cộng'), (1000, '58.000')])],
        [('Vascam', '5mg', None), ('Hatacil', '500mg', '14')]),
}


def png(image):
    buffer = io.BytesIO()
    image.save(buffer, 'PNG')
    return buffer.getvalue()


def page(name):
    """(PNG bytes, printed medicines) of one hand-made page."""
    from apps.backend.scripts.ocr_synthetic import font_path
    rows, printed = PAGES[name]
    image = Image.new('RGB', (1240, 1100), 'white')
    draw, font = ImageDraw.Draw(image), ImageFont.truetype(font_path('arial.ttf'), 30)
    for y, cells in rows:
        for x, text in cells:
            draw.text((x, y), text, font=font, fill='black')
    return png(image), printed


def generated(layout, profile, seed):
    """(PNG bytes, printed medicines) of one page of the repository's synthetic prescription generator."""
    from apps.backend.scripts import ocr_synthetic as synthetic
    rng = random.Random(seed)
    items = synthetic.prescription(rng, synthetic.candidate_drugs())
    image = Image.fromarray(synthetic.capture(rng, synthetic.render(rng, items, layout), profile))
    shows_quantity = [(i['name'], i['strength'], i['quantity']) for i in items]
    return png(image), shows_quantity


def plain(text):
    text = unicodedata.normalize('NFD', (text or '').casefold().replace('đ', 'd'))
    return re.sub(r'[^a-z0-9]+', '', ''.join(c for c in text if not unicodedata.combining(c)))


def digits(text):
    found = re.search(r'\d+', text or '')
    return found.group() if found else None


def upload(c, data, wf=None, mime='image/png', name='toa.png', region=None):
    """POST the page to the medication workflow (as the web client does) or to the extraction endpoint."""
    files, form = {'file': (name, data, mime)}, {'region': region} if region else {}
    if wf:
        return c.post(f"/api/v1/intake/workflows/{wf['workflow_id']}/ocr", files=files, data={**form, 'revision': str(wf['revision'])})
    return c.post('/api/v1/ocr/extractions', files=files, data=form)


def say(c, wf, text, key=None, **query):
    body = {'workflow_id': wf['workflow_id'], 'revision': wf['revision'], 'text': text}
    if key:
        body['request_key'] = key
    return c.post('/api/v1/intake/messages', json=body, params=query)


def tell(c, wf, text, **k):
    r = say(c, wf, text, **k)
    assert r.status_code == 200, f'{text}: {r.status_code} {r.text}'
    return r.json()


def listed(wf):
    """Medicines of the draft as (name, strength, form)."""
    return [(m['name_raw'], m['strength_raw'], m['dosage_form_raw']) for m in (e['medication'] for e in wf['entries'])]


def identify(c, wf):
    r = c.post('/api/v1/intake/actions', json={'workflow_id': wf['workflow_id'], 'revision': wf['revision'],
                                              'request_key': str(uuid.uuid4()), 'action': 'IDENTIFY', 'explicit_request': True})
    assert r.status_code == 200, r.text
    return r.json()


def told_and_confirmed(c, text):
    """The patient tells the medicines in one message, answers "không rõ" to questions, then confirms."""
    wf = tell(c, start_workflow(c), text)
    for _ in range(4):
        if wf['state'] == 'AWAITING_CONFIRMATION':
            return confirm(c, wf)
        wf = tell(c, wf, 'không rõ')
    raise AssertionError(f'no review after four answers: {wf["assistant_message"]}')


def wait_for(check, seconds=30, every=0.3):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = check()
        if value:
            return value
        time.sleep(every)
    raise AssertionError('condition not reached in time')
