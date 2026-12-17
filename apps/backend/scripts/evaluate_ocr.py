"""Measure the OCR pipeline end to end on a manifest of images.

Runs the same LocalOcrService as the API, so a before/after comparison measures
the real pipeline (preprocessing, Tesseract, parsers, rechecks). Artifacts go to
the output folder, never to data/local/module1/runs. Nothing leaves the machine.

Manifest: [{"id", "image", "profile"?, "layout"?, "expected"?: {"medications":
[{"name", "product"?, "strength"?, "quantity"?}]}}]. "product" is the whole
printed medication line; without it the line is "name strength". Cases without
"expected" are scored with label-free metrics only (structure, count, time).

    # labelled synthetic set
    python apps/backend/scripts/evaluate_ocr.py data/local/module1/eval/synthetic/manifest.json data/local/module1/eval/results/baseline-synthetic
    # build a manifest of the distinct images from earlier local runs (labels optional)
    python apps/backend/scripts/evaluate_ocr.py --from-runs data/local/module1/runs data/local/module1/eval/real-manifest.json

Outputs results.jsonl (may contain private OCR text: keep it under data/local)
and summary.json. The console only shows aggregate numbers.
"""
import argparse
import hashlib
import json
import statistics
import sys
import time
import unicodedata
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]


def norm(text):
    return ' '.join(unicodedata.normalize('NFC', text or '').casefold().split())


def compact(text):
    return norm(text).replace(' ', '')


def distance(a, b):
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        nxt = [i]
        for j, y in enumerate(b, 1):
            nxt.append(min(nxt[-1] + 1, row[j] + 1, row[j - 1] + (x != y)))
        row = nxt
    return row[-1]


def similarity(a, b):
    a, b = compact(a), compact(b)
    return 1 - distance(a, b) / max(len(a), len(b), 1)


def predicted_product(med):
    product = med.get('product_raw') or med.get('name_raw') or ''
    strength = med.get('strength_raw')
    if strength and compact(strength) not in compact(product):
        product = f'{product} {strength}'.strip()
    return product


def expected_product(item):
    if item.get('product'):
        return item['product']
    return ' '.join(part for part in (item['name'], item.get('strength')) if part)


def cer(target, text):
    target, text = compact(target), compact(text)
    return min(1.0, distance(target, text) / max(len(target), 1))


def score(expected, predicted):
    """Greedy one-to-one matching of expected and predicted medications."""
    pairs = sorted(((similarity(expected_product(e), predicted_product(p)), i, j)
                    for i, e in enumerate(expected) for j, p in enumerate(predicted)), reverse=True)
    used_e, used_p, matches = set(), set(), {}
    for sim, i, j in pairs:
        if sim < 0.6 or i in used_e or j in used_p:
            continue
        used_e.add(i), used_p.add(j)
        matches[i] = j
    name_exact = quantity_exact = quantity_labelled = 0
    cers = []
    for i, item in enumerate(expected):
        quantity_labelled += bool(item.get('quantity'))
        if i not in matches:
            cers.append(1.0)
            continue
        med = predicted[matches[i]]
        product = predicted_product(med)
        cers.append(cer(expected_product(item), product))
        name_exact += compact(item['name']) in compact(product)
        if item.get('quantity') and compact(item['quantity']) in compact(med.get('quantity_raw')):
            quantity_exact += 1
    return {'expected': len(expected), 'predicted': len(predicted), 'matched': len(matches),
            'name_exact': name_exact, 'quantity_exact': quantity_exact, 'quantity_labelled': quantity_labelled,
            'product_cer': sum(cers) / len(cers) if cers else None}


