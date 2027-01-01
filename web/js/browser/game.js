// The game rules for the version without a server. Mirrors server/game/session.py and
// plugins/achievements.py; tests/test_browser.py plays both and compares every number.
import { BallSim, pegIndex } from '../physics.js';
import { RULES } from './rules.js';

export class Reject extends Error {}

const { config: CFG, upgrades: UP } = RULES;
const P = CFG.physics;
const PEG_COUNT = pegIndex(P.ROWS, 0);
const FLUSH_SECONDS = 0.03;
const MAX_EXTRA_BALLS = 60;

const GOAL_TESTS = {
  first_drop: (g) => g.state.landed >= 1,
  hundred: (g) => g.state.landed >= 100,
  ten_k: (g) => g.state.landed >= 10000,
  edge: (g, ball) => ball && (ball.bucket === 0 || ball.bucket === 4),
  rich: (g) => g.state.run >= 1e3,
  million: (g) => g.state.run >= 1e6,
  trillion: (g) => g.state.run >= 1e12,
  all_five: (g) => g.state.buckets.every(([lv]) => lv >= 5),
  tier_two: (g, ball) => ball && ball.tier >= 2,
  cashout: (g) => g.state.layers.cashout.times > 0,
  invest: (g) => g.milestones > 0,
  ascend: (g) => g.state.layers.ascend.times > 0,
  supreme: (g) => g.state.layers.supreme.times > 0,
};

export const browserEnv = {
  now: () => Date.now() / 1000,
  clock: () => performance.now() / 1000,
  later: (fn, seconds) => setTimeout(fn, seconds * 1000),
  cancel: (timer) => clearTimeout(timer),
  seed: () => crypto.getRandomValues(new Uint32Array(1))[0],
  chance: (p) => Math.random() < p,
};

function simulate(seed) {
  const sim = new BallSim(seed, P);
  const hits = [];
  while (!sim.done) {
    const peg = sim.step();
    if (peg >= 0) hits.push(peg);
  }
  return { steps: sim.steps, bucket: sim.bucket, hits };
}

export function freshState(now) {
  return {
    v: 1, coins: 0, run: 0, lifetime: 0, landed: 0,
    up: {}, buckets: RULES.bucketBase.map(() => [0, 0]),
    layers: Object.fromEntries(CFG.layers.map((l) => [l.id, { have: 0, earned: 0, times: 0 }])),
    fund: 0, pegs: {}, auto: true, autobuy: true,
    bonus_at: 0, boost: { mult: 1, until: 0 }, last_seen: now, ext: {},
  };
}

export class Game {
  constructor(saved, send, env = browserEnv) {
    this.env = env;
    this.send = send;
    this.state = { ...freshState(env.now()), ...saved };
    this.balls = new Map();
    this.running = false;
    this.outbox = [];
    this.flushTimer = this.autoTimer = this.buyTimer = null;
    this.ballSeq = 0;
    this.autoNext = 0;
    this.autoWaiting = false;
  }

  // --- numbers ---

  level(id) { return this.state.up[id] ?? 0; }
  val(id) { return UP[id].value[this.level(id)]; }
  cost(id, level) { return UP[id].cost[level]; }
  get ballCap() { return this.val('ball_count') + this.val('sp_balls'); }
  get milestones() { return CFG.milestones.filter((m) => this.state.fund >= m.at).length; }
  get speed() { return Math.sqrt(this.val('ball_weight')) * this.val('st_speed'); }
  get investOpen() { return Object.values(this.state.layers).some((l) => l.times); }

  get income() {
    const { boost } = this.state;
    const live = boost.until > this.env.now() ? boost.mult : 1;
    return this.val('sp_income') * this.val('st_income') * this.val('cr_income') * (1 + CFG.milestoneIncome * this.milestones) * live;
  }

  bucketMult(i) { return RULES.bucketBase[i] * (1 + this.val('sp_buckets') * this.state.buckets[i][0]); }

  coinsPerSecond() {
    const rate = Math.min(1 / this.val('auto_drop'), (this.ballCap * this.speed) / RULES.fallSeconds);
    const mult = RULES.bucketOdds.reduce((sum, odds, i) => sum + odds * this.bucketMult(i), 0);
    return rate * mult * this.val('ball_value') * this.income;
  }

  // --- balls ---

  inFlight() {
    let n = 0;
    for (const b of this.balls.values()) n += !b.extra;
    return n;
  }

