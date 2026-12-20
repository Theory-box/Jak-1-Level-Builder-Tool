"""Custom cell animations (the power cell flying out of an actor, like the game's race ring / happy
plant movies): the Cell animation custom actor template, its rigs and export, the picker for an
actor's cell animation and what a level needs to play one.

How the game plays them (collectables.gc fuel-cell-init-as-clone, generic-obs.gc clone-anim,
joint.gc joint-control-remap!): a parent process plays an animation <ag>-<key> and the cell (a
fuel-cell clone) plays fuel-cell-<key> from the fuel-cell art group at the same frame, from the
parent's position / rotation. The template's two rigs:
  - the parent rig (the actor's armature, art group <name>): a still 'root' bone and an optional
    'camera' bone (Make Camera Rig): the shot while it plays. Its animations are exported as
    <name>-<name>-<track>.
  - the cell rig (<name>-cell-rig, the actor's Cell collection): the fuel cell's own skeleton
    (prejoint, main, piece1-4, orbit, orbitEND, camera) at the game's bind pose; animate main (the
    cell) / prejoint. Its Open / close value (custom property og_cell_open, keyable: 0 closed .. 1
    open) slides the 4 shell pieces away from the centre (drivers). Exported as the second glb
    <name>-cell (build-actor :master-art-group "fuel-cell"), animations fuel-cell-<name>-<track>:
    the game links them into the fuel-cell art group's free slots while one plays (lt-cell-play).
Both rigs need the same tracks (Sync Cell Tracks) of the same frames.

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

import bpy
from bpy.props import EnumProperty, FloatProperty, StringProperty

from . import db as _db

ROOT_BONE = "root"                 # the parent rig's still first bone (as the Camera animation rig's)
OPEN_PROP = "og_cell_open"         # the cell rig's Open / close value (0 closed .. 1 open)
OPEN_DIST = 0.2                    # m each shell piece slides at 1 (open)
BONE_LEN = 0.1
CELL_JOINTS = ("prejoint", "main", "piece1", "piece2", "piece3", "piece4", "orbit", "orbitEND", "camera")
CELL_PARENT = {"prejoint": None, "main": "prejoint", "piece1": "main", "piece2": "main", "piece3": "main",
               "piece4": "main", "orbit": "prejoint", "orbitEND": "orbit", "camera": "prejoint"}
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
    is row-vector (p' = p R + t): its rotation rows are the joint's world rotation, its place -R t."""
    from mathutils import Matrix, Vector
    rows, t = _IBM.get(name, (_ID3, (0.0, 0.0, 0.0)))
    r = Matrix(rows).to_quaternion().to_matrix()           # (orthonormal again: the rows are 4 decimals)
    w = r.to_4x4()
    w.translation = -(r @ Vector(t)) / 4096.0
    return w


def bind_bl(name):
    """The bone's rest matrix (armature space): C^-1 game. The glTF export (+Y up) turns only the root bone
    (its local = C rest) and keeps the children parent-relative, so prejoint exports as identity and every
    joint's local is the game's bind local (the cell's own skeleton the animations are played on); C^-1
    stands the rig up in Blender."""
    return _axes().inverted() @ game_bind(name)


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
    if scene is not None:
        return [scene]
    return list(bpy.data.scenes)            # (no bpy.context: a level export can run in a thread)


def actor(name, scene=None):
    """The Cell animation custom actor of that name (this .blend), or None."""
    from .custom_actors import clean
    for sc in _scenes(scene):
        for a in getattr(sc, "og_custom_actors", ()):
            if a.template == "cell" and clean(a.name) == name:
                return a
    return None


def catalogue(scene=None) -> dict:
    """{actor name: {"anims": [animation names], "label"}}: this .blend's Cell animation custom actors."""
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
                                    "Level Tools; their art groups are loaded with those levels)"] + lines) + "\n")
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
        r.label(text=f"No Cell animation actor '{n}' in this .blend", icon="ERROR")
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
    r = getattr(a, "cell_rig", None)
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


