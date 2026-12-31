// Details window: 1 worker's counts, machine, health checks, containers, recent calls, and report.
// The Workers page opens it through $store.app.openWorker(worker).

import { api } from '../api.js';
import { callOpener } from '../components/call_opener.js';
import { dialog } from '../components/dialog.js';

// Calls shown per worker
const WORKER_CALLS_SHOWN = 20;

export function workerWindow() {
  return {
    ...callOpener(),
    ...dialog('worker'),
    calls: [],
    // The worker's calls are loading
    loadingCalls: false,

    // Clears the list here, not on close; a reset on close would update torn-down rows
    async onOpen(worker) {
      this.calls = [];
      this.closeCall();
      this.loadingCalls = true;
      const app = window.Alpine.store('app');
      // Another worker opened meanwhile: its own load fills the list
      const stillOpen = () => Boolean(app.worker) && app.worker.id === worker.id;
      try {
        const query = new URLSearchParams({ worker: worker.name, limit: WORKER_CALLS_SHOWN });
        const calls = (await api('GET', `/admin/calls?${query}`)).calls;
        if (stillOpen()) {
          this.calls = calls;
        }
      } catch (error) {
        app.fail(error);
      } finally {
        if (stillOpen()) {
          this.loadingCalls = false;
        }
      }
    },
  };
}
