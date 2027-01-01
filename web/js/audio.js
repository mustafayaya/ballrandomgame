// All sound is synthesised, so there are no audio files to load.
const SCALE = [523.25, 587.33, 659.25, 783.99, 880, 1046.5, 1174.66, 1318.51, 1567.98];

class Sound {
  constructor() {
    this.on = localStorage.getItem('sound') !== 'off';
    this.ctx = null;
    this.recent = [];
  }

  // Browsers only allow audio after a gesture.
  unlock() {
    if (!this.ctx) {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return;
      this.ctx = new Ctx();
      this.out = this.ctx.createDynamicsCompressor();
      this.gain = this.ctx.createGain();
      this.gain.gain.value = 0.35;
      this.gain.connect(this.out).connect(this.ctx.destination);
    }
    if (this.ctx.state === 'suspended') this.ctx.resume();
  }

  toggle() {
    this.on = !this.on;
    localStorage.setItem('sound', this.on ? 'on' : 'off');
    return this.on;
  }

  note(freq, { type = 'triangle', vol = 0.3, len = 0.15, at = 0, slide = 0 } = {}) {
    if (!this.on || !this.ctx || this.ctx.state !== 'running' || document.hidden) return;
    const t = this.ctx.currentTime + at;
    this.recent = this.recent.filter((x) => x > t - 0.1);
    if (this.recent.length > 14) return; // keeps a full board from turning into noise
    this.recent.push(t);
    const osc = this.ctx.createOscillator();
    const env = this.ctx.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freq, t);
    if (slide) osc.frequency.exponentialRampToValueAtTime(freq * slide, t + len);
    env.gain.setValueAtTime(0.0001, t);
    env.gain.exponentialRampToValueAtTime(vol, t + 0.005);
    env.gain.exponentialRampToValueAtTime(0.0001, t + len);
    osc.connect(env).connect(this.gain);
    osc.start(t);
    osc.stop(t + len + 0.02);
  }

  run(notes, gap, opts) { notes.forEach((f, i) => this.note(f, { ...opts, at: i * gap })); }

  peg(row) { this.note(SCALE[SCALE.length - 1 - (row % SCALE.length)] * (0.99 + Math.random() * 0.02), { vol: 0.12, len: 0.12 }); }
  bonusPeg() { this.run([1318, 1976], 0.05, { type: 'square', vol: 0.08, len: 0.12 }); }
  drop() { this.note(420, { type: 'sine', vol: 0.2, len: 0.1, slide: 0.6 }); }
  land(mult, tier) {
    this.note(mult >= 1.5 ? 784 : 392, { type: 'sine', vol: 0.32, len: 0.18, slide: 1.5 });
    if (tier) this.run([659, 988, 1319, 1976], 0.06, { type: 'square', vol: 0.1, len: 0.16 });
  }
  level() { this.run([523, 659, 784, 1047], 0.07, { vol: 0.24, len: 0.2 }); }
  buy() { this.run([660, 990], 0.05, { type: 'square', vol: 0.09, len: 0.09 }); }
  nope() { this.note(170, { type: 'sawtooth', vol: 0.1, len: 0.12, slide: 0.7 }); }
  prestige() { this.run([262, 330, 392, 523, 659, 784, 1047, 1319], 0.08, { vol: 0.3, len: 0.5 }); }
}
export const sound = new Sound();
