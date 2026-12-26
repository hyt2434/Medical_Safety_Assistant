"""G8.6B: what a short, everyday description of a medicine may mean, for review only.

People write "viên nén" for "Viên nén bao phim tan trong ruột", "500mg" for "Paracetamol 500mg", or "Panadol
(paracetamol)". These helpers say whether such a value is *less specific than* the registered one or *contradicts*
it. A compatible value only puts a product in front of the user with its registered form and strength; it never
selects one. Whatever cannot be read is reported as unknown (None), never guessed.
"""
import re
import unicodedata

from .text import clean


def fold(value):
    text = unicodedata.normalize('NFD', clean(value).casefold().replace('đ', 'd'))
    return ''.join(c for c in text if not unicodedata.combining(c))


# --- Dosage form ------------------------------------------------------------
# Wordings of one property that must stay whole: "không bao" is not "bao", and every wording of slow release is
# the same property. Replaced by one token before the words are compared.
_FORM_PHRASES = [(re.compile(p), token) for p, token in (
    (r'\bkhong bao(?: phim| duong)?\b', ' khongbao '),
    (r'\b(?:giai phong|phong thich|tac dung|tac dong|phong xa)?\s*(?:co\s+)?(?:keo dai|cham|kiem soat|bien doi)\b', ' chamgiaiphong '),
    (r'\b(?:bao\s+)?(?:tan (?:trong |o )?ruot|khang (?:dich )?(?:da day|vi)|khang acid)\b', ' tantrongruot '),
    (r'\bsui bot\b', ' sui '), (r'\bsi ro\b', ' siro '), (r'\bcon nhong\b', ' nang '),
    (r'\bpellets?\b', ' pellet '), (r'\bphan tan\b', ' phantan '), (r'\bdong kho\b', ' dongkho '),
    (r'\bbao phim\b', ' bao baophim '), (r'\bbao duong\b', ' bao baoduong '), (r'\bduoi luoi\b', ' duoiluoi '),
    (r'\bam dao\b', ' amdao '), (r'\btruc trang\b', ' tructrang '),
    (r'\bhon dich\b', ' hondich '), (r'\bdung dich\b', ' dungdich '), (r'\bnhu tuong\b', ' nhutuong '))]
_FORM_HEADS = ('vien', 'dungdich', 'hondich', 'nhutuong', 'bot', 'com', 'kem', 'gel', 'mo', 'siro', 'cao', 'dau',
               'mieng', 'con', 'keo', 'lotion')
_FORM_FILLER = frozenset({'thuoc', 'dang', 'loai', 'cac', 'va', 'hoac', 'de'})


def form_words(value):
    text = fold(value)
    for pattern, token in _FORM_PHRASES:
        text = pattern.sub(token, text)
    words = [w for w in re.findall(r'[a-z0-9]+', text) if w not in _FORM_FILLER]
    if words and words[0] in {'nang', 'nen'}:
        words.insert(0, 'vien')
    return words


def compatible_form(stated, registered):
    """True when every property the user stated is one the registered form has, and the kind is the same.

    The registered form may say more ("viên nén" / "Viên nén bao phim"); the user may not: a stated release,
    coating or route that is not registered is a different product.
    """
    ours, theirs = form_words(stated), form_words(registered)
    if not ours or not theirs or not set(ours) <= set(theirs):
        return False
    return ours[0] not in _FORM_HEADS or ours[0] == theirs[0]


def bare_name(name, strength, form):
    """"Linadex 15 15mg viên nang cứng" without the strength and form that were also given as their own fields.

    Only a verbatim repetition at the end is removed; None when there is none or no name would be left.
    """
    rest = whole = clean(name)
    for detail in (clean(form), clean(strength)):
        head = rest[:len(rest) - len(detail)]
        if detail and rest.casefold().endswith(detail.casefold()) and head[-1:] in {' ', ','}:
            rest = head.rstrip(' ,')
    return rest if rest != whole else None


