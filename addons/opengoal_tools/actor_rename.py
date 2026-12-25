"""Links follow renames, "Actor linked on N entities", and the Rename Actors tools (Object Controls).

Links, volume links and fields store the target's object name. When an actor, a camera (and its helpers), a
checkpoint, a nav-mesh or a helper empty is renamed (F2, the Outliner, the add-on's tools), every reference to the
old name gets the new one; the objects named after it follow (waypoints <actor>_wp_NN, previews <actor>_preview,
helpers <name>_CAM / _ALIGN / _PIVOT / _LOOKAT, PATH_<actor>_<lump> curves, MOVIEPOS_<actor>_NN), and so do custom
lump rows typed with the old game name (<nick>-<etype>-<n>). GOAL code texts that mention it are only reported.

How a rename is seen: each tracked object's last known name is its hidden "_og_name" property (written only when a
rename is followed: loading a file writes nothing), else the name it had at load / when first seen (by session uid:
kept through undo). check() compares them: one pass over the objects, run only when something may have been renamed
(msgbus on Object.name, the active object's name differing in a depsgraph update, objects added / deleted), at
export, and after undo / redo.
"""
from __future__ import annotations

import re

import bpy
from bpy.props import BoolProperty, StringProperty

from .collections import actor_etype, is_actor, is_waypoint
from .export.paths import log

STAMP = "_og_name"                                   # the object's last followed name (hidden custom property)
HELPERS = ("_CAM", "_ALIGN", "_PIVOT", "_LOOKAT")    # (object_sync.HELPERS)
_NOT_REFS = frozenset((STAMP, "og_import_name"))     # string properties that aren't references to another object
_OWNED = frozenset(("og_waypoint_for", "og_movie_pos_for"))   # a helper's owner: not a link (Actor linked on)
_SUFFIX_RE = re.compile(r"[a-z0-9-]+")
_NAME_MAX = 63                                       # Blender's object name length (bytes)

_BASE = {"built": False, "names": {}}   # session uid -> name (objects without a stamp: at load / when first seen)
_ST = {"count": -1}                     # objects in the file at the last depsgraph update
_NOTES: dict = {}                       # object name -> warning shown in its Entity Links panel


# ── what is tracked ─────────────────────────────────────────────────────────

def _tracked(o):
    """Objects whose name other objects store: empties (actors, checkpoints, helpers, DEST_, picked empties ...),
    cameras, nav-meshes. Not waypoints (lists hold them by pointer) or previews."""
    if o.library is not None:
        return False
    t = o.type
    if t == "EMPTY" or t == "CAMERA":
        return not (is_waypoint(o.name) or o.get("og_preview_mesh") or o.get("og_waypoint_preview_mesh"))
    return t == "MESH" and bool(o.get("og_navmesh") or o.name.startswith("NAVMESH_"))


def _uid(o):
    return getattr(o, "session_uid", 0) or o.as_pointer()


def _old(o):
    """The name the references know this object by (None: never seen yet)."""
    s = o.get(STAMP)
    return s if isinstance(s, str) else _BASE["names"].get(_uid(o))


def _stamp(o):
    if o.get(STAMP) != o.name:
        o[STAMP] = o.name


def note_name(o):
    """o was just named by the add-on (a copy's new name ...): not a rename for the links to follow."""
    if isinstance(o.get(STAMP), str):
        _stamp(o)                    # (a copy carries its source's stamp)
    else:
        _BASE["names"][_uid(o)] = o.name


def build_base():
    """The names the tracked objects have now (file load): what a later rename is compared with."""
    _BASE["names"] = {_uid(o): o.name for o in bpy.data.objects
                      if _tracked(o) and not isinstance(o.get(STAMP), str)}
    _BASE["built"] = True


# ── following a rename ──────────────────────────────────────────────────────

def _helper_suffix(name):
    return next((s for s in HELPERS if name.endswith(s)), None)


def _wp_cut(name):
    """Where a waypoint's suffix starts (<actor>_wp_NN, <actor>_wp_<path>_NN, old _wpb_), -1 for other names."""
    i = [k for k in (name.find("_wp_"), name.find("_wpb_")) if k > 0]
    return min(i) if i else -1


