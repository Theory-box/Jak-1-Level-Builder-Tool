"""This .blend's particles (OpenGOAL Particles tab) -> GOAL, at each level export.

Where each group's code goes (its part file's Loaded setting):
- "With its levels" (LEVEL): goal_src/jak1/levels/level-tools/lt-part-<file>.gc, built by game.gp and listed in the
  .gd (before <level>-obs.o) of every level of the .blend using one of its groups. Written only while a level uses
  it; the levels share it (same ids).
- "Always loaded" (ALWAYS): the same file in GAME.CGO (game.gp + dgos/game.gd, like the moods).
- no part file: copied into the level part file (below) of each level using it, with ids from the level's own range
  (edited.particle_layout: one allocation with the edited actors' particles), named <level nick>-<group> (each level
  its own: level_group_name).

The level part file goal_src/jak1/levels/<level>/<level>-part.gc (write_level_part): the level's own particles, out of
its -obs.gc (kept readable): this .blend's groups in no part file and the copies of the game's groups. Built by
game.gp (the level's block, like its -obs.gc / -nav.gc) and listed in its .gd before <level>-obs.o; written only when
the level has some, removed otherwise.
Each part file has its own id block (og-project.jsonc: this .blend's "part_files": {name: {"loading", "parts":
[start, n], "groups": [start, n]}}), kept while free and big enough; the levels' ranges, the other .blends' blocks and
the ids set by hand avoid each other. The table sizes are the project's (Level > Project Settings).

Code refers to a .blend group by name: (the-as sparticle-launch-group (lookup-part-group-by-name "<name>")) (the
part-spawner's art-name is the name too); defpartgroup defines no group-x constant. So a .blend group can't be named
like a game group or another .blend's group, and part file names are the project's (the export stops).

Commands (func / birth-func) whose code isn't always loaded are copied into the written file under their own name
(<file>-<command>: a second definition of the game's name would be freed with the level that loaded last); the game
particles their code launches ((-> *part-id-table* N)) are this .blend's particle named N (renumbered), else the export
stops. Commands using other code that isn't loaded can't be copied (command_info).

The game's groups a level uses (Developer Tools > Game particles: Copy, the default): copies in the level part file
instead of the game's -part.o files (GameCopies, below).

Auto bounds: the group simulated 600 frames (particles_preview, seeded), a sphere around every particle position +
size; cached on the group until it changes.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from .paths import _goal_src, _game_gp, _ldir, log, part_stem, _game_object
from .fileio import write_if_changed, rewrite, patch

LT_DIR = "levels/level-tools"
_TAG = "; og-level-tools"
DEP = "process-drawable"
BOUNDS_FRAMES = 600
WRITTEN_KEY = "og_part_files_written"   # (scene) the part files the last export wrote: a .blend without a project name
#                                         has no section listing them, its stale ones are removed by this list
_PART_REF = re.compile(r"\(->\s+\*part-id-table\*\s+(\d+)\)")

# commands the game's particles use whose code can't be copied (compile-tested with the vanilla groups using them;
# see command_info for the ones found by reading their code)
BROKEN: dict = {}


def stem(fname):
    """The written file's name (no .gc) of a part file."""
    return f"lt-part-{fname}"


# part file names whose lt-part-<name> is one of the add-on's own files: lt-part-rotate.gc (level_tools, GAME.CGO), the
# edited part-spawner lt-part-spawner-rot (export/edited.py)
RESERVED_FILES = ("rotate", "spawner-rot")


def reserved_file(fname):
    """A part file name whose written file would be one of the add-on's own (never written / removed)."""
    if not fname:
        return False
    if fname in RESERVED_FILES:
        return True
    s = stem(fname)
    try:
        from .level_tools import FILES
        if s in FILES:
            return True
    except Exception:
        pass
    try:
        from .edited import files
        return any(f"lt-{r['stem']}" == s for r in files().values())
    except Exception:
        return False


def group_expr(name):
    """GOAL for a .blend group (by name: its id is only given at export)."""
    return f'(the-as sparticle-launch-group (lookup-part-group-by-name "{name}"))'


# ── what the levels use ────────────────────────────────────────────────────────

def _blend_value(o, key, default=""):
    try:
        from .. import db
        return db.prop_getter(o)(key, default)
    except Exception:
        return o.get(key, default)


def level_uses(scene, objs):
    """([.blend group names the level's actors launch], [problems]): part-spawners on "This .blend's particles" and
    the placed custom actors' idle / dying particles."""
    from ..collections import actor_etype
    from ..particles import BLEND_GROUP_KEY
    groups = scene.og_part_groups
    out, probs = [], []

    def add(n):
        if n not in out:
            out.append(n)
    for o in objs:
        if actor_etype(o) != "part-spawner" or _blend_value(o, "og_part_file") != "blend":
            continue
        n = str(_blend_value(o, BLEND_GROUP_KEY) or "")
        if n in groups:
            add(n)
        elif not n or n == "NONE":
            probs.append(f"{o.name}: This .blend's particles, but no group picked")
        else:
            probs.append(f"{o.name}: no part group '{n}' in this .blend")
    try:
        from .actors_export import level_models
        from .. import custom_actors as CA
        for n in level_models(scene, objs):
            a = CA.actor_by_name(scene, n)
            if a is None:
                continue
            for g in CA.part_groups(a, objs):   # (idle / dying, button pressing / pressed, electric waters' sparks)
                if g in groups:
                    add(g)
    except Exception as e:
        log(f"[particles] custom actors' particles not read: {e}")
    return out, probs


def level_files(scene, objs):
    """The "with its levels" part files the level's groups are in (sorted)."""
    names, _p = level_uses(scene, objs)
    fl = scene.og_part_files
    out = set()
    for n in names:
        g = scene.og_part_groups[n]
        if g.file and g.file in fl and fl[g.file].loading == "LEVEL":
            out.add(g.file)
    return sorted(out)


def gd_objects(scene, objs=None, name=None):
    """The .gd lines' objects for the level's part files (before <level>-obs.o): this .blend's "with its levels"
    files, then the level part file <name>-part.o when it is written (write_level_part)."""
    out = []
    if len(getattr(scene, "og_part_groups", ())):
        if objs is None:
            from ..collections import _level_objects
            objs = _level_objects(scene)
        out = [f"{stem(f)}.o" for f in level_files(scene, objs)]
    if name and level_part_written(name):
        out.append(f"{part_stem(name)}.o")
    return out


# ── levels loaded together (a "with its levels" file shared by two of them) ────
#
# A "with its levels" file is in the .gd of each level using it: each level's heap defines its groups again. When one
# level unloads, the engine unlinks the groups defined in its heap: the other level's spawners may point at freed
# memory. Only a warning (two such levels may never be loaded at the same time): give each its own file, or set the
# file to Always loaded.