# --- Route ------------------------------------------------------------------
# The catalog writes ORAL, people write "uống", and 87% of the products have no route except in their form.
_ROUTES = [(re.compile(p), names) for p, names in (
    (r'\boral\b|\buong\b', ('ORAL',)), (r'\bngam\b', ('BUCCAL',)),
    (r'\bophthalmic\b|\b(?:nho|tra) mat\b', ('OPHTHALMIC',)), (r'\botic\b|\bnho tai\b', ('OTIC',)),
    (r'\bnasal\b|\b(?:nho|xit) mui\b', ('NASAL',)), (r'\btopical\b|\bboi\b|\bngoai da\b', ('TOPICAL',)),
    (r'\bvaginal\b|\bam dao\b', ('VAGINAL',)), (r'\brectal\b|\btruc trang\b|\bhau mon\b', ('RECTAL',)),
    (r'\bintravenous\b|\btinh mach\b', ('INJECTION', 'INTRAVENOUS')),
    (r'\bintramuscular\b|\btiem bap\b', ('INJECTION', 'INTRAMUSCULAR')),
    (r'\btiem duoi da\b', ('INJECTION', 'SUBCUTANEOUS')), (r'\btiem\b|\btruyen\b', ('INJECTION',)),
    (r'\bhit\b|\bkhi dung\b', ('INHALATION',)))]


def _routes(value):
    text = fold(value)
    return {name for pattern, names in _ROUTES if pattern.search(text) for name in names}


def route_key(value):
    """One comparable text for a route in either language; an unknown wording stays as written."""
    return '+'.join(sorted(_routes(value))) or ' '.join(fold(value).split())


def compatible_route(stated, registered, form):
    """True when the stated route is the registered one or less specific, False when it contradicts, None when
    neither the registered route nor the registered form says what the route is."""
    ours = _routes(stated)
    theirs = _routes(registered) if clean(registered) else _routes(form)
    if not theirs and not clean(registered) and form_words(form)[:1] == ['vien']:
        theirs = {'ORAL'}
    return ours <= theirs if ours and theirs else None


# --- Strength ---------------------------------------------------------------
_AMOUNT = re.compile(r'(\d+(?:[.,]\d+)*)\s*(mg|mcg|ug|g|ml|iu|ui)\b(?!\s*/)')
_STATED = re.compile(r'(\d+(?:[.,]\d+)*)\s*(mg|mcg|ug|g|ml|iu|ui)?(?![a-z0-9])')
_SCALE = {'g': 1000.0, 'mcg': .001, 'ug': .001, 'mg': 1.0}


def _strength_text(value):
    text = fold(value).replace('µ', 'u').replace('μ', 'u')
    text = re.sub(r'(?<=\d)\s*(?:mi\s?-?li\s?-?gam|milligram|miligram)\b', 'mg', text)
    return re.sub(r'(?<=\d)\s*(?:micro\s?gam|microgram)\b', 'mcg', text)


def _amount(number, unit):
    if not re.fullmatch(r'\d+(?:[.,]\d+)?', number) or re.fullmatch(r'\d{1,3}[.,]\d{3}', number):
        return None  # "1.000" may be a thousand or one.
    value = float(number.replace(',', '.'))
    return (round(value * _SCALE[unit], 6), 'mg') if unit in _SCALE else (value, 'iu' if unit == 'ui' else unit)


