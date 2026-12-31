// New request page: build a scraper request, send it with the session, show the reply.
// The server runs it under the client key `admin <username>`. A crawl polls until it ends.

import { api, send } from '../api.js';
import { callOpener } from '../components/call_opener.js';
import {
  CRAWL_SITEMAPS,
  DEFAULT_LIMITS,
  MAP_SITEMAPS,
  OPERATIONS,
  PAGE_FORMATS,
  PROVIDERS,
  PROXY_OPS,
  SEARCH_FORMATS,
  SEARCH_SOURCES,
  TIME_RANGES,
  blankForm,
  buildBody,
  runsForm,
  toggle,
} from '../lib/request_body.js';

// Time between polls of a running crawl, in ms
const CRAWL_POLL_MS = 3000;
// Crawl states that end polling
const CRAWL_DONE = ['completed', 'failed', 'cancelled'];
// Page formats in the order the result tabs show them
const VIEW_FORMATS = ['markdown', 'json', 'links', 'html', 'raw_html', 'screenshot'];

export function requestPage() {
  return {
    ...callOpener(),
    operations: OPERATIONS,
    // What each provider runs, from GET /admin/providers; empty: every provider shows
    support: [],
    // Saved proxies, from GET /admin/proxies
    proxies: [],
    proxyOps: PROXY_OPS,
    pageFormats: PAGE_FORMATS,
    searchFormats: SEARCH_FORMATS,
    searchSources: SEARCH_SOURCES,
    timeRanges: TIME_RANGES,
    mapSitemaps: MAP_SITEMAPS,
    crawlSitemaps: CRAWL_SITEMAPS,
    op: 'scrape',
    form: { ...blankForm(), limit: DEFAULT_LIMITS.scrape },
    // form: fields; json: the body edited by hand
    mode: 'form',
    jsonText: '',
    jsonError: '',
    sending: false,
    // Seconds since send, while the reply is out
    waited: 0,
    waitTimer: null,
    // { status, ok, body, ms, retryAfter, op, sent, seq }
    result: null,
    // Counts sends; keys the reply block
    seq: 0,
    // data: the reply read per operation; raw: the reply as JSON
    view: 'data',
    // The page format tab open per page key
    formatTab: {},
    // The running crawl: { id, data, polling, error }
    crawl: null,
    crawlTimer: null,

    async init() {
      try {
        this.support = await api('GET', '/admin/providers');
      } catch (error) {
        window.Alpine.store('toasts').show(`Provider support did not load: ${error.message}`);
      }
      try {
        this.proxies = await api('GET', '/admin/proxies');
      } catch (error) {
        window.Alpine.store('toasts').show(`Proxies did not load: ${error.message}`);
      }
    },

    destroy() {
      this.stopCrawl();
      clearInterval(this.waitTimer);
    },

    info() {
      return OPERATIONS.find((item) => item.op === this.op);
    },

    // Providers that run this operation with these options
    providerChoices() {
      return PROVIDERS.filter((item) => {
        const support = this.support.find((row) => row.provider === item.value);
        return !support || runsForm(support, this.op, this.form);
      });
    },

    // Picked providers that show, in pick order; a hidden pick returns with its option
    picked() {
      const shown = this.providerChoices().map((item) => item.value);
      return this.form.providers.filter((value) => shown.includes(value));
    },

    // Every pick is hidden; an empty list would run DEFAULT_PROVIDERS instead
    picksHidden() {
      return this.form.providers.length > 0 && this.picked().length === 0;
    },

    clearPicks() {
      this.form.providers = [];
    },

    formBody(op) {
      const providers = this.picksHidden() ? this.form.providers : this.picked();
      return buildBody(op, { ...this.form, providers });
    },

    // The pick order is the list order; a 2nd click removes the provider
    toggleProvider(value) {
      this.form.providers = toggle(this.form.providers, value);
    },

    providerOrder(value) {
      const index = this.picked().indexOf(value);
      return index === -1 ? '' : String(index + 1);
    },

    providersText() {
      return this.picked().join(', ') || 'DEFAULT_PROVIDERS';
    },

    pickOp(op) {
      this.op = op;
      this.form.limit = DEFAULT_LIMITS[op];
      if (this.mode === 'json') {
        this.jsonText = JSON.stringify(this.formBody(op), null, 2);
      }
    },

    toggleIn(field, value) {
      this.form[field] = toggle(this.form[field], value);
    },

    // Switching to JSON starts from the form; switching back keeps the form as it was
    setMode(mode) {
      if (mode === 'json' && this.mode !== 'json') {
        this.jsonText = JSON.stringify(this.formBody(this.op), null, 2);
      }
      this.jsonError = '';
      this.mode = mode;
    },

    canSend() {
      if (this.sending) {
        return false;
      }
      if (this.mode === 'json') {
        return this.jsonText.trim() !== '';
      }
      if (this.picksHidden()) {
        return false;
      }
      const target = this.op === 'search' ? this.form.query : this.form.url;
      return target.trim() !== '';
    },

    body() {
      if (this.mode === 'form') {
        return this.formBody(this.op);
      }
      return JSON.parse(this.jsonText);
    },

    curl() {
      let body;
      try {
        body = JSON.stringify(this.body());
      } catch {
        return '';
      }
      const base = window.location.origin;
      return `curl -s -X POST ${base}${this.info().path} \\\n  -H "Authorization: Bearer $KEY" \\\n  -H 'content-type: application/json' \\\n  -d '${body.replaceAll("'", "'\\''")}'`;
    },

    async submit() {
      let body;
      try {
        body = this.body();
        this.jsonError = '';
      } catch (error) {
        this.jsonError = `The body is not valid JSON: ${error.message}`;
        return;
      }
      this.stopCrawl();
      this.closeCall();
      this.crawl = null;
      this.result = null;
      this.formatTab = {};
      this.view = 'data';
      this.sending = true;
      this.waited = 0;
      const started = Date.now();
      this.waitTimer = setInterval(() => {
        this.waited = Math.round((Date.now() - started) / 1000);
      }, 1000);
      try {
        const reply = await send('POST', this.info().path, body);
        this.result = { ...reply, op: this.op, sent: body, seq: ++this.seq };
        if (this.op === 'crawl' && reply.ok) {
          this.startCrawl(reply.body.data.job_id);
        }
      } catch (error) {
        this.result = { status: 0, ok: false, body: null, ms: 0, op: this.op, sent: body, seq: ++this.seq, networkError: error.message };
      } finally {
        clearInterval(this.waitTimer);
        this.sending = false;
        this.$nextTick(() => this.showReply());
      }
    },

    // The form is long; the reply sits under it
    showReply() {
      const reply = this.$root.querySelector('.request-result');
      const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      if (reply) {
        reply.scrollIntoView({ behavior: still ? 'auto' : 'smooth', block: 'start' });
      }
    },

    // Error code and text of a failed reply, for every error shape
    errorText() {
      const r = this.result;
      if (!r || r.ok) {
        return null;
      }
      if (r.networkError) {
        return { code: 'network', message: r.networkError };
      }
      const body = r.body || {};
      if (body.error) {
        return body.error;
      }
      if (Array.isArray(body.detail)) {
        const lines = body.detail.map((d) => `${(d.loc || []).join('.')}: ${d.msg}`);
        return { code: 'validation', message: lines.join('\n') };
      }
      return { code: `HTTP ${r.status}`, message: typeof body === 'string' ? body : JSON.stringify(body) };
    },

    rawText() {
      return this.result ? JSON.stringify(this.result.body, null, 2) : '';
    },

    // The page formats a page holds, in tab order
    formatsOf(page) {
      return VIEW_FORMATS.filter((name) => page[name] !== null && page[name] !== undefined);
    },

    openFormat(key, page) {
      return this.formatTab[key] || this.formatsOf(page)[0];
    },

    formatText(page, name) {
      const value = page[name];
      return typeof value === 'string' ? value : JSON.stringify(value, null, 2);
    },

    // Only image URLs show as an image
    imageSrc(value) {
      return typeof value === 'string' && /^(https?:|data:image\/)/.test(value) ? value : '';
    },

    async startCrawl(id) {
      this.crawl = { id, data: null, polling: true, error: '' };
      await this.pollCrawl();
      this.crawlTimer = setInterval(() => this.pollCrawl(), CRAWL_POLL_MS);
    },

    stopCrawl() {
      clearInterval(this.crawlTimer);
      this.crawlTimer = null;
      if (this.crawl) {
        this.crawl.polling = false;
      }
    },

    async pollCrawl(skip) {
      if (!this.crawl) {
        return;
      }
      const query = skip ? `?skip=${skip}` : '';
      const reply = await send('GET', `/crawl/${this.crawl.id}${query}`);
      if (!this.crawl) {
        return;
      }
      if (!reply.ok) {
        this.crawl.error = (reply.body && reply.body.error && reply.body.error.message) || `HTTP ${reply.status}`;
        this.stopCrawl();
        return;
      }
      const data = reply.body.data;
      // A later part of the results keeps the pages read before
      if (skip && this.crawl.data) {
        data.pages = [...this.crawl.data.pages, ...data.pages];
      }
      this.crawl.data = data;
      this.crawl.error = '';
      if (CRAWL_DONE.includes(data.status)) {
        this.stopCrawl();
      }
    },

    async morePages() {
      await this.pollCrawl(this.crawl.data.next_skip);
    },

    async cancelCrawl() {
      const reply = await send('DELETE', `/crawl/${this.crawl.id}`);
      if (reply.ok) {
        this.stopCrawl();
        await this.pollCrawl();
        window.Alpine.store('toasts').show('Crawl cancelled');
      } else {
        this.crawl.error = (reply.body && reply.body.error && reply.body.error.message) || `HTTP ${reply.status}`;
      }
    },

    crawlProgress() {
      const data = this.crawl && this.crawl.data;
      if (!data) {
        return 'Starting...';
      }
      const total = data.total === null ? '?' : data.total;
      return `${data.completed ?? 0} of ${total} pages`;
    },
  };
}
