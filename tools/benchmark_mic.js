'use strict';
// Exercise the live pitch path with the bundled VocalSet notes. This is a
// controlled bass-reduced input, not a model of a Bluetooth codec.
const { execFileSync } = require('node:child_process');
const { join } = require('node:path');
const voices = require('../app/static/voice/voice.json');
const { createMicFilter } = require('../app/static/mic-filter.js');

global.sampleRate = 16000;
global.AudioWorkletProcessor = class { port = {}; };
const { PitchProcessor } = require('../app/static/pitch-worklet.js');
const THIRD_CENTS = 1200 * Math.log2(3);

function measure(samples, notes, scenario, rms) {
  const processor = new PitchProcessor();
  const filter = createMicFilter(2);
  let heard = 0, correct = 0, octave = 0, factorThree = 0, total = 0, missed = 0;
  let offset = 0;
  for (const [midi, [start, duration]] of notes) {
    const clip = samples.subarray(Math.round(start * sampleRate), Math.round((start + duration) * sampleRate));
    const power = clip.reduce((sum, x) => sum + x * x, 0) / clip.length;
    const gain = rms / Math.sqrt(power);
    const padded = new Float32Array(Math.ceil((clip.length + sampleRate / 2) / 128) * 128);
    // Overdrive the input, then optionally step the level down abruptly
    // halfway through the same sung note to test recovery after a loud peak.
    padded.set(clip.map((x, i) => {
      const scale = scenario === 'gain drop' && i >= clip.length / 2 ? 1 / 64 : 1;
      return Math.max(-1, Math.min(1, x * gain * scale));
    }), sampleRate / 4);
    const target = 440 * 2 ** ((midi - 69) / 12);
    let hits = 0;
    processor.port.postMessage = raw => {
      for (const f of filter.push(raw)) {
        // Ignore note attacks and fades. Count a clip if at least five frames
        // in the middle 60% are within half a semitone of the reference pitch.
        const t = f.t - offset / sampleRate - 0.25;
        if (t < duration * 0.2 || t > duration * 0.8) continue;
        total++;
        if (!f.hz) { missed++; continue; }
        const cents = Math.abs(1200 * Math.log2(f.hz / target));
        if (cents < 50) { hits++; correct++; }
        if (Math.abs(cents - 1200) < 50) octave++;
        if (Math.abs(cents - THIRD_CENTS) < 50) factorThree++;
      }
    };
    for (let i = 0; i < padded.length; i += 128) {
      global.currentTime = (offset + i) / sampleRate;
      processor.process([[padded.subarray(i, i + 128)]]);
    }
    offset += padded.length;
    if (hits >= 5) heard++;
  }
  return { scenario, clips: notes.length, heard, totalFrames: total, correctFrames: correct, missed,
    octaveErrors: octave, factorThreeErrors: factorThree };
}

for (const { file, clips } of Object.values(voices)) {
  const path = join(__dirname, '../app/static/voice', file);
  const data = execFileSync('ffmpeg', ['-loglevel', 'error', '-i', path,
    '-af', 'highpass=f=280,highpass=f=280,lowpass=f=3300', '-ar', String(sampleRate),
    '-ac', '1', '-f', 'f32le', 'pipe:1'], { maxBuffer: 40e6 });
  const samples = new Float32Array(data.buffer, data.byteOffset, data.length / 4);
  const notes = Object.values(clips).flatMap(vowel => Object.entries(vowel));
  for (const [name, rms] of [['quiet', 0.003], ['normal', 0.04], ['clipped', 0.8], ['gain drop', 0.8]]) {
    console.log({ file, ...measure(samples, notes, name, rms) });
  }
}