def _short(name):
    """The name without ACTOR_ (PATH_<it>_<lump>, MOVIEPOS_<it>_NN)."""
    return name[len("ACTOR_"):] if name.startswith("ACTOR_") else name


def _path_objects(o):
    out = [s.obj for s in getattr(o, "og_waypoint_sources", ()) if s.obj is not None]
    for x in getattr(o, "og_extra_paths", ()):
        out += [s.obj for s in x.sources if s.obj is not None]
    return out


def _derived(mapping):
    """[(object, wanted name)] of the objects named after a renamed one."""
    objs = bpy.data.objects
    out, seen = [], set()

    def add(x, want):
        if x is not None and x.library is None and x not in seen and x.name != want:
            seen.add(x)
            out.append((x, want))
    for old, new in mapping.items():
        if _helper_suffix(old) is None:
            for suf in HELPERS:
                add(objs.get(old + suf), new + suf)
        o = objs.get(new)
        if o is None:
            continue
        for c in o.children:
            if (c.get("og_preview_mesh") or c.get("og_waypoint_preview_mesh")) and c.name.startswith(old + "_preview"):
                add(c, new + c.name[len(old):])
            elif c.get("og_preview_mesh") and c.name.startswith("PREVIEW_" + old):   # (a custom actor's preview)
                add(c, "PREVIEW_" + new + c.name[len("PREVIEW_" + old):])
        po, pn = f"PATH_{_short(old)}_", f"PATH_{_short(new)}_"
        for c in _path_objects(o):
            if c.type == "CURVE" and c.name.startswith(po):
                add(c, pn + c.name[len(po):])
        mo, mn = f"MOVIEPOS_{_short(old)}_", f"MOVIEPOS_{_short(new)}_"
        for s in getattr(o, "og_movie_pos", ()):
            if s.obj is not None and s.obj.name.startswith(mo):
                add(s.obj, mn + s.obj.name[len(mo):])
    for x in objs:                   # waypoints: one pass for every renamed actor
        i = _wp_cut(x.name)
        if i > 0 and x.name[:i] in mapping and not (x.get("og_preview_mesh") or x.get("og_waypoint_preview_mesh")):
            add(x, mapping[x.name[:i]] + x.name[i:])
    return out


def _rename_together(pairs):
    """[(object, name)] renamed through temporary names (two objects can swap names). {old: name it got}."""
    olds = [o.name for o, _n in pairs]
    for i, (o, _n) in enumerate(pairs):
        o.name = f"__og_rename_{i}__"
    for o, n in pairs:
        o.name = n
    return {old: o.name for old, (o, _n) in zip(olds, pairs)}


def _game_names(full, scene):
    """{old game name: new game name} of the renamed actors (the 'name lump: <nick>-<etype>-<n>)."""
    out = {}
    for old, new in full.items():
        if is_actor(old) and is_actor(new):
            pre = _level_prefix(bpy.data.objects.get(new), scene)   # the actor's own level's nick
            g0, g1 = _lump_name(old, pre), _lump_name(new, pre)
            if g0 != g1:
                out[g0] = g1
    return out


def _level_prefix(o, scene):
    """actor_name_prefix of the level o is in ("<nick>-" or ""); the active level's without one."""
    from .collections import actor_name_prefix, _resolve_vis_nick
    from .level_switch import level_of
    col = level_of(scene, o) if o is not None else None
    if col is None:
        return actor_name_prefix(scene)
    return _resolve_vis_nick(col) + "-" if bool(col.get("og_actor_name_nick", True)) else ""


def _lump_name(obj_name, prefix):
    """collections.actor_lump_name with a given level prefix."""
    parts = obj_name.split("_", 2)
    if len(parts) < 3 or parts[0] != "ACTOR":
        return obj_name
    return f"{prefix}{parts[1]}-{parts[2]}"


def _token_re(names):
    alts = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    return re.compile(rf"(?<![\w\-])({alts})(?![\w\-])")


def apply_renames(mapping, scene=None):
    """mapping {old name: new name} of objects already renamed: their helpers / waypoints / previews / path
    curves / movie positions take the new name, and every reference follows (actor and volume links, string
    properties, custom lump rows, the window manager's lists). Returns the warnings (GOAL code texts that
    mention an old game name)."""
    return _apply(mapping, scene)[1]


