"""Keep Second Shift Augie online in Discord, show the current task as his status, and
handle what Discord sends him (inbox and slash commands, in features.py).

The one daemon that holds the bot's Discord Gateway connection (that is what makes a bot
show as online). It mirrors the text in presence_status.json into the bot's custom status;
change the text with status.py and this process picks it up within a few seconds. Every
dispatch event goes to features.Features, which keeps the inbox and answers /augie and /music.

    pythonw presence.py            # run in the background (no window)
    python  presence.py --once     # connect, show online for 20 s, exit (a test)

Needs `websockets` and `aiohttp`. Reads the bot token from .secret next to this file and
never logs it. Intents: guilds, guild messages, DMs, and Message Content (privileged; if the
Developer Portal refuses it, the daemon drops it and carries on with mentions and DMs only).
"""
import asyncio, json, os, random, socket, sys, time

import websockets

import api
import augie_config
import features
import store
from store import read_status, write_alive

LOG_FILE = os.path.join(augie_config.DATA_DIR, "presence.log")
GATEWAY = "wss://gateway.discord.gg/?v=10&encoding=json"
SINGLETON_PORT = 47631           # bound on 127.0.0.1 so a second copy exits at once
POLL_SECONDS = 3                 # how often the status file is checked
MIN_UPDATE_GAP = 6               # Discord allows 5 presence updates per 20 s; stay well under
FATAL_CLOSE = {4004, 4010, 4011, 4012, 4013, 4014}   # bad token, bad shard/intents: retrying can't help
INTENT_GUILDS, INTENT_GUILD_MESSAGES, INTENT_DMS, INTENT_MESSAGE_CONTENT = 1 << 0, 1 << 9, 1 << 12, 1 << 15
INTENTS = INTENT_GUILDS | INTENT_GUILD_MESSAGES | INTENT_DMS | INTENT_MESSAGE_CONTENT


def log(msg):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n"
    if os.environ.get("AUGIE_LOG_STDOUT"):           # in the container: docker logs shows it too
        print(line, end="", flush=True)
    try:
        if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > 512_000:
            os.replace(LOG_FILE, LOG_FILE + ".1")
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass


token = augie_config.token


def presence_payload(text, status):
    activities = [{"name": "Custom Status", "type": 4, "state": text}] if text else []
    return {"since": None, "activities": activities, "status": status, "afk": False}


