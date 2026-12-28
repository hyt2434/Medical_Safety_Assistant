"""Which medicine names a message contains, beyond those the catalogue knows (G9 phase 1).

Pure text rules, no I/O. An answer must never be about another medicine than the one asked (B026), must not skip a name
silently (B023), and a class or a purpose ("thuốc huyết áp") is not a name (B015). A name found here is only reported back
to the user: it is never corrected, matched or stored by these rules.
"""
from dataclasses import dataclass
import re
import unicodedata

from .validation import fold

# One unaccented Vietnamese syllable (onset, 1-3 vowels, coda). Product names such as "Wegovy" or "Zentrivox" are not
# syllables, while "gung", "tra", "hoa", "theo" are.
VI_SYLLABLE = re.compile(r'^(?:ngh|ng|nh|ch|gh|gi|kh|ph|qu|th|tr|[bcdghklmnprstvx])?[aeiouy]{1,3}(?:ng|nh|ch|[cmnpt])?$')
# Document sources users may name; not medication products.
SOURCE_NAMES = {'who', 'medlineplus', 'nccih', 'mothertobaby', 'otis', 'ndss', 'ukhsa', 'hcdc', 'cdc', 'radiologyinfo'}
# Latin words of an ordinary health question that name no medicine: conditions, procedures, chat and web words.
_OTHER_WORDS = frozenset('''
covid corona virus stress gout zona eczema lupus parkinson alzheimer migraine asthma cancer cholesterol glucose protein enzyme
helicobacter pylori ebola zika rubella herpes hiv aids hpv stent insulin hormone vitamin omega collagen calorie calo carb fast
scan test xray doppler ecg eeg mri hba1c marathon yoga gym keto cafe coffee cocktail whisky vodka soda
admin shop app chat bot chatbot online offline email web website google facebook zalo youtube tiktok video link please thank thanks hello
okay oke haha hihi hehe huhu alo sorry doctor pharmacy tablet capsule siro brand generic
hnay hqua hwa hjo bjo hnao hsao ngta nchung nch mngi mng thkinh bthg trog khog nhg dung nghieng khuyu nguyen tieubach'''.split())
_UNITS = frozenset('mg mcg ug g gam gram ml l iu ui vien nen nang sui bao phim goi ong lo chai hop vi tuyp loai dang ham luong'.split())
_JOIN = frozenset({'va', 'voi', 'hay', 'hoac', 'cung'})
_MODIFIERS = frozenset({'extra', 'plus', 'forte', 'fort', 'max', 'duo', 'retard', 'kid', 'kids', 'baby', 'mr', 'sr', 'xr', 'er', 'cr', 'odt'})
# Words after which a name has ended: what is asked or said about it.
_AFTER_NAME = frozenset('''dung uong co la tri chua cong tac thi thanh can nen bi nhau chung duoc khong khac giong gay lam nhu bao may do cua hang
nao gi sao the tot de cho o tai con roi nua se dang da phai moi hoat xuat hang'''.split())
# Words before a name that are not part of it.
_BEFORE_NAME = frozenset('''uong dung hoi ve la co cua giua minh toi em anh chi ban cho biet xin hay thuoc vien loai dang duoc ke them mua tim hieu
xem tra cuu gium giup thong tin so sanh neu khi thi con gom chua'''.split())
# Who, when, with what: words of a question about the medicine just discussed. A turn made only of these (and of what is
# asked) is about it; any other word is a subject of its own.
_FOLLOW_UP = frozenset('''
a ah ak ad ban bac bay be ben bi biet bao benh bua buoi bung bo bu bau ba ca cac cach cai can chat cho chi chieu chong chu chua chung chu co con cong cu cua cung cuoi
da dai dang danh dau de dem den deu di dieu dinh do doi don du duoc duong dung dum dan
em gay ghi gi gia giai giay gio gioi giu giua giup gium giong hay hai hang ham hat het hieu ho hoat hoac hoi hom hop
khac khi khoang khoe khong khuyen kieu ky ke kem
la lai lam lan lau le len lieu loai loi lon luc luon luong lo
ma mac may me mg mcg ml minh moi mot mua mon mang mui nam nang nao nay neu nen ngay nghia ngu nguoi nhan nhe nhi nhieu nhin nhu nhung no noi nua nuoc nho nhat
o om ong oi on phai phan pham phu qua quen ra rang rat re roi sang sao san sau se suat sua so soi su song
tac tai tam tang tat the them theo thi thai thanh thao thay thong thu thuoc thuong tieng tien tin toa toi tot tra trang tre treo tren tri trong truoc trua tu tuan tuoi tuong ty tim tron thang tiep tuc
uong va van vay ve vi viec viem vien voi vong xanh xai xem xin xuat ro tho uu the ngan dai han mau hinh thuc dung che bao phim nen sui goi lieu don gan kinh
ngon khoi vao yeu an ai doi no cach ngua dot ngot lien quan
'''.split())
# In a turn without "nó" / "thuốc này" these make a health question of its own: "bệnh …", "sốt …".
_TOPIC = (r'(?:benh(?! gi\b)(?: \w+)?|sot(?: xuat huyet| ret)?|hoi chung \w+|ung thu|tieu duong|huyet ap cao|cao huyet ap|huyet ap|cam cum|di ung|dau \w+|tieu chay|ho'
          r'|mang thai|suy \w+|viem \w+|mat ong|tra gung)')
