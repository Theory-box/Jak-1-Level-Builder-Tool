"""Custom cell animations (the power cell flying out of an actor, like the game's race ring / happy
plant movies): the Cell animation custom actor template, its rigs and export, the picker for an
actor's cell animation and what a level needs to play one.

How the game plays them (collectables.gc fuel-cell-init-as-clone, generic-obs.gc clone-anim,
joint.gc joint-control-remap!): a parent process plays an animation <ag>-<key> and the cell (a
fuel-cell clone) plays fuel-cell-<key> from the fuel-cell art group at the same frame, from the
parent's position / rotation. The template has ONE rig (the actor's armature, Make Cell Rig): a still
'root' bone, an optional 'camera' bone under it (Make Camera Rig: the shot while it plays) and the fuel
cell's own skeleton (prejoint, main, piece1-4, orbit, orbitEND and its 'camera' joint, named cell-camera
in Blender) at the game's bind pose. The user animates main (the cell), the rig's Open / close value
(custom property og_cell_open, keyable: 0 closed .. 1 open; drivers slide the 4 shell pieces away from
the centre) and the camera bone; each NLA track is an animation. The export splits it in two glbs:
  - <name> (the parent): root + camera only, animations <name>-<name>-<track>;
  - <name>-cell (build-actor :master-art-group "fuel-cell"): the 9 cell joints in the fuel cell's order
    (cell-camera back to 'camera'), animations fuel-cell-<name>-<track>, the open / close baked: the
    game links them into the fuel-cell art group's free slots while one plays (lt-cell-play).
Both are glTF exports of the same rig and tracks (the other bones taken out of each glb: keep_joints), so
their animations are the same frames.

A field of type "cell_anim" (DB) stores on the object:
    <key>_actor   the Cell animation custom actor's name
    <key>_anim    its animation (track)
    <key>_give    the cell given to Jak at the end (else it stays where it lands, collectable)
and exports the lumps cell-sg (the skeleton group symbol, defined in lt-cell-groups.gc, GAME.CGO),
cell-movie (the parent animation; not cell-anim: the race ring's own choice), cell-ag, cell-end (where the
animation leaves the cell, measured at the actor's export)
and cell-flags (subtypes/cell-play.gc).
"""
from __future__ import annotations

import json
import math
import struct
import threading

import bpy
from bpy.props import EnumProperty, FloatProperty, StringProperty

from . import db as _db

ROOT_BONE = "root"                 # the rig's still parent bone (as the Camera animation rig's)
SHOT_BONE = "camera"               # the shot (custom_actors.CAM_BONE, Make Camera Rig): the parent glb's 'camera'
OPEN_PROP = "og_cell_open"         # the rig's Open / close value (0 closed .. 1 open)
OPEN_DIST = 0.7                    # m each shell piece slides at 1 (open; Kuitar: 0.2 was a third / a fourth of the game's)
BONE_LEN = 0.1
CELL_JOINTS = ("prejoint", "main", "piece1", "piece2", "piece3", "piece4", "orbit", "orbitEND", "camera")
CELL_CAM = "cell-camera"           # the fuel cell's own 'camera' joint in the rig (the shot has the name 'camera')
GAME_NAME = {CELL_CAM: "camera"}   # rig bone -> the cell glb's joint name


def _bone(joint):
    return CELL_CAM if joint == "camera" else joint


CELL_BONES = tuple(_bone(j) for j in CELL_JOINTS)              # the rig's cell bones, in the fuel cell's order
CELL_PARENT = {"prejoint": None, "main": "prejoint", "piece1": "main", "piece2": "main", "piece3": "main",
               "piece4": "main", "orbit": "prejoint", "orbitEND": "orbit", CELL_CAM: "prejoint"}
PARENT_BONES = (ROOT_BONE, SHOT_BONE)                          # the parent glb's joints
PIECES = ("piece1", "piece2", "piece3", "piece4")
MASTER = "fuel-cell"
_ID3 = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
# fuel-cell-lod0's inverse bind matrices (the game's, REPL 2026-12-20): rotation rows, translation in game units
# (4096 / m); the joints not listed are identity
_IBM = {
    "piece1": (_ID3, (0.0, -548.98, 0.0)),
    "piece2": (((1.0, 0.0, 0.0), (0.0, 0.9394, 0.3426), (0.0, -0.3426, 0.9394)), (0.0708, -4.9438, 548.9621)),
    "piece3": (((-0.5044, 0.2623, -0.8226), (-0.0594, -0.9610, -0.2700), (-0.8614, -0.0872, 0.5003)),
               (-6.2431, -21.9699, -548.5090)),
    "piece4": (_ID3, (-445.4162, 202.3461, -249.0868)),
    "orbit": (((1.0, 0.0, 0.0), (0.0, 0.9996, 0.0251), (0.0, -0.0251, 0.9996)), (0.0, 0.0, 0.0)),
    "orbitEND": (_ID3, (0.0616, -2699.987, 67.8934)),
}


# ── the fuel cell's skeleton in Blender ─────────────────────────────────────

def _axes():
    """Blender (x, y, z) -> game (x, z, -y), as the glTF export (+Y up) and the add-on's other exports."""
    from mathutils import Matrix
    return Matrix(((1, 0, 0, 0), (0, 0, 1, 0), (0, -1, 0, 0), (0, 0, 0, 1)))


def game_bind(name):
    """The joint's rest matrix (world, game axes, metres): the inverse of its bind pose. A GOAL bind pose
    is row-vector (p' = p R + t): its rotation rows are the joint's world rotation, its place -R t. name: the
    joint's or its rig bone's."""
    from mathutils import Matrix, Vector
    rows, t = _IBM.get(GAME_NAME.get(name, name), (_ID3, (0.0, 0.0, 0.0)))
    r = Matrix(rows).to_quaternion().to_matrix()           # (orthonormal again: the rows are 4 decimals)
    w = r.to_4x4()
    w.translation = -(r @ Vector(t)) / 4096.0
    return w


def bind_bl(name):
    """The bone's rest matrix (armature space): C^-1 game. The glTF export (+Y up) turns only the root bone
    (its local = C rest) and keeps the children parent-relative, so prejoint exports as identity and every
    joint's local is the game's bind local (the cell's own skeleton the animations are played on); C^-1
    stands the rig up in Blender."""
    m = _BIND.get(name)
    if m is None:
        m = _BIND[name] = _axes().inverted() @ game_bind(name)
    return m.copy()


_BIND: dict = {}


