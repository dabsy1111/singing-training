'use strict';

// A saved score belongs to one attempt. Keep different exercises and song
// arrangements (the title includes speed, key and part) separate by default.
const PROGRESS_KINDS = { song: 'Songs', lesson: 'Lessons', drill: 'Drills', ear: 'Ear training' };
const progressKey = r => JSON.stringify([r.kind, r.ref, r.title]);
const progressDay = t => {
  const d = new Date(t * 1000);
  return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
};
const progressPercent = n => Math.round(n) + '%';
const progressMean = rows => rows.reduce((sum, r) => sum + r.score, 0) / rows.length;
const counted = (n, label) => n + ' ' + label + (n === 1 ? '' : 's');

function progressSince(days, now = new Date()) {
  return days ? new Date(now.getFullYear(), now.getMonth(), now.getDate() - days + 1).getTime() / 1000 : -Infinity;
}

// Newest first throughout. Only reverse the visible page when drawing.
function progressSeries(rows, daily) {
  const points = [];
  for (const r of rows) {
    if (!Number.isFinite(r.score)) continue;
    const day = progressDay(r.created);
    if (!daily || day !== points.at(-1)?.day) points.push({ day, rows: [] });
    points.at(-1).rows.push(r);
  }
  for (const p of points) p.score = progressMean(p.rows);
  return points;
}

function progressItems(rows) {
  const sums = new Map();
  for (const r of rows) for (const [key, [n, sum]] of Object.entries(r.items)) {
    const item = sums.get(key) || { key, n: 0, sum: 0 };
    item.n += n;
    item.sum += sum;
    sums.set(key, item);
  }
  return Array.from(sums.values(), s => ({ ...s, score: 100 * s.sum / s.n }))
    .sort((a, b) => a.score - b.score || b.n - a.n);
}

function progressComparison(rows) {
  if (rows.length < 2) return 'Try this again to compare your scores.';
  const n = Math.min(5, Math.floor(rows.length / 2));
  const recent = rows.slice(0, 2 * n);
  if (new Set(recent.map(progressKey)).size > 1) return 'Choose one activity to compare repeated attempts.';
  const latest = Math.round(progressMean(recent.slice(0, n)));
  const prior = Math.round(progressMean(recent.slice(n)));
  const change = latest - prior;
  const label = n === 1 ? 'Your latest score was' : 'Your last ' + n + ' attempts averaged';
  const comparison = n === 1 ? 'the previous attempt' : 'the previous ' + n;
  const diff = change ? counted(Math.abs(change), 'point') + (change > 0 ? ' higher' : ' lower') + ' than ' : 'the same as ';
  const mixed = rows[0].kind === 'song' && new Set(recent.map(r => JSON.stringify(r.section))).size > 1;
  return label + ' ' + latest + '%, ' + diff + comparison + ' (' + prior + '%).' +
    (mixed ? ' This includes different sections.' : '');
}

function progressBars(points, offset, daily) {
  const page = points.slice(offset, offset + 6);
  const oneDay = !daily && page.every(p => p.day === page[0].day);
  const stamp = t => new Date(t * 1000).toLocaleDateString('en-AU', { day: 'numeric', month: 'short' }).replace('Sept', 'Sep');
  const showTimes = !daily && new Set(page.map(p => p.day)).size < page.length;
  const first = points.length - offset - page.length + 1;
  const caption = (daily ? 'Practice days ' : 'Attempts ') + first +
    (page.length > 1 ? '–' + (points.length - offset) : '') + ' of ' + points.length;
  return `<div class="pg-pager">
    <span>${caption}${oneDay ? ' · ' + stamp(page[0].rows[0].created) : ''}</span>
    <button class="ico" data-page="6" aria-label="Older scores" ${offset + 6 >= points.length ? 'disabled' : ''}>${ico('left')}</button>
    <button class="ico" data-page="-6" aria-label="Newer scores" ${!offset ? 'disabled' : ''}>${ico('right')}</button>
  </div>
  <div class="pg-plot${showTimes && !oneDay ? ' pg-times' : ''}" role="group" aria-label="${daily ? 'Average scores by practice day' : 'Scores by attempt'}, oldest first">
    ${[100, 75, 50, 25, 0].map(n => `<div aria-hidden="true" class="pg-guide" style="bottom:${n}%"><span>${n % 50 ? '' : n + '%'}</span></div>`).join('')}
    <div class="pg-bars">${page.reverse().map((p, i) => {
      const r = p.rows[0];
      const time = new Date(r.created * 1000).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
      const x = oneDay ? time : stamp(r.created) + (showTimes ? '<br>' + time : '');
      const label = daily ? stamp(r.created) + ', ' + counted(p.rows.length, 'attempt') : fmtDate(r.created) + ', ' + r.title;
      return `<button class="pg-bar" data-point="${offset + page.length - 1 - i}" aria-label="${esc(label)}, ${progressPercent(p.score)}" aria-pressed="false">
        <i style="height:${clamp(p.score, 0, 100)}%"><b>${progressPercent(p.score)}</b></i>
        <span>${x}</span>
      </button>`;
    }).join('')}</div>
  </div>`;
}

