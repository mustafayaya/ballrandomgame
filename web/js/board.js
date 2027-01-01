// Draws the board. The server decides where balls go; this replays the same simulation from the seed.
import { BallSim, pegPositions } from './physics.js';
import { num } from './format.js';
import { sound } from './audio.js';

const FONT = '"Lilita One", "Arial Rounded MT Bold", sans-serif';
const INK = '#120e1f';
const PEG_COLORS = [['#ffd3e0', '#f287ab'], ['#fff3c4', '#f0cb62'], ['#d5fff3', '#7fe0c8'], ['#d6eeff', '#7fc0f2'], ['#ecdcff', '#b18ee8']];
const BALLS = [
  { hi: '#fff0b0', mid: '#f7b93e', lo: '#b8741a', trail: '255,196,84' },
  { hi: '#ffd9e8', mid: '#ff6b9e', lo: '#a82a62', trail: '255,120,170' },
  { hi: '#e0fbff', mid: '#4fd0f5', lo: '#1c6fae', trail: '110,220,255' },
  { hi: '#f3e2ff', mid: '#b86bff', lo: '#5d22ad', trail: '200,130,255' },
];
const CARDS = { 1.5: ['#fff0b3', '#e3bd57', '#866a33'], 1: ['#cbfff3', '#79d9c4', '#3d7f78'], 0.5: ['#cfeaff', '#7db4e4', '#41648f'] };
const BUCKET = { y: 706, h: 66, w: 134 };
const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
const rand = (a, b) => a + Math.random() * (b - a);

function sprite(size, scale, draw) {
  const c = document.createElement('canvas');
  c.width = c.height = Math.ceil(size * scale);
  const g = c.getContext('2d');
  g.scale(scale, scale);
  g.translate(size / 2, size / 2);
  draw(g);
  return { c, size };
}

function orb(g, r, [hi, mid, lo], outline) {
  const fill = g.createRadialGradient(-r * 0.35, -r * 0.4, r * 0.1, 0, 0, r * 1.05);
  fill.addColorStop(0, hi);
  fill.addColorStop(0.5, mid);
  fill.addColorStop(1, lo);
  g.beginPath();
  g.arc(0, 0, r, 0, 7);
  g.fillStyle = fill;
  g.fill();
  g.lineWidth = outline;
  g.strokeStyle = INK;
  g.stroke();
  g.beginPath();
  g.ellipse(-r * 0.32, -r * 0.45, r * 0.3, r * 0.17, -0.6, 0, 7);
  g.fillStyle = 'rgba(255,255,255,.75)';
  g.fill();
}

export class Board {
  constructor(canvas) {
    this.canvas = canvas;
    this.g = canvas.getContext('2d');
    this.balls = new Map();
    this.bits = [];
    this.floats = [];
    this.rings = [];
    this.hover = null;
    this.drag = null;
    this.shake = 0;
    this.last = performance.now();
    new ResizeObserver(() => this.resize()).observe(canvas);
    document.fonts?.ready.then(() => this.resize());
  }

  configure(cfg) {
    this.cfg = cfg;
    this.p = cfg.physics;
    this.pegs = pegPositions(this.p).map((peg) => ({ ...peg, pop: 0 }));
    this.buckets = Array.from({ length: this.p.BUCKETS }, (_, i) => ({ x: (i + 0.5) * (this.p.W / this.p.BUCKETS), dip: 0, v: 0, glow: 0, fill: 0 }));
    this.stars = Array.from({ length: 46 }, () => ({ x: rand(8, this.p.W - 8), y: rand(8, 560), r: rand(1.2, 4), t: rand(0, 7), s: rand(0.6, 2) }));
    this.resize();
    if (!this.running) {
      this.running = true;
      requestAnimationFrame((t) => this.frame(t));
    }
  }

  resize() {
    if (!this.p) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.max(1, Math.round(this.canvas.clientWidth * dpr));
    this.canvas.width = w;
    this.canvas.height = Math.round((w * this.p.H) / this.p.W);
    this.scale = w / this.p.W;
    this.sky = this.paintSky();
    this.pegSprites = PEG_COLORS.map(([hi, mid]) => sprite(26, this.scale * 1.5, (g) => orb(g, 8.2, [hi, mid, mid], 2.8)));
    this.bonusSprites = {
      gold: sprite(44, this.scale * 1.3, (g) => { orb(g, 13, ['#fffbe0', '#ffcf45', '#dd8a17'], 3); this.glyph(g, '$', 15); }),
      xp: sprite(44, this.scale * 1.3, (g) => { orb(g, 13, ['#efffe9', '#7be87f', '#2a9b55'], 3); this.glyph(g, 'XP', 12); }),
    };
    this.ballSprites = BALLS.map((b) => sprite(50, this.scale * 1.2, (g) => orb(g, this.p.BALL_R - 0.5, [b.hi, b.mid, b.lo], 3)));
  }

