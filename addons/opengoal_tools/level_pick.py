"""Level and vis nickname pickers (one text field with suggestions).

Every field naming a level or a vis nickname (checkpoint Load Level 0 / 1 and
Vis Nickname, load boundary Level 0 / 1 and the vis Nick, Level Settings > Sky
custom) is a text field: any text still works, its dropdown lists the known
ones, in this order (a name listed once, by the first source):
  this .blend's levels > other .blends' (og-project.jsonc) > the user section's
  > installed custom levels no section claims (level-info.gc after the CUSTOM
  LEVELS marker, Scan Project's "found") > the game's (odd ones last).
Level rows show the nickname, nickname rows the level in parentheses.

The level slots used to be dynamic enums: the file stored the item's position
in [self / none, <this .blend's levels>, custom] (+ a _custom text). The new
fields (og_cp_level0 ...) store their text in <prop>_v; until set they read the
old enum's value (legacy_value), and a file's old picks are copied into <prop>_v
when it is opened (migrate). The old keys are never changed by the migration
(older add-on versions still read them); setting a new field writes the old
keys too, setting an old one (scripts) makes the new field take its value.
"""
from __future__ import annotations

import os
import re
import time

import bpy
from bpy.app.handlers import persistent

from .collections import clean_level_name, level_name

MARK = ";;;;; CUSTOM LEVELS"
# vanilla levels nobody picks often: listed after the others
ODD = ("intro", "demo", "title", "halfpipe", "test-zone", "default-level")

# new field -> (old enum, old custom text, kind)
FIELDS = {
    "og_cp_level0": ("og_cp_lev0", "og_cp_lev0_custom", "cp0"),
    "og_cp_level1": ("og_cp_lev1", "og_cp_lev1_custom", "cp1"),
}
for _d in ("fwd", "bwd"):
    for _i in (0, 1):
        FIELDS[f"og_lb_{_d}_level{_i}"] = (f"og_lb_{_d}_lev{_i}", f"og_lb_{_d}_lev{_i}_custom", "lb")
del _d, _i
LEGACY = {v[0]: k for k, v in FIELDS.items()}          # old enum -> new field

# first rows of a level field's list
TOKENS = {
    "cp0": [("self", "this checkpoint's level")],
    "cp1": [("none", "no second level")],
    "lb": [("none", "no level (#f)"), ("self", "this boundary's level")],
    "sky": [],
}
PLACEHOLDER = {"cp0": "self", "cp1": "none", "lb": "none"}


def clean_level(s) -> str:
    """A typed level name as exported: lowercase, spaces -> dashes."""
    return clean_level_name(s)


# ── the old enums ────────────────────────────────────────────────────────────

def _raw(o, key):
    """The stored value of a bpy.props property (Blender 5: kept apart from the custom properties, in the
    system properties; 4.4: with them)."""
    f = getattr(o, "bl_system_properties_get", None)
    if f is not None:
        try:
            sp = f()
            if sp is not None and key in sp:
                return sp[key]
        except Exception:
            pass
    return o.get(key)


def _raw_set(o, key, value):
    f = getattr(o, "bl_system_properties_get", None)
    if f is not None:
        try:
            f(do_create=True)[key] = value
            return
        except Exception:
            pass
    o[key] = value


def legacy_items(kind, scene):
    """The old enum's identifiers, in order (properties._cp_lev0_items / _cp_lev1_items / _lb_level_items)."""
    levels = []
    if scene is not None:
        from .collections import _all_level_collections
        levels = [n for n in (level_name(c) for c in _all_level_collections(scene)) if n]
    head = {"cp0": ["self"], "cp1": ["none"], "lb": ["none", "self"]}[kind]
    return head + levels + ["custom"]


def legacy_value(o, prop, scene=None):
    """What the old enum + custom text of field `prop` gave (the old export's value before its clean-up):
    the item at the stored position (none stored: the first), the custom text for "custom", '' when the
    position is past the list (the old enum read '' then)."""
    legacy, custom, kind = FIELDS[prop]
    raw = _raw(o, legacy)
    idx = raw if isinstance(raw, int) else 0
    items = legacy_items(kind, scene if scene is not None else getattr(bpy.context, "scene", None))
    if not 0 <= idx < len(items):
        return ""
    v = items[idx]
    if v == "custom":
        return str(_raw(o, custom) or "")
    return v


