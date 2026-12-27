import type { Loaded } from "./useRecords";
import { Notice } from "./components";

/** Shown until the data is there: progress, or the error with a way to try again. */
export function LoadState({ state }: { state: Loaded<unknown> }) {
  if (state.error) return <Notice tone="warning"><p role="alert">{state.error}</p>
    <button type="button" className="text-button" onClick={state.retry}>Thử lại</button></Notice>;
  return state.data === null ? <p className="patient-home-empty" role="status">Đang tải…</p> : null;
}
