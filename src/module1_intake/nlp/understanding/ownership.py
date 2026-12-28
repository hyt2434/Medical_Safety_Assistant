"""G9.5.2: is it clear that the writer takes the medicine they name? Pure text rules: no I/O, no model.

health_talk lists family words and names the person where it can. No list is ever complete ("ông già em", "anh hai toi", "Lan"),
so this module reads the other way round: what stands before "uống / dùng / xài" must be the writer, or nobody at all. Any word left
that is neither the writer nor an everyday filler makes the turn unclear, and the user is asked instead of being recorded for."""
import re
import unicodedata

from .validation import fold

_SELF = frozenset('toi minh em tui to tao chau con e m mk mik mih t'.split())
# Words that never name a person, compared without accents. A word of _PEOPLE written with its accents is a person all the same.
_FILLER = frozenset((
    'dang cung van hay moi vua da con co chi phai khong ko chua tu duoc cu thuong hien tai nay thi lai luon deu se bat dau tiep tuc quen lo lon nham can nen muon dinh'
    ' sang trua chieu toi dem khuya ngay hom qua kia tuan thang nam bua gio luc hoi truoc sau khi moi nao lan cach bay dao gan day lau roi tu den suot ca ngu day an com doi no bung xong thuc'
    ' vang da a o u um ok uh oke alo chao xin hi hello ad bot shop vay the nhe nha nhi luon that ra thuc hinh nhu chac nghe'
    ' va voi ma nhung nen vi do boi tai hoac hay kem cung'
    ' thuoc vien vi hop lieu loai cai nay do ay kia ten la don toa danh sach gom nhung cac may mot hai bon nam sau bay tam chin muoi nua vai them nhieu it mg mcg g ml'
    ' benh bi huyet ap cao thap tieu duong tim mach mo mau dau da day bao tu gut khop xuong gan than phoi hen suyen viem mui hong hong xoang di ung mat ngu lo au tram cam giap roi loan tien dinh nhip nguc lung'
    ' ho sot met nhuc cam cum non tao bon tieu chay ngua man chong mat buon benh nen cholesterol lipid mun da khoe ngua phong dieu tri chua kiem soat on dinh'
    ' ghi luu nho giup gium dum ho kiem tra xem bao noi ke khai nhap cap nhat vao cho biet hoi tra cuu muon nho'
    ' bac_si duoc_si vien phong kham trung tam y te tram bao dan chi dinh kham ke rieng hang bay gio hien gio moi luon nguyen dung su uong xai chinh ban_than than'
    ' mang thai bau bu nang cu thinh thoang doi khi hau nhu gan nhu chi rieng von dot thoi gian lien tiep co_le sap bo ngung dung nghi extra forte plus ve nha mua lay nhan duoc ra vo them lai qua mang den doi chieu bot pha siro com goi ong').split())
_PEOPLE = frozenset(('ông bà bác cô chú dì cậu mợ thím dượng anh chị thằng đứa nhóc nhỏ cu bạn người sếp thầy nội ngoại mẹ má bố ba cha tía bầm vợ chồng bé cụ trai gái già'
                     ' ổng bả ảnh cổ ẻm nó họ hắn cưng út rể dâu bồ gấu nhà').split())
