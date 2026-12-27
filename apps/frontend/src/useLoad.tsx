import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { Notice } from "./components";

/** Load page data; `state` shows the loading line or the error with a retry button until data arrives. */
export function useLoad<T>(load: () => Promise<T>, fallback = "Không thể tải dữ liệu") {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    setError("");
    load().then((value) => active && setData(value),
      (reason) => active && setError(reason instanceof Error ? reason.message : fallback));
    return () => { active = false; };
  }, [load, attempt, fallback]);
  const reload = () => setAttempt((value) => value + 1);
  const state: ReactNode = error ? (
    <Notice tone="warning">
      {error} <button className="text-button" onClick={reload}>Thử lại</button>
    </Notice>
  ) : !data && <p role="status">Đang tải…</p>;
  return { data, setData, state, reload };
}
