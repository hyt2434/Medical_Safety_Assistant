import { useEffect, useRef } from "react";
import type { ReactNode } from "react";
import { CircleHelp, Copy, Info, OctagonAlert, ShieldAlert, TriangleAlert } from "lucide-react";
import type { IntakeDetails, IntakeReview, SafetyFinding } from "./api";
import { Badge, Card, Notice } from "./components";

/* Shows what Module 3 stored; nothing is assessed or re-graded here.
   An unknown code gets the most cautious wording and is never dropped. */

type Assessment = NonNullable<IntakeDetails["assessment"]>;
type Tone = "danger" | "warning" | "info" | "neutral";
type Group = { rank: number; badge: string; tone: Tone; icon: typeof Info; kind: string; urgent?: boolean };
// The order (rank) is display only. An unrated interaction comes before a minor one: unrated is not mild.
const groups: Record<string, Group> = {
  CONTRAINDICATED: { rank: 0, badge: "Chống chỉ định", tone: "danger", icon: OctagonAlert, kind: "Tương tác thuốc", urgent: true },
  MAJOR: { rank: 1, badge: "Nghiêm trọng", tone: "danger", icon: OctagonAlert, kind: "Tương tác thuốc", urgent: true },
  SOURCE_CONFLICT: { rank: 2, badge: "Nguồn chưa thống nhất", tone: "danger", icon: CircleHelp, kind: "Tương tác thuốc", urgent: true },
  MODERATE: { rank: 3, badge: "Trung bình", tone: "warning", icon: TriangleAlert, kind: "Tương tác thuốc" },
  DUPLICATE_INGREDIENT: { rank: 4, badge: "Trùng hoạt chất", tone: "warning", icon: Copy, kind: "Hai thuốc có cùng hoạt chất" },
  UNKNOWN: { rank: 5, badge: "Chưa rõ mức độ", tone: "neutral", icon: CircleHelp, kind: "Tương tác thuốc" },
  MINOR: { rank: 6, badge: "Nhẹ", tone: "info", icon: Info, kind: "Tương tác thuốc" },
  OTHER: { rank: 2, badge: "Cần xem lại", tone: "warning", icon: CircleHelp, kind: "Phát hiện khác" },
};
const groupKey = (finding: SafetyFinding) => {
  const key = finding.finding_type === "DDI" ? finding.severity : finding.finding_type;
  return key in groups ? key : finding.finding_type === "DDI" ? "UNKNOWN" : "OTHER";
};
/** Not a warning about a pair: Module 3 could not check this medicine fully. */
const isGap = (finding: SafetyFinding) => ["UNRESOLVED", "COVERAGE_LIMITATION", "SYSTEM_ISSUE"].includes(finding.finding_type);

type SourceRow = { Level?: string; Drug_A?: string; Drug_B?: string; DDInterID_A?: string; DDInterID_B?: string };
type Source = { source_severity?: string; artifact_sha256?: string; csv?: string; source_id?: string;
  locator?: { uri?: string | null; filename?: string | null; csv_record_1_based?: number | null };
  record?: { mechanism?: string | null; management?: string | null; raw_source_row?: SourceRow };
  source_attributes?: { accepted_normalized_name?: string } };
type Evidence = { component_refs?: { entry_version_id: string }[]; sources?: Source[]; limitations?: string[] };
const evidenceOf = (finding: SafetyFinding) => (finding.evidence || {}) as Evidence;

export const gapReasons: Record<string, string> = {
  "Loaded interaction coverage is not exhaustive": "Dữ liệu DDInter đang dùng chưa bao gồm mọi tương tác thuốc.",
  NO_MAPPING_RECORD_FOR_COMPONENT: "Có hoạt chất chưa có dữ liệu tương tác để kiểm tra.",
  MULTIPLE_APPROVED_TARGETS_APPLICABILITY_NOT_DISAMBIGUATED: "Có hoạt chất ứng với nhiều mục trong DDInter nên chưa kiểm tra chắc chắn được.",
  MAPPING_TARGET_MISSING_OR_OUTSIDE_LOADED_IDENTITY_SCOPE: "Có hoạt chất nằm ngoài dữ liệu DDInter đang dùng.",
};

