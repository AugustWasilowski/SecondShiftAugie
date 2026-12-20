"""Set the status line Second Shift Augie shows in Discord (the presence daemon applies it).

    python status.py "EoA: building the Corrupted Forest greybox"
    python status.py --clear                 # online, no text
    python status.py "Waiting on August" --idle   # yellow moon (also --dnd for red)
    python status.py --show                  # what is set, and whether the daemon is alive
    python status.py --start                 # start the daemon if it isn't running

Text is cut at 128 characters (Discord's limit). Keep it to the task: no secrets, no
personal details; everyone in the bot's servers can read it.

If config.json has "remote" (e.g. "http://10.0.0.244:47632"), the daemon runs on that
machine: the status is sent to its LAN API and --start only checks it is up. The API
answers once the status is actually on Discord, so "status on Discord" means it's showing.
"""
import argparse, json, os, subprocess, sys, time, urllib.error, urllib.request

import augie_config

HERE = os.path.dirname(os.path.abspath(__file__))


# ---- remote daemon (LAN API) ---------------------------------------------------------------

def remote_call(base, method, path, body=None):
    req = urllib.request.Request(base.rstrip("/") + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"X-Augie-Key": augie_config.api_key(), "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:     # PUT /status waits up to 10 s
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 503 and path == "/health":
            return json.load(e)
        sys.exit(f"Augie's daemon at {base} answered {e.code}: {e.read().decode(errors='replace')[:200]}")
    except (urllib.error.URLError, OSError) as e:
        sys.exit(f"Can't reach Augie's daemon at {base}: {e}")


def describe_alive(a):
    if not a:
        return "daemon: no heartbeat yet"
    age = int(time.time() - a.get("at", 0))
    if a.get("state") == "online" and age < 30:
        return f"daemon: online, showing {a.get('text', '')!r}"
    return f"daemon: {a.get('state')} (last seen {age} s ago)"


def main_remote(args, base):
    if args.text is not None or args.clear:
        status = "dnd" if args.dnd else "idle" if args.idle else "online"
        res = remote_call(base, "PUT", "/status", {"text": "" if args.clear else args.text, "status": status})
        rec = res["set"]
        if res.get("shown"):
            print(f"status on Discord ({rec['status']}, after {res.get('after')} s): {rec['text']!r}")
        elif "shown" in res:
            print(f"status saved but NOT on Discord yet after {res.get('after')} s ({rec['status']}): {rec['text']!r}\n"
                  f"  the daemon will send it once it is connected; check with: python status.py --show")
        else:                                    # older daemon that doesn't confirm
            print(f"status set ({rec['status']}): {rec['text']!r}")
    if args.show or args.start:
        data = remote_call(base, "GET", "/status")
        print("set:", data.get("set") or "(nothing)")
        print(describe_alive(data.get("alive")) + f" [runs on {base}]")


# ---- local daemon ----------------------------------------------------------------------------

def pid_running(pid):
    """True if a process with this id exists (Windows: OpenProcess + exit code)."""
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    import ctypes
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x1000, False, int(pid))      # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    code = ctypes.c_ulong()
    ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
    k32.CloseHandle(h)
    return bool(ok) and code.value == 259             # STILL_ACTIVE


def alive():
    import store
    data = store.read_alive()
    if data is None:
        return None
    data["fresh"] = (data.get("state") == "online" and time.time() - data.get("at", 0) < 30
                     and pid_running(data.get("pid", 0)))
    return data


def start():
    exe = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.exists(exe):
        exe = sys.executable
    flags = 0x00000008 | 0x00000200 | 0x08000000 if os.name == "nt" else 0  # detached, new group, no window
    subprocess.Popen([exe, os.path.join(HERE, "presence.py")], cwd=HERE, creationflags=flags,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)


def main_local(args):
    import store
    if args.text is not None or args.clear:
        status = "dnd" if args.dnd else "idle" if args.idle else "online"
        rec = store.write_status("" if args.clear else args.text, status)
        print(f"status set ({rec['status']}): {rec['text']!r}")

    state = alive()
    if args.start or ((args.text is not None or args.clear) and not (state and state["fresh"])):
        if not (state and state["fresh"]):
            start()
            print("daemon was not running; started it")
            time.sleep(6)
            state = alive()

    if args.show or args.start:
        print("set:", store.status_record() or "(nothing)")
        if state and state["fresh"]:
            print(f"daemon: online (pid {state['pid']}), showing {state.get('text', '')!r}")
        else:
            print("daemon: not running" if not state else f"daemon: {state.get('state')} (last seen {int(time.time() - state.get('at', 0))} s ago)")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("text", nargs="?")
    ap.add_argument("--clear", action="store_true")
    ap.add_argument("--idle", action="store_true")
    ap.add_argument("--dnd", action="store_true")
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--start", action="store_true")
    args = ap.parse_args()
    remote = augie_config.load().get("remote")
    if remote:
        main_remote(args, remote)
    else:
        main_local(args)


if __name__ == "__main__":
    main()
