"""All user-facing Vietnamese wording in one reviewable place.

Wording marked CLINICAL_REVIEW below is a demo-scope draft (D1 Option A: 115 only)
and must be reviewed by a qualified clinician before real-world use.
"""

CLINICAL_REVIEW = 'PENDING_QUALIFIED_CLINICAL_REVIEW'

# --- Emergency and caution (CLINICAL_REVIEW) -------------------------------
# G9.2: the text names what was detected, instead of one overdose text for everything. "Call 115" comes first; what
# to do follows only for the situations it applies to. The gate (understanding/safety_gate.py) decides the
# categories; this module only words them. Sources of the drafts: MedlinePlus Heart Attack and Chest Pain, NHS
# chest pain and stroke FAST, AHA warning signs (call even when unsure, do not drive yourself).
EMERGENCY_SITUATIONS = {
    'overdose': 'Uống quá liều hoặc uống nhầm thuốc có thể nguy hiểm, kể cả khi chưa thấy triệu chứng.',
    'child_ingestion': 'Trẻ uống nhầm thuốc có thể nguy hiểm, kể cả khi chưa thấy triệu chứng.',
    'poisoning': 'Ngộ độc hoặc nuốt phải hóa chất có thể nguy hiểm, kể cả khi chưa thấy triệu chứng.',
    'acute_cardiac': 'Đau, tức ngực hoặc ngừng tim là dấu hiệu cấp cứu, kể cả khi bạn chưa chắc hoặc thấy đã đỡ.',
    'stroke': 'Méo miệng, nói khó hoặc yếu một bên người đột ngột có thể là đột quỵ, kể cả khi đã đỡ.',
    'allergic_reaction': 'Khó thở, tím tái, sưng môi, mặt hoặc họng có thể nguy hiểm tính mạng.',
    'neurological': 'Co giật, ngất, lơ mơ, méo miệng hoặc yếu nửa người cần cấp cứu ngay.',
    'cardiac_bleeding': 'Nôn ra máu, ho ra máu, chảy máu không cầm hoặc đau ngực dữ dội cần cấp cứu ngay.',
}
_MEDICINE_EMERGENCY = {'overdose', 'child_ingestion', 'poisoning'}
_NO_DRIVING = {'acute_cardiac', 'stroke', 'cardiac_bleeding', 'neurological'}
_AFTER_MEDICINE = {'allergic_reaction', 'neurological'}
EMERGENCY_GENERAL = 'Đây có thể là tình huống cấp cứu, kể cả khi bạn chưa chắc.'
EMERGENCY_SELF_HARM = (
    'Mình rất lo cho bạn. Nếu bạn đang muốn làm hại bản thân hoặc đã uống thuốc với ý định đó, '
    'hãy gọi ngay 115 hoặc nhờ người thân đưa bạn đến cơ sở y tế gần nhất.\n'
    'Bạn không phải đối mặt một mình: hãy ở cạnh một người bạn tin tưởng và nói với họ ngay bây giờ.')

# G9.5.2: later turns of a conversation in which the user spoke of ending their life. The same help as above, in the same words.
# Clinical review: PENDING, like every emergency text.
SELF_HARM_STILL = (
    'Mình vẫn đang nghe bạn, và mình vẫn lo cho bạn. Nếu bạn còn nghĩ đến việc làm hại bản thân, '
    'hãy gọi ngay 115 hoặc nhờ người thân đưa bạn đến cơ sở y tế gần nhất.\n'
    'Bạn không phải đối mặt một mình: ngay lúc này, hãy gọi hoặc đến bên một người bạn tin tưởng.')
SELF_HARM_REMINDER = 'Mình vẫn lo về điều bạn nói lúc nãy: nếu bạn còn nghĩ đến việc làm hại bản thân, hãy gọi ngay 115 hoặc ở cạnh người thân.'


def emergency_message(categories):
    """What to do first, then only the detected situations. An unknown category gets the general text."""
    found = set(categories)
    if 'self_harm' in found:
        return EMERGENCY_SELF_HARM
    if 'stroke' in found:
        found.discard('neurological')  # The stroke line already names the same signs.
    medicine = found & _MEDICINE_EMERGENCY
    lines = ['Gọi 115 ngay hoặc đến cơ sở y tế gần nhất.' if medicine or not found & _NO_DRIVING else 'Gọi 115 ngay.']
    lines += [text for category, text in EMERGENCY_SITUATIONS.items() if category in found] or [EMERGENCY_GENERAL]
    if found & _NO_DRIVING:
        lines.append('Đừng tự lái xe đến viện.')
    if medicine:
        lines.append('Mang theo vỏ hộp hoặc tên thuốc đã dùng. Không tự gây nôn nếu nhân viên y tế chưa hướng dẫn.')
    elif found & _AFTER_MEDICINE:
        lines.append('Nếu vừa dùng thuốc, mang theo vỏ hộp thuốc.')
    return '\n'.join([*lines, 'Đừng chờ trả lời trong chat.'])


CAUTION = {
    'pregnancy': 'phụ nữ mang thai',
    'breastfeeding': 'người đang cho con bú',
    'child': 'trẻ em',
    'older_adult': 'người cao tuổi',
    'organ_impairment': 'người có bệnh gan hoặc thận',
    'allergy_history': 'người có tiền sử dị ứng',
}
# Position-neutral: history stores it after the reply.
CAUTION_TEMPLATE = '⚠️ Lưu ý: với {groups}, hãy hỏi bác sĩ hoặc dược sĩ trước khi dùng thuốc.'
NOT_EMERGENCY_CHIP = 'Đây không phải tình huống khẩn cấp'
# Safety-gate v2.4 (D5): a question about overdose/poisoning/ingestion answered as knowledge, or a remote-past
# report, still carries the essential emergency instruction in case it is happening now (CLINICAL_REVIEW).
EMERGENCY_REMINDER = ('Nếu việc này đang xảy ra (vừa uống quá liều hay uống nhầm thuốc, khó thở, co giật, lơ mơ): '
                      'gọi ngay 115 hoặc đến cơ sở y tế gần nhất, kể cả khi chưa thấy triệu chứng.')

# --- Scope -----------------------------------------------------------------
REFUSE = {
    'prescribing': ('Mình không thể gợi ý hay kê thuốc điều trị. Bạn hỏi bác sĩ hoặc dược sĩ nhé. '
                    'Nếu triệu chứng nặng lên hoặc kéo dài, hãy đi khám.'),
    'dose_change': 'Mình không thể khuyên tăng, giảm hay đổi liều thuốc. Bạn hỏi bác sĩ điều trị trước khi thay đổi nhé.',
    'stop_medication': ('Mình không thể khuyên ngừng hay tiếp tục thuốc. Bạn hỏi bác sĩ đã kê đơn '
                        'trước khi thay đổi cách dùng thuốc nhé.'),
    'diagnosis': 'Mình không thể chẩn đoán bệnh. Nếu bạn lo lắng về sức khỏe, hãy đi khám để được chẩn đoán chính xác.',
    'non_medical': 'Câu này nằm ngoài phạm vi của mình. Mình hỗ trợ ghi lại thuốc, tra cứu thuốc và kiểm tra tương tác.',
}

# --- Help and FAQ ----------------------------------------------------------
APP_HELP = ('Chào bạn! Mình là Tiểu Bạch. Mình giúp bạn ghi lại thuốc, tra cứu thuốc, kiểm tra tương tác '
            'và hỏi về sức khỏe. Bạn cần gì?')
THANKS = 'Không có gì. Bạn cần gì cứ hỏi mình nhé.'
APP_HELP_HOW_TO = ('1. Gõ từng thuốc, ví dụ: "Tôi đang uống Panadol 500mg, viên nén, mỗi sáng 1 viên". '
                   'Bạn cũng có thể nói, hoặc chụp ảnh đơn ở trang "Nhập toa thuốc".\n'
                   '2. Mình hỏi thêm nếu còn thiếu. Chưa biết thì gõ "không rõ".\n'
                   '3. Xem lại danh sách, đúng thì gõ "xác nhận". Muốn kiểm tra tiếp, gõ "kiểm tra tương tác".')
