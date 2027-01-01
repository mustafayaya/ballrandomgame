"""A small asyncio HTTP/1.1 + WebSocket server on the standard library.

Supports what this game needs: routes with {params}, JSON, static files, keep-alive
and RFC 6455 text frames. Put a TLS proxy in front of it for public hosting.
"""
import asyncio
import base64
import hashlib
import json
import logging
import mimetypes
import re
import struct
from email.utils import formatdate
from http import HTTPStatus
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

log = logging.getLogger("pinkorpu.web")
MAX_HEAD, MAX_BODY, MAX_FRAME = 16 * 1024, 64 * 1024, 16 * 1024
IDLE = 75
WS_GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
SECURITY = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
                               "font-src https://fonts.gstatic.com; img-src 'self' data:; frame-ancestors 'self'",
}


class HTTPError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


class Request:
    def __init__(self, method, target, headers, body, peer):
        parts = urlsplit(target)
        self.method, self.path, self.headers, self.body, self.peer = method, unquote(parts.path), headers, body, peer
        self.query = {k: v[-1] for k, v in parse_qs(parts.query).items()}
        self.params = {}
        self.cookies = {}
        for item in headers.get("cookie", "").split(";"):
            key, sep, value = item.strip().partition("=")
            if sep:
                self.cookies[key] = value

    def json(self):
        if not self.headers.get("content-type", "").startswith("application/json"):
            raise HTTPError(415, "Send application/json")
        try:
            data = json.loads(self.body or b"{}")
        except ValueError:
            raise HTTPError(400, "Body is not valid JSON") from None
        if not isinstance(data, dict):
            raise HTTPError(400, "Body must be a JSON object")
        return data

    def same_origin(self):
        origin = self.headers.get("origin")
        return origin is None or urlsplit(origin).netloc == self.headers.get("host")


class Response:
    def __init__(self, body=b"", status=200, headers=None):
        self.status, self.headers = status, dict(headers or {})
        if isinstance(body, (dict, list)):
            body = json.dumps(body, separators=(",", ":")).encode()
            self.headers.setdefault("Content-Type", "application/json")
            self.headers.setdefault("Cache-Control", "no-store")
        self.body = body


class WebSocket:
    def __init__(self, reader, writer):
        self.reader, self.writer, self.closed = reader, writer, False

    def _frame(self, opcode, data=b""):
        if self.closed or self.writer.is_closing():
            return
        n = len(data)
        head = bytes([0x80 | opcode])
        if n < 126:
            head += bytes([n])
        elif n < 65536:
            head += b"\x7e" + struct.pack(">H", n)
        else:
            head += b"\x7f" + struct.pack(">Q", n)
        self.writer.write(head + data)

    def send(self, message):
        if self.writer.transport.get_write_buffer_size() > 1_000_000:
            self.closed = True           # client stopped reading
            self.writer.transport.abort()
            return
        self._frame(1, json.dumps(message, separators=(",", ":")).encode())

    async def _read_frame(self):
        b0, b1 = await self.reader.readexactly(2)
        n = b1 & 0x7F
        if n == 126:
            n = struct.unpack(">H", await self.reader.readexactly(2))[0]
        elif n == 127:
            n = struct.unpack(">Q", await self.reader.readexactly(8))[0]
        if not b1 & 0x80 or n > MAX_FRAME or b0 & 0x70:
            raise ConnectionError("bad websocket frame")
        mask = await self.reader.readexactly(4)
        data = await self.reader.readexactly(n)
        return b0 & 0x80, b0 & 0x0F, bytes(c ^ mask[i & 3] for i, c in enumerate(data))

    async def __aiter__(self):
        """Yield parsed JSON objects until the socket closes."""
        parts, pinged = b"", False
        while not self.closed:
            try:
                fin, opcode, data = await asyncio.wait_for(self._read_frame(), 30)
            except asyncio.TimeoutError:
                if pinged:
                    return
                pinged = True
                self._frame(9)
                continue
            except (asyncio.IncompleteReadError, ConnectionError, OSError):
                return
            pinged = False
            if opcode == 8:
                self._frame(8, data[:2])
                return
            if opcode == 9:
                self._frame(10, data)
            elif opcode in (0, 1):
                parts += data
                if len(parts) > MAX_FRAME:
                    return
                if fin:
                    raw, parts = parts, b""
                    try:
                        message = json.loads(raw)
                    except ValueError:
                        continue
                    if isinstance(message, dict):
                        yield message


