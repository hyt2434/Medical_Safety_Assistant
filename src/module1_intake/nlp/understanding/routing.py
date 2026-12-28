"""Vietnamese routing cues never authorize sensitive actions."""
import re
import unicodedata

from ..models import DialogueAct, Intent, IntentCandidate, Understanding
from .validation import fold, record_request_marker


CUES = {
    Intent.ADD_MEDICATION: r"\b(?:dang (?:uong|dung)|duoc ke|bac si ke|them thuoc|ghi (?:thuoc|nhan)|nhap thuoc)\b",
    Intent.CHECK_INTERACTION: r"\b(?:tuong tac|trung hoat chat|uong chung|dung chung|an toan|kiem tra (?:hai|2) thuoc)\b",
    Intent.MEDICATION_QA: r"\b(?:hoat chat|thanh phan|ham luong|dang bao che|tra cuu|nhan dien|dinh danh|xac dinh thuoc)\b",
    Intent.APP_HELP: r"\b(?:cach (?:them|nhap|xac nhan)|lam sao|huong dan su dung (?:app|ung dung)|tro giup)\b",
    Intent.CREATE_REMINDER: r"\b(?:nhac (?:toi|uong)|nhac nho)\b",
    Intent.VIEW_MEDICATIONS: r"\b(?:(?:xem|danh sach) thuoc|(?:xem )?lich su (?:dung )?thuoc)\b",
    Intent.GENERATE_PATIENT_SUMMARY: r"\b(?:tom tat|gui bac si)\b",
    Intent.UNSUPPORTED: r"\b(?:trieu chung|chan doan|dau dau|sot|cap cuu|so cuu|het han|so sanh don|ngung thuoc|doi lieu|ke don)\b",
}
WORKFLOWS = {Intent.ADD_MEDICATION: "MEDICATION_INTAKE", Intent.CHECK_INTERACTION: "SAFETY_REQUEST",
             Intent.MEDICATION_QA: "Q_AND_A", Intent.APP_HELP: "Q_AND_A"}


# G0.3: a greeting may name its addressee ("Chào bạn,", "Xin chào Tiểu Bạch") and the capability question
# may use any of the usual verbs ("làm/giúp/hỗ trợ được (những) gì"). The whole turn must still be a greeting
# and/or a capability question: a greeting followed by a medication, emergency or other request is not
# matched here, so that request keeps its own route (the safety gate always runs first).
_ADDRESSEE = r'(?:ban|tieu bach|bot|em|ad|admin|app|ung dung|bac si|duoc si)'
_GREETING = rf'(?:xin chao|chao|hello|hi|hey|alo)(?:\s+{_ADDRESSEE})?(?:\s+(?:a|nhe|nha))?'
_CAPABILITY = (r'(?:(?:co the|biet)\s+)?(?:lam|giup|ho tro)\s+(?:duoc\s+)?(?:(?:nhung\s+)?(?:gi|viec gi)|gi\s+duoc)'
               r'(?:\s+cho\s+(?:toi|minh|em))?'
               r'|co\s+(?:nhung\s+)?chuc nang\s+(?:gi|nao)')
_HELP_TURN = re.compile(rf'(?:{_GREETING}(?:[,.!]\s*|\s+))?(?:{_ADDRESSEE}\s+)?(?:{_CAPABILITY})(?:\s+(?:vay|the|nhi|a|ha))?'
                        rf'|{_GREETING}')


# G9.2: a whole turn that only says thanks. Anything more keeps its own route.
_THANKS_TURN = re.compile(rf'(?:(?:vang|da|ok|oke|thoi|thoi ke|ke|roi|a|u|uh|duoc roi|hieu roi)[,.]?\s+)*(?:(?:toi|minh|em)\s+)?cam on(?:\s+{_ADDRESSEE})?(?:\s+(?:rat )?nhieu)?(?:\s+(?:da|vi da) (?:lang )?nghe)?(?:\s+(?:a|nhe|nha|nhi))?')
# G9.2: the words of the confirmation page ("Xác nhận danh sách") confirm in the chat too. "Đúng", "dừng" and "đừng" fold
# to the same letters, and "đã" to the same as "dạ", so none of them is accepted beside the command.
_CONFIRM_TURN = re.compile(r'(?:(?:ok|oke|vang)[,.]?\s+)?(?:(?:toi|minh|em)\s+)?xac nhan'
                           r'(?:\s+(?:toa|danh sach|toa thuoc|danh sach thuoc)(?:\s+(?:nay|tren))?)?(?:\s+(?:nhe|nha|a))?')


def _whole_turn(text: str) -> str:
    return ' '.join(fold(text.strip()).rstrip('.!? ').split())


def thanks(text: str) -> bool:
    return bool(_THANKS_TURN.fullmatch(_whole_turn(text)))


