import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { remindersApi } from "./api";
import type { DoseOccurrence } from "./api";
import { isRecentDueDose } from "./reminderTiming";

const MINUTE = 60_000;
export const SNOOZE_MINUTES = 10;
/** Sent in this tab and to the other tabs after a dose or a reminder setting changes. */
const CHANGED = "msa-doses-changed";

export const doseKey = (dose: DoseOccurrence) => `${dose.schedule_id}|${dose.scheduled_for}`;
/** Due, reminded and without an answer: what the bell counts. */
export const isWaiting = (dose: DoseOccurrence, now: number) =>
  dose.reminder_enabled && dose.status === "PENDING" && Date.parse(dose.scheduled_for) <= now;

export function announceDoseChange() {
  const channel = new BroadcastChannel(CHANGED);
  channel.postMessage(null);
  channel.close();
}

/** Run `refresh` when a dose changes in this tab or another one. */
export function onDoseChange(refresh: () => void) {
  const channel = new BroadcastChannel(CHANGED);
  channel.onmessage = refresh;
  return () => channel.close();
}

/** Small per-account record shared by the tabs: schedule ids and times only, never a medicine name. */
type Memory = { snoozed: Record<string, number>; announced: Record<string, number>; muted: boolean };
const memoryKey = (account: string) => `msa-dose-alerts:${account}`;
function readMemory(account: string): Memory {
  const empty = { snoozed: {}, announced: {}, muted: false };
  try { return { ...empty, ...JSON.parse(localStorage.getItem(memoryKey(account)) || "{}") }; } catch { return empty; }
}
function writeMemory(account: string, change: (memory: Memory) => Memory) {
  const next = change(readMemory(account)), old = Date.now() - 24 * 60 * MINUTE;
  const fresh = (values: Record<string, number>) => Object.fromEntries(Object.entries(values).filter(([, at]) => at > old));
  try {
    localStorage.setItem(memoryKey(account), JSON.stringify({ ...next, snoozed: fresh(next.snoozed), announced: fresh(next.announced) }));
  } catch { /* Without storage the alert still shows; only "remind again" and the tab check are lost. */ }
}

/** True in one tab only: the first to report these doses at this moment. */
async function claim(account: string, keys: string[]) {
  const check = () => {
    const { announced, snoozed } = readMemory(account);
    // A dose is announced once, and once more after each "remind again".
    const fresh = keys.filter((key) => !announced[key] || announced[key] < (snoozed[key] ?? 0));
    if (fresh.length) writeMemory(account, (memory) => ({ ...memory,
      announced: { ...memory.announced, ...Object.fromEntries(fresh.map((key) => [key, Date.now()])) } }));
    return fresh.length > 0;
  };
  return navigator.locks ? navigator.locks.request(memoryKey(account), check) : check();
}

function chime() {
  try {
    const audio = new AudioContext();
    for (const [offset, pitch] of [[0, 660], [0.25, 880]]) {
      const tone = audio.createOscillator(), volume = audio.createGain();
      tone.frequency.value = pitch;
      volume.gain.setValueAtTime(0.15, audio.currentTime + offset);
      volume.gain.exponentialRampToValueAtTime(0.001, audio.currentTime + offset + 0.22);
      tone.connect(volume).connect(audio.destination);
      tone.start(audio.currentTime + offset);
      tone.stop(audio.currentTime + offset + 0.22);
    }
    setTimeout(() => void audio.close(), 1000);
  } catch { /* The browser blocks sound until the user has used the page. */ }
}

export const notificationState = () => ("Notification" in window ? Notification.permission : "unsupported");
export async function askForNotifications() {
  if (notificationState() === "default") await Notification.requestPermission().catch(() => undefined);
  return notificationState();
}
function notify(onOpen: () => void) {
  if (notificationState() !== "granted" || (document.visibilityState === "visible" && document.hasFocus())) return;
  try {
    // Shown on a lock screen, so it says nothing about the medicine.
    const notification = new Notification("Đến giờ dùng thuốc", { body: "Mở Tiểu Bạch để xem và ghi nhận.", tag: "msa-dose" });
    notification.onclick = () => { window.focus(); onOpen(); notification.close(); };
  } catch { /* Some mobile browsers only allow notifications from a service worker. */ }
}

export function useDoseAlerts(account: string, enabled: boolean, onOpen: () => void) {
  const [doses, setDoses] = useState<DoseOccurrence[]>([]);
  const [memory, setMemory] = useState(() => readMemory(account));
  const [now, setNow] = useState(() => Date.now());
  const [failed, setFailed] = useState(false);
  const open = useRef(onOpen);
  open.current = onOpen;

  const refresh = useCallback(async () => {
    if (!enabled) return;
    try {
      setDoses(await remindersApi.today());
      setFailed(false);
    } catch { setFailed(true); }
    setNow(Date.now());
  }, [enabled]);

  useEffect(() => {
    if (!enabled) { setDoses([]); return; }
    setMemory(readMemory(account));
    void refresh();
    const tick = window.setInterval(() => void refresh(), MINUTE);
    const wake = () => { if (document.visibilityState === "visible") void refresh(); };
    const stored = (event: StorageEvent) => { if (event.key === memoryKey(account)) setMemory(readMemory(account)); };
    const stop = onDoseChange(() => void refresh());
    document.addEventListener("visibilitychange", wake);
    window.addEventListener("storage", stored);
    return () => { clearInterval(tick); stop(); document.removeEventListener("visibilitychange", wake); window.removeEventListener("storage", stored); };
  }, [account, enabled, refresh]);

  // Wake exactly at the next dose or at the end of a "remind again", not at the next poll.
  useEffect(() => {
    const times = [...doses.filter((dose) => dose.reminder_enabled && dose.status === "PENDING").map((dose) => Date.parse(dose.scheduled_for)),
      ...Object.values(memory.snoozed)].filter((at) => at > now);
    if (!times.length) return;
    const timer = window.setTimeout(() => setNow(Date.now()), Math.min(...times) - Date.now() + 50);
    return () => clearTimeout(timer);
  }, [doses, memory, now]);

  const waiting = useMemo(() => doses.filter((dose) => isWaiting(dose, now)), [doses, now]);
  const alerts = useMemo(() => waiting.filter((dose) => {
    const until = memory.snoozed[doseKey(dose)];
    return until ? until <= now : isRecentDueDose({ ...dose, due: true }, now);
  }), [waiting, memory, now]);

  const alertKeys = alerts.map(doseKey).join();
  useEffect(() => {
    if (!alertKeys) return;
    void claim(account, alertKeys.split(",")).then((first) => {
      if (!first) return;
      if (!readMemory(account).muted) chime();
      notify(() => open.current());
    });
  }, [account, alertKeys]);

  const update = (change: (memory: Memory) => Memory) => { writeMemory(account, change); setMemory(readMemory(account)); };
  return {
    waiting, alerts, failed, refresh, muted: memory.muted,
    setMuted: (muted: boolean) => update((value) => ({ ...value, muted })),
    snooze: () => {
      const until = Date.now() + SNOOZE_MINUTES * MINUTE;
      setNow(Date.now());
      update((value) => ({ ...value, snoozed: { ...value.snoozed, ...Object.fromEntries(alerts.map((dose) => [doseKey(dose), until])) } }));
    },
    record: async (rows: DoseOccurrence[], status: "TAKEN" | "SKIPPED") => {
      try {
        for (const dose of rows) await remindersApi.dose(dose, status);
      } finally {
        await refresh();
        announceDoseChange();
      }
    },
  };
}
export type DoseAlerts = ReturnType<typeof useDoseAlerts>;