  drop(tier = 0, extra = false) {
    if (extra) {
      if (this.balls.size - this.inFlight() >= MAX_EXTRA_BALLS) throw new Reject('Too many bonus balls on the board');
    } else if (this.inFlight() >= this.ballCap) {
      throw new Reject('All balls are on the board');
    }
    if (!extra && this.env.chance(this.val('sp_luck'))) tier = Math.max(tier, 1);
    const seed = this.env.seed();
    const path = simulate(seed);
    const { speed } = this;
    const ball = {
      id: ++this.ballSeq, seed, tier, extra, speed, path,
      value: this.val('ball_value') * CFG.tiers[tier].mult,
      born: this.env.clock(),
      pegs: { ...this.state.pegs }, // frozen at drop time, so moving one mid-fall changes nothing
    };
    this.balls.set(ball.id, ball);
    ball.timer = this.env.later(() => this.land(ball.id), (path.steps * P.DT) / speed);
    this.push({ t: 'ball', ...this.ballView(ball) });
    return ball;
  }

  ballView({ id, seed, tier, speed, value, born }) { return { id, seed, tier, speed, value, age: this.env.clock() - born }; }

  land(id) {
    const ball = this.balls.get(id);
    if (!ball) return;
    this.balls.delete(id);
    this.env.cancel(ball.timer);
    const { bucket, hits } = ball.path;
    const used = {};
    let gold = 0;
    let xpHits = 0;
    for (const peg of hits) {
      const kind = ball.pegs[peg];
      if (!kind || (used[peg] ?? 0) >= CFG.pegHitLimit) continue;
      used[peg] = (used[peg] ?? 0) + 1;
      if (kind === 'gold') gold++;
      else xpHits++;
    }
    const power = this.val('st_pegs');
    const mult = this.bucketMult(bucket);
    const coins = ball.value * mult * this.income * (1 + RULES.pegGold * power) ** gold;
    const xp = this.val('ball_xp') * this.val('sp_xp') * (1 + RULES.pegXp * power * xpHits);
    this.earn(coins);
    this.state.landed++;
    const slot = this.state.buckets[bucket];
    const before = slot[0];
    slot[1] += xp;
    while (slot[1] >= RULES.bucketXp[slot[0]]) {
      slot[1] -= RULES.bucketXp[slot[0]];
      slot[0]++;
    }
    this.push({ t: 'landed', id, bucket, coins, xp, tier: ball.tier, up: slot[0] - before, mult });
    this.checkGoals({ bucket, tier: ball.tier });
    if (this.autoWaiting) this.autoTick();
  }

  earn(coins) {
    for (const key of ['coins', 'run', 'lifetime']) this.state[key] = Math.min(this.state[key] + coins, 1e300);
  }

  settle() { for (const id of [...this.balls.keys()]) this.land(id); }

  clearBalls() {
    for (const b of this.balls.values()) this.env.cancel(b.timer);
    this.balls.clear();
  }

  checkGoals(ball) {
    const done = (this.state.ext.achievements ??= {});
    for (const { id, name } of RULES.goals) {
      if (done[id] || !GOAL_TESTS[id](this, ball)) continue;
      done[id] = Math.floor(this.env.now());
      this.push({ t: 'toast', text: `Achievement: ${name}`, icon: 'trophy' });
    }
  }

  // --- timers ---

  start() {
    this.running = true;
    this.scheduleAuto();
    this.buyTimer = this.env.later(() => this.autobuy(), 1);
  }

  stop() {
    this.running = false;
    for (const t of [this.autoTimer, this.buyTimer, this.flushTimer]) this.env.cancel(t);
    this.autoTimer = this.buyTimer = this.flushTimer = null;
    this.autoWaiting = false; // before settling, or a landing would drop the next ball
    this.settle();
    this.outbox = [];
    this.state.last_seen = this.env.now();
  }

  scheduleAuto() {
    this.env.cancel(this.autoTimer);
    this.autoTimer = null;
    this.autoWaiting = false;
    if (!this.running || !this.state.auto) return;
    const period = this.val('auto_drop');
    this.autoNext = this.env.clock() + period;
    this.autoTimer = this.env.later(() => this.autoTick(), period);
  }

  autoTick() {
    this.autoTimer = null;
    if (this.inFlight() >= this.ballCap) {
      this.autoWaiting = true; // land() calls back as soon as a ball frees up
      return this.touch();
    }
    this.scheduleAuto();
    this.drop();
  }