def open_offset(name):
    """The piece's pose location (its own rest axes) at Open 1: OPEN_DIST along the direction from the
    cell's centre (main, at the origin) to the piece's rest place."""
    m = bind_bl(name)
    d = m.translation.normalized() * OPEN_DIST
    return m.to_3x3().transposed() @ d


def game_point(v):
    """Blender (rig space) -> game axes."""
    return [round(v.x, 4), round(v.z, 4), round(-v.y, 4)]


# ── the custom actors (template "cell") ─────────────────────────────────────

def _scenes(scene=None):
    """The scene the Cell animation actors are looked up in: the given one, else the current one (the
    level's: its export only builds this scene's custom actors, actors_export.level_models, so an actor of
    another scene is not offered / checked either). Off the main thread (a level export in a thread: no
    bpy.context) every scene, only for the lumps' cell-end."""
    if scene is not None:
        return [scene]
    if threading.current_thread() is threading.main_thread():
        sc = getattr(bpy.context, "scene", None)
        if sc is not None:
            return [sc]
    return list(bpy.data.scenes)


def actor(name, scene=None):
    """The Cell animation custom actor of that name (this scene, _scenes), or None."""
    from .custom_actors import clean
    for sc in _scenes(scene):
        for a in getattr(sc, "og_custom_actors", ()):
            if a.template == "cell" and clean(a.name) == name:
                return a
    return None


def catalogue(scene=None) -> dict:
    """{actor name: {"anims": [animation names], "label"}}: this scene's Cell animation custom actors (_scenes)."""
    from .custom_actors import clean
    from .export.actors_export import anim_name
    out = {}
    for sc in _scenes(scene):
        for a in getattr(sc, "og_custom_actors", ()):
            n = clean(a.name)
            if a.template != "cell" or not n or n in out:
                continue
            out[n] = {"anims": [anim_name(x.track) for x in a.anims if x.include and x.track],
                      "label": f"{n} (Cell animation)"}
    return out


def parent_anim(n, anim):
    """The parent's animation name: <name>-<name>-<anim> (the game reads past "<name>-": <name>-<anim>, the
    cell's fuel-cell-<name>-<anim>; one name per actor in the shared fuel-cell art group)."""
    return f"{n}-{n}-{anim}"


def cell_anim_name(n, anim):
    return f"{MASTER}-{n}-{anim}"


def cell_art(n):
    return f"{n}-cell"


def skel_name(n):
    return f"*og-cell-{n}-sg*"


def ends(a):
    """{animation: [x, y, z]} where each animation leaves the cell (game axes, metres, from the actor), measured
    by the export."""
    try:
        v = json.loads(a.get("og_cell_ends", "") or "{}")
    except (TypeError, ValueError):
        v = {}
    return v if isinstance(v, dict) else {}


# ── an actor's pick ─────────────────────────────────────────────────────────

def picked(get, key):
    """(actor name, animation, give to Jak) picked in the field `key`."""
    return (str(get(f"{key}_actor", "") or "").strip(), str(get(f"{key}_anim", "") or "").strip(),
            bool(get(f"{key}_give", False)))


def lumps(n, anim, give=False, scene=None) -> dict:
    if not (n and anim):
        return {}
    out = {"cell-sg": ["symbol", skel_name(n)], "cell-movie": ["string", parent_anim(n, anim)],
           "cell-ag": ["string", cell_art(n)]}
    a = actor(n, scene)
    e = ends(a).get(anim) if a is not None else None
    if isinstance(e, list) and len(e) == 3:
        out["cell-end"] = ["vector3m", [float(x) for x in e]]
    if give:
        out["cell-flags"] = ["uint32", 1]
    return out


def lumps_of(get, key):
    return lumps(*picked(get, key))


def fields_of(etype):
    return _db._cached("cell_fields", etype,
                       lambda: [f for f in _db.inherited_fields(etype) if f.get("type") == "cell_anim"])


def _active(o, f):
    from . import pov
    return pov._active(o, f)


def used(o):
    """[(actor, animation)] the object plays."""
    from .collections import actor_etype
    et = actor_etype(o)
    if not et:
        return []
    get = lambda k, d=None: o.get(k, d)
    out = []
    for f in fields_of(et):
        if _active(o, f):
            n, an, _g = picked(get, f["key"])
            if n and an:
                out.append((n, an))
    return out


def level_groups(objects):
    return sorted({n for o in objects for n, _a in used(o)})


_CELL_ETYPES: dict = {}


def has_choices(et) -> bool:
    """The etype has a cell animation choice (a cell_anim field, or an enum choice marked "cell")."""
    if not et:
        return False
    if _CELL_ETYPES.get("__db") is not _db.DB:
        _CELL_ETYPES.clear()
        _CELL_ETYPES["__db"] = _db.DB
    v = _CELL_ETYPES.get(et)
    if v is None:
        v = _CELL_ETYPES[et] = any(
            f.get("type") == "cell_anim" or (f.get("type") == "enum" and isinstance(f.get("choices"), list)
                                             and any(c.get("cell") for c in f["choices"]))
            for f in _db.inherited_fields(et))
    return v


def library_needed(objects) -> bool:
    """An actor with cell animation choices calls the lt-cell-play library whatever is picked."""
    from .collections import actor_etype
    return any(has_choices(actor_etype(o) or "") for o in objects)


def choice_needs_link(o, et):
    """The actor's enum picks a choice marked "cell": 2 (a Cell animation actor): (field) or None."""
    for f in _db.inherited_fields(et):
        ch = f.get("choices") if f.get("type") == "enum" else None
        if isinstance(ch, list) and any(c.get("cell") == 2 and c.get("value") == o.get(f["key"], f.get("default"))
                                        for c in ch):
            return f
    return None


# ── the skeleton groups (GAME.CGO) ──────────────────────────────────────────

def skel_lines(names, scene=None, extra=None) -> list[str]:
    """def-actor (the parent art group's elements) + the skeleton group of each Cell animation actor played. extra:
    {name: [animations]} of the actors other .blends of the project have (their records: project_anims)."""
    cat = catalogue(scene)
    out = []
    for n in sorted(set(x for x in names if x)):
        an = (cat.get(n) or {}).get("anims") or (extra or {}).get(n) or []
        if not an:
            continue
        art = " ".join(f"{n}-{x}-ja" for x in an)            # (def-actor: <n>-<elt> -> <n>-<n>-<anim>-ja)
        out += ["", f"(def-actor {n} :bounds (0 0 0 20) :art ({art}))",
                "", f"(defskelgroup {skel_name(n)}", f"  {n}", f"  {n}-lod0-jg", f"  {parent_anim(n, an[0])}-ja",
                f"  (({n}-lod0-mg (meters 999999)))", "  :bounds (static-spherem 0 0 0 20))"]
    return out


