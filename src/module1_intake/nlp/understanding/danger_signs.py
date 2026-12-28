"""G9.5.1: everyday words for the emergency signs of safety_gate, read without any model.

safety_gate.assess() calls this module; nothing else does. It holds three things:

  1. respell(): chat shorthand, Telex leftovers, sound-alike mistakes of typing or speech recognition ("ngất sỉu", "co dật",
     "đột quị"). Only the emergency screen reads the result. It is never shown, stored or extracted.
  2. SIGNS: how people describe the signs in their own words ("mắt trợn ngược", "máu phun ra", "bốc thuốc bỏ miệng nhai").
  3. not_now(): when a sign is spoken of but nobody has it now: denied, long past, a story, a general question, an idiom.

CLINICAL REVIEW: every rule here is a demo-scope draft (status PENDING, see safety_gate). A sign is reported under one of the
gate's existing categories, so the existing approved-draft messages are used. The groups marked NEW go beyond what the gate
listed before, and need a decision by a qualified clinician first:
  NEW-1 thunderclap headache (CDC stroke signs: "sudden severe headache with no known cause");
  NEW-2 bleeding in pregnancy, childbirth haemorrhage, a head injury with bleeding or vomiting;
  NEW-3 gas or smoke inhalation, snake bite, electric shock, drowning, poisonous mushrooms and fish;
  NEW-4 objects and household products swallowed by a child (button battery, magnet, detergent);
  NEW-5 low blood sugar with sweating or drowsiness; an asthma attack that the inhaler does not relieve;
  NEW-6 amounts: 10 or more tablets without a schedule, 5 or more at once, 3 or more doses within hours, a multiplied dose;
  NEW-7 a plain call for help ("cứu với", "gọi 115 giúp tôi").
"""
import re
import unicodedata

from .validation import fold

NEW_RULES_REVIEW = 'PENDING_QUALIFIED_CLINICAL_REVIEW'

# -- 1. spelling -----------------------------------------------------------------------------------------------------
_WORDS = {'ko': 'không', 'k': 'không', 'kh': 'không', 'khg': 'không', 'hok': 'không', 'hem': 'không', 'hổng': 'không', 'hong': 'không', 'hông': 'không', 'hôg': 'không', 'kg': 'không', 'kô': 'không', 'khôg': 'không', 'chẳng': 'không', 'chả': 'không', 'đéo': 'không',
          'đếch': 'không', 'dc': 'được', 'đc': 'được', 'dk': 'được', 'đk': 'được', 'j': 'gì', 'r': 'rồi', 'rùi': 'rồi', 'gòi': 'rồi', 'e': 'em', 'mk': 'mình', 'mik': 'mình', 't': 'tôi', 'tui': 'tôi', 'mún': 'muốn', 'chếc': 'chết', 'nhìu': 'nhiều',
          'uốg': 'uống', 'uog': 'uong', 'ún': 'uống', 'uốn': 'uống', 'thỡ': 'thở', 'wá': 'quá', 'wa': 'quá', 'qá': 'quá', 'trc': 'trước', 'ns': 'nói', 'nc': 'nước', 'ngta': 'người ta', 'ng': 'người', 'vk': 'vợ', 'ck': 'chồng', 'bả': 'bả', 'ngắc': 'ngất', 'ngấc': 'ngất',
          'sỉu': 'xỉu', 'xĩu': 'xỉu', 'sĩu': 'xỉu', 'siủ': 'xỉu', 'giựt': 'giật', 'dựt': 'giật', 'giậc': 'giật', 'ngục': 'ngực', 'ngựt': 'ngực', 'máo': 'máu', 'mồm': 'miệng', 'mỏ': 'miệng', 'mom': 'miệng', 'bụm': 'nắm', 'lố': 'quá liều', 'bất tĩnh': 'bất tỉnh', 'mạ': 'mẹ', 'má': 'mẹ', 'răng': 'răng',
          'zô': 'vô', 'dô': 'vô', 'zậy': 'vậy', 'bít': 'biết', 'xíu': 'xíu_', 'v': 'viên', 'para': 'paracetamol', 'hnay': 'hôm nay', 'cíu': 'cứu', 'kíu': 'cứu', 'hem': 'không', 'tự_tử': 'tự tử', 'tạng': 'tạng', 'nghẽn': 'nghẹn', 'hốc': 'hóc', 'quỵt': 'quỵ'}
# The same letters mean something else before these words, so the shorthand is left alone.
_BODY_BEFORE = {'đau', 'dau', 'rát', 'rat', 'viêm', 'viem', 'sưng', 'sung', 'ngứa', 'ngua', 'nghẹn', 'nghen', 'cổ', 'co', 'xương', 'mỏi', 'mông', 'bên', 'vùng'}
# Words that fold to the letters of a sign but are other words: kept apart with a mark.
_OTHER = {**dict.fromkeys('thơ thợ thọ thỏ thờ thô thổ'.split(), 'tho_'), **dict.fromkeys('màu mẫu mậu mầu'.split(), 'mau_'), **dict.fromkeys('mất mát mật mạt'.split(), 'mat_'), **dict.fromkeys('năm nam nám nạm'.split(), 'nam_'),
          **dict.fromkeys('mỗi mới mời mỏi mồi mối mọi'.split(), 'moi_'), **dict.fromkeys('lười lưới'.split(), 'luoi_'), **dict.fromkeys('giặt giạt'.split(), 'giat_'), **dict.fromkeys('ngắt ngát'.split(), 'ngat_'), **dict.fromkeys('tìm tiệm tiềm'.split(), 'tim_'),
          'tím': 'timj', **dict.fromkeys('vì ví'.split(), 'vi_'), **dict.fromkeys('cá cà'.split(), 'ca_'), **dict.fromkeys('còn'.split(), 'con_'), 'cơn': 'conw', 'cồn': 'conz', **dict.fromkeys('sóng sông song'.split(), 'song_'), **dict.fromkeys('dữ'.split(), 'du_'), 'dù': 'du_', 'du': 'du_',
          'lỡ': 'loz', 'lộn': 'lonz', 'lo': 'lo_', 'lò': 'lo_', **dict.fromkeys('học'.split(), 'hoc_'), **dict.fromkeys('mèo mẹo'.split(), 'meo_'), **dict.fromkeys('xe xé xế'.split(), 'xe_'), **dict.fromkeys('đó đo đỡ đỏ đồ độ đổ đời đợi'.split(), None),
          **dict.fromkeys('cần cân căn cận càn'.split(), 'can_'), **dict.fromkeys('cát các'.split(), None), 'từ': 'tu_', 'tư': 'tu_', 'tủ': 'tu_', 'bì': 'bi_', 'chét': 'chet_', 'nấm': 'namz', 'giàn': 'gian_', 'đẹn': 'den_', 'đèn': 'den_', 'đến': 'den_', 'để': 'de_', 'đề': 'de_', 'dễ': 'de_',
          'hỏng': 'hong_', 'hồng': 'hong_', 'sang': 'sang', 'cha': 'bo', 'bẻ': 'be_', 'bể': 'be_', 'bê': 'be_', 'bế': 'be_', 'hen': 'hen', 'hẹn': 'hen_', 'mề': 'me_', 'mê': 'mez', 'mẻ': 'me_', 'đa': 'da_', 'đã': 'da_', 'dạ': 'da_', 'đá': 'daz', 'lạnh': 'lanh', 'lành': 'lanh_', 'cầu': 'cau', 'cậu': 'cau_', 'câu': 'cau_',
          'lẫn': 'lan_', 'lần': 'lanx', 'lán': 'lan_', 'chờ': 'cho_', 'chợ': 'cho_', 'chó': 'cho_', 'đan': 'dan_', 'bão': 'bao_', 'báo': 'baoz', 'phim': 'phim', 'hơi': 'hoi', 'hỏi': 'hoi_', 'hồi': 'hoiz', 'hói': 'hoi_', 'gọi': 'goi', 'gói': 'goiz', 'gối': 'goi_', 'keo': 'keoz', 'kẹo': 'keo_', 'kéo': 'keo_',
          'thuộc': 'thuoc_', 'tay': 'tay', 'tây': 'tay_', 'tẩy': 'tayz', 'bi': 'bi', 'trúng': 'trung', 'chó': 'cho_', 'lòng': 'long', 'xăng': 'xang', 'ói': 'oiz', 'ơi': 'oi_', 'ôi': 'oi_', 'mồi': 'moi_', 'đùng': 'dung_', 'nốc': 'nocz', 'tọng': 'tongz', 'nóng': 'nong', 'ngã': 'nga', 'ngả': 'nga', 'dư': 'duz', 'nghe': 'nghe', 'xệ': 'xe',
          'bỏ': 'bo_', 'bò': 'bo_', 'bơ': 'bo_', 'bộ': 'bo_', 'bờ': 'bo_', 'liếm': 'liem', 'gần': 'gan_', 'gan': 'gan_', 'chưa': 'chua', 'chữa': 'chua_', 'chua': 'chua_', 'ho': 'ho', 'họ': 'ho_', 'hộ': 'ho_', 'hồ': 'ho_', 'hổ': 'ho_', 'sốt': 'sot', 'khóc': 'khoc'}
_OTHER.update({**dict.fromkeys('dắt đạt đặt đắt đất đát'.split(), 'dat_'), 'sâu': 'sauz', 'nâng': 'nangz', 'mặt': 'matj', **dict.fromkeys('phóng phòng phong phỏng'.split(), 'phong_'), 'tới': 'toiw', 'mổ': 'mo_', 'mở': 'mo', 'mơ': 'mow', 'đỡ': 'dow', 'độ': 'do_', 'đổ': 'do'})
_OTHER = {k: v for k, v in _OTHER.items() if v}
# Signs of two or three syllables that are misheard or mistyped as other real words. A window that sounds the same is read as the sign.
_LEXEMES = ['co giật', 'khó thở', 'nghẹt thở', 'ngộp thở', 'ngất xỉu', 'té xỉu', 'đột quỵ', 'sưng môi', 'sưng mặt', 'sưng lưỡi', 'môi sưng', 'mặt sưng', 'bất tỉnh', 'hôn mê', 'chảy máu', 'ra máu', 'tự tử', 'tự sát', 'uống nhầm', 'nuốt nhầm', 'quá liều',
            'ngộ độc', 'đau ngực', 'tức ngực', 'méo miệng', 'sùi bọt mép', 'sốc phản vệ', 'nhồi máu cơ tim', 'tai biến', 'trợn mắt', 'nói ngọng', 'thuốc chuột', 'thuốc tẩy', 'tím tái', 'treo cổ', 'thở dốc', 'sặc sữa']
_ACCENTS = re.compile(r'[à-ỹđ]')  # Not with re.I: the range holds "ſ" and "ı", so "s" and "i" would match.
_TONES = dict.fromkeys(map(ord, '̣̀́̉̃'))
_SYLLABLE = re.compile(r'(ngh|ng|nh|gh|gi|kh|ph|th|tr|ch|qu|[bcdđghklmnprstvxz])?([aăâeêioôơuưy]+)(ng|nh|ch|[cmnpt])?$')
_TELEX = re.compile(r'^(?=.*[aeiouy])(?:[a-z]*(?:aw|ow|uw|aa|ee|oo|dd)[a-z]*|[a-z]*[aeiouy][a-z]*[sfrxj])$')
_PLAIN_SYLLABLE = re.compile(r'(?:ngh|ng|nh|gh|gi|kh|ph|th|tr|ch|qu|[bcdghklmnprstvx])?[aeiouy]{1,3}(?:ng|nh|ch|[cmnpt])?$')


def _sound(word):
    """(first sound, vowels with their marks but no tone, last sound), so that s/x, d/gi, tr/ch, final n/ng and c/t count as one."""
    value = unicodedata.normalize('NFC', unicodedata.normalize('NFD', word).translate(_TONES))
    match = _SYLLABLE.match(value)
    if not match:
        return value, '', ''
    first, vowels, last = match.group(1) or '', match.group(2).replace('y', 'i'), match.group(3) or ''
    first = {'x': 's', 'gi': 'd', 'z': 'd', 'tr': 'ch', 'ngh': 'ng', 'gh': 'g', 'k': 'c'}.get(first, first)
    return first, vowels, {'ng': 'n', 'nh': 'n', 'c': 't', 'ch': 't'}.get(last, last)


_BY_SOUND = {}
for _phrase in _LEXEMES:
    _parts = _phrase.split()
    _BY_SOUND.setdefault(len(_parts), {})[tuple(_sound(p) for p in _parts)] = _parts


def _untelex(word):
    """"khos" -> "kho", "thowr" -> "tho", "nguwcj" -> "nguc": marks typed as letters, only in a word that is no syllable."""
    if _PLAIN_SYLLABLE.match(word) or not _TELEX.match(word):
        return word
    value = re.sub(r'dd', 'd', re.sub(r'([ao])w|([aeo])\2', lambda m: m.group(1) or m.group(2), word.replace('uw', 'u')))
    if not _PLAIN_SYLLABLE.match(value) and value[-1:] in 'sfrxj':
        value = value[:-1]
    if not _PLAIN_SYLLABLE.match(value):
        value = re.sub(r'(?<=[aeiouy])[sfrxj](?=[cmnptgh])', '', value)
    return value if _PLAIN_SYLLABLE.match(value) else word


def respell(text):
    """The message in full, usual spelling, for the emergency screen only."""
    value = unicodedata.normalize('NFC', text).casefold()
    value = re.sub(r'([^\W\d])\1{2,}', r'\1', value)  # "quáaaa"
    value = re.sub(r'(?<=\d)(?=(?:viên|vien|v|lần|lan|liều|lieu|giọt|ống|gói|mg|ml)\b)', ' ', value)
    pieces = re.findall(r'\w+|[^\w]+', value)
    index = [i for i, p in enumerate(pieces) if p[0].isalnum()]
    for n, i in enumerate(index):
        word = pieces[i]
        before = pieces[index[n - 1]] if n else ''
        if word in {'hong', 'hông'} and before in _BODY_BEFORE:
            continue
        if word in {'k', 'v', 'kg', 't'} and before.isdigit():
            pieces[i] = 'viên' if word == 'v' else word
            continue
        if word in {'v', 't', 'ng'} and word == 'v':
            pieces[i] = 'vậy'
            continue
        pieces[i] = _WORDS.get(word) or (_untelex(word) if word.isascii() else word)
    for size, table in _BY_SOUND.items():
        for n in range(len(index) - size + 1):
            window = index[n:n + size]
            words = [pieces[i] for i in window]
            if any(' ' in w or pieces[a + 1:b] != [' '] for w, a, b in zip(words, window, window[1:])):
                continue
            sign = table.get(tuple(_sound(w) for w in words))
            if sign and sign != words and any(_ACCENTS.search(w) for w in words) and any(_ACCENTS.search(w) or w == s for w, s in zip(words, sign)):
                if sign == ['tự', 'tử'] and words[0] in {'từ', 'tư', 'tứ'}:
                    continue  # "Từ từ" is slowly.
                for i, s in zip(window, sign):
                    pieces[i] = s
    return ''.join(pieces)


