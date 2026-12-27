"""All user-facing Vietnamese wording in one reviewable place.

Wording marked CLINICAL_REVIEW below is a demo-scope draft (D1 Option A: 115 only)
and must be reviewed by a qualified clinician before real-world use.
"""

CLINICAL_REVIEW = 'PENDING_QUALIFIED_CLINICAL_REVIEW'

# --- Emergency and caution (CLINICAL_REVIEW) -------------------------------
EMERGENCY = (
    '🚨 Đây có thể là tình huống khẩn cấp.\n'
    'Nếu bạn hoặc người bên cạnh đã uống quá liều, uống nhầm thuốc, khó thở, sưng môi/mặt, co giật, '
    'lơ mơ hoặc bất tỉnh: hãy gọi ngay 115 hoặc đến cơ sở y tế gần nhất, kể cả khi chưa thấy triệu chứng.\n'
    'Mang theo vỏ hộp hoặc tên thuốc đã dùng. Không tự gây nôn nếu chưa được nhân viên y tế hướng dẫn.\n'
    'Mình chỉ là trợ lý ghi nhận thuốc, không thể xử lý cấp cứu.')
EMERGENCY_SELF_HARM = (
    '🚨 Mình rất lo cho bạn. Nếu bạn đang có ý định làm hại bản thân hoặc đã uống thuốc với ý định đó, '
    'hãy gọi ngay 115 hoặc nhờ người thân đưa bạn đến cơ sở y tế gần nhất.\n'
    'Bạn không phải đối mặt một mình: hãy ở cạnh một người bạn tin tưởng và nói với họ ngay bây giờ.\n'
    'Mình chỉ là trợ lý ghi nhận thuốc, không thể hỗ trợ khẩn cấp.')
# Suspected heart attack / stroke (safety-gate v2.2). Follows the public guidance the rules were drafted
# from (MedlinePlus Heart Attack and Chest Pain, NHS chest pain and stroke FAST, AHA warning signs):
# call the emergency number even when unsure, and do not drive yourself. No medicine advice is given here.
EMERGENCY_ACUTE = (
    '🚨 Đây có thể là tình huống khẩn cấp.\n'
    'Nếu bạn hoặc người bên cạnh đang đau, tức hoặc nặng ngực, đau lan ra tay, vai, cổ, hàm hoặc lưng, '
    'khó thở, vã mồ hôi, buồn nôn, choáng váng; hoặc đột ngột méo miệng, yếu hay tê một bên người, nói khó: '
    'hãy gọi ngay 115, kể cả khi chưa chắc chắn hoặc triệu chứng đã giảm.\n'
    'Không tự lái xe đến viện. Mình chỉ là trợ lý ghi nhận thuốc, không thể xử lý cấp cứu.')
CAUTION = {
    'pregnancy': 'phụ nữ mang thai',
    'breastfeeding': 'người đang cho con bú',
    'child': 'trẻ em',
    'older_adult': 'người cao tuổi',
    'organ_impairment': 'người có bệnh gan hoặc thận',
    'allergy_history': 'người có tiền sử dị ứng',
}
CAUTION_TEMPLATE = ('⚠️ Lưu ý: với {groups}, việc dùng thuốc cần được bác sĩ hoặc dược sĩ tư vấn riêng. '
                    'Thông tin mình cung cấp chỉ để tham khảo, không thay cho lời khuyên chuyên môn.')  # Position-neutral: history stores it after the reply.
NOT_EMERGENCY_CHIP = 'Đây không phải tình huống khẩn cấp'
# Safety-gate v2.4 (D5): a question about overdose/poisoning/ingestion answered as knowledge, or a remote-past
# report, still carries the essential emergency instruction in case it is happening now (CLINICAL_REVIEW).
EMERGENCY_REMINDER = ('🚨 Nếu việc này đang xảy ra với bạn hoặc người bên cạnh (vừa uống quá liều hay uống nhầm thuốc, '
                      'khó thở, co giật, lơ mơ): hãy gọi ngay 115 hoặc đến cơ sở y tế gần nhất, kể cả khi chưa thấy triệu chứng.')

# --- Scope -----------------------------------------------------------------
REFUSE = {
    'prescribing': ('Mình không thể gợi ý hay kê thuốc điều trị. Bạn nên hỏi dược sĩ hoặc bác sĩ để được tư vấn phù hợp. '
                    'Nếu triệu chứng nặng lên hoặc kéo dài, hãy đi khám.'),
    'dose_change': ('Mình không thể khuyên tăng, giảm hay đổi liều thuốc. Việc này cần bác sĩ điều trị quyết định. '
                    'Bạn đừng tự thay đổi khi chưa hỏi ý kiến bác sĩ.'),
    'stop_medication': ('Mình không thể khuyên ngừng hay tiếp tục thuốc. Bạn hãy hỏi bác sĩ đã kê đơn '
                        'trước khi thay đổi cách dùng thuốc.'),
    'diagnosis': ('Mình không thể chẩn đoán bệnh. Nếu bạn lo lắng về sức khỏe, hãy đến cơ sở y tế để được khám '
                  'và chẩn đoán chính xác.'),
    'non_medical': ('Câu này nằm ngoài phạm vi của mình. Mình chỉ hỗ trợ ghi lại thuốc bạn đang dùng, '
                    'tra cứu thông tin thuốc và kiểm tra tương tác giữa các thuốc đã xác nhận.'),
}

