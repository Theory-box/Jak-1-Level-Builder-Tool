# ---------------------------------------------------------------------------
# build.py — OpenGOAL Level Tools
# GOALC process management, build/play pipeline, port file helpers,
# background thread workers, and exe/data path utilities.
# ---------------------------------------------------------------------------

import bpy
from .export.fileio import atomic_write, write_text_keep, rewrite
import os, re, json, socket, subprocess, threading, time
from pathlib import Path
from .data import needed_tpages
from .collections import _get_level_prop, _level_objects
from .export import (
    write_nav_gc, nav_system, tfl_nav_present, collect_actors, collect_ambients, collect_spawns,
    collect_cameras, collect_load_boundaries, collect_nav_mesh_geometry, collect_aggro_triggers,
    collect_custom_triggers, collect_task_triggers, needed_ags, needed_extras_ags, needed_code, write_jsonc,
    write_gd, write_gc, patch_level_info, patch_load_boundaries, patch_game_gp,
    prune_orphaned_levels, _collect_navmesh_actors, _goal_src, _level_info, _game_gp, _entity_gc,
    _load_boundary_data, _clean_orphaned_vol_links, _navmesh_to_goal, log, _data,
)

# PATH HELPERS
# ---------------------------------------------------------------------------

import sys as _sys
_EXE = ".exe" if _sys.platform == "win32" else ""   # platform-aware exe extension

GOALC_PORT    = 8181   # runtime default; updated by launch_goalc() and _load_port_file()
GOALC_TIMEOUT = 120

import tempfile as _tempfile
_PORT_FILE = Path(_tempfile.gettempdir()) / "opengoal_blender_goalc.port"

def _save_port_file(port):
    """The port and the install (exe folder) the GOALC launched on it builds."""
    try:
        _PORT_FILE.write_text(f"{port}\n{_exe_root()}")
    except Exception:
        pass

def _load_port_file():
    """Read port from previous launch. Only applies if goalc is still running, and was launched for this
    install (a GOALC of another install would compile that install's files: a success that built nothing)."""
    global GOALC_PORT
    try:
        if _PORT_FILE.exists() and _process_running(f"goalc{_EXE}"):
            lines = _PORT_FILE.read_text().strip().splitlines()
            port = int(lines[0])
            root = lines[1] if len(lines) > 1 else ""
            if root and Path(root) != Path(_exe_root()):
                log(f"[nREPL] the running GOALC was launched for {root}, not this install: not used")
                return
            if 1024 <= port <= 65535:
                GOALC_PORT = port
                log(f"[nREPL] restored port {port} from port file")
    except Exception:
        pass


def goalc_for_this_install():
    """False when the port file shows the running GOALC was launched for another install."""
    try:
        lines = _PORT_FILE.read_text().strip().splitlines()
        return len(lines) < 2 or Path(lines[1]) == Path(_exe_root())
    except Exception:
        return True

def _delete_port_file():
    try:
        _PORT_FILE.unlink(missing_ok=True)
    except Exception:
        pass

def _find_free_nrepl_port():
    """Ask the OS for a free port — guaranteed to work on any machine.
    Binds to port 0 (OS assigns a free one), records it, releases it,
    then passes it to GOALC via --port. No scanning, no timeouts.
    """
    import socket as _socket
    with _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    log(f"[nREPL] OS-assigned free port: {port}")
    return port

def _strip(p): return p.strip().rstrip("\\").rstrip("/")

# Folder resolution lives in paths_core (one resolver for build + export,
# honouring this .blend's Project Folders, then preferences). These names are
# kept because they're imported all over the addon.
from . import paths_core as _pc


def _exe_root():
    return _pc.exe_root()

def _scan_for_installs(root: Path, max_depth: int = 4):
    return _pc.scan_for_installs(root, max_depth)

def _gk():         return _exe_root() / f"gk{_EXE}"
def _goalc():      return _exe_root() / f"goalc{_EXE}"

def _decompiler_path() -> Path:
    """decompiler_out/jak1/ (Project Folders / preference override, else
    <data>/decompiler_out/jak1). Holds textures/ and ripped level glbs."""
    return _pc.decompiler_path()


def _apply_engine_patches():
    """Apply required engine source patches to vol-h.gc if not already applied.
    These fix vol-control lookup for custom levels (vanilla uses 'exact 0.0 but
    custom level builder stores tags at DEFAULT_RES_TIME = -1e9).
    Safe for vanilla levels — 'base ignores timestamp, finds by name only.

    TODO: NEEDS LIVE TEST — confirm vol-h.gc is found and patched correctly
    on a fresh jak-project install. Verify water volumes still work after
    a clean recompile triggered by this patch.
    """
    patched = []
    vol_h = _data() / "goal_src" / "jak1" / "engine" / "geometry" / "vol-h.gc"
    if not vol_h.exists():
        return patched
    def _fn(new_text):
        new_text = new_text.replace(
            "(method-of-type res-lump lookup-tag-idx) (the-as entity-actor s5-1) 'vol 'exact 0.0",
            "(method-of-type res-lump lookup-tag-idx) (the-as entity-actor s5-1) 'vol 'base 0.0"
        )
        return new_text.replace(
            "(method-of-type res-lump lookup-tag-idx) (the-as entity-actor s5-2) 'cutoutvol 'exact 0.0",
            "(method-of-type res-lump lookup-tag-idx) (the-as entity-actor s5-2) 'cutoutvol 'base 0.0"
        )
    # (fileio.rewrite: under the file's lock, a non-UTF-8 byte kept, its own line ends)
    if rewrite(vol_h, _fn):
        patched.append("vol-h.gc")
        log("  [patch] vol-h.gc patched: 'exact -> 'base for vol-control lookup")
    return patched


# Actor Light (subtypes/actor-light.gc): the draw code asks the actor lights for
# each drawn process's light group. Added the first time a level with an Actor
# Light is built and left in (without a light the hook is #f: one check per draw).
_AL_TAG = ";; og-level-tools actor-light"
_AL_DEFINE = ("(define *actor-light-hook* (the-as (function process-drawable light-group light-group light-group) #f)) "
              + _AL_TAG)
_AL_CALL_RX = re.compile(r"\n([ \t]*)\(cond\n[ \t]*\(\(= cur-interp 0\.0\) \(vu-lights<-light-group! vu-lgt lgt\)\)")


