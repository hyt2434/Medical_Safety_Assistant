"""Compare Tesseract with VietOCR recognition on the same text lines.

Experiment only (see OCR-31 in docs/ocr-development-log.md); the API keeps
Tesseract. Line boxes come from Tesseract on both OCR variants (normalized and
deskew/upscale). Each line is split at wide gaps (columns), cropped and read
again by VietOCR. For every labelled medication, the best-matching line (or
pair of adjacent lines) gives a recognition-only CER, independent of parsers.

VietOCR needs PyTorch, so it runs in a separate, gitignored environment:

    uv venv --python 3.12 tmp/vietocr-venv
    uv pip install --python tmp/vietocr-venv/Scripts/python.exe torch torchvision --index-url https://download.pytorch.org/whl/cu124
    uv pip install --python tmp/vietocr-venv/Scripts/python.exe vietocr pydantic
    tmp/vietocr-venv/Scripts/python.exe apps/backend/scripts/compare_vietocr.py data/local/module1/eval/real-manifest.json data/local/module1/eval/results/vietocr-real

The first run downloads the VietOCR config and weights from vocr.vn (Apache-2.0
code). Prescription images are never uploaded. The console prints aggregates
only; per-line text stays in the output folder under data/local.
"""
import argparse
import json
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / 'src'), str(Path(__file__).parent)]
from evaluate_ocr import compact, distance, expected_product  # noqa: E402
from module1_intake.ocr.imaging.input import prepare_image  # noqa: E402
from module1_intake.ocr.imaging.preprocessing import preprocess_document  # noqa: E402

NODE_OCR = ROOT / 'src/module1_intake/ocr/node/local_ocr.cjs'


def center(word):
    return (word['bbox']['y0'] + word['bbox']['y1']) / 2


def group_lines(words):
    words = [w for w in words if w['text'].strip()]
    if not words:
        return [], 1
    height = statistics.median(max(1, w['bbox']['y1'] - w['bbox']['y0']) for w in words)
    lines = []
    for word in sorted(words, key=center):
        if not lines or abs(center(word) - statistics.median(center(w) for w in lines[-1])) > height * .6:
            lines.append([word])
        else:
            lines[-1].append(word)
    return [sorted(line, key=lambda w: w['bbox']['x0']) for line in lines], height


def segments(words):
    """Lines split at gaps of 2.5 text heights, so each crop holds one column."""
    lines, height = group_lines(words)
    result = []
    for line in lines:
        current = [line[0]]
        for word in line[1:]:
            if word['bbox']['x0'] - current[-1]['bbox']['x1'] >= height * 2.5:
                result.append(current)
                current = [word]
            else:
                current.append(word)
        result.append(current)
    return result


def box(segment, size, pad=True):
    x0 = min(w['bbox']['x0'] for w in segment)
    y0 = min(w['bbox']['y0'] for w in segment)
    x1 = max(w['bbox']['x1'] for w in segment)
    y1 = max(w['bbox']['y1'] for w in segment)
    if not pad:
        return x0, y0, x1, y1
    h = y1 - y0
    return max(0, x0 - int(h * .3)), max(0, y0 - int(h * .25)), min(size[0], x1 + int(h * .3)), min(size[1], y1 + int(h * .25))


def line_texts(segs_with_text):
    """Reading lines from (segment, text) pairs, plus adjacent pairs for wrapped products."""
    rows = []
    for segment, text in segs_with_text:
        y = statistics.median(center(w) for w in segment)
        h = statistics.median(w['bbox']['y1'] - w['bbox']['y0'] for w in segment)
        x = min(w['bbox']['x0'] for w in segment)
        if rows and abs(rows[-1][0] - y) <= h * .6:
            rows[-1][1].append((x, text))
        else:
            rows.append([y, [(x, text)]])
    texts = [' '.join(t for _, t in sorted(parts)) for _, parts in rows]
    return texts + [a + ' ' + b for a, b in zip(texts, texts[1:])]


def best_cer(target, candidates):
    t = compact(target)
    best = 1.0
    for candidate in candidates:
        c = compact(candidate)
        if len(c) < len(t):
            d = distance(t, c)
        else:
            d = min(distance(t, c[i:i + len(t)]) for i in range(len(c) - len(t) + 1))
        best = min(best, d / max(1, len(t)))
    return best


def tesseract_words(image):
    with tempfile.TemporaryDirectory() as folder:
        output = Path(folder) / 'ocr.json'
        subprocess.run(['node', str(NODE_OCR), str(image), str(output)], check=True, capture_output=True)
        return json.loads(output.read_text(encoding='utf-8'))['words']


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--model', default='vgg_transformer')
    parser.add_argument('--device', default='cuda:0')
    args = parser.parse_args()
    from vietocr.tool.config import Cfg
    from vietocr.tool.predictor import Predictor
    config = Cfg.load_config_from_name(args.model)
    config['device'] = args.device
    config['cnn']['pretrained'] = False
    predictor = Predictor(config)

    cases = [c for c in json.loads(args.manifest.read_text(encoding='utf-8')) if c.get('expected')]
    args.output.mkdir(parents=True, exist_ok=True)
    rows, seconds = [], {'tesseract': [], 'vietocr': []}
    for case in cases:
        engines = {'tesseract': [], 'vietocr': []}
        with tempfile.TemporaryDirectory() as folder:
            normalized = Path(folder) / 'normalized.png'
            prepare_image(case['image'], normalized)
            processed = Path(folder) / 'preprocessed.png'
            preprocess_document(normalized, processed)
            for image_path in (normalized, processed):
                started = time.perf_counter()
                words = tesseract_words(image_path)
                seconds['tesseract'].append(time.perf_counter() - started)
                segs = segments(words)
                image = Image.open(image_path).convert('RGB')
                crops = [image.crop(box(s, image.size)) for s in segs]
                started = time.perf_counter()
                texts = predictor.predict_batch(crops) if crops else []
                seconds['vietocr'].append(time.perf_counter() - started)
                engines['tesseract'].append(line_texts([(s, ' '.join(w['text'] for w in s)) for s in segs]))
                engines['vietocr'].append(line_texts(list(zip(segs, texts))))
        for item in case['expected']['medications']:
            target = expected_product(item)
            row = {'id': case['id'], 'profile': case.get('profile'), 'layout': case.get('layout')}
            for engine, variants in engines.items():
                row[engine] = {'cer': [best_cer(target, lines) for lines in variants],
                               'name_found': [any(compact(item['name']) in compact(t) for t in lines) for lines in variants]}
            rows.append(row)
    with (args.output / 'items.jsonl').open('w', encoding='utf-8') as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + '\n')
    summary = {'items': len(rows)}
    for engine in ('tesseract', 'vietocr'):
        summary[engine] = {
            'cer_best_of_variants': round(statistics.mean(min(r[engine]['cer']) for r in rows), 3),
            'name_found_any_variant': round(statistics.mean(any(r[engine]['name_found']) for r in rows), 3),
            'median_seconds_per_variant': round(statistics.median(seconds[engine]), 2),
        }
    summary['oracle_cer_both_engines'] = round(statistics.mean(
        min(min(r['tesseract']['cer']), min(r['vietocr']['cer'])) for r in rows), 3)
    (args.output / 'summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    print(json.dumps(summary))


if __name__ == '__main__':
    main()
