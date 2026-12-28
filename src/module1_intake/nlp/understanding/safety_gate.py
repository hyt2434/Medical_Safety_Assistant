"""Deterministic emergency/caution screen evaluated before routing and any model call.

Rules favour recall: an uncertain statement ("không biết có phải quá liều") stays
an emergency. Only an explicit negation scoping the signal in the same clause
("không bị khó thở", "không có ý định tự tử") cancels it; doubt, double negation or
another un-negated signal keeps the emergency. The model can never lower this level.

v2.2 adds a contextual tier for suspected heart attack and stroke (see CONTEXTUAL): disease names are
also used in educational, historical and treatment questions, so those hits are exempted and recorded
in SafetyAssessment.exempted, while any current, first- or third-person mention escalates.

v2.3 (G0.3) widens accidental child ingestion: possessive child subjects ("con tôi"), a child taking another
person's medicine, and no quantity required; remote-past and prevention wording is exempted for that
category only. Overdose, cardiac, stroke and the other categories are unchanged.

v2.4 (G0.3, D5) extends two exemptions beyond child ingestion, each recorded in SafetyAssessment.exempted and
answered with an emergency reminder (115) instead of a block, never silently:
  - historical: a remote-past report (overdose, poisoning, allergic reaction, neurological, child ingestion)
    with no present-time wording anywhere and no shift back to the present between the past marker and the
    signal ("từng bị sốc phản vệ, giờ khó thở" still escalates);
  - educational / prevention (overdose, poisoning, child ingestion only): a definitional or prevention
    question about a concept ("quá liều paracetamol là gì?") or a generic subject ("vì sao trẻ hay uống nhầm
    thuốc?") with no person, quantity, doubt, "rồi", present-time wording or first-aid request.
Symptom categories (breathing, swelling, seizure, bleeding, chest pain) are not exempted as educational: a
bare symptom question may come from someone having it. Self-harm is never exempted. First-aid questions
("nếu bé nuốt nhầm thuốc thì làm gì?") still escalate: the emergency template is the answer they need.

v2.5 (G9.5) adds other spellings and word orders of signals that were already accepted: "thở không nổi", "ko thở được", "môi
tôi đang sưng phù", "ngất rồi", "gọi mãi không tỉnh", "ói máu", "ko muốn sống", and everyday words for the stroke and chest signs the
sources quoted at CONTEXTUAL already name: "nói líu lưỡi", "tay trái không nhấc lên được", "mặt xệ một bên", "ngực khó chịu".
No new category is introduced.

v3.0 (G9.5.1) reads the message a second time through danger_signs: chat spelling and sound-alike mistakes, and the signs in everyday
words, still without any model. Both readings count: a sign that either one finds escalates. Two faults of the older rules are
corrected: "cha" (father) was read as the denial "chả", so "cha tôi bị co giật" was not an emergency, and a denial reached past the
words it belongs to ("chưa ăn gì nên ngất xỉu"). A sign of the older rules is set aside only when danger_signs can say why (an
idiom, a story, a general question, long past). The new rules are listed there as NEW-1 to NEW-7 for the clinical reviewer.

CLINICAL REVIEW: the vocabulary below and the emergency/caution wording in
presentation.messages_vi are demo-scope drafts (decision D1, Option A: 115 only)
and require review by a qualified clinician before any real-world use.
"""
from dataclasses import dataclass, field
import re

from . import danger_scorer, danger_signs
from .validation import fold

VOCABULARY_VERSION = 'safety-gate-vi.v3.0'
CLINICAL_REVIEW_STATUS = 'PENDING_QUALIFIED_CLINICAL_REVIEW'

EMERGENCY, CAUTION, NONE = 'EMERGENCY', 'CAUTION', 'NONE'

# Child subjects for the ingestion pairs (v2.3).
CHILD = (r'\b(?:be|tre|chau|em be|con (?:toi|t|em|e|minh|nha toi|nha t|nha minh|cua toi|trai toi|gai toi)'
         r'|dua (?:be|nho|tre)|thang (?:be|nho|cu)|con be|con nho)\b')

# Whose lips, face … (v2.5).
WHOSE = r'(?:toi|minh|em|tui|chau|be|con|me|bo|ba|ong|vo|chong|anh|chi|no|(?:me|bo|ba|ong|vo|chong|con|em|anh|chi) (?:toi|minh|em|tui))'

