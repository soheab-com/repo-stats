/* Someone's own numbers, or the made-up ones of the demo. */
import { bars, calendar, columns, hideTip, lines, spark, table } from './charts.js';
import { $, DAY, ago, compact, dayLabel, days, el, iso, keepFocus, num, plural } from './dom.js';

const RANGES = [[7, '7 days'], [14, '14 days'], [30, '30 days'], [90, '90 days'], [365, '1 year']];
const METRICS = {
  views: { label: 'Views', title: 'Views per day', traffic: true, get: (r, d) => r.views[d]?.[0] },
  visitors: { label: 'Visitors', title: 'Visitors per day', traffic: true, get: (r, d) => r.views[d]?.[1] },
  clones: { label: 'Clones', title: 'Clones per day', traffic: true, get: (r, d) => r.clones[d]?.[0] },
  stars: { label: 'New stars', title: 'New stars per day', get: (r, d) => r.starDays[d] },
  commits: { label: 'Commits', title: 'Commits per day', get: (r, d) => r.commits[d] },
  downloads: { label: 'Downloads', title: 'Release downloads per day', get: (r, d) => r.downloadDays[d] },
};
const COLUMNS = [['name', 'Repository'], ['stars', 'Stars'], ['views', 'Views'], ['visitors', 'Visitors'], ['clones', 'Clones'], ['commits', 'Commits'], ['downloads', 'Downloads'], ['forks', 'Forks'], ['open', 'Open issues + PRs'], ['pushed', 'Last push']];
/* On a phone the chart comes first, because the table has to scroll sideways there. */
const VIEWS = {
  chart: ['Chart', 'Pick one for all its numbers. Each small chart has its own scale.'],
  list: ['List', 'Pick one to see only its numbers'],
  table: ['Table', 'Pick one to see only its numbers'],
};
const UNITS = { stars: ['star'], views: ['view'], visitors: ['visitor'], clones: ['clone'], commits: ['commit'], downloads: ['download'], forks: ['fork'], open: ['open issue or PR', 'open issues + PRs'] };

const saved = (() => { try { return JSON.parse(localStorage.getItem('repo-stats')) || {}; } catch { return {}; } })();
const state = {
  range: RANGES.some(([n]) => n === saved.range) ? saved.range : 14,
  metric: METRICS[saved.metric] ? saved.metric : 'views',
  view: Object.hasOwn(VIEWS, saved.view) ? saved.view : null,
  hidden: new Set(Array.isArray(saved.hidden) ? saved.hidden : []),
  tables: new Set(), open: new Set(), only: null, all: false, sort: 'views', down: true,
};
let data = null;

const short = name => name.split('/')[1];
const sum = (repos, metric, list) => list.reduce((s, d) => s + repos.reduce((t, r) => t + (METRICS[metric].get(r, d) || 0), 0), 0);
const shown = () => data.repos.filter(r => state.only ? r.name === state.only : !state.hidden.has(r.group));
const noTraffic = r => !r.info.traffic && !Object.keys(r.views).length;

function prepare(raw) {
  for (const r of raw.repos) {
    r.name = r.info.name;
    r.slot = raw.colors.indexOf(r.name) + 1;
    r.group = r.slot ? r.name : 'other';
    r.color = `var(--s${r.slot || 9})`;
    r.starDays = r.info.star_days || {};
    r.total = r.info.releases.reduce((s, x) => s + x.downloads, 0);
    const known = Object.entries(r.downloads);
    r.downloadDays = Object.fromEntries(known.slice(1).map(([d, n], i) => [d, Math.max(0, n - known[i][1])]));
  }
  const traffic = raw.repos.flatMap(r => Object.keys(r.views)).sort();
  raw.trafficStart = traffic[0];
  raw.trafficEnd = traffic.at(-1);
  raw.downloadStart = raw.repos.flatMap(r => Object.keys(r.downloads)).sort()[0];
  return raw;
}