def run_case(case, artifact_root):
    from module1_intake.ocr.application.service import LocalOcrService, OcrError
    service = LocalOcrService()
    service.artifact_root = Path(artifact_root)
    started = time.perf_counter()
    result = {'id': case['id'], 'profile': case.get('profile', 'real'), 'layout': case.get('layout', 'real')}
    try:
        response = service.extract(case['image'])
    except OcrError as error:
        result.update(error=str(error), seconds=round(time.perf_counter() - started, 2))
        return result
    raw = response.extraction_run.raw_output
    parsed = raw.get('parsed', {})
    meds = parsed.get('medications', [])
    ocr = raw.get('ocr', {})
    words = ocr.get('words') or []
    result.update(
        seconds=round(time.perf_counter() - started, 2),
        structure=bool(meds or parsed.get('receipt_items')),
        medications=len(meds),
        action=(parsed.get('review_guidance') or {}).get('action'),
        reason=(parsed.get('review_guidance') or {}).get('reason'),
        selected_variant=(ocr.get('preprocessing') or {}).get('selected_variant'),
        page_confidence=ocr.get('confidence'),
        low_confidence_share=(sum((w.get('confidence') or 0) < 70 for w in words) / len(words)) if words else None,
        products=[predicted_product(m) for m in meds],
        quantities=[m.get('quantity_raw') for m in meds],
    )
    if case.get('expected'):
        result['score'] = score(case['expected']['medications'], meds)
    return result


def summarize(results):
    groups = defaultdict(list)
    for r in results:
        groups['ALL'].append(r)
        groups[f"profile={r['profile']}"].append(r)
        groups[f"layout={r['layout']}"].append(r)
    summary = {}
    for name, rows in sorted(groups.items()):
        ok = [r for r in rows if 'error' not in r]
        scored = [r['score'] for r in ok if 'score' in r]
        item_total = sum(s['expected'] for s in scored)
        entry = {
            'cases': len(rows),
            'errors': len(rows) - len(ok),
            'structure_rate': round(sum(r['structure'] for r in ok) / len(rows), 3) if rows else None,
            'median_seconds': statistics.median(r['seconds'] for r in rows) if rows else None,
            'median_page_confidence': statistics.median([r['page_confidence'] for r in ok if r.get('page_confidence') is not None] or [0]),
        }
        if scored and item_total:
            entry.update({
                'labelled_cases': len(scored),
                'exact_count_rate': round(sum(s['expected'] == s['predicted'] for s in scored) / len(scored), 3),
                'item_recall': round(sum(s['matched'] for s in scored) / item_total, 3),
                'item_precision': round(sum(s['matched'] for s in scored) / max(1, sum(s['predicted'] for s in scored)), 3),
                'name_exact_rate': round(sum(s['name_exact'] for s in scored) / item_total, 3),
                'quantity_exact_rate': round(sum(s['quantity_exact'] for s in scored)
                                             / max(1, sum(s.get('quantity_labelled', s['expected']) for s in scored)), 3),
                'mean_product_cer': round(statistics.mean(s['product_cer'] for s in scored), 3),
            })
        summary[name] = entry
    return summary


def build_runs_manifest(runs_dir, output):
    seen = {}
    for original in sorted(Path(runs_dir).glob('*/original.*')):
        digest = hashlib.sha256(original.read_bytes()).hexdigest()
        seen.setdefault(digest, original)
    manifest = [{'id': 'real-' + digest[:12], 'image': str(path.resolve()), 'profile': 'real', 'layout': 'real',
                 'expected': None} for digest, path in seen.items()]
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    Path(output).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'{len(manifest)} distinct images -> {output}. Fill "expected" to enable accuracy metrics.')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--from-runs', action='store_true', help='treat MANIFEST as a runs folder and write a manifest to OUTPUT')
    parser.add_argument('--jobs', type=int, default=2)
    parser.add_argument('--limit', type=int)
    args = parser.parse_args()
    if args.from_runs:
        return build_runs_manifest(args.manifest, args.output)
    cases = json.loads(args.manifest.read_text(encoding='utf-8'))[:args.limit]
    args.output.mkdir(parents=True, exist_ok=True)
    artifacts = (args.output / 'artifacts').resolve()
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        results = list(pool.map(run_case, cases, [str(artifacts)] * len(cases)))
    with (args.output / 'results.jsonl').open('w', encoding='utf-8') as handle:
        for r in results:
            handle.write(json.dumps(r, ensure_ascii=False) + '\n')
    summary = summarize(results)
    (args.output / 'summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    for name, entry in summary.items():
        print(name, json.dumps(entry))


if __name__ == '__main__':
    main()
