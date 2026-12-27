"""Voice input: audio -> raw_transcript + confidence_score (chỉ STT, không bóc tách).
"""
from __future__ import annotations

import base64
import binascii
import ctypes
import io
import logging
import math
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Protocol

from ..manual_input.text_utils import normalize

logger = logging.getLogger(__name__)

MAX_DURATION_S = 30.0
MAX_AUDIO_BYTES = 15 * 1024 * 1024
SAMPLE_RATE = 16000
_SILENCE_RMS = 1e-4
# G8.4: context for Vietnamese speech, so that "năm trăm, năm trăm miligam" is written "500, 500mg" and short
# answers are heard as words. It deliberately contains no medicine name: a name in the prompt gets written even
# when another medicine was said.
PROMPT_VI = ('Bác sĩ kê cho tôi thuốc 500, 500mg, viên nén. Tôi đang uống thuốc 20, 20mg, viên nang, mỗi sáng 1 viên. '
             'Sửa thuốc 1 thành 10mg. Xác nhận. Không rõ. Hủy yêu cầu.')
_MAX_NO_SPEECH = 0.6     # Real speech stayed below 0.55 in the G8.4 measurements, hums and noise above 0.7.
_MIN_AGREEMENT = 0.5     # Below this, two readings of one recording are different sentences.


class VoiceInputError(Exception):
    """code: INVALID_AUDIO | AUDIO_TOO_LONG | NO_SPEECH_DETECTED | ASR_UNAVAILABLE"""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ASRResult:
    text: str
    confidence: float | None  # 0.0 - 1.0; None nếu engine không cung cấp
    unsure_numbers: tuple[str, ...] = ()  # số mà hai lần nghe không khớp; người dùng phải kiểm tra
    other_reading: str = ''  # bản nghe thứ hai nếu khác; chỉ dùng để gợi ý tên thuốc, không bao giờ tự thay vào


class ASREngine(Protocol):
    def transcribe(self, audio: bytes, language: str) -> ASRResult: ...


def whisper_language(language: str) -> str:
    """'vi-VN' -> 'vi'."""
    return language.split("-")[0].strip().lower()


def confidence_from_segments(segments) -> float | None:
    """exp(avg_logprob) trung bình có trọng số theo độ dài đoạn, kẹp vào [0, 1]."""
    total = weighted = 0.0
    for s in segments:
        w = max(float(s.end) - float(s.start), 1e-3)
        weighted += float(s.avg_logprob) * w
        total += w
    if total == 0:
        return None
    return round(min(1.0, max(0.0, math.exp(weighted / total))), 4)


def _gpu_ready() -> bool:
    """False on Windows with an NVIDIA card but without the CUDA libraries.

    Whisper would then choose the card and wait for ever instead of raising an error.
    """
    if sys.platform != 'win32':
        return True
    try:
        ctypes.WinDLL('cublas64_12.dll')
    except OSError:
        return False
    return True


def _is_gpu_runtime_error(error: Exception) -> bool:
    text = str(error).lower()
    return any(key in text for key in ("cublas", "cudnn", "cuda"))


_DIGIT = {'một': 1, 'mốt': 1, 'hai': 2, 'ba': 3, 'bốn': 4, 'tư': 4, 'năm': 5, 'lăm': 5, 'sáu': 6, 'bảy': 7, 'tám': 8, 'chín': 9}
_D = '(?:' + '|'.join(_DIGIT) + ')'
_SPELLED = re.compile(rf'(?<!\w)(?:(?P<h>{_D}) trăm(?: (?:lẻ|linh) (?P<o>{_D}))?(?: (?P<ht>{_D}) mươi(?: (?P<hu>{_D}))?)?'
                      rf'|(?P<t>{_D}) mươi(?: (?P<u>{_D}))?|(?P<ten>mười)(?: (?P<tu>{_D}))?|(?P<d>{_D}))(?!\w)')