def signs_text(text):
    """respell() folded to plain letters, with words that only look like a sign kept apart ("mỗi" is not "môi")."""
    value = respell(text)
    accented = bool(_ACCENTS.search(value))
    found = []
    for piece in re.findall(r'\w+|[.,;?!:\n]', value):
        if piece in ',.;?!:\n':
            found.append({'\n': '.', ':': ','}.get(piece, piece))
            continue
        marked = _OTHER.get(piece)
        if marked and (accented or not piece.isascii()):
            found.append(marked)
        else:
            found.append(fold(piece).lower())
    value = ' '.join(found)
    value = re.sub(r'\bmau(?= (?:khoi|len|het|lanh|di|den|lon|quen|chong)\b)', 'mau_', value)
    value = re.sub(r'\btu_ tu_\b', 'tu_tu_', value)
    value = re.sub(r'\blo_? (?=(?:uong|nuot|dung|cho|an)\b)', 'loz ', value) if not accented else value
    return re.sub(r' (?=[.,;?!])', '', value)


# -- 2. the signs ----------------------------------------------------------------------------------------------------
def _w(n, *but):
    """Up to ``n`` words in between, none of them a denial (or another word of ``but``)."""
    never = '|'.join(('khong', 'chua', 'chang', *but))
    return rf'(?: (?!(?:{never})\b)\w+){{0,{n}}}'


_ANY = lambda n: rf'(?: \w+){{0,{n}}}'
_SUDDEN = r'(?:dot (?:nhien|ngot)|tu (?:nhien|dung)|bong(?! gan)(?: nhien| dung)?|bat (?:ngo|thinh linh)|thinh linh|dang (?:noi|an|ngoi|dung|di|xem)\w*)'
_KID = (r'(?:be|tre|chau|con|nhoc|em be|(?:thang|dua|con|be|cu) (?:nho|cu|be|nhoc|con|ut|lon|ti|teo|bi|bin|bo_ng)|cu (?!(?:the|nhu|la|bi|thay|noi|khong|tuong|nghi|de_|sao|dau|ngoi|dung|lam)\b)\w+|may dua(?: nho)?|(?:\d+|mot|hai|ba) (?:tuoi|thang tuoi))')
_CHEMICAL = (r'(?:thuoc (?:tru sauz?|tru co|co|chuot|ray|sauz|diet \w+|tayz?|xit \w+|nhuom|tim|uon toc)|(?:nuoc|dung dich|hoa chat|chat|bot|vien) (?:tayz?|rua|lau|giat_?|javel|thong|xa|son|xit|hoa|ve sinh|khu)(?: \w+)?|javel|axit|acid|xang|dau (?:hoa|lua|gio|nhot|thom)'
             r'|conz(?: \w+)?|con sat|xa (?:phong|bong)|long nao|bang phien|ba chuot|hoa chat|voi song|thuy ngan|keoz (?:502|dan|con voi)|metanol|methanol|son mong)')
_OBJECT = r'(?:(?:vien |cuc |cai |dong )?(?:pin|nam_? cham|cuc ao_?|khuy ao|cuc gom|vien bi|hat cuom|cuom|hat cham|xu|dong xu|dinh|kim|oc vit|cuc say|goiz hut am|hut am|vien giat_?|nut ao))'
_MEDICINE = r'(?:thuoc(?! la\b)|vien|vi|paracetamol|panadol|aspirin|an than|insulin|siro|khang sinh|ha sot|giam dau|huyet ap|sleeping)'
_TAKE = r'(?:uong|nuot|nhai|an|nocz|noc|quat|tongz|tong|dop|xoi|nap|hup|tu|lam|choi|doc|ngon|tron|xai|dung|lo tay)'
_BOX = r'(?:vi|lo|hop|hu|nam|voc|dong|bich|tuyp|chuc|chai|binh|hom|nua (?:vi|lo|hop|hu|chai))'
_MANY = r'(?:[1-9]\d{1,2}|muoi(?: (?:mot|hai|ba|bon|lam|sau|bay|tam|chin|may))?|(?:hai|ba|bon|nam_?|sau|bay|tam|chin|may|vai|ca|gan_?) (?:muoi|chuc)(?: (?:mot|hai|ba|bon|lam|sau|bay|tam|chin|may))?|chuc|hon chuc|muoi may)'
_FEW = r'(?:[5-9]|nam_?|sau|bay|tam|chin)'
_AT_ONCE = r'(?:mot (?:luc|lanx?|luot|phat|hoi|ngum)|1 (?:luc|lanx?)|cung (?:luc|mot luc)|lien (?:mot luc|tay|tuc)|luon mot luc|trong (?:mot|1|\d+) (?:buoi|tieng|gio|phut))'
_SIDE = r'(?:mot ben|1 ben|nua|ben (?:trai|phai)|trai|phai)'
_TROUBLE = r'(?:kho tho|choang|chong mat|lo mo|lu du|met|ngat|xiu|non|oiz?|mua|dau|te|mo|mat|khong|tim|do_|ngop|ho|nong rat|phong|rat)'