  glyph(g, text, size) {
    g.font = `${size}px ${FONT}`;
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    g.fillStyle = INK;
    g.fillText(text, 0, 1);
  }

  paintSky() {
    const { W, H } = this.p;
    const c = document.createElement('canvas');
    c.width = this.canvas.width;
    c.height = this.canvas.height;
    const g = c.getContext('2d');
    g.scale(this.scale, this.scale);
    const base = g.createLinearGradient(0, 0, 0, H);
    [[0, '#2f1c5e'], [0.4, '#201d54'], [0.75, '#172347'], [1, '#0f1428']].forEach(([s, col]) => base.addColorStop(s, col));
    g.fillStyle = base;
    g.fillRect(0, 0, W, H);
    const glow = (x, y, r, col) => {
      const f = g.createRadialGradient(x, y, 0, x, y, r);
      f.addColorStop(0, col);
      f.addColorStop(1, 'transparent');
      g.fillStyle = f;
      g.fillRect(0, 0, W, H);
    };
    glow(170, 110, 300, 'rgba(120,70,180,.38)');
    glow(620, 520, 330, 'rgba(50,100,160,.34)');
    glow(90, 620, 260, 'rgba(70,50,140,.3)');
    glow(647, 70, 120, 'rgba(255,225,175,.42)');
    // moon
    g.beginPath();
    g.arc(647, 70, 33, 0, 7);
    const m = g.createRadialGradient(636, 58, 5, 647, 70, 36);
    m.addColorStop(0, '#fffaf0');
    m.addColorStop(1, '#f5d6a4');
    g.fillStyle = m;
    g.fill();
    g.lineWidth = 3;
    g.strokeStyle = INK;
    g.stroke();
    g.fillStyle = 'rgba(190,160,120,.55)';
    [[655, 65, 6], [643, 80, 4.5], [660, 82, 3], [634, 62, 3]].forEach(([x, y, r]) => { g.beginPath(); g.arc(x, y, r, 0, 7); g.fill(); });
    const floor = g.createLinearGradient(0, 640, 0, H);
    floor.addColorStop(0, 'transparent');
    floor.addColorStop(1, 'rgba(8,8,20,.75)');
    g.fillStyle = floor;
    g.fillRect(0, 640, W, H - 640);
    return c;
  }

  // --- events from the server ---

  addBall(b) {
    this.balls.set(b.id, { ...b, sim: new BallSim(b.seed, this.p), start: performance.now() / 1000 - b.age, trail: [], squash: 0, nx: 0, ny: 1, seen: new Map(), result: null });
  }

  landed(ev) {
    const ball = this.balls.get(ev.id);
    if (ball) ball.result = ev;
    else this.celebrate(ev);
  }

  reset() {
    for (const ball of this.balls.values()) this.burst(ball.sim.x, ball.sim.y, 10, BALLS[ball.tier].trail);
    this.balls.clear();
    this.floats = [];
    if (!calm) this.shake = 14;
    for (const peg of this.pegs) { peg.pop = 1; if (peg.i % 3 === 0) this.burst(peg.x, peg.y, 3, '255,230,150'); }
  }

  celebrate(ev) {
    const b = this.buckets[ev.bucket];
    b.v = 260 + 90 * ev.tier;
    b.glow = 1;
    const big = ev.tier > 0;
    this.floats.push({ x: b.x + rand(-22, 22), y: BUCKET.y - 14, text: '+' + num(ev.coins), size: big ? 40 : 25, color: big ? '#ffe37a' : '#fff', life: big ? 1.7 : 1.05, age: 0 });
    this.burst(b.x, BUCKET.y, big ? 34 : 7, BALLS[ev.tier].trail);
    sound.land(this.view.buckets[ev.bucket].mult, ev.tier);
    if (big && !calm) this.shake = Math.max(this.shake, 5 + ev.tier * 3);
    if (ev.up) {
      this.floats.push({ x: b.x, y: BUCKET.y - 46, text: 'LEVEL UP!', size: 22, color: '#8ff0a0', life: 1.3, age: 0 });
      this.burst(b.x, BUCKET.y + 10, 16, '140,240,160');
      sound.level();
    }
    if (this.floats.length > 40) this.floats.splice(0, this.floats.length - 40);
  }