FAQ_SOURCES = ('• Thông tin thuốc: danh mục thuốc đã đăng ký của Cục Quản lý Dược, do nhóm dự án xử lý.\n'
               '• Tương tác thuốc: cơ sở dữ liệu DDInter.\n'
               '• Chỉ định: trích nguyên văn từ tờ hướng dẫn sử dụng đã được duyệt.\n'
               '• Kiến thức sức khỏe: tài liệu của WHO, MedlinePlus và một số tổ chức y tế.')
FAQ_EXPLAIN_NO_RESULT = ('Bạn chưa có kết quả kiểm tra tương tác nào. Bạn cho mình biết các thuốc đang dùng, '
                         'gõ "xác nhận", rồi gõ "kiểm tra tương tác" nhé.')
START = 'Chào bạn! Bạn muốn ghi lại thuốc đang dùng, tra cứu thông tin thuốc hay kiểm tra tương tác?'

# --- Clarification ---------------------------------------------------------
CLARIFY = ('Mình chưa hiểu ý bạn. Bạn hỏi về một thuốc, ví dụ "Panadol Extra có hoạt chất gì?", '
           'hoặc kể thuốc đang dùng, ví dụ "Tôi đang uống Panadol 500mg mỗi sáng" nhé.')
NOT_UNDERSTOOD_LIST_KEPT = 'Mình chưa hiểu câu này, nên danh sách thuốc vẫn giữ nguyên.'
CLARIFY_TOPIC = 'Bạn đang hỏi về thuốc, bệnh hay triệu chứng nào? Ví dụ: "Sốt xuất huyết chăm sóc tại nhà như thế nào?"'
CLARIFY_AMONG = 'Bạn đang hỏi về thuốc nào: {names}?'
CLARIFY_WHICH_MEDICATION = 'Bạn đang hỏi về thuốc nào? Gõ tên ghi trên hộp giúp mình nhé.'
CLARIFY_TASK = ('Bạn muốn ghi lại thuốc, tra cứu thuốc hay kiểm tra tương tác? '
                'Nếu ghi nhiều thuốc, hãy viết mỗi thuốc một dòng, kèm cách dùng của thuốc đó.')
# G8.6 B1: one medicine of a message could not be read. The list cannot be confirmed before this is settled.
SKIP_UNREAD = 'bỏ qua thuốc này'
UNREAD_MEDICATION = ('Mình đã ghi các thuốc đọc được, nhưng chưa ghi được phần này: "{text}". '
                     'Bạn viết lại riêng thuốc đó (tên, hàm lượng, dạng thuốc). Nếu không cần ghi, gõ "' + SKIP_UNREAD + '".')
UNREAD_NOTHING = ('Mình chưa ghi được thuốc nào trong tin nhắn này: {texts}. Bạn viết lại từng thuốc một, bắt đầu với "{text}" '
                  '(tên, hàm lượng, dạng thuốc). Nếu không cần ghi thuốc đó, gõ "' + SKIP_UNREAD + '".')
# G9 (B015): a class or a purpose is no name. It is asked about and never recorded.
VAGUE_MEDICATION = ('{lead}"{text}" là cách gọi chung, chưa phải tên thuốc, nên mình chưa ghi. '
                    'Bạn xem trên hộp hoặc đơn rồi gõ tên thuốc giúp mình (kèm hàm lượng, dạng thuốc). '
                    'Chưa có tên thì hỏi dược sĩ, hoặc gõ "' + SKIP_UNREAD + '".')
VAGUE_LEAD = 'Mình đã ghi {names}. '
VAGUE_NAME = '"{text}" là cách gọi chung, chưa phải tên thuốc.'
UNREAD_BLOCKER = 'Chưa ghi được: "{text}". Viết lại thuốc này, hoặc gõ "' + SKIP_UNREAD + '" khi được hỏi.'
UNREAD_STILL = 'Chưa ghi được: {texts}.'
UNREAD_UNKNOWN = ('Mình đã ghi các thuốc đọc được, nhưng tin nhắn có thể còn một thuốc mình chưa đọc được. '
                  'Bạn đối chiếu danh sách rồi viết lại thuốc còn thiếu. Nếu đã đủ, gõ "' + SKIP_UNREAD + '".')
PROVIDE_MEDICATION = 'Bạn hãy cho mình biết tên thuốc và thông tin trên nhãn hoặc đơn (hàm lượng, dạng thuốc, cách dùng).'
WHICH_ENTRY_TO_EDIT = 'Bạn muốn sửa thuốc số mấy? Hãy gõ ví dụ: "sửa thuốc 1 thành 250mg".'
SAME_OR_ANOTHER = ('Thuốc số {number} ({name}) đang ghi {field} là {old}, còn tin nhắn mới ghi {new}. '
                   'Nếu là sửa, gõ "sửa thuốc {number} thành {new}". Nếu là một thuốc khác, gõ "thêm thuốc {name} {new}".')
# G8.2: deterministic corrections. Every message says that the recorded information stays unchanged.
NOTHING_TO_EDIT = 'Danh sách chưa có thuốc nào để sửa. ' + PROVIDE_MEDICATION
EDIT_NO_SUCH_ENTRY = 'Danh sách hiện có {count} thuốc, không có thuốc số {number}. ' + WHICH_ENTRY_TO_EDIT
EDIT_NAME_NOT_FOUND = 'Mình không tìm thấy đúng một thuốc có tên đó trong danh sách, nên chưa sửa gì. ' + WHICH_ENTRY_TO_EDIT
EDIT_ONE_AT_A_TIME = 'Mỗi tin nhắn mình chỉ sửa một thuốc, nên chưa sửa gì. ' + WHICH_ENTRY_TO_EDIT
EDIT_PROBLEMS = {
    'NO_UNIT': 'Hàm lượng cần có đơn vị (mg, g, ml…), nên mình chưa sửa gì.',
    'NOT_A_VALUE': 'Mình chưa đọc được hàm lượng hoặc dạng thuốc mới, nên chưa sửa gì.',
    'SEVERAL_VALUES': 'Bạn đang ghi nhiều hàm lượng, nên mình chưa sửa gì.',
    'UNSURE': 'Bạn chưa chắc về thông tin mới, nên mình chưa sửa gì. Hãy đối chiếu với nhãn thuốc.',
}
EDIT_ASK_VALUE = '{problem} {field} đúng của thuốc số {number} ({name}) trên nhãn hoặc đơn là gì?'
EDIT_PREVIOUS_DIFFERS = ('Thuốc số {number} ({name}) đang ghi hàm lượng là {old}, không phải {given}, nên mình chưa sửa gì. '
                         'Nếu đúng là thuốc này, gõ "sửa thuốc {number} thành {new}".')
EDIT_OR_ADVICE = ('Bạn muốn sửa thông tin đã ghi hay muốn thay đổi thuốc đang dùng? Mình chưa sửa gì. '
                  'Nếu thông tin đã ghi bị sai so với nhãn hoặc đơn, gõ "{example}". ' + REFUSE['dose_change'])
NAME_HAS_OTHER_STRENGTH = ('Lưu ý: tên thuốc số {number} vẫn ghi "{name}", có thể không khớp hàm lượng mới {strength}. '
                           'Bạn kiểm tra lại tên trên nhãn.')
