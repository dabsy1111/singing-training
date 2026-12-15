'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const vm = require('node:vm');

// Load the same scripts the page uses, with a minimal DOM and no real mic or network.
function page(...scripts) {
  const elements = new Map();
  const element = () => ({
    prepend() {}, addEventListener() {}, querySelector: () => ({}), querySelectorAll: () => [],
    setAttribute(key, value) { this[key] = value; }, removeAttribute(key) { delete this[key]; },
    focus() {}, blur() {},
    getBoundingClientRect: () => ({ width: 800, height: 400 }),
  });
  const ctx = vm.createContext({
    $(id) {
      if (!elements.has(id)) elements.set(id, element());
      return elements.get(id);
    },
    window: element(), document: { createElement: element }, view: element(),
    route: (pattern, handler) => { ctx.handler = handler; },
    api: async () => ({}), settings: async () => ({}), confirm: () => true,
    clamp: (n, a, b) => Math.min(b, Math.max(a, n)), noteName: String, esc: String,
    ico: String, toast() {}, requestAnimationFrame: () => 1,
    setTimeout: () => 1, clearTimeout() {},
  });
  for (const file of scripts) {
    vm.runInContext(readFileSync(join(__dirname, '../app/static', file), 'utf8'), ctx, { filename: file });
  }
  return ctx;
}

test('daily progress uses local dates, includes zero scores and skips ungraded attempts', () => {
  const { progressSeries, progressSince } = page('progress.js');
  const day = new Date(2026, 11, 15);
  const midnight = day.getTime() / 1000;
  const runs = [null, 80, 0, 60].map((score, i) => ({ score, created: midnight + 2 - i }));
  const days = progressSeries(runs, true);
  assert.deepEqual(Array.from(days, p => p.score), [40, 60]);
  assert.deepEqual(Array.from(progressSeries(runs, false), p => p.score), [80, 0, 60]);
  assert.equal(progressSince(7, day), new Date(2026, 11, 9).getTime() / 1000);
});

test('progress compares equal groups of recent attempts on the same activity', () => {
  const { progressComparison } = page('progress.js');
  const rows = [80, 90, 60, 70, 0].map(score => ({ kind: 'song', title: 'Song', ref: 'same', score }));
  assert.match(progressComparison(rows), /85%, 20 points higher.*65%/);
  rows[0].section = { from: 40, to: 60 };
  assert.match(progressComparison(rows), /different sections/);
  rows[1].ref = 'other';
  assert.match(progressComparison(rows), /Choose one activity/);
});

test('progress weights each graded pitch by count and keeps its octave', () => {
  const { progressItems } = page('progress.js');
  const items = progressItems([{ items: { 60: [3, 3], 72: [3, 0] } }, { items: { 60: [1, 0] } }]);
  assert.deepEqual(Array.from(items, p => [p.key, p.score]), [['72', 0], ['60', 75]]);
});

function songPlayer() {
  const ctx = page('song-seek.js');
  const prefs = new Map();
  Object.assign(ctx, {
    fmtTime: t => Math.floor(t / 60) + ':' + String(Math.floor(t % 60)).padStart(2, '0'),
    PREF_KEY: (id, key) => id + key, localStorage: { setItem: (k, v) => prefs.set(k, v) },
    songPref: (id, key, fallback) => prefs.get(id + key) ?? fallback,
    prompt: () => 'Chorus',
  });
  const player = { pos: 12, opts: {}, now() { return this.pos; } };
  const open = (id = 'first') => ctx.setupSongSeek(id, {
    duration: 123.75, notes: [{ t0: 15, t1: 18 }, { t0: 60, t1: 61 }],
  }, player);
  return { ctx, player, open, seek: open(), $: ctx.$ };
}

test('start time moves the playhead backwards and preserves the exact song end', () => {
  const { $, player, seek } = songPlayer();
  player.pos = 96;
  $('#from').value = '1:02.5';
  $('#from').onchange();
  assert.equal(player.pos, 62.5);
  assert.deepEqual({ ...seek.playRange() }, { from: 62.5, to: 123.75 });
  $('#from').value = '0';
  assert.equal(seek.playRange().from, 0);
  for (const t of ['', '0:60', '0:1:2', '-3', 'abc', '123']) {
    $('#from').value = t;
    assert.equal(seek.playRange(), null);
  }
});

