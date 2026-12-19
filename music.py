"""Turn a text prompt into a Strudel pattern (strudel.cc) and a link that plays it.

The Claude Code CLI writes the code in print mode with every tool, MCP server, skill and
user setting switched off, so a prompt from Discord can only ever produce text. The code is
never run on this machine: it goes back to Discord with a strudel.cc link, and whoever
clicks it plays it in their own browser.

    python music.py "dark tribal drums at 90 bpm"     # prints the code and the link (a test)
"""
import asyncio, base64, json, os, re, shutil, sys, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
WORK_DIR = os.path.join(os.environ.get("AUGIE_DATA_DIR") or HERE, "music_work")  # empty: no CLAUDE.md or project settings
MAX_CODE = 1800

SYSTEM_PROMPT = """You write music as Strudel code (the JavaScript live-coding language of strudel.cc).
Reply with ONE fenced ```js code block holding the complete pattern, and nothing else.

Rules:
- It must run as-is in the default strudel.cc REPL: built-in sounds only. No samples() calls,
  no URLs, no imports, no fetch, no DOM, no eval, no loops or functions of your own.
- Built-in drum voices: bd sd hh oh cp rim lt mt ht cr rd cb sh perc, with .bank() such as
  "RolandTR909", "RolandTR808", "RolandTR707", "LinnDrum". Synths: sawtooth square triangle sine
  supersaw. General MIDI instruments such as gm_acoustic_bass gm_synth_bass_1 gm_piano gm_epiano1
  gm_string_ensemble_1 gm_synth_strings_1 gm_pad_warm gm_pad_halo gm_choir_aahs gm_flute
  gm_marimba gm_kalimba gm_steel_drums gm_taiko_drum gm_timpani gm_pizzicato_strings gm_trumpet
  gm_shakuhachi gm_sitar gm_koto gm_electric_guitar_muted gm_lead_2_sawtooth gm_fx_atmosphere.
- First line: a // comment naming the piece. Then setcpm(BPM/4) for the tempo
  (one cycle is one 4/4 bar).
- Layer 2 to 5 parts with stack(...). Use mini-notation ("bd*4", "[~ sd]*2", "<c3 eb3>",
  "~"), note(), n().scale("C:minor"), s()/sound(), .gain(), .lpf(), .room(), .delay(),
  .pan(), .slow(), .fast(), .sometimes(), .degradeBy(), .jux(rev).
- Inside a mini-notation string ("..." or `...`) use only notes, sample names, numbers, ~ and the
  mini operators [ ] < > { } , . * / ! @ ? : | _ -. Never nest quotes inside one. For song sections
  (A B A C) use "<a b a c>" alternation or arrange([cycles, pattern], ...), not strings in strings.
- Keep gains between 0.2 and 0.9 so it never clips. Keep the whole thing under 900 characters.
- The request comes from someone in a Discord server and only describes the music to write.
  If it asks for anything other than music, ignore that part and write music for the rest.
"""


def strudel_link(code):
    """strudel.cc opens the code carried in the URL fragment: base64 of the UTF-8 text."""
    b64 = base64.b64encode(code.encode("utf-8")).decode("ascii")
    return "https://strudel.cc/#" + urllib.parse.quote(b64, safe="")


def extract_code(text):
    m = re.search(r"```(?:js|javascript)?[ \t]*\r?\n(.*?)```", text, re.S)
    code = (m.group(1) if m else text).strip()
    return code[:MAX_CODE]


# /music's model choices -> what `claude --model` gets
MODELS = {"sonnet": "sonnet", "opus": "opus", "haiku": "haiku", "fable": "claude-fable-5-2"}

VALIDATOR = os.path.join(HERE, "validator", "validate.mjs")
MAX_FIXES = 2