def _mirror(o, prop, value):
    """The old keys follow a new value (older add-on versions read them): a listed level / token -> its
    position, anything else -> custom + the text."""
    legacy, custom, kind = FIELDS[prop]
    try:
        items = legacy_items(kind, getattr(bpy.context, "scene", None))
        v = clean_level(value)
        if v in items and v != "custom":
            _raw_set(o, legacy, items.index(v))
        else:
            _raw_set(o, legacy, len(items) - 1)
            _raw_set(o, custom, v)
    except Exception:
        pass                                    # (linked data: read only)


def getter(prop):
    key = prop + "_v"

    def get(self):
        v = self.get(key)
        if isinstance(v, str):
            return v
        try:
            return legacy_value(self, prop)
        except Exception:
            return ""
    return get


def setter(prop):
    key = prop + "_v"

    def set_(self, value):
        self[key] = str(value or "")
        _mirror(self, prop, value)
    return set_


def legacy_update(prop):
    """Update callback of an old enum / custom text: set from a script, the new field takes what the old
    pair now gives (read now, with the current levels: adding / renaming a level later no longer moves it)."""
    key = prop + "_v"

    def update(self, ctx):
        try:
            self[key] = legacy_value(self, prop, getattr(ctx, "scene", None))
        except Exception:
            try:
                if key in self:
                    del self[key]               # (the getter reads the old pair)
            except Exception:
                pass
    return update


def pick_value(o, prop):
    """Export value of a level field: "self" / "none" / a level name (cleaned); blank -> "none"."""
    return clean_level(getattr(o, prop, "") or "") or "none"


@persistent
def migrate(*_args):
    """Copy the old picks into the new fields (once per object: <prop>_v set). Each object is read with its
    own scene's levels (the context scene first); the old keys stay as they are."""
    try:
        scenes = list(bpy.data.scenes)
    except Exception:
        return 0
    cur = getattr(bpy.context, "scene", None)
    if cur in scenes:
        scenes.remove(cur)
        scenes.insert(0, cur)
    done, n = set(), 0
    for sc in scenes:
        for o in sc.objects:
            if o.name in done or o.library is not None:
                continue
            done.add(o.name)
            n += _migrate_obj(o, sc)
    _remember()
    return n


def _migrate_obj(o, sc):
    """migrate for one object (read with scene sc's levels): how many fields it took."""
    n = 0
    for prop, (legacy, _c, _k) in FIELDS.items():
        if prop + "_v" not in o and _raw(o, legacy) is not None:
            try:
                o[prop + "_v"] = legacy_value(o, prop, sc)
                n += 1
            except Exception:
                pass
    return n


_SEEN = {"count": -1, "ptrs": frozenset()}     # the objects at the last check (pointers)


def _remember():
    try:
        objs = bpy.data.objects
        _SEEN["ptrs"] = frozenset(o.as_pointer() for o in objs)
        _SEEN["count"] = len(objs)
    except Exception:
        _SEEN["count"] = -1


@persistent
def _on_depsgraph(scene, _depsgraph=None):
    """Objects appended / linked later from an older .blend (old pick, no <prop>_v): migrated too, only the new
    ones (O(1) until the object count changes)."""
    try:
        n = len(bpy.data.objects)
    except Exception:
        return
    if n == _SEEN["count"]:
        return
    if _SEEN["count"] >= 0:
        old = _SEEN["ptrs"]
        for o in bpy.data.objects:
            if o.library is None and o.as_pointer() not in old:
                _migrate_obj(o, scene)
    _remember()


def _init():
    try:
        migrate()
    except Exception:
        pass
    return None


# ── the sources ──────────────────────────────────────────────────────────────

_SRC = {"key": None, "check": 0.0, "v": None}
_RX_LEVEL = re.compile(r":name\s+'(\S+)\s+:visname\s+'(\S+)\s+:nickname\s+'(\S+)")
_RX_CP = re.compile(r"'continue-point\s+:name \"([^\"]+)\"")


def _stat(p):
    try:
        return os.path.getmtime(p) if p is not None and os.path.exists(p) else None
    except OSError:
        return None


def _parse_levels(txt):
    out, seen = [], set()
    for m in _RX_LEVEL.finditer(txt):
        n, nick = m.group(1), m.group(3)
        if n not in seen:
            seen.add(n)
            out.append((n, "" if nick in ("none", "#f") else nick))
    return out


def _db_levels():
    """The game's levels from the database (no level-info.gc): its "sub" entry is sunkenb (the engine name /
    visname: the level symbol the game loads)."""
    out = []
    try:
        from . import db
        for lv in db.levels():
            li = lv.get("load_info") or {}
            name = li.get("engine_name") or str(li.get("visname", "")).strip("'").replace("-vis", "") or lv.get("name")
            nick = str(li.get("nickname", "")).strip("'")
            if name:
                out.append((name, "" if nick in ("none", "#f") else nick))
    except Exception:
        pass
    return out


