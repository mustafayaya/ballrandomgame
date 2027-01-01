"""One player's live game. All rules run here; the client only sends intents and draws results."""
import asyncio
import copy
import logging
import math
import secrets
import time

from ..hooks import Reject
from . import balance as B
from .physics import PEG_COUNT, PHYSICS, simulate

log = logging.getLogger("pinkorpu.game")
FLUSH_SECONDS = 0.03
MAX_EXTRA_BALLS = 60


def fresh_state():
    return {
        "v": 1, "coins": 0.0, "run": 0.0, "lifetime": 0.0, "landed": 0,
        "up": {}, "buckets": [[0, 0.0] for _ in B.BUCKET_BASE],
        "layers": {l.id: {"have": 0, "earned": 0, "times": 0} for l in B.LAYERS},
        "fund": 0.0, "pegs": {}, "auto": True, "autobuy": True,
        "bonus_at": 0.0, "boost": {"mult": 1.0, "until": 0.0}, "last_seen": time.time(), "ext": {},
    }


class Session:
    def __init__(self, pid, name, state, bus):
        self.id = pid
        self.name = name
        self.state = {**fresh_state(), **(state or {})}
        self.bus = bus
        self.sockets = set()
        self.balls = {}          # id -> ball in flight
        self.dirty = False
        self._outbox = []
        self._flush = None
        self._ball_seq = 0
        self._auto = None        # timer handle
        self._auto_next = 0.0
        self._auto_waiting = False
        self._buyer = None

    # --- numbers -----------------------------------------------------------

    def level(self, uid):
        return self.state["up"].get(uid, 0)

    def val(self, uid):
        return B.UPGRADES[uid][1].value(self.level(uid))

    @property
    def ball_cap(self):
        return int(self.val("ball_count") + self.val("sp_balls"))

    @property
    def milestones(self):
        return sum(self.state["fund"] >= at for at, _ in B.MILESTONES)

    @property
    def income(self):
        boost = self.state["boost"]
        live = boost["mult"] if boost["until"] > time.time() else 1.0
        return (self.val("sp_income") * self.val("st_income") * self.val("cr_income")
                * (1 + B.MILESTONE_INCOME * self.milestones) * live)

    @property
    def speed(self):
        return B.fall_speed(self.val("ball_weight"), self.val("st_speed"))

    def bucket_mult(self, i):
        return B.bucket_mult(i, self.state["buckets"][i][0], self.val("sp_buckets"))

    def cost(self, uid, level):
        price = self.bus.apply("price", B.UPGRADES[uid][1].cost(level), upgrade=uid, level=level, session=self)
        return max(0, price) if isinstance(price, (int, float)) and math.isfinite(price) else math.inf

    def coins_per_second(self):
        """Estimate for the header and offline pay."""
        rate = min(1 / self.val("auto_drop"), self.ball_cap * self.speed / B.FALL_SECONDS)
        mult = sum(o * self.bucket_mult(i) for i, o in enumerate(B.BUCKET_ODDS))
        return rate * mult * self.val("ball_value") * self.income

    # --- balls -------------------------------------------------------------

    def in_flight(self):
        return sum(not b["extra"] for b in self.balls.values())

    def drop(self, source="manual", tier=0, extra=False):
        if extra:
            if len(self.balls) - self.in_flight() >= MAX_EXTRA_BALLS:
                raise Reject("Too many bonus balls on the board")
        elif self.in_flight() >= self.ball_cap:
            raise Reject("All balls are on the board")
        if not extra and secrets.randbelow(10_000) < self.val("sp_luck") * 10_000:
            tier = max(tier, 1)
        spec = self.bus.apply("drop.before", {"tier": tier, "value": self.val("ball_value"), "source": source}, session=self)
        tier = min(len(B.TIERS) - 1, max(0, int(spec["tier"])))
        seed = secrets.randbits(32)
        path = simulate(seed)
        self._ball_seq += 1
        speed = self.speed
        ball = {
            "id": self._ball_seq, "seed": seed, "tier": tier, "extra": extra, "speed": speed,
            "value": float(spec["value"]) * B.TIERS[tier]["mult"], "source": source,
            "path": path, "born": time.monotonic(), "duration": path["steps"] * PHYSICS["DT"] / speed,
            # Pegs are frozen at drop time so moving one mid-fall changes nothing.
            "pegs": dict(self.state["pegs"]),
        }
        self.balls[ball["id"]] = ball
        ball["timer"] = asyncio.get_running_loop().call_later(ball["duration"], self.land, ball["id"])
        self.push({"t": "ball", **self._ball_view(ball)})
        self.bus.emit("ball.dropped", {"ball": ball["id"], "tier": tier, "source": source}, self)
        return ball

    def _ball_view(self, ball):
        return {"id": ball["id"], "seed": ball["seed"], "tier": ball["tier"], "speed": ball["speed"],
                "value": ball["value"], "age": time.monotonic() - ball["born"]}

    def land(self, ball_id):
        ball = self.balls.pop(ball_id, None)
        if ball is None:
            return
        ball["timer"].cancel()
        bucket = ball["path"]["bucket"]
        used, gold, xp_hits = {}, 0, 0
        for peg in ball["path"]["hits"]:
            kind = ball["pegs"].get(str(peg))
            if kind and used.get(peg, 0) < B.PEG_HIT_LIMIT:
                used[peg] = used.get(peg, 0) + 1
                gold += kind == "gold"
                xp_hits += kind == "xp"
        power = self.val("st_pegs")
        mult = self.bucket_mult(bucket)
        base = {
            "coins": ball["value"] * mult * self.income * (1 + B.PEG_GOLD * power) ** gold,
            "xp": self.val("ball_xp") * self.val("sp_xp") * (1 + B.PEG_XP * power * xp_hits),
            "mult": mult, "bucket": bucket, "tier": ball["tier"], "value": ball["value"],
            "gold_hits": gold, "xp_hits": xp_hits,
        }
        pay = self.bus.apply("payout", base, session=self)
        coins, xp = (self._sane(pay.get(k), base[k]) for k in ("coins", "xp"))
        st = self.state
        self._earn(coins)
        st["landed"] += 1
        slot = st["buckets"][bucket]
        slot[1] += xp
        before = slot[0]
        while slot[1] >= (need := B.bucket_xp_needed(slot[0])):
            slot[1] -= need
            slot[0] += 1
        self.push({"t": "landed", "id": ball_id, "bucket": bucket, "coins": coins, "xp": xp,
                   "tier": ball["tier"], "up": slot[0] - before, "mult": mult})
        self.bus.emit("ball.landed", {"ball": ball_id, "bucket": bucket, "tier": ball["tier"],
                                      "coins": coins, "xp": xp, "mult": mult}, self)
        if slot[0] > before:
            self.bus.emit("bucket.leveled", {"bucket": bucket, "level": slot[0], "mult": self.bucket_mult(bucket)}, self)
        if self._auto_waiting:
            self._auto_tick()

    @staticmethod
    def _sane(value, fallback):
        ok = isinstance(value, (int, float)) and math.isfinite(value) and value >= 0
        return float(value) if ok else fallback

    def _earn(self, coins):
        st = self.state
        for key in ("coins", "run", "lifetime"):
            st[key] = min(st[key] + coins, 1e300)
        self.dirty = True

    def grant_coins(self, coins):
        """For plugins: pay the player outside a landing."""
        self._earn(self._sane(coins, 0.0))
        self.touch()

    def boost(self, mult, seconds):
        """For plugins and inbound hooks: temporary income multiplier."""
        self.state["boost"] = {"mult": min(1000.0, max(1.0, float(mult))),
                               "until": time.time() + min(3600.0, max(1.0, float(seconds)))}
        self.touch()

    def toast(self, text, icon="bell"):
        self.push({"t": "toast", "text": str(text)[:140], "icon": str(icon)[:12]})

    def ext(self, key):
        """Per-player storage for a plugin, saved with the game."""
        return self.state["ext"].setdefault(key, {})

    def settle(self):
        for ball_id in list(self.balls):
            self.land(ball_id)

    def _clear_balls(self):
        for ball in self.balls.values():
            ball["timer"].cancel()
        self.balls.clear()

    # --- auto drop ---------------------------------------------------------

    def start(self):
        if self._auto is None and not self._auto_waiting:
            self._schedule_auto()
        if self._buyer is None:
            self._buyer = asyncio.get_running_loop().call_later(1, self._autobuy)

    def stop(self):
        for handle in (self._auto, self._buyer):
            if handle:
                handle.cancel()
        self._auto = self._buyer = None
        self._auto_waiting = False

    def _schedule_auto(self):
        if self._auto:
            self._auto.cancel()
            self._auto = None
        self._auto_waiting = False
        if self.sockets and self.state["auto"]:
            period = self.val("auto_drop")
            self._auto_next = time.monotonic() + period
            self._auto = asyncio.get_running_loop().call_later(period, self._auto_tick)

    def _auto_tick(self):
        self._auto = None
        if self.in_flight() >= self.ball_cap:
            self._auto_waiting = True   # land() calls back as soon as a ball frees up
            self.touch()
            return
        self._schedule_auto()
        try:
            self.drop("auto")
        except Reject:
            pass

    def _autobuy(self):
        self._buyer = asyncio.get_running_loop().call_later(1, self._autobuy)
        if not (self.level("st_auto") and self.state["autobuy"]):
            return
        for _ in range(25):
            offers = [(self.cost(u.id, self.level(u.id)), u.id) for u in B.RUN if self.level(u.id) < u.max]
            if not offers or min(offers)[0] > self.state["coins"]:
                break
            self.act_buy({"id": min(offers)[1]})

    # --- player actions ----------------------------------------------------

    def act(self, msg):
        if any(isinstance(v, (dict, list)) for v in msg.values()):
            raise Reject("Invalid message")
        handler = getattr(self, "act_" + str(msg.get("t", "")).replace(".", "_"), None)
        if handler is None:
            raise Reject("Unknown action")
        handler(msg)
        self.touch()

    def act_drop(self, msg):
        self.drop("manual")

    def act_auto(self, msg):
        self.state["auto"] = bool(msg.get("on"))
        self._schedule_auto()

    def act_autobuy(self, msg):
        self.state["autobuy"] = bool(msg.get("on"))

    def act_bonus(self, msg):
        now = time.time()
        if now < self.state["bonus_at"]:
            raise Reject("Bonus ball is still charging")
        offer = self.bus.apply("bonus.before", {"tier": int(self.val("sp_bonus")), "cooldown": B.BONUS_COOLDOWN}, session=self)
        self.drop("bonus", tier=offer["tier"], extra=True)
        self.state["bonus_at"] = now + self._sane(offer["cooldown"], B.BONUS_COOLDOWN)
        self.bus.emit("bonus.granted", {"tier": offer["tier"]}, self)

    def _wallet(self, layer_id):
        return (self.state, "coins") if layer_id is None else (self.state["layers"][layer_id], "have")

    def quote(self, uid, want):
        """(levels, total cost) for up to `want` levels the player can afford."""
        layer_id, up = B.UPGRADES[uid]
        purse, key = self._wallet(layer_id)
        level, total, n = self.level(uid), 0, 0
        while n < want and level + n < up.max:
            cost = self.cost(uid, level + n)
            if total + cost > purse[key]:
                break
            total += cost
            n += 1
        return n, total

    def act_buy(self, msg):
        uid = msg.get("id")
        if not isinstance(uid, str) or uid not in B.UPGRADES:
            raise Reject("Unknown upgrade")
        layer_id, up = B.UPGRADES[uid]
        if self.level(uid) >= up.max:
            raise Reject("Already at max level")
        n, total = self.quote(uid, up.max if msg.get("max") else 1)
        if not n:
            raise Reject("Not enough " + (B.LAYER[layer_id].currency if layer_id else "coins"))
        purse, key = self._wallet(layer_id)
        purse[key] -= total
        self.state["up"][uid] = self.level(uid) + n
        self.dirty = True
        if uid == "auto_drop":
            self._schedule_auto()
        elif uid in ("ball_count", "sp_balls") and self._auto_waiting:
            self._auto_tick()
        self.push({"t": "bought", "id": uid, "n": n})
        self.bus.emit("upgrade.purchased", {"upgrade": uid, "level": self.level(uid), "spent": total,
                                            "currency": B.LAYER[layer_id].currency if layer_id else "coins"}, self)

    def act_invest(self, msg):
        if not self.invest_open():
            raise Reject("Cash out once to start investing")
        share = msg.get("share", 1)
        if share not in (0.1, 0.5, 1):
            raise Reject("Invalid amount")
        amount = math.floor(self.state["coins"] * share)
        if amount < 1:
            raise Reject("Not enough coins")
        before = self.milestones
        self.state["coins"] -= amount
        self.state["fund"] += amount
        self.dirty = True
        for i in range(before, self.milestones):
            at, kind = B.MILESTONES[i]
            self.push({"t": "milestone", "kind": kind})
            self.bus.emit("milestone.reached", {"index": i, "at": at, "peg": kind}, self)

    def invest_open(self):
        return any(l["times"] for l in self.state["layers"].values())

    def act_peg(self, msg):
        """Move a bonus peg: {kind, from?: index, to?: index}. No `to` takes it off the board."""
        kind, src, dst = msg.get("kind"), msg.get("from"), msg.get("to")
        pegs = self.state["pegs"]
        if kind not in B.PEG_KINDS:
            raise Reject("Unknown peg")
        for spot in (src, dst):
            if spot is not None and (type(spot) is not int or not 0 <= spot < PEG_COUNT):
                raise Reject("Not a peg")
        if src is not None and pegs.get(str(src)) != kind:
            raise Reject("That bonus peg has moved")
        if dst is not None and dst != src and str(dst) in pegs:
            raise Reject("That peg already has a bonus")
        if src is not None:
            del pegs[str(src)]
        if dst is not None:
            owned = sum(k == kind for _, k in B.MILESTONES[:self.milestones])
            if src is None and sum(k == kind for k in pegs.values()) >= owned:
                raise Reject("No spare peg of that kind")
            pegs[str(dst)] = kind
        self.dirty = True

    def prestige_gain(self, layer):
        st = self.state
        if layer.id == "cashout":
            return layer.gain(st["run"], self.val("st_sp"))
        if layer.id == "ascend":
            return layer.gain(st["layers"]["cashout"]["earned"], self.val("cr_stars"))
        return layer.gain(st["layers"]["ascend"]["earned"])

    def act_prestige(self, msg):
        layer = B.LAYER.get(msg.get("layer"))
        if layer is None:
            raise Reject("Unknown prestige")
        gain = self.prestige_gain(layer)
        if gain < 1:
            raise Reject(f"Needs {layer.threshold:,.0f} {layer.source}")
        offer = self.bus.apply("prestige.before", {"layer": layer.id, "gain": gain}, session=self)
        gain = int(self._sane(offer["gain"], gain))
        st = self.state
        depth = B.LAYERS.index(layer)
        for lower in B.LAYERS[:depth]:
            st["layers"][lower.id].update(have=0, earned=0)
            for u in lower.shop:
                st["up"].pop(u.id, None)
        for u in B.RUN:
            st["up"].pop(u.id, None)
        if layer.id == "supreme":
            st["fund"], st["pegs"] = 0.0, {}
        mine = st["layers"][layer.id]
        mine["have"] += gain
        mine["earned"] += gain
        mine["times"] += 1
        st["coins"], st["run"] = float(self.val("sp_start")), 0.0
        st["buckets"] = [[int(self.val("cr_buckets")), 0.0] for _ in B.BUCKET_BASE]
        self._clear_balls()
        self._schedule_auto()
        self.dirty = True
        self.push({"t": "reset", "layer": layer.id, "gain": gain})
        self.bus.emit("prestige.completed", {"layer": layer.id, "gain": gain, "currency": layer.currency}, self)

    # --- offline -----------------------------------------------------------

    def welcome_back(self):
        away = time.time() - self.state["last_seen"]
        self.state["last_seen"] = time.time()
        if away < 60 or not self.state["landed"]:
            return None
        seconds = min(away, B.OFFLINE_CAP)
        try:
            pay = self.bus.apply("offline.before", {"coins": self.coins_per_second() * seconds * B.OFFLINE_RATE,
                                                    "seconds": away}, session=self)
        except Reject:
            return None
        coins = self._sane(pay["coins"], 0.0)
        self._earn(coins)
        return {"coins": coins, "seconds": away}

    # --- talking to the client ---------------------------------------------

    def view(self):
        st = self.state

        def offer(u):
            lv = self.level(u.id)
            if lv >= u.max:
                return {"lv": lv, "cur": u.value(lv)}
            n, total = self.quote(u.id, u.max)
            return {"lv": lv, "cur": u.value(lv), "next": u.value(lv + 1), "cost": self.cost(u.id, lv),
                    "maxN": n, "maxCost": total}

        now = time.time()
        owned = {}
        for _, kind in B.MILESTONES[:self.milestones]:
            owned[kind] = owned.get(kind, 0) + 1
        return {
            "name": self.name, "coins": st["coins"], "run": st["run"], "lifetime": st["lifetime"], "landed": st["landed"],
            "cps": self.coins_per_second(), "cap": self.ball_cap, "free": max(0, self.ball_cap - self.in_flight()),
            "auto": {"on": st["auto"], "period": self.val("auto_drop"), "waiting": self._auto_waiting,
                     "left": max(0.0, self._auto_next - time.monotonic()) if self._auto else 0.0},
            "buckets": [{"lv": lv, "xp": xp, "need": B.bucket_xp_needed(lv), "mult": self.bucket_mult(i)}
                        for i, (lv, xp) in enumerate(st["buckets"])],
            "up": {uid: offer(u) for uid, (_, u) in B.UPGRADES.items()},
            "layers": {l.id: {**st["layers"][l.id], "gain": self.prestige_gain(l)} for l in B.LAYERS},
            "invest": {"open": self.invest_open(), "fund": st["fund"], "reached": self.milestones, "owned": owned},
            "pegs": st["pegs"], "autobuy": st["autobuy"],
            "bonus": {"tier": int(self.val("sp_bonus")), "left": max(0.0, st["bonus_at"] - now)},
            "boost": {"mult": st["boost"]["mult"], "left": max(0.0, st["boost"]["until"] - now)},
            "x": self.bus.apply("state.view", {}, session=self),
        }

    def balls_view(self):
        return [self._ball_view(b) for b in self.balls.values()]

    def push(self, event):
        self._outbox.append(event)
        self.touch()

    def touch(self):
        """Something changed: send one combined frame shortly."""
        self.dirty = True
        if self._flush is None and self.sockets:
            self._flush = asyncio.get_running_loop().call_later(FLUSH_SECONDS, self.flush)

    def flush(self):
        if self._flush:
            self._flush.cancel()
        self._flush = None
        events, self._outbox = self._outbox, []
        if self.sockets:
            frame = {"t": "frame", "ev": events, "s": self.view()}
            for ws in list(self.sockets):
                ws.send(frame)

    def snapshot(self):
        return copy.deepcopy(self.state)
