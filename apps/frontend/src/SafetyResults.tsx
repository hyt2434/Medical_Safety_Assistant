import { useEffect, useRef } from "react";
import type { ReactNode } from "react";
import { CircleHelp, Copy, Info, OctagonAlert, ShieldAlert, TriangleAlert } from "lucide-react";
import type { IntakeDetails, IntakeReview, SafetyFinding } from "./api";
import { Badge, Card, Notice } from "./components";
import { byListOrder, byMedicine, cardsOf, groups, isGap, isUrgent, medicinesOf, nameLookup, pairTotals, warningsOf, wasInterrupted } from "./safetyPresentation";
import type { Assessment, GroupKey, Medicine, Names, Tone, Warning } from "./safetyPresentation";

/* Shows what Module 3 stored; nothing is assessed or re-graded here (the arrangement is in safetyPresentation.ts).
   Every pair and its level is always visible. Only ingredients, sources and technical data may need a click. */

const icons: Record<GroupKey, typeof Info> = { CONTRAINDICATED: OctagonAlert, MAJOR: OctagonAlert, SOURCE_CONFLICT: CircleHelp, OTHER: CircleHelp,
  MODERATE: TriangleAlert, DUPLICATE_INGREDIENT: Copy, UNKNOWN: CircleHelp, MINOR: Info };
const LevelBadge = ({ level }: { level: GroupKey }) => { const Icon = icons[level];
  return <Badge tone={groups[level].tone}><Icon size={16} aria-hidden="true" /> {groups[level].badge}</Badge>; };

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

const substance = (medicine?: Medicine) => medicine?.ingredient || medicine?.sourceName || medicine?.name || "thuốc chưa rõ tên";
const pairName = (medicines: Medicine[]) => medicines.map(item => item.name).join(" và ") || "Thuốc chưa rõ tên";
const ingredientOf = (medicine: Medicine) => (medicine.ingredient || medicine.sourceName || "chưa rõ")
  + (medicine.ingredient && medicine.sourceName && medicine.ingredient.toLowerCase() !== medicine.sourceName.toLowerCase() ? ` (DDInter gọi là ${medicine.sourceName})` : "");
const ingredientsOf = (medicines: Medicine[]) => [...new Set(medicines.map(ingredientOf))].join(" và ") || "chưa rõ";

function explanation({ key, medicines }: Warning) {
  switch (key) {
    case "DUPLICATE_INGREDIENT": return `Cả hai thuốc đều có ${substance(medicines[0])}. Dùng cả hai có thể khiến bạn nhận nhiều hoạt chất này hơn dự kiến. Hệ thống chưa tính tổng lượng bạn dùng.`;
    case "SOURCE_CONFLICT": return "DDInter có nhiều bản ghi về hai hoạt chất này nhưng xếp mức độ khác nhau. Hệ thống không tự chọn một mức; hãy xem đây là cảnh báo cần hỏi sớm.";
    case "OTHER": return "Hệ thống có ghi nhận một điểm cần xem lại nhưng chưa giải thích được cho bạn. Chưa giải thích được không có nghĩa là an toàn.";
    case "UNKNOWN": return "DDInter ghi nhận hai hoạt chất này có tương tác với nhau nhưng chưa xếp mức độ. Chưa rõ mức độ không có nghĩa là nhẹ hay an toàn.";
    default: return `DDInter ghi nhận hai hoạt chất này có tương tác với nhau và xếp mức ${groups[key].badge.toLowerCase()}.`;
  }
}
const groupExplanation = (key: GroupKey) => key === "DUPLICATE_INGREDIENT" ? "Hai thuốc trong mỗi cặp có cùng hoạt chất. Dùng cả hai có thể khiến bạn nhận nhiều hoạt chất đó hơn dự kiến. Hệ thống chưa tính tổng lượng bạn dùng."
  : key === "UNKNOWN" ? "DDInter ghi nhận từng cặp dưới đây có tương tác với nhau nhưng chưa xếp mức độ. Chưa rõ mức độ không có nghĩa là nhẹ hay an toàn."
  : `DDInter ghi nhận từng cặp dưới đây có tương tác với nhau và xếp mức ${groups[key].badge.toLowerCase()}.`;
