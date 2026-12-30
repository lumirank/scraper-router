// 1 colour per value, for every badge, row tint, and details panel.
// Tones name the .tone-* classes in css/components.css.

const TONES = {
  call: { queued: 'gray', running: 'blue', completed: 'green', failed: 'red' },
  type: { scrape: 'scrape', map: 'map', search: 'search', crawl: 'crawl' },
  // Scraper a call runs on
  provider: { firecrawl: 'neutral', crawl4ai: 'neutral', firecrawl_cloud: 'api', tavily_cloud: 'api', exa_cloud: 'api', tinyfish_cloud: 'api' },
  worker: {
    ready: 'green',
    busy: 'blue',
    cooldown: 'amber',
    disabled: 'gray',
    unhealthy: 'red',
    offline: 'gray',
  },
  // Where a running call is now
  stage: { queued: 'gray', worker: 'blue', self_hosted: 'blue', cloud_api: 'api', cache: 'green' },
  served: { worker: 'neutral', self_hosted: 'neutral', cloud_api: 'api', cache: 'green', none: 'red' },
  workerTry: { ok: 'green', rejected: 'red', failed: 'red', timeout: 'red', disconnected: 'red' },
  keyTry: { replied: 'green', rate_limited: 'amber', out_of_credits: 'amber', error: 'red' },
  // Where a worker's proxy change is
  proxy: { pending: 'gray', applying: 'blue', applied: 'green', failed: 'red' },
  check: { ok: 'green', failed: 'red' },
  count: {
    queued: 'gray',
    running: 'blue',
    completed: 'green',
    failed: 'red',
    total: 'neutral',
    succeeded: 'neutral',
  },
};

// Badge text where the API value reads badly
const LABELS = {
  workerTry: { ok: 'replied', rejected: 'refused', timeout: 'timed out' },
  keyTry: { rate_limited: 'rate limited', out_of_credits: 'out of credits' },
  served: { self_hosted: 'self-hosted', cloud_api: 'cloud API', cache: 'cache', none: 'nobody replied' },
  stage: { self_hosted: 'self-hosted', cloud_api: 'cloud API' },
  provider: {
    firecrawl: 'Firecrawl',
    crawl4ai: 'Crawl4AI',
    firecrawl_cloud: 'Firecrawl Cloud',
    tavily_cloud: 'Tavily',
    exa_cloud: 'Exa',
    tinyfish_cloud: 'TinyFish',
  },
};

export function tone(group, value) {
  return (TONES[group] && TONES[group][value]) || 'neutral';
}

export function label(group, value) {
  return (LABELS[group] && LABELS[group][value]) || value;
}

// Row tint by call status; an open row takes the stronger shade
export function callRow(call, isOpen) {
  return [`row-${call.status}`, isOpen && 'row-open'];
}

// Details panel tint by call status
export function callPanel(call) {
  const panels = { queued: 'panel', running: 'panel-blue', completed: 'panel-green', failed: 'panel-red' };
  return panels[call.status] || '';
}

export const status = { tone, label, callRow, callPanel };
