"""Deterministic, side-effect-free turn routing evaluated before any model call.

Priority: EMERGENCY > workflow control > pending slot answers > scope refusal >
help/FAQ > medication questions (lookup/usage/limit/interaction) > intake >
document RAG > clarification. Medication mentions are supplied by the caller (a
catalog lookup); this module performs no I/O and authorizes no action.
"""
from dataclasses import dataclass, field
import re

from ..models import Intent, Understanding
from .routing import CUES, application_help, detect, explicit_backend_action, is_confirmation, thanks
from .safety_gate import SafetyAssessment
from .corrections import EDIT, parse_correction, parse_status
from .medicine_names import SOURCE_NAMES, VI_SYLLABLE, names_no_other_subject
from .validation import fold, record_request_marker

EMERGENCY, WORKFLOW, LEGACY = 'EMERGENCY', 'WORKFLOW', 'LEGACY'
REFUSE_SCOPE, APP_HELP, FAQ = 'REFUSE_SCOPE', 'APP_HELP', 'FAQ'
MED_LOOKUP, MED_USAGE, MED_LIMIT, INTERACTION = 'MED_LOOKUP', 'MED_USAGE', 'MED_LIMIT', 'INTERACTION'
CLARIFY_MED, CLARIFY, DOC_RAG, MED_CLASS = 'CLARIFY_MED', 'CLARIFY', 'DOC_RAG', 'MED_CLASS'
# G9.5: everyday symptoms and general conversation. Chosen by the application from the talk so far, never by route().
HEALTH, SMALL_TALK = 'HEALTH', 'SMALL_TALK'
READ_ONLY = {EMERGENCY, REFUSE_SCOPE, APP_HELP, FAQ, MED_LOOKUP, MED_USAGE, MED_LIMIT, INTERACTION, CLARIFY_MED, CLARIFY,
             MED_CLASS, HEALTH, SMALL_TALK}

SHORTHAND = [(r'\b(?:ko|k|hok|hong|khg|kh)\b', 'khong'), (r'\b(?:dc|đc|dk)\b', 'duoc'), (r'\bbn\b', 'bao nhieu'),
             (r'\bsdk\b', 'so dang ky'), (r'\bj\b', 'gi'), (r'\bvs\b', 'voi'), (r'\bntn\b', 'nhu the nao')]

