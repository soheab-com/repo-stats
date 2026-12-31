const $ = id => document.getElementById(id);
const DAY = 86400000;
const RANGES = [[7, '7 days'], [14, '14 days'], [30, '30 days'], [90, '90 days'], [365, '1 year']];
const METRICS = {
  views: { label: 'Views', title: 'Views per day', traffic: true, get: (r, d) => r.views[d]?.[0] },
  visitors: { label: 'Visitors', title: 'Visitors per day', traffic: true, get: (r, d) => r.views[d]?.[1] },
  clones: { label: 'Clones', title: 'Clones per day', traffic: true, get: (r, d) => r.clones[d]?.[0] },
  stars: { label: 'New stars', title: 'New stars per day', get: (r, d) => r.starDays[d] },
  commits: { label: 'Commits', title: 'Commits per day', get: (r, d) => r.commits[d] },
  downloads: { label: 'Downloads', title: 'Release downloads per day', get: (r, d) => r.downloadDays[d] },
};
const saved = (() => { try { return JSON.parse(localStorage.getItem('repo-stats')) || {}; } catch { return {}; } })();
const state = {
  range: RANGES.some(([n]) => n === saved.range) ? saved.range : 14,
  metric: METRICS[saved.metric] ? saved.metric : 'views',
  hidden: new Set(Array.isArray(saved.hidden) ? saved.hidden : []),
  only: null, table: false, all: false, sort: 'views', down: true,
};
let data = null, live = false, signedOut = false;

/* helpers */
const num = n => n.toLocaleString('en-US');
const compact = n => n >= 10000 ? n.toLocaleString('en-US', { notation: 'compact', maximumFractionDigits: 1 }) : num(n);
const iso = t => new Date(t).toISOString().slice(0, 10);
const dayLabel = (d, extra) => new Date(d + 'T00:00:00Z').toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC', ...extra });
const short = name => name.split('/')[1];
const plural = (n, word) => `${num(n)} ${word}${n === 1 ? '' : 's'}`;
function el(tag, props = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === 'style') node.style.cssText = v;
    else if (k in node) node[k] = v;
    else node.setAttribute(k, v);
  }
  node.append(...kids.filter(k => k != null));
  return node;
}
function svg(tag, attrs = {}, ...kids) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  node.append(...kids);
  return node;
}
function ago(t) {
  const s = Math.max(0, (Date.now() - t) / 1000);
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  if (s < 86400 * 30) return plural(Math.floor(s / 86400), 'day') + ' ago';
  return new Date(t).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
}
function days(n, end = Date.now()) {
  const last = Date.parse(iso(end));
  return Array.from({ length: n }, (_, i) => iso(last - (n - 1 - i) * DAY));
}

/* data */
function prepare(raw) {
  for (const r of raw.repos) {
    r.name = r.info.name;
    r.slot = raw.featured.indexOf(r.name) + 1;
    r.group = r.slot ? r.name : 'other';
    r.color = `var(--s${r.slot || 9})`;
    r.starDays = {};
    for (const p of r.info.starred_by) r.starDays[p.at.slice(0, 10)] = (r.starDays[p.at.slice(0, 10)] || 0) + 1;
    r.total = r.info.releases.reduce((s, x) => s + x.downloads, 0);
    r.downloadDays = {};
    const known = Object.entries(r.downloads);
    known.forEach(([d, n], i) => { if (i) r.downloadDays[d] = Math.max(0, n - known[i - 1][1]); });
  }
  const all = raw.repos;
  raw.trafficStart = all.flatMap(r => Object.keys(r.views)).sort()[0];
  raw.trafficEnd = all.flatMap(r => Object.keys(r.views)).sort().at(-1);
  raw.downloadStart = all.flatMap(r => Object.keys(r.downloads)).sort()[0];
  return raw;
}
const shown = () => data.repos.filter(r => state.only ? r.name === state.only : !state.hidden.has(r.group));
const sum = (repos, metric, list) => list.reduce((s, d) => s + repos.reduce((t, r) => t + (METRICS[metric].get(r, d) || 0), 0), 0);

