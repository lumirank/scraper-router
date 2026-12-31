// Proxy dialog: picks the proxy of 1 worker.
// The Workers page opens it through $store.app.openProxy(worker).

import { api } from '../api.js';
import { dialog } from '../components/dialog.js';

export function workerProxy() {
  return {
    ...dialog('proxyWorker'),
    // Saved proxies, and the picked id; '' is no proxy
    proxies: [],
    proxyId: '',
    ready: false,
    saving: false,
    // Why the last save failed; the page's error line sits under the dialog
    error: '',

    async onOpen(worker) {
      this.proxyId = this.currentId(worker);
      this.error = '';
      this.ready = false;
      try {
        this.proxies = await api('GET', '/admin/proxies');
        this.ready = true;
      } catch (error) {
        this.error = error.message;
      }
    },

    currentId(worker) {
      return (worker.proxy && worker.proxy.id) || '';
    },

    failed(worker) {
      return Boolean(worker.proxy) && worker.proxy.state === 'failed';
    },

    // A new pick, or another try after a failure
    canApply(worker) {
      return this.ready && !this.saving && (this.proxyId !== this.currentId(worker) || this.failed(worker));
    },

    applyText(worker) {
      if (this.saving) {
        return 'Applying...';
      }
      return this.failed(worker) && this.proxyId === this.currentId(worker) ? 'Try again' : 'Apply';
    },

    note(worker) {
      if (worker.status === 'offline') {
        return 'This worker is offline. It gets the change when it connects.';
      }
      return 'Running jobs finish first, then the scraper containers of this worker restart. New jobs wait.';
    },

    async apply(worker) {
      this.saving = true;
      this.error = '';
      try {
        const fresh = await api('PATCH', `/admin/workers/${worker.id}`, { proxy_id: this.proxyId || null });
        window.Alpine.store('app').workerChanged(fresh);
        window.Alpine.store('toasts').show('Proxy saved');
        this.close();
      } catch (error) {
        this.error = error.message;
      } finally {
        this.saving = false;
      }
    },
  };
}
