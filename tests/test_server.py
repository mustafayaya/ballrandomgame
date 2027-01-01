"""End to end over real sockets: sessions, game socket, webhooks, inbound hooks, admin."""
import asyncio
import base64
import hashlib
import hmac
import json
import os
import struct
import tempfile
import unittest

from server.app import App
from server.web import MAX_HEAD


class Client:
    def __init__(self, port):
        self.port, self.cookie = port, None

    async def http(self, method, path, body=None, headers=None, raw=None):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        data = b"" if body is None else json.dumps(body).encode()
        head = {"Host": f"127.0.0.1:{self.port}", "Content-Length": len(data), "Connection": "close", **(headers or {})}
        if body is not None:
            head.setdefault("Content-Type", "application/json")
        if self.cookie:
            head["Cookie"] = self.cookie
        writer.write(raw or (f"{method} {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in head.items()) + "\r\n").encode() + data)
        head, _, payload = (await asyncio.wait_for(reader.read(), 5)).partition(b"\r\n\r\n")
        writer.close()
        for line in head.decode().split("\r\n"):
            if line.lower().startswith("set-cookie:"):
                self.cookie = line.split(":", 1)[1].split(";")[0].strip()
        status = int(head.split()[1])
        return status, json.loads(payload) if b"application/json" in head and payload else payload

    async def ws(self, origin=None):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        origin = f"Origin: {origin}\r\n" if origin else ""
        writer.write((f"GET /ws HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n{origin}"
                      f"Cookie: {self.cookie}\r\nSec-WebSocket-Key: {base64.b64encode(b'x' * 16).decode()}\r\n\r\n").encode())
        head = await reader.readuntil(b"\r\n\r\n")
        return head, Socket(reader, writer)


class Socket:
    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer

    def send(self, message):
        data, mask = json.dumps(message).encode(), os.urandom(4)
        self.writer.write(bytes([0x81, 0x80 | len(data)]) + mask + bytes(c ^ mask[i & 3] for i, c in enumerate(data)))

    async def recv(self):
        _, n = await asyncio.wait_for(self.reader.readexactly(2), 5)
        if n == 126:
            n = struct.unpack(">H", await self.reader.readexactly(2))[0]
        elif n == 127:
            n = struct.unpack(">Q", await self.reader.readexactly(8))[0]
        return json.loads(await self.reader.readexactly(n))

    async def until(self, kind):
        while True:
            msg = await self.recv()
            for ev in [msg, *msg.get("ev", [])]:
                if ev["t"] == kind:
                    return ev


class Receiver:
    """A webhook endpoint that can be told to fail first."""

    def __init__(self, statuses=()):
        self.statuses, self.got, self.arrived = list(statuses), [], asyncio.Event()

    async def handle(self, reader, writer):
        head = (await reader.readuntil(b"\r\n\r\n")).decode()
        headers = {k.lower(): v.strip() for k, _, v in (line.partition(":") for line in head.split("\r\n")[1:]) if k}
        body = await reader.readexactly(int(headers["content-length"]))
        status = self.statuses.pop(0) if self.statuses else 200
        self.got.append((status, headers, body))
        writer.write(f"HTTP/1.1 {status} X\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())
        await writer.drain()
        writer.close()
        if status == 200:
            self.arrived.set()


class ServerTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = App(data=self.tmp.name, backoff=(0.01, 0.01, 0.01))
        self.server = await asyncio.start_server(self.app.server.handle, "127.0.0.1", 0, limit=MAX_HEAD)
        self.port = self.server.sockets[0].getsockname()[1]
        self.c = Client(self.port)
        self.auth = {"Authorization": "Bearer " + self.app.admin_token}

    async def asyncTearDown(self):
        self.server.close()
        self.app.shutdown()
        self.app.server.close_all()
        self.tmp.cleanup()

    async def test_session_play_and_save(self):
        self.assertEqual((await self.c.http("GET", "/api/me"))[0], 401)
        status, made = await self.c.http("POST", "/api/session")
        self.assertEqual((status, made["new"]), (201, True))
        self.assertEqual((await self.c.http("POST", "/api/session"))[1]["id"], made["id"])
        _, ws = await self.c.ws()
        hello = await ws.recv()
        self.assertEqual(hello["t"], "hello")
        ws.send({"t": "drop"})
        ball = await ws.until("ball")
        landed = await ws.until("landed")
        self.assertEqual(landed["id"], ball["id"])
        _, me = await self.c.http("GET", "/api/me")
        self.assertEqual(me["coins"], landed["coins"])
        ws.writer.close()
        await asyncio.sleep(0.05)
        self.app.world.get(made["id"]).settle()
        self.app.world.save()
        self.assertNotIn(made["id"], self.app.world.sessions)  # evicted, so this reload is from disk
        self.assertGreaterEqual((await self.c.http("GET", "/api/me"))[1]["coins"], landed["coins"])

    async def test_other_sites_cannot_use_the_session(self):
        await self.c.http("POST", "/api/session")
        head, _ = await self.c.ws(origin="https://evil.example")
        self.assertIn(b"403", head)
        status, _ = await self.c.http("POST", "/api/actions", {"t": "drop"}, {"Origin": "https://evil.example"})
        self.assertEqual(status, 403)

    async def test_http_edges(self):
        self.assertEqual((await self.c.http("GET", "/"))[0], 200)
        self.assertEqual((await self.c.http("GET", "/../server/app.py"))[0], 404)
        self.assertEqual((await self.c.http("GET", "/%2e%2e/data/admin_token"))[0], 404)
        self.assertEqual((await self.c.http("DELETE", "/api/health"))[0], 405)
        self.assertEqual((await self.c.http("", "", raw=b"nonsense\r\n\r\n"))[0], 400)
        await self.c.http("POST", "/api/session")
        self.assertEqual((await self.c.http("POST", "/api/actions", {"t": "buy", "id": "ball_value"}))[0], 409)

    async def test_names(self):
        await self.c.http("POST", "/api/session")
        other = Client(self.port)
        await other.http("POST", "/api/session")
        self.assertEqual((await self.c.http("POST", "/api/name", {"name": "Ada"}))[0], 200)
        self.assertEqual((await other.http("POST", "/api/name", {"name": "ada"}))[0], 409)
        self.assertEqual((await other.http("POST", "/api/name", {"name": "<b>x</b>"}))[0], 409)

    async def test_webhook_is_signed_retried_and_logged(self):
        receiver = Receiver([500, 503])
        endpoint = await asyncio.start_server(receiver.handle, "127.0.0.1", 0)
        url = f"http://127.0.0.1:{endpoint.sockets[0].getsockname()[1]}/hook"
        self.assertEqual((await self.c.http("POST", "/api/admin/webhooks", {"url": url, "events": ["*"]}))[0], 401)
        self.assertEqual((await self.c.http("POST", "/api/admin/webhooks", {"url": "file:///etc/passwd", "events": ["*"]}, self.auth))[0], 400)
        status, hook = await self.c.http("POST", "/api/admin/webhooks", {"url": url, "events": ["player.*"]}, self.auth)
        self.assertEqual(status, 201)
        await self.c.http("POST", "/api/session")
        await asyncio.wait_for(receiver.arrived.wait(), 5)
        self.assertEqual([s for s, *_ in receiver.got], [500, 503, 200])
        _, headers, body = receiver.got[-1]
        stamp, sig = (part.split("=", 1)[1] for part in headers["x-pinkorpu-signature"].split(","))
        self.assertEqual(sig, hmac.new(hook["secret"].encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest())
        self.assertEqual(json.loads(body)["event"], "player.created")
        await asyncio.sleep(0.05)
        _, view = await self.c.http("GET", "/api/admin/overview", headers=self.auth)
        self.assertEqual((view["deliveries"][0]["ok"], view["deliveries"][0]["attempts"]), (1, 3))
        self.assertNotIn("secret", view["webhooks"][0])
        endpoint.close()

    async def test_inbound_hook(self):
        await self.c.http("POST", "/api/session")
        _, ws = await self.c.ws()
        await ws.recv()
        self.assertEqual((await self.c.http("POST", "/hooks/in/wrong", {"action": "ball"}))[0], 404)
        path = f"/hooks/in/{self.app.inbound_token()}"
        self.assertEqual(await self.c.http("POST", path, {"action": "ball", "tier": 2, "text": "Hi"}), (200, {"ok": True, "players": 1}))
        self.assertEqual((await ws.until("ball"))["tier"], 2)
        self.assertEqual((await self.c.http("POST", path, {"action": "ball", "tier": 99}))[0], 400)
        await self.c.http("POST", path, {"action": "boost", "mult": 3, "seconds": 5})
        self.assertEqual((await self.c.http("GET", "/api/me"))[1]["boost"]["mult"], 3)


if __name__ == "__main__":
    unittest.main()
