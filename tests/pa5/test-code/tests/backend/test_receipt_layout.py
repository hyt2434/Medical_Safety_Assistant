"""PA5: a pharmacy receipt lists purchases; nothing on it becomes a confirmed medicine or a dose."""
import pytest

from module1_intake.ocr.parsing.receipt import extract_receipt


def line(y, *cells, confidence=90):
    return [{'text': text, 'confidence': confidence, 'bbox': {'x0': x, 'x1': x + 10 * len(text), 'y0': y, 'y1': y + 20}} for x, text in cells]


def receipt(*rows):
    return line(0, (0, 'BẢNG'), (60, 'KÊ'), (100, 'THU')) + line(40, (0, 'Tên'), (50, 'hàng'), (110, 'hóa'), (300, 'ĐVT')) + [word for row in rows for word in row]


ITEM = line(120, (0, 'Vascam'), (80, '5mg'), (300, 'Viên'), (400, '30'), (470, '1.000'), (560, '30.000'))
GROUP = line(80, (0, 'I.'), (30, 'Thuốc'))


def test_items_keep_what_was_read_and_flag_the_rest():
    result = extract_receipt(receipt(GROUP, ITEM, line(160, (0, 'Số'), (40, 'lô:'), (90, 'A12'), (160, 'HSD:'), (220, '31/12/2027')),
                                     line(240, (0, 'Siro'), (60, 'Thu'), (110, '60ml'), (300, 'Chai')), line(300, (0, 'Tổng'), (60, 'cộng'), (400, '80.000'))))
    first, second = result['receipt_items']
    assert (first['quantity_raw'], first['unit_price_raw'], first['amount_raw'], first['expiry_date_raw']) == ('30', '1.000', '30.000', '31/12/2027')
    assert first['lot_number_raw'].lower() == 'a12' and second['package_size_raw'] == '60ml' and second['quantity_raw'] is None and 'quantity_raw' in second['uncertain_fields']
    assert result['receipt_total_raw'] == '80.000' and result['requires_user_review'] is True
    assert all('purchase_not_confirmed_as_current_medication' in item['uncertain_fields'] for item in result['medications'])


def test_unreadable_words_never_become_products():
    faint = line(200, (0, 'xxxx'), (300, 'Viên'), confidence=20)
    assert [item['product_raw'] for item in extract_receipt(receipt(GROUP, ITEM, faint))['receipt_items']] == ['Vascam 5mg']


@pytest.mark.parametrize('words', [
    line(0, (0, 'BẢNG'), (60, 'KÊ'), (100, 'THU')), receipt(GROUP), receipt(ITEM)], ids=['no name column', 'no unit column', 'no item group'])
def test_incomplete_receipt_is_reported(words):
    with pytest.raises(ValueError):
        extract_receipt(words)