/** Names come from the confirmed list, numbered as in that list. */
function nameLookup(review: IntakeReview) {
  return (id?: string, fallback?: string | null) => {
    const index = review.entries.findIndex(entry => entry.entry_version_id === id);
    const name = review.entries[index]?.medication.name_raw || fallback || "Thuốc chưa rõ tên";
    return { ordinal: index >= 0 ? index + 1 : null, name };
  };
}
type Names = ReturnType<typeof nameLookup>;
type Medicine = { ordinal: number | null; name: string; ingredient?: string | null; sourceName?: string | null };
const byListOrder = (a: { ordinal: number | null }, b: { ordinal: number | null }) => (a.ordinal ?? 999) - (b.ordinal ?? 999);
function medicinesOf(finding: SafetyFinding, names: Names): Medicine[] {
  const found: Medicine[] = finding.medicines?.length
    ? finding.medicines.map(item => ({ ...names(item.entry_version_id, item.name), ingredient: item.ingredient, sourceName: item.source_name }))
    : (evidenceOf(finding).component_refs || []).map(ref => names(ref.entry_version_id));
  return found.sort(byListOrder);
}
const substance = (medicine?: Medicine) => medicine?.ingredient || medicine?.sourceName || medicine?.name || "thuốc chưa rõ tên";

function explanation(finding: SafetyFinding, medicines: Medicine[]) {
  const pair = `${substance(medicines[0])} và ${substance(medicines[1])}`;
  switch (groupKey(finding)) {
    case "DUPLICATE_INGREDIENT": return `Cả hai thuốc đều có ${substance(medicines[0])}. Dùng cả hai có thể khiến bạn nhận nhiều hoạt chất này hơn dự kiến. Hệ thống chưa tính tổng lượng bạn dùng.`;
    case "SOURCE_CONFLICT": return `DDInter có nhiều bản ghi về ${pair} nhưng xếp mức độ khác nhau. Hệ thống không tự chọn một mức; hãy xem đây là cảnh báo cần hỏi sớm.`;
    case "OTHER": return "Hệ thống có ghi nhận một điểm cần xem lại nhưng chưa giải thích được cho bạn. Chưa giải thích được không có nghĩa là an toàn.";
    case "UNKNOWN": return `DDInter ghi nhận ${pair} có tương tác với nhau nhưng chưa xếp mức độ. Chưa rõ mức độ không có nghĩa là nhẹ hay an toàn.`;
    case "CONTRAINDICATED": return `DDInter ghi nhận ${pair} có tương tác với nhau và xếp mức chống chỉ định.`;
    default: return `DDInter ghi nhận ${pair} có tương tác với nhau và xếp mức ${groups[groupKey(finding)].badge.toLowerCase()}.`;
  }
}
function NextSteps({ finding }: { finding: SafetyFinding }) {
  const key = groupKey(finding);
  return <ul>
    <li>{groups[key].urgent ? "Liên hệ bác sĩ hoặc dược sĩ càng sớm càng tốt và cho họ xem cảnh báo này."
      : key === "DUPLICATE_INGREDIENT" ? "Hỏi bác sĩ hoặc dược sĩ xem có đúng là bạn cần dùng cả hai thuốc này không."
      : "Hỏi bác sĩ hoặc dược sĩ về hai thuốc này và cho họ xem cảnh báo."}</li>
    <li>Trong khi chờ tư vấn, không tự ngừng thuốc và không tự đổi liều.</li>
    {groups[key].urgent && <li>Nếu bạn khó thở, co giật hoặc lơ mơ, hãy gọi ngay <a href="tel:115">115</a>.</li>}
  </ul>;
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return <div><dt>{label}</dt><dd>{children}</dd></div>;
}
function EvidenceDetails({ finding }: { finding: SafetyFinding }) {
  const sources = evidenceOf(finding).sources || [];
  return <details className="safety-evidence"><summary>Nguồn và bằng chứng</summary>
    {!sources.length && <p>Phát hiện này không kèm bản ghi nguồn.</p>}
    {sources.map((source, index) => {
      const row = source.record?.raw_source_row;
      return row ? <dl key={index}>
        <Fact label="Nguồn">Cơ sở dữ liệu tương tác thuốc DDInter</Fact>
        <Fact label="Cặp hoạt chất trong nguồn"><span lang="en">{row.Drug_A} – {row.Drug_B}</span></Fact>
        <Fact label="Mức độ ghi trong nguồn"><span lang="en">{row.Level || source.source_severity}</span></Fact>
        <Fact label="Mã DDInter">{row.DDInterID_A} – {row.DDInterID_B}</Fact>
        <Fact label="Vị trí bản ghi">{source.locator?.uri ? <a href={source.locator.uri} target="_blank" rel="noreferrer">{source.locator.filename || "Tệp dữ liệu DDInter"}</a> : source.locator?.filename || "Chưa rõ tệp"}
          {source.locator?.csv_record_1_based ? `, bản ghi số ${source.locator.csv_record_1_based}` : ""}</Fact>
        {source.artifact_sha256 && <Fact label="Mã kiểm chứng tệp (SHA-256)"><code>{source.artifact_sha256}</code></Fact>}
      </dl> : <dl key={index}>
        <Fact label="Nguồn">Danh mục hoạt chất của thuốc đăng ký</Fact>
        {source.source_attributes?.accepted_normalized_name && <Fact label="Hoạt chất">{source.source_attributes.accepted_normalized_name}</Fact>}
        {source.source_id && <Fact label="Mã bản ghi"><code>{source.source_id}</code></Fact>}
        {source.artifact_sha256 && <Fact label="Mã kiểm chứng tệp (SHA-256)"><code>{source.artifact_sha256}</code></Fact>}
      </dl>;
    })}
    {sources.some(source => source.record && !source.record.mechanism && !source.record.management) &&
      <p>Bản ghi này không nêu cơ chế, triệu chứng hay cách xử trí.</p>}
  </details>;
}