class Server:
    def __init__(self, static):
        self.static = Path(static).resolve()
        self.routes = []
        self.sockets = {}
        self.pages = {"/": "index.html", "/admin": "admin.html"}
        self._writers = set()

    def route(self, method, pattern):
        regex = re.compile(re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", pattern))

        def register(fn):
            self.routes.append((method, regex, fn))
            return fn
        return register

    def websocket(self, path):
        def register(fn):
            self.sockets[path] = fn
            return fn
        return register

    async def handle(self, reader, writer):
        self._writers.add(writer)
        try:
            while await self._one(reader, writer):
                pass
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, ConnectionError, OSError):
            pass
        except asyncio.LimitOverrunError:
            pass
        finally:
            self._writers.discard(writer)
            writer.close()

    def close_all(self):
        for writer in list(self._writers):
            writer.close()

    async def _one(self, reader, writer):
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), IDLE)
        lines = head.decode("latin-1").split("\r\n")
        try:
            method, target, version = lines[0].split(" ")
            headers = {}
            for line in lines[1:-2]:
                key, sep, value = line.partition(":")
                if not sep:
                    raise ValueError
                headers[key.strip().lower()] = value.strip()
            length = int(headers.get("content-length", 0))
            if length < 0 or not target.startswith("/"):
                raise ValueError
        except ValueError:
            await self._write(writer, Response({"error": "Bad request"}, 400), "GET", False)
            return False
        if length > MAX_BODY or "transfer-encoding" in headers:
            await self._write(writer, Response({"error": "Body too large or chunked"}, 413), method, False)
            return False
        body = await asyncio.wait_for(reader.readexactly(length), IDLE)
        peer = writer.get_extra_info("peername")
        request = Request(method, target, headers, body, peer[0] if peer else "")

        if headers.get("upgrade", "").lower() == "websocket" and request.path in self.sockets:
            await self._upgrade(request, reader, writer)
            return False
        keep = version == "HTTP/1.1" and headers.get("connection", "").lower() != "close"
        await self._write(writer, await self._dispatch(request), method, keep)
        return keep

    async def _dispatch(self, request):
        try:
            allowed = False
            for method, regex, fn in self.routes:
                match = regex.fullmatch(request.path)
                if not match:
                    continue
                allowed = True
                if method == request.method:
                    request.params = match.groupdict()
                    result = fn(request)
                    if asyncio.iscoroutine(result):
                        result = await result
                    return result if isinstance(result, Response) else Response(result)
            if allowed:
                raise HTTPError(405, "Method not allowed")
            if request.method in ("GET", "HEAD"):
                return self._file(request)
            raise HTTPError(404, "Not found")
        except HTTPError as exc:
            return Response({"error": exc.message}, exc.status)
        except Exception:
            log.exception("%s %s failed", request.method, request.path)
            return Response({"error": "Server error"}, 500)

    def _file(self, request):
        path = (self.static / self.pages.get(request.path, request.path.lstrip("/"))).resolve()
        if not path.is_relative_to(self.static) or not path.is_file():
            raise HTTPError(404, "Not found")
        stat = path.stat()
        tag = f'"{stat.st_mtime_ns:x}-{stat.st_size:x}"'
        headers = {"ETag": tag, "Cache-Control": "no-cache"}
        if request.headers.get("if-none-match") == tag:
            return Response(b"", 304, headers)
        kind = "text/javascript" if path.suffix == ".js" else mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        headers["Content-Type"] = kind + ("; charset=utf-8" if kind.startswith("text/") else "")
        return Response(path.read_bytes(), 200, headers)

    async def _write(self, writer, response, method, keep):
        headers = {"Date": formatdate(usegmt=True), **SECURITY, **response.headers,
                   "Content-Length": str(len(response.body)), "Connection": "keep-alive" if keep else "close"}
        lines = [f"HTTP/1.1 {response.status} {HTTPStatus(response.status).phrase}"]
        lines += [f"{k}: {v}" for k, v in headers.items()]
        writer.write(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1") + (b"" if method == "HEAD" else response.body))
        await writer.drain()

    async def _upgrade(self, request, reader, writer):
        key = request.headers.get("sec-websocket-key", "")
        if not key or not request.same_origin():
            await self._write(writer, Response({"error": "Forbidden"}, 403), "GET", False)
            return
        accept = base64.b64encode(hashlib.sha1(key.encode() + WS_GUID).digest()).decode()
        writer.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                      f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode())
        ws = WebSocket(reader, writer)
        try:
            await self.sockets[request.path](request, ws)
        finally:
            ws.closed = True