_OWN_TOPIC = re.compile(rf'\b{_TOPIC}\b')
# "Có trị đau đầu không?", "Tôi bị tiểu đường uống được không?": what it treats and who takes it, not another subject.
_TREATED = re.compile(rf'\b(?:tri|chua|giam|ha|bi|khi|cho|dang|mac|nguoi)(?: (?:duoc|benh|bi|nguoi|het|dang))* {_TOPIC}\b')
_NOT_A_NAME = frozenset('kiem xem giup dao hom may gio bua nay lau thinh doi bi thay hay lai cu nhung nen bia ruou sua mat ong com trai cay bua benh nguoi tre phu khi luc truoc sau nhung cac hai ba bon thuoc nay do kia ay no chung nhau'.split())
_CONTAINS = re.compile(r'\b(?:co|chua|co chua|gom)$')


@dataclass(frozen=True)
class Token:
    key: str
    start: int
    end: int


def tokens(text):
    """The words of ``text`` as the catalogue compares them, with their place in the text. Same words as catalog.key()."""
    text = unicodedata.normalize('NFC', text)
    aligned = ''.join((fold(c).lower() or ' ')[:1] if len(fold(c)) == 1 else c.lower()[:1] for c in text)
    aligned = re.sub(r'[^a-z0-9%./+ ]', ' ', re.sub(r'[-‐‑–—_]', ' ', aligned))
    found = []
    for match in re.finditer(r'\S+', aligned):
        word = match.group()
        left = len(word) - len(word.lstrip('./+'))
        if word.strip('./+'):
            found.append(Token(word.strip('./+'), match.start() + left, match.start() + left + len(word.strip('./+'))))
    return text, found


def _foreign(text, token, ordinary):
    """A Latin word of a product-like shape: neither a Vietnamese syllable, a drawn-out word ("aduuu") nor an ordinary word of such a question."""
    word = text[token.start:token.end]
    return (word.isascii() and word.isalpha() and len(word) >= 4 and not re.search(r'(.)\1\1', token.key) and not VI_SYLLABLE.match(token.key)
            and token.key not in SOURCE_NAMES and token.key not in _OTHER_WORDS and token.key not in ordinary)


def _covered(words, mentions):
    """True for each word that belongs to a known name, at every place where that name is written."""
    covered = [False] * len(words)
    for key in {m.key for m in mentions}:
        parts = key.split()
        for i in range(len(words) - len(parts) + 1):
            if [w.key for w in words[i:i + len(parts)]] == parts:
                covered[i:i + len(parts)] = [True] * len(parts)
    return covered