function FindingCard({ finding, names, ordinal }: { finding: SafetyFinding; names: Names; ordinal: number }) {
  const key = groupKey(finding), group = groups[key], Icon = group.icon;
  const medicines = medicinesOf(finding, names);
  return <article className={`safety-finding safety-finding--${group.tone}`} data-group={key}
    aria-label={`Cảnh báo ${ordinal}: ${group.badge}, ${medicines.map(item => item.name).join(" và ") || "thuốc chưa rõ tên"}`}>
    <header><Badge tone={group.tone}><Icon size={16} aria-hidden="true" /> {group.badge}</Badge><span>{group.kind}</span></header>
    <div className="safety-pair">{(medicines.length ? medicines : [{ ordinal: null, name: "Thuốc chưa rõ tên" } as Medicine]).map((medicine, index) => <div key={index}>
      <strong>{medicine.name}</strong>
      <span>Hoạt chất: {medicine.ingredient || medicine.sourceName || "chưa rõ"}{medicine.ingredient && medicine.sourceName && medicine.ingredient.toLowerCase() !== medicine.sourceName.toLowerCase() ? ` (DDInter gọi là ${medicine.sourceName})` : ""}</span>
    </div>)}</div>
    <p>{explanation(finding, medicines)}</p>
    <h4>Bạn nên làm gì?</h4><NextSteps finding={finding} />
    <EvidenceDetails finding={finding} />
  </article>;
}

const interactionStatus = (status: string | undefined, partial: boolean) => status === "INTERACTION_DETECTED" ? "Có cảnh báo" + (partial ? "; còn hoạt chất chưa kiểm tra được" : "")
  : status === "SOURCE_CONFLICT" ? "Nguồn chưa thống nhất, xem cảnh báo"
  : status === "NO_RECORD_IN_LOADED_SUBSET" ? "Không thấy bản ghi trong DDInter; chưa thể kết luận là an toàn" + (partial ? ". Còn hoạt chất chưa kiểm tra được" : "")
  : "Chưa kiểm tra được";
const duplicateStatus = (status: string | undefined) => status === "DUPLICATE_DETECTED" ? "Có hoạt chất trùng, xem cảnh báo"
  : status === "NO_DUPLICATE_IN_ASSESSED_SCOPE" ? "Không thấy hoạt chất trùng" : "Chưa kiểm tra được";
function PairList({ assessment, names }: { assessment: Assessment; names: Names }) {
  const ddi = assessment.check_results.ddi?.pair_results || [], duplicate = assessment.check_results.duplicate_ingredient?.pair_results || [];
  const incomplete = new Set(assessment.findings.filter(isGap).flatMap(finding => (finding.medicines || []).map(item => item.entry_version_id)));
  const same = (left: string[], right: string[]) => left.length === right.length && left.every(id => right.includes(id));
  if (!ddi.length) return null;
  return <details className="safety-pairs"><summary>Xem từng cặp thuốc đã đối chiếu ({ddi.length} cặp)</summary>
    <ul>{ddi.map((pair, index) => <li key={index}><strong>{pair.entry_version_ids.map(id => names(id)).sort(byListOrder).map(item => item.name).join(" và ")}</strong>
      <span>Tương tác thuốc: {interactionStatus(pair.status, pair.entry_version_ids.some(id => incomplete.has(id)))}.</span>
      <span>Trùng hoạt chất: {duplicateStatus(duplicate.find(item => same(item.entry_version_ids, pair.entry_version_ids))?.status)}.</span></li>)}</ul>
  </details>;
}

