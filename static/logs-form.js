/* The Discord webhook for logs, on the admin page. The saved address is never sent back here. */
import { announce, api, el } from './dom.js';

export async function logsForm(box) {
  const input = el('input', { id: 'webhook', type: 'password', required: true, autocomplete: 'new-password', spellcheck: false, placeholder: 'https://discord.com/api/webhooks/…', 'aria-describedby': 'webhook-hint' });
  const state = el('p', { className: 'sub' }), error = el('p', { className: 'error', role: 'alert', hidden: true });
  const save = el('button', { className: 'button main', textContent: 'Save' }), off = el('button', { type: 'button', className: 'button', textContent: 'Turn off' });
  const form = el('form', { className: 'form', autocomplete: 'off' },
    el('div', {}, el('label', { htmlFor: 'webhook', className: 'label', textContent: 'Discord webhook' }), input,
      el('p', { id: 'webhook-hint', className: 'small hint', textContent: 'In Discord: channel settings, Integrations, Webhooks, Copy Webhook URL.' })),
    error, el('div', { className: 'row' }, save, off));
  const draw = logs => {
    state.textContent = logs.on ? 'Logs are on.' : 'Logs are off.';
    off.hidden = !logs.on;
    error.hidden = !logs.problem;
    error.textContent = logs.problem || '';
  };
  const send = async (options, done) => {
    error.hidden = true;
    save.disabled = off.disabled = true;
    try {
      draw(await api('api/admin/logs', options));
      input.value = '';
      announce(done);
    } catch (problem) { error.textContent = problem.message; error.hidden = false; }
    save.disabled = off.disabled = false;
    if (off.hidden && document.activeElement === document.body) input.focus();
  };
  form.onsubmit = e => { e.preventDefault(); send({ method: 'PUT', body: { url: input.value.trim() } }, 'Logs are on'); };
  off.onclick = () => send({ method: 'DELETE' }, 'Logs are off');
  draw(await api('api/admin/logs'));
  box.replaceChildren(state, form);
}