# Without accents "co", "chi", "ma", "bo", "di", "cau", "cu", "ban" are mostly other words; these are not.
_PLAIN_PEOPLE = frozenset('ong bac anh dua nhoc sep thay vo chong me be nguoi gai trai gia cha thim muon_ ngoai re dau_ nha'.split())
_PLAIN_KIN = re.compile(r'\b(?:anh|chi|em|con|chau|co|chu|bac|di|cau|ong|ba|ban) (?:dau|re|ho|gai|trai|hai|ba|tu|nam|sau|bay|tam|chin|ut|ca|nuoi|noi|ngoai|gia|hang xom|cung (?:phong|lop|co quan))\b')
_BEFORE_SELF = frozenset('co chi chu di cau ba bo cha ma ong anh vo me be bac thim mo duong nha noi ngoai'.split())
_TAKES = r'(?:uống|dùng|xài|tiêm|chích|uong|xai|tiem|chich|dung)'
_CLAUSE = re.compile(r'[,;:.!?\n]+(?!\d)|(?<!\w)(?:nên|nhưng|còn|rồi|vì|do|tại|mà|nen|nhung|roi|vi)(?!\w)')  # Not "thì": "X thì ông chú uống" is one statement.
_CALLED = re.compile(r'(?<!\w)(?:(?:bác sĩ|bac si|bạn|ban|bot|em|cháu|chau|con|anh|chị|chi|cô|chú|bác|bac|cưng|ad|shop|admin|trợ lý|tiểu bạch|tieu bach|mọi người) (?:ơi|oi|à|ạ)|(?:chào|chao|hi|hello) (?:bác sĩ|bac si|bạn|ban|bot|em|cháu|anh|chị|cô|tiểu bạch|tieu bach)|bạn (?=(?:ghi|lưu|thêm|xem|kiểm|giúp|cho|tra|nhớ|nhập)(?!\w))|ban (?=(?:ghi|luu|them|xem|kiem|giup|cho|tra|nho|nhap)\b))')
_AMOUNT = re.compile(r'(?<!\w)(?:mỗi |ngày |moi |ngay )?(?:\d+(?:[.,/]\d+)?|một|hai|ba|bốn|năm|sáu|mot|bon|nam|sau|nửa|nua) ?(?:mg|mcg|g|ml|iu|viên|vien|lần|lan|bữa|bua|cữ|cu|ngày|ngay|tháng|thang|năm|nam|tuần|tuan|loại|loai|thuốc|thuoc|hôm|hom|thứ|thu|món|vỉ|hộp|ống|gói|liều)(?!\w)')
_BY_DOCTOR = re.compile(r'(?<!\w)(?:bác sĩ|bac si|bác sỹ|bs|dược sĩ|duoc si|bệnh viện|benh vien|người ta|họ(?= (?:kê|cho|bán))|phòng khám|nhà thuốc|nha thuoc|quầy thuốc)(?!\w)')
_FOR = re.compile(r'(?<!\w)(?:của|cua|cho|phần|giùm|gium|dùm|hộ)(?!\w) (?P<who>[^,;:.!?\n]+)')
_GIVEN_ME = re.compile(r'(?<!\w)(?:cho|kê|đưa|phát|bán|ke|dua|phat|ban|giùm|giúp|gium|giup) (?:tôi|mình|em|tui|cháu|toi|minh|chau)(?!\w) *$|(?<!\w)(?:cho|kê|đưa|phát|bán|ke|dua|phat|ban) (?:tôi|mình|em|tui|cháu|toi|minh|chau) (?:thuốc|thuoc|viên|vien|vỉ|hộp|loại|con)(?!\w)')
_MINE = re.compile(r'(?:chính |chinh |riêng |bản thân |ban than )*(?:tôi|mình|em|tui|tớ|cháu|con|toi|minh|chau|tao)(?!\w)(?! (?:trai|gái|rể|dâu|họ|út|ấy|nó|này|kia|bé|gai|re|dau|ay|no|tôi|toi|mình|minh|em|nhà|nha)(?!\w))|(?:bản thân|ban than)(?!\w)')


def _person(words, accented):
    """A word that names somebody, in a phrase whose words are not all known."""
    return any(w in _PEOPLE if accented else w in _PLAIN_PEOPLE for w in words)


def _stranger(phrase, accented):
    """The words before the verb hold something besides the writer and fillers."""
    words = phrase.split()
    if accented and any(w in _PEOPLE and not (w == 'nhà' and i + 1 < len(words) and words[i + 1] in {'thuốc', 'máy'}) for i, w in enumerate(words)):
        return True
    if accented and 'lan' in words or not accented and _PLAIN_KIN.search(phrase):
        return True
    plain = [fold(w).lower() for w in words]
    if not accented and any(a in _BEFORE_SELF and b in _SELF for a, b in zip(plain, plain[1:]) if (a, b) != ('co', 'con')):
        return True
    return any(w not in _FILLER and w not in _SELF and not any(c.isdigit() for c in w) for w in plain) or not accented and _person(plain, False)


