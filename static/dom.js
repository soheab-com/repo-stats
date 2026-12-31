/* Small helpers shared by every page. */
export const $ = id => document.getElementById(id);
export const DAY = 86400000;

export function el(tag, props = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v == null) continue;
    if (k === 'style') node.style.cssText = v;
    else if (k in node && k !== 'role') node[k] = v;
    else node.setAttribute(k, v);
  }
  node.append(...kids.flat().filter(k => k != null));
  return node;
}
export function svg(tag, attrs = {}, ...kids) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  node.append(...kids);
  return node;
}

export const num = n => n.toLocaleString('en-US');
export const compact = n => n >= 10000 ? n.toLocaleString('en-US', { notation: 'compact', maximumFractionDigits: 1 }) : num(n);
export const plural = (n, word, words = word + 's') => `${num(n)} ${n === 1 ? word : words}`;
export const iso = t => new Date(t).toISOString().slice(0, 10);
export const dayLabel = (day, extra) => new Date(day + 'T00:00:00Z').toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC', ...extra });
export function days(count, end = Date.now()) {
  const last = Date.parse(iso(end));
  return Array.from({ length: count }, (_, i) => iso(last - (count - 1 - i) * DAY));
}
export function ago(t) {
  const s = Math.max(0, (Date.now() - t) / 1000);
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  if (s < 86400 * 30) return plural(Math.floor(s / 86400), 'day') + ' ago';
  return new Date(t).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
}

/* For screen readers: said once, never shown. */
export function announce(text) { $('announcer').textContent = text; }

export async function api(path, { method = 'GET', body } = {}) {
  const csrf = document.cookie.match(/(?:^|; )repo_stats_csrf=([^;]+)/)?.[1];
  const response = await fetch(path, {
    method,
    headers: { Accept: 'application/json', ...(csrf && method !== 'GET' && { 'X-CSRFToken': csrf }), ...(body && { 'Content-Type': 'application/json' }) },
    body: body && JSON.stringify(body),
  });
  if (response.status === 204) return null;
  const answer = await response.json().catch(() => null);
  if (!response.ok || answer === null) {
    const error = new Error(answer?.detail || 'That didn\'t work. Try again in a moment.');
    error.status = response.status;
    throw error;
  }
  return answer;
}

/* Rebuilding a list replaces its buttons, so give focus back to the one in the same spot. */
export function keepFocus(selector, rebuild) {
  const focused = document.activeElement, box = focused?.closest(selector);
  const all = () => [...box.querySelectorAll('button, a, input, [tabindex="0"]')];
  const key = focused?.dataset?.key, index = box ? all().indexOf(focused) : -1;
  rebuild();
  if (index < 0) return;
  const target = key ? all().find(node => node.dataset.key === key) : all()[index];
  target?.focus({ preventScroll: true });
}
