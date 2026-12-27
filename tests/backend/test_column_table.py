"""Prescription tables read by column heading and row number (synthetic OCR evidence)."""
import pytest

from module1_intake.ocr.parsing.columns import extract_column_table
from module1_intake.ocr.parsing.dispatcher import extract_printed_prescription

HEADING = [(20, 'STT'), (120, 'Tên thuốc'), (320, 'Hàm lượng'), (480, 'Số lượng'), (700, 'Cách dùng')]


def cell(x, y, text):
    words = []
    for token in text.split():
        words.append({'text': token, 'confidence': 90, 'bbox': {'x0': x, 'x1': x + len(token) * 8, 'y0': y, 'y1': y + 14}})
        x += len(token) * 8 + 6
    return words


def row(y, number, name, strength, quantity, *usage):
    """A photo that is tilted: columns on the right sit higher, and usage takes two lines."""
    return [*cell(24, y + 6, number), *cell(125, y + 5, name), *cell(330, y + 3, strength), *cell(490, y + 2, quantity),
            *(w for line, text in enumerate(usage) for w in cell(640, y - 6 + line * 20, text))]


def page(*rows, heading=HEADING, below='Lời dặn: tái khám khi cần', below_y=300):
    return [*(w for x, text in heading for w in cell(x, 0, text)), *(w for r in rows for w in r), *cell(20, below_y, below)]


AMLO = row(60, '1', 'Amlodipine', '5 mg', '30 viên', 'Uống 1 viên mỗi ngày', 'vào buổi sáng.')
SIMVA_CELLS = ('2', 'Simvastatin', '20mg', '30 viên', 'Uống 1 viên mỗi ngày', 'vào buổi tối.')
SIMVA = row(130, *SIMVA_CELLS)
FOUR_LINES_LAST = row(130, '2', 'Simvastatin', '20mg', '30 viên', 'Uống 1 viên', 'mỗi ngày', 'vào buổi tối', 'trong 30 ngày')
METFO = row(200, '3', 'Metformin', '500mg', '60 viên', 'Uống 1 viên', 'sau ăn.')


def test_a_tilted_table_keeps_every_medicine_with_its_own_usage():
    medications = extract_printed_prescription({'words': page(AMLO, SIMVA)})['medications']
    assert [(m['name_raw'], m['strength_raw'], m['quantity_raw'], m['instructions_raw']) for m in medications] == [
        ('Amlodipine', '5 mg', '30 viên', 'Uống 1 viên mỗi ngày\nvào buổi sáng.'),
        ('Simvastatin', '20mg', '30 viên', 'Uống 1 viên mỗi ngày\nvào buổi tối.')]
    assert all({'name_raw', 'strength_raw', 'quantity_raw', 'instructions_raw'} <= set(m['uncertain_fields']) for m in medications)


def test_borders_are_dropped_but_a_possible_digit_stays_visible():
    line = row(60, '1', '| Amlodipine', '5 mg |', '30 viên', '| Uống | viên mỗi ngày |')
    first = extract_column_table(page(line, SIMVA))['medications'][0]
    assert first['product_raw'] == 'Amlodipine 5 mg' and first['instructions_raw'] == 'Uống | viên mỗi ngày'


@pytest.mark.parametrize('words', [
    page(AMLO),  # One row is too little evidence for a table.
    page(AMLO, METFO),  # Row 2 was not read.
    page(AMLO, SIMVA, [w for w in METFO if w['text'] != '3']),  # The number of the last row was not read.
    page(AMLO, SIMVA, heading=HEADING[:3]),
    page(row(60, '1', 'Glucose', '', '5'), row(130, '2', 'Cholesterol', '', '6')),
    [],
])
def test_a_page_that_may_lose_a_medicine_is_left_to_the_other_parsers(words):
    assert extract_column_table(words) is None


FOUR_LINES = row(60, '1', 'Amlodipine', '5 mg', '30 viên', 'Uống 1 viên', 'mỗi ngày', 'vào buổi sáng', 'trong 30 ngày')


def test_a_long_usage_cell_stays_with_its_own_medicine():
    first, second = extract_column_table(page(FOUR_LINES, row(150, *SIMVA_CELLS)))['medications']
    assert first['instructions_raw'].endswith('trong 30 ngày')
    assert second['instructions_raw'] == 'Uống 1 viên mỗi ngày\nvào buổi tối.'


@pytest.mark.parametrize('words', [
    page(FOUR_LINES, row(140, *SIMVA_CELLS)),  # No clear space between the two usage cells.
    # The two middle lines were not read, so the last line looks like the start of the next cell.
    page([w for w in FOUR_LINES if w['text'] not in ('mỗi', 'ngày', 'vào', 'buổi', 'sáng')], row(150, *SIMVA_CELLS)),
    page(row(60, '1', 'Amlodipine', '5 mg', '30 viên'), row(130, *SIMVA_CELLS)),  # Whose usage is it?
    page(AMLO, FOUR_LINES_LAST, below='', below_y=400),  # The usage of the last row goes on.
])
def test_usage_that_may_belong_to_another_medicine_is_not_assigned(words):
    assert extract_column_table(words) is None


def test_the_advice_below_the_table_is_not_part_of_the_last_medicine():
    last = extract_column_table(page(AMLO, SIMVA, METFO))['medications'][-1]
    assert last['instructions_raw'] == 'Uống 1 viên\nsau ăn.' and 'Lời dặn' not in last['evidence_text']
