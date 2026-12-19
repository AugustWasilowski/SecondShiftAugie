"""Shared settings for Second Shift Augie's scripts: ids live in config.json, not in code.

config.json sits next to this file and is not committed (see config.example.json).
The bot token is separate, in .secret.
"""
import json, os

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(HERE, "config.json")


def load():
    try:
        with open(CONFIG_FILE, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        raise SystemExit(f"Missing {CONFIG_FILE}: copy config.example.json to config.json and fill in your ids.")


def token():
    path = os.path.join(HERE, ".secret")
    try:
        tok = open(path, encoding="utf-8").read().strip()
    except FileNotFoundError:
        tok = ""
    if not tok:
        raise SystemExit(f"No bot token in {path}")
    return tok


def person(conf, who):
    """A user id from a name in config.json's "people" (e.g. "wizdom"), or the id itself."""
    return str(conf.get("people", {}).get(str(who).lower(), who))
