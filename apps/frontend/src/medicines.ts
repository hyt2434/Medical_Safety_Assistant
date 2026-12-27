import type { MedicationFields } from "./api";

export type MedicineRecord = { id: string; item_id?: string; name: string; medication_fields: MedicationFields };
/** `items`: every saved medicine behind this line; a schedule belongs to one of them. */
export type MyMedicine = { id: string; items: string[]; title: string; form: string; usage: string; unclear: boolean };

const plain = (value: unknown) => String(value ?? "").normalize("NFC").toLocaleLowerCase("vi").replace(/\s+/g, " ").trim();
const joined = (values: (string | null | undefined)[]) => [...new Set(values.map((value) => value?.trim()).filter(Boolean))].join(" · ");

/** The strength once: "Loral 5mg", "DOMESIM 20 mg", and "Klar 500 (500mg)" when the name already ends with the number. */
function titled(label: string, strength: string) {
  const compact = (value: string) => plain(value).replace(/\s/g, "");
  if (!strength || compact(label).includes(compact(strength))) return label;
  const number = /(\d+)$/.exec(label)?.[1];
  return number && compact(strength).match(/^\d+/)?.[0] === number ? `${label} (${strength})` : `${label} ${strength}`;
}

function view({ id, item_id, name, medication_fields: fields }: MedicineRecord): MyMedicine {
  const label = (fields.name_raw || name || "").trim() || "Thuốc chưa rõ tên", strength = fields.strength_raw?.trim() || "";
  return {
    id,
    items: item_id ? [item_id] : [],
    title: titled(label, strength),
    form: fields.dosage_form_raw?.trim() || "",
    usage: joined([fields.dose_raw, ...(fields.administrations ?? []).map((item) => item.timing_raw), fields.instructions_raw]),
    unclear: !fields.negation_raw && Array.isArray(fields.uncertain_fields) && fields.uncertain_fields.includes("negation_raw"),
  };
}

/**
 * The confirmed records (newest first) as one line per medicine. Only identical name, strength and form are the
 * same medicine; the newest record then says whether it is still taken. Nothing is matched by similarity.
 */
export function myMedicines(records: MedicineRecord[]) {
  const seen = new Map<string, MyMedicine>(), stoppedNames = new Set<string>();
  const current: MyMedicine[] = [], stopped: MyMedicine[] = [];
  for (const record of records) {
    const { name_raw, strength_raw, dosage_form_raw, negation_raw } = record.medication_fields;
    const name = plain(name_raw || record.name), key = [name, plain(strength_raw), plain(dosage_form_raw)].join("|");
    const medicine = view(record), newer = name ? seen.get(key) : undefined; // Records without a name are never merged.
    if (newer) { newer.items.push(...medicine.items); continue; }
    seen.set(key, medicine);
    if (negation_raw) {
      stopped.push(medicine);
      // "Đã ngừng Loral" without a strength may be about this medicine: it is shown as unclear, not decided here.
      if (!strength_raw || !dosage_form_raw) stoppedNames.add(name);
    } else current.push(name && stoppedNames.has(name) ? { ...medicine, unclear: true } : medicine);
  }
  return { current, stopped };
}
