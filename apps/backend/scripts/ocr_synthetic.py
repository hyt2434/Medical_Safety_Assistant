"""Generate labelled synthetic printed prescriptions for OCR evaluation.

All content is synthetic: medication names come from the project's approved
catalog snapshot (data/datasets/medications.csv), patient details are invented.
Images imitate phone captures (low resolution, tilt, perspective, shadow, blur,
JPEG) so the OCR pipeline can be measured against a known ground truth.

    python apps/backend/scripts/ocr_synthetic.py data/local/module1/eval/synthetic --count 48 --seed 7

Writes one PNG/JPG per case and manifest.json:
[{"id", "image", "layout", "profile", "expected": {"medications": [...]}}]
"""
import argparse
import json
import random
import re
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]
from apps.backend.api.medication_spelling import catalog_rows  # noqa: E402

FONTS = ['arial.ttf', 'times.ttf', 'tahoma.ttf', 'calibri.ttf', 'verdana.ttf']
ORAL = ('viên', 'dung dịch uống', 'hỗn dịch uống', 'cốm', 'siro', 'thuốc bột uống')
# phone_small imitates the 360-750 px wide photos seen in real uploads.
PROFILES = ('scan', 'phone_mild', 'phone_hard', 'phone_small')
# grid: bordered table with a separate strength column (Hàm lượng).
LAYOUTS = ('numbered', 'table', 'grid')
PATIENTS = ['Nguyễn Văn An', 'Trần Thị Bình', 'Lê Hoàng Cường', 'Phạm Thu Dung', 'Võ Minh Em']
DIAGNOSES = ['Viêm họng cấp', 'Tăng huyết áp', 'Đau dạ dày', 'Viêm mũi dị ứng', 'Đau lưng cơ năng']
TIMINGS = [('Sáng', 'Chiều'), ('Sáng', 'Tối'), ('Sáng', 'Trưa', 'Chiều'), ('Tối',), ('Sáng',)]


def font_path(name):
    path = Path('C:/Windows/Fonts') / name
    return str(path) if path.exists() else None


def unit_for(form):
    form = form.casefold()
    if 'viên' in form:
        return 'Viên'
    if 'cốm' in form or 'bột' in form:
        return 'Gói'
    return 'Chai'


def candidate_drugs():
    rows = []
    for row in catalog_rows():
        name, form = row['name'].strip(), row['form'].casefold()
        if not any(word in form for word in ORAL):
            continue
        if not 4 <= len(name) <= 28 or not re.match(r'^[A-Za-zÀ-ỹ]', name):
            continue
        rows.append(row)
    return rows


def prescription(rng, drugs):
    items = []
    for row in rng.sample(drugs, rng.randint(2, 5)):
        unit = unit_for(row['form'])
        days = rng.choice([5, 7, 10, 14])
        timing = rng.choice(TIMINGS)
        dose = rng.choice([1, 1, 1, 2]) if unit == 'Viên' else 1
        quantity = days * dose * len(timing)
        strength = row['strength'].replace(' ', '')
        # Do not repeat a strength that the brand name already contains.
        if strength and strength.casefold() in row['name'].replace(' ', '').casefold():
            strength = ''
        instructions = ', '.join(f'{t}: {dose} {unit.lower()}' for t in timing)
        items.append({'name': row['name'].strip(), 'strength': strength or None, 'unit': unit,
                      'quantity': str(quantity), 'instructions': f'Uống, {instructions}',
                      'catalog_id': row['id']})
    return items