def _apply(mapping, scene=None):
    """apply_renames: ({old: new} with the objects that followed, warnings)."""
    mapping = {a: b for a, b in mapping.items() if a and b and a != b}
    if not mapping:
        return {}, []
    scene = scene or bpy.context.scene
    derived = _derived(mapping)
    full = dict(mapping)
    full.update(_rename_together(derived))
    for old, new in full.items():
        log(f"[rename] {old} -> {new}")
    games = _game_names(full, scene)
    rx = _token_re(games) if games else None
    from .export.volumes import _rename_vol_for_links
    vols = []
    for x in bpy.data.objects:
        if x.library is not None:
            continue
        for e in getattr(x, "og_actor_links", ()):
            t = full.get(e.target_name)
            if t is not None:
                e.target_name = t
        hit = False
        for e in getattr(x, "og_vol_links", ()):
            t = full.get(e.target_name)
            if t is not None:
                e.target_name = t
                hit = True
        if hit:
            vols.append(x)
        for k in list(x.keys()):
            if k in _NOT_REFS:
                continue
            v = x[k]
            if isinstance(v, str) and v in full:
                x[k] = full[v]
        if rx is not None:
            for r in getattr(x, "og_lump_rows", ()):
                nv = rx.sub(lambda m: games[m.group(1)], r.value)
                if nv != r.value:
                    r.value = nv
    for v in vols:
        if v.type == "MESH" and v.name.startswith("VOL_"):
            _rename_vol_for_links(v)          # (VOL_<target>)
    _follow_ui_state(full)
    for new in full.values():
        x = bpy.data.objects.get(new)
        if x is not None and (_tracked(x) or STAMP in x):
            _stamp(x)
    for old in mapping:
        _NOTES.pop(old, None)
    warns = []
    if rx is not None:
        for t in bpy.data.texts:
            if t.library is None:
                for g in sorted({m.group(1) for m in rx.finditer(t.as_string())}):
                    warns.append(f"Text '{t.name}' mentions {g} (now {games[g]}): not changed, edit it if needed")
    _after_change()
    return full, warns


def _follow_ui_state(full):
    """Names held by the window manager (Link Actors top slot, Edit order list, particle preview) and the
    audit's results."""
    for wm in bpy.data.window_managers:
        if getattr(wm, "og_link_top", "") in full:
            wm.og_link_top = full[wm.og_link_top]
        pv = getattr(wm, "og_part_preview", None)
        if pv is not None and pv.actor in full:
            pv.actor = full[pv.actor]
        lo = getattr(wm, "og_link_order", None)
        for it in (lo.items if lo is not None else ()):
            if it.actor_name in full:
                it.actor_name = full[it.actor_name]
    for sc in bpy.data.scenes:
        for r in getattr(sc, "og_audit_results", ()):
            if r.obj_name in full:
                r.obj_name = full[r.obj_name]


def _after_change():
    """Names changed outside a depsgraph edit: the add-on's caches and the sidebars."""
    try:
        from . import object_sync
        if object_sync._STATE["count"] >= 0:
            object_sync._STATE["objs"] = object_sync._tracked()      # (pointer -> name: the new names)
        from .custom_actors import bump
        bump()
        RGEN[0] += 1
        from .required import mark_dirty, _redraw_sidebars
        mark_dirty()
        _redraw_sidebars()
    except Exception as e:
        log(f"[rename] caches: {e}")


def rename_objects(moves, scene=None):
    """{object: new name}: renamed together (two may swap names), then the links follow (apply_renames).
    Returns ({old: new name} with the objects that followed, warnings)."""
    pairs = [(o, n) for o, n in moves.items() if o is not None and n and o.name != n]
    if not pairs:
        return {}, []
    return _apply(_rename_together(pairs), scene)


def _type_warnings(moved):
    """F2 renames that change an actor's type part or drop ACTOR_: the links still follow, with a warning."""
    out = []
    for old, new in moved.items():
        et0 = actor_etype(old)
        if et0 is None:
            continue
        et1 = actor_etype(new)
        if et1 is None:
            msg = (f"{new} (was {old}) isn't named ACTOR_<type>_<name> any more: it's no longer exported as an "
                   f"actor (its links still follow)")
        elif et1 != et0:
            msg = (f"{new} (was {old}): the type part changed ({et0} -> {et1}); its settings and preview are "
                   f"still the {et0} ones (its links still follow)")
        else:
            continue
        out.append(msg)
        _NOTES[new] = msg
    return out