function Gaps({ assessment, review, names }: { assessment: Assessment; review: IntakeReview; names: Names }) {
  const checks = [assessment.check_results.ddi, assessment.check_results.duplicate_ingredient];
  const interrupted = assessment.execution_status !== "COMPLETED" || checks.some(check => check?.execution !== "COMPLETED");
  const gaps = assessment.findings.filter(isGap).map(finding => ({ finding, medicine: medicinesOf(finding, names)[0] }))
    .sort((a, b) => byListOrder(a.medicine || { ordinal: null }, b.medicine || { ordinal: null }));
  const reasons = (finding: SafetyFinding, ordinal?: number | null) => {
    const id = finding.medicines?.[0]?.entry_version_id;
    const identity = review.identification_results?.find(result => (result.confirmation_evidence as { entry_version_id?: string } | undefined)?.entry_version_id === id);
    if (identity?.core_match_status && identity.core_match_status !== "SELECTED") return [`Chưa xác định được đúng sản phẩm trong danh mục.${ordinal ? ` Chọn hoặc sửa lại thuốc ${ordinal} ở phần dưới.` : ""}`];
    const known = [...new Set((evidenceOf(finding).limitations || []).map(code => gapReasons[code]).filter(Boolean))];
    return known.length ? known : ["Thiếu thông tin nhận diện hoặc dữ liệu tương tác."];
  };
  return <section className="safety-gaps" aria-label="Phần chưa kiểm tra được">
    {interrupted && <Notice tone="warning" title="Lần kiểm tra bị gián đoạn">Có thể còn cảnh báo chưa hiện ra. Hãy bấm “Nhận diện và đánh giá tương tác” để thử lại.</Notice>}
    <h3>Kiểm tra chưa đầy đủ</h3>
    <ul>
      {gaps.map(({ finding, medicine }, index) => <li key={index}><strong>{medicine?.name || "Một thuốc chưa rõ tên"}:</strong> {reasons(finding, medicine?.ordinal).join(" ")} Có thể còn tương tác chưa được phát hiện.</li>)}
      <li>Dữ liệu DDInter đang dùng chưa bao gồm mọi tương tác thuốc.</li>
    </ul>
    <PairList assessment={assessment} names={names} />
  </section>;
}

/** Always shown on the results page: these are not part of any check, whatever the profile says. */
function NotAssessed() {
  return <section className="safety-scope" aria-label="Thông tin chưa được xét">
    <h3>Hệ thống chưa xét dị ứng và thai kỳ</h3>
    <p>Kết quả cũng <strong>không</strong> tính đến việc cho con bú, bệnh nền, liều dùng và giờ uống thuốc. Điều này đúng cả khi bạn đã ghi các thông tin đó trong hồ sơ. Hãy nói trực tiếp với bác sĩ hoặc dược sĩ.</p>
  </section>;
}

const missingData = (review: IntakeReview) => (review.qa_results || []).some(answer => answer.status === "UNAVAILABLE" && answer.limitations.some(text => /dataset|Core build/i.test(text)));
function notAssessed(review: IntakeReview) {
  if (review.state !== "COMPLETED") return { badge: "CHƯA CÓ ĐÁNH GIÁ", title: "Thuốc chưa được đánh giá", text: "Bạn cần xác nhận danh sách thuốc trước khi kiểm tra." };
  if (missingData(review)) return { badge: "CHƯA KIỂM TRA ĐƯỢC", title: "Chưa thể kiểm tra tương tác", text: "Hệ thống chưa có dữ liệu tương tác thuốc nên chưa kiểm tra được. Danh sách thuốc của bạn vẫn được lưu; hãy thử lại sau hoặc hỏi bác sĩ, dược sĩ." };
  if (review.entries.filter(entry => !entry.medication.negation_raw).length < 2) return { badge: "CHƯA CÓ ĐÁNH GIÁ", title: "Thuốc chưa được đánh giá", text: "Cần ít nhất 2 thuốc còn đang dùng để kiểm tra tương tác. Nếu bạn còn dùng thuốc khác, hãy chọn “Sửa danh sách đã xác nhận” để thêm vào." };
  return { badge: "CHƯA CÓ ĐÁNH GIÁ", title: "Thuốc chưa được đánh giá", text: "Bấm “Nhận diện và đánh giá tương tác” bên dưới để bắt đầu kiểm tra." };
}
function headline(assessment: Assessment, warnings: SafetyFinding[]) {
  const urgent = warnings.filter(finding => groups[groupKey(finding)].urgent).length;
  if (urgent) return { tone: "danger" as Tone, title: `Có ${urgent} cảnh báo cần hỏi bác sĩ hoặc dược sĩ sớm`, text: "" };
  if (warnings.length) return { tone: "warning" as Tone, title: `Có ${warnings.length} cảnh báo cần lưu ý`, text: "" };
  const pairs = assessment.check_results.ddi?.pair_results || [];
  if (!pairs.some(pair => pair.status !== "UNASSESSED")) return { tone: "warning" as Tone, title: "Chưa kiểm tra được tương tác giữa các thuốc này", text: "Hệ thống thiếu thông tin hoặc dữ liệu nên chưa thể kết luận." };
  return { tone: "info" as Tone, title: "Chưa thấy cảnh báo trong phần đã kiểm tra", text: pairs.some(pair => pair.status === "UNASSESSED") ? "Còn cặp thuốc chưa kiểm tra được. Xem phần “Kiểm tra chưa đầy đủ” bên dưới." : "DDInter không có bản ghi tương tác giữa các thuốc này trong dữ liệu đang dùng." };
}

