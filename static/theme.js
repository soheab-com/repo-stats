/* Light or dark. Loaded before the page is drawn, so it never flashes in the wrong one. */
(() => {
  const KEY = 'repo-stats-theme', system = matchMedia('(prefers-color-scheme: dark)');
  const stored = () => { try { return localStorage.getItem(KEY); } catch { return null; } };
  const current = () => ['light', 'dark'].includes(stored()) ? stored() : system.matches ? 'dark' : 'light';
  function apply() {
    const theme = current(), button = document.getElementById('theme');
    document.documentElement.dataset.theme = theme;
    document.querySelector('meta[name=theme-color]').content = theme === 'dark' ? '#0b0b0b' : '#f9f9f9';
    if (button) button.title = button.ariaLabel = `Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`;
  }
  apply();
  system.addEventListener('change', apply);
  addEventListener('storage', apply);
  addEventListener('DOMContentLoaded', () => {
    apply();
    document.getElementById('theme').onclick = () => {
      const next = current() === 'dark' ? 'light' : 'dark';
      try {
        /* Back to what the device uses means following it again. */
        if (next === (system.matches ? 'dark' : 'light')) localStorage.removeItem(KEY); else localStorage.setItem(KEY, next);
      } catch { /* without storage the button can't do anything */ }
      apply();
    };
  });
})();
