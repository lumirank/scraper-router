// Opens 1 call's details under its row; Metrics, New request, and the worker details window use it.
// Spread into a page: { ...callOpener(), ... }.

import { api } from '../api.js';
import { isActive } from '../lib/calls.js';

export function callOpener() {
  return {
    // The details panel shows a Minimise button
    canClose: true,
    // The open call with its request and response, or null
    detail: null,
    // The call clicked last; an older click's reply is dropped
    opening: null,

    isOpen(call) {
      return Boolean(this.detail) && this.detail.id === call.id;
    },

    // A 2nd click on the open call minimises it
    async openCall(id) {
      if (this.detail && this.detail.id === id) {
        this.closeCall();
        return;
      }
      this.opening = id;
      try {
        const detail = await api('GET', `/admin/calls/${id}`);
        if (this.opening === id) {
          this.detail = detail;
        }
      } catch (error) {
        window.Alpine.store('app').fail(error);
      }
    },

    closeCall() {
      this.opening = null;
      this.detail = null;
    },

    // The open call's row changes while it runs; reload it until it ends
    async refreshDetail() {
      if (!this.detail || !isActive(this.detail)) {
        return;
      }
      const id = this.detail.id;
      const fresh = await api('GET', `/admin/calls/${id}`);
      if (this.detail && this.detail.id === id) {
        this.detail = fresh;
      }
    },
  };
}
