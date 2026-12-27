import { useState } from "react";
import { Check, Phone } from "lucide-react";
import type { VoiceHint, VoicePreview } from "./api";
import { Notice } from "./components";

/** Below this the recognizer itself was unsure of the sentence. */
const LOW_CONFIDENCE = 0.5;
/** Clear wording for each server code; the code itself is never shown. */
export const voiceErrors: Record<string, string> = {
  NO_SPEECH_DETECTED: "Chưa nghe rõ lời nói. Hãy nói gần micro hơn ở nơi yên tĩnh, hoặc gõ chữ.",
  AUDIO_TOO_LONG: "Âm thanh dài quá 30 giây. Hãy nói từng thuốc một rồi gửi.",
  INVALID_AUDIO: "Không đọc được tệp âm thanh này. Hãy thu lại hoặc chọn tệp khác.",
  ASR_UNAVAILABLE: "Tạm thời chưa chuyển được giọng nói thành chữ. Hãy thử lại sau hoặc gõ chữ.",
};

type Choice = { option: string } | "kept";

/** A name that is registered, but not with the strength that was heard: one of the two was probably misheard. */
function StrengthNote({ hint, name }: { hint: VoiceHint; name: string }) {
  const strengths = hint.other_strengths?.[name];
  return strengths?.length ? <p className="voice-low">Danh mục chỉ có {name} loại {strengths.map(value => `${value.replace(".", ",")}mg`).join(", ")}. Hãy xem lại tên và hàm lượng trên hộp thuốc.</p> : null;
}

function Hint({ hint, choice, onChoose, onUndo, disabled }: {
  hint: VoiceHint; choice?: Choice; onChoose: (choice: Choice) => void; onUndo: () => void; disabled: boolean;
}) {
  if (choice && choice !== "kept") return <li><Check size={16} aria-hidden="true" /> Bạn đã chọn <strong>{choice.option}</strong> thay cho “{hint.heard}”.{" "}
    <button type="button" className="text-button" disabled={disabled} onClick={onUndo}>Hoàn tác</button><StrengthNote hint={hint} name={choice.option} /></li>;
  if (hint.kind === "COMMAND") return <li><p>Nghe được “{hint.heard}”. Có phải bạn muốn nói:</p>
    <div className="voice-options">{hint.options.map(option => <button key={option} type="button" className="button secondary" disabled={disabled} onClick={() => onChoose({ option })}>{option}</button>)}</div></li>;
  if (hint.in_catalog) return <li><strong>{hint.heard}</strong>: có tên này trong danh mục. Hãy so với tên trên hộp thuốc của bạn.<StrengthNote hint={hint} name={hint.heard} /></li>;
  if (!hint.options.length || choice === "kept") return <li><strong>{hint.heard}</strong>: chưa thấy tên này trong danh mục. Hãy so với hộp thuốc và sửa lại nếu sai.</li>;
  return <li><p>Nghe được “<strong>{hint.heard}</strong>”, chưa có trong danh mục. Có phải thuốc của bạn là:</p>
    <div className="voice-options" role="group" aria-label={`Chọn tên cho “${hint.heard}”`}>
      {hint.options.map(option => <button key={option} type="button" className="button secondary" disabled={disabled} onClick={() => onChoose({ option })}>{option}</button>)}
      <button type="button" className="text-button" disabled={disabled} onClick={() => onChoose("kept")}>Không phải các tên này</button>
    </div></li>;
}

/** The transcript changes only when the user types in it or picks a suggested name. */
export function VoiceReview({ preview, text, onText, busy, previous, onRestore, onSubmit, onDiscard }: {
  preview: VoicePreview & { draft: NonNullable<VoicePreview["draft"]> }; text: string; onText: (text: string) => void; busy: boolean;
  previous: string; onRestore: () => void; onSubmit: () => void; onDiscard: () => void;
}) {
  const { draft } = preview;
  const [choices, setChoices] = useState<Record<string, Choice | undefined>>({});
  const chosen = (hint: VoiceHint) => { const choice = choices[hint.heard]; return choice && (choice === "kept" || text.includes(choice.option)) ? choice : undefined; };
  // A hint about words the user has already rewritten says nothing about the new text.
  const hints = (preview.hints || []).filter(hint => text.includes(hint.heard) || (chosen(hint) && chosen(hint) !== "kept"));
  const open = hints.filter(hint => hint.kind === "NAME" && !hint.in_catalog && !chosen(hint)).length;
  const set = (hint: VoiceHint, choice?: Choice) => setChoices(value => ({ ...value, [hint.heard]: choice }));
  return <section aria-label="Xem và sửa transcript" className="voice-review">
    <h2>Xem lại lời nói</h2>
    {preview.emergency_text && <Notice tone="danger"><p role="alert" className="voice-emergency">{preview.emergency_text}</p><a className="button" href="tel:115"><Phone size={18} /> Gọi 115</a></Notice>}
    {draft.confidence_score !== null && draft.confidence_score < LOW_CONFIDENCE && <p className="voice-low">Mình nghe chưa rõ câu này. Hãy đọc kỹ và sửa lại, hoặc thu âm lần nữa.</p>}
    {!!draft.unsure_numbers?.length && <p className="voice-low">Con số trong câu này nghe chưa chắc ({draft.unsure_numbers.join(" hay ")}). Hãy so hàm lượng và số viên với hộp thuốc trước khi gửi.</p>}
    <details><summary>Nội dung nghe được</summary><p data-testid="raw-transcript">{draft.raw_transcript}</p></details>
    <label className="field">Bản chép lời để gửi<textarea aria-label="Bản chép lời để gửi" value={text} disabled={busy} onChange={event => onText(event.target.value)} maxLength={12000} /></label>
    {hints.length > 0 && <div className="voice-hints" role="group" aria-label={hints[0].kind === "NAME" ? "Kiểm tra tên thuốc" : "Kiểm tra câu lệnh"}>
      <ul>{hints.map(hint => <Hint key={hint.heard} hint={hint} choice={chosen(hint)} disabled={busy}
        onChoose={choice => { if (choice !== "kept") onText(text.replace(hint.heard, () => choice.option)); set(hint, choice); }}
        onUndo={() => { const choice = chosen(hint); if (choice && choice !== "kept") onText(text.replace(choice.option, () => hint.heard)); set(hint); }} />)}</ul>
      {open > 0 && <p>Tên gợi ý chỉ dựa trên âm gần giống nên có thể sai. Chỉ chọn khi đúng với tên trên hộp thuốc.</p>}
    </div>}
    {!preview.emergency_text && <p className="voice-check">Trước khi gửi, hãy đọc lại tên thuốc, hàm lượng và số viên.</p>}
    <div className="voice-review-actions"><button className="button" disabled={busy || !text.trim()} onClick={onSubmit}>Xác nhận và gửi</button>
      <button className="button secondary" disabled={busy} onClick={onDiscard}>Bỏ bản chép lời này</button>
      {previous && previous !== text && <button className="text-button" type="button" disabled={busy} onClick={onRestore}>Dùng lại bản chép trước</button>}</div>
  </section>;
}