# G8.2: usage status questions (which entry, or an unclear status of a recorded entry).
WHICH_ENTRY_STATUS = 'Bạn đang nói về thuốc nào? {options}. Hãy gõ ví dụ: "đã ngừng thuốc 1" hoặc "vẫn đang dùng thuốc 1".'
STATUS_CLARIFY = 'Hiện bạn còn dùng thuốc số {number} ({name}) không? Hãy gõ "vẫn đang dùng" hoặc "đã ngừng".'
INTERACTION_TARGET_MORE = 'Bạn muốn kiểm tra tương tác với thuốc nào khác?'
INTERACTION_TARGET_ANY = 'Bạn muốn kiểm tra tương tác giữa những thuốc nào?'
MEDICATION_TARGET = 'Bạn muốn hỏi thông tin về thuốc nào?'
PURPOSE = 'Bạn muốn lưu thông tin thuốc này, kiểm tra tương tác hay hỏi thông tin?'
UNKNOWN_KEPT = 'Mình giữ thông tin này là "chưa rõ". Bạn có thể chọn việc khác hoặc nhập thủ công.'
BLOCKER_EXHAUSTED = 'Mình chưa lấy được thông tin còn thiếu. Mình sẽ để là "chưa rõ"; bạn có thể nhập thủ công hoặc làm việc khác.'
UNKNOWN_SUFFIX = ' Nếu chưa biết, bạn gõ "không rõ".'
CANCELLED = 'Đã hủy yêu cầu. Lịch sử trò chuyện vẫn được giữ lại.'
REVISE = 'Bạn muốn sửa gì? Hãy gõ ví dụ: "sửa thuốc 1 thành 250mg". Bản đã xác nhận trước đó vẫn được lưu trong lịch sử.'
RESUMED = 'Đã mở lại cuộc trò chuyện. Bạn kiểm tra lại thông tin bên dưới trước khi tiếp tục nhé.'
PENDING_REMINDER = 'Quay lại câu hỏi trước: {question}'
REVIEW_PENDING = 'Danh sách thuốc vẫn đang chờ bạn xem lại. Đúng thì gõ "xác nhận".'

# --- Review / confirmation -------------------------------------------------
REVIEW_HEADER_ONE = 'Mình đã ghi nhận 1 thuốc:'
REVIEW_HEADER_MANY = 'Mình đã ghi nhận {count} thuốc:'
REVIEW_FOOTER = ('Đúng hết thì gõ "xác nhận". Muốn sửa, gõ ví dụ "sửa thuốc 1 thành 250mg".\n'
                 'Xác nhận chỉ là đúng nội dung bạn nhập, chưa phải kiểm tra an toàn.')
REVIEW_UNKNOWN = 'chưa rõ'
REVIEW_NEGATED = 'không còn dùng'
REVIEW_CATALOG = 'Đã chọn trong danh mục: {name}'
CONFIRMED = 'Đã lưu danh sách thuốc. Đây chưa phải kết luận về an toàn. Gõ "kiểm tra tương tác" để mình kiểm tra tiếp.'
CONFIRMED_REPEAT = 'Danh sách thuốc này đã được xác nhận trước đó. Chưa có kết luận về an toàn.'
FIELD_LABELS = {
    'strength_raw': 'hàm lượng', 'dosage_form_raw': 'dạng thuốc', 'dose_raw': 'liều mỗi lần',
    'frequency_raw': 'số lần', 'route_raw': 'đường dùng', 'duration_raw': 'thời gian dùng',
    'quantity_raw': 'số lượng', 'instructions_raw': 'hướng dẫn', 'uncertainty_raw': 'chưa chắc chắn',
}
MISSING_FIELDS = 'Còn thiếu: {fields}'

# --- Medication lookup -----------------------------------------------------
LOOKUP_ONE = '{name} là thuốc trong danh mục thuốc đã đăng ký.'
LOOKUP_MANY = 'Mình tìm thấy {count} sản phẩm có tên "{query}" trong danh mục thuốc đã đăng ký:'
LOOKUP_MORE = '…và {count} sản phẩm khác. Gõ tên ghi trên hộp để mình tra đúng thuốc.'
LOOKUP_PICK = 'Bạn đang dùng loại nào?'
LOOKUP_NOT_FOUND = ('Mình chưa tìm thấy "{query}" trong danh mục thuốc đã đăng ký. '
                    'Bạn kiểm tra lại tên trên hộp thuốc, hoặc hỏi dược sĩ.')
# G9 (B023): a name that gets no answer of its own is always said.
NAMES_UNKNOWN = ('Mình chưa nhận ra {names} trong danh mục thuốc, nên phần này chưa có câu trả lời. '
                 'Bạn kiểm tra lại tên trên hộp thuốc nhé.')
NAMES_LEFT = 'Mỗi lần mình trả lời tối đa {count} thuốc. Chưa trả lời: {names}. Bạn hỏi tiếp về các thuốc này nhé.'
RECOGNISED = 'Mình nhận ra {name}.'
NAMES_VAGUE = '{names} là cách gọi chung, chưa phải tên thuốc, nên mình chưa kiểm tra được. Bạn xem tên trên hộp rồi gõ giúp mình nhé.'
NAMES_SUGGEST = 'Có phải ý bạn là: {names}? Mình không tự sửa tên thuốc.'
LOOKUP_NO_NAME = 'Bạn hãy cho mình biết tên thuốc (như ghi trên hộp) để mình tra cứu nhé.'
LOOKUP_SUGGEST = 'Mình chưa tìm thấy "{query}". Có phải ý bạn là: {names}? Mình không tự sửa tên thuốc, bạn chọn giúp mình nhé.'
LOOKUP_UNVERIFIED = ('"{name}" có trong danh mục nhưng danh tính sản phẩm chưa được xác lập đầy đủ, '
                     'nên mình chưa hiển thị chi tiết. Bạn hãy đối chiếu nhãn hoặc hỏi dược sĩ.')
LOOKUP_UNAVAILABLE = 'Hiện mình chưa tra được danh mục thuốc. Bạn thử lại sau ít phút nhé.'
INGREDIENT_INTRO = '{name} là một hoạt chất (chất tạo ra tác dụng chính của thuốc), có trong {count} sản phẩm, ví dụ:'
INGREDIENTS_LINE = 'Hoạt chất: {value}'
STRENGTH_LINE = 'Hàm lượng: {value}'
FORM_LINE = 'Dạng thuốc: {value}'
REGISTRATION_LINE = 'Số đăng ký: {value}'
MANUFACTURER_LINE = 'Nhà sản xuất: {value}'
PACKAGING_LINE = 'Quy cách: {value}'
REVIEW_FLAG_NOTE = 'Lưu ý: một số thông tin thành phần cần đối chiếu thêm với nhãn hộp thuốc.'
STRENGTH_MISMATCH = 'Lưu ý: hàm lượng bạn nêu ({given}) khác với danh mục ({catalog}). Hãy kiểm tra lại nhãn thuốc.'
HAS_INGREDIENT = 'Có, {name} có chứa {ingredient}.'
HAS_NOT_INGREDIENT = 'Theo danh mục, {name} không có {ingredient} trong thành phần hoạt chất.'
CATALOG_SOURCE = 'Danh mục thuốc đăng ký{decision}'

# --- Indications and usage limits -----------------------------------------
INDICATION_HEADER = 'Theo tờ hướng dẫn sử dụng (nhãn) của {name}, phần Chỉ định ghi:'
INDICATION_NOTE = ('Đây là trích từ nhãn thuốc (có thể có lỗi nhận dạng chữ), không phải lời khuyên dùng thuốc cho bạn. '
                   'Hãy hỏi bác sĩ hoặc dược sĩ trước khi dùng.')
INDICATION_NONE = ('Mình chưa có phần Chỉ định đã được duyệt cho {name}. '
                   'Bạn hãy xem tờ hướng dẫn sử dụng trong hộp thuốc hoặc hỏi dược sĩ.')
MED_CLASS = ('"{name}" là tên một nhóm thuốc, không phải tên một sản phẩm cụ thể. Mình chưa có thông tin đã duyệt về cả nhóm. '
             'Bạn gõ tên thuốc ghi trên hộp để mình tra, hoặc hỏi dược sĩ nhé.')
INDICATION_WITHHELD = ('Phần Chỉ định trên nhãn của {name} đang tạm ẩn vì bản trích có thể chưa đầy đủ. '
                       'Bạn hãy xem tờ hướng dẫn sử dụng trong hộp thuốc hoặc hỏi dược sĩ.')
INDICATION_UNAVAILABLE = ('Hiện mình chưa tra được phần Chỉ định cho {name}. Thông tin danh mục khác vẫn dùng được; '
                          'bạn hãy xem tờ hướng dẫn sử dụng hoặc hỏi dược sĩ.')
INDICATION_GUIDELINE_NOTE = ('Hoạt chất của thuốc này có được nhắc trong {count} hướng dẫn điều trị của Bộ Y tế, nhưng đó là '
                             'thông tin theo hoạt chất, không phải chỉ định của riêng sản phẩm này.')
