import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { FileImage, PencilLine, Upload, ImagePlus, Camera, ArrowRight, FileCheck2, X, Mic, Square } from "lucide-react";
import { api, ApiError, RequestStopped } from "./api";
import type { CatalogProduct, DisplayBlock, IntakeDetails, IntakeEntry, IntakeReview, MedicationFields, VoicePreview } from "./api";
import { acknowledge, chatDraft, submission, track } from "./chatRecovery";
import { useDemo } from "./state";
import { Card, CardHeading, EmptyState, Notice, PageHeading, Stepper } from "./components";
import { IntakeChat, sendOnEnter } from "./IntakeChat";
import { VoiceActivity } from "./VoiceActivity";
import { VoiceReview, voiceErrors } from "./VoiceReview";
import { SafetyResults } from "./SafetyResults";
import { CoreOcrReview, ProductPicker, missingFields } from "./CoreOcrReview";
import { RegionPicker } from "./OcrReview";
import type { ImageRegion } from "./OcrReview";
import { collectEvidence } from "./OcrEvidence";
import type { EvidenceMap, FieldEvidence } from "./OcrEvidence";

type Mode = "manual" | "chat" | "voice" | "image";
const post = (body: unknown): RequestInit => ({ method: "POST", body: JSON.stringify(body) });
// Longest wait for one chat answer before the tab stops waiting (the first answer after a cold start can take ~30 s).
const CHAT_TIMEOUT_MS = Number(import.meta.env.VITE_CHAT_TIMEOUT_MS) || 120_000;
// The first voice message also loads (or downloads) the speech model.
const VOICE_TIMEOUT_MS = 240_000;

async function audioPayload(file: Blob, keepWav: boolean) {
  let bytes = await file.arrayBuffer();
  if (!keepWav) {
    const context = new AudioContext();
    try {
      const decoded = await context.decodeAudioData(bytes).catch(() => { throw new Error("Không đọc được âm thanh này; có thể đoạn thu quá ngắn. Hãy thu lại và nói trọn câu."); });
      if (decoded.duration > 30) throw new Error("Âm thanh không được dài quá 30 giây.");
      const render = new OfflineAudioContext(1, Math.max(1, Math.ceil(decoded.duration * 16000)), 16000);
      const source = render.createBufferSource(); source.buffer = decoded; source.connect(render.destination); source.start();
      const samples = (await render.startRendering()).getChannelData(0);
      const wav = new ArrayBuffer(44 + samples.length * 2), view = new DataView(wav);
      const word = (offset: number, text: string) => [...text].forEach((c, i) => view.setUint8(offset + i, c.charCodeAt(0)));
      word(0, "RIFF"); view.setUint32(4, 36 + samples.length * 2, true); word(8, "WAVEfmt ");
      view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
      view.setUint32(24, 16000, true); view.setUint32(28, 32000, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true);
      word(36, "data"); view.setUint32(40, samples.length * 2, true);
      samples.forEach((sample, i) => view.setInt16(44 + 2 * i, Math.max(-1, Math.min(1, sample)) * 32767, true));
      bytes = wav;
    } finally { await context.close(); }
  }
  let binary = ""; const data = new Uint8Array(bytes);
  for (let i = 0; i < data.length; i += 8192) binary += String.fromCharCode(...data.subarray(i, i + 8192));
  return btoa(binary);
}

export function IntakeWorkspace({ initialMode = "image" }: { initialMode?: Mode }) {
  const { state, authStatus } = useDemo();
  // Unmount all medical state, pending callbacks and capture devices on identity/context change.
  return authStatus === "ready" && state.accountId && state.activeContext === "patient"
    ? <Workspace key={state.accountId + ":" + state.activeContext} account={state.accountId} initialMode={initialMode} />
    : <Notice>Phiên hiện tại chưa có quyền nhập thuốc. Hãy đăng nhập bằng tài khoản người dùng có liên kết Core.</Notice>;
}