def _separated(text, words, i):
    """A comma, "+" or "&" between word i-1 and word i; ``None`` when a sentence ends there."""
    between = text[words[i - 1].end:words[i].start]
    return None if re.search(r'[.?!;\n]', between) else bool(re.search(r'[,+&/]', between))


def _name_words(text, words, start, step):
    """Words of a list item next to a known name, up to what is asked about it, the next comma or joining word."""
    stop = _AFTER_NAME if step > 0 else _BEFORE_NAME
    item, i = [], start
    while 0 <= i < len(words) and words[i].key not in _JOIN and len(item) < 6:
        if item and _separated(text, words, i if step > 0 else i + 1) is not False:
            break
        if words[i].key in stop and not (step > 0 and _starts_a_name(words, i)) and text[words[i].start:words[i].end].lower() != 'não':
            break
        item.append(i)
        i += step
    return sorted(item)


def _starts_a_name(words, i):
    """"hoạt huyết …", "thanh nhiệt …" begin a name; "hoạt chất", "thành phần" ask about one."""
    following = words[i + 1].key if i + 1 < len(words) else ''
    return (words[i].key == 'hoat' and following != 'chat') or (words[i].key == 'thanh' and following not in {'phan', ''})


def unknown_names(text, mentions=(), *, ordinary=frozenset(), is_class=None):
    """Names in the message that are no known name, as the user wrote them.

    Two signs: a word of product-like shape anywhere, and any words that stand in a list with a name ("Vascam và hoạt
    huyết dưỡng não"). ``ordinary`` are Latin words of the catalogue that are not product names (makers, salts)."""
    text, words = tokens(text)
    known = _covered(words, mentions)
    foreign = [not k and _foreign(text, w, ordinary) for w, k in zip(words, known)]
    for i in range(1, len(words)):
        if not foreign[i] and not known[i] and foreign[i - 1] and words[i].key in _MODIFIERS and _separated(text, words, i) is False:
            foreign[i] = True
    found = [i for i, yes in enumerate(foreign) if yes]
    items = [list(group) for group in _runs(found, text, words)]
    named = [k or f for k, f in zip(known, foreign)]
    for i in range(len(words)):
        if not named[i]:
            continue
        # After the name (and its strength or form): "A 5mg và …", "A, …".
        end = i + 1
        while end < len(words) and not named[end] and (words[end].key in _UNITS or words[end].key[0].isdigit()):
            end += 1
        if end < len(words) and not named[end]:
            comma, joined = _separated(text, words, end), words[end].key in _JOIN
            if comma is not None and (comma or joined):
                item = _name_words(text, words, end + joined, 1)
                while item and words[item[0]].key in {'thuoc', 'them', 'vien', 'loai'}:
                    item = item[1:]
                surface = _surface(text, words, item)
                if _is_name(words, item, named) and not (comma and not joined and is_class and is_class(surface)):
                    items.append(item)
        # Before the name: only "… và A", because a comma there often ends another sentence.
        if i and not named[i - 1]:
            start = i - 1
            if words[start].key == 'thuoc':
                start -= 1
            if start > 0 and words[start].key in _JOIN and _separated(text, words, start + 1) is False:
                item = _name_words(text, words, start - 1, -1)
                if len(item) >= 2 and _is_name(words, item, named):
                    items.append(item)
    # "…, còn hoạt huyết dưỡng não thì sao?"
    for i, word in enumerate(words):
        if word.key == 'con' and i + 1 < len(words) and mentions:
            item = _name_words(text, words, i + 1, 1)
            if item and len(item) >= 2 and _is_name(words, item, named) and [w.key for w in words[item[-1] + 1:item[-1] + 3]] == ['thi', 'sao']:
                items.append(item)
    names = {}
    for item in sorted(items):
        if not any(set(item) < set(other) for other in items):
            names.setdefault(' '.join(words[i].key for i in item), _surface(text, words, item))
    return tuple(names.values())


