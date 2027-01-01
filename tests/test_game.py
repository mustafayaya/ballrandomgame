import asyncio
import tempfile
import time
import unittest
from pathlib import Path

from server.game import balance as B
from server.game.physics import PEG_COUNT, PHYSICS, simulate
from server.game.session import Session
from server.hooks import MAX_FAILS, HookBus, PluginAPI, PluginManager, Reject
from server.store import Store


class Physics(unittest.TestCase):
    def test_every_ball_lands_and_odds_match_the_estimate(self):
        n, counts = 4000, [0] * 5
        for seed in range(n):
            path = simulate(seed * 2654435761 % 2**32)
            self.assertLess(path["steps"], PHYSICS["MAX_STEPS"])
            self.assertTrue(all(0 <= h < PEG_COUNT for h in path["hits"]))
            counts[path["bucket"]] += 1
        for got, want in zip(counts, B.BUCKET_ODDS):
            self.assertAlmostEqual(got / n, want, delta=0.025)


class Game(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bus = HookBus()
        self.s = Session("p1", "Test", None, self.bus)
        self.events = []
        self.bus.sinks.append(lambda e: self.events.append(e["event"]))

    def tearDown(self):
        self.s._clear_balls()

    async def test_cap_and_payout(self):
        ball = self.s.drop()
        with self.assertRaises(Reject):
            self.s.drop()
        self.s.land(ball["id"])
        bucket = ball["path"]["bucket"]
        self.assertAlmostEqual(self.s.state["coins"], B.BUCKET_BASE[bucket])
        self.assertEqual(self.s.state["buckets"][bucket][1], 1)
        self.s.land(ball["id"])  # landing twice pays once
        self.assertEqual(self.s.state["landed"], 1)

    async def test_costs_from_the_original(self):
        costs = {u.id: u.cost(0) for u in B.RUN}
        self.assertEqual(costs, {"ball_count": 10, "ball_value": 2, "auto_drop": 30, "ball_weight": 10, "ball_xp": 25})
        self.assertEqual(B.RUN[2].value(1), 2.5)
        self.assertAlmostEqual(B.bucket_mult(1, 1), 1.2)

    async def test_buying(self):
        with self.assertRaises(Reject):
            self.s.act({"t": "buy", "id": "ball_value"})
        self.s.state["coins"] = 100.0
        self.s.act({"t": "buy", "id": "ball_value"})
        self.assertEqual((self.s.level("ball_value"), self.s.state["coins"]), (1, 98.0))
        self.s.act({"t": "buy", "id": "ball_value", "max": True})
        self.assertGreater(self.s.level("ball_value"), 5)
        self.assertGreaterEqual(self.s.state["coins"], 0)
        self.assertLess(self.s.state["coins"], self.s.cost("ball_value", self.s.level("ball_value")))

    async def test_junk_messages_are_refused(self):
        for msg in ({}, {"t": "nope"}, {"t": "buy"}, {"t": "buy", "id": ["x"]}, {"t": "prestige", "layer": {}},
                    {"t": "invest", "share": -5}, {"t": "peg", "kind": "gold", "to": 999}, {"t": "peg", "kind": "gold", "to": True}):
            with self.assertRaises(Reject, msg=str(msg)):
                self.s.act(msg)

    async def test_cashout_resets_the_run_and_keeps_the_rest(self):
        self.s.state.update(coins=5.0, run=80_000.0, lifetime=80_000.0)
        self.s.state["up"] = {"ball_value": 9, "sp_income": 2}
        self.s.drop()
        self.s.act({"t": "prestige", "layer": "cashout"})
        st = self.s.state
        self.assertGreaterEqual(st["layers"]["cashout"]["have"], 10)
        self.assertEqual((st["coins"], st["run"], st["lifetime"], st["up"], self.s.balls), (0, 0, 80_000, {"sp_income": 2}, {}))
        with self.assertRaises(Reject):
            self.s.act({"t": "prestige", "layer": "cashout"})

    async def test_ascend_clears_the_shop(self):
        self.s.state["layers"]["cashout"].update(have=100, earned=3000, times=4)
        self.s.state["up"] = {"sp_income": 5}
        self.s.act({"t": "prestige", "layer": "ascend"})
        self.assertEqual(self.s.state["layers"]["cashout"], {"have": 0, "earned": 0, "times": 4})
        self.assertEqual(self.s.state["up"], {})
        self.assertEqual(self.s.state["layers"]["ascend"]["have"], 3)

    async def test_bonus_pegs(self):
        with self.assertRaises(Reject):
            self.s.act({"t": "peg", "kind": "gold", "to": 3})  # owns none
        self.s.state["fund"] = 5e4
        self.s.act({"t": "peg", "kind": "gold", "to": 3})
        with self.assertRaises(Reject):
            self.s.act({"t": "peg", "kind": "gold", "to": 4})  # owns only one
        self.s.act({"t": "peg", "kind": "gold", "from": 3, "to": 4})
        self.assertEqual(self.s.state["pegs"], {"4": "gold"})
        ball = self.s.drop()
        ball["path"] = {"bucket": 1, "hits": [4] * 9}
        before = self.s.income
        self.s.land(ball["id"])
        self.assertAlmostEqual(self.s.state["coins"], before * 1.25 ** 5)  # five hits at most

    async def test_bonus_ball_cooldown(self):
        self.s.act({"t": "bonus"})
        self.assertEqual([b["tier"] for b in self.s.balls.values()], [1])
        self.assertEqual(self.s.in_flight(), 0)
        with self.assertRaises(Reject):
            self.s.act({"t": "bonus"})

    async def test_auto_drop_runs_and_waits_for_a_free_ball(self):
        self.s.state["up"] = {"auto_drop": 10}
        self.s.sockets.add(type("Sink", (), {"send": lambda self, m: None})())
        self.s.start()
        await asyncio.sleep(0.35)
        self.assertEqual(len(self.s.balls), 1)
        self.assertTrue(self.s._auto_waiting)
        self.s.land(next(iter(self.s.balls)))
        self.assertEqual(len(self.s.balls), 1)  # the next one dropped at once
        self.s.stop()

    async def test_offline_pay_is_capped(self):
        self.s.state["landed"] = 10
        self.s.state["last_seen"] = time.time() - 30 * 86400
        coins = self.s.welcome_back()["coins"]
        self.assertAlmostEqual(coins, self.s.coins_per_second() * B.OFFLINE_CAP * B.OFFLINE_RATE)
        self.assertIsNone(self.s.welcome_back())


class Hooks(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bus = HookBus()
        self.api = PluginAPI("t", self.bus)
        self.s = Session("p1", "Test", None, self.bus)

    def tearDown(self):
        self.s._clear_balls()

    async def test_filters_run_in_order_and_change_payouts(self):
        self.api.filter("payout", priority=20)(lambda pay, ctx: {**pay, "coins": pay["coins"] + 1})
        self.api.filter("payout", priority=5)(lambda pay, ctx: {**pay, "coins": 10})
        self.s.land(self.s.drop()["id"])
        self.assertEqual(self.s.state["coins"], 11)

    async def test_bad_filter_values_fall_back(self):
        self.api.filter("payout")(lambda pay, ctx: {**pay, "coins": float("nan"), "xp": -4})
        ball = self.s.drop()
        self.s.land(ball["id"])
        self.assertAlmostEqual(self.s.state["coins"], B.BUCKET_BASE[ball["path"]["bucket"]])

    async def test_reject_blocks_an_action(self):
        @self.api.filter("drop.before")
        def closed(spec, ctx):
            raise Reject("Closed")
        with self.assertRaisesRegex(Reject, "Closed"):
            self.s.drop()
        self.assertFalse(self.s.balls)

    async def test_failing_hook_is_isolated_then_switched_off(self):
        @self.api.filter("price")
        def broken(price, ctx):
            raise RuntimeError("boom")
        with self.assertLogs("pinkorpu.hooks", "ERROR"):
            for _ in range(MAX_FAILS + 5):
                self.assertEqual(self.bus.apply("price", 7), 7)
        self.assertTrue(self.bus.hooks[0].tripped)
        self.assertEqual(self.bus.hooks[0].calls, MAX_FAILS)

    async def test_async_actions_and_wildcards(self):
        seen = []

        @self.api.on("ball.*")
        async def watch(event, session):
            seen.append(event["event"])
        self.s.land(self.s.drop()["id"])
        await asyncio.sleep(0.01)
        self.assertEqual(seen, ["ball.dropped", "ball.landed"])

    async def test_event_loops_are_cut(self):
        self.api.on("a.b")(lambda e, s: self.bus.emit("a.b", {}))
        with self.assertLogs("pinkorpu.hooks", "ERROR"):
            self.bus.emit("a.b", {})

    async def test_plugins_load_toggle_and_survive_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "good.py").write_text("def setup(api):\n    api.filter('price')(lambda p, c: p * 2)\n")
            (folder / "bad.py").write_text("def setup(:")
            store = Store(folder / "x.db")
            manager = PluginManager(self.bus, folder, store)
            with self.assertLogs("pinkorpu.hooks", "ERROR"):
                manager.load_all()
            self.assertIn("SyntaxError", manager.plugins["bad"].error)
            self.assertEqual(self.bus.apply("price", 5), 10)
            manager.set_enabled("good", False)
            self.assertEqual(self.bus.apply("price", 5), 5)
            store.close()


if __name__ == "__main__":
    unittest.main()