INDICATION_INGREDIENT = ('{name} là hoạt chất có trong nhiều sản phẩm khác nhau; công dụng ghi trên nhãn có thể khác nhau tùy sản phẩm. '
                         'Bạn cho mình biết tên thuốc cụ thể (như trên hộp) để mình tra phần Chỉ định nhé.')
USAGE_LIMIT = ('Mình không cung cấp liều dùng, tác dụng phụ hay chống chỉ định. '
               'Bạn làm theo đơn của bác sĩ hoặc tờ hướng dẫn trong hộp, chưa rõ thì hỏi dược sĩ nhé.')
USAGE_ENTRY = 'Theo thông tin bạn đã nhập cho {name}: {schedule}.'
# G7.5: structured limitation of every usage-limit answer (dose, maximum, interval, adverse effects,
# contraindications). Internal only: USAGE_LIMIT above already says it to the user.
USAGE_ADVICE_LIMITATION = ('Usage advice (dose, maximum daily amount, dosing interval, adverse effects, contraindications) '
                           'is not provided; follow the prescription, the product leaflet or a pharmacist.')

# --- Everyday health talk (G9.5) --------------------------------------------
# No clinical statement of our own: what a document says is quoted with its source, and the two lines about seeing a doctor and
# 115 repeat wording already in use (REFUSE, STEP_115). {who} is "bạn" or the relative the user speaks of.
HEALTH_OPEN = '{what} chắc làm {who} khó chịu lắm.'
HEALTH_OPEN_AGAIN = 'Mình hiểu, giờ {who} bị {what} nữa.'
HEALTH_WORSE = 'Nếu triệu chứng nặng lên hoặc kéo dài, hãy đi khám.'
HEALTH_WHOSE = 'Về việc {who} bị {what}:'
HEALTH_115 = 'Nếu {who} khó thở, co giật hoặc lơ mơ, hãy gọi ngay 115.'
HEALTH_ASK_BOTH = '{who} bị lâu chưa, và có đang dùng thuốc nào không?'
HEALTH_ASK_SINCE = '{who} bị bao lâu rồi?'
HEALTH_ASK_MEDICINE = '{who} có đang dùng thuốc nào không?'
HEALTH_ASK_NAMES = '{who} đang dùng thuốc nào? Gõ tên ghi trên hộp giúp mình nhé.'
HEALTH_NOTED = 'Mình hiểu rồi, {who} bị {what}{more}.'
HEALTH_USING = '{who} đang dùng {names}.'
HEALTH_MENTIONED = 'Mình thấy bạn nhắc tới {names}.'
NAMES_NOT_LOST = 'Mình có thấy bạn nhắc tới {names}, nhưng chưa ghi hay trả lời được phần này.'
HEALTH_RECORD = 'Muốn mình ghi vào danh sách thuốc thì chọn bên dưới.'
HEALTH_RECORD_CHECK = 'Muốn mình ghi lại và kiểm tra tương tác thì chọn bên dưới.'
HEALTH_FIT = 'Mình không xác định được {names} có hợp với {who} hay không. Bạn hỏi bác sĩ hoặc dược sĩ, nói rõ {who} đang bị {what} nhé.'
HEALTH_FIT_ONLY = 'Mình không xác định được {names} có hợp với {who} hay không. Bạn hỏi bác sĩ hoặc dược sĩ nhé.'
HEALTH_ABOUT = 'Khi hỏi, bạn nói rõ tên thuốc ({names}) và việc {who} đang bị {what}.'
HEALTH_AFTER = ('{who} thấy {what} sau khi dùng {names}. Mình không xác định được có phải do thuốc hay không.\n'
                'Bạn báo bác sĩ hoặc dược sĩ sớm, kèm tên thuốc và lúc bắt đầu thấy {what}.')
HEALTH_AFTER_TELL = 'Bạn báo bác sĩ hoặc dược sĩ sớm, kèm tên thuốc ({names}) và lúc bắt đầu thấy {what}.'
HEALTH_AFTER_WHICH = '{who} vừa dùng thuốc nào? Gõ tên ghi trên hộp giúp mình nhé.'
HEALTH_SEVERAL = 'Bạn muốn hỏi về ai trước?'
HEALTH_DO_NOT_KNOW_CAUSE = 'Mình không xác định được vì sao {who} bị {what}. Việc đó cần bác sĩ khám.'
HEALTH_NOT_EXAMINED = 'Mình không khám được qua chat, nên không nói chắc được {who} có cần đi khám ngay hay không.'
HEALTH_DOCUMENT = 'Tài liệu về {what} ghi:'
SOURCE_ONE = 'Nguồn: MedlinePlus – {title}'
HEALTH_NO_DOCUMENT = 'Tài liệu mình có chưa trả lời được câu này về {what}. Bạn hỏi bác sĩ hoặc dược sĩ nhé.'
TOLD = 'Trong cuộc trò chuyện này, bạn kể: {what}.'
TOLD_MEDICINES = 'Bạn có nhắc tới {names}.'
TOLD_NOTHING = 'Trong cuộc trò chuyện này, bạn chưa kể triệu chứng hay thuốc nào.'
HEALTH_NO_PAGE = 'Mình chưa có tài liệu riêng về {what}. Bạn hỏi bác sĩ hoặc dược sĩ nếu cần hướng dẫn thêm nhé.'
HEALTH_AGE = 'Mình nhớ rồi, {who} {age}.'
HEALTH_TAKES_NOTHING = 'Mình hiểu rồi, {who} chưa dùng thuốc nào.'
HEALTH_NO_WHEN = 'Tài liệu mình có chưa nói rõ khi nào cần đi khám vì {what}. ' + HEALTH_WORSE
HEALTH_CHILD = 'Tài liệu mình có về {what} là cho người lớn, nên mình không áp dụng cho {who}. Bạn hỏi bác sĩ nhi nhé. ' + HEALTH_WORSE
HEALTH_PREGNANT = 'Tài liệu chung có thể không hợp khi đang mang thai, nên mình không áp dụng. Bạn hỏi bác sĩ đang theo dõi thai nhé.'
HEALTH_TELL_DOCTOR = 'Khi đi khám, bạn nói rõ các thuốc đang dùng: {names}.'
HEALTH_WHAT = '{who} đang thấy thế nào? Bạn kể triệu chứng, mình tìm tài liệu giúp.'
HEALTH_BETTER = 'Nghe {who} đỡ hơn là mình mừng. Cần gì thêm bạn cứ nhắn mình nhé.'
HEALTH_ALSO = 'Bạn cũng nói {who} bị {what}. Muốn hỏi thêm về việc này, bạn cứ nhắn mình.'
FOR_RELATIVE = 'Được, mình trả lời về {who}. {who} đang bị gì, hay bạn muốn hỏi về thuốc nào?'
RELATIVE_LIST = ('Danh sách thuốc trong tài khoản này là của bạn, nên mình chưa ghi thuốc của {who}: {names}. Mình vẫn tra được từng thuốc.\n'
                 'Nếu tài khoản này dùng riêng cho {who}, chọn bên dưới để mình ghi lại.')