test('saved passages restore both bounds for this song only and reset on a later jump', () => {
  const { $, player, open } = songPlayer();
  $('#songSeek').value = '55';
  $('#songSeek').oninput();
  $('#to').value = '1:15';
  $('#saveSection').onclick();
  open('another');
  assert.doesNotMatch($('#songJump').innerHTML, /Chorus/);
  const seek = open();
  assert.match($('#songJump').innerHTML, /Chorus/);
  $('#songJump').value = 's0';
  $('#songJump').onchange();
  assert.deepEqual({ ...seek.playRange() }, { from: 55, to: 75 });
  player.pos = 74;
  seek.finished(() => {});
  assert.equal(player.pos, 55);
  $('#removeSection').onclick();
  assert.doesNotMatch($('#songJump').innerHTML, /Chorus/);
  seek.jump(85);
  assert.deepEqual({ ...seek.playRange() }, { from: 85, to: 123.75 });
});

test('lyric jumps honour timing offsets and cannot move an active take', () => {
  const { $, player, seek } = songPlayer();
  seek.lyrics({ synced: true, offset: 2, lines: [{ t0: 60, text: 'Second line' }] });
  assert.match($('#songJump').innerHTML, /1:01 · Second line/);
  seek.lock(true);
  seek.jump(61);
  assert.equal(player.pos, 12);
  assert.equal($('#songSeek').disabled, true);
  seek.lock(false);
  seek.jump(61);
  assert.equal(seek.playRange().from, 61);
});

test('finale uses the played section even when the controls cover the entire song', async () => {
  const ctx = page('lessons.js', 'course.js');
  const progress = await ctx.course();
  const lesson = ctx.setupSongLesson('8.6', {
    an: { duration: 100 }, song: { title: 'Song' }, id: 'song', view: ctx.view,
    sec: () => ({ from: 0, to: 100 }), recording: () => true, setLyrics() {},
  });
  const run = from => lesson.onResult({ section: { from, to: 100 }, finished: true, score: 95 }, { id: 7 });
  await run(90);
  assert.equal(progress.passed['8.6'], undefined);
  assert.equal(progress.finale, undefined);
  await run(20);
  assert.equal(progress.finale.runId, 7);
});

async function editor(save, review) {
  const ctx = page('editor.js');
  const requests = [];
  ctx.api = async (path, opts) => {
    if (path.endsWith('/analysis')) return {
      duration: 12, backing: true, notes: [{ t0: 0, t1: 1, midi: 60, review }],
      vocal_fixes: [{ t0: 4, t1: 5, mode: 'swap' }],
    };
    if (opts) {
      requests.push(path.split('/').pop());
      if (path.endsWith('/notes')) return save(opts.json.notes[0].midi);
    }
    return { title: 'Song', status: 'ready' };
  };
  await ctx.handler('song');
  const click = (id, dataset) => ctx.$(id).onclick({ target: { closest: () => ({ dataset }) } });
  ctx.$('#edAll').onclick();
  return {
    ctx, requests, edit: () => click('#edPanel', { a: 'up' }),
    undoFix: () => click('#edFixes', { undo: '0' }),
  };
}

test('the editor locates a flagged note and removes the warning after an edit', async () => {
  const e = await editor(() => {}, 'recovered');
  const $ = e.ctx.$;
  assert.equal($('#edReview').hidden, false);
  $('#edNextReview').onclick();
  assert.match($('#edPanel').innerHTML, /Filled a gap/);
  await e.edit();
  assert.equal($('#edReview').hidden, true);
  $('#edUndo').onclick();
  assert.equal($('#edReview').hidden, false);
});

test('a failed note save blocks the vocal rebuild and leaves edits available for retry', async () => {
  const pitches = [];
  const e = await editor(midi => {
    pitches.push(midi);
    if (pitches.length === 1) throw Error('offline');
  });
  await e.edit();
  await e.undoFix();
  assert.deepEqual(e.requests, ['notes']);
  assert.equal(e.ctx.$('#edSave').textContent, 'Not saved');
  assert.equal(e.ctx.$('#edUndo').disabled, false);
  await e.undoFix();
  assert.deepEqual(pitches, [61, 61]);
  assert.deepEqual(e.requests, ['notes', 'notes', 'vocal-fixes']);
});

test('a second edit waits for the first save before rebuilding vocals', async () => {
  const pitches = [];
  let finish;
  const e = await editor(midi => {
    pitches.push(midi);
    if (pitches.length === 1) return new Promise(resolve => { finish = resolve; });
  });
  await e.edit();
  const done = e.ctx.$('#edDone').onclick({ preventDefault() {}, currentTarget: {} });
  await e.edit();
  const fixing = e.undoFix();
  assert.deepEqual(pitches, [61]);
  finish();
  await Promise.all([done, fixing]);
  assert.deepEqual(pitches, [61, 62]);
  assert.deepEqual(e.requests, ['notes', 'notes', 'vocal-fixes']);
});