def _apply_actor_light_patch():
    """drawable.gc: the hook global + its call in dma-add-process-drawable. True if written."""
    p = _data() / "goal_src" / "jak1" / "engine" / "draw" / "drawable.gc"
    if not p.exists():
        return False
    bad = []

    def _fn(text):
        if _AL_TAG in text:
            return text
        new = text.replace("\n(defun dma-add-process-drawable (", "\n" + _AL_DEFINE + "\n\n(defun dma-add-process-drawable (", 1)
        new = _AL_CALL_RX.sub(lambda m: f"\n{m.group(1)}(if *actor-light-hook* (set! lgt (*actor-light-hook* arg0 lgt cur-lgt))) "
                                        f"{_AL_TAG}{m.group(0)}", new, count=1)
        if new.count(_AL_TAG) != 2:
            bad.append(1)
            return text
        return new
    # (fileio.rewrite: under the file's lock, a non-UTF-8 byte kept, its own line ends)
    if not rewrite(p, _fn):
        if bad:
            log("  [patch] drawable.gc: Actor Light hook not added (the draw code isn't what the addon expects)")
        return False
    log("  [patch] drawable.gc: Actor Light hook added (full engine compile)")
    return True



# ---------------------------------------------------------------------------
# AUDIO ENUMS
# ---------------------------------------------------------------------------




def _process_running(exe_name):
    try:
        if os.name == "nt":
            r = subprocess.run(["tasklist", "/fi", f"imagename eq {exe_name}"],
                               capture_output=True, text=True)
            return exe_name.lower() in r.stdout.lower()
        else:
            r = subprocess.run(["pgrep", "-f", exe_name], capture_output=True, text=True)
            return bool(r.stdout.strip())
    except Exception:
        return False

def _kill_process(exe_name):
    """Stop this install's gk / goalc (not another install's, not other programs with the name in them)."""
    try:
        exe = str(_exe_root() / exe_name)
        if os.name == "nt":
            name = exe_name[:-4] if exe_name.lower().endswith(".exe") else exe_name
            ps = (f"Get-Process -Name '{name}' -ErrorAction SilentlyContinue | "
                  f"Where-Object {{ $_.Path -eq '{exe}' -or -not $_.Path }} | Stop-Process -Force")
            try:
                # (its exit code is 1 when none runs: not a failure)
                subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True,
                               timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except (OSError, subprocess.SubprocessError):  # (no PowerShell: the old way, by name)
                subprocess.run(["taskkill", "/f", "/im", exe_name], capture_output=True)
        else:
            subprocess.run(["pkill", "-f", "^" + re.escape(exe)], capture_output=True)
        time.sleep(0.8)
    except Exception:
        pass

def kill_gk():
    _kill_process(f"gk{_EXE}")
    time.sleep(0.5)

def kill_goalc():
    killed_port = GOALC_PORT   # snapshot before kill — GOALC_PORT may update later
    _delete_port_file()
    _kill_process(f"goalc{_EXE}")
    time.sleep(0.5)
    # On Windows, SO_EXCLUSIVEADDRUSE holds the port until fully released.
    # Poll until the port is free so the next launch_goalc() doesn't get
    # "nREPL: DISABLED". Use 127.0.0.1 explicitly — localhost may resolve
    # to ::1 (IPv6) on Windows, causing timeouts instead of clean refusals.
    for _ in range(20):
        try:
            with socket.create_connection(("127.0.0.1", killed_port), timeout=0.3):
                pass
            time.sleep(0.3)  # port still held, keep waiting
        except (ConnectionRefusedError, OSError):
            break  # port is free
# ---------------------------------------------------------------------------
# GOALC / nREPL
# ---------------------------------------------------------------------------

def goalc_send(cmd, timeout=GOALC_TIMEOUT):
    """Send a GOAL expression to the nREPL server and return the response.

    Wire format (from common/repl/nrepl/ReplClient.cpp):
      [u32 length LE][u32 type=10 LE][utf-8 string]
    Sending raw text causes "Bad message, aborting the read" errors.
    """
    import struct
    EVAL_TYPE = 10
    try:
        with socket.create_connection(("127.0.0.1", GOALC_PORT), timeout=10) as s:
            encoded = cmd.encode("utf-8")
            header = struct.pack("<II", len(encoded), EVAL_TYPE)
            s.sendall(header + encoded)
            chunks = []
            s.settimeout(timeout)
            while True:
                try:
                    c = s.recv(4096)
                    if not c: break
                    chunks.append(c)
                    if b"g >" in c or b"g  >" in c: break
                except socket.timeout: break
            return b"".join(chunks).decode(errors="replace")
    except ConnectionRefusedError: return None
    except Exception as e: return f"ERROR:{e}"

def _nrepl_up():
    """GOALC's nREPL is on GOALC_PORT: it greets each connection ("Connected
    to OpenGOAL ... nREPL!"), then never answers evals. Another program on
    the port (e.g. 3Dconnexion takes 8181) doesn't greet like that."""
    try:
        with socket.create_connection(("127.0.0.1", GOALC_PORT), timeout=2) as s:
            s.settimeout(2)
            data = b""
            while b"nREPL" not in data and len(data) < 512:
                c = s.recv(256)
                if not c:
                    break
                data += c
            return b"nREPL" in data
    except OSError:
        return False


def goalc_ok():
    """Return True if GOALC's nREPL is reachable on GOALC_PORT.

    On first miss, tries to restore GOALC_PORT from the port file written
    by launch_goalc() — this handles the case where GOALC was already running
    when Blender started (e.g. from a previous session).
    """
    if _nrepl_up():
        return True
    # Fast path missed. Try restoring port from file (written at launch time).
    _load_port_file()
    return _nrepl_up()


GOALC_COMPILE_TIMEOUT = 3600


_COMPILE_ERRORS = ("Compilation Error", "Build failed", "REPL Error", "[die]")


def _newest_compiler_log():
    logs = sorted((_data() / "log").glob("compiler*.log"), key=lambda p: p.stat().st_mtime_ns)
    return logs[-1] if logs else None