CONTROL = {'huy', 'huy yeu cau', 'khong ro', 'khong biet', 'khong nho'}
CORRECTION = re.compile(r'^(?:(?:vui long|toi muon|hay)\s+)?(?:sua|dinh chinh|thay lai)\b')
REFUSALS = [
    ('diagnosis', r'\b(?:chan doan|toi bi (?:benh )?gi|bi benh gi|co phai (?:(?:toi|minh|em) )?(?:dang )?(?:bi|mac)|(?:bi|mac)(?: benh)? (?!di ung)\w+(?: \w+){0,2} (?:phai|dung) (?:khong|ko|k|hong)|(?:toi|minh|con toi|me toi) co bi (?:benh )?\w+(?: \w+)? khong)\b'),
    ('dose_change', r'\b(?:tang|giam|doi|gap doi|bot|them) lieu\b|\buong (?:them|gap doi) (?:lieu|vien)\b'),
    # "Tôi tăng lên 2 viên nhé?": asked, not told by a doctor (G9.5).
    ('dose_change', r'^(?!.*\b(?:bac si|bs|duoc si)\b).*\b(?:tang|giam|nang|ha|len|uong|dung)(?: \w+){0,2} (?:len|xuong|thanh|con|luon|them) (?:\d+|mot|hai|ba|nua)(?: (?:thanh|lan))? ?(?:vien|mg|mcg|lan|lieu|goi|ong|ml)\b(?=.*(?:\?|\b(?:nhe|nha|duoc khong|duoc ko|co sao|co duoc|co nen|khong)\b))'),
    # G6.4: switching to another medication is a treatment decision like stopping one.
    ('dose_change', r'\b(?:uong|dung) (?:bu|gop|don)\b(?: \w+){0,3} (?:vien|lieu|lan)\b|\b(?:uong|dung) (?:bu|gop) (?:duoc|co sao|nhe|nha|khong)\b|\bbu lieu\b'),
    # "Có nên bỏ luôn không?" about the medicine just named.
    ('stop_medication', r'\b(?:toi|minh|em|tui) (?:(?:tu|tam|se|muon|dinh|hay la|co the) )*(?:nghi|ngung|bo|thoi) (?:(?:uong|dung|luon|het|han|tam) )*thuoc(?: (?:luon|do|nay|di|vai|may|mot|hom|ngay|bua|\d+))* (?:nhe|nha|duoc khong|duoc ko|dc khong|dc ko|co sao khong|co duoc khong)\b|\bco nen (?:bo|nghi|ngung)(?: (?:luon|han|uong|nua|no|di|tam))* (?:khong|ko|k|hong|hay)\b|\b(?:ngung|ngung han|bo|cat) (?:uong |dung )?thuoc\b|\bco nen ngung\b'
                        r'|\bco nen (?:doi|chuyen|thay|bo)(?: \w+){0,2} (?:sang|qua|bang|thuoc)\b|\b(?:doi|chuyen) (?:sang|qua) thuoc khac\b'
                        # "Tôi tự ý bỏ X 2 tuần nay rồi, có sao không?"
                        r'|\b(?:(?:tu y|tu|lo|da|moi|dang) )+(?:bo|ngung|nghi|cat)(?! (?:lo|quen|sot|bua|hoc|lam|viec|hut|ruou)\b)(?: (?:uong|dung|han|luon))*(?: \w+){1,8}.{0,12}\b(?:co (?:sao|hai|nguy hiem|anh huong|bi gi)|nguy hiem)\b'),
    ('prescribing', r'\b(?:nen (?:uong|dung|mua) (?:thuoc|loai)(?: \w+){0,3} (?:gi|nao)|uong thuoc gi|dung thuoc gi|thuoc (?:gi|nao) (?:tot|tri|chua|de|cho)'
                    r'|ke don|ke thuoc|cho (?:toi|minh|em) (?:xin )?(?:thuoc|don)|mua thuoc gi|thay thuoc (?:khac|nao)'
                    # G6.4: "kê giúp tôi thuốc …", "kê cho mình ít thuốc …".
                    r'|ke (?:giup|cho|dum|ho)(?: \w+){0,2} (?:thuoc|don))\b'),
    ('non_medical', r'\b(?:gia vang|gia xang|gia dien|ty gia|thoi tiet|bong da|xo so|chung khoan|tien ao|bitcoin|nau an|lam bai tap|viet code)\b'),
]
NOTHING_TAKEN = re.compile(r'\b(?:chua|khong|ko)(?: (?:he|co|dang|con))* (?:uong|dung|xai)(?: (?:them|loai|bat ky|mot))* (?:thuoc |loai )?(?:thuoc )?(?:gi|nao)\b')
FAQ_SOURCES = re.compile(r'\b(?:nguon (?:du lieu|thong tin|tham khao)|(?:du lieu|thong tin)(?: \w+){0,2} (?:lay |co )?(?:tu|o) dau'
                         r'|lay (?:du lieu|thong tin) (?:tu|o) dau)\b')
FAQ_EXPLAIN = re.compile(r'\bgiai thich ket qua\b|\bket qua (?:cua toi|kiem tra) (?:la gi|nghia la gi)\b')
# G9.2: a whole turn that names no illness, medicine or symptom ("Có nguy hiểm không?", "Tôi phải làm gì bây giờ?").
# Searching documents with it returns whatever is closest (dengue care after a drug interaction), so it is
# answered from the saved check, or asked back.
_OPENING = r'(?:(?:vay|the|the thi|vay thi|nhu vay|nhu the|dieu nay|dieu do|viec nay|ket qua nay)(?: thi)?[, ]+)?'
NO_TOPIC = re.compile(
    rf'{_OPENING}(?:(?:co|lieu co) (?:(?:that su|qua|rat) )?(?:nguy hiem|nghiem trong|dang lo|dang ngai|an toan|sao|nang)(?: (?:lam|gi|qua))? '
    r'(?:khong|ko|k|hong)|nguy hiem (?:khong|ko)|co sao khong|(?:(?:gio|bay gio) )?(?:toi|minh|em|chung toi)? ?(?:(?:phai|nen|can|can phai) )?'
    r'(?:lam gi|lam sao|lam the nao|xu ly the nao)(?: (?:bay gio|day|tiep|tiep theo|luc nay|voi ket qua nay|voi thuoc nay))?)'
    r'(?: (?:a|vay|the|nhi|ha|bac si|ban))*[ ?.!]*')