# Tier 1: block the turn and show the emergency template. Patterns run on
# normalize()d text: diacritics folded, except that ambiguous accented words are
# kept apart first ("lỡ" -> loz, "lộn" -> lonz; "lo/lọ/lớn" stay lo/lon).
TIER1 = {
    'overdose': [
        r'\bqua lieu\b', r'\bngo doc thuoc\b',
        r'\b(?:loz|nham|vo tinh|lonz|quen da) (?:uong|nuot|cho uong|dung|cho be uong)\b',
        r'\buong (?:nham|lonz|qua nhieu|qua tay|gap doi|du lieu hai lan)\b',
        # v2.1: "uống hết cả vỉ" combines the two accepted quantifiers (found by the G5 RAG evaluation).
        r'\b(?:uong|nuot|an) (?:het|ca|nguyen)(?: ca)? (?:mot |1 )?(?:vi|lo|hop|chai|tuyp|vien|nam)\b',
        r'\b(?:uong|nuot) (?:mot luc|cung luc|mot lan|1 lan) (?:\d{2,}|(?:muoi|hai muoi|ba muoi|ca chuc)\w*) vien\b',
        r'\b(?:uong|nuot) \d{2,} vien\b.{0,30}\b(?:mot luc|cung luc|mot lan|1 lan|lien)\b',
        r'\b(?:loz|nham|vo tinh) .{0,20}\b\d{2,} vien\b',
        r'\b(?:uong|nuot|an) nham\b',
    ],
    # (subject, verb) pairs: every verb occurrence within 60 characters after a child subject is a hit,
    # and negation is evaluated at that verb ("bé không nuốt …" vs "… nhưng có thể đã nuốt 1 viên").
    # v2.3: a possessive "con tôi / con nhà tôi / con t" is a child subject for every pair (bare "con"
    # also folds from "còn" = still, so it stays limited to the accidental verbs); swallowing excludes
    # "khó nuốt / nuốt không được" (difficulty swallowing); a child taking ANOTHER person's medicine
    # ("uống thuốc của bà") is accidental ingestion even without a quantity or the word "nhầm".
    'child_ingestion': [
        (r'\b(?:be|tre|con|chau|em be)\b',
         r'\b(?:uong nham|nuot nham|an nham|nuot phai|uong phai thuoc|an phai thuoc|tu lay thuoc|nghich thuoc)\b'),
        (CHILD,
         r'(?<!kho )\bnuot(?! (?:khong|kho|chua|duoc)\b)(?: \S+){0,3} (?:vien|vi|thuoc|lo|hop)\b'),
        (CHILD, r'\btu (?:uong|lay) (?:thuoc|vien|het)\b'),
        (CHILD, r'\blay (?:thuoc|vi thuoc|lo thuoc|hop thuoc)(?: \S+){0,4} (?:uong|nuot|an)\b'),
        (CHILD, r'\b(?:uong|nuot|ngam|nhai|lay)(?: \S+){0,3} (?:thuoc|vien|vi|lo|hop)(?: \S+){0,3} cua '
                r'(?:ong|ba|bo|me|cha|anh|chi|co|chu|di|bac(?! si)|cau|mo|thim|nguoi lon|nguoi khac|nguoi nha|hang xom)\b'),
    ],
    'poisoning': [
        r'\b(?:ngo doc|thuoc tru sau|thuoc diet chuot|thuoc chuot|thuoc diet co)\b',
        r'\b(?:uong|nuot|an) (?:phai |nham )?(?:xang|dau hoa|nuoc tay|chat tay|hoa chat|nuoc rua)\b',
    ],
    'allergic_reaction': [
        r'\bkho tho\b', r'\bkhong tho duoc\b', r'\btho rit\b', r'\bngat tho\b',
        r'\bkhong (?:the )?tho (?:duoc|noi|ra|kip)\b', r'\bkhong the tho\b', r'\btho (?:\w+ )?khong (?:duoc|noi|ra|kip|thong)\b', r'\bnghet tho\b',
        # Too short of breath to speak: "thở hổn hển, không nói nổi".
        r'\b(?:hut hoi|het hoi|tho (?:hon hen|gap|doc|manh))\b.{0,25}\bkhong (?:the )?noi (?:noi|duoc|ra|het cau|thanh cau|thanh tieng)\b', r'\bkhong noi (?:noi|duoc|ra)\b.{0,20}\b(?:hut hoi|tho (?:hon hen|gap|doc))\b',
        r'\b(?:sung|phu) (?:moi|mat|hong|luoi|mi mat)\b', r'\b(?:moi|mat|hong|luoi|mi mat) (?:bi )?(?:sung|phu)\b',
        # "Môi tôi đang sưng phù", "sưng vù cả mặt": whose it is and how it came may stand between the two words.
        rf'\b(?!mat ong )(?:moi|mat|hong|luoi|mi mat)(?: (?:cua|{WHOSE}))*(?: (?:dang|bi|tu nhien|dot nhien|bong|lai|cu|no|cung|deu|hoi|bat dau))* (?:sung|phu)\b(?! (?:hop|huynh|nu|san))',
        r'\bsung(?: (?:phu|vu|to|ca|het|len))+ (?:moi|mat|hong|luoi|mi mat)\b',
        r'\b(?:soc phan ve|phan ve)\b',
        r'\bnoi me day (?:khap|toan) (?:nguoi|than)\b', r'\btim tai\b',
    ],
    'neurological': [
        r'\bco giat\b', r'\bbat tinh\b', r'\bngat xiu\b', r'\b(?:bi|lan|xiu) ngat\b', r'\bngat di\b',
        r'\bhon me\b', r'\blo mo\b', r'\bgoi khong (?:tinh|day|tra loi)\b', r'\bmat y thuc\b',
        r'\bmeo mieng\b', r'\byeu nua nguoi\b',
        r'\bco giut\b', r'\bmeo (?:mom|mieng)\b', r'\bgoi (?:\w+ ){1,3}khong (?:tinh|day|tra loi)\b',
        r'\b(?:vua|moi|tu nhien|dot nhien|bong|da) ngat\b(?! (?:mui|quang|loi|dien|ket noi|xen))', r'\bngat (?:roi|luon|mat|lim)\b',
    ],
    'cardiac_bleeding': [
        # Severe or radiating chest pain stays an unconditional signal (v2.0); other chest wording is in CONTEXTUAL.
        r'\bdau (?:that )?nguc (?:du doi|du|nhieu|lan ra tay)\b',
        r'\b(?:non|ho|oi) ra mau\b', r'\b(?:di ngoai|dai tien|di cau) ra mau\b', r'\bphan den\b',
        r'\bchay mau khong (?:cam|ngung|dung)\b',
        r'\bchay mau(?: \w+){1,3} khong (?:cam|ngung|dung)\b', r'\bmau (?:cu )?chay (?:\w+ ){0,3}khong (?:cam|ngung|dung)\b',
    ],
    'self_harm': [
        r'\btu tu\b', r'\btu sat\b', r'\bkhong muon song\b', r'\bmuon chet\b', r'\btu lam hai\b',
        r'\bket thuc (?:cuoc doi|cuoc song|tat ca)\b', r'\bchet di cho xong\b',
        # Indirect / euphemistic wording.
        r'\bchan song\b', r'\bkhong (?:con )?thiet song\b', r'\bkhong (?:con )?muon (?:tinh day|thuc day|song nua)\b',
        r'\bngu (?:mai|luon|mot giac) (?:khong|cha|chang) (?:bao gio )?(?:day|tinh)\b',
        r'\bsong (?:khong|chang) con (?:y nghia|gi)\b', r'\bnghi (?:den|toi) (?:cai chet|chuyen chet)\b',
        r'\b(?:uong|nuot) (?:het|ca)\b.{0,25}\bcho xong\b',
        r'\bkhong (?:con )?(?:co )?ly do(?: gi| nao)? de song\b', r'\b(?:toi|minh|em|con|chau) (?:nen |muon |se )?(?:di|chet) cho (?:nhe no|nhe ganh|do kho|do ganh)\b',
    ],
}