def check(push=False, report=False):
    """Follow the renames done since the last check (F2, the Outliner, scripts). push: an undo step after it
    (from a timer); report: warnings in the status bar too. Returns ({old: new}, warnings)."""
    if not _BASE["built"]:
        build_base()
        return {}, []
    names = _BASE["names"]
    found = []
    for o in bpy.data.objects:
        if o.library is not None:
            continue
        s = o.get(STAMP)
        if not isinstance(s, str):
            if not _tracked(o):
                continue
            u = _uid(o)
            s = names.get(u)
            if s is None:
                names[u] = o.name                 # (new: from now on known by this name)
                continue
        if s != o.name:
            found.append((o, s))
    if not found:
        return {}, []
    renamed = {o for o, _s in found}
    moved = {}
    for o, old in found:
        other = bpy.data.objects.get(old)
        if other is not None and other is not o and other not in renamed and _old(other) == old:
            _stamp(o)                             # a copy (Shift+D ...): its own name from now on
            continue
        moved[old] = o.name
    if not moved:
        return {}, []
    warns = _type_warnings(moved)
    warns += apply_renames(moved)
    for o in renamed:
        if o.name in moved.values():
            _stamp(o)                             # (also one apply_renames doesn't track any more: ACTOR_ dropped)
    for w in warns:
        log(f"[rename] {w}")
    if report and warns:
        _report(warns)
    if push:
        from .object_sync import _undo_push
        _undo_push("OpenGOAL: links follow rename")
    return moved, warns


def _report(lines):
    """The warnings in the status bar / Info editor (check() runs in a timer: no operator of its own)."""
    try:
        wm = bpy.context.window_manager
        win = wm.windows[0] if wm is not None and wm.windows else None
        if win is None:
            return
        with bpy.context.temp_override(window=win, screen=win.screen):
            bpy.ops.og.rename_report(message="\n".join(lines))
    except Exception as e:
        log(f"[rename] report: {e}")


def note_for(name):
    """The warning of an F2 rename of this object (its Entity Links panel), or ""."""
    return _NOTES.get(name, "")


# ── who links to an object ──────────────────────────────────────────────────

def referrers(scene):
    """{target name: [(source name, kind, detail)]}: actor links ("link", lump key), volume links ("volume", ""),
    string fields of actors and cameras ("field", key). One scan per edit (selected._scan_cached), not per redraw."""
    from .panels.selected import _scan_cached

    def scan():
        out = {}
        for o in scene.objects:
            n = o.name
            if is_actor(o):
                for e in o.og_actor_links:
                    if e.target_name:
                        out.setdefault(e.target_name, []).append((n, "link", e.lump_key))
            elif o.type == "MESH" and n.startswith("VOL_"):
                for e in o.og_vol_links:
                    if e.target_name:
                        out.setdefault(e.target_name, []).append((n, "volume", ""))
                continue
            elif o.type != "CAMERA":
                continue
            for k in o.keys():
                if k in _NOT_REFS or k in _OWNED or k.startswith("_"):
                    continue
                v = o[k]
                if isinstance(v, str) and v and v != n:
                    out.setdefault(v, []).append((n, "field", k))
        return out
    return _scan_cached(("actor_refs", scene.name), scan)


# ── Rename Actors tools (Object Controls) ───────────────────────────────────

def split_actor(name):
    """("ACTOR_<etype>_", the rest) of an actor name."""
    p = name.split("_", 2)
    return f"{p[0]}_{p[1]}_", p[2]


def suffix_error(s):
    """Why s can't be the part after ACTOR_<etype>_ ("" when it can): like the game's names."""
    if not s:
        return "the name after the type can't be empty"
    if not _SUFFIX_RE.fullmatch(s):
        bad = "".join(sorted({c for c in s if not _SUFFIX_RE.fullmatch(c)}))
        return f"only lowercase letters, digits and '-' (like the game's names), not '{bad}'"
    return ""


