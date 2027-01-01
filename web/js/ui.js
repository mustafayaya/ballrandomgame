// The panels around the board. DOM is built once from the server's config, then only changed text is touched.
import { duration, num, roman, value } from './format.js';
import { icon } from './icons.js';
import { sound } from './audio.js';

export const $ = (id) => document.getElementById(id);

export function el(tag, cls, ...kids) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  node.append(...kids);
  return node;
}
const iconEl = (name, cls) => { const n = el('span', cls); n.innerHTML = icon(name); return n; };
const put = (node, text) => { if (node.textContent !== text) node.textContent = text; };
const attr = (node, key, val) => { if (node.getAttribute(key) !== String(val)) node.setAttribute(key, val); };

// Press and hold repeats, so buying many levels does not need many clicks.
export function hold(button, fn, every = 130) {
  let timer;
  const stop = () => clearTimeout(timer);
  button.addEventListener('pointerdown', (e) => {
    if (e.button) return;
    fn();
    const again = () => { fn(); timer = setTimeout(again, every); };
    timer = setTimeout(again, 380);
  });
  for (const ev of ['pointerup', 'pointerleave', 'pointercancel']) button.addEventListener(ev, stop);
  button.addEventListener('contextmenu', (e) => e.preventDefault());
  button.addEventListener('click', (e) => { if (e.detail === 0) fn(); }); // keyboard
}

export class UI {
  constructor(net) {
    this.net = net;
    this.max = false;
    this.rows = {};
    this.shown = 0;
    this.stamp = 0;
    this.confirm = null;
  }

  build(cfg) {
    if (this.cfg) return;
    this.cfg = cfg;
    this.pages = {};
    this.tabs = {};
    const upgrades = this.page('upgrades', 'Upgrades');
    const x1 = el('button', '', 'x1');
    const mx = el('button', '', 'MAX');
    const pick = (max) => { this.max = max; attr(x1, 'aria-pressed', !max); attr(mx, 'aria-pressed', max); this.render(this.s); };
    x1.onclick = () => pick(false);
    mx.onclick = () => pick(true);
    attr(x1, 'aria-pressed', true);
    attr(mx, 'aria-pressed', false);
    this.autobuy = el('button', '', 'Autobuyer: on');
    this.autobuy.onclick = () => this.net.send('autobuy', { on: !this.s.autobuy });
    this.autobuyBox = el('div', 'seg', this.autobuy);
    upgrades.append(el('div', 'per', el('span', '', 'Buy per tap'), this.autobuyBox, el('div', 'seg', x1, mx)));
    cfg.run.forEach((u) => upgrades.append(this.row(u)));

    const [cashout, ascend, supreme] = cfg.layers;
    this.layerPage(cashout);
    this.investPage();
    this.layerPage(ascend);
    this.layerPage(supreme);
    this.show('upgrades');
  }

  page(id, title) {
    const page = el('div', 'page');
    const tab = el('button', '', title);
    attr(tab, 'role', 'tab');
    tab.onclick = () => this.show(id);
    $('tabs').append(tab);
    $('pages').append(page);
    this.pages[id] = page;
    this.tabs[id] = tab;
    return page;
  }

  show(id) {
    this.confirm = null;
    for (const key in this.pages) {
      this.pages[key].hidden = key !== id;
      attr(this.tabs[key], 'aria-selected', key === id);
    }
    $('pages').scrollTop = 0;
    if (this.s) this.render(this.s);
  }

  row(u) {
    const level = el('small');
    const delta = el('div', 'delta');
    const buy = el('button', 'buy');
    const price = document.createTextNode('');
    const extra = el('small');
    buy.append(price, extra);
    const row = el('div', 'row', iconEl(u.icon, 'tile'), el('div', '', el('div', 'name', u.name, level), el('div', 'desc', u.desc), delta), buy);
    hold(buy, () => {
      if (buy.getAttribute('aria-disabled') === 'true') return sound.nope();
      this.net.send('buy', { id: u.id, max: this.max });
    });
    attr(buy, 'aria-label', `Buy ${u.name}`);
    this.rows[u.id] = { u, row, level, delta, buy, price, extra };
    return row;
  }

  bought(id) {
    const { row } = this.rows[id];
    row.classList.remove('flash');
    void row.offsetWidth;
    row.classList.add('flash');
    sound.buy();
  }

  layerPage(layer) {
    const page = this.page(layer.id, layer.name);
    const gain = el('div', 'gain');
    const have = el('div', 'have');
    const fill = el('i');
    const text = el('span');
    const go = el('button', 'big pink');
    go.onclick = () => {
      if (go.getAttribute('aria-disabled') === 'true') return sound.nope();
      if (this.confirm !== layer.id) {
        this.confirm = layer.id;
        setTimeout(() => { this.confirm = null; this.render(this.s); }, 4000);
        return this.render(this.s);
      }
      this.confirm = null;
      this.net.send('prestige', { layer: layer.id });
    };
    page.append(el('div', 'hero', el('h2', '', layer.name), el('p', '', layer.blurb), gain, el('div', 'meter', fill, text), go, have));
    layer.shop.forEach((u) => page.append(this.row(u)));
    this[layer.id] = { layer, gain, have, fill, text, go };
  }

