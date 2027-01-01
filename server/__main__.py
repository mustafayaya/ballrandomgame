"""python3 -m server"""
import asyncio
import logging
import os
import signal

from .app import App
from .web import MAX_HEAD


async def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    host, port = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", 8420))
    app = App(**({"data": os.environ["PINKORPU_DATA"]} if os.environ.get("PINKORPU_DATA") else {}))
    server = await asyncio.start_server(app.server.handle, host, port, limit=MAX_HEAD)
    saver = asyncio.create_task(app.world.save_loop())
    logging.info("Game   http://%s:%d", "localhost" if host == "127.0.0.1" else host, port)
    logging.info("Admin  /admin  (token: %s)",
                 "from PINKORPU_ADMIN_TOKEN" if os.environ.get("PINKORPU_ADMIN_TOKEN") else "in data/admin_token")
    stop = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    await stop.wait()
    logging.info("Saving and shutting down")
    server.close()
    saver.cancel()
    app.shutdown()
    app.server.close_all()


asyncio.run(main())