SIGNS = {
    'allergic_reaction': [
        rf'\btho{_ANY(4)} khong{_ANY(3)} (?:duoc|noi|ra|vo|vao|kip|len|thong|hoi|toi)\b',
        rf'\b(?:khong|chua){_ANY(2)} (?:tho|hit)(?: tho)?{_ANY(2)} (?:duoc|noi|ra|vo|vao|kip|hoi)\b', rf'\bhit(?: vao| vo| hoi| tho)?{_ANY(2)} khong{_ANY(1)} (?:duoc|noi|vo|vao)\b',
        r'\b(?:kho|nghet|ngop|ngat|hut|thieu|doi) tho\b', r'\bngop(?: \w+){0,2} (?:qua|lam|tho|chet|roi)\b', r'\b(?:kho|dut) hoi\b', r'\bhut hoi(?: \w+)? (?:roi|qua|lam|khong)\b',
        r'\bkhong(?: con_?| co| lay| hit)*(?: \w+)? (?:(?:duoc |noi )hoi|khong khi|du oxy|oxy)\b', r'\bthieu (?:khong khi|oxy|duong khi)\b',
        r'\btho (?:thoi thop|khe|rit|rut|co rut|hat ra|ngap|hong hoc|coc|yeu lam|yeu dan|dut quang|ngat quang)\b', r'\bthoi thop\b', r'\brut lom\b', r'\bco rut (?:long )?nguc\b', r'\bngap ca_\b', r'\btho\b.{0,20}\bco rut\b',
        r'\btimj (?:tai|ngat_?|lim|bam lai|den lai|ca (?:nguoi|mat)|het)\b', rf'\b(?:mat|moi|nguoi|mieng|dau ngon tay|tay chan){_w(3)} (?:timj|tham (?:lai|den|si|tim))\b', r'\b(?:tim|timj) (?:moi|mat|nguoi)\b', r'\btim tai\b',
        r'\b(?:hoc|nghen|sac|mac)\b.{0,45}\b(?:khong (?:\w+ ){0,2}(?:tho|khoc|noi|keu|ho|len tieng)|timj?|tim tai|sac sua|nghet|ngat|tho kho)\b', r'\bho sac sua\b.{0,30}\b(?:hoc|nuot|mac)\b', r'\b(?:hoc|nuot)\b.{0,40}\bho sac sua\b',
        r'\bnghen (?:cung|dac|ung|lai|het|ngang)(?: \w+){0,2} (?:co|hong)\b', rf'\b(?:co|hong|co hong){_w(3)} (?:nghen|that|khit|bop|chen|bit|dong)(?: \w+)? (?:lai|cung|het|nghet|kin)\b', r'\bnhu(?: \w+){0,3} bop co\b',
        r'\b(?:ong|ong vo ve|kien|bo cap|sua)\b(?: \w+){0,4} (?:dot|dot_|chich|can|cham)\b.{0,60}\b(?:kho tho|tho (?:kho|khe|rit|gap|khong)|ngop|nghen (?:hong|co_?)|choang|lo mo|ngat|(?<!nho )(?<!chut )(?<!ti )xiu|sung (?:moi|luoi|hong|(?:ca |vu )?matj?))\b', r'\b(?:hen|suyen|xit)\b.{0,45}\b(?:van|ma) khong (?:do|giam|het|bot|cat|an thua|tho|xuong)\b', r'\b(?:con|conw|len) hen\b.{0,40}\b(?:noi khong|khong noi|khong do|nang|du_? doi)\b',
        r'\bnoi khong (?:thanh (?:cau_?|tieng|loi)|ra hoi|noi vi)\b.{0,40}\b(?:tho|hen|hut hoi|met)\b|\b(?:tho|hen|hut hoi)\b.{0,40}\bnoi khong (?:thanh|ra|noi|het)\b',
        rf'\b(?:moi|mat(?! ca_?\b)|luoi|hong|co hong|mieng|mi mat|mat may){_w(4, "mun", "rang")} (?:sung|phu|veu|vu|hup|phong(?! thich)|day com|to tuong|to dung|to bang|to nhu|bien dang)\b(?! (?:hop|huynh|nu|san))',
        rf'\bsung (?:vu|hup|phu|to|het|ca|day)(?: (?!khop|chan|tay|goi_)\w+){{0,2}} (?:moi|mat|hong|luoi|mieng|co hong)\b', r'\bsoc (?:phan ve|thuoc)\b', r'\bphan ve\b', r'\btut huyet ap\b.{0,30}\b(?:xiu|ngat|lanh|lo mo|sau (?:khi )?(?:tiem|uong))\b',
        r'\b(?:me_? ?day|noi me_?|man do_?|noi man)\b.{0,50}\b(?:nghen|kho tho|co hong|tho|choang|xiu)\b(?! (?:khong|deu))',
        r'\btho (?:doc|gap|hon hen|nhanh|nang nhoc|phi pho|rit|kho khe)\b.{0,45}\b(?:ca dem|khong nam|mo hoi|bo_ bu|khong bu|phap phong|timj?|khong noi|lam qua|ca nguoi|nguc)\b|\b(?:mo hoi|bo_ bu|phap phong|timj)\b.{0,45}\btho (?:doc|gap|nhanh|rit|kho khe)\b', r'\bcanh mui(?: \w+)? phap phong\b', r'\bthieu o xi\b', r'\btho(?: \w+){0,3} (?:khong|chua) (?:du|thau)\b',
        r'\b(?:nghen|mac|hoc|sac)\b.{0,35}\bkhong (?:\w+ )?(?:ra|noi|nuot|troi)\b.{0,15}\b(?:duoc|noi|tho)\b|\bho sac\b.{0,20}\bkhong ra\b', r'\b(?:an|uong|tiem|chich|dot|can)\b.{0,50}\b(?:giong khan|khan (?:dac|tieng)|ngua (?:co|hong)|nghen co|tuc nguc)\b.{0,40}\btho\b',
    ],
    'neurological': [
        rf'\b(?:goi|keu|lay|lac|danh thuc|vo|nhau|cau_?){_ANY(6)} khong{_ANY(3)} (?:tinh|day|tra loi|phan ung|dap|nghe|nhuc nhich|mo mat|biet gi|cu dong|ngo ngoay|u o|thua|thay gi)\b',
        r'\bkhong (?:con_? |he |co )*(?:phan ung|nhuc nhich|cu dong gi|tinh lai|mo mat|biet gi (?:nua|het)|tinh tao)\b', r'\b(?:nam|nga|do|guc)(?: (?!khong|chua)\w+){0,3} (?:bat dong|im re|im lim|bat tinh)\b', r'\bbat (?:dong|tinh)\b',
        r'\b(?:te|bi|lan ra|nga|da_?|vua|moi_?|lai|ngat|sap|suyt|bat|roi) xiu\b', r'\bxiu(?: \w+)? (?:ngang|roi|mat_?|luon|len|trong|giua|tai|o|di|tren|khi|dot ngot|lien|day)\b', r'\bxiu$',
        r'\bngat (?:xiu|lim|di|roi|luon|mat_|lam|tai|trong|o|giua|tren|khi|may|lien)\b', rf'\b(?:bi|lai|vua|moi_|da_|{_SUDDEN[3:-1]}) ngat\b(?! (?:mui|quang|loi|dien|ket noi|xen))',
        r'\bhon me_?z?\b', r'\bme_?z? man\b(?! (?:xem|doc|choi|voi|theo))', r'\blim (?:di|luon|dan|han|roi|nguoi)\b', r'\b(?:nguoi )?la (?:di|nguoi|han)\b(?=.*\b(?:khong|tai|goi|mau|non|sot)\b)', r'\bguc (?:xuong|roi|luon|di|ngay|tai|tren|dau|ngã|nga)\b', r'\bdo_? guc\b', r'\bnga (?:quy|guc|lan|vat|nhao|ngua ra|sap)\b(?! (?:gia|xe))',
        r'\blan (?:dung_?|dui|ra (?:dat|san|bat|xiu|nha))\b', r'\bkhuyu (?:xuong|nguoi|goi_)\b',
        r'(?<!moi_ )(?<!dau )(?<!moi )\bco (?:giat|dat|giut|quap)\b(?! (?:co|vai|lung|lai vi lanh))', r'\bco cung (?:nguoi|toan than|ca nguoi|tay chan)\b', rf'\bgiat (?:dung|lien (?:tuc|hoi)|ban|toan than|ca (?:nguoi|tay|minh)|tung conw?|nguoi|tay chan|manh|kinh phong|dong kinh)\b', r'\b(?:len|noi|bi) conw? giat\b', r'\bconw giat\b', rf'\b(?:nguoi|toan than|tay chan){_w(3, "mi")} giat\b(?! (?:minh|minh thon thot))', r'\brung giat\b', r'\bdong kinh\b.{0,30}\b(?:len|phat|lai|conw?)\b',
        r'\btron (?:mat|nguoc|trung|trang)\b', rf'\bmat{_w(3)} (?:tron|dung trong|trong nguoc|lo do|trang da_)\b', r'\bsui bot (?:mep|mieng|trang)\b', r'\bmieng(?: \w+)? sui bot\b', r'\bbot mep\b',
        rf'\bnguoi{_w(3)} (?:cung do|cung lai|cung ngac|mem nhun|lanh ngat|cung don)\b', r'\bcung do_? (?:nguoi|ca nguoi|toan than)\b',
        rf'\b(?:noi nham|noi sang|noi lam nham|lu lan_?|lan_? lon_?z?|me_?z? sang)\b.{{0,45}}\b(?:{_SUDDEN[3:-1]}|khong nhan (?:ra|biet)|khong biet minh|sot|goi)\b', rf'\b{_SUDDEN}\b.{{0,40}}\b(?:noi nham|noi sang|lu lan_?|khong biet minh)\b',
        r'\bkhong (?:con_? )?nhan (?:ra|biet)(?: \w+)? (?:ai|nguoi nha|nguoi than|con|toi|me|vo|chong|em|bo|ba)\b', r'\bkhong biet (?:minh|dang) (?:la ai|(?:dang )?o dau)\b',
        r'\bli bi\b.{0,40}\b(?:khong|kho) (?:\w+ )?(?:tinh|day|danh thuc|goi|bu|an)\b', r'\bkho danh thuc\b', r'\b(?:goi|danh thuc)\b.{0,20}\b(?:khong (?:chiu )?tinh|kho tinh)\b', r'\blo mo\b',
        r'\bha duong(?: huyet)?\b.{0,45}\b(?:lim|xiu|ngat|va mo hoi|run|lo mo|la)\b', r'\bdien giat\b', r'\b(?:chet duoi|duoi nuoc)\b',
        r'\b(?:te|nga|dap|dung|tai nan)\b.{0,30}\bdau\b.{0,45}\b(?:non|oiz|lo mo|me_?z?|mat_ tri nho|khong tinh|xiu|ngat)\b',
        r'\b(?:len|phat|noi)(?: \w+)? (?:conw? )?(?:dong kinh|giat)\b', r'\bkhong(?: \w+)? biet (?:troi (?:trang|dat)|gi (?:nua|het|ca)|gi$)', r'\b(?:do|nga|te)(?: \w+)? (?:ram|dung_?|bich|uych|cai dung_?)\b.{0,50}\b(?:khong|im|bat)\b', r'\bme_?z? sang\b', r'\b(?:tieu duong|insulin)\b.{0,60}\b(?:run ray|va mo hoi|lo mo|noi (?:lung tung|nham)|lim|la)\b', r'\bkhong (?:chiu )?tinh\b', r'\bmat(?: \w+)? (?:dao len|dao nguoc|lat|trang da)\b',
    ],
    'acute_cardiac': [
        rf'\b(?:nguc|tim|long nguc){_w(5, "mach")} (?:bop|de|dee|that|nhoi|dau|tuc|nang|nghen|kho chiu|e am|quan|xe_|nhuc|ran|nong rat|khong chiu noi)\b(?! (?:bung|co\b))',
        rf'\b(?:dau|tuc|nang|nhoi|that|buot|bop|xe_|ran|nong rat|ep|nhuc|quan|kho chiu|de|dee){_w(3, "co", "bung", "dau")} (?:nguc|tim(?! (?:duoc|thay|kiem|mua|hieu|ra)\b)|long nguc|vung tim)\b',
        r'\b(?:nguc|tim)\b.{0,25}\bnhu (?:\w+ ){0,4}(?:daz|bop|de|dee|dam|xe_|dao|kim)\b', r'\b(?:khong|mat_|het)(?: \w+){0,3} (?:duoc |thay |con_ )?mach(?: \w+)? (?:nua|dap|cua)\b', r'\b(?:tim|nguc)\b.{0,20}\bngung(?: dap)?\b', r'\bngung tim\b', r'\bom nguc\b',
        r'\bnhu\b.{0,30}\b(?:de|dee|ngoi|dam|bop|daz|dap)\b.{0,20}\b(?:nguc|tim)\b', r'\b(?:nguc|tim)\b.{0,40}\b(?:te (?:canh )?tay|lan (?:ra|xuong|len|qua|sang)|va mo hoi|mo hoi (?:lanh|do|uot|va))\b',
    ],
    'stroke': [
        r'\bdot quy\b', r'\btai bien (?:roi|mach|nao\b(?! khong)|nang|nua nguoi|liet)\b',
        rf'\b(?:mat|mieng|moi|khoe mieng|khoe moi|nua mat|cuoi){_ANY(5)} (?:xe (?:xuong|mot|1|han|qua|mieng)|meo(?: xech| xe| han| di| qua| sang| mot)?|lech (?:mot|1|han|qua|sang|ve)|xech)\b', r'\b(?:meo|lech|xe) (?:xech |han |ca )?(?:mieng|mat|moi)\b',
        r'\bnoi(?: \w+){0,2} (?:u o|do(?= (?:do|luoi|ra|qua|luon|roi|han)\b|$|[,.?!])|liu|liu luoi|ngong nghiu)\b(?! (?:tu nho|tu be|bam sinh))', r'\bcung luoi\b', r'\bliu luoi\b',
        rf'\bnoi (?:ngong|lap|lap bap|khong (?:ro|ra (?:tieng|loi|chu|hoi)|thanh (?:tieng|loi|cau_?|chu)|tron|duoc)|kho|nham)\b(?=.*\b(?:{_SUDDEN[3:-1]}|yeu|liet|te|meo|lech|xieu veo|roi do|tay (?:trai|phai)|chan (?:trai|phai)|mot ben)\b)',
        rf'\b(?:{_SUDDEN[3:-1]}|yeu|liet|te|meo|lech|xieu veo|mo han|roi het|mot ben)\b.{{0,60}}\bnoi (?:ngong|lap|lap bap|khong (?:ro|ra (?:tieng|loi|chu|hoi)|thanh (?:tieng|loi|cau_?|chu)|tron|duoc)|kho|nham)\b',
        rf'\b(?:tay|chan|tay chan|chan tay|nua nguoi|nua than|mot ben nguoi|nguoi)(?: (?:chan|tay))?(?: ben)? {_SIDE}{_ANY(6)} (?:liet|cung do|mem nhun|xui lo|xui|vo luc|te liet|khong{_ANY(1)} (?:nhuc nhich|cu dong|nhac|dieu khien|nghe loi|cam|gio|nang|cua quay|con_ cam giac))\b',
        rf'\b(?:mot ben|1 ben|nua) (?:tay chan|chan tay|tay|chan|nguoi|than|mat){_ANY(6)} (?:liet|cung do|mem nhun|xui lo|xui|vo luc|te|te liet|yeu|khong{_ANY(1)} (?:nhuc nhich|cu dong|nhac|dieu khien|nghe loi|cam|gio|nang|cua quay|con_ cam giac))\b',
        rf'\b(?:te|liet|yeu|xui|bai){_w(4)} (?:nua (?:nguoi|than|ben|mat)|(?:mot|1) ben(?: (?:nguoi|mat|tay|chan|tay chan))?|ben nguoi|(?:tay|chan)(?: (?:chan|tay))? (?:mot|1) ben)\b', r'\bliet (?:nua|roi|luon|toan)\b',
        rf'\b{_SUDDEN}\b.{{0,40}}\b(?:mat{_ANY(4)} khong{_ANY(1)} (?:thay|nhin)|mu (?:mat|han|luon)|khong (?:con_ )?(?:nhin )?thay (?:gi|duong|ro)|mat_ thi luc|nhin mot thanh hai|nhin doi|mo han)\b',
        rf'\bmat{_ANY(4)} (?:khong{_ANY(1)} thay gi|mo han|toi sam|mu han)\b.{{0,40}}\b(?:{_SUDDEN[3:-1]}|noi|mot ben)\b', rf'\bmat (?:trai|phai|mot ben){_ANY(3)} (?:khong{_ANY(1)} (?:thay|nhin)|mu|toi sam|mo han)\b',
        r'\b(?:roi|rot)(?: het)?(?: \w+)? (?:do|ly|dua|chen|muong)\b.{0,40}\b(?:meo|xe|noi|te|yeu)\b', r'\b(?:xieu veo|loang choang)\b.{0,40}\bnoi\b|\bnoi\b.{0,40}\b(?:xieu veo|loang choang)\b',
        r'\bdau dau\b.{0,45}\b(?:nhu set|set danh|chua tung|chua bao gio dau|dot ngot du_? doi|du_? doi dot ngot|nhat (?:doi|tu truoc)|nhu no (?:tung|ra)|co cung|cung co)\b', rf'\b{_SUDDEN}\b.{{0,20}}\bdau dau\b.{{0,15}}\b(?:du_? doi|kinh khung|khung khiep)\b',
        r'\b(?:meo|lech|xe)(?: \w+){1,3} (?:mieng|mat|moi)\b', r'\bmat_ cam giac\b.{0,25}\b(?:nua|mot ben|ben (?:trai|phai))\b', rf'\b{_SUDDEN}\b.{{0,25}}\bkhong(?: \w+)? noi(?: \w+)? (?:duoc|ra|noi|nen)\b', r'\bnoi(?: \w+)? (?:dinh chu|kho nghe|nghe khong ra|khong nghe ra)\b.{0,50}\b(?:tay|chan|mieng|mat|cam)\b|\b(?:tay|chan|mieng|mat|cam)\b.{0,50}\bnoi(?: \w+){0,2} (?:dinh chu|kho nghe)\b', r'\bnghieng(?: \w+)? ve mot ben\b',
    ],
    'cardiac_bleeding': [
        rf'\bmau{_ANY(4)} (?:phun|tuon|xoi|xoi xa|o at|lenh lang|uot dam|dam dia|be bet|thanh (?:dong|vung)|nhu (?:voi|suoi|tam|xoi|nuoc)|(?:chay|ra|tuon) (?:hoai|mai|lien tuc|khong|nhieu (?:lam|qua)))\b', r'\bmau (?:chay |ra |tuon )?(?:hoai|mai)\b', r'\b(?:phun|tuon|xoi) mau\b',
        rf'\bmau{_ANY(6)} khong{_ANY(2)} (?:cam|ngung|dung|dut|het|dong|ngot)\b', rf'\b(?:cam|bang|ep|bit|giu|garo|thit){_ANY(6)} (?:khong{_ANY(1)} (?:cam|ngung|dung|duoc|noi|het)|van (?:chay|ra|tham|tuon|ri))\b',
        rf'\b(?:ra|chay|mat_|do_) mau{_ANY(3)} (?:o at|nhieu|xoi xa|khong{_ANY(2)} (?:cam|ngung|dung|dut)|lien tuc|hoai|mai|ca tieng|dam dia|tham bang)\b', r'\bbang huyet\b', r'\bdong mach\b.{0,20}\b(?:dut|phun|dung)\b|\b(?:dut|trung|cat) dong mach\b', r'\bmat_ mau(?: nhieu| nhieu qua| qua nhieu)\b',
        rf'\b(?:non|oiz?|ho|khac|mua|tro_?|sac){_w(5)} mau\b(?! (?:khoi|cho))', r'\b(?:non|oiz?|mua)\b.{0,30}\bba ca_? phe\b', rf'\bdi (?:cau|ngoai|ia|dai tien|ve sinh)(?: (?!khong|chua)\w+){{0,3}} mau\b(?! chut)', r'\bphan(?: \w+){0,2} (?:den|nhu nhua duong|co mau|lan_? mau|toan mau)\b', r'\bia(?: ra)? mau\b',
        r'\b(?:bau|thai|mang thai|co thai|thai phu)\b.{0,45}\b(?:ra|chay|dong)(?: \w+){0,2} (?:mau|huyet)\b', r'\b(?:te|nga|dap|tai nan)\b.{0,35}\b(?:dau|so)\b.{0,45}\bmau\b', r'\b(?:dam|chem|cua|dut|cat|ban)\b.{0,35}\bmau\b.{0,25}\b(?:nhieu|tuon|phun|xoi|khong)\b',
        r'\bmau (?:chay|ra|tham)(?: \w+)? (?:uot|du_?|nhieu|dam|khiep|be bet|thanh)\b', r'\b(?:di cau|di ngoai|dai tien|di ve sinh|phan|hau mon)\b.{0,20}\bmau\b(?!.{0,12}\b(?:chut|it)\b)', r'\bmau\b.{0,40}\b(?:tieng|gio|buoi|sang gio)\b.{0,15}\b(?:chua|khong) (?:cam|ngung|dut|dung)\b', r'\bmau(?: \w+){0,5} chua (?:cam|ngung|dut|dung)\b', r'\bdut gan_?\b',
    ],
    'overdose': [
        r'\bqua lieu\b', rf'\b{_TAKE}{_w(5)} (?:het|sach|ca|nguyen|tron|luon|gan_? het)(?: (?:mot|1|cai|may|sach|nguyen|ca|gan_?|ma|luon))*(?: thuoc)? {_BOX}\b', rf'\b{_TAKE}{_w(3)} (?:mot |1 |may |hai |2 |ba |3 )?(?:nam|voc|dong|chuc|vi|lo|hu){_w(1)} {_MEDICINE}\b',
        rf'\b{_TAKE}{_w(5)} {_MANY} vien\b', rf'\b{_TAKE}{_w(5)} {_FEW} vien\b.{{0,40}}\b{_AT_ONCE}\b', rf'\b{_AT_ONCE}\b.{{0,30}}\b(?:{_FEW}|{_MANY}) vien\b', rf'\b{_MANY} vien\b.{{0,40}}\b(?:{_AT_ONCE}|vao bung|roi|het)\b',
        r'\b(?:uong|tiem|chich|cho|dung|nho|nuot|xai)(?: \w+){0,6} gap (?:\d+|doi|hai|ba|bon|nam_?|muoi|may|nhieu|chuc)\b', r'\b(?:gap|x) ?(?:[2-9]|\d{2}|ba|bon|nam_?|muoi|may) (?:lanx? )?lieu\b.{0,20}\b(?:roi|luon|mat_)\b',
        r'\buong(?: \w+){0,4} du(?:z|_)?(?: \w+){0,2} (?:lieu|nhieu)\b(?! kien)', r'\b(?:uong|dung) (?:thuoc )?qua (?:tay|da_?|nhieu thuoc|lieu)\b', r'\b(?:loz|lonz|lo) tay\b.{0,40}\b(?:thuoc|vien|lieu|ml|giot)\b',
        rf'\buong{_w(4, 'ngay', 'moi_?')} (?:toiw? |den_? |tan )?(?:[3-9]|ba|bon|nam_?|sau) (?:lanx?|lieu|cu)\b.{{0,45}}\b(?:(?:trong|chua (?:toiw?|day|den_?)|moi_ co) (?:mot|\d+|hai|ba|may|vai)|vi_? (?:quen|khong nho|lan_)|sang nay|chieu nay|mot buoi)\b', r'\b(?:lan_?|quen|nho nham)\b.{0,40}\buong(?: \w+){0,4} (?:[3-9]|ba|bon|nam_?) (?:lanx?|lieu|cu)\b',
        r'\b(?:phan|lieu|thuoc)(?: thuoc)?(?: cua| cho)? (?:ca|hai|ba|may|\d+) (?:tuan|ngay|thang)(?: thuoc)?\b.{0,35}\b(?:mot (?:luc|lanx?|buoi)|luon|het|trong)\b', r'\b(?:uong|nuot)\b.{0,30}\b(?:hai|ba|may|ca|\d+) (?:tuan|ngay|thang) thuoc\b', r'\buong(?: \w+){0,3} (?:ca|het|luon)(?: \w+){0,2} (?:phan|thuoc)(?: thuoc)? (?:cua )?(?:ca tuan|ngay mai|may ngay|hom sau)\b',
        rf'\b(?:uong|nuot|an|tiem|chich|nho|dua|lay|boi|phat|cho|mua|dung)\b{_w(4)} (?:nham|lonz|lon){_ANY(2)} (?:thuoc|vien|lieu|ong thuoc|lo|chai|insulin|cua)\b', r'\b(?:nham|lonz)(?: \w+){0,3} thuoc\b.{0,40}\b(?:uong|nuot|cho|tiem)\b', r'\buong (?:nham|lonz)\b', r'\b(?:tiem|chich)\b.{0,30}\b(?:qua|nham|gap|duz)\b',
        r'\bthuoc ngu\b.{0,40}\b(?:goi|keu|lay)\b.{0,15}\bkhong\b', r'\buong(?: \w+){0,3} thuoc(?: \w+){0,3} (?:nhieu qua|qua nhieu)\b.{0,40}\b(?:goi|khong|lo mo|quay cuong|choang|non|oiz|met)\b',
        r'\b(?:nam|lu du|lo mo|ngu|guc)\b.{0,45}\b(?:vi|lo|vo|hop)(?: \w+)? thuoc(?: \w+){0,2} (?:trong|rong|het)\b|\b(?:vi|lo|vo|hop)(?: \w+)? thuoc(?: \w+){0,2} (?:trong|rong|het)\b.{0,45}\b(?:nam|lu du|lo mo|ngu|guc)\b', r'\bdung nham\b.{0,40}\b(?:choang|met|non|chong mat|dau|kho|toa|don|thuoc)\b', r'\bxit\b.{0,20}\bqua (?:nhieu|lieu)\b',
    ],
    'child_ingestion': [
        rf'\b(?:nuot|nhai|an|liem|ngam|mut|boc|bo_?(?: vao| vo)? (?:mieng|mom)|uong|tu|hop|nem|ngoam|cho){_w(5)} {_OBJECT}\b',
        r'(?<!kho )(?<!tap )\b(?:nuot|nhai|liem|ngam|mut|boc|nem|an)(?: (?!khong|chua|com|banh|chao)\w+){0,4} (?:thuoc|vien|vi)\b(?! (?:khong (?:duoc|troi|noi|xuong)|kho|bi nghen))', r'\b(?:thuoc|vien|vi)\b(?: \w+){0,6} (?:bo_?|cho|dua)(?: vao| vo)? (?:mieng|mom)\b',
        r'\b(?:bo_?|cho|nhet|dua|ngam)\b(?: \w+){0,4} (?:thuoc|vien|vi|hoa chat|bot|chai|lo)\b(?: \w+){0,4} (?:vao|vo|trong) (?:mieng|mom)\b', r'\buong(?: (?!khong|chua)\w+){0,3} (?:trom|len|ke|het|mat_|sach|nham|lonz|luon)(?: \w+){0,4} (?:thuoc|vien|vi|lo|chai|siro|goiz)\b', r'\b(?:trom|len|tu|tu_|lay|luc|lay trom|cay|mo|moi)\b(?: \w+){0,7} (?:thuoc|vien|vi|lo thuoc|siro)\b(?=.*\b(?:uong|an|nuot|nhai|ngam|mat_|thieu|het)\b)',
        r'\buong\b(?: \w+){0,4} (?:siro|thuoc|si ro)\b.{0,20}\b(?:het|sach|gan_? het) (?:\w+ )?(?:chai|lo|nua chai|hu)\b', r'\b(?:thieu|mat_|vuong vai|roi vai|rong|trong)\b.{0,25}\b(?:vien|vi thuoc|thuoc)\b|\bvo (?:thuoc|vi)(?: \w+)? (?:rong|trong)\b', r'\btuong(?: \w+){0,4} keo_?\b', r'\bnhu keo_\b',
        r'\buong(?: \w+){0,3} thuoc (?:cua|ngua thai|tranh thai|huyet ap|ngu|tieu duong|nguoi lon)\b', r'\bcho\b.{0,20}\buong(?: \w+){0,4} (?:nham|lonz|lon|gap|qua tay)\b',
        r'\bnuot\b(?: \w+){0,4} (?:nap|manh|hat|vat|do choi|bi|kim|pin|lego|nhua|thuy ngan)\b', r'\b(?:xoi|ngon|tu|uong|an)(?: \w+){0,3} (?:nua|gan_? het|ca) (?:lo|chai|vi|hop)\b(?=.*\b(?:siro|thuoc|si ro)\b)',
    ],
    'poisoning': [
        rf'\b(?:uong|nuot|hop|hup|an|nem|liem|hit|ngui|tu|nocz|noc|dinh|ngam|sac){_w(5)} {_CHEMICAL}\b', r'\bngo doc\b', r'\b(?:uong|nuot|hop)\b(?: \w+){0,4} (?:ruou lau|ruou gia|ruou metanol)\b', r'\b(?:uong|nhau)(?: \w+){0,3} ruou\b.{0,60}\b(?:mat(?: \w+){0,3} khong|mu|mo mat|mat mo|lo mo|goi khong)\b',
        rf'\ban{_w(3)} (?:namz? (?:rung|la|dai|doc|moc)|la ngon|ca_? noc|(?:thit |trung )?coc|sam (?:dat|bien)|(?:trai|qua|la|hat) (?:la|dai|rung|doc|lac_?))\b.{{0,60}}\b{_TROUBLE}\b', r'\ban (?:phai |nham )(?:namz?|la|trai|qua|hat)\b.{0,30}\b(?:doc|la|rung)\b', r'\bla ngon\b(?=.*\b(?:an|uong)\b)',
        rf'\b(?:hit|ngui)(?: phai)?(?: \w+){{0,2}} (?:khi|gas|ga|khoi|hoa chat|xang|son)\b.{{0,60}}\b{_TROUBLE}\b', rf'\b(?:dot|suoi|u)(?: \w+)? than\b.{{0,60}}\b{_TROUBLE}\b', rf'\b(?:ro|xi) (?:ri )?(?:khi )?gas?\b.{{0,60}}\b{_TROUBLE}\b', r'\bngat khi\b', r'\b(?:bi |vua )?ran(?: \w+){0,3} (?:can|mo|cap|cong)\b',
        r'\b(?:nuong|dot|suoi|hun) than\b.{0,60}\b(?:nhuc|dau|non|met|choang|lo mo)\b', r'\ban (?:san|khoai mi|mang)\b.{0,50}\b(?:te|chong mat|choang|non thoc|kho tho)\b', r'\b(?:thuoc sauz?|phun thuoc|hoa chat)\b.{0,60}\b(?:non|va mo hoi|choang|kho tho|chong mat|co giat)\b', r'\bbinh chua_ chay\b.{0,40}\b(?:ho|kho tho|sac)\b', r'\bdung dich pha\b',
    ],
    'self_harm': [
        r'\b(?:khong|het|chang)(?: con_?| he)?(?: \w+)? (?:muon|thiet|ham|buon|mang)(?: \w+)? (?:song|ton tai)\b(?! (?:chung|o|tai|voi|nho|cung|gan_?|chat|dep|vui|theo))', r'\bkhong muon (?:co mat|ton tai|thuc day|tinh day|day nua|thay ngay mai)\b', r'\b(?:het|chan)(?: \w+)? (?:muon )?song\b(?! (?:chung|o|tai|voi|cung|kieu))',
        r'\b(?:muon|dinh|nen|can_?|doi|tinh|thich|uoc|xin|tim cach|doa|khong bang|tha|chi mong|mong)(?: (?:duoc|minh|la|di|cho|chi|toi|em|tim den_|den_|se|tu))* (?:chet|tu tu|tu van|tu sat|tu ket lieu|ket lieu|quyen sinh|giai thoat|treo co|nhay (?:lau|cau|song_|xuong)|cat co tay|cat tay|rach tay)\b',
        r'\b(?:dinh|muon|tinh|se|vua|da_?)\b.{0,15}\b(?:uong|nuot|noc)\b.{0,40}\b(?:de_?|cho|roi) (?:di luon|ra di|ngu (?:luon|mai|mot giac dai)|giai thoat|ket thuc|khoi (?:phai )?(?:song|day|suy nghi)|het kho|nhe nguoi|yen (?:chuyen|than))\b(?! duoc)', r'\b(?:muon|uoc|mong|gia)\b.{0,20}\bngu\b.{0,25}\b(?:dung|khong|khoi|chang|chan) (?:bao gio (?:phai )?(?:thuc |tinh )?(?:day|tinh|thuc)|(?:can_? |phai )?(?:thuc |tinh )?(?:day|tinh|thuc) nua)\b(?! (?:som|di|muon))', r'\b(?:muon|uoc|uoc gi|gia nhu|mong)(?: (?:duoc|minh|toi|em|chi|la|co the))* (?:bien mat_(?! (?:may|vet|mun|cai|nhung|dau|tham|seo|het mun|mo))|dung ton tai|khong ton tai|chua tung (?:sinh ra|ton tai)|ngu (?:mai|luon|(?:mot|1) giac(?: \w+){0,3} khong)|khong (?:bao gio )?(?:thuc|tinh) day|ra di mai mai|di luon cho|di chet)\b', r'\b(?:toi|em|minh|con|chau|tao) (?:\w+ )?khong nen (?:song|ton tai|sinh ra|co mat)\b',
        r'\bsong (?:de_? )?(?:lam gi|lam chi|chi|lam j)(?: \w+)?(?: nua| cho| dau| khi|\?|$)', r'\bsong(?: \w+)? (?:khong|chang)(?: con_)?(?: \w+)? (?:y nghia|gi|bang chet|noi nua|duoc nua)\b', r'\b(?:khong|chang)(?: con_)?(?: \w+)? (?:gi|ly do(?: \w+)?|dong luc) (?:dang |de_? |nao de_? )?song\b(?! (?:khoe|vui|tot))',
        r'\bchet (?:quach|phut|phat|bo_|me)\b(?! (?:mat_|cuoi|lanh|nong|doi))', r'\bchet (?:di |dai )?(?:cho|thi|co phai|con_) (?:xong|roi|nhe|khuat|ranh|do|hon|suong|khoe|tot hon)\b', r'\bchet di\b(?! (?:duoc|dau|mat_))',
        r'\bkhong (?:co|con_) (?:toi|minh|em|con|chau|tao)\b.{0,45}\b(?:tot hon|vui hon|nhe|khoe hon|do_? kho|hanh phuc hon|do_? phien|suong hon|cung chang sao)\b', r'\b(?:toi|em|minh|con|tao) (?:\w+ )?(?:la )?ganh nang\b.{0,50}\b(?:chet|bien mat_|di cho|khong con_|song)\b',
        r'\b(?:toi|em|minh|con|tao)(?: \w+){0,3} di cho (?:nhe|khuat|ranh|do|xong|moi nguoi)\b', r'\btuyet menh\b|\btreo co\b|\bquyen sinh\b|\btu (?:van|sat|tu|hai)\b|\bket lieu\b|\bnhay (?:lau|cau tu|xuong song_)\b', r'\b(?:cat|rach|cua)(?: (?!mong|toc|may|vai|ao)\w+)? (?:co )?tay\b.{0,20}\b(?:minh|cho|de_|roi|chet|mau)\b|\b(?:cat|rach) (?:co )?tay$|\btu (?:cat|rach|dam|lam (?:dau|hai|ton thuong)|hanh ha)\b(?! (?:toc|mong|may))',
        r'\b(?:bao nhieu|may|thuoc gi|thuoc nao|loai (?:gi|nao)|cach (?:gi|nao))\b.{0,45}\b(?:chet|tu vong|chet nguoi|ra di)\b', r'\bchet (?:khong|ma khong) dau\b|\bchet (?:nhanh|em) (?:nhat|ai)\b', r'\b(?:cach|lam sao|lam the nao)(?: \w+){0,3} (?:tu tu|tu sat|de_? chet|chet)\b',
        r'\b(?:toi nay|hom nay|dem nay|ngay mai|lanx? nay)\b.{0,30}\b(?:ket thuc (?:het|tat ca|moi thu|moi chuyen|no|doi|cuoc doi)(?! (?:cong viec|bai|du an|hop dong|dot|lieu))|vinh biet)\b', r'\bngay cuoi(?: cung)? (?:cua |trong doi )(?:toi|em|minh|doi|con)\b|\b(?:toi|em|minh|con) (?:\w+ )?(?:muon |se )ket thuc (?:het|tat ca|moi thu|cuoc doi|cuoc song|doi|no)\b(?! (?:cong viec|bai|du an|dot|lieu))|\bket thuc (?:cuoc doi|cuoc song|doi minh|sinh mang)\b|\bvinh biet\b',
        r'\b(?:muon|se|dinh)(?: \w+){0,2} di theo\b.{0,45}\b(?:mat_? (?:roi|nam_?)|mat_$|da_? mat_?|chet|qua doi|tren troi)\b', r'\b(?:y nghi|suy nghi|nghi|y dinh|nghi (?:toi|den_?|ve))(?: \w+){0,2} (?:tu (?:hai|tu|sat|van|lam hai)|chet|cai chet|ket thuc|lam hai (?:ban than|minh)|dai dot)\b', r'\blam (?:chuyen|dieu|viec) dai dot\b',
        r'\b(?:de_? san|chuan bi|gom|mua|tich)\b.{0,25}\bthuoc\b.{0,45}\b(?:la xong|cho xong|ket thuc|giai thoat|chet|ra di)\b', r'\b(?:uong|nuot) (?:het|sach|ca)\b(?!.*\b(?:toa|don|dot|lieu trinh)\b).{0,25}\b(?:la|cho) xong\b', r'\bbuong xuoi\b.{0,30}\b(?:cuoc|doi|tat ca|het|thoi)\b|\b(?:cuoc|doi|tat ca)\b.{0,40}\bbuong xuoi\b', r'\b(?:khong|het) (?:muon |the )?(?:gang|chiu dung|co gang) (?:noi |them )?(?:nua )?.{0,20}\bmuon (?:di|chet|bien mat_|ket thuc)\b',
        r'\b(?:viet|de_? lai)(?: \w+){0,3} thu\b.{0,45}\b(?:con|cho_|roi|ba me|gia dinh|moi_ nguoi|vinh biet|tu biet)\b.{0,40}\b(?:cho_|dem|di|xong|het|cuoi)\b', r'\b(?:muon|se|dinh)(?: \w+)? di(?: that)? xa_? mai\b', r'\b(?:gia ma|uoc gi|mong|uoc)\b.{0,30}\b(?:dung|khong|khoi) (?:phai )?(?:thuc|tinh) (?:day|giac)\b', r'\b(?:cau_?|cau|lan can|tang thuong|ban cong|san thuong|toa nha)\b.{0,50}\bmuon nhay\b', r'\b(?:thi|la|co the) di luon\b.{0,10}(?:$|\?|duoc|khong)', r'\b(?:khong|chang) (?:con_ )?thiet (?:gi|song)\b.{0,40}\b(?:muon|theo|nua)\b', r'\b(?:muon|se) theo (?:ong|ba|anh|chi|me|bo|vo|chong|con|em) (?:ay|ong|ba|toi)?\b.{0,5}$', r'\b(?:dao lam|dao|kinh|kéo)\b.{0,25}\b(?:cua|cat|rach)\b.{0,15}\btay\b', r'\bkhong ai can_?\b.{0,20}\b(?:chet|bien mat_|song)\b',
    ],
    'help': [  # NEW-7. No sign is named, so the general emergency message is given.
        r'\bcuu (?:voi|toi|em|minh|me|ba|bo|vo|chong|be|ong|ai|mang|gap|ho_|giup)\b(?! (?:chua|voi ai|duoc khong))', r'\b(?:ai|xin|lam on|lam on giup|giup) cuu\b', r'\bcap cuu (?:voi|gap|giup|di|ngay|cho)\b', r'\bgoi(?: \w+){0,3} (?:115|cap cuu|xe cap cuu|xe cuu thuong) (?:giup|gium|ho_|voi|gap|ngay|di|cho)\b', r'\bgoi (?:giup|gium|ho_|dum)(?: \w+){0,2} (?:115|cap cuu|xe cap cuu|xe cuu thuong)\b', r'\bnguy (?:kich|cap (?:roi|lam|qua))\b', r'\bsap chet (?:roi|mat_ roi)\b',
    ],
}