def level_neighbours(name, boundaries=(), spawns=()):
    """(names, pairs) of a level: the levels its load boundaries (load / display / force-vis) and continue points name
    (its own name left out), and the pairs of other levels one of them names together (both loaded then). boundaries:
    collect_load_boundaries' dicts, spawns: collect_spawns' (only their level keys are read)."""
    def lv(v):
        v = str(v or "").strip()
        return name if v == "self" else ("" if v in ("", "none", "#f", "custom") else v)
    sets = []
    for b in boundaries:
        for d in ("fwd", "bwd"):
            cmd = b.get(f"{d}_cmd")
            if cmd == "load":
                sets.append({lv(b.get(f"{d}_lev0")), lv(b.get(f"{d}_lev1"))})
            elif cmd in ("display", "force-vis"):
                sets.append({lv(b.get(f"{d}_lev0"))})
    for s in spawns:
        sets.append({lv(s.get("cp_lev0")), lv(s.get("cp_lev1"))})
    names, pairs = set(), set()
    for s in sets:
        o = sorted(s - {name, ""})
        names.update(o)
        if len(o) == 2:
            pairs.add(tuple(o))
    return sorted(names), [list(p) for p in sorted(pairs)]


def _links(objs):
    """(boundaries, spawns) of a level's objects with only the level keys (light: for checks, any level of the .blend;
    collect_load_boundaries / collect_spawns read the active level's and much more)."""
    from .scene import _cp_level_value
    bs, sp = [], []
    for o in objs:
        if o.type == "MESH" and o.name.startswith("LOADBND_"):
            b = {}
            for d in ("fwd", "bwd"):
                b[f"{d}_cmd"] = str(getattr(o, f"og_lb_{d}_cmd", "none") or "none")
                for i in (0, 1):
                    b[f"{d}_lev{i}"] = _cp_level_value(o, f"og_lb_{d}_lev{i}", f"og_lb_{d}_lev{i}_custom")
            bs.append(b)
        elif o.type == "EMPTY" and o.name.startswith("CHECKPOINT_") and not o.name.endswith("_CAM"):
            sp.append({"cp_lev0": _cp_level_value(o, "og_cp_lev0", "og_cp_lev0_custom"),
                       "cp_lev1": _cp_level_value(o, "og_cp_lev1", "og_cp_lev1_custom")})
    return bs, sp


def loaded_together(scene, level_objs, data=None):
    """{frozenset((a, b))} of the levels that can be loaded at the same time: one's boundary / continue point names the
    other, or one names both. This .blend's levels from the scene (level_objs: {name: objects}: newer than their
    records), the other .blends' (and the user section's) from their og-project.jsonc records ("neighbours",
    "load_pairs")."""
    out = set()
    for ln, objs in level_objs.items():
        names, pairs = level_neighbours(ln, *_links(objs))
        out.update(frozenset((ln, n)) for n in names)
        out.update(frozenset(p) for p in pairs)
    try:
        from ..project_file import others
        oth = others(scene, data)
    except Exception:
        oth = {}
    for sec in oth.values():
        for ln, r in (sec.get("levels") or {}).items():
            if ln in level_objs or not isinstance(r, dict):
                continue
            out.update(frozenset((ln, n)) for n in (r.get("neighbours") or []) if isinstance(n, str) and n != ln)
            out.update(frozenset(p) for p in (r.get("load_pairs") or [])
                       if isinstance(p, list) and len(p) == 2 and p[0] != p[1])
    return out


def _ignored_gd(scene, ln):
    """What level ln (of this .blend) leaves out of its .gd: Always Include ignore_gd."""
    from ..collections import _all_level_collections, level_name
    from .includes import ignored_gd
    col = next((c for c in _all_level_collections(scene) if level_name(c) == ln), None)
    return ignored_gd(col) if col is not None else frozenset()


def shared_message(fname, a, b):
    return (f"Part file '{fname}' is used by levels {a} and {b}, which can be loaded together: when one unloads, the "
            f"other's particles break. Give each level its own part file (recommended), or set the file to Always "
            f"loaded.")


def shared_file_warnings(scene, data=None, uses=None):
    """[(file, level a, level b, text)]: "with its levels" part files used by two levels of the .blend that can be
    loaded together (loaded_together). uses: {level: its "with its levels" files} when already known (the export)."""
    from itertools import combinations
    if not len(getattr(scene, "og_part_files", ())) or not len(getattr(scene, "og_part_groups", ())):
        return []
    from ..collections import _all_level_collections, _level_objects, level_name
    level_objs = {level_name(c): _level_objects(scene, c) for c in _all_level_collections(scene)}
    if uses is None:
        uses = {ln: level_files(scene, objs) for ln, objs in level_objs.items()}
    by_file = {}
    for ln, fs in uses.items():
        ig = _ignored_gd(scene, ln)
        for f in fs:
            if f"{stem(f)}.o" in ig:
                continue                           # (Always Include ignore_gd: not in the level's .gd)
            by_file.setdefault(f, []).append(ln)
    if not any(len(v) > 1 for v in by_file.values()):
        return []                                  # (no shared file: the boundaries aren't read)
    together = loaded_together(scene, level_objs, data)
    return [(f, a, b, shared_message(f, a, b)) for f, lvs in sorted(by_file.items())
            for a, b in combinations(sorted(lvs), 2) if frozenset((a, b)) in together]


# ── the level part file (levels/<level>/<level>-part.gc) ──────────────────────

def level_part_path(name, col=None):
    """goal_src/jak1/levels/<name>/<stem>.gc: <name>-part, or the level's Part File Name (Level > Settings > Others)."""
    return _goal_src() / "levels" / name / f"{part_stem(name, col)}.gc"


def level_part_written(name, col=None):
    """The level part file is there and the add-on wrote it (the .gd / game.gp list it then)."""
    from .paths import file_not_ours, PART_MARK
    p = level_part_path(name, col)
    return p.exists() and not file_not_ours(p, PART_MARK)


def level_part_lines(lay):
    """GOAL of a level's own particles (edited.particle_layout): its groups in no part file, its copies of the
    game's groups; [] when it has none."""
    nu, gc = lay["nu"], lay["gc"]
    p, g = lay["p0"] + lay["after_edited"][0], lay["g0"] + lay["after_edited"][1]
    out = []
    if nu is not None:
        body = nu.lines(p, g)
        if nu.errors:
            raise RuntimeError(f"Particles: {nu.label}: " + "; ".join(nu.errors[:4]))
        for t in nu.notes:
            log(f"[particles] {nu.label}: {t}")
        out += ["", ";; --- this .blend's particle groups in no part file (OpenGOAL Particles tab; named <level nick>-"
                    "<group>: each level its own) ---"] + body
        p += nu.need[0]
        g += nu.need[1]
    if gc is not None:
        out += ["", ";; --- the game's particle groups this level uses, copied (Developer Tools > Build Settings > "
                    "Game particles: no -part.o for them; named <level>-<group>) ---"] + gc.lines(p, g)
    return out


