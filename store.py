"""The daemon's state on disk: the status line, the alive heartbeat, and the inbox.

Used by presence.py / features.py / api.py (inside the daemon) and by status.py / inbox.py
when they run on the same machine as the daemon. Stdlib only. Files live in
augie_config.DATA_DIR (the folder beside the scripts, or AUGIE_DATA_DIR in the container).
"""
import json, os, time

import augie_config

DATA = augie_config.DATA_DIR
STATUS_FILE = os.path.join(DATA, "presence_status.json")   # {"text": "...", "status": "online", "set_at": ...}
ALIVE_FILE = os.path.join(DATA, "presence_alive.json")     # written by the daemon every few seconds
INBOX_FILE = os.path.join(DATA, "inbox.jsonl")
READ_FILE = os.path.join(DATA, "inbox_read.json")


def _write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


# ---- status line -------------------------------------------------------------------------

def read_status():
    """Returns (text, status). A missing or broken file means online with no text."""
    try:
        data = json.load(open(STATUS_FILE, encoding="utf-8"))
        text = str(data.get("text") or "").strip()[:128]
        status = data.get("status") if data.get("status") in ("online", "idle", "dnd") else "online"
        return text, status
    except (OSError, ValueError):
        return "", "online"


def status_record():
    try:
        return json.load(open(STATUS_FILE, encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_status(text, status="online"):
    text = str(text or "").strip()[:128]
    status = status if status in ("online", "idle", "dnd") else "online"
    rec = {"text": text, "status": status, "set_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    _write_json(STATUS_FILE, rec)
    return rec


def write_alive(state, **extra):
    try:
        _write_json(ALIVE_FILE, {"pid": os.getpid(), "state": state, "at": time.time(), **extra})
    except OSError:
        pass


def read_alive():
    try:
        return json.load(open(ALIVE_FILE, encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ---- inbox -------------------------------------------------------------------------------

def append_inbox(entry):
    with open(INBOX_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def inbox_entries():
    out = []
    try:
        with open(INBOX_FILE, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        pass
    except FileNotFoundError:
        pass
    return out


def read_ids():
    try:
        return set(json.load(open(READ_FILE, encoding="utf-8")))
    except (OSError, ValueError):
        return set()


def mark_read(ids=None):
    """Marks the given ids read (all entries if ids is None). Returns how many were newly marked."""
    read = read_ids()
    ids = set(ids) if ids is not None else {e["id"] for e in inbox_entries()}
    _write_json(READ_FILE, sorted(read | ids))
    return len(ids - read)


def select(scope="unread", since_hours=None):
    """Inbox entries with a "read" flag: unread only, all, or the last since_hours hours."""
    entries, read = inbox_entries(), read_ids()
    if since_hours is not None:
        cutoff = time.time() - float(since_hours) * 3600
        entries = [e for e in entries
                   if time.mktime(time.strptime(e["at"], "%Y-%m-%dT%H:%M:%S")) >= cutoff]
    elif scope != "all":
        entries = [e for e in entries if e["id"] not in read]
    return [{**e, "read": e["id"] in read} for e in entries]


def unread_count():
    read = read_ids()
    return sum(1 for e in inbox_entries() if e["id"] not in read)