/* One drawn series per color: each featured repo, and the rest together. */
function series(repos) {
  const groups = new Map();
  for (const r of repos) {
    const key = r.slot ? r.name : 'other';
    if (!groups.has(key)) groups.set(key, { name: r.slot ? short(r.name) : state.only ? short(r.name) : 'Other', slot: r.slot || 9, color: r.color, repos: [] });
    groups.get(key).repos.push(r);
  }
  return [...groups.values()].sort((a, b) => a.slot - b.slot);
}

/* tooltip */
function showTip(x, y, title, rows) {
  const tip = $('tip');
  tip.replaceChildren(el('p', { textContent: title }), ...rows.map(([value, name, color]) =>
    el('div', {}, color ? el('i', { style: `background:${color}` }) : null, el('b', { textContent: value }), el('span', { textContent: name }))));
  tip.hidden = false;
  const { width, height } = tip.getBoundingClientRect();
  tip.style.left = Math.max(8, x + 16 + width > innerWidth ? x - width - 16 : x + 16) + 'px';
  tip.style.top = Math.max(8, Math.min(y - height / 2, innerHeight - height - 8)) + 'px';
}
const hideTip = () => { $('tip').hidden = true; };

/* chart frame shared by columns and lines */
function ticks(max) {
  if (max <= 4) return Array.from({ length: Math.max(1, max) + 1 }, (_, i) => i);
  const raw = max / 4, p = 10 ** Math.floor(Math.log10(raw));
  const step = Math.max(1, [1, 2, 2.5, 5, 10].map(m => m * p).find(s => s >= raw && Number.isInteger(s)) || Math.ceil(raw));
  return Array.from({ length: Math.ceil(max / step) + 1 }, (_, i) => i * step);
}
function frame(box, { height, max, buckets, label }) {
  const W = Math.max(280, box.clientWidth), H = height;
  const marks = ticks(max), top = marks.at(-1);
  const left = Math.max(28, compact(top).length * 8 + 10), right = 8, bottom = 24, up = 10;
  const y = v => H - bottom - (H - bottom - up) * v / top;
  const slot = (W - left - right) / buckets.length;
  const x = i => left + slot * (i + .5);
  const root = svg('svg', { class: 'chart', viewBox: `0 0 ${W} ${H}`, height: H, role: 'img', tabindex: 0, 'aria-label': label });
  for (const m of marks) {
    root.append(svg('line', { x1: left, x2: W - right, y1: y(m), y2: y(m), stroke: m ? 'var(--grid)' : 'var(--axis)' }));
    const t = svg('text', { x: left - 8, y: y(m) + 4, 'text-anchor': 'end' }); t.textContent = compact(m); root.append(t);
  }
  const every = Math.ceil(buckets.length / Math.max(2, Math.floor((W - left) / 74)));
  buckets.forEach((b, i) => {
    if ((buckets.length - 1 - i) % every) return;
    const t = svg('text', { x: Math.min(x(i), W - 24), y: H - 6, 'text-anchor': 'middle' }); t.textContent = dayLabel(b.days[0]); root.append(t);
  });
  return { root, W, H, x, y, slot, left, right, bottom, up };
}
function hover(f, count, describe, highlight) {
  let at = null;
  const go = (i, cx, cy) => { at = i; highlight(i); const [title, rows] = describe(i); showTip(cx, cy, title, rows); };
  const leave = () => { at = null; highlight(null); hideTip(); };
  const locate = e => {
    const r = f.root.getBoundingClientRect(), px = (e.clientX - r.left) * f.W / r.width;
    if (px < f.left) return leave();
    go(Math.max(0, Math.min(count - 1, Math.floor((px - f.left) / f.slot))), e.clientX, e.clientY);
  };
  f.root.addEventListener('pointermove', locate);
  f.root.addEventListener('pointerdown', locate);
  f.root.addEventListener('pointerleave', leave);
  f.root.addEventListener('blur', leave);
  f.root.addEventListener('keydown', e => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (e.key === 'Escape') leave();
    if (!step) return;
    e.preventDefault();
    const i = at == null ? count - 1 : Math.max(0, Math.min(count - 1, at + step)), r = f.root.getBoundingClientRect();
    go(i, r.left + f.x(i) * r.width / f.W, r.top + r.height / 3);
  });
}
function bucketed() {
  const list = days(state.range), size = state.range > 90 ? 7 : 1, out = [];
  for (let end = list.length; end > 0; end -= size) out.unshift({ days: list.slice(Math.max(0, end - size), end) });
  for (const b of out) b.name = b.days.length > 1 ? `${dayLabel(b.days[0])} to ${dayLabel(b.days.at(-1))}` : dayLabel(b.days[0], { weekday: 'short' });
  return out;
}
/* Why a bucket has no number at all, as opposed to zero. */
function missing(metric, bucket) {
  const last = bucket.days.at(-1);
  if (METRICS[metric].traffic) {
    if (!data.trafficStart || last < data.trafficStart) return 'Not saved, too long ago';
    if (bucket.days[0] > data.trafficEnd) return 'Not published by GitHub yet';
  }
  if (metric === 'downloads' && !(last > data.downloadStart)) return 'Before daily tracking started';
  return null;
}

