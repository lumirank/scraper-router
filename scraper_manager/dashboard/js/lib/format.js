// Text for numbers, times, and dates; markup reaches these as $fmt.

// Seconds as s, m, h, or d, the 2 largest units
export function duration(seconds) {
  if (seconds === null || seconds === undefined) {
    return '';
  }
  if (seconds < 10) {
    return `${Math.round(seconds * 10) / 10}s`;
  }
  const whole = Math.round(seconds);
  if (whole < 60) {
    return `${whole}s`;
  }
  if (whole < 3600) {
    return `${Math.floor(whole / 60)}m ${whole % 60}s`;
  }
  if (whole < 86400) {
    return `${Math.floor(whole / 3600)}h ${Math.floor((whole % 3600) / 60)}m`;
  }
  return `${Math.floor(whole / 86400)}d ${Math.floor((whole % 86400) / 3600)}h`;
}

// Milliseconds from the API, shown as s, m, h, or d
export function ms(value) {
  if (value === null || value === undefined) {
    return '';
  }
  return duration(value / 1000);
}

// Chart axis and hover text; under 1s shows as a fraction of a second
export function tick(value, isTime) {
  if (!isTime) {
    return value;
  }
  return value < 1000 ? `${Math.round(value) / 1000}s` : ms(value);
}

// 10,000 and up as 10.0K
export function count(value) {
  if (value === null || value === undefined) {
    return '';
  }
  if (value >= 10000) {
    return `${(value / 1000).toFixed(1)}K`;
  }
  return value.toLocaleString();
}

export function number(value) {
  if (value === null || value === undefined) {
    return '';
  }
  return value.toLocaleString();
}

// Bytes as B, KB, MB, or GB
export function bytes(value) {
  const units = ['B', 'KB', 'MB', 'GB'];
  let amount = value;
  let unit = 0;
  while (amount >= 1024 && unit < units.length - 1) {
    amount /= 1024;
    unit += 1;
  }
  return `${Math.round(amount * 10) / 10} ${units[unit]}`;
}

// Date and time in the browser's locale and zone
export function when(value) {
  return value ? new Date(value).toLocaleString() : '';
}

// "just now", "5m ago", "3h ago", "2d ago"; the date past 30 days
export function ago(value, now = Date.now()) {
  const seconds = (now - new Date(value)) / 1000;
  if (seconds < 60) {
    return 'just now';
  }
  if (seconds < 3600) {
    return `${Math.floor(seconds / 60)}m ago`;
  }
  if (seconds < 86400) {
    return `${Math.floor(seconds / 3600)}h ago`;
  }
  const days = Math.floor(seconds / 86400);
  return days <= 30 ? `${days}d ago` : day(value);
}

export function day(value) {
  return value ? new Date(value).toLocaleDateString() : '';
}

export function clock(value) {
  return value ? new Date(value).toLocaleTimeString() : '';
}

// Completed out of every call, queued and running included
export function success(counts) {
  if (!counts || !counts.total) {
    return '';
  }
  return `${Math.round((counts.completed / counts.total) * 1000) / 10}%`;
}

export function successPct(counts) {
  if (!counts || !counts.total) {
    return 0;
  }
  return (counts.completed / counts.total) * 100;
}

// "1 call", "3 calls"
export function plural(amount, word, many = `${word}s`) {
  return `${number(amount)} ${amount === 1 ? word : many}`;
}

// http and https values only; anything else is not a link
export function linkable(value) {
  return typeof value === 'string' && /^https?:\/\//i.test(value.trim());
}

export function json(value) {
  return JSON.stringify(value, null, 2);
}

export const fmt = { duration, ms, tick, count, number, bytes, when, ago, day, clock, success, successPct, plural, linkable, json };
