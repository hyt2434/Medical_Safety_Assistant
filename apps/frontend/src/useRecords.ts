import { useCallback, useEffect, useState } from "react";
import { ApiError } from "./api";
import { onDoseChange } from "./doseAlerts";

const reasonText = (reason: unknown) => reason instanceof ApiError && reason.status === 403
  ? "Chưa tải được: tài khoản chưa được liên kết dữ liệu thuốc. Hãy liên hệ hỗ trợ."
  : "Chưa tải được dữ liệu. Kiểm tra mạng rồi thử lại.";

/**
 * One read-only request with loading, error and retry. A failure is an error, never an empty or sample result.
 * With `live` it is read again every minute and after a dose is answered, so an open page keeps up with the clock.
 */
export function useRecords<T>(load: () => Promise<T>, live = false) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    setData(null);
    setError("");
    load().then((value) => { if (active) setData(value); }, (reason) => { if (active) setError(reasonText(reason)); });
    return () => { active = false; };
  }, [load, attempt]);
  useEffect(() => {
    if (!live) return;
    let active = true;
    const update = () => void load().then((value) => { if (active) { setData(value); setError(""); } },
      (reason) => { if (active) setError(reasonText(reason)); });
    const timer = window.setInterval(update, 60_000), stop = onDoseChange(update);
    return () => { active = false; stop(); window.clearInterval(timer); };
  }, [load, live]);
  const retry = useCallback(() => setAttempt((value) => value + 1), []);
  return { data, error, retry };
}
export type Loaded<T> = ReturnType<typeof useRecords<T>>;