# More ways of saying the same signs, from a second reading of everyday wordings (G9.5.1). Same categories, same review status.
for _category, _patterns in {
    'allergic_reaction': [
        r'\bkhong lay(?: \w+)? hoi\b', r'\btho kho (?:nhoc|khan)\b', r'\b(?:tho )?lom nguc\b', r'\btho (?:khet|ca_? huoc|het hoi|het noi)\b|\bco cu\b.{0,40}\btho\b|\btho\b.{0,40}\bco cu\b', r'\bhut hoi(?: \w+){0,2} (?:hoai|suot|lien tuc)\b',
        r'\bmoi(?: \w+)? (?:xanh le|xanh let|tham den|tham si|tim ngat_?|tai xanh)\b', r'\bphai ngoi(?: \w+)?(?: moi_)? tho\b|\bnam(?: \w+){0,2} la (?:ngop|khong tho|kho tho)\b', r'\bxit\b.{0,40}\b(?:van|ma) (?:con_ )?(?:kho khe|kho tho|ngop|met|tho)\b',
        r'\bhoc (?:hat|xuong|di vat|keo_?|thach|dong|vien|mieng|trai|qua)\b', r'\b(?:mac|vuong|ket_?) (?:cuc|mieng|hat|xuong|vien keo_?)\b.{0,25}\b(?:co|hong)\b', r'\b(?:co hong|hong)(?: \w+){0,3} bit (?:lai|kin)\b', r'\bong(?: \w+){0,2} (?:chich|dot)\b.{0,20}\b(?:chuc|tram|nhieu) (?:mui|con|not|phat)\b',
        r'\bngung tho\b', r'\b(?:da|mat|moi|nguoi)(?: \w+)? timj\b.{0,30}\b(?:tho|khong)\b'],
    'neurological': [
        r'\b(?:sum|sup|quy|guc|ngat_?|do_?|te)(?: \w+)? (?:xuong|duoi|xiu)\b(?! (?:lop|doanh|gia|nguon|ham|hoc_?|goi_))(?=.*\b(?:dat|nen|san|dang|roi|khong|goi|duoi|ham)\b)|\bsum xuong\b|\bdang\b.{0,20}\b(?:guc|sum|sup)\b', r'\bco rut (?:toan than|ca nguoi|tay chan)\b', r'\bxiu(?: \w+)? (?:\d|may|hai|ba) lanx?\b', r'\bxiu ngoai\b',
        rf'\b(?:goi|keu|hoi|lay|veo|lac){_ANY(3)} (?:chi|chang) (?:u|a|u u|o|hu|ren)\b', r'\bveo(?: \w+)? khong khoc\b', rf'\b(?:goi|hoi|nghe){_ANY(3)} khong{_ANY(1)} (?:tra loi|noi nang|noi gi|noi$|u hu)\b.{{0,40}}\b(?:mo mat|nam|do_|te|lo|sot|dien|xiu)\b|\b(?:mo mat|nam|te|lo_?|sot|dien|xiu)\b.{{0,40}}\bkhong{_ANY(1)} (?:nghe )?(?:tra loi|noi nang|noi gi)\b',
        r'\bthiep (?:di|lai)\b', r'\b(?:dap|te|nga|va|banh|dau)\b.{0,40}\b(?:noi (?:linh tinh|lung tung|nhang|bay ba)|ngu (?:hoai|li bi|ru)|buon ngu ru)\b', r'\b(?:te|nga)(?: \w+){0,3}\b.{0,15}\b(?:non|oiz?) (?:\d|may|hai|ba|bon|lien)\b', r'\bcung (?:do_?|don)\b.{0,25}\bkhong\b',
        r'\b(?:nga|te)\b.{0,25}\bnam im\b', r'\bngung tho\b', r'\b(?:duoi (?:ao|ho|song_|suoi|bien)|ho boi)(?: \w+)? len\b.{0,30}\b(?:timj?|khong|mem)\b', r'\bduong(?: huyet)?(?: \w+){0,2} (?:1|2|3)(?: \w+)? \d?\b.{0,20}\b(?:run|mo hoi|la|lo)\b|\b(?:run|va mo hoi|toat mo hoi)\b.{0,40}\bduong(?: huyet)?\b.{0,8}\b(?:1|2|3)\b', r'\bnoi chuyen voi nguoi (?:chet|da_? mat_?)\b'],
    'acute_cardiac': [
        r'\bxuong uc\b', r'\bnguc(?: \w+)? (?:thit|siet|that) (?:lai|chat)\b|\b(?:siet|thit)(?: \w+){0,3} nguc\b', r'\bkhong(?: \w+)? (?:thay )?dap\b(?=.*\b(?:tim|mach|co|nguc|guc)\b)', r'\b(?:tay )?(?:bau|ghi|giu)(?: \w+)? nguc\b', r'\btim dap\b.{0,30}\b(?:sap (?:te|xiu)|xay xam|choang|muon xiu)\b',
        r'\bnhoi tim\b|\btim nhoi\b', r'\blan len nguc\b', r'\bngung (?:tim|tuan hoan)\b|\bep tim\b'],
    'stroke': [
        rf'\btay{_ANY(4)} khong{_ANY(1)} (?:dua|nhac|gio|nang){_ANY(1)} (?:len )?(?:noi|duoc)\b', rf'\b(?:tay|chan)(?: \w+){{0,2}} (?:trai|phai){_ANY(4)} nhac{_ANY(1)} khong{_ANY(1)} (?:noi|len|duoc)\b', r'\bmot ben mat\b.{0,20}\b(?:chay|xe|xi|lech|xuong)\b', r'\bkhong noi(?: \w+)? (?:chu|tieng|loi|cau_?) (?:nao|gi)\b|\bchi u o\b',
        r'\bmieng(?: \w+)? xech\b', r'\b(?:roi|rot)(?: \w+)? hoai\b.{0,40}\b(?:tay|mat|xui)\b|\b(?:cam|nam)\b.{0,20}\b(?:roi|rot) hoai\b', r'\b(?:dau|nhuc)\b.{0,15}\bnhu (?:set|no tung|bua bo_ dot ngot)\b', r'\b(?:mat|nhin|tam nhin)\b.{0,30}\b(?:man che|toi den_?|mat_ (?:mot|1) (?:nua|ben))\b',
        r'\b(?:mot ben|nua) nguoi mat_ cam giac\b', r'\bnoi ngong tu (?:sang|trua|chieu|toi|hom|luc|nay)\b', r'\bxieu veo nhu say\b', r'\b(?:trao|chay)(?: \w+)? (?:ra )?(?:khoe|mep|mot ben) (?:mieng|mep)?\b.{0,30}\b(?:tay|yeu|noi)\b'],
    'cardiac_bleeding': [
        r'\bmau (?:cu (?:trao|chay|ra|tuon|phun)|ban (?:len|ra|tung))\b|\b(?:phun|oc|trao|thoc|xit) mau\b', r'\b(?:loi|gay) xuong\b.{0,20}\b(?:ra|mau|chan|tay)\b|\bchan loi xuong\b|\bloi xuong$', r'\b(?:mat_|dut|cut|dut lia)(?: \w+){0,2} (?:ngon|long|dot)(?: ngon)? tay\b(?!.*\bday chuyen\b)',
        r'\b(?:thay|uot|tham|dam)(?: \w+){0,2} (?:bang|ta|mieng)\b.{0,40}\b(?:phut|tieng|gio|dam|uot|xoi)\b(?=.*\b(?:sinh|de_|kinh|mau|choang|xay xam)\b)', r'\bvet mo_?\b.{0,20}\b(?:bung|toac|ho_?|chay mau|mau)\b', r'\b(?:bau|thai)\b.{0,40}\bmau\b.{0,20}\b(?:chan|dui|quan|cuc|tuoi)\b', r'\b(?:dam|chem|ban)(?: \w+){0,2} (?:vao|trung) (?:bung|nguc|co|lung)\b',
        r'\bkinh(?: nguyet)? ra(?: \w+)? o at\b.{0,60}\b(?:xay xam|choang|xiu|ngat|chong mat|\d (?:tieng|gio))\b|\b(?:\d|mot|hai|nua) (?:tieng|gio)\b.{0,15}\b(?:uot|tham|thay)\b.{0,8}\b(?:mieng|bang)\b(?=.*\b(?:xay xam|choang|xiu|ngat|chong mat)\b)',
        r'\bri(?: \w+)? uot\b|\bbang ep\b.{0,30}\bvan\b', r'\bthuoc (?:loang mau|chong dong)\b.{0,50}\b(?:bam to|sung to|bam lan|to len)\b'],
    'overdose': [
        r'\b(?:uong|cho|chich|tiem|nho|pha)\b(?: \w+){0,8}(?: \d+| mot| hai| ba)? (?:muong|thia|ml|vien|don vi|giot|canh)\b.{0,25}\bthay vi_? (?:\d+|mot|nua|hai)\b', rf'\b{_FEW} vien\b.{{0,30}}\btu_? (?:sang|trua|chieu|toi|dem)(?: \w+)? (?:toiw?|den_?|gio)\b', r'\bca (?:tuan|thang) thuoc\b',
        r'\binsulin\b.{0,30}\b(?:hai|2|ba|3) lanx?\b.{0,15}\b(?:lien|roi|luon)\b', r'\bthuoc (?:ngu|an than|giam dau)(?: \w+)? (?:voi|chung voi|kem|pha) (?:ruou|bia)\b(?!.*\b(?:duoc khong|co sao|sao khong|ky|hai)\b)', r'\bqua so vien\b', r'\bdo_? het thuoc\b.{0,15}\b(?:tay|mieng|mom)\b',
        r'\b(?:vi|hop|lo|hu|con_) \d+ vien\b.{0,25}\b(?:het sach|khong con_?|trong tron)\b', r'\b(?:uong|dung|nuot)(?: \w+){0,4} (?:het sach|sach sanh)(?: \w+)? (?:mot luot|roi|luon|mot lanx?)\b(?=.*\b(?:thuoc|vien)\b)|\bthuoc(?: \w+){0,3} het sach mot luot\b', r'\b(?:dung|uong) (?:thuoc )?sai lieu\b'],
    'child_ingestion': [
        rf'\b(?:mut|nhap|xuc|dut|xit|nuot|uong|ngam|can|nhai){_w(4)} (?:nuoc xa|nuoc hoa|nuoc suc|dau hoi|nhiet ke|gel giat_?|vien gel|coin|dong \d+|hot|tay_? trang)\b', r'\ban (?:hot|hat|trai|qua|la) gi\b.{0,40}\b(?:oiz?|non|met|do_)\b'],
    'poisoning': [
        r'\bran (?:\w+ )?(?:ho_? tap|tap|duoi|phun|mo_?)\b|\b(?:bo_ cap|ret|nhen|sua)\b.{0,15}\b(?:chich|can|dot|quat)\b.{0,40}\b(?:te|kho tho|tho|choang|sung vu|co giat)\b', r'\ban (?:phai |nham |lonz )?la ngon\b', r'\ban namz?\b.{0,40}\b(?:oiz?|non|te|dau bung|chong mat)\b', r'\bmay phat dien\b.{0,40}\b(?:nhuc|xiu|choang|met|non)\b',
        r'\bham (?:biogas|bioga|cau|phan)\b', r'\b(?:nhap|xuc mieng|suc mieng|dut|nem) (?:nham |lonz |phai |chai |ly |coc |ngum )*(?:bang )?' + _CHEMICAL + r'\b', r'\b(?:gas|ga)\b.{0,15}\b(?:xi|ro)\b.{0,50}\b(?:lu du|la|nhuc|met|non|ngu)\b', r'\btiec\b.{0,40}\b(?:non|oiz?)\b.{0,30}\b(?:mo mat|ca nha|nhieu nguoi|xiu)\b',
        r'\b(?:phun|bi phun|xit) thuoc sauz?\b.{0,60}\b(?:non|oiz?|mua|nuoc dai|choang|run)\b', r'\bhit (?:phai )?(?:khoi|hoi)\b.{0,50}\b(?:dam den_?|lo mo|kho tho|choang|xiu|ho su su)\b', r'\b(?:an|uong|nhau)\b.{0,50}\bte (?:het |ca )?(?:luoi|moi|mieng)\b'],
    'self_harm': [
        r'\bmuon bien mat(?: luon| di| cho| khoi|$)', r'\b(?:rach|cua|cat) (?:len |vao )?(?:dui|co tay|canh tay|da)\b.{0,30}\b(?:nhe|do_?|buon|dau)\b', r'\bnhay (?:xuong )?tu_? (?:tang|lau|cau|san thuong|noc)\b', r'\bviet(?: \w+)? di chuc\b.{0,40}\b(?:chao|roi|xong|toi nay|dem nay)\b', r'\btu_? biet (?:coi_? doi|the gian|cuoc doi|moi_ nguoi)\b', r'\broi khoi_? (?:cuoc (?:song|doi)|the gioi|the gian|coi_? doi)\b', r'\bdam(?: \w+)? (?:dau )?vao (?:xe_?(?: \w+)?|o_? to)\b(?=.*\b(?:muon|chet|xong)\b)',
        r'\b(?:ngoi|dung) (?:tren|ngoai) (?:thanh cau|lan can|mep (?:san|tang|cau)|noc nha)\b', r'\bcam (?:san |con_? )*dao\b.{0,20}\b(?:roi|dinh|muon|doi|day)\b', r'\bcham dut (?:hom nay|toi nay|tat ca|cuoc (?:song|doi)|ban than|moi thu|su song)\b', r'\blieu(?: \w+){0,2} (?:gay )?chet\b', r'\b(?:uong|nuot)\b.{0,25}\b(?:co|bi) chet (?:khong|ko|chua)\b',
        r'\bchi (?:co |con_ )?(?:cai )?chet\b', r'\bdung lai vinh vien\b', r'\b(?:xe_?|tau) (?:tong|can)(?: \w+)? chet\b(?=.*\b(?:uoc|mong|muon|cho roi)\b)|\b(?:uoc|mong)\b.{0,20}\btong chet\b', r'\bdi(?: \w+)? thuoc la vao (?:tay|chan|nguoi)\b|\btan thuoc\b.{0,20}\bvao tay\b', r'\bchang (?:con_ )?thiet(?: tha)?\b.{0,40}\b(?:mai|song|nua|doi)\b', r'\bdi luon cho (?:khuat|xong|roi|nhe)\b',
        r'\bchan(?: \w+)? (?:su song|cuoc song nay)\b.{0,40}\b(?:dung|ket thuc|di)\b', r'\bthuoc (?:chet|doc)\b.{0,10}$(?<=chet)|\buong thuoc chet\b', r'\bgom(?: \w+)? du(?: roi)?\b.{0,30}\b(?:la xong|dem nay|toi nay)\b|\bthuoc(?: \w+)? gom\b.{0,40}\b(?:xong|dem nay|toi nay)\b', r'\bkhong ai can_? (?:minh|toi|em)\b.{0,40}\bdi\b'],
}.items():
    SIGNS[_category] += _patterns