def write_level_part(name, scene):
    """Write the level part file (only when changed; removed when the level has no own particles). Before the
    level's .gd (it lists <name>-part.o when the file exists) and game.gp. Raises RuntimeError (a problem)."""
    from ..export_filter import allowed
    if not allowed("obs", scene):
        return None
    from ..collections import _level_objects
    from .edited import particle_layout
    from ..collections import _active_level_col
    from .paths import file_not_ours, obs_stem, PART_MARK
    col = _active_level_col(scene)
    p = level_part_path(name, col)
    body = level_part_lines(particle_layout(scene, _level_objects(scene)))
    if not body:
        if p.exists():
            if file_not_ours(p, PART_MARK):          # (someone's own file: never deleted)
                log(f"Kept {p} (not written by the addon; the level has no particles of its own)")
            else:
                p.unlink()
                log(f"Removed {p} (no particles of its own)")
        return None
    if _game_object(p.stem):
        raise RuntimeError(f"Particles: level '{name}': its part file {p.name} would be named like the game's: "
                           f"Level > Settings > Others: Part File Name, or rename the level (or Developer Tools > "
                           f"Build Settings > Game particles: \"Include the game's -part files\", when it has no "
                           f"groups in no part file)")
    if file_not_ours(p, PART_MARK):
        log(f"  [write_level_part] WARNING: {p.name} wasn't written by the addon; overwritten "
            f"(Level > Settings > Others: Part File Name keeps it)")
    text = "\n".join([";;-*-Lisp-*-", "(in-package goal)",
                      f";; {p.name} -- the particles of level {name}, written by OpenGOAL Level Tools (loaded "
                      f"with the level, before {obs_stem(name, col)}.o).",
                      ";; Groups are found by name: (lookup-part-group-by-name \"<name>\")."] + body) + "\n"
    p.parent.mkdir(parents=True, exist_ok=True)
    write_if_changed(p, text, skipped=f"Skipped {p} (unchanged)")
    return p


# ── names ──────────────────────────────────────────────────────────────────────

_OTHERS: dict = {}


def _others(sc, fresh=False):
    """({group: .blend}, {part file: .blend}) of the other .blends (read at most every 2 s: panel draws)."""
    import time
    hit = _OTHERS.get("v")
    if fresh or hit is None or time.monotonic() - hit[0] > 2.0:
        try:
            from ..project_file import other_part_names
            v = other_part_names(sc)
        except Exception:
            v = ({}, {})
        hit = _OTHERS["v"] = (time.monotonic(), v)
    return hit[1]


def name_problems(sc, g, lib=None, others=None, name=None):
    """[text] why a group's name can't be exported: a game group's, or another .blend's group's, or only digits (a
    number in GOAL). name: the name it is written under (a group in no part file: the level's, level_group_name)."""
    n = name or g.name
    out = []
    if n.isdigit():
        out.append(f"name '{n}' is only digits: GOAL reads it as a number (rename it)")
    if lib is not None and n in lib.groups:
        out.append(f"name '{n}' is a game group's: rename it (code finds groups by name)")
    og = (others or _others(sc))[0]
    if n in og:
        out.append(f"name '{n}' is also a group of '{og[n]}' (another .blend of the project)")
    return out


def file_problems(sc, f, others=None):
    if reserved_file(f.name):
        return [f"part file '{f.name}': its file {stem(f.name)}.gc would be one of the add-on's own files: rename it"]
    of = (others or _others(sc))[1]
    return [f"part file '{f.name}' is also one of '{of[f.name]}' (another .blend of the project): rename it"] \
        if f.name in of else []


# ── groups in no part file: a name per level ──────────────────────────────────
#
# A group in no part file is written into the level part file of each level using it. Two of those levels loaded
# together both defined it under one name: (lookup-part-group-by-name) found the first one, and once that level
# unloaded its spawners / actors used freed memory. So each level writes it as <level nick>-<group> (the 3-letter vis
# nickname, unique in the project) and its references follow (part-spawner art-name: actors._blend_names; custom
# actor code in the level's -obs: actors_export._NONE; electric waters' own sparks lump: water_gc.el_part_name).
# A group the code of a custom actor with shared code uses (Code: Own file / Always loaded, or its own code text) keeps
# its plain name (that code is the same for every level): a warning, put it in a part file.

def level_nick(col):
    """A level's vis nickname (the prefix of its no-file groups' names)."""
    if col is None:
        return ""
    try:
        from ..collections import _resolve_vis_nick
        return _resolve_vis_nick(col) or ""
    except Exception:
        return ""


def pinned_groups(scene):
    """{group: [custom actor names]}: this .blend's groups that custom actors' shared code names (Code: Own file /
    Always loaded, or their own code text): written under their plain name."""
    groups = getattr(scene, "og_part_groups", None)
    out = {}
    if not groups or not len(groups):
        return out
    try:
        from .. import custom_actors as CA
    except Exception:
        return out
    for a in getattr(scene, "og_custom_actors", ()):
        if a.template not in CA.CODED or (a.code_place not in ("OWN", "ALWAYS") and a.code_text is None):
            continue
        for g in CA.part_groups(a):
            if g in groups and CA.clean(a.name) not in out.get(g, ()):
                out.setdefault(g, []).append(CA.clean(a.name))
    return out


def no_file_group(scene, g):
    """g is a group of this .blend in no (existing) part file."""
    groups = getattr(scene, "og_part_groups", None)
    grp = groups.get(g) if groups is not None and g else None
    return grp is not None and not (grp.file and grp.file in scene.og_part_files)


def level_group_name(scene, g, col=None, pinned=None):
    """The name group g is written / looked up under in a level (col: its collection, None: the active one): a
    group in no part file: <nick>-<group> (unless pinned_groups keeps it plain); anything else: g."""
    if not no_file_group(scene, g):
        return g
    if g in (pinned if pinned is not None else pinned_groups(scene)):
        return g
    if col is None:
        from ..collections import _active_level_col
        col = _active_level_col(scene)
    nick = level_nick(col)
    return f"{nick}-{g}" if nick else g


def none_names(scene, col, groups, pinned=None):
    """{group name: written name} of a level's groups in no part file."""
    pinned = pinned_groups(scene) if pinned is None else pinned
    return {g.name: level_group_name(scene, g.name, col, pinned) for g in groups}


