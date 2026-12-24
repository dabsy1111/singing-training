'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const vm = require('node:vm');
const { createMicFilter } = require('../app/static/mic-filter.js');
const script = name => readFileSync(join(__dirname, '../app/static', name), 'utf8');

// Run the actual audio thread code in 128-sample render blocks.
function analyse(rate, signal, seconds = 0.75) {
  const frames = [];
  const ctx = vm.createContext({
    sampleRate: rate,
    AudioWorkletProcessor: class { port = { postMessage: f => frames.push(f) }; },
    registerProcessor: (_, Processor) => { ctx.processor = new Processor(); },
  });
  vm.runInContext(script('pitch-worklet.js'), ctx);
  for (let i = 0; i < rate * seconds; i += 128) {
    ctx.currentTime = i / rate;
    ctx.processor.process([[Float32Array.from({ length: 128 }, (_, j) => signal((i + j) / rate))]]);
  }
  return frames.flatMap(createMicFilter(2).push);
}

const sine = (hz, t) => Math.sin(2 * Math.PI * hz * t);
function checkNote(frames, hz) {
  const correct = frames.filter(f => f.hz && Math.abs(1200 * Math.log2(f.hz / hz)) < 20);
  assert.ok(frames.length >= 20 && correct.length >= frames.length * 0.95,
    `${correct.length}/${frames.length} near ${hz} Hz`);
}

const clip = x => Math.max(-1, Math.min(1, x));

test('a clipped belt followed by a sudden gain reduction keeps the same pitch', () => {
  for (const rate of [16000, 24000, 44100, 48000]) {
    const frames = analyse(rate, t => clip((t < 0.35 ? 2 : 0.012) * sine(330, t)));
    const loud = frames.filter(f => f.t < 0.32);
    const reduced = frames.filter(f => f.t > 0.39);
    checkNote(loud, 330);
    checkNote(reduced, 330);
    assert.ok(loud.every(f => f.rms > 0.7));
    assert.ok(reduced.every(f => f.rms < 0.01));
  }
});

test('clipped noisy singing retains its pitch without turning loud noise into notes', () => {
  for (const rate of [16000, 24000, 44100, 48000]) {
    let seed = 7;
    const frames = analyse(rate, t => {
      seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
      const noise = (seed / 2 ** 32 - 0.5) * 2 * Math.sqrt(rate / 16000);
      return clip(noise + (t < 0.75 ? 1.25 * sine(440, t) + 0.38 * sine(880, t) : 0));
    }, 1.25);
    checkNote(frames.filter(f => f.t < 0.71), 440);
    assert.ok(frames.filter(f => f.t > 0.8).every(f => !f.hz));
  }
});

test('soft singing after a louder phrase survives the worklet and default filter', () => {
  for (const rate of [16000, 24000, 44100, 48000]) {
    const frames = analyse(rate, t => t < 0.25 ? 0.08 * sine(220, t)
      : t < 0.35 ? 0 : 0.0035 * (sine(165, t) + 0.3 * sine(330, t)));
    checkNote(frames.filter(f => f.t > 0.39), 165);
    assert.ok(frames.filter(f => f.t > 0.28 && f.t < 0.32).every(f => !f.hz));
  }
});

test('a weak third harmonic disambiguates the octave without halving clean notes', () => {
  for (const rate of [16000, 44100, 48000]) {
    checkNote(analyse(rate, t => 0.03 * (sine(220, t) + 0.1 * sine(330, t))), 110);
    for (const hz of [220, 349, 880]) checkNote(analyse(rate, t => 0.03 * sine(hz, t)), hz);
  }
});

test('a dominant third harmonic does not turn B♭3 into F5', () => {
  const hz = 233.08;
  for (const rate of [16000, 24000, 44100, 48000]) {
    // Even a sustained third harmonic can be disambiguated if a weaker
    // fundamental or second harmonic remains in the waveform.
    for (const weak of [hz, 2 * hz]) {
      checkNote(analyse(rate, t => 0.24 * (sine(3 * hz, t) + 0.15 * sine(weak, t))), hz);
    }
    // Briefly remove the fundamental entirely, leaving only the high tone.
    const frames = analyse(rate, t => 0.24 * (sine(3 * hz, t)
      + (t < 0.2 || t > 0.3 ? 0.85 * sine(hz, t) : 0)));
    checkNote(frames, hz);
    assert.ok(frames.every(f => f.hz > 225 && f.hz < 240));
  }
});