class Session:
    def __init__(self, bot=None):
        self.bot = bot             # features.Features, or None for a bare presence connection
        self.intents = INTENTS
        self.seq = None
        self.session_id = None
        self.resume_url = None
        self.acked = True
        self.shown = None      # (text, status) last sent to Discord
        self.last_send = 0.0
        self.poke = asyncio.Event()   # set by the LAN API so a new status goes out at once

    async def heartbeat(self, ws, interval):
        await asyncio.sleep(interval * random.random())
        while True:
            if not self.acked:
                log("heartbeat not acknowledged; reconnecting")
                await ws.close(code=4000)
                return
            self.acked = False
            await ws.send(json.dumps({"op": 1, "d": self.seq}))
            await asyncio.sleep(interval)

    async def watch_status(self, ws):
        while True:
            try:
                await asyncio.wait_for(self.poke.wait(), POLL_SECONDS)
            except asyncio.TimeoutError:
                pass
            self.poke.clear()
            want = read_status()
            if want != self.shown:
                gap = MIN_UPDATE_GAP - (time.time() - self.last_send)
                if gap > 0:                       # rate limit: wait out the gap, then send
                    await asyncio.sleep(gap)
                    want = read_status()
            write_alive("online", text=self.shown[0] if self.shown else "")
            if want != self.shown:
                await ws.send(json.dumps({"op": 3, "d": presence_payload(*want)}))
                self.shown, self.last_send = want, time.time()
                write_alive("online", text=want[0])
                log(f"status -> {want[1]}: {want[0]!r}")

    async def run_once(self, tok, stop_after=None):
        """One gateway connection. Returns True if a resume should be tried next."""
        url = self.resume_url + "/?v=10&encoding=json" if (self.session_id and self.resume_url) else GATEWAY
        tasks = []
        try:
            async with websockets.connect(url, max_size=None, open_timeout=30) as ws:
                hello = json.loads(await ws.recv())
                interval = hello["d"]["heartbeat_interval"] / 1000
                self.acked = True
                tasks.append(asyncio.create_task(self.heartbeat(ws, interval)))
                if self.session_id:
                    await ws.send(json.dumps({"op": 6, "d": {"token": tok, "session_id": self.session_id, "seq": self.seq}}))
                else:
                    want = read_status()
                    await ws.send(json.dumps({"op": 2, "d": {
                        "token": tok, "intents": self.intents,
                        "properties": {"os": "windows", "browser": "augie-presence", "device": "augie-presence"},
                        "presence": presence_payload(*want)}}))
                    self.shown, self.last_send = want, time.time()
                started = time.time()
                async for raw in ws:
                    msg = json.loads(raw)
                    op = msg.get("op")
                    if msg.get("s") is not None:
                        self.seq = msg["s"]
                    if op == 0 and self.bot is not None:
                        self.bot.on_dispatch(msg.get("t"), msg.get("d") or {})
                    if op == 0 and msg.get("t") == "READY":
                        self.session_id = msg["d"]["session_id"]
                        self.resume_url = msg["d"].get("resume_gateway_url")
                        log(f"online as {msg['d']['user']['username']} (status: {self.shown[0]!r})")
                        write_alive("online", text=self.shown[0])
                        tasks.append(asyncio.create_task(self.watch_status(ws)))
                    elif op == 0 and msg.get("t") == "RESUMED":
                        log("resumed")
                        self.shown = None          # resend the status after a resume
                        tasks.append(asyncio.create_task(self.watch_status(ws)))
                    elif op == 1:
                        await ws.send(json.dumps({"op": 1, "d": self.seq}))
                    elif op == 11:
                        self.acked = True
                    elif op == 7:
                        log("gateway asked for a reconnect")
                        await ws.close(code=4000)
                        return True
                    elif op == 9:
                        log(f"session invalid (resumable: {msg.get('d')})")
                        if not msg.get("d"):
                            self.session_id = None
                        await asyncio.sleep(1 + 4 * random.random())
                        await ws.close(code=4000)
                        return bool(msg.get("d"))
                    if stop_after and time.time() - started > stop_after:
                        await ws.close(code=1000)
                        return False
        finally:
            for t in tasks:
                t.cancel()
        return True


async def main(once=False):
    tok = token()
    bot = features.Features(tok, log, read_status)
    session = Session(bot)
    backoff = 2
    lan = None if once else await api.start(bot.conf, log, session)
    try:
        await run_forever(session, tok, once, backoff)
    finally:
        await bot.close()
        if lan:
            await lan.cleanup()


async def run_forever(session, tok, once, backoff):
    while True:
        try:
            await session.run_once(tok, stop_after=20 if once else None)
            if once:
                return
            backoff = 2
        except websockets.ConnectionClosed as e:
            code = e.rcvd.code if e.rcvd else None
            if code == 4014 and session.intents & INTENT_MESSAGE_CONTENT:
                log("Message Content intent refused; carrying on without it (mentions and DMs still work)")
                session.intents &= ~INTENT_MESSAGE_CONTENT
                session.session_id = None
                continue
            if code in FATAL_CLOSE:
                log(f"fatal close {code}: {e.rcvd.reason if e.rcvd else ''}; stopping")
                write_alive("stopped", reason=f"close {code}")
                return
            if code in (4007, 4009):       # bad sequence, session timed out: start fresh
                session.session_id = None
            log(f"connection closed ({code}); reconnecting")
        except (OSError, asyncio.TimeoutError, websockets.WebSocketException) as e:
            log(f"network error: {type(e).__name__}; retry in {backoff}s")
            write_alive("reconnecting")
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 120)
        await asyncio.sleep(1 + random.random())


if __name__ == "__main__":
    guard = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        guard.bind(("127.0.0.1", SINGLETON_PORT))
    except OSError:
        sys.exit("presence.py is already running")
    try:
        asyncio.run(main(once="--once" in sys.argv))
    except KeyboardInterrupt:
        pass
    finally:
        write_alive("stopped")
        log("stopped")