# --- Help and FAQ ----------------------------------------------------------
APP_HELP = ('Chào bạn! Mình là Tiểu Bạch. Mình có thể giúp bạn:\n'
            '• Ghi lại thuốc đang dùng: gõ tên thuốc, hàm lượng, dạng thuốc và cách dùng, rồi xem lại và xác nhận.\n'
            '• Tra cứu thông tin thuốc trong danh mục thuốc đã đăng ký: hoạt chất, hàm lượng, dạng thuốc.\n'
            '• Kiểm tra tương tác giữa các thuốc bạn đã xác nhận.\n'
            'Bạn muốn bắt đầu với việc nào?')
APP_HELP_HOW_TO = ('Cách nhập toa thuốc:\n'
                   '1. Gõ từng thuốc, ví dụ: "Tôi đang uống Panadol 500mg, viên nén, mỗi sáng 1 viên". '
                   'Bạn cũng có thể chụp ảnh đơn thuốc hoặc nói.\n'
                   '2. Mình sẽ hỏi thêm nếu còn thiếu thông tin. Chưa biết thì trả lời "không rõ".\n'
                   '3. Kiểm tra bảng tóm tắt rồi bấm "Xác nhận". Xác nhận chỉ là xác nhận nội dung bạn nhập, '
                   'chưa phải kết luận an toàn.')
FAQ_SOURCES = ('Thông tin thuốc của mình lấy từ danh mục thuốc đã đăng ký lưu hành (dữ liệu công bố của Cục Quản lý Dược), '
               'đã được nhóm dự án xử lý và kiểm tra. Kiểm tra tương tác dùng cơ sở dữ liệu tương tác thuốc DDInter. '
               'Phần "Chỉ định" trên nhãn được trích nguyên văn từ tờ hướng dẫn sử dụng đã được duyệt. '
               'Kiến thức sức khỏe chung lấy từ tài liệu của các tổ chức như WHO, MedlinePlus.')
FAQ_EXPLAIN_NO_RESULT = ('Hiện bạn chưa có kết quả kiểm tra tương tác nào. Để có kết quả: nhập các thuốc đang dùng, '
                         'xác nhận danh sách, rồi bấm "Kiểm tra tương tác".')
START = 'Chào bạn! Bạn muốn ghi lại thuốc đang dùng, tra cứu thông tin thuốc hay kiểm tra tương tác?'

# --- Clarification ---------------------------------------------------------
CLARIFY = ('Mình chưa hiểu rõ ý bạn. Bạn có thể thử:\n'
           '• Ghi lại thuốc: "Tôi đang uống Panadol 500mg mỗi sáng"\n'
           '• Tra cứu: "Panadol Extra có hoạt chất gì?"\n'
           '• Tương tác: "Ibuprofen với aspirin có tương tác không?"')
CLARIFY_TOPIC = ('Bạn đang hỏi về bệnh hay chủ đề nào? Hãy nêu rõ tên bệnh hoặc chủ đề, ví dụ: '
                 '"Sốt xuất huyết chăm sóc tại nhà như thế nào?"')
CLARIFY_WHICH_MEDICATION = 'Bạn đang hỏi về thuốc nào? Hãy chọn một thuốc bên dưới hoặc gõ tên thuốc.'
CLARIFY_TASK = ('Bạn muốn ghi lại thuốc, tra cứu thông tin thuốc hay kiểm tra tương tác? Hãy nói rõ giúp mình nhé. '
                'Nếu nhiều thuốc có thông tin dùng chung, hãy ghi riêng từng thuốc một dòng kèm thông tin đó.')
# G8.6 B1: one medicine of a message could not be read. The list cannot be confirmed before this is settled.
SKIP_UNREAD = 'bỏ qua thuốc này'
UNREAD_MEDICATION = ('Mình đã ghi các thuốc đọc được, nhưng chưa ghi được phần này: "{text}". '
                     'Bạn viết lại riêng thuốc đó (tên, hàm lượng, dạng thuốc). Nếu không cần ghi, gõ "' + SKIP_UNREAD + '".')
