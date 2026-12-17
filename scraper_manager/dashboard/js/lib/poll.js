// Live refresh for the Servers, Metrics, and Calls pages.

// Refresh interval
export const POLL_MS = 2500;

// Runs load every POLL_MS, 1 at a time: a slow reply or a hidden tab skips a tick.
// Returns a stop function.
export function startPoll(load, { onSuccess, onError }) {
  let running = false;
  const timer = setInterval(async () => {
    if (running || document.hidden) {
      return;
    }
    running = true;
    try {
      await load();
      onSuccess();
    } catch (error) {
      onError(error);
    } finally {
      running = false;
    }
  }, POLL_MS);
  return () => clearInterval(timer);
}
