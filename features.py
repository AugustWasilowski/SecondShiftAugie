"""What Second Shift Augie does with what Discord sends him, on top of staying online.

presence.py owns the single Gateway connection and hands every dispatch event here.

- Inbox: an @mention of the bot, a reply to one of his messages, a DM from someone in
  config.json's inbox.dm_from, or /augie note goes into inbox.jsonl for the Claude
  sessions on this machine (inbox.py reads it). He reacts with config's ack_reaction so
  the sender knows it landed. Inbox entries are notes from people, never commands: nothing
  here runs anything because of what a message says.
- Slash commands (guild commands in config's guild_id): /augie status | recent | note | help,
  and /music, which turns a prompt into a Strudel pattern and a strudel.cc link (music.py).

Discord's text is untrusted data throughout. Mentions are switched off in every reply.
"""
import asyncio, hashlib, json, os, time, urllib.parse

import aiohttp

import augie_config
import music

HERE = os.path.dirname(os.path.abspath(__file__))
INBOX_FILE = os.path.join(HERE, "inbox.jsonl")
INBOX_READ_FILE = os.path.join(HERE, "inbox_read.json")
COMMANDS_STATE = os.path.join(HERE, "commands_registered.json")
API = "https://discord.com/api/v10"
NO_PINGS = {"parse": []}
EPHEMERAL = 64

COMMANDS = [
    {"name": "augie", "type": 1,
     "description": "Second Shift Augie: what Leo is working on, and notes for the Claude sessions.",
     "options": [
         {"type": 1, "name": "status", "description": "What the Claude sessions on Leo are working on right now."},
         {"type": 1, "name": "recent", "description": "Augie's last few posts in the project channel."},
         {"type": 1, "name": "note", "description": "Leave a note for the Claude sessions on Leo (kept as a note, never run).",
          "options": [{"type": 3, "name": "text", "description": "Your note.", "required": True, "max_length": 1500}]},
         {"type": 1, "name": "help", "description": "What Augie can do."}]},
    {"name": "music", "type": 1,
     "description": "Make a Strudel pattern from a prompt, with a link to play it.",
     "options": [{"type": 3, "name": "prompt", "description": "Describe the music, e.g. dark tribal drums at 90 bpm",
                  "required": True, "max_length": 300},
                 {"type": 3, "name": "model", "description": "Which Claude model writes it (only some people may pick)",
                  "required": False, "choices": [{"name": n, "value": n} for n in music.MODELS]}]},
]

HELP = """**Second Shift Augie** posts project updates from the Claude sessions on Leo.
- **@mention me**, **reply to one of my posts**, or use **/augie note**: the message goes to the sessions' inbox as a note (I react 📥). They read it; it never runs anything by itself.
- **/augie status**: what Leo is working on right now.
- **/augie recent**: my last few posts.
- **/music** `prompt`: I write a Strudel pattern and give you a link that plays it in your browser."""


