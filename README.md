# Pinkorpu

A browser Plinko clicker inspired by [PLINKO! on CrazyGames](https://www.crazygames.com/game/plinko-rpu). Drop balls, level up buckets, buy upgrades, and climb Cashout, Invest, Ascend and Supreme.

**Play it:** https://mustafayaya.github.io/ballrandomgame/

Built and tested on Python 3.14. It uses only the standard library: no packages to install, no build step.

```bash
python3 -m server
```

The game is at http://localhost:8420 and the admin page at http://localhost:8420/admin. The admin token is written to `data/admin_token` on first start.

## How it works

The server decides everything. For each ball it picks a random seed, simulates the fall, and sends only the seed to the browser. The browser runs the same simulation to draw it, so what you see always matches what you are paid.

| Path | What it is |
| --- | --- |
| `server/game/balance.py` | Every price, multiplier and threshold |
| `server/game/physics.py`, `web/js/physics.js` | The shared simulation. Change both together |
| `server/game/session.py` | Rules for one player: drops, payouts, buying, prestige |
| `server/hooks.py` | Hook bus and plugin loader |
| `server/webhooks.py` | Outgoing webhooks |
| `server/web.py`, `server/app.py` | HTTP and WebSocket server, routes |
| `plugins/` | Your plugins |
| `web/` | The client |

## The GitHub Pages version

GitHub Pages cannot run Python, so the page it serves (`index.html` in the top folder) runs the whole game in the browser and saves it in that browser's storage. The rules, prices and odds are the same. What needs a server is missing: the leaderboard, plugins, webhooks, the inbound hook and the admin page.

Pages publishes the `main` branch, so a push updates the site. After changing prices, physics, achievements or `web/index.html`, rebuild its files first:

```bash
python3 -m tools.pages
```

`web/js/browser/game.js` mirrors `server/game/session.py`: change both together. `tests/test_browser.py` plays the same games on both and compares every number.

## Hooks

There are three ways to connect to the game. The admin page lists every hook name and what it carries.

### Plugins

Put a Python file in `plugins/`, then press "Reload from disk" on the admin page.

```python
"""Triple pay for outer buckets."""
from server.hooks import Reject

def setup(api):
    @api.filter("payout")                 # filters can change a value...
    def outer(pay, ctx):
        if pay["bucket"] in (0, 4):
            pay["coins"] *= 3

    @api.filter("bonus.before")           # ...or refuse an action
    def members_only(offer, ctx):
        if not ctx["session"].ext("club").get("member"):
            raise Reject("Join the club first")

    @api.on("prestige.completed")         # actions are told what happened; async is fine
    async def cheer(event, session):
        session.toast("Nice one!", "star")
```

- `session` offers `toast()`, `boost()`, `grant_coins()`, `drop()`, and `ext(name)` for data saved with the player.
- Filters run lowest `priority` first and must be quick, since they run inside the game loop.
- A plugin that crashes never stops the game. After 20 failures in a row its hook is switched off.
- Set `ENABLED = False` in a plugin to ship it switched off. `happy_hour.py` does this.

### Outgoing webhooks

Add an address and event names (`prestige.completed`, `bucket.*`) on the admin page. Each event is a JSON POST. Failed deliveries are retried three times, in order, and an endpoint is switched off after 15 failed deliveries in a row.

Check the signature with the secret shown when you create the webhook:

```python
stamp, sig = (p.split("=", 1)[1] for p in headers["X-Pinkorpu-Signature"].split(","))
good = hmac.compare_digest(sig, hmac.new(secret.encode(), stamp.encode() + b"." + body, "sha256").hexdigest())
```

`ball.*` fires for every ball, which is a lot of requests on a busy board.

### Inbound hook

Other services can act on the game by POSTing to the secret address on the admin page:

```json
{ "action": "ball", "tier": 2, "count": 3, "player": "SwiftOtter42", "text": "Thanks for the sub!" }
```

`action` is `ball`, `boost` (`mult`, `seconds`) or `toast` (`text`). Leave out `player` to reach everyone online.

## Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `PORT`, `HOST` | `8420`, `127.0.0.1` | Where to listen |
| `PINKORPU_DATA` | `data/` | Database and token folder |
| `PINKORPU_ADMIN_TOKEN` | generated | Admin token |
| `PINKORPU_SECURE_COOKIES` | off | Set to `1` when served over HTTPS |

To host it publicly, put it behind an HTTPS proxy that passes WebSockets and keeps the `Host` header. Run one process: live games are held in memory and saved to SQLite every five seconds. Behind a proxy, per-address rate limits see the proxy's address.

## Tests

```bash
python3 -m unittest
```

`python3 -m tests.pacing` prints how long a simple player takes to reach each goal, which helps when changing prices.