  burst(x, y, n, rgb) {
    if (calm) n = Math.ceil(n / 4);
    for (let i = 0; i < n && this.bits.length < 350; i++) {
      const a = rand(-Math.PI, 0);
      const v = rand(60, 330);
      this.bits.push({ x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v, r: rand(2, 5.5), life: rand(0.35, 0.9), age: 0, rgb });
    }
  }

  // --- pointer helpers ---

  toBoard(clientX, clientY) {
    const r = this.canvas.getBoundingClientRect();
    return { x: ((clientX - r.left) / r.width) * this.p.W, y: ((clientY - r.top) / r.height) * this.p.H };
  }

  pegNear(clientX, clientY, reach) {
    const { x, y } = this.toBoard(clientX, clientY);
    let best = null;
    let bestD = reach;
    for (const peg of this.pegs) {
      const d = Math.hypot(peg.x - x, peg.y - y);
      if (d < bestD) { best = peg; bestD = d; }
    }
    return best;
  }

  // --- frame ---

  frame(ms) {
    requestAnimationFrame((t) => this.frame(t));
    const now = performance.now() / 1000;
    const dt = Math.min(0.05, Math.max(0, (ms - this.last) / 1000));
    this.last = ms;
    if (!this.view) return;
    this.update(now, dt);
    this.draw(now);
  }

  update(now, dt) {
    for (const ball of this.balls.values()) {
      const { sim } = ball;
      const due = ((now - ball.start) * ball.speed) / this.p.DT;
      const catchUp = due - sim.steps > 40; // tab was hidden: skip the effects
      while (sim.steps < due && !sim.done) {
        const hit = sim.step();
        if (hit >= 0 && !catchUp) this.onHit(ball, this.pegs[hit]);
      }
      ball.squash = Math.max(0, ball.squash - dt * 7);
      const mix = sim.done ? 1 : Math.min(1, Math.max(0, 1 - (sim.steps - due)));
      ball.x = sim.px + (sim.x - sim.px) * mix;
      ball.y = sim.py + (sim.y - sim.py) * mix;
      // Ease into the mouth of the bucket over the last stretch.
      const pull = Math.min(1, Math.max(0, (ball.y - 655) / 55));
      const slot = this.buckets[Math.min(this.p.BUCKETS - 1, Math.max(0, Math.floor(ball.x / (this.p.W / this.p.BUCKETS))))];
      const safe = Math.min(slot.x + 44, Math.max(slot.x - 44, ball.x));
      ball.x += (safe - ball.x) * pull * pull;
      if (sim.done) {
        ball.doneAt ??= now;
        ball.y += (now - ball.doneAt) * 420;
        if (ball.result) {
          this.balls.delete(ball.id);
          if (ball.result.bucket !== sim.bucket) console.warn('physics mismatch', ball.seed, ball.result.bucket, sim.bucket);
          if (now - ball.doneAt < 1.5) this.celebrate(ball.result);
        } else if (now - ball.doneAt > 3) this.balls.delete(ball.id);
      }
      ball.trail.push(ball.x, ball.y);
      if (ball.trail.length > 22) ball.trail.splice(0, 2);
    }
    for (const peg of this.pegs) peg.pop = Math.max(0, peg.pop - dt * 4);
    this.buckets.forEach((b, i) => {
      b.v += (-b.dip * 420 - b.v * 16) * dt;
      b.dip += b.v * dt;
      b.glow = Math.max(0, b.glow - dt * 2.5);
      const s = this.view.buckets[i];
      const target = Math.min(1, s.xp / s.need);
      if (b.lv !== s.lv) { b.fill = b.lv === undefined ? target : 0; b.lv = s.lv; }
      b.fill += (target - b.fill) * Math.min(1, dt * 9);
    });
    const live = (list) => { let n = 0; for (const o of list) { o.age += dt; if (o.age < o.life) list[n++] = o; } list.length = n; };
    live(this.bits);
    for (const o of this.bits) { o.vy += 700 * dt; o.x += o.vx * dt; o.y += o.vy * dt; }
    live(this.floats);
    live(this.rings);
    this.shake = Math.max(0, this.shake - dt * 30);
  }