function progressRun(r, history = false) {
  const title = esc(r.title || r.ref);
  const from = r.kind === 'song' && Number.isFinite(r.section?.from) ? ' · From ' + fmtTime(r.section.from) : '';
  const score = Number.isFinite(r.score) ? progressPercent(r.score) : 'Unscored';
  const target = r.judgedBy === 'line' ? 'Singer’s line' : r.judgedBy === 'notes' ? 'Note blocks' : '';
  const info = history ? PROGRESS_KINDS[r.kind] : target;
  const counts = Object.values(r.items);
  const total = counts.reduce((n, pair) => n + pair[0], 0);
  const result = r.kind === 'ear' ? counts.reduce((n, pair) => n + pair[1], 0) + ' of ' + total + ' correct'
    : r.landed + ' of ' + total + ' notes landed';
  const date = new Date(r.created * 1000);
  const when = date.toLocaleDateString('en-AU', { day: 'numeric', month: 'short', year: 'numeric' }) +
    ' · ' + date.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
  return `<div class="pg-run" data-id="${r.id}">
    <div class="pg-entry"><div class="grow"><strong>${title}</strong>
      <div class="pg-meta">${when}${from}${history ? ' · ' + info : ''}</div></div>
      <b>${score}</b>${history ? `<button class="ico danger" data-del aria-label="Delete attempt on ${esc(fmtDate(r.created))}">${ico('x')}</button>` : ''}
    </div>
    ${!history && total ? `<div class="pg-meta">${result}${info ? ' · ' + info : ''}</div>` : ''}
    ${r.take ? `<div class="pg-actions"><button data-play="${esc(r.take)}">${ico('play')}Play take</button>
      ${r.kind === 'song' ? '<button data-overlay="' + r.id + '">With song</button>' : ''}</div>` : ''}
  </div>`;
}

function progressBreakdown(rows, ear) {
  const all = progressItems(rows);
  if (!all.length) return '';
  const items = all.filter(item => ear || item.n >= 3);
  const row = item => `<div class="pg-note">
    <strong>${esc(ear ? item.key : noteName(Number(item.key)))}</strong>
    <div class="pg-track"><i style="width:${clamp(item.score, 0, 100)}%"></i></div>
    <b>${progressPercent(item.score)}</b><span>${item.n}×</span>
  </div>`;
  return `<section class="pg-breakdown">
    <h2>${ear ? 'Ear training results' : 'Notes to practise'}</h2>
    <p>${ear ? 'Correct answers by item, lowest first.' : items.length ? 'Lowest average scores first. Each pitch appears at least three times.' : 'Sing a pitch at least three times to see its average score.'}</p>
    ${items.slice(0, 3).map(row).join('')}
    ${items.length > 3 ? `<details><summary>Show ${items.length - 3} more</summary>${items.slice(3).map(row).join('')}</details>` : ''}
  </section>`;
}

