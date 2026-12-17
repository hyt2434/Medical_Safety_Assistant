import tempfile
import unittest
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import numpy as np
from module1_intake.ocr.imaging.preprocessing import preprocess_document, remove_table_lines
from module1_intake.ocr.application.selection import choose_variant, extraction_quality, cv_selection_blockers
from module1_intake.ocr.models.extraction import Extraction, Medication


def text_page(path, size, angle=0):
    """A 600x800 page of printed lines; optionally rotated like a tilted photo."""
    page = Image.new('L', (600, 800), 255)
    draw = ImageDraw.Draw(page)
    font = ImageFont.load_default(size=size)
    for row in range(40, 760, int(size * 1.8)):
        draw.text((30, row), 'Paracetamol 500mg Uong sang 1 vien', font=font, fill=0)
    if angle:
        page = page.rotate(angle, fillcolor=255)
    page.save(path)


class PreprocessingTests(unittest.TestCase):
    def test_gain_cannot_replace_missing_schedule_or_route(self):
        old = Extraction.model_validate({'medications': [{'name_raw': 'A', 'route_raw': 'Xịt',
            'administrations': [{'timing_raw': 'Sáng', 'dose_raw': '1'}]}]})
        new = Extraction(medications=[Medication(name_raw='A', strength_raw='10mg')])
        reasons = cv_selection_blockers(old, new)
        self.assertIn('medication_1:route_raw_changed_or_missing', reasons)
        self.assertIn('medication_1:schedule_changed_or_missing', reasons)

    def test_name_change_blocked_and_addition_allowed(self):
        old = Extraction(medications=[Medication(name_raw='A')])
        new = Extraction(medications=[Medication(name_raw='¡ A', strength_raw='10mg')])
        self.assertTrue(cv_selection_blockers(old, new))
        new.medications[0].name_raw = 'A'
        self.assertEqual(cv_selection_blockers(old, new), [])

    def test_changed_dose_blocked(self):
        old = Extraction.model_validate({'medications': [{'administrations': [{'timing_raw': 'Chiêu', 'dose_raw': '1'}]}]})
        new = old.model_copy(deep=True)
        new.medications[0].administrations[0].dose_raw = '2'
        self.assertTrue(cv_selection_blockers(old, new))
    def test_small_text_is_upscaled_and_mapped(self):
        with tempfile.TemporaryDirectory() as folder:
            source, target = Path(folder)/'in.png', Path(folder)/'out.png'
            text_page(source, size=12)
            result = preprocess_document(source, target)
            scale = result['source_to_output'][0][0]
            self.assertIn('upscale', result['operations'])
            self.assertGreater(scale, 1.5)
            with Image.open(target) as output:
                self.assertEqual(output.mode, 'L')
                self.assertEqual(list(output.size), result['output_size'])
                self.assertAlmostEqual(output.width, 600 * scale, delta=1)
            self.assertEqual(result['deskew'], 'not_applied')
            self.assertEqual(result['page_crop'], 'disabled_to_preserve_content')

    def test_blank_page_is_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            source, target = Path(folder)/'in.png', Path(folder)/'out.png'
            Image.new('RGB', (600, 800), 'white').save(source)
            result = preprocess_document(source, target)
            self.assertEqual(result['output_size'], [600, 800])
            self.assertEqual(result['source_to_output'], [[1, 0, 0], [0, 1, 0], [0, 0, 1]])

    def test_tilted_page_is_deskewed_without_cropping(self):
        with tempfile.TemporaryDirectory() as folder:
            source, target = Path(folder)/'in.png', Path(folder)/'out.png'
            text_page(source, size=30, angle=4)
            result = preprocess_document(source, target)
            self.assertIn('deskew', result['operations'])
            self.assertAlmostEqual(abs(result['deskew']['angle_degrees']), 4, delta=0.5)
            # The rotated canvas grows, so no corner of the page is cut off.
            self.assertGreater(result['output_size'][0], 600)
            self.assertGreater(result['output_size'][1], 800)

    def test_large_image_not_upscaled(self):
        with tempfile.TemporaryDirectory() as folder:
            source, target = Path(folder)/'in.png', Path(folder)/'out.png'
            Image.new('RGB', (2000, 2000), 'white').save(source)
            result = preprocess_document(source, target)
            self.assertEqual(result['output_size'], [2000, 2000])

    def test_quality_is_structural_not_confidence(self):
        missing = Extraction(medications=[Medication(name_raw='A')])
        complete = Extraction(medications=[Medication(name_raw='A', strength_raw='10mg')])
        self.assertGreater(extraction_quality(complete), extraction_quality(missing))

    def test_variant_with_more_items_is_chosen(self):
        one = Extraction(medications=[Medication(name_raw='A')])
        two = Extraction(medications=[Medication(name_raw='A'), Medication(name_raw='B')])
        self.assertTrue(choose_variant(one, two)[0])
        self.assertFalse(choose_variant(two, one)[0])

    def test_equal_count_with_changed_value_keeps_original(self):
        old = Extraction(medications=[Medication(name_raw='A')])
        new = Extraction(medications=[Medication(name_raw='B', strength_raw='10mg')])
        use_candidate, blockers = choose_variant(old, new)
        self.assertFalse(use_candidate)
        self.assertTrue(blockers)

    def test_table_rules_are_removed_but_text_is_kept(self):
        page = Image.new('L', (900, 500), 255)
        draw = ImageDraw.Draw(page)
        font = ImageFont.load_default(size=30)
        for y in (50, 150, 250, 350):
            draw.line((40, y, 860, y), fill=0, width=3)
        for x in (40, 200, 860):
            draw.line((x, 50, x, 350), fill=0, width=3)
        draw.text((220, 90), 'TestAlpha 40mg', font=font, fill=0)
        gray = np.asarray(page)
        cleaned, removed = remove_table_lines(gray, text_px=30)
        self.assertTrue(removed)
        self.assertGreater(cleaned[150, 500], 200)  # a horizontal rule is gone
        self.assertGreater(cleaned[300, 200], 200)  # a vertical rule is gone
        text = (slice(85, 130), slice(215, 560))
        self.assertTrue(np.array_equal(cleaned[text], gray[text]))  # glyphs untouched

    def test_plain_text_page_has_no_rules_to_remove(self):
        with tempfile.TemporaryDirectory() as folder:
            source, target = Path(folder)/'in.png', Path(folder)/'out.png'
            text_page(source, size=30)
            result = preprocess_document(source, target)
            self.assertNotIn('table_lines_removed', result['operations'])