  onHit(ball, peg) {
    const kind = this.view.pegs[peg.i];
    const used = ball.seen.get(peg.i) ?? 0;
    peg.pop = 1;
    ball.squash = 1;
    ball.nx = ball.sim.x - peg.x;
    ball.ny = ball.sim.y - peg.y;
    if (kind && used < this.cfg.pegHitLimit) {
      ball.seen.set(peg.i, used + 1);
      this.rings.push({ x: peg.x, y: peg.y, r: 34, age: 0, life: 0.5, rgb: kind === 'gold' ? '255,210,94' : '130,240,140' });
      if (!used) this.floats.push({ x: peg.x, y: peg.y - 18, text: kind === 'gold' ? 'VALUE UP' : 'XP UP', size: 16, color: kind === 'gold' ? '#ffe37a' : '#9df5a6', life: 0.7, age: 0 });
      this.burst(peg.x, peg.y, 8, kind === 'gold' ? '255,210,94' : '130,240,140');
      sound.bonusPeg();
    } else {
      this.rings.push({ x: peg.x, y: peg.y, r: 20, age: 0, life: 0.35, rgb: '255,255,255' });
      sound.peg(peg.row);
    }
    if (this.rings.length > 70) this.rings.shift();
  }

  stamp(s, x, y, k = 1) {
    const d = s.size * k;
    this.g.drawImage(s.c, x - d / 2, y - d / 2, d, d);
  }

  text(str, x, y, size, color, outline = size * 0.28) {
    const g = this.g;
    g.font = `${size}px ${FONT}`;
    g.lineWidth = outline;
    g.strokeStyle = INK;
    g.strokeText(str, x, y);
    g.fillStyle = color;
    g.fillText(str, x, y);
  }

  draw(now) {
    const { g, scale } = this;
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.drawImage(this.sky, 0, 0);
    const sx = this.shake ? rand(-1, 1) * this.shake * 0.5 : 0;
    const sy = this.shake ? rand(-1, 1) * this.shake * 0.5 : 0;
    g.setTransform(scale, 0, 0, scale, sx * scale, sy * scale);
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    g.lineJoin = 'round';

    g.fillStyle = '#fff';
    for (const s of this.stars) {
      const r = s.r * (0.65 + 0.35 * Math.sin(now * s.s + s.t));
      g.globalAlpha = 0.35 + 0.5 * Math.abs(Math.sin(now * s.s * 0.5 + s.t));
      g.beginPath();
      g.moveTo(s.x, s.y - r);
      g.quadraticCurveTo(s.x, s.y, s.x + r, s.y);
      g.quadraticCurveTo(s.x, s.y, s.x, s.y + r);
      g.quadraticCurveTo(s.x, s.y, s.x - r, s.y);
      g.quadraticCurveTo(s.x, s.y, s.x, s.y - r);
      g.fill();
    }
    g.globalAlpha = 1;
    this.drawArrow(now);

    for (const r of this.rings) {
      const t = r.age / r.life;
      g.beginPath();
      g.arc(r.x, r.y, 9 + (r.r - 9) * t, 0, 7);
      g.lineWidth = 4 * (1 - t) + 0.5;
      g.strokeStyle = `rgba(${r.rgb},${0.75 * (1 - t)})`;
      g.stroke();
    }
    for (const peg of this.pegs) {
      const kind = this.view.pegs[peg.i];
      const lifted = this.drag && this.drag.from === peg.i;
      if (kind && !lifted) {
        g.globalAlpha = 0.3 + 0.15 * Math.sin(now * 4 + peg.i);
        g.fillStyle = kind === 'gold' ? '#ffd25e' : '#82f08c';
        g.beginPath();
        g.arc(peg.x, peg.y, 21, 0, 7);
        g.fill();
        g.globalAlpha = 1;
        this.stamp(this.bonusSprites[kind], peg.x, peg.y, 1 + peg.pop * 0.25);
      } else {
        this.stamp(this.pegSprites[peg.row % 5], peg.x, peg.y, 1 + peg.pop * 0.35);
      }
      if (this.drag && !kind) {
        const near = this.hover === peg;
        g.beginPath();
        g.arc(peg.x, peg.y, near ? 19 : 13, 0, 7);
        g.lineWidth = near ? 4 : 1.5;
        g.strokeStyle = near ? '#fff' : 'rgba(255,255,255,.35)';
        g.stroke();
      }
    }
    for (const ball of this.balls.values()) this.drawBall(ball);
    for (const o of this.bits) {
      g.globalAlpha = 1 - o.age / o.life;
      g.fillStyle = `rgb(${o.rgb})`;
      g.beginPath();
      g.arc(o.x, o.y, o.r, 0, 7);
      g.fill();
    }
    g.globalAlpha = 1;
    this.buckets.forEach((b, i) => this.drawBucket(b, this.view.buckets[i], i));
    for (const f of this.floats) {
      const t = f.age / f.life;
      g.globalAlpha = t > 0.65 ? (1 - t) / 0.35 : 1;
      const pop = t < 0.12 ? 0.5 + (t / 0.12) * 0.65 : t < 0.2 ? 1.15 - ((t - 0.12) / 0.08) * 0.15 : 1;
      this.text(f.text, f.x, f.y - 62 * (1 - (1 - t) ** 2), f.size * pop, f.color);
    }
    g.globalAlpha = 1;
  }