# "Hộ tôi tra Aspirin", "xem giúp mình Panadol": a lookup without a question word.
LOOK_UP_REQUEST = re.compile(r'^(?:(?:ho|giup|cho|nho|toi|minh|em|muon|can|ban|oi|hay|da|a) )*(?:tra|tim|hoi|xem)(?: (?:cuu|hieu|giup|ho|dum|gium|toi|minh|em|ve|thong tin|thuoc|cho|voi))* (?!danh sach|ket qua)\w')
HOW_TO = re.compile(r'\b(?:cach (?:them|nhap|xac nhan|dung app|su dung)|huong dan su dung (?:app|ung dung)|tro giup|nhap toa|nhap don'
                    # G6.4: questions about the application itself ("cách dùng ứng dụng", "làm sao để thêm thuốc").
                    r'|cach dung (?:ung dung|phan mem)|lam (?:sao|the nao) (?:de )?(?:them|nhap|luu|xac nhan|sua|xoa) thuoc)\b')
INTERACTION_CUE = re.compile(CUES[Intent.CHECK_INTERACTION]
                             + r'|\b(?:voi|va|cung)\b.{1,60}\b(?:duoc khong|co sao khong|co sao|co duoc khong)\b'
                             + r'|\bco k[yi] (?:voi |chung voi )?(?!kinh|nghi|han|thi|la|vong|luc)\w'
                             # "Uống A với B vô tư, đúng không?"
                             + r'|\b(?:uong|dung|xai)\b.{1,60}\b(?:voi|va|cung|chung)\b.{1,60}\b(?:vo tu|thoai mai|khong sao|binh thuong|vo hai)\b')
# "liều" folds to "lieu" like "dữ liệu"/"tài liệu"/"liệu pháp": exclude those.
SIDE_EFFECT = re.compile(r'\bco (?:gay|lam|bi)(?: \w+){1,5} (?:khong|ko|k|hong)\b|\bgay (?:buon|dau|ho|chong|tao|tieu|met|mat|non|ngua|di ung)\b')
LIMIT_CUE = re.compile(r'\b(?:(?<!du )(?<!tai )lieu(?! phap)(?: dung| luong)?|uong may|uong bao nhieu|dung bao nhieu|may vien|bao nhieu vien|tac dung phu'
                       r'|tac dung khong mong muon|chong chi dinh|than trong|uong (?:luc|khi) nao|uong truoc|uong sau|uong (?:the nao|sao|ra sao)'
                       r'|cach (?:dung|uong)|dung (?:the nao|sao|ra sao)|(?:uong|dung)(?: \w+){0,4} (?:duoc khong|co duoc khong|co sao khong)'
                       r'|co nen (?:uong|dung|cho)|qua han|het han'
                       # G7.5: amount, maximum and interval questions ("uống tối đa bao nhiêu một ngày",
                       # "dùng tối đa mấy viên", "bao nhiêu mg mỗi ngày", "cách nhau bao lâu"). Units are
                       # required with a per-day amount so "bao nhiêu mg?" stays a strength (identity) question.
                       r'|(?:uong|dung)(?: \w+){1,3} (?:bao nhieu|may vien|may lan|may lieu)'
                       r'|toi da(?: \w+){0,3} (?:bao nhieu|may)'
                       # "tối đa 4 viên một ngày đúng không?": confirming an amount is a dose question too.
                       r'|toi da(?: \w+){0,2} \d+(?:[.,]\d+)? ?(?:vien|lan|lieu|mg|mcg|g|gam|gram|ml|goi|ong|giot)\b(?: \w+){0,4}'
                       r' (?:dung khong|phai khong|duoc khong|co duoc khong|co dung khong)'
                       r'|(?:bao nhieu|may) (?:vien|lan|lieu|mg|mcg|g|gam|gram|ml|goi|ong|giot)(?: \w+){0,2} (?:mot|moi|1|trong|hang) ngay'
                       r'|cach (?:nhau )?(?:bao lau|may (?:tieng|gio))|bao lau (?:thi )?(?:uong|dung) (?:lai|lan|tiep)'
                       r'|may (?:tieng|gio)(?: \w+){0,2} (?:mot|1) lan)\b')
