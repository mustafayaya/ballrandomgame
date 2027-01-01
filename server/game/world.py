"""Keeps live sessions, loads and saves them, and handles players coming and going."""
import asyncio
import hashlib
import logging
import re
import secrets
import time

from .session import Session, fresh_state

log = logging.getLogger("pinkorpu.world")
SAVE_SECONDS = 5
ADJ = "Swift Lucky Cosmic Bouncy Golden Sleepy Turbo Fuzzy Mighty Neon Jolly Sneaky".split()
NOUN = "Otter Comet Panda Pebble Falcon Noodle Badger Moon Pickle Walrus Gecko Rocket".split()


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


class World:
    def __init__(self, store, bus):
        self.store = store
        self.bus = bus
        self.sessions = {}

    def create_player(self):
        token = secrets.token_urlsafe(32)
        pid = "p_" + secrets.token_hex(8)
        name = f"{secrets.choice(ADJ)}{secrets.choice(NOUN)}{secrets.randbelow(90) + 10}"
        self.store.create_player(pid, token_hash(token), name, fresh_state())
        session = self.get(pid)
        self.bus.emit("player.created", {}, session)
        return token, session

    def by_token(self, token):
        pid = self.store.player_by_token(token_hash(token)) if token else None
        return self.get(pid) if pid else None

    def get(self, pid):
        if pid not in self.sessions:
            row = self.store.load_player(pid)
            if row is None:
                return None
            self.sessions[pid] = Session(pid, row["name"], row["state"], self.bus)
        return self.sessions[pid]

    def find(self, who):
        """Look a player up by id, or by name ignoring case."""
        return self.get(who) or self.get(self.store.player_by_name(who) or "")

    def online(self):
        return [s for s in self.sessions.values() if s.sockets]

    def connect(self, session, ws):
        first = not session.sockets
        away = session.welcome_back() if first else None
        session.sockets.add(ws)
        if first:
            session.start()
            self.bus.emit("player.connected", {}, session)
        return away

    def disconnect(self, session, ws):
        session.sockets.discard(ws)
        if not session.sockets:
            session.stop()
            session.state["last_seen"] = time.time()
            session.dirty = True
            self.bus.emit("player.disconnected", {}, session)

    def rename(self, session, name):
        name = re.sub(r"\s+", " ", str(name)).strip()
        if not re.fullmatch(r"[\w .\-]{3,18}", name):
            return "Use 3 to 18 letters, numbers, spaces, dots or dashes"
        owner = self.store.player_by_name(name)
        if owner and owner != session.id:
            return "That name is taken"
        session.name = name
        self.store.rename(session.id, name)
        session.touch()
        return None

    def save(self):
        for pid, s in list(self.sessions.items()):
            if s.sockets:
                s.state["last_seen"] = time.time()
            if s.dirty:
                self.store.save_player(pid, s.state)
                s.dirty = False
            if not s.sockets and not s.balls:
                del self.sessions[pid]

    async def save_loop(self):
        while True:
            await asyncio.sleep(SAVE_SECONDS)
            try:
                self.save()
            except Exception:
                log.exception("saving failed; will retry")

    def shutdown(self):
        for s in list(self.sessions.values()):
            s.stop()
            s.settle()
        self.save()
