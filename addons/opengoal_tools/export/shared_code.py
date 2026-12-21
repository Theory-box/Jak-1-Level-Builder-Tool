"""Code files (.o) two levels that can be loaded together both load.

A code .o in a level's DGO is linked into that level's heap: its types / functions are defined again there. When a
second level's DGO loads the same .o, the definitions are replaced by the second level's copy; when that level
unloads while the first stays loaded, the first level's actors call freed code and the game can crash (e.g. rip 0 in
add-bsp-drawable). Files in GAME.CGO are loaded once at boot and never freed: never a problem.

A level's code list (code_objects / actors_code): its actors' code (the database's "code" + variant code, the
battlecontroller's lurkers, the add-on's shared edited files lt-<stem>.o and lt-pov-play.o), Always Include .o files,
the custom actors' own files (lt-ca-<name>.o) and the game particle files they need. Left out: the level's own files
(<level>-obs / -part / -nav), this .blend's part files lt-part-<file>.o (their own warning, particles_export) and the
game's GAME.CGO files (Defaults > game_gd_files), and what the level's Always Include ignores (ignore_gd: never in
its .gd). Recorded in og-project.jsonc's level record ("code"), so other
.blends see it; this .blend's levels are read live.

GAME.CGO (game_cgo): the database's game_gd_files and what the install's dgos/game.gd lists (the add-on's always
loaded files, a mod's own). game.gp builds files that are in no DGO, and level files: being built by game.gp is not
being in GAME.CGO.
"""
from __future__ import annotations

import re

_GD = {"key": None, "v": frozenset(), "moved": frozenset(), "ours": frozenset()}
_O_RE = re.compile(r'"([^"\s]+\.[a-z]+)"')
GD_TAG = ";; og-level-tools shared-code"     # game.gd lines of the add-on's shared code moved to GAME.CGO


def _game_gd_path():
    from .paths import _goal_src
    return _goal_src() / "dgos" / "game.gd"


def _read_game_gd():
    try:
        p = _game_gd_path()
        key = (str(p), p.stat().st_mtime_ns)
    except Exception:
        _GD.update(key=None, v=frozenset(), moved=frozenset(), ours=frozenset())
        return
    if _GD["key"] != key:
        try:
            txt = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        _GD.update(key=key, v=frozenset(_O_RE.findall(txt)),
                   moved=frozenset(m for l in txt.splitlines() if GD_TAG in l for m in _O_RE.findall(l)),
                   ours=frozenset(m for l in txt.splitlines() if ";; og-level-tools" in l for m in _O_RE.findall(l)))


def install_game_gd():
    """The files the install's dgos/game.gd lists (cached by its mtime)."""
    _read_game_gd()
    return _GD["v"]


def addon_game_gd():
    """The install's game.gd files the add-on put there (lines tagged ;; og-level-tools: its always loaded files and
    its shared code). Not a mod's own entries: mod-base keeps the flutflut / zoomer in GAME.CGO, yet a level using
    them must still load their code and art itself (a level left without them since 2026.12.10 crashed: the
    flutflut's skeleton looks its art up in its own level)."""
    _read_game_gd()
    return _GD["ours"]


def moved():
    """The add-on's shared code files in GAME.CGO (game.gd lines tagged GD_TAG: Add-on shared code in GAME.CGO)."""
    _read_game_gd()
    return _GD["moved"]


def game_cgo():
    """Every file in GAME.CGO: the database's game_gd_files and the install's game.gd."""
    from ..data import GAME_GD_FILES
    return GAME_GD_FILES | install_game_gd()


# ── a level's code list ─────────────────────────────────────────────────────────

def _skip(f):
    from ..data import GAME_GD_FILES
    return (not f or not f.endswith(".o") or f in GAME_GD_FILES
            or (f.startswith("lt-part-") and not is_shared_edited(f)))      # (lt-part-spawner-rot: an edited file)


def _add(out, files):
    for f in files:
        if not _skip(f) and f not in out:
            out.append(f)


