// Servers page: summary tiles, worker cards, the queue, and calls by server.

import { api } from '../api.js';
import { startPoll } from '../lib/poll.js';

// Call counts scan every call, so they reload every this many polls
const COUNTS_EVERY_POLLS = 4;

export function serversPage() {
  return {
    workers: [],
    jobs: [],
    // The first load finished
    ready: false,
    loading: false,
    // Open row of Calls by server
    rowOpen: null,
    ticks: 0,
    stopPoll: null,
    // The page closed
    left: false,

    async init() {
      await this.refresh();
      // The page may have closed during the first load; then no refresh starts
      if (this.left) {
        return;
      }
      const app = window.Alpine.store('app');
      this.stopPoll = startPoll(() => this.load(++this.ticks % COUNTS_EVERY_POLLS === 0), {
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

    // Refresh button and first load: everything, counts included
    async refresh() {
      this.loading = true;
      try {
        await this.load(true);
        window.Alpine.store('app').clearError();
      } catch (error) {
        window.Alpine.store('app').fail(error);
      } finally {
        this.loading = false;
        this.ready = true;
      }
    },

    async load(withCounts = false) {
      const [workers, jobs] = await Promise.all([
        api('GET', '/admin/workers'),
        api('GET', '/admin/worker-jobs'),
        withCounts ? window.Alpine.store('counts').load() : null,
      ]);
      this.workers = workers;
      this.jobs = jobs;
      // The server window shows the fresh row of its worker
      const app = window.Alpine.store('app');
      if (app.server) {
        app.server = workers.find((worker) => worker.id === app.server.id) || app.server;
      }
    },

    queuedJobs() {
      return this.jobs.filter((job) => job.status === 'queued');
    },

    jobsOn(worker) {
      return this.jobs.filter((job) => job.status === 'running' && job.worker === worker.name);
    },

    // Servers that can take a sent job
    usableWorkers() {
      return this.workers.filter((worker) => ['ready', 'busy', 'cooldown'].includes(worker.status));
    },

    onlineCount() {
      return this.workers.filter((worker) => worker.status !== 'offline').length;
    },

    slotsUsed() {
      return this.workers.reduce((sum, worker) => sum + worker.pending, 0);
    },

    slotsTotal() {
      return this.workers
        .filter((worker) => worker.status !== 'offline')
        .reduce((sum, worker) => sum + worker.concurrency, 0);
    },

    // All servers together, all time
    allCounts() {
      const rows = window.Alpine.store('counts').servers;
      return {
        completed: rows.reduce((sum, row) => sum + row.completed, 0),
        total: rows.reduce((sum, row) => sum + row.total, 0),
      };
    },

    toggleRow(key) {
      this.rowOpen = this.rowOpen === key ? null : key;
    },

    async setWorkerEnabled(worker, box) {
      try {
        await api('PATCH', `/admin/workers/${worker.id}`, { enabled: box.checked });
        window.Alpine.store('toasts').show(box.checked ? `${worker.name} takes jobs` : `${worker.name} gets no new jobs`);
        await this.load();
      } catch (error) {
        box.checked = !box.checked;
        window.Alpine.store('app').fail(error);
      }
    },

    // 404: the job left the queue meanwhile
    async jobAction(job, action) {
      try {
        await api('POST', `/admin/worker-jobs/${job.id}/${action}`);
        window.Alpine.store('toasts').show(action === 'cancel' ? 'Job cancelled' : 'Job sent to the cloud');
      } catch (error) {
        window.Alpine.store('app').fail(error);
      }
      await this.load().catch(() => {});
    },

    // 404: the job left the queue or the server can't take it
    async sendToWorker(job, select) {
      const worker = this.workers.find((item) => item.id === select.value);
      select.value = '';
      if (!worker) {
        return;
      }
      try {
        await api('POST', `/admin/worker-jobs/${job.id}/send-to-worker`, { worker_id: worker.id });
        window.Alpine.store('toasts').show(`Job sent to ${worker.name}`);
      } catch (error) {
        window.Alpine.store('app').fail(error);
      }
      await this.load().catch(() => {});
    },
  };
}
