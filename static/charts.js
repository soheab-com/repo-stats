/* Charts drawn as SVG. Each one can be read with the arrow keys and has a table with the same numbers. */
import { $, announce, compact, dayLabel, el, num, svg } from './dom.js';

/* tooltip */
let dismiss = null; /* clears the highlight that belongs to the open tooltip */
export function hideTip() {
  $('tip').hidden = true;
  dismiss?.();
  dismiss = null;
}
function showTip(x, y, title, rows, clear = null) {
  if (dismiss && dismiss !== clear) dismiss();
  dismiss = clear;
  const tip = $('tip');
  tip.replaceChildren(el('p', { textContent: title }), ...rows.map(([value, name, color]) =>
    el('div', {}, color ? el('i', { style: `background:${color}` }) : null, el('b', { textContent: value }), el('span', { textContent: name }))));
  tip.hidden = false;
  const { width, height } = tip.getBoundingClientRect();
  tip.style.left = Math.max(8, x + 16 + width > innerWidth ? x - width - 16 : x + 16) + 'px';
  tip.style.top = Math.max(8, Math.min(y - height / 2, innerHeight - height - 8)) + 'px';
}
/* A finger always leaves when it lifts, so on touch the tooltip stays until a tap elsewhere or a scroll. */
const leave = e => { if (e.pointerType !== 'touch') hideTip(); };
document.addEventListener('pointerdown', e => { if (!e.target.closest?.('[data-tip]')) hideTip(); }, true);
document.addEventListener('keydown', e => { if (e.key === 'Escape') hideTip(); });
addEventListener('scroll', hideTip, { capture: true, passive: true });

function tipOn(node, title, rows) {
  node.dataset.tip = '';
  node.addEventListener('pointermove', e => showTip(e.clientX, e.clientY, title, rows()));
  node.addEventListener('pointerleave', leave);
}

/* axes */
function ticks(max) {
  if (max <= 4) return Array.from({ length: Math.max(1, max) + 1 }, (_, i) => i);
  const raw = max / 4, p = 10 ** Math.floor(Math.log10(raw));
  const step = Math.max(1, [1, 2, 2.5, 5, 10].map(m => m * p).find(s => s >= raw && Number.isInteger(s)) || Math.ceil(raw));
  return Array.from({ length: Math.ceil(max / step) + 1 }, (_, i) => i * step);
}
function frame(box, height, max, buckets) {
  const W = Math.max(280, box.clientWidth), H = height, marks = ticks(max), top = marks.at(-1);
  const left = Math.max(28, compact(top).length * 8 + 10), right = 8, bottom = 24, up = 10;
  const y = v => H - bottom - (H - bottom - up) * v / top, slot = (W - left - right) / buckets.length, x = i => left + slot * (i + .5);
  const root = svg('svg', { class: 'chart', viewBox: `0 0 ${W} ${H}`, height: H, 'aria-hidden': true });
  for (const m of marks) {
    root.append(svg('line', { x1: left, x2: W - right, y1: y(m), y2: y(m), stroke: m ? 'var(--grid)' : 'var(--axis)' }));
    const t = svg('text', { x: left - 8, y: y(m) + 4, 'text-anchor': 'end' }); t.textContent = compact(m); root.append(t);
  }
  const every = Math.ceil(buckets.length / Math.max(2, Math.floor((W - left) / 74)));
  buckets.forEach((b, i) => {
    if ((buckets.length - 1 - i) % every) return;
    const t = svg('text', { x: Math.min(x(i), W - 24), y: H - 6, 'text-anchor': 'middle' }); t.textContent = dayLabel(b.days[0]); root.append(t);
  });
  return { root, W, H, x, y, slot, left, up, bottom };
}