# G9.5.1: "Rồi, xác nhận", "đúng hết rồi, xác nhận giúp mình". Compared with their accents, because "đúng" (right), "dừng" and
# "đừng" (stop, do not), or "dạ" (yes) and "đã" (already), are the same without them: a bare "dung" or "da" is not accepted.
# The command itself is still required, and any other word (a medicine, a number, "nhưng", "chưa", "lại") leaves the turn unread here.
_AGREES = (r'(?:r(?:ồ|o)i|ờ|ờm|yes|đồng ý|dong y|đủ rồi|nhất trí|chắc (?:chắn )?rồi|ừ|ừm|ừa|uh|uhm|vâng|vang|dạ|dạ vâng|ok|oke|okay|okie|okê|đúng(?: (?:hết|cả|vậy|thế|đó|rồi|y))*|chuẩn(?: (?:hết|luôn|rồi|đó))*|chuan(?: roi)?|chính xác(?: rồi)?|chinh xac(?: roi)?'
           r'|(?:được|đc|duoc|dc)(?: (?:rồi|roi))?|tốt(?: rồi)?|xong(?: rồi| roi)?|vậy|thế|chốt|chot|quay lại|(?:bây |bay )?gi(?:ờ|o)(?: thì| thi)?|h thì|(?:danh sách |toa |đơn )(?:này )?đúng(?: (?:hết|cả|rồi))*)')
_LEAD = re.compile(rf'(?:{_AGREES}(?: (?:ạ|nhé|nha|bạn|đó))?[,.!;]*\s+)*(?:(?:thì |vậy |cho )?(?:tôi|toi|mình|minh|em)(?: (?:xin|đồng ý))?\s+)?')
_AFTER_CONFIRM = re.compile(r'(?:\s*,?\s+(?:(?:cả |ca |hết |het |toàn bộ |tất cả |tat ca )?(?:toa|danh sách|danh sach|toa thuốc|toa thuoc|danh sách thuốc|danh sach thuoc)(?: (?:này|nay|trên|tren|đó))?|hết|tất cả|tat ca|đúng(?: (?:hết|rồi))*|luôn|luon|đi|di'
                            r'|giúp|giup|giùm|gium|hộ|dùm|cho|tôi|toi|mình|minh|em|bạn|ban|bot|tiểu bạch|nhé|nhe|nha|ạ|a|đó|vậy|(?:được|đc|duoc|dc) (?:rồi|roi)))*')
_COMMAND = re.compile(r'x(?:á|a)c nh(?:ậ|a|â)n(?!\w)')


def after_agreeing(text):
    """The turn from its command on, when only words of agreement stand before it ("Rồi, xác nhận …"), else ``None``."""
    value = ' '.join(unicodedata.normalize('NFC', text).casefold().split()).rstrip('.! ')
    lead = _LEAD.match(value)
    return value[lead.end():] if '?' not in value and _COMMAND.match(value, lead.end()) else None


def is_confirmation(text: str, *, pending=False) -> bool:
    """An explicit, complete typed confirmation of the displayed list; never a question or a partial one.

    ``pending``: an unchanged list is on screen and waits for this answer. Only then may words of agreement stand around the command."""
    if '?' not in text and bool(_CONFIRM_TURN.fullmatch(_whole_turn(text))):
        return True
    rest = after_agreeing(text) if pending else None
    return rest is not None and bool(_AFTER_CONFIRM.fullmatch(rest, _COMMAND.match(rest).end()))


_DECLINES = re.compile(r'(?:(?:thôi|thoi|à|a|ừ|ờ|ok|oke|ấy|nhưng|mà|dạ|vâng|bạn|tôi|mình|em|toi|minh|chưa|khoan|khoan đã|từ từ|không)[,.]? )*(?:đừng|dừng|khoan(?: đã| hãy| hãng)?|khoan|chưa(?: (?:muốn|cần|vội))?|chua(?: (?:muon|can))?|không(?: (?:muốn|cần))?|khong(?: (?:muon|can))?|dung(?: co)?|ko|hãy khoan)'
                       r'(?: (?:có|vội|voi|được|đc))* (?:xác nhận|xac nhan|lưu|luu)(?: (?:vội|voi|đã|da|nhé|nhe|nha|ạ|a|đâu|dau|gì|gi|hết|bây giờ|lúc này|danh sách|toa))*[ .!]*')


def declines_confirmation(text: str) -> bool:
    """"Đừng xác nhận vội", "khoan, chưa lưu": a whole turn that asks to wait. It changes nothing (G9.5.1)."""
    value = ' '.join(unicodedata.normalize('NFC', text).casefold().replace(',', ' ').split())
    return '?' not in text and bool(_DECLINES.fullmatch(value))


def application_help(text: str) -> bool:
    """Only whole-turn greetings/capability questions; mixed medical turns fall through."""
    value = ' '.join(fold(text.strip()).rstrip('.!?').split())
    return bool(_HELP_TURN.fullmatch(value))