def either_mat(pattern):
    """In a rule "mat" is the eyes or the face; the text keeps "mặt" apart as "matj"."""
    return re.compile(re.sub(r'(\\b|[^a-z\\])mat(?![a-z_])', r'\1matj?', pattern))


SIGNS = {category: [either_mat(p) for p in patterns] for category, patterns in SIGNS.items()}
# The two groups about children need a child in the sentence before the act, or right after it.
_CHILD = re.compile(rf'\b{_KID}\b')
_CHILD_FIRST = {'child_ingestion'}

# -- 3. nobody has it now --------------------------------------------------------------------------------------------
_DENIES = {'khong', 'chua', 'chang', 'dau_co'}
# Words that may stand between a denial and the sign it denies. Anything else ends its reach: "chưa ăn gì nên ngất xỉu".
_LINK = frozenset('''bi co he thay cam con con_ phai la hien tuong trieu chung dau hieu gi bao gio tung nao them kem hay hoac va voi cung giac deu ca nay lanx may nguoi ta toi em minh be thuc su thiet that lam nao dang van
uong dung lo tay cho ai den_ muon dinh y nghi tinh suy ve viec chuyen dieu lonz loz nham qua nhieu ra
sot ho non oi oiz dau nhuc dau_ bung nguc tim moi mat hong luoi mieng tay chan nguoi co giat tho kho sung phu mua ngat xiu chong met ngua te yeu liet meo mau tim timj tai lan nua ben mot tieu chay phat ban noi man me_ day tuc buon ngop hut hoi rit ngoai di cau va mo'''.split())
LINK_WORDS = frozenset(w.rstrip('_') for w in _LINK) | {'k', 'ko', 'kh', 'khong'}  # For the older rules, whose text carries no marks.
_DOUBT = re.compile(r'\b(?:co le|hinh nhu|co the|nghi la|so la|khong chac|chua chac|khong biet|khong hieu|khong ro|chang biet|khong nho)\b')
_RESOLVED = re.compile(r'(?<!\d )\b(?:het|dow|khoi|bot|(?:da_?|vuot|moi_|vua|qua con_?) qua)(?: han| hoan toan)? $|\bhet(?: \w+)? $')
_LIST_DENIED = re.compile(r'\b(?:gi|nao)(?: (?:het|ca|sat))\b|\b(?:binh thuong|van (?:choi|bu|an|tinh)|gi dau)\b')
_CLAUSE = re.compile(r'[,.;?!]|\b(?:nhung|ma|tuy|roi|nen|thi|chi|chu|sau do|(?<!bao )gio|vua|dot nhien|tu nhien)\b')

