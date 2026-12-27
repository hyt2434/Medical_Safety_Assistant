import { useState } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "./api";
import type { DoseOccurrence } from "./api";
import { Modal } from "./components";
import { askForNotifications, doseKey, notificationState, SNOOZE_MINUTES } from "./doseAlerts";
import type { DoseAlerts } from "./doseAlerts";

function DoseRows({ doses, alerts }: { doses: DoseOccurrence[]; alerts: DoseAlerts }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function save(rows: DoseOccurrence[], status: "TAKEN" | "SKIPPED") {
    setBusy(true);
    setError("");
    try {
      await alerts.record(rows, status);
    } catch (reason) {
      // Already answered in another tab: the refreshed list shows the saved answer.
      if (!(reason instanceof ApiError && reason.status === 409)) setError("Chưa ghi nhận được. Hãy thử lại.");
    }
    setBusy(false);
  }
  return (
    <>
      <ul className="dose-alert-list">
        {doses.map((dose) => (
          <li key={doseKey(dose)}>
            <div>
              <strong>{dose.name}</strong>
              <span>{[dose.dose_raw, `lúc ${dose.time}`].filter(Boolean).join(", ")}</span>
            </div>
            <div className="dose-alert-actions">
              <button className="button" disabled={busy} aria-label={`Đã uống ${dose.name} lúc ${dose.time}`} onClick={() => void save([dose], "TAKEN")}>Đã uống</button>
              <button className="button secondary" disabled={busy} aria-label={`Bỏ qua liều ${dose.name} lúc ${dose.time}`} onClick={() => void save([dose], "SKIPPED")}>Bỏ qua liều</button>
            </div>
          </li>
        ))}
      </ul>
      {error && <p role="alert">{error}</p>}
      {doses.length > 1 && (
        <button className="text-button" disabled={busy} onClick={() => void save(doses, "TAKEN")}>Đã uống cả {doses.length} thuốc</button>
      )}
    </>
  );
}

/** Stays beside the page instead of covering it, so it never interrupts what the patient is typing. */
export function DoseAlert({ alerts }: { alerts: DoseAlerts }) {
  return (
    <div aria-live="assertive" className="dose-alert-region">
      {alerts.alerts.length > 0 && (
        <section className="dose-alert" aria-labelledby="dose-alert-title">
          <h2 id="dose-alert-title">Đến giờ dùng thuốc</h2>
          <DoseRows doses={alerts.alerts} alerts={alerts} />
          <button className="text-button" onClick={alerts.snooze}>Nhắc lại sau {SNOOZE_MINUTES} phút</button>
        </section>
      )}
    </div>
  );
}

export function DoseNotifications({ alerts, onClose }: { alerts: DoseAlerts; onClose: () => void }) {
  const [permission, setPermission] = useState(notificationState);
  return (
    <Modal title="Nhắc dùng thuốc" onClose={onClose}>
      <div className="dose-notifications">
        {alerts.failed ? (
          <p role="alert">Chưa tải được lịch hôm nay. <button className="text-button" onClick={() => void alerts.refresh()}>Thử lại</button></p>
        ) : alerts.waiting.length ? <DoseRows doses={alerts.waiting} alerts={alerts} /> : <p>Không có liều nào chờ ghi nhận.</p>}
        <label className="check-label">
          <input type="checkbox" checked={!alerts.muted} onChange={(event) => alerts.setMuted(!event.target.checked)} /> Phát âm báo
        </label>
        {permission === "default" && (
          <button className="button secondary" onClick={() => void askForNotifications().then(setPermission)}>Bật thông báo của trình duyệt</button>
        )}
        {permission === "denied" && <p>Trình duyệt đang chặn thông báo của trang này. Bạn có thể cho phép lại trong cài đặt trình duyệt.</p>}
        <p>Chỉ nhắc khi ứng dụng đang mở trong trình duyệt.</p>
        <Link className="text-link" to="/reminders" onClick={onClose}>Xem lịch thuốc</Link>
      </div>
    </Modal>
  );
}