def render(rng, items, layout):
    width, height = 1240, 1754  # A5 at 150 dpi, enlarged later by the capture profile
    paper = tuple(rng.randint(244, 255) for _ in range(3))
    image = Image.new('RGB', (width, height), paper)
    draw = ImageDraw.Draw(image)
    face = font_path(rng.choice(FONTS)) or font_path('arial.ttf')
    size = rng.randint(28, 34)
    font = ImageFont.truetype(face, size)
    bold = ImageFont.truetype(face, size + 8)
    small = ImageFont.truetype(face, size - 6)
    ink = (rng.randint(0, 40),) * 3
    y = 60

    def line(text, x=80, f=font, gap=1.6):
        nonlocal y
        draw.text((x, y), text, font=f, fill=ink)
        y += int(f.size * gap)

    line('SỞ Y TẾ TP. HỒ CHÍ MINH - PHÒNG KHÁM MẪU', gap=1.4)
    line('ĐƠN THUỐC', x=width // 2 - 110, f=bold, gap=1.8)
    line(f'Họ tên: {rng.choice(PATIENTS)}        Tuổi: {rng.randint(18, 80)}')
    line(f'Chẩn đoán: {rng.choice(DIAGNOSES)}', gap=2.0)
    if layout == 'numbered':
        line('Thuốc điều trị:', gap=1.8)
        for index, item in enumerate(items, 1):
            product = item['name'] + (f" {item['strength']}" if item['strength'] else '')
            draw.text((80, y), f'{index}. {product}', font=font, fill=ink)
            draw.text((width - 260, y), f"{item['quantity']} {item['unit']}", font=font, fill=ink)
            y += int(size * 1.4)
            line(item['instructions'], x=125, gap=1.9)
    elif layout == 'grid':
        columns = [70, 150, 640, 870, 990, width - 70]
        headers = ['STT', 'Tên thuốc', 'Hàm lượng', 'SL', 'ĐVT']
        row_height = int(size * 1.6)
        top = y
        for x, text in zip(columns, headers):
            draw.text((x + 10, y + 8), text, font=font, fill=ink)
        y += row_height
        for index, item in enumerate(items, 1):
            draw.line((columns[0], y, columns[-1], y), fill=ink, width=2)
            cells = [str(index), item['name'], item['strength'] or '', item['quantity'], item['unit']]
            for x, text in zip(columns, cells):
                draw.text((x + 10, y + 8), text, font=font, fill=ink)
            draw.text((columns[1] + 10, y + 8 + int(size * 1.3)), item['instructions'], font=small, fill=ink)
            y += int(row_height + size * 1.2)
        draw.line((columns[0], y, columns[-1], y), fill=ink, width=2)
        draw.rectangle((columns[0], top, columns[-1], y), outline=ink, width=2)
        for x in columns[1:-1]:
            draw.line((x, top, x, y), fill=ink, width=2)
        y += 30
    else:
        columns = [80, 160, 820, 960]
        headers = ['STT', 'Tên thuốc', 'Số lượng', 'ĐVT']
        for x, text in zip(columns, headers):
            draw.text((x, y), text, font=font, fill=ink)
        y += int(size * 1.3)
        draw.line((70, y, width - 70, y), fill=ink, width=2)
        y += 15
        for index, item in enumerate(items, 1):
            product = item['name'] + (f" {item['strength']}" if item['strength'] else '')
            for x, text in zip(columns, [str(index), product, item['quantity'], item['unit']]):
                draw.text((x, y), text, font=font, fill=ink)
            y += int(size * 1.35)
            line(item['instructions'], x=160, gap=1.8)
        draw.line((70, y, width - 70, y), fill=ink, width=2)
        y += 30
    line('Lời dặn: Tái khám khi hết thuốc hoặc khi có dấu hiệu bất thường.', gap=1.6)
    line(f'Ngày {rng.randint(1, 28)} tháng {rng.randint(1, 12)} năm 2026', x=width - 560)
    line('Bác sĩ khám bệnh', x=width - 470)
    return image


def capture(rng, image, profile):
    """Imitate a scan or a phone photo. Returns an RGB numpy array."""
    page = np.asarray(image)
    if profile == 'scan':
        return page
    h, w = page.shape[:2]
    margin = int(0.08 * w)
    canvas = cv2.copyMakeBorder(page, margin, margin, margin, margin, cv2.BORDER_CONSTANT,
                                value=[rng.randint(90, 160)] * 3)  # table surface around the sheet
    h, w = canvas.shape[:2]
    hard = profile == 'phone_hard'
    jitter = (0.035 if hard else 0.015) * w
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    dst = src + np.float32([[rng.uniform(-jitter, jitter), rng.uniform(-jitter, jitter)] for _ in range(4)])
    canvas = cv2.warpPerspective(canvas, cv2.getPerspectiveTransform(src, dst), (w, h),
                                 borderMode=cv2.BORDER_REPLICATE)
    small = profile == 'phone_small'
    angle = rng.uniform(-6, 6) if hard else rng.uniform(-2.5, 2.5)
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1)
    canvas = cv2.warpAffine(canvas, matrix, (w, h), borderMode=cv2.BORDER_REPLICATE)
    # Uneven lighting: a soft linear shadow across the page.
    gradient = np.linspace(rng.uniform(0.55 if hard else 0.8, 0.95), 1.0, w, dtype=np.float32)
    if rng.random() < 0.5:
        gradient = gradient[::-1]
    canvas = np.clip(canvas.astype(np.float32) * gradient[None, :, None], 0, 255).astype(np.uint8)
    canvas = cv2.GaussianBlur(canvas, (0, 0), rng.uniform(0.8, 1.4) if hard else rng.uniform(0.3, 0.7))
    if hard:
        noise = np.random.default_rng(rng.randint(0, 2**31)).normal(0, 6, canvas.shape)
        canvas = np.clip(canvas + noise, 0, 255).astype(np.uint8)
    target = rng.randint(380, 620) if small else rng.randint(720, 900) if hard else rng.randint(1000, 1100)
    scale = target / canvas.shape[1]
    canvas = cv2.resize(canvas, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    quality = rng.randint(60, 72) if hard else rng.randint(70, 82) if small else rng.randint(78, 88)
    ok, encoded = cv2.imencode('.jpg', cv2.cvtColor(canvas, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, quality])
    return cv2.cvtColor(cv2.imdecode(encoded, cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('output', type=Path)
    parser.add_argument('--count', type=int, default=45)
    parser.add_argument('--seed', type=int, default=7)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    drugs = candidate_drugs()
    args.output.mkdir(parents=True, exist_ok=True)
    manifest = []
    for index in range(args.count):
        layout = LAYOUTS[index % len(LAYOUTS)]
        profile = PROFILES[(index // len(LAYOUTS)) % len(PROFILES)]
        items = prescription(rng, drugs)
        pixels = capture(rng, render(rng, items, layout), profile)
        suffix = '.png' if profile == 'scan' else '.jpg'
        case_id = f'syn-{index:03d}-{layout}-{profile}'
        path = args.output / (case_id + suffix)
        # Phone profiles were already JPEG-degraded in capture(); save near-losslessly.
        Image.fromarray(pixels).save(path, **({'quality': 95} if suffix == '.jpg' else {}))
        manifest.append({'id': case_id, 'image': str(path.resolve()), 'layout': layout, 'profile': profile,
                         'expected': {'medications': items}})
    (args.output / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'Wrote {len(manifest)} synthetic prescriptions to {args.output}')


if __name__ == '__main__':
    main()
