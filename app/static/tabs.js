'use strict';

// Both the main app and Coach use the same mobile navigation preference.
(() => {
  const key = 'vl-tabs-collapsed';
  const tabs = document.getElementById('sections');
  const toggle = document.createElement('button');
  toggle.type = 'button';
  toggle.className = 'tabs-toggle';
  toggle.setAttribute('aria-controls', tabs.id);
  toggle.innerHTML = '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg><span></span>';
  tabs.before(toggle);

  function setCollapsed(collapsed) {
    document.body.classList.toggle('tabs-collapsed', collapsed);
    toggle.setAttribute('aria-expanded', String(!collapsed));
    toggle.setAttribute('aria-label', collapsed ? 'Show bottom menu' : 'Hide bottom menu');
    toggle.querySelector('span').textContent = collapsed ? 'Menu' : 'Hide';
  }

  function restore() {
    let saved = false;
    try { saved = localStorage.getItem(key) === '1'; } catch { /* storage blocked */ }
    setCollapsed(saved);
  }
  restore();
  window.addEventListener('pageshow', e => { if (e.persisted) restore(); });
  // Keep Space on this button from also triggering the editor's playback shortcut.
  toggle.onkeydown = e => { if (e.key === ' ') e.stopPropagation(); };
  toggle.onclick = () => {
    const collapsed = !document.body.classList.contains('tabs-collapsed');
    setCollapsed(collapsed);
    try { localStorage.setItem(key, collapsed ? '1' : '0'); } catch { /* storage blocked */ }
  };
})();
