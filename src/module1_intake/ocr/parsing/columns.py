"""Prescription tables with printed column headings (No., name, strength, quantity, usage).

On a photo that is slightly tilted, a two-line usage cell is as high as the product next to it, so reading line by
line mixes the columns of two rows. Here each word belongs to the column whose heading is nearest. Rows end at
the blank space between two usage cells; a page where that space is unclear is not read here. Values stay literal OCR
text, and every field is flagged for review.
"""
import re
import statistics

from module1_intake.ocr.common.text_geometry import center, plain, reading_lines
from module1_intake.ocr.parsing.numbered import parse_timing_labels
from module1_intake.ocr.parsing.products import STRENGTH, parse_table_product
from module1_intake.ocr.parsing.rows import FOOTER, UNITS

HEADINGS = (('name', r'\bten\s+thuoc\b'), ('strength', r'\bham\s+luong\b'), ('quantity', r'\bso\s+luong\b|^sl$'),
            ('unit', r'\bdvt\b|\bdon\s+vi\b'), ('usage', r'\b(?:cach|lieu)\s+dung\b'))
BORDER = re.compile(r'^[\\|/\[\](){}_]+$')


def _headings(words, height):
    """Columns of the heading line as (kind, x0, x1), and the bottom of that line."""
    for first in (w for w in words if plain(w['text']) == 'ten'):
        line = sorted((w for w in words if abs(center(w) - center(first)) <= height and not BORDER.match(w['text'].strip())),
                      key=lambda w: w['bbox']['x0'])
        groups = []
        for word in line:
            if groups and word['bbox']['x0'] - groups[-1][-1]['bbox']['x1'] < height * 1.2:
                groups[-1].append(word)
            else:
                groups.append([word])
        columns = []
        for group in groups:
            text = plain(' '.join(w['text'] for w in group))
            kind = next((name for name, pattern in HEADINGS if re.search(pattern, text)), None)
            columns.append((kind, group[0]['bbox']['x0'], group[-1]['bbox']['x1']))
        kinds = [kind for kind, _, _ in columns if kind]
        if {'name', 'quantity', 'usage'} <= set(kinds) and len(kinds) == len(set(kinds)):
            return columns, max(w['bbox']['y1'] for w in line)
    return None


def _row_numbers(words, name_x, top, height):
    """The words 1, 2, 3 ... below each other, left of the name column. At least two rows are needed."""
    numbers = sorted((w for w in words if w['bbox']['x1'] < name_x and center(w) > top
                      and re.fullmatch(r'\d{1,2}[.)]?', w['text'].strip())), key=center)
    run = []
    for word in numbers:
        if run and abs(word['bbox']['x0'] - run[0]['bbox']['x0']) > height * 3:
            continue
        if int(re.match(r'\d+', word['text'].strip())[0]) != len(run) + 1:
            return []  # A number is missing, so a row may be missing.
        run.append(word)
    return run if len(run) >= 2 else []


def _row_limits(centers, usage, height):
    """Heights that separate the rows, or None when a usage line could belong to either neighbour."""
    lines = [statistics.mean(center(w) for w in line) for line in _text_lines(usage, height)]
    limits = []
    for number, following in zip(centers, centers[1:]):
        gaps = sorted(((b - a, (a + b) / 2) for a, b in zip(lines, lines[1:]) if b > number and a < following), reverse=True)
        if not gaps or not number < gaps[0][1] < following or len(gaps) > 1 and gaps[0][0] < gaps[1][0] * 1.5:
            return None
        limits.append(gaps[0][1])
    # Cells are aligned the same way in every row: by their first line or by their middle. Otherwise a line is misplaced.
    starts, middles, spacing = [], [], []
    for number, low, high in zip(centers, [float('-inf'), *limits], [*limits, float('inf')]):
        cell = [y for y in lines if low < y <= high]
        if not cell:
            return None
        spacing += [b - a for a, b in zip(cell, cell[1:])]
        starts.append(cell[0] - number)
        middles.append((cell[0] + cell[-1]) / 2 - number)
    if min(max(offsets) - min(offsets) for offsets in (starts, middles)) > height:
        return None
    if spacing and max(spacing) > min(spacing) * 1.4:
        return None  # Uneven lines: one was not read, or it belongs to another cell.
    return limits


