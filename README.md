# Second Shift Augie

Second Shift Augie is August's Discord bot and alter ego. Claude Code sessions working on
his projects use it to post progress to a private channel, show what they are working on as
the bot's status, and read what people send the bot. It is also a small music toy: `/music`
writes a [Strudel](https://strudel.cc) pattern from a prompt and posts a link that plays it.

It is packaged as a Claude Code skill (`SKILL.md`), with small Python scripts beside it.
The earlier discord.py bot (Ollama chat, VoxCPM voice) is on the
[`legacy`](https://github.com/AugustWasilowski/SecondShiftAugie/tree/legacy) branch.

## What it does

| Piece | What it is |
| --- | --- |
| `post.py` | Posts a message, with optional file attachments, to one fixed channel over the REST API. Stdlib only. Mentions are off unless `--ping <user>` is given. |
| `presence.py` | The one background daemon. It holds the bot's Gateway connection (so the bot shows online), mirrors `presence_status.json` into its custom status, and hands every event to `features.py`. Resumes and reconnects; a second copy exits at once. |
| `status.py` | Sets the status line (`status.py "text"`, `--idle`, `--dnd`, `--clear`, `--show`, `--start`) and starts the daemon if it isn't running. |
| `features.py` | The inbox and the slash commands. |
| `inbox.py` | Reads the inbox from the command line, marks messages read, replies to one. |
| `music.py` | Prompt to Strudel code, through `claude -p` with every tool switched off, plus the strudel.cc link. |
| `SKILL.md` | How Claude sessions use all of the above. |

### Inbox

An @mention of the bot, a reply to one of its messages, a DM from someone on the allow-list,
or `/augie note` is appended to `inbox.jsonl`, and the bot reacts 📥. Claude sessions read it
with `inbox.py`. Messages are stored as notes from people and never run anything: the skill
tells sessions to bring them to the human, not to act on them.

### Slash commands

Guild commands, registered when the daemon connects:

- `/augie status`: current status line, uptime and unread inbox count (private reply)
- `/augie recent`: the bot's last five posts with jump links (private reply)
- `/augie note text`: leave a note in the inbox
- `/augie help`
- `/music prompt`: a Strudel pattern posted publicly with a **Play it in Strudel** link.
  The code travels in the link, so each listener plays it in their own browser and nothing
  is played on the host. One at a time, with a per-user cooldown. An optional `model`
  (sonnet, opus, haiku, fable) is honoured only for people in `music.model_choosers`.

`/music` runs the Claude Code CLI (`claude -p`) with no built-in tools, no MCP servers, no
skills and no user settings, in an empty folder, so a prompt typed in Discord can only ever
produce text. Each pattern is then parsed, not run, by Strudel's own transpiler
(`validator/`, Node); on an error Claude gets the message and fixes the code, up to twice.

## Setup

1. Python 3.11+ and `pip install -r requirements.txt` (`websockets`, `aiohttp`; `post.py`
   needs only the standard library). `/music` also needs the
   [Claude Code CLI](https://claude.com/claude-code), signed in, and Node 18+ with
   `npm install` run in `validator/`.
2. In the Discord Developer Portal, create the bot and switch on **Message Content Intent**
   (Bot page, Privileged Gateway Intents) so replies without a ping reach the inbox. Without
   it the daemon falls back to mentions and DMs. Invite it with the `bot` and
   `applications.commands` scopes and View Channel, Send Messages, Attach Files, Add Reactions
   and Read Message History in the channel.
3. Put the bot token, alone, in a file named `.secret` beside the scripts.
4. Copy `config.example.json` to `config.json` and fill in the app, server, channel and
   people ids.
5. `python post.py --check` to confirm access, then `python status.py --start` to bring the
   bot online. On Windows a scheduled task that runs `pythonw presence.py` at logon and every
   10 minutes keeps it up (a second copy exits at once, so it only restarts a dead daemon).

`.secret`, `config.json`, the inbox and the daemon's state and log files are in
`.gitignore`. Never commit the token.

## Licence

MIT, see `LICENSE`.
