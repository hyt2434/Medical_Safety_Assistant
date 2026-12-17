"""Layout-independent fallback: medication rows anchored by row evidence.

The specialised parsers each expect one printed template (exact headings, "x"
quantity markers, fixed header words). This parser only assumes what most
printed prescriptions share: one medication per row, usually with an ordinal,
a strength, a quantity with a unit, and usage lines below it.

A row is accepted only with at least two independent signals, so numbered
advice ("Lời dặn: 1. Uống thuốc đúng giờ") is not read as medication. Values
stay literal OCR text; nothing is corrected or looked up, and every field is
flagged for review.
"""
import re
import statistics

from module1_intake.ocr.common.text_geometry import center, plain
from module1_intake.ocr.parsing.numbered import parse_timing_labels
from module1_intake.ocr.parsing.products import STRENGTH, parse_table_product

UNITS = ('vien', 'goi', 'chai', 'lo', 'ong', 'tuyp', 'hop', 'vi', 'binh', 'tube', 'cai', 'mieng', 'but', 'tui')
# Ordinal tokens, including frequent OCR confusions of "1" (l, I, |, ]).
ORDINAL = re.compile(r'^[\[(|\\/]*(\d{1,2}|[lI|\]])[.)/:,]?$')
ORDINAL_PREFIX = re.compile(r'^[\[(|\\/]*(\d{1,2})[.)/](?=[^\W\d_])')
USAGE = re.compile(r'^(?:[-•*]\s*)?(?:uong|ubng|nho|nhd|boi|ðoi|doi|xit|dan|ngam|suc|tiem|dat|thoa|dung\s+ngoai|cach\s+dung'
                   r'|moi\s+lan|ngay\s+\d|ngay\s+(?:uong|dung|boi|nho|xit)|sang\b|trua\b|chieu\b|toi\b)')
USAGE_ANYWHERE = re.compile(r'\b(?:uong|nho|boi|xit|ngay\s+\d+\s+lan|lan\s*/\s*ngay|moi\s+lan|sang\s*[:\d]|chieu\s*[:\d]|toi\s*[:\d]'
                            r'|sau\s+an|truoc\s+an|giot)\b')
FOOTER = re.compile(r'^(?:loi\s*dan|tai\s*kham|bac\s*si|y\s*si|ghi\s*chu|cong\s*khoan|tong\s*cong|chu\s*ky'
                    r'|ngay\s+\d+\s+thang|nguoi\s+ke|ke\s+don|kham\s+lai)')
# Patient/administrative lines are never medication rows.
LABELLED = re.compile(r'^(?:ho\s*(?:va\s*)?ten|ho\s*ten|nam\s*sinh|ngay\s*sinh|gioi\s*tinh|tuoi|dia\s*chi|chan\s*doan'
                      r'|so\s*dien|dien\s*thoai|ma\s*(?:bn|so|benh)|so\s*the|bhyt|can\s*nang|khoa|phong)')
# Usage text misread at its first letter ("Nady uống", "xáng 1 gói"): drug
# names do not contain times of day, nor "uống ... lần". "uống" alone may be a
# dosage form ("dung dịch uống") and is allowed.
USAGE_IN_PRODUCT = re.compile(r'\b(?:sang|xang|trua|chieu|toi)\b|\buong\b.*\blan\b|\bmoi\s+lan\b')
HEADER = re.compile(r'\b(?:stt|ten\s+thuoc|so\s+luong|dvt|don\s+vi|ham\s+luong|cach\s+dung)\b')


def _lines(words, height):
    lines = []
    for word in sorted(words, key=center):
        if not lines or abs(center(word) - statistics.median(center(w) for w in lines[-1])) > height * .6:
            lines.append([word])
        else:
            lines[-1].append(word)
    return [sorted(line, key=lambda w: w['bbox']['x0']) for line in lines]


def _text(words):
    return ' '.join(w['text'] for w in words)


def _ordinal(line):
    """(value, word) when the line starts with an ordinal token, else None."""
    first = line[0]['text'].strip()
    match = ORDINAL.match(first)
    if match and len(line) > 1:
        value = match[1]
        return (1 if value in ('l', 'I', '|', ']') else int(value)), line[0]
    match = ORDINAL_PREFIX.match(first)
    if match:
        return int(match[1]), line[0]
    return None


