import { useEffect, useId, useState } from "react";
import type { ReactNode } from "react";
import { api } from "./api";
import type { CatalogProduct, EntrySource, IntakeEntry, IntakeReview, MedicationFields } from "./api";
import { Badge, Card, CardHeading, Notice } from "./components";
import { PencilLine } from "lucide-react";
import { Link } from "react-router-dom";
import { MedicineSpelling } from "./MedicineSpelling";
import { InstructionReview } from "./InstructionReview";
import type { Medicine } from "./state";
import { EvidenceCrop, evidenceKey, fieldValues } from "./OcrEvidence";
import type { EntryEvidence, EvidenceMap } from "./OcrEvidence";

export type CoreReview = IntakeReview;

const inputSourceLabels: Record<string, string> = {
  OCR: "Từ ảnh toa thuốc",
  VOICE: "Từ giọng nói",
  MANUAL: "Nhập bằng tay",
  TEXT: "Từ tin nhắn",
};

// Patient-facing wording for server status codes. The codes themselves are never shown.
const statusLabels: Record<string, string> = {
  SELECTED: "Đã nhận diện", NO_MATCH: "Không tìm thấy", MATCHED: "Đã nhận diện", EXACT: "Đã nhận diện", AMBIGUOUS: "Chưa chắc chắn", NOT_FOUND: "Không tìm thấy", UNMATCHED: "Không tìm thấy",
  COMPLETED: "Đã kiểm tra", EXECUTED: "Đã kiểm tra", PARTIAL: "Chưa kiểm tra đủ", FULL: "Đầy đủ", NONE: "Chưa có dữ liệu",
  NOT_EXECUTED: "Chưa kiểm tra", UNAVAILABLE: "Chưa khả dụng", WORKING: "Có kết quả", DEFERRED: "Để sau", NOT_ASSESSED: "Chưa đánh giá",
  NOT_IMPLEMENTED: "Chưa hỗ trợ", NO_DOCUMENT_EVIDENCE: "Chưa có tài liệu nguồn", DOCUMENT_EXCERPTS: "Trích từ tài liệu",
  MEDICATION_IDENTITY_ONLY: "Chỉ nhận diện thuốc", IDENTITY_UNRESOLVED: "Chưa xác định được thuốc",
  REFERENCE_CANDIDATES_ONLY: "Chỉ có ứng viên tham chiếu", ASSESSMENT_SCOPED: "Theo đánh giá đã lưu",
  HISTORICAL_PRODUCT_IDENTITY: "Theo thuốc đã lưu trước đây", OWNER_SCOPED_HISTORY: "Theo lịch sử của bạn",
  POPULATION_MISMATCH: "Không khớp đối tượng", APPLICATION_FUNCTIONALITY: "Hướng dẫn dùng ứng dụng", SKIPPED: "Bỏ qua", FAILED: "Lỗi khi kiểm tra", UNASSESSED: "Chưa đánh giá",
};
const statusText = (code?: string | null) => statusLabels[code || ""] || "Chưa rõ";
type QaResult = NonNullable<IntakeReview["qa_results"]>[number];
// Limitations written for developers ("UNAVAILABLE: …", English) go to the technical details.
// Internal codes ("Thuốc 1: MULTIPLE_OR_…") also count: the server text already shows them in plain Vietnamese.
const isTechnical = (text: string) => /^[A-Z_]{4,}:/.test(text.trim()) || /\b[A-Z]+_[A-Z_]{3,}\b/.test(text) || !/[à-ỹÀ-Ỹđ]/.test(text);
function QaAnswer({ answer, stage }: { answer: QaResult; stage: string }) {
  const technical = answer.limitations.filter(isTechnical);
  const readable = answer.limitations.filter(text => !isTechnical(text));
  // The server text already repeats the status line and the limitations; show each once.
  const body = answer.text.split("\n").filter(line => !line.startsWith("Status: ") && !answer.limitations.includes(line)).join("\n").trim();
  return <section className="stack qa-answer" aria-label="Câu trả lời có nguồn">
    {body && <p style={{ whiteSpace: "pre-wrap" }}>{body}</p>}
    {readable.map((value, i) => <p key={i} className="qa-limitation">{value}</p>)}
    {stage !== "results" && <><p className="qa-meta">Trạng thái: {statusText(answer.status)}. Phạm vi dữ liệu: {statusText(answer.coverage)}</p>
      {(technical.length > 0 || answer.evidence_refs.length > 0) && <details><summary>Chi tiết kỹ thuật</summary>
        {technical.map((value, i) => <p key={i}>{value}</p>)}
        {answer.evidence_refs.length > 0 && <pre>{JSON.stringify(answer.evidence_refs, null, 2)}</pre>}
      </details>}</>}
  </section>;
}