test('real high notes with fractional periods stay high, even with strong overtones', () => {
  for (const rate of [16000, 24000, 44100, 48000]) {
    for (const hz of [699, 3 * (rate / Math.round(rate / 16000)) / 52, 974]) {
      checkNote(analyse(rate, t => {
        let x = 0;
        for (let k = 1; k * hz < 3500; k++) x += Math.sin(2 * Math.PI * k * hz * t + 0.3 * k * k) / Math.sqrt(k);
        return clip(2 * x);
      }), hz);
    }
  }
});

test('only short, uninterrupted threefold jumps that return to the original note are corrected', () => {
  for (const level of [1, 2, 3]) {
    const low = Array(24).fill(233);
    const high = Array(8).fill(699);
    function run(notes) {
      const filter = createMicFilter(level);
      const raw = notes.map((hz, i) => ({ t: i / 100, hz, clarity: 0.97, rms: hz ? 0.05 + i * 0.001 : 0 }));
      const output = raw.flatMap(filter.push);
      assert.equal(output.length, notes.length - filter.delay);
      output.forEach((f, i) => {
        assert.equal(f.t, i / 100);
        assert.equal(f.rms, raw[i].rms);
        assert.equal(raw[i].hz, notes[i]);
      });
      return output.map(f => f.hz);
    }
    assert.ok(run([...low, ...high, ...low]).every(hz => hz === 233));
    // A held jump and its return both retain their original onsets.
    const real = [...low, ...high, ...high, ...high, ...low];
    const tracked = run(real);
    assert.deepEqual(tracked, real.slice(0, tracked.length));
    const separated = run([...low, 0, 0, 0, ...high, ...high, ...low]);
    assert.deepEqual(separated.slice(24, 31), [0, 0, 0, 699, 699, 699, 699]);
    const different = run([...low, ...high, 699, ...Array(20).fill(330)]);
    assert.ok(different.slice(24, 33).every(hz => hz === 699));
  }
});

test('silence, breath noise and short bumps do not produce pitches', () => {
  let seed = 7;
  const frames = analyse(48000, t => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    if (t < 0.2) return 0;
    if (t < 0.5) return (seed / 2 ** 32 - 0.5) * 0.02;
    return t < 0.53 ? 0.06 * sine(120, t) : 0;
  });
  assert.ok(frames.every(f => !f.hz));
});

test('quiet notes still need clarity, enough time and separation from room noise', () => {
  const check = (level, room, clarity, n) => {
    const filter = createMicFilter(level);
    return Array.from({ length: 120 + n }, (_, i) => i >= 100 && i < 100 + n
      ? { t: i / 100, rms: 0.0025, hz: 175, clarity }
      : { t: i / 100, rms: room, hz: 0, clarity: 0 }).flatMap(filter.push).filter(f => f.hz);
  };
  for (const level of [1, 2]) {
    assert.equal(check(level, 0.0003, 0.96, 20).length, 20);
    assert.equal(check(level, 0.0003, 0.86, 20).length, 0);
    assert.equal(check(level, 0.0003, 0.96, 4).length, 0);
    assert.equal(check(level, 0.002, 0.96, 20).length, 0);
  }
  assert.equal(check(3, 0.0003, 0.96, 20).length, 0);
});

function micPage() {
  const tracks = [], nodes = [];
  const mediaDevices = new EventTarget();
  mediaDevices.getUserMedia = async ({ audio }) => {
    const track = Object.assign(new EventTarget(), {
      label: 'AirPods Pro', readyState: 'live', muted: false, audio,
      stop() { this.readyState = 'ended'; },
    });
    tracks.push(track);
    return { getAudioTracks: () => [track], getTracks: () => [track] };
  };
  const ctx = vm.createContext({
    window: new EventTarget(), navigator: { userAgent: 'iPhone', mediaDevices, audioSession: {} },
    localStorage: { getItem: () => null },
    document: { addEventListener() {}, getElementById() {}, querySelector() {}, dispatchEvent() {} },
    Event,
    requestAnimationFrame() {}, performance: { now: () => ctx.now }, now: 100,
    AudioContext: class {
      state = 'running';
      audioWorklet = { addModule: async () => {} };
      createMediaStreamSource() { return { connect() {} }; }
      createGain() { return { gain: {}, connect() {} }; }
      close() { this.state = 'closed'; }
    },
    AudioWorkletNode: class {
      constructor(context) { this.context = context; nodes.push(this); }
      port = { close() {} };
      connect() {}
      disconnect() {}
    },
    tracks, nodes,
  });
  for (const file of ['mic-filter.js', 'app.js']) vm.runInContext(script(file), ctx, { filename: file });
  vm.runInContext('SETTINGS = {}; loadVoice = async () => {};', ctx);
  return ctx;
}