GLOBAL_FILE = "lt-cell-groups"


def write_global(scene, names):
    """The skeleton groups of the cell animations the project's levels play, in one always-loaded file (GAME.CGO,
    like lt-pov-groups). Only written when changed; removed with none."""
    from .export.moods_export import LT_DIR, _DGO_GAME
    from .export.paths import _goal_src, _game_gp
    from .export.fileio import write_if_changed, patch, rewrite
    f = _goal_src() / LT_DIR / f"{GLOBAL_FILE}.gc"
    lines = skel_lines(names, scene, project_anims(scene))
    tag = "; og-level-tools cell"
    if not lines:
        if f.exists():
            f.unlink()
            for p in (_game_gp(), _goal_src().joinpath(*_DGO_GAME)):
                if p.exists():
                    rewrite(p, lambda t: "".join(l for l in t.splitlines(True) if f"{GLOBAL_FILE}." not in l))
        return
    write_if_changed(f, "\n".join([";;-*-Lisp-*-", "(in-package goal)",
                                    f";; {GLOBAL_FILE}.gc -- cell animations the project's levels play (OpenGOAL "
                                    "Level Tools; their art groups are loaded with those levels)"] + lines) + "\n",
                     ours=True)
    patch(_game_gp(), [f'(goal-src "{LT_DIR}/{GLOBAL_FILE}.gc" "process-drawable") {tag}'], '(group-list "all-code"',
          f"{GLOBAL_FILE} goal-src")
    patch(_goal_src().joinpath(*_DGO_GAME), [f'  "{GLOBAL_FILE}.o" {tag.replace(";", ";;", 1)}'], " ))",
          f"{GLOBAL_FILE} object")


def project_anims(scene):
    """{actor: [animations]} the other .blends' levels play (their og-project.jsonc records: cell_anims)."""
    out = {}
    try:
        from .project_file import others
        for sec in others(scene).values():
            for r in (sec.get("levels") or {}).values():
                if isinstance(r, dict) and isinstance(r.get("cell_anims"), dict):
                    for k, v in r["cell_anims"].items():
                        if isinstance(v, list):
                            out.setdefault(k, [str(x) for x in v])
    except Exception:
        pass
    return out


def project_record(objects, scene=None):
    """The level's og-project.jsonc entries ({} without cell animations): the actors and their animations (another
    .blend writing the shared skeleton groups needs them)."""
    g = level_groups(objects)
    if not g:
        return {}
    cat = catalogue(scene)
    return {"cell_groups": g, "cell_anims": {n: list((cat.get(n) or {}).get("anims") or []) for n in g}}


def project_groups(scene):
    """Cell animation actors every level of the project plays: this .blend's levels, the others' records."""
    from .collections import _all_level_collections, _level_objects
    out = set()
    for c in _all_level_collections(scene):
        out |= set(level_groups(_level_objects(scene, c)))
    try:
        from .project_file import others
        for sec in others(scene).values():
            for r in (sec.get("levels") or {}).values():
                if isinstance(r, dict):
                    out |= set(r.get("cell_groups") or [])
    except Exception:
        pass
    return sorted(out)


# ── picker UI ───────────────────────────────────────────────────────────────

def draw(layout, o, field):
    key = field["key"]
    box = layout.box()
    box.label(text=field.get("label", "Cell animation"), icon="SOLO_ON")
    n, an, _g = picked(lambda k, d=None: o.get(k, d), key)
    row = box.row(align=True)
    row.label(text="Animation:")
    op = row.operator("og.cell_pick", text=f"{n}: {an}" if n and an else "Pick…", icon="VIEWZOOM")
    op.key = key
    if f"{key}_give" in o:
        box.prop(o, f'["{key}_give"]', text="Give it to Jak")
    cat = catalogue()
    if n and n not in cat:
        r = box.row(); r.alert = True
        r.label(text=f"No Cell animation actor '{n}' in this scene", icon="ERROR")
    elif n and an not in cat[n]["anims"]:
        r = box.row(); r.alert = True
        r.label(text=f"'{n}' has no exported animation '{an}'", icon="ERROR")
    elif n:
        a = actor(n)
        g = box.column(); g.enabled = False; g.scale_y = 0.8
        if a is not None and an not in ends(a):
            g.label(text="Export the custom actor: the cell's end place (reloads) isn't known", icon="INFO")
        g.label(text=f"Loads {n}-ag.go and {cell_art(n)}-ag.go", icon="FILE")


_ITEMS: list = []


def _items(self, ctx):
    items = []
    for n, e in sorted(catalogue().items()):
        items += [(f"{n}|{x}", f"{n}: {x}", e["label"]) for x in e["anims"]]
    _ITEMS[:] = [(a, b, c, i) for i, (a, b, c) in enumerate(items)] or [("", "(no Cell animation custom actor)", "", 0)]
    return _ITEMS


class OG_OT_CellPick(bpy.types.Operator):
    """Pick the cell animation: a Cell animation custom actor's animation (OpenGOAL Actors tab)"""
    bl_idname = "og.cell_pick"
    bl_label = "Pick Cell Animation"
    bl_options = {"REGISTER", "UNDO"}
    bl_property = "pick"
    key: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    pick: EnumProperty(name="Cell animation", items=_items)

    def invoke(self, ctx, event):
        ctx.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

    def execute(self, ctx):
        o = ctx.active_object
        if o is None or not self.key or "|" not in self.pick:
            return {"CANCELLED"}
        n, an = self.pick.split("|", 1)
        o[f"{self.key}_actor"] = n
        o[f"{self.key}_anim"] = an
        if f"{self.key}_give" not in o:
            o[f"{self.key}_give"] = False
        return {"FINISHED"}


# ── the rigs ────────────────────────────────────────────────────────────────

def cell_rig(a):
    """The second rig of the first (two-rig) version (dev branch): Make Cell Rig merges it away. None normally."""
    r = getattr(a, "cell_rig", None)
    return r if r is not None and r.type == "ARMATURE" else None


def rig(a):
    """The actor's one rig (its armature), or None."""
    r = a.armature if a is not None else None
    return r if r is not None and r.type == "ARMATURE" else None