/* sections */
function drawFilters() {
  $('ranges').replaceChildren(...RANGES.map(([n, label]) => el('button', { type: 'button', textContent: label, 'aria-pressed': state.range === n, onclick: () => set({ range: n }) })));
  if (state.only) {
    const r = data.repos.find(x => x.name === state.only);
    $('chips').replaceChildren(
      el('button', { type: 'button', 'aria-pressed': true, onclick: () => set({ only: null }), 'aria-label': `Only ${short(r.name)}, show all again` },
        el('i', { className: 'key', style: `background:${r.color}` }), `Only ${short(r.name)}`, el('span', { textContent: '✕' })));
    return;
  }
  const groups = data.featured.filter(n => data.repos.some(r => r.name === n)).map((n, i) => [n, short(n), data.featured.indexOf(n) + 1]);
  if (data.repos.some(r => !r.slot)) groups.push(['other', 'Other', 9]);
  $('chips').replaceChildren(...groups.map(([key, label, slot]) => el('button', {
    type: 'button', 'aria-pressed': !state.hidden.has(key),
    onclick: () => { const h = new Set(state.hidden); h.has(key) ? h.delete(key) : h.add(key); set({ hidden: h.size === groups.length ? new Set() : h }); },
  }, el('i', { className: 'key', style: `background:var(--s${slot})` }), label)));
}

function drawTiles() {
  const repos = shown(), now = days(state.range), before = days(state.range, Date.now() - state.range * DAY);
  $('tiles').replaceChildren(...Object.entries(METRICS).map(([key, m]) => {
    let value = sum(repos, key, now), note = '', cls = '';
    if (key === 'downloads') {
      value = repos.reduce((s, r) => s + r.total, 0);
      note = `all time, ${num(sum(repos, key, days(2)))} since yesterday`;
      if (Object.values(repos).every(r => Object.keys(r.downloads).length < 2)) note = 'all time';
    } else if (m.traffic && !(data.trafficStart <= before[0])) {
      note = data.trafficStart > now[0] ? `since ${dayLabel(data.trafficStart)}` : '';
    } else if (state.range < 365) {
      const change = value - sum(repos, key, before);
      note = change ? `${change > 0 ? '+' : '−'}${num(Math.abs(change))} vs previous ${state.range} d` : 'same as the period before';
      if (change > 0) cls = 'up';
    }
    if (key === 'stars') note = `${num(repos.reduce((s, r) => s + r.info.stars, 0))} in total` + (cls ? `, ${note.split(' ')[0]}` : '');
    const spark = days(Math.min(state.range, 30)).map(d => sum(repos, key, [d])), top = Math.max(1, ...spark);
    const step = 100 / spark.length;
    const picture = svg('svg', { viewBox: '0 0 100 26', preserveAspectRatio: 'none', 'aria-hidden': true }, ...spark.map((v, i) =>
      svg('rect', { x: i * step, width: step * .72, y: 26 - Math.max(1, 25 * v / top), height: Math.max(1, 25 * v / top), fill: v ? 'var(--s1)' : 'var(--axis)' })));
    return el('button', { type: 'button', 'aria-pressed': state.metric === key, onclick: () => set({ metric: key }) },
      el('span', { textContent: m.label }), el('strong', { textContent: compact(value) }), el('small', { textContent: note, className: cls }), picture);
  }));
}