def registered_doses(text):
    """One set of equivalent amounts per ingredient of a tablet or capsule, or None when it cannot be read.

    "Amlodipin (dưới dạng amlodipin besilat 6,94mg) 5mg" gives [{5 mg, 6.94 mg}]: catalog rows do not state
    reliably which of the two is the labelled dose, so both are offered for the user to compare with the label.
    Concentrations and "mỗi 5ml chứa" are never read as a dose.
    """
    text = re.sub(r'^moi (?:vien|vien nen|vien nang)\b[^:;]*?chua\s*:?\s*', '', _strength_text(text).strip(' .;'))
    if not text or re.search(r'%|/|\bmoi\b|\blieu\b', text):
        return None
    parts, depth, current = [], 0, ''
    for char in text + ';':
        depth += (char == '(') - (char == ')')
        if char == ';' and depth <= 0:
            parts.append(current.strip())
            current = ''
        else:
            current += char
    if current.strip():
        return None  # Unbalanced parentheses.
    doses = []
    for part in filter(None, parts):
        inside, outside = ' '.join(re.findall(r'\((.*)\)', part)), re.sub(r'\(.*\)', ' ', part)
        head, *equivalents = re.split(r'tuong (?:duong|ung)(?: voi)?', outside)
        plain, stated, bracket = ([_amount(*m) for m in _AMOUNT.findall(t)] for t in (head, ' '.join(equivalents), inside))
        if len(plain) != 1 or len(stated) > 1 or len(bracket) > 1 or (stated and bracket) or None in plain + stated + bracket:
            return None
        doses.append(frozenset(plain + stated + bracket))
    return tuple(doses) or None


def stated_amounts(text):
    """Every amount the user wrote ("500mg/65mg"); a bare number is read as mg only to look for candidates."""
    found = _STATED.findall(_strength_text(text))
    if not found:
        return None
    default = next((unit for _, unit in reversed(found) if unit), 'mg')
    amounts = [_amount(number, unit or default) for number, unit in found]
    return None if None in amounts else amounts


def compatible_strength(stated, doses):
    """True: every stated amount is one ingredient's dose. False: it contradicts them. None: not comparable."""
    amounts = stated_amounts(stated)
    if not amounts or not doses:
        return None
    if len(amounts) > len(doses):
        return False

    def assign(rest, free):  # Each amount needs its own ingredient: "500mg/500mg" is not "500mg; 65mg".
        return not rest or any(rest[0] in doses[i] and assign(rest[1:], free - {i}) for i in free)
    return assign(amounts, frozenset(range(len(doses))))


# --- Ingredient names -------------------------------------------------------
def ingredient_key(name):
    """Spelling variants of one ingredient name (amlodipin/amlodipine, phenytoin/fenytoin). Never a salt or base."""
    text = re.sub(r'[^a-z0-9]', '', fold(name))
    for a, b in (('ph', 'f'), ('ch', 'c'), ('th', 't'), ('y', 'i')):
        text = text.replace(a, b)
    return text.rstrip('e')


def ingredient_names(text):
    """Ingredient names stated in a product's ingredient text, without amounts and "dưới dạng" declarations."""
    text, depth, plain = clean(text), 0, ''
    for char in text:
        depth += char == '('
        if depth <= 0:
            plain += char
        depth -= char == ')'
    names = []
    for part in plain.split(';'):
        part = re.sub(r'^\s*mỗi\b.*?\bchứa\s*:?', '', part, flags=re.I)
        part = re.split(r'\d+(?:[.,]\d+)*\s*(?:mg|mcg|µg|μg|g|ml|iu|ui|%)', part, maxsplit=1, flags=re.I)[0]
        part = re.split(r'\b(?:tương đương|tương ứng|dưới dạng)\b', part, maxsplit=1, flags=re.I)[0].strip(' .,:-')
        if part and len(part) <= 120:
            names.append(part)
    return names


def bracketed_ingredient(name):
    """("Panadol", "paracetamol") from "Panadol (paracetamol)"; None when nothing is in a final bracket."""
    match = re.fullmatch(r'\s*([^()]*\S)\s*\(\s*([^()]*[^\W\d_][^()]*?)\s*\)\s*', clean(name))
    return (match[1], match[2]) if match else None


def same_ingredients(stated, registered):
    """Every ingredient named in the bracket is one of the product's ingredients (salt words may be left out)."""
    ours = [ingredient_key(x) for x in re.split(r'[,;+/]|\bvà\b', stated) if ingredient_key(x)]
    theirs = [[ingredient_key(w) for w in re.findall(r'[^\W_]+', name)] + [ingredient_key(name)] for name in registered]
    return bool(ours) and all(len(x) >= 4 and any(x in words for words in theirs) for x in ours)
