import { expect, test } from "vitest";
import type { IntakeEntry } from "./api";
import { EvidenceCrop, collectEvidence, evidenceKey, fieldValues } from "./OcrEvidence";
import type { FieldEvidence } from "./OcrEvidence";

const entry = (id: string, item?: string) => ({ entry_version_id: id, item_id: item, confirmed: false,
  medication: { name_raw: "Panadol", strength_raw: null, administrations: [{ timing_raw: "sáng" }] } }) as unknown as IntakeEntry;
const found = (change: Partial<FieldEvidence["box"]> = {}, low = false): FieldEvidence =>
  ({ box: { left: 100, top: 200, right: 300, bottom: 240, ...change }, min_confidence: low ? 40 : 90, low_confidence: low, match: "exact" });

test("new entries are paired in order and older entries are left out", () => {
  const map = collectEvidence(new Set(["old"]), [entry("old"), entry("v1", "item-1"), entry("v2")],
    [{ field_evidence: { name_raw: found() } }, {}], [1000, 1500], "blob:1");
  expect(Object.keys(map)).toEqual(["item-1"]);
  expect(map["item-1"]).toMatchObject({ image: "blob:1", size: [1000, 1500], original: { name_raw: "Panadol", strength_raw: "", timing_raw: "sáng" } });
});

test.each([[undefined, [1, 1]], [[{}], undefined], [[{}], [1]], [[{}, {}], [1, 1]]])(
  "an uncertain pairing shows no evidence", (medications, size) =>
    expect(collectEvidence(new Set(), [entry("v1")], medications, size, "blob:1")).toEqual({}));

test("the key survives an edit, and empty fields are empty text", () => {
  expect(evidenceKey(entry("v1", "item"))).toBe(evidenceKey(entry("v2", "item")));
  expect(fieldValues(entry("v1").medication).dose_raw).toBe("");
});

const crop = (box: FieldEvidence, size: [number, number] = [1000, 1500]) =>
  EvidenceCrop({ evidence: { image: "blob:1", size, fields: { name_raw: box }, original: {} }, field: "name_raw", label: "Tên thuốc" });

test("the crop keeps the words inside a small frame and marks unclear ones", () => {
  const { style, children } = crop(found({}, true))!.props;
  expect(style.width).toBeLessThanOrEqual(320);
  expect(style.height).toBeLessThanOrEqual(44);
  const mark = children[1].props;
  expect(mark.className).toContain("is-low");
  expect(mark.style.left + mark.style.width).toBeLessThanOrEqual(style.width);
  expect(crop(found())!.props.children[1].props.className).not.toContain("is-low");
});

test("a missing or impossible area shows nothing", () => {
  expect(crop(found({ left: 2000, right: 2100 }))).toBeNull();
  expect(EvidenceCrop({ evidence: { image: "", size: [1, 1], fields: {}, original: {} }, field: "name_raw", label: "" })).toBeNull();
});