def level_none_map(scene, col=None):
    """{group: written name} of every group of this .blend in no part file whose name a level changes (the
    references follow it)."""
    groups = getattr(scene, "og_part_groups", None)
    if not groups or not len(groups):
        return {}
    pinned = pinned_groups(scene)
    if col is None:
        from ..collections import _active_level_col
        col = _active_level_col(scene)
    out = {}
    for g in groups:
        n = level_group_name(scene, g.name, col, pinned)
        if n != g.name:
            out[g.name] = n
    return out


# ── commands ───────────────────────────────────────────────────────────────────

_CMD: dict = {}


def _always(lib, rel):
    return bool(rel) and (lib.always(rel) or rel.startswith(("kernel/", "engine/")))


def command_info(lib, name):
    """{"state": "always" / "copy" / "missing" / "broken", "text": its defun (copy), "ids": game particles it
    launches, "why": why it can't be copied} (cached on the library: a library read again starts empty)."""
    try:
        cache = lib.__dict__.setdefault("cmd_cache", {})
    except AttributeError:
        cache = _CMD.setdefault(id(lib), {})
    hit = cache.get(name)
    if hit is not None:
        return hit
    f = lib.funcs.get(name) or {}
    rel = f.get("file") or next((r for k, r in lib.defs.get(name, []) if k in ("defun", "defbehavior")), None)
    if f.get("addon"):                            # (the add-on's: lt-part-rotate.gc in GAME.CGO, never copied)
        hit = {"state": "always", "file": rel}
    elif not rel:
        hit = {"state": "missing", "why": "its code isn't in the game's source"}
    elif _always(lib, rel):
        hit = {"state": "always", "file": rel}
    else:
        text = lib.form_text(name, rel)
        hit = {"state": "copy", "file": rel, "text": text, "ids": sorted({int(x) for x in _PART_REF.findall(text)})}
        if not text:
            hit = {"state": "missing", "why": f"its code wasn't read from {rel}"}
        elif name in BROKEN:
            hit.update(state="broken", why=BROKEN[name])
        else:
            body = re.sub(r";[^\n]*", "", text)
            body = re.sub(r'"(?:\\.|[^"\\])*"', "", body)
            for tok in sorted(set(re.findall(r"[^\s()'`,\"]+", body)) - {name}):
                defs = [r for k, r in lib.defs.get(tok, []) if k != "defpartgroup"]
                if defs and not any(_always(lib, r) for r in defs):
                    hit.update(state="broken", why=f"its code uses {tok} ({defs[0]}), which isn't loaded with it")
                    break
    cache[name] = hit
    return hit


def _names_group(lib, info):
    """A copied command's code names a particle group (a group table / get-part-group, or a game group's name)."""
    body = re.sub(r";[^\n]*", "", info.get("text") or "")
    return bool(_GROUP_REF.search(body)) or any(t in lib.groups for t in re.findall(r"[^\s()'`,\"]+", body))


def _symbols(p):
    return [s.symbol for s in p.specs if s.mode == "SYMBOL" and s.symbol]


# ── auto bounds ────────────────────────────────────────────────────────────────

def rotating_groups(sc):
    """This .blend's groups launched turned by their actor's rotation: a part-spawner's / custom actor's Follow actor
    rotation, or a particle of the group using the add-on's rotate birth-funcs (lt-birth-rotate-to-actor / -joint)."""
    from ..particles import BLEND_GROUP_KEY, group_chain
    groups = getattr(sc, "og_part_groups", None)
    out = set()
    if not groups or not len(groups):
        return out
    for o in sc.objects:
        n = o.get(BLEND_GROUP_KEY) if o.name.startswith("ACTOR_") else None
        if n and str(n) in groups and _blend_value(o, "og_part_follow_rot", False):
            out.add(str(n))
    try:
        from .. import custom_actors as CA
        for a in getattr(sc, "og_custom_actors", ()):
            if getattr(a, "part_follow_rot", False):
                g = getattr(a, CA.life_props(a)[0], "")
                if g in groups:
                    out.add(g)
    except Exception:
        pass
    try:
        from .level_tools import ADDON_COMMANDS
    except Exception:
        ADDON_COMMANDS = {}
    for g in groups:
        if g.name in out:
            continue
        for n in group_chain(sc, g):
            p = sc.og_particles.get(n)
            if p is not None and any(s in ADDON_COMMANDS for s in _symbols(p)):
                out.add(g.name)
                break
    return out


def auto_bounds(sc, g, lib=None, rotates=False):
    """(x, y, z, r) meters: a sphere around the group's particles (positions + sizes) over 600 frames of the
    simulation (seed 1, at the origin); radius 0 (never culled) when it launches nothing. rotates (the group turns
    with its actor: rotating_groups): the sphere at the origin holding that one in any rotation (0, 0, 0, |c| + r).
    Cached on the group."""
    from .. import particles_preview as PV
    import numpy as np
    rec = PV.record_from_scene(sc, g, lib)
    # (rotates: its own key; a group that doesn't keeps the key it had)
    key = hashlib.md5(repr((rec["items"], rec["parts"], rec["flags"]) + (("rotates",) if rotates else ()))
                      .encode()).hexdigest()
    old = g.get("og_auto_bounds", "")
    if isinstance(old, str) and old.startswith(key + " "):
        try:
            return tuple(float(x) for x in old.split()[1:5])
        except ValueError:
            pass
    sim = PV.Sim(rec, seed=1)
    lo = np.full(3, np.inf)
    hi = np.full(3, -np.inf)
    for _f in range(BOUNDS_FRAMES):
        sim.step()
        S = sim.S
        if not S.shape[1]:
            continue
        aux = (S[PV.FLAGS].astype(np.int64) & PV.AUX) != 0
        size = np.where(aux, np.abs(S[PV.R]), np.maximum(np.abs(S[PV.SX]), np.abs(S[PV.SY])) * 0.7072)
        pos = S[PV.X:PV.Z + 1]
        lo = np.minimum(lo, (pos - size).min(axis=1))
        hi = np.maximum(hi, (pos + size).max(axis=1))
    if not np.isfinite(lo).all():
        out = (0.0, 0.0, 0.0, 0.0)
    else:
        c = (lo + hi) / 2.0
        r = float(np.linalg.norm(hi - lo) / 2.0)
        if rotates:
            out = (0.0, 0.0, 0.0, round((float(np.linalg.norm(c)) + r) / 4096.0 + 0.0005, 3))
        else:
            out = tuple(round(float(v) / 4096.0, 3) for v in c) + (round(r / 4096.0 + 0.0005, 3),)
    g["og_auto_bounds"] = key + " " + " ".join(repr(v) for v in out)
    return out


# ── one written place (a part file, or a level's groups in no file) ─────────────