const DuplicateStep = () => <p>Hỏi bác sĩ hoặc dược sĩ xem có đúng là bạn cần dùng cả hai thuốc này không.</p>;
/** What to do, once for the whole page, as the most important warning asks. */
function NextSteps({ urgent, any }: { urgent: boolean; any: boolean }) {
  if (!any) return <p>Không tự đổi liều hoặc ngừng thuốc khi chưa hỏi bác sĩ hoặc dược sĩ.</p>;
  return <ul>
    <li>{urgent ? "Liên hệ bác sĩ hoặc dược sĩ càng sớm càng tốt và cho họ xem trang này." : "Hỏi bác sĩ hoặc dược sĩ về các thuốc được cảnh báo và cho họ xem trang này."}</li>
    <li>Trong khi chờ tư vấn, không tự ngừng thuốc và không tự đổi liều.</li>
    {urgent && <li>Nếu bạn khó thở, co giật hoặc lơ mơ, hãy gọi ngay <a href="tel:115">115</a>.</li>}
  </ul>;
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return <div><dt>{label}</dt><dd>{children}</dd></div>;
}
function EvidenceList({ finding }: { finding: SafetyFinding }) {
  const sources = evidenceOf(finding).sources || [];
  return <>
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
  </>;
}
const EvidenceDetails = ({ finding }: { finding: SafetyFinding }) =>
  <details className="safety-evidence"><summary>Nguồn và bằng chứng</summary><EvidenceList finding={finding} /></details>;

function FindingCard({ warning, ordinal }: { warning: Warning; ordinal: number }) {
  const { finding, key, medicines } = warning;
  return <article className={`safety-finding safety-finding--${groups[key].tone}`} data-group={key} aria-label={`Cảnh báo ${ordinal}: ${groups[key].badge}, ${pairName(medicines)}`}>
    <header><LevelBadge level={key} /><h3>{pairName(medicines)}</h3></header>
    <p className="safety-ingredients">Hoạt chất: {ingredientsOf(medicines)}</p>
    <p>{explanation(warning)}</p>
    {key === "DUPLICATE_INGREDIENT" && <DuplicateStep />}
    <EvidenceDetails finding={finding} />
  </article>;
}
/** A pair in a shared card: the names are always visible, a click shows ingredients and sources. */
const PairRow = ({ warning: { finding, key, medicines } }: { warning: Warning }) => <li><details className="safety-evidence safety-pair-row">
  <summary><strong>{pairName(medicines)}</strong>{key === "DUPLICATE_INGREDIENT" && `: cùng có ${substance(medicines[0])}`}</summary>
  <p>Hoạt chất: {ingredientsOf(medicines)}</p><EvidenceList finding={finding} /></details></li>;
