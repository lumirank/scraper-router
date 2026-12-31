// Access keys page: client and worker keys, a new key form, search, and counts per client.

import { api, withSearch } from '../api.js';
import { keyTools } from '../components/key_tools.js';

const BASE = '/admin/api-keys/';

// 1 tab per key kind
const KINDS = [
  { kind: 'client', label: 'Client keys', about: 'Clients send scrape requests with these keys.', example: 'Name, e.g. price tracker', effect: 'Apps that send this key get 401 at once. Crawls it started can no longer be read.' },
  { kind: 'worker', label: 'Worker keys', about: 'Self-hosted workers connect to the server with these keys.', example: 'Name, e.g. home PC worker', effect: 'Workers that use this key disconnect now and leave the Workers page. Their running jobs move to another worker or provider.' },
];

export function accessKeysPage() {
  return {
    ...keyTools(BASE),
    kinds: KINDS,
    kind: 'client',
    keys: [],
    search: '',
    newName: '',
    // The client key whose counts are open
    rowOpen: null,
    ready: false,
    loading: false,
    seq: 0,

    async init() {
      await this.refresh();
    },

    destroy() {
      this.stopSearch();
    },

    async refresh() {
      this.loading = true;
      try {
        await this.load();
        window.Alpine.store('app').clearError();
      } catch (error) {
        window.Alpine.store('app').fail(error);
      } finally {
        this.loading = false;
        this.ready = true;
      }
    },

    async load() {
      await Promise.all([this.loadKeys(), window.Alpine.store('counts').load()]);
    },

    // Key list loads in flight; only the newest one's reply fills the list
    async loadKeys() {
      const seq = ++this.seq;
      const keys = await api('GET', withSearch('/admin/api-keys', this.search));
      if (seq === this.seq) {
        this.keys = keys;
      }
    },

    info() {
      return KINDS.find((item) => item.kind === this.kind);
    },

    keysOf(kind) {
      return this.keys.filter((key) => key.kind === kind);
    },

    toggleRow(id) {
      this.rowOpen = this.rowOpen === id ? null : id;
    },

    async create() {
      try {
        const created = await api('POST', '/admin/api-keys', { name: this.newName, kind: this.kind });
        this.shown[created.id] = created.key;
        this.newName = '';
        window.Alpine.store('toasts').show('Key generated');
        await this.refresh();
      } catch (error) {
        window.Alpine.store('app').fail(error);
      }
    },
  };
}