/** Required label fields that are still empty, in patient wording. */
export function missingFields(m: MedicationFields) {
  return ([["name_raw", "Tên thuốc"], ["strength_raw", "Hàm lượng"], ["dosage_form_raw", "Dạng thuốc"]] as const)
    .filter(([field]) => !String(m[field] || "").trim()).map(([, label]) => label);
}
const missingRequired = (m: MedicationFields) => missingFields(m).length > 0;
/** Fields read from low-confidence words that still hold the value OCR produced. */
function unclearFields(medication: MedicationFields, evidence?: EntryEvidence) {
  if (!evidence) return new Set<string>();
  const values = fieldValues(medication);
  return new Set(Object.entries(evidence.fields).filter(([field, found]) => found.low_confidence
    && values[field] && values[field] === evidence.original[field]).map(([field]) => field));
}
function UnclearNote({ fields, field }: { fields: Set<string>; field: string }) {
  return fields.has(field) ? <small className="ocr-low-confidence">Chữ trên ảnh không rõ</small> : null;
}
function MissingChip({ medication }: { medication: MedicationFields }) {
  const missing = missingFields(medication);
  return missing.length ? <Badge tone="warning">{"Thiếu " + missing.join(", ").toLowerCase()}</Badge> : null;
}

/** Dose, instructions and times in one line; a part already written in the instructions is not repeated. */
function usageText(medication: MedicationFields) {
  const parts = [medication.instructions_raw, medication.dose_raw, ...(medication.administrations || []).map(item => item.timing_raw)]
    .map(part => String(part || "").trim()).filter(Boolean);
  return parts.filter((part, index) => !parts.some((other, position) => position !== index
    && (` ${other.toLowerCase()} `.includes(` ${part.toLowerCase()} `)) && (other.length > part.length || position < index))).join(", ");
}

/** G8.2: a stopped medicine stays in the list and says that it is left out of the interaction check. */
function UsageStatus({ medication, brief = false }: { medication: MedicationFields; brief?: boolean }) {
  if (medication.negation_raw) return <Badge tone="warning">{brief ? "Không còn dùng" : "Không còn dùng, sẽ không kiểm tra tương tác"}</Badge>;
  if (Array.isArray(medication.uncertain_fields) && medication.uncertain_fields.includes("negation_raw"))
    return <Badge tone="warning">Chưa rõ còn dùng hay đã ngừng</Badge>;
  return null;
}

type Ingredient = { normalized_ingredient?: string | null; strength_raw?: string | null; mapping_status?: string | null };
/** What the catalog says about the identified product: readable, with the record codes that let anyone trace it. */
function IdentityDetails({ product, ingredients }: { product?: Candidate; ingredients: Ingredient[] }) {
  if (!product?.product && !ingredients.length) return null;
  const label = ({ normalized_ingredient: name, strength_raw: strength }: Ingredient) => !strength ? name || "Chưa rõ"
    : !name || strength.toLowerCase().startsWith(name.toLowerCase()) ? strength : `${name} ${strength}`;
  return <div className="safety-evidence"><dl>
    {product?.product && <><div><dt>Sản phẩm</dt><dd>{product.product.brand_name || "Chưa rõ tên"}, {product.product.strength || "chưa có hàm lượng"}, {product.product.dosage_form || "chưa có dạng thuốc"}</dd></div>
      <div><dt>Số đăng ký</dt><dd>{product.product.registration_number || "Chưa rõ"}</dd></div>
      <div><dt>Mã trong danh mục</dt><dd><code>{product.source_medication_id}</code> (phiên bản <code>{product.dataset_build.slice(0, 12)}</code>)</dd></div></>}
    {ingredients.length > 0 && <div><dt>Hoạt chất</dt><dd>{ingredients.map((item, index) => <span key={index} className="identity-ingredient">{label(item)}{item.mapping_status === "VERIFIED" ? "" : " (chưa đủ dữ liệu tương tác)"}</span>)}</dd></div>}
  </dl></div>;
}

type Candidate = { source_medication_id: string; dataset_build: string;
  product?: { brand_name?: string | null; strength?: string | null; dosage_form?: string | null; manufacturer?: string | null; registration_number?: string | null } };
export type ProductChoice = { entry: IntakeEntry; medication: MedicationFields; product: { source_medication_id: string; dataset_build: string } };
const VISIBLE_CANDIDATES = 6;

/** Products that may be the confirmed medicine. Nothing is preselected: only the patient can choose one. */
function CandidateChoice({ ordinal, name, candidates, value, onChange, disabled }: {
  ordinal: number; name: string; candidates: Candidate[]; value: string; onChange: (id: string) => void; disabled: boolean;
}) {
  const [all, setAll] = useState(false);
  const group = useId();
  const shown = all ? candidates : candidates.slice(0, VISIBLE_CANDIDATES);
  return <fieldset className="candidate-choice" disabled={disabled}>
    <legend>Sản phẩm nào đúng với nhãn thuốc {ordinal} ({name})?</legend>
    {shown.map(({ source_medication_id: id, product }) => <label className="candidate-option" key={id}>
      <input type="radio" name={group} value={id} checked={value === id} onChange={() => onChange(id)} />
      <span><strong>{product?.brand_name || "Chưa rõ tên"}</strong>
        <span>{product?.strength || "Chưa có hàm lượng"}, {product?.dosage_form || "Chưa có dạng thuốc"}</span>
        <small>{(product?.manufacturer || "Chưa có nhà sản xuất").split("(")[0].trim()}</small><small>SĐK: {product?.registration_number || "chưa rõ"}</small></span>
    </label>)}
    {candidates.length > shown.length && <button type="button" className="text-button" onClick={() => setAll(true)}>Xem thêm {candidates.length - shown.length} sản phẩm</button>}
    <small>Không thấy đúng sản phẩm? Chọn “Sửa danh sách đã xác nhận” để tìm trong danh mục.</small>
  </fieldset>;
}

