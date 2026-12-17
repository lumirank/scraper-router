// Show, hide, copy, enable, and search keys; Access keys and Firecrawl keys use it.
// Spread into a page that has load(): { ...keyTools('/admin/api-keys/'), ... }.

import { api } from '../api.js';
import { copyText } from '../lib/clipboard.js';

// Key search: waits this long after the last keystroke; Enter skips the wait
const SEARCH_DEBOUNCE_MS = 300;

export function keyTools(base) {
  return {
    // Full keys fetched this page load, by key id
    shown: {},
    searchTimer: null,

    async fullKey(id) {
      const data = await api('GET', `${base}${id}/key`);
      return data.key;
    },

    async toggleKey(id) {
      if (this.shown[id]) {
        delete this.shown[id];
        return;
      }
      try {
        this.shown[id] = await this.fullKey(id);
      } catch (error) {
        window.Alpine.store('app').fail(error);
      }
    },

    async copyKey(id) {
      try {
        await copyText(this.shown[id] || (await this.fullKey(id)));
        window.Alpine.store('toasts').show('Copied');
      } catch (error) {
        window.Alpine.store('app').fail(error);
      }
    },

    // A failed change puts the switch back
    async setEnabled(key, box) {
      try {
        await api('PATCH', `${base}${key.id}`, { enabled: box.checked });
        await this.load();
      } catch (error) {
        box.checked = !box.checked;
        window.Alpine.store('app').fail(error);
      }
    },

    // Debounced: each keystroke restarts the wait; Enter runs the search at once
    searchKeys(now = false) {
      clearTimeout(this.searchTimer);
      const run = () => this.loadKeys().catch((error) => window.Alpine.store('app').fail(error));
      if (now) {
        run();
      } else {
        this.searchTimer = setTimeout(run, SEARCH_DEBOUNCE_MS);
      }
    },

    stopSearch() {
      clearTimeout(this.searchTimer);
    },
  };
}