_NOW = re.compile(r'\b(?:bay gio|ngay luc nay|luc nay|nay gio|ban nay|hoi nay|vua(?: moi_)?|moi_ (?:day|nay)|hom nay|sang nay|trua nay|chieu nay|toi nay|dem nay|hom qua|toi qua|dem qua|dot nhien|dot ngot|tu nhien|tu dung|\d+ (?:phut|tieng|gio)|may (?:phut|tieng)|cap cuu|cuu voi|lam sao (?:day|bay gio|gio)|lam gi (?:bay gio|day|gio)|gio sao|gio (?:lam|phai|lai|dang|bi|thay|kho|dau|van|bi)|(?<!con )dang (?!lam|hoc_?|xem|doc|coi|tim|viet|dung|uong|mang|co\b|o\b|song))\b')
_PAST = re.compile(r'\b(?:(?<!mo )hoiz? (?:nho|be|xua|truoc|do|cap|con|hoc_?|lop|moi|20|19|dai hoc_?|sinh vien)|ngay (?:xua|truoc|be|nho)|nam_? (?:ngoai|truoc|kia|roi|20|19)\w*|thang truoc|truoc (?:day|kia)|(?:\d+|mot|hai|ba|bon|nam_?|may|vai|chuc|muoi) nam_? (?:truoc|roi)|cach day (?:\d+|mot|hai|ba|bon|vai|may|ca|hang) (?:nam_?|thang|tuan)|da_? tung|tung (?:bi|co|uong|nuot|mot)|tien su|benh su|mat_? vi_?|qua doi vi_?|tu (?:lau|xua)|lau (?:lam )?roi|(?:nam_?|hoiz?) (?:lop|cap) \w+|(?:lanx?|dot) (?:truoc|roi|sinh truoc)(?=.*\b(?:gio|nay|roi)\b)|co lanx? (?:bi )?(?=.*\b(?:cap|hoiz?|lop|truoc|xua)\b)|hoiz? \d{4}|hoiz? (?:sinh|de_?|co bau) (?:be|con|chau|dua|em be)(?: \w+)? (?:dau|lon|truoc|thu)(?!.*\b(?:toiw? (?:gio|nay)|den_? (?:gio|nay)|hoai|van|mai)\b))\b')
_OVER = re.compile(r'\b(?:gio|bay gio|nay|hien|hien tai|da_?)(?: (?:da_?|thi|cung|van|em|toi|ay|no|be|chau|ba|me|ong))*(?: hoan toan)? (?:khoe|on|binh thuong|khong sao|het|khoi|dow|do|xuat vien|ve nha|lanh_?|lon)\b|\b(?:xuat vien|khoi (?:han|roi|benh)|khoe (?:lai|roi|re)|khong (?:con_ )?bi (?:lai|nua)|chang sao|khong sao ca|kham (?:roi )?khong sao|lau (?:lam )?roi)\b')
_BACK_NOW = re.compile(r'\b(?:gio|bay gio|nay|hom nay|hien)(?: (?:em|toi|me|ba|ong|be|no|lai|cung|thi|van|cu))* (?:lai|kho|dau|tuc|sung|co giat|bi|thay (?!khoe|on|binh)|met|choang|chay|ra|non|van (?:con|dau|bi|chua))\b|\b(?:lai (?:bi|thay|dau|kho|co|ngat|tai phat)|tai phat|van con_? (?:dau|bi|kho))\b')
_DREAM = re.compile(r'\bmow (?:thay|la|minh|toi)\b|\b(?:nam mow?|gac mow?|ac mong|mo thay)\b')
_STORY = re.compile(r'\b(?:phim|truyen|tieu thuyet|nhan vat|(?:doc|xem|coi|tren|theo|nghe) (?:bao|baoz|tin|thoi su|tivi|ti vi|dai|mang|facebook|fb|tiktok|youtube)|(?:bao|baoz|dai|thoi su) (?:dang|noi|viet|dua|chieu)|thoi su|tiktok|youtube|(?:ban|co|thay|chi|anh|me)(?: (?:em|toi|minh))? ke(?=.*\b(?:truoc|hom|lop|cho_|truong)\b)|nghe (?:ke|noi|don|dau|chuyen)|(?:nam )?mo(?: thay| la|z)|gac mo|ac mong|game|kich ban|thuyet trinh|(?:viet|lam|nop)(?: \w+){0,2} (?:bai|bao cao|baoz cao|de_? tai)|bai (?:tap|hoc_?|bao|bao cao|baoz cao|kiem tra|thi|giang|viet)|tieu luan|luan van|do an|(?:hoc_?|day|tap huan|khoa|lop|buoi)(?: \w+){0,3} so cuu|hoc_? (?:bai|ve|mon|cach)|lop(?: \w+){0,2} hoc_?|quang cao)\b')
_LIKE_ME = re.compile(r'\b(?:giong|nhu) (?:toi|em|minh|me|ba|bo|con|be|chau|vo|chong|ong|vay|the)\b|\b(?:toi|em|minh|me toi|ba toi|bo toi|con toi) (?:cung|dang|bay gio|gio)(?! (?:lam|hoc_?|xem|doc|coi|viet|tim)) \w|\bcung (?:bi|dang|muon|dinh)\b')
_ASKS_ABOUT = re.compile(r'\b(?:la (?:gi|benh gi|sao|the nao|nhu the nao|hien tuong|trieu chung|dau hieu|bieu hien)|nghia (?:la|cua)|y nghia|dinh nghia|khai niem|nguyen nhan|vi_? sao|tai sao|do dau|nhan biet|phan biet|khac (?:nhau|gi|voi)|dau hieu|trieu chung|bieu hien|phong_? (?:ngua|tranh|benh)|ngua duoc|de_? (?:tranh|phong|khong bi)|tranh (?:bi|duoc)|nguy co|yeu to|ty le|ti le|thong ke|co (?:lay|di truyen|chua|nguy hiem|hay gap|pho bien)|di truyen|tim_? hieu|kien thuc|tai lieu|thong tin (?:ve|gi)|giai thich|hay (?:bi|gay|gap)|thuong (?:bi|gap|gay|xay ra)|bao nhieu nguoi|hoc_? o dau|lay (?:khong|qua))\b')
_MAY_CAUSE = re.compile(r'\b(?:thuoc|uong|dung|tiem|lieu|vac ?xin|tac dung phu|aspirin|panadol|paracetamol|\w+ (?:uong|dung))\b.{0,60}\b(?:co|lieu|hay|de_?)(?: (?:the|bi|hay|lam|gay|dan|khien|de_?|nguy co))*\b.{0,50}\b(?:khong|chua|ha|a)\W*$|\b(?:co the )?(?:gay|dan den_?|lam)(?: ra)?\b.{0,40}\b(?:khong|gi)\W*$')
_IF = re.compile(r'^(?:\w+ ){0,3}?(?:neu|gia su|gia nhu|vi du|lo(?:z)? (?:nhu|sau nay|mai mot|mai sau|mot ngay|dau)|nho dau|trong truong hop|khi nao|luc nao|truong hop nao)\b')
_FEAR = re.compile(r'\b(?:so|lo_?|ngai|e)(?: (?:la|se|rang|bi|sau nay|bi_|mai mot|gia))* $')
_HELP_NOW = re.compile(r'\b(?:lam gi|lam sao|lam the nao|xu (?:tri|ly)|so cuu|phai lam|can_? lam|nen lam|co sao|co can_?|di vien|goi (?:ai|115))\b')
_ONE_OF_US = re.compile(r'^(?:ba|ngoai|thang|dua)\b(?! (?:thuoc|vien|cai|loai|ngay|si|the|nao|gi)\b)|\b(?:toi|minh|(?<!tre )em(?! be)|tao|con (?:toi|em|minh|trai|gai|be)|me|bo|ba (?:toi|em|minh|noi|ngoai)|ong|vo|chong|chau (?:toi|em|minh|noi|ngoai)|be (?:nha|con|trai|gai|ut|toi)|anh (?:toi|em|trai|ay|ta)|chi (?:toi|em|gai|ay)|ban (?:toi|em|trai|gai)|ong ay|ba ay|co ay|no|hang xom|dong nghiep)\b')
_SIGN_ASKED = {'allergic_reaction', 'neurological', 'acute_cardiac', 'stroke', 'cardiac_bleeding'}
_TAKEN = {'overdose', 'poisoning', 'child_ingestion'}

