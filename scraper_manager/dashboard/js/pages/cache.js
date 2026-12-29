// Cache page: stats, invalidation, and 1 page of entries with the open entry's data.

import { api } from '../api.js';
import { duration } from '../lib/format.js';

// Rows per page
const PAGE_SIZE = 50;
// Filters; an empty value is All: no filter
const FILTERS = { q: '', operation: '', provider: '', expired: '' };
// Filter choices, after All
const CHOICES = {
  operation: ['scrape', 'map', 'search'],
  provider: ['firecrawl', 'crawl4ai', 'firecrawl_cloud', 'tavily_cloud', 'exa_cloud', 'tinyfish_cloud'],
};

export function cachePage() {
  return {
    choices: CHOICES,
    // The reply of GET /admin/cache
    cache: null,
    // Text of the Invalidate card
    text: '',
    busy: false,
    // Invalidate all was clicked once
    confirmAll: false,
    // Filters as typed; Apply copies them to applied, which the list uses
    filters: { ...FILTERS },
    applied: { ...FILTERS },
    entries: [],
    page: 0,
    pageSize: PAGE_SIZE,
    total: 0,
    // The open row and its entry with data
    openId: null,
    detail: null,

    async init() {
      await this.refresh();
    },

    async run(work) {
      this.busy = true;
      const app = window.Alpine.store('app');
      try {
        await work();
        app.clearError();
      } catch (error) {
        app.fail(error);
      } finally {
        this.busy = false;
      }
    },

    async refresh() {
      await this.run(() => this.load());
    },

    async load() {
      const [cache, result] = await Promise.all([
        api('GET', '/admin/cache'),
        api('GET', `/admin/cache/entries?${this.query()}`),
      ]);
      // Entries went away and this page is past the end: go to the last page
      const last = Math.max(0, Math.ceil(result.total / this.pageSize) - 1);
      if (this.page > last) {
        this.page = last;
        await this.load();
        return;
      }
      this.cache = cache;
      this.entries = result.entries;
      this.total = result.total;
      if (!this.entries.some((entry) => entry.id === this.openId)) {
        this.closeEntry();
      }
    },

    // Page and filters as query parameters; All adds nothing
    query() {
      const query = new URLSearchParams({ limit: this.pageSize, offset: this.page * this.pageSize });
      for (const [key, value] of Object.entries(this.applied)) {
        if (value.trim()) {
          query.set(key, value.trim());
        }
      }
      return query;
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

    filtered() {
      return Object.values(this.applied).some((value) => value.trim());
    },

    pages() {
      return Math.max(1, Math.ceil(this.total / this.pageSize));
    },

    async goPage(page) {
      this.page = page;
      await this.refresh();
    },

    // A 2nd click closes the row
    async openEntry(id) {
      if (this.openId === id) {
        this.closeEntry();
        return;
      }
      this.openId = id;
      this.detail = null;
      try {
        const detail = await api('GET', `/admin/cache/entries/${id}`);
        // Another row opened meanwhile: it wins
        if (this.openId === id) {
          this.detail = detail;
        }
      } catch (error) {
        this.closeEntry();
        window.Alpine.store('app').fail(error);
      }
    },

    closeEntry() {
      this.openId = null;
      this.detail = null;
    },

    expiresText(entry) {
      const seconds = (new Date(entry.expires_at) - Date.now()) / 1000;
      return entry.expired || seconds <= 0 ? 'expired' : duration(seconds);
    },

    hitRate(counts) {
      const lookups = counts.hits + counts.misses;
      return lookups ? `${Math.round((counts.hits / lookups) * 1000) / 10}%` : 'none';
    },

    // Deletes through the path, says how many went, and reloads the page
    async remove(path) {
      this.confirmAll = false;
      await this.run(async () => {
        const reply = await api('DELETE', path);
        const noun = reply.deleted === 1 ? 'entry' : 'entries';
        window.Alpine.store('toasts').show(`${reply.deleted.toLocaleString()} ${noun} invalidated`);
        await this.load();
      });
    },

    // filters: operation, q, or expired; none invalidates every entry
    async invalidate(filters = {}) {
      const query = new URLSearchParams(filters).toString();
      await this.remove(`/admin/cache${query ? `?${query}` : ''}`);
    },

    async invalidateEntry(id) {
      await this.remove(`/admin/cache/entries/${id}`);
    },

    async invalidateText() {
      const text = this.text.trim();
      if (text) {
        await this.invalidate({ q: text });
      }
    },

    // The 1st click asks, the 2nd one invalidates
    async invalidateAll() {
      if (!this.confirmAll) {
        this.confirmAll = true;
        return;
      }
      await this.invalidate();
    },
  };
}
