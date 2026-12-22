// Fetch helpers: JSON in and out, the session cookie; api() throws readable errors, send() returns the raw reply.

// Calls the server; a 401 outside /auth/ signs the dashboard out
export async function api(method, path, body) {
  const options = { method, headers: {} };
  if (body !== undefined) {
    options.headers['content-type'] = 'application/json';
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  if (response.status === 401 && !path.startsWith('/auth/')) {
    window.Alpine.store('app').signedOut();
    throw new Error('Signed out');
  }
  // A proxy or crash can answer with plain text; keep it out of JSON.parse errors
  const text = await response.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (!response.ok) {
    const detail = data && data.detail;
    if (!detail) {
      throw new Error(`HTTP ${response.status}`);
    }
    throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
  }
  return data;
}

// A scraper route call: never throws on an HTTP error; returns the status, body, and time.
// Scraper errors carry `error`, not `detail`, so the page shows the reply as it came.
export async function send(method, path, body) {
  const options = { method, headers: {} };
  if (body !== undefined) {
    options.headers['content-type'] = 'application/json';
    options.body = JSON.stringify(body);
  }
  const started = performance.now();
  const response = await fetch(path, options);
  const text = await response.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  return {
    status: response.status,
    ok: response.ok,
    body: data,
    ms: Math.round(performance.now() - started),
    retryAfter: response.headers.get('Retry-After'),
  };
}

// A static text file, such as a doc page
export async function fetchText(path) {
  const response = await fetch(path);
  if (!response.ok) {
    throw new Error(`HTTP ${response.status}`);
  }
  return response.text();
}

// Path with a q search parameter; blank text adds nothing
export function withSearch(path, text) {
  const query = text.trim();
  return query ? `${path}?q=${encodeURIComponent(query)}` : path;
}