def object_code(scene, o):
    """[.o] one actor empty brings into its level's DGO (mirrors collect_actors / needed_code)."""
    from .. import db
    from ..data import ETYPE_CODE
    p = o.name.split("_", 2)
    if len(p) < 3:
        return []
    etype = p[1]
    rec0 = db.find_actor(etype)
    if rec0 and rec0.get("export_as"):
        etype = rec0["export_as"]
    get = db.prop_getter(o)
    var = db.actor_variant(etype, get)
    vcode = var.get("code")
    if var.get("code_from"):
        cf = str(get(var["code_from"], "") or "").strip()
        if cf:
            vcode = [cf if cf.endswith(".o") else cf + ".o"]
    out = list(ETYPE_CODE.get(etype, [])) + db.code_files({"code": vcode})
    if etype == "battlecontroller":
        from . import battlecontroller as _bc
        out += _bc.lurker_assets(o)[0]
    from . import edited as _ed
    r = _ed.resolve(o, etype)
    if r is not None:
        from .. import pov as _pov
        from .. import cell as _cell
        if _pov.library_needed([o]):
            out.append("lt-pov-play.o")
        if _cell.library_needed([o]):
            out.append("lt-cell-play.o")
        if _ed.place(scene, r) == "shared":
            out.append(f"lt-{r['stem']}.o")
    return out


def _includes_code(col):
    """Always Include .o files of a level (its include text)."""
    from . import includes as _inc
    return [f for f in _inc.col_data(col)["gd"] if f.endswith(".o")]


def _drop_ignored(out, col):
    """Without what the level's Always Include ignores (ignore_gd: never in its .gd)."""
    from . import includes as _inc
    ig = _inc.ignored_gd(col)
    return [f for f in out if f not in ig] if ig else out


def _custom_code(scene, objs):
    from .actors_export import level_ags
    return [f for f in level_ags(scene, objs) if f.endswith(".o")]


def code_objects(scene, col):
    """A level of this .blend's code list (live, from its objects)."""
    from ..collections import _level_objects
    from .predicates import _canonical_actor_objects
    objs = _level_objects(scene, col)
    out = []
    for o in _canonical_actor_objects(scene, objects=objs):
        _add(out, object_code(scene, o))
    _add(out, _includes_code(col))
    try:
        _add(out, _custom_code(scene, objs))
    except Exception:
        pass
    return _drop_ignored(out, col)


def actors_code(scene, actors, col=None):
    """The exported level's code list, from collect_actors' actors (the record's "code")."""
    from .. import db
    from ..data import ETYPE_CODE
    out = []
    for a in actors:
        et = a.get("_db_etype") or a.get("etype")
        _add(out, list(ETYPE_CODE.get(et, [])) + db.code_files({"code": a.get("code")})
             + list(a.get("extra_code") or []) + ([a["_edited_o"]] if a.get("_edited_o") else []))
    if col is None:
        from ..collections import _active_level_col
        col = _active_level_col(scene)
    _add(out, _includes_code(col))
    try:
        from ..collections import _level_objects
        _add(out, _custom_code(scene, _level_objects(scene, col)))
    except Exception:
        pass
    return _drop_ignored(out, col)


# ── the warning ───────────────────────────────────────────────────────────────

def message(a, b, files):
    fl = ", ".join(files)
    return (f"Levels {a} and {b} can be loaded together and both load {fl}: when one unloads, the other's actors use "
            f"freed code and the game can crash. Keep the actors needing {'it' if len(files) == 1 else 'them'} in one "
            f"of the two levels" + _hint(files) + ".")


def _hint(files):
    ca = [f[len("lt-ca-"):-2] for f in files if f.startswith("lt-ca-")]
    out = ""
    if ca:
        out += (f", or set custom actor {', '.join(ca)}'s Code to Always loaded (OpenGOAL Actors tab)")
    addon = [f for f in files if is_shared_edited(f)]
    if addon:
        ok = [f for f in addon if movable(f[:-2])[0]]
        no = [(f, movable(f[:-2])[1]) for f in addon if f not in ok]
        if ok:
            out += (f", or put {', '.join(ok)} in GAME.CGO: Developer Tools > Addon Settings > Build Settings > "
                    f"{OPTION_LABEL}" + (" (on: export again)" if enabled() else ""))
        if no:
            out += "; " + "; ".join(f"{f} can't go in GAME.CGO ({why})" for f, why in no)
    return out


def level_codes(scene, data=None):
    """{level: its code list}: this .blend's levels live, the other .blends' (and the user section's) from their
    records ("code")."""
    from ..collections import _all_level_collections, level_name
    out = {level_name(c): code_objects(scene, c) for c in _all_level_collections(scene)}
    try:
        from ..project_file import others
        oth = others(scene, data)
    except Exception:
        oth = {}
    for sec in oth.values():
        for ln, r in (sec.get("levels") or {}).items():
            if ln in out or not isinstance(r, dict) or not isinstance(r.get("code"), list):
                continue
            out[ln] = [f for f in r["code"] if isinstance(f, str)]
    return out


