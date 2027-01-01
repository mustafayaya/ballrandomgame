"""Every tunable number in the game. The client gets the display half through
`client_config()`, so changing a value here needs no client change."""
from dataclasses import dataclass
from math import ceil, floor, sqrt
from typing import Callable

BUCKET_BASE = [1.5, 1.0, 0.5, 1.0, 1.5]
BUCKET_ODDS = [0.068, 0.23, 0.404, 0.23, 0.068]  # measured over 60,000 balls; for estimates only
FALL_SECONDS = 3.1                                  # average fall at 1.0x weight
BUCKET_LEVEL_STEP = 0.2

TIERS = [
    {"name": "", "mult": 1},
    {"name": "I", "mult": 10},
    {"name": "II", "mult": 50},
    {"name": "III", "mult": 250},
]
BONUS_COOLDOWN = 60.0
PEG_HIT_LIMIT = 5
OFFLINE_CAP = 4 * 3600
OFFLINE_RATE = 0.25


def bucket_xp_needed(level):
    return ceil(6 * 1.36 ** level)


def bucket_mult(index, level, step=BUCKET_LEVEL_STEP):
    return BUCKET_BASE[index] * (1 + step * level)


@dataclass(frozen=True)
class Upgrade:
    id: str
    name: str
    desc: str
    icon: str
    base: float
    growth: float
    max: int
    fmt: str
    value: Callable[[int], float]

    def cost(self, level):
        return ceil(self.base * self.growth ** level)


