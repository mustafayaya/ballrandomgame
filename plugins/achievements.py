"""Achievements. Also the reference plugin: actions, saved per-player data, toasts and client state."""

GOALS = [
    # id, name, how, test(session, event)
    ("first_drop", "Gravity Works", "Land your first ball", lambda s, e: s.state["landed"] >= 1),
    ("hundred", "Regular", "Land 100 balls", lambda s, e: s.state["landed"] >= 100),
    ("ten_k", "Peg Whisperer", "Land 10,000 balls", lambda s, e: s.state["landed"] >= 10_000),
    ("edge", "Living on the Edge", "Hit an outer bucket", lambda s, e: e["event"] == "ball.landed" and e["data"]["bucket"] in (0, 4)),
    ("rich", "Pocket Money", "Earn 1,000 coins in a run", lambda s, e: s.state["run"] >= 1_000),
    ("million", "Millionaire", "Earn 1M coins in a run", lambda s, e: s.state["run"] >= 1e6),
    ("trillion", "Pennies to Trillions", "Earn 1T coins in a run", lambda s, e: s.state["run"] >= 1e12),
    ("all_five", "Full House", "Get every bucket to level 5", lambda s, e: all(b[0] >= 5 for b in s.state["buckets"])),
    ("tier_two", "Heavy Hitter", "Land a Tier II ball", lambda s, e: e["event"] == "ball.landed" and e["data"]["tier"] >= 2),
    ("cashout", "Fresh Start", "Cash out", lambda s, e: s.state["layers"]["cashout"]["times"] > 0),
    ("invest", "Investor", "Reach an investment milestone", lambda s, e: s.milestones > 0),
    ("ascend", "Stargazer", "Ascend", lambda s, e: s.state["layers"]["ascend"]["times"] > 0),
    ("supreme", "Crowned", "Reach Supreme", lambda s, e: s.state["layers"]["supreme"]["times"] > 0),
]


def setup(api):
    def check(event, session):
        done = session.ext("achievements")
        for gid, name, _, test in GOALS:
            if gid not in done and test(session, event):
                done[gid] = int(event["at"])
                session.toast(f"Achievement: {name}", "trophy")
                api.emit("achievement.unlocked", {"id": gid, "name": name}, session)

    for event in ("ball.landed", "prestige.completed", "milestone.reached"):
        api.on(event)(check)

    @api.filter("state.view")
    def view(extra, ctx):
        done = ctx["session"].ext("achievements")
        extra["achievements"] = [{"name": name, "how": how, "done": gid in done} for gid, name, how, _ in GOALS]