def extract_column_table(words):
    words = [w for w in words if w['text'].strip()]
    if not words:
        return None
    height = statistics.median(max(1, w['bbox']['y1'] - w['bbox']['y0']) for w in words)
    found = _headings(words, height)
    if found is None:
        return None
    columns, top = found
    name_x = next(x0 for kind, x0, _ in columns if kind == 'name')
    numbers = _row_numbers(words, name_x - height, top, height)
    if not numbers:
        return None
    centers = [center(w) for w in numbers]
    half = (centers[-1] - centers[-2]) / 2
    footer = min((min(w['bbox']['y0'] for w in line) for line in _text_lines([w for w in words if center(w) > centers[-1] + height], height)
                  if FOOTER.match(plain(' '.join(w['text'] for w in line)).strip(' -|:'))), default=float('inf'))
    last = centers[-1] + half

    def column(word):
        x0, x1 = word['bbox']['x0'], word['bbox']['x1']
        return min(columns, key=lambda c: max(c[1] - x1, x0 - c[2], 0))[0]

    # A medicine below the last number that was read must not be lost, so such a page is left to the other parsers.
    if any(last < center(w) < min(footer, last + 3 * half) and column(w) in ('name', 'strength', 'quantity')
           and not BORDER.match(w['text'].strip()) and w['bbox']['x0'] >= name_x - height * 3 for w in words):
        return None
    usage = [w for w in words if top < center(w) < footer and column(w) == 'usage' and not BORDER.match(w['text'].strip())]
    kept = [w for w in usage if center(w) <= last]
    # Usage that goes on below the last row would be cut off.
    if kept and any(last < center(w) <= max(map(center, kept)) + height * 3 for w in usage) and footer == float('inf'):
        return None
    middles = _row_limits(centers, kept if footer == float('inf') else usage, height)
    if middles is None:
        return None
    limits = [top, *middles, last if footer == float('inf') else footer]

    medications = []
    for number, start, end in zip(numbers, limits, limits[1:]):
        row = [w for w in words if start < center(w) <= end and w is not number and w['bbox']['x0'] > number['bbox']['x1']]
        cells = {kind: '\n'.join(filter(None, (_without_border(line) for line in reading_lines(
            [w for w in row if column(w) == kind], height * .6)))) for kind, _, _ in columns if kind}
        product = ' '.join(filter(None, (cells['name'], cells.get('strength'))))
        quantity = ' '.join(filter(None, (cells['quantity'], cells.get('unit')))).replace('\n', ' ')
        dispensed = re.search(r'\d', quantity) and any(plain(t).strip('.,:;') in UNITS for t in quantity.split())
        if sum(c.isalpha() for c in cells['name']) < 3 or not (dispensed or re.search(STRENGTH, product, re.I)):
            return None  # Not a medication table, or a row that cannot be read: leave it to the other parsers.
        fields, flags = parse_table_product(product)
        usage = cells['usage'] or None
        medications.append({
            **fields, 'product_raw': product, 'quantity_raw': quantity or None, 'instructions_raw': usage,
            'administrations': parse_timing_labels(usage or ''),
            'evidence_text': '\n'.join(reading_lines([number, *row], height * .6)), 'product_parser': 'column_table',
            'schedule_requires_review': True,
            'uncertain_fields': list(dict.fromkeys(flags + ['name_raw', 'strength_raw', 'quantity_raw',
                                                            'instructions_raw', 'ocr_low_confidence'])),
        })
    return {'medications': medications, 'requires_user_review': True,
            'review_guidance': {'action': 'CONFIRM_FIELDS', 'reason': 'FALLBACK_LAYOUT',
                                'message': 'Đã tách bản nháp theo từng cột của bảng thuốc. Hãy đối chiếu đủ số thuốc, tên, '
                                           'hàm lượng, số lượng và liều với ảnh gốc.'},
            'warnings': ['Bố cục không khớp mẫu toa đã biết; bảng được đọc theo tiêu đề cột và số thứ tự. '
                         'Đây là bản chép OCR, không tự sửa tên hoặc suy đoán liều.']}


def _text_lines(words, height):
    """Lines from top to bottom, as lists of words from left to right."""
    lines = []
    for word in sorted(words, key=center):
        if lines and center(word) - center(lines[-1][-1]) <= height * .6:
            lines[-1].append(word)
        else:
            lines.append([word])
    return [sorted(line, key=lambda w: w['bbox']['x0']) for line in lines]


def _without_border(line):
    """Drop table borders at the ends of a cell. Inside the text "|" may be a misread digit, so it stays visible."""
    tokens = line.split()
    while tokens and BORDER.match(tokens[0]):
        tokens.pop(0)
    while tokens and BORDER.match(tokens[-1]):
        tokens.pop()
    return ' '.join(tokens)
