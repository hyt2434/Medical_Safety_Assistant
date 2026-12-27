"""PA5 system tests of ``shared.cli image``: real local Tesseract reads invented prescriptions in every supported layout."""
from difflib import SequenceMatcher
import json
import random
import runpy
import sys

import pytest

pytest.importorskip('cv2')
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from apps.backend.scripts import ocr_synthetic as synthetic  # noqa: E402
from module1_intake.ocr.common.text_geometry import plain  # noqa: E402

pytestmark = pytest.mark.skipif(synthetic.font_path('arial.ttf') is None, reason='needs the Windows fonts used by the synthetic pages')


@pytest.fixture
def read_image(monkeypatch, tmp_path):
    def run(image, name='page'):
        path, output = tmp_path / f'{name}.png', tmp_path / name
        image.save(path)
        monkeypatch.setattr(sys, 'argv', ['cli', 'image', str(path), '--output', str(output)])
        runpy.run_module('shared.cli', run_name='__main__')
        value = json.loads((output / 'extraction.json').read_text(encoding='utf-8'))
        assert value['metadata']['requires_user_review'] is True
        return value['extraction']
    return run


def similar(expected, read):
    return SequenceMatcher(None, expected.casefold(), (read or '').casefold()).ratio()


def product(item):
    return ' '.join(str(item.get(k) or '') for k in ('name_raw', 'strength_raw'))


B022 = pytest.mark.xfail(strict=True, reason='B022: the usage line is mixed into the medicine name of a numbered list')


@pytest.mark.parametrize('layout,profile', [pytest.param(layout, profile, marks=B022 if (layout, profile) == ('numbered', 'scan') else ())
                                            for layout in synthetic.LAYOUTS for profile in ('scan', 'phone_mild')])
def test_generated_prescription(read_image, layout, profile):
    rng = random.Random(f'{layout}-{profile}')
    items = synthetic.prescription(rng, synthetic.candidate_drugs())
    result = read_image(Image.fromarray(synthetic.capture(rng, synthetic.render(rng, items, layout), profile)))
    read = result['medications']
    assert len(read) == len(items)
    for expected, found in zip(items, read):
        assert similar(f"{expected['name']} {expected['strength'] or ''}", product(found)) > .6
        assert found.get('transcription_status') != 'USER_CONFIRMED_TRANSCRIPTION'


def page(rows, *, boxes=(), size=30, width=1240, height=1100):
    """rows: (y, [(x, text), ...]); boxes: rectangles of a printed table."""
    image = Image.new('RGB', (width, height), 'white')
    draw, font = ImageDraw.Draw(image), ImageFont.truetype(synthetic.font_path('arial.ttf'), size)
    for y, cells in rows:
        for x, text in cells:
            draw.text((x, y), text, font=font, fill='black')
    for box in boxes:
        draw.rectangle(box, outline='black', width=2)
    return image


def test_strength_table_with_printed_count(read_image):
    rows = [(60, [(430, 'ĐƠN THUỐC')]), (160, [(80, 'STT'), (190, 'Tên thuốc - Hàm lượng'), (950, 'Số lượng')]),
            (240, [(80, '1'), (190, 'Vascam 5mg'), (950, '30 viên')]), (290, [(190, 'Ngày uống 1 lần, mỗi lần 1 viên')]),
            (370, [(80, '2'), (190, 'Hatacil 500mg'), (950, '14 viên')]), (420, [(190, 'Ngày uống 2 lần, mỗi lần 1 viên')]),
            (520, [(80, 'Cộng khoản: 2')]), (600, [(80, 'Lời dặn: tái khám khi hết thuốc')])]
    read = read_image(page(rows))['medications']
    assert len(read) == 2 and similar('Vascam 5mg', product(read[0])) > .6 and similar('Hatacil 500mg', product(read[1])) > .6


def test_pharmacy_receipt_is_a_purchase_not_a_prescription(read_image):
    rows = [(60, [(380, 'BẢNG KÊ THU TIỀN')]), (170, [(80, 'Tên hàng hóa'), (560, 'ĐVT'), (690, 'SL'), (800, 'Đơn giá'), (1000, 'Thành tiền')]),
            (240, [(80, 'I. Thuốc')]), (310, [(80, 'Vascam 5mg'), (560, 'Viên'), (690, '30'), (800, '1.000'), (1000, '30.000')]),
            (365, [(80, 'Số lô: A12'), (400, 'HSD: 31/12/2027')]), (440, [(80, 'Hatacil 500mg'), (560, 'Viên'), (690, '14'), (800, '2.000'), (1000, '28.000')]),
            (495, [(80, 'Số lô: B34'), (400, 'HSD: 30/06/2028')]), (590, [(80, 'Tổng cộng'), (1000, '58.000')])]
    result = read_image(page(rows))
    assert len(result['receipt_items']) == 2 and plain(result['receipt_items'][0]['unit_raw']) == 'vien'   # accents may be misread
    assert all('purchase_not_confirmed_as_current_medication' in m['uncertain_fields'] for m in result['medications'])


def test_plain_list_of_products_and_usage(read_image):
    rows = [(80, [(80, 'Vascam 5mg')]), (130, [(120, 'Uống ngày 1 lần, mỗi lần 1 viên')]), (230, [(80, 'Hatacil 500mg')]),
            (280, [(120, 'Uống ngày 2 lần, mỗi lần 1 viên')]), (380, [(80, 'Lời dặn: tái khám')])]
    read = read_image(page(rows))['medications']
    assert len(read) == 2 and all(m['uncertain_fields'] for m in read)


@pytest.mark.parametrize('rows', [[], [(100, [(80, 'Hôm nay trời đẹp')]), (160, [(80, 'Không có nội dung y tế')])]], ids=['blank page', 'ordinary text'])
def test_page_without_a_prescription_yields_no_medicine(read_image, rows):
    try:
        result = read_image(page(rows))
    except ValueError as error:                      # an unreadable page is refused with an explanation
        assert str(error)
    else:
        assert result['medications'] == []
