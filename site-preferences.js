/* YourHot100 site-wide preferences. Presentation only; chart logic is never changed. */
(function () {
  const KEY = 'yourhot100.preferences.v1';
  const defaults = {
    theme: 'dark', accent: 'purple', density: 'comfortable',
    fontSize: 'default', motion: true, artwork: true, numberFormat: 'full'
  };
  const palettes = {
    purple: ['#b9a5ff','#e8a6dc'], blue: ['#7db8ff','#8ee4ef'],
    pink: ['#ff91c8','#f4a6a6'], green: ['#83d6a4','#b5e8a0'],
    gold: ['#e9c878','#f2b88d']
  };
  function read() {
    try { return { ...defaults, ...JSON.parse(localStorage.getItem(KEY) || '{}') }; }
    catch (_) { return { ...defaults }; }
  }
  function apply() {
    const p = read(), root = document.documentElement, colors = palettes[p.accent] || palettes.purple;
    const resolvedTheme = p.theme === 'system' ? ((window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches) ? 'light' : 'dark') : p.theme;\n    root.dataset.yhTheme = resolvedTheme;
    root.dataset.yhDensity = p.density;
    root.dataset.yhFontSize = p.fontSize;
    root.style.setProperty('--yh-accent', colors[0]);
    root.style.setProperty('--yh-accent-2', colors[1]);
    root.style.setProperty('--accent', colors[0]);
    root.style.setProperty('--purple', colors[0]);
    root.style.setProperty('--gold', colors[0]);
    root.style.setProperty('--yh-bg', p.theme === 'light' ? '#f4f4f8' : '#09090f');
    root.style.setProperty('--yh-panel', p.theme === 'light' ? '#ffffff' : '#11111b');
    root.style.setProperty('--yh-panel-raised', p.theme === 'light' ? '#eeeeF4' : '#171725');
    root.style.setProperty('--yh-border', p.theme === 'light' ? '#d9d9e3' : '#29293b');
    root.style.setProperty('--yh-text', p.theme === 'light' ? '#171722' : '#f5f5fb');
    root.style.setProperty('--yh-muted', p.theme === 'light' ? '#626276' : '#a1a1b5');
    let style = document.getElementById('yh-preference-styles');
    if (!style) { style = document.createElement('style'); style.id = 'yh-preference-styles'; document.head.appendChild(style); }
    style.textContent = [
      'html[data-yh-theme="light"],html[data-yh-theme="light"] body{background:#f4f4f8!important;color:#171722!important;color-scheme:light}',
      'html[data-yh-theme="light"] :where(.bg-black,.bg-zinc-950,.bg-zinc-900){background-color:#fff!important}',
      'html[data-yh-theme="light"] :where(.text-white,.text-zinc-100,.text-zinc-200,.text-zinc-300){color:#171722!important}',
      'html[data-yh-theme="light"] :where(.text-zinc-400,.text-zinc-500,.text-zinc-600){color:#626276!important}',
      'html[data-yh-theme="light"] :where(.border-zinc-800,.border-zinc-900){border-color:#d9d9e3!important}',
      'html[data-yh-density="compact"] :where(.panel,.stat,.stat-card,.record,.cert,.category,.entry,.card,.section-card,.chart-card,.table-card){padding:10px!important}',
      'html[data-yh-font-size="small"] body{font-size:13px!important}',
      'html[data-yh-font-size="large"] body{font-size:16px!important}',
      'html[data-yh-motion="off"] *,html[data-yh-motion="off"] *::before,html[data-yh-motion="off"] *::after{animation:none!important;transition:none!important;scroll-behavior:auto!important}'
    ].join('\n');
    root.dataset.yhMotion = p.motion ? 'on' : 'off';
    root.dataset.yhArtwork = p.artwork ? 'on' : 'off';
    root.dataset.yhNumberFormat = p.numberFormat;
    if (!p.artwork) {
      document.querySelectorAll('img.dynamic-artwork').forEach(img => img.style.visibility = 'hidden');
    } else {
      document.querySelectorAll('img.dynamic-artwork').forEach(img => img.style.visibility = '');
    }
  }
  window.YourHot100Preferences = {
    key: KEY, defaults, read, apply,
    save(next) { localStorage.setItem(KEY, JSON.stringify({ ...read(), ...next })); apply(); window.dispatchEvent(new CustomEvent('yourhot100:preferences-changed', { detail: read() })); },
    reset() { localStorage.removeItem(KEY); apply(); window.dispatchEvent(new CustomEvent('yourhot100:preferences-changed', { detail: read() })); }
  };
  apply();
  window.addEventListener('storage', e => { if (e.key === KEY) apply(); });\n  if (window.matchMedia) window.matchMedia('(prefers-color-scheme: light)').addEventListener?.('change', () => { if (read().theme === 'system') apply(); });
  window.addEventListener('DOMContentLoaded', () => {
    if (location.pathname.endsWith('/settings.html') || location.pathname.endsWith('settings.html')) return;
    const link = document.createElement('a');
    link.href = 'settings.html'; link.setAttribute('aria-label','Open website settings'); link.title = 'Settings';
    link.textContent = '⚙';
    link.style.cssText = 'position:fixed;right:16px;bottom:16px;z-index:9999;width:46px;height:46px;display:grid;place-items:center;border:1px solid var(--yh-border,#29293b);border-radius:50%;background:var(--yh-panel,#11111b);color:var(--yh-accent,#b9a5ff);font-size:22px;text-decoration:none;box-shadow:0 8px 24px #0005';
    document.body.appendChild(link);
  });
})();