def _value(m: re.Match) -> str:
    v = {k: _DIGIT.get(x, 0) for k, x in m.groupdict(default='').items()}
    return str(100 * v['h'] + v['o'] + 10 * (v['ht'] + v['t']) + v['hu'] + v['u'] + (10 + v['tu'] if m['ten'] else 0) + v['d'])


_UNIT_WORDS = re.compile(r'\b(?:milligrams?|mi ?ligrams?|m[iy]\s?l[iy]\s?g[ao]r?a?m)\b')


def _words(text: str) -> list[str]:
    # Number words are read before accents are dropped: "bốn" is a number, "bôn" may be half a medicine name.
    text = _SPELLED.sub(_value, ' '.join(text.lower().split()))
    return re.findall(r'\d+|[^\W\d_]+', _UNIT_WORDS.sub('mg', normalize(text)))


_PROMPT_WORDS = frozenset(w for w in _words(PROMPT_VI) if not w.isdigit()) | {'trua', 'chieu', 'phim', 'bao', 'buoi', 'ngay'}


def repeats_prompt(text: str) -> bool:
    """True when every word also stands in the prompt: said by the user, or invented by Whisper from noise."""
    return all(w.isdigit() or w in _PROMPT_WORDS for w in _words(text))


def same_sentence(text: str, unprompted: str) -> bool:
    """Whether a reading made without the prompt supports the prompted one and lost nothing."""
    from rapidfuzz.distance import Levenshtein
    a, b = ''.join(_words(text)), ''.join(_words(unprompted))
    return Levenshtein.normalized_similarity(a, b) >= _MIN_AGREEMENT and len(b) <= 1.3 * len(a) + 2


def loses_words(text: str, unprompted: str) -> bool:
    """The prompted reading dropped words, usually the medicine name ("... Ader's Fadin 5, 5 mg" -> "... 5, 5mg")."""
    own, other = (sum(len(w) for w in _words(t) if not w.isdigit() and w not in _PROMPT_WORDS) for t in (text, unprompted))
    short = len(_words(text)) <= 3 and same_sentence(text, unprompted)  # "Viên nang" heard as "Việt Nam"
    return other >= 5 and own < 0.4 * other and not short


def _numbers(text: str) -> tuple[set[str], set[str]]:
    """(written in digits, spelled in words), as digit strings."""
    digits = {n.replace(',', '.') for n in re.findall(r'\d+(?:[.,]\d+)?', text)}
    return digits, {_value(m) for m in _SPELLED.finditer(' '.join(text.lower().split()))}


def differing_numbers(text: str, unprompted: str) -> tuple[str, ...]:
    """Numbers one reading has and the other lacks. A wrong strength looks as ordinary as a right one, so it is reported."""
    (a, a_words), (b, b_words) = _numbers(text), _numbers(unprompted)
    return tuple(sorted((a - b - b_words) | (b - a - a_words), key=float))


# Whisper learned from video subtitles and writes these closing lines when it hears only noise.
_SUBTITLE = re.compile(r'subscribe|ghiền mì gõ|đăng ký (?:cho )?kênh|video hấp dẫn|(?:theo dõi|xem) (?:video|kênh)|hẹn gặp lại (?:các bạn|quý vị)', re.I)
# The only words of such lines. Any other word, first of all a medicine name, keeps the sentence for the user to review.
_SUBTITLE_WORDS = frozenset(
    'hãy subscribe cho kênh ghiền mì gõ để không bỏ lỡ những video hấp dẫn cảm ơn các bạn đã theo dõi và xem đăng ký like share '
    'hẹn gặp lại trong tiếp sau quý vị nhé mới nhất của mình chúng tôi nhiều hơn nữa ở lần chào tạm biệt'.split())


def _without_subtitles(text: str) -> str:
    """The text without the sentences that consist of subtitle words only."""
    sentences = re.split(r'(?<=[.!?…])\s+', text.strip())
    return ' '.join(x for x in sentences if not (_SUBTITLE.search(x) and set(re.findall(r'\w+', x.lower())) <= _SUBTITLE_WORDS))