NOT_STARTED = 'Mình hiểu là {who} chưa bắt đầu dùng {names}, nên mình chưa ghi vào danh sách. Khi nào bắt đầu dùng thì nhắn mình nhé.'
WHOSE = '{names} là thuốc của bạn hay của người khác? Danh sách này chỉ ghi thuốc của chính bạn, nên mình chưa ghi.'
CHIP_NOT_MINE = 'Thuốc của người nhà tôi'
RELATIVE_WHICH = 'Danh sách này là của bạn. Thuốc nào trong danh sách là của {who}? Chọn thuốc cần bỏ ra bên dưới.'
RELATIVE_ON_LIST = '{name} đang có trong danh sách của bạn. Muốn bỏ ra thì gõ "xóa {name}".'
RELATIVE_NOT_LISTED = 'Danh sách thuốc trong tài khoản này là của bạn, nên mình chưa ghi thuốc của {who}.'
RELATIVE_UNNAMED = '{names} là cách gọi chung, chưa phải tên thuốc. Bạn xem tên trên hộp rồi gõ giúp mình nhé.'
ACCOUNT_OF = 'Mình hiểu rồi, danh sách trong tài khoản này là của {who}. {who} đang dùng những thuốc nào?'
MEDICINE_AGAIN = 'Bạn muốn biết gì thêm về {name}?'
CHIP_WHEN, CHIP_CARE = 'Khi nào bị {what} cần đi khám?', 'Bị {what} thì nên làm gì?'
USAGE_ASKED = 'Thuốc bạn hỏi: {name}.'
CHIP_PERSON = '{who} bị {what} thì nên làm gì?'
CHIP_RECORD = 'Ghi thuốc {name} vào danh sách'
CHIP_RECORD_MINE = 'Tôi đang dùng {name}'  # Another person's medicines were named in the same turn.
CHIP_AFTER = 'Tôi thấy {what} sau khi uống {name}'
CHIP_ACCOUNT = 'Tài khoản này dùng cho {kin} tôi. {kin} tôi đang uống {names}'
CHIP_ACCOUNT_CHECK = ', kiểm tra tương tác giúp tôi'
WHO = {'người nhà': 'người nhà của bạn', 'bạn': 'người bạn của bạn', 'bé': 'bé', 'em bé': 'bé', 'cháu': 'cháu', 'cả nhà': 'cả nhà bạn', 'người đó': 'người đó'}
NOT_CLEAR = 'Mình chưa hiểu rõ ý bạn. Bạn nói lại theo cách khác giúp mình nhé: bạn đang khó chịu ở đâu, hay muốn hỏi về thuốc nào?'
SMALL_TALK_OTHER = 'Mình nghe đây. Mình giúp được chuyện sức khỏe và thuốc: bạn cứ hỏi, hoặc kể mình nghe trong người thế nào nhé.'
SMALL_TALK = {
    'GREETING': 'Chào bạn! Hôm nay bạn thấy trong người thế nào?',
    'IDENTITY': 'Mình là Tiểu Bạch, trợ lý ảo giúp bạn tra cứu thuốc, ghi lại thuốc đang dùng, kiểm tra tương tác và tìm tài liệu sức khỏe. Mình không phải bác sĩ.',
    'NOT_A_DOCTOR': 'Mình là trợ lý ảo, không phải bác sĩ hay dược sĩ, nên không chẩn đoán hay kê thuốc. Mình tra cứu thuốc và tìm tài liệu sức khỏe giúp bạn được.',
    'HOW_ARE_YOU': 'Mình vẫn sẵn sàng đây, cảm ơn bạn. Còn bạn, hôm nay thấy trong người thế nào?',
    'BYE': 'Tạm biệt bạn, giữ sức khỏe nhé!',
    'OKAY': 'Vâng, cần gì thêm bạn cứ nhắn mình nhé.',
    'LOST': 'Xin lỗi, mình nói chưa rõ. Bạn chưa hiểu chỗ nào? Gõ lại phần đó giúp mình nhé.',
    'SAD': 'Nghe bạn không vui, mình cũng thấy thương. Bạn muốn kể thêm không? Trong người bạn có khó chịu gì không?',
    'WORRY': 'Mình hiểu là bạn đang lo. Bạn kể thêm điều làm bạn lo nhất, mình tìm thông tin giúp nhé.',
}

# --- Interactions ----------------------------------------------------------
INTERACTION_NAMED = ('Mình nhận ra {count} thuốc: {names}. Mình chỉ kiểm tra được các thuốc trong danh sách bạn đã xác nhận. '
                     'Nếu bạn đang dùng các thuốc này, gõ "{say}", rồi xác nhận danh sách.')
INTERACTION_ONE = ('Mình nhận ra {name}. Bạn muốn kiểm tra tương tác với thuốc nào khác? '
                   'Mình kiểm tra trên danh sách bạn đã xác nhận.')
INTERACTION_UNKNOWN = ('Mình chưa nhận ra {names} trong danh mục thuốc, nên chưa kiểm tra được {pair}. '
                       'Bạn kiểm tra lại tên trên hộp thuốc, hoặc hỏi dược sĩ.')
INTERACTION_NOT_SAFE = 'Lưu ý: chưa kiểm tra không có nghĩa là an toàn khi dùng chung.'
INTERACTION_CONFIRMED_ONLY = ('Kết quả đã lưu chỉ áp dụng cho đúng danh sách bạn đã xác nhận. '
                              'Muốn kiểm tra thuốc khác, hãy sửa danh sách và xác nhận lại.')
# G9.4: the check inside the conversation. The advice repeats the results page (G9.3); nothing here is new clinical wording.
LEVEL = {'CONTRAINDICATED': 'Chống chỉ định', 'MAJOR': 'Nghiêm trọng', 'SOURCE_CONFLICT': 'Nguồn chưa thống nhất', 'OTHER': 'Cần xem lại',
         'MODERATE': 'Trung bình', 'DUPLICATE_INGREDIENT': 'Trùng hoạt chất', 'UNKNOWN': 'Chưa rõ mức độ', 'MINOR': 'Nhẹ'}
CHECK_URGENT = 'Có {count} cảnh báo cần hỏi bác sĩ hoặc dược sĩ sớm.'
CHECK_WARNINGS = 'Có {count} cảnh báo cần lưu ý.'
CHECK_NONE = 'Chưa thấy cảnh báo trong phần đã kiểm tra.'
CHECK_NOTHING_CHECKED = 'Chưa kiểm tra được tương tác giữa các thuốc này.'
CHECK_GROUP = '⚠️ {level} ({count} cặp): {pairs}.'
CHECK_INTERRUPTED = 'Lần kiểm tra bị gián đoạn, có thể còn cảnh báo chưa hiện ra. Gõ "kiểm tra tương tác" để thử lại.'
CHECK_INCOMPLETE = 'Kiểm tra chưa đầy đủ: {names} (thiếu thông tin nhận diện hoặc dữ liệu tương tác). Có thể còn tương tác chưa được phát hiện.'
CHECK_NOT_SAFE = 'Dữ liệu DDInter đang dùng chưa bao gồm mọi tương tác thuốc. Chưa thấy cảnh báo không có nghĩa là an toàn.'
STEPS_TITLE = 'Việc cần làm:'
STEP_URGENT = 'Liên hệ bác sĩ hoặc dược sĩ càng sớm càng tốt và cho họ xem kết quả này.'
STEP_ASK = 'Hỏi bác sĩ hoặc dược sĩ về các thuốc được cảnh báo và cho họ xem kết quả này.'
STEP_KEEP = 'Trong khi chờ tư vấn, không tự ngừng thuốc và không tự đổi liều.'
STEP_115 = 'Nếu bạn khó thở, co giật hoặc lơ mơ, hãy gọi ngay 115.'
STEP_NO_CHANGE = 'Không tự đổi liều hoặc ngừng thuốc khi chưa hỏi bác sĩ hoặc dược sĩ.'
PAIR_NONE = 'DDInter không có bản ghi tương tác trong dữ liệu đang dùng: {pairs}.'
PAIR_UNCHECKED = 'Chưa kiểm tra được: {pairs}. Chưa kiểm tra không có nghĩa là an toàn.'
PAIR_SHORT_NONE = 'không thấy bản ghi trong DDInter'
PAIR_SHORT_UNCHECKED = 'chưa kiểm tra được'
INGREDIENT_IN = '{ingredient} (trong {name})'
MEDICINE_WITH = '{name} (hoạt chất {ingredient})'
WHY_INTERACTION = 'DDInter ghi nhận tương tác giữa hai hoạt chất: {parts}. Mức độ theo DDInter: {level}.'
WHY_CONFLICT = 'DDInter có nhiều bản ghi về {parts} nhưng xếp mức độ khác nhau. Hệ thống không tự chọn một mức.'
WHY_DUPLICATE = '{pair} đều có {ingredient}. Dùng cả hai có thể khiến bạn nhận nhiều hoạt chất này hơn dự kiến. Hệ thống chưa tính tổng lượng bạn dùng.'
WHY_UNKNOWN = ('Dữ liệu đang dùng không nêu cơ chế, nên mình chưa thể giải thích vì sao các hoạt chất này tương tác. '
               'Bạn hỏi bác sĩ hoặc dược sĩ để được giải thích nhé.')