function GroupCard({ warnings, repeated }: { warnings: Warning[]; repeated: (warning: Warning) => boolean }) {
  const key = warnings[0].key;
  // Many unrated pairs are listed by medicine when that is shorter; every pair still stands there once.
  const { rows, rest } = byMedicine(warnings), grouped = key === "UNKNOWN" && rows.length + rest.length < warnings.length;
  return <article className={`safety-finding safety-finding--${groups[key].tone}`} data-group={key} aria-label={`${warnings.length} cặp thuốc: ${groups[key].badge}`}>
    <header><LevelBadge level={key} /><h3>{warnings.length} cặp thuốc</h3></header>
    <p>{groupExplanation(key)}</p>
    {key === "DUPLICATE_INGREDIENT" && <DuplicateStep />}
    {!grouped && <ul className="safety-rows">{warnings.map((warning, index) => <PairRow key={index} warning={warning} />)}</ul>}
    {grouped && <><ul className="safety-rows">{rows.map(({ medicine, partners }) => <li key={medicine.id} className="safety-medicine-row"><strong>{medicine.name}</strong>
        <span>với {partners.map(({ medicine: partner, warning }, index) => <span key={index}>{index > 0 && ", "}<span className="safety-partner">{partner.name}{repeated(warning) && ` (${warning.medicines.map(substance).join(" – ")})`}</span></span>)}</span></li>)}
        {rest.map((warning, index) => <PairRow key={"rest" + index} warning={warning} />)}</ul>
      <details className="safety-evidence"><summary>Hoạt chất và nguồn của từng cặp ({warnings.length - rest.length})</summary>
        <ul className="safety-rows">{rows.flatMap(row => row.partners).map(({ warning }, index) => <PairRow key={index} warning={warning} />)}</ul></details></>}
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

const gapsOf = (assessment: Assessment, names: Names) => assessment.findings.filter(isGap).map(finding => ({ finding, medicine: medicinesOf(finding, names)[0] as Medicine | undefined }))
  .sort((a, b) => byListOrder(a.medicine || { ordinal: null }, b.medicine || { ordinal: null }));
function Gaps({ assessment, review, names }: { assessment: Assessment; review: IntakeReview; names: Names }) {
  const reasons = (finding: SafetyFinding, ordinal?: number | null) => {
    const id = finding.medicines?.[0]?.entry_version_id;
    const identity = review.identification_results?.find(result => (result.confirmation_evidence as { entry_version_id?: string } | undefined)?.entry_version_id === id);
    if (identity?.core_match_status && identity.core_match_status !== "SELECTED") return [`Chưa xác định được đúng sản phẩm trong danh mục.${ordinal ? ` Chọn hoặc sửa lại thuốc ${ordinal} ở phần dưới.` : ""}`];
    const known = [...new Set((evidenceOf(finding).limitations || []).map(code => gapReasons[code]).filter(Boolean))];
    return known.length ? known : ["Thiếu thông tin nhận diện hoặc dữ liệu tương tác."];
  };
  // Medicines with the same reason share a line; none is left out.
  const lines = new Map<string, string[]>();
  for (const { finding, medicine } of gapsOf(assessment, names)) {
    const reason = reasons(finding, medicine?.ordinal).join(" "), name = medicine?.name || "Một thuốc chưa rõ tên", listed = lines.get(reason) || [];
    lines.set(reason, !medicine || !listed.includes(name) ? [...listed, name] : listed);
  }
  const total = pairTotals(assessment);
  const parts = [total.found && `${total.found} cặp có tương tác được ghi nhận`, total.conflict && `${total.conflict} cặp có nguồn chưa thống nhất`,
    total.none && `${total.none} cặp không thấy bản ghi trong DDInter`, total.unchecked && `${total.unchecked} cặp chưa kiểm tra được`].filter(Boolean);
  return <section className="safety-gaps" aria-label="Phần chưa kiểm tra được">
    <h3>Kiểm tra chưa đầy đủ</h3>
    {lines.size > 0 && <><ul>{[...lines].map(([reason, medicines]) => <li key={reason}><strong>{medicines.join(", ")}:</strong> {reason}</li>)}</ul>
      <p>Có thể còn tương tác chưa được phát hiện.</p></>}
    {total.all > 0 && <p>Trong {total.all} cặp thuốc: {parts.join(", ")}.</p>}
    <p>Dữ liệu DDInter đang dùng chưa bao gồm mọi tương tác thuốc. <strong>Chưa thấy cảnh báo không có nghĩa là an toàn.</strong></p>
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
  return { badge: "CHƯA CÓ ĐÁNH GIÁ", title: "Thuốc chưa được đánh giá", text: "Bấm “Kiểm tra tương tác” bên dưới để bắt đầu kiểm tra." };
}
function headline(assessment: Assessment, warnings: Warning[]): { tone: Tone; title: string; text?: string } {
  const urgent = warnings.filter(({ finding }) => isUrgent(finding)).length;
  if (urgent) return { tone: "danger", title: `Có ${urgent} cảnh báo cần hỏi bác sĩ hoặc dược sĩ sớm` };
  if (warnings.length) return { tone: "warning", title: `Có ${warnings.length} cảnh báo cần lưu ý` };
  const { all, unchecked } = pairTotals(assessment);
  if (unchecked === all) return { tone: "warning", title: "Chưa kiểm tra được tương tác giữa các thuốc này", text: "Hệ thống thiếu thông tin hoặc dữ liệu nên chưa thể kết luận." };
  return { tone: "info", title: "Chưa thấy cảnh báo trong phần đã kiểm tra", text: unchecked ? "Còn cặp thuốc chưa kiểm tra được. Xem phần “Kiểm tra chưa đầy đủ” bên dưới." : "DDInter không có bản ghi tương tác giữa các thuốc này trong dữ liệu đang dùng." };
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
  const warnings = warningsOf(assessment, names), urgent = warnings.filter(({ finding }) => isUrgent(finding)), cards = cardsOf(warnings);
  const counts = [...new Set(warnings.map(({ key }) => key))].map(key => ({ key, count: warnings.filter(warning => warning.key === key).length }));
  const top = headline(assessment, warnings), interrupted = wasInterrupted(assessment);
  const incomplete = [...new Set(gapsOf(assessment, names).map(({ medicine }) => medicine?.name || "một thuốc chưa rõ tên"))];
  // Two findings on one pair (a medicine with several ingredients) are told apart by their ingredients.
  const pairId = ({ medicines }: Warning) => medicines.map(item => item.id).join();
  const repeated = (warning: Warning) => warnings.filter(other => pairId(other) === pairId(warning)).length > 1;
  return <Card className="safety-results"><section aria-label="Kết quả tương tác thực tế" className={`safety-layout${warnings.length ? "" : " safety-layout--single"}`}>
    <div className="safety-top stack">
      <div className={`safety-summary safety-summary--${top.tone}`}>
        <h2 ref={title} tabIndex={-1}><ShieldAlert size={26} aria-hidden="true" /><span>{top.title}</span></h2>
        {top.text && <p>{top.text}</p>}
        {urgent.length > 0 && <ul className="safety-urgent" aria-label="Cặp thuốc cần hỏi sớm">{urgent.map(({ key, medicines }, index) =>
          <li key={index}><strong>{pairName(medicines)}</strong> <span>{groups[key].badge}</span></li>)}</ul>}
        {interrupted && <p className="safety-interrupted"><strong>Lần kiểm tra bị gián đoạn.</strong> Có thể còn cảnh báo chưa hiện ra. Hãy bấm “Kiểm tra tương tác” để thử lại.</p>}
        <NextSteps urgent={urgent.length > 0} any={warnings.length > 0} />
        {incomplete.length > 0 && <p><strong>Kiểm tra chưa đầy đủ:</strong> {incomplete.join(", ")}</p>}
        {counts.length > 1 && <ul className="safety-counts" aria-label="Số cảnh báo theo loại">{counts.map(({ key, count }) => <li key={key}><Badge tone={groups[key].tone}>{count} {groups[key].badge}</Badge></li>)}</ul>}
      </div>
      {stale && <Notice tone="warning" title="Đây là kết quả đã lưu trước đó">Yêu cầu vừa rồi gặp lỗi. Bấm “Tải lại bản đã lưu” để xem bản mới nhất.</Notice>}
      {assessment.profile_changed && <ProfileChanged />}
    </div>
    {warnings.length > 0 && <div className="safety-cards">{cards.map((card, index) => card.length > 1
      ? <GroupCard key={index} warnings={card} repeated={repeated} /> : <FindingCard key={index} warning={card[0]} ordinal={index + 1} />)}</div>}
    <div className="safety-limits"><Gaps assessment={assessment} review={review} names={names} /><NotAssessed /></div>
  </section></Card>;
}
