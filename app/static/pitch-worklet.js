// Real-time pitch detection (YIN) running on the audio thread.
// Posts ~100 estimates a second: { t, hz, clarity, rms, peak, ch } where t is the AudioContext
// time at the centre of the analysis window, rms is the level after the clean-up filters,
// peak is the loudest raw sample since the last frame (for the clipping warning) and ch is the
// input channel being listened to.
//
// Input clean-up, before the pitch tracker sees anything:
//   - Channel pick. An audio interface sends one channel per input, and a desktop mic is often
//     on input 2 with input 1 empty (or the other way round). The louder channel is used, with
//     a slow, sticky switch so a cough on the other input doesn't flip it.
//   - High-pass at 55 Hz (2nd order). Removes DC offset (cheap USB mics), desk thumps, traffic
//     rumble and 50 Hz mains hum, which otherwise count as "sound" in the level and can be read
//     as a low note. Low voices still get through: F2 is 87 Hz.
//   - Low-pass at 3.5 kHz (4th order), then decimate to ~16 kHz. Breath noise and sibilance
//     live up there and only muddy the periodicity; the decimation no longer aliases them down.
//
// Pitch: a bass-light mic can leave the second or third harmonic dominant.
// Check whether two or three cycles of YIN's first choice repeat more cleanly.

class Biquad {
  constructor(type, f, fs, q) {
    const w = 2 * Math.PI * f / fs, cw = Math.cos(w), al = Math.sin(w) / (2 * q);
    const a0 = 1 + al;
    if (type === 'hp') { this.b0 = (1 + cw) / 2 / a0; this.b1 = -(1 + cw) / a0; }
    else { this.b0 = (1 - cw) / 2 / a0; this.b1 = (1 - cw) / a0; }
    this.b2 = this.b0; this.a1 = -2 * cw / a0; this.a2 = (1 - al) / a0;
    this.z1 = 0; this.z2 = 0;
  }
  run(x) {   // transposed direct form II
    const y = this.b0 * x + this.z1;
    this.z1 = this.b1 * x - this.a1 * y + this.z2;
    this.z2 = this.b2 * x - this.a2 * y;
    return y;
  }
}

class PitchProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    const fs = sampleRate;
    this.decim = Math.max(1, Math.round(fs / 16000));          // analyse at ~16 kHz
    this.rate = fs / this.decim;
    this.win = Math.round(this.rate * 0.045);                  // 45 ms window -> down to ~65 Hz
    this.hop = Math.round(this.rate * 0.01);                   // 10 ms hop
    this.ring = new Float32Array(this.win);                    // written in place: no shifting per sample
    this.pos = 0;
    this.buf = new Float32Array(this.win);                     // the window, in order, when it's analysed
    this.filled = 0;
    this.sinceHop = 0;
    this.acc = 0; this.accN = 0;
    this.minLag = Math.floor(this.rate / 1100);
    this.maxLag = Math.min(this.win - 2, Math.ceil(this.rate / 65));
    this.d = new Float32Array(this.maxLag + 2);
    this.loudD = new Float32Array(this.d.length);
    const lpF = Math.min(3500, 0.42 * this.rate);
    this.hp = new Biquad('hp', 55, fs, Math.SQRT1_2);
    this.lp1 = new Biquad('lp', lpF, fs, 0.5412);              // 4th-order Butterworth as two biquads
    this.lp2 = new Biquad('lp', lpF, fs, 1.3066);
    this.loudLP = new Biquad('lp', 900, this.rate, Math.SQRT1_2);
    this.peak = 0;
    this.chan = 0; this.chE = [0, 0];
  }

  // Louder of the first two channels, judged over ~1 s, switching only on a clear (6 dB) margin.
  pickChannel(chs, n) {
    if (chs.length < 2) return chs[0];
    for (let c = 0; c < 2; c++) {
      const x = chs[c]; let e = 0;
      for (let i = 0; i < n; i++) e += x[i] * x[i];
      this.chE[c] += (e / n - this.chE[c]) * 0.01;
    }
    const other = 1 - this.chan;
    if (this.chE[other] > this.chE[this.chan] * 4) this.chan = other;
    return chs[this.chan];
  }

  process(inputs) {
    const chs = inputs[0];
    if (!chs || !chs.length || !chs[0]) return true;
    const n = chs[0].length;
    const ch = this.pickChannel(chs, n);
    for (let i = 0; i < n; i++) {
      const raw = ch[i];
      const a = raw < 0 ? -raw : raw;
      if (a > this.peak) this.peak = a;
      const y = this.lp2.run(this.lp1.run(this.hp.run(raw)));
      this.acc += y; this.accN++;
      if (this.accN === this.decim) {
        this.ring[this.pos] = this.acc / this.decim;
        this.pos = (this.pos + 1) % this.win;
        this.acc = 0; this.accN = 0;
        if (this.filled < this.win) this.filled++;
        if (++this.sinceHop >= this.hop && this.filled === this.win) {
          this.sinceHop = 0;
          // unroll the ring, oldest sample first
          const head = this.win - this.pos;
          this.buf.set(this.ring.subarray(this.pos), 0);
          this.buf.set(this.ring.subarray(0, this.pos), head);
          // time of the newest sample minus half the window
          const tEnd = currentTime + (i + 1) / sampleRate;
          this.port.postMessage({ t: tEnd - (this.win / 2) / this.rate, ...this.detect(), peak: this.peak, ch: this.chan });
          this.peak = 0;
        }
      }
    }
    return true;
  }

  // Lowest point of d near lag t (searching ±r), within the lag range.
  dipNear(t, r) {
    let best = -1;
    for (let k = Math.max(this.minLag, t - r); k <= Math.min(this.maxLag, t + r); k++) {
      if (best < 0 || this.d[k] < this.d[best]) best = k;
    }
    return best;
  }

  // Parabolic interpolation around a YIN minimum.
  period(t) {
    const d = this.d;
    if (t >= this.maxLag) return t;
    const curvature = d[t - 1] + d[t + 1] - 2 * d[t];
    const slope = d[t + 1] - d[t - 1];
    return curvature > 0 && Math.abs(slope) <= curvature
      ? t - slope / (2 * curvature) : t;
  }

  // Compare the waveform at fractional periods. If a real high note repeats
  // every 17⅓ samples, testing only integer shifts unfairly favours lag 52.
  // Four-point Lagrange interpolation keeps this check allocation-free.
  periodError(t) {
    const lag = this.period(t), k = Math.floor(lag), f = lag - k;
    const a = -f * (f - 1) * (f - 2) / 6, b = (f + 1) * (f - 1) * (f - 2) / 2;
    const c = -(f + 1) * f * (f - 2) / 2, d = (f + 1) * f * (f - 1) / 6;
    const x = this.buf, n = this.win - this.maxLag - 2;
    let diff = 0, power = 0;
    for (let i = 0; i < n; i++) {
      const j = i + k;
      const y = a * x[j - 1] + b * x[j] + c * x[j + 1] + d * x[j + 2];
      const v = x[i] - y;
      diff += v * v;
      power += x[i] * x[i] + y * y;
    }
    return power > 0 ? diff / power : 1;
  }

  detect() {
    const x = this.buf, W = this.win;
    let energy = 0;
    for (let i = 0; i < W; i++) energy += x[i] * x[i];
    const rms = Math.sqrt(energy / W);
    // -60 dB: leave room for soft headset input and the voice range profile.
    if (rms < 0.001) return { hz: 0, clarity: 0, rms };
    const pitch = this.yin(rms);
    if (rms < 0.1 || !pitch.hz || pitch.clarity >= 0.90) return pitch;

    // Distortion on loud vowels can obscure the period with upper harmonics.
    // Check marginal frames with those harmonics attenuated. Only the scratch
    // window changes, preserving the original meter level and the next window.
    this.loudD.set(this.d);
    const lp = this.loudLP;
    lp.z1 = lp.z2 = 0;
    for (let i = 0; i < W; i++) x[i] = lp.run(x[i]);
    const filtered = this.yin(rms);
    if (!filtered.hz || filtered.clarity < Math.max(0.88, pitch.clarity + 0.04)) return pitch;
    // The original signal must also repeat at this period. The unfiltered
    // minimum can land at a multiple of it when the first dip is noisy.
    const lag = Math.round(this.rate / filtered.hz);
    return this.loudD[lag] <= 0.25 ? filtered : pitch;
  }

  yin(rms) {
    const x = this.buf, W = this.win, d = this.d;
    const N = W - this.maxLag;
    // difference function
    for (let tau = 1; tau <= this.maxLag; tau++) {
      let sum = 0;
      for (let i = 0; i < N; i++) { const v = x[i] - x[i + tau]; sum += v * v; }
      d[tau] = sum;
    }
    // cumulative mean normalised difference
    d[0] = 1; let run = 0;
    for (let tau = 1; tau <= this.maxLag; tau++) {
      run += d[tau];
      d[tau] = run > 0 ? d[tau] * tau / run : 1;
    }
    let tau = -1;
    for (let t = this.minLag; t <= this.maxLag; t++) {
      if (d[t] < 0.15) {
        while (t + 1 <= this.maxLag && d[t + 1] < d[t]) t++;
        tau = t; break;
      }
    }
    if (tau < 0) {
      // no dip under threshold: take the global minimum if it's decent
      let best = this.minLag;
      for (let t = this.minLag; t <= this.maxLag; t++) if (d[t] < d[best]) best = t;
      if (d[best] > 0.3) return { hz: 0, clarity: 1 - d[best], rms };
      tau = best;
    }
    // A real high note also repeats after three cycles. Only prefer the
    // longer period if it beats BOTH shorter ones by a clear margin. Always
    // compare against the original lag so corrections can't stack.
    if (d[tau] > 0.01 && 2 * tau <= this.maxLag) {
      const t2 = this.dipNear(2 * tau, 2);
      const first = this.periodError(tau);
      const second = this.periodError(t2);
      const t3 = 3 * tau <= this.maxLag ? this.dipNear(3 * tau, 2) : -1;
      const shorter = Math.min(first, second);
      if (t3 > 0 && shorter > 0.01 && this.periodError(t3) < 0.4 * shorter) tau = t3;
      else if (first > 0.01 && second < (first < 0.04 ? 0.25 : 0.6) * first) tau = t2;
    }
    return { hz: this.rate / this.period(tau), clarity: 1 - d[tau], rms };
  }
}

if (typeof registerProcessor === 'function') registerProcessor('pitch-processor', PitchProcessor);
if (typeof module !== 'undefined') module.exports = { PitchProcessor, Biquad };