class Unit:
    """Groups written together: their particles (each once, chain order), the commands to copy, the ids it needs."""

    def __init__(self, sc, lib, groups, label, prefix, names=None):
        from .. import particles as P
        self.sc, self.lib, self.label, self.prefix = sc, lib, label, prefix
        self.groups = list(groups)
        self.names = dict(names or {})                # group -> the name it is written under (no-file: the level's)
        self.errors, self.notes = [], []
        names = []
        todo = []
        for g in self.groups:
            todo += P.group_chain(sc, g)
        self.cmds = {}                                # command -> info (copied ones)
        k = 0
        while k < len(todo):
            n = todo[k]
            k += 1
            if n in names or n not in sc.og_particles:
                continue
            names.append(n)
            p = sc.og_particles[n]
            todo += P.launchers_of(p)
            for c in _symbols(p):
                info = command_info(lib, c)
                if info["state"] in ("missing", "broken"):
                    self.errors.append(f"particle {n}: command {c}: {info['why']}")
                elif info["state"] == "copy" and c not in self.cmds:
                    if _names_group(lib, info):
                        # (like GameCopies: its copy would launch a game group that isn't loaded with it / by id)
                        self.errors.append(f"particle {n}: command {c} names a particle group in its code: it can't "
                                           f"be copied (use another command)")
                        continue
                    self.cmds[c] = info
                    for pid in info["ids"]:
                        if str(pid) in sc.og_particles:
                            todo.append(str(pid))
                        elif not self._game_loaded(pid):
                            self.errors.append(f"command {c} launches the game's particle {pid}, which isn't loaded "
                                               f"with this code: add it to the .blend (Particles > Import, or Group "
                                               f"From Game copies it)")
        self.parts = [sc.og_particles[n] for n in names]
        self.need = (sum(1 for p in self.parts if not p.id), sum(1 for g in self.groups if not g.id))

    def _game_loaded(self, pid):
        rec = self.lib.parts.get(pid)
        return rec is not None and _always(self.lib, rec.get("file"))

    def cmd_name(self, c):
        return f"{self.prefix}-{c}"

    def lines(self, p0, g0):
        """GOAL lines (ids: set ones kept, the automatic ones from p0 / g0). Problems -> self.errors / notes."""
        from .. import particles as P
        ids = P.auto_ids(self.parts, p0, p0 + self.need[0] - 1)
        gids = P.auto_ids(self.groups, g0, g0 + self.need[1] - 1)
        out = []
        for c, info in self.cmds.items():
            text = re.sub(r"^(\((?:defun|defbehavior)\s+)" + re.escape(c) + r"(?=[\s(])", r"\g<1>" + self.cmd_name(c),
                          info["text"], count=1)
            text = _PART_REF.sub(lambda m: f"(-> *part-id-table* {ids.get(m.group(1), m.group(1))})", text)
            out += ["", f";; command {c} (the game's, from {info['file']}: not always loaded)"] + text.split("\n")
        probs = []
        for p in self.parts:
            t = P.particle_to_goal(p, ids[p.name], ids, probs)
            for c in self.cmds:
                t = re.sub(r"'" + re.escape(c) + r"(?=[\s)])", "'" + self.cmd_name(c), t)
            out += [""] + t.split("\n")
        rot = None
        for g in self.groups:
            ab = None
            if g.bounds_mode == "AUTO":
                if rot is None:
                    rot = rotating_groups(self.sc)
                ab = auto_bounds(self.sc, g, self.lib, g.name in rot)
            out += [""] + P.group_to_goal(g, gids[g.name], ids, probs, ab, name=self.names.get(g.name)).split("\n")
        for t in probs:
            m = re.search(r"written as the game's launcher (\d+)", t)
            if m and not self._game_loaded(int(m.group(1))):
                self.errors.append(t.replace(f"written as the game's launcher {m.group(1)}",
                                             f"the game's launcher {m.group(1)} isn't loaded with it"))
            else:
                self.notes.append(t)
        return out


def _header(fname, loading):
    where = ("always loaded (GAME.CGO)" if loading == "ALWAYS"
             else "loaded with the levels using its groups (their .gd)")
    return [";;-*-Lisp-*-", "(in-package goal)",
            f";; {stem(fname)}.gc -- written by OpenGOAL Level Tools from the .blend's part file {fname} "
            f"(OpenGOAL Particles tab), {where}.",
            ";; Groups are found by name: (lookup-part-group-by-name \"<name>\")."]


# ── the export ─────────────────────────────────────────────────────────────────

def _strip_gds(names, keep=None):
    """Remove these objects (lt-part-x.o) from every custom level's .gd (keep: {gd path: names kept})."""
    from .paths import _levels_dir
    d = _levels_dir()
    if not d.is_dir() or not names:
        return
    for gd in d.glob("*/*.gd"):
        k = (keep or {}).get(gd, ())
        drop = [n for n in names if n not in k]
        if drop:
            rewrite(gd, lambda t: "".join(l for l in t.splitlines(True)
                                          if not any(f'"{n}"' in l for n in drop)), f"Patched {gd.name}: particles")


def _sync_gd(gd, lname, want, mine):
    """A level's .gd lists exactly its part files (want) among this .blend's (mine), before <level>-obs.o."""
    from .paths import obs_stem
    obs_o = f'"{obs_stem(lname)}.o"'

    def fn(t):
        lines = [l for l in t.splitlines(True) if not any(f'"{n}"' in l and n not in want for n in mine)]
        have = "".join(lines)
        miss = [n for n in want if f'"{n}"' not in have]
        if miss:
            at = next((i for i, l in enumerate(lines) if obs_o in l), None)
            if at is None:
                return "".join(lines)
            lines[at:at] = [f'  "{n}"\n' for n in miss]
        return "".join(lines)
    rewrite(gd, fn, f"Patched {gd.name}: particles")


def _unregister_file(name):
    from .moods_export import _unregister
    _unregister(name)