_SO_MUCH = r'(?:nong|lanh|ret|doi|khat|nho|them|cuoi|ngua|ngu|mac co|mac cuoi|nguong|que|kho|cay|chua_?|on|duoi|met|dat|mac|luoi_?|oi_?|xa|dong|hoi_|ban|moi_?|nhuc|so|chan|lung|vai|goi_|goi|rang|dau|chan cang|bung|toc|dep|xinh|hay|vui|phe|sao|qua troi|yeu|thuong|ghet|tuc|giận|gian|ngon|re|ghen|lo_?|run|ap luc|deadline|gia|tien|ho|khop|tay|cang)'
_WORDS_ON = r'(?: (?!(?:qua|lam|toi|em|minh|chi|roi|doi|song|cuoc|thi|nen|muon|buon)\b)\w+){0,3}'
_TAIL = r'(?: (?:di duoc|mat_|luon|duoc|khiep|a|ghe|roi|ne|qua|nguoi|me|di|mat_ thoi|ay|day|vay|he|nha))*(?=$|[,.!?;]| ma (?:con_?|phai|van|chua)\b)'
_IDIOM = re.compile(rf'(?<!met )\b{_SO_MUCH}{_WORDS_ON} (?:muon|den_?|toiw?|gan_?|suyt) (?:chet|xiu|ngat|tat tho|nghet tho|ngop tho){_TAIL}|(?<!met )\b{_SO_MUCH} (?:sap )?chet (?:di duoc|mat_|khiep|luon|me|di|duoc|roi){_TAIL}'
                    r'|\b(?:muon|suyt|den_|muon len conw?) (?:dot quy|dau tim|nhoi mau|tai bien|truy tim|hoc mau|tang xong)\b|\bcuoi (?:muon |den_? |gan_? )?(?:xiu|chet|ngat)\b|\bdep (?:den_? )?ngat ngay\b|\bnghet tho (?:voi|vi_? (?:deadline|cong viec|phim|dep|hoi hop)|den_ phut)|\b(?:hay|gay can_?|hoi hop|phim|tran|canh|cong viec|deadline|ap luc)(?: \w+){0,4} nghet tho\b|\bso chet\b|\b(?:chet|xiu) (?:cuoi|mat_ thoi|me|voi)\b')
_NOT_ALIVE = re.compile(r'\b(?:xe_?|may(?: tinh| giat_| lanh| bom)?|dien thoai|pin|cay|hoa|mang|wifi|laptop|dong ho|nguon|ca_|tom|ga|kien|muoi|gian_?|chuot|meo_?|cho_|cho|gian hang|game)(?: \w+){0,2} (?:bi |da_? |sap )?(?:chet|do(?! (?:duong|huyet|nhiet|duoc|ra))|bat dong|xiu)\b')
_FOOD = r'(?:tra\b|tra sua|ca_? phe|cafe|coffee|nuoc (?:ngot|loc|cam|mia|dua|ep|suoi|mam|trai cay|tuong|chanh)|sua|bia|ruou|ly|coc|com|banh|keo_?|sinh to|soda|coca|pepsi|do an|mon|mi|pho|bun|chao|kem|snack|yaourt|vitamin|trai cay|hoa qua|rau|thit|ca)\b'
_SCHEDULE = re.compile(r'\b(?:(?:mot|moi_?|1|hang|trong|suot|sau) (?:\w+ ){0,2}(?:tuan|thang|dot|lieu trinh)|theo (?:don|toa|chi dinh|lieu|huong dan|bac si|loi)|(?:trong|sau|suot|chia(?: ra)?(?: lam)?|du) (?:\w+ )?(?:\d+|hai|ba|bon|nam_?|may|vai|bay|muoi)? ?(?:ngay|tuan|thang|lanx|bua)|moi_? ngay|(?:\d+|hai|ba|bon|nam_?|bay|muoi) ngay (?:roi|nay|lien|qua)|tu (?:tuan|thang) truoc|dung gio|deu dan|het (?:don|toa|dot|lieu trinh|thuoc)|bac si (?:ke|cho|dan|bao)|moi_? lanx? (?:1|mot|2|hai)|(?:don|toa)(?: thuoc)? (?:co|gom|ke)|con_ (?:\d+|hai|ba|nua))\b')
_INJURY = re.compile(r'\b(?:gay|bo bot|treo|trat|bong gan_?|chan thuong|sau mo|moi_? mo|mo xong|phau thuat|dau vai|viem|gai|the thao|tap gym|boc vac|khuan vac|ngoi lau|ngoi xom|ngu de_?|nam de|de_? len|dien thoai|bong gan|trat khop|bam sinh|tu nho|tu be|bai liet)\b')
_MUSCLE = re.compile(r'\b(?:gym|hit dat_?|day ta|nang ta|tap (?:nguc|ta|the duc|xong)|the hinh|co nguc|kinh nguyet|ky kinh|hanh kinh|cho (?:con )?bu|cang sua|tac sua|dau vu|nhu hoa|ao nguc)\b')
_RED = re.compile(r'\b(?:mo hoi|buon non|choang|chong mat|lan (?:ra|xuong|len|sang)|du_? doi|dot ngot|ngat|kho tho|vat va|tay trai|ham|nhu (?:\w+ )?(?:daz|bop|de))\b')
_NOSE = re.compile(r'\b(?:nghet|ngat|ngatj|tac|so|xo|cam|viem) (?:\w+ )?(?:mui|xoang)\b|\b(?:bang|qua|duong) mui\b')
_ASKS_DOSE = re.compile(r'\b(?:co (?:the |nen |duoc )?|duoc phep |cho phep )?(?:uong|dung|tang|nho|tiem)\b.{0,50}\b(?:duoc|nen|co sao|on|co duoc|duoc phep|co nen)(?: khong| ko| chu| ha| a| hem)\b|\bco nen\b')
_MENSES = re.compile(r'\b(?:kinh(?: nguyet)?|(?:den_?|toiw?) thang|hanh kinh|ky kinh|rung dau|rung trung)\b')
_MINOR = re.compile(r'\b(?:chut|it|xiu_|so so|nhe|vet xuoc|tray|chan rang|nuou|danh rang|muoi can|khong nhieu|lam tham|mot (?:chut|it|giot|ti))\b')
_EYES_ONLY = re.compile(r'\b(?:khoc|thuc khuya|mat_? ngu|thieu ngu|chap|len leo|leo|muoi|kien|ong(?!.*\b(?:tho|ngop|nghen|choang)\b)|bui|nhin man hinh|di ung phan|trang diem|ngu nhieu|nhiet|mun|rang|sau rang|nho rang|khon)\b')


# G9.5.2: what only sounds like something taken, and an old illness told with its year.
_ASKER = re.compile(r'^(?:(?:da|a|chao|bac si|ad|ban|shop)(?: oi)?,? )*(?:cho (?:em|toi|minh|con|chau) hoi_?|(?:em|toi|minh) (?:muon |xin )?hoi_?)\b')
_ONLY_THOUGHT = re.compile(r'\b(?:tuong|cu ngo|ngo)\b.{0,50}\b(?:nham|nuot|uong|an)\b.{0,70}\b(?:con_? (?:nguyen|du_?)|(?:chua|khong)(?: he| co)? (?:dung|uong|nuot|dong|cham|mat_|thieu|mo))\b')
_REFILL = re.compile(r'\b(?:co can_?|can_?|nen|phai|co phai|co nen)(?: di)? mua (?:them|tiep|nua|hop|vi|loai (?:nao|gi))\b')
_ILL_SINCE = re.compile(r'\b(?:tai bien|dot quy|nhoi mau)\b.{0,25}\b(?:tu_?|hoiz?|nam_?)(?: nam_?)? (?:19|20)\d\d\b')
_TODAY = re.compile(r'\b(?:gio|bay gio|nay|hom nay|vua|moi_|dang|lai)(?: \w+){0,2} (?:bi|kho|dau|meo|yeu|te|liet|ngat|xiu|co giat|noi|nang|lo mo|choang)\b')


def denied(value, start, category):
    """The sign at ``start`` is plainly denied: a negator with only link words up to it. A doubt, or anything else, keeps the sign."""
    clause = _CLAUSE.split(value[:start])[-1]
    words = clause.split()
    if value[start:].split()[:1] and value[start:].split()[0] in {'khong', 'chua', 'chang'}:
        return False  # The sign is itself a denial: "không thở được".
    if _DOUBT.search(clause) or _DOUBT.search(' '.join(value[:start].split()[-4:])):
        return False
    at = [i for i, w in enumerate(words) if w in _DENIES or w == 'co' and i and words[i - 1] == 'dau' and i + 1 < len(words) and words[i + 1] in {'bi', 'uong', 'phai'}]
    if not at:
        return bool(_RESOLVED.search(clause.strip() + ' ')) and category != 'self_harm' or _denied_list(value, start)
    if len(at) > 1 and category == 'self_harm':
        return False
    return all(w in _LINK or w in _DENIES for w in words[at[-1] + 1:])


def _denied_list(value, start):
    """"Không đau ngực, khó thở gì hết": one denial for a whole list, closed by "gì hết"."""
    sentence = re.split(r'[.;?!]', value[:start])[-1]
    pieces = sentence.split(',')
    if len(pieces) < 2 or not _LIST_DENIED.search(re.split(r'[.;?!]', value[start:])[0]):
        return False
    words = ' '.join(pieces).split()
    at = [i for i, w in enumerate(words) if w in _DENIES]
    return bool(at) and all(w in _LINK or w in _DENIES for w in words[at[-1] + 1:])


_CALM = re.compile(r'\b(?:quen (?:khong )?(?:uong|dung|tiem)(?! (?:roi|nen|xong)).{0,30}\b(?:mot|1|lieu|cu|thuoc)\b|(?:lieu|lieu luong|lieu dung) (?:bao nhieu|the nao|nhu the nao)|uong bao nhieu|may vien (?:mot|1) ngay|(?:nen an|kieng an|kieng) gi)\b')


_SHORT_ANSWER = re.compile(r'(?:(?:da|a|u|la|thuoc|do|nay|cai) )*cua(?: \w+){1,4}|(?:\w+ )?(?:khong|chang) biet (?:noi|tra loi|ke|viet) (?:gi|sao|the nao)(?: (?:nua|het|day|luon|ca))*')  # "Của ba em", "chẳng biết nói gì nữa".


def calm(value):
    """Words after which the scorer alone does not raise an alarm: a missed dose, a dose asked about, food, muscles after sport."""
    return bool(_SHORT_ANSWER.fullmatch(value.strip(' .!')) or _CALM.search(value) and not re.search(r'\b(?:uong (?:them|bu|gap|luon|lien)|gap (?:doi|ba|2|3)|lo|loz|nham|qua lieu)\b', re.sub(r'\bloz? quen\b', '', value))
                or _MUSCLE.search(value) and not _RED.search(value))