def warnings(scene, data=None, codes=None):
    """[(level a, level b, [files], text)]: levels that can be loaded together (particles_export.loaded_together),
    one of them this .blend's, whose DGOs both load a code file that isn't in GAME.CGO. codes: {level: code list}
    when already known (level_codes)."""
    from itertools import combinations
    from ..collections import _all_level_collections, _level_objects, level_name
    if codes is None:
        codes = level_codes(scene, data)
    cgo = game_cgo()
    sets = {ln: [f for f in fs if f not in cgo] for ln, fs in codes.items()}
    mine = {level_name(c) for c in _all_level_collections(scene)}
    pairs = []
    for a, b in combinations(sorted(sets), 2):
        if (a in mine or b in mine) and set(sets[a]) & set(sets[b]):
            pairs.append((a, b))
    if not pairs:
        return []                                  # (no shared file: the boundaries aren't read)
    from .particles_export import loaded_together
    level_objs = {level_name(c): _level_objects(scene, c) for c in _all_level_collections(scene)}
    together = loaded_together(scene, level_objs, data)
    out = []
    for a, b in pairs:
        if frozenset((a, b)) in together:
            files = [f for f in sets[a] if f in set(sets[b])]
            out.append((a, b, files, message(a, b, files)))
    return out


def level_warnings(scene, name, data=None, codes=None):
    """warnings() of one level (its pairs)."""
    return [w for w in warnings(scene, data, codes) if name in w[:2]]


_DRAW: dict = {}


def cached_warnings(scene):
    """warnings() for panel draws: kept until the scene is edited, the project file or game.gd changes (looked at
    once a second at most)."""
    import time
    from ..custom_actors import _SGEN
    now = time.monotonic()
    if _DRAW.get("scene") == scene.name and now - _DRAW.get("t", -10) < 1.0 and _DRAW.get("gen") == _SGEN[0]:
        return _DRAW["v"]
    try:
        from ..project_file import path
        pf = path()
        pm = pf.stat().st_mtime_ns if pf is not None and pf.exists() else None
    except Exception:
        pm = None
    try:
        gm = _game_gd_path().stat().st_mtime_ns
    except Exception:
        gm = None
    try:                                       # (Always Include ignore_gd: a text edit isn't a scene edit)
        from . import includes as _inc
        from ..collections import _all_level_collections
        ik = tuple(sorted(_inc.ignored_gd(c)) for c in _all_level_collections(scene))
    except Exception:
        ik = None
    key = (scene.name, _SGEN[0], pm, gm, ik)
    if _DRAW.get("key") != key:
        try:
            v = warnings(scene)
        except Exception as e:
            print(f"[OpenGOAL] shared code not checked: {e}")
            v = []
        _DRAW.update(key=key, v=v)
    _DRAW.update(scene=scene.name, t=now, gen=_SGEN[0])
    return _DRAW["v"]


# ── Developer Tools > Build Settings > Add-on shared code in GAME.CGO ─────────
#
# The add-on's shared edited files (goal_src/jak1/levels/level-tools/edited/lt-<stem>.gc: Actor Light, Light switch,
# Camera animation, the camera shot library lt-pov-play, the rotated part-spawner, files placed "shared") are each
# listed in the DGO of every level using them (export/edited.py). On: they are listed in GAME.CGO instead (game.gd,
# tagged GD_TAG; game.gp builds them already) and left out of every level's .gd: loaded once at boot, never freed.
# Only files whose dependencies are in GAME.CGO can be (the game.gp line's: process-drawable + the code of the actors
# they edit): an edited actor deriving from a type in a level's code stays in the levels (listed under the setting
# and in the warning). A Custom code folder file without an ";; edits:" line stays too (its dependencies aren't known).
# Project-wide (og-project.jsonc's user section, "shared_code_in_game"): a file can't be in GAME.CGO for one .blend's
# levels and in the DGOs of another's. On by default (unset = on: only "false" is written). sync() (every export,
# and when the setting changes) makes the install follow it: game.gd gets / loses the files, every custom level's .gd
# on disk loses them / gets them back (the levels whose record lists them in "code").

SETTING = "shared_code_in_game"
OPTION_LABEL = "Add-on shared code in GAME.CGO"
_SHARED_RE = re.compile(r'^\(goal-src "levels/level-tools/edited/(lt-[^"]+)\.gc"((?: "[^"]+")*)\) ; og-level-tools',
                        re.M)