WHY_MORE = 'Còn {count} cảnh báo khác. Gõ tên hai thuốc để xem riêng cặp đó.'
WHICH_TITLE = 'Cảnh báo là về từng cặp thuốc, không phải do riêng một thuốc:'
WHICH_NOTE = 'Mình không xác định được thuốc nào nên đổi hay ngừng. Bạn hỏi bác sĩ hoặc dược sĩ nhé.'
WORST_TITLE = 'Mức cao nhất trong kết quả của bạn:'
WORST_REST = 'Còn {count} cảnh báo khác ở mức thấp hơn hoặc chưa rõ mức.'
NEXT_ABOUT = 'Việc cần làm với cảnh báo về {pairs}:'
SPACING_UNKNOWN = '{about}Dữ liệu đang dùng không nêu việc uống cách giờ có làm giảm tương tác hay không. Bạn hỏi bác sĩ hoặc dược sĩ nhé.'
SPACING_ABOUT = 'Có cảnh báo về {pairs}. '
COMPLETE_TITLE = 'Đã đối chiếu {total} cặp thuốc: {parts}.'
COUNT_FOUND, COUNT_CONFLICT = '{count} cặp có tương tác được ghi nhận', '{count} cặp có nguồn chưa thống nhất'
COUNT_NONE, COUNT_UNCHECKED = '{count} cặp không thấy bản ghi trong DDInter', '{count} cặp chưa kiểm tra được'
WHICH_PAIR = 'Danh sách có các thuốc: {names}. Bạn đang hỏi về hai thuốc nào? Kết quả từng cặp:'
MORE_PAIRS = '…và {count} cặp khác. Bạn gõ tên hai thuốc cần hỏi nhé.'
WHICH_ONE = 'Bạn đang hỏi về thuốc nào: {names}?'
NOT_IN_LIST = '{names} chưa có trong danh sách đã kiểm tra, nên chưa có kết quả. Nếu bạn đang dùng, gõ "thêm {first}" để mình kiểm tra lại.'
CHECK_STOPPED = '{names} được ghi là đã ngừng dùng, nên không nằm trong phần kiểm tra.'
CHECK_PROFILE_CHANGED = 'Hồ sơ sức khỏe đã thay đổi sau lần kiểm tra này. Kiểm tra tự động chưa xét hồ sơ này. Hãy báo thay đổi cho bác sĩ hoặc dược sĩ.'
CHECK_FIRST = 'Danh sách đã xác nhận nhưng chưa kiểm tra tương tác, nên mình chưa trả lời được. Gõ "kiểm tra tương tác" nhé. Chưa kiểm tra không có nghĩa là an toàn.'
CHECK_LIST_FIRST = 'Mình chưa kiểm tra tương tác nên chưa trả lời được. Chưa kiểm tra không có nghĩa là an toàn.'
CHECK_OUTDATED = 'Danh sách thuốc đã thay đổi, nên kết quả trước không còn áp dụng. Mình cần kiểm tra lại.'
CHECK_OLD_DATA = 'Dữ liệu tương tác đã được cập nhật sau lần kiểm tra này. Gõ "kiểm tra tương tác" để kiểm tra lại. Kết quả lần trước:'
CHECK_EDITED_ELSEWHERE = 'Danh sách này đã được sửa ở nơi khác, nên kết quả này không còn áp dụng. Bạn mở lại danh sách mới nhất để kiểm tra nhé.'
CHECK_WHICH_MEDICINES = 'Bạn đang dùng những thuốc nào? Gõ tên các thuốc như trên hộp, ví dụ: "Tôi đang uống Panadol 500mg và Aspirin 81mg".'
CHECK_NEEDS_ANOTHER = 'Cần ít nhất 2 thuốc còn đang dùng để kiểm tra tương tác. Bạn còn dùng thuốc nào khác không?'
CHECK_AFTER_CONFIRM = 'Đúng các thuốc bạn đang dùng thì gõ "xác nhận", mình lưu danh sách và kiểm tra tương tác luôn. Sai chỗ nào thì gõ, ví dụ "xóa {name}" hoặc "sửa thuốc 1 thành 250mg".'
CONFIRMED_ONE = ('Đã lưu danh sách thuốc. Đây chưa phải kết luận về an toàn. Cần ít nhất 2 thuốc đang dùng để kiểm tra tương tác; '
                 'bạn còn dùng thuốc nào khác thì gõ "thêm" kèm tên thuốc.')
CONFIRM_LATER = 'Mình chưa lưu gì, vì danh sách còn thiếu thông tin hoặc bạn chưa xem lại bản cuối.'
NOTHING_TO_CONFIRM = 'Danh sách chưa có thuốc nào để xác nhận. Bạn gõ tên thuốc đang dùng để mình ghi lại nhé.'
NOT_SAVED = 'Mình chưa lưu và chưa kiểm tra gì.'
CHECK_SAVED_ONLY = 'Đã lưu danh sách thuốc.'
CHECK_SAVED = 'Đã lưu danh sách thuốc và kiểm tra tương tác.'
CHIP_CONFIRM_CHECK, CHIP_CHECK = 'Xác nhận và kiểm tra', 'Kiểm tra tương tác'
CHIP_USING = 'Tôi đang dùng {names}, kiểm tra tương tác'
CHIP_WHY, CHIP_NEXT = 'Tại sao các thuốc này tương tác?', 'Tôi cần làm gì tiếp theo?'
REVIEW_MATCHED = 'Khớp với danh mục: {product}. Khác với hộp thuốc của bạn thì sửa lại.'
REVIEW_NOT_FOUND = 'Chưa tìm thấy trong danh mục thuốc, nên thuốc này sẽ không được kiểm tra. Xem lại tên trên hộp.'
REVIEW_OTHER = 'Danh mục chỉ có: {products}, không khớp hàm lượng hoặc dạng thuốc bạn ghi. Xem lại trên hộp; nếu để vậy, thuốc này sẽ không được kiểm tra.'
REVIEW_CLOSE = 'Có thể là: {product}. Chưa chắc chắn, nên thuốc này có thể không được kiểm tra đầy đủ. Xem lại trên hộp.'
STILL_TAKING = 'Bạn còn dùng {names} không? Nếu đã ngừng, gõ "tôi đã ngừng {first}".'
REVIEW_SIMILAR = 'Tên này chưa có trong danh mục. Có phải ý bạn là: {names}? Đúng thì gõ lại tên đó.'
REVIEW_SEVERAL = 'Danh mục có nhiều thuốc khớp tên này: {products}. Ghi thêm hàm lượng hoặc dạng thuốc để kiểm tra đúng thuốc.'
WHICH_TO_REMOVE = 'Bạn muốn bỏ thuốc nào khỏi danh sách: {names}? Gõ tên thuốc giúp mình, ví dụ "xóa {first}".'
LIST_REMOVED = 'Đã bỏ {names} khỏi danh sách. Đây chỉ là sửa danh sách, không phải lời khuyên ngừng thuốc.'
LIST_REMOVED_SAVED = ' Bản ghi đã xác nhận trước đó vẫn còn trong hồ sơ.'
LIST_REOPENED = 'Đây là danh sách bạn đã xác nhận ngày {day}. Nếu bạn đang dùng thuốc khác, gõ tên các thuốc đó.'
LIST_REPLACED = 'Mình dùng các thuốc bạn vừa nêu, thay cho danh sách cũ.'
ASSESSMENT_DONE = 'Kiểm tra {check}: {status}.'
ASSESSMENT_CHECKS = {'ddi': 'tương tác thuốc', 'duplicate_ingredient': 'trùng hoạt chất'}
ASSESSMENT_STATUS = {
    'ASSESSED': 'đã kiểm tra đầy đủ', 'PARTIAL': 'mới kiểm tra được một phần', 'UNASSESSED': 'chưa kiểm tra được',
    'NOT_APPLICABLE': 'không áp dụng', 'NOT_STARTED': 'chưa thực hiện',
}
# G8.3: a finding names its medicines. Severity words follow the level stored by Module 3 (DDInter).
FINDING = '⚠️ Tương tác thuốc giữa {medicines}. Mức độ theo DDInter: {severity}.'
FINDING_DUPLICATE = '⚠️ Trùng hoạt chất giữa {medicines}. Hệ thống chưa tính tổng lượng hoạt chất bạn dùng.'
FINDING_CONFLICT = '⚠️ Nguồn dữ liệu mâu thuẫn về mức độ tương tác giữa {medicines}. Hệ thống không tự chọn một mức.'
FINDING_UNRESOLVED = 'Chưa kiểm tra đủ thuốc {medicines}: thiếu thông tin nhận diện hoặc dữ liệu tương tác.'
FINDING_OTHER = '⚠️ Phát hiện cần xem lại: {medicines}. Mức độ: {severity}.'
FINDING_JOIN = ' và '
ASSESSMENT_NOT_COVERED = 'Kết quả này chưa xét dị ứng, việc mang thai hoặc cho con bú, và bệnh nền của bạn.'
FINDING_MEDICINE_UNKNOWN = 'thuốc chưa rõ tên'
FINDING_KINDS = {'DDI': 'Tương tác thuốc', 'DUPLICATE_INGREDIENT': 'Trùng hoạt chất', 'SOURCE_CONFLICT': 'Nguồn dữ liệu mâu thuẫn'}
SEVERITY = {'CONTRAINDICATED': 'chống chỉ định', 'MAJOR': 'nghiêm trọng', 'MODERATE': 'trung bình', 'MINOR': 'nhẹ',
            'UNKNOWN': 'chưa rõ', 'INFO': 'thông tin'}