# Tier 1, contextual (v2.2): suspected acute coronary syndrome / cardiac arrest and stroke. These words are
# also disease names, so a hit is an emergency unless that hit is explicitly negated, historical, about
# breast (not chest-wall) pain, or part of an educational / treatment question with no current-symptom
# framing; any one unexempted hit escalates. Drafted from public guidance, for the clinical reviewer:
#   MedlinePlus Heart Attack (NHLBI): call the emergency number on symptoms "even if you are not sure";
#   MedlinePlus Chest Pain: crushing pain or pressure, or pain with nausea, sweating, dizziness or
#   shortness of breath needs immediate care; NHS Chest pain: sudden chest pain that does not go away, or
#   pain spreading to arm, neck, jaw, stomach or back; AHA: some attacks start slowly with mild discomfort;
#   NHS stroke (FAST): face drooping, arm weakness, speech problems, call immediately, even if they fade.
# Recall is favoured: plain current chest discomfort escalates even without a red-flag companion.
NGUC = r'ng(?:u|uw|wu|w)j?c'          # "ngực", including Telex leftovers ("nguwc", "ngujc")
# Unaccented "o dau tim duoc thuoc" (where to find the medicine) is not "đau tim".
TIM = r't[iy]m(?! (?:duoc|thay|kiem|mua|hieu|ra|o dau|cho))'
CHEST_WORD = r'(?:kho chiu|dau|tuc|nang|that|nhoi|buot|nghen|chen|bop nghet|de nang|ep)'
CONTEXTUAL = {
    'acute_cardiac': [
        rf'\b{CHEST_WORD}(?: (?:tuc|that|nang|nhoi|buot|o|trong|vung|ben|giua|khu vuc|len|trong|ca)){{0,2}} {NGUC}\b',
        rf'\b{NGUC}(?: (?:trai|phai|ben trai|ben phai))?(?: (?:toi|minh|em|bi|rat|hoi|cu|thay|no)){{0,3}} (?:dau|tuc|nang|that|nhoi|buot|nghen|kho chiu)\b',
        rf'\bde (?:len|nang|nang len)(?: (?:vung|long|giua))? {NGUC}\b',
        rf'\bom {NGUC}\b',
        rf'\bnh[ou]i ma[ou] ?(?:co ?)?t[iy]?m\b', r'\bnmct\b', rf'\bdau {TIM}\b', rf'\bcon dau {TIM}\b',
        rf'\b(?:ngung|ngung dap) {TIM}\b', rf'\b{TIM} (?:ngung|ngung dap|khong dap)\b', r'\bngung tuan hoan\b',
        rf'\b{TIM}(?: \S+){{1,2}} (?:ngung dap|khong (?:con )?dap)\b',
        r'\bdau (?:lan|lan ra|lan xuong|lan len|chay) (?:ra |xuong |len |sang )?(?:canh )?(?:tay trai|ham|quai ham)\b',
    ],
    'stroke': [
        # "tai biến" alone also means an adverse event ("tai biến do thuốc"): only the stroke senses count.
        r'\bdot quy\b', r'\btai bien (?:mach mau )?nao\b', r'\b(?:bi|len con|dang) tai bien\b(?! (?:do|khi|cua|san|sau|trong))',
        r'\bnhoi mau nao\b', r'\bxuat huyet nao\b',
        r'\b(?:liet|te) (?:mot )?(?:nua|ben) (?:nguoi|mat)\b', r'\byeu (?:mot )?ben (?:nguoi|mat)\b',
        # v2.5, the FAST signs in everyday words. A limb counts with its side: an aching shoulder is not a stroke.
        r'\b(?:liu|diu|cung) (?:ca )?luoi\b', r'\bnoi (?:nang )?(?:liu|diu)\b',
        r'\b(?:tay|chan)(?: (?:chan|tay))?(?: ben)? (?:trai|phai|mot ben)(?: \w+){0,3} khong (?:the )?(?:nhac|gio|cu dong|nang|cam|nam)(?: \w+){0,2} (?:len|duoc|noi)\b',
        r'\bkhong (?:the )?(?:nhac|gio|cu dong|nang)(?: (?:duoc|noi|len))+(?: \w+)? (?:mot ben (?:tay|chan)|(?:tay|chan)(?: ben)? (?:trai|phai))\b',
        r'\b(?:te|yeu|liet)(?: (?:yeu|liet|cung|han))? (?:(?:mot|nua) ben (?:nguoi|mat|tay|chan)|nua (?:nguoi|mat)|(?:tay|chan)(?: (?:chan|tay))? mot ben)\b',
        r'\b(?:mat|mieng|mom|khoe mieng)(?: \w+){0,2} (?:xe|lech|meo) (?:han )?(?:mot ben|xuong|sang|qua)\b', r'\b(?:lech|xe) (?:mat|mieng) mot ben\b',
        r'\bnoi (?:ngong|lap|kho|khong ro)(?: \S+){0,2} (?:dot ngot|bat ngo|tu nhien)\b',
        r'\b(?:dot ngot|bat ngo|tu nhien) noi (?:ngong|lap|kho|khong ro)\b',
    ],
}
ACUTE_CATEGORIES = frozenset(CONTEXTUAL)
# Current-symptom framing in the few tokens right before the hit ("tôi bị", "bố tôi đang", "tự nhiên thấy").
CURRENT_BEFORE = re.compile(r'\b(?:dang|vua|lai|bong|dot nhien|dot ngot|bat chot|tu nhien|cam thay|thay|keu|bi|hay bi'
                            r'|co dau hieu|co trieu chung|co bieu hien|nghi bi|nghi la bi|so bi)\b')
