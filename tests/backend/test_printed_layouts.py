"""Pharmacy receipt and strength-table layouts from invented word boxes; no patient document is used."""
import pytest

from module1_intake.ocr.parsing.receipt import extract_receipt
from module1_intake.ocr.parsing.strength_table import extract_strength_table


def line(y, *cells):
    """Words of one printed line: (text, x) or (text, x, confidence)."""
    return [{'text': text, 'confidence': rest[0] if rest else 95,
             'bbox': {'x0': x, 'x1': x + 9 * len(text), 'y0': y, 'y1': y + 20}} for text, x, *rest in cells]


def receipt(*rows, header='Tên hàng hóa'):
    words = line(0, ('Bảng', 10), ('kê', 60), ('thu', 90), ('tiền', 130)) + line(40, (header, 10), ('ĐVT', 400))
    for index, row in enumerate(rows, 2):
        words += line(index * 40, *row)
    return words


MEDICINE = (('Fixture', 10), ('siro', 90), ('100ml', 140), ('Chai', 400), ('2', 480), ('10.000', 540), ('20.000', 640))


def test_receipt_items_keep_their_group_lot_and_prices():
    result = extract_receipt(receipt(
        (('I.', 10), ('Thuốc', 40)), MEDICINE, (('Số', 10), ('lô:', 40), ('L01', 80), ('HSD:', 140), ('01/2027', 200)),
        (('II.', 10), ('Vật', 40), ('tư', 80)), (('Khẩu', 10), ('trang', 60), ('Hộp', 400), ('5.000', 640)),
        (('Tổng', 10), ('cộng', 60), ('25.000', 640))))
    first, second = result['receipt_items']
    assert (first['unit_raw'], first['quantity_raw'], first['unit_price_raw'], first['amount_raw']) == ('Chai', '2', '10.000', '20.000')
    assert (first['package_size_raw'], first['lot_number_raw'], first['expiry_date_raw']) == ('100ml', 'l01', '01/2027')
    assert first['item_region']['top'] + first['item_region']['height'] <= second['item_region']['top']
    assert result['receipt_total_raw'] == '25.000'
    # An unreadable cell stays empty instead of being guessed from its neighbours.
    assert second['quantity_raw'] is None and 'quantity_raw' in second['uncertain_fields']
    # A purchase is not proof that the medicine is taken, and other goods are not medicines.
    assert [m['quantity_raw'] for m in result['medications']] == ['2 Chai']
    assert 'purchase_not_confirmed_as_current_medication' in result['medications'][0]['uncertain_fields']
    assert result['requires_user_review'] is True


def test_receipt_noise_never_becomes_a_product():
    result = extract_receipt(receipt((('Trước', 10), ('nhóm', 70), ('Hộp', 400)), (('I.', 10), ('Thuốc', 40)),
                                     (('~~', 10, 20), ('Hộp', 400)), MEDICINE))
    assert [i['product_raw'] for i in result['receipt_items']] == ['Fixture siro 100ml']


@pytest.mark.parametrize('words,message', [
    (receipt(MEDICINE, header='Khác'), 'cột tên hàng hóa'), (receipt((('I.', 10), ('Thuốc', 40))), 'cột đơn vị'),
    (receipt(MEDICINE), 'Chưa tách được mặt hàng')])
def test_receipt_that_cannot_be_read_asks_for_a_review(words, message):
    with pytest.raises(ValueError, match=message):
        extract_receipt(words)


def table(*rows, total='2', footer=True):
    words = line(0, ('STT', 10), ('Tên', 60), ('thuốc', 100), ('-', 160), ('Hàm', 180), ('lượng', 220))
    for index, row in enumerate(rows, 1):
        words += line(index * 50, *row)
    return words + (line(500, ('Cộng', 60), ('khoản:', 110), (total, 180)) if footer else [])


ROWS = ((('?', 10), ('Alpha', 60), ('500mg', 130)), (('Ngày', 60), ('uống', 110), ('2', 160), ('lần', 180)),
        (('Beta', 60), ('10mg', 130)), (('Uống', 60), ('sáng', 110)))


def test_strength_table_pairs_each_medicine_with_its_own_instructions():
    result = extract_strength_table(table(*ROWS))
    assert [(m['name_raw'], m['strength_raw'], m['instructions_raw']) for m in result['medications']] == [
        ('Alpha', '500mg', 'Ngày uống 2 lần'), ('Beta', '10mg', 'Uống sáng')]
    first, second = (m['product_region'] for m in result['medications'])
    assert first['top'] + first['height'] <= second['top'] and first['left'] > 37  # The damaged row number is left out.
    assert all('row_number_unreadable' in m['uncertain_fields'] and m['schedule_requires_review'] for m in result['medications'])


@pytest.mark.parametrize('words,message', [
    (table(*ROWS, footer=False), 'mốc kết thúc'), (table(*ROWS, total='?'), 'tổng số khoản'), (table(*ROWS, total='3'), 'chưa khớp tổng khoản'),
    (table(ROWS[0], ROWS[2], ROWS[3]), 'hướng dẫn dùng')])
def test_incomplete_table_is_refused(words, message):
    with pytest.raises(ValueError, match=message):
        extract_strength_table(words)