// Feed measured MIDI to the real practice display and scorer without a canvas.
function pitchDisplay(octaveFree, rate = 1) {
  const ctx = micPage();
  const player = vm.runInContext('Object.create(Practice.prototype)', ctx);
  const settings = { octaveFree, greenCents: 25, amberCents: 50 };
  Object.assign(player, {
    opts: { settings }, playing: true, startPos: 0, startCtx: 0, latency: 0, rate,
    section: { from: 0, to: 5 }, notes: [{ midi: 57, t0: 0, t1: 5, frames: [] }],
    tune: 0, oct: 0, trail: [], loudPeak: -20, loudSung: [], hud: {},
  });
  let tick = 0;
  function sing(midi, count = 1) {
    for (let i = 0; i < count; i++) {
      const t = tick++ / 100;
      player.onFrame({ t, midi, rms: midi === null ? 0 : 0.04 });
      player.drawPitchReadout(t, settings);
    }
    return player.hud.innerHTML;
  }
  return { player, sing, ctx };
}

test('sliding from E♭3 to E3 under A3 never flips the line or reverses the advice', () => {
  for (const anyOctave of [false, true]) {
    const { player, sing } = pitchDisplay(anyOctave);
    for (let i = 0; i < 60; i++) {
      const midi = 50.65 + Math.min(i, 35) * 0.04;
      const text = sing(midi);
      assert.match(text, /aim higher/);
      assert.doesNotMatch(text, /octave/);
      assert.equal(player.trail.at(-1).show, midi);
    }
    assert.equal(player.oct, 0);
    // In any-octave mode the closest equivalent pitch still determines the score.
    assert.equal(Math.round(player.notes[0].frames[0].c), anyOctave ? 565 : -635);
  }
});

test('brief octave offsets separated by silence or a change of target do not accumulate', () => {
  const { player, sing } = pitchDisplay(false);
  sing(45, 10);
  sing(null, 2);
  sing(45, 10);
  player.notes[0].midi = 50;
  sing(45, 25);
  player.notes[0].midi = 57;
  sing(45, 10);
  assert.equal(player.oct, 0);
  assert.ok(player.trail.every(f => f.show === f.midi));
});

test('a C♯4 held through A4–B4–A4 never jumps up or reverses the advice', () => {
  for (const anyOctave of [false, true]) {
    const { player, sing } = pitchDisplay(anyOctave);
    // Around 6.33 s in the screen recording, B4 briefly brings the voice
    // within two semitones of a full octave below the target.
    player.notes = [
      { midi: 69, t0: 0, t1: 0.3, frames: [] },
      { midi: 71, t0: 0.3, t1: 0.48, frames: [] },
      { midi: 69, t0: 0.48, t1: 1, frames: [] },
    ];
    for (let i = 0; i < 80; i++) {
      const text = sing(60.9);
      assert.match(text, /aim higher/);
      assert.doesNotMatch(text, /octave/);
      assert.equal(player.trail.at(-1).show, 60.9);
    }
    assert.ok(player.trail.every(f => f.show === f.midi));
  }
});

test('a rest clears the octave hint and the next D4 and E♭4 stay in their own register', () => {
  for (const anyOctave of [false, true]) {
    const { player, sing } = pitchDisplay(anyOctave);
    player.notes[0].midi = 69;
    assert.match(sing(57, 30), /an octave below/);
    sing(null, 25);
    player.notes[0].t0 = 0.8;
    assert.doesNotMatch(sing(62, 25), /octave/);
    assert.match(sing(63, 30), /aim higher/);
    assert.ok(player.trail.slice(55).every(f => f.show === f.midi));
  }
});

