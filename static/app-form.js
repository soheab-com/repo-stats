/* The GitHub App's details, on the admin page. The saved secret is never sent back here. */
import { $, announce, api, el } from './dom.js';

export async function appForm(box) {
  const app = await api('api/app');
  if (app.fixed) return box.replaceChildren(el('p', { className: 'small', textContent: `The app “${app.slug}” is in the server's settings file. Change it there.` }));

  const field = (id, label, props, hint) => {
    const input = el('input', { id, required: true, autocomplete: 'off', spellcheck: false, autocapitalize: 'none', ...props, 'aria-describedby': hint ? id + '-hint' : null });
    return [input, el('div', {}, el('label', { htmlFor: id, className: 'label', textContent: label }), input, hint ? el('p', { id: id + '-hint', className: 'small hint', textContent: hint }) : null)];
  };
  const [id, idField] = field('client-id', 'Client ID', { value: app.client_id });
  const [secret, secretField] = field('client-secret', 'Client secret', { type: 'password', autocomplete: 'new-password', required: !app.has_secret }, app.has_secret ? 'Leave this empty to keep the saved one.' : 'GitHub shows it once, right after you generate it.');
  const [slug, slugField] = field('app-slug', 'App page', { value: app.slug ? `github.com/apps/${app.slug}` : '', placeholder: 'github.com/apps/your-app' }, 'Called “Public link” in the app\'s settings on GitHub.');
  const error = el('p', { className: 'error', role: 'alert', hidden: true }), button = el('button', { className: 'button main', textContent: 'Save' });
  const form = el('form', { className: 'form', autocomplete: 'off' }, idField, secretField, slugField, error, el('div', { className: 'row' }, button));

  form.onsubmit = async e => {
    e.preventDefault();
    if (app.client_id && id.value.trim() !== app.client_id && !confirm('Switch to another app? Everyone has to sign in again.')) return;
    error.hidden = true;
    button.disabled = true;
    button.textContent = 'Checking with GitHub';
    try {
      const name = slug.value.trim().replace(/^(https?:\/\/)?(www\.)?github\.com\/(settings\/)?apps\//, '').replace(/\/.*$/, '');
      Object.assign(app, await api('api/app', { method: 'PUT', body: { client_id: id.value.trim(), client_secret: secret.value.trim(), slug: name } }));
      secret.value = '';
      secret.required = false;
      $('client-secret-hint').textContent = 'Leave this empty to keep the saved one.';
      button.textContent = 'Saved';
      announce('Saved');
      setTimeout(() => { button.textContent = 'Save'; }, 2500);
    } catch (problem) {
      error.textContent = problem.message;
      error.hidden = false;
      button.textContent = 'Save';
    }
    button.disabled = false;
  };
  box.replaceChildren(
    el('p', { className: 'sub' }, 'No app yet? ', el('a', { href: app.register_url, target: '_blank', rel: 'noopener', textContent: 'Create one on GitHub' }), ' (new tab, already filled in). Then generate a client secret there.'),
    form);
}
