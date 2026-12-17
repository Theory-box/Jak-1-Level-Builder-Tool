# ───────────────────────────────────────────────────────────────────────
# export/paths.py — OpenGOAL Level Tools
#
# File-path helpers + log wrapper.
# Everything here reads the addon's preferences to resolve where the target jak-project tree lives.
# ───────────────────────────────────────────────────────────────────────

from __future__ import annotations

from ..collections import clean_level_name
import bpy, os, re, json, math, mathutils
from pathlib import Path
from ..collections import _active_level_col
from ..collections import _active_level_col


# Cross-module imports (siblings in the export package)


def _data_root():
    from .. import paths_core as _pc
    return _pc.data_root()

def _data():
    from .. import paths_core as _pc
    return _pc.data()

def _levels_dir(): return _data() / "custom_assets" / "jak1" / "levels"

def _goal_src():   return _data() / "goal_src" / "jak1"

def _level_info(): return _goal_src() / "engine" / "level" / "level-info.gc"

def _load_boundary_data(): return _goal_src() / "engine" / "level" / "load-boundary-data.gc"

def _game_gp():    return _goal_src() / "game.gp"

def _ldir(name):   return _levels_dir() / name

def _entity_gc():  return _goal_src() / "engine" / "entity" / "entity.gc"

def _lname(ctx):
    col = _active_level_col(ctx.scene)
    if col is not None:
        return clean_level_name(col.get("og_level_name", ""))
    return ctx.scene.og_props.level_name.strip().lower().replace(" ","-")

def clean_obs_name(s):
    """Level > Settings > Others: Object File Name as a file stem ("" = auto)."""
    s = (s or "").strip()
    for ext in (".gc", ".o"):
        if s.lower().endswith(ext):
            s = s[:-len(ext)]
    return re.sub(r'[\\/:*?"<>|\s]+', "-", s).strip("-")


def obs_stem(name, col=None):
    """Stem of the level's generated GOAL file: <name>-obs, or the level's
    Object File Name. Without col: the level of this .blend with that name,
    else the one game.gp registers (a level of another .blend), else auto."""
    if col is None:
        from ..collections import level_name
        col = next((c for c in bpy.data.collections if c.get("og_is_level") and level_name(c) == name), None)
        if col is None:
            try:
                gp = _game_gp().read_text(encoding="utf-8", errors="ignore")
                m = re.search(r'\(custom-level-cgo "[^"]*" "' + re.escape(name) + r'/[^"]*"\)\s*\n'
                              r'\(goal-src "levels/' + re.escape(name) + r'/([^"/]+)\.gc"', gp)
                if m:
                    return m.group(1)
            except OSError:
                pass
    s = clean_obs_name(getattr(getattr(col, "og_level", None), "obs_name", "")) if col is not None else ""
    if s in obs_taken(name, col):
        s = ""                        # (would overwrite another file of the level)
    return s or f"{name}-obs"


def obs_taken(name, col=None):
    """Stems of the level's other generated files (not usable as its object file)."""
    return tuple(s for s in (name, f"{name}-part", f"{name}-nav", _custom_stem(col, "part_name")) if s)


def _custom_stem(col, attr):
    return clean_obs_name(getattr(getattr(col, "og_level", None), attr, "")) if col is not None else ""


def _level_col_named(name):
    from ..collections import level_name
    return next((c for c in bpy.data.collections if c.get("og_is_level") and level_name(c) == name), None)


# the game's object names <x>-part.o outside the game's level folders' own names (a level named x would clash)
GAME_PART_STEMS = {"target", "collectables", "weather", "progress", "flut", "racer", "robotboss", "sage-finalboss"}


def part_taken(name, col=None):
    """Stems the level's part file can't use: the level's other generated files, the game's part files."""
    return tuple(s for s in (name, f"{name}-obs", f"{name}-nav", _custom_stem(col, "obs_name")) if s)


def _game_object(stem):
    from ..data import GAME_GD_FILES
    return f"{stem}.o" in GAME_GD_FILES or (stem.endswith("-part") and stem[:-5] in GAME_PART_STEMS)