APPLICABILITY_CUE = re.compile(r'\b(?:uong|dung)(?: \w+){0,4} (?:duoc khong|co duoc khong|co sao khong)\b')
USAGE_CUE = re.compile(r'\b(?:dung de (?:lam gi|tri|chua)|de lam gi|tri (?:benh )?gi|chua (?:benh )?gi|cong dung|tac dung (?:gi|la gi|cua)'
                       r'|chi dinh|dieu tri (?:benh )?gi|dung cho (?:benh )?gi|danh cho ai)\b')
KIND_CUES = [('prescription', r'\b(?:thuoc (?:\w+ )?ke don|can (?:ke )?(?:don|toa)|(?:ban|mua) theo (?:don|toa))\b'),
             ('ingredients', r'\b(?:hoat chat|thanh phan|chua (?:chat )?gi|co (?:chua )?\w+ khong)\b'),
             ('strength', r'\b(?:ham luong|bao nhieu mg|may mg|nong do)\b'),
             ('dosage_form', r'\b(?:dang (?:gi|bao che|thuoc|nao)|vien (?:gi|nen hay))\b'),
             ('registration', r'\b(?:so dang ky|so dk|ma so)\b'),
             ('manufacturer', r'\b(?:san xuat|hang nao|cong ty nao|nuoc nao)\b')]
# G8.6B: "còn X (thì sao)?" asks about X, but "còn uống/dùng X" states that X is still taken, unless it asks.
# So does "còn một thuốc khác tên là X" (G9).
MED_QUESTION = re.compile(r'\b(?:phai (?:la )?thuoc (?:\w+ )?ke don|can (?:ke )?(?:don|toa)|la thuoc gi|la gi|thuoc gi|la thuoc nao|thi sao'
                          r'|(?<!chi )(?<!moi )(?<!chi con )con (?!(?:(?:(?:toi|minh|em|tui|me|ma|bo|ba|cha|ong|vo|chong|be|con|chau|anh|chi|co|chu|bac|di|cau|noi|ngoai|trai|gai|thi|van|chi|cung|dang|phai|co) )*(?:uong|dung|xai)|(?:mot |1 )?(?:loai )?thuoc (?:khac|nua))\b(?!.*\b(?:khong|chua|nua|thi sao|duoc)\b)|(?:toi|minh|em|tui) (?!(?:co|nen|bi|thi|phai|can)\b))\w+|thong tin|tra cuu|cho (?:toi|minh) hoi'
                          r'|hoat chat|thanh phan|ham luong|dang (?:gi|bao che)|so dang ky|san xuat)\b|\?')
NAMED_MED_QUESTION = re.compile(r'\b(?:la thuoc gi|la thuoc nao|thuoc \S+ la gi|hoat chat|thanh phan|ham luong|dung de lam gi|tri benh gi|cong dung)\b')
# Medication classes (not products). Answered with a template only: no class-level medical claims.
CLASS_TERM = re.compile(r'\b(?:thuoc |nhom (?:thuoc )?)?(?P<name>khang sinh|ha sot|giam dau|khang viem|chong viem|nsaids?|corticoids?'
                        r'|khang histamin|thuoc ho|long dom|ha duong huyet|tieu duong|ha huyet ap|huyet ap|ha mo mau|mo mau|statins?'
                        r'|men vi sinh|vitamin(?! [a-z]\d)|thuoc ngu|an than|chong tram cam|loi tieu|khang acid|da day|nhuan trang'
                        r'|chong dong|tranh thai|giam can|khang nam|khang virus|chong say)\b')
