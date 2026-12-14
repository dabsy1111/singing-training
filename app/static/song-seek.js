'use strict';

// All times here are in the original song, even when practising at reduced speed.
function songTime(value) {
  const match = /^(?:(\d+):([0-5]?\d)|(\d+))(\.\d{1,3})?$/.exec(value.trim());
  if (!match) return NaN;
  return Number(match[1] || 0) * 60 + Number(match[2] || match[3]) + Number(match[4] || 0);
}

function setupSongSeek(id, an, player) {
  const from = $('#from'), to = $('#to'), slider = $('#songSeek'), clock = $('#songClock');
  const jump = $('#songJump'), box = $('#secBox'), toggle = $('#secToggle');
  const save = $('#saveSection'), remove = $('#removeSection');
  const duration = an.duration;
  function stamp(t) {
    const ms = Math.round(t * 1000);
    const fraction = String(ms % 1000).padStart(3, '0').replace(/0+$/, '');
    return fmtTime(ms / 1000) + (fraction ? '.' + fraction : '');
  }
  const range = { from: player.pos, to: duration };
  let timer, locked = false, saved = [];
  try {
    saved = JSON.parse(songPref(id, 'sections', '[]')).filter(s => s && typeof s.name === 'string'
      && Number.isFinite(s.from) && Number.isFinite(s.to) && s.from >= 0 && s.to <= duration && s.to - s.from >= 2);
  } catch { /* Ignore damaged preferences. */ }

  function cancelLoop() { clearTimeout(timer); }
  function expand(open) {
    box.hidden = !open;
    toggle.setAttribute('aria-expanded', String(open));
  }
  function refresh() {
    player.opts.onPosition(player.now());
    from.value = stamp(range.from);
    to.value = stamp(range.to);
    for (const field of [from, to]) field.removeAttribute('aria-invalid');
    toggle.textContent = range.to === duration ? 'Section' : 'Until ' + stamp(range.to);
    remove.hidden = !saved.some(current);
  }
  function setStart(time, end = range.to) {
    cancelLoop();
    range.from = clamp(time, 0, Math.max(0, duration - 2));
    range.to = end - range.from >= 2 ? end : duration;
    if (!player.playing) player.pos = range.from;
    refresh();
  }
  function invalid(field, message) {
    if (field === to) expand(true);
    field.setAttribute('aria-invalid', 'true');
    field.focus();
    toast(message);
    return false;
  }
  function commit(field) {
    const t = songTime(field.value);
    if (!Number.isFinite(t)) return invalid(field, 'Enter a time like 1:25 or 85 seconds.');
    if (field === from) {
      if (t > duration - 2) return invalid(field, 'Choose a start at least two seconds before the end.');
      setStart(t);
    } else {
      if (t > duration || t - range.from < 2) return invalid(field, 'Choose an end within the song, at least two seconds after the start.');
      cancelLoop();
      range.to = t;
      if (player.pos >= t) player.pos = range.from;
      refresh();
    }
    return true;
  }
  function valid() {
    return (from.value === stamp(range.from) || commit(from)) && (to.value === stamp(range.to) || commit(to));
  }
  for (const field of [from, to]) {
    field.oninput = cancelLoop;
    field.onchange = () => commit(field);
    field.onkeydown = e => { if (e.key === 'Enter' && commit(field)) field.blur(); };
  }
  toggle.onclick = () => expand(box.hidden);
  $('#setA').onclick = () => setStart(Math.floor(player.now()));
  $('#setB').onclick = () => { to.value = fmtTime(player.now()); commit(to); };
  $('#restart').onclick = () => { cancelLoop(); player.pos = range.from; refresh(); };
  $('#loop').onchange = cancelLoop;
  slider.oninput = () => setStart(Number(slider.value));
  player.opts.onSeek = t => {
    cancelLoop();
    if (t < range.from || t >= range.to) setStart(t);
  };
  player.opts.onPosition = t => {
    const pos = clamp(t, 0, duration);
    const label = fmtTime(pos);
    if (clock.textContent !== label) {
      clock.textContent = label;
      slider.setAttribute('aria-valuetext', label);
    }
    if (Number(slider.value) !== Math.floor(pos)) slider.value = Math.floor(pos);
  };

  // Use actual rests as landmarks. A pause doesn't tell us whether a chorus follows.
  const entry = (t, label) => `<option value="${t}">${fmtTime(t)} · ${esc(label)}</option>`;
  const entries = [entry(0, 'Song start')];
  let passage = 0;
  an.notes.forEach((note, i) => {
    if (i && note.t0 - an.notes[i - 1].t1 < 4) return;
    const t = Math.max(0, Math.floor(note.t0 - 1));
    if (t > 0 && t <= duration - 2) entries.push(entry(t, i ? 'After break ' + (++passage) : 'First vocal'));
  });
  let lines = '';
  function menu() {
    const marks = saved.map((s, i) => `<option value="s${i}">${stamp(s.from)}–${stamp(s.to)} · ${esc(s.name)}</option>`).join('');
    jump.innerHTML = '<option value="">Jump to…</option>' +
      (marks ? '<optgroup label="Saved sections">' + marks + '</optgroup>' : '') +
      entries.join('') + (lines ? '<optgroup label="Lyrics">' + lines + '</optgroup>' : '');
  }
  function lyrics(data) {
    lines = '';
    if (data?.synced) for (const line of data.lines) {
      if (!Number.isFinite(line.t0) || !line.text?.trim()) continue;
      const t = Math.max(0, line.t0 + (data.offset || 0) - 1);
      if (t <= duration - 2) lines += entry(t, line.text.slice(0, 64));
    }
    menu();
  }
  jump.onchange = () => {
    const value = jump.value;
    jump.value = '';
    if (!value) return;
    if (value.startsWith('s')) {
      const s = saved[Number(value.slice(1))];
      setStart(s.from, s.to);
      expand(true);
    } else setStart(Number(value), duration);
  };
  function store(next) {
    try { localStorage.setItem(PREF_KEY(id, 'sections'), JSON.stringify(next)); }
    catch { return toast('Could not save sections on this device.'); }
    saved = next;
    menu(); refresh();
  }
  function current(s) { return s.from === range.from && s.to === range.to; }
  save.onclick = () => {
    if (!valid()) return;
    const name = prompt('Section name', saved.find(current)?.name || '')?.trim();
    if (name) store([...saved.filter(s => !current(s)), { ...range, name }].sort((a, b) => a.from - b.from));
  };
  remove.onclick = () => {
    if (confirm('Remove this saved section from this device?')) store(saved.filter(s => !current(s)));
  };
  function lock(on) {
    locked = on;
    for (const el of [from, to, slider, jump, $('#restart'), save, remove]) el.disabled = on;
  }
  function finished(go) {
    player.pos = range.from;
    if ($('#loop').checked) timer = setTimeout(go, 1200);
  }
  function playRange() {
    cancelLoop();
    if (!valid()) return null;
    if (range.to - range.from < 2) { toast('Section is too short'); return null; }
    const start = player.pos >= range.from && player.pos < range.to - 1 ? player.pos : range.from;
    return { from: start, to: range.to };
  }
  menu(); refresh();
  player.opts.sectionRef = () => range;
  return { lyrics, jump: t => { if (!locked) setStart(t); }, playRange, lock, finished, cancelLoop };
}
