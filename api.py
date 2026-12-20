"""The daemon's small LAN API, so Claude sessions on other machines can set the status
line and read the inbox (status.py and inbox.py use it when config.json has "remote").

    GET  /health              no key; {"ok", "state", "at"} for health checks
    GET  /status              {"set": {...}, "alive": {...}}
    PUT  /status              {"text": "...", "status": "online|idle|dnd"}; answers once the
                              status is on Discord: {"set", "shown": true|false, "after": s}
    GET  /inbox?scope=unread|all&since=HOURS
    POST /inbox/read          {"ids": [...]} or {"all": true}

Every route but /health needs the header X-Augie-Key with the key in .api_key (or
AUGIE_API_KEY). With no key configured the API does not start. It never posts to Discord
and never runs anything: it only reads and writes the status and inbox files.
"""
import asyncio, hmac, time

from aiohttp import web

import augie_config
import store

DEFAULT_BIND = "0.0.0.0:47632"
CONFIRM_SECONDS = 10     # PUT /status waits up to this long for the status to reach Discord


def make_app(key, log, session=None):
    @web.middleware
    async def auth(request, handler):
        if request.path != "/health":
            given = request.headers.get("X-Augie-Key", "")
            if not hmac.compare_digest(given.encode(), key.encode()):
                return web.json_response({"error": "bad or missing X-Augie-Key"}, status=401)
        return await handler(request)

    async def health(request):
        alive = store.read_alive() or {}
        fresh = alive.get("state") == "online" and time.time() - alive.get("at", 0) < 30
        return web.json_response({"ok": fresh, "state": alive.get("state"), "at": alive.get("at")},
                                 status=200 if fresh else 503)

    async def get_status(request):
        return web.json_response({"set": store.status_record(), "alive": store.read_alive()})

    async def put_status(request):
        body = await request.json()
        rec = store.write_status(body.get("text", ""), body.get("status", "online"))
        log(f"api: status set from {request.remote}")
        want, began = (rec["text"], rec["status"]), time.monotonic()
        shown = False
        if session is not None:            # wait until the gateway has sent it to Discord
            session.poke.set()
            while time.monotonic() - began < CONFIRM_SECONDS:
                if session.shown == want:
                    shown = True
                    break
                await asyncio.sleep(0.2)
        return web.json_response({"set": rec, "shown": shown,
                                  "after": round(time.monotonic() - began, 1)})

    async def get_inbox(request):
        since = request.query.get("since")
        entries = store.select(request.query.get("scope", "unread"), float(since) if since else None)
        return web.json_response({"entries": entries, "unread": store.unread_count()})

    async def post_read(request):
        body = await request.json()
        n = store.mark_read(None if body.get("all") else [str(i) for i in body.get("ids", [])])
        return web.json_response({"marked": n})

    app = web.Application(middlewares=[auth], client_max_size=64 * 1024)
    app.add_routes([web.get("/health", health), web.get("/status", get_status), web.put("/status", put_status),
                    web.get("/inbox", get_inbox), web.post("/inbox/read", post_read)])
    return app


async def start(conf, log, session=None):
    """Starts the API if a key is configured. Returns the runner (or None). With the
    gateway session, PUT /status answers only once the new status is on Discord."""
    key = augie_config.api_key()
    if not key:
        log("api: no .api_key / AUGIE_API_KEY; LAN API not started")
        return None
    host, _, port = (conf.get("api_bind") or DEFAULT_BIND).rpartition(":")
    runner = web.AppRunner(make_app(key, log, session), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, host or "0.0.0.0", int(port)).start()
    log(f"api: listening on {host}:{port}")
    return runner
