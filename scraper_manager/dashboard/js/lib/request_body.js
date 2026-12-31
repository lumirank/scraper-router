// New request page: the fixed choices of each operation, and the form to a request body.
// Values match the API enums in scraper_manager/core/enums.py.

export const OPERATIONS = [
  { op: 'scrape', label: 'Scrape', path: '/scrape', about: 'Read 1 page. Every provider.' },
  { op: 'map', label: 'Map', path: '/map', about: "List a site's URLs without scraping them. Firecrawl, Crawl4AI, or Tavily." },
  { op: 'search', label: 'Search', path: '/search', about: 'Search the web; scrape each result with formats. Firecrawl, Tavily, Exa, or TinyFish.' },
  { op: 'crawl', label: 'Crawl', path: '/crawl', about: 'Crawl a site in the background; this page polls it. Firecrawl only.' },
];

// Providers a request may list: DEFAULT_PROVIDERS order, then the rest
export const PROVIDERS = [
  { value: 'firecrawl', label: 'firecrawl', about: 'Self-hosted Firecrawl: its workers, then SELF_HOSTED_FIRECRAWL_URL.' },
  { value: 'crawl4ai', label: 'crawl4ai', about: 'Crawl4AI workers; scrape and map.' },
  { value: 'firecrawl_cloud', label: 'firecrawl_cloud', about: 'The Firecrawl API with a pool key; spends credits.' },
  { value: 'tavily_cloud', label: 'tavily_cloud', about: 'The Tavily API with a pool key; scrape, map, and search; spends credits.' },
  { value: 'exa_cloud', label: 'exa_cloud', about: 'The Exa API with a pool key; scrape and search; spends dollars.' },
  { value: 'tinyfish_cloud', label: 'tinyfish_cloud', about: 'The TinyFish API with a pool key; scrape and search; spends dollars past its free allowance.' },
];

export const PAGE_FORMATS = ['markdown', 'html', 'raw_html', 'links', 'screenshot', 'json'];
export const SEARCH_FORMATS = ['markdown', 'html', 'raw_html', 'links', 'screenshot'];
export const SEARCH_SOURCES = ['web', 'news', 'images'];
export const TIME_RANGES = ['', 'hour', 'day', 'week', 'month', 'year'];
export const MAP_SITEMAPS = ['include', 'skip', 'only'];
export const CRAWL_SITEMAPS = ['include', 'skip'];

// Form fields and their start values; limit starts per operation
export function blankForm() {
  return {
    // Providers in the order picked; empty: DEFAULT_PROVIDERS
    providers: [],
    providerFallback: false,
    ignoreCache: false,
    // A saved proxy's id, or an address typed in; the address wins
    proxyId: '',
    proxy: '',
    url: '',
    query: '',
    formats: ['markdown'],
    searchFormats: [],
    jsonPrompt: '',
    onlyMainContent: true,
    screenshotFullPage: false,
    screenshotQuality: '',
    includeTags: '',
    excludeTags: '',
    waitForMs: '',
    timeoutMs: '',
    limit: '',
    search: '',
    mapSitemap: 'include',
    includeSubdomains: true,
    sources: ['web'],
    timeRange: '',
    country: '',
    crawlSitemap: 'include',
    includePaths: '',
    excludePaths: '',
    maxDiscoveryDepth: '',
    crawlEntireDomain: false,
    allowSubdomains: false,
    allowExternalLinks: false,
  };
}

// Default limit per operation, as the API sets it
export const DEFAULT_LIMITS = { scrape: '', map: '10', search: '10', crawl: '100' };

// Comma or line separated text to a list; empty gives undefined
function list(text) {
  const items = text.split(/[\n,]/).map((item) => item.trim()).filter(Boolean);
  return items.length ? items : undefined;
}

function number(text) {
  return String(text).trim() === '' ? undefined : Number(text);
}