@dataclass(frozen=True)
class _Heard:
    """A piece of speech after the subtitle lines were taken out."""
    text: str
    start: float
    end: float
    avg_logprob: float


class WhisperASR:
    """faster-whisper chạy local. Import và nạp model lười (lần gọi đầu tiên)."""

    def __init__(self, model_size: str = "small", device: str = "auto",
                 compute_type: str = "int8", max_duration_s: float = MAX_DURATION_S,
                 model=None):
        self.model_size, self.device, self.compute_type = model_size, device, compute_type
        self.max_duration_s = max_duration_s
        self._model = model

    def _get_model(self):
        if self._model is None:
            if self.device == 'auto' and not _gpu_ready():
                self.device = 'cpu'
            try:
                from faster_whisper import WhisperModel
            except ImportError as e:
                raise VoiceInputError("ASR_UNAVAILABLE", "chưa cài faster-whisper (pip install faster-whisper)") from e
            try:
                self._model = WhisperModel(self.model_size, device=self.device, compute_type=self.compute_type,
                                           num_workers=2)  # hai lần nghe chạy song song, dùng chung trọng số
            except Exception as e:  # lần đầu cần mạng để tải model; lỗi thiếu RAM/GPU, v.v.
                logger.exception("Không nạp được model Whisper")
                raise VoiceInputError("ASR_UNAVAILABLE", f"không nạp được model '{self.model_size}' ({type(e).__name__})") from e
        return self._model

    @staticmethod
    def _decode(audio: bytes):
        try:
            from faster_whisper.audio import decode_audio
        except ImportError as e:
            raise VoiceInputError("ASR_UNAVAILABLE", "chưa cài faster-whisper (pip install faster-whisper)") from e
        return decode_audio(io.BytesIO(audio), sampling_rate=SAMPLE_RATE)

    def _decode_speech(self, samples, language: str, prompt: str | None) -> list:
        segments, _ = self._get_model().transcribe(
            samples, language=language, vad_filter=True,
            beam_size=5, condition_on_previous_text=False, initial_prompt=prompt,
        )
        # generator lười: lỗi GPU nổ ở đây. Đoạn có vẻ không phải tiếng nói bị bỏ, không ghi thành chữ.
        heard = (_Heard(_without_subtitles(s.text), s.start, s.end, s.avg_logprob) for s in segments
                 if getattr(s, 'no_speech_prob', 0.0) <= _MAX_NO_SPEECH)
        return [s for s in heard if s.text]

    def _run(self, samples, language: str) -> ASRResult:
        """The chosen reading, the numbers on which the two disagree, and the other reading."""
        language = whisper_language(language)
        if language != 'vi':
            segments = self._decode_speech(samples, language, None)
            return ASRResult(' '.join(s.text.strip() for s in segments), confidence_from_segments(segments))
        self._get_model()
        # The prompt makes strengths and short answers much more reliable, but Whisper can also copy it: from noise
        # ("Thuốc 20mg, viên nang, mỗi sáng 1 viên") or over a name it did not catch. Both look like a real dose,
        # so a second reading without the prompt has to support the first.
        with ThreadPoolExecutor(2) as pool:
            prompted, plain = pool.map(lambda prompt: self._decode_speech(samples, language, prompt), (PROMPT_VI, None))
        text, other = (' '.join(s.text.strip() for s in segments) for segments in (prompted, plain))
        if not text or loses_words(text, other) or (repeats_prompt(text) and not same_sentence(text, other)):
            chosen, rejected = other, '' if repeats_prompt(text) else text
        else:
            chosen, rejected = text, other
        # Whisper is often sure of one wrong reading but rarely of both, so the lower value says more (G8.5).
        sure = [c for c in map(confidence_from_segments, (prompted, plain)) if c is not None]
        return ASRResult(chosen, min(sure, default=None), differing_numbers(text, other) if text and other else (),
                         rejected if rejected != chosen else '')

    def transcribe(self, audio: bytes, language: str) -> ASRResult:
        try:
            samples = self._decode(audio)
        except VoiceInputError:
            raise
        except Exception as e:  # PyAV ném nhiều loại lỗi khác nhau với dữ liệu hỏng
            logger.exception("Không giải mã được âm thanh")
            raise VoiceInputError(
                "INVALID_AUDIO",
                f"không giải mã được âm thanh, cần WAV/WebM hợp lệ ({type(e).__name__}: {str(e)[:120]})",
            ) from e

        duration = len(samples) / SAMPLE_RATE
        if duration > self.max_duration_s:
            raise VoiceInputError("AUDIO_TOO_LONG", f"{duration:.1f}s > {self.max_duration_s:.0f}s")
        if duration == 0 or float((samples ** 2).mean() ** 0.5) < _SILENCE_RMS:
            raise VoiceInputError("NO_SPEECH_DETECTED", "không có tiếng nói")

        try:
            try:
                result = self._run(samples, language)
            except RuntimeError as error:
                # device="auto" chọn CUDA khi có GPU NVIDIA, nhưng Windows thường thiếu
                # cuBLAS/cuDNN; lỗi chỉ lộ ra khi encoder chạy. Chuyển hẳn sang CPU.
                if self.device == "cpu" or not _is_gpu_runtime_error(error):
                    raise
                logger.warning("Whisper GPU không dùng được (%s); chuyển sang CPU", str(error)[:120])
                self.device, self.compute_type, self._model = "cpu", "int8", None
                result = self._run(samples, language)
        except VoiceInputError:
            raise
        except Exception as error:
            logger.warning('Whisper inference unavailable (%s)', type(error).__name__)
            raise VoiceInputError('ASR_UNAVAILABLE', 'Không nhận dạng được; hãy thử lại') from error
        if not result.text:
            raise VoiceInputError("NO_SPEECH_DETECTED", "không nhận diện được lời nói")
        return result


