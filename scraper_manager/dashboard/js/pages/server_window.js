// Server window: 1 worker's counts, proxy, health checks, containers, recent calls, and report.
// The Servers page opens it through $store.app.openServer(worker).

import { api } from '../api.js';
import { callOpener } from '../components/call_opener.js';

// Calls shown per server
const SERVER_CALLS_SHOWN = 20;

export function serverWindow() {
  return {
    ...callOpener(),
    calls: [],
    // The worker's calls are loading
    loadingCalls: false,
    // Proxies to pick from, and the picked id; '' is no proxy
    proxies: [],
    proxyId: '',
    savingProxy: false,
    // The element that had focus before the window opened; it gets focus back on close
    opener: null,

    init() {
      this.$watch('$store.app.server', (server, previous) => {
        // loadCalls clears the list on the next open; a reset here would update torn-down rows
        if (!server) {
          this.giveFocusBack();
          return;
        }
        if (!previous) {
          this.opener = document.activeElement;
          this.$nextTick(() => this.$refs.close && this.$refs.close.focus());
        }
        // A poll swaps in a fresh row of the same worker; only a new worker reloads
        if (!previous || previous.id !== server.id) {
          this.loadCalls(server);
          this.loadProxies(server);
        }
      });
    },

    // The opener may be gone, as a page change also closes the window
    giveFocusBack() {
      if (this.opener && this.opener.isConnected) {
        this.opener.focus();
      }
      this.opener = null;
    },

    // Tab and Shift+Tab cycle inside the window
    keepFocus(event) {
      const items = [...this.$refs.dialog.querySelectorAll('button, a[href], input, select, [tabindex="0"]')].filter(
        (item) => !item.disabled && item.offsetParent !== null,
      );
      if (items.length === 0) {
        return;
      }
      const first = items[0];
      const last = items[items.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    },

    async loadCalls(server) {
      this.calls = [];
      this.closeCall();
      this.loadingCalls = true;
      const app = window.Alpine.store('app');
      // Another worker opened meanwhile: its own load fills the list
      const stillOpen = () => Boolean(app.server) && app.server.id === server.id;
      try {
        const query = new URLSearchParams({ worker: server.name, limit: SERVER_CALLS_SHOWN });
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

    async loadProxies(server) {
      const app = window.Alpine.store('app');
      const current = (server.proxy && server.proxy.id) || '';
      this.proxyId = current;
      try {
        this.proxies = await api('GET', '/admin/proxies');
      } catch (error) {
        app.fail(error);
      }
    },

    proxyFailed(server) {
      return Boolean(server.proxy) && server.proxy.state === 'failed';
    },

    // A new pick, or another try after a failure
    canApplyProxy(server) {
      const current = (server.proxy && server.proxy.id) || '';
      return this.proxyId !== current || this.proxyFailed(server);
    },

    proxyNote(server) {
      if (server.proxy && server.proxy.state === 'pending' && server.status === 'offline') {
        return 'The server applies it when this worker connects.';
      }
      return 'A change lets running jobs finish, then restarts the provider containers. New jobs wait.';
    },

    async applyProxy(server) {
      const app = window.Alpine.store('app');
      this.savingProxy = true;
      try {
        const worker = await api('PATCH', `/admin/workers/${server.id}`, { proxy_id: this.proxyId || null });
        if (app.server && app.server.id === worker.id) {
          app.server = worker;
        }
        window.Alpine.store('toasts').show('Proxy saved');
      } catch (error) {
        app.fail(error);
      } finally {
        this.savingProxy = false;
      }
    },

    close() {
      window.Alpine.store('app').closeServer();
    },
  };
}