def _runs(indexes, text, words):
    run = []
    for i in indexes:
        if run and (i != run[-1] + 1 or _separated(text, words, i) is not False):
            yield run
            run = []
        run.append(i)
    if run:
        yield run


def _surface(text, words, item):
    return text[words[item[0]].start:words[item[-1]].end] if item else ''


def _is_name(words, item, named):
    keys = [words[i].key for i in item]
    return bool(keys) and not any(named[i] for i in item) and keys[0] not in _NOT_A_NAME \
        and not all(k in _FOLLOW_UP or k in _UNITS or k[0].isdigit() for k in keys)


def names_no_other_subject(value):
    """True for a turn like "có hoạt chất gì vậy?": what is asked, and nothing else it could be about."""
    value = _TREATED.sub(' ', value)
    return not _OWN_TOPIC.search(value) and all(w.strip('./+?%') in _FOLLOW_UP or not w.strip('./+?%') or w[0].isdigit() for w in value.split())


def asked_about(mentions, text):
    """The known medicines the message asks about, in order.

    Left out are an ingredient that only describes the question ("A có paracetamol không?", "A (paracetamol) là gì?") and
    an ordinary word that happens to be registered too, unless it stands in the list of names."""
    source, words = tokens(text)
    asked, described = [], False
    for mention in mentions:
        before = ' '.join(w.key for w in words[:mention.start])
        joined = bool(before) and (before.split()[-1] in _JOIN | {'thuoc', 'con'} or _separated(source, words, mention.start) is not False)
        if asked and mention.kind == 'ingredient':
            if _CONTAINS.search(before) or described and joined:
                described = True
                continue
            if not joined:
                continue
        described = False
        if not asked or joined or not all(VI_SYLLABLE.match(part) for part in mention.key.split()):
            asked.append(mention)
    return asked


def own_words(mention, others, text):
    """The part of the message from ``mention`` to the next name, so a strength given for one is not read as another's."""
    source, words = tokens(text)
    if mention.start >= len(words):
        return text
    start = words[mention.start].start
    ends = [words[m.start].start for m in others if m.start > mention.start and m.start < len(words)]
    ends += [i for name in unknown_names(text, others) if (i := source.find(name)) > start]
    return source[start:min(ends, default=len(source))]


# -- a class or a purpose instead of a name (B015) ------------------------------------------------------------------
_CLASS = (r'(?:khang sinh|khang viem|chong viem|giam dau|ha sot|khang histamin|chong di ung|di ung|long dom|loang dom|giam ho|ho'
          r'|(?:ha |cao |tang |giam |on dinh )?huyet ap(?: cao| thap)?|(?:ha )?(?:tieu duong|dai thao duong|duong huyet)|(?:ha |giam )?(?:mo mau|cholesterol)|mau nhiem mo'
          r'|tim(?: mach)?|tai bien|loang mau|chong dong(?: mau)?|loi tieu|(?:dau |viem )?(?:da day|bao tu)|trao nguoc|tieu hoa|tieu chay|tao bon|nhuan trang|dau bung|dai trang'
          r'|dau dau|dau lung|dau khop|dau rang|dau hong|viem hong|viem xoang|xoang|khop|xuong khop|gout|gut|cam(?: cum| lanh)?|cum|sot|suyen|hen(?: suyen)?|phoi'
          r'|an than|ngu|mat ngu|than kinh|tram cam|chong tram cam|roi loan tien dinh|tien dinh|chong mat|dong kinh|tuyen giap|gan|than|than kinh|mat|mui|tai|da lieu|bo mau|bo'
          r'|tranh thai|noi tiet|tay giun|giun|say xe|chong say|khang acid|khang virus|khang nam|nam|statins?|nsaids?|corticoids?|vitamin tong hop'
          r'|(?:multi ?)?vitamins?(?: nhom b)?|tpcn|thuc pham (?:chuc nang|bo sung)|omega(?: 3)?|dau ca|men (?:vi sinh|tieu hoa)|collagen|canxi|calci|thao duoc'
          r'|dong y|tay y|nam|bac|ta|bo (?:gan|than|mat|nao|mau|khop|phoi)|ngoai(?: da)?|cap cuu|dac tri)')