function Workspace({ account, initialMode }: { account: string; initialMode: Mode }) {
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const stage = pathname === "/verify" ? "verify" : pathname === "/results" ? "results" : "intake";
  const chatPage = initialMode === "chat";
  const fileInput = useRef<HTMLInputElement>(null), cameraInput = useRef<HTMLInputElement>(null);
  const [params] = useSearchParams();
  const requested = params.get("mode");
  const [showVoice, setShowVoice] = useState(requested === "voice");
  useEffect(() => { if (!chatPage && requested === "voice") navigate("/chat?mode=voice", { replace: true }); }, [chatPage, requested, navigate]);
  const [mode, setMode] = useState<Mode>(["manual", "chat", "voice", "image"].includes(requested || "") ? requested as Mode : initialMode);
  const [details, setDetails] = useState<IntakeDetails | null>(null);
  const [voice, setVoice] = useState<VoicePreview | null>(null);
  const [voiceText, setVoiceText] = useState("");
  // What the user had in the box when another recording replaced it, and the draft that text belongs to.
  const [previousVoice, setPreviousVoice] = useState(""), voiceDraftId = useRef<string | null>(null);
  const [capable, setCapable] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false), [error, setError] = useState("");
  const [dirty, setDirty] = useState(new Set<string>());
  const [selected, setSelected] = useState<CatalogProduct | null>(null);
  const [strength, setStrength] = useState(""), [form, setForm] = useState(""), [dose, setDose] = useState(""), [timing, setTiming] = useState("");
  const pointer = "msa-intake-workflow:" + account;
  const [draft] = useState(() => chatDraft(pointer));
  const [message, renderMessage] = useState(draft.text);
  function setMessage(text: string) { draft.text = text; renderMessage(text); }
  const [audio, setAudio] = useState<File | null>(null), [recording, setRecording] = useState(false);
  const [recordedAudio, setRecordedAudio] = useState(false);
  const [image, setImage] = useState<File | null>(null), [imageUrl, setImageUrl] = useState("");
  const [region, setRegion] = useState<ImageRegion | null>(null);
  const [ocrFeedback, setOcrFeedback] = useState("");
  // Crops of the page for each OCR entry; the object URLs belong to this tab and are revoked on reset.
  const [evidence, setEvidence] = useState<EvidenceMap>({}), evidenceUrls = useRef<string[]>([]);
  const [confirmNewPrescription, setConfirmNewPrescription] = useState(false);
  const lock = useRef(false), alive = useRef(true), current = useRef<IntakeReview | null>(null);
  const capturePending = useRef(false), discardRecording = useRef(false), requestKeys = useRef(new Map<string, string>());
  const recorder = useRef<MediaRecorder | null>(null), stream = useRef<MediaStream | null>(null), timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const terminal = ["COMPLETED", "CANCELLED", "FAILED"].includes(details?.review.state || "");
  // D10: read-only questions stay available after confirmation; only cancelled/failed dialogues close the chat.
  const chatClosed = ["CANCELLED", "FAILED"].includes(details?.review.state || "");
  const [chatBlocks, setChatBlocks] = useState<DisplayBlock[]>([]);
  const [pending, setPending] = useState<{ text: string; since: number } | null>(null);
  const [assistantState, setAssistantState] = useState<string>("unknown");
  const chatAbort = useRef<AbortController | null>(null);
  const assistantRef = useRef("unknown");
  const syncSeq = useRef(0);
  const unresolved = !!details?.pending_turn || !!(draft.pending && !draft.pending.completed);
  const reconcile = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const missingList = (details?.review.entries || []).flatMap((entry, index) => missingFields(entry.medication).length ? [index + 1] : []);
  // Keep the server's own explanation (e.g. "Core hiện chưa sẵn sàng"); generic text only when it sent none.
  const unavailableReason = (message: string) => !message || message === "Không thể thực hiện yêu cầu"
    ? "Tiểu Bạch tạm thời chưa sẵn sàng."
    : /[.!?…]$/.test(message.trim()) ? message.trim() : `${message.trim()}.`;
  const fail = (reason: unknown) => reason instanceof ApiError && reason.code === "TURN_RECOVERY_REQUIRED"
    ? "Có tin nhắn chưa xử lý xong. Hãy đối chiếu toa đã lưu rồi thử lại tin trước. Nếu không thể khôi phục, hãy liên hệ hỗ trợ."
    : reason instanceof ApiError && reason.code === "TURN_KEY_CONFLICT"
    ? "Nội dung không khớp với lần gửi trước. Hãy tải lại bản đã lưu để đối chiếu."
    : reason instanceof ApiError && reason.code === "TURN_SUPERSEDED"
    ? "Tin nhắn đã được xử lý. Hãy xem lại bản mới nhất."
    : reason instanceof ApiError && reason.status === 403
    ? "Không có quyền truy cập hoặc tài khoản chưa được liên kết Core. Liên hệ người quản trị để cấp liên kết."
    : reason instanceof RequestStopped
      ? reason.reason === "timeout"
        ? "Tiểu Bạch trả lời lâu hơn bình thường nên đã dừng chờ. Hội thoại đã được tải lại; bạn có thể hỏi lại sau ít phút."
        : "Đã dừng chờ câu trả lời. Câu hỏi có thể vẫn đang được xử lý; hội thoại đã được tải lại."
      : reason instanceof ApiError && [502, 503, 504].includes(reason.status)
        ? `${unavailableReason(reason.message)} ${chatPage ? "Câu hỏi của bạn vẫn còn trong ô nhập; hãy" : "Hãy"} thử lại sau ít phút.`
        : reason instanceof TypeError
          ? `Không kết nối được máy chủ. Kiểm tra mạng rồi thử lại${chatPage ? "; câu hỏi của bạn vẫn còn trong ô nhập" : ""}.`
          : reason instanceof ApiError && reason.status === 409 && /already in progress/i.test(reason.message)
            ? "Câu hỏi trước vẫn đang được xử lý. Câu trả lời sẽ tự hiện khi xong; câu hỏi của bạn vẫn còn trong ô nhập."
            : reason instanceof ApiError && reason.status === 409 && /stale workflow revision/i.test(reason.message)
              ? "Hội thoại vừa được cập nhật. Nội dung mới nhất đã được tải lại; hãy xem lại trước khi gửi tiếp."
            : reason instanceof ApiError && reason.status === 409 && /pending voice draft/i.test(reason.message)
              ? "Bạn còn bản chép lời chưa gửi. Hãy gửi hoặc bỏ bản chép lời đó trước; câu vừa gõ vẫn còn trong ô nhập."
            : reason instanceof ApiError && reason.status === 409 && /display a review before confirming/i.test(reason.message)
              ? "Chưa có danh sách thuốc nào để xác nhận. Hãy cho biết thuốc bạn đang dùng trước."
              : reason instanceof Error ? reason.message : "Yêu cầu chưa hoàn tất. Hãy thử lại.";
  const showAssistant = (value?: string) => { assistantRef.current = value || "unknown"; setAssistantState(assistantRef.current); };
  const setDirtyEntry = useCallback((id: string, value: boolean) => setDirty(previous => {
    if (previous.has(id) === value) return previous;
    const next = new Set(previous); if (value) next.add(id); else next.delete(id); return next;
  }), []);
  function remember(value: IntakeReview) {
    if (!alive.current) return;
    if (draft.workflow && draft.workflow !== value.workflow_id && draft.pending?.completed) track(draft, null);
    if (draft.workflow && draft.workflow !== value.workflow_id && !draft.pending) setMessage("");
    draft.workflow = value.workflow_id;
    current.current = value;
    try { sessionStorage.setItem(pointer, value.workflow_id); } catch { /* Backend still owns all data. */ }
  }
  async function sync(id: string, preserveVoiceText = false) {
    const asked = id;
    // Only the most recently started load is applied: a slower, older response never overwrites newer state.
    const seq = ++syncSeq.current;
    const sent = draft.pending;
    const query = sent && sent.workflow === id ? "?request_key=" + encodeURIComponent(sent.key) : "";
    const loaded = await api<IntakeDetails>(`/api/v1/intake/workflows/${id}/details${query}`, { timeoutMs: 10000 });
    if (!alive.current || seq !== syncSeq.current) return null;
    const receipt = loaded.turn;
    if (sent && receipt?.key === sent.key && receipt.status === "completed" && receipt.workflow_id && receipt.workflow_id !== id) {
      // A correction to a confirmed list created a child workflow.
      id = receipt.workflow_id;
      if (loaded.review.workflow_id !== id) throw new Error("Cần kiểm tra lại toa đã sửa.");
    }
    const preview = await api<VoicePreview>(`/api/v1/intake/workflows/${id}/voice`, { timeoutMs: 10000 }).then(value => {
      if (alive.current && seq === syncSeq.current && value?.workflow_id !== id) throw new TypeError("Invalid voice response");
      return value;
    }).catch(reason => {
      // Saved medicines and warnings that did load stay visible. The turn stays unverified and the error is still reported.
      if (alive.current && seq === syncSeq.current && loaded.review.workflow_id === asked) { remember(loaded.review); setDetails(loaded); }
      // A missing preview cannot invalidate a workflow whose details were just loaded.
      if (reason instanceof ApiError && reason.status === 404) throw new Error("Chưa tải được bản chép lời. Hãy thử lại.");
      throw reason;
    });
    if (alive.current && seq === syncSeq.current) {
      remember(loaded.review); setDetails(loaded);
      if (sent && receipt?.key === sent.key && receipt.status === "unknown" && !loaded.pending_turn && !sent.accepted) {
        // No durable input at this snapshot. A different, explicit submission can
        // proceed under the server lock. Keep the old key for a same-text retry.
        sent.unknown = true;
      }
      if (sent && sent === draft.pending && receipt?.key === sent.key && receipt.status === "completed"
          && receipt.workflow_id === id && (receipt.revision ?? Infinity) <= loaded.review.revision) {
        sent.completed = true;
        sent.errorCode = receipt.error_code;
        if (sent.accepted || !sent.text || sent.workflow !== id || sent.errorCode) {
          acknowledge(draft, sent);
          renderMessage(draft.text);
        }
      }
      if (loaded.pending_message && loaded.pending_turn) {
        const { text, revision } = loaded.pending_message;
        track(draft, { key: loaded.pending_turn, text, revision, workflow: id });
        if (!draft.text) setMessage(text);
      }
      const sameDraft = !!preview.draft && preview.draft.draft_id === voiceDraftId.current;
      voiceDraftId.current = preview.draft?.draft_id || null;
      setVoice(preview); setVoiceText(previous => (preserveVoiceText || sameDraft) && previous ? previous : preview.draft?.text || "");
    }
    return seq === syncSeq.current ? receipt : null;
  }
  /** After the tab stopped waiting, the server may still finish the turn: reload quietly until it appears. */
  function reconcileStopped(id: string) {
    clearTimeout(reconcile.current);
    const sent = draft.pending, deadline = Date.now() + CHAT_TIMEOUT_MS;
    if (!sent) return;
    const tick = async () => {
      if (!alive.current || Date.now() > deadline) return;
      if (!lock.current) {
        try { await sync(id, true); } catch { /* Keep waiting; the visible error explains the situation. */ }
        if (!draft.pending || draft.pending.key !== sent.key || draft.pending.completed) {
          if (alive.current && !draft.pending?.errorCode) setError("");
          return;
        }
      }
      reconcile.current = setTimeout(tick, 3000);
    };
    reconcile.current = setTimeout(tick, 3000);
  }
  async function ensureWorkflow() {
    if (current.current) return current.current;
    if (draft.workflow) throw new Error("Cần tải lại toa đang lưu trước khi gửi.");
    const result = await api<IntakeReview>("/api/v1/intake/workflows", post({}));
    remember(result); return result;
  }
  async function run(operation: () => Promise<void>) {
    if (lock.current || !alive.current) return;
    lock.current = true; setBusy(true); setError("");
    try { await operation(); }
    catch (reason) {
      if (alive.current) {
        // Recover revision/state after an uncertain network outcome, never replay a mutation automatically.
        const id = current.current?.workflow_id;
        if (id && !(reason instanceof ApiError && [401, 403, 404].includes(reason.status))) {
          try { await sync(id, true); } catch { /* Original error remains visible; no invented result. */ }
        }
        if (alive.current) setError(fail(reason));
      }
    } finally { lock.current = false; if (alive.current) setBusy(false); }
  }
  function key(kind: string, value: IntakeReview) {
    const name = `${pointer}:request:${kind}:${value.workflow_id}:${value.revision}`;
    const cached = requestKeys.current.get(name); if (cached) return cached;
    let result = crypto.randomUUID() as string;
    try {
      result = sessionStorage.getItem(name) || result; sessionStorage.setItem(name, result);
    } catch { /* The mounted workspace still retains the same request key. */ }
    requestKeys.current.set(name, result); return result;
  }
  async function initialize() {
    const capability = await api<{ persistent_intake: boolean; assistant?: string }>("/api/v1/intake/capabilities", { timeoutMs: 8000 });
    if (!alive.current) return;
    showAssistant(capability.assistant);
    if (!capability.persistent_intake) { setCapable(false); return; }
    if (draft.workflow) {
      try { await sync(draft.workflow); }
      catch (reason) {
        if (!alive.current) return;
        if (!(reason instanceof ApiError && reason.status === 404)) throw reason;
        try { sessionStorage.removeItem(pointer); } catch { /* optional */ }
        current.current = null; draft.workflow = null; track(draft, null); setMessage(""); setDetails(null);
      }
    }
    if (alive.current) {
      setCapable(true);
      if (draft.pending && !draft.pending.completed) {
        setError("Tin nhắn chưa được xác minh. Hãy kiểm tra bản đã lưu trước khi gửi lại.");
        reconcileStopped(draft.pending.workflow);
      }
    }
  }
  useEffect(() => {
    alive.current = true;
    void run(initialize);
    return () => {
      alive.current = false; clearTimeout(timer.current); clearTimeout(reconcile.current); chatAbort.current?.abort();
      if (recorder.current) { recorder.current.onstop = null; if (recorder.current.state !== "inactive") recorder.current.stop(); }
      stream.current?.getTracks().forEach(track => track.stop());
    };
  }, []); // This component is keyed by the authenticated account, never a request owner.
  useEffect(() => () => { if (imageUrl) URL.revokeObjectURL(imageUrl); }, [imageUrl]);
  function clearEvidence() { evidenceUrls.current.forEach(url => URL.revokeObjectURL(url)); evidenceUrls.current = []; setEvidence({}); }
  useEffect(() => clearEvidence, []);

  async function accept(result: IntakeReview) { remember(result); await sync(result.workflow_id); }
  async function startNewPrescription() {
    // Load the new workspace before switching: a failed request keeps the old draft visible.
    const review = await api<IntakeReview>("/api/v1/intake/workflows", post({}));
    const fresh = await api<IntakeDetails>(`/api/v1/intake/workflows/${review.workflow_id}/details`);
    if (!alive.current) return;
    remember(fresh.review); setDetails(fresh); setDirty(new Set());
    setVoice(null); setVoiceText(""); setPreviousVoice(""); voiceDraftId.current = null; setAudio(null); setRecordedAudio(false);
    setImage(null); setImageUrl(""); setRegion(null); setOcrFeedback(""); clearEvidence();
    setSelected(null); setStrength(""); setForm(""); setDose(""); setTiming(""); setMessage("");
    if (fileInput.current) fileInput.current.value = "";
    if (cameraInput.current) cameraInput.current.value = "";
    setConfirmNewPrescription(false); if (!chatPage) navigate("/intake");
    window.scrollTo({ top: 0, behavior: "auto" });
  }
  function loadImage(file?: File) {
    if (!file || busy || capable !== true || terminal) return;
    if (!["image/jpeg", "image/png", "image/webp"].includes(file.type) || file.size > 10 * 1024 * 1024) {
      setError("Chọn ảnh JPG, PNG hoặc WebP tối đa 10 MB."); return;
    }
    setError(""); setOcrFeedback(""); setImage(file); setImageUrl(URL.createObjectURL(file)); setRegion(null);
  }
  function sendMessage(text: string) {
    if (!text.trim() || busy || capable !== true || chatClosed || dirty.size) return;
    const trimmed = text.trim();
    let stoppedIn: string | null = null;
    clearTimeout(reconcile.current);
    void run(async () => {
      const value = await ensureWorkflow();
      if (!alive.current) return;
      const retry = draft.pending?.text === trimmed;
      const sent = submission(draft, value.workflow_id, value.revision, trimmed);
      if (!sent) {
        // Only emergency guidance may bypass a pending turn. The server enforces
        // that exception without modifying the review or replacing its key.
        const urgent = await api<IntakeReview>("/api/v1/intake/messages?emergency_only=true", { ...post({ workflow_id: value.workflow_id,
          revision: value.revision, text: trimmed, request_key: crypto.randomUUID() }), timeoutMs: CHAT_TIMEOUT_MS });
        if (alive.current) setChatBlocks(urgent.display_blocks || []);
        await sync(value.workflow_id);
        return;
      }
      if (sent.accepted) {
        await sync(sent.workflow);
        return;
      }
      const controller = new AbortController();
      chatAbort.current = controller;
      setPending({ text: trimmed, since: Date.now() });
      let result: IntakeReview;
      try {
        result = await api<IntakeReview>("/api/v1/intake/messages", { ...post({ workflow_id: value.workflow_id,
          revision: sent.revision, text: trimmed, request_key: sent.key }), signal: controller.signal, timeoutMs: CHAT_TIMEOUT_MS });
        if (!result?.workflow_id || !Number.isInteger(result.revision) || !Array.isArray(result.entries))
          throw new TypeError("Invalid chat response");
        sent.accepted = true;
        sent.errorCode = result.error_code;
      } catch (reason) {
        if (reason instanceof ApiError && reason.code === "TURN_SUPERSEDED") {
          sent.accepted = true;
          stoppedIn = sent.workflow;
        } else if (reason instanceof ApiError && (reason.status === 422 || reason.status === 403 ||
            (reason.status === 409 && reason.code !== "TURN_RECOVERY_REQUIRED" &&
              reason.code !== "TURN_KEY_CONFLICT" && !/already in progress/i.test(reason.message)))) {
          if (alive.current && draft.pending === sent) track(draft, null);
        } else stoppedIn = value.workflow_id;
        throw reason;
      } finally {
        chatAbort.current = null;
        if (alive.current) setPending(null);
      }
      if (!alive.current) return;
      setChatBlocks(result.display_blocks || []);
      // Availability comes from the server only: a deterministic answer says nothing about the model.
      if (assistantRef.current !== "ready" || result.error_code)
        void api<{ assistant?: string }>("/api/v1/intake/capabilities")
          .then(capability => { if (alive.current) showAssistant(capability.assistant); }).catch(() => undefined);
      // Losing either follow-up GET must never turn a committed POST into a new submission.
      const receipt = await sync(sent.workflow).catch(() => {
        throw new Error("Máy chủ đã trả lời nhưng chưa tải được bản đã lưu. Hãy tải lại để đối chiếu trước khi tiếp tục.");
      });
      if (!alive.current) return;
      if (draft.pending === sent && receipt === undefined && !retry) {
        // Legacy servers support fresh sends. Never retire an uncertain retry without its receipt.
        acknowledge(draft, sent);
        renderMessage(draft.text);
      } else if (draft.pending === sent && !sent.completed) {
        setError("Chưa xác minh được lượt gửi này. Hãy tải lại bản đã lưu để đối chiếu.");
      }
    }).then(() => { if (stoppedIn && alive.current) reconcileStopped(stoppedIn); });
  }
  function manualFields(product: CatalogProduct): MedicationFields {
    const text = [product.brand_name, strength, form, dose, timing].filter(Boolean).join(", ");
    return { name_raw: product.brand_name, strength_raw: strength || null, dosage_form_raw: form || null,
      dose_raw: dose || null, administrations: timing ? [{ timing_raw: timing, dose_raw: dose || null, timing_slots_raw: [] }] : [], evidence_text: text };
  }
  async function startRecording() {
    if (lock.current || recording || capturePending.current) return;
    capturePending.current = true;
    try {
      if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) throw new Error("Trình duyệt chưa hỗ trợ thu âm. Bạn có thể tải WAV lên.");
      const device = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!alive.current) { device.getTracks().forEach(track => track.stop()); return; }
      stream.current = device;
      const capture = new MediaRecorder(device); recorder.current = capture; const chunks: Blob[] = [];
      capture.ondataavailable = event => { if (event.data.size) chunks.push(event.data); };
      discardRecording.current = false;
      capture.onerror = () => { device.getTracks().forEach(track => track.stop()); if (alive.current) { setRecording(false); setError("Không thu được âm thanh. Bản nháp hiện tại được giữ nguyên; hãy thử lại hoặc tải WAV lên."); } };
      capture.onstop = () => {
        clearTimeout(timer.current); device.getTracks().forEach(track => track.stop());
        if (!alive.current) return;
        setRecording(false);
        if (discardRecording.current) return;
        if (!chunks.length) setError("Chưa thu được âm thanh. Hãy kiểm tra micro rồi thu lại.");
        else { setAudio(new File(chunks, "thu-am.webm", { type: capture.mimeType })); setRecordedAudio(true); }
      };
      capture.start(); setRecording(true); setError(""); timer.current = setTimeout(() => capture.state !== "inactive" && capture.stop(), 29000);
    } catch {
      stream.current?.getTracks().forEach(track => track.stop());
      if (alive.current) setError("Microphone chưa được cấp quyền hoặc không khả dụng. Bản nháp được giữ nguyên; hãy tải WAV hoặc thử thu lại.");
    } finally { capturePending.current = false; }
  }
  const submitVoice = () => void run(async () => {
    if (!voice?.draft || !current.current) return;
    const draftId = voice.draft.draft_id;
    if (voiceText !== voice.draft.text) {
      const edited = await api<VoicePreview>("/api/v1/intake/voice/edit", post({ workflow_id: current.current.workflow_id, revision: current.current.revision, draft_id: draftId, text: voiceText }));
      current.current = { ...current.current, revision: edited.revision };
    }
    const result = await api<IntakeReview>("/api/v1/intake/voice/submit", { ...post({ workflow_id: current.current.workflow_id, revision: current.current.revision, draft_id: draftId, explicit_confirmation: true }), timeoutMs: CHAT_TIMEOUT_MS });
    if (alive.current) { setChatBlocks(result.display_blocks || []); setPreviousVoice(""); }
    await accept(result);
  });
  const discardVoice = () => void run(async () => {
    if (!voice?.draft || !current.current) return;
    await api<VoicePreview>("/api/v1/intake/voice/discard", post({ workflow_id: current.current.workflow_id, revision: current.current.revision, draft_id: voice.draft.draft_id }));
    if (alive.current) setPreviousVoice("");
    await sync(current.current.workflow_id);
  });
  const voicePanel = <div className="chat-voice-panel"><div className="voice-heading"><div><h2>Nói với Tiểu Bạch</h2><p role="status">{recording ? "Đang thu âm… Bấm dừng khi nói xong." : "Thu tối đa 30 giây. Xem lại trước khi gửi."}</p></div><button className="icon-button" aria-label="Đóng thu âm" disabled={recording || Boolean(voice?.draft)} onClick={() => setShowVoice(false)}><X size={18} /></button></div><div className="voice-toolbar">
          <button className={`button secondary${recording ? " voice-recording" : ""}`} type="button" disabled={busy || capable !== true || terminal} onClick={() => recording ? recorder.current?.stop() : void startRecording()}>{recording ? <Square size={16} /> : <Mic size={18} />}{recording ? "Dừng thu âm" : "Thu âm"}</button>
          {recording && <button className="button secondary" type="button" onClick={() => { discardRecording.current = true; recorder.current?.stop(); }}><X size={16} />Hủy thu âm</button>}
          <label className="button secondary voice-upload"><Upload size={17} /><span>Tải âm thanh</span><input aria-label="Tải âm thanh" type="file" accept="audio/*,.wav" disabled={busy || recording || capable !== true || terminal} onChange={event => { setAudio(event.target.files?.[0] || null); setRecordedAudio(false); event.target.value = ""; }} /></label>
          <button className="button" disabled={capable !== true || terminal || busy || !audio || recording || dirty.size > 0} onClick={() => void run(async () => {
            if (!audio) return;
            if (audio.size > 15 * 1024 * 1024) throw new Error("Âm thanh không được lớn hơn 15 MB.");
            const value = await ensureWorkflow();
            const payload = await audioPayload(audio, /\.wav$/i.test(audio.name));
            const preview = await api<VoicePreview>("/api/v1/intake/voice", { ...post({ workflow_id: value.workflow_id, revision: value.revision, audio_payload: payload, language: "vi-VN" }), timeoutMs: VOICE_TIMEOUT_MS });
            if (preview.error_code) throw new Error(`${voiceErrors[preview.error_code] || "Chưa nhận dạng được giọng nói. Hãy thử lại."}${voice?.draft ? " Bản chép lời hiện tại được giữ nguyên." : ""}`);
            // A new recording replaces the transcript, so what the user had written stays one click away.
            setPreviousVoice(voice?.draft ? voiceText : "");
            await sync(value.workflow_id);
            if (alive.current) { setAudio(null); setRecordedAudio(false); }
          })}>Chuyển thành văn bản</button>
        </div>{recording && <VoiceActivity stream={stream.current} />}{audio && !recording && <p className="voice-filename" role="status">{recordedAudio ? "Đã thu âm. Sẵn sàng chuyển thành văn bản." : `Đã chọn âm thanh: ${audio.name}`}</p>}{voice?.draft && <VoiceReview key={voice.draft.draft_id} preview={{ ...voice, draft: voice.draft }} text={voiceText} onText={setVoiceText} busy={busy}
      previous={previousVoice} onRestore={() => { setVoiceText(previousVoice); setPreviousVoice(""); }} onSubmit={submitVoice} onDiscard={discardVoice} />}</div>;
  // All mutations are sent with the latest server revision; source adapters do not route text locally.
  return <div className={`intake-workspace${!chatPage && stage === "results" && details?.assessment ? " intake-workspace--results" : ""}`} aria-busy={busy}>
    <PageHeading title={chatPage ? "Trò chuyện cùng Tiểu Bạch" : stage === "verify" ? "Xác nhận thông tin thuốc" : stage === "results" ? "Kết quả kiểm tra" : "Nhập toa thuốc"}
      action={!chatPage && <button className="button secondary" disabled={busy || unresolved || recording || capable !== true} onClick={() => setConfirmNewPrescription(true)}><FileImage size={18} />Nhập toa mới</button>} />
    {!chatPage && confirmNewPrescription && <Notice title="Bắt đầu toa mới?">
      <p>Danh sách thuốc sẽ được làm trống để nhập toa khác. Các chỉnh sửa chưa lưu sẽ bị bỏ. Toa đã lưu vẫn được giữ trong hệ thống.</p>
      <div className="button-row"><button className="button" disabled={busy || recording} onClick={() => void run(startNewPrescription)}>Bắt đầu toa mới</button><button className="button secondary" disabled={busy} onClick={() => setConfirmNewPrescription(false)}>Giữ toa hiện tại</button></div>
    </Notice>}
    {!chatPage && <Stepper step={stage === "intake" ? 1 : stage === "verify" ? 2 : 3} />}
    {capable === false && <Notice tone="warning">Chưa thể lưu toa thuốc. Vui lòng liên hệ hỗ trợ để kiểm tra tài khoản.
      <button disabled={busy} onClick={() => void run(initialize)}>Thử kết nối lại</button></Notice>}
    {unresolved && <Notice tone="warning">Chưa xác định được kết quả gửi. Không xác nhận toa cho đến khi đối chiếu xong.
      {draft.pending?.text && <button disabled={busy} onClick={() => sendMessage(draft.pending!.text)}>Thử lại tin trước</button>}</Notice>}
    {error && <Notice tone="warning"><p role="alert">{error}</p><button className="button secondary" disabled={busy} onClick={() => void run(initialize)}>Tải lại bản đã lưu</button></Notice>}
    {busy && !pending && <p role="status">Đang xử lý…</p>}
    {!chatPage && voice?.draft && <Notice>Bạn có bản chép lời chưa gửi. <Link to="/chat?mode=voice">Mở trong Tiểu Bạch</Link></Notice>}
    {!chatPage && stage === "results" && details && <SafetyResults review={details.review} assessment={details.assessment} stale={Boolean(error)} />}
    {chatPage && <IntakeChat messages={details?.messages || []} blocks={chatBlocks} value={message} onChange={setMessage} onSend={sendMessage}
      pending={pending} onCancel={() => chatAbort.current?.abort()} assistantState={assistantState}
      voiceOpen={showVoice || Boolean(voice?.draft)} voicePanel={voicePanel}
      onToggleVoice={() => setShowVoice(!showVoice)} voiceToggleDisabled={recording || Boolean(voice?.draft)}
      hasResult={details?.review.state === "COMPLETED" && Boolean(details.review.assessment_id)}
      disabled={recording || busy || capable !== true || chatClosed || dirty.size > 0} />}
    {!chatPage && stage === "intake" && <nav className="input-mode-tabs" aria-label="Cách nhập thuốc">{([["image", FileImage, "Ảnh toa thuốc"], ["manual", PencilLine, "Nhập bằng tay"]] as const).map(([value, Icon, text]) =>
      <button type="button" className={mode === value ? "active" : ""} aria-pressed={mode === value} key={value} disabled={busy || recording} onClick={() => setMode(value)}><Icon size={20} />{text}</button>)}</nav>}
    <div className={!chatPage && stage === "intake" ? "intake-grid" : "stack"}>
    {!chatPage && stage === "intake" && <div className={`stack${mode === "image" && imageUrl ? " intake-source-sticky" : mode === "manual" ? " intake-manual-sticky" : ""}`}><Card className="source-card">
      <CardHeading icon={mode === "manual" ? <PencilLine /> : <FileImage />} title={mode === "manual" ? "Nhập từ toa gốc" : "Toa thuốc của bạn"} />
      <fieldset disabled={busy || capable !== true || terminal} className="intake-fieldset">
        {mode === "manual" && <form onSubmit={event => { event.preventDefault(); if (selected) void run(async () => {
          const value = await ensureWorkflow(); await accept(await api<IntakeReview>("/api/v1/intake/manual", post({ workflow_id: value.workflow_id,
            revision: value.revision, source_medication_id: selected.source_medication_id, dataset_build: selected.dataset_build, medication: manualFields(selected) })));
          if (alive.current) setSelected(null);
        }); }}>
          <h2>Chọn đúng sản phẩm</h2>
          <ProductPicker label="Tìm thuốc trong danh mục" onSelect={product => { setSelected(product); setForm(product.dosage_form || ""); }} selected={selected?.source_medication_id} disabled={busy} />
          {selected && <><p role="status">Đã chọn: <strong>{selected.brand_name}</strong> ({selected.source_medication_id})</p>
            <div className="form-grid">{[["Hàm lượng theo nhãn", strength, setStrength], ["Dạng thuốc", form, setForm], ["Liều mỗi lần", dose, setDose], ["Thời điểm dùng", timing, setTiming]].map(([label, value, change]) =>
              <label className="field" key={String(label)}>{String(label)}<input value={String(value)} onChange={event => (change as (value: string) => void)(event.target.value)} /></label>)}</div>
            <button className="button" type="submit">Lưu thuốc vào bản nháp</button></>}
        </form>}
        {mode === "chat" && <form onSubmit={event => { event.preventDefault(); sendMessage(message); }}><h2>Nhắn với Tiểu Bạch</h2><label className="field">Tin nhắn<textarea aria-label="Tin nhắn" value={message} maxLength={12000} onChange={event => setMessage(event.target.value)} onKeyDown={event => sendOnEnter(event, () => sendMessage(message))} placeholder="Nhập thuốc đang dùng hoặc câu hỏi về thuốc…" /></label>
          <button className="button" disabled={!message.trim() || dirty.size > 0 || Boolean(voice?.draft)}>Gửi tin nhắn</button></form>}
        {mode === "image" && <div className="stack">
          <input ref={fileInput} className="sr-only" aria-label="Chọn ảnh toa thuốc" type="file" accept="image/jpeg,image/png,image/webp" onChange={event => loadImage(event.target.files?.[0])} />
          <input ref={cameraInput} className="sr-only" aria-label="Chụp ảnh toa thuốc" type="file" capture="environment" accept="image/*" onChange={event => loadImage(event.target.files?.[0])} />
          {!imageUrl && <button className="upload-drop tall" onClick={() => fileInput.current?.click()} onDragOver={event => event.preventDefault()} onDrop={event => { event.preventDefault(); loadImage(event.dataTransfer.files[0]); }}>
            <span className="round-icon"><Upload size={30} /></span><strong>Chọn hoặc kéo ảnh toa vào đây</strong><span>JPG, PNG hoặc WebP, tối đa 10 MB</span>
          </button>}
          {imageUrl && <><div className="prescription-preview"><img src={imageUrl} alt={image?.name || "Toa thuốc đã chọn"} />
            <button className="icon-button" aria-label="Bỏ ảnh đã chọn" onClick={() => { setImage(null); setImageUrl(""); setRegion(null); }}><X size={17} /></button></div>
            </>}
          <div className="stack prescription-tools">
          {!!details?.review.entries.length && <small>Ảnh tiếp theo sẽ thêm thuốc vào toa này.</small>}
          {imageUrl && <RegionPicker image={imageUrl} value={region} onChange={setRegion} disabled={busy} />}
          <div className="prescription-image-choices"><button className="button secondary grow" onClick={() => cameraInput.current?.click()}><Camera size={18} /> Chụp toa</button><button className="button secondary grow" onClick={() => fileInput.current?.click()}><ImagePlus size={18} /> Chọn ảnh</button></div>
          <button className={`button full-width prescription-read${details?.review.entries.length ? " secondary" : ""}`} disabled={!image || dirty.size > 0 || Boolean(voice?.draft)} onClick={() => void run(async () => {
            if (!image) return; const value = await ensureWorkflow(); const body = new FormData(); body.append("file", image); body.append("revision", String(value.revision));
            if (region) body.append("region", JSON.stringify(region));
            setOcrFeedback("");
            const before = new Set(value.entries.map(entry => entry.entry_version_id));
            const result = await api<{ review: IntakeReview; ocr: { medication_entries: unknown[];
              extraction_run?: { raw_output?: { parsed?: { review_guidance?: { message?: string }; medications?: { field_evidence?: Record<string, FieldEvidence> }[] };
                ocr?: { text?: string; image_input?: { full_normalized_size?: number[] } } } } } }>(`/api/v1/intake/workflows/${value.workflow_id}/ocr`, { method: "POST", body });
            const output = result.ocr.extraction_run?.raw_output;
            if (alive.current && result.ocr.medication_entries.length) {
              const url = URL.createObjectURL(image);
              const found = collectEvidence(before, result.review.entries, output?.parsed?.medications, output?.ocr?.image_input?.full_normalized_size, url);
              if (Object.keys(found).length) { evidenceUrls.current.push(url); setEvidence(previous => ({ ...previous, ...found })); }
              else URL.revokeObjectURL(url);
            }
            await accept(result.review);
            const guidance = output?.parsed?.review_guidance?.message;
            if (!result.ocr.medication_entries.length) throw new Error(guidance || (output?.ocr?.text?.trim()
              ? "Đã đọc được chữ nhưng chưa tách được danh sách thuốc. Hãy chọn vùng gồm tên thuốc và cách dùng, hoặc nhập tay."
              : "Chưa đọc được chữ từ ảnh. Hãy chọn ảnh rõ hơn, đủ sáng hoặc nhập tay."));
            setOcrFeedback(`Ảnh vừa đọc thêm ${result.ocr.medication_entries.length} thuốc.${guidance ? " " + guidance : ""}`);
          })}>Đọc thông tin từ ảnh</button></div></div>}
      </fieldset>
    </Card>
    </div>}
    <div className="stack">
    {ocrFeedback && !details?.review.entries.length && <Notice tone="warning" title="Kiểm tra kết quả đọc ảnh"><p role="status">{ocrFeedback}</p></Notice>}
    {details && <>
      <CoreOcrReview review={details.review} ocrNote={ocrFeedback} evidence={evidence} sources={details.entry_sources} busy={busy || unresolved}
        stage={chatPage ? "chat" : stage}
        hasDirty={dirty.size > 0} onDirty={setDirtyEntry}
        onSave={(entry: IntakeEntry, medication: MedicationFields, product: CatalogProduct | null) => run(async () => {
          const value = current.current!;
          await accept(await api<IntakeReview>("/api/v1/intake/entries/edit", post({ workflow_id: value.workflow_id, revision: value.revision,
            entry_version_id: entry.entry_version_id, medication,
            ...(product ? { source_medication_id: product.source_medication_id, dataset_build: product.dataset_build } : {}) })));
        })}
        onConfirm={() => void run(async () => { const value = current.current!;
          await accept(await api<IntakeReview>("/api/v1/intake/confirm", post({ workflow_id: value.workflow_id, revision: value.revision, request_key: key("CONFIRM", value), explicit_confirmation: true })));
          if (alive.current) navigate("/results");
        })}
        onAssess={() => void run(async () => { const value = current.current!;
          await accept(await api<IntakeReview>("/api/v1/intake/actions", post({ workflow_id: value.workflow_id, revision: value.revision, request_key: key("ASSESS", value), action: "ASSESS", explicit_request: true })));
        })}
        onRevise={() => void run(async () => { const value = current.current!;
          await accept(await api<IntakeReview>(`/api/v1/intake/workflows/${value.workflow_id}/revise`, post({ revision: value.revision })));
          if (alive.current) navigate("/intake");
        })}
        onChoose={choices => void run(async () => {
          // An explicit choice reopens the confirmed list, saves each chosen product, then asks to confirm again.
          let value = current.current!;
          value = await api<IntakeReview>(`/api/v1/intake/workflows/${value.workflow_id}/revise`, post({ revision: value.revision }));
          remember(value);
          for (const { entry, medication, product } of choices) {
            value = await api<IntakeReview>("/api/v1/intake/entries/edit", post({ workflow_id: value.workflow_id, revision: value.revision,
              entry_version_id: entry.entry_version_id, medication, ...product }));
            remember(value);
          }
          await accept(value);
          if (alive.current) navigate("/verify");
        })} />
    </>}
    {/* A failed load says nothing about saved prescriptions; its notice above offers to load again. */}
    {!details && !chatPage && !(error && stage !== "intake") && <Card className="intake-form"><CardHeading icon={<PencilLine />} title="Thông tin thuốc"  />
      <EmptyState title={stage === "intake" ? "Chưa có thuốc" : "Chưa có toa để xem"} description="Tải ảnh hoặc nhập toa bằng tay." />
      {stage !== "intake" && <Link className="button" to="/intake">Nhập toa thuốc</Link>}
    </Card>}
    {details && stage === "intake" && details.review.state !== "COMPLETED" && <p className="next-step" role="status"><strong>Bước tiếp theo:</strong> {
      voice?.draft ? "Gửi hoặc bỏ bản chép lời giọng nói trong Tiểu Bạch trước khi tiếp tục."
      : dirty.size > 0 ? "Bạn còn thay đổi chưa lưu. Bấm “Lưu thay đổi thuốc …” ở thuốc vừa sửa."
      : !details.review.entries.length ? (mode === "manual" ? "Tìm và chọn thuốc trong danh mục, điền thông tin rồi bấm “Lưu thuốc vào bản nháp”." : "Chọn ảnh toa rồi bấm “Đọc thông tin từ ảnh”.")
      : missingList.length ? `Điền phần còn thiếu của thuốc ${missingList.join(", ")} rồi lưu lại. Không rõ thì hỏi Tiểu Bạch, đừng tự đoán.`
      : "Kiểm tra đã đủ thuốc trên toa chưa rồi bấm “Tiếp tục xác nhận”."}</p>}
    {details && stage === "intake" && <div className="actions"><button className="button" disabled={busy || dirty.size > 0 || !details.review.entries.length || Boolean(voice?.draft)} onClick={() => navigate(details.review.state === "COMPLETED" ? "/results" : "/verify")}><FileCheck2 size={18} />{details.review.state === "COMPLETED" ? "Xem kết quả" : "Tiếp tục xác nhận"}<ArrowRight size={18} /></button></div>}
    {details && <div className="button-row">
        {!terminal && <button className="text-button cancel-request" disabled={busy || unresolved || Boolean(voice?.draft)} onClick={() => sendMessage("hủy yêu cầu")}>Hủy yêu cầu hiện tại</button>}
        {terminal && <button className="button secondary" disabled={busy || unresolved} onClick={() => void run(startNewPrescription)}>Cuộc hội thoại mới</button>}
      </div>}
    {stage !== "intake" && !chatPage && <Link className="text-link" to="/intake">Quay lại toa thuốc</Link>}
    </div></div>
  </div>;
}