function drawMain() {
  const m = METRICS[state.metric], buckets = bucketed(), groups = series(shown()), box = $('main-chart');
  $('main-title').textContent = state.range > 90 ? m.title.replace('per day', 'per week') : m.title;
  $('main-sub').textContent = state.metric === 'visitors' ? 'Different people per day and per repository'
    : state.metric === 'clones' ? 'Bots and CI count too'
    : state.metric === 'downloads' ? `Counted daily since ${data.downloadStart ? dayLabel(data.downloadStart) : 'today'}` : state.only ? `Only ${short(state.only)}` : 'By repository';
  $('table-toggle').textContent = state.table ? 'Show chart' : 'Show table';
  $('table-toggle').setAttribute('aria-pressed', state.table);
  const values = buckets.map(b => groups.map(g => sum(g.repos, state.metric, b.days)));
  const totals = values.map(v => v.reduce((a, b) => a + b, 0));
  const used = groups.map((g, gi) => values.some(v => v[gi]));
  if (state.table) {
    const cols = groups.map((g, i) => [g, i]).filter(([, i]) => used[i]);
    const row = (tag, cells) => el('tr', {}, ...cells.map(c => el(tag, { textContent: c })));
    box.replaceChildren(el('div', { className: 'tall', tabIndex: 0 }, el('table', {},
      el('thead', {}, row('th', [state.range > 90 ? 'Week' : 'Day', 'Total', ...cols.map(([g]) => g.name)])),
      el('tbody', {}, ...buckets.map((b, i) => missing(state.metric, b) ? row('td', [b.name, '–', ...cols.map(() => '–')]) : row('td', [b.name, num(totals[i]), ...cols.map(([, c]) => num(values[i][c]))])).reverse()))));
    return;
  }
  if (!totals.some(Boolean)) {
    box.replaceChildren(el('p', { className: 'empty', textContent: state.metric === 'downloads' ? 'GitHub only gives a running total, so daily downloads show up here from the second day of tracking.' : `No ${m.label.toLowerCase()} in this period.` }));
    return;
  }
  const f = frame(box, { height: 280, max: Math.max(...totals), buckets, label: `${m.title}, ${num(totals.reduce((a, b) => a + b, 0))} in total. Use the arrow keys to read each day.` });
  const wash = svg('rect', { y: f.up, height: f.H - f.bottom - f.up, width: f.slot, fill: 'var(--wash)', visibility: 'hidden' });
  f.root.prepend(wash);
  const w = Math.max(1.5, Math.min(24, f.slot * .7));
  buckets.forEach((b, i) => {
    let base = 0;
    const last = values[i].findLastIndex(Boolean);
    values[i].forEach((v, gi) => {
      if (!v) return;
      const y1 = f.y(base), y0 = f.y(base + v), gap = base ? 2 : 0;
      base += v;
      const h = Math.max(1, y1 - y0 - gap), x = f.x(i) - w / 2, y = y1 - gap - h, r = gi === last ? Math.min(4, w / 2, h) : 0;
      f.root.append(svg('path', { fill: groups[gi].color, d: `M${x} ${y + h}V${y + r}q0 ${-r} ${r} ${-r}H${x + w - r}q${r} 0 ${r} ${r}V${y + h}Z` }));
    });
  });
  hover(f, buckets.length, i => {
    const why = missing(state.metric, buckets[i]);
    if (why) return [buckets[i].name, [['–', why]]];
    const rows = groups.map((g, gi) => [num(values[i][gi]), g.name, g.color, values[i][gi]]).filter(r => r[3]).sort((a, b) => b[3] - a[3]);
    return [buckets[i].name, rows.length > 1 ? [[num(totals[i]), 'Total'], ...rows] : rows.length ? rows : [['0', m.label.toLowerCase()]]];
  }, i => { wash.setAttribute('visibility', i == null ? 'hidden' : 'visible'); if (i != null) wash.setAttribute('x', f.x(i) - f.slot / 2); });
  box.replaceChildren(f.root);
}