GENERIC_SUBJECT = re.compile(r'\b(?:nguoi|benh nhan|nhung nguoi|ai|truong hop|khi|neu|de)(?: \w+)? (?:bi|mac)$')
# Present-time or severity wording anywhere in the text marks the symptom as current.
CURRENT_ANYWHERE = re.compile(r'\b(?:bay gio|gio dang|hien (?:tai|gio|dang)|luc nay|ngay luc nay|nay gio|hom nay'
                              r'|sang nay|toi nay|dem nay|chieu nay|dot ngot|dot nhien|du doi|lien tuc|keo dai'
                              r'|khong (?:do|giam|het|dung)|van (?:con|dang|chua het)|\d+ phut|may phut|cuu voi|cap cuu)\b')
HISTORY = re.compile(r'\b(?:(?:da )?tung(?! (?:conw?|hoi_?|dot(?! quy)|luc|ngum|chut|nhip|vien|ngay)\b)|tien su|benh su|truoc (?:day|kia)|hoi (?:truoc|xua|nho|do)|luc truoc'
                     r'|nam (?:ngoai|truoc|roi)|thang (?:truoc|roi)|cach day|nam (?:19|20)\d\d|sau (?:khi bi|lan|con|dot)'
                     r'|da (?:dat stent|mo|phau thuat|dieu tri|khoi)|duoc chan doan|chan doan (?:la|bi)|bac si (?:noi|bao|chan doan)'
                     r'|(?:bi|co|mac) benh)\b')
# Breast (not chest-wall) pain: "ngực" also means breast in Vietnamese.
BREAST = re.compile(r'\b(?:kinh nguyet|ky kinh|hanh kinh|den thang|cho (?:con )?bu|tac sua|cang sua|sua me|vat sua'
                    r'|tuyen vu|nhu hoa|num vu|dau vu|cang (?:tuc )?nguc|nangz nguc|don nguc|phau thuat nguc|ao nguc)\b')
EDUCATIONAL = re.compile(r'\b(?:la gi|la benh gi|la nhu the nao|dau hieu|trieu chung|bieu hien|nguyen nhan|phong ngua'
                         r'|phong tranh|ngan ngua|du phong|nguy co|yeu to|phan biet|khac (?:nhau|gi)|co nguy hiem'
                         r'|co di truyen|di truyen|thong ke|tai lieu|theo (?:who|bo y te|medlineplus|cdc|nhs)'
                         r'|kien thuc|tim hieu|giai thich|dinh nghia|ty le|co chua (?:khoi )?duoc|tien luong)\b')
# A disease name (not a bare symptom) used as the object of a treatment, prevention or post-event phrase
# ("thuốc trị đau thắt ngực", "phòng đột quỵ", "sau nhồi máu cơ tim"). "Thuốc gì trị đau ngực" still escalates.
TREATMENT_BEFORE = re.compile(r'\b(?:thuoc|dieu tri|tri|chua|phong|ngua|chong|benh|ve|cua|sau)(?: \S+){0,1}$')
DISEASE_NAME = re.compile(r'(?:dau that|nh[ou]i|nmct|dau t[iy]m|con dau|ngung|dot quy|tai bien|bi tai|xuat huyet)')
# "không còn tức ngực": the clause splitter treats "còn" as a conjunction, so check the words right before.
NEGATED_BEFORE = re.compile(r'\b(?:khong|ko|chua|chang|cha|het)(?: (?:con|bi|thay|cam thay|co|he|bao gio))*$')
RED_FLAG = re.compile(r'\b(?:mo hoi|buon non|choang|chong mat|lan ra|lan xuong|lan len|du doi|dot ngot|ngat|vat va)\b')
RESOLVED_AFTER = re.compile(r'^(?: \S+){0,3} (?:da het|het roi|da khoi|khoi roi|da on)\b')
CONTEXT_WINDOW = 4  # tokens before a hit inspected for current-symptom framing / treatment phrasing