# Run upgrades: bought with coins, reset by a cashout.
RUN = [
    Upgrade("ball_count", "Ball Count", "More balls on the board at once", "balls", 10, 2.1, 39, "int", lambda n: 1 + n),
    Upgrade("ball_value", "Ball Value", "Base payout of every ball", "coin", 2, 1.42, 400, "coin", lambda n: (1 + n) * 2 ** (n // 10)),
    Upgrade("auto_drop", "Auto Drop", "Drops balls for you, faster", "clock", 30, 3.2, 10, "sec", lambda n: 3.5 * (5 / 7) ** n),
    Upgrade("ball_weight", "Ball Weight", "Heavier balls land sooner", "weight", 10, 2.3, 20, "mult", lambda n: 1 + 0.3 * n),
    Upgrade("ball_xp", "Ball XP", "Bucket XP from every landing", "star", 25, 1.9, 200, "xp", lambda n: (1 + n) * 2 ** (n // 10)),
]


@dataclass(frozen=True)
class Layer:
    """A prestige layer: convert progress into `currency`, reset everything below it."""
    id: str
    name: str
    currency: str
    source: str      # what is measured
    threshold: float
    exponent: float
    scale: float
    blurb: str
    shop: list

    def gain(self, amount, mult=1.0):
        if amount < self.threshold:
            return 0
        return floor(self.scale * (amount / self.threshold) ** self.exponent * mult)


LAYERS = [
    Layer("cashout", "Cashout", "SP", "coins earned this run", 20_000, 0.42, 10,
          "Trade this run for permanent Shop Points. Coins, upgrades and bucket levels reset.", [
        Upgrade("sp_income", "Fat Wallet", "More coins from every ball", "coin", 5, 1.45, 60, "mult", lambda n: 1 + 0.5 * n),
        Upgrade("sp_xp", "Quick Learner", "More bucket XP", "star", 5, 1.6, 30, "mult", lambda n: 1 + 0.5 * n),
        Upgrade("sp_balls", "Deep Pockets", "Extra balls from the start", "balls", 15, 2.2, 10, "plus", lambda n: n),
        Upgrade("sp_start", "Head Start", "Coins at the start of a run", "coin", 10, 2.0, 12, "coin", lambda n: 0 if n == 0 else 100 * 5 ** (n - 1)),
        Upgrade("sp_luck", "Lucky Drops", "Chance a ball turns Tier I", "star", 20, 1.8, 15, "pct", lambda n: 0.01 * n),
        Upgrade("sp_buckets", "Golden Buckets", "Multiplier per bucket level", "bucket", 25, 1.7, 20, "pct", lambda n: BUCKET_LEVEL_STEP + 0.02 * n),
        Upgrade("sp_bonus", "Better Bonus", "Raises the bonus ball tier", "gift", 60, 8.0, 2, "tier", lambda n: 1 + n),
    ]),
    Layer("ascend", "Ascend", "Stars", "SP earned since ascending", 2_500, 0.5, 3,
          "Give up your Shop Points and their upgrades for Stars.", [
        Upgrade("st_income", "Starlight", "Doubles all income", "coin", 2, 1.7, 30, "mult", lambda n: 2 ** n),
        Upgrade("st_sp", "Sharp Broker", "More SP per cashout", "star", 2, 1.8, 20, "mult", lambda n: 1 + 0.5 * n),
        Upgrade("st_auto", "Autobuyer", "Buys run upgrades for you", "clock", 4, 1, 1, "onoff", lambda n: n),
        Upgrade("st_pegs", "Peg Power", "Stronger bonus pegs", "peg", 3, 2.0, 10, "mult", lambda n: 1 + 0.2 * n),
        Upgrade("st_speed", "Time Warp", "Balls fall faster", "weight", 3, 2.0, 5, "mult", lambda n: 1 + 0.1 * n),
    ]),
    Layer("supreme", "Supreme", "Crowns", "Stars earned since reaching Supreme", 150, 0.5, 1,
          "The top of the ladder. Trades Stars and investments for Crowns.", [
        Upgrade("cr_income", "Royal Mint", "Multiplies all income by ten", "coin", 1, 2.0, 10, "mult", lambda n: 10 ** n),
        Upgrade("cr_stars", "Constellation", "Doubles Stars from ascending", "star", 1, 2.0, 10, "mult", lambda n: 2 ** n),
        Upgrade("cr_buckets", "Royal Buckets", "Bucket levels at run start", "bucket", 2, 2.0, 6, "plus", lambda n: 5 * n),
    ]),
]
LAYER = {layer.id: layer for layer in LAYERS}

PEG_KINDS = {
    "gold": {"name": "Gold peg", "desc": "+25% ball value per hit"},
    "xp": {"name": "XP peg", "desc": "+100% bucket XP per hit"},
}
PEG_GOLD, PEG_XP = 0.25, 1.0

# Investing opens after the first cashout and survives cashouts and ascensions.
MILESTONES = [
    (5e4, "gold"), (5e5, "xp"), (5e6, "gold"), (1e8, "xp"),
    (5e9, "gold"), (5e11, "gold"), (5e13, "xp"), (5e16, "gold"),
]
MILESTONE_INCOME = 0.25

UPGRADES = {u.id: (None, u) for u in RUN}
UPGRADES.update({u.id: (layer.id, u) for layer in LAYERS for u in layer.shop})


def fall_speed(weight, warp=1.0):
    return sqrt(weight) * warp


def client_config(physics):
    def pub(u):
        return {"id": u.id, "name": u.name, "desc": u.desc, "icon": u.icon, "fmt": u.fmt, "max": u.max}
    return {
        "physics": physics,
        "tiers": TIERS,
        "bonusCooldown": BONUS_COOLDOWN,
        "pegHitLimit": PEG_HIT_LIMIT,
        "pegKinds": PEG_KINDS,
        "milestones": [{"at": at, "kind": kind} for at, kind in MILESTONES],
        "milestoneIncome": MILESTONE_INCOME,
        "run": [pub(u) for u in RUN],
        "layers": [{"id": l.id, "name": l.name, "currency": l.currency, "source": l.source,
                    "threshold": l.threshold, "blurb": l.blurb, "shop": [pub(u) for u in l.shop]} for l in LAYERS],
    }
