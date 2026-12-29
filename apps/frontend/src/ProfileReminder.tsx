import { useState } from "react";
import { Link } from "react-router-dom";
import { Notice } from "./components";
import { useDemo } from "./state";
import { useProfileContext } from "./pages/HealthProfile";

const snoozedUntil = (key: string) => {
  try { return Number(localStorage.getItem(key)) || 0; } catch { return 0; }
};

/** Inline on the dashboard only: it never covers a page, takes the focus or enters the chat. */
export function ProfileReminder() {
  const { state } = useDemo();
  const key = `profile-reminder:${state.accountId}`;
  const [dismissed, setDismissed] = useState("");
  // Nothing is shown when the profile cannot be read.
  const missing = useProfileContext(Boolean(state.accountId), state.accountId) === "MISSING";
  if (!missing || dismissed === key || Date.now() < snoozedUntil(key)) return null;
  function snooze() {
    try { localStorage.setItem(key, String(Date.now() + 7 * 86400000)); } catch { /* Dismissed for this visit only. */ }
    setDismissed(key);
  }
  return <section aria-label="Hoàn thiện hồ sơ">
    <Notice title="Ghi lại dị ứng và bệnh nền">
      <p>Để trao đổi với bác sĩ, dược sĩ. Hệ thống chưa dùng thông tin này khi kiểm tra tương tác thuốc.</p>
      <div className="button-row"><Link className="button secondary" to="/profile">Điền hồ sơ</Link>
        <button type="button" className="text-button" onClick={snooze}>Nhắc lại sau 7 ngày</button></div>
    </Notice>
  </section>;
}