def goalc_run(cmd, timeout=GOALC_COMPILE_TIMEOUT):
    """Run cmd in GOALC and wait for it to end: "done", "failed" (an error in
    GOALC's log) or None (GOALC not reachable / closed / timed out). The
    nREPL never sends results back, so cmd is followed by compiling a tiny
    marker file: its .o being written means cmd is done."""
    src = _user_dir() / "og-done.gc"
    if not src.exists():
        write_text_keep(src, ";; Auto-generated by OpenGOAL Tools: marks the end of a build\n(none)\n", ours=True)
    outs = [_data() / "out" / "jak1" / "obj" / "og-done.o", _data() / "out" / "obj" / "og-done.o"]
    def stamp():
        return max((p.stat().st_mtime_ns for p in outs if p.exists()), default=0)
    before = stamp()
    lg = _newest_compiler_log()
    pos = lg.stat().st_size if lg else 0
    # one message: one sent while GOALC is busy is lost if we hang up first
    rel = src.relative_to(_data()).as_posix()
    if goalc_send(f'(begin {cmd} (asm-file "{rel}" :color :write))', timeout=0.5) is None:
        return None
    t0 = time.time()
    n = 0
    seen = []                                # GOALC's log since cmd was sent

    def read_log():
        nonlocal pos
        if lg is None:
            return ""
        try:
            with open(lg, "rb") as f:
                f.seek(pos)
                raw = f.read()
            pos += len(raw)
            txt = raw.decode(errors="replace")
            seen.append(txt)
            return txt
        except OSError:
            return ""
    last_growth = time.time()
    BUILD_CANCEL["flag"] = False
    while time.time() - t0 < timeout:
        time.sleep(0.25)
        if BUILD_CANCEL["flag"]:                 # Esc in Blender (the build watcher)
            return "cancelled"
        if lg is None and n % 40 == 39:          # (GOALC's log made after the command)
            lg = _newest_compiler_log()
            pos = 0
        if stamp() > before:
            read_log()
            LAST_COMPILE["summary"] = _compile_summary("".join(seen), time.time() - t0)
            return "done"
        n += 1
        if n % 4:
            continue
        new = read_log()
        if new:
            last_growth = time.time()
        if any(e in new for e in _COMPILE_ERRORS):   # an error stops cmd: no marker
            return "failed"
        if lg is not None and time.time() - last_growth > 600:   # 10 minutes with no output: stuck
            return None
        if n % 40 == 0 and not _process_running(f"goalc{_EXE}"):   # GOALC closed
            return None
    return None


LAST_COMPILE = {"summary": ""}
BUILD_CANCEL = {"flag": False}           # set by Esc while a build's compile waits
# Launch Game clicked during a compile: launch once it's done (operators/build.py)
LAUNCH = {"pending": False}
_STEP_RE = re.compile(r"\[\s*\d+%\]\s*\[([a-z-]+)\s*\]\s*([\d.]+)\s+(\S+)")


def _compile_summary(text, seconds):
    """'3 of 1345 targets, 9.8 s (build-level unedtest 8.5 s, ...)' from
    GOALC's log of one (mi)."""
    text = re.sub(chr(27) + r"\[[0-9;]*m", "", text)   # colour codes
    m = re.search(r"Found that (\d+) of (\d+) targets", text)
    steps = sorted(((float(t), tool, Path(name).stem) for tool, t, name in _STEP_RE.findall(text)
                    if "og-done" not in name), reverse=True)
    slow = ", ".join(f"{tool} {name} {t:.1f}s" for t, tool, name in steps[:3] if t >= 0.5)
    head = f"{m.group(1)} of {m.group(2)} targets rebuilt" if m else "compiled"
    log(f"[build] {head} in {seconds:.1f}s" + (f" — slowest: {slow}" if slow else ""))
    return f"{head}, {seconds:.1f}s" + (f" ({slow})" if slow else "")


USER_NAME = "blender"

def _user_base(): return _data() / "goal_src" / "user"
def _user_dir():
    d = _user_base() / USER_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d

def write_startup_gc(commands):
    base = _user_base()
    base.mkdir(parents=True, exist_ok=True)
    # (goal_src/user is git-ignored; its files get the project's line ends too: Build Settings > Line endings)
    write_text_keep(base / "user.txt", USER_NAME, ours=True)
    udir = _user_dir()
    write_text_keep(udir / "user.gc",
        ";; Auto-generated by OpenGOAL Tools Blender addon\n"
        "(define-extern bg (function symbol int))\n"
        "(define-extern bg-custom (function symbol object))\n"
        "(define-extern *artist-all-visible* symbol)\n", ours=True)
    p = udir / "startup.gc"
    write_text_keep(p, "\n".join(commands) + "\n", ours=True)
    log(f"Wrote startup.gc: {commands}")

def _restart_goalc_if_types_changed(state):
    """The level's -obs.gc changed a deftype (a subtype update, a new
    battlecontroller camera ...): a running GOALC would fail with
    "Inconsistent type definition", so kill it; the caller then launches a
    fresh one for (mi)."""
    from .export import writers as _w
    if _w.TYPES_CHANGED:
        _w.TYPES_CHANGED = False
        if goalc_ok():
            state["status"] = "Level types changed — restarting GOALC..."
            log("[build] level types changed — restarting GOALC")
            kill_goalc()
            time.sleep(0.5)


# game.gp (the build's target list) as the running GOALC loaded it: GOALC reads it only when it starts, so a
# target added / removed / changed since (a custom actor's (build-actor ...) line: a new variant / actor, a renamed or
# removed one, the Water bucket; a level's goal-src lines) isn't known to (mi): "No rule to make ...-ag.go" (or the
# old options). _compile reloads it first ((load-project ...) replaces the whole target list) when it changed.
_GP_LOADED = {"stamp": None}      # (path, mtime, size) when GOALC loaded it; None: unknown (a GOALC not launched here)


def _gp_stamp():
    p = _game_gp()
    try:
        st = p.stat()
    except OSError:
        return None
    return (str(p), st.st_mtime_ns, st.st_size)


def game_gp_reload_needed():
    """game.gp changed since the running GOALC loaded it (or not known: a GOALC this Blender didn't launch)."""
    return _gp_stamp() != _GP_LOADED["stamp"] or _GP_LOADED["stamp"] is None


def launch_goalc(wait_for_nrepl=False):
    global GOALC_PORT
    exe = _goalc()
    if not exe.exists():
        return False, f"goalc not found at {exe}"
    _GP_LOADED["stamp"] = _gp_stamp()          # (the new GOALC reads game.gp as it is now)
    # Caller is responsible for kill_goalc() + port-free wait before calling here.
    # Do NOT kill internally — it would reset the port-free polling the caller did.
    # Find a free port starting from the user-configured preference.
    GOALC_PORT = _find_free_nrepl_port()
    _save_port_file(GOALC_PORT)
    log(f"[nREPL] launching GOALC on port {GOALC_PORT}")
    try:
        data_dir = str(_data())
        cmd = [str(exe), "--user-auto", "--game", "jak1", "--proj-path", data_dir,
               "--port", str(GOALC_PORT)]
        if os.name == "nt":
            proc = subprocess.Popen(cmd, cwd=str(_exe_root()),
                                    creationflags=subprocess.CREATE_NEW_CONSOLE)
        else:
            proc = subprocess.Popen(cmd, cwd=str(_exe_root()))
        log(f"launch_goalc: pid={proc.pid}")
        if wait_for_nrepl:
            for _ in range(60):
                time.sleep(0.5)
                if goalc_ok():
                    return True, "GOALC started with nREPL"
            return False, "GOALC started but nREPL not available"
        return True, f"GOALC launched (pid={proc.pid})"
    except Exception as e:
        return False, str(e)