def _cell_bones(eb):
    for b in list(eb):
        if b.name not in CELL_JOINTS:       # (the game's skeleton only: its animations are played on it)
            eb.remove(b)
    for name in CELL_JOINTS:
        b = eb.get(name)
        if b is None:
            b = eb.new(name)
            b.head, b.tail = (0.0, 0.0, 0.0), (0.0, BONE_LEN, 0.0)   # (a length first: the matrix keeps it)
        b.matrix = bind_bl(name)
        b.length = BONE_LEN
        b.use_connect = False
        b.use_deform = True
    for name in CELL_JOINTS:
        p = CELL_PARENT[name]
        eb[name].parent = eb[p] if p else None


def rig_ok(rig):
    """The cell rig has the fuel cell's joints, parented as the game's."""
    if rig is None:
        return False
    bones = rig.data.bones
    for n in CELL_JOINTS:
        b = bones.get(n)
        if b is None or (b.parent.name if b.parent else None) != CELL_PARENT[n]:
            return False
    return len(bones) == len(CELL_JOINTS)


def set_open_drivers(rig):
    """Open / close: the custom property (0..1, keyable) and the 4 pieces' location drivers."""
    if OPEN_PROP not in rig.keys():
        rig[OPEN_PROP] = 0.0
    try:
        rig.id_properties_ui(OPEN_PROP).update(min=0.0, max=1.0, soft_min=0.0, soft_max=1.0,
                                               description="The cell's shell: 0 closed .. 1 open (the 4 pieces "
                                                           "slide away from the centre). Key it in the cell's tracks")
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
    for bn, r in [("main", 0.08)] + [(p, 0.045) for p in PIECES]:
        base = len(verts)
        h = rig.data.bones[bn].head_local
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
    """The meshes of the actor's Cell collection skinned to its cell rig (exported with it: the skin)."""
    from .custom_actors import sub
    rig = cell_rig(a)
    c = sub(a, "Cell")
    if rig is None or c is None:
        return []
    return sorted((o for o in c.all_objects if o.type == "MESH"
                   and any(m.type == "ARMATURE" and m.object == rig for m in o.modifiers)), key=lambda o: o.name)


def make_rigs(ctx, a):
    """The parent rig (root; keeps a camera bone) and the cell rig; returns an error text or ''."""
    from . import custom_actors as CA
    if a.armature is not None and a.armature.type != "ARMATURE":
        return f"'{a.armature.name}' isn't an armature"
    n = CA.clean(a.name) or "cell"
    model = CA.sub(a, "Model", create=True)
    par = a.armature
    if par is None:
        par = bpy.data.objects.new(f"{n}-rig", bpy.data.armatures.new(f"{n}-rig"))
        model.objects.link(par)
        par.location = ctx.scene.cursor.location
        a.armature = par
    if par.data.bones.get(ROOT_BONE) is None and not len(par.data.bones):
        def _root(eb):
            r = eb.new(ROOT_BONE)
            r.head, r.tail, r.roll = (0, 0, 0), (0, 0.25, 0), 0.0
        err = _edit_bones(ctx, par, _root)
        if err:
            return err
    cc = CA.sub(a, "Cell", create=True)
    rig = cell_rig(a)
    if rig is None:
        rig = bpy.data.objects.new(f"{n}-cell-rig", bpy.data.armatures.new(f"{n}-cell-rig"))
        cc.objects.link(rig)
        rig.parent = par                      # (the parent rig's space: both play from the actor's place)
        rig.show_in_front = True
        a.cell_rig = rig
    if not rig_ok(rig):
        err = _edit_bones(ctx, rig, _cell_bones)
        if err:
            return err
    set_open_drivers(rig)
    if not cell_meshes(a):
        make_proxy(rig, cc, f"{n}-cell-proxy")
    CA.sync_anims(a)
    return ""


