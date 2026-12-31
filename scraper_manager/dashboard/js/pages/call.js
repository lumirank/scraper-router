// Call page: 1 call in full, at #/calls/<id>; the Calls page opens it in a new tab.

import { api } from '../api.js';
import { isActive } from '../lib/calls.js';
import { startPoll } from '../lib/poll.js';

export function callPage(id) {
  return {
    call: null,
    ready: false,
    // The details panel shows no Minimise button here
    canClose: false,
    stopPoll: null,

    async init() {
      const app = window.Alpine.store('app');
      try {
        await this.load();
      } catch (error) {
        app.fail(error);
      }
      this.ready = true;
      // The page may have closed, or the call may have ended
      if (app.callId !== id || !this.call || !isActive(this.call)) {
        return;
      }
      this.stopPoll = startPoll(() => this.load(), {
        onSuccess: () => app.clearError(),
        onError: (error) => app.fail(error),
      });
    },

    destroy() {
      this.stop();
    },

    stop() {
      if (this.stopPoll) {
        this.stopPoll();
        this.stopPoll = null;
      }
    },

    // Reloads until the call ends
    async load() {
      this.call = await api('GET', `/admin/calls/${id}`);
      if (!isActive(this.call)) {
        this.stop();
      }
    },
  };
}