def _sources():
    """{"game", "installed": [(name, nick)], "game_cps", "installed_cps": [name], "found": [(name, nick)]} of the
    install (level-info.gc) and the project file's "found". Cached by the files' mtimes, checked at most every
    2 s (panels ask on every redraw)."""
    now = time.monotonic()
    if _SRC["v"] is not None and now - _SRC["check"] < 2.0:
        return _SRC["v"]
    _SRC["check"] = now
    try:
        from .export.paths import _level_info
        li = _level_info()
    except Exception:
        li = None
    try:
        from .project_file import path as _ppath
        pp = _ppath()
    except Exception:
        pp = None
    from . import db as _db
    key = (str(li), _stat(li), str(pp), _stat(pp), id(_db.DB))
    if _SRC["v"] is not None and key == _SRC["key"]:
        return _SRC["v"]
    v = {"game": [], "installed": [], "game_cps": [], "installed_cps": [], "found": []}
    if key[1] is not None:
        try:
            txt = li.read_text(encoding="utf-8", errors="replace")
            game, _m, custom = txt.partition(MARK)
            v["game"], v["installed"] = _parse_levels(game), _parse_levels(custom)
            v["game_cps"], v["installed_cps"] = _RX_CP.findall(game), _RX_CP.findall(custom)
        except OSError:
            pass
    if not v["game"]:
        v["game"] = _db_levels()
    # (test-zone, the game's sample custom level, sits after the marker: a game level all the same)
    v["game"] += [r for r in v["installed"] if r[0] in ODD and r[0] not in {g[0] for g in v["game"]}]
    v["installed"] = [r for r in v["installed"] if r[0] not in ODD]
    odd = [r for r in v["game"] if r[0] in ODD]
    v["game"] = [r for r in v["game"] if r[0] not in ODD] + sorted(odd, key=lambda r: ODD.index(r[0]))
    if key[3] is not None:
        try:
            from .project_file import load
            found = (load(pp).get("found") or {}).get("levels") or {}
            v["found"] = [(n, str((r or {}).get("nick") or "")) for n, r in sorted(found.items())
                          if isinstance(r, dict) or r is None]
        except Exception:
            pass
    _SRC.update(key=key, v=v)
    return v


def _this_blend():
    """[(name, nick)] of this .blend's levels (every scene)."""
    from .collections import _all_level_collections, _resolve_vis_nick
    out = []
    for sc in bpy.data.scenes:
        for c in _all_level_collections(sc):
            n = level_name(c)
            if n:
                out.append((n, _resolve_vis_nick(c)))
    return out


def _others(scene):
    """([(name, nick, owner)] of the other .blends, the same of the user section) (project file, cached)."""
    try:
        from .project_file import _others_safe
        lv = _others_safe(scene)["levels"]
    except Exception:
        return [], []
    blends, user = [], []
    for n, (owner, r) in sorted(lv.items()):
        row = (n, str((r or {}).get("nick") or ""), owner)
        (user if owner == "user" else blends).append(row)
    return blends, user


def level_refs(scene):
    """[(name, nick, source)] of every known level, each once, in the pickers' order."""
    src = _sources()
    blends, user = _others(scene)
    rows = [(n, k, "this .blend") for n, k in _this_blend()]
    rows += [(n, k, f"{o} .blend") for n, k, o in blends]
    rows += [(n, k, "user") for n, k, _o in user]
    rows += [(n, k, "installed") for n, k in src["installed"] + src["found"]]
    rows += [(n, k, "game") for n, k in src["game"]]
    out, seen = [], set()
    for n, k, s in rows:
        n = clean_level(n)
        if n and n not in seen:
            seen.add(n)
            out.append((n, k, s))
    return out


def nick_refs(scene):
    """[(nick, level, source)]: each nickname once (its first level)."""
    out, seen = [], set()
    for n, k, s in level_refs(scene):
        k = (k or "").strip().lower()
        if k and k not in ("none", "#f") and k not in seen:
            seen.add(k)
            out.append((k, n, s))
    return out


_KNOWN = {"src": None, "oth": None, "mine": None, "levels": frozenset(), "nicks": frozenset()}


