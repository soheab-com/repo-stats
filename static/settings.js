/* The settings window: your account and what you follow. */
import { $, announce, api, el, keepFocus, plural } from './dom.js';

let settings = null, mine = null, found = [];

const say = message => { $('settings-error').textContent = message || ''; $('settings-error').hidden = !message; };
async function run(path, options, done) {
  say('');
  try { settings = await api(path, options); if (done) announce(done); } catch (error) { say(error.message); }
  draw();
}

/* account */
function drawAccount() {
  const button = (text, onclick) => el('button', { type: 'button', className: 'button', textContent: text, onclick });
  $('account').replaceChildren(
    el('p', { className: 'sub', textContent: `Signed in as ${settings.login}. Views and clones only work for repositories you gave this app access to.` }),
    el('div', { className: 'row wrap' },
      el('a', { className: 'button', href: settings.access_url, textContent: 'Choose repositories on GitHub' }),
      button('Sign out', () => leave('auth/sign-out', 'POST')),
      button('Delete my account', () => {
        if (confirm('Delete your account and all saved numbers? GitHub only keeps 14 days of traffic, so older days are gone for good.')) leave('api/account', 'DELETE');
      })));
}
async function leave(path, method) {
  try { await api(path, { method }); location.assign('.'); } catch (error) { say(error.message); }
}

/* repositories */
const followed = name => settings.known.find(r => r.name === name);
function follow(name, on) {
  const said = `${on ? 'Following' : 'Stopped following'} ${name}`;
  const byAccount = settings.owners.some(o => name.toLowerCase().startsWith(o.toLowerCase() + '/'));
  if (on && !followed(name)) return run('api/following', { method: 'POST', body: { name } }, said);
  if (!on && settings.repos.includes(name) && !byAccount) return run('api/following?' + new URLSearchParams({ name }), { method: 'DELETE' }, said);
  return run('api/following', { method: 'PATCH', body: { name, shown: on } }, said);
}
function pick(item) {
  const known = followed(item.name), on = known ? known.shown : settings.repos.includes(item.name);
  const facts = [item.stars != null ? plural(item.stars, 'star') : null, item.private || known?.private ? 'private' : null, item.fork ? 'fork' : null, item.archived ? 'archived' : null,
    (known ? known.traffic : item.traffic) ? null : 'no views or clones without access'].filter(Boolean);
  const box = el('input', { type: 'checkbox', role: 'switch', checked: on, 'aria-label': `Follow ${item.name}`, 'data-key': 'on ' + item.name, onchange: () => follow(item.name, box.checked) });
  return el('li', { className: 'pick' },
    on && known ? el('button', { type: 'button', className: 'swatch', 'data-key': 'color ' + item.name, 'aria-pressed': !!known.color, 'aria-label': `Own color for ${item.name}`, title: known.color ? 'Back to gray' : 'Give it a color',
      onclick: () => run('api/following', { method: 'PATCH', body: { name: item.name, colored: !known.color } }) }, el('i', { 'aria-hidden': 'true', style: known.color ? `background:var(--s${known.color});box-shadow:none` : '' })) : null,
    el('div', {}, el('p', { textContent: item.name }), el('p', { textContent: facts.join(', ') })), box);
}
function drawPicker() {
  const text = $('find').value.trim().toLowerCase().replace(/^https?:\/\/(www\.)?github\.com\//, '');
  const match = r => !text || `${r.name} ${r.description || ''}`.toLowerCase().includes(text);
  const own = mine || [], on = settings.known.filter(r => r.shown).map(r => own.find(m => m.name === r.name) || { name: r.name }).filter(match);
  const shown = new Set(on.map(r => r.name)), rest = own.filter(r => !shown.has(r.name) && match(r));
  const others = found.filter(r => !shown.has(r.name) && !own.some(m => m.name === r.name));
  const parts = [], group = (title, list, limit) => {
    if (!list.length) return;
    parts.push(el('h4', { className: 'group', textContent: title }), el('ul', { role: 'list', 'aria-label': title }, list.slice(0, limit).map(pick)));
    if (list.length > limit) parts.push(el('p', { className: 'small', textContent: `${list.length - limit} more. Search to find them.` }));
  };
  group('Following', on, text ? 50 : 100);
  group('Yours', rest, text ? 30 : 8);
  if (text.length > 1) group('Elsewhere on GitHub', others, 15);
  if (!mine) parts.push(el('p', { className: 'small', textContent: 'Loading your other repositories' }));
  else if (!parts.length) parts.push(el('p', { className: 'small', textContent: text ? 'Nothing found.' : 'No repositories found for this account.' }));
  keepFocus('#picker', () => $('picker').replaceChildren(...parts));
}
async function loadMine() {
  try { mine = await api('api/following/candidates'); } catch (error) { mine = []; say(error.message); }
  drawPicker();
}
let typing;
function search() {
  clearTimeout(typing);
  const text = $('find').value.trim();
  if (text.length < 2) found = [];
  drawPicker();
  if (text.length < 2) return;
  typing = setTimeout(async () => {
    const link = text.match(/^(?:https?:\/\/)?(?:www\.)?github\.com\/([\w-]+\/[\w.-]+)/) || text.match(/^([\w-]+\/[\w.-]+)$/);
    try {
      const answer = await api('api/following/search?' + new URLSearchParams({ text: link ? `repo:${link[1].replace(/\.git$/, '')}` : text }));
      if (text !== $('find').value.trim()) return;
      found = answer;
    } catch { found = []; }
    drawPicker();
    announce(plural($('picker').querySelectorAll('li').length, 'result'));
  }, 450);
}

/* whole accounts */
function drawOwners() {
  keepFocus('#owners', () => $('owners').replaceChildren(...settings.owners.map(name => el('li', { className: 'pick' }, el('div', {}, el('p', { textContent: name })),
    el('button', { type: 'button', className: 'plain', textContent: 'Remove', 'aria-label': `Remove ${name}`, onclick: () => run('api/following?' + new URLSearchParams({ name }), { method: 'DELETE' }, `Removed ${name}`) })))));
}

function draw() { if (settings) { drawAccount(); drawPicker(); drawOwners(); } }

export function setupSettings() {
  $('open-settings').onclick = async () => {
    $('settings').showModal();
    await run('api/following');
    if (settings && !mine) loadMine();
  };
  $('close-settings').onclick = () => $('settings').close();
  $('settings').onclick = e => { if (e.target === $('settings')) $('settings').close(); };
  $('settings').onclose = () => say('');
  $('find').oninput = search;
  $('add-owner').onsubmit = async e => {
    e.preventDefault();
    const name = $('owner').value.trim().replace(/\/+$/, '');
    if (!name) return;
    await run('api/following', { method: 'POST', body: { name } }, `Following ${name}`);
    if ($('settings-error').hidden) $('owner').value = '';
  };
  /* The repositories of a new account arrive a moment later. */
  document.addEventListener('repo-stats-loaded', async () => {
    if (!$('settings').open) return;
    try { settings = await api('api/following'); drawPicker(); } catch { /* the next update tries again */ }
  });
}