test('brief spaces between chart blocks cannot reassign a held note to another octave', () => {
  const { player, sing } = pitchDisplay(true);
  player.notes = [
    { midi: 69, t0: 0, t1: 0.3, frames: [] },
    { midi: 71, t0: 0.35, t1: 0.6, frames: [] },
  ];
  sing(61, 60);
  assert.ok(player.trail.every(f => f.show === 61));
});

test('a gradual octave slide still scores and reads as on target with Any octave counts', () => {
  const { player, sing } = pitchDisplay(true);
  for (let i = 0; i < 60; i++) sing(45 + i / 5);
  assert.match(sing(57, 20), /on it/);
  assert.equal(player.notes[0].frames.at(-1).c, 0);
});

test('strict practice never redraws a pitch when a slide returns to the target octave', () => {
  const { player, sing } = pitchDisplay(false);
  player.notes[0].midi = 64;
  assert.match(sing(52, 25), /an octave below.*aim higher/);
  for (let i = 0; i < 42; i++) {
    const midi = Math.min(64, 57 + i * 0.4);
    const text = sing(midi);
    assert.doesNotMatch(text, /aim lower|octave/);
    assert.equal(player.trail.at(-1).show, midi);
  }
  assert.ok(player.trail.every(f => f.show === f.midi));
  assert.match(sing(64), /on it/);
});

test('auto zoom includes the measured octave smoothly and respects a manual zoom', () => {
  for (const midi of [45, 69]) {
    const { player, sing, ctx } = pitchDisplay(false);
    player.H = 420;
    const bounds = () => Array.from(player.viewRange(0, 2));
    const initial = bounds();
    assert.ok(midi < initial[0] || midi > initial[1]);
    let last = initial;
    for (let i = 0; i < 50; i++) {
      sing(midi);
      ctx.now += 10;
      const next = bounds();
      assert.ok(next.every((v, j) => Math.abs(v - last[j]) < 1));
      last = next;
    }
    assert.ok(last[0] < midi && last[1] > midi);
    assert.ok(last[0] < 57 && last[1] > 57);
    ctx.localStorage.getItem = () => '11';
    assert.deepEqual(bounds(), initial);
  }
});

test('only Any octave counts aligns the trace, preserving both scoring modes', () => {
  for (const anyOctave of [false, true]) for (const octave of [-1, 1]) {
    const { player, sing } = pitchDisplay(anyOctave, 0.5);
    const midi = 57 + octave * 12;
    const text = sing(midi, 18);
    assert.match(text, octave < 0 ? /an octave below/ : /an octave above/);
    assert.equal(player.oct, octave);
    const shown = anyOctave ? 57 : midi;
    assert.ok(player.trail.every(f => f.show === shown && f.midi === midi));
    if (!anyOctave) assert.match(text, octave < 0 ? /aim higher/ : /aim lower/);
    assert.ok(player.notes[0].frames.every(f => f.c === (anyOctave ? 0 : 1200 * octave)));
    const start = player.trail.length;
    assert.doesNotMatch(sing(57, 5), /aim higher|aim lower|an octave/);
    assert.match(sing(57, 15), /on it/);
    assert.equal(player.oct, 0);
    assert.ok(player.trail.slice(0, start).every(f => f.show === shown));
    assert.ok(player.trail.slice(start).every(f => f.show === 57));
  }
});

test('the closing octave warning follows the take, not the last note or rest', () => {
  const { player, sing } = pitchDisplay(false);
  const offset = () => player.dominantOctave(player.notes[0].frames.filter(f => f.cb !== null));
  sing(57, 120);
  sing(45, 25);
  assert.equal(offset(), 0);
  sing(45, 160);
  sing(null, 30);
  assert.equal(player.oct, 0);
  assert.equal(offset(), -1);
});

test('timing check accepts soft confirmed syllables and ignores equally quiet noise', () => {
  const { estimateDelay } = micPage();
  const onsets = [0, 0.5, 1, 2, 2.5, 3.5, 4, 4.5, 5.5];
  const frames = Array.from({ length: 800 }, (_, i) => {
    const t = (i - 100) / 100;
    const voiced = onsets.some(o => t >= o + 0.2 && t < o + 0.4);
    return { t, rms: voiced ? 0.0025 : 0.0003, voiced };
  });
  const est = estimateDelay(frames, onsets);
  assert.equal(est.matched, onsets.length);
  assert.ok(Math.abs(est.d - 0.2) < 0.01);
  assert.equal(estimateDelay(frames.map(f => ({ ...f, voiced: false })), onsets).heard, 0);
});