def _edit_bones(ctx, arm, fn):
    """Run fn(edit_bones) in Edit Mode of arm (shown / active meanwhile). Returns an error text or ''."""
    vl = ctx.view_layer
    vl.update()
    if vl.objects.get(arm.name) is None:
        return f"'{arm.name}' isn't in this view layer (its collection is excluded): include it"
    prev = vl.objects.active
    if prev is not None and prev.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    hid = (arm.hide_get(view_layer=vl), arm.hide_viewport)
    arm.hide_set(False, view_layer=vl)
    arm.hide_viewport = False
    vl.objects.active = arm
    try:
        bpy.ops.object.mode_set(mode="EDIT")
        fn(arm.data.edit_bones)
        bpy.ops.object.mode_set(mode="OBJECT")
    except RuntimeError as e:
        return f"couldn't edit '{arm.name}'s bones: {e}"
    finally:
        if arm.mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode="OBJECT")
            except RuntimeError:
                pass
        arm.hide_viewport = hid[1]
        arm.hide_set(hid[0], view_layer=vl)
        vl.objects.active = prev if prev is not None else arm
    return ""


def _rig_bones(eb):
    """root (still, no parent), the shot camera kept (under root), the fuel cell's bones at the game's bind pose;
    any other bone removed (neither glb would have it)."""
    for b in list(eb):
        if b.name not in CELL_BONES and b.name not in PARENT_BONES:
            eb.remove(b)
    r = eb.get(ROOT_BONE)
    if r is None:
        r = eb.new(ROOT_BONE)
        r.head, r.tail, r.roll = (0, 0, 0), (0, 0.25, 0), 0.0
    r.parent = None
    cam = eb.get(SHOT_BONE)
    if cam is not None and cam.parent is None:
        cam.parent = r
    for name in CELL_BONES:
        b = eb.get(name)
        if b is None:
            b = eb.new(name)
            b.head, b.tail = (0.0, 0.0, 0.0), (0.0, BONE_LEN, 0.0)   # (a length first: the matrix keeps it)
        b.matrix = bind_bl(name)
        b.length = BONE_LEN
        b.use_connect = False
        b.use_deform = True
    for name in CELL_BONES:
        p = CELL_PARENT[name]
        eb[name].parent = eb[p] if p else None


def _close(m, w, tol=1e-3):
    return all(abs(x - y) < tol for rx, ry in zip(m, w) for x, y in zip(rx, ry))


def rig_ok(arm):
    """The rig has root (no parent), the fuel cell's bones parented as the game's at its bind pose, no other bone
    than the shot camera."""
    if arm is None or arm.type != "ARMATURE":
        return False
    bones = arm.data.bones
    r = bones.get(ROOT_BONE)
    if r is None or r.parent is not None:
        return False
    for n in CELL_BONES:
        b = bones.get(n)
        if b is None or (b.parent.name if b.parent else None) != CELL_PARENT[n] or not _close(b.matrix_local, bind_bl(n)):
            return False
    return all(b.name in CELL_BONES or b.name in PARENT_BONES for b in bones)


def has_cell_bones(arm):
    return arm is not None and arm.type == "ARMATURE" and all(n in arm.data.bones for n in CELL_BONES)


def set_open_drivers(rig):
    """Open / close: the custom property (0..1, keyable) and the 4 pieces' location drivers."""
    if OPEN_PROP not in rig.keys():
        rig[OPEN_PROP] = 0.0
    try:
        rig.id_properties_ui(OPEN_PROP).update(min=0.0, max=10.0, soft_min=0.0, soft_max=1.0,
                                               description="The cell's shell: 0 closed .. 1 open (the 4 pieces "
                                                           "slide away from the centre; type more than 1 to open "
                                                           "it further). Key it in the cell's tracks")
    except Exception:
        pass
    for p in PIECES:
        pb = rig.pose.bones.get(p)
        if pb is None:
            continue
        pb.driver_remove("location")
        k = open_offset(p)
        for i in range(3):
            d = pb.driver_add("location", i).driver
            d.type = "SCRIPTED"
            v = d.variables.new()
            v.name, v.type = "o", "SINGLE_PROP"
            v.targets[0].id_type = "OBJECT"
            v.targets[0].id = rig
            v.targets[0].data_path = f'["{OPEN_PROP}"]'
            d.expression = f"o * {k[i]:.6f}"


def _octa(c, r):
    return [(c[0] + r, c[1], c[2]), (c[0] - r, c[1], c[2]), (c[0], c[1] + r, c[2]),
            (c[0], c[1] - r, c[2]), (c[0], c[1], c[2] + r), (c[0], c[1], c[2] - r)]


_OCTA_F = [(0, 2, 4), (2, 1, 4), (1, 3, 4), (3, 0, 4), (2, 0, 5), (1, 2, 5), (3, 1, 5), (0, 3, 5)]


def make_proxy(rig, coll, name):
    """A rough cell to see the rig move (the core on main, a small block on each shell piece), skinned to the
    rig. Only for Blender: the game draws its own fuel cell."""
    verts, faces, groups = [], [], []
    c = rig.data.bones["main"].head_local
    for bn, r in [("main", 0.3)] + [(p, 0.18) for p in PIECES]:
        base = len(verts)
        h = rig.data.bones[bn].head_local
        if bn != "main":                     # (the shell pieces at the cell's surface: their joints sit 0.13 m in)
            d = h - c
            h = c + (d.normalized() * 0.3 if d.length > 1e-6 else d)
        verts += _octa((h.x, h.y, h.z), r)
        faces += [tuple(base + i for i in f) for f in _OCTA_F]
        groups.append((bn, list(range(base, base + 6))))
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    ob = bpy.data.objects.new(name, me)
    coll.objects.link(ob)
    ob.parent = rig
    for bn, idx in groups:
        ob.vertex_groups.new(name=bn).add(idx, 1.0, "REPLACE")
    ob.modifiers.new("Armature", "ARMATURE").object = rig
    return ob


def cell_meshes(a):
    """The meshes of the actor's Cell collection skinned to its rig (only to see the cell move in Blender: the
    game draws its own fuel cell)."""
    from .custom_actors import sub
    arm = rig(a)
    c = sub(a, "Cell")
    if arm is None or c is None:
        return []
    return sorted((o for o in c.all_objects if o.type == "MESH"
                   and any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers)), key=lambda o: o.name)