CLASS_QUESTION = re.compile(r'\b(?:la gi|la thuoc gi|dung de lam gi|de lam gi|tac dung (?:gi|la gi)|cong dung|gom (?:nhung )?(?:thuoc )?nao'
                            r'|co nhung (?:loai|thuoc) (?:nao|gi)|loai nao|nhung thuoc nao|tri (?:benh )?gi|chua (?:benh )?gi)\b')
# G6.4: these class names are also conditions or organs ("tăng huyết áp", "hạ đường huyết", "nội soi dạ dày"):
# they name a medication class only with "thuốc"/"nhóm" before them.
CONDITION_CLASS_NAMES = frozenset({'huyet ap', 'ha huyet ap', 'tieu duong', 'ha duong huyet', 'da day', 'mo mau', 'ha mo mau'})
DEICTIC = re.compile(r'\b(?:thuoc|loai|san pham) (?:nay|kia|do|ay|tren|vua roi|vua nay|o tren)\b|\bno\b|\bthuoc (?:so )?\d\b')
MEDICAL_WORDS = re.compile(r'\b(?:thuoc|vien|uong|dung|mg|ml|toa|don|benh|sot|ho|dau|om|mang thai|tre|be|tuong tac|lieu|nhac|lich su|danh sach)\b|\d')
# "Bệnh này / cái đó / tài liệu này ...": the chatbot keeps no document topic between turns, so
# such a knowledge question cannot be resolved; retrieval would match only its generic words.
AMBIGUOUS_TOPIC = re.compile(r'\b(?:benh|cai|van de|chuyen|tinh trang|trieu chung|chu de|tai lieu|bai) (?:nay|do|kia|ay)\b')
# Diagnostic procedures and laboratory tests are not medication products (G5 review). A Latin-script
# term counts as a procedure only when the catalog has no match or suggestion for the turn, no
# medication wording is present, and the term is either a standard imaging / electrophysiology /
# laboratory abbreviation or is introduced by procedure wording ("chụp", "xét nghiệm", "siêu âm" ...).
# This is a vocabulary of a category, not of evaluation answers; unknown product names still route
# to the deterministic catalog lookup.
PROCEDURE_TERMS = re.compile(r'^(?:mri|ct|pet|spect|ecg|ekg|eeg|emg|xquang|x-quang|doppler|mammography|holter|hba1c|crp|cbc'
                             r'|tsh|psa|inr|egfr|ldl|hdl|scan|test|ultrasound|endoscopy|colonoscopy|biopsy|pet-ct|ct-scan)$')
# Procedure wording directly before the term (at most one word between: "siêu âm tim Doppler").
PROCEDURE_CONTEXT = re.compile(r'\b(?:chup|chieu|xet nghiem|sieu am|noi soi|quet|ket qua|chi so|phim|ky thuat|phuong phap'
                               r'|thu thuat|tam soat|chan doan hinh anh|dien tam do|dien nao do|cong huong tu|cat lop)(?: \w+)?$')
# G6.4: a turn that starts with a Vietnamese procedure or test name ("Nội soi dạ dày …", "Điện tâm đồ …").
VI_PROCEDURE = re.compile(r'^(?:(?:theo \w+ )?(?:cho (?:toi|minh) hoi )?)(?:chup(?: x quang| cong huong tu| cat lop)?|noi soi|sieu am|xet nghiem'
                          r'|dien tam do|dien nao do|do (?:mat do xuong|chuc nang ho hap|dien tim)|tam soat|sinh thiet)\b')
MEDICATION_CONTEXT = re.compile(r'\b(?:thuoc|vien|uong|mg|mcg|ml|siro|ong tiem|tiem|xit|nho mat|bao che|biet duoc|hoat chat)\b')
REPORT_CUE = re.compile(r'\b(?:dang (?:uong|dung)|duoc ke|bac si ke|them thuoc|ghi (?:thuoc|nhan|lai)|nhap thuoc|luu (?:thuoc|lai)'
                        r'|khong (?:con )?(?:uong|dung)(?: \S+){1,4} nua|da ngung)\b')

STILL_TAKES = re.compile(r'\b(?:van|hien)(?: con| dang)? (?:uong|dung|xai)\b')
ASKS_IF_FINE = re.compile(r'\b(?:co sao|sao khong|duoc khong|dc khong|vo tu|an toan|nguy hiem|ky|co duoc|the nao|co nen)\b|\b(?:khong|chua|sao|gi|nao)$')


