// All-time calls by status per client key, server, and pool key.
// Servers, Access keys, Provider keys, and the server window read it as $store.counts.

import { api } from '../api.js';

const NO_COUNTS = { queued: 0, running: 0, completed: 0, failed: 0, total: 0 };

// Names of the server rows that are not 1 worker
const SERVER_KIND_NAMES = {
  self_hosted: 'Self-hosted',
  firecrawl_api: 'Firecrawl API',
  cache: 'Cache',
  waiting: 'Waiting for a worker',
  none: 'Unknown (old calls)',
};

export function countsStore() {
  return {
    clients: [],
    servers: [],
    provider_keys: [],

    async load() {
      const counts = await api('GET', '/admin/call-counts');
      this.clients = counts.clients;
      this.servers = counts.servers;
      this.provider_keys = counts.provider_keys;
    },

    // The counts row of 1 client, worker, or pool key; zeros when it has no calls
    of(list, id) {
      return this[list].find((row) => row.id === id) || NO_COUNTS;
    },

    serverName(row) {
      return row.kind === 'worker' ? row.name : SERVER_KIND_NAMES[row.kind] || row.kind;
    },

    // Stable key of a server row: workers by id, the rest by kind
    serverKey(row) {
      return row.kind + (row.id || '');
    },
  };
}
