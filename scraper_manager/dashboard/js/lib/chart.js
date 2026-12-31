// Chart series and the maths behind the Metrics column charts and bars.

export const OUTCOME_SERIES = [
  { key: 'passed', label: 'Passed', color: 'var(--chart-passed)' },
  { key: 'failed', label: 'Failed', color: 'var(--chart-failed)' },
];

export const SERVED_SERIES = [
  { key: 'worker', label: 'Worker', color: 'var(--chart-worker)' },
  { key: 'self_hosted', label: 'Self-hosted', color: 'var(--chart-self-hosted)' },
  { key: 'cloud_api', label: 'Cloud API', color: 'var(--chart-cloud-api)' },
  { key: 'cache', label: 'Cache', color: 'var(--chart-cache)' },
  { key: 'none', label: 'No reply', color: 'var(--chart-none)' },
];

// Queue time, then process time, stacked
export const TIME_SERIES = [
  { key: 'queued_ms_avg', label: 'Queue time', color: 'var(--chart-queue)' },
  { key: 'process_ms_avg', label: 'Process time', color: 'var(--chart-process)' },
];

export const CHARTS = [
  { id: 'outcome', title: 'Calls passed and failed', series: OUTCOME_SERIES, time: false },
  { id: 'served', title: 'Calls by who served them', series: SERVED_SERIES, time: false },
  { id: 'time', title: 'Average queue and process time per call', series: TIME_SERIES, time: true },
];

// Axis top and tick values from 0, on a 1, 2, 5 step of at least minStep;
// emptyMax sets the axis of an empty chart
export function axis(max, emptyMax = 4, minStep = 0) {
  if (max <= 0) {
    return axis(emptyMax);
  }
  const raw = Math.max(max / 4, minStep);
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((multiple) => multiple * power).find((value) => value >= raw);
  const top = Math.ceil(max / step) * step;
  const ticks = [];
  for (let value = 0; value <= top + step / 2; value += step) {
    ticks.push(Math.round(value * 100) / 100);
  }
  return { max: top, ticks };
}

// Axis for the tallest stacked column of the series
export function seriesAxis(buckets, series, emptyMax, minStep) {
  const totals = buckets.map((bucket) => series.reduce((sum, item) => sum + bucket[item.key], 0));
  return axis(Math.max(0, ...totals), emptyMax, minStep);
}

// Stacked parts of 1 column, bottom first, heights in % of the axis
export function segments(bucket, series, max) {
  const shown = series.filter((item) => bucket[item.key] > 0);
  return shown.map((item, index) => ({
    key: item.key,
    color: item.color,
    pct: (bucket[item.key] / max) * 100,
    top: index === shown.length - 1,
  }));
}

// Passed and failed parts of 1 bar, widths in % of the largest total
export function barParts(row, max) {
  return OUTCOME_SERIES.filter((item) => row[item.key] > 0).map((item) => ({
    key: item.key,
    color: item.color,
    pct: max ? (row[item.key] / max) * 100 : 0,
  }));
}

export function barMax(rows) {
  return Math.max(0, ...rows.map((row) => row.passed + row.failed));
}

// Time of day; month and day too past 1 day
export function bucketLabel(bucket, minutes) {
  const date = new Date(bucket.start);
  if (minutes > 1440) {
    return date.toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
  }
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

// x-axis labels on the first, middle, and last bucket
export function showsLabel(index, total) {
  const last = total - 1;
  return index === 0 || index === last || index === Math.floor(last / 2);
}
