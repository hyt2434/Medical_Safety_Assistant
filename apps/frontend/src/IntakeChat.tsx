import { useEffect, useRef, useState } from "react";
import type { KeyboardEvent, ReactNode } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, History, Mic, Phone, Search, Send, ShieldCheck, Square, Volume2 } from "lucide-react";
import { Badge, Card, CardHeading, Notice } from "./components";
import { TieuBachAvatar } from "./TieuBach";
import type { DisplayBlock, IntakeDetails } from "./api";
import { MedicationCard } from "./MedicationCard";

/** Enter sends and Shift+Enter adds a line. Enter that ends a Vietnamese IME composition stays with the keyboard. */
export function sendOnEnter(event: KeyboardEvent<HTMLTextAreaElement>, send: () => void) {
  if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing || event.keyCode === 229) return;
  event.preventDefault();
  if (!event.repeat) send();
}

// The server stores a pressed button as its action code.
const actionNames: Record<string, string> = { ASSESS: "Kiểm tra tương tác", IDENTIFY: "Nhận diện thuốc" };
const shownText = (item: IntakeDetails["messages"][number]) =>
  item.role === "USER" && actionNames[item.text_content || ""] || item.text_content || "";

/** Natural Vietnamese progress for one pending answer; wording changes with the elapsed time only. */
export function waitingText(seconds: number, assistantState = "unknown") {
  if (seconds < 4) return assistantState === "warming"
    ? "Tiểu Bạch đang khởi động. Câu trả lời đầu tiên có thể mất khoảng nửa phút…"
    : "Tiểu Bạch đang soạn câu trả lời…";
  if (seconds < 12) return "Tiểu Bạch đang đọc kỹ câu hỏi và đối chiếu nguồn thông tin…";
  if (seconds < 30) return "Vẫn đang xử lý. Lần hỏi đầu tiên sau khi khởi động thường lâu hơn một chút…";
  return "Câu này cần nhiều thời gian hơn bình thường. Bạn có thể chờ thêm hoặc bấm “Dừng chờ”.";
}

function PendingReply({ text, since, assistantState, onCancel }: { text: string; since: number; assistantState?: string; onCancel?: () => void }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const timer = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(timer); }, []);
  const seconds = Math.max(0, Math.floor((now - since) / 1000));
  return <>
    <div className="chat-message user pending"><small>Bạn (đang gửi)</small><p style={{ whiteSpace: "pre-wrap" }}>{text}</p></div>
    <div className="chat-message assistant pending" role="status" aria-live="polite">
      <small>Tiểu Bạch</small>
      <p><span className="typing-dots" aria-hidden="true"><i /><i /><i /></span>{waitingText(seconds, assistantState)}</p>
      {onCancel && <button type="button" className="text-button" onClick={onCancel}><Square size={14} /> Dừng chờ</button>}
    </div>
  </>;
}