def _merge_old(a, arm):
    """A two-rig actor (the first dev version): its cell rig's meshes go to the one rig (its proxy dropped: a new
    one is made), its tracks' actions kept (fake user: pickable in Animations, the bone names are the same), the
    cell rig deleted."""
    from . import custom_actors as CA
    old = cell_rig(a)
    a.cell_rig = None
    if old is None or old == arm:
        return
    ad = old.animation_data
    for t in (ad.nla_tracks if ad else ()):
        for s in t.strips:
            if s.action is not None:
                s.action.use_fake_user = True
    if ad is not None and ad.action is not None:
        ad.action.use_fake_user = True
    c = CA.sub(a, "Cell")
    for o in list(c.all_objects) if c is not None else []:
        mods = [m for m in o.modifiers if m.type == "ARMATURE" and m.object == old] if o.type == "MESH" else []
        if not mods:
            continue
        if "cell-proxy" in o.name:
            me = o.data
            bpy.data.objects.remove(o)
            if me is not None and me.users == 0:
                bpy.data.meshes.remove(me)
            continue
        for m in mods:
            m.object = arm
    for o in list(old.children):
        mw = o.matrix_world.copy()
        o.parent = arm if o.type == "MESH" else None
        o.matrix_world = mw
    data = old.data
    bpy.data.objects.remove(old)
    if data is not None and data.users == 0:
        bpy.data.armatures.remove(data)


def make_rigs(ctx, a):
    """The actor's one rig: root, the fuel cell's bones (the shot camera kept: Make Camera Rig adds it), the Open /
    close drivers, a rough cell to see it. Returns an error text or ''."""
    from . import custom_actors as CA
    if a.armature is not None and a.armature.type != "ARMATURE":
        return f"'{a.armature.name}' isn't an armature"
    n = CA.clean(a.name) or "cell"
    model = CA.sub(a, "Model", create=True)
    arm = a.armature
    if arm is None:
        arm = bpy.data.objects.new(f"{n}-rig", bpy.data.armatures.new(f"{n}-rig"))
        model.objects.link(arm)
        arm.location = ctx.scene.cursor.location
        arm.show_in_front = True
        a.armature = arm
    if not rig_ok(arm):
        err = _edit_bones(ctx, arm, _rig_bones)
        if err:
            return err
    set_open_drivers(arm)
    cc = CA.sub(a, "Cell", create=True)
    if getattr(a, "cell_rig", None) is not None:
        _merge_old(a, arm)
    if not cell_meshes(a):
        make_proxy(arm, cc, f"{n}-cell-proxy")
    CA.sync_anims(a)
    return ""


def _tracks(arm):
    ad = arm.animation_data if arm is not None else None
    return {t.name: t for t in ad.nla_tracks} if ad else {}


def _keyed(t, pred):
    """A track's strips key a data path pred(path) is true of."""
    from .custom_actors import fcurves
    return any(pred(fc.data_path) for s in t.strips if s.action is not None
               for fc in fcurves(s.action, getattr(s, "action_slot", None)))


def open_at_end(a, track):
    """The Open / close value at the track's last frame (None: not keyed)."""
    from .custom_actors import fcurves
    t = _tracks(rig(a)).get(track)
    if t is None or not t.strips:
        return None
    s = max(t.strips, key=lambda x: x.frame_end)
    if s.action is None:
        return None
    fc = next((f for f in fcurves(s.action, getattr(s, "action_slot", None)) if f.data_path == f'["{OPEN_PROP}"]'),
              None)
    return fc.evaluate(s.action_frame_end) if fc is not None else None


def checks(a):
    """[(text, red)] of a Cell animation custom actor."""
    from . import custom_actors as CA
    out = []
    arm = rig(a)
    if cell_rig(a) is not None:
        return [(f"made with two rigs (an older test version): press Make Cell Rig again (one rig: "
                 f"'{cell_rig(a).name}' is merged into it)", True)]
    if arm is None or not has_cell_bones(arm):
        return [("needs its rig: Make Cell Rig", True)]
    if not rig_ok(arm):
        extra = [b.name for b in arm.data.bones if b.name not in CELL_BONES and b.name not in PARENT_BONES]
        out.append((f"the rig '{arm.name}' isn't root + the fuel cell's bones at the game's rest pose"
                    + (f" (extra bone(s) {', '.join(extra[:3])}: neither art group has them)" if extra else "")
                    + ": Repair Cell Rig", True))
    if SHOT_BONE in arm.data.bones and (arm.data.bones[SHOT_BONE].parent is None
                                        or arm.data.bones[SHOT_BONE].parent.name != ROOT_BONE):
        out.append(("the 'camera' bone (the shot) needs 'root' as its parent (Make Camera Rig repairs it)", True))
    inc = CA.export_tracks(a)
    if not inc:
        out.append(("no animation: key the rig's 'main' bone (the cell) and push the action to an NLA track "
                    "(each track is an animation)", True))
    tr = _tracks(arm)
    for name in inc:
        t = tr.get(name)
        if t is None or not t.strips:
            continue                                # (the Animations list's own checks)
        f0, f1 = CA.track_range(t)
        if f1 - f0 < 1.0:
            out.append((f"'{name}' is {f1 - f0 + 1:g} frame: an animation needs 2 frames or more", True))
        if not _keyed(t, lambda p: any(p.startswith(f'pose.bones["{b}"]') for b in ("main", "prejoint"))):
            out.append((f"'{name}' doesn't move the cell (no keys on 'main'): it stays at the actor", False))
        v = open_at_end(a, name)
        if v is not None and v > 0.01:
            out.append((f"'{name}' ends with the shell open: the cell closes it at once when it lands", False))
    n = CA.clean(a.name)
    if n and cell_art(n) in CA.game_names():
        out.append((f"the game already has '{cell_art(n)}': pick another name", True))
    return out


# ── export: the cell's glb ──────────────────────────────────────────────────

def _view(js, ai):
    acc = js["accessors"][ai]
    bv = js["bufferViews"][acc["bufferView"]]
    return acc, bv, bv.get("byteOffset", 0) + acc.get("byteOffset", 0)


def reorder_joints(js, binb, order):
    """The skin's joints in `order` (bone names: the fuel cell's joint numbers; others after), its inverse bind
    matrices and the meshes' JOINTS_0 following. Returns the names it lacks."""
    skin = js["skins"][0]
    old = list(skin["joints"])
    name_of = {j: js["nodes"][j].get("name") for j in old}
    by_name = {v: k for k, v in name_of.items()}
    missing = [n for n in order if n not in by_name]
    if missing:
        return missing
    new = [by_name[n] for n in order] + [j for j in old if name_of[j] not in order]
    remap = {i: new.index(j) for i, j in enumerate(old)}
    skin["joints"] = new
    if "inverseBindMatrices" in skin:
        acc, _bv, st = _view(js, skin["inverseBindMatrices"])
        blocks = [bytes(binb[st + 64 * k:st + 64 * (k + 1)]) for k in range(acc["count"])]
        for k, b in enumerate(blocks):
            binb[st + 64 * remap[k]:st + 64 * (remap[k] + 1)] = b
    done = set()
    for mesh in js.get("meshes", []):
        for p in mesh["primitives"]:
            ai = p["attributes"].get("JOINTS_0")
            if ai is None or ai in done:
                continue
            done.add(ai)
            acc, bv, st = _view(js, ai)
            size, fmt = {5121: (1, "B"), 5123: (2, "H")}[acc["componentType"]]
            stride = bv.get("byteStride", 4 * size)
            for k in range(acc["count"]):
                for c in range(4):
                    o = st + k * stride + c * size
                    v = struct.unpack_from("<" + fmt, binb, o)[0]
                    struct.pack_into("<" + fmt, binb, o, remap.get(v, v))
    return []