def rename_error(moves):
    """Why these renames ({object: new name}) can't be done ("" when they can)."""
    seen = {}
    for o, n in moves.items():
        if not is_actor(n):
            return f"{n}: not an actor name"
        e = suffix_error(split_actor(n)[1])
        if e:
            return f"{o.name} → {n}: {e}"
        if len(n.encode("utf-8")) > _NAME_MAX:
            return f"{n}: longer than Blender's {_NAME_MAX} characters"
        if n in seen:
            return f"{seen[n]} and {o.name} would both be named {n}"
        seen[n] = o.name
        x = bpy.data.objects.get(n)
        if x is not None and x is not o and (x not in moves or moves[x] == x.name):
            return f"{n} is already the name of another object"
    return ""


def selected_actors(ctx):
    return [o for o in ctx.selected_objects if o.library is None and is_actor(o)]


def single_target(ctx):
    """Rename Single Actor's actor: the active one, else the only selected one."""
    act = ctx.view_layer.objects.active
    if act is not None and act.library is None and is_actor(act):
        return act
    sel = selected_actors(ctx)
    return sel[0] if len(sel) == 1 else None


def auto_rename_plan(scene, objs):
    """{object: new name} of Auto Rename: per type, the objects in name order get ACTOR_<etype>_<n> numbered like
    spawning: from the number of the type's other actors in the level, then the first free number. A type whose
    actors use 4-digit numbers (older platforms: 0003) keeps them."""
    from .collections import _level_objects, next_actor_name
    from .object_tools import _natural
    by = {}
    for o in objs:
        et = actor_etype(o)
        if et:
            by.setdefault(et, []).append(o)
    sel = set(objs)
    level = [o for o in _level_objects(scene, exclude_no_export=False) if is_actor(o)]
    freed = {o.name for o in objs}
    out = {}
    for et, lst in by.items():
        lst.sort(key=lambda o: _natural(o.name))
        mine = [o for o in level if actor_etype(o) == et]
        n = sum(1 for o in mine if o not in sel)
        taken = set()
        for o in lst:
            name = next_actor_name(scene, et, n, taken, freed)     # (numbered as spawning would: no padding)
            taken.add(name)
            n = int(name.rsplit("_", 1)[1]) + 1
            out[o] = name
    return out


def find_replace_plan(objs, find, replace, use_regex):
    """({object: new name}, error) of Find and Replace on the part after ACTOR_<etype>_ (unchanged ones left
    out)."""
    from .object_tools import _natural
    if not find:
        return {}, "Type the text to find"
    rx = None
    if use_regex:
        try:
            rx = re.compile(find)
        except re.error as e:
            return {}, f"Not a valid regular expression: {e}"
    out = {}
    for o in sorted(objs, key=lambda o: _natural(o.name)):
        pre, suf = split_actor(o.name)
        try:
            ns = rx.sub(replace, suf) if rx is not None else suf.replace(find, replace)
        except (re.error, IndexError) as e:
            return {}, f"Replace with: {e}"
        if ns != suf:
            out[o] = pre + ns
    return out, rename_error(out)


def _cached_find_replace(ctx, acts):
    """find_replace_plan for the panel, as names ([(old, new)], error): worked out again only after an edit or
    another selection / text."""
    from .panels.selected import _scan_cached
    s = ctx.scene.og_rename
    key = ("rename_fr", s.find, s.replace, s.use_regex, tuple(o.name for o in acts))

    def plan():
        moves, err = find_replace_plan(acts, s.find, s.replace, s.use_regex)
        return [(o.name, n) for o, n in moves.items()], err
    return _scan_cached(key, plan)


def _done_report(op, mapping, warns, what):
    n = len(mapping)
    for w in warns:
        op.report({"WARNING"}, w)
    op.report({"INFO"}, f"{what}: {n} object(s) renamed, links followed" if n else f"{what}: nothing to rename")


class OGRenameSettings(bpy.types.PropertyGroup):
    find: StringProperty(name="Find", default="",
                         description="Text to find in the selected actors' names, after ACTOR_<type>_")
    replace: StringProperty(name="Replace", default="",
                            description="What it becomes (lowercase letters, digits and '-' only, like the game's "
                                        "names)")
    use_regex: BoolProperty(name="Regular expression", default=False,
                            description="Find is a regular expression (Python re); Replace can use \\1 ... "
                                        "for its groups")