route(/^\/history$/, async () => {
  view.innerHTML = '<h1>Progress</h1><p class="dim" id="pgLoading">Loading practice history…</p>';
  const loading = $('#pgLoading');
  const data = await api('/api/progress');
  if (!loading.isConnected) return;
  const runs = data.runs;
  const latest = runs.find(r => Number.isFinite(r.score)) || runs[0];
  let kind = latest?.kind || 'song', activity = latest ? progressKey(latest) : '';
  let daily = false, offset = 0, points = [], filtered = [], historyCount = 10;
  view.innerHTML = `<div class="progress">
    <div class="pg-heading"><h1>Progress</h1>
      <select id="pgPeriod" aria-label="Practice dates">
        <option value="0">All dates</option><option value="7">Last 7 days</option>
        <option value="30">Last 30 days</option><option value="90">Last 90 days</option>
      </select>
    </div>
    <div id="finale"></div>
    <div id="pgFilters">
      <div class="pg-switch" id="pgKind" role="group" aria-label="Practice type">
        ${Object.entries(PROGRESS_KINDS).map(([k, text]) => `<button data-kind="${k}">${text}</button>`).join('')}
      </div>
      <select id="pgActivity" aria-label="Song or exercise"></select>
      <select id="pgSection" aria-label="Song section" hidden></select>
      ${data.more ? '<p class="pg-meta">Showing the latest 5,000 saved attempts.</p>' : ''}
    </div>
    <div id="pgReport"></div>
    <section id="pgHistory">
      <div class="pg-heading"><h2>History</h2><label><input type="checkbox" id="pgAll"> All activities</label></div>
      <div id="pgList"></div>
    </section>
    <details class="pg-reset"><summary>Reset progress</summary>
      <p>Reset applies to all dates and activities. Your songs, lyrics, range, timing and settings are kept.</p>
      <label class="row"><input type="checkbox" id="rsRuns"> All scores, history and recorded takes</label>
      <label class="row"><input type="checkbox" id="rsCourse"> Lesson progress, home note and course song</label>
      <button class="danger" id="reset">Reset…</button>
    </details>
    <audio id="player" controls hidden></audio>
  </div>`;
  const body = $('.progress'), player = $('#player'), period = $('#pgPeriod'), picker = $('#pgActivity');
  const section = $('#pgSection'), report = $('#pgReport'), list = $('#pgList');
  cleanup = () => player.pause();
  pinFinale();
  const cutoff = () => progressSince(Number(period.value));
  const sectionKey = r => Number.isFinite(r.section?.from) && Number.isFinite(r.section?.to)
    ? JSON.stringify([r.section.from, r.section.to]) : '';

  function chooseActivity(keepSection = '') {
    const groups = new Map();
    for (const r of runs) if (r.kind === kind) {
      const key = progressKey(r);
      if (!groups.has(key)) groups.set(key, r.title || r.ref);
    }
    if (!groups.has(activity)) activity = '';
    picker.innerHTML = `<option value="">All ${PROGRESS_KINDS[kind].toLowerCase()}</option>` +
      Array.from(groups, ([key, title]) => `<option value="${esc(key)}">${esc(title)}</option>`).join('');
    picker.value = activity;
    picker.disabled = !groups.size;
    for (const btn of $('#pgKind').children) btn.setAttribute('aria-pressed', String(btn.dataset.kind === kind));
    const ranges = new Map();
    if (kind === 'song' && activity) for (const r of runs) {
      if (progressKey(r) === activity && sectionKey(r)) ranges.set(sectionKey(r), r.section);
    }
    section.hidden = ranges.size < 2;
    section.innerHTML = '<option value="">All sections</option>' + Array.from(ranges, ([key, s]) =>
      `<option value="${key}">${fmtTime(s.from)} – ${fmtTime(s.to)}</option>`).join('');
    if (!section.hidden && ranges.has(keepSection)) section.value = keepSection;
    update();
  }

  function update() {
    const since = cutoff();
    filtered = runs.filter(r => r.created >= since && r.kind === kind && (!activity || progressKey(r) === activity)
      && (!section.value || sectionKey(r) === section.value));
    const scored = filtered.filter(r => Number.isFinite(r.score));
    offset = 0;
    historyCount = 10;
    $('#pgFilters').hidden = period.hidden = $('#pgHistory').hidden = !runs.length;
    if (scored.length) {
      report.innerHTML = `<section class="pg-scores">
        <div class="pg-stats">
          <div>Average score<b>${progressPercent(progressMean(scored))}</b></div>
          <div>Best<b>${progressPercent(Math.max(...scored.map(r => r.score)))}</b></div>
          <div>Attempts<b>${scored.length}</b></div>
        </div>
        <p class="pg-trend">${progressComparison(scored)}</p>
        <div class="pg-switch" id="pgMode" role="group" aria-label="Score grouping">
          <button data-mode="attempt">Attempts</button><button data-mode="day">Daily averages</button>
        </div>
        <div id="pgChart"></div>
        <div class="pg-hint">Tap a bar for details</div>
        <div id="pgSelected" aria-live="polite"></div>
        <details class="pg-explain"><summary>How are scores calculated?</summary>
          <p>${kind === 'ear' ? 'Each score is the percentage of questions answered correctly.' :
            'Holding the right pitch makes up 70% of a note’s score. Starting on time and settling onto the pitch each count for 15%. Longer notes carry more weight in the attempt score. A note counts as landed when it scores at least 75%.'}</p>
          <p>Each scored attempt counts equally in the average, including zero scores. Daily averages use your local dates and skip days without practice.</p>
        </details>
      </section>` + progressBreakdown(filtered, kind === 'ear');
      $('#pgMode').onclick = e => {
        if (!e.target.dataset.mode) return;
        daily = e.target.dataset.mode === 'day';
        offset = 0;
        draw();
      };
      draw();
    } else {
      report.innerHTML = runs.length ? `<p class="pg-empty">No scores for this selection. Try another activity or date range.</p>`
        : '<div class="pg-empty"><h2>Your first score will appear here</h2><p>Sing a song or try a drill to start tracking your progress.</p><a class="btn primary" href="#/practice">Start practising</a></div>';
    }
    history();
  }

  function draw() {
    points = progressSeries(filtered, daily);
    for (const b of $('#pgMode').children) b.setAttribute('aria-pressed', String(daily === (b.dataset.mode === 'day')));
    $('#pgChart').innerHTML = progressBars(points, offset, daily);
    selectPoint(offset);
  }
  function selectPoint(index) {
    for (const b of report.querySelectorAll('[data-point]')) b.setAttribute('aria-pressed', String(+b.dataset.point === index));
    const p = points[index];
    const date = new Date(p.day).toLocaleDateString('en-AU', { day: 'numeric', month: 'short', year: 'numeric' });
    $('#pgSelected').innerHTML = daily ?
      `<b>${date} · ${progressPercent(p.score)} average</b><details><summary>${counted(p.rows.length, 'attempt')}</summary>${p.rows.map(r => progressRun(r)).join('')}</details>` :
      progressRun(p.rows[0]);
  }
  function history() {
    const since = cutoff();
    const rows = $('#pgAll').checked ? runs.filter(r => r.created >= since) : filtered;
    list.innerHTML = rows.slice(0, historyCount).map(r => progressRun(r, true)).join('') +
      (rows.length > historyCount ? '<button id="pgMore">Show older attempts</button>' : '') +
      (!rows.length ? '<p>No attempts to show.</p>' : '');
  }
  $('#pgKind').onclick = e => {
    if (!e.target.dataset.kind || e.target.dataset.kind === kind) return;
    kind = e.target.dataset.kind;
    activity = '';
    chooseActivity();
  };
  picker.onchange = () => { activity = picker.value; chooseActivity(); };
  period.onchange = section.onchange = update;
  $('#pgAll').onchange = () => { historyCount = 10; history(); };
  body.onclick = async e => {
    const button = e.target.closest('button');
    if (!button) return;
    const d = button.dataset;
    if (d.page) {
      offset += Number(d.page);
      draw();
      $('#pgChart [aria-pressed="true"]').focus({ preventScroll: true });
    }
    if (d.point != null) selectPoint(Number(d.point));
    if (button.id === 'pgMore') { historyCount += 20; history(); }
    if (d.play) {
      stopOverlay();
      player.hidden = false;
      player.src = '/media/takes/' + encodeURIComponent(d.play);
      try { await player.play(); } catch { toast('Couldn’t play this recording.'); }
    }
    if (d.overlay) { player.pause(); player.hidden = true; openOverlay(+d.overlay); }
    if (d.del != null && confirm('Delete this attempt and its recording?')) {
      const id = Number(button.closest('[data-id]').dataset.id);
      button.disabled = true;
      try {
        await api('/api/runs/' + id, { method: 'DELETE' });
        if (!body.isConnected) return;
        player.pause(); player.hidden = true; stopOverlay();
        const index = runs.findIndex(r => r.id === id);
        if (index !== -1) runs.splice(index, 1);
        chooseActivity(section.value);
        pinFinale();
      } catch (err) { button.disabled = false; toast(err.message); }
    }
  };
  chooseActivity();
  $('#reset').onclick = async () => {
    const runs = $('#rsRuns').checked, lessons = $('#rsCourse').checked;
    if (!runs && !lessons) return toast('Tick what you want to reset');
    const what = [runs && 'all scores, history and recorded takes', lessons && 'all lesson progress'].filter(Boolean).join(' and ');
    if (!confirm(`Delete ${what}? This can’t be undone.`)) return;
    try {
      if (runs) {
        await api('/api/runs', { method: 'DELETE' });
        try { Object.keys(localStorage).filter(k => k.startsWith('vl-sung-')).forEach(k => localStorage.removeItem(k)); } catch { /* ignore */ }
      }
      if (lessons) {
        await api('/api/course', { method: 'PUT', json: {} });
        if (typeof C !== 'undefined') C = null;   // reload fresh progress next time
      }
      toast('Reset done');
      render();
    } catch (e) { toast('Reset failed: ' + e.message); }
  };

}, 'history');
