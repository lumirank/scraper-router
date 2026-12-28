// Settings page: the response cache TTL.

import { api } from '../api.js';

// Units the TTL field takes, largest first
const UNITS = [
  { seconds: 86400, label: 'days' },
  { seconds: 3600, label: 'hours' },
  { seconds: 60, label: 'minutes' },
  { seconds: 1, label: 'seconds' },
];

// The largest unit that shows the seconds as a whole number
function unitOf(seconds) {
  return UNITS.find((unit) => seconds > 0 && seconds % unit.seconds === 0) || UNITS[1];
}

export function settingsPage() {
  return {
    units: UNITS,
    // The reply of GET /admin/cache
    cache: null,
    // TTL field: an amount of a unit, in seconds
    ttl: { amount: '', unit: 3600 },
    busy: false,

    async init() {
      await this.refresh();
      if (this.cache) {
        this.fillTtl();
      }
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
      await this.run(async () => {
        this.cache = await api('GET', '/admin/cache');
      });
    },

    fillTtl() {
      const unit = unitOf(this.cache.ttl_seconds);
      this.ttl = { amount: this.cache.ttl_seconds / unit.seconds, unit: unit.seconds };
    },

    ttlSeconds() {
      return Math.round(Number(this.ttl.amount) * Number(this.ttl.unit));
    },

    // Why the TTL field cannot be saved; empty when it can
    ttlProblem() {
      if (String(this.ttl.amount).trim() === '' || !(this.ttlSeconds() >= 0)) {
        return 'Enter 0 or more.';
      }
      if (this.ttlSeconds() > this.cache.max_ttl_seconds) {
        return `At most ${this.ttlText(this.cache.max_ttl_seconds)}.`;
      }
      return '';
    },

    async saveTtl(seconds) {
      await this.run(async () => {
        this.cache = await api('PATCH', '/admin/cache', { ttl_seconds: seconds });
        this.fillTtl();
        window.Alpine.store('toasts').show(this.cache.ttl_seconds ? 'Cache TTL saved' : 'Cache turned off');
      });
    },

    // "1 hour", "90 minutes"
    ttlText(seconds) {
      if (!seconds) {
        return 'off';
      }
      const unit = unitOf(seconds);
      const amount = seconds / unit.seconds;
      return `${amount} ${amount === 1 ? unit.label.slice(0, -1) : unit.label}`;
    },
  };
}