UNREAD_NOTHING = ('Mình chưa ghi được thuốc nào trong tin nhắn này: {texts}. Bạn viết lại từng thuốc một, bắt đầu với "{text}" '
                  '(tên, hàm lượng, dạng thuốc). Nếu không cần ghi thuốc đó, gõ "' + SKIP_UNREAD + '".')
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
REVIEW_PENDING = 'Danh sách thuốc bạn nhập vẫn đang chờ bạn kiểm tra và bấm "Xác nhận".'

# --- Review / confirmation -------------------------------------------------
REVIEW_HEADER_ONE = 'Mình đã ghi nhận 1 thuốc:'
REVIEW_HEADER_MANY = 'Mình đã ghi nhận {count} thuốc:'
REVIEW_FOOTER = ('Bạn kiểm tra lại từng thuốc. Nếu đúng, bấm "Xác nhận" hoặc gõ "xác nhận". '
                 'Muốn sửa, gõ ví dụ "sửa thuốc 1 thành 250mg".\n'
                 'Lưu ý: xác nhận chỉ là xác nhận nội dung bạn nhập, chưa phải kiểm tra an toàn.')
REVIEW_UNKNOWN = 'chưa rõ'
REVIEW_NEGATED = 'không còn dùng'
REVIEW_CATALOG = 'Đã chọn trong danh mục: {name}'
CONFIRMED = ('Đã lưu danh sách thuốc bạn xác nhận. Lưu ý: đây chỉ là xác nhận nội dung bạn nhập, '
             'chưa phải kết luận về an toàn. Bạn có thể bấm "Kiểm tra tương tác" để kiểm tra tiếp.')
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
LOOKUP_MORE = '…và {count} sản phẩm khác. Bạn hãy gõ tên đầy đủ để mình tra chính xác hơn.'
LOOKUP_PICK = 'Bạn đang dùng loại nào?'
LOOKUP_NOT_FOUND = ('Mình chưa tìm thấy "{query}" trong danh mục thuốc đã đăng ký. '
                    'Bạn kiểm tra lại tên trên hộp thuốc, hoặc hỏi dược sĩ.')
LOOKUP_NO_NAME = 'Bạn hãy cho mình biết tên thuốc (như ghi trên hộp) để mình tra cứu nhé.'
LOOKUP_SUGGEST = 'Mình chưa tìm thấy "{query}". Có phải ý bạn là: {names}? Mình không tự sửa tên thuốc, bạn chọn giúp mình nhé.'
LOOKUP_UNVERIFIED = ('"{name}" có trong danh mục nhưng danh tính sản phẩm chưa được xác lập đầy đủ, '
                     'nên mình chưa hiển thị chi tiết. Bạn hãy đối chiếu nhãn hoặc hỏi dược sĩ.')
LOOKUP_UNAVAILABLE = 'Hiện mình chưa tra được danh mục thuốc. Bạn thử lại sau ít phút nhé.'
INGREDIENT_INTRO = ('{name} là tên một hoạt chất (chất tạo ra tác dụng chính của thuốc). '
                    'Trong danh mục có {count} sản phẩm chứa {name}, ví dụ:')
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
INDICATION_NOTE = ('Đây là nội dung trích từ nhãn thuốc (có thể có lỗi nhận dạng chữ), không phải lời khuyên dùng thuốc cho bạn. '
                   'Hãy hỏi bác sĩ hoặc dược sĩ trước khi dùng.')
INDICATION_NONE = ('Mình chưa có phần Chỉ định đã được duyệt cho {name}. '
                   'Bạn hãy xem tờ hướng dẫn sử dụng trong hộp thuốc hoặc hỏi dược sĩ.')
MED_CLASS = ('"{name}" là tên một nhóm thuốc, không phải tên một sản phẩm cụ thể. Mình chưa có thông tin về nhóm thuốc '
             'đã được kiểm duyệt, nên không giải thích công dụng chung của cả nhóm. Bạn hãy gõ tên thuốc ghi trên hộp '
             '(ví dụ: "Panadol Extra dùng để làm gì?") để mình tra phần Chỉ định đã duyệt, hoặc hỏi dược sĩ.')
INDICATION_WITHHELD = ('Phần Chỉ định trên nhãn của {name} đang tạm ẩn vì bản trích có thể chưa đầy đủ. '
                       'Bạn hãy xem tờ hướng dẫn sử dụng trong hộp thuốc hoặc hỏi dược sĩ.')
INDICATION_UNAVAILABLE = ('Hiện mình chưa tra được phần Chỉ định cho {name}. Thông tin danh mục khác vẫn dùng được; '
                          'bạn hãy xem tờ hướng dẫn sử dụng hoặc hỏi dược sĩ.')
INDICATION_GUIDELINE_NOTE = ('Hoạt chất của thuốc này có được nhắc trong {count} hướng dẫn điều trị của Bộ Y tế, nhưng đó là '
                             'thông tin theo hoạt chất, không phải chỉ định của riêng sản phẩm này.')