def _anim_input(js, anim):
    """An animation's time accessor (the longest of its samplers'), or None."""
    s = anim.get("samplers") or []
    return max((x["input"] for x in s), key=lambda i: js["accessors"][i]["count"]) if s else None


def fill_channels(js, binb, inputs=None):
    """Every joint animated in every animation (its rest values held where the exporter left a channel out:
    build-actor would put it at the origin). inputs: {animation index: time accessor} for animations that may have
    no sampler left."""
    joints = js["skins"][0]["joints"]
    for ai, anim in enumerate(js.get("animations", [])):
        inp = _anim_input(js, anim)
        if inp is None:
            inp = (inputs or {}).get(ai)
        if inp is None:
            continue
        anim.setdefault("samplers", [])
        anim.setdefault("channels", [])
        have = {(c["target"].get("node"), c["target"].get("path")) for c in anim["channels"]}
        n = js["accessors"][inp]["count"]
        for j in joints:
            node = js["nodes"][j]
            for path, dflt, typ in (("translation", (0.0, 0.0, 0.0), "VEC3"), ("rotation", (0.0, 0.0, 0.0, 1.0), "VEC4"),
                                    ("scale", (1.0, 1.0, 1.0), "VEC3")):
                if (j, path) in have:
                    continue
                vals = tuple(float(x) for x in node.get(path, dflt))
                binb += b"\0" * (-len(binb) % 4)
                off = len(binb)
                binb += struct.pack(f"<{len(vals) * n}f", *(vals * n))
                js["bufferViews"].append({"buffer": 0, "byteOffset": off, "byteLength": 4 * len(vals) * n})
                js["accessors"].append({"bufferView": len(js["bufferViews"]) - 1, "componentType": 5126, "count": n,
                                        "type": typ})
                anim["samplers"].append({"input": inp, "output": len(js["accessors"]) - 1, "interpolation": "LINEAR"})
                anim["channels"].append({"sampler": len(anim["samplers"]) - 1, "target": {"node": j, "path": path}})


def _weights(js, binb, ai):
    """[(w0, w1, w2, w3)] of a WEIGHTS_n accessor (only compared with 0: no normalisation)."""
    acc, bv, st = _view(js, ai)
    size, fmt = {5121: (1, "B"), 5123: (2, "H"), 5126: (4, "f")}[acc["componentType"]]
    stride = bv.get("byteStride", 4 * size)
    return [struct.unpack_from("<4" + fmt, binb, st + k * stride) for k in range(acc["count"])]


def keep_joints(js, binb, keep, rename=None):
    """Only the skin's joints named in keep stay (the one rig split into the parent's / the cell's glb): the others'
    nodes, inverse bind matrices and animation channels go, the meshes' joint indices follow, every kept joint
    animated in every animation (rest values where none). rename: {node name: new name} after. Returns an error
    text or ''."""
    from .export.actors_export import unnest_from_joints
    unnest_from_joints(js)                     # (objects on a bone out of the joints first)
    nodes = js["nodes"]
    skin = js["skins"][0]
    old = list(skin["joints"])
    kept = [j for j in old if nodes[j].get("name") in keep]
    gone = set(old) - set(kept)
    parent = {c: i for i, n in enumerate(nodes) for c in n.get("children", [])}
    for j in kept:
        p = parent.get(j)
        if p in gone:
            return f"the bone '{nodes[j].get('name')}' is under '{nodes[p].get('name')}', which isn't in this art group"
    pos = {s: kept.index(j) for s, j in enumerate(old) if j in kept}
    # the meshes' joint indices (a weight on a removed joint: that mesh can't be split)
    done = set()
    for mesh in js.get("meshes", []):
        for p in mesh["primitives"]:
            for key, ai in p["attributes"].items():
                if not key.startswith("JOINTS_") or ai in done:
                    continue
                done.add(ai)
                wi = p["attributes"].get("WEIGHTS_" + key[len("JOINTS_"):])
                wts = _weights(js, binb, wi) if wi is not None else None
                acc, bv, st = _view(js, ai)
                size, fmt = {5121: (1, "B"), 5123: (2, "H")}[acc["componentType"]]
                stride = bv.get("byteStride", 4 * size)
                for k in range(acc["count"]):
                    for c in range(4):
                        o = st + k * stride + c * size
                        v = struct.unpack_from("<" + fmt, binb, o)[0]
                        if v in pos:
                            struct.pack_into("<" + fmt, binb, o, pos[v])
                        elif wts is None or wts[k][c] > 0:
                            return (f"the mesh '{mesh.get('name', '?')}' is weighted to the bone "
                                    f"'{nodes[old[v]].get('name') if v < len(old) else v}', which isn't in this art group")
                        else:
                            struct.pack_into("<" + fmt, binb, o, 0)
    if "inverseBindMatrices" in skin:
        acc, _bv, st = _view(js, skin["inverseBindMatrices"])
        blocks = b"".join(bytes(binb[st + 64 * s:st + 64 * (s + 1)]) for s, j in enumerate(old) if j in kept)
        binb += b"\0" * (-len(binb) % 4)
        off = len(binb)
        binb += blocks
        js["bufferViews"].append({"buffer": 0, "byteOffset": off, "byteLength": len(blocks)})
        js["accessors"].append({"bufferView": len(js["bufferViews"]) - 1, "componentType": 5126, "count": len(kept),
                                "type": "MAT4"})
        skin["inverseBindMatrices"] = len(js["accessors"]) - 1
    skin["joints"] = kept
    if skin.get("skeleton") in gone:
        del skin["skeleton"]
    # animations: the removed joints' channels out, the samplers compacted (time kept for fill_channels)
    inputs = {}
    for ai, an in enumerate(js.get("animations", [])):
        inp = _anim_input(js, an)
        if inp is not None:
            inputs[ai] = inp
        ch = [c for c in an.get("channels", []) if c.get("target", {}).get("node") not in gone]
        used = sorted({c["sampler"] for c in ch})
        m = {s: i for i, s in enumerate(used)}
        an["samplers"] = [an["samplers"][s] for s in used]
        for c in ch:
            c["sampler"] = m[c["sampler"]]
        an["channels"] = ch
    # the removed nodes out of the node list (indices remapped)
    idx = [i for i in range(len(nodes)) if i not in gone]
    m = {o: k for k, o in enumerate(idx)}
    js["nodes"] = [nodes[i] for i in idx]
    for n in js["nodes"]:
        if "children" in n:
            n["children"] = [m[c] for c in n["children"] if c in m]
            if not n["children"]:
                del n["children"]
    for sc_ in js.get("scenes", []):
        sc_["nodes"] = [m[i] for i in sc_.get("nodes", []) if i in m]
    for sk in js.get("skins", []):
        sk["joints"] = [m[j] for j in sk["joints"] if j in m]
        if "skeleton" in sk:
            sk["skeleton"] = m[sk["skeleton"]]
    for an in js.get("animations", []):
        for c in an["channels"]:
            if "node" in c.get("target", {}):
                c["target"]["node"] = m[c["target"]["node"]]
    for n in js["nodes"]:
        if rename and n.get("name") in rename:
            n["name"] = rename[n["name"]]
    fill_channels(js, binb, inputs)
    return ""