/** The automatic check does not read the health profile, so checking again would not cover the change. */
export const ProfileChanged = () => <Notice tone="warning" title="Hồ sơ sức khỏe đã thay đổi sau lần kiểm tra này">
  Kiểm tra tự động chưa xét hồ sơ này. Hãy báo thay đổi cho bác sĩ hoặc dược sĩ.</Notice>;

export function SafetyResults({ review, assessment, stale }: { review: IntakeReview; assessment: IntakeDetails["assessment"]; stale: boolean }) {
  const names = nameLookup(review);
  const title = useRef<HTMLHeadingElement>(null);
  // The check is started further down the page, so bring a new result into view. A reload already starts at the top.
  const seen = useRef(review.assessment_id);
  useEffect(() => {
    if (review.assessment_id && seen.current !== review.assessment_id) { title.current?.focus({ preventScroll: true }); title.current?.scrollIntoView({ block: "center" }); }
    seen.current = review.assessment_id;
  }, [review.assessment_id]);
  if (!assessment) {
    const state = notAssessed(review);
    return <><section className="result-banner"><span className="result-icon"><ShieldAlert size={35} aria-hidden="true" /></span>
      <div><Badge tone="info">{state.badge}</Badge><h2>{state.title}</h2><p>{state.text}</p>
        <p>Chưa kiểm tra không có nghĩa là an toàn.</p></div></section><NotAssessed /></>;
  }
  const warnings = assessment.findings.filter(finding => !isGap(finding))
    .map((finding, index) => ({ finding, index })).sort((a, b) => groups[groupKey(a.finding)].rank - groups[groupKey(b.finding)].rank || a.index - b.index).map(item => item.finding);
  const counts = [...new Set(warnings.map(groupKey))].map(key => ({ key, count: warnings.filter(finding => groupKey(finding) === key).length }));
  const top = headline(assessment, warnings);
  return <Card className="safety-results"><section aria-label="Kết quả tương tác thực tế" className="stack">
    <div className={`safety-summary safety-summary--${top.tone}`}>
      <ShieldAlert size={32} aria-hidden="true" />
      <div><h2 ref={title} tabIndex={-1}>{top.title}</h2>{top.text && <p>{top.text}</p>}
        {counts.length > 1 && <ul className="safety-counts" aria-label="Số cảnh báo theo loại">{counts.map(({ key, count }) => <li key={key}><Badge tone={groups[key].tone}>{count} {groups[key].badge}</Badge></li>)}</ul>}
      </div>
    </div>
    {stale && <Notice tone="warning" title="Đây là kết quả đã lưu trước đó">Yêu cầu vừa rồi gặp lỗi. Bấm “Tải lại bản đã lưu” để xem bản mới nhất.</Notice>}
    {assessment.profile_changed && <ProfileChanged />}
    {warnings.map((finding, index) => <FindingCard key={finding.id || index} finding={finding} names={names} ordinal={index + 1} />)}
    <p className="safety-reminder"><strong>Chưa thấy cảnh báo không có nghĩa là an toàn.</strong> Không tự đổi liều hoặc ngừng thuốc khi chưa hỏi bác sĩ hoặc dược sĩ.</p>
    <Gaps assessment={assessment} review={review} names={names} />
    <NotAssessed />
  </section></Card>;
}
