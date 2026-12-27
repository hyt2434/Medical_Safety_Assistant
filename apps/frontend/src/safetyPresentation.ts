import type { IntakeDetails, IntakeReview, SafetyFinding } from "./api";

/* How stored Module 3 results are arranged for reading. Nothing is assessed, re-graded or left out here:
   every finding that comes in is in exactly one group, or is a gap. An unknown code gets the most cautious wording. */

export type Assessment = NonNullable<IntakeDetails["assessment"]>;
export type Tone = "danger" | "warning" | "info" | "neutral";
export type GroupKey = "CONTRAINDICATED" | "MAJOR" | "SOURCE_CONFLICT" | "OTHER" | "MODERATE" | "DUPLICATE_INGREDIENT" | "UNKNOWN" | "MINOR";
type GroupInfo = { rank: number; badge: string; tone: Tone; urgent?: boolean; merge?: boolean };
/** The order (rank) is display only. An unrated interaction comes before a minor one: unrated is not mild.
 *  Pairs of a "merge" group share one card; all others always get a card of their own. */
export const groups: Record<GroupKey, GroupInfo> = {
  CONTRAINDICATED: { rank: 0, badge: "Chống chỉ định", tone: "danger", urgent: true },
  MAJOR: { rank: 1, badge: "Nghiêm trọng", tone: "danger", urgent: true },
  SOURCE_CONFLICT: { rank: 2, badge: "Nguồn chưa thống nhất", tone: "danger", urgent: true },
  OTHER: { rank: 3, badge: "Cần xem lại", tone: "warning" },
  MODERATE: { rank: 4, badge: "Trung bình", tone: "warning", merge: true },
  DUPLICATE_INGREDIENT: { rank: 5, badge: "Trùng hoạt chất", tone: "warning", merge: true },
  UNKNOWN: { rank: 6, badge: "Chưa rõ mức độ", tone: "neutral", merge: true },
  MINOR: { rank: 7, badge: "Nhẹ", tone: "info", merge: true },
};
export function groupKey(finding: SafetyFinding): GroupKey {
  const known = (keys: GroupKey[], code: string, other: GroupKey) => keys.find(key => key === code) || other;
  return finding.finding_type === "DDI" ? known(["CONTRAINDICATED", "MAJOR", "MODERATE", "MINOR"], finding.severity, "UNKNOWN")
    : known(["SOURCE_CONFLICT", "DUPLICATE_INGREDIENT"], finding.finding_type, "OTHER");
}
export const isUrgent = (finding: SafetyFinding) => Boolean(groups[groupKey(finding)].urgent);
/** Not a warning about a pair: Module 3 could not check this medicine fully. */
export const isGap = (finding: SafetyFinding) => ["UNRESOLVED", "COVERAGE_LIMITATION", "SYSTEM_ISSUE"].includes(finding.finding_type);

export type Medicine = { id?: string; ordinal: number | null; name: string; ingredient?: string | null; sourceName?: string | null };
export type Names = (id?: string, fallback?: string | null) => Medicine;
/** Names come from the confirmed list. A name that stands there twice also gets its number in the list. */
export function nameLookup(review: IntakeReview): Names {
  const written = review.entries.map(entry => (entry.medication.name_raw || "").trim().toLowerCase());
  return (id, fallback) => {
    const index = review.entries.findIndex(entry => entry.entry_version_id === id);
    const name = review.entries[index]?.medication.name_raw || fallback || "Thuốc chưa rõ tên";
    const repeated = index >= 0 && written[index] !== "" && written.indexOf(written[index]) !== written.lastIndexOf(written[index]);
    return { id, ordinal: index >= 0 ? index + 1 : null, name: repeated ? `${name} (thuốc số ${index + 1})` : name };
  };
}
export const byListOrder = (a: { ordinal: number | null }, b: { ordinal: number | null }) => (a.ordinal ?? 999) - (b.ordinal ?? 999);
export function medicinesOf(finding: SafetyFinding, names: Names): Medicine[] {
  const refs = (finding.evidence as { component_refs?: { entry_version_id: string }[] } | null)?.component_refs || [];
  const found: Medicine[] = finding.medicines?.length
    ? finding.medicines.map(item => ({ ...names(item.entry_version_id, item.name), ingredient: item.ingredient, sourceName: item.source_name }))
    : refs.map(ref => names(ref.entry_version_id));
  return found.sort(byListOrder);
}

export type Warning = { finding: SafetyFinding; key: GroupKey; medicines: Medicine[] };
/** Every finding except the gaps, the most important first. */
export function warningsOf(assessment: Assessment, names: Names): Warning[] {
  return assessment.findings.filter(finding => !isGap(finding))
    .map((finding, index) => ({ finding, key: groupKey(finding), medicines: medicinesOf(finding, names), index }))
    .sort((a, b) => groups[a.key].rank - groups[b.key].rank || a.index - b.index);
}
/** One entry per card. Each warning is in exactly one of them. */
export function cardsOf(warnings: Warning[]): Warning[][] {
  const cards: Warning[][] = [];
  for (const warning of warnings) {
    const last = cards[cards.length - 1];
    if (last && groups[warning.key].merge && last[0].key === warning.key) last.push(warning);
    else cards.push([warning]);
  }
  return cards;
}

export type MedicineRow = { medicine: Medicine; partners: { medicine: Medicine; warning: Warning }[] };
/** The same pairs, listed once each under the medicine that has most of them. ``rest``: findings that are not about two medicines. */
export function byMedicine(warnings: Warning[]): { rows: MedicineRow[]; rest: Warning[] } {
  const isPair = (warning: Warning) => warning.medicines.length === 2 && warning.medicines.every(item => item.id);
  let left = warnings.filter(isPair);
  const rows: MedicineRow[] = [];
  while (left.length) {
    const count = new Map<string, { medicine: Medicine; count: number }>();
    for (const { medicines } of left) for (const medicine of medicines) {
      const seen = count.get(medicine.id!);
      count.set(medicine.id!, { medicine, count: (seen?.count || 0) + 1 });
    }
    const { medicine } = [...count.values()].sort((a, b) => b.count - a.count || byListOrder(a.medicine, b.medicine))[0];
    const mine = left.filter(warning => warning.medicines.some(item => item.id === medicine.id));
    rows.push({ medicine, partners: mine.map(warning => ({ warning, medicine: warning.medicines.find(item => item.id !== medicine.id) || warning.medicines[1] }))
      .sort((a, b) => byListOrder(a.medicine, b.medicine)) });
    left = left.filter(warning => !mine.includes(warning));
  }
  return { rows, rest: warnings.filter(warning => !isPair(warning)) };
}

/** Number of medicine pairs per interaction status, for one visible sentence. A status we do not know counts as not checked. */
export function pairTotals(assessment: Assessment) {
  const pairs = assessment.check_results.ddi?.pair_results || [];
  const count = (status: string) => pairs.filter(pair => pair.status === status).length;
  const found = count("INTERACTION_DETECTED"), conflict = count("SOURCE_CONFLICT"), none = count("NO_RECORD_IN_LOADED_SUBSET");
  return { all: pairs.length, found, conflict, none, unchecked: pairs.length - found - conflict - none };
}
export const wasInterrupted = (assessment: Assessment) => assessment.execution_status !== "COMPLETED"
  || [assessment.check_results.ddi, assessment.check_results.duplicate_ingredient].some(check => check?.execution !== "COMPLETED");
