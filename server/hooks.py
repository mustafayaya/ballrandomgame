"""The hook bus: how anything outside the core game rules plugs in.

Two kinds of hook:
  filter  runs inline, may change a value or refuse an action by raising Reject.
  action  is told something happened. May be sync or async, cannot change it.

A hook that raises never breaks the game. It is logged, skipped, and switched
off after MAX_FAILS consecutive failures.
"""
import asyncio
import copy
import fnmatch
import importlib.util
import inspect
import logging
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("pinkorpu.hooks")
MAX_FAILS = 20
MAX_DEPTH = 8

FILTERS = {
    "drop.before": "Ball about to drop: {tier, value, source}. Reject to block it.",
    "payout": "Coins and XP for a landing: {coins, xp, mult, bucket, tier, value, gold_hits, xp_hits}.",
    "price": "Cost of one upgrade level, as a number. ctx: upgrade, level.",
    "bonus.before": "Bonus ball about to be granted: {tier, cooldown}. Verify an ad or purchase here.",
    "prestige.before": "Prestige about to happen: {layer, gain}.",
    "offline.before": "Offline earnings about to be paid: {coins, seconds}.",
    "inbound.before": "Inbound webhook command: {action, player, ...}.",
    "state.view": "Extra JSON for the client, sent as state.x. Add your own key.",
}
ACTIONS = {
    "player.created": "A new player was created.",
    "player.connected": "First socket of a player opened.",
    "player.disconnected": "Last socket of a player closed.",
    "ball.dropped": "{ball, tier, source}",
    "ball.landed": "{ball, bucket, tier, coins, xp, mult}",
    "bucket.leveled": "{bucket, level, mult}",
    "upgrade.purchased": "{upgrade, level, spent, currency}",
    "bonus.granted": "{tier}",
    "milestone.reached": "{index, at, peg}",
    "prestige.completed": "{layer, gain, currency}",
    "achievement.unlocked": "{id, name} (from the achievements plugin)",
    "inbound.received": "{action, player}",
}


class Reject(Exception):
    """Raise from a filter to refuse the action. The message is shown to the player."""


@dataclass(eq=False)
class Hook:
    event: str
    fn: object
    kind: str
    priority: int
    plugin: str
    calls: int = 0
    errors: int = 0
    fails: int = 0
    total_ms: float = 0.0
    tripped: bool = False
    last_error: str = ""

    def failed(self, exc):
        self.errors += 1
        self.fails += 1
        self.last_error = f"{type(exc).__name__}: {exc}"
        log.error("hook %s/%s failed: %s", self.plugin, self.event, self.last_error, exc_info=exc)
        if self.fails >= MAX_FAILS and not self.tripped:
            self.tripped = True
            log.error("hook %s/%s switched off after %d failures in a row", self.plugin, self.event, MAX_FAILS)

    def info(self):
        return {"event": self.event, "kind": self.kind, "plugin": self.plugin, "priority": self.priority,
                "calls": self.calls, "errors": self.errors, "tripped": self.tripped, "lastError": self.last_error,
                "avgMs": round(self.total_ms / self.calls, 4) if self.calls else 0}


