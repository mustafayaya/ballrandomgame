"""Deterministic ball physics.

`web/js/physics.js` is a line-for-line mirror of this file. Both sides use only
+ - * / sqrt on IEEE doubles and the same integer PRNG, so a 32-bit seed yields
a bit-identical trajectory in Python and in the browser. The server therefore
decides every outcome and only ever sends the client a seed.
`tests/test_parity.py` guards that property: change both files together.

Ball weight does not appear here. Scaling gravity by `w` only replays the same
path sqrt(w) times faster, so weight is a playback speed and never affects odds.
"""
from math import floor, sqrt

PHYSICS = {
    "W": 756.0, "H": 780.0,
    "DT": 1 / 120, "G": 1700.0,
    "BALL_R": 19.0, "PEG_R": 8.0,
    "ROWS": 9, "PEG_Y0": 146.0, "PEG_DY": 58.0, "PEG_DX": 71.6,
    "SPAWN_Y": 40.0, "SPAWN_JITTER": 14.0,
    "BOUNCE": 0.36, "WALL_BOUNCE": 0.6, "SCATTER": 110.0,
    "HIT_V": 60.0, "LAND_Y": 716.0, "BUCKETS": 5, "MAX_STEPS": 2400,
}


class Rng:
    """mulberry32"""

    def __init__(self, seed):
        self.a = seed & 0xFFFFFFFF

    def next(self):
        self.a = (self.a + 0x6D2B79F5) & 0xFFFFFFFF
        t = self.a
        t = ((t ^ (t >> 15)) * (t | 1)) & 0xFFFFFFFF
        t ^= (t + (((t ^ (t >> 7)) * (t | 61)) & 0xFFFFFFFF)) & 0xFFFFFFFF
        return (t ^ (t >> 14)) / 4294967296


def peg_index(row, col):
    """Row r holds r + 2 pegs, numbered left to right, top to bottom."""
    return row * (row + 3) // 2 + col


PEG_COUNT = peg_index(PHYSICS["ROWS"], 0)


def simulate(seed, p=PHYSICS):
    """Run one ball to the bottom. Returns {steps, bucket, x, hits: [peg index, ...]}."""
    rng = Rng(seed)
    w, dt, g, ball_r = p["W"], p["DT"], p["G"], p["BALL_R"]
    rows, y0, dy_row, dx_col = p["ROWS"], p["PEG_Y0"], p["PEG_DY"], p["PEG_DX"]
    bounce, wall_bounce, scatter = p["BOUNCE"], p["WALL_BOUNCE"], p["SCATTER"]
    hit_v, land_y, max_steps = p["HIT_V"], p["LAND_Y"], p["MAX_STEPS"]
    reach = ball_r + p["PEG_R"]
    x = w / 2 + (rng.next() - 0.5) * p["SPAWN_JITTER"]
    y = p["SPAWN_Y"]
    vx = 0.0
    vy = 0.0
    steps = 0
    hits = []
    while y < land_y and steps < max_steps:
        steps += 1
        vy += g * dt
        x += vx * dt
        y += vy * dt
        if x < ball_r:
            x = ball_r
            vx = -vx * wall_bounce
        elif x > w - ball_r:
            x = w - ball_r
            vx = -vx * wall_bounce
        # Contact reach is under half the peg spacing, so only the nearest peg can touch.
        row = floor((y - y0) / dy_row + 0.5)
        if row < 0 or row >= rows:
            continue
        left = w / 2 - (row + 1) * dx_col / 2
        col = floor((x - left) / dx_col + 0.5)
        if col < 0 or col > row + 1:
            continue
        dx = x - (left + col * dx_col)
        dy = y - (y0 + row * dy_row)
        d2 = dx * dx + dy * dy
        if d2 >= reach * reach or d2 == 0:
            continue
        d = sqrt(d2)
        nx = dx / d
        ny = dy / d
        x += nx * (reach - d)
        y += ny * (reach - d)
        vn = vx * nx + vy * ny
        if vn < 0:
            vx -= (1 + bounce) * vn * nx
            vy -= (1 + bounce) * vn * ny
            vx += (rng.next() - 0.5) * scatter
            if -vn > hit_v:
                hits.append(peg_index(row, col))
    bucket = min(p["BUCKETS"] - 1, max(0, floor(x / (w / p["BUCKETS"]))))
    return {"steps": steps, "bucket": bucket, "x": x, "hits": hits}