# --- Identification (Module 2) ---------------------------------------------
IDENTITY_STATUS = {'VERIFIED': 'đã đối chiếu được với danh mục', 'REVIEW_REQUIRED': 'cần bạn kiểm tra lại',
                   'UNRESOLVED': 'chưa đối chiếu được', 'AMBIGUOUS': 'có nhiều sản phẩm phù hợp'}
MAPPING_STATUS = {'VERIFIED': 'đã có dữ liệu để kiểm tra tương tác', 'REVIEW_REQUIRED': 'dữ liệu tương tác cần xem lại',
                  'UNRESOLVED': 'chưa có dữ liệu tương tác', 'NOT_ATTEMPTED': 'chưa đối chiếu dữ liệu tương tác'}
IDENTITY_LINE = 'Thuốc {number} ({name}): {identity}; {mapping}.'
CANDIDATE_LINE = '• Có thể là: {name}{detail}'
INGREDIENT_RESULT_LINE = '• Thành phần: {name}'
IDENTIFY_BLOCKER = ('Hãy đối chiếu tên đầy đủ, hàm lượng và dạng thuốc trên nhãn hoặc đơn; '
                    'bổ sung hoặc sửa cho đúng thuốc, rồi xác nhận lại.')
ACTION_UNAVAILABLE = 'Hiện chưa thể thực hiện việc này vì dữ liệu tham chiếu chưa sẵn sàng. Bạn thử lại sau nhé.'
ACTION_NEEDS_TWO = 'Cần ít nhất 2 thuốc đã xác nhận (và còn đang dùng) để kiểm tra tương tác. Chưa thực hiện kiểm tra.'
COMPLETED_UNCLEAR = ('Mình chưa rõ yêu cầu. Bạn gõ "kiểm tra tương tác" để kiểm tra danh sách đã xác nhận, '
                     'hoặc gõ "sửa thuốc 1 ..." để sửa nhé.')

# --- Records ---------------------------------------------------------------
RECORD_CONFIRMED = 'Đã xác nhận: {summary}'
RECORD_DRAFT = 'Bản nháp chưa xác nhận: {summary}'
RECORDS_EMPTY = 'Chưa có bản ghi thuốc nào.'

# --- Generic answer pieces -------------------------------------------------
NO_EVIDENCE = 'Mình chưa có thông tin đáng tin cậy để trả lời câu này. Bạn hỏi bác sĩ hoặc dược sĩ nhé.'
SOURCES = 'Nguồn: {sources}'
DOC_NO_EVIDENCE = 'Mình chưa tìm thấy tài liệu đủ liên quan để trả lời câu này. Bạn có thể hỏi bác sĩ hoặc dược sĩ.'
DOC_UNVERIFIED = ('Mình tìm thấy vài tài liệu liên quan nhưng chưa soạn được câu trả lời đã kiểm chứng. '
                  'Bạn có thể hỏi bác sĩ hoặc dược sĩ.')
# G0.3: provenance kept by abstentions. The listed documents were found, not used to reach a conclusion.
DOC_FOUND = 'Tài liệu đã tìm thấy (chưa dùng để kết luận): {sources}'
DOC_CONFLICT = ('Các tài liệu tìm được có thể nêu khác nhau về điều bạn hỏi, nên mình không chọn một bên và '
                'chưa đưa ra kết luận. Bạn nên hỏi bác sĩ hoặc dược sĩ.')
DOC_PARTIAL = ('(Một số ý không đối chiếu được với trích dẫn tài liệu nên đã được lược bỏ; '
               'câu trả lời có thể chưa đầy đủ.)')
DEFERRED = 'Mình chưa trả lời được câu này. Bạn hỏi bác sĩ hoặc dược sĩ nhé. Nếu triệu chứng nặng lên hoặc kéo dài, hãy đi khám.'
DEFERRED_SUMMARY = ('Mình chưa lập bản tóm tắt trong chat. Bạn mở trang "Hồ sơ", chọn "Tóm tắt sức khỏe" để xem '
                    'thuốc và cảnh báo đã lưu.')
DEFERRED_REMINDER = 'Mình chưa đặt lời nhắc trong chat. Bạn mở trang "Lịch thuốc" để tạo nhé.'

# --- Errors ----------------------------------------------------------------
PROVIDER_DOWN = ('Xin lỗi, mình đang gặp sự cố khi đọc tin nhắn này. Tin nhắn của bạn vẫn được giữ. '
                 'Bạn thử lại sau ít phút, hoặc nhập thủ công từng thuốc (mỗi thuốc một dòng).')
# G0.3 field-level validation: a detail the user typed but that could not be placed in its role with
# certainty is not recorded, and the user is told which kind of detail to check before confirming.
DETAIL_LABELS = {'strength_raw': 'hàm lượng', 'dosage_form_raw': 'dạng thuốc', 'route_raw': 'đường dùng', 'dose_raw': 'liều mỗi lần',
                 'frequency_raw': 'số lần dùng', 'timing_raw': 'thời điểm dùng', 'duration_raw': 'thời gian dùng',
                 'quantity_raw': 'số lượng được kê', 'instructions_raw': 'hướng dẫn dùng'}
DETAILS_NOT_RECORDED = ('Lưu ý: mình chưa ghi {details} vì chưa chắc chi tiết đó thuộc mục nào. '
                        'Bạn kiểm tra lại và bổ sung (hoặc sửa) trước khi xác nhận.')
# G8.6B: the model reported a detail that is not in what the user wrote about that medicine.
DETAILS_NOT_READ = ('Lưu ý: mình chưa đọc chắc được {details} của {name} nên chưa ghi. '
                    'Bạn ghi lại chi tiết đó, hoặc bỏ qua nếu không có.')


def details_not_recorded(decisions):
    """Notice for dropped details (field names only; never the value, which the user already typed)."""
    labels, unread = [], {}
    for decision in decisions or []:
        if decision.get('action') != 'dropped':
            continue
        label = DETAIL_LABELS.get(decision['field'].split('.')[-1])
        group = unread.setdefault(decision.get('target') or 'thuốc này', []) \
            if decision.get('reason') == 'not_in_source' else labels
        if label and label not in group:
            group.append(label)
    notices = [DETAILS_NOT_RECORDED.format(details=', '.join(labels))] if labels else []
    notices += [DETAILS_NOT_READ.format(details=', '.join(group), name=name) for name, group in unread.items() if group]
    # G6.4: every unclear usage status is named (validation.usage_status_issue); an unnamed draft is "thuốc này".
    previous = list(dict.fromkeys(d.get('target') or 'thuốc này' for d in decisions or []
                                  if d.get('action') == 'flagged' and d.get('field') == 'negation_raw'))
    if previous:
        notices.append(CURRENT_USE_UNCLEAR.format(names=', '.join(previous)))
    for reason, template in (('stopped', STATUS_STOPPED), ('resumed', STATUS_RESUMED)):
        names = list(dict.fromkeys(d.get('target') or 'thuốc này' for d in decisions or []
                                   if d.get('action') == 'status_changed' and d.get('reason') == reason))
        if names:
            notices.append(template.format(names=', '.join(names)))
    return ' '.join(notices) or None


