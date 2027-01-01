import { Board } from './board.js';
import { $, UI, hold } from './ui.js';
import { fillIcons, icon } from './icons.js';
import { sound } from './audio.js';

// GitHub Pages has no server, so there the game runs in the page (see tools/pages.py).
const inBrowser = document.documentElement.dataset.backend === 'browser';
const { Net } = await import(inBrowser ? './browser/net.js' : './net.js');

fillIcons();
const board = new Board($('board'));
const net = new Net(onMessage, (up) => { $('offline-bar').hidden = up; });
const ui = new UI(net);

const handlers = {
  ball: (ev) => { board.addBall(ev); sound.drop(); },
  landed: (ev) => board.landed(ev),
  bought: (ev) => ui.bought(ev.id),
  toast: (ev) => ui.toast(ev.text, ev.icon),
  milestone: (ev) => { sound.prestige(); ui.toast(`${ui.cfg.pegKinds[ev.kind].name} unlocked. Drag it onto the board!`, 'peg'); },
  reset: (ev) => {
    const layer = ui.cfg.layers.find((l) => l.id === ev.layer);
    board.reset();
    sound.prestige();
    ui.shown = 0;
    ui.toast(`+${ev.gain} ${layer.currency}! Spend them in the ${layer.name} tab.`, 'star');
  },
};

function onMessage(msg) {
  if (msg.t === 'hello') {
    board.view = msg.s;
    board.configure(msg.cfg);
    board.balls.clear();
    msg.balls.forEach((b) => board.addBall(b));
    ui.build(msg.cfg);
    ui.shown = msg.s.coins;
    ui.render(msg.s);
    if (msg.away?.coins >= 1) ui.welcome(msg.away);
  } else if (msg.t === 'frame') {
    board.view = msg.s;
    msg.ev.forEach((ev) => handlers[ev.t]?.(ev));
    ui.render(msg.s);
  } else if (msg.t === 'error') {
    sound.nope();
    if (msg.for !== 'drop') ui.toast(msg.text, 'bell', true); // a full board already shows as 0 balls
  }
}

(function loop() { ui.tick(); requestAnimationFrame(loop); })();

// --- controls ---
const drop = () => { if (ui.s?.free) net.send('drop'); };
hold($('btn-drop'), drop, 90);
$('btn-bonus').onclick = () => (ui.s?.bonus.left && $('btn-bonus').getAttribute('aria-disabled') === 'true' ? sound.nope() : net.send('bonus'));
$('btn-auto').onclick = () => net.send('auto', { on: !ui.s.auto.on });
$('btn-trophy').onclick = () => ui.achievements();
$('btn-board').onclick = () => ui.leaderboard();
$('btn-board').hidden = !net.leaderboard;
const paintSound = () => { $('btn-sound').innerHTML = icon(sound.on ? 'sound' : 'mute'); $('btn-sound').setAttribute('aria-pressed', sound.on); };
$('btn-sound').onclick = () => { sound.toggle(); paintSound(); };
paintSound();
addEventListener('pointerdown', () => sound.unlock(), { capture: true });
addEventListener('keydown', (e) => {
  sound.unlock();
  if (e.code === 'Space' && !e.repeat && !e.target.closest('button, input, dialog')) { e.preventDefault(); drop(); }
});

// --- bonus pegs: drag from the tray or from peg to peg; dropping off the board puts one away ---
const ghost = $('ghost');
const REACH = 46;
function startDrag(e, kind, from) {
  e.preventDefault();
  board.drag = { kind, from };
  ghost.className = `k-${kind}`;
  ghost.textContent = kind === 'gold' ? '$' : 'XP';
  ghost.hidden = false;
  moveDrag(e);
}
function moveDrag(e) {
  if (!board.drag) return;
  ghost.style.left = e.clientX + 'px';
  ghost.style.top = e.clientY + 'px';
  const peg = board.pegNear(e.clientX, e.clientY, REACH);
  board.hover = peg && (!ui.s.pegs[peg.i] || peg.i === board.drag.from) ? peg : null;
}
function endDrag(e) {
  if (!board.drag) return;
  const { kind, from } = board.drag;
  const to = e.type === 'pointerup' ? board.hover?.i ?? null : from;
  board.drag = board.hover = null;
  ghost.hidden = true;
  if (to !== from) net.send('peg', { kind, from, to });
}
$('spares').addEventListener('pointerdown', (e) => {
  const chip = e.target.closest('.spare');
  if (chip) startDrag(e, chip.dataset.kind, null);
});
$('board').addEventListener('pointerdown', (e) => {
  if (e.button || !ui.s) return;
  const peg = board.pegNear(e.clientX, e.clientY, 24);
  const kind = peg && ui.s.pegs[peg.i];
  if (kind) startDrag(e, kind, peg.i);
  else drop();
});
// Stop the page scrolling under a finger that is moving a peg.
$('board').addEventListener('touchstart', (e) => { if (board.drag) e.preventDefault(); }, { passive: false });
addEventListener('pointermove', moveDrag);
addEventListener('pointerup', endDrag);
addEventListener('pointercancel', endDrag);

net.connect();