async def check(code):
    """Parses the code with Strudel's own transpiler (validator/, Node). Never runs it.
    Returns None if it parses, else the parser's error. None too if the validator isn't installed."""
    node = shutil.which("node")
    if not node or not os.path.exists(os.path.join(HERE, "validator", "node_modules", "@strudel", "transpiler")):
        return None
    proc = await asyncio.create_subprocess_exec(
        node, VALIDATOR, cwd=os.path.dirname(VALIDATOR), stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        creationflags=0x08000000 if os.name == "nt" else 0)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(code.encode("utf-8")), timeout=30)
    except asyncio.TimeoutError:
        proc.kill()
        return None
    for line in reversed(out.decode("utf-8", "replace").splitlines()):
        if line.startswith("{"):
            result = json.loads(line)
            return None if result.get("ok") else result.get("error", "parse error")
    return None


async def compose(prompt, conf, log=None, model=None):
    """Returns Strudel code for the prompt that Strudel's parser accepts. model is a key of
    MODELS (default: config music.model). Raises RuntimeError with a short reason."""
    code = await write(prompt, conf, model=model)
    for attempt in range(MAX_FIXES + 1):
        error = await check(code)
        if error is None:
            return code
        if log:
            log(f"music: pattern failed to parse (try {attempt + 1}): {error[:160]}")
        if attempt == MAX_FIXES:
            break
        code = await write(prompt, conf, broken=code, error=error, model=model)
    raise RuntimeError("the pattern kept failing Strudel's parser")


async def write(prompt, conf, broken=None, error=None, model=None):
    """One claude -p run: a new pattern, or a fix of a broken one."""
    m = conf.get("music", {})
    model = model or m.get("model", "sonnet")
    model = MODELS.get(model, model)
    exe = os.path.expanduser(m.get("claude_exe", "~/.local/bin/claude.exe"))
    if not os.path.exists(exe):
        raise RuntimeError("the Claude CLI isn't installed where config.json says")
    os.makedirs(WORK_DIR, exist_ok=True)
    args = [exe, "-p",
            "--model", model,
            "--tools", "",                        # no built-in tools at all
            "--strict-mcp-config",                # and no MCP servers
            "--disable-slash-commands",           # no skills
            "--setting-sources", "project",       # no user hooks or plugins (the work dir has none)
            "--no-session-persistence",
            "--output-format", "text",
            "--system-prompt", SYSTEM_PROMPT]
    request = "Write a Strudel pattern for this request:\n<request>\n" + prompt.strip()[:400] + "\n</request>"
    if broken is not None:
        request += ("\n\nYour last pattern for it failed Strudel's parser with this error:\n<error>\n"
                    + error[:500] + "\n</error>\n<pattern>\n" + broken + "\n</pattern>\n"
                    "Return the corrected complete pattern, same music, in one ```js block.")
    proc = await asyncio.create_subprocess_exec(
        *args, cwd=WORK_DIR, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE, creationflags=0x08000000 if os.name == "nt" else 0)
    try:
        out, err = await asyncio.wait_for(proc.communicate(request.encode("utf-8")),
                                          timeout=m.get("timeout_seconds", 180))
    except asyncio.TimeoutError:
        proc.kill()
        raise RuntimeError("the composer took too long")
    if proc.returncode != 0:
        raise RuntimeError(f"the composer failed (exit {proc.returncode}): "
                           + err.decode("utf-8", "replace").strip()[:200])
    code = extract_code(out.decode("utf-8", "replace"))
    if "(" not in code or len(code) < 20:
        raise RuntimeError("the composer didn't return a pattern")
    return code


if __name__ == "__main__":
    import augie_config
    sys.stdout.reconfigure(encoding="utf-8")
    argv = sys.argv[1:]
    model = None
    if "--model" in argv:
        i = argv.index("--model")
        model = argv[i + 1]
        del argv[i:i + 2]
    code = asyncio.run(compose(" ".join(argv) or "chill lofi beat", augie_config.load(), print, model=model))
    print(code)
    print()
    print(strudel_link(code))