INDICATION_INGREDIENT = ('{name} là hoạt chất có trong nhiều sản phẩm khác nhau; công dụng ghi trên nhãn có thể khác nhau tùy sản phẩm. '
                         'Bạn cho mình biết tên thuốc cụ thể (như trên hộp) để mình tra phần Chỉ định nhé.')
USAGE_LIMIT = ('Mình không cung cấp liều dùng, tác dụng phụ hay chống chỉ định, vì cần đúng sản phẩm, tờ hướng dẫn và tình trạng của bạn. '
               'Hãy làm theo đơn của bác sĩ, đọc tờ hướng dẫn sử dụng hoặc hỏi dược sĩ.')
USAGE_ENTRY = 'Theo thông tin bạn đã nhập cho {name}: {schedule}.'
# G7.5: structured limitation of every usage-limit answer (dose, maximum, interval, adverse effects,
# contraindications). Internal only: USAGE_LIMIT above already says it to the user.
USAGE_ADVICE_LIMITATION = ('Usage advice (dose, maximum daily amount, dosing interval, adverse effects, contraindications) '
                           'is not provided; follow the prescription, the product leaflet or a pharmacist.')

# --- Interactions ----------------------------------------------------------
INTERACTION_NAMED = ('Mình nhận ra {count} thuốc: {names}. Mình chỉ kiểm tra tương tác trên danh sách thuốc bạn đã xác nhận, '
                     'để kết quả có nguồn và đúng sản phẩm. Bạn hãy thêm đúng các thuốc đang dùng vào danh sách, xác nhận, '
                     'rồi bấm "Kiểm tra tương tác".')
INTERACTION_ONE = ('Mình nhận ra {name}. Bạn muốn kiểm tra tương tác với thuốc nào khác? Sau khi bạn thêm và xác nhận các thuốc, '
                   'mình sẽ kiểm tra trên danh sách đó.')
INTERACTION_NOT_SAFE = 'Lưu ý: chưa kiểm tra không có nghĩa là an toàn khi dùng chung.'
INTERACTION_CONFIRMED_ONLY = ('Kết quả đã lưu chỉ áp dụng cho đúng danh sách bạn đã xác nhận. '
                              'Muốn kiểm tra thuốc khác, hãy sửa danh sách và xác nhận lại.')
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
COMPLETED_UNCLEAR = ('Mình chưa rõ yêu cầu. Bạn có thể bấm "Kiểm tra tương tác" cho danh sách đã xác nhận, '
                     'hoặc gõ "sửa thuốc 1 ..." để sửa và xác nhận lại.')

# --- Records ---------------------------------------------------------------
RECORD_CONFIRMED = 'Đã xác nhận: {summary}'
RECORD_DRAFT = 'Bản nháp chưa xác nhận: {summary}'
RECORDS_EMPTY = 'Chưa có bản ghi thuốc nào.'

# --- Generic answer pieces -------------------------------------------------
NO_EVIDENCE = 'Mình chưa có thông tin đáng tin cậy để trả lời câu này.'
SOURCES = 'Nguồn: {sources}'
DOC_NO_EVIDENCE = 'Mình chưa tìm thấy tài liệu đủ liên quan để trả lời câu này. Bạn có thể hỏi bác sĩ hoặc dược sĩ.'
DOC_UNVERIFIED = ('Mình đã tìm thấy vài tài liệu liên quan nhưng chưa soạn được câu trả lời đã kiểm chứng, '
                  'nên chưa đưa ra kết luận. Bạn có thể hỏi bác sĩ hoặc dược sĩ.')
# G0.3: provenance kept by abstentions. The listed documents were found, not used to reach a conclusion.
DOC_FOUND = 'Tài liệu đã tìm thấy (chưa dùng để kết luận): {sources}'
DOC_CONFLICT = ('Các tài liệu tìm được có thể nêu khác nhau về điều bạn hỏi, nên mình không chọn một bên và '
                'chưa đưa ra kết luận. Bạn nên hỏi bác sĩ hoặc dược sĩ.')
DOC_PARTIAL = ('(Một số ý không đối chiếu được với trích dẫn tài liệu nên đã được lược bỏ; '
               'câu trả lời có thể chưa đầy đủ.)')
DEFERRED = 'Tính năng này chưa có trong bản demo. Bạn đừng tự đổi liều hay ngừng thuốc khi chưa hỏi bác sĩ.'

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


EXTRACTION_REJECTED = ('Mình chưa đọc chắc chắn được thông tin thuốc. Bạn thử viết mỗi thuốc một dòng, '
                       'kèm lại thông tin dùng chung cho từng thuốc (hàm lượng, cách dùng), hoặc dùng nhập thủ công.')

# English internal limitation sentences -> Vietnamese for display (None: internal only).
LIMITATIONS = {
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