  autobuy() {
    this.buyTimer = this.env.later(() => this.autobuy(), 1);
    if (!this.level('st_auto') || !this.state.autobuy) return;
    for (let i = 0; i < 25; i++) {
      const offers = CFG.run.filter((u) => this.level(u.id) < u.max).map((u) => ({ id: u.id, cost: this.cost(u.id, this.level(u.id)) }));
      const best = offers.sort((a, b) => a.cost - b.cost || (a.id < b.id ? -1 : 1))[0];
      if (!best || best.cost > this.state.coins) break;
      this.actBuy({ id: best.id });
    }
  }

  // --- player actions ---

  act(msg) {
    const actions = {
      drop: () => this.drop(),
      auto: () => { this.state.auto = !!msg.on; this.scheduleAuto(); },
      autobuy: () => { this.state.autobuy = !!msg.on; },
      bonus: () => this.actBonus(),
      buy: () => this.actBuy(msg),
      invest: () => this.actInvest(msg),
      peg: () => this.actPeg(msg),
      prestige: () => this.actPrestige(msg),
    };
    if (!Object.hasOwn(actions, msg.t)) throw new Reject('Unknown action');
    actions[msg.t]();
    this.touch();
  }

  actBonus() {
    const now = this.env.now();
    if (now < this.state.bonus_at) throw new Reject('Bonus ball is still charging');
    this.drop(this.val('sp_bonus'), true);
    this.state.bonus_at = now + CFG.bonusCooldown;
  }

  wallet(layer) { return layer ? [this.state.layers[layer], 'have'] : [this.state, 'coins']; }

  // [levels, total cost] for up to `want` levels the player can afford.
  quote(id, want) {
    const [purse, key] = this.wallet(UP[id].layer);
    const level = this.level(id);
    let total = 0;
    let n = 0;
    while (n < want && level + n < UP[id].max) {
      const cost = this.cost(id, level + n);
      if (total + cost > purse[key]) break;
      total += cost;
      n++;
    }
    return [n, total];
  }

  actBuy({ id, max }) {
    if (!Object.hasOwn(UP, id)) throw new Reject('Unknown upgrade');
    const { layer, max: top } = UP[id];
    if (this.level(id) >= top) throw new Reject('Already at max level');
    const [n, total] = this.quote(id, max ? top : 1);
    if (!n) throw new Reject('Not enough ' + (layer ? CFG.layers.find((l) => l.id === layer).currency : 'coins'));
    const [purse, key] = this.wallet(layer);
    purse[key] -= total;
    this.state.up[id] = this.level(id) + n;
    if (id === 'auto_drop') this.scheduleAuto();
    else if ((id === 'ball_count' || id === 'sp_balls') && this.autoWaiting) this.autoTick();
    this.push({ t: 'bought', id, n });
  }

  actInvest({ share = 1 }) {
    if (!this.investOpen) throw new Reject('Cash out once to start investing');
    if (![0.1, 0.5, 1].includes(share)) throw new Reject('Invalid amount');
    const amount = Math.floor(this.state.coins * share);
    if (amount < 1) throw new Reject('Not enough coins');
    const before = this.milestones;
    this.state.coins -= amount;
    this.state.fund += amount;
    for (let i = before; i < this.milestones; i++) {
      this.push({ t: 'milestone', kind: CFG.milestones[i].kind });
      this.checkGoals();
    }
  }

  // Move a bonus peg: {kind, from?: index, to?: index}. No `to` takes it off the board.
  actPeg({ kind, from = null, to = null }) {
    const { pegs } = this.state;
    if (!Object.hasOwn(CFG.pegKinds, kind)) throw new Reject('Unknown peg');
    for (const spot of [from, to]) {
      if (spot !== null && !(Number.isInteger(spot) && spot >= 0 && spot < PEG_COUNT)) throw new Reject('Not a peg');
    }
    if (from !== null && pegs[from] !== kind) throw new Reject('That bonus peg has moved');
    if (to !== null && to !== from && pegs[to]) throw new Reject('That peg already has a bonus');
    if (to !== null && from === null) {
      const owned = CFG.milestones.slice(0, this.milestones).filter((m) => m.kind === kind).length;
      if (Object.values(pegs).filter((k) => k === kind).length >= owned) throw new Reject('No spare peg of that kind');
    }
    if (from !== null) delete pegs[from];
    if (to !== null) pegs[to] = kind;
  }

  prestigeGain(id) {
    const { run, layers } = this.state;
    const [amount, mult] = {
      cashout: [run, this.val('st_sp')],
      ascend: [layers.cashout.earned, this.val('cr_stars')],
      supreme: [layers.ascend.earned, 1],
    }[id];
    const { threshold, exponent, scale } = RULES.gain[id];
    return amount < threshold ? 0 : Math.floor(scale * (amount / threshold) ** exponent * mult);
  }