_LOOK = r'(?:(?:mau )?(?:trang|do|xanh|vang|hong|tim|den|nau|cam)|tron|dai|nho|to|con nhong|bao phim|nen|nang|sui)'
_VAGUE = re.compile(rf'(?:(?:mot|hai|ba|vai|may|\d+)\s+)?(?:(?:loai|nhom|vien|goi|chai|lo|hop|vi)\s+)*(?:thuoc\s*)?(?:(?:loai|nhom|de|dieu tri|chua|tri|ho tro|chong|uong|benh|dac tri|ngua|phong)\s+)*'
                    rf'(?:{_CLASS}|{_LOOK})?(?:\s+(?:(?:va|voi|cung|kem|hay|hoac)\s+)?(?:{_CLASS}|{_LOOK}))*(?:\s+(?:nay|do|kia|gi do|bac si ke|theo don|hang ngay))?')


def is_class_name(name):
    """True when the words give a class, a purpose or a look only: "thuốc huyết áp", "kháng sinh", "viên màu trắng"."""
    value = ' '.join(re.sub(r'[^\w ]', ' ', fold(name or '').lower()).split())
    return bool(value) and (_VAGUE.fullmatch(value) is not None or _MINERAL.fullmatch(' '.join(unicodedata.normalize('NFC', name).lower().split())) is not None)


# G9.5: supplements are taken beside medicines and named only by kind. "Vitamin C", "vitamin 3B" are names; "vitamin" is not.
# "Sắt" and "kẽm" count only with their accents ("sát", "kèm", "kem").
_MINERAL = re.compile(r'(?:(?:viên|thuốc)(?: uống)? )?(?:bổ sung )?(?:sắt|kẽm)')
_SUPPLEMENT = re.compile(
    r'(?<!\w)(?:(?:viên|vien|thuốc|thuoc)(?: (?:uống|uong))?\s+)?(?:(?:multi ?)?vitamins?(?:\s+(?:tổng hợp|tong hop|nhóm b|nhom b)(?!\w))?(?!\s*-?\s*(?:[a-k]\d{0,2}|pp|\d[a-z]?)(?!\w))'
    r'|tpcn|(?:thực phẩm|thuc pham)\s+(?:chức năng|chuc nang|bổ sung|bo sung)|omega(?:[ -]?3(?![ -]?6))?|dầu cá|(?:(?<=uong )|(?<=va )|(?<=voi )|(?<=them )|(?<=vien ))dau ca'
    r'|men\s+(?:vi sinh|tiêu hóa|tiêu hoá|tieu hoa)|collagen|canxi|calci|thảo dược|thao duoc|(?<!thiếu )(?:sắt|kẽm))(?!\w)')


def supplements(text):
    """Supplements said only by kind ("vitamin", "dầu cá"), as written, with their place in ``text``."""
    text = unicodedata.normalize('NFC', text)
    return [(m.start(), text[m.start():m.end()]) for m in _SUPPLEMENT.finditer(text.lower() if len(text.lower()) == len(text) else text)]


def class_phrase(text):
    """The longest such words in ``text`` ("… uống một viên thuốc màu trắng" -> "một viên thuốc màu trắng"), or ``None``."""
    source, words = tokens(text)
    spans = [(a, b) for a in range(len(words)) for b in range(len(words), a, -1)
             if b - a <= 8 and any(w.key in ('thuoc', 'vien') for w in words[a:b]) and is_class_name(source[words[a].start:words[b - 1].end])]
    if not spans:
        return None
    a, b = max(spans, key=lambda s: s[1] - s[0])
    return source[words[a].start:words[b - 1].end]