def _quantity(words, start, height):
    """Index range of a "[x] N unit" group after `start`, separated by a gap."""
    for i in range(max(start, 1), len(words)):
        token = words[i]['text'].strip('“”"|')
        number = re.fullmatch(r'[xX=]?\s*(\d{1,4})', token)
        if not number:
            continue
        marked = token[0] in 'xX=' or (i > 0 and words[i - 1]['text'].strip('“”"') in ('x', 'X', '='))
        begin = i - 1 if i > 0 and words[i - 1]['text'].strip('“”"') in ('x', 'X', '=') else i
        if begin <= start:
            continue
        # An explicit x/= marker needs no column gap; a bare number does.
        if not marked and words[begin]['bbox']['x0'] - words[begin - 1]['bbox']['x1'] < height * 1.5:
            continue
        unit = i + 1
        while unit < len(words) and words[unit]['text'].strip() in ('|', ''):
            unit += 1
        if unit < len(words) and plain(words[unit]['text']).strip('.,:;|') in UNITS:
            return begin, unit + 1
    return None


def _segments_until_gap(words, start, height, gap):
    end = start + 1
    while end < len(words) and words[end]['bbox']['x0'] - words[end - 1]['bbox']['x1'] < height * gap:
        end += 1
    return end


def extract_row_anchored(words, require_end=False):
    """With require_end, accept only lists closed by an explicit footer line."""
    words = [w for w in words if w['text'].strip()]
    if len(words) < 4:
        return None
    height = statistics.median(max(1, w['bbox']['y1'] - w['bbox']['y0']) for w in words)
    lines = _lines(words, height)
    texts = [plain(_text(line)).strip(' -|:') for line in lines]

    def usage(index):
        return 0 <= index < len(lines) and bool(USAGE.match(texts[index]) or USAGE_ANYWHERE.search(texts[index]))

    candidates = []
    for index, (line, text) in enumerate(zip(lines, texts)):
        if FOOTER.match(text):
            if candidates:
                break  # advice, signature and dates follow the medication list
            continue
        if LABELLED.match(text) or USAGE.match(text) or HEADER.search(text) and not re.search(STRENGTH, text, re.I):
            continue
        # Leading border/noise tokens ("|", "\\") are skipped, never kept as text.
        skip = 0
        while skip < len(line) - 1 and re.fullmatch(r'[\\|/\[\](){}_.,-]+', line[skip]['text'].strip()):
            skip += 1
        ordinal = _ordinal(line[skip:])
        body_start = skip + (1 if ordinal and ORDINAL.match(line[skip]['text'].strip()) else 0)
        quantity = _quantity(line, body_start, height)
        # The product ends at an "x N" multiplier (e.g. "x 10 ngày = 20 Viên") or the quantity.
        multiplier = next((i for i in range(body_start + 1, len(line) - 1)
                           if re.fullmatch(r'[xX]', line[i]['text'].strip()) and re.match(r'\d', line[i + 1]['text'])), None)
        product_end = min(v for v in (multiplier, quantity[0] if quantity else None) if v is not None) \
            if multiplier is not None or quantity else _segments_until_gap(line, body_start, height, 4)
        product_words = [w for w in line[body_start:product_end] if w['text'].strip('|') != '']
        product = _text(product_words)
        if ordinal and body_start == skip:
            product = ORDINAL_PREFIX.sub('', product, count=1).strip()
        if sum(c.isalpha() for c in product) < 3 or USAGE.match(plain(product)) or USAGE_IN_PRODUCT.search(plain(product)):
            continue
        signals = {
            'ordinal': bool(ordinal),
            'strength': bool(re.search(STRENGTH, product, re.I)),
            'quantity': bool(quantity),
            'usage_below': usage(index + 1) or usage(index + 2),
        }
        candidates.append({'index': index, 'ordinal': ordinal, 'signals': signals,
                           'product_words': product_words, 'product': product,
                           'quantity_words': line[quantity[0]:quantity[1]] if quantity else [],
                           'left': (product_words[0]['bbox']['x0'] if product_words else line[0]['bbox']['x0']),
                           'right': (line[quantity[0]]['bbox']['x0'] if quantity else product_words[-1]['bbox']['x1'] if product_words else line[-1]['bbox']['x1'])})

    strong = [c for c in candidates if sum(c['signals'].values()) >= 2
              and (c['signals']['strength'] or c['signals']['quantity'])
              and not c['product'].startswith('(') and not _continues(c, candidates)]
    rows = _ordinal_run(candidates, height)
    if rows:
        # OCR often drops some ordinals in tables: keep strong unnumbered rows
        # that sit in the same product column below the first numbered row.
        column = statistics.median(c['left'] for c in rows)
        rows = sorted({id(c): c for c in rows + [c for c in strong if c['index'] > rows[0]['index']
                                                 and abs(c['left'] - column) <= height * 3]}.values(),
                      key=lambda c: c['index'])
    else:
        rows = strong
    rows = [c for c in rows if sum(c['signals'].values()) >= 2]
    # Document-level corroboration: numbered lab tests or reports may carry
    # ordinals and amounts, but not usage lines or dispensed quantities.
    usable = sum(c['signals']['usage_below'] or c['signals']['quantity'] for c in rows)
    if not rows or usable * 2 < len(rows):
        return None
    # Stop at the first footer after the rows.
    footer = next((i for i in range(rows[-1]['index'] + 1, len(lines)) if FOOTER.match(texts[i])), None)
    if footer is None and require_end:
        return None
    footer = len(lines) if footer is None else footer
    medications = []
    for position, row in enumerate(rows):
        end = rows[position + 1]['index'] if position + 1 < len(rows) else min(footer, row['index'] + 6)
        left = row['left'] - height * 3
        right = row['right'] - height if row['quantity_words'] else float('inf')
        product_lines = [row['product']]
        body = []
        for i in range(row['index'] + 1, end):
            inside = [w for w in lines[i] if left <= w['bbox']['x0'] < right]
            if inside and not row['quantity_words']:
                # Without a quantity column, stop at a wide gap (another column or page).
                inside = inside[:_segments_until_gap(inside, 0, height, 4)]
            if not inside:
                continue
            text = _text(inside)
            open_paren = ' '.join(product_lines).count('(') > ' '.join(product_lines).count(')')
            if not body and open_paren and not usage(i):
                product_lines.append(text)
            else:
                body.append(text)
        product = '\n'.join(product_lines)
        instructions = '\n'.join(body) or None
        fields, flags = parse_table_product(product)
        evidence = [_text(lines[i]) for i in range(row['index'], end)]
        medications.append({
            **fields, 'product_raw': product,
            'quantity_raw': _text(row['quantity_words']) or None,
            'instructions_raw': instructions,
            'administrations': parse_timing_labels(instructions or ''),
            'evidence_text': '\n'.join(evidence), 'product_parser': 'row_anchored',
            'schedule_requires_review': True,
            'uncertain_fields': list(dict.fromkeys(flags + ['name_raw', 'strength_raw', 'quantity_raw',
                                                            'instructions_raw', 'ocr_low_confidence']
                                                   + ([] if row['ordinal'] else ['row_number_missing']))),
        })
    return {'medications': medications, 'requires_user_review': True,
            'review_guidance': {'action': 'CONFIRM_FIELDS', 'reason': 'FALLBACK_LAYOUT',
                                'message': 'Đã tách bản nháp theo từng dòng thuốc (số thứ tự, hàm lượng, số lượng, cách dùng). '
                                           'Hãy đối chiếu đủ số thuốc, tên, hàm lượng, số lượng và liều với ảnh gốc.'},
            'warnings': ['Bố cục không khớp mẫu toa đã biết; mỗi dòng thuốc được nhận theo ít nhất hai dấu hiệu độc lập. '
                         'Đây là bản chép OCR, không tự sửa tên hoặc suy đoán liều.']}


def _continues(candidate, candidates):
    """True when the previous line is a product with an unclosed parenthesis."""
    previous = next((c for c in candidates if c['index'] == candidate['index'] - 1), None)
    return bool(previous and previous['product'].count('(') > previous['product'].count(')'))


def _ordinal_run(candidates, height):
    """Longest increasing ordinal sequence in one left column; one gap allowed."""
    numbered = [c for c in candidates if c['ordinal']]
    best = []
    for first in numbered:
        if first['ordinal'][0] not in (1, 2):
            continue
        run = [first]
        x = first['ordinal'][1]['bbox']['x0']
        for c in numbered:
            if c['index'] <= run[-1]['index'] or abs(c['ordinal'][1]['bbox']['x0'] - x) > height * 3:
                continue
            step = c['ordinal'][0] - run[-1]['ordinal'][0]
            if step in (1, 2):
                run.append(c)
        if len(run) > len(best):
            best = run
    if len(best) >= 2 or (best and sum(best[0]['signals'].values()) >= 3):
        return best
    return []
