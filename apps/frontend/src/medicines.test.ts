import { describe, expect, it } from "vitest";
import { myMedicines } from "./medicines";
import type { MedicationFields } from "./api";

const entry = (id: string, name_raw: string | null, more: MedicationFields = {}) =>
  ({ id, name: name_raw ?? "", medication_fields: { name_raw, strength_raw: "5mg", dosage_form_raw: "viên nén", ...more } });
const names = (list: { title: string }[]) => list.map((item) => item.title);

describe("myMedicines", () => {
  it("keeps the newest record of one medicine", () => {
    const { current, stopped } = myMedicines([entry("2", "Klar 500", { negation_raw: "đã ngừng" }), entry("1", "KLAR  500")]);
    expect(names(current)).toEqual([]);
    expect(names(stopped)).toEqual(["Klar 500 5mg"]);
  });
  it("keeps every saved item behind a merged medicine, so its reminder is still found", () => {
    const { current } = myMedicines([{ ...entry("2", "Klar 500"), item_id: "new" }, { ...entry("1", "klar 500"), item_id: "old" }]);
    expect(current.map((item) => item.items)).toEqual([["new", "old"]]);
  });
  it("never merges different strengths or forms", () => {
    const { current } = myMedicines([entry("1", "Loral", { strength_raw: "10mg" }), entry("2", "Loral"), entry("3", "Loral", { dosage_form_raw: "siro" })]);
    expect(current).toHaveLength(3);
  });
  it("asks about a medicine that a newer, less detailed record says was stopped", () => {
    const { current, stopped } = myMedicines([
      entry("2", "Loral", { strength_raw: null, dosage_form_raw: null, negation_raw: "đã ngừng" }), entry("1", "Loral")]);
    expect(current[0].unclear).toBe(true);
    expect(stopped).toHaveLength(1);
  });
  it("marks an unclear usage status and an unreadable name instead of guessing", () => {
    const { current } = myMedicines([entry("1", "Loral", { uncertain_fields: ["negation_raw"] }), entry("2", null)]);
    expect(current[0].unclear).toBe(true);
    expect(current[1].title).toBe("Thuốc chưa rõ tên 5mg");
  });
  it("does not repeat a strength that is already in the name", () => {
    expect(names(myMedicines([entry("1", "Loral 5mg"), entry("2", "Klar 500", { strength_raw: "500 mg" }),
      entry("3", "DOMESIM 20 mg", { strength_raw: "20mg" }), entry("4", "Vitamin B12", { strength_raw: "125mg" })]).current))
      .toEqual(["Loral 5mg", "Klar 500 (500 mg)", "DOMESIM 20 mg", "Vitamin B12 125mg"]);
  });
  it("describes how it is taken from the confirmed record only", () => {
    const { current } = myMedicines([entry("1", "Loral", { dose_raw: "1 viên", administrations: [{ timing_raw: "sau ăn" }], instructions_raw: "nuốt nguyên viên" }), entry("2", "Klar")]);
    expect(current[0].usage).toBe("1 viên · sau ăn · nuốt nguyên viên");
    expect(current[1].usage).toBe("");
  });
});
