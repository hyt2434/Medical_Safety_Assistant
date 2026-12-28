"""Single Vietnamese renderer: user text never carries JSON, codes, paths or nulls.

Structured data (status, coverage, locators, digests, codes) stays in the API's
structured fields for internal consumers; only this module writes display text.
"""
import re

from . import messages_vi as M

VIETNAMESE = re.compile(r'[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]', re.I)
CODE = re.compile(r'\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b')


def is_vietnamese(text):
    return bool(VIETNAMESE.search(text or ''))


def friendly_limitations(limitations):
    """Translate known limitations. M.LIMITATIONS maps reviewed internal-only notes to None; any other
    untranslated limitation becomes a generic Vietnamese caveat (raw text stays in structured limitations)."""
    shown = []
    for raw in limitations or []:
        if raw in M.LIMITATIONS:
            text = M.LIMITATIONS[raw]
        else:
            prefix, _, rest = raw.partition(': ')
            if prefix.startswith('Thuốc ') and rest:
                text = f'{prefix}: {issue_text(rest)}.'
            elif is_vietnamese(raw) and not CODE.search(raw):
                text = raw
            else:
                text = M.LIMITATION_GENERIC
        if text and text not in shown:
            shown.append(text)
    return shown


def issue_text(code):
    code = code.strip()
    if code in M.ISSUES:
        return M.ISSUES[code]
    if is_vietnamese(code) and not CODE.search(code):
        return code
    return M.ISSUE_GENERIC


def source_label(ref):
    """Human-readable source; never a path, UUID or digest."""
    locator, scope = ref.locator or '', ref.scope or ''
    if locator.startswith('msa_ref.medications') or locator.startswith('catalog:'):
        return scope.split(' | ')[0] if scope.startswith('Danh mục') else 'Danh mục thuốc đăng ký'
    if locator.startswith('msa_ref.medication_ingredients') or locator.startswith('msa.entry_matches'):
        return 'Kết quả đối chiếu danh mục thuốc'
    if locator.startswith('msa.safety_assessments') or locator.startswith('msa.safety_findings'):
        return 'Kết quả kiểm tra tương tác đã lưu (DDInter)'
    if locator.startswith('msa.medication_entry_versions'):
        return 'Danh sách thuốc bạn đã nhập'
    if locator.startswith('module1_intake.') or locator.startswith('app:'):
        return None
    title = scope.split(';')[0].strip()
    page = re.search(r'#page=(\d+)', locator)
    if title:
        return title + (f', trang {page.group(1)}' if page else '')
    if locator.startswith('http'):
        return re.sub(r'^https?://(?:www\.)?', '', locator).split('/')[0]
    return None


def sources_line(refs):
    labels = list(dict.fromkeys(label for label in (source_label(ref) for ref in refs) if label))
    return M.SOURCES.format(sources='; '.join(labels)) if labels else None


def join(*parts):
    return '\n'.join(part for part in parts if part)


def render_answer(lines, limitations, refs):
    """Direct answer first, then important limitations, then readable sources."""
    body = [line for line in lines if line]
    body += friendly_limitations(limitations)
    source = sources_line(refs)
    if source:
        body.append(source)
    return '\n'.join(dict.fromkeys(body))


# --- Medication entries ----------------------------------------------------

def _value(value):
    return None if value in (None, '', []) else str(value).strip()


def schedule(fields):
    parts = []
    for key in ('dose_raw', 'frequency_raw'):
        if _value(fields.get(key)):
            parts.append(_value(fields[key]))
    for admin in fields.get('administrations') or []:
        timing = _value((admin or {}).get('timing_raw'))
        if timing and timing not in parts:
            parts.append(timing)
    for key in ('duration_raw', 'instructions_raw'):
        if _value(fields.get(key)):
            parts.append(_value(fields[key]))
    return ', '.join(parts)


def entry_line(number, fields, *, missing=(), selection=None, note=None):
    name = _value(fields.get('name_raw')) or f'Thuốc {number} (chưa rõ tên)'
    strength = _value(fields.get('strength_raw'))
    head = name if strength and name.lower().endswith(' ' + strength.lower()) else ' '.join(p for p in (name, strength) if p)  # The product "Concor 5mg".
    details = [p for p in (_value(fields.get('dosage_form_raw')), schedule(fields)) if p]
    if _value(fields.get('route_raw')):
        details.append(_value(fields['route_raw']))
    if _value(fields.get('quantity_raw')):
        details.append('số lượng ' + _value(fields['quantity_raw']))
    line = f'{number}. {head}' + (' — ' + ', '.join(details) if details else '')
    notes = []
    if _value(fields.get('negation_raw')):
        notes.append(f'{M.REVIEW_NEGATED} ("{_value(fields["negation_raw"])}")')
    if 'negation_raw' in (fields.get('uncertain_fields') or []) and not _value(fields.get('negation_raw')):
        notes.append(M.REVIEW_STATUS_UNCLEAR)
    if _value(fields.get('uncertainty_raw')):
        notes.append(f'chưa chắc chắn ("{_value(fields["uncertainty_raw"])}")')
    if missing:
        notes.append(M.MISSING_FIELDS.format(fields=', '.join(M.FIELD_LABELS.get(f, f) for f in missing)))
    if selection and selection.get('brand_name'):
        notes.append(M.REVIEW_CATALOG.format(name=selection['brand_name'] +
                                             (f" ({selection['dosage_form']})" if selection.get('dosage_form') else '')))
    if note:
        notes.append(note)
    return line + ''.join('\n   ' + text for text in notes)


def render_review(rows, selections, question=None, *, notes=None, footer=None):
    count = len(rows)
    lines = [M.REVIEW_HEADER_ONE if count == 1 else M.REVIEW_HEADER_MANY.format(count=count)]
    for number, (row, selection) in enumerate(zip(rows, selections), 1):
        fields = row['medication_fields']
        missing = [f for f in ('strength_raw', 'dosage_form_raw') if not _value(fields.get(f))]
        note = notes[number - 1] if notes else None
        lines.append(entry_line(number, fields, missing=() if note is not None else missing, selection=selection, note=note))
    lines.append(footer or M.REVIEW_FOOTER)
    if question:
        lines.append(question)
    return '\n'.join(lines)


def entry_summary(fields):
    return entry_line(1, fields)[3:].replace('\n   ', '; ')


# --- Display blocks (optional, additive API metadata) ----------------------

def warning_block(level, text, *, categories=(), review=M.CLINICAL_REVIEW):
    return {'type': 'warning', 'level': level, 'text': text, 'categories': list(categories), 'content_review': review}


def chips_block(options):
    options = [o for o in dict.fromkeys(options) if o]
    return {'type': 'chips', 'options': options[:6]} if options else None


def medication_card(product, *, indication=None):
    card = {'type': 'medication_card', 'name': product['brand_name'], 'dosage_form': product.get('dosage_form'),
            'ingredients': product.get('ingredients'), 'strength': product.get('strength'),
            'registration': product.get('registration_token'), 'manufacturer': product.get('manufacturer'),
            'source': product.get('source_label'), 'review_note': M.REVIEW_FLAG_NOTE if product.get('needs_label_check') else None,
            # Catalog identity only; the card's patient-facing presentation is not clinically validated.
            'content_review': M.CLINICAL_REVIEW}
    if indication:
        card['indication'] = indication
    return {k: v for k, v in card.items() if v not in (None, '', [])}


def sources_block(refs):
    labels = list(dict.fromkeys(label for label in (source_label(ref) for ref in refs) if label))
    return {'type': 'sources', 'items': labels} if labels else None
