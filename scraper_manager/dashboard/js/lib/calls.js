// Text and try lists for 1 call; markup reaches these as $call.

import { ms, duration } from './format.js';
import { label, tone } from './status.js';

const PAYLOAD_GONE = 'Deleted after the retention period';
const NO_BODY = 'No body';

export function isActive(call) {
  return call.status === 'queued' || call.status === 'running';
}

// Status text; the HTTP code once the call ended
export function statusText(call) {
  if (isActive(call) || call.status_code === null) {
    return call.status;
  }
  return `${call.status} ${call.status_code}`;
}

// Where a running call is now
export function stageText(call) {
  if (call.status === 'queued') {
    return 'queued';
  }
  if (call.stage === 'worker') {
    return `worker ${call.worker || ''}`.trim();
  }
  return label('stage', call.stage || '');
}

export function stageTone(call) {
  return tone('stage', call.status === 'queued' ? 'queued' : call.stage);
}

// Who served a finished call; a deleted worker row leaves only the try's name
export function servedText(call) {
  if (call.served_by !== 'worker') {
    return label('served', call.served_by || 'none');
  }
  const last = call.worker_attempts[call.worker_attempts.length - 1];
  return `worker ${call.worker || (last ? last.name : '')}`.trim();
}

export function whereText(call) {
  return isActive(call) ? stageText(call) : servedText(call);
}

// The same for a table row: a worker by its name alone
export function whereShort(call) {
  return whereText(call).replace(/^worker (?=.)/, '');
}

// Time so far while it runs; the logged duration once it ended
export function timeText(call) {
  return isActive(call) ? duration(call.elapsed_seconds) : ms(call.duration_ms);
}

// A null request means cleanup deleted the payload; a null response alone means no body
export function payload(call, value) {
  if (call.request === null) {
    return PAYLOAD_GONE;
  }
  return value === null || value === undefined ? NO_BODY : JSON.stringify(value, null, 2);
}

// Every try in order: workers, the self-hosted Firecrawl, then pool keys
export function tries(call) {
  const list = call.worker_attempts.map((attempt) => workerTry(attempt));
  if (call.self_hosted_error) {
    list.push({
      name: 'Self-hosted Firecrawl',
      badge: call.self_hosted_error.startsWith('Skipped') ? 'skipped' : 'failed',
      tone: call.self_hosted_error.startsWith('Skipped') ? 'neutral' : 'red',
      meta: '',
      error: call.self_hosted_error,
    });
  } else if (call.served_by === 'self_hosted') {
    list.push({ name: 'Self-hosted Firecrawl', badge: 'replied', tone: 'green', meta: 'served this call', error: '' });
  }
  for (const key of call.provider_keys) {
    list.push(keyTry(key, call.provider));
  }
  return list.map((item, index) => ({ ...item, order: index + 1 }));
}

function workerTry(attempt) {
  const times = [`queued ${ms(attempt.queued_ms)}`, `ran ${ms(attempt.run_ms)}`];
  if (attempt.worker_ms !== null) {
    times.push(`worker reported ${ms(attempt.worker_ms)}`);
  }
  return {
    name: `Worker ${attempt.name}`,
    badge: label('workerTry', attempt.outcome),
    tone: tone('workerTry', attempt.outcome),
    meta: times.join(', '),
    error: attempt.error || '',
  };
}

function keyTry(key, provider) {
  const notes = {
    replied: 'served this call',
    rate_limited: 'moved to the next key',
    out_of_credits: 'moved to the next key',
  };
  return {
    name: `${label('provider', provider)}, key ${key.name}`,
    hint: `...${key.key_hint}`,
    badge: label('keyTry', key.outcome),
    tone: tone('keyTry', key.outcome),
    meta: notes[key.outcome] || '',
    error: '',
  };
}

// Try list item tint; a running worker try stays blue
export function tryClass(item) {
  const tints = { green: 'try-green', red: 'try-red', amber: 'try-amber', blue: 'try-blue' };
  return tints[item.tone] || '';
}

// Heading over the reply box: who answered
export function responseTitle(call) {
  if (call.served_by === 'cloud_api') {
    return `Response from the ${label('provider', call.provider)} API`;
  }
  if (call.served_by === 'self_hosted') {
    return 'Response from the self-hosted Firecrawl';
  }
  if (call.served_by === 'cache') {
    return 'Response from the cache';
  }
  if (call.served_by === 'worker') {
    return `Response from ${servedText(call)}`;
  }
  return 'Response';
}

// The call's own page, in a new browser tab
export function openTab(call) {
  window.open(`#/calls/${call.id}`, '_blank', 'noopener');
}

export const calls = {
  openTab,
  isActive,
  statusText,
  stageText,
  stageTone,
  servedText,
  whereText,
  whereShort,
  timeText,
  payload,
  tries,
  tryClass,
  responseTitle,
};