/* Puts a chart in a box that takes focus: arrow keys walk through it and say each value. */
function readable(root, { count, label, describe, highlight, at, find }) {
  const box = el('div', { className: 'plot', role: 'group', 'aria-roledescription': 'chart', 'aria-label': `${label} Use the left and right arrow keys to read it.`, tabIndex: 0, 'data-tip': '' }, root);
  let index = null;
  const clear = () => { index = null; highlight(null); };
  const go = (i, x, y) => { index = i; highlight(i); const [title, rows] = describe(i); showTip(x, y, title, rows, clear); return [title, rows]; };
  const locate = e => { const i = find(e, root.getBoundingClientRect()); if (i == null) hideTip(); else go(i, e.clientX, e.clientY); };
  box.addEventListener('pointermove', locate);
  box.addEventListener('pointerdown', locate);
  box.addEventListener('pointerleave', leave);
  box.addEventListener('blur', hideTip);
  box.addEventListener('keydown', e => {
    const next = { ArrowLeft: (index ?? count) - 1, ArrowRight: (index ?? count - 2) + 1, Home: 0, End: count - 1 }[e.key];
    if (next == null) return;
    e.preventDefault();
    const i = Math.max(0, Math.min(count - 1, next)), [title, rows] = go(i, ...at(i, root.getBoundingClientRect()));
    announce(`${title}: ${rows.map(([value, name]) => `${value} ${name}`).join(', ')}`);
  });
  return box;
}
const overDays = f => ({
  at: (i, r) => [r.left + f.x(i) * r.width / f.W, r.top + r.height / 3],
  find: count => (e, r) => { const px = (e.clientX - r.left) * f.W / r.width; return px < f.left ? null : Math.max(0, Math.min(count - 1, Math.floor((px - f.left) / f.slot))); },
});

/* buckets: [{ days, name, missing }], series: [{ name, color, values }] */
export function columns(box, { buckets, series, label, unit, height = 280 }) {
  const totals = buckets.map((_, i) => series.reduce((s, x) => s + x.values[i], 0));
  const f = frame(box, height, Math.max(1, ...totals), buckets), over = overDays(f);
  const wash = svg('rect', { y: f.up, height: f.H - f.bottom - f.up, width: f.slot, fill: 'var(--wash)', visibility: 'hidden' });
  f.root.prepend(wash);
  const w = Math.max(1.5, Math.min(24, f.slot * .7));
  buckets.forEach((_, i) => {
    let base = 0;
    const last = series.findLastIndex(x => x.values[i]);
    series.forEach((x, at) => {
      const v = x.values[i];
      if (!v) return;
      const y1 = f.y(base), gap = base ? 2 : 0, h = Math.max(1, y1 - f.y(base + v) - gap);
      base += v;
      const left = f.x(i) - w / 2, y = y1 - gap - h, r = at === last ? Math.min(4, w / 2, h) : 0;
      f.root.append(svg('path', { fill: x.color, d: `M${left} ${y + h}V${y + r}q0 ${-r} ${r} ${-r}H${left + w - r}q${r} 0 ${r} ${r}V${y + h}Z` }));
    });
  });
  box.replaceChildren(readable(f.root, {
    count: buckets.length, label, at: over.at, find: over.find(buckets.length),
    describe: i => {
      if (buckets[i].missing) return [buckets[i].name, [['–', buckets[i].missing]]];
      const rows = series.map(x => [num(x.values[i]), x.name, x.color, x.values[i]]).filter(r => r[3]).sort((a, b) => b[3] - a[3]);
      return [buckets[i].name, rows.length > 1 ? [[num(totals[i]), 'total'], ...rows] : rows.length ? rows : [['0', unit]]];
    },
    highlight: i => { wash.setAttribute('visibility', i == null ? 'hidden' : 'visible'); if (i != null) wash.setAttribute('x', f.x(i) - f.slot / 2); },
  }));
}

