"""Code files (.o) two levels that can be loaded together both load.

A code .o in a level's DGO is linked into that level's heap: its types / functions are defined again there. When a
second level's DGO loads the same .o, the definitions are replaced by the second level's copy; when that level
unloads while the first stays loaded, the first level's actors call freed code and the game can crash (e.g. rip 0 in
add-bsp-drawable). Files in GAME.CGO are loaded once at boot and never freed: never a problem.

A level's code list (code_objects / actors_code): its actors' code (the database's "code" + variant code, the
battlecontroller's lurkers, the add-on's shared edited files lt-<stem>.o and lt-pov-play.o), Always Include .o files,
the custom actors' own files (lt-ca-<name>.o) and the game particle files they need. Left out: the level's own files
(<level>-obs / -part / -nav), this .blend's part files lt-part-<file>.o (their own warning, particles_export) and the
game's GAME.CGO files (Defaults > game_gd_files). Recorded in og-project.jsonc's level record ("code"), so other
.blends see it; this .blend's levels are read live.

GAME.CGO (game_cgo): the database's game_gd_files and what the install's dgos/game.gd lists (the add-on's always
loaded files, a mod's own). game.gp builds files that are in no DGO, and level files: being built by game.gp is not
being in GAME.CGO.
"""
from __future__ import annotations

import re

_GD = {"key": None, "v": frozenset()}
_O_RE = re.compile(r'"([^"\s]+\.[a-z]+)"')


def _game_gd_path():
    from .paths import _goal_src
    return _goal_src() / "dgos" / "game.gd"


def install_game_gd():
    """The files the install's dgos/game.gd lists (cached by its mtime)."""
    try:
        p = _game_gd_path()
        key = (str(p), p.stat().st_mtime_ns)
    except Exception:
        return frozenset()
    if _GD["key"] != key:
        try:
            txt = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return frozenset()
        _GD.update(key=key, v=frozenset(_O_RE.findall(txt)))
    return _GD["v"]


def game_cgo():
    """Every file in GAME.CGO: the database's game_gd_files and the install's game.gd."""
    from ..data import GAME_GD_FILES
    return GAME_GD_FILES | install_game_gd()


# ── a level's code list ─────────────────────────────────────────────────────────

def _skip(f):
    from ..data import GAME_GD_FILES
    return not f or not f.endswith(".o") or f in GAME_GD_FILES or f.startswith("lt-part-")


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
        if _pov.library_needed([o]):
            out.append("lt-pov-play.o")
        if _ed.place(scene, r) == "shared":
            out.append(f"lt-{r['stem']}.o")
    return out


def _includes_code(col):
    """Always Include .o files of a level (its include text)."""
    import bpy
    if col is None or not col.get("og_include_enabled", False):
        return []
    t = bpy.data.texts.get(str(col.get("og_include_text", "") or ""))
    if t is None:
        return []
    from . import includes as _inc
    return [f for f in _inc.parse(t.as_string())[0]["gd"] if f.endswith(".o")]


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
    return out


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
    return out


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
    key = (scene.name, _SGEN[0], pm, gm)
    if _DRAW.get("key") != key:
        try:
            v = warnings(scene)
        except Exception as e:
            print(f"[OpenGOAL] shared code not checked: {e}")
            v = []
        _DRAW.update(key=key, v=v)
    _DRAW.update(scene=scene.name, t=now, gen=_SGEN[0])
    return _DRAW["v"]
