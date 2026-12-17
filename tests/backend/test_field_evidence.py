"""Field evidence: where each extracted value was read on the page (synthetic OCR words)."""
from module1_intake.ocr.application.evidence import attach_field_evidence
from module1_intake.ocr.models.extraction import Extraction

IDENTITY = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]


def words(lines, low=()):
    """Each line is a list of (x, text) cells; tokens listed in low get confidence 40."""
    result = []
    for row, line in enumerate(lines):
        for x, cell in line:
            for token in cell.split():
                width = len(token) * 8
                result.append({'text': token, 'confidence': 40 if token in low else 92,
                               'bbox': {'x0': x, 'x1': x + width, 'y0': row * 30, 'y1': row * 30 + 14}})
                x += width + 8
    return result


def extraction(*medications):
    return Extraction.model_validate({'medications': list(medications)})


PAGE = [
    [(20, 'Đơn thuốc')],
    [(20, '1. TestAlpha 40mg'), (600, '20 Viên')],
    [(20, 'Uống, Sáng: 1 viên')],
    [(20, '2. TestBeta 5mg'), (600, '10 Viên')],
    [(20, 'Uống, Sáng: 1 viên')],
]
ALPHA = {'name_raw': 'TestAlpha', 'strength_raw': '40mg', 'quantity_raw': '20 Viên',
         'instructions_raw': 'Uống, Sáng: 1 viên', 'administrations': [{'timing_raw': 'Sáng', 'dose_raw': '1 viên'}]}
BETA = {'name_raw': 'TestBeta', 'strength_raw': '5mg', 'quantity_raw': '10 Viên',
        'instructions_raw': 'Uống, Sáng: 1 viên', 'administrations': [{'timing_raw': 'Sáng', 'dose_raw': '1 viên'}]}


def test_each_medication_takes_repeated_values_from_its_own_row():
    result = extraction(ALPHA, BETA)
    attach_field_evidence(result, words(PAGE), IDENTITY)
    alpha, beta = (m.field_evidence for m in result.medications)
    assert set(alpha) == {'name_raw', 'strength_raw', 'quantity_raw', 'instructions_raw', 'timing_raw'}
    # The same instruction text appears under both products: each uses the line below its own name.
    assert alpha['instructions_raw']['box']['top'] == 60
    assert beta['instructions_raw']['box']['top'] == 120
    assert alpha['quantity_raw']['box'] == {'left': 600, 'top': 30, 'right': 656, 'bottom': 44}
    assert all(e['match'] == 'exact' and not e['low_confidence'] for e in alpha.values())


def test_low_confidence_word_marks_only_its_field():
    result = extraction(ALPHA)
    attach_field_evidence(result, words(PAGE, low={'40mg'}), IDENTITY)
    evidence = result.medications[0].field_evidence
    assert evidence['strength_raw']['low_confidence'] is True
    assert evidence['strength_raw']['min_confidence'] == 40
    assert evidence['name_raw']['low_confidence'] is False


def test_boxes_are_mapped_to_full_image_coordinates():
    # OCR ran on a 2x upscaled crop whose top-left corner is (100, 50) in the full image.
    to_full = [[0.5, 0, 100], [0, 0.5, 50], [0, 0, 1]]
    result = extraction(ALPHA)
    attach_field_evidence(result, words(PAGE), to_full)
    assert result.medications[0].field_evidence['quantity_raw']['box'] == {'left': 400, 'top': 65, 'right': 428, 'bottom': 72}


def test_values_that_were_not_read_get_no_evidence():
    missing_name = {**BETA, 'name_raw': 'Không có trên ảnh'}
    changed_dose = {**ALPHA, 'quantity_raw': '30 Hộp'}
    result = extraction(changed_dose, missing_name)
    attach_field_evidence(result, words(PAGE), IDENTITY)
    alpha, beta = (m.field_evidence for m in result.medications)
    assert 'quantity_raw' not in alpha
    assert beta == {}


def test_small_reading_differences_are_located_as_approximate():
    result = extraction({**ALPHA, 'name_raw': 'TestAIpha'})
    attach_field_evidence(result, words(PAGE), IDENTITY)
    name = result.medications[0].field_evidence['name_raw']
    assert name['match'] == 'approximate'
    assert name['box']['top'] == 30


def test_no_words_leaves_evidence_empty():
    result = extraction(ALPHA)
    attach_field_evidence(result, [], IDENTITY)
    assert result.medications[0].field_evidence == {}