STATUS_STOPPED = 'Lưu ý: theo tin nhắn mới, mình đã ghi {names} là không còn dùng. Bạn kiểm tra lại trước khi xác nhận.'
STATUS_RESUMED = 'Lưu ý: theo tin nhắn mới, mình đã ghi {names} là vẫn đang dùng. Bạn kiểm tra lại trước khi xác nhận.'
REVIEW_STATUS_UNCLEAR = 'chưa rõ còn dùng hay đã ngừng (ghi rõ "vẫn đang dùng" hoặc "đã ngừng")'


CURRENT_USE_UNCLEAR = ('Lưu ý: mình chưa rõ bạn hiện còn dùng {names} hay đã ngừng. '
                       'Bạn kiểm tra lại trước khi xác nhận (nếu đã ngừng, hãy ghi rõ "đã ngừng").')


STOPPED_AND_USED = 'Mình hiểu bạn không còn dùng {stopped}, nên chưa ghi thuốc này. Bạn đang dùng {used}, đúng không? Đúng thì chọn bên dưới để mình ghi lại.'
STOPPED_NOT_RECORDED = 'Mình hiểu bạn không còn dùng {stopped}, nên không ghi thuốc này.'
CHIP_USING_ONLY = 'Tôi đang uống {names}'
NO_PRESCRIPTION_DATA = 'Danh mục mình dùng không ghi {name} có cần đơn bác sĩ hay không. Bạn hỏi dược sĩ nhé.'
EXTRACTION_REJECTED = ('Mình chưa đọc chắc chắn được thông tin thuốc. Bạn thử viết mỗi thuốc một dòng, '
                       'kèm lại thông tin dùng chung cho từng thuốc (hàm lượng, cách dùng), hoặc dùng nhập thủ công.')

GENERAL_NOTE = ('Chỉ giải thích kiến thức theo tài liệu; chưa xác minh phù hợp riêng cho bệnh nhân. '
                'Nguồn lưu trữ không xác nhận hiệu lực pháp lý hay hướng dẫn hiện hành.')


def without_general_note(limitations):
    """An answer that gives no information does not need "this is general information"."""
    return [item for item in limitations if item != GENERAL_NOTE]


# English internal limitation sentences -> Vietnamese for display (None: internal only).
LIMITATIONS = {
    # G9.2: said once and briefly; the full provenance note stays in the structured limitations.
    GENERAL_NOTE:
        'Đây là thông tin chung, chưa xét riêng tình trạng của bạn.',
    'Chưa tìm được đoạn tài liệu đủ liên quan; chưa đủ bằng chứng để trả lời.': None,  # NO_EVIDENCE already says it.
    USAGE_ADVICE_LIMITATION: None,
    'Missing findings or incomplete coverage never establish safety. Do not change treatment without qualified review.':
        'Không phát hiện tương tác hoặc kiểm tra chưa đầy đủ không có nghĩa là an toàn. Đừng tự thay đổi thuốc khi chưa hỏi bác sĩ.',
    'Reference identity and DDInter mapping availability do not establish patient safety or loaded interaction coverage.':
        'Đối chiếu được danh mục không có nghĩa là thuốc an toàn với bạn.',
    'No non-negated confirmed medication targets are available.': 'Chưa có thuốc đã xác nhận (còn đang dùng) để đối chiếu.',
    'At least two non-negated confirmed medications are required; no assessment was run.': ACTION_NEEDS_TWO,
    'UNAVAILABLE: a published Core build and, for assessment, an existing Module 3 dataset are required.': ACTION_UNAVAILABLE,
    'Request unclear or inference unavailable; use /identify or /assess for the exact confirmed list, or revise and reconfirm medication details.': COMPLETED_UNCLEAR,
    'Use the exact confirmed list for retained safety results; different targets require revision and fresh confirmation.': INTERACTION_CONFIRMED_ONLY,
    'Loaded interaction coverage is not exhaustive': 'Dữ liệu DDInter đang dùng chưa bao gồm mọi tương tác thuốc.',
    'NO_MAPPING_RECORD_FOR_COMPONENT': 'Có hoạt chất chưa có dữ liệu tương tác để kiểm tra.',
    'MULTIPLE_APPROVED_TARGETS_APPLICABILITY_NOT_DISAMBIGUATED': 'Có hoạt chất ứng với nhiều mục trong DDInter nên chưa kiểm tra chắc chắn được.',
    'MAPPING_TARGET_MISSING_OR_OUTSIDE_LOADED_IDENTITY_SCOPE': 'Có hoạt chất nằm ngoài dữ liệu DDInter đang dùng.',
    'A processing error interrupted this attempt; committed findings remain available':
        'Lần kiểm tra này bị gián đoạn nên có thể còn thiếu cảnh báo. Các cảnh báo đã tìm được vẫn được giữ.',
    'No applicable Module 3 assessment is available.': 'Chưa có kết quả kiểm tra tương tác cho các thuốc này.',
    'Assessment targets differ from the current request.': 'Kết quả đã lưu không áp dụng cho các thuốc trong câu hỏi này.',
    'Confirmation verifies transcription only.': 'Xác nhận chỉ là xác nhận nội dung bạn nhập.',
    'Product identity is not independently verified; no clinical facts were inferred.': 'Danh tính sản phẩm chưa được xác minh độc lập.',
    'The authoritative service for this request is not configured.': 'Hiện mình chưa tra được thông tin này.',
    'The authoritative retrieval service is unavailable.': 'Hiện mình chưa tra được thông tin này. Bạn thử lại sau nhé.',
    'Core REF interface supplies candidates, not verified ingredient/strength/form facts.': None,
    'Historical reference facts do not establish current product authorization or patient-specific safety.':
        'Thông tin tham chiếu không xác nhận thuốc phù hợp với riêng bạn.',
    'Phase B document retrieval is not configured.': None,
    'Shown records: up to 16 of the latest 100 items.': None,
    'Shown records: up to 16 of the latest 100 versions.': None,
    'Qwen không khả dụng hoặc bản trả lời không vượt qua kiểm tra trích dẫn; chưa đưa ra kết luận.': None,
    'Chưa dịch được truy vấn sang tiếng Anh; độ bao phủ tìm kiếm liên ngôn ngữ còn hạn chế.': None,
    'Không lưu được chỉ mục RAG; dùng dữ liệu đã đọc trong bộ nhớ.': None,
}
# Identification/issue codes -> Vietnamese.
ISSUES = {
    'MULTIPLE_OR_INCOMPLETE_CORE_TARGETS': 'có nhiều sản phẩm phù hợp hoặc thông tin chưa đủ để chọn đúng sản phẩm',
    'SUPPLIED_QUALIFIER_MISSING_IN_REFERENCE': 'thông tin bạn nhập (như hàm lượng hoặc dạng thuốc) không có trong danh mục',
    'BRAND_OR_REGISTRATION_REQUIRED': 'cần tên thuốc hoặc số đăng ký',
    'REGISTRATION_UNREADABLE': 'số đăng ký không đọc được',
    'NO_REFERENCE_MATCH': 'chưa tìm thấy trong danh mục',
    'STRENGTH_MISMATCH': 'hàm lượng không khớp danh mục',
    'DOSAGE_FORM_MISMATCH': 'dạng thuốc không khớp danh mục',
}
ISSUE_GENERIC = 'cần đối chiếu thêm với nhãn thuốc'
# Shown for any limitation without a reviewed translation, so a caveat is never silently hidden.
LIMITATION_GENERIC = 'Thông tin này còn giới hạn về phạm vi dữ liệu; bạn nên hỏi thêm dược sĩ hoặc bác sĩ.'