  investPage() {
    const page = this.page('invest', 'Invest');
    const fill = el('i');
    const text = el('span');
    const total = el('div', 'gain');
    const buttons = [['10%', 0.1], ['50%', 0.5], ['ALL', 1]].map(([label, share]) => {
      const b = el('button', 'buy', label);
      b.onclick = () => this.net.send('invest', { share });
      attr(b, 'aria-label', `Invest ${label} of your coins`);
      return b;
    });
    const stones = el('div', 'stones');
    this.stones = this.cfg.milestones.map((m) => {
      const dot = el('u', 'k-' + m.kind);
      const stone = el('div', 'stone', dot, el('b', '', num(m.at)), el('div', '', this.cfg.pegKinds[m.kind].name));
      stones.append(stone);
      return stone;
    });
    const note = el('p', 'note');
    this.invest = { fill, text, total, buttons, note };
    page.append(
      el('div', 'hero', el('h2', '', 'Invest'),
        el('p', '', `Put coins in for good. Every milestone adds ${this.cfg.milestoneIncome * 100}% income and a bonus peg you can drag onto the board.`),
        total, el('div', 'meter', fill, text), el('div', 'thirds', ...buttons), note),
      stones,
      el('p', 'note', Object.values(this.cfg.pegKinds).map((k) => `${k.name}: ${k.desc}`).join('. ') + `. Up to ${this.cfg.pegHitLimit} hits per ball.`));
  }

  // --- state ---

  render(s) {
    this.s = s;
    this.stamp = performance.now();
    put($('cps'), `${num(s.cps)} / sec`);
    put($('free'), `${s.free}/${s.cap}`);
    attr($('btn-drop'), 'aria-disabled', !s.free);
    const autoIcon = s.auto.on ? 'pause' : 'play';
    if (this.autoIcon !== autoIcon) {
      this.autoIcon = autoIcon;
      $('btn-auto').innerHTML = icon(autoIcon);
      attr($('btn-auto'), 'aria-label', s.auto.on ? 'Pause auto drop' : 'Resume auto drop');
    }
    document.querySelector('.track').classList.toggle('waiting', s.auto.waiting);
    for (const id in this.rows) this.renderRow(this.rows[id], s.up[id]);
    this.autobuyBox.hidden = !s.up.st_auto.lv;
    put(this.autobuy, `Autobuyer: ${s.autobuy ? 'on' : 'off'}`);
    this.cfg.layers.forEach((l, i) => this.renderLayer(this[l.id], s, i));
    this.renderInvest(s);
    this.renderSpares(s);
  }

  renderRow({ u, row, level, delta, buy, price, extra }, o) {
    if (row.parentNode.hidden) return;
    put(level, o.next === undefined ? 'MAX' : `Lv ${o.lv}`);
    const key = `${o.cur}|${o.next}`;
    if (delta.dataset.k !== key) {
      delta.dataset.k = key;
      delta.replaceChildren(value(o.cur, u.fmt), ...(o.next === undefined ? [] : [' → ', el('em', '', value(o.next, u.fmt))]));
    }
    if (o.next === undefined) {
      price.data = 'MAX';
      put(extra, '');
      return attr(buy, 'aria-disabled', true);
    }
    const many = this.max && o.maxN > 0;
    const label = num(many ? o.maxCost : o.cost);
    if (price.data !== label) price.data = label;
    put(extra, many ? `+${o.maxN} level${o.maxN > 1 ? 's' : ''}` : '');
    attr(buy, 'aria-disabled', o.maxN < 1);
  }

  renderLayer(v, s, i) {
    const { layer } = v;
    const mine = s.layers[layer.id];
    const measured = [s.run, s.layers.cashout.earned, s.layers.ascend.earned][i];
    const ready = mine.gain > 0;
    const canShop = layer.shop.some((u) => s.up[u.id].maxN > 0);
    this.tabs[layer.id].classList.toggle('ready', canShop || (ready && !mine.times));
    this.tabs[layer.id].classList.toggle('locked', !ready && !mine.times);
    if (this.pages[layer.id].hidden) return;
    put(v.gain, `+${num(mine.gain)} ${layer.currency}`);
    put(v.have, `You have ${num(mine.have)} ${layer.currency}`);
    const t = Math.min(1, measured / layer.threshold);
    v.fill.style.transform = `scaleX(${t})`;
    put(v.text, `${num(measured)} / ${num(layer.threshold)} ${layer.source}`);
    attr(v.go, 'aria-disabled', !ready);
    put(v.go, this.confirm === layer.id ? 'RESET THIS RUN?' : layer.name.toUpperCase());
  }