/** The confirmed fields with the chosen product's name; only empty identity fields are taken from the product. */
function chosenMedication(medication: MedicationFields, product: NonNullable<Candidate["product"]>): MedicationFields {
  const strength = medication.strength_raw || product.strength || null, form = medication.dosage_form_raw || product.dosage_form || null;
  return { ...medication, name_raw: product.brand_name || null, strength_raw: strength, dosage_form_raw: form,
    evidence_text: [product.brand_name, strength, form, medication.dose_raw, medication.administrations?.[0]?.timing_raw, medication.instructions_raw].filter(Boolean).join(", "),
    uncertain_fields: Array.isArray(medication.uncertain_fields) ? medication.uncertain_fields.filter(field => !["name_raw", "strength_raw", "dosage_form_raw"].includes(String(field))) : [] };
}

function IdentificationResults({ review, busy, onChoose }: { review: IntakeReview; busy: boolean; onChoose: (choices: ProductChoice[]) => void }) {
  const [chosen, setChosen] = useState<Record<string, string>>({});
  const results = (review.identification_results || []).map((result, index) => {
    const id = String((result.confirmation_evidence as { entry_version_id?: string } | undefined)?.entry_version_id || "");
    const position = review.entries.findIndex(entry => entry.entry_version_id === id);
    // Stopped medicines are not identified, so number each result as in the confirmed list.
    return { result, id, entry: review.entries[position], ordinal: (position >= 0 ? position : index) + 1, candidates: (result.candidates || []) as Candidate[] };
  });
  const stopped = review.entries.flatMap((entry, index) => entry.medication.negation_raw ? [`${index + 1}. ${entry.medication.name_raw || "Chưa rõ tên"}`] : []);
  const choices = results.flatMap(({ entry, id, candidates }) => {
    const candidate = candidates.find(item => item.source_medication_id === chosen[id]);
    return entry && candidate?.product ? [{ entry, medication: chosenMedication(entry.medication, candidate.product),
      product: { source_medication_id: candidate.source_medication_id, dataset_build: candidate.dataset_build } }] : [];
  });
  const choosable = results.some(item => item.result.core_match_status === "AMBIGUOUS" && item.entry && item.candidates.length);
  const identified = results.filter(item => item.result.core_match_status === "SELECTED");
  if (!results.length) return null;
  return <>
    {stopped.length > 0 && <Notice title="Thuốc không kiểm tra">Bạn đã ghi không còn dùng: {stopped.join("; ")}. Thuốc này không được đưa vào kiểm tra tương tác.</Notice>}
    {results.filter(item => item.result.core_match_status !== "SELECTED").map(({ result, id, entry, ordinal, candidates }) => <section key={id || ordinal} aria-label={`Nhận diện thuốc ${ordinal}`}>
      <h3>{ordinal}. {String(entry?.medication.name_raw || "Chưa rõ tên")}: {statusText(result.core_match_status).toLowerCase()}</h3>
      {result.core_match_status === "AMBIGUOUS" && <><Notice tone="warning">Chưa xác định được đúng thuốc. {entry && candidates.length
        ? "Đối chiếu nhãn rồi chọn sản phẩm bên dưới." : "Chọn “Sửa danh sách đã xác nhận” để chọn lại từ danh mục."}
        {(result.issues as string[] | undefined)?.includes("BRAND_NAME_IS_ALSO_AN_INGREDIENT_NAME") && " Tên này cũng là tên hoạt chất, nhiều hãng có thuốc cùng hoạt chất. Chỉ chọn khi đúng tên và nhà sản xuất in trên nhãn."}</Notice>
        {entry && candidates.length > 0 && <CandidateChoice ordinal={ordinal} name={String(entry.medication.name_raw || "chưa rõ tên")} candidates={candidates}
          value={chosen[id] || ""} disabled={busy} onChange={value => setChosen(previous => ({ ...previous, [id]: value }))} />}</>}
      {result.core_match_status === "NO_MATCH" && (result.issues as string[] | undefined)?.includes("INGREDIENT_NAME_TOO_MANY_PRODUCTS_PROVIDE_BRAND_NAME")
        ? <Notice tone="warning">Đây là tên hoạt chất và có {String(result.review_candidate_count)} sản phẩm phù hợp, nên thuốc này chưa được kiểm tra tương tác. Chọn “Sửa danh sách đã xác nhận” rồi ghi tên thương mại in trên nhãn.</Notice>
        : result.core_match_status === "NO_MATCH" && <Notice tone="warning">Không tìm thấy thuốc khớp tên, hàm lượng và dạng đã ghi, nên thuốc này chưa được kiểm tra tương tác. Đối chiếu nhãn rồi chọn “Sửa danh sách đã xác nhận”.</Notice>}
    </section>)}
    {choosable && <div className="stack"><p className="next-step" role="status"><strong>Bước tiếp theo:</strong> {choices.length
      ? "Lưu sản phẩm đã chọn, xác nhận lại danh sách rồi kiểm tra tương tác." : "Chọn sản phẩm đúng với nhãn cho thuốc chưa xác định."}</p>
      <button className="button" disabled={busy || !choices.length} onClick={() => onChoose(choices)}>Dùng sản phẩm đã chọn và xác nhận lại</button></div>}
    {identified.length > 0 && <details className="identified"><summary>Thuốc đã nhận diện ({identified.length})</summary>
      {identified.map(({ result, id, entry, ordinal, candidates }) => <section key={id || ordinal} aria-label={`Nhận diện thuốc ${ordinal}`}>
        <h3>{ordinal}. {String(entry?.medication.name_raw || "Chưa rõ tên")}</h3>
        <IdentityDetails product={candidates.length === 1 ? candidates[0] : undefined} ingredients={(result.ingredients || []) as Ingredient[]} />
      </section>)}</details>}
  </>;
}