  actPrestige({ layer: id }) {
    const depth = CFG.layers.findIndex((l) => l.id === id);
    if (depth < 0) throw new Reject('Unknown prestige');
    const layer = CFG.layers[depth];
    const gain = this.prestigeGain(id);
    if (gain < 1) throw new Reject(`Needs ${layer.threshold.toLocaleString('en-US')} ${layer.source}`);
    const st = this.state;
    for (const lower of CFG.layers.slice(0, depth)) {
      Object.assign(st.layers[lower.id], { have: 0, earned: 0 });
      lower.shop.forEach((u) => delete st.up[u.id]);
    }
    CFG.run.forEach((u) => delete st.up[u.id]);
    if (id === 'supreme') Object.assign(st, { fund: 0, pegs: {} });
    const mine = st.layers[id];
    mine.have += gain;
    mine.earned += gain;
    mine.times++;
    st.coins = this.val('sp_start');
    st.run = 0;
    st.buckets = RULES.bucketBase.map(() => [this.val('cr_buckets'), 0]);
    this.clearBalls();
    this.scheduleAuto();
    this.push({ t: 'reset', layer: id, gain });
    this.checkGoals();
  }

  // --- time away ---

  // Browsers all but stop timers in a hidden tab, so the game pauses there and pays for the
  // time on return: in full if auto drop was running, at the offline rate if the page was closed.
  welcomeBack(tabStayedOpen = false) {
    const now = this.env.now();
    const seconds = now - this.state.last_seen;
    this.state.last_seen = now;
    const full = tabStayedOpen && this.state.auto;
    if (!this.state.landed || seconds <= 0 || (seconds < 60 && !full)) return null;
    const coins = this.coinsPerSecond() * Math.min(seconds, RULES.offlineCap) * (full ? 1 : RULES.offlineRate);
    this.earn(coins);
    return seconds < 60 ? null : { coins, seconds };
  }

  // --- what the page draws ---

  view() {
    const st = this.state;
    const now = this.env.now();
    const up = {};
    for (const id in UP) {
      const lv = this.level(id);
      up[id] = { lv, cur: UP[id].value[lv] };
      if (lv >= UP[id].max) continue;
      const [maxN, maxCost] = this.quote(id, UP[id].max);
      Object.assign(up[id], { next: UP[id].value[lv + 1], cost: this.cost(id, lv), maxN, maxCost });
    }
    const owned = {};
    for (const { kind } of CFG.milestones.slice(0, this.milestones)) owned[kind] = (owned[kind] ?? 0) + 1;
    const done = st.ext.achievements ?? {};
    return {
      coins: st.coins, run: st.run, lifetime: st.lifetime, landed: st.landed,
      cps: this.coinsPerSecond(), cap: this.ballCap, free: Math.max(0, this.ballCap - this.inFlight()),
      auto: {
        on: st.auto, period: this.val('auto_drop'), waiting: this.autoWaiting,
        left: this.autoTimer !== null ? Math.max(0, this.autoNext - this.env.clock()) : 0,
      },
      buckets: st.buckets.map(([lv, xp], i) => ({ lv, xp, need: RULES.bucketXp[lv], mult: this.bucketMult(i) })),
      up,
      layers: Object.fromEntries(CFG.layers.map((l) => [l.id, { ...st.layers[l.id], gain: this.prestigeGain(l.id) }])),
      invest: { open: this.investOpen, fund: st.fund, reached: this.milestones, owned },
      pegs: { ...st.pegs }, autobuy: st.autobuy,
      bonus: { tier: this.val('sp_bonus'), left: Math.max(0, st.bonus_at - now) },
      boost: { mult: st.boost.mult, left: Math.max(0, st.boost.until - now) },
      x: { achievements: RULES.goals.map(({ id, name, how }) => ({ name, how, done: id in done })) },
    };
  }

  hello(away) { return { t: 'hello', cfg: CFG, s: this.view(), balls: [...this.balls.values()].map((b) => this.ballView(b)), away }; }

  push(event) {
    this.outbox.push(event);
    this.touch();
  }

  touch() {
    if (!this.running || this.flushTimer !== null) return;
    this.flushTimer = this.env.later(() => {
      this.flushTimer = null;
      const ev = this.outbox;
      this.outbox = [];
      this.send({ t: 'frame', ev, s: this.view() });
    }, FLUSH_SECONDS);
  }
}
