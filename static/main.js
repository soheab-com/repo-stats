/* Decides what to show: the front page, the demo or your own numbers. Keeps those up to date. */
import { clearDashboard, showDashboard } from './dashboard.js';
import { sample } from './demo.js';
import { $, ago, api, el } from './dom.js';
import { setupSettings } from './settings.js';

const PROBLEMS = {
  expired: 'That sign-in took too long or was started in another tab. Try again.',
  cancelled: 'You cancelled the sign-in on GitHub.',
  failed: 'GitHub didn\'t complete the sign-in. Try again in a moment.',
  closed: 'This site isn\'t open to everyone yet.',
  setup: 'Signing in isn\'t set up on this server yet.',
};
let data = null, source = null, live = false, page = null, access = null, visitor = {};

function show(next) {
  page = next;
  $('landing').hidden = page !== 'landing';
  $('demo-note').hidden = page !== 'demo';
  $('open-settings').hidden = page !== 'own';
  $('refresh').hidden = page !== 'own';
  if (page !== 'own') { source?.close(); source = null; data = null; $('error').hidden = $('access-note').hidden = true; }
}
function landing() {
  const problem = PROBLEMS[new URLSearchParams(location.search).get('problem')];
  $('problem').hidden = !problem;
  $('problem').textContent = problem || '';
  if (visitor.admin && !visitor.ready) {
    $('problem').hidden = false;
    $('problem').replaceChildren('Nobody can sign in yet. ', el('a', { href: 'admin#app-title', textContent: 'Fill in the GitHub App' }));
  }
  clearDashboard();
  show('landing');
}
function drawStatus() {
  if (page !== 'own') return;
  $('dot').className = 'dot ' + (live ? 'on' : 'off');
  $('status').textContent = !live ? 'Reconnecting' : data?.checked ? `Live, checked ${ago(Date.parse(data.checked))}` : 'Fetching from GitHub';
  $('error').hidden = !data?.error && (data || live);
  $('error').replaceChildren(...(data?.signed_out ? ['GitHub ended your sign-in, so your numbers have stopped updating. ', el('a', { href: 'auth/sign-in', textContent: 'Sign in again' })] : [data?.error || (data ? '' : 'Can\'t reach the site. It keeps trying, so your numbers appear once you\'re back online.')]));
  $('access-note').hidden = !(access && data?.traffic_checked && data.repos.length && data.repos.every(r => !r.info.traffic));
}
async function load() {
  try {
    const fresh = await api('api/stats');
    if (page === 'demo') return false;
    data = fresh;
    show('own');
    showDashboard(data);
    document.dispatchEvent(new Event('repo-stats-loaded'));
  } catch (error) {
    if (error.status === 401) { landing(); return false; }
    live = false;
  }
  drawStatus();
  return true;
}
function connect() {
  source?.close();
  const mine = source = new EventSource('api/live');
  mine.onopen = () => { live = true; load(); };
  mine.addEventListener('changed', load);
  mine.addEventListener('checked', () => { if (data) data.checked = new Date().toISOString(); drawStatus(); });
  mine.onerror = () => {
    live = false; drawStatus();
    if (mine.readyState === EventSource.CLOSED) setTimeout(async () => { if (mine === source && await load()) connect(); }, 15000);
  };
}
async function route() {
  if (location.hash === '#demo') {
    show('demo');
    clearDashboard();
    return showDashboard(sample());
  }
  page = null;
  if (!await load()) return;
  show('own');
  connect();
  try {
    const mine = await api('api/following');
    access = mine.access_url;
    $('access-link').href = access || '';
  } catch { /* only this link depends on it */ }
  drawStatus();
}

$('refresh').onclick = async () => {
  $('status').textContent = 'Fetching from GitHub';
  try {
    const { started } = await api('api/refresh', { method: 'POST' });
    if (started) return;
    $('status').textContent = 'Already up to date';
  } catch (error) { $('status').textContent = error.message; }
  setTimeout(drawStatus, 2500);
};
setInterval(drawStatus, 20000);
addEventListener('hashchange', route);
setupSettings();
navigator.serviceWorker?.register('sw.js').catch(() => { /* only needed for opening it offline */ });
try { visitor = await api('api/visitor'); } catch { /* the page works without it */ }
$('admin-link').hidden = !visitor.admin;
route();
