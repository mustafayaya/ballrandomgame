"""Not a test: prints how long a simple player takes to reach each goal.  python3 -m tests.pacing"""
from server.game import balance as B
from server.game.session import Session
from server.hooks import HookBus


def play(hours=12):
    s = Session("bot", "bot", None, HookBus())
    st, t, dt, seen, best = s.state, 0.0, 1.0, set(), 0

    def mark(key, text):
        if key not in seen:
            seen.add(key)
            print(f"{t / 60:8.1f} min  {text}")
    last = 0
    while t < hours * 3600:
        t += dt
        rate = min(1 / s.val("auto_drop") + 1.5, s.ball_cap * s.speed / B.FALL_SECONDS)
        s._earn(s.coins_per_second() / min(1 / s.val("auto_drop"), s.ball_cap * s.speed / B.FALL_SECONDS) * rate * dt)
        for i, odds in enumerate(B.BUCKET_ODDS):
            slot = st["buckets"][i]
            slot[1] += rate * dt * odds * s.val("ball_xp") * s.val("sp_xp")
            while slot[1] >= B.bucket_xp_needed(slot[0]):
                slot[1] -= B.bucket_xp_needed(slot[0]); slot[0] += 1
        for uid, (layer, u) in B.UPGRADES.items():
            purse, key = s._wallet(layer)
            while s.level(uid) < u.max and u.cost(s.level(uid)) <= purse[key]:
                purse[key] -= u.cost(s.level(uid)); st["up"][uid] = s.level(uid) + 1
        for goal in (100, 1e3, 2e4, 1e6, 1e9, 1e12, 1e15):
            if st["run"] >= goal: mark(goal, f"run coins {goal:.0e} levels {[s.level(u.id) for u in B.RUN]} buckets {[b[0] for b in st['buckets']]}")
        if s.invest_open() and t % 30 == 0 and st["coins"] > 1e4:
            st["fund"] += st["coins"] * .1; st["coins"] *= .9
        mark(("m", s.milestones), f"milestones {s.milestones}")
        for l in reversed(B.LAYERS):
            g, mine = s.prestige_gain(l), st["layers"][l.id]
            if g >= max(10 if l.id == "cashout" else 2, mine["earned"] * (.6 if l.id == "cashout" else 1)) and (l.id != "cashout" or t - last > 240):
                n = mine["times"]
                if n < 6 or n % 10 == 0: print(f"{t / 60:8.1f} min  {l.id} #{n + 1} gain {g} run {st['run']:.2e}")
                last = t
                s._clear_balls = lambda: None; s._schedule_auto = lambda: None; s.push = lambda e: None
                s.act_prestige({"layer": l.id})
                break


if __name__ == "__main__":
    play()