// The set screenshot options; undefined without format screenshot or any option
function screenshotOptions(form, formats) {
  const quality = number(form.screenshotQuality);
  if (!formats.includes('screenshot') || (!form.screenshotFullPage && quality === undefined)) return undefined;
  return { full_page: form.screenshotFullPage || undefined, quality };
}

function pageFields(form) {
  return {
    formats: form.formats,
    json_prompt: form.formats.includes('json') ? form.jsonPrompt.trim() || undefined : undefined,
    only_main_content: form.onlyMainContent,
    screenshot_options: screenshotOptions(form, form.formats),
    include_tags: list(form.includeTags),
    exclude_tags: list(form.excludeTags),
    wait_for_ms: number(form.waitForMs),
    timeout_ms: number(form.timeoutMs),
  };
}

// Operations that take a proxy; only crawl4ai workers use it
export const PROXY_OPS = ['scrape', 'map'];

function hasProxy(op, form) {
  return PROXY_OPS.includes(op) && Boolean(form.proxy.trim() || form.proxyId);
}

function proxyFields(form) {
  const proxy = form.proxy.trim() || undefined;
  return { proxy, proxy_id: proxy ? undefined : form.proxyId || undefined };
}

// The request body for an operation; empty fields are left out, so the API defaults apply
export function buildBody(op, form) {
  const common = {
    providers: form.providers.length ? form.providers.join(',') : undefined,
    provider_fallback: form.providerFallback || undefined,
  };
  // A crawl takes no ignore_cache: the cache holds scrape, map, and search replies
  const cached = { ...common, ignore_cache: form.ignoreCache || undefined };
  const bodies = {
    scrape: () => ({ url: form.url.trim(), ...cached, ...proxyFields(form), ...pageFields(form) }),
    map: () => ({
      url: form.url.trim(),
      ...cached,
      ...proxyFields(form),
      search: form.search.trim() || undefined,
      limit: number(form.limit),
      include_subdomains: form.includeSubdomains,
      sitemap: form.mapSitemap,
      timeout_ms: number(form.timeoutMs),
    }),
    search: () => ({
      query: form.query.trim(),
      ...cached,
      limit: number(form.limit),
      sources: form.sources,
      time_range: form.timeRange || undefined,
      country: form.country.trim().toUpperCase() || undefined,
      formats: form.searchFormats.length ? form.searchFormats : undefined,
      only_main_content: form.onlyMainContent,
      screenshot_options: screenshotOptions(form, form.searchFormats),
      timeout_ms: number(form.timeoutMs),
    }),
    crawl: () => ({
      url: form.url.trim(),
      ...common,
      limit: number(form.limit),
      include_paths: list(form.includePaths),
      exclude_paths: list(form.excludePaths),
      max_discovery_depth: number(form.maxDiscoveryDepth),
      sitemap: form.crawlSitemap,
      crawl_entire_domain: form.crawlEntireDomain,
      allow_subdomains: form.allowSubdomains,
      allow_external_links: form.allowExternalLinks,
      ...pageFields(form),
    }),
  };
  // JSON.stringify drops undefined; parse it back for a clean object
  return JSON.parse(JSON.stringify(bodies[op]()));
}

// True for a URL with a port other than 80 and 443; false while the URL is incomplete
function hasPort(url) {
  try {
    return !['', '80', '443'].includes(new URL(url.trim()).port);
  } catch {
    return false;
  }
}

// Whether a provider runs this form; support: its row from GET /admin/providers
export function runsForm(support, op, form) {
  if (!support.operations.includes(op)) {
    return false;
  }
  // Firecrawl takes no proxy per request
  if (support.provider === 'firecrawl' && hasProxy(op, form)) {
    return false;
  }
  if (op === 'map') {
    return support.map_ports || !hasPort(form.url);
  }
  const formats = op === 'search' ? form.searchFormats : form.formats;
  return formats.every((name) => support.formats.includes(name));
}

// Toggles a value in a list field
export function toggle(items, value) {
  return items.includes(value) ? items.filter((item) => item !== value) : [...items, value];
}
