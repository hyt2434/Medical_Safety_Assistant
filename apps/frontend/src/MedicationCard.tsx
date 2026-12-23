import { Pill } from "lucide-react";
import { Badge } from "./components";
import type { DisplayBlock } from "./api";

/** Optional catalog identity card from a `medication_card` display block. The assistant text stays
 * complete without it; the card only restates catalog fields and never adds clinical advice. */
export function MedicationCard({ block }: { block: DisplayBlock }) {
  const text = (key: string) => (typeof block[key] === "string" && (block[key] as string).trim()) || "";
  const name = text("name");
  if (!name) return null;
  const rows = ([["Hoạt chất", "ingredients"], ["Hàm lượng", "strength"], ["Số đăng ký", "registration"],
    ["Nhà sản xuất", "manufacturer"]] as const).filter(([, key]) => text(key));
  const pending = !text("content_review") || text("content_review").startsWith("PENDING");
  return <section className="chat-med-card" aria-label={`Thẻ thuốc: ${name}`}>
    <header>
      <span className="chat-med-card-icon" aria-hidden="true"><Pill size={18} /></span>
      <div><strong>{name}</strong>{text("dosage_form") && <span className="chat-med-card-form">{text("dosage_form")}</span>}</div>
    </header>
    {rows.length > 0 && <dl>{rows.map(([label, key]) => <div key={key}><dt>{label}</dt><dd>{text(key)}</dd></div>)}</dl>}
    {text("review_note") && <p className="chat-med-card-note" role="note">{text("review_note")}</p>}
    <footer>
      {text("source") && <span>Nguồn: {text("source")}</span>}
      <Badge tone="neutral">{pending ? "Thông tin danh mục · chưa thẩm định lâm sàng" : "Thông tin danh mục"}</Badge>
    </footer>
  </section>;
}