/* One series per color: each repository that has one, and the rest together. */
function groups(repos) {
  const found = new Map();
  for (const r of repos) {
    if (!found.has(r.group)) found.set(r.group, { name: r.slot || state.only ? short(r.name) : 'Other', slot: r.slot || 9, color: r.color, repos: [] });
    found.get(r.group).repos.push(r);
  }
  return [...found.values()].sort((a, b) => a.slot - b.slot);
}
function buckets() {
  const list = days(state.range), size = state.range > 90 ? 7 : 1, out = [];
  for (let end = list.length; end > 0; end -= size) out.unshift({ days: list.slice(Math.max(0, end - size), end) });
  for (const b of out) {
    b.name = b.days.length > 1 ? `${dayLabel(b.days[0])} to ${dayLabel(b.days.at(-1))}` : dayLabel(b.days[0], { weekday: 'short' });
    b.missing = missing(b);
  }
  return out;
}
/* Why there is no number at all, as opposed to zero. */
function missing(bucket) {
  const last = bucket.days.at(-1);
  if (METRICS[state.metric].traffic) {
    if (!data.trafficStart || last < data.trafficStart) return 'from before the numbers were saved';
    if (bucket.days[0] > data.trafficEnd) return 'not published by GitHub yet';
  }
  return state.metric === 'downloads' && !(last > data.downloadStart) ? 'from before daily tracking started' : null;
}

function drawFilters() {
  $('ranges').replaceChildren(...RANGES.map(([n, label]) => el('button', { type: 'button', textContent: label, 'aria-pressed': state.range === n, onclick: () => set({ range: n }) })));
  const key = color => el('i', { className: 'key', 'aria-hidden': 'true', style: `background:${color}` });
  if (state.only) {
    const r = data.repos.find(x => x.name === state.only);
    $('chips').replaceChildren(el('button', { type: 'button', 'aria-label': `Only ${short(r.name)}. Show all again`, onclick: () => set({ only: null }) }, key(r.color), `Only ${short(r.name)}`, el('span', { 'aria-hidden': 'true', textContent: '✕' })));
    return;
  }
  const list = data.repos.filter(r => r.slot).sort((a, b) => a.slot - b.slot).map(r => [r.name, short(r.name), r.color]);
  if (data.repos.some(r => !r.slot)) list.push(['other', 'Other', 'var(--s9)']);
  $('chips').replaceChildren(...list.map(([group, label, color]) => el('button', {
    type: 'button', 'aria-pressed': !state.hidden.has(group),
    onclick: () => { const h = new Set(state.hidden); h.has(group) ? h.delete(group) : h.add(group); set({ hidden: list.every(([g]) => h.has(g)) ? new Set() : h }); },
  }, key(color), label)));
}

function tile(key, m, repos) {
  const now = days(state.range), before = days(state.range, Date.now() - state.range * DAY);
  if (m.traffic && repos.length && repos.every(noTraffic)) return { value: '–', note: 'needs access' };
  if (key === 'downloads') return { value: compact(repos.reduce((s, r) => s + r.total, 0)), note: 'all time' };
  const value = sum(repos, key, now);
  const comparable = m.traffic ? data.trafficStart <= before[0] : state.range < 365;
  /* GitHub is about a day behind, so leave the same days out of the previous period. */
  const published = m.traffic ? now.filter(d => d <= data.trafficEnd).length : now.length;
  const change = comparable ? value - sum(repos, key, before.slice(0, published)) : 0, signed = `${change > 0 ? '+' : '−'}${num(Math.abs(change))}`;
  let note = change ? `${signed} vs previous ${state.range} d` : '';
  if (m.traffic && !comparable && data.trafficStart > now[0]) note = `since ${dayLabel(data.trafficStart)}`;
  if (key === 'stars') note = `${num(repos.reduce((s, r) => s + r.info.stars, 0))} in total` + (change ? `, ${signed}` : '');
  return { value: compact(value), note, up: change > 0 };
}
function drawTiles() {
  const repos = shown(), recent = days(Math.min(state.range, 30));
  $('tiles').replaceChildren(...Object.entries(METRICS).map(([key, m]) => {
    const { value, note, up } = tile(key, m, repos);
    return el('button', { type: 'button', 'aria-pressed': state.metric === key, onclick: () => set({ metric: key }) },
      el('span', { textContent: m.label }), el('strong', { textContent: value }), el('small', { textContent: note, className: up ? 'up' : '' }), spark(recent.map(d => sum(repos, key, [d]))));
  }));
}

