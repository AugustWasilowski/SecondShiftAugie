# Second Shift Augie

Second Shift Augie is August's Discord bot and alter ego. Claude Code sessions working on
his projects use it to post progress to a private channel, show what they are working on as
the bot's status, and read what people send the bot. It is also a small music toy: `/music`
writes a [Strudel](https://strudel.cc) pattern from a prompt and posts a link that plays it.
An optional voice helper speaks in voice channels through Piper TTS.

It runs as a Docker container on an always-on home server (Max). Claude sessions on other
machines (Leo) use the same scripts as a Claude Code skill (`SKILL.md`): posting goes
straight to Discord, and the status line and inbox go through the container's LAN API.

## The pieces

| Piece | What it is |
| --- | --- |
| `presence.py` | The daemon: the bot's one Gateway connection (keeps it online), the status line, and every event handed to `features.py`. Also serves the LAN API (`api.py`). Resumes and reconnects. |
| `features.py` | The inbox and the slash commands `/augie` and `/music`. |
| `api.py` | Small LAN API for the status line and inbox, locked with a shared key. |
| `store.py` | The daemon's files: status, heartbeat, inbox. |
| `music.py` | Prompt to Strudel code through `claude -p` with every tool switched off, checked by Strudel's own parser (`validator/`), plus the strudel.cc link. |
| `post.py` | Posts a message, with optional attachments, to one channel over REST. Stdlib only. Mentions are off unless `--ping <user>`. |
| `status.py` | Sets the status line (`"text"`, `--idle`, `--dnd`, `--clear`, `--show`, `--start`), locally or through the LAN API. |
| `inbox.py` | Reads the inbox, marks messages read, replies to one. |
| `voice/`, `mcp_bridge/` | Optional voice helper (`/join`, `/leave`, `/play`, `/health`) and the `augie-speak` MCP server that lets a Claude session speak through it. |
| `scripts/` | The `augie` compose wrapper and the systemd watchdog that alerts when the container dies. |
| `SKILL.md` | How Claude sessions use all of the above. |

### Inbox

An @mention of the bot, a reply to one of its messages, a DM from someone on the allow-list,
or `/augie note` is appended to the inbox, and the bot reacts 📥. Claude sessions read it
with `inbox.py`. Messages are stored as notes from people and never run anything: the skill
tells sessions to bring them to the human, not to act on them.

### Slash commands

Guild commands, registered (and re-registered if something removed them) when the daemon
connects:

- `/augie status`: current status line, uptime and unread inbox count (private reply)
- `/augie recent`: the bot's last five posts with jump links (private reply)
- `/augie note text`: leave a note in the inbox
- `/augie help`
- `/music prompt [model]`: a Strudel pattern posted publicly with a **Play it in Strudel**
  link. The code travels in the link, so each listener plays it in their own browser and
  nothing is played on the server. One at a time, with a per-user cooldown. `model`
  (sonnet, opus, haiku, fable) is honoured only for people in `music.model_choosers`.

`/music` runs the Claude Code CLI (`claude -p`) with no built-in tools, no MCP servers, no
skills and no user settings, in an empty folder, so a prompt typed in Discord can only ever
produce text. Each pattern is then parsed, not run, by Strudel's own transpiler; on an error
Claude gets the message and fixes the code, up to twice.

## Run it on the server (Docker)

1. In the Discord Developer Portal: create the bot, switch on **Message Content Intent**
   (Bot page, Privileged Gateway Intents) so replies without a ping reach the inbox, and
   invite it with the `bot` and `applications.commands` scopes and View Channel, Send
   Messages, Attach Files, Add Reactions and Read Message History.
2. Put the token in `~/.claude/channels/discord/.env` as `DISCORD_BOT_TOKEN=...` (the file
   the Claude Code Discord plugin uses; compose reads it from there).
3. Make the host folder (`AUGIE_HOME`, default `~/docker/second-shift-augie`):
   - `config/config.json` from `config.example.json`, with `"api_bind": "0.0.0.0:47632"` and
     `"music": {"claude_exe": "/usr/local/bin/claude", ...}`,
   - `config/.api_key`: a long random string (the LAN API's key),
   - `data/` (empty; owned by uid 1000).
4. `/music` uses the host's Claude Code login: `~/.claude/.credentials.json` is mounted in.
5. `docker compose up -d` (or `scripts/augie on`). `docker compose logs -f augie`,
   `scripts/augie health`.

`scripts/augie-docker-watchdog.service` (a systemd user unit) tails `docker events` and runs
an alert script when the `second-shift-augie` container dies; `restart: unless-stopped`
brings it back.

Run only one daemon per bot token: stop any other copy of `presence.py` first.

## Use it from another machine (Claude Code skill)

Copy the repo's scripts into `~/.claude/skills/discord-update/` with a `config.json` that adds
`"remote": "http://<server>:47632"`, the same `.api_key`, and the bot token in `.secret` (for
`post.py`, which posts directly). `status.py` and `inbox.py` then talk to the server; their
commands don't change. Python 3.9+ and the standard library are enough.

## Optional: voice

`docker compose --profile voice up -d` (or `scripts/augie voice`) starts the voice helper:
`/join`, `/leave`, `/play text` (speak it in Augie's voice) and `/health`, allowed for the
users in the Discord plugin's `access.json`. Audio goes Piper (`AUGIE_PIPER_URL`) → ffmpeg →
Discord voice.

Discord routes voice only to one gateway session per bot, so voice needs **its own bot**:
create a second application, put its token in `AUGIE_VOICE_BOT_TOKEN` (`.env` beside
`docker-compose.yml`, see `.env.template`), enable Server Members Intent, and invite it with
Connect and Speak. Without it, voice fails with close code 4006.

`mcp_bridge/augie_speak.py` is a stdio MCP server (`speak_in_voice`, `voice_status`) that
talks to the helper's loopback API at `127.0.0.1:9876`, so a Claude Code session on the same
host can speak in voice.

## History

The first Second Shift Augie (2023-2025) was a discord.py bot with Ollama chat and VoxCPM
voice; it is on the [`legacy`](https://github.com/AugustWasilowski/SecondShiftAugie/tree/legacy)
branch. In May 2026 it became a Claude Code + Piper container (PR #37), whose voice helper
lives on here. In December 2026 the Leo daemon (status, inbox, slash commands, `/music`)
replaced it and moved into this container.

## Licence

MIT, see `LICENSE`.
