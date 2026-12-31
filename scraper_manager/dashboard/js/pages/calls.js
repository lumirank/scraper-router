// Calls page: filters, 1 page of calls, and the pager. A row opens its call in a new tab.

import { api } from '../api.js';
import { startPoll } from '../lib/poll.js';

// Rows per page
const PAGE_SIZE = 50;
// Filters; an empty value is All: no filter
const FILTERS = { status: '', operation: '', provider: '', served_by: '', client: '', worker: '', q: '', since: '', until: '' };
// Filter choices, after All
const CHOICES = {
  status: ['queued', 'running', 'completed', 'failed'],
  operation: ['scrape', 'search', 'map', 'crawl'],
  provider: [
    { value: 'firecrawl', label: 'Firecrawl' },
    { value: 'crawl4ai', label: 'Crawl4AI' },
    { value: 'firecrawl_cloud', label: 'Firecrawl Cloud' },
    { value: 'tavily_cloud', label: 'Tavily' },
    { value: 'exa_cloud', label: 'Exa' },
    { value: 'tinyfish_cloud', label: 'TinyFish' },
  ],
  served_by: [
    { value: 'worker', label: 'worker' },
    { value: 'self_hosted', label: 'self-hosted' },
    { value: 'cloud_api', label: 'cloud API' },
    { value: 'cache', label: 'Cache' },
    { value: 'none', label: 'nobody replied' },
  ],
};

export function callsPage() {
  return {
    choices: CHOICES,
    // Filters as typed; Apply copies them to applied, which the list uses
    filters: { ...FILTERS },
    applied: { ...FILTERS },
    // Phones: the filters show
    filtersOpen: false,
    clientNames: [],
    workerNames: [],
    calls: [],
    page: 0,
    pageSize: PAGE_SIZE,
    total: 0,
    ready: false,
    loading: false,
    seq: 0,
    stopPoll: null,
    // The page closed
    left: false,

    async init() {
      await this.refresh(true);
      // The page may have closed during the first load; then no refresh starts
      if (this.left) {
        return;
      }
      const app = window.Alpine.store('app');
      this.stopPoll = startPoll(() => this.load(), {
        onSuccess: () => app.clearError(),
        onError: (error) => app.fail(error),
      });
    },

    destroy() {
      this.left = true;
      if (this.stopPoll) {
        this.stopPoll();
      }
    },

    async refresh(withChoices = false) {
      this.loading = true;
      try {
        await Promise.all([withChoices ? this.loadChoices() : null, this.load()]);
        window.Alpine.store('app').clearError();
      } catch (error) {
        window.Alpine.store('app').fail(error);
      } finally {
        this.loading = false;
        this.ready = true;
      }
    },

    // A newer load started meanwhile: its filters win
    async load() {
      const seq = ++this.seq;
      const result = await api('GET', `/admin/calls?${this.query()}`);
      if (seq !== this.seq) {
        return;
      }
      // Rows left the filter and this page is past the end: go to the last page
      const last = Math.max(0, Math.ceil(result.total / this.pageSize) - 1);
      if (this.page > last) {
        this.page = last;
        await this.load();
        return;
      }
      this.calls = result.calls;
      this.total = result.total;
    },

    // Page and filters as query parameters; All adds nothing
    query() {
      const query = new URLSearchParams({ limit: this.pageSize, offset: this.page * this.pageSize });
      for (const [key, value] of Object.entries(this.applied)) {
        const text = value.trim();
        if (!text) {
          continue;
        }
        // datetime-local is local time; the API takes ISO with a zone
        query.set(key, key === 'since' || key === 'until' ? new Date(text).toISOString() : text);
      }
      return query;
    },

    async loadChoices() {
      const [keys, workers] = await Promise.all([api('GET', '/admin/api-keys'), api('GET', '/admin/workers')]);
      this.clientNames = keys
        .filter((key) => key.kind === 'client')
        .map((key) => key.name)
        .sort();
      this.workerNames = workers.map((worker) => worker.name).sort();
    },

    // The typed filters take effect, from page 1
    async apply() {
      this.applied = { ...this.filters };
      this.page = 0;
      await this.refresh();
    },

    async clear() {
      this.filters = { ...FILTERS };
      await this.apply();
    },

    pending() {
      return Object.keys(FILTERS).some((key) => this.filters[key] !== this.applied[key]);
    },

    filterCount() {
      return Object.values(this.applied).filter((value) => value.trim()).length;
    },

    filtered() {
      return this.filterCount() > 0;
    },

    pages() {
      return Math.max(1, Math.ceil(this.total / this.pageSize));
    },

    async goPage(page) {
      this.page = page;
      await this.refresh();
    },
  };
}
