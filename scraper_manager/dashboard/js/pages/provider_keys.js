// Provider keys page: keys of every cloud provider, an add form, filters, credit checks,
// and key details.

import { api } from '../api.js';
import { keyTools } from '../components/key_tools.js';
import { when } from '../lib/format.js';

const BASE = '/admin/provider-keys/';

export function providerKeysPage() {
  return {
    ...keyTools(BASE),
    keys: [],
    search: '',
    // Provider filter; empty: every provider
    provider: '',
    // Cloud providers that take keys, from the server
    providers: [],
    newKey: { provider: '', name: '', api_key: '', credit_limit: '', limit_period: 'monthly' },
    // Limit form of the open key
    limitForm: { credit_limit: '', limit_period: 'monthly' },
    // The key whose details are open
    rowOpen: null,
    checking: false,
    // Every key, from the last unfiltered list; a filter leaves them as they were
    poolSize: 0,
    poolReady: 0,
    creditsAt: null,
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
      await Promise.all([this.loadProviders(), this.loadKeys(), window.Alpine.store('counts').load()]);
    },

    // The add form starts on the first provider
    async loadProviders() {
      this.providers = await api('GET', '/admin/key-providers');
      if (!this.newKey.provider && this.providers.length) {
        this.newKey.provider = this.providers[0].provider;
      }
    },

    providerOf(name) {
      return this.providers.find((item) => item.provider === name);
    },

    keyExample() {
      return this.providerOf(this.newKey.provider)?.key_example || '';
    },

    filtered() {
      return Boolean(this.search.trim() || this.provider);
    },

    async loadKeys() {
      const seq = ++this.seq;
      const filtered = this.filtered();
      const query = new URLSearchParams();
      if (this.search.trim()) {
        query.set('q', this.search.trim());
      }
      if (this.provider) {
        query.set('provider', this.provider);
      }
      const keys = await api('GET', `/admin/provider-keys?${query}`);
      if (!filtered) {
        this.notePool(keys);
      }
      if (seq === this.seq) {
        this.keys = keys;
      }
    },

    // Pool size, ready keys, and the latest credit check, from a list of every key
    notePool(keys) {
      const times = keys
        .map((key) => key.credits_checked_at)
        .filter(Boolean)
        .sort();
      this.poolSize = keys.length;
      this.poolReady = keys.filter((key) => this.state(key).text === 'ready').length;
      this.creditsAt = times.length ? times[times.length - 1] : null;
    },

    toggleRow(id) {
      this.rowOpen = this.rowOpen === id ? null : id;
      const key = this.keys.find((item) => item.id === id);
      this.limitForm = { credit_limit: key?.credit_limit ?? '', limit_period: key?.limit_period ?? 'monthly' };
    },

    // A limit form as API fields; an empty limit is null: no limit
    limitFields(form) {
      const text = String(form.credit_limit).trim();
      return { credit_limit: text === '' ? null : Number(text), limit_period: form.limit_period };
    },

    async saveLimit(key) {
      try {
        await api('PATCH', BASE + key.id, this.limitFields(this.limitForm));
        window.Alpine.store('toasts').show('Limit saved');
        await this.loadKeys();
      } catch (error) {
        window.Alpine.store('app').fail(error);
      }
    },

    // "Limit (USD)" or "Limit (credits)" for a provider
    limitLabel(name) {
      return this.providerOf(name)?.credit_unit === 'usd' ? 'Limit (USD)' : 'Limit (credits)';
    },

    // The server cannot read this provider's balance; it counts its own calls only
    tracksOnlyHere(name) {
      return this.providerOf(name)?.checks_credits === false;
    },

    async create() {
      try {
        await api('POST', '/admin/provider-keys', { ...this.newKey, ...this.limitFields(this.newKey) });
        this.newKey = { ...this.newKey, name: '', api_key: '', credit_limit: '' };
        window.Alpine.store('toasts').show('Key added');
        await this.refresh();
      } catch (error) {
        window.Alpine.store('app').fail(error);
      }
    },

    async checkCredits() {
      this.checking = true;
      try {
        const seq = ++this.seq;
        const keys = await api('POST', '/admin/provider-keys/check-credits');
        this.notePool(keys);
        // The reply lists every key; a filter reloads to show its matches
        if (this.filtered()) {
          await this.loadKeys();
        } else if (seq === this.seq) {
          this.keys = keys;
        }
        window.Alpine.store('app').clearError();
      } catch (error) {
        window.Alpine.store('app').fail(error);
      } finally {
        this.checking = false;
      }
    },

    // Badge tone and text of a key's pool state; short: the text without its time
    state(key) {
      const now = Date.now();
      if (!key.enabled) {
        return { tone: 'gray', text: 'disabled' };
      }
      if (key.limit_reached) {
        return { tone: 'amber', short: 'limit reached', text: `limit reached: ${this.spentText(key)}` };
      }
      if (key.spent_until && new Date(key.spent_until) > now) {
        return { tone: 'amber', short: 'out of credits', text: `out of credits until ${when(key.spent_until)}` };
      }
      if (key.sleep_until && new Date(key.sleep_until) > now) {
        return { tone: 'amber', short: 'rate limited', text: `rate limited until ${when(key.sleep_until)}` };
      }
      return { tone: 'green', text: 'ready' };
    },

    // Row tint follows the state
    rowClass(key) {
      const tints = { green: 'row-completed', amber: 'row-amber', gray: 'row-queued row-muted' };
      const failed = key.credits_remaining === null && key.credits_error;
      return [failed ? 'row-failed' : tints[this.state(key).tone], this.rowOpen === key.id && 'row-open'];
    },

    panelClass(key) {
      const panels = { green: 'panel-green', amber: 'panel-amber', gray: 'panel' };
      return panels[this.state(key).tone];
    },

    // "$12.40" or "1,234"; dollars keep up to 4 decimals for small costs
    amount(key, value) {
      if (key.credit_unit !== 'usd') {
        return value.toLocaleString();
      }
      return value.toLocaleString('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 4 });
    },

    // "$1.20 of $10.00 this month"; "$1.20 this month, no limit"
    spentText(key) {
      const used = this.amount(key, key.credits_used);
      const period = key.limit_period === 'monthly' ? 'this month' : 'in total';
      if (key.credit_limit === null) {
        return `${used} ${period}, no limit`;
      }
      return `${used} of ${this.amount(key, key.credit_limit)} ${period}`;
    },

    // What the server's own count leaves of the key's limit; null when the provider
    // shows a balance, or without a limit
    limitLeft(key) {
      if (!this.tracksOnlyHere(key.provider) || key.credit_limit === null) {
        return null;
      }
      return Math.max(0, key.credit_limit - key.credits_used);
    },

    // "1,234 of 3,000"; "1,400 (plan 1,000)" when coupon or extra credits top the plan
    creditsText(key) {
      if (key.credits_remaining === null) {
        if (this.tracksOnlyHere(key.provider)) {
          const left = this.limitLeft(key);
          return left === null
            ? `${this.amount(key, key.credits_used)} used`
            : `${this.amount(key, left)} of ${this.amount(key, key.credit_limit)}`;
        }
        return key.credits_error ? 'check failed' : 'not checked';
      }
      const left = this.amount(key, key.credits_remaining);
      if (!key.plan_credits) {
        return left;
      }
      const plan = this.amount(key, key.plan_credits);
      return key.credits_remaining <= key.plan_credits ? `${left} of ${plan}` : `${left} (plan ${plan})`;
    },

    // Plan credits used this period; null when unknown, as extra credits sit in the count left
    creditsUsed(key) {
      if (!key.plan_credits || key.credits_remaining === null) {
        return null;
      }
      return key.credits_remaining <= key.plan_credits ? key.plan_credits - key.credits_remaining : null;
    },

    // Credits left as a % of the plan, or of the limit, for the meter
    creditsPct(key) {
      const left = this.limitLeft(key);
      if (left !== null) {
        return (left / key.credit_limit) * 100;
      }
      if (!key.plan_credits || key.credits_remaining === null) {
        return null;
      }
      return Math.min(100, (key.credits_remaining / key.plan_credits) * 100);
    },

    // Under 10% of the plan or limit left
    creditsLow(key) {
      const pct = this.creditsPct(key);
      return pct !== null && pct < 10;
    },

    // "1 match", "3 matches"
    matchText(count) {
      return `${count} ${count === 1 ? 'match' : 'matches'}`;
    },
  };
}