# Boot mode (Build & Play > Boot), copied here on the main thread by the
# operators before a launch (the launch threads don't read bpy):
#   DEBUG     the game boots in debug mode (as before)
#   RETAIL    the game boots without -debug (retail menus / checkpoints); a
#             retail gk has no listener, so nothing is sent: it starts where
#             Level > Project Settings > Retail Boot Checkpoint says
#   DEBUGGER  gk waits for the listener (no -boot, like `task run-game`);
#             _start_game then attaches goalc's debugger and runs (test-play),
#             so a crash while booting the level stops in the debugger
#   console   (Build & Play > Boot with console) gk gets its own visible
#             console window (Windows: CREATE_NEW_CONSOLE); off, it starts
#             as before (attached to Blender's hidden console: no window)
BOOT = {"mode": "DEBUG", "console": False}
_GK_ARGS = {"DEBUG": ["-boot", "-fakeiso", "-debug"], "RETAIL": ["-boot", "-fakeiso"],
            "DEBUGGER": ["-fakeiso", "-debug"]}


def gk_launch_cmd(exe, data_dir, mode="DEBUG", console=False, is_windows=None):
    """The gk command line and the extra Popen keyword arguments for a boot
    mode and the console option. Elsewhere than Windows a console can't be
    opened by a flag (gk's output goes to Blender's terminal): no extra args."""
    if is_windows is None:
        is_windows = os.name == "nt"
    cmd = [str(exe), "-v", "--game", "jak1", "--proj-path", str(data_dir),
           "--", *_GK_ARGS.get(mode, _GK_ARGS["DEBUG"])]
    kw = {}
    if console and is_windows:
        kw["creationflags"] = getattr(subprocess, "CREATE_NEW_CONSOLE", 0x10)
    return cmd, kw


def launch_gk():
    exe = _gk()
    if not exe.exists(): return False, f"Not found: {exe}"
    # Kill existing GK — no window stacking
    if _process_running(f"gk{_EXE}"):
        log("launch_gk: killing existing GK")
        kill_gk()
    try:
        data_dir = str(_data())
        mode = BOOT.get("mode", "DEBUG")
        console = bool(BOOT.get("console"))
        cmd, kw = gk_launch_cmd(exe, data_dir, mode, console)
        subprocess.Popen(cmd, cwd=str(_exe_root()), **kw)
        return True, f"gk launched ({mode.lower()}{', console' if console else ''})"
    except Exception as e:
        return False, str(e)


def _start_game(state, boot_wait, listener_wait):
    """Launch gk and connect the listener; debugger mode also attaches the
    debugger and boots the game with (test-play). Returns an error or None."""
    ok, msg = launch_gk()
    if not ok:
        return msg
    if BOOT.get("mode") == "RETAIL":
        return None
    time.sleep(boot_wait)
    state["status"] = "Connecting listener..."
    goalc_send("(lt)", timeout=1)
    if BOOT.get("mode") == "DEBUGGER":
        time.sleep(listener_wait)
        state["status"] = "Attaching the debugger..."
        goalc_send("(dbg)", timeout=1)
        time.sleep(1.0)
        goalc_send("(:cont)", timeout=1)
        time.sleep(0.5)
        state["status"] = "Booting the game (test-play)..."
        goalc_send("(test-play)", timeout=1)
        time.sleep(boot_wait)
    return None



def validate_ambients(ambients):
    errors = []
    for i, a in enumerate(ambients):
        t = a.get("trans", [])
        b = a.get("bsphere", [])
        name = a.get("lump", {}).get("name", f"ambient[{i}]")
        if len(t) != 4:
            errors.append(f"{name}: ambient trans has {len(t)} elements, expected 4  (value={t})")
        if len(b) != 4:
            errors.append(f"{name}: ambient bsphere has {len(b)} elements, expected 4  (value={b})")
    return errors



_BUILD_STATE = {"done":False, "status":"", "error":None, "ok":False}



def _old_nav_cases(txt):
    """The nav-mesh cases already in entity.gc's block: [(level or "", aid, case text)] (levels written
    before the per-level labels: "")."""
    import re
    m = re.search(r"\(case \(-> this aid\)\n(.*?)\n  \)\n  ;; the real login", txt, re.S)
    if not m:
        return []
    out, level, cur = [], "", None
    for line in m.group(1).split("\n"):
        lab = re.match(r"    ;; \[level (\S+)\]$", line)
        if lab:
            level = lab.group(1)
            continue
        start = re.match(r"    \(\((\d+)\)", line)
        if start:
            cur = [level, int(start.group(1)), [line]]
            out.append(cur)
        elif cur is not None:
            cur[2].append(line)
    out = [(lv, aid, _cut_case("\n".join(lines))) for lv, aid, lines in out]
    return [x for x in out if x[2]]


def _cut_case(text):
    """A kept case up to where its own parentheses close (; comments, strings and #| |# skipped). An entity.gc
    an older version left with two blocks (the first without its END marker) had the second block's header
    (BEGIN comment, defun, case) swallowed into the last case: kept as is, every build wrote it back and GOALC
    stopped on two lt-aid-nav-setup. Unclosed: dropped (logged)."""
    depth, i, n, started = 0, 0, len(text), False
    while i < n:
        c = text[i]
        if c == ";":
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        if text.startswith("#|", i):
            j = text.find("|#", i + 2)
            i = n if j < 0 else j + 2
            continue
        if c == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            i = j + 1
            continue
        if c == "(":
            depth += 1
            started = True
        elif c == ")":
            depth -= 1
            if started and depth == 0:
                return text[:i + 1]
        i += 1
    log("[navmesh] WARNING: an old entity.gc nav-mesh case wasn't closed: dropped")
    return ""


def patch_entity_gc(navmesh_actors, scene=None, levels=None):
    """
    Patch engine/entity/entity.gc to add lt-aid-nav-setup (the current nav-mesh system).

    navmesh_actors: list of (actor_aid, mesh_data) tuples of the levels being written: `levels`
    {level name: (first aid, actor count)}. The block keeps every other level's cases (other levels of
    this .blend, other .blends': a build used to drop them), labelled by level; old unlabelled cases go
    when their id is one of the written levels'.

    Adds/replaces:
      1. A (defun lt-aid-nav-setup ...) with one case per actor.
      2. A call to it at the top of (defmethod birth! entity-actor ...).

    Safe to call repeatedly — old injected code is stripped before re-injecting.
    """
    from .export_filter import allowed as _allowed
    if not _allowed("navmesh", scene):   # scene: from the build thread (no bpy.context there)
        return None
    p = _entity_gc()
    if not p.exists():
        log(f"WARNING: entity.gc not found at {p}")
        return
    # (read-change-write under the file's lock: two Blenders exporting at once don't lose each other's cases)
    from .export.fileio import FileLock
    with FileLock(p):
        return _patch_entity_gc_locked(p, navmesh_actors, scene, levels)