def _rest_keys(arm, act, bone, frames, prop=None):
    """Key the bone at rest (and the property at 0) in act at the frames (act assigned meanwhile)."""
    ad = arm.animation_data or arm.animation_data_create()
    tweak = ad.use_tweak_mode
    if tweak:
        ad.use_tweak_mode = False
    old, slot = ad.action, getattr(ad, "action_slot", None)
    ad.action = act
    try:
        pb = arm.pose.bones[bone]
        keep = (pb.location.copy(), pb.rotation_quaternion.copy(), pb.rotation_mode)
        pb.location = (0, 0, 0)
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1, 0, 0, 0)
        val = arm.get(prop) if prop else None
        for f in frames:
            pb.keyframe_insert("location", frame=f)
            pb.keyframe_insert("rotation_quaternion", frame=f)
            if prop:
                arm[prop] = 0.0
                arm.keyframe_insert(f'["{prop}"]', frame=f)
        pb.location, pb.rotation_quaternion, pb.rotation_mode = keep[0], keep[1], keep[2]
        if prop and val is not None:
            arm[prop] = val
    finally:
        ad.action = old
        if old is not None and slot is not None and getattr(ad, "action_slot", slot) != slot:
            ad.action_slot = slot


def _tracks(arm):
    ad = arm.animation_data if arm is not None else None
    return {t.name: t for t in ad.nla_tracks} if ad else {}


def sync_tracks(a):
    """Each rig gets the other's tracks it lacks (same name, same frames: the bone still, the shell closed).
    Returns the names added ([parent's], [cell's])."""
    from . import custom_actors as CA
    par, rig = a.armature, cell_rig(a)
    if par is None or rig is None:
        return [], []
    pt, ct = _tracks(par), _tracks(rig)
    added = ([], [])
    for src, dst, bone, prop, out in ((ct, par, ROOT_BONE if ROOT_BONE in par.data.bones else None, None, added[0]),
                                      (pt, rig, "prejoint", OPEN_PROP, added[1])):
        have = _tracks(dst)
        if bone is None and dst.data.bones:
            bone = dst.data.bones[0].name
        for name, t in src.items():
            if name in have or bone is None or not t.strips:
                continue
            f0, f1 = CA.track_range(t)
            act = bpy.data.actions.new(f"{dst.name}-{name}")
            _rest_keys(dst, act, bone, sorted({f0, f1}), prop)
            ad = dst.animation_data or dst.animation_data_create()
            nt = ad.nla_tracks.new()
            nt.name = name
            nt.strips.new(act.name, int(f0), act)
            out.append(nt.name)
    CA.sync_anims(a)
    return added


def open_at_end(a, track):
    """The Open / close value at the cell track's last frame (None: not keyed)."""
    from .custom_actors import fcurves
    t = _tracks(cell_rig(a)).get(track)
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
    par, rig = a.armature, cell_rig(a)
    if par is None or rig is None:
        return [("needs its rigs: Make Cell Rig", True)]
    if not rig_ok(rig):
        out.append((f"the cell rig '{rig.name}' isn't the fuel cell's skeleton ({', '.join(CELL_JOINTS)}): "
                    "Repair Cell Rig", True))
    if CA.CAM_BONE in par.data.bones and par.data.bones[CA.CAM_BONE].parent is None:
        out.append(("the 'camera' bone needs a parent bone (Make Camera Rig repairs it)", True))
    inc = CA.export_tracks(a)
    if not inc:
        out.append(("no animation: make the cell's tracks (NLA) on the cell rig, then Sync Cell Tracks", True))
    pt, ct = _tracks(par), _tracks(rig)
    for name in inc:
        t, c = pt.get(name), ct.get(name)
        if c is None:
            out.append((f"'{name}': the cell rig has no such track (Sync Cell Tracks)", True))
            continue
        if t is not None and c.strips and t.strips and CA.track_range(t) != CA.track_range(c):
            r0, r1 = CA.track_range(t), CA.track_range(c)
            out.append((f"'{name}': the parent rig's track is frames {r0[0]:g}-{r0[1]:g}, the cell rig's "
                        f"{r1[0]:g}-{r1[1]:g}: the same frames needed", True))
        v = open_at_end(a, name)
        if v is not None and v > 0.01:
            out.append((f"'{name}' ends with the shell open: the cell closes it at once when it lands", False))
    extra = [n for n in ct if n not in pt]
    if extra:
        out.append((f"cell rig track(s) {', '.join(extra)} not on the parent rig (Sync Cell Tracks)", False))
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