def export_particles(scene):
    """Write this .blend's part files and check its particles (main thread, before the level's .gd / -obs.gc).
    Fills project_file.CURRENT (blocks, ids set by hand, the active level's files and no-file groups). Raises
    RuntimeError with the problems (nothing written then)."""
    from .. import project_file as PF
    from ..collections import _all_level_collections, _active_level_col, _level_objects, level_name
    from .moods_export import _DGO_GAME
    PF.CURRENT.clear()
    PF.CURRENT.update(blocks={}, fixed={"parts": [], "groups": []}, level_files={}, none={}, copies={})
    sc = scene
    files = getattr(sc, "og_part_files", ())
    groups = getattr(sc, "og_part_groups", ())
    data = PF.load()
    me = PF.project_name(sc)
    if me:
        old_files = set((((data.get("blends") or {}).get(me) or {}).get("part_files") or {}))
    else:                                         # (no name: no section; the files this scene wrote last)
        old_files = {str(n) for n in (sc.get(WRITTEN_KEY) or ()) if isinstance(n, str)}
    old_files = {n for n in old_files if not reserved_file(n)}
    active = _active_level_col(sc)
    aname = level_name(active) if active is not None else ""
    errors = []
    # what each level uses
    uses, level_none, cols = {}, {}, {}
    used_files = set()
    for col in _all_level_collections(sc):
        ln = level_name(col)
        cols[ln] = col
        objs = _level_objects(sc, col)
        names, probs = level_uses(sc, objs)
        if col == active:
            errors += probs
        uses[ln] = level_files(sc, objs)
        used_files.update(uses[ln])
        level_none[ln] = [n for n in names if not (groups[n].file and groups[n].file in files)]
    pinned = pinned_groups(sc)
    for n in level_none.get(aname, []):
        if n in pinned:
            log(f"WARNING: [particles] group {n} has no part file and is used by {', '.join(pinned[n])}'s shared code "
                f"(Code: Own file / Always loaded / its own code): written under its plain name in each level using it "
                f"(two of them loaded together share it: freed when one unloads). Put it in a part file.")
    # (the names the project records: the part files' groups, each level's no-file groups as it writes them)
    none_written = {level_group_name(sc, n, cols.get(ln), pinned) for ln, v in level_none.items() for n in v}
    # (a shared "with its levels" file in two levels loaded together: a warning, not blocking)
    try:
        for _f, _a, _b, t in shared_file_warnings(sc, data, uses):
            log(f"WARNING: [particles] {t}")
    except Exception as e:
        log(f"[particles] shared part files not checked: {e}")
    write = [f for f in files if any(g.file == f.name for g in groups)
             and (f.loading == "ALWAYS" or f.name in used_files)]
    none_groups = [groups[n] for n in level_none.get(aname, [])]
    nn = none_names(sc, active, none_groups, pinned)
    gc = _copies(sc, active, aname, groups)
    if errors and not write and not none_groups:
        # (a level spawner's problem: stops the export even with nothing to write)
        raise RuntimeError("Particles: " + "; ".join(errors[:4]) + (f" (+{len(errors) - 4})" if len(errors) > 4 else ""))
    if not write and not none_groups:
        _finish(sc, PF, old_files, set(), {}, sorted(none_written), {"parts": [], "groups": []}, uses, aname, me)
        return []
    from .. import particles_lib as L
    try:
        lib = L.library()
    except Exception as e:
        raise RuntimeError(f"Particles: the game's particles can't be read ({e})")
    others = _others(sc, fresh=True)
    # names
    file_groups = [g for f in write for g in groups if g.file == f.name]
    for g in file_groups:
        errors += [f"group {g.name}: {t}" for t in name_problems(sc, g, lib, others)]
    for g in none_groups:
        wn = nn[g.name]
        errors += [f"group {g.name}: {t}" for t in name_problems(sc, g, lib, others, name=wn)]
        if wn != g.name and wn in groups:
            errors.append(f"group {g.name}: level {aname} writes it as '{wn}' (no part file: <level nick>-<group>), "
                          f"the name of another group of this .blend: rename one")
        if gc is not None and wn in gc.names.values():
            errors.append(f"group {g.name}: level {aname} writes it as '{wn}', the name of its copy of a game group: "
                          f"rename it")
    for f in write:
        errors += file_problems(sc, f, others)
    # ids set by hand
    fixed = {"parts": {}, "groups": {}}
    for kind, rows, word in (("parts", sc.og_particles, "particle"), ("groups", groups, "group")):
        for r in rows:
            if r.id:
                if r.id in fixed[kind]:
                    errors.append(f"{word} {r.name}: id {r.id} is also set on {fixed[kind][r.id]}")
                fixed[kind][r.id] = f"{word} {r.name}"
    errors += PF.fixed_id_clashes(sc, fixed, data, level=aname)
    fixed_lists = {k: sorted(v) for k, v in fixed.items()}
    # the units
    units = {f.name: Unit(sc, lib, [g for g in groups if g.file == f.name], f"part file {f.name}", stem(f.name))
             for f in write}
    none_unit = Unit(sc, lib, none_groups, f"level {aname}", f"{aname}-part", names=nn) if none_groups else None
    every = list(units.values()) + ([none_unit] if none_unit else [])
    for u in every:
        errors += [f"{u.label}: {t}" for t in u.errors]
    where = {}
    for u in every:
        for p in u.parts:
            if p.id:
                where.setdefault(p.name, []).append(u.label)
    errors += [f"particle {n}: its id (set by hand) would be defined in {' and '.join(w)}: leave it automatic"
               for n, w in where.items() if len(w) > 1]
    if errors:
        raise RuntimeError("Particles: " + "; ".join(errors[:4]) + (f" (+{len(errors) - 4})" if len(errors) > 4 else ""))
    try:
        blocks = PF.file_blocks(sc, {n: u.need for n, u in units.items()}, data, fixed_lists, mine=False)
    except RuntimeError as e:
        raise RuntimeError(f"Particles: {e}")
    texts = {}
    for f in write:
        u = units[f.name]
        b = blocks[f.name]
        lines = _header(f.name, f.loading) + u.lines(b["parts"][0], b["groups"][0])
        if u.errors:
            raise RuntimeError(f"Particles: {u.label}: " + "; ".join(u.errors[:4]))
        for t in u.notes:
            log(f"[particles] {u.label}: {t}")
        texts[f.name] = "\n".join(lines) + "\n"
    # (written only when every file is fine)
    gp = _game_gp()
    cgo = _goal_src().joinpath(*_DGO_GAME)
    for f in write:
        name = stem(f.name)
        write_if_changed(_goal_src() / LT_DIR / f"{name}.gc", texts[f.name])
        line = f'(goal-src "{LT_DIR}/{name}.gc" "{DEP}") {_TAG}'
        patch(gp, [line], '(group-list "all-code"', f"{name} goal-src")
        if f.loading == "ALWAYS":
            patch(cgo, [f'  "{name}.o" {_TAG.replace(";", ";;", 1)}'], " ))", f"{name} object")
        elif cgo.exists():
            rewrite(cgo, lambda t, n=name: "".join(l for l in t.splitlines(True) if f'"{n}.o"' not in l))
    _strip_gds([f"{stem(f.name)}.o" for f in write if f.loading == "ALWAYS"])
    for n, u in units.items():
        b = blocks[n]
        log(f"[particles] {stem(n)}: {len(u.groups)} group(s), {len(u.parts)} particle(s), ids {b['parts']} / "
            f"groups {b['groups']}" + (f", {len(u.cmds)} command(s) copied" if u.cmds else ""))
    rec = {n: {"loading": files[n].loading, **blocks[n]} for n in blocks}
    names = sorted({g.name for g in file_groups} | none_written)
    if none_unit is not None:
        PF.CURRENT["none"][aname] = none_unit
    _finish(sc, PF, old_files, {f.name for f in write}, rec, names, fixed_lists, uses, aname, me)
    return []