def _patch_entity_gc_locked(p, navmesh_actors, scene, levels):
    """patch_entity_gc's read-change-write (the caller holds entity.gc's lock). A byte that isn't UTF-8 is kept
    (fileio.decode / encode: surrogateescape), the file's own line ends too."""
    from .export.fileio import decode as _dec, encode as _enc
    raw  = p.read_bytes()
    crlf = b"\r\n" in raw
    txt  = _dec(raw, p).replace("\r\n", "\n")
    # the other levels' cases, kept (their level still has its folder; ids of the written levels go)
    levels = levels or {}
    written = {aid for aid, _m in navmesh_actors}

    def _ours(aid):
        return any(b < aid <= b + max(n, 1) + 2048 for b, n in levels.values())   # (its id range, generous)
    from .export.paths import _data as _dr
    kept = []
    for lv, aid, case in _old_nav_cases(txt):
        if lv in levels or aid in written or (not lv and _ours(aid)):
            continue
        if lv and not (_dr() / "custom_assets" / "jak1" / "levels" / lv).is_dir():
            continue                                  # (a level removed from the project)
        kept.append((lv, aid, case))

    # ── Strip any previously injected block ──────────────────────────────────
    import re
    # (with the blank line the insert below adds before birth!, or every build
    # would add a line: entity.gc changed = the engine recompiled from there)
    txt = re.sub(
        r"\n;; \[OpenGOAL Tools\] BEGIN custom-nav-mesh.*?;; \[OpenGOAL Tools\] END custom-nav-mesh\n\n?",
        "",
        txt,
        flags=re.DOTALL,
    )
    # switching systems (the other hook was in): a running GOALC won't compile it
    _had = ("custom" if "(lt-custom-nav-setup this)" in txt else
            "aid" if "(lt-aid-nav-setup this)" in txt else "")
    _want = "custom" if nav_system(scene) == "CUSTOM" else ("aid" if navmesh_actors else "")
    if _had and _want and _had != _want:
        from .export import writers as _w
        _w.TYPES_CHANGED = True
        log(f"[navmesh] nav-mesh system changed ({_had} -> {_want}): GOALC restarts")
    # Strip old birth! injection line (either system); The Forgotten Lands' own hook
    # (custom-nav-mesh-check-and-setup, from tfl-nav-mesh.gc) stays when TFL's code is built
    _tfl = tfl_nav_present()
    _hooks = ("lt-custom-nav-setup|lt-aid-nav-setup" if _tfl else
              "custom-nav-mesh-check-and-setup|lt-custom-nav-setup|lt-aid-nav-setup")
    txt = re.sub(r"  \((?:" + _hooks + r") this\)\n", "", txt)
    TFL_HOOK = "  (custom-nav-mesh-check-and-setup this)\n"
    LET = "  (let* ((entity-type (-> this etype))"

    # custom-nav system: a fixed hook to lt-nav-mesh.gc's setup (the meshes are
    # in each level's -nav.gc), or nothing when TFL's own hook is installed
    if nav_system(scene) == "CUSTOM":
        if _tfl:
            if TFL_HOOK not in txt and LET in txt:          # (TFL's hook gone: back in birth!)
                txt = txt.replace(LET, TFL_HOOK + LET, 1)
        else:
            block = ("\n;; [OpenGOAL Tools] BEGIN custom-nav-mesh\n"
                     ";; custom-nav system: the setup is in levels/level-tools/lt-nav-mesh.gc\n"
                     "(define-extern lt-custom-nav-setup (function entity-actor none))\n"
                     ";; [OpenGOAL Tools] END custom-nav-mesh\n")
            BIRTH = "(defmethod birth! ((this entity-actor))"
            if BIRTH not in txt:
                log("WARNING: entity.gc birth! marker not found — cannot hook custom-nav")
                return
            txt = txt.replace(BIRTH, block + "\n" + BIRTH, 1)
            txt = txt.replace("  (let* ((entity-type (-> this etype))",
                              "  (lt-custom-nav-setup this)\n  (let* ((entity-type (-> this etype))", 1)
        out = txt.replace("\n", "\r\n") if crlf else txt
        if _enc(out) != raw:
            atomic_write(p, _enc(out))
            log("Patched entity.gc: custom-nav hook" + (" (TFL's own hook used)" if _tfl else ""))
        return

    if not navmesh_actors and not kept:
        # Nothing to inject — just clean file
        out = txt.replace("\n", "\r\n") if crlf else txt
        if _enc(out) != raw:
            atomic_write(p, _enc(out))
            log("entity.gc: cleaned (no navmesh actors)")
        return

    # ── Build the defun block ─────────────────────────────────────────────────
    lines = [
        "",
        ";; [OpenGOAL Tools] BEGIN custom-nav-mesh",

        ";; own name: mod-base's entity.gc already has a custom-nav-mesh-check-and-setup",
        "(defun lt-aid-nav-setup ((this entity-actor))",
        "  (case (-> this aid)",
    ]
    by_level = {}
    for lv, aid, case in kept:
        by_level.setdefault(lv, []).append(case)
    mine = next(iter(levels), "") if len(levels) == 1 else ""
    for aid, mesh in navmesh_actors:
        lv = next((n for n, (b, c) in levels.items() if b < aid <= b + max(c, 1)), mine)
        by_level.setdefault(lv, []).append(_navmesh_to_goal(mesh, aid))
    for lv in sorted(by_level):
        lines.append(f"    ;; [level {lv or '?'}]")
        lines += by_level[lv]
    lines += [
        "  )",
        "  ;; the real login: user list (nav-max-users), line-of-sight routes and",
        "  ;; the actor's nav-mesh-sphere lump (like The Forgotten Lands)",
        "  (when (nonzero? (-> this nav-mesh))",
        "    (entity-nav-login this))",
        "  (none)",
        ")",
        ";; [OpenGOAL Tools] END custom-nav-mesh",
        "",
    ]
    inject_block = "\n".join(lines)

    # Insert before (defmethod birth! ((this entity-actor))
    BIRTH_MARKER = "(defmethod birth! ((this entity-actor))"
    if BIRTH_MARKER not in txt:
        log("WARNING: entity.gc birth! marker not found — cannot inject nav-mesh")
        return
    txt = txt.replace(BIRTH_MARKER, inject_block + "\n" + BIRTH_MARKER, 1)

    # ── Inject call at top of birth! body ────────────────────────────────────
    # Find the body start — line after "Create a process for this entity..."
    # We look for the first (let* ... after the birth! marker
    CALL_MARKER = "  (let* ((entity-type (-> this etype))"
    txt = txt.replace(
        CALL_MARKER,
        "  (lt-aid-nav-setup this)\n" + CALL_MARKER,
        1,
    )

    out = txt.replace("\n", "\r\n") if crlf else txt
    if _enc(out) == raw:
        log("Skipped entity.gc (unchanged)")
        return
    atomic_write(p, _enc(out))
    log(f"Patched entity.gc with {len(navmesh_actors)} nav-mesh actor(s) (+{len(kept)} of other levels kept)")