def part_stem(name, col=None):
    """Stem of the level part file (its own particles): <name>-part, or the level's Part File Name
    (Level > Settings > Others). Without col: the level of this .blend with that name, else auto."""
    if col is None:
        col = _level_col_named(name)
    s = _custom_stem(col, "part_name")
    if s in part_taken(name, col) or (s and _game_object(s)):
        s = ""                          # (would overwrite another file of the level / the game's)
    return s or f"{name}-part"


_GP_STEMS: dict = {}


def _gp_stems():
    """[(stem, path as written)] of every .gc game.gp builds (its (goal-src ...) / goal-src-sequence entries),
    cached by game.gp's mtime."""
    gp = _game_gp()
    try:
        key = (str(gp), gp.stat().st_mtime_ns)
    except OSError:
        return []
    if _GP_STEMS.get("key") != key:
        try:
            txt = gp.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return []
        txt = re.sub(r";[^\n]*", "", txt)
        out = [(Path(m).stem, m) for m in re.findall(r'"([^"\s]+\.gc)"', txt)]
        _GP_STEMS.update(key=key, v=out)
    return _GP_STEMS["v"]


def stem_clashes(name, col=None):
    """[text]: the level's object file (Object File Name) / part file (Part File Name, or its <name>-part.gc when
    written) named like a file the game, another level or the add-on already builds (game.gp: goalc would stop with
    "multiple ways to make" the .o), or like a GAME.CGO file. Its own lines (levels/<name>/) don't count."""
    if col is None:
        col = _level_col_named(name)
    own = f"levels/{name}/"
    taken = {}
    for s, p in _gp_stems():
        if not p.startswith(own):
            taken.setdefault(s, p)
    out = []
    checks = [("Object File Name", obs_stem(name, col))]
    ps = part_stem(name, col)
    if _custom_stem(col, "part_name") or (_goal_src() / "levels" / name / f"{ps}.gc").exists():
        checks.append(("Part File Name", ps))
    for what, s in checks:
        if s in taken:
            out.append(f"level {name}: its file {s}.gc is named like {taken[s]} (game.gp builds it): two files "
                       f"would make {s}.o (Level > Settings > Others: {what})")
        elif _game_object(s):
            out.append(f"level {name}: its file {s}.gc is named like one of the game's GAME.CGO files ({s}.o) "
                       f"(Level > Settings > Others: {what})")
    return out


PART_MARK = "written by OpenGOAL Level Tools"            # (write_level_part's header line)
_PART_CHECK: dict = {}


def part_not_ours(name, col):
    """Like obs_not_ours, for the level part file (the export overwrites or deletes it)."""
    import time
    p = _goal_src() / "levels" / name / f"{part_stem(name, col)}.gc"
    now = time.monotonic()
    if _PART_CHECK.get("key") != str(p) or now - _PART_CHECK.get("t", -1e9) > 2.0:
        _PART_CHECK.update(key=str(p), t=now, val=str(p) if file_not_ours(p, PART_MARK) else "")
    return _PART_CHECK["val"]


def file_not_ours(p, mark):
    """p exists and its head has no `mark` (a file the add-on didn't write)."""
    try:
        with open(p, encoding="utf-8", errors="ignore") as f:
            return mark not in f.read(1024)
    except OSError:
        return False


OBS_MARK = "auto-generated by OpenGOAL Level Tools"      # (write_gc's header line)
_OBS_CHECK: dict = {}


def obs_not_ours(name, col):
    """The level's object file exists and the addon didn't write it (no
    write_gc header): the next export would overwrite it. The disk is read
    again after 2 s (the file can be edited outside Blender: the scene doesn't
    change then) or when the file the export would write changes."""
    import time
    p = _goal_src() / "levels" / name / f"{obs_stem(name, col)}.gc"
    now = time.monotonic()
    if _OBS_CHECK.get("key") != str(p) or now - _OBS_CHECK.get("t", -1e9) > 2.0:
        try:
            with open(p, encoding="utf-8", errors="ignore") as f:
                head = f.read(1024)
            bad = str(p) if OBS_MARK not in head else ""
        except OSError:
            bad = ""
        _OBS_CHECK.update(key=str(p), t=now, val=bad)
    return _OBS_CHECK["val"]


def _nick(n):      return n.replace("-","")[:3].lower()

def _iso(n):       return n.replace("-","").upper()[:8]

def log(m):        print(f"[OpenGOAL] {m}")
