"""Set the status line Second Shift Augie shows in Discord (the presence daemon applies it).

    python status.py "EoA: building the Corrupted Forest greybox"
    python status.py --clear                 # online, no text
    python status.py "Waiting on August" --idle   # yellow moon (also --dnd for red)
    python status.py --show                  # what is set, and whether the daemon is alive
    python status.py --start                 # start the daemon if it isn't running

Text is cut at 128 characters (Discord's limit). Keep it to the task: no secrets, no
personal details; everyone in the bot's servers can read it.
"""
import argparse, json, os, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
STATUS_FILE = os.path.join(HERE, "presence_status.json")
ALIVE_FILE = os.path.join(HERE, "presence_alive.json")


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
    try:
        data = json.load(open(ALIVE_FILE, encoding="utf-8"))
    except (OSError, ValueError):
        return None
    data["fresh"] = (data.get("state") == "online" and time.time() - data.get("at", 0) < 30
                     and pid_running(data.get("pid", 0)))
    return data


def start():
    exe = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.exists(exe):
        exe = sys.executable
    flags = 0x00000008 | 0x00000200 | 0x08000000   # detached, new process group, no window
    subprocess.Popen([exe, os.path.join(HERE, "presence.py")], cwd=HERE, creationflags=flags,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("text", nargs="?")
    ap.add_argument("--clear", action="store_true")
    ap.add_argument("--idle", action="store_true")
    ap.add_argument("--dnd", action="store_true")
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--start", action="store_true")
    args = ap.parse_args()

    if args.text is not None or args.clear:
        text = "" if args.clear else args.text.strip()[:128]
        status = "dnd" if args.dnd else "idle" if args.idle else "online"
        tmp = STATUS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"text": text, "status": status, "set_at": time.strftime("%Y-%m-%d %H:%M:%S")}, f)
        os.replace(tmp, STATUS_FILE)
        print(f"status set ({status}): {text!r}")

    state = alive()
    if args.start or ((args.text is not None or args.clear) and not (state and state["fresh"])):
        if not (state and state["fresh"]):
            start()
            print("daemon was not running; started it")
            time.sleep(6)
            state = alive()

    if args.show or args.start:
        try:
            print("set:", json.load(open(STATUS_FILE, encoding="utf-8")))
        except (OSError, ValueError):
            print("set: (nothing)")
        if state and state["fresh"]:
            print(f"daemon: online (pid {state['pid']}), showing {state.get('text', '')!r}")
        else:
            print("daemon: not running" if not state else f"daemon: {state.get('state')} (last seen {int(time.time() - state.get('at', 0))} s ago)")


if __name__ == "__main__":
    main()