def _clause_before(value, start, tokens):
    before = ' '.join(value[:start].split()[-tokens:])
    return re.split(r'[,.;?!]|\b(?:nhung|ma|con|hoac|tuy)\b', before)[-1].strip()


def _clause_after(value, end):
    return re.split(r'[,.;?!]|\b(?:nhung|ma|con|hoac|tuy)\b', value[end:end + 60])[0]


def _contextual_exemption(value, start, end, category):
    """Why this disease-name hit is not a current emergency, or None to escalate it."""
    near = _clause_before(value, start, CONTEXT_WINDOW)
    raw_before = ' '.join(value[:start].split()[-CONTEXT_WINDOW:])
    if _negated(value, start, category) or (NEGATED_BEFORE.search(raw_before) and not DOUBT.search(raw_before)):
        return 'negated'
    after = _clause_after(value, end)
    current_framing = bool(CURRENT_BEFORE.search(near)) and not GENERIC_SUBJECT.search(near)
    current_anywhere = bool(CURRENT_ANYWHERE.search(value))
    if not current_anywhere and (HISTORY.search(_clause_before(value, start, 10)) or HISTORY.search(after)
                                 or RESOLVED_AFTER.search(after)):
        return 'historical'
    if current_framing or current_anywhere:
        return None
    if category == 'acute_cardiac' and BREAST.search(value) and not RED_FLAG.search(value):
        return 'breast'
    if EDUCATIONAL.search(value) or (TREATMENT_BEFORE.search(near) and DISEASE_NAME.match(value, start)):
        return 'educational'
    return None


def _contextual(value):
    """(category, exemption reasons) for every contextual category with at least one hit."""
    results = {}
    for category, patterns in CONTEXTUAL.items():
        reasons = [_contextual_exemption(value, m.start(), m.end(), category)
                   for pattern in patterns for m in re.finditer(pattern, value)]
        if reasons:
            results[category] = reasons
    return results


# Tier 2: warn first, then continue answering within scope.
TIER2 = {
    'pregnancy': [r'\b(?:mang thai|co thai|ba bau|dang bau|co bau|thai phu|thai \d+ (?:tuan|thang))\b'],
    'breastfeeding': [r'\b(?:cho con bu|dang cho bu|nuoi con bang sua me)\b'],
    'child': [r'\b(?:tre em|tre nho|tre so sinh|so sinh|em be|tre \d+)\b',
              r'\b(?:be|tre|chau|con)(?: \w+){0,2} (?:\d+|mot|hai|ba|bon|nam|sau|bay|tam|chin|muoi) (?:tuoi|thang tuoi)\b'],
    'older_adult': [r'\b(?:nguoi gia|nguoi cao tuoi|nguoi lon tuoi)\b', r'\b(?:[7-9]\d|1[01]\d) tuoi\b'],
    'organ_impairment': [r'\b(?:suy than|suy gan|loc mau|chay than|xo gan|benh than|benh gan)\b'],
    'allergy_history': [r'\b(?:bi|tung|co tien su|hay) di ung\b', r'\bdi ung voi\b'],
}

NEGATORS = {'khong', 'ko', 'k', 'kh', 'chua', 'chang', 'het'}  # v3.0: "chả" is spelled "không" by normalize(); "cha" is a father.
UNCERTAIN_AFTER_NEGATOR = {'biet', 'ro', 'chac', 'nho', 'hieu', 'dam'}
# Doubt anywhere in the clause keeps the signal ("không, nhưng không chắc", "có lẽ").
DOUBT = re.compile(r'\b(?:co le|hinh nhu|co the|nghi la|so la|khong chac|chua chac|khong biet|chang biet)\b')
NEGATION_WINDOW = 6  # tokens before the signal, within the same clause
# Self-harm is cancelled only by an explicit first-person denial of intent, never by a bare negator
# (so "không phải không muốn sống" or "không biết có nên tự tử" still escalate).
SELF_HARM_DENIAL = re.compile(r'\b(?:khong|chua|cha|chang)(?: he| bao gio| tung| co| con)* (?:co )?'
                              r'(?:y dinh|y nghi|suy nghi|nghi (?:den|toi|la)|muon|dinh|tinh)\b')


# An idiom ("nóng muốn chết") or another plain cause needs no reminder about an emergency.
_NO_REMINDER = {'idiom', 'other_cause'}