def split_glb(data, keep, rename=None):
    """(the glb with only the joints named in keep, error)."""
    from .export.actors_export import _chunks, _pack
    js, binb = _chunks(data)
    err = keep_joints(js, binb, keep, rename)
    if err:
        return None, err
    js["buffers"][0]["byteLength"] = len(binb) + (-len(binb) % 4)
    return _pack(js, binb), ""


def parent_glb(data):
    """The rig's export -> the parent's glb: root + the shot camera."""
    return split_glb(data, PARENT_BONES)


def rename_glb_animations(data, prefix):
    """The glb with prefix before each animation's name."""
    from .export.actors_export import _chunks, _pack
    js, binb = _chunks(data)
    for an in js.get("animations", []):
        an["name"] = prefix + an.get("name", "")
    return _pack(js, binb)


def _stub(scene, rig):
    """A 1 mm triangle on main (the exporter writes the skin only with a skinned mesh)."""
    from mathutils import Vector
    h = rig.data.bones["main"].head_local
    me = bpy.data.meshes.new("og-cell-stub")
    me.from_pydata([h, h + Vector((0.001, 0, 0)), h + Vector((0, 0.001, 0))], [], [(0, 1, 2)])
    ob = bpy.data.objects.new("og-cell-stub", me)
    scene.collection.objects.link(ob)
    ob.parent = rig
    ob.vertex_groups.new(name="main").add([0, 1, 2], 1.0, "REPLACE")
    ob.modifiers.new("Armature", "ARMATURE").object = rig
    return ob


def cell_glb(scene, a):
    """(the cell's glb bytes, error): the rig's tracks of the actor's exported animations with only the cell's
    bones (cell-camera named 'camera'), the joints in the fuel cell's order, every joint animated, the open / close
    baked (the drivers sampled), the animations fuel-cell-<name>-<anim>; no bone index fix (the game plays them on
    its own fuel cell, which it draws: no mesh but a 1 mm stub for the skin)."""
    import os
    import tempfile
    from . import custom_actors as CA
    from .export import actors_export as X
    arm = rig(a)
    n = CA.clean(a.name)
    if arm is None or not rig_ok(arm):
        return None, "the rig is missing or isn't root + the fuel cell's skeleton (Make Cell Rig)"
    tracks = CA.export_tracks(a)
    ad = arm.animation_data
    have = _tracks(arm)
    miss = [t for t in tracks if t not in have]
    if miss:
        return None, f"the rig has no track {', '.join(miss)}"
    vl = bpy.context.view_layer
    objs = [arm]
    if arm.name not in vl.objects:
        return None, f"'{arm.name}' is in a collection excluded from the view layer: include it"
    undo = []
    data = None
    try:
        if ad is not None and ad.use_tweak_mode:
            ad.use_tweak_mode = False
            undo.append(lambda: setattr(ad, "use_tweak_mode", True))
        solo = [t for t in (ad.nla_tracks if ad else ()) if t.is_solo]
        for t in solo:
            t.is_solo = False
        undo.append(lambda: [setattr(t, "is_solo", True) for t in solo])
        st = _stub(scene, arm)
        objs.append(st)

        def _drop(st=st):
            me = st.data
            bpy.data.objects.remove(st)
            bpy.data.meshes.remove(me)
        undo.append(_drop)
        vl.update()
        fd, tmp = tempfile.mkstemp(suffix=".glb")
        os.close(fd)
        try:
            bad = X._export_glb(scene, objs, tmp)
            if bad:
                return None, f"'{bad[0]}' can't be selected: Blender's glTF exporter only exports selected objects"
            data = open(tmp, "rb").read()
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
    finally:
        for step in reversed(undo):
            try:
                step()
            except Exception as e:
                X.log(f"[cell] restore step failed: {e}")
        vl.update()
    try:
        js, binb = X._chunks(data or b"")
    except X.GlbError as e:
        return None, f"Blender's glTF exporter wrote no cell skin: {e}"
    X.order_animations(js, tracks)
    err = keep_joints(js, binb, CELL_BONES, GAME_NAME)       # (root / the shot camera: the parent's glb)
    if err:
        return None, f"the cell glb: {err}"
    lack = reorder_joints(js, binb, CELL_JOINTS)
    if lack:
        return None, f"the cell glb lacks the joint(s) {', '.join(lack)}"
    fill_channels(js, binb)
    got = [x.get("name") for x in js.get("animations", [])]
    want = [X.anim_name(t) for t in tracks]
    if got != want:
        return None, (f"cell animation(s) {', '.join(w for w in want if w not in got) or '(order)'} not exported "
                      "(an empty or muted track?)")
    for an in js["animations"]:
        an["name"] = cell_anim_name(n, an["name"])
    js["buffers"][0]["byteLength"] = len(binb) + (-len(binb) % 4)
    return X._pack(js, binb), ""