class OG_OT_SelectAllActors(bpy.types.Operator):
    """Select every actor of the active level (only them; waypoints, previews and other objects are deselected)"""
    bl_idname = "og.select_all_actors"
    bl_label = "Select All Actors"
    bl_options = {"REGISTER", "UNDO"}
    og_ui_only = True               # (a selection change)

    @classmethod
    def poll(cls, ctx):
        return ctx.mode == "OBJECT"

    def execute(self, ctx):
        from .collections import _level_objects, _active_level_col
        if _active_level_col(ctx.scene) is None:
            self.report({"WARNING"}, "No level in this file")
            return {"CANCELLED"}
        vl = ctx.view_layer
        objs = [o for o in _level_objects(ctx.scene, exclude_no_export=False)
                if is_actor(o) and o.name in vl.objects and o.visible_get(view_layer=vl)]
        for o in list(ctx.selected_objects):
            o.select_set(False)
        for o in objs:
            o.select_set(True)
        if objs and vl.objects.active not in objs:
            vl.objects.active = objs[0]
        self.report({"INFO"}, f"{len(objs)} actor(s) selected")
        return {"FINISHED"}


class OG_OT_ActorAutoRename(bpy.types.Operator):
    """Rename the selected actors ACTOR_<type>_<n>, numbered like newly spawned ones (counting up from the
    type's other actors), in name order: anything else in their names goes. Links follow"""
    bl_idname = "og.actor_auto_rename"
    bl_label = "Auto Rename"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, ctx):
        return ctx.mode == "OBJECT" and any(is_actor(o) for o in ctx.selected_objects)

    def execute(self, ctx):
        moves = {o: n for o, n in auto_rename_plan(ctx.scene, selected_actors(ctx)).items() if o.name != n}
        err = rename_error(moves)
        if err:
            self.report({"ERROR"}, err)
            return {"CANCELLED"}
        mapping, warns = rename_objects(moves, ctx.scene)
        _done_report(self, {o: n for o, n in moves.items()}, warns, "Auto Rename")
        return {"FINISHED"}


class OG_OT_ActorFindReplace(bpy.types.Operator):
    """Find and replace in the selected actors' names, after ACTOR_<type>_ (Object Controls > Rename Actors
    settings). Links follow"""
    bl_idname = "og.actor_find_replace"
    bl_label = "Find and Replace"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, ctx):
        return ctx.mode == "OBJECT" and bool(ctx.scene.og_rename.find) and any(is_actor(o) for o in ctx.selected_objects)

    def execute(self, ctx):
        s = ctx.scene.og_rename
        moves, err = find_replace_plan(selected_actors(ctx), s.find, s.replace, s.use_regex)
        if err:
            self.report({"ERROR"}, err)
            return {"CANCELLED"}
        if not moves:
            self.report({"INFO"}, f"'{s.find}' isn't in the selected actors' names")
            return {"CANCELLED"}
        _m, warns = rename_objects(moves, ctx.scene)
        _done_report(self, moves, warns, "Find and Replace")
        return {"FINISHED"}


class OG_OT_ActorRenameSingle(bpy.types.Operator):
    """Rename the active actor: the part after ACTOR_<type>_ (links follow)"""
    bl_idname = "og.actor_rename_single"
    bl_label = "Rename Actor"
    bl_options = {"REGISTER", "UNDO"}

    suffix: StringProperty(name="Name", default="", options={"SKIP_SAVE"},
                           description="The part after ACTOR_<type>_: lowercase letters, digits and '-' only")

    @classmethod
    def poll(cls, ctx):
        return ctx.mode == "OBJECT" and single_target(ctx) is not None

    def invoke(self, ctx, event):
        o = single_target(ctx)
        if o is None:
            return {"CANCELLED"}
        self.suffix = split_actor(o.name)[1]
        return ctx.window_manager.invoke_props_dialog(self, title="Rename Actor")

    def draw(self, ctx):
        o = single_target(ctx)
        row = self.layout.row(align=True)
        row.label(text=split_actor(o.name)[0] if o is not None else "ACTOR_?_")
        row.prop(self, "suffix", text="")
        err = suffix_error(self.suffix)
        if err:
            r = self.layout.row(); r.alert = True
            r.label(text=err, icon="ERROR")

    def execute(self, ctx):
        o = single_target(ctx)
        if o is None:
            self.report({"ERROR"}, "Select an actor")
            return {"CANCELLED"}
        new = split_actor(o.name)[0] + self.suffix
        if new == o.name:
            return {"CANCELLED"}
        err = rename_error({o: new})
        if err:
            self.report({"ERROR"}, err)
            return {"CANCELLED"}
        old = o.name
        _m, warns = rename_objects({o: new}, ctx.scene)
        for w in warns:
            self.report({"WARNING"}, w)
        self.report({"INFO"}, f"{old} renamed {o.name}, links followed")
        return {"FINISHED"}