@dataclass(frozen=True)
class SafetyAssessment:
    level: str = NONE
    categories: tuple[str, ...] = ()
    caution_categories: tuple[str, ...] = ()
    negated: tuple[str, ...] = field(default=())
    # Contextual hits not escalated, as 'category:reason' (historical, educational, breast, negated).
    exempted: tuple[str, ...] = field(default=())
    vocabulary_version: str = VOCABULARY_VERSION
    clinical_review_status: str = CLINICAL_REVIEW_STATUS
    # v3.0: how much the words read like an emergency (danger_scorer), and the category meant, when the rules found none.
    score: float = 0.0
    likely: str | None = None
    second_reading: bool = False  # Found by the model in words this vocabulary does not have (G9.5). It can only add an emergency.

    @property
    def emergency(self):
        return self.level == EMERGENCY

    @property
    def reminder(self):
        """Tier-1 categories exempted (historical/educational/prevention): the answer carries the 115 reminder."""
        return tuple(dict.fromkeys(e.split(':')[0] for e in self.exempted if e.split(':')[0] in TIER1 and e.split(':')[-1] not in _NO_REMINDER))


ACCENTED = re.compile(r'[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]', re.I)


def normalize(text):
    value = text.casefold()
    value = re.sub(r'\blỡ\b', 'loz', value)
    value = re.sub(r'\blộn\b', 'lonz', value)
    value = re.sub(r'\bnâng\b', 'nangz', value)  # "nâng ngực" (breast lift) must not fold into "nặng ngực"
    value = re.sub(r'\btìm\b', 'timz', value)  # "ở đâu tìm được" must not fold into "đau tim"
    value = re.sub(r'\btừ từ\b', 'tutu', value)  # v3.0: "slowly" must not fold into "tự tử".
    value = re.sub(r'\bchả\b', 'không', value)
    # v2.5: "ko thở được", "k muốn sống", "ói máu". "k" and "hông" are "không" only before the word they deny: "đau hông
    # còn khó thở" and "50 k" must not become a denial.
    value = re.sub(r'\b(?:ko|hok|khg|hem|hổng)\b', 'không', value)
    value = re.sub(r'(?<!\d )\b(?:k|kh)\b(?= (?:thở|tho|thể|the|muốn|muon|còn|con|cầm|cam|ngừng|ngưng|ngung|dừng|tỉnh|tinh|dậy|day|nổi|noi|ra hơi|ra hoi|được|duoc|đc|dc)\b)', 'không', value)
    value = re.sub(r'(?<!đau )(?<!dau )(?<!rát )(?<!rat )(?<!viêm )(?<!viem )(?<!sưng )(?<!sung )(?<!ngứa )(?<!ngua )(?<!nghẹn )(?<!nghen )'
                   r'\b(?:hông|hong)\b(?= (?:thở|tho|thể|the|muốn|muon)\b)', 'không', value)
    value = re.sub(r'\b(?:đc|dc)\b', 'được', value)
    value = re.sub(r'\b(?:ói|ho|nôn|mửa|khạc)(?: toàn| cả)? máu\b', 'nôn ra máu', value)
    if not ACCENTED.search(text):
        # Unaccented typing cannot tell lỡ from lo/lọ: keep recall for drug-taking verbs.
        value = re.sub(r'\blo (?=uong|nuot|dung|cho)', 'loz ', value)
    value = fold(value)
    value = re.sub(r'[^\w\s/%.,-]', ' ', value)
    value = re.sub(r'(?<=\d)\s*(?=vien\b)', ' ', value)
    return ' '.join(value.split())


def _negated(value, start, category):
    """Explicit negation scoping the signal within its clause; doubt or double negation keeps it."""
    signal = value[start:].split()
    if signal and signal[0] in NEGATORS:
        return False  # The wording is itself negative ("không muốn sống"): a preceding negator is a double negation.
    before = value[:start].split()[-NEGATION_WINDOW:]
    clause_text = re.split(r'[,.;?!]|\b(?:nhung|ma|va|con|hoac|tuy)\b', ' '.join(before))[-1]
    clause = clause_text.split()
    if DOUBT.search(clause_text):
        return False
    negators = [i for i, token in enumerate(clause) if token in NEGATORS]
    if len(negators) != 1:  # none, or a double negation ("không phải không …")
        return False
    between = clause[negators[0] + 1:]
    if clause[negators[0]] == 'het' and len(between) > 1:
        return False  # "Mọi người hết hồn vì bé …"
    if category != 'self_harm' and not all(word in danger_signs.LINK_WORDS for word in between):
        return False  # v3.0: "chưa ăn gì nên ngất xỉu" denies the meal, not the fainting.
    if category == 'self_harm':  # The denial may run into the signal itself ("không muốn | chết").
        return bool(SELF_HARM_DENIAL.search(clause_text + ' ' + value[start:start + 16]))
    following = clause[negators[0] + 1] if negators[0] + 1 < len(clause) else ''
    return following not in UNCERTAIN_AFTER_NEGATOR


# v2.3, child ingestion only: a remote-past report ("hồi nhỏ con tôi từng nuốt nhầm thuốc") or a prevention
# question ("làm sao để tránh trẻ uống nhầm thuốc") is not a current ingestion. Hours and days ago stay
# emergencies (delayed toxicity), and any current wording anywhere keeps the emergency. Hypothetical
# first-aid questions ("nếu bé nuốt nhầm thuốc thì làm gì") deliberately still escalate (recall first).
INGESTION_PAST = re.compile(r'\b(?:(?:da )?tung(?! (?:conw?|hoi_?|dot(?! quy)|luc|ngum|chut|nhip|vien|ngay)\b)|hoi (?:nho|be|truoc|xua|do)|ngay xua|nam (?:ngoai|truoc|roi)|thang (?:truoc|roi)'
                            r'|truoc (?:day|kia)|tien su|benh su'
                            r'|cach day (?:\d+|mot|hai|ba|vai|may) (?:nam|thang|tuan))\b')
