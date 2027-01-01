"""Outgoing webhooks: signed, ordered per endpoint, retried, logged."""
import asyncio
import fnmatch
import hashlib
import hmac
import json
import logging
import secrets
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

log = logging.getLogger("pinkorpu.webhooks")
BACKOFF = (1, 4, 16)          # seconds between the 4 attempts
QUEUE_LIMIT = 1000
DISABLE_AFTER = 15            # deliveries failed in a row


def sign(secret, timestamp, body):
    return hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def _post(url, body, headers):
    request = urllib.request.Request(url, body, headers, method="POST")
    try:
        with _opener.open(request, timeout=5) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        with exc:
            return exc.code


class Webhooks:
    def __init__(self, store, backoff=BACKOFF):
        self.store = store
        self.backoff = backoff
        self.hooks = {w["id"]: w for w in store.webhooks()}
        self.queues = {}
        self.workers = {}
        self.dropped = {}
        self.fails = {}

    def __call__(self, envelope):
        """Event sink for the hook bus."""
        for w in self.hooks.values():
            if w["enabled"] and any(fnmatch.fnmatchcase(envelope["event"], p) for p in w["events"]):
                self.enqueue(w["id"], envelope)

    def enqueue(self, wid, envelope):
        queue = self.queues.setdefault(wid, asyncio.Queue(QUEUE_LIMIT))
        if queue.full():
            queue.get_nowait()
            self.dropped[wid] = self.dropped.get(wid, 0) + 1
        queue.put_nowait(envelope)
        if wid not in self.workers:
            self.workers[wid] = asyncio.get_running_loop().create_task(self._work(wid, queue))

    async def _work(self, wid, queue):
        while True:
            envelope = await queue.get()
            hook = self.hooks.get(wid)
            if hook is None:
                return
            try:
                await self._deliver(hook, envelope)
            except Exception:
                log.exception("webhook %s worker error", wid)

    async def _deliver(self, hook, envelope):
        body = json.dumps(envelope, separators=(",", ":")).encode()
        status, error, start = None, None, time.perf_counter()
        for attempt in range(1, len(self.backoff) + 2):
            stamp = str(int(time.time()))
            headers = {
                "Content-Type": "application/json", "User-Agent": "Pinkorpu-Webhooks/1",
                "X-Pinkorpu-Event": envelope["event"], "X-Pinkorpu-Delivery": envelope["id"],
                "X-Pinkorpu-Signature": f"t={stamp},v1={sign(hook['secret'], stamp, body)}",
            }
            status, error = None, None
            try:
                status = await asyncio.to_thread(_post, hook["url"], body, headers)
            except Exception as exc:
                error = str(getattr(exc, "reason", exc))[:200]
            if status is not None and 200 <= status < 300:
                break
            # A 4xx will not fix itself, except timeouts and rate limits.
            if status is not None and 400 <= status < 500 and status not in (408, 429):
                break
            if attempt <= len(self.backoff):
                await asyncio.sleep(self.backoff[attempt - 1])
        ok = status is not None and 200 <= status < 300
        ms = int((time.perf_counter() - start) * 1000)
        self.store.add_delivery(hook["id"], envelope["event"], envelope["id"], ok, status, attempt, ms, error)
        self.fails[hook["id"]] = 0 if ok else self.fails.get(hook["id"], 0) + 1
        if self.fails[hook["id"]] >= DISABLE_AFTER and hook["enabled"]:
            log.warning("webhook %s switched off after %d failed deliveries", hook["id"], DISABLE_AFTER)
            self.update(hook["id"], enabled=False)

    # --- management ---

    @staticmethod
    def check(url, events):
        parts = urlsplit(url if isinstance(url, str) else "")
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("url must be a full http(s) address")
        if not (isinstance(events, list) and 0 < len(events) <= 30
                and all(isinstance(e, str) and 0 < len(e) <= 60 for e in events)):
            raise ValueError("events must be a list like [\"prestige.completed\", \"bucket.*\"]")

    def create(self, url, events):
        self.check(url, events)
        hook = {"id": "wh_" + secrets.token_hex(6), "url": url, "events": events,
                "secret": "whsec_" + secrets.token_urlsafe(24), "enabled": True, "created": time.time()}
        self.hooks[hook["id"]] = hook
        self.store.put_webhook(hook)
        return hook

    def update(self, wid, **changes):
        hook = {**self.hooks[wid], **changes}
        self.check(hook["url"], hook["events"])
        self.hooks[wid] = hook
        self.fails[wid] = 0
        self.store.put_webhook(hook)
        return hook

    def delete(self, wid):
        del self.hooks[wid]
        self.queues.pop(wid, None)
        worker = self.workers.pop(wid, None)
        if worker:
            worker.cancel()
        self.store.delete_webhook(wid)

    def test(self, wid):
        self.enqueue(wid, {"id": "evt_test_" + secrets.token_hex(4), "event": "webhook.test", "at": time.time(),
                           "player": None, "data": {"message": "It works!"}})

    def public(self, hook):
        """Everything except the secret, which is shown only once, at creation."""
        queue = self.queues.get(hook["id"])
        return {**{k: v for k, v in hook.items() if k != "secret"},
                "queued": queue.qsize() if queue else 0, "dropped": self.dropped.get(hook["id"], 0)}

    def stop(self):
        for worker in self.workers.values():
            worker.cancel()