class HookBus:
    def __init__(self):
        self.hooks: list[Hook] = []
        self.recent = deque(maxlen=200)
        self.sinks = []      # called with every event envelope; the webhook dispatcher is one
        self._seq = 0
        self._depth = 0
        self._tasks = set()

    def add(self, kind, event, fn, priority=10, plugin="core"):
        if kind == "filter":
            if event not in FILTERS:
                raise ValueError(f"unknown filter {event!r}; known: {', '.join(FILTERS)}")
            if inspect.iscoroutinefunction(fn):
                raise ValueError(f"filter {event!r} must be a plain function; do async work in an action")
        elif not any(ch in event for ch in "*?[") and event not in ACTIONS and "." not in event:
            raise ValueError(f"action name {event!r} should look like 'thing.happened'")
        self.hooks.append(Hook(event, fn, kind, priority, plugin))
        self.hooks.sort(key=lambda h: h.priority)

    def remove(self, plugin):
        self.hooks = [h for h in self.hooks if h.plugin != plugin]

    def apply(self, event, value, **ctx):
        for hook in self.hooks:
            if hook.kind != "filter" or hook.event != event or hook.tripped:
                continue
            start = time.perf_counter()
            hook.calls += 1
            try:
                # Work on a copy so a hook that dies halfway leaves no half-made change behind.
                candidate = copy.copy(value)
                result = hook.fn(candidate, ctx)
                value = candidate if result is None else result
                hook.fails = 0
            except Reject:
                hook.fails = 0
                raise
            except Exception as exc:
                hook.failed(exc)
            finally:
                hook.total_ms += (time.perf_counter() - start) * 1000
        return value

    def emit(self, event, data, session=None):
        if self._depth >= MAX_DEPTH:
            log.error("dropping %s: hooks are emitting events in a loop", event)
            return
        self._seq += 1
        envelope = {"id": f"evt_{int(time.time() * 1000):x}{self._seq:x}", "event": event, "at": time.time(),
                    "player": {"id": session.id, "name": session.name} if session else None, "data": data}
        self.recent.append(envelope)
        self._depth += 1
        try:
            for hook in list(self.hooks):
                if hook.kind != "action" or hook.tripped or not fnmatch.fnmatchcase(event, hook.event):
                    continue
                start = time.perf_counter()
                hook.calls += 1
                try:
                    result = hook.fn(envelope, session)
                    if inspect.isawaitable(result):
                        self._spawn(hook, result)
                    else:
                        hook.fails = 0
                except Exception as exc:
                    hook.failed(exc)
                finally:
                    hook.total_ms += (time.perf_counter() - start) * 1000
        finally:
            self._depth -= 1
        for sink in self.sinks:
            sink(envelope)

    def _spawn(self, hook, awaitable):
        async def run():
            try:
                await asyncio.wait_for(awaitable, 10)
                hook.fails = 0
            except Exception as exc:
                hook.failed(exc)
        task = asyncio.get_running_loop().create_task(run())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)


class PluginAPI:
    """Handed to a plugin's setup(). Decorators register hooks under the plugin's name."""

    def __init__(self, name, bus):
        self.name = name
        self.log = logging.getLogger(f"pinkorpu.plugin.{name}")
        self._bus = bus

    def on(self, event, priority=10):
        def register(fn):
            self._bus.add("action", event, fn, priority, self.name)
            return fn
        return register

    def filter(self, event, priority=10):
        def register(fn):
            self._bus.add("filter", event, fn, priority, self.name)
            return fn
        return register

    def emit(self, event, data, session=None):
        self._bus.emit(event, data, session)


@dataclass
class Plugin:
    name: str
    path: Path
    doc: str = ""
    enabled: bool = False
    error: str = ""


@dataclass
class PluginManager:
    bus: HookBus
    folder: Path
    store: object
    plugins: dict = field(default_factory=dict)

    def load_all(self):
        """(Re)scan the folder and (re)load every enabled plugin from disk."""
        for name in self.plugins:
            self.bus.remove(name)
        self.plugins = {}
        for path in sorted(self.folder.glob("*.py")):
            if path.stem.startswith("_"):
                continue
            plugin = Plugin(path.stem, path)
            self.plugins[plugin.name] = plugin
            try:
                module = self._import(path)
            except Exception as exc:
                plugin.error = f"{type(exc).__name__}: {exc}"
                log.error("plugin %s did not load", plugin.name, exc_info=exc)
                continue
            plugin.doc = (module.__doc__ or "").strip()
            wanted = self.store.get_setting(f"plugin:{plugin.name}", getattr(module, "ENABLED", True))
            if wanted:
                self._start(plugin, module)

    def set_enabled(self, name, enabled):
        plugin = self.plugins[name]
        self.bus.remove(name)
        plugin.enabled = False
        plugin.error = ""
        if enabled:
            try:
                self._start(plugin, self._import(plugin.path))
            except Exception as exc:
                plugin.error = f"{type(exc).__name__}: {exc}"
        self.store.set_setting(f"plugin:{name}", bool(enabled))
        return plugin

    def _import(self, path):
        spec = importlib.util.spec_from_file_location(f"pinkorpu_plugin_{path.stem}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def _start(self, plugin, module):
        try:
            module.setup(PluginAPI(plugin.name, self.bus))
            plugin.enabled = True
        except Exception as exc:
            self.bus.remove(plugin.name)
            plugin.error = f"{type(exc).__name__}: {exc}"
            log.error("plugin %s setup failed", plugin.name, exc_info=exc)