def _known(scene):
    """(level names, nicknames) sets for the panels' notes: rebuilt only when a source changed (this .blend's
    levels, the project file's cached data, the install's: their cached objects are replaced when they
    change, compared by identity)."""
    try:
        from .project_file import _others_safe
        oth = _others_safe(scene)
    except Exception:
        oth = None
    src = _sources()
    mine = tuple(_this_blend())
    if src is not _KNOWN["src"] or oth is not _KNOWN["oth"] or mine != _KNOWN["mine"]:
        refs = level_refs(scene)
        _KNOWN.update(src=src, oth=oth, mine=mine, levels=frozenset(n for n, _k, _s in refs),
                      nicks=frozenset((k or "").strip().lower() for _n, k, _s in refs if k))
    return _KNOWN["levels"], _KNOWN["nicks"]


def known_level(scene, value):
    v = clean_level(value)
    return not v or v in ("self", "none") or v in _known(scene)[0]


def known_nick(scene, value):
    v = str(value or "").strip().lower()
    return not v or v in _known(scene)[1]


# ── search callbacks ─────────────────────────────────────────────────────────

_KEEP: dict = {}     # (the last lists: Blender reads the strings after the call)


def _filter(rows, edit_text, current):
    """Rows whose value or description holds the typed text; the whole list when nothing is typed or the
    text is the field's value (the dropdown just opened)."""
    t = (edit_text or "").strip().lower()
    if not t or t == str(current or "").strip().lower():
        return rows
    return [r for r in rows if t in r[0].lower() or t in r[1].lower()]


def level_search(prop, kind):
    """Search callback of a level field (kind: cp0 / cp1 / lb / sky): its tokens, then the known levels."""
    def search(self, ctx, edit_text):
        rows = list(TOKENS[kind])
        rows += [(n, f"{k} · {s}" if k else s) for n, k, s in level_refs(ctx.scene)]
        out = _filter(rows, edit_text, getattr(self, prop, ""))
        _KEEP[prop] = out
        return out
    return search


def nick_rows(scene):
    return [(k, f"({n}) · {s}") for k, n, s in nick_refs(scene)]


def nick_search(prop):
    """Search callback of a vis nickname field."""
    def search(self, ctx, edit_text):
        out = _filter(nick_rows(ctx.scene), edit_text, getattr(self, prop, ""))
        _KEEP[prop] = out
        return out
    return search


def checkpoint_rows(scene):
    """[(continue name, description)]: this .blend's checkpoints, the other .blends' (their exported records:
    og-project.jsonc "continue_points"), the installed custom levels', the game's."""
    from .collections import _all_level_collections, spawn_uid
    out, seen = [], set()

    def add(n, d):
        if n and n not in seen:
            seen.add(n)
            out.append((n, d))
    for col in _all_level_collections(scene):
        ln = level_name(col)
        for o in col.all_objects:
            if o.type == "EMPTY" and o.name.startswith("CHECKPOINT_") and not o.name.endswith("_CAM"):
                add(f"{ln}-{spawn_uid(o)}", f"{ln} (this .blend)")
    try:
        from .project_file import _others_safe
        lv = _others_safe(scene)["levels"]
    except Exception:
        lv = {}
    for owner_user in (False, True):
        for ln, (owner, r) in sorted(lv.items()):
            if (owner == "user") != owner_user:
                continue
            for cp in (r or {}).get("continue_points") or []:
                if isinstance(cp, str):
                    add(f"{ln}-{cp}", f"{ln} ({'user' if owner_user else owner + ' .blend'})")
    src = _sources()
    for n in src["installed_cps"]:
        add(n, "installed")
    for n in src["game_cps"]:
        add(n, "game")
    return out


# ── panels ───────────────────────────────────────────────────────────────────

def draw_note(layout, scene, owner, prop, nick=False):
    """A small grey line under a level / nickname field when its text isn't a known one (it still exports
    as typed)."""
    v = getattr(owner, prop, "")
    if (known_nick if nick else known_level)(scene, v):
        return
    r = layout.row()
    r.enabled = False
    r.scale_y = 0.7
    shown = str(v).strip().lower() if nick else clean_level(v)
    r.label(text=f"'{shown}' isn't a known {'vis nickname' if nick else 'level'} (exported as typed)",
            icon="INFO")


# ── register ─────────────────────────────────────────────────────────────────

def register():
    if migrate not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(migrate)
    if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)
    if not bpy.app.timers.is_registered(_init):
        bpy.app.timers.register(_init, first_interval=0.0)


def unregister():
    while migrate in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(migrate)
    while _on_depsgraph in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph)
    if bpy.app.timers.is_registered(_init):        # (a pending one would run on the unloaded module)
        bpy.app.timers.unregister(_init)
    _SEEN["count"] = -1
