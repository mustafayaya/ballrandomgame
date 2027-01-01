"""The serverless version must play exactly like the server. Both get the same saved games,
clock, seeds and player actions; after every action the whole state and view are compared."""
import copy
import json
import math
import random
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from server.game import balance as B
from server.game.physics import PEG_COUNT
from server.game.session import Session, fresh_state
from server.hooks import HookBus, PluginManager, Reject
from server.store import Store
from tests.test_parity import ENGINE
from tools.pages import ROOT, outputs

NOW = 1_800_000_000.0


class Generated(unittest.TestCase):
    def test_files_are_up_to_date(self):
        for path, text in outputs().items():
            self.assertEqual(path.read_text(), text, f"{path.name} is stale: run python3 -m tools.pages")


def saved_game(rng, rich):
    """A random but legal save, from a first run up to deep late game."""
    st = fresh_state()
    st["last_seen"] = NOW
    if rich:
        st["coins"] = st["run"] = st["lifetime"] = 10 ** rng.uniform(2, 20)
        st["fund"] = 10 ** rng.uniform(3, 18)
        st["buckets"] = [[rng.randrange(30), 0.0] for _ in range(5)]
        for uid, (_, u) in B.UPGRADES.items():
            st["up"][uid] = rng.randrange(min(u.max, 40) + 1)
        for layer, top in (("cashout", 1e6), ("ascend", 1e4), ("supreme", 50)):
            n = int(rng.uniform(0, top))
            st["layers"][layer] = {"have": n, "earned": n, "times": rng.randrange(1, 4)}
        kinds = [k for at, k in B.MILESTONES if st["fund"] >= at]
        st["pegs"] = {str(p): k for p, k in zip(rng.sample(range(PEG_COUNT), len(kinds)), kinds) if rng.random() < 0.8}
    return st


def script(rng):
    steps = []
    for _ in range(60):
        kind = rng.choice(["ball"] * 5 + ["bonus", "wait", "buy", "buy", "buy", "invest", "peg", "peg", "prestige", "auto", "away"])
        if kind == "ball":
            steps.append({"do": "ball", "lucky": rng.random() < 0.3})
        elif kind in ("wait", "away"):
            steps.append({"do": kind, "s": rng.choice([5, 61, 4000, 90000])})
        else:
            steps.append({"do": "act", "msg": {
                "bonus": lambda: {"t": "bonus"},
                "buy": lambda: {"t": "buy", "id": rng.choice([*B.UPGRADES, "nope"]), "max": rng.random() < 0.5},
                "invest": lambda: {"t": "invest", "share": rng.choice([0.1, 0.5, 1, 3])},
                "peg": lambda: {"t": "peg", "kind": rng.choice(["gold", "xp", "bad"]),
                                "from": rng.choice([None, None, rng.randrange(PEG_COUNT)]),
                                "to": rng.choice([None, rng.randrange(PEG_COUNT), rng.randrange(PEG_COUNT), 999])},
                "prestige": lambda: {"t": "prestige", "layer": rng.choice(["cashout", "cashout", "ascend", "supreme", "x"])},
                "auto": lambda: {"t": "auto", "on": rng.random() < 0.5},
            }[kind]()})
    return steps


class Timer:
    def cancel(self):
        pass


class Loop:
    def call_later(self, *_):
        return Timer()


def clean(session):
    state, view = copy.deepcopy(session.state), session.view()
    view.pop("name")  # only the leaderboard uses it
    state["ext"].setdefault("achievements", {})
    return json.loads(json.dumps({"state": state, "view": view}))


def play_python(case, plugins):
    clock = [NOW]
    seeds = iter(case["seeds"])
    out = []
    lucky = [False]
    with mock.patch("server.game.session.time.time", lambda: clock[0]), \
            mock.patch("server.hooks.time.time", lambda: clock[0]), \
            mock.patch("server.game.session.time.monotonic", lambda: clock[0]), \
            mock.patch("server.game.session.secrets.randbits", lambda _: next(seeds)), \
            mock.patch("server.game.session.secrets.randbelow", lambda _: 0 if lucky[0] else 9_999), \
            mock.patch("server.game.session.asyncio.get_running_loop", Loop):
        s = Session("p", "Test", copy.deepcopy(case["save"]), plugins)
        for step in case["steps"]:
            note = None
            try:
                if step["do"] == "ball":
                    lucky[0] = step["lucky"]
                    s.land(s.drop()["id"])
                elif step["do"] == "wait":
                    clock[0] += step["s"]
                elif step["do"] == "away":
                    s.state["last_seen"] = clock[0]
                    clock[0] += step["s"]
                    note = s.welcome_back()
                else:
                    s.act(step["msg"])
                    s.settle()
            except Reject as exc:
                note = str(exc)
            out.append({"note": note, **clean(s)})
    return out