/* Draws the chart or its table, whichever was picked. */
function chartOrTable(id, hasData, chart, asTable) {
  const toggle = document.querySelector(`[data-table="${id}"]`), on = state.tables.has(id);
  toggle.hidden = !hasData;
  toggle.textContent = on ? 'Show chart' : 'Show table';
  (on && hasData ? asTable : chart)();
}

function drawMain() {
  const m = METRICS[state.metric], list = buckets(), weekly = state.range > 90, box = $('main-chart'), title = weekly ? m.title.replace('per day', 'per week') : m.title;
  $('main-title').textContent = title;
  $('main-sub').textContent = state.metric === 'visitors' ? 'Different people per day and per repository' : state.metric === 'clones' ? 'Bots and CI count too'
    : state.metric === 'downloads' ? `Counted daily since ${data.downloadStart ? dayLabel(data.downloadStart) : 'today'}` : state.only ? `Only ${short(state.only)}` : 'By repository';
  const series = groups(shown()).map(g => ({ ...g, values: list.map(b => sum(g.repos, state.metric, b.days)) })).filter(g => g.values.some(Boolean));
  const total = series.reduce((s, g) => s + g.values.reduce((a, b) => a + b, 0), 0);
  if (!total) {
    $('main-chart').replaceChildren(el('p', { className: 'empty', textContent: state.metric === 'downloads' ? 'GitHub only gives a running total, so daily downloads show up here from the second day of tracking.' : `No ${m.label.toLowerCase()} in this period.` }));
  }
  chartOrTable('main', total > 0,
    () => total && columns(box, { buckets: list, series, unit: m.label.toLowerCase(), label: `${title}, ${num(total)} in total.` }),
    () => table(box, title, [weekly ? 'Week' : 'Day', 'Total', ...series.map(g => g.name)], list.map((b, i) => b.missing ? [b.name, '–', ...series.map(() => '–')] : [b.name, series.reduce((s, g) => s + g.values[i], 0), ...series.map(g => g.values[i])]).reverse()));
}

function drawStars() {
  const list = days(state.range), box = $('stars-chart');
  const series = groups(shown()).filter(g => g.slot < 9 || state.only).map(g => {
    /* Count back from today's total, because the oldest stars of a big repository aren't loaded. */
    let total = g.repos.reduce((s, r) => s + r.info.stars, 0);
    const values = list.map(() => 0);
    for (let i = list.length - 1; i >= 0; i--) { values[i] = Math.max(0, total); total -= sum(g.repos, 'stars', [list[i]]); }
    return { ...g, values };
  }).filter(g => g.values.at(-1));
  if (!series.length) box.replaceChildren(el('p', { className: 'empty', textContent: 'No stars yet.' }));
  chartOrTable('stars', series.length > 0, () => series.length && lines(box, { list, series, label: 'Total stars per repository.' }),
    () => table(box, 'Total stars', ['Day', ...series.map(g => g.name)], list.map((d, i) => [dayLabel(d, { weekday: 'short' }), ...series.map(g => g.values[i])]).reverse()));
}

