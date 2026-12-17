"""Generic row parser: accepted layouts and safety cases (synthetic OCR evidence)."""
from module1_intake.ocr.parsing.dispatcher import extract_printed_prescription
from module1_intake.ocr.parsing.rows import extract_row_anchored


def evidence(lines, height=14):
    """Each line is a string, or a list of (x, text) cells for columns."""
    words = []
    for row, line in enumerate(lines):
        cells = [(20, line)] if isinstance(line, str) else line
        for x, cell in cells:
            for token in cell.split():
                width = len(token) * 8
                words.append({'text': token, 'confidence': 90,
                              'bbox': {'x0': x, 'x1': x + width, 'y0': row * 30, 'y1': row * 30 + height}})
                x += width + 8
    return words


def test_numbered_rows_with_quantity_column_and_usage():
    result = extract_row_anchored(evidence([
        'Thuốc điều trị:',
        [(20, '1. TestAlpha 40mg'), (600, '20 Viên')], 'Uống, Sáng: 1 viên, Tối: 1 viên',
        [(20, '2. TestBeta 5mg'), (600, '10 Viên')], 'Uống, Sáng: 1 viên',
        'Lời dặn: tái khám sau 10 ngày']))
    meds = result['medications']
    assert [m['product_raw'] for m in meds] == ['TestAlpha 40mg', 'TestBeta 5mg']
    assert [m['quantity_raw'] for m in meds] == ['20 Viên', '10 Viên']
    assert meds[0]['instructions_raw'] == 'Uống, Sáng: 1 viên, Tối: 1 viên'
    assert [a['timing_normalized'] for a in meds[0]['administrations']] == ['morning', 'evening']
    assert all(m['product_parser'] == 'row_anchored' for m in meds)
    assert all({'name_raw', 'quantity_raw', 'instructions_raw'} <= set(m['uncertain_fields']) for m in meds)
    assert result['review_guidance']['action'] == 'CONFIRM_FIELDS'


def test_ocr_confused_ordinals_and_border_noise():
    meds = extract_row_anchored(evidence([
        [(20, '\\ l. TestAlpha 40mg'), (600, '20 Viên')], 'Ngày uống 2 lần, mỗi lần 1 viên',
        [(20, '| 2. TestBeta 5mg'), (600, '10 Gói')], 'Ngày uống 1 lần, mỗi lần 1 gói']))['medications']
    assert [m['product_raw'] for m in meds] == ['TestAlpha 40mg', 'TestBeta 5mg']


def test_multiplier_quantity_is_not_part_of_the_product():
    meds = extract_row_anchored(evidence([
        '1. TestAlpha 120mg x 10 ngày = 20 Viên', 'Uống, Sáng: 1 viên, Tối: 1 viên',
        '2. TestBeta 30mg x 10 ngày = 10 Viên', 'Uống, Sáng: 1 viên']))['medications']
    assert [m['product_raw'] for m in meds] == ['TestAlpha 120mg', 'TestBeta 30mg']
    assert [m['quantity_raw'] for m in meds] == ['= 20 Viên', '= 10 Viên']


def test_text_from_a_neighbouring_page_stays_out_of_the_product():
    meds = extract_row_anchored(evidence([
        [(20, '1/ TestAlpha 5mg'), (420, 'X 60 Viên'), (900, 'neighbour page words')],
        [(40, 'uống ngày 2 viên chia 2 lần'), (900, 'more neighbour text')],
        [(20, '2/ TestBeta 250mg'), (420, 'X 60 Viên'), (900, 'neighbour page')],
        [(40, 'uống ngày 2 viên chia 2 lần')]]))['medications']
    assert [m['product_raw'] for m in meds] == ['TestAlpha 5mg', 'TestBeta 250mg']
    assert meds[0]['instructions_raw'] == 'uống ngày 2 viên chia 2 lần'


def test_patient_labels_and_numbered_advice_are_not_medication():
    assert extract_row_anchored(evidence([
        'Họ tên: Bệnh nhân mẫu', 'Chẩn đoán: Viêm họng 1 2',
        '1. Uống thuốc đúng giờ', '2. Uống nhiều nước', '3. Tái khám khi có bất thường'])) is None


def test_numbered_measurements_without_usage_or_quantity_are_rejected():
    assert extract_row_anchored(evidence(['1. Xét nghiệm 40mg', '2. Báo cáo 5mg'])) is None
    assert extract_row_anchored(evidence(['1. TestAlpha 40mg', '2. TestBeta 5mg'])) is None


def test_single_medication_needs_strong_row_evidence():
    single = extract_row_anchored(evidence([
        [(20, '1. TestAlpha 40mg'), (600, '14 Viên')], 'Uống, Sáng: 1 viên']))
    assert len(single['medications']) == 1
    assert extract_row_anchored(evidence(['1. TestAlpha', 'Ghi chú khác'])) is None


def test_rows_stop_at_the_footer():
    meds = extract_row_anchored(evidence([
        [(20, '1. TestAlpha 40mg'), (600, '20 Viên')], 'Uống, Sáng: 1 viên',
        [(20, '2. TestBeta 5mg'), (600, '10 Viên')], 'Uống, Tối: 1 viên',
        'Lời dặn:', [(20, '3. TestGamma 10mg'), (600, '5 Viên')], 'Uống khi đau']))['medications']
    assert len(meds) == 2


def test_dispatcher_uses_rows_before_the_old_usage_fallback():
    result = extract_printed_prescription({'words': evidence([
        [(20, '1/ TestAlpha 5mg (IngredientAlpha 5mg)'), (520, 'X 60 Viên'), (900, 'other page text')],
        'uống ngày 2 viên chia 2 lần',
        [(20, '2/ TestBeta 250mg'), (520, 'X 60 Viên'), (900, 'other page')],
        'uống ngày 2 viên chia 2 lần'])})
    assert {m['product_parser'] for m in result['medications']} == {'row_anchored'}
    assert result['medications'][0]['product_raw'] == 'TestAlpha 5mg (IngredientAlpha 5mg)'