def _engine_files():
    """Shared files a build may patch. The engine ones sit in game.gp's engine
    sequence (each file depends on the previous one) and (mi) goes by file
    times, so touching one recompiles the engine from there on."""
    from .versions import mod_settings_path
    gs = _goal_src() / "engine"
    return {"entity.gc": _entity_gc(), "level-info.gc": _level_info(),
            "load-boundary-data.gc": _load_boundary_data(),
            "vol-h.gc": gs / "geometry" / "vol-h.gc", "drawable.gc": gs / "draw" / "drawable.gc",
            "mod-settings.gc": mod_settings_path(), "game.gp": _game_gp()}


def _file_times():
    out = {}
    for k, p in _engine_files().items():
        try:
            out[k] = p.stat().st_mtime_ns
        except OSError:
            out[k] = None
    return out


def _compile_scope(before):
    """'level only' or which engine files changed (logged)."""
    now = _file_times()
    changed = [k for k, t in now.items() if before.get(k) != t]
    heavy = [k for k in changed if k not in ("mod-settings.gc", "game.gp")]
    if heavy:
        msg = f"engine changed ({', '.join(heavy)}) — full compile"
    elif changed:
        msg = f"level only (+ {', '.join(changed)})"
    else:
        msg = "level only"
    log(f"[build] {msg}")
    return msg


def _compile(state, scope):
    """(mi) in the running GOALC (launched if needed) and wait for it to end.
    GOALC is kept running: a freshly started one recompiles all the game code
    (it has to load every type), a running one only what changed."""
    if goalc_ok() and not goalc_for_this_install():
        state["error"] = ("The running GOALC was launched for another OpenGOAL install: close it (or Launch "
                          "GOALC again) so the build compiles this one")
        return False
    if not goalc_ok():
        state["status"] = "Launching GOALC (waiting for nREPL)..."
        write_startup_gc([])
        kill_goalc()
        ok, msg = launch_goalc(wait_for_nrepl=True)
        if not ok:
            state["error"] = f"GOALC failed to start: {msg}"
            return False
        scope = "first build since GOALC started: all game code"
    state["status"] = f"Compiling (mi): {scope} — please wait..."
    LAST_COMPILE["summary"] = ""
    cmd = "(mi)"
    stamp = _gp_stamp()
    if game_gp_reload_needed() and stamp is not None:
        # game.gp's targets changed since GOALC loaded it: reload them (cheap) instead of a restart (a full compile)
        cmd = f'(load-project "{_game_gp().relative_to(_data()).as_posix()}") (mi)'
        log("[build] game.gp changed since GOALC loaded it — reloading it before (mi)")
    r = goalc_run(cmd)
    if r == "done" and cmd != "(mi)":
        _GP_LOADED["stamp"] = stamp
    if r != "done":
        state["error"] = ("Compile failed — see the GOALC console" if r == "failed" else
                          "Compile wait cancelled (GOALC keeps compiling: see its console)" if r == "cancelled" else
                          "Compile didn't finish (GOALC closed, timed out or no output for 10 minutes) — check the "
                          "GOALC console")
        return False
    return True


def _export_particles(scene):
    """This .blend's part files (OpenGOAL Particles tab: lt-part-<file>.gc, only when changed), checked first: a
    problem stops the build (export/particles_export.py)."""
    from .export.particles_export import export_particles
    export_particles(scene)