  renderInvest(s) {
    const { fill, text, total, buttons, note } = this.invest;
    this.tabs.invest.classList.toggle('locked', !s.invest.open);
    if (this.pages.invest.hidden) return;
    const next = this.cfg.milestones[s.invest.reached];
    const prev = this.cfg.milestones[s.invest.reached - 1]?.at ?? 0;
    put(total, num(s.invest.fund));
    fill.style.transform = `scaleX(${next ? (s.invest.fund - prev) / (next.at - prev) : 1})`;
    put(text, next ? `Next milestone at ${num(next.at)}` : 'Every milestone reached');
    buttons.forEach((b) => attr(b, 'aria-disabled', !s.invest.open || s.coins < 1));
    put(note, s.invest.open ? '' : 'Cash out once to start investing.');
    note.hidden = s.invest.open;
    this.stones.forEach((n, i) => n.classList.toggle('got', i < s.invest.reached));
  }

  renderSpares(s) {
    const placed = {};
    for (const kind of Object.values(s.pegs)) placed[kind] = (placed[kind] ?? 0) + 1;
    const spare = Object.entries(s.invest.owned).map(([kind, n]) => [kind, n - (placed[kind] ?? 0)]).filter(([, n]) => n > 0);
    const key = JSON.stringify(spare);
    if (key === this.spareKey) return;
    this.spareKey = key;
    $('spares').replaceChildren(...spare.map(([kind, n]) => {
      const b = el('button', `spare k-${kind}`, kind === 'gold' ? '$' : 'XP', el('i', '', String(n)));
      b.dataset.kind = kind;
      b.title = `Drag onto a peg. ${this.cfg.pegKinds[kind].desc}`;
      return b;
    }));
  }

  // Things that move between server frames.
  tick() {
    const s = this.s;
    if (!s) return;
    const passed = (performance.now() - this.stamp) / 1000;
    const gap = s.coins - this.shown;
    this.shown = Math.abs(gap) < Math.max(0.005, s.coins * 1e-4) ? s.coins : this.shown + gap * 0.22;
    put($('coins'), num(this.shown));
    const { auto } = s;
    const t = !auto.on ? 0 : auto.waiting ? 1 : 1 - Math.max(0, auto.left - passed) / auto.period;
    $('auto-fill').style.transform = `scaleX(${Math.min(1, Math.max(0, t))})`;
    const wait = Math.max(0, s.bonus.left - passed);
    attr($('btn-bonus'), 'aria-disabled', wait > 0);
    document.querySelector('.charge').style.transform = `scaleX(${Math.min(1, wait / this.cfg.bonusCooldown)})`;
    put($('bonus-label'), wait > 0 ? `CHARGING ${Math.ceil(wait)}S` : `DROP TIER ${roman(s.bonus.tier)} BALL`);
    const boost = s.boost.left - passed;
    $('boost').hidden = boost <= 0;
    if (boost > 0) put($('boost'), `x${num(s.boost.mult)} for ${duration(boost)}`);
  }

  // --- messages ---

  toast(text, name = 'bell', bad = false) {
    const box = $('toasts');
    const node = el('div', 'toast' + (bad ? ' bad' : ''), iconEl(name), text);
    box.append(node);
    while (box.children.length > 3) box.firstChild.remove();
    setTimeout(() => node.remove(), 3700);
  }

  dialog(title, ...body) {
    put($('dlg-title'), title);
    $('dlg-body').replaceChildren(...body);
    if (!$('dlg').open) $('dlg').showModal();
  }

  welcome({ coins, seconds }) {
    this.dialog('Welcome back!', el('div', 'center', el('div', '', `Your machine ran for ${duration(seconds)} and earned`), el('div', 'gain', '+' + num(coins))));
  }

  achievements() {
    const list = this.s.x.achievements;
    if (!list) return this.toast('Achievements are switched off on this server');
    const done = list.filter((a) => a.done).length;
    this.dialog(`Achievements ${done}/${list.length}`, el('ul', 'list', ...list.map((a) => {
      const li = el('li', a.done ? '' : 'todo', iconEl('trophy', 'ico'), el('b', '', a.name), el('span', '', a.how));
      return li;
    })));
  }

  async leaderboard() {
    const res = await fetch('/api/leaderboard');
    if (!res.ok) return this.toast('Leaderboard is not available right now', 'podium', true);
    const { top, you } = await res.json();
    const input = el('input');
    input.value = you.name;
    input.maxLength = 18;
    attr(input, 'aria-label', 'Your name');
    const save = el('button', 'buy', 'Rename');
    const form = el('form', 'rename', input, save);
    form.onsubmit = async (e) => {
      e.preventDefault();
      const r = await fetch('/api/name', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: input.value }) });
      const out = await r.json();
      if (!r.ok) return this.toast(out.error, 'bell', true);
      this.leaderboard();
    };
    const line = (rank, name, coins, mine) => el('li', mine ? 'you' : '', el('b', '', String(rank)), el('span', '', name), el('span', '', num(coins)));
    const rows = top.map((p, i) => line(i + 1, p.name, p.lifetime, p.you));
    if (!top.some((p) => p.you)) rows.push(line(you.rank, you.name, you.lifetime, true));
    this.dialog('Lifetime coins', form, el('ul', 'list', ...rows));
  }
}