function drawLists() {
  const repos = shown(), from = new Map();
  for (const s of repos.flatMap(r => r.info.referrers)) {
    const at = from.get(s.name) || { name: s.name, value: 0, people: 0 };
    at.value += s.count; at.people += s.uniques; from.set(s.name, at);
  }
  const top = rows => rows.filter(r => r.value).sort((a, b) => b.value - a.value).slice(0, 8);
  bars($('referrers'), top([...from.values()]).map(r => ({ ...r, unit: 'views', more: [num(r.people), 'visitors'] })), 'No referrers in the last 14 days.');
  bars($('paths'), top(repos.flatMap(r => r.info.paths.map(p => {
    const rest = p.name.split('/').slice(3).join('/');
    return { name: rest ? `${short(r.name)}/${rest}` : short(r.name), href: 'https://github.com' + encodeURI(p.name), value: p.count, unit: 'views', color: r.color, more: [num(p.uniques), 'visitors'] };
  }))), 'No page views in the last 14 days.');
  bars($('releases'), top(repos.flatMap(r => r.info.releases.map(x => ({ name: `${short(r.name)} ${x.tag}`, href: x.url, value: x.downloads, unit: 'downloads', color: r.color, more: ['released', dayLabel(x.published.slice(0, 10), { year: 'numeric' })] })))), 'No release files have been downloaded.');
}

function drawCalendar() {
  const repos = shown(), weekday = (new Date(iso(Date.now())).getUTCDay() + 6) % 7, list = days(52 * 7 + weekday + 1);
  const counts = list.map(d => sum(repos, 'commits', [d])), box = $('calendar'), total = counts.reduce((a, b) => a + b, 0);
  chartOrTable('calendar', total > 0, () => calendar(box, {
    list, counts, label: `Commit calendar, ${plural(total, 'commit')} in the last 12 months.`,
    details: i => repos.filter(r => r.commits[list[i]]).sort((a, b) => b.commits[list[i]] - a.commits[list[i]]).slice(0, 6).map(r => [num(r.commits[list[i]]), short(r.name), r.color]),
  }), () => table(box, 'Days with commits', ['Day', 'Commits'], list.map((d, i) => [dayLabel(d, { weekday: 'short', year: 'numeric' }), counts[i]]).filter(r => r[1]).reverse()));
}

