// Session + socket with reconnect.
export class Net {
  leaderboard = true;

  constructor(onMessage, onStatus) {
    this.onMessage = onMessage;
    this.onStatus = onStatus;
    this.tries = 0;
  }

  async connect() {
    try {
      const res = await fetch('/api/session', { method: 'POST' });
      if (!res.ok) throw new Error(res.statusText);
    } catch {
      return this.retry();
    }
    const ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws`);
    this.ws = ws;
    ws.onmessage = (e) => {
      const msg = JSON.parse(e.data);
      if (msg.t === 'hello') { this.tries = 0; this.onStatus(true); }
      this.onMessage(msg);
    };
    ws.onclose = () => this.retry();
  }

  retry() {
    this.onStatus(false);
    setTimeout(() => this.connect(), Math.min(8000, 400 * 2 ** this.tries++));
  }

  send(t, data = {}) {
    if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify({ t, ...data }));
  }
}