def _to_bytes(audio_payload: bytes | str) -> bytes:
    if isinstance(audio_payload, str):
        data = audio_payload.strip()
        if data.startswith("data:") and "," in data:  # data URI từ trình duyệt
            data = data.split(",", 1)[1]
        try:
            audio = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError) as e:
            raise VoiceInputError("INVALID_AUDIO", "base64 không hợp lệ") from e
    elif isinstance(audio_payload, (bytes, bytearray)):
        audio = bytes(audio_payload)
    else:
        raise VoiceInputError("INVALID_AUDIO", "audio_payload phải là bytes hoặc chuỗi base64")
    if not audio:
        raise VoiceInputError("INVALID_AUDIO", "audio rỗng")
    if len(audio) > MAX_AUDIO_BYTES:
        raise VoiceInputError("INVALID_AUDIO", f"audio vượt quá {MAX_AUDIO_BYTES // (1024 * 1024)} MB")
    return audio


# core function
def transcribe_voice(audio_payload: bytes | str, language: str = "vi-VN",
                     engine: ASREngine | None = None) -> dict:
    """audio (bytes hoặc base64, <= 30s) -> {"raw_transcript": str, "confidence_score": float | None}.

    "unsure_numbers" is added only when two readings of the audio disagree on a number, "other_reading" (the one not
    chosen) only when it differs."""
    if not isinstance(language, str) or not language.strip():
        raise VoiceInputError("INVALID_AUDIO", "language không hợp lệ")
    audio = _to_bytes(audio_payload)
    result = (engine or WhisperASR()).transcribe(audio, language)
    text = result.text.strip()
    if not text:
        raise VoiceInputError("NO_SPEECH_DETECTED", "không nhận diện được lời nói")
    return {"raw_transcript": text, "confidence_score": result.confidence,
            **({"other_reading": result.other_reading} if result.other_reading else {}),
            **({"unsure_numbers": list(result.unsure_numbers)} if result.unsure_numbers else {})}