def fill_channels(js, binb):
    """Every joint animated in every animation (its rest values held where the exporter left a channel out:
    build-actor would put it at the origin)."""
    joints = js["skins"][0]["joints"]
    for anim in js.get("animations", []):
        if not anim.get("samplers"):
            continue
        have = {(c["target"].get("node"), c["target"].get("path")) for c in anim["channels"]}
        inp = max((s["input"] for s in anim["samplers"]), key=lambda i: js["accessors"][i]["count"])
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
    """(the cell's glb bytes, error): the cell rig's tracks of the actor's exported animations, the joints in the
    fuel cell's order, every joint animated, the animations fuel-cell-<name>-<anim>; no bone index fix (the game
    plays them on its own fuel cell)."""
    import os
    import tempfile
    from . import custom_actors as CA
    from .export import actors_export as X
    rig = cell_rig(a)
    n = CA.clean(a.name)
    if rig is None or not rig_ok(rig):
        return None, "the cell rig is missing or isn't the fuel cell's skeleton (Make Cell Rig)"
    tracks = CA.export_tracks(a)
    ad = rig.animation_data
    have = _tracks(rig)
    miss = [t for t in tracks if t not in have]
    if miss:
        return None, f"the cell rig has no track {', '.join(miss)} (Sync Cell Tracks)"
    vl = bpy.context.view_layer
    objs = [rig] + cell_meshes(a)
    if any(o.name not in vl.objects for o in objs):
        return None, f"'{rig.name}' / its meshes are in a collection excluded from the view layer: include it"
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
        if len(objs) == 1:
            st = _stub(scene, rig)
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
    X.unnest_from_joints(js)
    lack = reorder_joints(js, binb, CELL_JOINTS)
    if lack:
        return None, f"the cell glb lacks the joint(s) {', '.join(lack)}"
    fill_channels(js, binb)
    got = [x.get("name") for x in js.get("animations", [])]
    want = [X.anim_name(t) for t in tracks]
    if got != want:
        return None, (f"cell animation(s) {', '.join(w for w in want if w not in got) or '(order)'} not exported "
                      "(an empty or muted track on the cell rig?)")
    for an in js["animations"]:
        an["name"] = cell_anim_name(n, an["name"])
    js["buffers"][0]["byteLength"] = len(binb) + (-len(binb) % 4)
    return X._pack(js, binb), ""


def measure_ends(scene, a):
    """{animation: [x, y, z]}: main's place (game axes, from the actor) at each cell track's last frame. Leaves the
    frame and the tracks' solo as they were."""
    from . import custom_actors as CA
    from .export.actors_export import anim_name
    rig = cell_rig(a)
    ad = rig.animation_data if rig is not None else None
    if ad is None or "main" not in rig.pose.bones:
        return {}
    tr = [(x, ad.nla_tracks.get(x)) for x in CA.export_tracks(a)]
    tr = [(x, t) for x, t in tr if t is not None and t.strips]
    solo = {t.name: t.is_solo for t in ad.nla_tracks}
    frame = scene.frame_current
    tweak = ad.use_tweak_mode
    act, slot = ad.action, getattr(ad, "action_slot", None)
    out = {}
    try:
        if tweak:
            ad.use_tweak_mode = False
        if ad.action is not None:
            ad.action = None
        for x, t in tr:
            t.is_solo = True
            _f0, f1 = CA.track_range(t)
            scene.frame_set(int(math.floor(f1)), subframe=f1 - math.floor(f1))
            out[anim_name(x)] = game_point(rig.pose.bones["main"].head)
            t.is_solo = False
    finally:
        for t in ad.nla_tracks:
            t.is_solo = solo.get(t.name, False)
        try:
            if tweak:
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
    """Make the cell rig: the fuel cell's skeleton at the game's rest pose (animate main: the cell; its Open /
    close value slides the shell), a rough cell to see it, and the parent rig (a still root; Make Camera Rig adds
    the shot's camera)"""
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


