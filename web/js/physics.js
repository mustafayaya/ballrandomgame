// Mirror of server/game/physics.py. Change both together; tests/test_parity.py checks them.
// Constants arrive from the server in the hello message, so they live in one place.

export class Rng {
  constructor(seed) { this.a = seed >>> 0; }
  next() {
    this.a = (this.a + 0x6d2b79f5) >>> 0;
    let t = this.a;
    t = Math.imul(t ^ (t >>> 15), t | 1) >>> 0;
    t = (t ^ (t + (Math.imul(t ^ (t >>> 7), t | 61) >>> 0))) >>> 0;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  }
}

export const pegIndex = (row, col) => (row * (row + 3)) / 2 + col;

export function pegPositions(p) {
  const out = [];
  for (let row = 0; row < p.ROWS; row++) {
    const left = p.W / 2 - ((row + 1) * p.PEG_DX) / 2;
    for (let col = 0; col <= row + 1; col++) {
      out.push({ i: pegIndex(row, col), row, col, x: left + col * p.PEG_DX, y: p.PEG_Y0 + row * p.PEG_DY });
    }
  }
  return out;
}

export class BallSim {
  constructor(seed, p) {
    this.p = p;
    this.rng = new Rng(seed);
    this.x = p.W / 2 + (this.rng.next() - 0.5) * p.SPAWN_JITTER;
    this.y = p.SPAWN_Y;
    this.vx = 0;
    this.vy = 0;
    this.px = this.x;
    this.py = this.y;
    this.steps = 0;
  }

  get done() { return !(this.y < this.p.LAND_Y && this.steps < this.p.MAX_STEPS); }

  get bucket() {
    const { W, BUCKETS } = this.p;
    return Math.min(BUCKETS - 1, Math.max(0, Math.floor(this.x / (W / BUCKETS))));
  }

  // Advance one fixed step. Returns the peg index on a real hit, otherwise -1.
  step() {
    const p = this.p;
    this.px = this.x;
    this.py = this.y;
    this.steps++;
    this.vy += p.G * p.DT;
    this.x += this.vx * p.DT;
    this.y += this.vy * p.DT;
    if (this.x < p.BALL_R) {
      this.x = p.BALL_R;
      this.vx = -this.vx * p.WALL_BOUNCE;
    } else if (this.x > p.W - p.BALL_R) {
      this.x = p.W - p.BALL_R;
      this.vx = -this.vx * p.WALL_BOUNCE;
    }
    const row = Math.floor((this.y - p.PEG_Y0) / p.PEG_DY + 0.5);
    if (row < 0 || row >= p.ROWS) return -1;
    const left = p.W / 2 - ((row + 1) * p.PEG_DX) / 2;
    const col = Math.floor((this.x - left) / p.PEG_DX + 0.5);
    if (col < 0 || col > row + 1) return -1;
    const dx = this.x - (left + col * p.PEG_DX);
    const dy = this.y - (p.PEG_Y0 + row * p.PEG_DY);
    const reach = p.BALL_R + p.PEG_R;
    const d2 = dx * dx + dy * dy;
    if (d2 >= reach * reach || d2 === 0) return -1;
    const d = Math.sqrt(d2);
    const nx = dx / d;
    const ny = dy / d;
    this.x += nx * (reach - d);
    this.y += ny * (reach - d);
    const vn = this.vx * nx + this.vy * ny;
    if (vn >= 0) return -1;
    this.vx -= (1 + p.BOUNCE) * vn * nx;
    this.vy -= (1 + p.BOUNCE) * vn * ny;
    this.vx += (this.rng.next() - 0.5) * p.SCATTER;
    return -vn > p.HIT_V ? pegIndex(row, col) : -1;
  }
}