@dataclass(frozen=True)
class RouteDecision:
    route: str
    kind: str = 'general'
    reason: str = ''
    mentions: tuple = ()
    safety: SafetyAssessment = field(default_factory=SafetyAssessment)
    refusal: str | None = None
    follow_up: bool = False
    unknown: tuple = ()  # Names in the message that the catalogue does not know, as written (medicine_names).

    @property
    def read_only(self):
        return self.route in READ_ONLY


def normalize(text):
    value = fold(text.strip()).lower()
    for pattern, replacement in SHORTHAND:
        value = re.sub(pattern, replacement, value)
    return ' '.join(re.sub(r'[^\w\s?%./-]', ' ', value).split())


def question_kind(value):
    for kind, pattern in KIND_CUES:
        if re.search(pattern, value):
            return kind
    return 'general'


def foreign_name(text):
    """A Latin-script word that is neither Vietnamese nor a document source: a product-like name.

    Used only with indication cues: an indication question about a product missing from
    the approved catalog must get the deterministic catalog answer, never document RAG.
    """
    for word in re.findall(r'[^\W\d_]+', text):
        if word.isascii() and len(word) >= 3 and word.lower() not in SOURCE_NAMES \
                and not VI_SYLLABLE.match(word.lower()):
            return True
    return False


def procedure_question(text):
    """True when every product-like Latin term of the turn reads as a diagnostic procedure or test."""
    value = normalize(text)
    if MEDICATION_CONTEXT.search(value):
        return False
    # A leading Vietnamese procedure name counts as a procedure term; any product-like Latin word must still
    # read as a procedure below ("Xét nghiệm xong thì Zentrivox …" stays a catalog lookup).
    terms = 1 if VI_PROCEDURE.match(value) else 0
    for match in re.finditer(r'[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*', fold(text)):
        word = match.group(0).lower()
        if word in SOURCE_NAMES or (VI_SYLLABLE.match(word) and not PROCEDURE_TERMS.match(word)):
            continue
        if not PROCEDURE_TERMS.match(word):
            before = ' '.join(normalize(fold(text)[:match.start()]).split()[-4:])
            if not PROCEDURE_CONTEXT.search(before):
                return False
        terms += 1
    return terms > 0


