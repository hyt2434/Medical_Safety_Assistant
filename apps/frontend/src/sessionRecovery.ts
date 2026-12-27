// Keep unavailable and unauthenticated separate. Only the GET is retried.
export function watchSession<T>(session: {
  active(): boolean; revision(): number; check(): Promise<T>; ready(value: T): void;
  expired(notify: boolean): void; offline(): void;
}) {
  let cancelled = false, refreshing = false, recovering = false, delay = 1000;
  let retry: number | undefined;

  function expire() {
    recovering = false;
    window.clearTimeout(retry);
    session.expired(session.active());
  }

  async function refresh() {
    if (refreshing || cancelled) return;
    refreshing = true;
    window.clearTimeout(retry);
    const revision = session.revision();
    try {
      const value = await session.check();
      if (!cancelled && revision === session.revision()) {
        recovering = false;
        delay = 1000;
        session.ready(value);
      }
    } catch (error) {
      if (cancelled || revision !== session.revision()) return;
      if (error instanceof Error && "status" in error && error.status === 401) {
        expire();
        return;
      }
      recovering = true;
      session.offline();
      retry = window.setTimeout(() => {
        if (revision === session.revision()) void refresh();
      }, delay);
      delay = Math.min(10000, delay * 2);
    } finally { refreshing = false; }
  }

  function recheck() {
    if (session.active() || recovering) void refresh();
  }
  void refresh();
  window.addEventListener("auth:expired", expire);
  window.addEventListener("auth:refresh", refresh);
  window.addEventListener("focus", recheck);
  window.addEventListener("online", recheck);
  const interval = window.setInterval(recheck, 30000);
  return () => {
    cancelled = true;
    window.clearInterval(interval);
    window.clearTimeout(retry);
    window.removeEventListener("auth:expired", expire);
    window.removeEventListener("auth:refresh", refresh);
    window.removeEventListener("focus", recheck);
    window.removeEventListener("online", recheck);
  };
}
