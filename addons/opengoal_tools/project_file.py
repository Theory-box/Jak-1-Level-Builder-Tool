# ---------------------------------------------------------------------------
# project_file.py — OpenGOAL Level Tools
# The project file: <data>/og-project.jsonc, one per OpenGOAL install (the project). Every .blend
# working on the install keeps its own section in it (its name: Level > Project Settings > Name in
# project, else the .blend's file name): its levels (index, vis nickname, actor ids, checkpoints, load
# boundaries, nav-mesh actors), custom actors, moods, mood functions, oceans and tasks. A .blend only
# ever rewrites its own section; the others tell it what the rest of the project uses (ids, names,
# shared-file entries it must keep). The "user" section is the user's: levels / actors made without the
# add-on, notes. "found" lists what Scan Project saw on disk that no section claims.
# Written atomically (temp file + replace) under a lock file, so two Blenders can't mix their writes.
# ---------------------------------------------------------------------------
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

import bpy

FILE = "og-project.jsonc"
VERSION = 1
HEADER = """// OpenGOAL Level Tools project file (one per OpenGOAL install).
// "blends": one section per .blend (written by the add-on: each .blend only rewrites its own).
// "user": yours: levels / custom actors made without the add-on ("levels": {"name": {"index": 40,
//   "nick": "abc"}}), notes. The add-on reads it; it only writes the project-wide settings there:
//   "part_table_size" / "group_table_size" (Level > Project Settings > Particle id tables),
//   "shared_code_in_game" / "line_endings" (Developer Tools > Build Settings), "db_additions" (Level > Project Settings >
//   Database additions: a .jsonc merged on top of the game database, relative to this folder or absolute).
// "found": what Scan Project saw on disk that no section claims (move entries to "user" or remove).
"""


def clean(s):
    return re.sub(r"[^a-z0-9-]+", "-", str(s or "").strip().lower()).strip("-")


def path():
    """The project file of the current install (None without a data folder)."""
    try:
        from .export.paths import _data
        d = _data()
    except Exception:
        return None
    return d / FILE if d is not None and Path(d).is_dir() else None


def project_name(scene=None):
    """This .blend's name in the project file (and in the files named after it: lt-moods-<name> ...):
    Level > Project Settings > Name in project, else the .blend's file name ('' when unsaved)."""
    scene = scene or getattr(bpy.context, "scene", None)
    ps = getattr(scene, "og_project", None)
    n = clean(getattr(ps, "project_name", "")) if ps is not None else ""
    if not n and bpy.data.filepath:
        n = clean(bpy.path.display_name_from_filepath(bpy.data.filepath))
    return n


# ── reading / writing ────────────────────────────────────────────────────────

def _strip_comments(t):
    out, i, n, ins = [], 0, len(t), False
    while i < n:
        c = t[i]
        if ins:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(t[i + 1]); i += 2; continue
            if c == '"':
                ins = False
        elif c == '"':
            ins = True; out.append(c)
        elif t.startswith("//", i):
            while i < n and t[i] != "\n":
                i += 1
            continue
        else:
            out.append(c)
        i += 1
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


def empty():
    return {"version": VERSION, "blends": {}, "user": {"levels": {}, "custom_actors": {}, "notes": ""},
            "found": {}}


_CACHE: dict = {}


def load(p=None):
    """The project file's data (an empty one when missing / unreadable: never raises). Cached by mtime."""
    p = p or path()
    if p is None or not p.exists():
        return empty()
    try:
        mt = p.stat().st_mtime_ns
        if _CACHE.get("key") == (str(p), mt):
            return json.loads(json.dumps(_CACHE["data"]))
        data = json.loads(_strip_comments(p.read_text(encoding="utf-8")))
    except (OSError, ValueError) as e:
        _log(f"[project] {p.name} unreadable ({e}): treated as empty, not overwritten")
        return dict(empty(), _unreadable=True)
    base = empty()
    base.update({k: v for k, v in data.items() if isinstance(v, type(base.get(k, v)))})
    _CACHE.update(key=(str(p), mt), data=base)
    return json.loads(json.dumps(base))


