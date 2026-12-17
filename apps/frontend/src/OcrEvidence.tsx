import type { IntakeEntry, MedicationFields } from "./api";

/** Where the backend found one field on the page (full image pixels, after EXIF rotation). */
export type FieldEvidence = {
  box: { left: number; top: number; right: number; bottom: number };
  min_confidence: number; low_confidence: boolean; match: "exact" | "approximate";
};
/** Evidence of one OCR entry. It lives only in this browser tab: the crop is cut from the user's own file. */
export type EntryEvidence = {
  image: string; size: [number, number];
  fields: Record<string, FieldEvidence>;
  /** Field values as OCR produced them; a field the user has changed is no longer flagged. */
  original: Record<string, string>;
};
export type EvidenceMap = Record<string, EntryEvidence>;

/** Corrections create new entry versions; the item id stays the same. */
export const evidenceKey = (entry: IntakeEntry) => entry.item_id || entry.entry_version_id;

export function fieldValues(medication: MedicationFields): Record<string, string> {
  return {
    name_raw: String(medication.name_raw || ""), strength_raw: String(medication.strength_raw || ""),
    dosage_form_raw: String(medication.dosage_form_raw || ""), dose_raw: String(medication.dose_raw || ""),
    timing_raw: String(medication.administrations?.[0]?.timing_raw || ""), instructions_raw: String(medication.instructions_raw || ""),
  };
}

type OcrMedication = { field_evidence?: Record<string, FieldEvidence> };

/**
 * Pair the entries one OCR request created with the parser's medications.
 * The backend saves them in parser order, after the entries that already existed.
 * When the counts differ the pairing is unknown, so no evidence is shown.
 */
export function collectEvidence(before: Set<string>, entries: IntakeEntry[], medications: OcrMedication[] | undefined,
  size: number[] | undefined, image: string): EvidenceMap {
  const created = entries.filter(entry => !before.has(entry.entry_version_id));
  if (!medications || !size || size.length !== 2 || created.length !== medications.length) return {};
  const result: EvidenceMap = {};
  created.forEach((entry, index) => {
    const fields = medications[index].field_evidence || {};
    if (Object.keys(fields).length) result[evidenceKey(entry)] = { image, size: [size[0], size[1]], fields, original: fieldValues(entry.medication) };
  });
  return result;
}

const CROP_HEIGHT = 44, CROP_WIDTH = 320;

/** The page area a field was read from, with a little context and the words outlined. */
export function EvidenceCrop({ evidence, field, label }: { evidence: EntryEvidence; field: string; label: string }) {
  const found = evidence.fields[field];
  if (!found) return null;
  const [width, height] = evidence.size, box = found.box;
  const padY = Math.max(4, Math.round((box.bottom - box.top) * 0.5)), padX = padY * 3;
  const left = Math.max(0, box.left - padX), top = Math.max(0, box.top - padY);
  const right = Math.min(width, box.right + padX), bottom = Math.min(height, box.bottom + padY);
  if (right <= left || bottom <= top) return null;
  const scale = Math.min(CROP_WIDTH / (right - left), CROP_HEIGHT / (bottom - top), 3);
  return <div className="ocr-evidence" role="img" aria-label={`Ảnh gốc của ${label}`}
    style={{ width: Math.round((right - left) * scale), height: Math.round((bottom - top) * scale) }}>
    <img src={evidence.image} alt="" draggable={false}
      style={{ width: width * scale, height: height * scale, left: -left * scale, top: -top * scale }} />
    <span className={"ocr-evidence-mark" + (found.low_confidence ? " is-low" : "")} style={{ left: (box.left - left) * scale, top: (box.top - top) * scale,
      width: (box.right - box.left) * scale, height: (box.bottom - box.top) * scale }} />
  </div>;
}