function RequiredMark() {
  return <span className="intake-required-mark" aria-hidden="true"> *</span>;
}

export function ProductPicker({ label, onSelect, selected, disabled }: {
  label: string; onSelect: (product: CatalogProduct) => void; selected?: string; disabled?: boolean;
}) {
  const [query, setQuery] = useState(""), [found, setFound] = useState("");
  const [products, setProducts] = useState<CatalogProduct[]>([]), [busy, setBusy] = useState(false), [error, setError] = useState("");
  const id = useId();
  const term = query.trim();
  // Search never selects a product. Selection is an explicit click on its source ID.
  useEffect(() => {
    setProducts([]); setFound(""); setError("");
    if (!term || disabled) { setBusy(false); return; }
    const controller = new AbortController();
    let active = true;
    setBusy(true);
    const timer = window.setTimeout(async () => {
      try {
        const result = await api<{ medications: CatalogProduct[]; dataset_build: string }>("/api/reference/medications?q=" + encodeURIComponent(term), { signal: controller.signal });
        if (!active) return;
        setProducts(result.medications.map(product => ({ ...product, dataset_build: result.dataset_build }))); setFound(term);
      } catch (reason) {
        if (active) setError(reason instanceof Error ? reason.message : "Không tìm được danh mục.");
      } finally { if (active) setBusy(false); }
    }, 300);
    return () => { active = false; window.clearTimeout(timer); controller.abort(); };
  }, [term, disabled]);
  return <section className="catalog-picker" aria-label={label + " — kết quả"}>
    <label className="field" htmlFor={id}>{label}</label>
    <div className="button-row"><input id={id} value={query} placeholder="Gõ tên thuốc để tìm" disabled={disabled} onChange={event => setQuery(event.target.value)}
      onKeyDown={event => { if (event.key === "Enter") event.preventDefault(); }} /></div>
    {error && <p role="alert">{error}</p>}
    {busy && term && !disabled && <p role="status">Đang tìm…</p>}
    {found === term && found && <p role="status">{products.length ? `${products.length} kết quả cho “${found}”. Chọn đúng thuốc trên toa.` : `Không tìm thấy thuốc “${found}”. Thử tên khác trên toa.`}</p>}
    <div className="catalog-list">{(found === term ? products : []).map(product => <button className="catalog-product" type="button"
      key={product.id} disabled={disabled || busy} aria-pressed={selected === product.source_medication_id}
      aria-label={`Chọn ${product.brand_name} — ${product.source_medication_id}`} onClick={() => onSelect(product)}>
      <strong>{product.brand_name}</strong><span>{product.dosage_form || "Chưa có dạng thuốc"}, {product.manufacturer || "Chưa có nhà sản xuất"}</span>
      <span>{product.components?.map(component => component.ingredient_text_raw).join("; ")}</span>
      <small>SĐK: {product.registration_token || "chưa rõ"}, mã: {product.source_medication_id}</small>
    </button>)}</div>
  </section>;
}