class _Lock:
    """og-project.lock next to the file (a second Blender waits for it; a stale one is taken after 10 s)."""
    def __init__(self, p):
        self.lock = p.with_suffix(".lock")
        self.fd = None

    def __enter__(self):
        t0 = time.time()
        while True:
            try:
                self.fd = os.open(str(self.lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                return self
            except FileExistsError:
                try:
                    if time.time() - self.lock.stat().st_mtime > 10:
                        self.lock.unlink()
                        continue
                except OSError:
                    pass
                if time.time() - t0 > 5:
                    raise TimeoutError(f"{self.lock.name} is held by another Blender")
                time.sleep(0.05)

    def __exit__(self, *a):
        try:
            os.close(self.fd)
            self.lock.unlink()
        except OSError:
            pass


def _dump(data):
    """The file text: the header, then the data (indented, sorted sections, short lists on one line)."""
    txt = json.dumps({k: v for k, v in data.items() if not k.startswith("_")}, indent=2, ensure_ascii=False)
    # lists of numbers / short strings on one line (readable: "files": ["a", "b"])
    txt = re.sub(r"\[\s*\n\s*([^\[\]{}]*?)\s*\n\s*\]",
                 lambda m: "[" + re.sub(r",\s*\n\s*", ", ", m.group(1)) + "]", txt)
    return HEADER + txt + "\n"


def _write(p, data):
    """Write the file (under the caller's lock): a temp file, then replaced. Line ends: the project's (Developer
    Tools > Build Settings > Line endings; Auto = the install's game.gp's)."""
    from .export.fileio import encode, to_eol, auto_eol, EOL_KEY
    mode = str((data.get("user") or {}).get(EOL_KEY, "AUTO")).upper()      # (the data's: the setting just written)
    eol = "\r\n" if mode == "CRLF" else "\n" if mode == "LF" else auto_eol()
    tmp = p.with_suffix(".tmp")
    tmp.write_bytes(encode(to_eol(_dump(data), eol)))
    os.replace(tmp, p)


def update_section(name, fn, p=None):
    """Rewrite one .blend's section: fn(section) -> section (None removes it). Read, change, write under
    the lock; other sections are kept as they are on disk. Returns the new data (or None, not written)."""
    p = p or path()
    if p is None or not name:
        return None
    try:
        with _Lock(p):
            data = load(p) if p.exists() else empty()
            if data.get("_unreadable"):
                return None                       # (never overwrite a file the user broke: they'd lose it)
            sec = fn(dict(data["blends"].get(name) or {}))
            if sec is None:
                data["blends"].pop(name, None)
            else:
                data["blends"][name] = sec
            _write(p, data)
            _CACHE.clear(); _DRAW.clear()
            return data
    except (OSError, TimeoutError) as e:
        _log(f"[project] {p.name} not written: {e}")
        return None


def _log(msg):
    try:
        from .export.paths import log
        log(msg)
    except Exception:
        print(msg)


# ── this .blend's section ────────────────────────────────────────────────────

def blend_scenes(scene):
    """The scene, then the .blend's other scenes with the same name in the project (they share its section)."""
    me = project_name(scene)
    return [scene] + [s for s in bpy.data.scenes if s != scene and me and project_name(s) == me]


def blend_section(scene, sec=None):
    """This .blend's blend-wide part (custom actors, moods, mood functions, oceans, tasks); its levels'
    records are kept (each is set by its level's export)."""
    sec = dict(sec or {})
    sec["file"] = bpy.data.filepath.replace("\\", "/")
    sec["updated"] = time.strftime("%Y-%m-%d %H:%M")
    from .collections import _all_level_collections, level_name
    # (the levels of every scene under this name: a scene's export keeps the other scenes' level records)
    mine = {level_name(c) for s in blend_scenes(scene) for c in _all_level_collections(s)}
    sec["levels"] = {k: v for k, v in (sec.get("levels") or {}).items() if k in mine}
    ca = {}
    # (the .blend's other scenes under the same name too: their actors' build lines are this section's)
    for a in [a for s in blend_scenes(scene) for a in getattr(s, "og_custom_actors", ())]:
        from .custom_actors import clean as _c, actor_parent, variant_views, art_name
        n = _c(a.name)
        if n and n not in ca:
            ca[n] = {"template": a.template, "parent": actor_parent(a) or "process-drawable",
                     "code": a.code_place, "glb": f"custom_assets/jak1/models/custom_levels/{n}.glb"}
            vs = [art_name(v) for v in variant_views(a)]
            if vs:                         # (variants: an art group / build line each)
                ca[n]["art_groups"] = vs
                ca[n]["glb"] = [f"custom_assets/jak1/models/custom_levels/{x}.glb" for x in vs]
    sec["custom_actors"] = ca
    from .moods import clean as _mc
    sec["moods"] = sorted(_mc(m.name) for m in getattr(scene, "og_moods", ()) if m.export and _mc(m.name))
    sec["mood_functions"] = sorted(_mc(f.name) for f in getattr(scene, "og_mood_funcs", ()) if f.export and _mc(f.name))
    sec["oceans"] = sorted(clean(o.name) for o in getattr(scene, "og_oceans", ()) if clean(o.name))
    try:
        from . import tasks as T
        s = T.settings(scene)
        sec["tasks"] = sorted(t.task_id for t in s.tasks) if s.enabled else []
    except Exception:
        sec.setdefault("tasks", [])
    return sec


def level_record(scene, name, actors=(), spawns=(), boundaries=(), navmesh=(), code=None, aid_count=None):
    """A level's record from its export (index, nick, actor ids, checkpoints, load boundaries, the levels they
    load ("neighbours", "load_pairs": particles_export.level_neighbours), the code files its DGO loads ("code":
    shared_code.actors_code), nav-mesh actors, its folders)."""
    from .collections import _active_level_col, _resolve_vis_nick
    col = _active_level_col(scene)
    base = int(col.get("og_base_id", 10000)) if col is not None else 10000
    boundaries = list(boundaries)
    # (the levels its boundaries / continue points load: other .blends check which levels can be loaded together)
    try:
        from .export.particles_export import level_neighbours
        nb, pairs = level_neighbours(name, boundaries, spawns)
    except Exception:
        nb, pairs = [], []
    return {"index": int(col.get("og_level_index", 100)) if col is not None else 100,
            "nick": _resolve_vis_nick(col) if col is not None else "",
            # (aid_count: every id the export gives out, with Always Include actors and built-in cameras)
            "base_aid": base, "aid_count": int(aid_count) if aid_count is not None else len(actors),
            "continue_points": [s.get("name") for s in spawns if isinstance(s, dict) and s.get("name")],
            "load_boundaries": len(boundaries),
            "neighbours": nb,
            **({"load_pairs": pairs} if pairs else {}),
            **({"code": list(code)} if code else {}),
            "nav_mesh_actors": [aid for aid, _m in navmesh],
            "custom_actors": _placed_custom(scene),
            "pov_groups": _pov_groups(scene),
            **_cell_groups(scene),
            "particles": _LAST_PARTICLES.pop(name, {}),
            **({"part_files": CURRENT["level_files"].pop(name)} if CURRENT.get("level_files", {}).get(name) else {}),
            "folders": [f"custom_assets/jak1/levels/{name}", f"goal_src/jak1/levels/{name}"]}


def _own_task_group(scene):
    try:
        from . import tasks as T
        return T.group_name(scene)
    except Exception:
        return None


def _remove_group_files(group, scene=None):
    """A former name's files: lt-moods- / lt-mood-funcs- / lt-oceans-<group>.gc (and their game.gp / GAME.CGO
    lines), its task group (not when it is this scene's own task group: its Tasks group name set to it)."""
    from .export.moods_export import LT_DIR, _DGO_GAME
    from .export.paths import _goal_src, _game_gp
    from .export.fileio import rewrite
    names = [f"lt-moods-{group}", f"lt-mood-funcs-{group}", f"lt-oceans-{group}"]
    for n in names:
        f = _goal_src() / LT_DIR / f"{n}.gc"
        if f.exists():
            f.unlink()
    for p in (_game_gp(), _goal_src().joinpath(*_DGO_GAME)):
        if p.exists():
            rewrite(p, lambda t: "".join(l for l in t.splitlines(True) if not any(f"{n}." in l for n in names)))
    if scene is not None and _own_task_group(scene) == group:
        return
    try:
        from .export.tasks_export import remove_group
        remove_group(group)
    except Exception as e:
        _log(f"[project] task group {group}: {e}")


def _remove_part_files(names):
    """A former name's part files (lt-part-<file>.gc, their game.gp / GAME.CGO lines and .gd entries); never the
    add-on's own lt-part- files (particles_export.reserved_file)."""
    if not names:
        return
    from .export import particles_export as PE
    for n in names:
        if PE.reserved_file(n):
            continue
        try:
            PE._unregister_file(PE.stem(n))
            PE._strip_gds([f"{PE.stem(n)}.o"])
        except Exception as e:
            _log(f"[project] part file {n}: {e}")


def _same_file(a, b):
    try:
        return os.path.normcase(os.path.normpath(str(a))) == os.path.normcase(os.path.normpath(str(b)))
    except (TypeError, ValueError):
        return False


def _adoptable(scene, data=None):
    """Names of the sections that are this .blend's former ones: written by this very file (Name in project
    changed), or by a .blend that is gone whose levels are all this .blend's (Save As / moved, the old file
    deleted). Never a section of another scene of this .blend (its own name), never another .blend's: a .blend still
    on disk keeps its section (Save As with the old one kept: the shared levels stop the export instead)."""
    me = project_name(scene)
    if not me or not bpy.data.filepath:
        return []
    data = data or load()
    mine = bpy.data.filepath.replace("\\", "/")
    from .collections import _all_level_collections, level_name
    my_levels = {level_name(c) for s in bpy.data.scenes for c in _all_level_collections(s)}
    scene_names = {project_name(s) for s in bpy.data.scenes} - {""}
    out = []
    for k, v in (data.get("blends") or {}).items():
        if k == me or k in scene_names or not isinstance(v, dict):
            continue
        f = str(v.get("file") or "")
        if not f:
            continue
        if _same_file(f, mine):
            out.append(k)
        elif not os.path.exists(f) and v.get("levels") and set(v["levels"]) <= my_levels:
            out.append(k)
    return out


def adopt_renamed(scene):
    """This .blend under a new name (Name in project changed / the file renamed with its name): its former
    sections (_adoptable) are its old ones: their files (named after the old name) are removed and the sections
    dropped, so the old and new names don't define the same things."""
    me = project_name(scene)
    p = path()
    if not me or p is None or not p.exists() or not bpy.data.filepath:
        return []
    old = _adoptable(scene)
    for k in old:
        _remove_group_files(k, scene)
        _remove_part_files(((load().get("blends") or {}).get(k) or {}).get("part_files") or {})
        # (its custom actors this .blend no longer has: their build lines would stay, claimed by no section)
        _drop_stale_actors(scene, ((load().get("blends") or {}).get(k) or {}).get("custom_actors") or {}, old)
        update_section(k, lambda sec: None)
        _log(f"[project] '{k}' was this .blend's old name: its files removed, its section dropped")
    return old


def _drop_stale_actors(scene, before=None, skip=()):
    """The build lines of this .blend's former custom actors (actors_export.unregister_missing): before its section's
    custom_actors is rewritten, else a removed actor's line stays in game.gp, claimed by no section."""
    try:
        from .export.actors_export import unregister_missing
        return unregister_missing(scene, before, skip)
    except Exception as e:
        _log(f"[project] former custom actors' build lines not checked: {e}")
        return []


def foreign_files(scene, levels=None):
    """[(owner, text)]: what an export of these levels (names; None: every level of the scene) would overwrite or
    remove that the project file gives to another section: the files of this .blend's former names (_adoptable:
    removed), levels of another .blend / the user section (their folders), custom actors placed in them whose name /
    art group is another .blend's (its build line and model). The export asks first (group A's popup)."""
    out = []
    try:
        data = load()
        from .export.paths import _goal_src
        from .export.moods_export import LT_DIR
        gs = _goal_src()
    except Exception:
        return out

    def add(owner, text):
        if (owner, text) not in out:
            out.append((owner, text))
    task_group = _own_task_group(scene)
    adopt = _adoptable(scene, data)
    for k in adopt:
        sec = (data.get("blends") or {}).get(k) or {}
        stems = [f"lt-moods-{k}", f"lt-mood-funcs-{k}", f"lt-oceans-{k}"]
        if k != task_group:
            stems.append(f"lt-tasks-{k}")
        try:
            from .export.particles_export import stem as _pstem, reserved_file
            stems += [_pstem(f) for f in (sec.get("part_files") or {}) if not reserved_file(f)]
        except Exception:
            pass
        for s in stems:
            f = gs / LT_DIR / f"{s}.gc"
            if f.exists():
                add(k, f"{f.name}: a file of '{k}', a former name of this .blend: removed")
    from .collections import _all_level_collections, level_name, _level_objects
    cols = {level_name(c): c for c in _all_level_collections(scene)}
    names = list(cols) if levels is None else [n for n in levels if n]
    u = used_by_others(scene, data)
    # (every other section with the level, not only the last one used_by_others keeps; never a former name's)
    lvl_owners = {}
    for owner, sec in others(scene, data).items():
        if owner in adopt:
            continue
        for ln in (sec.get("levels") or {}):
            lvl_owners.setdefault(ln, []).append(owner)
    for ln in names:
        if ln not in lvl_owners:
            continue
        for owner in lvl_owners[ln]:
            add(owner, f"level {ln}: a level of '{owner}': its folders (custom_assets/jak1/levels/{ln}, "
                       f"goal_src/jak1/levels/{ln}) would be overwritten")
        col = cols.get(ln)
        if col is None:
            continue
        try:
            from .export.actors_export import level_models
            from . import custom_actors as CA
            for n in level_models(scene, _level_objects(scene, col)):
                a = CA.actor_by_name(scene, n)
                for x in dict.fromkeys([n] + (CA.art_names(a) if a is not None else [])):
                    if x in u["custom_actors"]:
                        o2 = u["custom_actors"][x]
                        add(o2, f"custom actor {x}: one of '{o2}': its build line / model ({x}.glb) would be "
                                f"overwritten")
        except Exception as e:
            _log(f"[project] custom actors of level {ln} not checked: {e}")
    return out


_FOREIGN: dict = {}


def foreign_files_cached(scene):
    """foreign_files of the active level for panel draws: kept while this .blend's name, the project file (its
    mtime) and the active level stay the same, looked at again after 2 s at most (files on disk)."""
    try:
        p = path()
        pm = p.stat().st_mtime_ns if p is not None and p.exists() else None
    except OSError:
        p, pm = None, None
    try:
        from .collections import _active_level_col, level_name
        ln = level_name(_active_level_col(scene))
    except Exception:
        ln = ""
    key = (getattr(scene, "name", ""), project_name(scene), str(p), pm, ln, bpy.data.filepath)
    now = time.monotonic()
    if _FOREIGN.get("key") == key and now - _FOREIGN.get("t", -10.0) < 2.0:
        return _FOREIGN["v"]
    try:
        v = foreign_files(scene, [ln] if ln else []) if p is not None else []
    except Exception as e:
        _log(f"[project] files of other .blends not checked: {e}")
        v = []
    _FOREIGN.update(key=key, t=now, v=v)
    return v


def _pov_groups(scene):
    try:
        from .pov import level_groups
        from .collections import _level_objects
        return level_groups(_level_objects(scene))
    except Exception:
        return []


def _cell_groups(scene):
    """{"cell_groups": [...], "cell_anims": {...}} (the Cell animation actors the level plays; none: {}, the record
    as before)."""
    try:
        from .cell import project_record
        from .collections import _level_objects
        return project_record(_level_objects(scene), scene)
    except Exception:
        return {}


def _placed_custom(scene):
    try:
        from .export.actors_export import level_models
        from .collections import _level_objects
        return level_models(scene, _level_objects(scene))
    except Exception:
        return []


def levels_placing(scene, actor):
    """Levels of the project (this .blend's and the others' last exports) that place this custom actor."""
    from .collections import _all_level_collections, level_name, _level_objects
    from .export.actors_export import level_models
    out = {level_name(c) for c in _all_level_collections(scene)
           if actor in level_models(scene, _level_objects(scene, c))}
    for owner, sec in others(scene).items():
        for ln, r in (sec.get("levels") or {}).items():
            if isinstance(r, dict) and actor in (r.get("custom_actors") or []):
                out.add(ln)
    return sorted(out)


PART_FLOOR, PART_MAX = 2969, 3584       # the game's particle ids end at 2968; *part-id-table* holds 3584
GROUP_FLOOR, GROUP_MAX = 709, 1024      # groups end at 708; *part-group-id-table* holds 1024
# (part-group-pointer? in the same file tests a pointer against the table's first 1024 entries, written as a number)
GROUP_POINTER_HINT = "and part-group-pointer?'s (&-> v1-0 1024) there: the table's size too"
# (PART_MAX / GROUP_MAX: the game's table sizes, the defaults; an engine with bigger tables: the project's
# "user" section "part_table_size" / "group_table_size" (Level > Project Settings), read by table_sizes())


def table_sizes(data=None):
    """(particle table size, group table size) of the project: the user section's, else the game's (3584, 1024).
    Ids go up to size - 1."""
    u = (data or load()).get("user") or {}

    def num(key, default, floor):
        try:
            v = int(u.get(key, default))
        except (TypeError, ValueError):
            v = default
        return max(v, floor + 1)
    return num("part_table_size", PART_MAX, PART_FLOOR), num("group_table_size", GROUP_MAX, GROUP_FLOOR)


ADDITIONS_KEY = "db_additions"
_ADD: dict = {}


def db_additions_setting():
    """The user section's "db_additions" as written ('' when none / no project file; cached by the file's mtime:
    panels read it on every redraw)."""
    p = path()
    try:
        key = (str(p), p.stat().st_mtime_ns) if p is not None and p.exists() else (str(p), None)
    except OSError:
        key = None
    if key is None or _ADD.get("key") != key:
        v = (load(p).get("user") or {}).get(ADDITIONS_KEY, "") if p is not None else ""
        _ADD.update(key=key, v=v if isinstance(v, str) else "")
    return _ADD["v"]


def db_additions_path():
    """The project's database additions file (Level > Project Settings > Database additions): the setting relative
    to the data folder (or absolute). None when not set."""
    v = db_additions_setting().strip()
    p = path()
    if not v or p is None:
        return None
    f = Path(v)
    return f if f.is_absolute() else p.parent / f


def set_db_additions(value):
    """Write the setting (user section): a path in the data folder is kept relative to it (portable), a "//"
    (.blend relative) one made absolute."""
    v = str(value or "").strip()
    p = path()
    if p is None:
        raise RuntimeError("no OpenGOAL data folder set")
    if v.startswith("//") or os.path.isabs(v):
        a = Path(bpy.path.abspath(v)).resolve()
        try:
            v = a.relative_to(p.parent.resolve()).as_posix()
        except ValueError:
            v = str(a)
    if set_user({ADDITIONS_KEY: (v, "")}, p) is None:
        raise RuntimeError(f"{p.name} couldn't be written")
    _ADD.clear()
    return v


def id_top(kind, data=None):
    """The table size (exclusive top) of "parts" / "groups"."""
    return table_sizes(data)[0 if kind == "parts" else 1]


def set_table_sizes(parts, groups, p=None):
    """Write the table sizes into the user section."""
    return set_user({"part_table_size": (int(parts), PART_MAX), "group_table_size": (int(groups), GROUP_MAX)}, p)


def set_user(values, p=None):
    """Write project-wide settings into the user section: {key: (value, default)} (the default: not written)."""
    p = p or path()
    if p is None:
        return None
    try:
        with _Lock(p):
            data = load(p) if p.exists() else empty()
            if data.get("_unreadable"):
                return None
            u = data.setdefault("user", {})
            for k, (v, d) in values.items():
                if v == d:
                    u.pop(k, None)                # (the default: not written)
                else:
                    u[k] = v
            _write(p, data)
            _CACHE.clear(); _DRAW.clear()
            return data
    except (OSError, TimeoutError) as e:
        _log(f"[project] {p.name} not written: {e}")
        return None


def _ranges(scene, name, kind, skip_file=None, data=None, mine=True):
    """[(start, count, what)] of the particle / group ids the rest of the project uses: its levels' ranges (not
    this .blend's level `name`), every .blend's part file blocks (not skip_file = (owner, file)) and the ids set by
    hand on .blend groups / particles (count 1). mine=False: this .blend's recorded blocks / set ids left out (this
    export's are given by the caller)."""
    out = []
    data = data or load()
    me = project_name(scene)
    for owner, sec in (data.get("blends") or {}).items():
        sec = sec if isinstance(sec, dict) else {}
        for ln, r in (sec.get("levels") or {}).items():
            if owner == me and ln == name:
                continue
            pr = ((r or {}).get("particles") or {}).get(kind)
            if isinstance(pr, list) and len(pr) == 2:
                out.append((int(pr[0]), int(pr[1]), f"level {ln}"))
        if owner == me and not mine:
            continue
        for fn, r in (sec.get("part_files") or {}).items():
            if skip_file == (owner, fn):
                continue
            pr = (r or {}).get(kind) if isinstance(r, dict) else None
            if isinstance(pr, list) and len(pr) == 2:
                out.append((int(pr[0]), int(pr[1]), f"part file {fn}" + ("" if owner == me else f" ({owner})")))
        for i in ((sec.get("part_fixed_ids") or {}).get(kind) or []):
            if isinstance(i, int):
                out.append((i, 1, f"an id set by hand ({owner})"))
    for ln, r in ((data.get("user") or {}).get("levels") or {}).items():
        pr = ((r or {}).get("particles") or {}).get(kind)
        if isinstance(pr, list) and len(pr) == 2:
            out.append((int(pr[0]), int(pr[1]), f"level {ln}"))
    return out


def _free(start, n, used, floor, top):
    """The lowest start from `start` where n ids fit between the used ranges."""
    s = max(start, floor)
    moved = True
    while moved:
        moved = False
        for b, c, _l in used:
            if s < b + c and b < s + n:
                s, moved = b + c, True
    return s if s + n <= top else None


def particle_bases(scene, col, need):
    """(first particle id, first group id) of the level: its settings, else a free block (the same as at
    its last export when still free). Raises when they don't fit or overlap another level's."""
    from .collections import level_name
    name = level_name(col) if col is not None else ""
    np_, ng = need
    st = getattr(col, "og_level", None)
    data = load()
    old = ((data.get("blends", {}).get(project_name(scene)) or {}).get("levels", {}).get(name) or {}).get("particles") or {}
    tops = table_sizes(data)
    out = []
    for kind, n, floor, top, setting in (("parts", np_, PART_FLOOR, tops[0], "part_start"),
                                         ("groups", ng, GROUP_FLOOR, tops[1], "group_start")):
        # (this export's ids set by hand and part file blocks: particles_export, also when the .blend has no name;
        # this .blend's recorded ones then left out: they are the last export's)
        used = _ranges(scene, name, kind, data=data, mine="blocks" not in CURRENT)
        used += [(i, 1, "an id set by hand") for i in CURRENT.get("fixed", {}).get(kind, ())]
        used += [(b[kind][0], b[kind][1], f"part file {f}") for f, b in CURRENT.get("blocks", {}).items()]
        want = int(getattr(st, setting, 0) or 0) if st is not None else 0
        if want:
            clash = next((l for b, c, l in used if want < b + c and b < want + n), None)
            if clash or want + n > top or want < floor:
                raise RuntimeError(f"level {name}: its {kind} ids {want}-{want + n - 1} "
                                   + (f"overlap {clash}'s" if clash else
                                      f"must be {floor}-{top - 1} (table size: Level > Project Settings)")
                                   + " (Level Settings > Others)")
            out.append(want)
            continue
        prev = old.get(kind)
        if isinstance(prev, list) and len(prev) == 2 and _free(prev[0], n, used, floor, top) == prev[0]:
            out.append(int(prev[0]))
            continue
        s = _free(floor, n, used, floor, top)
        if s is None:
            raise RuntimeError(f"level {name}: no {n} free particle {kind} ids left in the project")
        out.append(s)
    _LAST_PARTICLES[name] = {"parts": [out[0], np_], "groups": [out[1], ng]}
    return out[0], out[1]


_LAST_PARTICLES: dict = {}               # the ranges given at this export (its record)
CURRENT: dict = {}                       # particles_export at this export: {"fixed": {kind: ids}, "blocks": {file: ..}}


def file_blocks(scene, needs, data=None, fixed=None, mine=True):
    """{file: {"parts": [start, n], "groups": [start, n]}} for this .blend's part files (needs: {file: (parts,
    groups)}): each keeps its block of the last export while that is still free and big enough, else gets the
    lowest free one; the project's levels, the other files' blocks (every .blend's) and the ids set by hand are
    avoided, and the files given here avoid each other. mine=False: this .blend's recorded blocks / set ids aren't
    avoided (the files given are all of them, fixed its set ids). Raises when one doesn't fit."""
    data = data or load()
    me = project_name(scene)
    old = ((data.get("blends") or {}).get(me) or {}).get("part_files") or {}
    tops = table_sizes(data)
    out = {}
    for fname, need in needs.items():
        rec = {}
        for k, (kind, floor, top) in enumerate((("parts", PART_FLOOR, tops[0]), ("groups", GROUP_FLOOR, tops[1]))):
            n = int(need[k])
            used = _ranges(scene, None, kind, skip_file=(me, fname), data=data, mine=mine)
            used += [(b[kind][0], b[kind][1], f"part file {f}") for f, b in out.items()]
            used += [(i, 1, "an id set by hand") for i in ((fixed or {}).get(kind) or ())]
            prev = (old.get(fname) or {}).get(kind) if isinstance(old.get(fname), dict) else None
            if isinstance(prev, list) and len(prev) == 2 and _free(int(prev[0]), n, used, floor, top) == int(prev[0]):
                rec[kind] = [int(prev[0]), n]
                continue
            s = _free(floor, n, used, floor, top)
            if s is None:
                raise RuntimeError(f"part file {fname}: no {n} free particle {kind} ids left in the project "
                                   f"(table size {top}: Level > Project Settings)")
            rec[kind] = [s, n]
        out[fname] = rec
    return out


def fixed_id_clashes(scene, fixed, data=None, level=None):
    """Ids set by hand on this .blend's groups / particles (fixed: {"parts": {id: what}, "groups": {id: what}})
    that the game uses, are past the table, or fall in another .blend's levels / part files / set ids (or the user
    section's levels), or in this .blend's other levels' ranges (not `level`'s: the exported one, its range is given
    again avoiding them; the others keep theirs until exported again). [text]"""
    data = data or load()
    me = project_name(scene)
    tops = table_sizes(data)
    out = []
    own = ((data.get("blends") or {}).get(me) or {}) if me else {}
    for kind, floor, top in (("parts", PART_FLOOR, tops[0]), ("groups", GROUP_FLOOR, tops[1])):
        other = {k: v for k, v in data.items() if k != "blends"}
        other["blends"] = {k: v for k, v in (data.get("blends") or {}).items() if k != me}
        if isinstance(own, dict) and own.get("levels"):
            # (only the levels: this .blend's part file blocks / set ids are the ones being given now)
            other["blends"][me] = {"levels": {k: v for k, v in own["levels"].items() if k != level}}
        used = _ranges(scene, level, kind, data=other)
        word = "particle" if kind == "parts" else "group"
        for i, what in sorted((fixed.get(kind) or {}).items()):
            if i < floor:
                out.append(f"{what}: {word} id {i} is one of the game's (free: {floor}-{top - 1})")
            elif i >= top:
                out.append(f"{what}: {word} id {i} is past the table ({top}; Level > Project Settings)")
            else:
                hit = next((l for b, c, l in used if b <= i < b + c), None)
                if hit:
                    out.append(f"{what}: {word} id {i} is also used by {hit}")
    return out


def record_particles(scene, blocks, groups, fixed):
    """This .blend's part file blocks, group names and ids set by hand, in its section (other .blends avoid /
    check them). Nothing written when unchanged or the .blend has no name."""
    me = project_name(scene)
    if not me:
        return None
    sec = (load().get("blends") or {}).get(me) or {}
    want = {"part_files": blocks, "part_groups": sorted(groups),
            "part_fixed_ids": {k: sorted(v) for k, v in fixed.items()}}
    none = not blocks and not groups and not any(fixed.values())
    if all(sec.get(k) == v for k, v in want.items()) or (none and not any(k in sec for k in want)):
        return None                       # (unchanged; a .blend without particles gets no empty keys)

    def fn(s):
        s.update(want)
        return s
    return update_section(me, fn)


def other_part_names(scene, data=None):
    """({group name: .blend}, {part file name: .blend}) of the other .blends (their last exports)."""
    g, f = {}, {}
    for owner, sec in others(scene, data).items():
        if owner == "user":
            continue
        for n in sec.get("part_groups") or []:
            g[n] = owner
        for n in sec.get("part_files") or {}:
            f[n] = owner
    return g, f


def record_level(scene, name, record):
    """After a level's export: its record and the .blend's blend-wide part, in its section."""
    me = project_name(scene)
    if not me:
        CURRENT.pop("copies", None)
        CURRENT.pop("none", None)
        return None
    adopt_renamed(scene)
    _drop_stale_actors(scene)             # (before blend_section rewrites its custom actors)

    def fn(sec):
        sec = blend_section(scene, sec)
        sec["levels"][name] = record
        return sec
    try:
        return update_section(me, fn)
    finally:
        # (the export's game group copies / no-file groups: not kept past it, the audit / panels make their own)
        CURRENT.pop("copies", None)
        CURRENT.pop("none", None)


def record_blend(scene):
    """The .blend's blend-wide part only (custom actor export, moods / oceans / tasks changes)."""
    me = project_name(scene)
    if me:
        adopt_renamed(scene)
        _drop_stale_actors(scene)         # (before blend_section rewrites its custom actors)
    return update_section(me, lambda sec: blend_section(scene, sec)) if me else None


# ── what the rest of the project uses ────────────────────────────────────────

def others(scene=None, data=None):
    """{section name: section} of every other .blend, plus "user" (hand-written)."""
    data = data or load()
    me = project_name(scene)
    out = {k: v for k, v in (data.get("blends") or {}).items() if k != me and isinstance(v, dict)}
    if isinstance(data.get("user"), dict):
        out["user"] = data["user"]
    return out


def used_by_others(scene=None, data=None):
    """{"levels": {name: (owner, record)}, "indexes": {index: name}, "nicks": {nick: name},
    "aids": [(base, count, name)], "custom_actors": {name: owner}, "moods" / "mood_functions" / "oceans":
    {name: owner}, "tasks": {id: owner}} of the other .blends and the user section. This .blend's former names
    (_adoptable: adopted by its next export) aren't others: a Name in project change didn't make its own levels
    another .blend's (the export's hard stop)."""
    out = {"levels": {}, "indexes": {}, "nicks": {}, "aids": [], "custom_actors": {}, "moods": {},
           "mood_functions": {}, "oceans": {}, "tasks": {}}
    data = data or load()
    try:
        skip = set(_adoptable(scene, data))       # (scene None: the context scene, like others())
    except Exception:
        skip = set()
    for owner, sec in others(scene, data).items():
        if owner in skip:
            continue
        for ln, r in (sec.get("levels") or {}).items():
            r = r if isinstance(r, dict) else {}
            out["levels"][ln] = (owner, r)
            if isinstance(r.get("index"), int):
                out["indexes"][r["index"]] = ln
            if r.get("nick"):
                out["nicks"][r["nick"]] = ln
            if isinstance(r.get("base_aid"), int):
                out["aids"].append((r["base_aid"], int(r.get("aid_count") or 0), ln))
        for k in ("custom_actors", "moods", "mood_functions", "oceans"):
            v = sec.get(k) or {}
            for n in (v if isinstance(v, (dict, list)) else []):
                out[k][n] = owner
                if k == "custom_actors" and isinstance(v, dict) and isinstance(v[n], dict):
                    for x in v[n].get("art_groups") or []:      # (a variant actor's art groups)
                        out[k].setdefault(x, owner)
        for t in sec.get("tasks") or []:
            out["tasks"][t] = owner
    return out


_OTHERS: dict = {}


def _others_safe(scene):
    """used_by_others (never raises), kept while the project file (its mtime) and this .blend's name are the
    same: panels ask for it on every redraw. Read only (shared between callers)."""
    try:
        p = path()
        # (bpy.data.filepath: which sections are this .blend's former names, _adoptable)
        key = (project_name(scene), str(p), p.stat().st_mtime_ns if p is not None and p.exists() else None,
               bpy.data.filepath)
    except Exception:
        key = None
    if key is not None and _OTHERS.get("key") == key:
        return _OTHERS["v"]
    try:
        v = used_by_others(scene) if path() is not None else used_by_others(scene, empty())
    except Exception:
        v = used_by_others(scene, empty())
    _OTHERS.update(key=key, v=v)
    return v


def conflicts(scene, name, index, nick, base, count, this_blend=False):
    """What a level of this .blend clashes with in the rest of the project (other .blends' sections and
    the user section): its name, level index, vis nickname, actor ids. [text] (empty: none). this_blend: also
    the actor id ranges of this .blend's other levels (actor_ids.blend_overlaps; the export only warns about those:
    an older .blend's levels keep their ids)."""
    u = _others_safe(scene)
    out = []
    if name in u["levels"]:
        out.append(f"level name '{name}' is also a level of '{u['levels'][name][0]}'")
    if index in u["indexes"] and u["indexes"][index] != name:
        out.append(f"level index {index} is also level '{u['indexes'][index]}'s")
    if nick and nick in u["nicks"] and u["nicks"][nick] != name:
        out.append(f"vis nickname '{nick}' is also level '{u['nicks'][nick]}'s")
    for b, n, ln in u["aids"]:
        if ln != name and base < b + max(n, 1) and b < base + max(count, 1):
            out.append(f"actor ids {base + 1}-{base + max(count, 1)} overlap level '{ln}'s ({b + 1}-{b + max(n, 1)}): "
                       "change Base Actor ID")
            break
    if this_blend:
        from .actor_ids import blend_overlaps
        out += blend_overlaps(scene, name, base, count)
    return out


# ── Scan Project ─────────────────────────────────────────────────────────────

def scan(scene=None):
    """What the install has that no section claims: custom levels in level-info.gc / their folders, the
    add-on's tagged lines in game.gp. Written to "found" (the user moves them to "user" or removes them).
    Returns the found dict."""
    from .export.paths import _data, _goal_src
    data = load()
    claimed = set()
    for sec in list((data.get("blends") or {}).values()) + [data.get("user") or {}]:
        claimed |= set((sec or {}).get("levels") or {})
    from .collections import _all_level_collections, level_name
    claimed |= {level_name(c) for c in _all_level_collections(scene or bpy.context.scene)}
    found = {"levels": {}, "custom_actors": []}
    try:
        li = (_goal_src() / "engine" / "level" / "level-info.gc").read_text(encoding="utf-8", errors="replace")
        part = li.split(";;;;; CUSTOM LEVELS", 1)[1] if ";;;;; CUSTOM LEVELS" in li else ""
        for m in re.finditer(r"\(define (\S+)\s+\(new 'static 'level-load-info(.*?)\(cons! \*level-load-list\*",
                             part, re.S):
            n = m.group(1)
            if n in claimed:
                continue
            idx = re.search(r":index (\d+)", m.group(2))
            nick = re.search(r":nickname '(\S+)", m.group(2))
            found["levels"][n] = {"index": int(idx.group(1)) if idx else None,
                                  "nick": nick.group(1) if nick else ""}
    except OSError:
        pass
    try:
        gp = (_goal_src() / "game.gp").read_text(encoding="utf-8", errors="replace")
        mine = set()
        for sec in (data.get("blends") or {}).values():
            mine |= set((sec or {}).get("custom_actors") or {})
        if scene is not None:
            from .custom_actors import clean as _c
            mine |= {_c(a.name) for a in getattr(scene, "og_custom_actors", ())}
        for m in re.finditer(r'\(build-actor "([^"]+)"[^\n]*custom-actor', gp):
            if m.group(1) not in mine:
                found["custom_actors"].append(m.group(1))
    except OSError:
        pass
    p = path()
    if p is not None:
        try:
            with _Lock(p):
                d = load(p)
                if not d.get("_unreadable"):
                    d["found"] = found
                    _write(p, d)
                    _CACHE.clear(); _DRAW.clear()
        except (OSError, TimeoutError) as e:
            _log(f"[project] scan not written: {e}")
    return found


# ── operators ─────────────────────────────────────────────────────────────────

class OG_OT_ProjectScan(bpy.types.Operator):
    """Write this .blend's section, and list in "found" the custom levels / custom actors on the install
    that no .blend's section (or the user section) claims"""
    bl_idname = "og.project_scan"
    bl_label = "Scan Project"

    def execute(self, ctx):
        if path() is None:
            self.report({"ERROR"}, "No OpenGOAL data folder set")
            return {"CANCELLED"}
        if not project_name(ctx.scene):
            self.report({"ERROR"}, "Save the .blend (or set Name in project) first")
            return {"CANCELLED"}
        record_blend(ctx.scene)
        f = scan(ctx.scene)
        n = len(f["levels"]) + len(f["custom_actors"])
        self.report({"INFO"}, f"Project file updated; {n} unclaimed item(s) in \"found\"" if n
                    else "Project file updated; nothing unclaimed")
        return {"FINISHED"}


class OG_OT_ProjectOpen(bpy.types.Operator):
    """Open the project file in the system's text editor"""
    bl_idname = "og.project_open"
    bl_label = "Open Project File"

    def execute(self, ctx):
        p = path()
        if p is None or not p.exists():
            self.report({"WARNING"}, "No project file yet (it is made at the first export / Scan Project)")
            return {"CANCELLED"}
        return bpy.ops.og.open_file(filepath=str(p))


class OG_OT_ProjectPartTables(bpy.types.Operator):
    """The sizes of the game's particle id tables (*part-id-table*, *part-group-id-table*): ids go up to the size
    - 1. Only bigger than the game's (3584 / 1024) when your engine's tables were enlarged. Saved in the project
    file's "user" section (every .blend of the project uses them)"""
    bl_idname = "og.project_part_tables"
    bl_label = "Particle Id Tables"
    parts: bpy.props.IntProperty(name="Particle id table size", min=PART_FLOOR + 1, max=1 << 20, default=PART_MAX,
                                 description="*part-id-table*'s size (the game's: 3584)")
    groups: bpy.props.IntProperty(name="Group id table size", min=GROUP_FLOOR + 1, max=1 << 20, default=GROUP_MAX,
                                  description="*part-group-id-table*'s size (the game's: 1024)")

    def invoke(self, ctx, event):
        if path() is None:
            self.report({"ERROR"}, "No OpenGOAL data folder set")
            return {"CANCELLED"}
        self.parts, self.groups = table_sizes()
        return ctx.window_manager.invoke_props_dialog(self, width=340)

    def draw(self, ctx):
        l = self.layout
        l.prop(self, "parts")
        l.prop(self, "groups")
        g = l.column(); g.enabled = False; g.scale_y = 0.7
        g.label(text="Bigger only if your engine's tables are bigger:", icon="INFO")
        g.label(text="change *part-id-table* / *part-group-id-table* in", icon="BLANK1")
        g.label(text="engine/gfx/sprite/sparticle/sparticle-launcher.gc to match", icon="BLANK1")
        if self.groups > GROUP_MAX:
            g.label(text=GROUP_POINTER_HINT, icon="BLANK1")

    def execute(self, ctx):
        if set_table_sizes(self.parts, self.groups) is None:
            self.report({"ERROR"}, "The project file couldn't be written")
            return {"CANCELLED"}
        return {"FINISHED"}


_DRAW: dict = {}


def _draw_data(scene, me):
    """(file, data) for the panel: looked at once every 2 s, not on every redraw (disk stats + a parse)."""
    key = (scene.name, me)
    if _DRAW.get("key") != key or time.monotonic() - _DRAW.get("t", -10) > 2.0:
        p = path()
        _DRAW.update(key=key, t=time.monotonic(), p=p, data=load(p) if p is not None and p.exists() else empty())
    return _DRAW["p"], _DRAW["data"]


def draw(layout, scene):
    """Project Settings: the name, the file, the other .blends (summary)."""
    ps = scene.og_project
    layout.prop(ps, "project_name")
    g = layout.column(); g.enabled = False; g.scale_y = 0.7
    me = project_name(scene)
    p, data = _draw_data(scene, me)
    g.label(text=f"This .blend: '{me or '(unsaved)'}' in {p.name if p else 'og-project.jsonc (no data folder)'}",
            icon="FILE_TEXT")
    oth = others(scene, data)
    for owner, sec in sorted(oth.items()):
        lv = sorted((sec.get("levels") or {}))
        g.label(text=f"{owner}: {', '.join(lv[:4]) or 'no level'}{' ...' if len(lv) > 4 else ''}", icon="BLANK1")
    if data.get("found", {}).get("levels") or data.get("found", {}).get("custom_actors"):
        r = layout.row(); r.alert = True
        r.label(text="Unclaimed levels / actors in \"found\" (open the file)", icon="ERROR")
    tp, tg = table_sizes(data)
    r = layout.row(align=True)
    r.label(text=f"Particle id tables: {tp} particles, {tg} groups"
                 + ("" if (tp, tg) == (PART_MAX, GROUP_MAX) else " (enlarged)"), icon="PARTICLES")
    r.operator("og.project_part_tables", text="", icon="PREFERENCES")
    if (tp, tg) != (PART_MAX, GROUP_MAX):
        g = layout.column(); g.enabled = False; g.scale_y = 0.7
        g.label(text="Change *part-id-table* / *part-group-id-table* in sparticle-launcher.gc to match", icon="INFO")
        if tg > GROUP_MAX:
            g.label(text=GROUP_POINTER_HINT, icon="BLANK1")
    # Database additions (the user section's "db_additions": every .blend of the project)
    r = layout.row(align=True)
    r.prop(ps, "db_additions")
    r.operator("og.reload_database", text="", icon="FILE_REFRESH")
    from .properties import draw_additions_status
    want = db_additions_path() if p is not None else None
    g = layout.column(); g.scale_y = 0.8
    draw_additions_status(g, str(want) if want else "")
    # the template shipped with the add-on: copy it, edit the copy, pick the copy here
    tpl = Path(__file__).parent / "database_additions_template.jsonc"
    b = layout.box().column(align=True); b.scale_y = 0.8
    b.label(text="Template: database_additions_template.jsonc, in the add-on's folder:", icon="INFO")
    r = b.row(align=True)
    r.label(text=str(tpl.parent))
    r.operator("og.open_folder", text="", icon="FILE_FOLDER").folder = str(tpl.parent)
    b.label(text="Copy it somewhere of your own, edit the copy and pick it above (updates replace the template)")
    r = layout.row(align=True)
    r.operator("og.project_scan", icon="VIEWZOOM")
    r.operator("og.project_open", icon="TEXT")


CLASSES = (OG_OT_ProjectScan, OG_OT_ProjectOpen, OG_OT_ProjectPartTables)