def route(text, *, safety, mentions=(), state='COLLECTING', pending_field=None, has_entries=False,
          has_context=False, catalog_available=True, document_question=False, suggestions=(), catalog_failed=False,
          unknown=()):
    """Pure routing decision. ``mentions`` are catalog matches from the caller, ``unknown`` the other names in the message.

    ``catalog_failed`` means a configured catalog raised: named-medication questions then get a
    deterministic "lookup unavailable" answer instead of falling through to generation/RAG."""
    value = normalize(text)
    stripped = value.rstrip('.!? ')
    mentions, unknown = tuple(mentions), tuple(unknown)
    if safety.emergency:
        return RouteDecision(EMERGENCY, reason='safety_gate', safety=safety)
    if stripped in CONTROL or is_confirmation(text) or CORRECTION.match(stripped) or explicit_backend_action(text):
        return RouteDecision(LEGACY, reason='workflow_control', safety=safety)
    if thanks(text):
        return RouteDecision(APP_HELP, kind='thanks', reason='thanks', safety=safety)
    direct = parse_correction(text)
    if direct is not None and (has_entries or direct.kind == EDIT):
        # G8.2: a complete correction of recorded information, or one that must be told apart from a wish to
        # change treatment. After confirmation that wish has no draft to correct, so it is refused as advice.
        if direct.kind != EDIT and state == 'COMPLETED':
            return RouteDecision(REFUSE_SCOPE, reason='dose_change', refusal='dose_change', safety=safety)
        return RouteDecision(LEGACY, reason='workflow_control', safety=safety)
    if has_entries and state != 'COMPLETED' and parse_status(text) is not None:
        return RouteDecision(LEGACY, reason='pending_answer', safety=safety)
    report = bool(REPORT_CUE.search(value) or record_request_marker(text)
                  # "…, tôi vẫn uống chung với Y": said as a fact, nothing is asked (G9.5.1).
                  or (mentions or unknown) and '?' not in text and STILL_TAKES.search(value) and not ASKS_IF_FINE.search(value))
    interaction = bool(INTERACTION_CUE.search(value))
    # "Ăn uống thế nào?" is about food; "Aspirin có làm đau dạ dày không?" is about a side effect.
    limit, usage = bool(LIMIT_CUE.search(re.sub(r'\ban uong\b', 'an', value)) or mentions and SIDE_EFFECT.search(value)), bool(USAGE_CUE.search(value))
    asks = bool(MED_QUESTION.search(value) or usage or limit or interaction)
    slot_pending = pending_field in {'name_raw', 'strength_raw', 'dosage_form_raw', 'purpose', 'target_entry',
                                     'interaction_target', 'medication_target', 'inference', 'usage_status', 'unread_medication',
                                     'check_medicines'}
    if slot_pending and not (asks and (mentions or not report)) and not application_help(text):
        return RouteDecision(LEGACY, reason='pending_answer', safety=safety)
    if mentions and catalog_available and interaction and not report:
        return RouteDecision(INTERACTION, reason='named_interaction', mentions=mentions, safety=safety, unknown=unknown)
    wished = NOTHING_TAKEN.sub(' ', value)  # "Tôi không uống thuốc gì" asks for nothing.
    for name, pattern in REFUSALS:
        if re.search(pattern, wished if name == 'prescribing' else value):
            if name == 'prescribing' and (mentions or unknown) and re.search(r'\bthuoc (?:\w+ )?ke don\b|\bcan (?:ke )?(?:don|toa)\b', value):
                break  # "X có phải thuốc kê đơn không?" asks about X, not for a prescription.
            if name == 'prescribing' and mentions and limit:
                break  # "Có nên uống <thuốc X> không?" is a usage-limit question about a named product.
            about = name in {'dose_change', 'stop_medication'}  # The medicine it is about is said back (G9.5).
            return RouteDecision(REFUSE_SCOPE, reason=name, refusal=name, safety=safety, mentions=mentions if about else (), unknown=unknown if about else ())
    if application_help(text) and not mentions:
        return RouteDecision(APP_HELP, reason='greeting', safety=safety)
    if HOW_TO.search(value) and not mentions:
        return RouteDecision(APP_HELP, kind='how_to', reason='how_to', safety=safety)
    if FAQ_SOURCES.search(value):
        return RouteDecision(FAQ, kind='sources', reason='faq_sources', safety=safety)
    if FAQ_EXPLAIN.search(value):
        return RouteDecision(FAQ, kind='explain_result', reason='faq_explain', safety=safety)
    if NO_TOPIC.fullmatch(value) and not mentions:
        if state == 'COMPLETED':
            return RouteDecision(FAQ, kind='explain_result', reason='no_topic_after_check', safety=safety)
        return RouteDecision(CLARIFY, kind='topic', reason='no_topic', safety=safety)
    kind = question_kind(value)
    term = CLASS_TERM.search(value)
    if term and term.group('name') in CONDITION_CLASS_NAMES and not re.match(r'(?:thuoc|nhom) ', term.group(0)):
        term = None
    if not mentions and not report and not interaction and not limit and term and CLASS_QUESTION.search(value):
        return RouteDecision(MED_CLASS, kind=term.group('name'), reason='medication_class', safety=safety)
    # Indication questions only: applicability questions ("… dùng được không?") keep the RAG
    # population checks, and may quote an English document title.
    procedure = not mentions and not suggestions and procedure_question(text)
    unknown_product = not mentions and usage and foreign_name(text) and not procedure
    if catalog_failed and not report and not interaction and not procedure and (NAMED_MED_QUESTION.search(value) or unknown_product):
        return RouteDecision(MED_LOOKUP, kind=kind, reason='catalog_unavailable', safety=safety)
    if mentions and catalog_available and not report:
        if limit:
            return RouteDecision(MED_LIMIT, kind=kind, reason='usage_limit', mentions=mentions, safety=safety, unknown=unknown)
        if usage:
            return RouteDecision(MED_USAGE, kind='indication', reason='indication', mentions=mentions, safety=safety, unknown=unknown)
        if asks or safety.level == 'CAUTION' or LOOK_UP_REQUEST.match(value):
            return RouteDecision(MED_LOOKUP, kind=kind, reason='named_lookup', mentions=mentions, safety=safety, unknown=unknown)
    # G9 (B026): the medicine of an earlier turn answers only a turn about it: one that points back ("nó", "thuốc này")
    # without naming something else first, or one that names no subject at all.
    pointer = DEICTIC.search(value)
    renamed = bool(unknown) and (pointer is None or any(value.find(normalize(name)) < pointer.start() for name in unknown))
    about_context = has_context and (usage or limit or kind != 'general') and names_no_other_subject(value)
    if not mentions and not report and catalog_available and not renamed and (pointer or about_context):
        if has_context or has_entries:
            target = INTERACTION if interaction and unknown and has_context else MED_LIMIT if limit else MED_USAGE if usage else MED_LOOKUP
            return RouteDecision(target, kind=kind, reason='context_follow_up', safety=safety, follow_up=True, unknown=unknown)
        if not interaction:
            return RouteDecision(CLARIFY_MED, reason='follow_up_without_context', safety=safety)
    # "… dùng được không?" about a document passage keeps the RAG population/applicability checks.
    applicability_only = limit and APPLICABILITY_CUE.search(value) and not LIMIT_CUE.search(APPLICABILITY_CUE.sub(' ', value))
    if not mentions and not report and (limit or usage) and not interaction and not procedure \
            and not (document_question and (applicability_only or not limit)):
        return RouteDecision(MED_LIMIT if limit else MED_USAGE, kind=kind, reason='unnamed_usage', safety=safety, unknown=unknown)
    if not mentions and not report and catalog_available and not procedure and (suggestions or NAMED_MED_QUESTION.search(value)) and not interaction:
        return RouteDecision(MED_LOOKUP, kind=kind, reason='unknown_name', safety=safety, unknown=unknown)
    if unknown_product and not report and not interaction:
        # Approval restrictions cannot be bypassed through documents (G5): without a catalog
        # match this stays a deterministic lookup answer, whatever the corpus says.
        return RouteDecision(MED_LOOKUP, kind=kind, reason='unknown_name', safety=safety, unknown=unknown)
    # "Còn Coversyl?": the same question about a name the catalogue does not know.
    what_about = re.search(r'\bcon \w.*\bthi sao\b|^(?:(?:the|vay|ma) )?(?:the |vay )?con (?:thuoc |ca )?\w[^?]{1,40}\?$', value)
    taken = unknown and re.search(rf"\b(?:uong|dung|xai|tiem|boi) (?:thuoc |them |vien )?(?:{'|'.join(re.escape(normalize(n)) for n in unknown)})\b", value)
    if taken and limit and catalog_available and not mentions and not report and not interaction and not procedure:
        return RouteDecision(MED_LIMIT, kind=kind, reason='unknown_name', safety=safety, unknown=unknown)  # "Cho bé uống X được không?": a medicine, not a document.
    if unknown and (asks or what_about) and catalog_available and (what_about or not document_question) and not mentions and not report and not interaction and not procedure:
        return RouteDecision(MED_LOOKUP, kind=kind, reason='unknown_name', safety=safety, unknown=unknown)
    if document_question and not mentions and not interaction and AMBIGUOUS_TOPIC.search(value):
        return RouteDecision(CLARIFY, kind='topic', reason='ambiguous_reference', safety=safety)
    if document_question and not mentions and not interaction:
        return RouteDecision(DOC_RAG, reason='knowledge_question', safety=safety)
    if procedure and (usage or asks) and not report and not interaction:
        return RouteDecision(DOC_RAG, reason='procedure_question', safety=safety)
    if (state != 'COMPLETED' and not has_entries and not report and not interaction and not mentions and not slot_pending
            and detect(text, Understanding()) == [Intent.UNKNOWN] and not MEDICAL_WORDS.search(value)):
        return RouteDecision(CLARIFY, reason='unknown', safety=safety)
    return RouteDecision(LEGACY, reason='intake_or_existing_flow', mentions=mentions, safety=safety)