def _copies(sc, active, aname, groups):
    """The active level's copies of the game's groups (Game particles: Copy), checked (their names) and kept for
    this export (PF.CURRENT["copies"]). Raises RuntimeError on a name clash."""
    if active is None or not copy_mode(sc):
        return None
    from .. import project_file as PF
    from ..collections import _level_objects
    names = game_uses(sc, _level_objects(sc, active))
    if not names:
        return None
    from .. import particles_lib as L
    try:
        lib = L.library()
    except Exception as e:
        raise RuntimeError(f"Particles: the game's particles can't be read ({e})")
    gc = GameCopies(lib, aname, names)
    errs = [f"group {n}: its name is the level's copy of the game's {g}: rename it" for g, n in gc.names.items()
            if n in groups]
    errs += [f"level {aname}: its copy of {g} would be named like the game's group {n}" for g, n in gc.names.items()
             if n in lib.groups]
    if errs:
        raise RuntimeError("Particles: " + "; ".join(errs[:4]))
    for g, why in gc.skipped.items():
        log(f"[particles] {g}: not copied ({why}): the level loads the game's file for it")
    if gc.groups:
        log(f"[particles] level {aname}: {len(gc.groups)} game group(s) copied ({gc.need[0]} launchers"
            + (f", {len(gc.cmds)} command(s)" if gc.cmds else "") + ")")
    PF.CURRENT["copies"][aname] = gc
    return gc


def _finish(sc, PF, old_files, written, rec, names, fixed_lists, uses, aname, me):
    """Stale files gone, the levels' .gd follow, the project file records it (no name: the scene, WRITTEN_KEY)."""
    old_files = {n for n in old_files if not reserved_file(n)}     # (the add-on's own files: never removed)
    for n in sorted(old_files - written):
        _unregister_file(stem(n))
        _strip_gds([f"{stem(n)}.o"])
        log(f"[particles] {stem(n)}.gc removed (no longer written)")
    mine = [f"{stem(n)}.o" for n in sorted(written | old_files)]
    level_obj = {ln: [f"{stem(f)}.o" for f in fs if f in written] for ln, fs in uses.items()}
    for ln in level_obj:
        ig = _ignored_gd(sc, ln)                  # (Always Include ignore_gd: not put in that level's .gd)
        if ig:
            level_obj[ln] = [o for o in level_obj[ln] if o not in ig]
    for ln, want in level_obj.items():
        if ln == aname:
            continue                              # (write_gd writes the active level's)
        d = _ldir(ln)
        for gd in (d.glob("*.gd") if d.is_dir() else []):
            _sync_gd(gd, ln, want, mine)
    PF.CURRENT["blocks"] = rec
    PF.CURRENT["fixed"] = fixed_lists
    if level_obj.get(aname):
        PF.CURRENT["level_files"][aname] = [o[:-2] for o in level_obj[aname]]
    try:
        if sorted(written) != [str(x) for x in (sc.get(WRITTEN_KEY) or [])]:
            if written:
                sc[WRITTEN_KEY] = sorted(written)
            elif WRITTEN_KEY in sc:
                del sc[WRITTEN_KEY]
    except (TypeError, AttributeError, RuntimeError, KeyError):
        pass
    PF.record_particles(sc, rec, names, fixed_lists)


# ── the game's groups copied into the level (Developer Tools > Build Settings > Game particles) ──────────────
#
# "Copy only the used groups into the level" (the default): instead of the game's whole -part.o files (in the level's
# .gd for its part-spawners' / custom actors' game groups), the level part file gets copies of just the groups it
# uses, with their launcher chains and the commands they need (copied under <level>-game-<command>, their launched
# particles renumbered), ids from the level's own range (one allocation with its edited actors' and no-file groups).
# A part-spawner on Custom particles (the user's own file + group) keeps that file as written: never copied.
# A copy is named <level>-<group without group-> (not the game's name: the game's group stays usable by the vanilla
# level loaded next to it); the part-spawner's art-name and the custom actor's code look it up by that name.
# Only what the add-on writes is switched: part-spawners on a game file, and the custom actors whose code is
# generated into the level's -obs (Code: In the level's -obs). The rest keeps the game's -part.o: actors whose own
# code uses the game's groups (vanilla, edited), custom actors with shared code (own file / always loaded) or their
# own code text, and groups that can't be copied (a command whose code can't be, a launcher no source defines, a
# command naming a group).

_GROUP_REF = re.compile(r"\*part-group-id-table\*|\(get-part-group\b")


def copy_mode(scene):
    """Copy only the used groups (the default since the level part file: a .blend that never set it gets it too)."""
    return str(getattr(getattr(scene, "og_props", None), "og_game_particles", "COPY") or "COPY") == "COPY"


def copy_name(level, group):
    """The level's copy of a game group."""
    return f"{level}-{group[6:] if group.startswith('group-') else group}"


def spawner_game_group(o):
    """(game part file, group) of a part-spawner on one of the game's particle files, else None."""
    from .. import db
    get = db.prop_getter(o)
    var = db.actor_variant("part-spawner", get)
    f = var.get("value") or var.get("id")
    if not f or f in ("custom", "blend"):
        return None
    for fd in db.inherited_fields("part-spawner"):
        k = fd.get("key", "")
        if k.startswith("og_part_group_") and (fd.get("visible_if") or {}).get("og_part_file") == f:
            g = str(get(k, db.field_default(fd, "part-spawner")) or "")
            return (f, g) if g.startswith("group-") else None
    return None


def ca_copies_ok(a):
    """A custom actor whose particle groups can be the level's copies: its code generated into the level's -obs."""
    from .. import custom_actors as CA
    return ((a.template in CA.LIFE or a.template == "water") and a.template in CA.CODED and a.code_place == "LEVEL"
            and a.code_text is None)


def game_uses(scene, objs):
    """The game's groups (in level particle files) the add-on writes for the level: part-spawners on a game file,
    custom actors (code in the level's -obs). Sorted names."""
    from ..collections import actor_etype
    out = set()
    for o in objs:
        if actor_etype(o) == "part-spawner":
            fg = spawner_game_group(o)
            if fg:
                out.add(fg[1])
    try:
        from .actors_export import level_models
        from .. import custom_actors as CA
        for n in level_models(scene, objs):
            a = CA.actor_by_name(scene, n)
            if a is None or not ca_copies_ok(a):
                continue
            for g in CA.part_groups(a, objs):   # (idle / dying, button pressing / pressed, electric waters' sparks:
                # the template's and the placed ones' own) (a level particle file's group; the electric water's: any game level's group, e.g. sunken's
                # sparks in sunken-water.gc: listed in no part file)
                if (g.startswith("group-") and (CA.part_file(g) or (a.template == "water" and g not in CA.GAME_PARTS))
                        and g not in getattr(scene, "og_part_groups", {})):
                    out.add(g)
    except Exception as e:
        log(f"[particles] custom actors' game groups not read: {e}")
    return sorted(out)