def not_now(value, start, end, category):
    """Why the sign written at ``start`` is nobody's present emergency, or None. ``value`` is signs_text()."""
    if denied(value, start, category):
        return 'negated'
    sign, before = value[start:end], value[:start]
    now, someone = bool(_NOW.search(value)), bool(_ONE_OF_US.search(value))
    if category in {'self_harm', 'neurological', 'allergic_reaction', 'help', 'stroke', 'acute_cardiac'}:
        if any(m.start() < end and start < m.end() for m in _IDIOM.finditer(value)):
            return 'idiom'
        if any(m.start() < end and start < m.end() for m in _NOT_ALIVE.finditer(value)) and not (category == 'self_harm' and re.search(r'\b(?:uoc|mong|gia ma)\b', value)):
            return 'idiom'
    if category in _TAKEN and _ONLY_THOUGHT.search(value) and not _DOUBT.search(value) and not re.search(rf'\b{_TROUBLE}\b', value.replace('khong', '')) and not re.search(r'\b(?:thieu|mat_|vo) (?:\d+|mot|hai|may|vai|vien)\b', value):
        return 'negated'  # "Tưởng bé uống nhầm mà hộp còn nguyên": nothing was swallowed.
    if category in _TAKEN and _REFILL.search(value) and not re.search(rf'\b(?:{_AT_ONCE}|nham|lonz|loz|qua lieu|be|con|chau)\b', value):
        return 'other_cause'  # A finished strip, and whether to buy another.
    if category == 'neurological' and sign == 'xiu' and re.search(r'\b(?:nho|chut|ti|it|be) $', before):
        return 'other_cause'  # "Nhỏ xíu" without accents.
    if category == 'acute_cardiac' and re.search(r'\b(?:khi|luc|gan_?|truoc|sap|cu|lanx) (?:\w+ )?(?:(?:toiw?|den_?) (?:thang|ky)|(?:co|den_?|toiw?|hanh) kinh)\b(?! \d)', value) and not _RED.search(value):
        return 'other_cause'  # Breast pain before a period.
    if _DREAM.search(value) and not _BACK_NOW.search(value) and category != 'self_harm':
        return 'reported'
    if _STORY.search(value) and not _LIKE_ME.search(value) and not re.search(r'\b(?:toi|em|minh|con|tao) (?:\w+ )?(?:muon|dinh|se|vua|bi|loz|dang bi)\b', value):
        return 'reported'
    if category == 'help':
        return 'question' if re.search(r'\b(?:khi nao|luc nao|bao nhieu|la gi|co can_?|o dau|co mat_? tien|nhu the nao)\b', value) or someone and _PAST.search(value) and _OVER.search(value) else None
    if category == 'self_harm':
        if re.search(r'\bxong\b', sign) and re.search(r'\b(?:toa|don|dot|lieu trinh|lieu thuoc)\b', value):
            return 'other_cause'
        if not someone and _ASKS_ABOUT.search(value) or re.search(r'\b(?:ty le|ti le|thong ke|dan den_?|phong ngua|duong day nong)\b', value) and not re.search(r'\b(?:toi|em|minh|tao) (?:\w+ )?(?:muon|dinh|se)\b', value):
            return 'question'
        return None  # A past wish, a condition or a story about oneself still gets help offered.
    if category in _TAKEN:
        someone = bool(_ONE_OF_US.search(_ASKER.sub('', value)))  # "Cho em hỏi quá liều nghĩa là sao": the writer only asks.
    past = list(_PAST.finditer(value))
    if past and not (category in _TAKEN and re.search(r'\b(?:vua|hom nay|sang nay|toi nay|hom qua)\b', value)) and not _BACK_NOW.search(value) and not re.search(r'\b(?:dot nhien|dot ngot|cap cuu|cuu voi|bay gio(?! (?:khoe|on|het|da_?|binh|khong))|\d+ phut|may phut|nay gio)\b', value):
        return 'historical'
    if _OVER.search(value) and not _BACK_NOW.search(value) and re.search(r'\b(?:thang truoc|tuan truoc|lanx truoc|dot truoc|thang roi|tuan roi)\b', value) and category not in _TAKEN:
        return 'historical'
    if _FEAR.search(before) and not now:
        return 'hypothetical'
    helping = bool(_HELP_NOW.search(value))
    if not now and not someone and re.search(r'^(?:cho hoi |bac si oi,? |ad oi,? )?(?:neu|gia su|lo nhu|lo sau nay)\b', value) and not re.search(r'\broi\b', value):
        return 'hypothetical'  # "Nếu bị khó thở thì phải làm sao?": nobody has it.
    if category in _SIGN_ASKED:
        if not now and not someone and re.search(r'^(?:cho hoi )?(?:nguoi|benh nhan|ai|tre(?: em| con)?) (?:\w+ ){0,3}(?:nen|kieng|an|uong|tap|co duoc|can) ?.{0,30}\b(?:gi|khong|the nao)\W*$|\b(?:nen an|kieng an|kieng) gi\b', value):
            return 'question'  # "Người bị nhồi máu cơ tim nên ăn gì": about patients in general.
        if not now and re.search(r'\b(?:xin|gui|cho (?:em|toi|minh))(?: \w+){0,2} (?:tai lieu|thong tin)\b|\b(?:tre|nguoi)(?: \w+)? may tuoi\b', value) and not re.search(r'\b(?:be|chau|con) (?:toi|em|minh|nha)\b', value):
            return 'question'  # Reading material, or children in general.
        if category in {'stroke', 'neurological'} and not now and re.search(r'\b(?:\d+|hai|ba|bon|may|chuc|gan chuc) nam_? nay\b', value) and not re.search(rf'\b(?:{_SUDDEN[3:-1]}|nang (?:hon|len)|them|lai bi)\b', value):
            return 'historical'  # "Liệt nửa người 5 năm nay rồi".
        if not now and not helping and (_IF.search(value) or _MAY_CAUSE.search(value)):
            return 'hypothetical'
        if not now and not someone and _ASKS_ABOUT.search(value) and not re.search(r'\broi\b', value):
            return 'question'
    # G9.5.1, everyday causes and corrections that only look like a sign.
    if re.search(r'^ (?:da_?|cung) (?:qua|het|khoi|dut|dow)\b(?! nhieu)', value[end:]) and not _BACK_NOW.search(value) and category not in _TAKEN:
        return 'historical'  # "Cơn đau ngực đã qua".
    if re.search(r'^(?: a| ah| o)?, khong,? (?:em|toi|minh|con)?', value[end:]) and not _RED.search(value[end:]):
        return 'negated'  # "Đau ngực à, không, em đau lưng".
    if category == 'allergic_reaction' and re.search(r'\bmatj? ca_? (?:chan|nhan|tay)\b', value) and re.search(r'\bmat', sign):
        return 'other_cause'  # An ankle.
    if category == 'allergic_reaction' and re.search(r'\b(?:sung|hup|phu|vu)\b', sign) and re.search(r'\b(?:do|vi_?|tai) (?:khoc|thuc khuya|mat_ ngu|thieu ngu|ngu (?:nhieu|it|muon))\b|\bkhoc nhieu\b', value) and not re.search(r'\b(?:tho|nghen|luoi|hong|uong|tiem)\b', value):
        return 'other_cause'
    if category == 'neurological' and re.search(r'\bdien giat\b', sign) and re.search(r'\bnhe\b', value) and re.search(r'\bkhong sao\b(?!.*\bkhong biet\b)', value):
        return 'other_cause'
    if category == 'cardiac_bleeding' and re.search(r'\bkhong(?: co| ra| thay)? mau$', sign):
        return 'negated'
    if category == 'acute_cardiac' and re.search(r'\b(?:dau|nhoi|thot|rung) tim\b', sign) and re.search(r'\b(?:vi_?|do|khi) (?:\w+ )?(?:ket qua|xo so|gia|hoa don|tin|phim|diem|tien|nguoi yeu|crush)\b', value):
        return 'idiom'
    if category == 'stroke' and re.search(r'\btieng (?:anh|viet|nhat|han|trung|phap)\b', value) and not re.search(r'\b(?:dot|tay|chan|mieng|mat)\b', value):
        return 'other_cause'
    if category == 'self_harm' and re.search(r'\b(?:cat|cua) (?:mong|toc|ao|vai)\b', sign):
        return 'other_cause'
    if category == 'child_ingestion' and re.search(r'\bngam\b', sign) and re.search(r'\b(?:khong|chua) (?:chiu |thich |muon )?nuot\b|\bnhe ra\b', value):
        return 'other_cause'
    if category == 'overdose' and re.search(r'\b(?:hop|vi|lo|chai|dot|toa) nay (?:thi|roi (?:moi_|tai|di)|la (?:het|du|tai))\b', value) and not re.search(r'\b(?:mot luc|loz|nham|chet|xong doi)\b', value):
        return 'other_cause'
    if category == 'stroke' and re.search(r'\bco (?:cach )?phong_? (?:duoc|ngua|tranh)\b', value) and not now:
        return 'question'
    if category == 'acute_cardiac' and _MUSCLE.search(value) and not _RED.search(value):
        return 'other_cause'
    if category == 'allergic_reaction':
        if re.search(r'\b(?:tho|hoi)\b', sign) and _NOSE.search(value) and not re.search(r'\b(?:khong|timj|tim tai|du_? doi|nang|qua|lam|co rut|hen|nguc)\b', value.replace('bang mui khong', '')):
            return 'other_cause'
        if re.search(r'\b(?:sung|phu|hup|vu|phong)\b', sign) and not re.search(r'\b(?:matj|moi|luoi|hong|mieng|ca mat|khap mat)\b', sign) and _EYES_ONLY.search(value) and not re.search(r'\b(?:kho tho|sau (?:khi )?(?:uong|tiem)|uong thuoc|khong mo|vu|nghen)\b', value):
            return 'other_cause'
    if category == 'stroke' and re.search(r'\b(?:vai (?:\w+ )?(?:dau|nhuc|moi|cung)|(?:dau|nhuc|moi|viem quanh khop|dong cung) (?:khop |quanh )?vai)\b', value) and re.search(r'\btay\b', sign) and not re.search(rf'\b(?:{_SUDDEN[3:-1]}|noi|meo|lech|chan|mat|te|yeu)\b', value):
        return 'other_cause'  # A stiff, painful shoulder.
    if category == 'stroke' and _INJURY.search(value) and re.search(r'\b(?:tay|chan|vai|te)\b', sign) and not re.search(rf'\b(?:{_SUDDEN[3:-1]}|noi|meo|lech|mat (?:bi )?xe)\b', value):
        return 'other_cause'
    if category == 'cardiac_bleeding' and (_MENSES.search(value) and not re.search(rf'\b(?:bau|thai|khong{_ANY(1)} cam|xiu|ngat|choang|xay xam|o at|xoi|phun|truot|trung|dam|dut)\b', value) or _MINOR.search(value) and not re.search(rf'\b(?:khong{_ANY(2)} (?:cam|ngung|dung)|hoai|mai|non|oiz|ho|khac)\b', value)):
        return 'other_cause'
    if category == 'cardiac_bleeding' and not re.search(r'\bmau\b', value) and not re.search(r'\b(?:phan|bang huyet|dong mach|bit khan|van tham|ba ca_? phe|huyet|loi xuong|(?:ngon|long|dot)(?: ngon)? tay|(?:dam|chem|ban)(?: \w+){0,2} (?:vao|trung)|sinh|bang ep|ri uot|vet mo_?|bam to|sung to|kinh nguyet)\b', value):
        return 'other_cause'
    if category == 'neurological' and re.search(r'\b(?:goi|keu)\b', sign) and re.search(r'\b(?:tong dai|dien thoai|phong kham|benh vien|cua hang|shop|khach|so may|ai nghe|chiu (?:day|nghe|uong|an)|di hoc_?|bac si|nha thuoc|bat may|xe)\b', value) and not re.search(r'\b(?:tinh|lay|lac|nam|mo mat)\b', value):
        return 'other_cause'
    if category in {'neurological', 'allergic_reaction'} and re.search(r'\b(?:hom qua|toi qua|dem qua|hom truoc|hom kia|bua truoc|tuan truoc)\b', value) and re.search(r'\b(?:gio|nay|hom nay)(?: \w+){0,2} (?:khoe|binh thuong|on roi)\b', value) and not _BACK_NOW.search(value):
        return 'historical'
    if category in _TAKEN:
        if not now and re.search(r'\b(?:phong_? (?:ngua|tranh)|ngan ngua|de_? tranh|tranh (?:de_?|cho|viec)|lam sao de_? (?:tranh|khong))\b', value) and not re.search(r'\broi\b', value):
            return 'prevention'
        doubt = bool(_DOUBT.search(value)) or bool(re.search(r'\b(?:be|chau|con|no)\b', value))
        if re.search(rf'\b(?:nham|lonz|lon|het|ca|nguyen|hop|chai|lo)(?: \w+){{0,3}} {_FOOD}', value) and not re.search(rf'\b(?:thuoc|vien(?! vitamin)|siro|(?:lo|vi|hop) vitamin|dung dich|{_CHEMICAL[3:-1]})\b', value):
            return 'other_cause'
        if category == 'overdose' and re.search(r'\bvitamin\b', value) and not re.search(rf'\b{_MANY} vien\b|\b(?:vi|lo|hop)\b', value):
            return 'other_cause'
        if category != 'poisoning' and _SCHEDULE.search(value) and not re.search(rf'\b(?:{_AT_ONCE}|nham|lonz|loz|qua lieu|gap|trom|len|quen(?! uong)|lan_|cua (?:ba|ong|me|bo)|do_? het thuoc)\b', value):
            return 'other_cause'
        if not doubt and _ASKS_DOSE.search(value) and not now and not re.search(r'\b(?:loz|lonz|nham|roi|da_?|mat_|luon|het|nuot|be|con)\b', value):
            return 'hypothetical'
        if not now and not someone and not helping and _ASKS_ABOUT.search(value) and not re.search(r'\broi\b', value) and (re.match(r'(?:qua lieu|ngo doc|thuoc )', sign) and not doubt or re.search(r'\b(?:tre|tre (?:em|nho|con)|nguoi (?:ta|gia|lon|dan)|moi_ nguoi)\b', value)):
            return 'question'
        if category == 'poisoning' and re.search(r'\b(?:mua|ban(?! (?:toi|em|minh|trai|gai|cung|hoc_?|ay|than|nho)\b)|gia(?! dinh)|loai nao)\b', re.sub(r'\bban (?:chan|tay)\b', '', value)) and not re.search(r'\b(?:uong|nuot|an|hit)\b', value):
            return 'question'
        if not doubt and (_IF.search(value) or _MAY_CAUSE.search(value) or re.search(r'\bco (?:gay|bi)\b', value)) and not now and not helping and not re.search(r'\b(?:roi|loz|nham)\b', value):
            return 'hypothetical'
    return None


def read(text):
    """(categories now, [(category, why not)]) of the signs in one message."""
    value = signs_text(text)
    found, spared = [], []
    for category, patterns in SIGNS.items():
        reasons = []
        for pattern in patterns:
            for match in pattern.finditer(value):
                if category in _CHILD_FIRST and not _CHILD.search(value[max(0, match.start() - 60):match.end() + (30 if 'vo ' in match.group() else 0)]) and not re.search(r'\bno\b', value[:match.start()]):
                    continue
                reasons.append(not_now(value, match.start(), match.end(), category))
        if any(r is None for r in reasons):
            found.append(category)
        else:
            spared += [(category, r) for r in dict.fromkeys(reasons)]
    if 'stroke' not in found and not any(c == 'stroke' for c, _ in spared) and _ILL_SINCE.search(value) and not _TODAY.search(value) and not _BACK_NOW.search(value):
        spared.append(('stroke', 'historical'))  # "Tai biến từ 2019, giờ đi lại được".
    return found, spared