def measure_ends(scene, a):
    """{animation: [x, y, z]}: main's place (game axes, from the actor) at each cell track's last frame. Leaves the
    frame and the tracks' solo as they were."""
    from . import custom_actors as CA
    from .export.actors_export import anim_name
    arm = rig(a)
    ad = arm.animation_data if arm is not None else None
    if ad is None or "main" not in arm.pose.bones:
        return {}
    tr = [(x, ad.nla_tracks.get(x)) for x in CA.export_tracks(a)]
    tr = [(x, t) for x, t in tr if t is not None and t.strips]
    solo = {t.name: t.is_solo for t in ad.nla_tracks}
    frame = scene.frame_current
    tweak = ad.use_tweak_mode
    act, slot = ad.action, getattr(ad, "action_slot", None)
    stash = stash_slot = None
    out = {}
    try:
        if tweak:
            ad.use_tweak_mode = False
            stash, stash_slot = ad.action, getattr(ad, "action_slot", None)   # (the active action under the tweak)
        if ad.action is not None:
            ad.action = None
        for x, t in tr:
            t.is_solo = True
            _f0, f1 = CA.track_range(t)
            scene.frame_set(int(math.floor(f1)), subframe=f1 - math.floor(f1))
            out[anim_name(x)] = game_point(arm.pose.bones["main"].head)
            t.is_solo = False
    finally:
        CA.restore_solo(ad, solo)
        try:
            if tweak:
                if stash is not None and ad.action is None:      # (re-entering stashes ad.action again)
                    ad.action = stash
                    if stash_slot is not None and getattr(ad, "action_slot", stash_slot) != stash_slot:
                        ad.action_slot = stash_slot
                ad.use_tweak_mode = True
            elif act is not None and ad.action is None:
                ad.action = act
                if slot is not None and getattr(ad, "action_slot", slot) != slot:
                    ad.action_slot = slot
        except Exception:
            pass
        scene.frame_set(frame)
    return out


def export_cell(scene, a, glb_only=False):
    """Write the cell glb (<name>-cell.glb) and its build line (:master-art-group "fuel-cell"), measure where
    each animation leaves the cell. Returns an error text or ''."""
    from . import custom_actors as CA
    from .export import actors_export as X
    data, err = cell_glb(scene, a)
    if err:
        return err
    name = cell_art(CA.clean(a.name))
    p = X.glb_path(name)
    if not (p.exists() and p.read_bytes() == data):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        X.log(f"[cell] wrote {p.name} ({len(data)} bytes)")
    if not glb_only or not X._registered(name):
        X.register(name, master=MASTER)
    e = measure_ends(scene, a)
    if json.dumps(e, sort_keys=True) != json.dumps(ends(a), sort_keys=True):
        a["og_cell_ends"] = json.dumps(e, sort_keys=True)
    return ""


# ── operators / panel (OpenGOAL Actors tab) ─────────────────────────────────

class OG_OT_CaCellRig(bpy.types.Operator):
    """Make the cell rig (the actor's armature): a still root and the fuel cell's skeleton at the game's rest pose
    (animate main: the cell; its Open / close value slides the shell), a rough cell to see it. Add Camera adds the
    shot's camera bone to it"""
    bl_idname = "og.ca_cell_rig"
    bl_label = "Make Cell Rig"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, ctx):
        from .custom_actors import active
        a = active(ctx.scene)
        return a is not None and a.collection is not None

    def execute(self, ctx):
        from .custom_actors import active
        a = active(ctx.scene)
        if a is None or a.collection is None:
            return {"CANCELLED"}
        err = make_rigs(ctx, a)
        if err:
            self.report({"ERROR"}, err)
            return {"CANCELLED"}
        return {"FINISHED"}


class OG_OT_CaCellKeyOpen(bpy.types.Operator):
    """Set the shell's Open / close value and key it at this frame (in the rig's active action / tweaked track)"""
    bl_idname = "og.ca_cell_key_open"
    bl_label = "Key Open / Close"
    bl_options = {"REGISTER", "UNDO"}
    value: FloatProperty(name="Open", default=1.0, min=0.0, max=10.0, soft_max=1.0)

    def execute(self, ctx):
        from .custom_actors import active
        a = active(ctx.scene)
        arm = rig(a)
        if arm is None or OPEN_PROP not in arm.keys():
            self.report({"ERROR"}, "Make Cell Rig first")
            return {"CANCELLED"}
        arm[OPEN_PROP] = float(self.value)
        arm.keyframe_insert(f'["{OPEN_PROP}"]')
        return {"FINISHED"}


def _tab():
    from .custom_actors import _Tab
    return _Tab


class OG_PT_CaCell(_tab(), bpy.types.Panel):
    bl_label = "Cell Animation"
    bl_idname = "OG_PT_ca_cell"
    bl_order = 3

    @classmethod
    def poll(cls, ctx):
        from .custom_actors import active
        a = active(ctx.scene)
        return a is not None and a.template == "cell"

    def draw(self, ctx):
        from . import custom_actors as CA
        a = CA.active(ctx.scene)
        l = self.layout
        arm = rig(a)
        made = has_cell_bones(arm) and cell_rig(a) is None
        l.operator("og.ca_cell_rig", icon="ARMATURE_DATA", text="Repair Cell Rig" if made else "Make Cell Rig")
        if not made:
            return
        pb = CA.camera_bone(a)
        l.operator("og.ca_camera_rig", icon="OUTLINER_OB_CAMERA",
                   text="Add Camera (Make Camera Rig)" if pb is None else "Repair Camera Rig")
        r = l.row(align=True)
        if OPEN_PROP in arm.keys():
            r.prop(arm, f'["{OPEN_PROP}"]', text="Open / close", slider=True)
        r.operator("og.ca_cell_key_open", text="", icon="KEYFRAME").value = float(arm.get(OPEN_PROP, 1.0))
        g = l.column(); g.enabled = False; g.scale_y = 0.7
        g.label(text=f"Animate the one rig '{arm.name}' (Pose Mode):", icon="INFO")
        g.label(text="  'main': the cell's path (move / turn it)", icon="BLANK1")
        g.label(text="  Open / close (key it above): 0 closed .. 1 open", icon="BLANK1")
        g.label(text="  'camera' (Add Camera): the shot while it plays" if pb is not None
                else "  no camera: the game's camera stays (Add Camera)", icon="BLANK1")
        g.label(text="  root, prejoint, the pieces, orbit, cell-camera: leave them", icon="BLANK1")
        g.label(text="Each NLA track of the rig is an animation (Animations panel)", icon="BLANK1")
        g.label(text="Plays from the giving actor (or a Cell animation actor);", icon="BLANK1")
        g.label(text="the cell stays where 'main' ends", icon="BLANK1")
        g.label(text=f"Pick '{CA.clean(a.name)}' in an actor's Cell animation", icon="BLANK1")


CLASSES = (OG_OT_CellPick, OG_OT_CaCellRig, OG_OT_CaCellKeyOpen, OG_PT_CaCell)
