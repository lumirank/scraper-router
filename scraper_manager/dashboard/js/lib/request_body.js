// New request page: the fixed choices of each operation, and the form to a request body.
// Values match the API enums in scraper_manager/core/enums.py.

export const OPERATIONS = [
  { op: 'scrape', label: 'Scrape', path: '/scrape', about: 'Read 1 page. Firecrawl or Crawl4AI.' },
  { op: 'map', label: 'Map', path: '/map', about: "List a site's URLs without scraping them. Firecrawl only." },
  { op: 'search', label: 'Search', path: '/search', about: 'Search the web; scrape each result with formats. Firecrawl only.' },
  { op: 'crawl', label: 'Crawl', path: '/crawl', about: 'Crawl a site in the background; this page polls it. Firecrawl only.' },
];

export const ROUTING_KEYS = [
  { value: '', label: 'Auto', about: 'The first available provider in PROVIDER_ORDER.' },
  { value: 'firecrawl', label: 'firecrawl', about: 'Prefer Firecrawl; not available, the next provider.' },
  { value: 'crawl4ai', label: 'crawl4ai', about: 'Prefer Crawl4AI; not available, the next provider.' },
  { value: 'firecrawl:strict', label: 'firecrawl:strict', about: 'Firecrawl only; else an error.' },
  { value: 'crawl4ai:strict', label: 'crawl4ai:strict', about: 'Crawl4AI only; else an error.' },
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
    provider: '',
    url: '',
    query: '',
    formats: ['markdown'],
    searchFormats: [],
    jsonPrompt: '',
    onlyMainContent: true,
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
export const DEFAULT_LIMITS = { scrape: '', map: '', search: '10', crawl: '100' };

// Comma or line separated text to a list; empty gives undefined
function list(text) {
  const items = text.split(/[\n,]/).map((item) => item.trim()).filter(Boolean);
  return items.length ? items : undefined;
}

function number(text) {
  return String(text).trim() === '' ? undefined : Number(text);
}

function pageFields(form) {
  return {
    formats: form.formats,
    json_prompt: form.formats.includes('json') ? form.jsonPrompt.trim() || undefined : undefined,
    only_main_content: form.onlyMainContent,
    include_tags: list(form.includeTags),
    exclude_tags: list(form.excludeTags),
    wait_for_ms: number(form.waitForMs),
    timeout_ms: number(form.timeoutMs),
  };
}

// The request body for an operation; empty fields are left out, so the API defaults apply
export function buildBody(op, form) {
  const common = { provider: form.provider || undefined };
  const bodies = {
    scrape: () => ({ url: form.url.trim(), ...common, ...pageFields(form) }),
    map: () => ({
      url: form.url.trim(),
      ...common,
      search: form.search.trim() || undefined,
      limit: number(form.limit),
      include_subdomains: form.includeSubdomains,
      sitemap: form.mapSitemap,
      timeout_ms: number(form.timeoutMs),
    }),
    search: () => ({
      query: form.query.trim(),
      ...common,
      limit: number(form.limit),
      sources: form.sources,
      time_range: form.timeRange || undefined,
      country: form.country.trim().toUpperCase() || undefined,
      formats: form.searchFormats.length ? form.searchFormats : undefined,
      only_main_content: form.onlyMainContent,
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

// Toggles a value in a list field
export function toggle(items, value) {
  return items.includes(value) ? items.filter((item) => item !== value) : [...items, value];
}
