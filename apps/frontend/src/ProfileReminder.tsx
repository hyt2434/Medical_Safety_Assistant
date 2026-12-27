import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { Modal } from "./components";
import { useDemo } from "./state";
import { useProfileContext } from "./pages/HealthProfile";

export function ProfileReminder() {
  const { state, authStatus } = useDemo();
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const [dismissed, setDismissed] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const id = state.accountId;
  const patient = authStatus === "ready" && state.activeContext === "patient";
  // Asked again after leaving the profile page; no reminder when the profile cannot be read.
  const context = useProfileContext(patient && pathname !== "/profile", id);
  useEffect(() => {
    if (authStatus !== "ready") setDismissed(null);
  }, [authStatus]);
  useEffect(() => {
    // Never on /results: the dialog would cover safety warnings.
    if (!id || pathname === "/results" || dismissed === id || context !== "MISSING") {
      setOpen(false);
      return;
    }
    // The profile loads after the page: never take the focus from someone who is typing. Ask on the next page.
    if (document.activeElement?.matches("input, textarea, select")) return;
    let until = 0;
    try { until = Number(localStorage.getItem(`profile-reminder:${id}`)) || 0; } catch { /* Memory dismissal still works when storage is blocked. */ }
    setOpen(Date.now() >= until);
  }, [id, pathname, context, dismissed]);
  function snooze() {
    if (id) {
      try { localStorage.setItem(`profile-reminder:${id}`, String(Date.now() + 7 * 86400000)); } catch { /* Keep dismissal for this visit. */ }
      setDismissed(id);
    }
    setOpen(false);
  }
  if (!open) return null;
  return <Modal title="Hoàn thiện hồ sơ của bạn" onClose={snooze}>
    <p>Ghi lại dị ứng và bệnh nền để trao đổi với bác sĩ hoặc dược sĩ. Hệ thống chưa dùng thông tin này khi kiểm tra tương tác thuốc. Nếu chưa biết, bạn có thể chọn Chưa rõ.</p>
    <div className="form-footer">
      <button className="button secondary" onClick={snooze}>Nhắc lại sau 7 ngày</button>
      <button className="button" onClick={() => { setOpen(false); navigate("/profile"); }}>Điền hồ sơ</button>
    </div>
  </Modal>;
}