function drawStars() {
  const box = $('stars-chart'), list = days(state.range), buckets = list.map(d => ({ days: [d] }));
  const lines = series(shown()).filter(g => g.slot < 9 || state.only).map(g => {
    const all = g.repos.flatMap(r => r.info.starred_by.map(p => p.at.slice(0, 10))).sort();
    return { ...g, values: list.map(d => all.filter(a => a <= d).length) };
  }).filter(g => g.values.at(-1));
  if (!lines.length) { box.replaceChildren(el('p', { className: 'empty', textContent: 'No stars yet.' })); return; }
  const f = frame(box, { height: 220, max: Math.max(...lines.flatMap(l => l.values)), buckets, label: 'Total stars per repository. Use the arrow keys to read each day.' });
  const cross = svg('line', { y1: f.up, y2: f.H - f.bottom, stroke: 'var(--axis)', visibility: 'hidden' });
  f.root.append(cross);
  for (const l of [...lines].reverse()) {
    f.root.append(svg('path', { d: 'M' + l.values.map((v, i) => `${f.x(i)} ${f.y(v)}`).join('L'), fill: 'none', stroke: l.color, 'stroke-width': 2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round' }),
      svg('circle', { cx: f.x(list.length - 1), cy: f.y(l.values.at(-1)), r: 4, fill: l.color, stroke: 'var(--surface)', 'stroke-width': 2 }));
  }
  hover(f, list.length, i => [dayLabel(list[i], { weekday: 'short' }), lines.map(l => [num(l.values[i]), l.name, l.color, l.values[i]]).sort((a, b) => b[3] - a[3])],
    i => { cross.setAttribute('visibility', i == null ? 'hidden' : 'visible'); if (i != null) { cross.setAttribute('x1', f.x(i)); cross.setAttribute('x2', f.x(i)); } });
  box.replaceChildren(f.root, el('div', { className: 'legend' }, ...lines.map(l => el('span', {}, el('i', { style: `background:${l.color}` }), `${l.name} ${l.values.at(-1)}`))));
}

function bars(box, rows, empty) {
  if (!rows.length) { box.replaceChildren(el('p', { className: 'empty', textContent: empty })); return; }
  const top = Math.max(1, ...rows.map(r => r.value));
  box.replaceChildren(el('div', { className: 'bars' }, ...rows.map(r => {
    const name = r.href ? el('a', { href: r.href, target: '_blank', rel: 'noreferrer', textContent: r.name }) : el('span', { textContent: r.name });
    const row = el('div', { className: 'bar' }, name, el('b', { textContent: num(r.value) }), el('div', {}, el('i', { style: `width:${100 * r.value / top}%;background:${r.color || 'var(--s1)'}` })));
    row.addEventListener('pointermove', e => showTip(e.clientX, e.clientY, r.name, r.tip));
    row.addEventListener('pointerleave', hideTip);
    return row;
  })));
}
function drawLists() {
  const repos = shown(), from = new Map();
  for (const r of repos) for (const s of r.info.referrers) {
    const at = from.get(s.name) || { name: s.name, value: 0, people: 0 };
    at.value += s.count; at.people += s.uniques; from.set(s.name, at);
  }
  bars($('referrers'), [...from.values()].sort((a, b) => b.value - a.value).slice(0, 8).map(r => ({ ...r, tip: [[num(r.value), 'views'], [num(r.people), 'visitors']] })), 'No referrers in the last 14 days.');
  bars($('paths'), repos.flatMap(r => r.info.paths.map(p => {
    const rest = p.name.split('/').slice(3).join('/');
    return { name: rest ? `${short(r.name)}/${rest}` : short(r.name), href: 'https://github.com' + encodeURI(p.name), value: p.count, color: r.color, tip: [[num(p.count), 'views'], [num(p.uniques), 'visitors']] };
  })).sort((a, b) => b.value - a.value).slice(0, 8), 'No page views in the last 14 days.');
  bars($('releases'), repos.flatMap(r => r.info.releases.map(x => ({ name: `${short(r.name)} ${x.tag}`, href: x.url, value: x.downloads, color: r.color, tip: [[num(x.downloads), 'downloads'], [dayLabel(x.published.slice(0, 10), { year: 'numeric' }), 'released']] })))
    .filter(x => x.value).sort((a, b) => b.value - a.value).slice(0, 8), 'No release files have been downloaded.');
}

function drawCalendar() {
  const repos = shown(), end = Date.parse(iso(Date.now())), weekday = (new Date(end).getUTCDay() + 6) % 7;
  const list = days(52 * 7 + weekday + 1), counts = list.map(d => sum(repos, 'commits', [d]));
  const max = Math.max(1, ...counts), level = n => n ? Math.min(4, Math.ceil(4 * Math.sqrt(n / max))) : 0;
  const size = 15, left = 34, W = left + 53 * size, H = 7 * size + 22;
  const root = svg('svg', { viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: 'img', 'aria-label': `${num(counts.reduce((a, b) => a + b, 0))} commits in the last 12 months` });
  ['Mon', 'Wed', 'Fri'].forEach((d, i) => { const t = svg('text', { x: 0, y: 20 + (i * 2 + 1) * size - 3 }); t.textContent = d; root.append(t); });
  let month = '', lastX = -99;
  list.forEach((d, i) => {
    const x = left + Math.floor(i / 7) * size, y = 20 + (i % 7) * size;
    if (d.slice(0, 7) !== month) { month = d.slice(0, 7); if (x - lastX > 30) { const t = svg('text', { x, y: 11 }); t.textContent = new Date(d).toLocaleDateString('en-GB', { month: 'short', timeZone: 'UTC' }); root.append(t); lastX = x; } }
    const cell = svg('rect', { x, y, width: size - 2, height: size - 2, rx: 3, fill: `var(--h${level(counts[i])})` });
    cell.addEventListener('pointerenter', e => showTip(e.clientX, e.clientY, dayLabel(d, { weekday: 'short', year: 'numeric' }), counts[i]
      ? repos.filter(r => r.commits[d]).sort((a, b) => b.commits[d] - a.commits[d]).slice(0, 6).map(r => [num(r.commits[d]), short(r.name), r.color]) : [['0', 'commits']]));
    cell.addEventListener('pointerleave', hideTip);
    root.append(cell);
  });
  const box = $('calendar'), first = !box.firstChild, at = box.scrollLeft;
  box.replaceChildren(root);
  box.scrollLeft = first ? box.scrollWidth : at;
}

function drawRepos() {
  const list = days(state.range), col = key => r => sum([r], key, list);
  const cols = [['name', 'Repository', r => short(r.name).toLowerCase()], ['stars', 'Stars', r => r.info.stars], ['views', 'Views', col('views')], ['visitors', 'Visitors', col('visitors')],
    ['clones', 'Clones', col('clones')], ['commits', 'Commits', col('commits')], ['downloads', 'Downloads', r => r.total], ['forks', 'Forks', r => r.info.forks],
    ['open', 'Open issues + PRs', r => r.info.issues + r.info.pulls], ['pushed', 'Last push', r => Date.parse(r.info.pushed) || 0]];
  const by = cols.find(c => c[0] === state.sort)[2], all = [...data.repos];
  all.sort((a, b) => (by(a) < by(b) ? -1 : by(a) > by(b) ? 1 : 0) * (state.down ? -1 : 1));
  const repos = state.all ? all : all.filter((r, i) => i < 12 || r.name === state.only);
  $('all-toggle').hidden = all.length <= 12;
  $('all-toggle').textContent = state.all ? 'Show fewer' : `Show all ${all.length}`;
  $('all-toggle').setAttribute('aria-pressed', state.all);
  $('repos').replaceChildren(
    el('thead', {}, el('tr', {}, ...cols.map(([key, label]) => {
      const th = el('th', { scope: 'col' }, el('button', { type: 'button', textContent: label + (state.sort === key ? (state.down ? ' ↓' : ' ↑') : ''), onclick: () => set(state.sort === key ? { down: !state.down } : { sort: key, down: key !== 'name' }) }));
      if (state.sort === key) th.setAttribute('aria-sort', state.down ? 'descending' : 'ascending');
      return th;
    }))),
    el('tbody', {}, ...repos.map(r => el('tr', { className: state.only === r.name ? 'on' : '' }, ...cols.map(([key, , get]) => key === 'name'
      ? el('td', {}, el('button', { type: 'button', title: r.info.description, onclick: () => { set({ only: state.only === r.name ? null : r.name }); scrollTo({ top: 0, behavior: 'smooth' }); } }, el('i', { className: 'key', style: `background:${r.color}` }), short(r.name)), ' ',
        el('a', { href: r.info.url, target: '_blank', rel: 'noreferrer', textContent: '↗', 'aria-label': `${short(r.name)} on GitHub` }))
      : el('td', { textContent: key === 'pushed' ? (r.info.pushed ? ago(get(r)) : '–') : num(get(r)) }))))));
}

function drawLatest() {
  const items = shown().flatMap(r => [
    ...r.info.starred_by.map(p => [p.at, p.login, `https://github.com/${p.login}`, ` starred ${short(r.name)}`]),
    ...r.info.forked_by.map(p => [p.at, p.login, `https://github.com/${p.login}`, ` forked ${short(r.name)}`]),
    ...r.info.releases.map(x => [x.published, `${short(r.name)} ${x.tag}`, x.url, ' released']),
  ]).sort((a, b) => a[0] < b[0] ? 1 : -1).slice(0, 12);
  $('latest').replaceChildren(...(items.length ? items.map(([at, who, href, what]) => el('li', {}, el('span', {}, el('a', { href, target: '_blank', rel: 'noreferrer', textContent: who }), what),
    el('time', { dateTime: at, title: new Date(at).toLocaleString('en-GB'), textContent: ago(Date.parse(at)) }))) : [el('li', { textContent: 'Nothing yet.' })]));
}

function drawStatus() {
  $('dot').className = 'dot ' + (live ? 'on' : 'off');
  $('status').textContent = signedOut ? 'Signed out' : !live ? 'Reconnecting' : data?.checked ? `Live, checked ${ago(data.checked * 1000)}` : 'Fetching from GitHub';
  const problem = signedOut ? 'Your session ended. Reload the page to sign in again.' : data?.error;
  $('error').hidden = !problem;
  $('error').textContent = problem || '';
}
function draw() {
  if (!data?.repos.length) return drawStatus();
  if (state.only && !data.repos.some(r => r.name === state.only)) state.only = null;
  $('main').hidden = false;
  hideTip();
  for (const part of [drawFilters, drawTiles, drawMain, drawStars, drawLists, drawCalendar, drawRepos, drawLatest, drawStatus]) part();
}
/* Redrawing replaces the buttons, so put keyboard focus back where it was. */
function redraw() {
  const focused = document.activeElement, box = focused?.closest('#ranges, #chips, #tiles, #repos');
  const index = box ? [...box.querySelectorAll('button, a')].indexOf(focused) : -1;
  draw();
  if (index >= 0) box.querySelectorAll('button, a')[index]?.focus({ preventScroll: true });
}
function set(change) {
  Object.assign(state, change);
  localStorage.setItem('repo-stats', JSON.stringify({ range: state.range, metric: state.metric, hidden: [...state.hidden] }));
  redraw();
}

/* live updates */
async function load() {
  try {
    const response = await fetch('api/stats', { headers: { Accept: 'application/json' } });
    if (response.status === 403 || response.redirected) { signedOut = true; return drawStatus(); }
    if (!response.ok) throw new Error(response.status);
    data = prepare(await response.json());
    signedOut = false;
    redraw();
  } catch { live = false; drawStatus(); }
}
function connect() {
  const source = new EventSource('api/live');
  source.onopen = () => { live = true; load(); };
  source.onmessage = e => { if (e.data === 'changed') load(); else if (data) { data.checked = Date.now() / 1000; drawStatus(); } };
  source.onerror = () => {
    live = false; drawStatus();
    if (source.readyState === EventSource.CLOSED) { load(); setTimeout(connect, 15000); }
  };
}
$('refresh').onclick = async () => {
  $('status').textContent = 'Fetching from GitHub';
  const answer = await fetch('api/refresh', { method: 'POST', headers: { 'X-Repo-Stats': '1' } }).then(r => r.json()).catch(() => null);
  if (!answer?.started) { $('status').textContent = answer ? 'Already up to date' : 'That didn\'t work'; setTimeout(drawStatus, 2500); }
};
$('table-toggle').onclick = () => set({ table: !state.table });
$('all-toggle').onclick = () => set({ all: !state.all });
let width = innerWidth, timer;
addEventListener('resize', () => { if (innerWidth === width) return; width = innerWidth; clearTimeout(timer); timer = setTimeout(draw, 120); });
setInterval(drawStatus, 20000);
load();
connect();
