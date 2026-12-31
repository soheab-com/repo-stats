/* How the site is doing. */
import { appForm } from './app-form.js';
import { logsForm } from './logs-form.js';
import { bars, columns, table } from './charts.js';
import { $, ago, api, compact, dayLabel, days, el, num } from './dom.js';

const size = bytes => bytes < 1048576 ? `${num(Math.round(bytes / 1024))} kB` : `${(bytes / 1048576).toLocaleString('en-US', { maximumFractionDigits: 1 })} MB`;
const since = (people, key, count) => people.filter(p => Date.now() - Date.parse(p[key]) < count * 86400000).length;
let data = null;

function draw() {
  const { people, totals, database } = data;
  const tiles = [
    ['People', num(people.length), `${num(since(people, 'joined', 7))} new this week`],
    ['Active this week', num(since(people, 'seen', 7)), `${num(since(people, 'seen', 30))} in 30 days`],
    ['On the page now', num(data.watching), ''],
    ['Repositories', num(totals.repos + totals.private_repos), `${num(totals.private_repos)} private`],
    ['Saved views', compact(totals.views), totals.first_day ? `since ${dayLabel(totals.first_day, { year: 'numeric' })}` : ''],
    ['Database', size(database.bytes), `PostgreSQL ${database.version.split(' ')[0]}`],
  ];
  $('tiles').replaceChildren(...tiles.map(([label, value, note]) => el('div', { className: 'tile' }, el('dt', { textContent: label }), el('dd', {}, el('strong', { textContent: value }), el('small', { textContent: note })))));
  const list = days(60), values = list.map(d => data.joined[d] || 0);
  if (values.some(Boolean)) columns($('joined'), { buckets: list.map(d => ({ days: [d], name: dayLabel(d, { weekday: 'short' }) })), series: [{ name: 'new people', color: 'var(--s1)', values }], unit: 'new people', height: 200, label: 'New people per day in the last 60 days.' });
  else $('joined').replaceChildren(el('p', { className: 'empty', textContent: 'Nobody new in the last 60 days.' }));
  bars($('followed'), data.repos.slice(0, 15).map(r => ({ name: r.name, href: `https://github.com/${r.name}`, value: r.people, unit: r.people === 1 ? 'person' : 'people', more: [num(r.stars), 'stars'] })), 'Nobody follows a public repository yet.');
  table($('people'), 'People', ['Name', 'Joined', 'Last seen', 'Repositories', 'Last update', 'Problem'], people.map(p => [p.login, ago(Date.parse(p.joined)), ago(Date.parse(p.seen)), p.repos, p.checked ? ago(Date.parse(p.checked)) : 'not yet', p.problem || 'none']));
  table($('totals'), 'Saved numbers', ['What', 'Amount'], [['Days of traffic', totals.traffic_days], ['Views', totals.views], ['Clones', totals.clones], ['Commits', totals.commits], ['Release downloads', totals.downloads]]);
  table($('database'), 'Database', ['Table', 'Rows', 'Size'], [...database.tables].sort((a, b) => b.bytes - a.bytes).map(t => [t.name, t.rows, size(t.bytes)]));
  $('database-sub').textContent = `${size(database.bytes)} in total, ${num(database.connections)} open connections`;
  $('started').textContent = `Server started ${ago(Date.parse(data.started))}`;
}
async function load() {
  try { data = await api('api/admin'); $('error').hidden = true; $('main').hidden = false; draw(); } catch (error) { $('error').hidden = false; $('error').textContent = error.message; }
}
let timer;
addEventListener('resize', () => { clearTimeout(timer); timer = setTimeout(() => data && draw(), 120); });
/* Not while someone is reading a table or chart, because that would take their place away. */
setInterval(() => { if (!document.hidden && !document.activeElement?.closest('main')) load(); }, 60000);
load();
appForm($('app')).catch(error => { $('app').textContent = error.message; });
logsForm($('logs')).catch(error => { $('logs').textContent = error.message; });