def unclear(text, names):
    """The names of ``names`` that the text does not clearly say the writer takes."""
    value = ' '.join(unicodedata.normalize('NFC', text).lower().split())
    accented = bool(re.search(r'[à-ỹđ]', value))
    spots = {}
    for i, name in enumerate(sorted(names, key=len, reverse=True)):
        if name and name.lower() in value:
            value, spots[f'xq{i}q'] = value.replace(name.lower(), f' xq{i}q '), name
    value = _BY_DOCTOR.sub(' ', _CALLED.sub(' ', value))
    value = _AMOUNT.sub(' ', value)
    value = re.sub(r'(?<!\w)(?:viên nén|viên nang|viên sủi|vien nen|vien nang|bao phim|dạng viên|(?:(?:bột|bot|cốm|com) pha )?(?:hỗn dịch|dung dịch|hon dich|dung dich)(?: uống| uong)?|đường uống|duong uong|có lẽ|co le|chung)(?!\w)', ' ', value)
    found, earlier = [], False
    for clause in filter(str.strip, _CLAUSE.split(value)):
        clause = f' {" ".join(re.sub(r"[^\w ]", " ", clause).split())} '
        held = re.findall(r'xq\d+q', clause)
        words = clause.split()
        at = next((n for n, w in enumerate(words) if re.fullmatch(_TAKES, w) and not (n and words[n - 1] in {'tác', 'tac', 'công', 'cong', 'nội'})), None)
        strange = False
        if at is not None:
            before = ' '.join(words[:at])
            before = re.split(r'xq\d+q', before)[-1]
            whole = before.split()
            before = re.split(r'(?<!\w)(?:cho|để|de|bảo|dặn|nhắc|khuyên|kêu|bắt|bao|dan|nhac|khuyen)(?!\w)', before)[-1].strip()
            if not before and whole and _person(whole if accented else [fold(w) for w in whole], accented):
                before = ' '.join(whole)  # "Đứa cháu vừa được cho uống X".
            given = _GIVEN_ME.search(re.split(r'xq\d+q', clause)[0]) if held else None
            strange = not given and _stranger(before, accented)  # "Bệnh viện cho tôi X về uống".
            empty = not strange and not any(fold(w) in _SELF and (not accented or w not in {'tối', 'tới', 'còn'}) for w in before.split())
        else:
            before = re.split(r'xq\d+q', clause)[0]
            strange = bool(held) and not _GIVEN_ME.search(before) and _person(before.split() if accented else fold(before).split(), accented)
            empty = not strange and not re.search(r'(?<!\w)(?:tôi|mình|em|tui|toi|minh)(?!\w)', clause)
        for match in _FOR.finditer(clause):
            who = re.split(r'xq\d+q|(?<!\w)(?:uống|dùng|xài|uong|xai)(?!\w)', match['who'])[0].split()[:4]
            if who and not _MINE.match(' '.join(who)) and _person(who if accented else [fold(w) for w in who], accented) and held:
                strange, empty = True, False
        if held and (strange or empty and earlier):
            found += [spots[h] for h in held]
        ill = re.search(r'^(.*?)(?<!\w)(?:bị|mắc|bi|mac)(?!\w)', clause) if at is None and not held else None
        if strange or ill and _stranger(ill[1].strip(), accented) or not held and at is None and _person(words if accented else [fold(w) for w in words], accented) and not re.search(r'(?<!\w)(?:tôi|mình|toi|minh) (?:bị|đang|có|thấy|bi|dang|co|thay)(?!\w)', clause):
            earlier = True
        elif not empty:
            earlier = False
    return [n for n in names if n in found]