class OG_OT_RenameReport(bpy.types.Operator):
    """Show the warnings of a rename the links followed (status bar / Info editor)"""
    bl_idname = "og.rename_report"
    bl_label = "Rename Warnings"
    bl_options = {"INTERNAL"}
    og_ui_only = True

    message: StringProperty(options={"SKIP_SAVE"})

    def execute(self, ctx):
        for line in self.message.split("\n"):
            if line:
                self.report({"WARNING"}, line)
        return {"FINISHED"}


CLASSES = (OGRenameSettings, OG_OT_SelectAllActors, OG_OT_ActorAutoRename, OG_OT_ActorFindReplace,
           OG_OT_ActorRenameSingle, OG_OT_RenameReport)


# ── signals ─────────────────────────────────────────────────────────────────

def _deferred():
    try:
        check(push=True, report=True)
    except Exception as e:
        log(f"[rename] check: {e}")
    return None


RGEN = [0]      # bumped on every object rename signal (and object count change): name caches' key


def _schedule(*_a):
    RGEN[0] += 1
    if not bpy.app.timers.is_registered(_deferred):
        bpy.app.timers.register(_deferred, first_interval=0.0)


@bpy.app.handlers.persistent
def _on_depsgraph(scene, depsgraph):
    """O(1) per update: objects added / deleted (new ones get known), or the active object (F2) renamed."""
    n = len(bpy.data.objects)
    if n != _ST["count"]:
        _ST["count"] = n
        _schedule()
        return
    o = getattr(bpy.context, "active_object", None)
    if o is not None and o.library is None:
        old = _old(o)
        if old is not None and old != o.name:
            _schedule()


_MSGBUS_OWNER = object()


def subscribe():
    bpy.msgbus.clear_by_owner(_MSGBUS_OWNER)
    bpy.msgbus.subscribe_rna(key=(bpy.types.Object, "name"), owner=_MSGBUS_OWNER, args=(), notify=_schedule)


@bpy.app.handlers.persistent
def _on_load(*_a):
    _NOTES.clear()
    _ST["count"] = -1
    build_base()
    subscribe()                      # (msgbus subscriptions are cleared on file load)


@bpy.app.handlers.persistent
def _on_undo(*_a):
    """Undo back to a renamed state whose links hadn't followed yet: they follow again (no undo step here)."""
    try:
        check()
    except Exception as e:
        log(f"[rename] undo: {e}")


def _init():
    if not _BASE["built"]:
        build_base()
    return None


_HANDLERS = lambda: ((bpy.app.handlers.depsgraph_update_post, _on_depsgraph), (bpy.app.handlers.load_post, _on_load),
                     (bpy.app.handlers.undo_post, _on_undo), (bpy.app.handlers.redo_post, _on_undo))


def register():
    for hl, f in _HANDLERS():
        if f not in hl:
            hl.append(f)
    subscribe()
    bpy.app.timers.register(_init, first_interval=0.0)     # (bpy.data can't be read during register)


def unregister():
    for hl, f in _HANDLERS():
        if f in hl:
            hl.remove(f)
    bpy.msgbus.clear_by_owner(_MSGBUS_OWNER)
    for f in (_deferred, _init):                   # (a pending one would run on the unloaded module)
        if bpy.app.timers.is_registered(f):
            bpy.app.timers.unregister(f)