def write_level_files(name, scene, depsgraph=None, state=None, navmesh=True):
    """Write every file a level build needs (the GLB is exported first, on
    the main thread): .jsonc, .gd, level code, and its entries in the shared
    files (entity.gc nav-meshes, level-info.gc, load boundaries, game.gp).
    Each file is only written when its content changed. Returns the level's
    nav-mesh actors (navmesh=False: entity.gc left to the caller)."""
    state = state if state is not None else {}
    if not (_data() / "goal_src" / "jak1").is_dir():
        # (no / a wrong data folder: the files would go into a stray data/ tree and the export look fine)
        raise RuntimeError(f"No OpenGOAL data folder at {_data()}: set the install in the add-on's preferences")
    state["status"] = f"Collecting scene ({name})..."
    # Apply engine patches (idempotent — only writes if needed)
    _apply_engine_patches()
    from .project_settings import apply as _apply_project
    _apply_project(scene)
    # file names the level's own files would share with another level / custom actor / part file (export.paths)
    from .export import paths as _paths
    from .collections import _active_level_col as _alc0
    _stem = getattr(_paths, "stem_clashes", None)
    _stems = _stem(name, _alc0(scene)) if _stem is not None else []
    if _stems:
        raise RuntimeError("File name clash: " + "; ".join(_stems[:3]))
    from . import project_file as _pf0
    _pf0.adopt_renamed(scene)          # (this .blend's sections under a former name: their files go first)             # Level > Project Settings (game-info / save / pckernel lines)
    from .actor_rename import check as _rename_check
    _rename_check(push=False)          # (a rename not followed yet: its links follow before the orphans are cleaned)
    _clean_orphaned_vol_links(scene)
    _export_particles(scene)
    actors    = collect_actors(scene, depsgraph)
    state["aid_count"] = len(actors)   # (Export all levels: each level's actor id range for entity.gc)
    ambients  = collect_ambients(scene)
    spawns    = collect_spawns(scene)
    ags       = needed_ags(actors)
    extras    = needed_extras_ags(actors)
    # custom actors the level places (OpenGOAL Actors tab; their models are exported with the
    # level's glb, on the main thread): their art groups
    from .export.actors_export import level_ags as _ca_ags
    extras    = extras + [g for g in _ca_ags(scene, _level_objects(scene)) if g not in extras]
    tpages    = needed_tpages(actors)
    code_deps = needed_code(actors)
    if any(a.get("_db_etype") == "actor-light" for a in actors):
        _apply_actor_light_patch()
    collect_nav_mesh_geometry(scene, name)
    cam_actors, trigger_actors = collect_cameras(scene)

    if code_deps:
        log(f"[code-deps] {code_deps}")

    state["status"] = f"Writing files ({name})..."
    base_id = int(_get_level_prop(scene, "og_base_id", 10000))
    # the rest of the project (og-project.jsonc: other .blends, the user section) must not share its name,
    # index, nickname or actor ids (the shared files and saves would mix them)
    from . import project_file as _pf
    from .collections import _active_level_col as _alc, _resolve_vis_nick as _rvn
    _col = _alc(scene)
    from .moods import level_missing as _lm
    _miss = _lm(scene, _col)
    if _miss:
        raise RuntimeError("Level mood: " + "; ".join(_miss) + " (the game would crash loading the level)")
    aggro_actors  = collect_aggro_triggers(scene)
    custom_actors = collect_custom_triggers(scene)
    _trig = cam_actors + trigger_actors + aggro_actors + custom_actors + collect_task_triggers(scene)
    # every id the .jsonc gives out: actors + triggers + Always Include actors + built-in cameras (build_level numbers
    # them after the actors); actor_ids.actor_count (next free base, the panels' checks) counts the same objects
    from .actor_ids import export_aid_count as _eac, actor_count as _ac
    _aids = max(_eac(scene, len(actors) + len(_trig)), _ac(_col))
    state["aid_count"] = _aids
    _clash = _pf.conflicts(scene, name, int(_col.get("og_level_index", 100)) if _col is not None else 100,
                           _rvn(_col) if _col is not None else "", base_id, _aids + 64)
    if _clash:
        raise RuntimeError("Clashes with the project: " + "; ".join(_clash) + ". (That .blend an older copy of "
                           "this one? Level > Project Settings > Name in project: its name)")
    from .actor_ids import blend_overlaps as _bo
    for _w in _bo(scene, name, base_id, _aids):     # (this .blend's other levels: a warning, their ids stay)
        log(f"WARNING: level {name}: {_w}")
    write_jsonc(name, actors, ambients, _trig, base_id, scene=scene)
    write_nav_gc(name, scene)          # custom-nav system: the level's -nav.gc
    from .export.particles_export import write_level_part
    write_level_part(name, scene)      # the level's own particles: <level>-part.gc (before the .gd lists it)
    navmesh_actors = _collect_navmesh_actors(scene)
    _lv_objs = _level_objects(scene)
    from .export.level_tools import ensure_level_tools
    ensure_level_tools()              # shared lt-checkpoint (checkpoint triggers)
    # shared code before the .gd: a shared file that moves to GAME.CGO in this export is left out of the .gd
    # (and the game.gp lines) now, not only at the next export (the first and second export give the same .gd)
    from .export.shared_code import sync as _sync_shared, moved as _moved_shared
    _moved0 = _moved_shared()
    from .export.edited import ensure_shared
    ensure_shared(scene, _lv_objs)    # shared edited actors (lt-<file>.gc)
    _sync_shared()                    # (Add-on shared code in GAME.CGO: game.gd / the levels' .gd follow it)
    if _moved_shared() != _moved0:
        code_deps = needed_code(actors)
        log(f"[code-deps] (shared code moved to / out of GAME.CGO) {code_deps}")
    write_gd(name, ags, code_deps, tpages, scene=scene, extras_ags=extras)
    write_gc(name, has_triggers=bool(trigger_actors), has_aggro_triggers=bool(aggro_actors), has_custom_triggers=bool(custom_actors), scene=scene)
    from . import pov as _pov
    _pov.write_global(scene, _pov.project_groups(scene))   # (camera animations: GAME.CGO)
    from . import cell as _cell
    _cell.write_global(scene, _cell.project_groups(scene))  # (cell animations: GAME.CGO)
    if navmesh:
        patch_entity_gc(navmesh_actors, scene, {name: (base_id, len(actors))})
    patch_level_info(name, spawns, scene)
    _boundaries = collect_load_boundaries(scene)
    patch_load_boundaries(name, _boundaries, scene)
    patch_game_gp(name, code_deps, scene=scene)
    prune_orphaned_levels()  # self-heal: drop registrations for any level whose files were deleted
    # custom tasks of the .blend (Tasks panel; only written when changed)
    from .export.tasks_export import export_tasks
    errs = export_tasks(scene)
    if errs:
        raise RuntimeError("Tasks: " + "; ".join(errs[:3]))
    # custom moods / mood functions of the .blend (Moods tab; GAME.CGO, only written when changed)
    from .export.moods_export import export_moods
    errs = export_moods(scene)
    if errs:
        raise RuntimeError("Moods: " + "; ".join(errs[:3]))
    # custom ocean maps of the .blend (Oceans panel; the always-loaded ones, GAME.CGO)
    from .export.oceans_export import export_oceans
    errs = export_oceans(scene)
    if errs:
        raise RuntimeError("Oceans: " + "; ".join(errs[:3]))
    # the code files its DGO loads (the record's "code"); a code file also loaded by a level that can be loaded
    # with it: a warning, not blocking (export/shared_code.py)
    from .export import shared_code as _sc
    _code = _sc.actors_code(scene, actors, _col)
    try:
        _codes = _sc.level_codes(scene)
        _codes[name] = _code
        for _a, _b, _f, _t in _sc.level_warnings(scene, name, codes=_codes):
            log(f"WARNING: [shared code] {_t}")
    except Exception as e:
        log(f"[shared code] not checked: {e}")
    # a part file its .gd lists that another level of the project loads too: a warning (export/part_gd.py)
    try:
        from .export import part_gd as _pg
        for _m in _pg.check(scene, codes={name: _code}).get(name, []):    # (ignore_gd's files: not in the list)
            log(f"WARNING: [part files] {_m['label']}")
        from .required import mark_dirty as _md
        _md()
    except Exception as e:
        log(f"[part files] not checked: {e}")
    # particle commands its code uses that only a file it doesn't load defines: a warning (export/part_commands.py)
    try:
        from .export.part_commands import check as _pc_check
        for _r in (_pc_check(scene, _col, _code) if _col is not None else []):
            log(("[particle commands] " if _r["soft"] else "WARNING: [particle commands] ") + _r["text"])
    except Exception as e:
        log(f"[particle commands] not checked: {e}")
    # the project file: this level's record in this .blend's section (og-project.jsonc)
    from . import project_file as _pf
    _pf.record_level(scene, name, _pf.level_record(scene, name, list(actors) + list(_trig), spawns, _boundaries,
                                                   navmesh_actors, code=_code, aid_count=_aids))
    return navmesh_actors


# The build threads only compile / launch: every file is written on the main thread first (the
# collectors read Blender data and the scene's settings / paths, which a thread must not touch while
# the user keeps editing, undoing or loading a file).

def _bg_compile(times, boot_cp=None):
    """(mi) for the files already written (Export & Compile, Export & Compile All)."""
    state = _BUILD_STATE
    try:
        _write_boot_cp(state, boot_cp)
        scope = _compile_scope(times)
        _restart_goalc_if_types_changed(state)
        if _compile(state, scope):
            state["ok"] = True; state["status"] = f"Build complete! ({scope}; {LAST_COMPILE['summary']})"
    except Exception as e:
        state["error"] = str(e)
    finally:
        state["done"] = True