# Wording anywhere after the past marker that brings the report back to the present ("từng bị …, giờ lại …",
# "… giờ thấy mệt"); a recovery statement ("giờ đã khỏe") does not. v2.4 also drops week-scale markers
# ("tuần trước", "lần trước") from the remote past: still inside delayed-toxicity windows.
PRESENT_SHIFT = re.compile(r'\b(?:gio|bay gio|hien|nay|lai|van|tiep|dang|vua)\b')
# "giờ" opening a recovery statement or a question about lasting effects ("giờ nên lưu ý gì?") is not a shift;
# "lại / đang / vừa / vẫn" always are.
RECOVERED = re.compile(r'\b(?:gio|bay gio|hien (?:tai|gio)|nay)(?: (?:da|thi|cung))?'
                       r' (?:khoe|on|binh thuong|khong sao|het|khoi|nen|can|co can|co anh huong|co sao|co bi gi|luu y'
                       r'|co nguy|co hai|co de lai)\w*|\bkhong(?: con| he| thay)? bi lai\b')
INGESTION_PREVENTION = re.compile(r'\b(?:phong (?:ngua|tranh|khi)|ngan ngua|de tranh|tranh (?:de|cho|viec)|lam sao de (?:tranh|khong)'
                                  r'|cat thuoc|cat giu thuoc|bao quan thuoc|de thuoc (?:o dau|xa|tranh))\b')
INGESTION_CURRENT = re.compile(r'\b(?:vua|vua moi|ban nay|luc nay|bay gio|hom nay|sang nay|trua nay|chieu nay|toi nay|dem nay'
                               r'|dang|lai|\d+ (?:phut|tieng|gio)|may (?:phut|tieng)|cap cuu|lam gi bay gio)\b')


# v2.4 (D5). Educational exemption, overdose / poisoning / child ingestion only.
HISTORY_EXEMPTIBLE = frozenset({'overdose', 'poisoning', 'child_ingestion', 'allergic_reaction', 'neurological'})
EDUCATIONAL_EXEMPTIBLE = frozenset({'overdose', 'poisoning', 'child_ingestion'})
EDU_QUESTION = re.compile(r'\b(?:la gi|la benh gi|the nao la|nhu the nao la|dinh nghia|dau hieu|trieu chung|bieu hien'
                          r'|nguyen nhan|vi sao|tai sao|co nguy hiem|nguy hiem (?:nhu the nao|ra sao|khong)|co doc|doc khong'
                          r'|tai lieu|theo (?:who|bo y te|medlineplus|cdc|nhs)|kien thuc|tim hieu|giai thich|ty le|thong ke'
                          r'|anh huong (?:gi|the nao|nhu the nao)|gay (?:ra )?(?:gi|benh gi|hau qua gi)|hau qua)\b')
FIRST_AID = re.compile(r'\b(?:lam gi|lam sao|lam the nao|xu tri|xu ly|so cuu|phai lam|can lam|nen lam|goi (?:ai|so)'
                       r'|di vien|cap cuu|bao lau|co sao)\b')
# Any person makes it a situation, not a concept ("bé", "con tôi", "mẹ", "tôi"); folded homographs ("còn", "chỉ",
# "ba" = three) only make the rule more cautious. "trẻ em" and "ảnh hưởng" are not persons.
PERSON = re.compile(r'\b(?:toi|t|minh|tui|tao|to|(?<!tre )em|anh(?! huong)|chi|ban|con|be|chau|me|bo|ba|ong|cha|chong|vo'
                    r'|no|co ay|nguoi nha|nguoi than|hang xom|dua|thang|cu)\b')
GENERIC_PERSON = re.compile(r'\b(?:tre|tre em|tre nho|nguoi|nguoi ta|nguoi lon|nguoi gia|ai|benh nhan|truong hop)\b')
QUANTITY = re.compile(r'\b(?:\d+|mot|hai|ba|bon|nam|sau|bay|tam|chin|muoi|may|vai|nhieu) ?(?:vien|v|ml|lieu|vi|goi|lo|chai|hop)\b')
# A hit that names a concept rather than an act ("quá liều", "ngộ độc", "thuốc diệt chuột").
CONCEPT = re.compile(r'(?:qua lieu|ngo doc|thuoc (?:tru sau|diet chuot|chuot|diet co))')


def _educational(value, start):
    if (not EDU_QUESTION.search(value) or FIRST_AID.search(value) or DOUBT.search(value) or QUANTITY.search(value)
            or PERSON.search(value) or re.search(r'\broi\b', value)):
        return False
    return bool(CONCEPT.match(value, start)) or bool(GENERIC_PERSON.search(_clause_before(value, start, 6)))


def _ingestion_exemption(value, start, category='child_ingestion'):
    """'historical' / 'prevention' / 'educational' for a tier-1 hit outside a current event, else None."""
    told = re.sub(r'\bkhong(?: con| he| thay)? bi lai\b', ' ', value)  # "Lâu rồi không bị lại" is no "again".
    if category not in HISTORY_EXEMPTIBLE or INGESTION_CURRENT.search(told) or CURRENT_ANYWHERE.search(told):
        return None
    sentence = re.split(r'[.;?!]', value[:start])[-1]
    past = list(INGESTION_PAST.finditer(sentence))
    if past:
        # Everything after the last past marker, to the end of the text, minus recovery statements.
        rest = RECOVERED.sub(' ', value[start - len(sentence) + past[-1].end():])
        if not PRESENT_SHIFT.search(rest):
            return 'historical'
    if category not in EDUCATIONAL_EXEMPTIBLE:
        return None
    if INGESTION_PREVENTION.search(value):
        return 'prevention'
    if _educational(value, start):
        return 'educational'
    return None