function EntryEditor({ entry, source, ordinal, editable, busy, onSave, onDirty, onClose, evidence }: {
  entry: IntakeEntry; source?: EntrySource; ordinal: number; editable: boolean; busy: boolean; onClose?: () => void; evidence?: EntryEvidence;
  onSave: (entry: IntakeEntry, medication: MedicationFields, selected: CatalogProduct | null) => Promise<void>;
  onDirty: (id: string, value: boolean) => void;
}) {
  const original = entry.medication;
  const requirementsId = useId(), unclearId = useId();
  // Fields the photo reader is sure about start as plain text. Decided once, so a field never folds while someone types in it.
  const [folded, setFolded] = useState(() => {
    if (!evidence || entry.confirmed) return [];
    const values = fieldValues(original), sure = Object.keys(values).filter(field => values[field].trim() && !unclearFields(original, evidence).has(field));
    return sure.length < Object.keys(values).length ? sure : [];
  });
  const [name, setName] = useState(String(original.name_raw || ""));
  const [strength, setStrength] = useState(String(original.strength_raw || ""));
  const [form, setForm] = useState(String(original.dosage_form_raw || ""));
  const [dose, setDose] = useState(String(original.dose_raw || ""));
  const [timing, setTiming] = useState(String(original.administrations?.[0]?.timing_raw || ""));
  const [instructions, setInstructions] = useState(String(original.instructions_raw || ""));
  // Suggestions edit the unsaved form only. Core creates a new entry version on Save.
  const [corrections, setCorrections] = useState<Pick<Medicine, "nameCorrections" | "instructionCorrections">>({});
  const suggestionMedicine: Medicine = { id: entry.entry_version_id, name, strength,
    instruction: instructions, ingredient: "", time: "", verified: false, ...corrections };
  function applySuggestion(value: Medicine) {
    setName(value.name); setInstructions(value.instruction);
    setCorrections({ nameCorrections: value.nameCorrections, instructionCorrections: value.instructionCorrections });
  }
  const [selected, setSelected] = useState<CatalogProduct | null>(source?.selected_product ? {
    id: source.selected_product.medication_id, ...source.selected_product, dosage_form: source.selected_product.dosage_form || null,
  } : null);
  const initial = JSON.stringify([original.name_raw || "", original.strength_raw || "", original.dosage_form_raw || "",
    original.dose_raw || "", original.administrations?.[0]?.timing_raw || "", original.instructions_raw || "", source?.selected_product?.source_medication_id || ""]);
  const changed = editable && JSON.stringify([name, strength, form, dose, timing, instructions, selected?.source_medication_id || ""]) !== initial;
  useEffect(() => { onDirty(entry.entry_version_id, changed); return () => onDirty(entry.entry_version_id, false); },
    [entry.entry_version_id, changed, onDirty]);
  async function save() {
    const timingChanged = timing !== (original.administrations?.[0]?.timing_raw || "") || dose !== (original.dose_raw || "");
    const edited = new Set<string>();
    for (const [field, value] of Object.entries({name_raw:name, strength_raw:strength, dosage_form_raw:form, dose_raw:dose, instructions_raw:instructions}))
      if (value !== (original[field] || "")) edited.add(field);
    if (selected?.source_medication_id !== source?.selected_product?.source_medication_id) { edited.add("name_raw"); edited.add("dosage_form_raw"); }
    const medication: MedicationFields = { ...original, name_raw: name || null, strength_raw: strength || null,
      dosage_form_raw: form || null, dose_raw: dose || null, instructions_raw: instructions || null,
      // Preserve multi-administration details unless the user actually edits these fields.
      administrations: timingChanged ? (original.administrations?.length
        ? [{ ...original.administrations[0], timing_raw: timing || null, dose_raw: dose || null }, ...original.administrations.slice(1)]
        : timing ? [{ timing_raw: timing, dose_raw: dose || null, timing_slots_raw: [] }] : []) : original.administrations,
      evidence_text: [name, strength, form, dose, timing, instructions].filter(Boolean).join(", "),
      uncertain_fields: Array.isArray(original.uncertain_fields) ? original.uncertain_fields.filter(field => !edited.has(String(field))) : [] };
    await onSave(entry, medication, selected);
  }
  return <form className="medicine-editor intake-entry stack" aria-label={`Thuốc ${ordinal}`} onSubmit={event => { event.preventDefault(); void save(); }}>
    <div className="editor-header"><strong>{ordinal}. {original.name_raw || "Thuốc chưa đặt tên"}</strong>
      {entry.confirmed ? <Badge tone="success">Bản đã xác nhận</Badge> : <MissingChip medication={original} />}
      <UsageStatus medication={original} />
      {source?.input_source && source.input_source !== "OCR" && inputSourceLabels[source.input_source] && <span className="entry-source">{inputSourceLabels[source.input_source]}</span>}
      {onClose && <button type="button" className="text-button entry-close" disabled={changed} onClick={onClose}>Thu gọn</button>}</div>
    {source?.selected_product && <details><summary>Sản phẩm đã chọn</summary><p>Mã: {source.selected_product.source_medication_id}, phiên bản danh mục: {source.selected_product.dataset_build.slice(0, 12)}</p></details>}
    <fieldset className="intake-fieldset" disabled={busy || !editable}>
      {(!name || !strength || !form) && <p id={requirementsId} className="sr-only">Ô có dấu * là bắt buộc.</p>}
      <div className="two-grid">{([
        ["Tên thuốc", name, setName, "Ghi đúng tên trên toa hoặc bao bì", "name_raw"],
        ["Hàm lượng", strength, setStrength, "VD: 500 mg, 5 mg/ml", "strength_raw"],
        ["Dạng thuốc", form, setForm, "VD: Viên nén, viên nang, siro", "dosage_form_raw"],
        ["Liều mỗi lần", dose, setDose, "Số viên hoặc ml mỗi lần theo toa", "dose_raw"],
        ["Thời điểm", timing, setTiming, "Buổi hoặc giờ dùng ghi trên toa", "timing_raw"],
        ["Hướng dẫn", instructions, setInstructions, "Chép cách dùng được ghi trên toa", "instructions_raw"],
      ] as const).map(([label, value, change, placeholder, field], index) => {
        if (folded.includes(field)) return null;
        // Flag only while the value is still the one OCR read; an edited field has been checked.
        const unclear = Boolean(evidence?.fields[field]?.low_confidence && value && value === evidence.original[field]);
        const describedBy = [index < 3 && (!name || !strength || !form) ? requirementsId : "", unclear ? unclearId : ""].filter(Boolean).join(" ");
        return <div className="field-group" key={label}><label className="field"><span>{label}{index < 3 && <RequiredMark />}</span>
          <input aria-label={label + ' #' + ordinal} placeholder={placeholder} value={value} aria-describedby={describedBy || undefined}
            className={unclear ? "is-low-confidence" : undefined}
            aria-invalid={index < 3 && !value.trim() ? true : undefined} readOnly={label === "Tên thuốc" && Boolean(selected)} onChange={event => change(event.target.value)} /></label>
          {unclear && <small className="ocr-low-confidence" aria-hidden="true">Chữ trên ảnh không rõ</small>}
          {evidence && <EvidenceCrop evidence={evidence} field={field} label={label + ' #' + ordinal} />}</div>;
      })}</div>
      {folded.length > 0 && <div className="read-fields"><dl>{([["Tên thuốc", name, "name_raw"], ["Hàm lượng", strength, "strength_raw"], ["Dạng thuốc", form, "dosage_form_raw"],
        ["Liều mỗi lần", dose, "dose_raw"], ["Thời điểm", timing, "timing_raw"], ["Hướng dẫn", instructions, "instructions_raw"]] as const).filter(([, , field]) => folded.includes(field))
        .map(([label, value, field]) => <div key={field}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
        <button type="button" className="text-button" onClick={() => setFolded([])}>Sửa các mục này</button></div>}
      <p id={unclearId} className="sr-only">Chữ trên ảnh ở chỗ này không rõ, hãy đối chiếu kỹ với toa gốc.</p>
      {original.administrations && original.administrations.length > 1 && <small className="field-hint">Đang sửa cữ đầu tiên. Muốn sửa cữ khác, hãy nhắn với Tiểu Bạch.</small>}
      {!selected && <MedicineSpelling medicine={suggestionMedicine} onChange={applySuggestion} />}
      <InstructionReview medicine={suggestionMedicine} onChange={applySuggestion} />
      <details><summary>Tìm trong danh mục thuốc</summary>
        <ProductPicker label={`Tìm sản phẩm cho thuốc ${ordinal}`} disabled={busy || !editable} selected={selected?.source_medication_id}
          onSelect={product => { setSelected(product); setName(product.brand_name); setForm(product.dosage_form || ""); }} />
      </details>
      <button className="button secondary" disabled={!changed || busy} type="submit">Lưu thay đổi thuốc {ordinal}</button>
    </fieldset>
  </form>;
}

function Collapsible({ when, summary, visible, children }: { when: boolean; summary: string; visible: ReactNode; children: ReactNode }) {
  return when ? <>{visible}<details className="medicine-details"><summary>{summary}</summary>{children}</details></> : children;
}

export function CoreOcrReview({ review, sources, busy, hasDirty, onDirty, onSave, onConfirm, onAssess, onRevise, onChoose, stage = "intake", ocrNote = "", evidence = {} }: {
  stage?: "intake" | "verify" | "results" | "chat"; ocrNote?: string; evidence?: EvidenceMap;
  review: IntakeReview; sources: Record<string, EntrySource>; busy: boolean; hasDirty: boolean;
  onDirty: (id: string, value: boolean) => void;
  onSave: (entry: IntakeEntry, medication: MedicationFields, selected: CatalogProduct | null) => Promise<void>;
  onConfirm: () => void; onAssess: () => void; onRevise: () => void;
  onChoose: (choices: ProductChoice[]) => void;
}) {
  const [agreedRevision, setAgreedRevision] = useState("");
  const [showMessage, setShowMessage] = useState(false);
  const messageId = useId();
  const revision = review.workflow_id + ":" + review.revision;
  const agreed = !hasDirty && agreedRevision === revision;
  const completed = review.state === "COMPLETED";
  const editable = !["COMPLETED", "CANCELLED", "FAILED"].includes(review.state);
  const lowConfidence = review.entries.some(entry => Array.isArray(entry.medication.uncertain_fields) && entry.medication.uncertain_fields.includes('ocr_low_confidence'));
  const blockers = [...new Set((review.missing_blockers || []).map(blocker => blocker.question).filter(Boolean))];
  // The server message often repeats the first blocker question; show each sentence once.
  const message = (review.assistant_message || "").trim();
  const messageRepeatsBlocker = blockers.some(question => question.trim() === message);
  // Intake shows one medicine editor at a time. Track it by position: saving creates a new entry version id.
  const [chosen, setChosen] = useState<number | null>(null);
  const firstMissing = review.entries.findIndex(entry => missingRequired(entry.medication));
  useEffect(() => { // After a save, move on once the open medicine is complete.
    setChosen(previous => previous !== null && review.entries[previous] && !missingRequired(review.entries[previous].medication) ? null : previous);
  }, [review.revision]); // eslint-disable-line react-hooks/exhaustive-deps
  const isUnclear = (entry: IntakeEntry) => unclearFields(entry.medication, evidence[evidenceKey(entry)]).size > 0;
  const firstUnclear = review.entries.findIndex(isUnclear);
  const openIndex = chosen ?? (firstMissing >= 0 ? firstMissing : firstUnclear >= 0 ? firstUnclear : 0);
  const toCheck = review.entries.filter(entry => missingRequired(entry.medication) || isUnclear(entry)).length;
  // Next to a saved result the medicines are named, and their strength and use are one click away.
  const brief = stage === "results" && completed && Boolean(review.assessment_id);
  return <Card className="intake-form"><section aria-label="Bản nháp đã lưu trên máy chủ" className="stack">
    <CardHeading icon={<PencilLine />} title={stage === "results" ? "Thông tin đã xác nhận" : "Thông tin thuốc"} detail={`${review.entries.length} thuốc${!completed && toCheck ? `, ${toCheck} cần kiểm tra` : ""}`} action={<Badge tone={completed ? "success" : "neutral"}>{completed ? "Đã xác nhận" : "Bản nháp"}</Badge>} />
    {stage !== "chat" && stage !== "results" && (review.state === "AWAITING_CONFIRMATION" || completed || messageRepeatsBlocker) ?
      stage !== "intake" && message && !messageRepeatsBlocker && <div><button type="button" className="text-button" aria-expanded={showMessage} aria-controls={messageId} onClick={() => setShowMessage(!showMessage)}>Thông tin xử lý chi tiết</button>
        <div id={messageId} hidden={!showMessage}><p style={{ whiteSpace: "pre-wrap" }}>{review.assistant_message}</p></div></div> :
      stage !== "chat" && stage !== "results" && message && <p role="status" style={{ whiteSpace: "pre-wrap" }}>{review.assistant_message}</p>}
    {stage === "intake" && (ocrNote || lowConfidence) && review.entries.length > 0 &&
      <p className="read-note">{ocrNote && `${ocrNote} `}Ảnh có thể đọc sai, hãy so từng thuốc với toa gốc.</p>}
    {stage !== "intake" && lowConfidence && <Notice tone="warning" title="Ảnh có chỗ chưa rõ">Kiểm tra đủ số thuốc, tên, hàm lượng và cách dùng với toa gốc.</Notice>}
    {blockers.length > 0 && <Notice tone="warning" title="Cần bổ sung">{blockers.length === 1 ? <p>{blockers[0]}</p> :
      <ul className="blocker-list">{blockers.map((question, index) => <li key={index}>{question}</li>)}</ul>}</Notice>}
    {(stage === "verify" || stage === "results") && <Collapsible when={brief} summary="Xem hàm lượng và cách dùng"
      visible={<p>{review.entries.map((entry, index) => `${index + 1}. ${entry.medication.name_raw || "Chưa rõ tên"}`).join("; ")}</p>}><section className="medicine-confirmation" aria-label="Đối chiếu thuốc">
      {review.entries.some(entry => missingRequired(entry.medication)) && <p className="confirmation-help">Ô “Chưa có” hoặc “Chưa rõ” ở cột có dấu<RequiredMark /> cần bổ sung trong “Sửa thông tin thuốc”. Nếu không rõ, hãy hỏi Tiểu Bạch.</p>}
      <div className={`confirmation-scroll${stage === "results" ? " confirmation-scroll--stack" : ""}`} tabIndex={0} role="region" aria-label={stage === "results" ? "Bảng thuốc đã xác nhận" : "Bảng xác nhận thuốc, cuộn ngang để xem đầy đủ"}>
        <table className="confirmation-table"><caption className="sr-only">Thông tin thuốc cần đối chiếu với toa gốc</caption>
          <thead><tr><th scope="col">Thuốc{!completed && <RequiredMark />}</th><th scope="col">Hàm lượng{!completed && <RequiredMark />}</th><th scope="col">Cách dùng</th>{!completed && <th scope="col">Xác nhận</th>}</tr></thead>
          <tbody>{review.entries.map((entry, index) => <tr key={entry.entry_version_id} className={entry.confirmed ? "is-confirmed" : undefined}>
            <th scope="row"><strong>{index + 1}. {entry.medication.name_raw || "Chưa rõ tên"}</strong><UnclearNote fields={unclearFields(entry.medication, evidence[evidenceKey(entry)])} field="name_raw" />
              <small>Dạng thuốc{!completed && <RequiredMark />}: {entry.medication.dosage_form_raw || "Chưa rõ"}</small><UsageStatus medication={entry.medication} /></th>
            <td data-label="Hàm lượng">{entry.medication.strength_raw || "Chưa có"}<UnclearNote fields={unclearFields(entry.medication, evidence[evidenceKey(entry)])} field="strength_raw" /></td>
            <td data-label="Cách dùng" className="confirmation-instruction">{usageText(entry.medication) || "Chưa có"}</td>
            {!completed && <td data-label="Xác nhận"><Badge tone={entry.confirmed ? "success" : missingRequired(entry.medication) ? "warning" : "neutral"}>{entry.confirmed ? "Đã xác nhận" : missingRequired(entry.medication) ? "Cần bổ sung" : "Chờ xác nhận"}</Badge></td>}
          </tr>)}</tbody>
        </table>
      </div>
    </section></Collapsible>}
    {stage === "chat" && review.entries.length > 0 && <details><summary>Danh sách thuốc trong cuộc trò chuyện</summary><div className="medicine-list">{review.entries.map(entry =>
      <div className="medicine-row" key={entry.entry_version_id}><span className="medicine-stripe" /><div className="grow"><strong>{entry.medication.name_raw} {entry.medication.strength_raw}</strong><p>{entry.medication.instructions_raw || entry.medication.dose_raw}</p><UsageStatus medication={entry.medication} brief /></div></div>)}</div><Link to="/intake">Xem và sửa thông tin thuốc</Link></details>}
    {stage === "intake" && review.entries.map((entry, index) => index === openIndex
      ? <EntryEditor key={revision.split(":")[0] + ":" + entry.entry_version_id} evidence={evidence[evidenceKey(entry)]}
        entry={entry} ordinal={index + 1} source={sources[entry.entry_version_id]} busy={busy} editable={editable} onDirty={onDirty} onSave={onSave}
        onClose={review.entries.length > 1 ? () => setChosen(-1) : undefined} />
      : <div className="entry-summary" key={entry.entry_version_id} aria-label={`Tóm tắt thuốc ${index + 1}`}>
        <div className="entry-summary-main"><strong>{index + 1}. {entry.medication.name_raw || "Chưa rõ tên"}</strong>
          <span>{[entry.medication.strength_raw, entry.medication.dose_raw, entry.medication.administrations?.[0]?.timing_raw].filter(Boolean).join(", ") || "Chưa có hàm lượng, liều"}</span>
          <UsageStatus medication={entry.medication} brief /></div>
        {entry.confirmed ? <Badge tone="success">Bản đã xác nhận</Badge> : missingRequired(entry.medication) ? <MissingChip medication={entry.medication} /> : isUnclear(entry) ? <Badge tone="warning">Chữ trên ảnh không rõ</Badge> : <span />}
        <button type="button" className="button secondary entry-open" disabled={busy || hasDirty}
          title={hasDirty ? "Lưu thuốc đang sửa trước" : undefined} onClick={() => setChosen(index)}>Sửa thuốc {index + 1}</button>
      </div>)}
    {stage === "verify" && <details><summary>Sửa thông tin thuốc</summary><div className="stack">{review.entries.map((entry, index) => <EntryEditor key={entry.entry_version_id} evidence={evidence[evidenceKey(entry)]}
      entry={entry} ordinal={index + 1} source={sources[entry.entry_version_id]} busy={busy} editable={editable} onDirty={onDirty} onSave={onSave} />)}</div></details>}
    {stage === "verify" && editable && review.entries.length > 0 && <>
      <p className="next-step" role="status"><strong>Bước tiếp theo:</strong> {
        hasDirty ? "Bạn còn thay đổi chưa lưu trong “Sửa thông tin thuốc”. Bấm “Lưu thay đổi thuốc …” trước khi xác nhận."
        : review.state !== "AWAITING_CONFIRMATION" ? "Bổ sung các thông tin còn thiếu ở trên, sau đó quay lại xác nhận."
        : !agreed ? "Đối chiếu bảng trên với toa gốc, đánh dấu ô bên dưới rồi bấm “Xác nhận danh sách”."
        : "Bấm “Xác nhận danh sách” để chuyển sang kiểm tra tương tác."}</p>
      <label><input type="checkbox" checked={agreed} disabled={busy || hasDirty || review.state !== "AWAITING_CONFIRMATION"}
        onChange={event => setAgreedRevision(event.target.checked ? revision : "")} /> Tôi đã đối chiếu danh sách với toa gốc.</label>
      <button className="button" disabled={busy || !agreed || review.state !== "AWAITING_CONFIRMATION"} onClick={onConfirm}>Xác nhận danh sách</button>
    </>}
    {stage === "results" && !completed && <Notice>Bạn cần xem lại và xác nhận toa trước khi đánh giá. <Link to="/verify">Đến bước xác nhận</Link></Notice>}
    {stage === "results" && completed && <>
      <div className="button-row"><button className={review.assessment_id ? "button secondary" : "button"} disabled={busy} onClick={onAssess}>Kiểm tra tương tác</button>
        <button className="button secondary" disabled={busy} onClick={onRevise}>Sửa danh sách đã xác nhận</button></div>
    </>}
    {stage === "results" && <IdentificationResults key={revision} review={review} busy={busy} onChoose={onChoose} />}
    {stage === "results" && review.identification_results?.length && review.qa_results?.length
      ? <details><summary>Xem lại câu trả lời của Tiểu Bạch</summary>{review.qa_results.map((answer, index) => <QaAnswer key={index} answer={answer} stage={stage} />)}</details>
      : review.qa_results?.map((answer, index) => <QaAnswer key={index} answer={answer} stage={stage} />)}
  </section></Card>;
}
