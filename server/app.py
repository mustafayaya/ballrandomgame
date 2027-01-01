"""Routes: player API, game socket, admin API and inbound hooks."""
import hmac
import logging
import os
import secrets
import time
from pathlib import Path

from .game import balance as B
from .game.physics import PHYSICS
from .game.world import World
from .hooks import ACTIONS, FILTERS, HookBus, PluginManager, Reject
from .store import Store
from .web import HTTPError, Response, Server
from .webhooks import Webhooks

log = logging.getLogger("pinkorpu")
ROOT = Path(__file__).resolve().parent.parent
COOKIE = "pinkorpu"


class Bucket:
    """Token bucket rate limiter."""

    def __init__(self, rate, burst):
        self.rate, self.burst, self.left, self.at = rate, burst, burst, time.monotonic()

    def take(self):
        now = time.monotonic()
        self.left = min(self.burst, self.left + (now - self.at) * self.rate)
        self.at = now
        if self.left < 1:
            return False
        self.left -= 1
        return True


class App:
    def __init__(self, data=ROOT / "data", plugins=ROOT / "plugins", web=ROOT / "web", backoff=None):
        self.data = Path(data)
        self.data.mkdir(parents=True, exist_ok=True)
        self.store = Store(self.data / "pinkorpu.db")
        self.bus = HookBus()
        self.webhooks = Webhooks(self.store, **({"backoff": backoff} if backoff is not None else {}))
        self.bus.sinks.append(self.webhooks)
        self.plugins = PluginManager(self.bus, Path(plugins), self.store)
        self.plugins.load_all()
        self.world = World(self.store, self.bus)
        self.admin_token = os.environ.get("PINKORPU_ADMIN_TOKEN") or self._secret_file("admin_token")
        self.limits = {}
        self.server = Server(web)
        self._routes()

    def _secret_file(self, name):
        path = self.data / name
        if not path.exists():
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(secrets.token_urlsafe(24))
        return path.read_text().strip()

    def inbound_token(self):
        token = self.store.get_setting("inbound")
        if not token:
            token = secrets.token_urlsafe(24)
            self.store.set_setting("inbound", token)
        return token

    def limit(self, kind, key, rate, burst):
        if len(self.limits) > 5000:
            self.limits.clear()
        if not self.limits.setdefault((kind, key), Bucket(rate, burst)).take():
            raise HTTPError(429, "Slow down")

    def shutdown(self):
        self.world.shutdown()
        self.webhooks.stop()
        self.store.close()

    # --- helpers ---

    def player(self, req):
        if req.method != "GET" and not req.same_origin():
            raise HTTPError(403, "Wrong origin")
        session = self.world.by_token(req.cookies.get(COOKIE))
        if session is None:
            raise HTTPError(401, "No player session")
        return session

    def admin(self, req):
        given = req.headers.get("authorization", "").removeprefix("Bearer ")
        if not hmac.compare_digest(given.encode(), self.admin_token.encode()):
            self.limit("admin", req.peer, 0.5, 10)
            raise HTTPError(401, "Admin token required")

    def leaderboard(self, session=None):
        self.world.save()
        rows = self.store.top(20)
        out = {"top": [{"name": r["name"], "lifetime": r["lifetime"], "you": bool(session and r["id"] == session.id)} for r in rows]}
        if session:
            out["you"] = {"name": session.name, "lifetime": session.state["lifetime"], "rank": self.store.rank(session.state["lifetime"])}
        return out

    def webhook(self, req):
        hook = self.webhooks.hooks.get(req.params["id"])
        if hook is None:
            raise HTTPError(404, "No such webhook")
        return hook

    # --- routes ---

    def _routes(self):
        route = self.server.route

        @route("GET", "/api/health")
        def health(req):
            return {"ok": True, "online": len(self.world.online())}

        @route("POST", "/api/session")
        def session(req):
            """Reuse the cookie's player, or create a new one."""
            if not req.same_origin():
                raise HTTPError(403, "Wrong origin")
            player = self.world.by_token(req.cookies.get(COOKIE))
            if player:
                return {"id": player.id, "name": player.name, "new": False}
            self.limit("signup", req.peer, 0.2, 20)
            token, player = self.world.create_player()
            secure = "; Secure" if os.environ.get("PINKORPU_SECURE_COOKIES") else ""
            return Response({"id": player.id, "name": player.name, "new": True}, 201, {
                "Set-Cookie": f"{COOKIE}={token}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Lax{secure}"})

        @route("GET", "/api/me")
        def me(req):
            return self.player(req).view()

        @route("POST", "/api/actions")
        def action(req):
            """Same messages as the game socket, for scripts and tests."""
            player = self.player(req)
            self.limit("action", player.id, 40, 80)
            try:
                player.act(req.json())
            except Reject as exc:
                raise HTTPError(409, str(exc)) from None
            return player.view()

        @route("POST", "/api/name")
        def rename(req):
            player = self.player(req)
            self.limit("name", player.id, 0.2, 5)
            error = self.world.rename(player, req.json().get("name", ""))
            if error:
                raise HTTPError(409, error)
            return {"name": player.name}

        @route("GET", "/api/leaderboard")
        def leaderboard(req):
            self.limit("board", req.peer, 2, 10)
            return self.leaderboard(self.world.by_token(req.cookies.get(COOKIE)))

        @self.server.websocket("/ws")
        async def game(req, ws):
            player = self.world.by_token(req.cookies.get(COOKIE))
            if player is None:
                ws.send({"t": "auth"})
                return
            limiter = Bucket(40, 80)
            away = self.world.connect(player, ws)
            try:
                ws.send({"t": "hello", "cfg": B.client_config(PHYSICS), "s": player.view(),
                         "balls": player.balls_view(), "away": away})
                async for msg in ws:
                    if not limiter.take():
                        continue
                    try:
                        player.act(msg)
                    except Reject as exc:
                        ws.send({"t": "error", "text": str(exc), "for": msg.get("t")})
                    except Exception:
                        log.exception("action %r failed", msg.get("t"))
                        ws.send({"t": "error", "text": "That did not work", "for": msg.get("t")})
            finally:
                self.world.disconnect(player, ws)

        @route("POST", "/hooks/in/{token}")
        def inbound(req):
            if not hmac.compare_digest(req.params["token"].encode(), self.inbound_token().encode()):
                self.limit("inbound", req.peer, 0.5, 10)
                raise HTTPError(404, "Not found")
            return self.inbound(req.json())

        # --- admin ---

        def admin(method, path):
            def register(fn):
                @route(method, "/api/admin" + path)
                def guarded(req):
                    self.admin(req)
                    return fn(req)
                return guarded
            return register

        @admin("GET", "/overview")
        def overview(req):
            return {
                "online": [{"id": s.id, "name": s.name, "cps": s.coins_per_second()} for s in self.world.online()],
                "plugins": [{"name": p.name, "doc": p.doc, "enabled": p.enabled, "error": p.error}
                            for p in self.plugins.plugins.values()],
                "hooks": [h.info() for h in self.bus.hooks],
                "webhooks": [self.webhooks.public(w) for w in self.webhooks.hooks.values()],
                "deliveries": self.store.deliveries(),
                "events": list(self.bus.recent)[-60:][::-1],
                "catalogue": {"filters": FILTERS, "actions": ACTIONS},
                "inbound": f"/hooks/in/{self.inbound_token()}",
            }

        @admin("POST", "/webhooks")
        def create(req):
            data = req.json()
            try:
                hook = self.webhooks.create(data.get("url"), data.get("events"))
            except ValueError as exc:
                raise HTTPError(400, str(exc)) from None
            return Response({**self.webhooks.public(hook), "secret": hook["secret"]}, 201)

        @admin("PATCH", "/webhooks/{id}")
        def change(req):
            hook, data = self.webhook(req), req.json()
            changes = {k: data[k] for k in ("url", "events", "enabled") if k in data}
            if "enabled" in changes:
                changes["enabled"] = bool(changes["enabled"])
            try:
                return self.webhooks.public(self.webhooks.update(hook["id"], **changes))
            except ValueError as exc:
                raise HTTPError(400, str(exc)) from None

        @admin("DELETE", "/webhooks/{id}")
        def delete(req):
            self.webhooks.delete(self.webhook(req)["id"])
            return {"ok": True}

        @admin("POST", "/webhooks/{id}/test")
        async def test(req):
            self.webhooks.test(self.webhook(req)["id"])
            return {"ok": True}

        @admin("POST", "/plugins/reload")
        def reload(req):
            self.plugins.load_all()
            return {"ok": True}

        @admin("POST", "/plugins/{name}")
        def plugin(req):
            if req.params["name"] not in self.plugins.plugins:
                raise HTTPError(404, "No such plugin")
            p = self.plugins.set_enabled(req.params["name"], bool(req.json().get("enabled")))
            for s in self.world.online():
                s.touch()
            return {"name": p.name, "enabled": p.enabled, "error": p.error}

        @admin("POST", "/inbound/rotate")
        def rotate(req):
            self.store.set_setting("inbound", secrets.token_urlsafe(24))
            return {"inbound": f"/hooks/in/{self.inbound_token()}"}

    def inbound(self, data):
        """{action: ball|boost|toast, player: name|id|"*", ...}"""
        try:
            data = self.bus.apply("inbound.before", data)
        except Reject as exc:
            raise HTTPError(409, str(exc)) from None
        action, who = data.get("action"), data.get("player", "*")
        if who == "*":
            targets = self.world.online()
        else:
            target = self.world.find(str(who))
            if target is None:
                raise HTTPError(404, "No such player")
            targets = [target]

        def number(key, default, low, high):
            value = data.get(key, default)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
                raise HTTPError(400, f"{key} must be a number from {low} to {high}")
            return value

        text = str(data.get("text") or "")
        if action == "ball":
            tier, count = int(number("tier", 1, 0, len(B.TIERS) - 1)), int(number("count", 1, 1, 20))

            def run(s):
                try:
                    for _ in range(count):
                        s.drop("inbound", tier=tier, extra=True)
                except Reject:
                    pass
        elif action == "boost":
            mult, seconds = number("mult", 2, 1, 1000), number("seconds", 60, 1, 3600)

            def run(s):
                s.boost(mult, seconds)
        elif action == "toast":
            if not text:
                raise HTTPError(400, "text is required")

            def run(s):
                pass
        else:
            raise HTTPError(400, "action must be ball, boost or toast")
        for s in targets:
            run(s)
            if text:
                s.toast(text)
            self.bus.emit("inbound.received", {"action": action}, s)
        return {"ok": True, "players": len(targets)}
