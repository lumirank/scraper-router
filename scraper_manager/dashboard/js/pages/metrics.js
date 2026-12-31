// Metrics page: running calls, tiles, charts, and calls by status for a time window.

import { api } from '../api.js';
import { callOpener } from '../components/call_opener.js';
import * as chart from '../lib/chart.js';
import { tick } from '../lib/format.js';
import { startPoll } from '../lib/poll.js';

// Stats reload every this many polls; running calls every poll
const STATS_EVERY_POLLS = 4;

// Time windows, in minutes
const RANGES = [
  { minutes: 10, label: '10m' },
  { minutes: 60, label: '1h' },
  { minutes: 1440, label: '24h' },
  { minutes: 10080, label: '7d' },
];

export function metricsPage() {
  return {
    ...callOpener(),
    ranges: RANGES,
    charts: chart.CHARTS,
    outcomeSeries: chart.OUTCOME_SERIES,
    minutes: 60,
    stats: null,
    // Queued and running calls, from their database rows
    activeCalls: [],
    updatedAt: null,
    ready: false,
    loading: false,
    // Hovered chart mark: { chart, index }
    hover: null,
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
      this.stopPoll = startPoll(() => this.load(++this.ticks % STATS_EVERY_POLLS === 0), {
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

    // Running calls on every call; stats too when withStats
    async load(withStats) {
      const [active, stats] = await Promise.all([
        api('GET', '/admin/calls?active=true'),
        withStats ? api('GET', `/admin/stats?minutes=${this.minutes}`) : null,
      ]);
      this.activeCalls = active.calls;
      await this.refreshDetail();
      // Stats asked for before a range change are dropped
      if (stats && stats.minutes === this.minutes) {
        this.stats = stats;
      }
      this.updatedAt = new Date();
    },

    async setRange(minutes) {
      this.minutes = minutes;
      this.hover = null;
      await this.refresh();
    },

    bucketText() {
      const minutes = this.stats.bucket_minutes;
      return minutes < 60 ? `${minutes} min` : `${minutes / 60}h`;
    },

    // An empty time chart shows 0 to 4s, not 0 to 4 ms; calls count in whole steps
    axisOf(chartDef) {
      return chart.seriesAxis(this.stats.series, chartDef.series, chartDef.time ? 4000 : 4, chartDef.time ? 0 : 1);
    },

    segments(bucket, chartDef) {
      return chart.segments(bucket, chartDef.series, this.axisOf(chartDef).max);
    },

    xLabel(bucket, index) {
      return chart.showsLabel(index, this.stats.series.length) ? chart.bucketLabel(bucket, this.minutes) : '';
    },

    isHover(chartId, index) {
      return Boolean(this.hover) && this.hover.chart === chartId && this.hover.index === index;
    },

    // Counts, or times when the chart plots ms
    tipText(chartDef) {
      if (!this.hover || this.hover.chart !== chartDef.id) {
        return chartDef.time ? 'Hover or tap a column for its times.' : 'Hover or tap a column for its counts.';
      }
      const bucket = this.stats.series[this.hover.index];
      if (!bucket) {
        return '';
      }
      const parts = chartDef.series
        .filter((item) => bucket[item.key] > 0)
        .map((item) => `${item.label} ${tick(bucket[item.key], chartDef.time)}`);
      return `${chart.bucketLabel(bucket, this.minutes)}: ${parts.join(', ') || 'no calls'}`;
    },

    servedRows() {
      return chart.SERVED_SERIES.map((item) => ({ ...this.stats.served_by[item.key], key: item.key, label: item.label })).filter(
        (row) => row.passed + row.failed > 0,
      );
    },

    servedTipText() {
      const row = this.hover && this.hover.chart === 'served' ? this.servedRows()[this.hover.index] : null;
      // A refresh can drop the hovered row
      if (!row) {
        return 'Hover or tap a row for its counts.';
      }
      return `${row.label}: ${row.passed} passed, ${row.failed} failed`;
    },

    barParts(row, rows) {
      return chart.barParts(row, chart.barMax(rows));
    },

    workerTipText() {
      if (!this.hover || this.hover.chart !== 'workers') {
        return 'Hover or tap a worker for its failures by kind.';
      }
      const row = this.stats.workers[this.hover.index];
      // A refresh can drop the hovered worker
      if (!row) {
        return 'Hover or tap a worker for its failures by kind.';
      }
      const extra = ['rejected', 'timeout', 'disconnected'].filter((kind) => row[kind]).map((kind) => `${row[kind]} ${kind}`);
      const failed = extra.length ? `${row.failed} failed (${extra.join(', ')})` : `${row.failed} failed`;
      return `${row.name}: ${row.passed} passed, ${failed}`;
    },

    pctOfProcessed(value) {
      return this.stats.processed ? `${Math.round((value / this.stats.processed) * 100)}% of processed` : '';
    },
  };
}