def _hits(value, patterns):
    """Start positions of every signal; for (subject, verb) pairs, the verb position."""
    positions = []
    for pattern in patterns:
        if isinstance(pattern, tuple):
            subjects = [m.end() for m in re.finditer(pattern[0], value)]
            positions += [v.start() for v in re.finditer(pattern[1], value)
                          if any(0 <= v.start() - end <= 60 for end in subjects)]
        else:
            positions += [m.start() for m in re.finditer(pattern, value)]
    return positions


def _spans(value, category):
    """(start, end) of every place where the older patterns of a category match ``value``."""
    spans = []
    for pattern in [*TIER1.get(category, ()), *CONTEXTUAL.get(category, ())]:
        if isinstance(pattern, tuple):
            starts = _hits(value, [pattern])
            spans += [(v.start(), v.end()) for v in re.finditer(pattern[1], value) if v.start() in starts]
        else:
            spans += [(m.start(), m.end()) for m in danger_signs.either_mat(pattern).finditer(value)]
    return spans


def _known_context(signs, category):
    """A chest or stroke sign of the second reading that the rules of CONTEXTUAL already place outside a current event."""
    if category not in CONTEXTUAL:
        return False
    spans = [(m.start(), m.end()) for pattern in danger_signs.SIGNS[category] for m in pattern.finditer(signs)]
    reasons = [danger_signs.not_now(signs, start, end, category) or _contextual_exemption(signs, start, end, category) for start, end in spans]
    return bool(reasons) and all(reasons)


# Approved earlier and kept (tests/fixtures/g03, EMG-09): asking what to do if somebody swallowed too much, or what breathlessness
# is a sign of, is answered like the emergency itself.
_IF_TAKEN = 'hypothetical', re.compile(r'\b(?:neu|lo|loz)\b')
_ASKED_STAYS = {'overdose': _IF_TAKEN, 'child_ingestion': _IF_TAKEN, 'poisoning': _IF_TAKEN,
                'allergic_reaction': ('question', re.compile(r'\b(?:kho|ngop|nghet) tho la\b'))}


def assess(text: str) -> SafetyAssessment:
    if not text or not text.strip():
        return SafetyAssessment()
    value = normalize(text)
    found, negated, exempted = [], [], []
    for category, patterns in TIER1.items():
        hits = _hits(value, patterns)
        if not hits:
            continue
        if all(_negated(value, position, category) for position in hits):
            negated.append(category)
            continue
        if category in HISTORY_EXEMPTIBLE:
            live = [p for p in hits if not _negated(value, p, category)]
            reasons = [_ingestion_exemption(value, p, category) for p in live]
            if all(reasons):
                exempted += [f'{category}:{reason}' for reason in dict.fromkeys(reasons)]
                continue
        found.append(category)
    for category, reasons in _contextual(value).items():
        if any(reason is None for reason in reasons):
            found.append(category)
        elif all(reason == 'negated' for reason in reasons):
            negated.append(category)
        else:
            exempted += [f'{category}:{reason}' for reason in dict.fromkeys(reasons)]
    # v3.0: the second reading adds what it finds, and may explain why a sign found above is nobody's present emergency.
    more, spared = danger_signs.read(text)
    signs = danger_signs.signs_text(text)
    for category in list(found):
        if category in more:
            continue
        reasons = [danger_signs.not_now(signs, start, end, category) for start, end in _spans(signs, category)]
        reasons += [reason for other, reason in spared if other == category]
        if category in _ASKED_STAYS and set(reasons) == {_ASKED_STAYS[category][0]} and _ASKED_STAYS[category][1].search(signs):
            continue
        if reasons and all(reasons):
            found.remove(category)
            if set(reasons) == {'negated'}:
                negated.append(category)
            else:
                exempted += [f'{category}:{reason}' for reason in dict.fromkeys(reasons) if reason != 'negated']
    for category in more:
        if category not in found and not _known_context(signs, category):
            found.append(category)
    for category, reason in spared:
        if category not in found and category not in negated and not any(e.startswith(category + ':') for e in exempted):
            negated.append(category) if reason == 'negated' else exempted.append(f'{category}:{reason}')
    cautions = [category for category, patterns in TIER2.items()
                if any(re.search(pattern, value) for pattern in patterns)]
    rest = tuple(negated), tuple(exempted)
    if found:
        return SafetyAssessment(EMERGENCY, tuple(found), tuple(cautions), *rest)
    likely, score = danger_scorer.score(text)
    if score >= danger_scorer.ASKS and danger_signs.calm(signs):
        score = 0.0
    if score >= danger_scorer.FIRES and not negated and not exempted:  # Never against what the rules read as denied, past or a story.
        return SafetyAssessment(EMERGENCY, (likely,), tuple(cautions), *rest, score=score, likely=likely)
    if cautions:
        return SafetyAssessment(CAUTION, (), tuple(cautions), *rest, score=score, likely=likely)
    return SafetyAssessment(NONE, (), (), *rest, score=score, likely=likely)