_EN: dict = {}
_GP: dict = {}


def enabled():
    """The project's setting (cached by the project file's mtime). On by default: a project that never set it (no
    key: older projects too) has it on; the next export (sync) moves the files and fixes the levels' .gd on disk."""
    from .. import project_file as PF
    try:
        p = PF.path()
        key = (str(p), p.stat().st_mtime_ns if p is not None and p.exists() else None)
    except Exception:
        key = None
    if key is None or _EN.get("key") != key:
        try:
            v = bool((PF.load().get("user") or {}).get(SETTING, True))
        except Exception:
            v = True
        _EN.update(key=key, v=v)
    return _EN["v"]


def set_enabled(on):
    """Write the setting (project file, user section) and make the install follow it (sync)."""
    from .. import project_file as PF
    if PF.set_user({SETTING: (bool(on), True)}) is None:        # (on: the default, not written)
        raise RuntimeError("the project file (og-project.jsonc) couldn't be written: no data folder?")
    _EN.clear()
    return sync()


def registered():
    """{lt-<stem>: [game.gp dependencies]} of the add-on's shared edited files game.gp builds (cached by mtime)."""
    from .paths import _game_gp
    try:
        gp = _game_gp()
        key = (str(gp), gp.stat().st_mtime_ns)
    except Exception:
        return {}
    if _GP.get("key") != key:
        try:
            txt = gp.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return {}
        _GP.update(key=key, v={m.group(1): re.findall(r'"([^"]+)"', m.group(2)) for m in _SHARED_RE.finditer(txt)})
    return _GP["v"]


def _record(name):
    from . import edited as _ed
    stem = name[3:] if name.startswith("lt-") else name
    return next((r for r in _ed.files().values() if r["stem"] == stem), None)


def is_shared_edited(f):
    """An add-on shared edited file (lt-<stem>.o of export/edited.py; not lt-ca- / lt-part-)."""
    n = f[:-2] if f.endswith(".o") else f
    if not n.startswith("lt-") or n.startswith("lt-ca-"):
        return False
    return n in registered() or _record(n) is not None


def deps(name):
    """Dependencies of lt-<stem> (no .o): its game.gp line's, else from its file (process-drawable + the code of the
    actors it edits, as edited.ensure_shared registers it)."""
    reg = registered()
    if name in reg:
        return reg[name]
    r = _record(name)
    if r is None:
        return ["process-drawable"]
    from ..data import ETYPE_CODE
    from pathlib import Path
    etypes = r["edits"] or [r.get("file_stem", r["stem"])]
    return list(dict.fromkeys(["process-drawable"] + [Path(o).stem for e in etypes for o in ETYPE_CODE.get(e, [])]
                              + list(r.get("deps") or [])))


def movable(name):
    """(True, "") if lt-<stem> can be in GAME.CGO, else (False, why)."""
    r = _record(name)
    if r is not None and r["source"] != "addon" and not r["edits"]:
        return False, "a Custom code folder file without an ';; edits:' line: its dependencies aren't known"
    from ..data import GAME_GD_FILES
    cgo = GAME_GD_FILES | install_game_gd()
    bad = [f"{d}.o" for d in deps(name) if f"{d}.o" not in cgo]
    if bad:
        return False, f"it needs {', '.join(bad)}, level code"
    return True, ""


def plan():
    """([files to be in GAME.CGO], [(file, why) staying in the levels]) of the registered shared files."""
    ok, no = [], []
    for n in sorted(registered()):
        m, why = movable(n)
        if m:
            ok.append(f"{n}.o")
        else:
            no.append((f"{n}.o", why))
    return ok, no


def _all_gds():
    from .paths import _levels_dir
    d = _levels_dir()
    return sorted(d.glob("*/*.gd")) if d.is_dir() else []


def _needing(files):
    """{level: [files]} of the project's level records listing these files in "code"."""
    from .. import project_file as PF
    data = PF.load()
    out = {}
    for sec in list((data.get("blends") or {}).values()) + [data.get("user") or {}]:
        for ln, r in ((sec or {}).get("levels") or {}).items():
            code = r.get("code") if isinstance(r, dict) else None
            if isinstance(code, list):
                for f in code:
                    if f in files and f not in out.setdefault(ln, []):
                        out[ln].append(f)
    return out


IN_GAME_MARK = ";; og-shared-in-game "     # a level .gd line of a file GAME.CGO has (commented out by sync)