  drawArrow(now) {
    const { g } = this;
    const ready = this.view.free > 0;
    const y = 12 + (ready && !calm ? Math.sin(now * 5) * 4 : 0);
    g.globalAlpha = ready ? 1 : 0.35;
    g.beginPath();
    [[-15, 0], [15, 0], [15, 16], [23, 16], [0, 35], [-23, 16], [-15, 16]].forEach(([dx, dy], i) => g[i ? 'lineTo' : 'moveTo'](this.p.W / 2 + dx, y + dy));
    g.closePath();
    g.fillStyle = '#fff';
    g.fill();
    g.lineWidth = 3.5;
    g.strokeStyle = INK;
    g.stroke();
    g.globalAlpha = 1;
  }

  drawBall(ball) {
    const { g } = this;
    const look = BALLS[ball.tier];
    const n = ball.trail.length / 2;
    for (let i = 0; i < n - 1; i++) {
      const t = (i + 1) / n;
      g.fillStyle = `rgba(${look.trail},${t * 0.2})`;
      g.beginPath();
      g.arc(ball.trail[i * 2], ball.trail[i * 2 + 1], this.p.BALL_R * (0.25 + t * 0.6), 0, 7);
      g.fill();
    }
    if (ball.tier) {
      g.fillStyle = `rgba(${look.trail},.25)`;
      g.beginPath();
      g.arc(ball.x, ball.y, 30, 0, 7);
      g.fill();
    }
    const angle = Math.atan2(ball.ny, ball.nx);
    const s = ball.squash * 0.16;
    g.save();
    g.translate(ball.x, ball.y);
    g.rotate(angle);
    g.scale(1 - s, 1 + s);
    g.rotate(-angle);
    this.stamp(this.ballSprites[ball.tier], 0, 0);
    g.restore();
    const label = num(ball.value);
    this.text(label, ball.x, ball.y + 1, label.length < 3 ? 18 : label.length < 5 ? 14 : 11, '#fff', 4);
  }

  drawBucket(b, s, i) {
    const { g } = this;
    const [hi, mid, dark] = CARDS[[1.5, 1, 0.5, 1, 1.5][i]];
    const x = b.x - BUCKET.w / 2;
    const y = BUCKET.y + b.dip;
    const box = (bx, by, w, h, r, fill) => { g.beginPath(); g.roundRect(bx, by, w, h, r); g.fillStyle = fill; g.fill(); };
    box(x - 2, y - 2, BUCKET.w + 4, BUCKET.h + 5, 14, INK);
    const face = g.createLinearGradient(0, y, 0, y + BUCKET.h);
    face.addColorStop(0, hi);
    face.addColorStop(0.5, mid);
    face.addColorStop(1, mid);
    box(x, y, BUCKET.w, BUCKET.h, 12, face);
    box(x, y + 28, BUCKET.w, 33, 9, INK);
    box(x + 2, y + 31, BUCKET.w - 4, 27, 7, dark);
    const w = (BUCKET.w - 6) * b.fill;
    if (w > 1) {
      const bar = g.createLinearGradient(0, y + 32, 0, y + 57);
      bar.addColorStop(0, '#b4f5b0');
      bar.addColorStop(0.45, '#6bdc78');
      bar.addColorStop(1, '#46b45d');
      box(x + 3, y + 32, w, 25, Math.min(6, w / 2), bar);
    }
    if (b.glow > 0) {
      g.globalAlpha = b.glow * 0.55;
      box(x, y, BUCKET.w, BUCKET.h, 12, '#fff');
      g.globalAlpha = 1;
    }
    const mult = s.mult >= 1000 ? num(s.mult) : s.mult % 1 ? s.mult.toFixed(2) : String(s.mult);
    this.text(mult + 'X', b.x, y + 14, 26 + b.glow * 5, '#ffd84f', 7);
    this.text('LV ' + s.lv, b.x, y + 45, 19, '#fff', 5);
  }
}
