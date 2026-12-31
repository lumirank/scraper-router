// All-time calls by status per client key, per who served them, and per pool key.
// Workers, Access keys, Provider keys, and the details window read it as $store.counts.

import { api } from '../api.js';

const NO_COUNTS = { queued: 0, running: 0, completed: 0, failed: 0, total: 0 };

// Names of the served rows that are not 1 worker
const SERVED_KIND_NAMES = {
  self_hosted: 'Self-hosted',
  cloud_api: 'Cloud API',
  cache: 'Cache',
  waiting: 'Waiting for a worker',
  none: 'Unknown (old calls)',
};

export function countsStore() {
  return {
    clients: [],
    // Workers, the self-hosted Firecrawl, cloud APIs, and the cache; `servers` in the API
    served: [],
    provider_keys: [],

    async load() {
      const counts = await api('GET', '/admin/call-counts');
      this.clients = counts.clients;
      this.served = counts.servers;
      this.provider_keys = counts.provider_keys;
    },

    // The counts row of 1 client, worker, or pool key; zeros when it has no calls
    of(list, id) {
      return this[list].find((row) => row.id === id) || NO_COUNTS;
    },

    servedName(row) {
      return row.kind === 'worker' ? row.name : SERVED_KIND_NAMES[row.kind] || row.kind;
    },

    // Stable key of a served row: workers by id, the rest by kind
    servedKey(row) {
      return row.kind + (row.id || '');
    },
  };
}
