import { describe, expect, it } from "vitest";
import type { IntakeReview, SafetyFinding } from "./api";
import { byMedicine, cardsOf, groupKey, isGap, isUrgent, nameLookup, pairTotals, warningsOf, wasInterrupted } from "./safetyPresentation";
import type { Assessment } from "./safetyPresentation";

const review = (...names: (string | null)[]) => ({ entries: names.map((name_raw, index) => ({ entry_version_id: `e${index}`, medication: { name_raw } })) }) as unknown as IntakeReview;
const finding = (finding_type: string, severity: string, ...on: number[]) => ({ finding_type, severity, source_severity: null, explanation: "", evidence: {},
  medicines: on.map(n => ({ entry_version_id: `e${n}`, name: `stored ${n}`, ingredient: null, source_name: null })) }) as unknown as SafetyFinding;
const check = (statuses: string[], execution = "COMPLETED") => ({ execution, coverage: "PARTIAL", limitations: [], pair_results: statuses.map(status => ({ entry_version_ids: ["e0", "e1"], status })) });
const assessment = (findings: SafetyFinding[], ddi: unknown = check([]), duplicate_ingredient: unknown = check([]), execution_status = "COMPLETED") =>
  ({ execution_status, findings, check_results: { ddi, duplicate_ingredient } }) as unknown as Assessment;
const names = nameLookup(review("A", "B", "C", "D"));

describe("levels", () => {
  it("never lowers a level it does not know", () => {
    expect(groupKey(finding("DDI", "SERIOUS_NEW", 0, 1))).toBe("UNKNOWN");
    expect(groupKey(finding("BRAND_NEW", "MINOR", 0, 1))).toBe("OTHER");
    // Object keys that are not levels.
    expect(groupKey(finding("DDI", "constructor", 0, 1))).toBe("UNKNOWN");
    expect(groupKey(finding("toString", "MINOR", 0, 1))).toBe("OTHER");
  });
  it("is urgent for contraindicated, major and conflicting sources only", () => {
    expect([["DDI", "CONTRAINDICATED"], ["DDI", "MAJOR"], ["SOURCE_CONFLICT", "UNKNOWN"], ["DDI", "MODERATE"], ["DDI", "UNKNOWN"], ["DDI", "MINOR"], ["DUPLICATE_INGREDIENT", "UNKNOWN"]]
      .map(([type, severity]) => isUrgent(finding(type, severity, 0, 1)))).toEqual([true, true, true, false, false, false, false]);
  });
});

describe("arrangement", () => {
  const all = [finding("DDI", "MINOR", 0, 1), finding("DDI", "UNKNOWN", 2, 3), finding("UNRESOLVED", "UNKNOWN", 2), finding("DDI", "MAJOR", 1, 2), finding("DDI", "UNKNOWN", 0, 2),
    finding("DUPLICATE_INGREDIENT", "UNKNOWN", 0, 3), finding("DDI", "MODERATE", 0, 3), finding("DDI", "CONTRAINDICATED", 1, 3), finding("DDI", "MAJOR", 0, 2), finding("DDI", "UNKNOWN", 0, 2), finding("SYSTEM_ISSUE", "UNKNOWN", 0)];
  it("puts every finding in exactly one card, except the gaps", () => {
    const cards = cardsOf(warningsOf(assessment(all), names));
    const shown = cards.flat().map(warning => warning.finding);
    expect(shown).toHaveLength(9);
    expect(new Set(shown)).toEqual(new Set(all.filter(item => !isGap(item))));
    expect(cards.map(card => `${card[0].key} ${card.length}`)).toEqual(["CONTRAINDICATED 1", "MAJOR 1", "MAJOR 1", "MODERATE 1", "DUPLICATE_INGREDIENT 1", "UNKNOWN 3", "MINOR 1"]);
  });
  it("lists each pair once by medicine, also two findings on one pair", () => {
    const unknown = warningsOf(assessment(all), names).filter(warning => warning.key === "UNKNOWN"), { rows, rest } = byMedicine(unknown);
    expect(rows.map(row => [row.medicine.name, ...row.partners.map(partner => partner.medicine.name)])).toEqual([["C", "A", "A", "D"]]);
    expect(rest).toEqual([]);
    expect(new Set(rows.flatMap(row => row.partners.map(partner => partner.warning)))).toEqual(new Set(unknown));
  });
  it("keeps findings that are not about two known medicines", () => {
    const odd = warningsOf(assessment([finding("DDI", "UNKNOWN", 0), finding("DDI", "UNKNOWN", 0, 1, 2), finding("DDI", "UNKNOWN")]), names);
    expect(byMedicine(odd)).toEqual({ rows: [], rest: odd });
  });
  it("does not loop or lose a pair of one entry with itself", () => {
    const { rows } = byMedicine(warningsOf(assessment([finding("DDI", "UNKNOWN", 1, 1)]), names));
    expect(rows).toHaveLength(1); expect(rows[0].partners[0].medicine.name).toBe("B");
  });
});

describe("names", () => {
  it("numbers only names that stand in the list more than once", () => {
    const find = nameLookup(review("Klar", " klar ", "Loral", null, null));
    expect(["e0", "e1", "e2", "e3"].map(id => find(id).name)).toEqual(["Klar (thuốc số 1)", " klar  (thuốc số 2)", "Loral", "Thuốc chưa rõ tên"]);
    expect(find("gone", "stored")).toMatchObject({ name: "stored", ordinal: null });
  });
  it("falls back to the medicines in the evidence", () => {
    const old = { ...finding("DDI", "MAJOR"), medicines: undefined, evidence: { component_refs: [{ entry_version_id: "e1" }, { entry_version_id: "e0" }] } } as unknown as SafetyFinding;
    expect(warningsOf(assessment([old]), names)[0].medicines.map(item => item.name)).toEqual(["A", "B"]);
  });
});

describe("what was checked", () => {
  it("counts an unknown status as not checked", () => {
    expect(pairTotals(assessment([], check(["INTERACTION_DETECTED", "SOURCE_CONFLICT", "NO_RECORD_IN_LOADED_SUBSET", "UNASSESSED", "NEW"])))).toEqual({ all: 5, found: 1, conflict: 1, none: 1, unchecked: 2 });
    expect(pairTotals(assessment([], undefined, undefined)).all).toBe(0);
  });
  it("is interrupted when any check is missing or did not finish", () => {
    expect(wasInterrupted(assessment([]))).toBe(false);
    expect(wasInterrupted(assessment([], check([], "FAILED")))).toBe(true);
    expect(wasInterrupted(assessment([], check([]), null))).toBe(true);
    expect(wasInterrupted(assessment([], check([]), check([]), "FAILED"))).toBe(true);
  });
});