export function lines(box, { list, series, label, height = 220 }) {
  const f = frame(box, height, Math.max(1, ...series.flatMap(l => l.values)), list.map(d => ({ days: [d] }))), over = overDays(f);
  const cross = svg('line', { y1: f.up, y2: f.H - f.bottom, stroke: 'var(--axis)', visibility: 'hidden' });
  f.root.append(cross);
  for (const l of [...series].reverse()) f.root.append(
    svg('path', { d: 'M' + l.values.map((v, i) => `${f.x(i)} ${f.y(v)}`).join('L'), fill: 'none', stroke: l.color, 'stroke-width': 2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round' }),
    svg('circle', { cx: f.x(list.length - 1), cy: f.y(l.values.at(-1)), r: 4, fill: l.color, stroke: 'var(--surface)', 'stroke-width': 2 }));
  box.replaceChildren(readable(f.root, {
    count: list.length, label, at: over.at, find: over.find(list.length),
    describe: i => [dayLabel(list[i], { weekday: 'short' }), series.map(l => [num(l.values[i]), l.name, l.color, l.values[i]]).sort((a, b) => b[3] - a[3])],
    highlight: i => { cross.setAttribute('visibility', i == null ? 'hidden' : 'visible'); if (i != null) { cross.setAttribute('x1', f.x(i)); cross.setAttribute('x2', f.x(i)); } },
  }), el('div', { className: 'legend' }, series.map(l => el('span', {}, el('i', { style: `background:${l.color}` }), `${l.name} ${num(l.values.at(-1))}`))));
}

/* One square per day, a column per week. The list has to start on a Monday. */
export function calendar(box, { list, counts, details, label }) {
  const max = Math.max(1, ...counts), level = n => n ? Math.min(4, Math.ceil(4 * Math.sqrt(n / max))) : 0;
  const size = 15, left = 34, weeks = Math.ceil(list.length / 7), W = left + weeks * size, H = 7 * size + 22;
  const root = svg('svg', { viewBox: `0 0 ${W} ${H}`, width: W, height: H, 'aria-hidden': true });
  ['Mon', 'Wed', 'Fri'].forEach((d, i) => { const t = svg('text', { x: 0, y: 20 + (i * 2 + 1) * size - 3 }); t.textContent = d; root.append(t); });
  const place = i => [left + Math.floor(i / 7) * size, 20 + (i % 7) * size];
  let month = '', lastX = -99;
  const cells = list.map((d, i) => {
    const [x, y] = place(i);
    if (d.slice(0, 7) !== month) {
      month = d.slice(0, 7);
      if (x - lastX > 30) { const t = svg('text', { x, y: 11 }); t.textContent = dayLabel(d, { day: undefined }); root.append(t); lastX = x; }
    }
    const cell = svg('rect', { x, y, width: size - 2, height: size - 2, rx: 3, fill: `var(--h${level(counts[i])})` });
    root.append(cell);
    return cell;
  });
  const first = !box.firstChild, at = box.scrollLeft;
  box.replaceChildren(readable(root, {
    count: list.length, label,
    at: (i, r) => [r.left + place(i)[0] + size, r.top + place(i)[1]],
    find: (e, r) => {
      const column = Math.floor((e.clientX - r.left - left) / size), row = Math.floor((e.clientY - r.top - 20) / size), i = column * 7 + row;
      return column < 0 || row < 0 || row > 6 || i >= list.length ? null : i;
    },
    describe: i => [dayLabel(list[i], { weekday: 'short', year: 'numeric' }), counts[i] ? details(i) : [['0', 'commits']]],
    highlight: i => cells.forEach((c, n) => n === i ? c.setAttribute('stroke', 'var(--ink)') : c.removeAttribute('stroke')),
  }));
  box.scrollLeft = first ? box.scrollWidth : at;
}

/* rows: [{ name, value, unit, href, color, more: [value, name] }] */
export function bars(box, rows, empty) {
  if (!rows.length) return box.replaceChildren(el('p', { className: 'empty', textContent: empty }));
  const top = Math.max(1, ...rows.map(r => r.value));
  box.replaceChildren(el('ul', { className: 'bars', role: 'list' }, rows.map(r => {
    const row = el('li', { className: 'bar' }, r.href ? el('a', { href: r.href, textContent: r.name }) : el('span', { textContent: r.name }),
      el('b', {}, num(r.value), el('span', { className: 'sr', textContent: ` ${r.unit}${r.more ? `, ${r.more.join(' ')}` : ''}` })),
      el('div', { 'aria-hidden': 'true' }, el('i', { style: `width:${100 * r.value / top}%;background:${r.color || 'var(--s1)'}` })));
    tipOn(row, r.name, () => [[num(r.value), r.unit], ...(r.more ? [r.more] : [])]);
    return row;
  })));
}

export function spark(values, color = 'var(--s1)') {
  const top = Math.max(1, ...values), step = 100 / values.length;
  return svg('svg', { viewBox: '0 0 100 26', preserveAspectRatio: 'none', 'aria-hidden': true }, ...values.map((v, i) =>
    svg('rect', { x: i * step, width: step * .72, y: 26 - Math.max(1, 25 * v / top), height: Math.max(1, 25 * v / top), fill: v ? color : 'var(--axis)' })));
}

/* head: ['Day', …], rows: [['Mon 1 Jan', 3, …], …]. The first column names the row. */
export function table(box, caption, head, rows) {
  box.replaceChildren(el('div', { className: 'tall', tabIndex: 0, role: 'region', 'aria-label': `${caption} table` }, el('table', {},
    el('caption', { className: 'sr', textContent: caption }),
    el('thead', {}, el('tr', {}, head.map(h => el('th', { scope: 'col', textContent: h })))),
    el('tbody', {}, rows.map(([name, ...cells]) => el('tr', {}, el('th', { scope: 'row', textContent: name }), cells.map(c => el('td', { textContent: typeof c === 'number' ? num(c) : c }))))))));
}
