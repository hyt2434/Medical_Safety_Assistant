"""Image build step: materialize the Tesseract models inside the image.

local_ocr.cjs copies the packaged vie/eng weights into ocr/node/ocr/tessdata and tesseract.js
writes its decompressed cache beside them on the first recognition. Doing one synthetic
recognition at build time leaves both in the image, so the running container never writes
into its source tree and can use a read-only root filesystem. The rendered text is synthetic.
"""
from pathlib import Path
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'src/module1_intake/ocr/node/local_ocr.cjs'
TESSDATA = SCRIPT.parent / 'ocr/tessdata'
EXPECTED = ('vie.traineddata.gz', 'eng.traineddata.gz', 'vie.traineddata', 'eng.traineddata')


def main():
    with tempfile.TemporaryDirectory(prefix='msa-ocr-build-') as folder:
        image, output = Path(folder) / 'synthetic.png', Path(folder) / 'synthetic.json'
        picture = Image.new('RGB', (480, 120), 'white')
        ImageDraw.Draw(picture).text((20, 40), 'OCR BUILD CHECK 500 mg', fill='black', font_size=36)
        picture.save(image)
        subprocess.run(['node', str(SCRIPT), str(image), str(output)], check=True, timeout=300)
        if not output.read_text(encoding='utf-8').strip():
            raise SystemExit('OCR warm-up produced no result')
    missing = [name for name in EXPECTED if not (TESSDATA / name).is_file()]
    if missing:
        raise SystemExit('Tesseract models not materialized: ' + ', '.join(missing))
    print('OCR models ready:', ', '.join(f'{p.name} {p.stat().st_size}' for p in sorted(TESSDATA.iterdir())))


if __name__ == '__main__':
    sys.exit(main())