class OG_OT_CaCellSync(bpy.types.Operator):
    """Give each rig the other's tracks it lacks (same name and frames): the cell's animations need their
    parent's (and the other way round)"""
    bl_idname = "og.ca_cell_sync"
    bl_label = "Sync Cell Tracks"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        from .custom_actors import active
        a = active(ctx.scene)
        if a is None or cell_rig(a) is None or a.armature is None:
            self.report({"ERROR"}, "Make Cell Rig first")
            return {"CANCELLED"}
        p, c = sync_tracks(a)
        self.report({"INFO"}, f"Added {len(p)} parent track(s), {len(c)} cell track(s)")
        return {"FINISHED"}


class OG_OT_CaCellKeyOpen(bpy.types.Operator):
    """Set the shell's Open / close value and key it at this frame (in the cell rig's active action / tweaked
    track)"""
    bl_idname = "og.ca_cell_key_open"
    bl_label = "Key Open / Close"
    bl_options = {"REGISTER", "UNDO"}
    value: FloatProperty(name="Open", default=1.0, min=0.0, max=1.0)

    def execute(self, ctx):
        from .custom_actors import active
        a = active(ctx.scene)
        rig = cell_rig(a) if a is not None else None
        if rig is None:
            return {"CANCELLED"}
        rig[OPEN_PROP] = float(self.value)
        rig.keyframe_insert(f'["{OPEN_PROP}"]')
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
        rig = cell_rig(a)
        l.operator("og.ca_cell_rig", icon="ARMATURE_DATA",
                   text="Make Cell Rig" if rig is None or not rig_ok(rig) else "Repair Cell Rig")
        pb = CA.camera_bone(a)
        l.operator("og.ca_camera_rig", icon="OUTLINER_OB_CAMERA",
                   text="Add Camera (Make Camera Rig)" if pb is None else "Repair Camera Rig")
        if rig is not None:
            r = l.row(align=True)
            if OPEN_PROP in rig.keys():
                r.prop(rig, f'["{OPEN_PROP}"]', text="Open / close", slider=True)
            r.operator("og.ca_cell_key_open", text="", icon="KEYFRAME").value = float(rig.get(OPEN_PROP, 1.0))
            l.operator("og.ca_cell_sync", icon="FILE_REFRESH")
        g = l.column(); g.enabled = False; g.scale_y = 0.7
        g.label(text="Animate the cell rig's 'main' bone (the cell); each NLA track", icon="INFO")
        g.label(text="is an animation, the parent rig's track of that name its camera", icon="BLANK1")
        g.label(text="Open / close: 0 closed .. 1 open (the shell's pieces slide out)", icon="BLANK1")
        g.label(text="Plays from the giving actor (or a Cell animation actor):", icon="BLANK1")
        g.label(text="the rigs' origin; the cell stays where 'main' ends", icon="BLANK1")
        g.label(text=f"Pick '{CA.clean(a.name)}' in an actor's Cell animation", icon="BLANK1")


CLASSES = (OG_OT_CellPick, OG_OT_CaCellRig, OG_OT_CaCellSync, OG_OT_CaCellKeyOpen, OG_PT_CaCell)