_PLAY_STATE = {"done":False, "error":None, "status":""}
_BUILD_PLAY_STATE  = {"done": False, "status": "", "error": None, "ok": False}



def _write_boot_cp(state, boot_cp):
    """mod-base: the spawn goes into mod-settings.gc before (mi) compiles it."""
    if boot_cp:
        from .versions import set_debug_continue_point
        if set_debug_continue_point(boot_cp):
            log(f"[mod-base] *debug-continue-point* = {boot_cp}")


def _bg_play(name, cp_name, boot_wait=4.0, listener_wait=1.0, booted_cp=None):
    """Spawn Jak at the given continue-point in GK.

    cp_name — full continue-point name, e.g. "my-level-start". Format is
              "<level>-<uid>" where uid is the empty's SPAWN_/CHECKPOINT_
              suffix. _make_continues writes the matching entry into
              level-info.gc with :lev0 = '<name>, so (start) loads the
              level itself.

    boot_wait — seconds to sleep after launch_gk before sending (lt).
                Covers the gap between GK opening port 8112 (early in boot)
                and the GOAL kernel actually being ready to handle the
                listener handshake. Tunable in Developer Tools as
                "GK Boot Wait (s)".
    listener_wait — seconds between (lt) and (start). Tunable in Dev
                Tools as "Listener Settle (s)".

    BEHAVIOR: always kills any existing GK and launches fresh. This
    guarantees the latest built files (DGO, .gd, level-info.gc, etc.)
    actually load — if we reused a running GK and just sent (start),
    the in-game transition would use the data GK loaded at its boot,
    making any rebuild since invisible. Cost is ~boot_wait extra
    seconds on every click vs. the previous "skip launch if running"
    behavior.

    Total time = launch + boot_wait + (lt) + listener_wait + (start)
                 ≈ boot_wait + 2s on a normal machine.

    There is no clean "GK fully ready" signal we can probe from outside.
    GK opens port 8112 early — well before its GOAL kernel can handle
    listener protocol — so TCP-probing 8112 gives a false positive and
    (lt) hangs at "Waiting for version...". Fixed sleep is reliable.

    nREPL EVAL is fire-and-forget (ReplClient::eval only writes; never
    reads). We can't observe goalc's state from here. The flow is
    unconditional: send and trust the timing.
    """
    state = _PLAY_STATE
    mode = BOOT.get("mode", "DEBUG")
    # mod-base boots debug mode into the spawn itself (mod-settings.gc)
    booted = bool(booted_cp) and booted_cp == cp_name
    try:
        if booted and mode == "DEBUG":
            state["status"] = f"Launching GK (boots into {cp_name})..."
            ok, msg = launch_gk()
            if not ok:
                state["error"] = msg; return
            state["status"] = "Done!"
            return
        if not goalc_ok():
            state["error"] = (
                "GOALC isn't running. Run Export & Compile first — that "
                "starts GOALC and loads the symbol info we need."
            )
            return

        # Always kill-and-relaunch GK so the latest built files (DGO, .gd,
        # level-info.gc, etc.) actually load. If we kept an existing GK
        # running and just sent (start), the in-game transition would use
        # the OLD loaded data — any rebuild since GK started would be
        # invisible. launch_gk() kills existing GK internally before
        # spawning the fresh process.
        state["status"] = f"Launching GK (waiting {boot_wait:g}s for boot)..."
        # (lt): if the listener was already connected this is a no-op (goalc
        # prints "already connected!" to its own console — nothing comes
        # back over nREPL). Debugger mode: debugger attached, (test-play).
        err = _start_game(state, boot_wait, listener_wait)
        if err:
            state["error"] = err; return
        if booted or cp_name == "none" or mode == "RETAIL":
            state["status"] = "Done!"
            return
        time.sleep(listener_wait)

        # Send the spawn. The continue-point's :lev0 triggers the level
        # load, so this transitions GK from village1 (boot default) to
        # ours and spawns Jak at the chosen checkpoint.
        state["status"] = f"Spawning at {cp_name}..."
        goalc_send(
            f"(start 'play (get-continue-by-name *game-info* \"{cp_name}\"))",
            timeout=1,
        )
        state["status"] = "Done!"
    except Exception as e:
        state["error"] = str(e)
    finally:
        state["done"] = True


# ── Waypoint operators ────────────────────────────────────────────────────────



def _bg_build_and_play(name, times, boot_cp=None, boot_wait=4.0, listener_wait=1.0, spawn=None):
    """Export files, compile with GOALC, then launch GK and load the level.

    FLOW:
      Phase 1 — collect scene, write all level files.
      Phase 2 — compile: (mi) in the running GOALC (launched if needed).
      Phase 3 — launch GK, (lt), spawn (as Play does).

    GOALC is never restarted here: a fresh GOALC recompiles all the game code
    on its first (mi) (it has to load every type), a running one only what
    changed. (It used to be restarted to run (lt) from startup.gc.)
    """
    state = _BUILD_PLAY_STATE
    try:
        # (Phase 1, the level's files, was written on the main thread)
        # ── Phase 2: Compile ──────────────────────────────────────────────────
        # Kill GK first — game must not be running during compile.
        # Keep GOALC alive if nREPL is working — saves startup time for (mi).
        state["status"] = "Killing existing GK..."
        kill_gk()
        time.sleep(0.3)
        _write_boot_cp(state, boot_cp)
        scope = _compile_scope(times)
        _restart_goalc_if_types_changed(state)
        if not _compile(state, scope):
            return

        # ── Phase 3: Launch game and load level ───────────────────────────────
        # GOALC keeps running (a restart would make the next build recompile
        # all the game code). Same steps as Play: GK, (lt), then the spawn.
        state["status"] = f"Launching game (waiting {boot_wait:g}s for boot)..."
        err = _start_game(state, boot_wait, listener_wait)
        log(f"[launch] {BOOT.get('mode')}: {err or 'ok'}")
        if err:
            state["error"] = f"GK launch failed: {err}"; return
        if BOOT.get("mode") == "RETAIL":
            state["status"] = "Done! (retail: no listener, so no spawn)"
            state["ok"] = True
            return
        if boot_cp:
            # mod-base: the game boots into the spawn itself (mod-settings.gc)
            state["status"] = "Done! (boots into the spawn)"
            state["ok"] = True
            return
        time.sleep(listener_wait)
        # the continue-point's :lev0 loads the level (see _bg_play)
        state["status"] = "Spawning player..."
        cp = spawn or f"{name}-start"                # (the Spawn dropdown's checkpoint, else the level start)
        goalc_send(f"(start 'play (get-continue-by-name *game-info* \"{cp}\"))", timeout=1)
        state["status"] = "Done!"
        state["ok"] = True

    except Exception as e:
        state["error"] = str(e)
    finally:
        state["done"] = True