DRIVER = """
const show = typeof print === 'function' ? print : console.log;
show(JSON.stringify(CASES.map(({ save, seeds, steps }) => {
  let now = NOW, lucky = false, i = 0;
  const env = { now: () => now, clock: () => now, later: () => 0, cancel() {}, seed: () => seeds[i++], chance: (p) => lucky && p > 0 };
  const g = new Game(save, () => {}, env);
  return steps.map((step) => {
    let note = null;
    try {
      if (step.do === 'ball') { lucky = step.lucky; g.land(g.drop().id); }
      else if (step.do === 'wait') now += step.s;
      else if (step.do === 'away') { g.state.last_seen = now; now += step.s; note = g.welcomeBack(); }
      else { g.act(step.msg); g.settle(); }
    } catch (e) { if (!(e instanceof Reject)) throw e; note = e.message; }
    g.state.ext.achievements ??= {};
    return JSON.parse(JSON.stringify({ note, state: g.state, view: g.view() }));
  });
})));
"""


@unittest.skipUnless(ENGINE, "needs jsc or node")
class SameGame(unittest.TestCase):
    def same(self, ours, theirs, where):
        if isinstance(ours, dict):
            self.assertIsInstance(theirs, dict, where)
            self.assertEqual(set(ours), set(theirs), where)
            for k in ours:
                self.same(ours[k], theirs[k], f"{where}.{k}")
        elif isinstance(ours, list):
            self.assertEqual(len(ours), len(theirs), where)
            for i, (a, b) in enumerate(zip(ours, theirs)):
                self.same(a, b, f"{where}[{i}]")
        elif isinstance(ours, (int, float)) and not isinstance(ours, bool):
            # Spending almost everything leaves a balance made of rounding, so judge it against total earnings.
            slack = self.lifetime * 1e-13 if where.endswith(".coins") else 0
            self.assertTrue(math.isclose(ours, theirs, rel_tol=1e-9, abs_tol=1e-6 + slack), f"{where}: {ours} != {theirs}")
        else:
            self.assertEqual(ours, theirs, where)

    def test_same_numbers_after_every_action(self):
        rng = random.Random(11)
        cases = [{"save": saved_game(rng, rich=i % 4 > 0), "steps": script(rng),
                  "seeds": [rng.getrandbits(32) for _ in range(120)]} for i in range(60)]
        js = ROOT / "web/js"
        code = "".join("\n".join(line for line in (js / f).read_text().splitlines() if not line.startswith("import ")).replace("export ", "") + "\n"
                       for f in ("physics.js", "browser/rules.js", "browser/game.js"))
        code += f"const NOW = {NOW}, CASES = {json.dumps(cases)};\n{DRIVER}"
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "game.js"
            file.write_text(code)
            done = subprocess.run([ENGINE, str(file)], capture_output=True, text=True, timeout=120)
            self.assertEqual(done.returncode, 0, done.stderr + done.stdout[:800])
            theirs = json.loads(done.stdout)
            store = Store(Path(tmp) / "t.db")
            bus = HookBus()
            PluginManager(bus, ROOT / "plugins", store).load_all()
            seen = set()
            for n, case in enumerate(cases):
                for i, (a, b) in enumerate(zip(play_python(case, bus), theirs[n], strict=True)):
                    step = case["steps"][i]
                    self.lifetime = a["state"]["lifetime"]
                    self.same(a, b, f"case {n} step {i} {step}")
                    if step["do"] == "act" and a["note"] is None:
                        seen.add(step["msg"]["t"] + ":" + step["msg"].get("layer", ""))
            store.close()
        # The comparison means little unless the scripts really reached these.
        self.assertLessEqual({"buy:", "bonus:", "invest:", "peg:", "prestige:cashout", "prestige:ascend", "prestige:supreme"}, seen)


if __name__ == "__main__":
    unittest.main()
