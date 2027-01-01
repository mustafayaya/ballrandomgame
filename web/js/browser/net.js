// Stands in for ../net.js when there is no server: same messages, but the game runs
// in this page and is saved in this browser's storage.
import { Game, Reject } from './game.js';

const KEY = 'pinkorpu.save';
const SAVE_MS = 5000;

function load() {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY));
    return saved?.v === 1 ? saved : null;
  } catch {
    return null;
  }
}

export class Net {
  leaderboard = false; // needs a server that every player shares

  constructor(onMessage, onStatus) {
    this.onMessage = onMessage;
    this.onStatus = onStatus;
  }

  connect() {
    this.onStatus(true);
    this.open(false);
    document.addEventListener('visibilitychange', () => (document.hidden ? this.close() : this.open(true)));
    addEventListener('pagehide', () => this.close());
    addEventListener('pageshow', (e) => { if (e.persisted && !document.hidden) this.open(true); });
    setInterval(() => this.save(), SAVE_MS);
  }

  // Reads the save again each time, so a second tab picks up where the last one stopped.
  open(tabStayedOpen) {
    if (this.game?.running) return;
    this.game = new Game(load() ?? this.game?.state, (msg) => this.onMessage(msg));
    const away = this.game.welcomeBack(tabStayedOpen);
    if (!document.hidden) this.game.start();
    this.onMessage(this.game.hello(away));
    this.save();
  }

  close() {
    if (!this.game?.running) return;
    this.save(() => this.game.stop());
  }

  save(before) {
    if (!this.game.running) return;
    before?.();
    this.game.state.last_seen = Date.now() / 1000;
    try {
      localStorage.setItem(KEY, JSON.stringify(this.game.state));
    } catch { /* storage is blocked or full: play on without saving */ }
  }

  send(t, data = {}) {
    if (!this.game?.running) return;
    try {
      this.game.act({ t, ...data });
      if (t === 'prestige') this.save();
    } catch (err) {
      if (!(err instanceof Reject)) throw err;
      this.onMessage({ t: 'error', text: err.message, for: t });
    }
  }
}
