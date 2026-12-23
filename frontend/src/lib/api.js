import { endSession, unsaved, user } from './store';

let csrfToken = null;

async function getCsrfToken() {
  if (csrfToken) return csrfToken;
  csrfToken = (await request('GET', '/api/auth/csrf')).csrf_token;
  return csrfToken;
}

export function clearCsrfToken() {
  csrfToken = null;
}

// FastAPI sends a string for most errors and a list of problems for invalid fields.
function errorMessage(body, fallback) {
  const detail = body?.detail || body?.error || body?.message;
  if (Array.isArray(detail)) return detail.map(d => `${d.loc?.at(-1) ?? 'Request'}: ${d.msg}`).join('. ');
  return detail || fallback;
}

/** Send a request with the session cookie and CSRF token. Throws on any error status. */
export async function send(method, url, { body, headers = {} } = {}) {
  const opts = { method, body, headers: { ...headers }, credentials: 'same-origin' };
  if (method !== 'GET' && url !== '/api/auth/login') {
    opts.headers['X-CSRF-Token'] = await getCsrfToken();
  }
  let res;
  try {
    res = await fetch(url, opts);
  } catch {
    throw new Error('Cannot reach the server. Check your connection and try again.');
  }
  if (!res.ok) {
    if (res.status === 401 || res.status === 403) clearCsrfToken();
    const message = errorMessage(await res.json().catch(() => null), res.statusText || `Error ${res.status}`);
    if (res.status === 401 && user.value) {
      if (unsaved.value) throw new Error('Your session has expired. Sign in from another tab, then save again to keep your changes.');
      endSession('Your session has expired. Sign in again.');
    }
    throw Object.assign(new Error(message), { status: res.status });
  }
  return res;
}

async function request(method, url, options) {
  const text = await (await send(method, url, options)).text();
  return text ? JSON.parse(text) : null;
}

// API helper — handles JSON requests with credentials
export async function api(method, url, body) {
  const result = await request(method, url, {
    body: body && JSON.stringify(body),
    headers: { 'Content-Type': 'application/json' },
  });
  if (url === '/api/auth/login' || url === '/api/auth/logout') clearCsrfToken();
  return result;
}

/** Health answers 503 with details when degraded, so read the body either way. */
export async function fetchHealth() {
  try {
    return await (await fetch('/api/health')).json();
  } catch {
    return { status: 'unreachable', checks: {} };
  }
}
