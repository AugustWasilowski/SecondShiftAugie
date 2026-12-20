"""Shared settings for Second Shift Augie's scripts: ids live in config.json, not in code.

Where things are:
- config.json, .secret (bot token) and .api_key: AUGIE_CONFIG_DIR, default the folder
  beside these scripts. The token can also come from the DISCORD_BOT_TOKEN environment
  variable, the key from AUGIE_API_KEY.
- the daemon's state (status, inbox, logs): AUGIE_DATA_DIR, default the same folder.

config.json may hold "remote": "http://host:port" - then this machine is a client:
status.py and inbox.py talk to the daemon's LAN API there instead of local files.
"""
import json, os

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_DIR = os.environ.get("AUGIE_CONFIG_DIR") or HERE
DATA_DIR = os.environ.get("AUGIE_DATA_DIR") or HERE
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")


def load():
    try:
        with open(CONFIG_FILE, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        raise SystemExit(f"Missing {CONFIG_FILE}: copy config.example.json to config.json and fill in your ids.")


def _secret_file(name, env):
    value = os.environ.get(env, "").strip()
    if value:
        return value
    try:
        return open(os.path.join(CONFIG_DIR, name), encoding="utf-8").read().strip()
    except FileNotFoundError:
        return ""


def token():
    tok = _secret_file(".secret", "DISCORD_BOT_TOKEN")
    if not tok:
        raise SystemExit(f"No bot token: set DISCORD_BOT_TOKEN or put it in {os.path.join(CONFIG_DIR, '.secret')}")
    return tok


def api_key():
    """The shared key for the daemon's LAN API ('' if none is set up)."""
    return _secret_file(".api_key", "AUGIE_API_KEY")


def person(conf, who):
    """A user id from a name in config.json's "people" (e.g. "wizdom"), or the id itself."""
    return str(conf.get("people", {}).get(str(who).lower(), who))