function pick(r) {
  set({ only: state.only === r.name ? null : r.name });
  scrollTo({ top: 0, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
}
const sortBy = key => set({ sort: key, down: key !== 'name' });

const shownAs = (k, v) => k === 'pushed' ? (v.pushed ? ago(v.pushed) : '–') : v[k] < 0 ? '–' : num(v[k]);
const sortedBy = () => state.sort === 'name' ? 'views' : state.sort;

/* Each repository is a row in a chart, and opens to show the rest. */
function drawRanking(rows, all, list) {
  const key = sortedBy(), metric = METRICS[key], top = Math.max(1, ...all.map(([, v]) => v[key]));
  const size = Math.ceil(list.length / 30), bins = [];
  for (let end = list.length; end > 0; end -= size) bins.unshift(list.slice(Math.max(0, end - size), end));
  $('ranking').replaceChildren(...rows.map(([r, v], i) => {
    const open = state.open.has(r.name), only = state.only === r.name;
    return el('li', { className: only ? 'on' : '' },
      el('button', { type: 'button', className: 'rank', 'data-key': r.name, 'aria-expanded': String(open), 'aria-controls': `numbers-${i}`, onclick: () => { open ? state.open.delete(r.name) : state.open.add(r.name); redraw(); } },
        el('i', { className: 'key', 'aria-hidden': 'true', style: `background:${r.color}` }), el('span', { className: 'name', textContent: short(r.name) }),
        metric && v[key] > 0 ? spark(bins.map(b => sum([r], key, b)), r.color) : null,
        el('strong', {}, shownAs(key, v), el('span', { className: 'sr', textContent: ` ${COLUMNS.find(([k]) => k === key)[1]}` })),
        key === 'pushed' ? null : el('span', { className: 'track', 'aria-hidden': 'true' }, v[key] > 0 ? el('i', { style: `width:${100 * v[key] / top}%;background:${r.color}` }) : null)),
      el('div', { id: `numbers-${i}`, hidden: !open }, ...(open ? [
        r.info.description ? el('p', { className: 'small', textContent: r.info.description }) : null,
        el('dl', {}, COLUMNS.slice(1).map(([k, label]) => el('div', {}, el('dt', { textContent: label }), el('dd', { textContent: shownAs(k, v) })))),
        el('div', { className: 'row' }, el('button', { type: 'button', className: 'button', 'data-key': `only ${r.name}`, textContent: only ? 'Show all repositories' : 'Show only this one', onclick: () => pick(r) }), el('a', { className: 'button', 'data-key': `link ${r.name}`, href: r.info.url, textContent: 'Open on GitHub' })),
      ].filter(Boolean) : [])));
  }));
}

/* The sorted number next to the name, and the others that aren't zero below it. */
function drawList(rows) {
  const lead = sortedBy();
  const words = (k, v) => k === 'pushed' ? `pushed ${shownAs(k, v)}` : `${shownAs(k, v)} ${v[k] === 1 ? UNITS[k][0] : UNITS[k][1] || UNITS[k][0] + 's'}`;
  $('list').replaceChildren(...rows.map(([r, v]) => el('li', { className: state.only === r.name ? 'on' : '' },
    el('div', { className: 'head' },
      el('button', { type: 'button', 'data-key': r.name, 'aria-pressed': state.only === r.name, onclick: () => pick(r) }, el('i', { className: 'key', 'aria-hidden': 'true', style: `background:${r.color}` }), short(r.name)),
      el('a', { className: 'out', 'data-key': `link ${r.name}`, href: r.info.url, 'aria-label': `${short(r.name)} on GitHub` }, el('span', { 'aria-hidden': 'true', textContent: '↗' })),
      el('strong', { textContent: words(lead, v) })),
    el('p', {}, COLUMNS.slice(1).filter(([k]) => k !== lead && v[k] > 0).map(([k]) => el('span', { textContent: words(k, v) + ' ' }))))));
}

function drawTable(rows) {
  $('repos').replaceChildren(
    el('caption', { className: 'sr', textContent: `Your repositories over the last ${state.range} days` }),
    el('thead', {}, el('tr', {}, COLUMNS.map(([key, label]) => el('th', { scope: 'col', 'aria-sort': state.sort === key ? (state.down ? 'descending' : 'ascending') : null },
      el('button', { type: 'button', onclick: () => state.sort === key ? set({ down: !state.down }) : sortBy(key) }, label, state.sort === key ? el('span', { 'aria-hidden': 'true', textContent: state.down ? ' ↓' : ' ↑' }) : null))))),
    el('tbody', {}, rows.map(([r, v]) => el('tr', { className: state.only === r.name ? 'on' : '' }, COLUMNS.map(([key]) => key === 'name'
      ? el('th', { scope: 'row' }, el('button', { type: 'button', title: r.info.description, 'aria-pressed': state.only === r.name, onclick: () => pick(r) }, el('i', { className: 'key', 'aria-hidden': 'true', style: `background:${r.color}` }), el('span', { textContent: short(r.name) })),
        el('a', { className: 'out', href: r.info.url, 'aria-label': `${short(r.name)} on GitHub` }, el('span', { 'aria-hidden': 'true', textContent: '↗' })))
      : el('td', { textContent: key === 'pushed' ? (v.pushed ? ago(v.pushed) : '–') : v[key] < 0 ? '–' : num(v[key]) }))))));
}

function drawRepos() {
  const list = days(state.range);
  const values = r => ({
    name: short(r.name).toLowerCase(), stars: r.info.stars, forks: r.info.forks, downloads: r.total, open: r.info.issues + r.info.pulls, pushed: Date.parse(r.info.pushed) || 0,
    ...Object.fromEntries(['views', 'visitors', 'clones', 'commits'].map(k => [k, METRICS[k].traffic && noTraffic(r) ? -1 : sum([r], k, list)])),
  });
  const all = data.repos.map(r => [r, values(r)]).sort(([, a], [, b]) => (a[state.sort] < b[state.sort] ? -1 : a[state.sort] > b[state.sort] ? 1 : 0) * (state.down ? -1 : 1));
  const rows = state.all ? all : all.filter(([r], i) => i < 12 || r.name === state.only);
  $('all-toggle').hidden = all.length <= 12;
  $('all-toggle').textContent = state.all ? 'Show fewer' : `Show all ${all.length}`;
  const view = state.view || (innerWidth <= 720 ? 'chart' : 'table');
  $('repos-sub').textContent = VIEWS[view][1];
  $('views').replaceChildren(...Object.entries(VIEWS).map(([id, [label]]) => el('button', { type: 'button', textContent: label, 'aria-pressed': id === view, onclick: () => set({ view: id }) })));
  /* The table sorts from its own headers. */
  $('sorting').hidden = view === 'table';
  $('sort').value = state.sort;
  $('sort-way').textContent = state.down ? '↓' : '↑';
  $('sort-way').setAttribute('aria-label', state.down ? 'Descending. Switch to ascending' : 'Ascending. Switch to descending');
  for (const [id, box] of [['chart', $('ranking')], ['list', $('list')], ['table', $('repos-scroll')]]) box.hidden = id !== view;
  if (view === 'chart') drawRanking(rows, all, list);
  else if (view === 'list') drawList(rows);
  else drawTable(rows);
}

function drawLatest() {
  const items = shown().flatMap(r => [
    ...r.info.starred_by.map(p => [p.at, p.login, `https://github.com/${p.login}`, ` starred ${short(r.name)}`]),
    ...r.info.forked_by.map(p => [p.at, p.login, `https://github.com/${p.login}`, ` forked ${short(r.name)}`]),
    ...r.info.releases.map(x => [x.published, `${short(r.name)} ${x.tag}`, x.url, ' released']),
  ]).sort((a, b) => a[0] < b[0] ? 1 : -1).slice(0, 12);
  $('latest').replaceChildren(...(items.length ? items.map(([at, who, href, what]) => el('li', {}, el('span', {}, el('a', { href, textContent: who }), what), el('time', { dateTime: at, textContent: ago(Date.parse(at)) }))) : [el('li', { textContent: 'Nothing yet.' })]));
}

function draw() {
  $('main').hidden = !data.repos.length;
  $('empty').hidden = !!data.repos.length;
  $('empty-text').textContent = data.configured ? 'Your repositories show up here in a moment.' : 'Open Settings to pick the repositories you want to follow.';
  if (!data.repos.length) return;
  if (state.only && !data.repos.some(r => r.name === state.only)) state.only = null;
  hideTip();
  for (const part of [drawFilters, drawTiles, drawMain, drawStars, drawLists, drawCalendar, drawRepos, drawLatest]) part();
}
const redraw = () => keepFocus('#ranges, #chips, #tiles, #views, #repos, #ranking, #list', draw);
function set(change) {
  Object.assign(state, change);
  localStorage.setItem('repo-stats', JSON.stringify({ range: state.range, metric: state.metric, view: state.view, hidden: [...state.hidden] }));
  redraw();
}

for (const toggle of document.querySelectorAll('[data-table]')) toggle.onclick = () => {
  const id = toggle.dataset.table;
  state.tables.has(id) ? state.tables.delete(id) : state.tables.add(id);
  draw();
};
$('sort').append(...COLUMNS.map(([value, textContent]) => el('option', { value, textContent })));
$('sort').onchange = () => sortBy($('sort').value);
$('sort-way').onclick = () => set({ down: !state.down });
$('all-toggle').onclick = () => set({ all: !state.all });
let width = innerWidth, timer;
addEventListener('resize', () => { if (innerWidth === width) return; width = innerWidth; clearTimeout(timer); timer = setTimeout(() => data && draw(), 120); });

export function showDashboard(raw) { data = prepare(raw); redraw(); }
export function clearDashboard() { data = null; state.only = null; $('main').hidden = $('empty').hidden = true; }