def _comment_out(line, files):
    """A level .gd line listing one of these files, commented out and marked (kept: sync restores it)."""
    s = line.lstrip()
    hit = [f for f in files if f'"{f}"' in line]
    if s.startswith(";") or not hit:
        return line
    end = "\n" if line.endswith("\n") else ""
    body = line.rstrip("\r\n")
    if re.fullmatch(r'\s*"[^"]+"\s*(;.*)?', body):
        return f"{IN_GAME_MARK}{body.strip()}{end}"
    # (several entries / a paren on the line: only the file's entry out, a marked line next to it: after a line opening
    # the list, before one closing it, so it comes back inside the list)
    for f in hit:
        body = body.replace(f'"{f}"', "")
    marks = "".join(f'{IN_GAME_MARK}"{f}"\n' for f in hit)
    if "(" in body:
        return body + "\n" + marks[:-1] + end
    return marks + body + end


def _restore(line, files):
    """A line commented out by _comment_out for one of these files: back as an entry."""
    s = line.lstrip()
    if not s.startswith(IN_GAME_MARK) or not any(f'"{f}"' in line for f in files):
        return line
    end = "\n" if line.endswith("\n") else ""
    return "  " + s[len(IN_GAME_MARK):].rstrip("\r\n").strip() + end


def sync():
    """Make the install follow the setting: game.gd lists exactly the movable registered shared files (on) / none
    (off); the levels' .gd on disk leave out what GAME.CGO has and get back what it no longer has (the levels whose
    record lists them). Returns {"in": [...], "out": [...]}: what changed. Only writes what changes."""
    from .fileio import rewrite, patch
    from .paths import log, _ldir
    gd = _game_gd_path()
    if not gd.exists():
        return {"in": [], "out": []}
    want = set(plan()[0]) if enabled() else set()
    have = set(moved())
    drop, add = sorted(have - want), sorted(want - have)
    if drop:
        rewrite(gd, lambda t: "".join(l for l in t.splitlines(True)
                                      if not (GD_TAG in l and any(f'"{f}"' in l for f in drop))),
                f"Patched {gd.name}: shared code back in the levels")
    if add:
        patch(gd, [f'  "{f}" {GD_TAG}' for f in add], " ))", "shared code")
    # the levels' .gd: nothing GAME.CGO has (want: their lines commented out, marked, so turning the setting off gives
    # them back even to a level without a "code" record); what it no longer has (drop) back in the ones needing it
    if want:
        for p in _all_gds():
            rewrite(p, lambda t: "".join(_comment_out(l, want) for l in t.splitlines(True)),
                    f"Patched {p.name}: shared code in GAME.CGO")
    if drop:
        for p in _all_gds():
            rewrite(p, lambda t: "".join(_restore(l, drop) for l in t.splitlines(True)),
                    f"Patched {p.name}: shared code back in the level")
        for ln, fs in _needing(set(drop)).items():
            d = _ldir(ln)
            for p in (sorted(d.glob("*.gd")) if d.is_dir() else []):
                def fn(t, fs=fs):
                    miss = [f for f in fs if f'"{f}"' not in t]
                    lines = t.splitlines(True)
                    at = next((i + 1 for i, l in enumerate(lines) if l.strip() == "("), None)
                    if not miss or at is None:
                        return t
                    lines[at:at] = [f'  "{f}"\n' for f in miss]      # (first: their dependencies are GAME.CGO's)
                    return "".join(lines)
                rewrite(p, fn, f"Patched {p.name}: shared code back in the level")
    if add or drop:
        log(f"[shared code] GAME.CGO: +{', '.join(add) or '-'} / -{', '.join(drop) or '-'}")
    _DRAW.clear()
    return {"in": add, "out": drop}


def draw_setting(layout, scene):
    """Developer Tools > Build Settings: the setting, which files are in GAME.CGO / stay in the levels."""
    layout.prop(scene.og_props, "og_shared_code_game")
    if not enabled():
        return
    ok, no = plan()
    c = layout.column(align=True); c.scale_y = 0.75
    c.label(text="Project-wide (og-project.jsonc): every .blend of the install", icon="INFO")
    if ok:
        c.label(text="In GAME.CGO: " + ", ".join(f[:-2] for f in ok), icon="CHECKMARK")
    for f, why in no:
        r = c.row(); r.alert = True
        r.label(text=f"{f[:-2]} stays in the levels: {why}", icon="ERROR")