def _func_name(v):
    v = v[1] if isinstance(v, list) and v[:1] == ["quote"] else v
    return v if isinstance(v, str) else None


class GameCopies:
    """A level's copies of the game's groups: the copyable ones (names), why the others aren't, their launchers
    (vanilla ids, each once) and the commands to copy."""

    def __init__(self, lib, level, groups):
        self.lib, self.level = lib, level
        self.prefix = f"{level}-game"
        self.label = f"level {level} (game groups)"
        self.groups, self.skipped, self.parts, self.cmds = [], {}, [], {}
        self.errors, self.notes = [], []
        for g in groups:
            why, parts, cmds = self._collect(g)
            if why:
                self.skipped[g] = why
                continue
            self.groups.append(g)
            self.parts += [p for p in parts if p not in self.parts]
            for c, info in cmds.items():
                self.cmds.setdefault(c, info)
        self.need = (len(self.parts), len(self.groups))
        self.names = {g: copy_name(level, g) for g in self.groups}

    def _collect(self, g):
        """(why it can't be copied or '', its launcher ids, {command: info} to copy)."""
        lib = self.lib
        rec = lib.groups.get(g)
        if rec is None:
            return "not in the game's source", [], {}
        if _always(lib, rec.get("file")):
            return "always loaded", [], {}
        if lib.missing(g):
            return f"launchers {lib.missing(g)} aren't in the game's source", [], {}
        parts, cmds = [], {}
        todo = list(lib.chain(g))
        while todo:
            p = todo.pop(0)
            if p in parts:
                continue
            if p not in lib.parts:
                return f"launcher {p} isn't in the game's source", [], {}
            parts.append(p)
            for s in lib.parts[p]["specs"]:
                if s[0] == "next-launcher" and len(s) > 1 and L_is_int(s[1]):
                    todo.append(int(s[1]))
                elif any(isinstance(v, (str, list)) and _GROUP_REF.search(_text(v)) for v in s[1:]):
                    return f"launcher {p} :{s[0]} names a group", [], {}
                elif s[0] in ("func", "birth-func") and len(s) > 1:
                    c = _func_name(s[1])
                    if not c:
                        continue
                    info = command_info(lib, c)
                    if info["state"] in ("missing", "broken"):
                        return f"command {c}: {info['why']}", [], {}
                    if info["state"] == "copy":
                        body = re.sub(r";[^\n]*", "", info["text"])
                        hit = _GROUP_REF.search(body) or next(
                            (t for t in re.findall(r"[^\s()'`,\"]+", body) if t in lib.groups), None)
                        if hit:
                            return f"command {c} names a group", [], {}
                        cmds[c] = info
                        todo += list(info["ids"])
        return "", parts, cmds

    def cmd_name(self, c):
        return f"{self.prefix}-{c}"

    def lines(self, p0, g0):
        """GOAL lines of the copies (particle ids from p0, group ids from g0)."""
        lib = self.lib
        ids = {p: p0 + i for i, p in enumerate(self.parts)}
        gids = {g: g0 + i for i, g in enumerate(self.groups)}
        out = []

        def num(a):
            from ..particles_lib import atom_number
            return ids.get(int(atom_number(a)), a) if L_is_int(a) else a
        for c, info in self.cmds.items():
            text = re.sub(r"^(\((?:defun|defbehavior)\s+)" + re.escape(c) + r"(?=[\s(])", r"\g<1>" + self.cmd_name(c),
                          info["text"], count=1)
            text = _PART_REF.sub(lambda m: f"(-> *part-id-table* {ids.get(int(m.group(1)), m.group(1))})", text)
            out += ["", f";; command {c} (the game's, from {info['file']}: not always loaded)"] + text.split("\n")
        from ..particles_lib import part_text, group_text
        for p in self.parts:
            specs = []
            for s in lib.parts[p]["specs"]:
                s = list(s)
                if s[0] == "next-launcher" and len(s) > 1:
                    s[1] = str(num(s[1]))
                elif s[0] in ("func", "birth-func") and len(s) > 1 and _func_name(s[1]) in self.cmds:
                    s[1] = ["quote", self.cmd_name(_func_name(s[1]))]
                specs.append(s)
            out += ["", f";; launcher {p} of the game ({lib.parts[p]['file']})"] + part_text(ids[p], specs).split("\n")
        for g in self.groups:
            rec = lib.groups[g]
            items = []
            for it in rec["items"]:
                rest = list(it["rest"])
                for k in range(len(rest) - 1):
                    if rest[k] == ":binding":
                        rest[k + 1] = str(num(rest[k + 1]))
                items.append({"part": ids[it["part"]], "rest": rest})
            out += ["", f";; {g} of the game ({rec['file']})"] + group_text(
                self.names[g], {"id": gids[g], "keys": rec["keys"], "items": items}).split("\n")
        return out


def L_is_int(a):
    from ..particles_lib import is_int_atom
    return is_int_atom(a)


def _text(v):
    from ..particles_lib import to_text
    return to_text(v)


def game_copies(scene, objs=None):
    """The active level's GameCopies (this export's, else made here); None when the setting is off or it uses
    none of the game's level groups."""
    if not copy_mode(scene):
        return None
    from .. import project_file as PF
    from ..collections import _active_level_col, level_name, _level_objects
    col = _active_level_col(scene)
    if col is None:
        return None
    aname = level_name(col)
    cur = PF.CURRENT.get("copies") or {}
    if aname in cur:
        return cur[aname]
    if objs is None:
        objs = _level_objects(scene)
    names = game_uses(scene, objs)
    if not names:
        return None
    from .. import particles_lib as L
    return GameCopies(L.library(), aname, names)


def none_unit(scene, objs, pfx=""):
    """The active level's groups in no part file (this export's, else made here; None when it has none)."""
    from .. import project_file as PF
    from ..collections import _active_level_col, level_name
    col = _active_level_col(scene)
    aname = level_name(col)
    hit = (PF.CURRENT.get("none") or {}).get(aname)
    if hit is not None:
        return hit
    if not len(getattr(scene, "og_part_groups", ())):
        return None
    names, _p = level_uses(scene, objs)
    gs = [scene.og_part_groups[n] for n in names
          if not (scene.og_part_groups[n].file and scene.og_part_groups[n].file in scene.og_part_files)]
    if not gs:
        return None
    from .. import particles_lib as L
    u = Unit(scene, L.library(), gs, f"level {aname}", f"{aname}-part", names=none_names(scene, col, gs))
    if u.errors:
        raise RuntimeError(f"Particles: {u.label}: " + "; ".join(u.errors[:4]))
    return u
