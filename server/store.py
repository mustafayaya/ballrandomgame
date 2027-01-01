"""SQLite storage. One connection, used only from the event loop thread."""
import json
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS players(
  id TEXT PRIMARY KEY, token TEXT UNIQUE NOT NULL, name TEXT NOT NULL COLLATE NOCASE UNIQUE,
  state TEXT NOT NULL, lifetime REAL NOT NULL DEFAULT 0, created REAL NOT NULL, updated REAL NOT NULL);
CREATE INDEX IF NOT EXISTS players_rank ON players(lifetime DESC);
CREATE TABLE IF NOT EXISTS webhooks(
  id TEXT PRIMARY KEY, url TEXT NOT NULL, events TEXT NOT NULL, secret TEXT NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 1, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS deliveries(
  id INTEGER PRIMARY KEY AUTOINCREMENT, webhook TEXT NOT NULL, event TEXT NOT NULL, event_id TEXT NOT NULL,
  ok INTEGER NOT NULL, status INTEGER, attempts INTEGER NOT NULL, ms INTEGER, error TEXT, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(SCHEMA)

    def _run(self, sql, *args):
        with self.db:
            return self.db.execute(sql, args)

    def _one(self, sql, *args):
        return self.db.execute(sql, args).fetchone()

    def close(self):
        self.db.close()

    # players
    def create_player(self, pid, token, name, state):
        now = time.time()
        while self.player_by_name(name):
            name += str(int(now * 1000) % 10)
        self._run("INSERT INTO players VALUES(?,?,?,?,0,?,?)", pid, token, name, json.dumps(state), now, now)

    def player_by_token(self, token):
        row = self._one("SELECT id FROM players WHERE token=?", token)
        return row and row["id"]

    def player_by_name(self, name):
        row = self._one("SELECT id FROM players WHERE name=?", name)
        return row and row["id"]

    def load_player(self, pid):
        row = self._one("SELECT name, state FROM players WHERE id=?", pid)
        return row and {"name": row["name"], "state": json.loads(row["state"])}

    def save_player(self, pid, state):
        self._run("UPDATE players SET state=?, lifetime=?, updated=? WHERE id=?",
                  json.dumps(state), state["lifetime"], time.time(), pid)

    def rename(self, pid, name):
        self._run("UPDATE players SET name=? WHERE id=?", name, pid)

    def top(self, n):
        return [dict(r) for r in self.db.execute(
            "SELECT id, name, lifetime FROM players WHERE lifetime > 0 ORDER BY lifetime DESC LIMIT ?", (n,))]

    def rank(self, lifetime):
        return self._one("SELECT COUNT(*) + 1 AS r FROM players WHERE lifetime > ?", lifetime)["r"]

    # settings
    def get_setting(self, key, default=None):
        row = self._one("SELECT value FROM settings WHERE key=?", key)
        return json.loads(row["value"]) if row else default

    def set_setting(self, key, value):
        self._run("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                  key, json.dumps(value))

    # webhooks
    def webhooks(self):
        return [{**dict(r), "events": json.loads(r["events"]), "enabled": bool(r["enabled"])}
                for r in self.db.execute("SELECT * FROM webhooks ORDER BY created")]

    def put_webhook(self, w):
        self._run("INSERT OR REPLACE INTO webhooks VALUES(?,?,?,?,?,?)",
                  w["id"], w["url"], json.dumps(w["events"]), w["secret"], int(w["enabled"]), w["created"])

    def delete_webhook(self, wid):
        self._run("DELETE FROM webhooks WHERE id=?", wid)
        self._run("DELETE FROM deliveries WHERE webhook=?", wid)

    def add_delivery(self, webhook, event, event_id, ok, status, attempts, ms, error):
        cur = self._run("INSERT INTO deliveries(webhook,event,event_id,ok,status,attempts,ms,error,at) VALUES(?,?,?,?,?,?,?,?,?)",
                        webhook, event, event_id, int(ok), status, attempts, ms, error, time.time())
        self._run("DELETE FROM deliveries WHERE id <= ?", cur.lastrowid - 500)

    def deliveries(self, n=40):
        return [dict(r) for r in self.db.execute("SELECT * FROM deliveries ORDER BY id DESC LIMIT ?", (n,))]