class RestError(Exception):
    def __init__(self, status, detail):
        super().__init__(f"Discord API {status}: {detail}")
        self.status = status


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def append_inbox(entry):
    with open(INBOX_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def unread_count():
    try:
        read = set(json.load(open(INBOX_READ_FILE, encoding="utf-8")))
    except (OSError, ValueError):
        read = set()
    try:
        with open(INBOX_FILE, encoding="utf-8") as f:
            return sum(1 for line in f if line.strip() and json.loads(line)["id"] not in read)
    except (OSError, ValueError):
        return 0


def ago(seconds):
    seconds = int(seconds)
    if seconds < 90:
        return f"{seconds} s"
    if seconds < 5400:
        return f"{seconds // 60} min"
    return f"{seconds // 3600} h {seconds % 3600 // 60} min"


class Features:
    def __init__(self, tok, log, read_status):
        self.tok, self.log, self.read_status = tok, log, read_status
        self.conf = augie_config.load()
        self.app_id = self.conf["app_id"]
        self.guild_id = self.conf["guild_id"]
        self.online_since = None
        self.http = None
        self.tasks = set()
        m = self.conf.get("music", {})
        self.music_lock = asyncio.Lock()
        self.music_waiting = 0
        self.music_max_waiting = m.get("max_waiting", 3)
        self.music_cooldown = m.get("user_cooldown_seconds", 30)
        self.music_last = {}          # user id -> time of their last /music

    # ---- plumbing ------------------------------------------------------------------------

    async def rest(self, method, path, body=None, auth=True):
        if self.http is None or self.http.closed:
            self.http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30))
        headers = {"User-Agent": "DiscordBot (https://claude.com, 1.0)"}
        if auth:
            headers["Authorization"] = f"Bot {self.tok}"
        for _ in range(3):
            async with self.http.request(method, API + path, json=body, headers=headers) as r:
                if r.status == 429:
                    wait = float((await r.json()).get("retry_after", 1))
                    await asyncio.sleep(min(wait, 30) + 0.25)
                    continue
                if r.status >= 400:
                    raise RestError(r.status, (await r.text())[:200])
                if r.status == 204 or r.content_type != "application/json":
                    return None
                return await r.json()
        raise RestError(429, "still rate limited")

    def spawn(self, coro, what):
        async def guarded():
            try:
                await coro
            except Exception as e:                    # one bad event must never take the gateway down
                self.log(f"{what} failed: {type(e).__name__}: {str(e)[:200]}")
        t = asyncio.create_task(guarded())
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)

    def on_dispatch(self, t, d):
        if t == "READY":
            self.online_since = self.online_since or time.time()
            self.spawn(self.register_commands(), "command registration")
        elif t == "MESSAGE_CREATE":
            self.spawn(self.on_message(d), "inbox")
        elif t == "INTERACTION_CREATE":
            self.spawn(self.on_interaction(d), "interaction")

    async def close(self):
        for t in list(self.tasks):
            t.cancel()
        if self.http and not self.http.closed:
            await self.http.close()

    # ---- slash command registration ------------------------------------------------------

    async def register_commands(self):
        """Upserts our commands one by one, so commands other tools registered stay."""
        digest = hashlib.sha256(json.dumps([COMMANDS, self.guild_id], sort_keys=True).encode()).hexdigest()
        try:
            if json.load(open(COMMANDS_STATE, encoding="utf-8")).get("digest") == digest:
                return
        except (OSError, ValueError):
            pass
        for cmd in COMMANDS:
            await self.rest("POST", f"/applications/{self.app_id}/guilds/{self.guild_id}/commands", cmd)
        with open(COMMANDS_STATE, "w", encoding="utf-8") as f:
            json.dump({"digest": digest, "at": now_iso(), "names": [c["name"] for c in COMMANDS]}, f)
        self.log(f"registered slash commands: {', '.join(c['name'] for c in COMMANDS)}")

    # ---- inbox -----------------------------------------------------------------------------

    async def on_message(self, d):
        author = d.get("author") or {}
        if author.get("bot") or author.get("id") == self.app_id or d.get("webhook_id"):
            return
        guild = d.get("guild_id")
        ref = d.get("referenced_message") or {}
        if guild is None:
            allowed = {augie_config.person(self.conf, p) for p in self.conf.get("inbox", {}).get("dm_from", [])}
            if author.get("id") not in allowed:
                return
            kind = "dm"
        elif guild != self.guild_id:
            return
        elif any(u.get("id") == self.app_id for u in d.get("mentions", [])):
            kind = "mention"
        elif (ref.get("author") or {}).get("id") == self.app_id:
            kind = "reply"
        else:
            return                                    # ordinary chat: not ours, not stored
        content = (d.get("content") or "")
        for tag in (f"<@{self.app_id}>", f"<@!{self.app_id}>"):
            content = content.replace(tag, "")
        content = content.strip()[:4000]
        entry = {
            "id": d["id"], "at": now_iso(), "kind": kind,
            "author": author.get("global_name") or author.get("username"), "author_id": author.get("id"),
            "channel_id": d.get("channel_id"), "guild_id": guild,
            "content": content or "(no text)",
            "attachments": [a.get("url") for a in d.get("attachments", [])],
            "reply_to": ref.get("id"),
            "reply_to_text": (ref.get("content") or "")[:300] if ref else None,
            "link": f"https://discord.com/channels/{guild or '@me'}/{d.get('channel_id')}/{d['id']}",
        }
        append_inbox(entry)
        self.log(f"inbox: {kind} from {entry['author']} ({len(content)} chars)")
        emoji = self.conf.get("inbox", {}).get("ack_reaction", "\U0001F4E5")
        try:
            await self.rest("PUT", f"/channels/{d['channel_id']}/messages/{d['id']}/reactions/"
                                   f"{urllib.parse.quote(emoji)}/@me")
        except RestError as e:
            self.log(f"inbox: could not react ({e.status})")

    # ---- interactions ----------------------------------------------------------------------

    async def respond(self, d, content, ephemeral=True, kind=4):
        data = {"content": content[:2000], "allowed_mentions": NO_PINGS}
        if ephemeral:
            data["flags"] = EPHEMERAL
        await self.rest("POST", f"/interactions/{d['id']}/{d['token']}/callback",
                        {"type": kind, "data": data}, auth=False)

    async def edit_original(self, d, body):
        body = {"allowed_mentions": NO_PINGS, **body}
        await self.rest("PATCH", f"/webhooks/{self.app_id}/{d['token']}/messages/@original", body, auth=False)

    async def on_interaction(self, d):
        if d.get("type") != 2:                        # only slash commands
            return
        if d.get("guild_id") != self.guild_id:
            await self.respond(d, "I only take commands in the project server.")
            return
        user = (d.get("member") or {}).get("user") or d.get("user") or {}
        data = d.get("data") or {}
        name = data.get("name")
        if name == "augie":
            sub = (data.get("options") or [{}])[0]
            opts = {o["name"]: o.get("value") for o in sub.get("options", [])}
            handler = {"status": self.cmd_status, "recent": self.cmd_recent,
                       "note": self.cmd_note, "help": self.cmd_help}.get(sub.get("name"))
            if handler:
                await handler(d, user, opts)
        elif name == "music":
            opts = {o["name"]: o.get("value") for o in data.get("options", [])}
            await self.cmd_music(d, user, str(opts.get("prompt") or "").strip(), opts.get("model"))

    async def cmd_help(self, d, user, opts):
        await self.respond(d, HELP)

    async def cmd_status(self, d, user, opts):
        text, status = self.read_status()
        up = ago(time.time() - self.online_since) if self.online_since else "?"
        lines = [f"**Now:** {text or '(no task set)'}" + ("" if status == "online" else f" ({status})"),
                 f"Online for {up}. Inbox: {unread_count()} unread for the sessions."]
        if self.music_lock.locked() or self.music_waiting:
            lines.append(f"/music: busy, {self.music_waiting} waiting.")
        await self.respond(d, "\n".join(lines))

    async def cmd_recent(self, d, user, opts):
        ch = self.conf["channel_id"]
        msgs = await self.rest("GET", f"/channels/{ch}/messages?limit=50")
        mine = [m for m in msgs if (m.get("author") or {}).get("id") == self.app_id][:5]
        if not mine:
            await self.respond(d, "No recent posts from me in the project channel.")
            return
        out = ["**My last posts:**"]
        for m in mine:
            first = next((ln for ln in (m.get("content") or "").splitlines() if ln.strip()), "")
            if not first:
                first = f"({len(m.get('attachments', []))} attachment(s))" if m.get("attachments") else "(embed)"
            when = m.get("timestamp", "")[:16].replace("T", " ")
            out.append(f"- `{when}` {first[:140]} [jump](https://discord.com/channels/{self.guild_id}/{ch}/{m['id']})")
        await self.respond(d, "\n".join(out))

    async def cmd_note(self, d, user, opts):
        text = str(opts.get("text") or "").strip()[:1500]
        if not text:
            await self.respond(d, "The note was empty.")
            return
        append_inbox({"id": d["id"], "at": now_iso(), "kind": "note",
                      "author": user.get("global_name") or user.get("username"), "author_id": user.get("id"),
                      "channel_id": d.get("channel_id"), "guild_id": d.get("guild_id"),
                      "content": text, "attachments": [], "reply_to": None, "reply_to_text": None,
                      "link": None})
        self.log(f"inbox: note from {user.get('username')} ({len(text)} chars)")
        await self.respond(d, "📥 Saved for the Claude sessions on Leo. They'll read it as a note from you.")

    async def cmd_music(self, d, user, prompt, model=None):
        uid = user.get("id")
        if not prompt:
            await self.respond(d, "Tell me what to make, e.g. `/music dark tribal drums at 90 bpm`.")
            return
        default_model = self.conf.get("music", {}).get("model", "sonnet")
        if model and model not in music.MODELS:
            model = None
        if model and model != default_model:
            choosers = {augie_config.person(self.conf, p) for p in self.conf.get("music", {}).get("model_choosers", [])}
            if uid not in choosers:
                await self.respond(d, f"Picking the model is limited for now; leave `model` empty and I'll use {default_model}.")
                return
        model = model or default_model
        wait = self.music_cooldown - (time.time() - self.music_last.get(uid, 0))
        if wait > 0:
            await self.respond(d, f"One at a time: try again in {int(wait) + 1} s.")
            return
        if self.music_waiting >= self.music_max_waiting:
            await self.respond(d, "I'm already writing a few of these. Try again in a minute.")
            return
        self.music_last[uid] = time.time()
        await self.respond(d, "", ephemeral=False, kind=5)        # "Augie is thinking..."
        who = user.get("global_name") or user.get("username") or "someone"
        self.music_waiting += 1
        started = False
        try:
            async with self.music_lock:
                self.music_waiting -= 1
                started = True
                self.log(f"music: composing for {user.get('username')} with {model}: {prompt[:80]!r}")
                try:
                    code = await music.compose(prompt, self.conf, self.log, model=model)
                except RuntimeError as e:
                    self.log(f"music: failed: {e}")
                    await self.edit_original(d, {"content": f"🎵 Couldn't write that one ({e}). Try again or reword it."})
                    return
        finally:
            if not started:
                self.music_waiting -= 1
        try:
            with open(os.path.join(HERE, "music_log.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps({"at": now_iso(), "user": user.get("username"), "channel_id": d.get("channel_id"),
                                    "model": model, "prompt": prompt, "code": code}, ensure_ascii=False) + "\n")
        except OSError:
            pass
        link = music.strudel_link(code)
        title = next((ln.lstrip("/ ").strip() for ln in code.splitlines() if ln.strip().startswith("//")), "")
        head = f"🎵 **{title or 'New pattern'}**, for {who}: *{prompt[:200]}*"
        block = f"```js\n{code}\n```"
        if len(link) <= 2000:
            body = {"content": head[:1000],
                    "embeds": [{"title": "▶ Play it in Strudel", "url": link,
                                "description": block[:4096], "color": 0x8E44AD,
                                "footer": {"text": f"Written by Claude {model.capitalize()}. Opens strudel.cc in your browser; press play."}}]}
        else:
            body = {"content": f"{head}\nToo long for a link: paste this into https://strudel.cc and press play.\n{block}"[:2000]}
        await self.edit_original(d, body)
        self.log(f"music: posted {len(code)} chars of code")