/** Original chat layout, with exchanges owned by Core rather than local demo replies. */
export function IntakeChat({ messages, blocks = [], value, onChange, onSend, disabled, voiceOpen, voicePanel, onToggleVoice, voiceToggleDisabled,
  pending = null, onCancel, assistantState, hasResult = false }: {
  messages: IntakeDetails["messages"]; blocks?: DisplayBlock[]; value: string; onChange: (value: string) => void;
  onSend: (text: string) => void; disabled: boolean;
  voiceOpen: boolean; voicePanel: ReactNode; onToggleVoice: () => void; voiceToggleDisabled: boolean;
  pending?: { text: string; since: number } | null; onCancel?: () => void; assistantState?: string; hasResult?: boolean;
}) {
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState("");
  const [speechError, setSpeechError] = useState("");
  const scroll = useRef<HTMLDivElement>(null), input = useRef<HTMLTextAreaElement>(null), typing = useRef(false);
  const exchanges = messages.filter(item => ["USER", "ASSISTANT"].includes(item.role));
  const questions = exchanges.filter(item => item.role === "USER");
  // Blocks are persisted on each assistant message, so chips and the 115 action survive a reload.
  const lastAssistant = [...exchanges].reverse().find(item => item.role === "ASSISTANT");
  const latestBlocks = lastAssistant?.display_blocks?.length ? lastAssistant.display_blocks : blocks;
  const blocksOf = (item: IntakeDetails["messages"][number]) => (item === lastAssistant ? latestBlocks : item.display_blocks) || [];
  const isEmergency = (items?: DisplayBlock[]) => (items || []).some(block => block.type === "warning" && block.level === "emergency");
  const chips = latestBlocks.flatMap(block => block.type === "chips" ? block.options || [] : []).slice(0, 6);
  // Open the newest answer at its first line: that is where a warning's severity stands.
  const lastQuestion = exchanges.reduce((last, item, index) => item.role === "USER" ? index : last, -1);
  const answerId = exchanges[lastQuestion + 1]?.id;
  useEffect(() => {
    const box = scroll.current, answer = answerId ? document.getElementById(`chat-${answerId}`) : null;
    if (!box) return;
    const top = pending || !answer ? box.scrollHeight
      : box.scrollTop + answer.getBoundingClientRect().top - box.getBoundingClientRect().top - 12;
    box.scrollTo({ top });
  }, [messages, pending, answerId]);
  // The box is locked while an answer is prepared; give the cursor back to someone who sent with Enter.
  useEffect(() => { if (!disabled && typing.current) { typing.current = false; input.current?.focus({ preventScroll: true }); } }, [disabled]);
  function send(fromKeyboard: boolean) {
    if (disabled || !value.trim()) return;
    typing.current = fromKeyboard;
    onSend(value);
  }
  useEffect(() => () => { if ("speechSynthesis" in window) speechSynthesis.cancel(); }, []);
  function read(text: string) {
    if (!("speechSynthesis" in window)) { setSpeechError("Trình duyệt chưa hỗ trợ đọc văn bản."); return; }
    speechSynthesis.cancel();
    const speech = new SpeechSynthesisUtterance(text); speech.lang = "vi-VN";
    speech.onerror = () => setSpeechError("Không thể đọc nội dung. Bạn có thể đọc trực tiếp trên màn hình.");
    speechSynthesis.speak(speech);
  }
  return <div className="chat-layout">
    <section className={`chat-panel${voiceOpen ? " chat-panel-with-voice" : ""}`}>
      <div className="chat-panel-header"><span className="icon-tile"><TieuBachAvatar compact /></span><div><strong>Tiểu Bạch, trợ lý thuốc</strong></div><ShieldCheck size={22} /></div>
      <div className="chat-messages" ref={scroll} role="log" aria-label="Hội thoại đã lưu" aria-live="polite">
        {!exchanges.length && <div className="chat-message assistant"><small>Tiểu Bạch</small><p>Bạn muốn hỏi gì về thuốc?</p></div>}
        {exchanges.map(item => <div key={item.id} id={`chat-${item.id}`} tabIndex={-1} className={`chat-message ${item.role === "USER" ? "user" : "assistant"}${selected === item.id ? " selected" : ""}`}>
          <small>{item.role === "USER" ? "Bạn" : "Tiểu Bạch"}</small><p style={{ whiteSpace: "pre-wrap" }}>{shownText(item)}</p>
          {item.role === "ASSISTANT" && blocksOf(item).filter(block => block.type === "medication_card").slice(0, 3).map((block, index) =>
            <MedicationCard key={index} block={block} />)}
          {item.role === "ASSISTANT" && isEmergency(blocksOf(item)) &&
            <a className="button" role="alert" href="tel:115"><Phone size={18} /> Gọi 115</a>}
          {item.role === "ASSISTANT" && <button className="text-button" onClick={() => read(item.text_content || "")}><Volume2 size={15} /> Nghe nội dung</button>}
        </div>)}
        {pending && <PendingReply text={pending.text} since={pending.since} assistantState={assistantState} onCancel={onCancel} />}
        {hasResult && !pending && !isEmergency(latestBlocks) && <Link className="text-link chat-result-link" to="/results">Xem trang kết quả</Link>}
        {chips.length > 0 && !pending && <div className="chat-topics" aria-label="Gợi ý câu hỏi">{chips.map(option =>
          <button key={option} type="button" disabled={disabled} onClick={() => onSend(option)}>{option}<ArrowRight size={16} /></button>)}</div>}
      </div>
      <div id="chat-voice" hidden={!voiceOpen}>{voiceOpen && voicePanel}</div>
      <form className="chat-compose" onSubmit={event => { event.preventDefault(); send(false); }}>
        <label className="sr-only" htmlFor="chat-input">Tin nhắn</label>
        <textarea id="chat-input" ref={input} value={value} maxLength={12000} disabled={disabled} enterKeyHint="send" title="Enter để gửi, Shift+Enter để xuống dòng"
          onChange={event => onChange(event.target.value)} onKeyDown={event => sendOnEnter(event, () => send(true))} placeholder="Bạn muốn hỏi điều gì?" rows={2} />
        <button className="icon-button" type="button" aria-label="Nhập bằng giọng nói" title="Nhập bằng giọng nói" aria-expanded={voiceOpen} aria-controls="chat-voice" disabled={voiceToggleDisabled} onClick={onToggleVoice}><Mic size={20} /></button>
        <button className="button" disabled={disabled || !value.trim()} aria-label="Gửi tin nhắn" type="submit"><Send size={20} /><span>Gửi</span></button>
      </form>
      <p className="chat-footnote" role="status">{speechError || "Câu trả lời không thay thế tư vấn y khoa."}</p>
    </section>
    <aside className="chat-sidebar">
      <Card><span className="chat-avatar"><TieuBachAvatar /></span><h2>Tiểu Bạch</h2>
        <Badge tone="neutral">Trợ lý thuốc</Badge><p>Câu hỏi thường gặp</p>
        <div className="chat-topics">{["Giải thích kết quả của tôi", "Tôi nên hỏi dược sĩ gì?", "Nguồn dữ liệu ở đâu?", "Cách nhập toa thuốc"].map(prompt =>
          <button key={prompt} disabled={disabled} onClick={() => onSend(prompt)}>{prompt}<ArrowRight size={16} /></button>)}</div>
      </Card>
      <Card className="chat-history-card">
        <CardHeading icon={<History size={21} />} title="Lịch sử câu hỏi" detail={`${questions.length} câu hỏi`} />
        {questions.length > 0 && <div className="search-input"><Search size={17} /><input aria-label="Tìm trong lịch sử câu hỏi" placeholder="Tìm câu đã hỏi..." value={search} onChange={event => setSearch(event.target.value)} /></div>}
        <nav className="question-history" aria-label="Lịch sử câu hỏi">{questions.filter(item => shownText(item).toLocaleLowerCase("vi").includes(search.toLocaleLowerCase("vi"))).reverse().map(item =>
          <button key={item.id} className={selected === item.id ? "selected" : ""} onClick={() => {
            setSelected(item.id); document.getElementById(`chat-${item.id}`)?.scrollIntoView({ block: "nearest" });
          }}><span>{shownText(item)}</span></button>)}</nav>
        {!questions.length && <p className="history-empty">Chưa có câu hỏi.</p>}
      </Card>
      <Notice>Trợ lý không chẩn đoán, kê đơn hoặc thay đổi thuốc.</Notice>
    </aside>
  </div>;
}