def detect(text: str, understanding: Understanding) -> list[Intent]:
    if application_help(text) and not understanding.medications:
        return [Intent.APP_HELP]
    normalized = fold(text)
    # Attribute labels describe an intake form as well as a reference question.
    # Require a question/request signal when the user is reporting medication use.
    report = bool(re.search(CUES[Intent.ADD_MEDICATION], normalized) or record_request_marker(text))
    question = bool(re.search(r'\b(?:bao nhieu|la gi|the nao|cho biet|hoi|tra cuu|nhan dien|dinh danh|xac dinh thuoc)\b', normalized)
                    or '?' in text)
    result = [intent for intent, cue in CUES.items() if re.search(cue, normalized)
              and not (intent == Intent.MEDICATION_QA and report and not question)]
    if record_request_marker(text) and Intent.ADD_MEDICATION not in result:
        result.append(Intent.ADD_MEDICATION)
    if (Intent.APP_HELP in result and Intent.ADD_MEDICATION in result and
            not re.search(r"\b(?:dang (?:uong|dung)|duoc ke|bac si ke|ghi (?:thuoc|nhan))\b", fold(text)) and
            not record_request_marker(text)):
        result.remove(Intent.ADD_MEDICATION)
    for candidate in understanding.intents:
        if candidate.intent == Intent.MEDICATION_QA and report and not question:
            continue
        if candidate.intent not in result:
            result.append(candidate.intent)
    if question and not report and not record_request_marker(text) and Intent.MEDICATION_QA in result:
        result = [intent for intent in result if intent != Intent.ADD_MEDICATION]
    if understanding.medications and not result:
        result.append(Intent.ADD_MEDICATION)
    return [i for i in result if i != Intent.UNKNOWN] or [Intent.UNKNOWN]


def complete_intents(text: str, understanding: Understanding) -> Understanding:
    """Expose the same grounded intake/routing semantics to CLI and chatbot.

    Call only after schema/source validation. ADD_MEDICATION covers reported or
    prescribed medication data as well as explicit record requests. The latter
    get a source-backed prefix; neither is authorization to persist or confirm.
    """
    marker = record_request_marker(text)
    existing = {candidate.intent: candidate for candidate in understanding.intents}
    candidates = []
    for intent in detect(text, understanding):
        if intent == Intent.UNKNOWN:
            continue
        candidate = existing.get(intent) or IntentCandidate(intent=intent, evidence_text=text)
        if intent == Intent.ADD_MEDICATION:
            candidate = candidate.model_copy(update={
                "record_request_raw": marker,
                "evidence_text": text if marker else candidate.evidence_text,
            })
        candidates.append(candidate)
    result = understanding.model_copy(update={"intents": candidates})
    return result.model_copy(update={"dialogue_act": dialogue_act(text, result)})


def clarification_required(intents: list[Intent], understanding: Understanding) -> bool:
    return understanding.ambiguous or intents == [Intent.UNKNOWN]


def requested_workflows(intents: list[Intent]) -> list[str]:
    return [name for name in ("MEDICATION_INTAKE", "SAFETY_REQUEST", "Q_AND_A")
            if name in {WORKFLOWS.get(i) for i in intents}]


def explicit_backend_action(text: str) -> str | None:
    """Bounded user request for the confirmed list; an LLM intent is not authority.

    Questions, negations, embedded commands and separately named drug targets do
    not authorize execution. Other wordings can use the explicit action DTO/CLI.
    """
    value = fold(text.strip().rstrip('.!?'))
    prefix = r'(?:(?:vui long|hay|toi muon|yeu cau|xin)\s+)?'
    target = r'(?:\s+(?:cac thuoc|thuoc|danh sach thuoc|danh sach)(?:\s+(?:nay|da xac nhan))?)?'
    if re.fullmatch(prefix + r'(?:nhan dien|dinh danh|xac dinh thuoc)' + target, value):
        return 'IDENTIFY'
    if re.fullmatch(prefix + r'(?:kiem tra tuong tac|danh gia tuong tac|danh gia an toan)' + target, value):
        return 'ASSESS'
    return None


def dialogue_act(text: str, value: Understanding) -> DialogueAct:
    normalized = fold(text.strip().rstrip('.!'))
    intents = {item.intent for item in value.intents}
    if is_confirmation(text):
        return DialogueAct.CONFIRM
    if normalized in {'huy', 'huy yeu cau'}:
        return DialogueAct.CANCEL
    if re.search(r'\b(?:sua|dinh chinh|thay lai)\b', normalized):
        return DialogueAct.CORRECT
    if record_request_marker(text):
        return DialogueAct.REQUEST_ACTION
    if intents & {Intent.MEDICATION_QA, Intent.APP_HELP, Intent.CHECK_INTERACTION}:
        return DialogueAct.ASK_QUESTION
    if intents & {Intent.CREATE_REMINDER, Intent.VIEW_MEDICATIONS, Intent.GENERATE_PATIENT_SUMMARY}:
        return DialogueAct.REQUEST_ACTION
    return DialogueAct.PROVIDE_INFO if value.medications else DialogueAct.UNKNOWN
