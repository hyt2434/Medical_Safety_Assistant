"""Long-lived Tesseract.js session: same output as one-shot reads, parallel jobs, fallback."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFont

from module1_intake.ocr.application.tesseract import TesseractSession, run_ocr

SCRIPT = Path(__file__).resolve().parents[2] / 'src/module1_intake/ocr/node/local_ocr.cjs'
READY = shutil.which('node') and (SCRIPT.parent / 'ocr/node_modules/tesseract.js').exists()


def text_image(path, text):
    image = Image.new('RGB', (520, 70), 'white')
    ImageDraw.Draw(image).text((10, 15), text, font=ImageFont.load_default(size=30), fill='black')
    image.save(path)


@unittest.skipUnless(READY, 'Node.js or tesseract.js is not installed')
class TesseractSessionTests(unittest.TestCase):
    def test_session_matches_one_shot_and_runs_jobs_in_parallel(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            first, second = folder / 'first.png', folder / 'second.png'
            text_image(first, 'Paracetamol 500mg')
            text_image(second, 'Amoxicillin 250mg')
            run_ocr(SCRIPT, first, folder / 'one-shot.json', None, 60)
            with TesseractSession(SCRIPT) as session:
                errors = session.recognize_many([(first, folder / 'a.json', None), (second, folder / 'b.json', None)], 60)
                self.assertTrue(session.available)
            self.assertEqual(errors, [None, None])
            one_shot = json.loads((folder / 'one-shot.json').read_text(encoding='utf-8'))
            served = json.loads((folder / 'a.json').read_text(encoding='utf-8'))
            self.assertEqual(served['text'], one_shot['text'])
            self.assertEqual(served['words'], one_shot['words'])
            self.assertIn('Amoxicillin', json.loads((folder / 'b.json').read_text(encoding='utf-8'))['text'])

    def test_page_segmentation_mode_does_not_leak_between_jobs(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            image = folder / 'line.png'
            text_image(image, 'Paracetamol 500mg')
            with TesseractSession(SCRIPT, workers=1) as session:
                session.recognize(image, folder / 'psm7.json', {'psm': 7}, 60)
                session.recognize(image, folder / 'default.json', None, 60)
            self.assertEqual(json.loads((folder / 'psm7.json').read_text(encoding='utf-8'))['recognition_options'], {'psm': 7})
            self.assertEqual(json.loads((folder / 'default.json').read_text(encoding='utf-8'))['recognition_options'], {})


class FallbackTests(unittest.TestCase):
    def test_missing_script_falls_back_to_one_process_per_read(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            calls = []

            def recognize(command, **_kwargs):
                calls.append(command)
                Path(command[3]).write_text(json.dumps({'text': 'ok'}), encoding='utf-8')
                return subprocess.CompletedProcess(command, 0)

            with TesseractSession(folder / 'missing.cjs', startup_timeout=10) as session, \
                    patch('module1_intake.ocr.application.tesseract.subprocess.run', side_effect=recognize):
                errors = session.recognize_many([(folder / 'x.png', folder / 'x.json', {'psm': 6})], 10)
            self.assertEqual(errors, [None])
            self.assertEqual(len(calls), 1)
            self.assertEqual(json.loads(Path(calls[0][4]).read_text(encoding='utf-8')), {'psm': 6})