test('Safari mute, unmute, ended and stalled capture preserve the playback clock and listeners', async () => {
  const page = micPage();
  const [ctx] = await Promise.all([page.startMic(), page.startMic()]);
  assert.equal(page.tracks.length, 1);
  const [track] = page.tracks;
  assert.equal(track.audio.echoCancellation, false);
  assert.equal(track.audio.channelCount, undefined);
  let count = 0;
  page.onRawPitch(() => count++);
  const quiet = { data: { t: 0, hz: 0, clarity: 0, rms: 0, peak: 0 } };
  assert.equal(page.micState(), 'on');
  track.muted = true;
  track.dispatchEvent(new Event('mute'));
  page.nodes[0].port.onmessage(quiet);
  assert.equal(count, 0);
  assert.equal(page.micState(), 'stuck');
  track.muted = false;
  track.dispatchEvent(new Event('unmute'));
  page.nodes[0].port.onmessage(quiet);
  assert.equal(page.micState(), 'on');
  page.now += 2000;
  assert.equal(page.micState(), 'stuck');
  assert.equal(await page.startMic(), ctx);
  assert.equal(track.readyState, 'ended');
  assert.equal(page.nodes[0].port.onmessage, null);
  page.nodes[1].port.onmessage(quiet);
  assert.equal(count, 2);
  page.tracks[1].readyState = 'ended';
  page.tracks[1].dispatchEvent(new Event('ended'));
  assert.equal(page.micState(), 'stuck');
  assert.equal(await page.startMic(), ctx);
  assert.equal(page.micState(), 'on');
  page.stopMic();
  assert.equal(page.micState(), 'off');
});

test('the overload warning does not mute pitch or stay on after the peak', async () => {
  const page = micPage();
  await page.startMic();
  const frames = [];
  page.onPitch(f => frames.push(f));
  function sing(rms, peak) {
    for (let i = 0; i < 20; i++) {
      page.now += 10;
      page.nodes[0].port.onmessage({ data: { t: page.now / 1000, hz: 440, clarity: 0.96, rms, peak } });
    }
  }
  sing(0.7, 1);
  assert.equal(page.micState(), 'clip');
  for (let i = 0; i < 8; i++) sing(0.01, 0.02);
  assert.equal(page.micState(), 'on');
  checkNote(frames, 440);
});

test('stopping while permission is pending releases the late stream', async () => {
  const page = micPage();
  const pending = page.startMic();
  page.stopMic();
  await assert.rejects(pending, /cancelled/);
  assert.equal(page.tracks[0].readyState, 'ended');
  assert.equal(page.micState(), 'off');
  assert.equal(page.navigator.audioSession.type, 'auto');
});

test('an interrupted Safari context is replaced on the next start', async () => {
  const page = micPage();
  const first = await page.startMic();
  first.state = 'interrupted';
  assert.equal(page.micState(), 'stuck');
  const next = await page.startMic();
  assert.notEqual(first, next);
  assert.equal(first.state, 'closed');
  assert.equal(page.tracks[0].readyState, 'ended');
  assert.equal(page.micState(), 'on');
});

test('a route notification with an empty or incomplete mic list leaves the default mic alone', async () => {
  const page = micPage();
  const devices = page.navigator.mediaDevices;
  await page.startMic();
  for (const [deviceId, list] of [['headset', []], ['default', [{ kind: 'audioinput', deviceId: 'headset' }]]]) {
    page.tracks[0].getSettings = () => ({ deviceId });
    devices.enumerateDevices = async () => list;
    devices.dispatchEvent(new Event('devicechange'));
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(page.tracks.length, 1);
    assert.equal(page.micState(), 'on');
  }
});

test('failed audio setup releases the mic and permits retry', async () => {
  const page = micPage();
  const Node = page.AudioWorkletNode;
  page.AudioWorkletNode = class { constructor() { throw Error('worklet failed'); } };
  await assert.rejects(page.startMic(), /worklet failed/);
  assert.equal(page.tracks[0].readyState, 'ended');
  assert.equal(page.micState(), 'off');
  assert.equal(page.navigator.audioSession.type, 'auto');
  page.AudioWorkletNode = Node;
  await page.startMic();
  assert.equal(page.micState(), 'on');
});
