# ───────────────────────────────────────────────────────────────────────
# operators/spawn.py — OpenGOAL Level Tools
#
# Spawn operators: create new entities, volumes, cameras, cutscene triggers, sound emitters, music zones, waypoints.
# ───────────────────────────────────────────────────────────────────────

from __future__ import annotations

from ..collections import is_actor
from ..collections import select_only
import bpy, os, re, json, subprocess, threading, time, math, mathutils
from pathlib import Path
from bpy.props import (StringProperty, BoolProperty, IntProperty,
                       EnumProperty, FloatProperty, CollectionProperty)
from bpy.types import Operator
from .. import db as _db
from ..data import ENTITY_DEFS, ALL_SFX_ITEMS, _is_custom_type
from ..collections import (
    _level_objects, _col_path_for_entity, _link_object_to_sub_collection, _COL_PATH_TRIGGERS,
    _COL_PATH_CAMERAS, _COL_PATH_SPAWNS, _COL_PATH_SOUND_EMITTERS, _COL_PATH_SPAWNABLE_PLATFORMS,
    _COL_PATH_WAYPOINTS,
)
from ..export import _actor_uses_navmesh, _vol_links, _vol_has_link_to, _rename_vol_for_links, log
from ..utils import _is_linkable, _is_aggro_target, _vol_for_target
from .. import model_preview as _mp
from .. import boundary_viz as _bviz
import re as _re

# ─── Rescued module-level symbols (from original operators.py) ────────────
_VALID_ETYPE_RE = _re.compile(r'^[a-z][a-z0-9\-]*$')



def _cp_clean(name):
    """A checkpoint name usable in a continue-point name: lowercase, a-z 0-9 -."""
    s = re.sub(r"[^a-z0-9-]+", "-", str(name).strip().lower()).strip("-")
    return s


def _cp_default_name(scene):
    """"start" for a level's first checkpoint, then cp1, cp2 ..."""
    from ..collections import spawn_uid
    used = {spawn_uid(o) for o in _level_objects(scene)
            if o.name.startswith("CHECKPOINT_") and not o.name.endswith("_CAM")}
    if "start" not in used:
        return "start"
    n = 1
    while f"cp{n}" in used:
        n += 1
    return f"cp{n}"


def _cp_object_name(obj_or_scene, name):
    from ..collections import _active_level_col, _resolve_vis_nick
    scene = bpy.context.scene
    return f"CHECKPOINT_{_resolve_vis_nick(_active_level_col(scene))}_{name}"


def _cp_name_get(self):
    from ..collections import spawn_uid
    return spawn_uid(self) or ""


def _cp_name_set(self, value):
    """Rename the checkpoint: the object, its _CAM anchor, volume links (and the other name references:
    actor_rename)."""
    from ..collections import spawn_uid
    name = _cp_clean(value)
    if not name or not self.name.startswith("CHECKPOINT_") or name == spawn_uid(self):
        return
    old = self.name
    uid = spawn_uid(self)
    prefix = old[:len(old) - len(uid)] if uid and old.endswith(uid) else "CHECKPOINT_"
    new = prefix + name
    if new in bpy.data.objects:
        return
    from ..actor_rename import rename_objects
    rename_objects({self: new})


class OG_OT_ToggleContinueFlag(Operator):
    bl_idname = "og.toggle_continue_flag"
    bl_label = "Continue Flag"
    bl_options = {"UNDO"}
    flag: StringProperty()

    @classmethod
    def description(cls, ctx, props):
        from .. import db
        f = next((f for f in db.continue_flags() if f["id"] == props.flag), None)
        return f"{props.flag}: {f['desc']}" if f else props.flag

    def execute(self, ctx):
        ob = ctx.active_object
        if ob is None or not hasattr(ob, "og_cp_flags"):
            return {"CANCELLED"}
        on = set(ob.og_cp_flags)
        on ^= {self.flag}
        ob.og_cp_flags = on
        return {"FINISHED"}


class OG_OT_SpawnCheckpoint(Operator):
    bl_idname = "og.spawn_checkpoint"
    bl_label  = "Add Checkpoint"
    bl_description = (
        "Place a checkpoint (continue point) at the 3D cursor. The level's "
        "first one is \"start\", where Build & Play spawns"
    )
    bl_options = {"REGISTER", "UNDO"}
    name: StringProperty(name="Name", default="",
                         description="Continue point <level>-<name>; blank = start / cp1, cp2 ...")

    def invoke(self, ctx, event):
        from ..collections import _active_level_col
        if _active_level_col(ctx.scene) is None:     # (its name has the level's nickname: an error without one)
            self.report({"ERROR"}, "Make or pick a level first: a checkpoint belongs to a level")
            return {"CANCELLED"}
        self.name = _cp_default_name(ctx.scene)
        return ctx.window_manager.invoke_props_dialog(self)

    def execute(self, ctx):
        from ..collections import spawn_uid, _active_level_col
        if _active_level_col(ctx.scene) is None:
            self.report({"ERROR"}, "Make or pick a level first: a checkpoint belongs to a level")
            return {"CANCELLED"}
        name = _cp_clean(self.name) or _cp_default_name(ctx.scene)
        used = {spawn_uid(o) for o in _level_objects(ctx.scene)
                if o.name.startswith("CHECKPOINT_") and not o.name.endswith("_CAM")}
        if name in used or _cp_object_name(ctx.scene, name) in bpy.data.objects:
            self.report({"ERROR"}, f"This level already has a checkpoint named '{name}'")
            return {"CANCELLED"}
        _object_mode(ctx)
        bpy.ops.object.empty_add(type="CONE", location=ctx.scene.cursor.location)
        o = ctx.active_object
        o.name = _cp_object_name(ctx.scene, name); o.show_name = True
        o.empty_display_size = 1.2; o.color = (1.0, 0.85, 0.0, 1.0)
        o.rotation_euler[2] = math.pi  # cone tip points +Y by default; flip to -Y (game forward)
        o["og_checkpoint_radius"] = 3.0
        _link_object_to_sub_collection(ctx.scene, o, *_COL_PATH_SPAWNS)
        self.report({"INFO"}, f"Added {o.name}")
        return {"FINISHED"}

class OG_OT_SpawnLoadBoundary(Operator):
    bl_idname = "og.spawn_load_boundary"
    bl_options = {"REGISTER", "UNDO"}
    bl_label  = "Add Load Boundary"
    bl_description = (
        "Add a load-boundary plane at the 3D cursor. Crossing it fires the "
        "forward/backward commands (load / display / vis / checkpt). Edit the "
        "mesh to shape the crossing surface — an edge/polyline makes a vertical "
        "wall; a flat face with the Closed flag makes an area. Set commands in "
        "the Object Settings panel."
    )
    def execute(self, ctx):
        n = len([o for o in _level_objects(ctx.scene)
                 if o.type == "MESH" and o.name.startswith("LOADBND_")])
        nm = f"LOADBND_{n}"
        # Default geometry: a 2-vertex edge = an open wall (default, Closed off).
        # Add more verts for a longer polyline, or make a face + enable Closed
        # for an area boundary.
        mesh = bpy.data.meshes.new(nm)
        mesh.from_pydata([(-2.0, 0.0, 0.0), (2.0, 0.0, 0.0)], [(0, 1)], [])
        mesh.update()
        o = bpy.data.objects.new(nm, mesh)
        ctx.scene.collection.objects.link(o)
        o.location = ctx.scene.cursor.location
        o.show_name = True
        o.display_type = "SOLID"
        o.color = (1.0, 0.4, 0.0, 0.6)   # orange — distinct from green trigger volumes
        o.set_invisible = True
        o.ignore        = True
        select_only(o, ctx)
        _link_object_to_sub_collection(ctx.scene, o, *_COL_PATH_TRIGGERS)
        # Attach the viewport-only visualization modifier (turns the flat
        # polyline/face into a 3D wall / filled area).
        try:
            _bviz.add_modifier(o)
        except Exception:
            pass
        self.report({"INFO"}, f"Added {nm} — set commands in Object Settings")
        return {"FINISHED"}


class OG_OT_SpawnCamAnchor(Operator):
    bl_idname = "og.spawn_cam_anchor"
    bl_options = {"REGISTER", "UNDO"}
    bl_label  = "Add Spawn Camera"
    bl_description = (
        "Place a camera-anchor empty linked to the selected CHECKPOINT_ empty. "
        "This sets the camera position and orientation used when the player respawns at that point."
    )
    def execute(self, ctx):
        sel = ctx.active_object
        if sel is None or sel.type != "EMPTY":
            self.report({"ERROR"}, "Select a checkpoint first")
            return {"CANCELLED"}
        is_spawn = sel.name.startswith("CHECKPOINT_")
        if not is_spawn:
            self.report({"ERROR"}, "Selected object must be a checkpoint")
            return {"CANCELLED"}
        cam_name = sel.name + "_CAM"
        if ctx.scene.objects.get(cam_name):
            self.report({"WARNING"}, f"{cam_name} already exists")
            return {"CANCELLED"}
        # Place camera 6m behind and 3m above spawn in Blender space
        offset = mathutils.Vector((0.0, -6.0, 3.0))
        loc    = sel.matrix_world.translation + sel.matrix_world.to_3x3() @ offset
        _object_mode(ctx)
        bpy.ops.object.empty_add(type="ARROWS", location=loc)
        o = ctx.active_object
        o.name = cam_name; o.show_name = True
        o.empty_display_size = 0.8; o.color = (0.2, 0.6, 1.0, 1.0)
        # Point it toward the spawn (face -Z toward spawn so camera looks at it)
        direction = sel.matrix_world.translation - loc
        if direction.length > 1e-4:
            rot_quat = direction.to_track_quat('-Z', 'Y')
            o.rotation_euler = rot_quat.to_euler()
        # Parent to the spawn/checkpoint so it moves with it
        o.parent = sel
        o.matrix_parent_inverse = sel.matrix_world.inverted()
        _link_object_to_sub_collection(ctx.scene, o, *_COL_PATH_SPAWNS)
        # keep the checkpoint selected so its settings / position stay editable
        o.select_set(False)
        sel.select_set(True)
        ctx.view_layer.objects.active = sel
        self.report({"INFO"}, f"Added {cam_name}")
        return {"FINISHED"}

def _object_mode(ctx):
    """Out of Edit / other modes before an add operator: in Edit Mode a primitive goes into the edited
    mesh (which the spawner then took for the new object) and empty / camera adds fail."""
    if ctx.mode != "OBJECT" and ctx.view_layer.objects.active is not None:
        bpy.ops.object.mode_set(mode="OBJECT")


def make_actor(ctx, etype, location, name=None, variant=None, variant_sub=None, preview=True, level=None):
    """A new ACTOR_<etype>_<n> empty at location (in its level sub-collection):
    DB look (shape, size, colour, rotation offset / locks), the variant and its
    default values, every field's default, field drivers and the model
    preview. name: the uid part (<n>); taken -> <name>-1, -2 ... level: the
    level collection to put it in (Convert Entities: the source's level), else
    the active level. Used by Add Entity and the GOAL file import."""
    from ..collections import free_object_name, next_actor_name
    info = ENTITY_DEFS.get(etype, {})
    if name:
        base = f"ACTOR_{etype}_{name}"
        o_name = base if base not in bpy.data.objects else free_object_name(base + "-", 1)
    else:
        o_name = next_actor_name(ctx.scene, etype)
    o = bpy.data.objects.new(o_name, None)
    o.empty_display_type = info.get("shape", "SPHERE")
    o.location = location
    o.show_name = True
    custom = _is_custom_type(etype)
    o.empty_display_size = 0.5 if custom else (_db.empty_size(etype) or 1.0)   # DB "empty_size" (actor / parent / category)
    o.color = (0.6, 1.0, 0.2, 1.0) if custom else _db.actor_color(etype)      # category color; custom types yellow-green
    # DB rotation: the starting offset first, then the axis locks
    _rot = _db.rotation_offset(etype)
    if _rot:
        o.rotation_euler = [math.radians(a) for a in _rot]
    o.lock_rotation = _db.rotation_lock(etype)
    o.show_axis = bool((_db.find_actor(etype) or {}).get("show_axis"))   # DB "show_axis": its rotation matters (Actor Light)
    if level is not None:            # straight into that level's sub-collection (a new object: in no other one)
        from ..collections import _ensure_sub_collection
        _ensure_sub_collection(level, *_col_path_for_entity(etype)).objects.link(o)
    else:
        ctx.scene.collection.objects.link(o)
        _link_object_to_sub_collection(ctx.scene, o, *_col_path_for_entity(etype))   # (custom: Custom Types)
    # Variant selection -> the actor's variant field (crate types, bridge variants, ...)
    _vf = _db.variant_field(etype)
    if _vf and variant:
        o[_vf["key"]] = variant
        from ..data import spawn_sub_field
        _sf = spawn_sub_field(etype, variant)
        if _sf and variant_sub:
            o[_sf["key"]] = variant_sub
    if custom:                       # sized to its model (the placed variant's), like the vanilla actors' previews
        from .. import custom_actors as _CA
        _CA.size_placed_empty(_CA.actor_by_name(ctx.scene, etype), o)
    # The selected variant's default field values (e.g. crate contents per
    # type), before the generic default seeding below.
    for _vk, _vv in _db.actor_variant(etype, lambda k, d=None: o.get(k, d)).get("defaults", {}).items():
        o[_vk] = _vv
    # Seed default custom props from the DB so UI fields render: every exported
    # field of the actor's panels; won't overwrite props already set above.
    for _f in [f for f in _db.inherited_fields(etype) if not _db._field_is_output_only(f)]:
        _k = _f.get("key")
        if _k and _k not in o:
            _dv = _db.field_default(_f, etype)
            if _dv is not None:
                o[_k] = _dv
        if _k and _f.get("type") == "color" and _k in o:   # Blender colour picker
            o.id_properties_ui(_k).update(subtype="COLOR", min=0.0, max=1.0, soft_min=0.0, soft_max=1.0)
    # DB field drivers (e.g. launcher spring height -> arrow length)
    from ..utils import apply_db_drivers
    apply_db_drivers(o, etype)
    if preview and _mp.previews_on():
        # never fails the spawn; a model not in the file yet loads right after (the actor is usable at once)
        if not _mp.try_attach_preview(ctx, etype, o, defer=True):
            o["_og_no_preview"] = True
    return o


class OG_OT_SpawnEntity(Operator):
    bl_idname = "og.spawn_entity"
    bl_options = {"REGISTER", "UNDO"}
    bl_label  = "Add Entity"
    bl_description = "Place selected entity at the 3D cursor"
    # Which OGProperties prop holds the selected type. Sub-panels set this
    # so the operator reads from the correct per-category dropdown.
    source_prop: bpy.props.StringProperty(default="entity_type")

    def execute(self, ctx):
        props = ctx.scene.og_props
        # Read from the per-category prop if specified, else fall back to entity_type
        etype = getattr(props, self.source_prop, None) or props.entity_type
        # Keep entity_type in sync so export / wiki preview stay consistent
        if hasattr(props, "entity_type"):
            try: props.entity_type = etype
            except Exception: pass
        pre_sel = list(ctx.selected_objects)
        sv = getattr(ctx.scene.og_props, "spawn_variant", "")
        ss = getattr(ctx.scene.og_props, "spawn_variant_sub", "")
        o = make_actor(ctx, etype, ctx.scene.cursor.location,
                       variant=sv if sv and sv != "NONE" else None, variant_sub=ss if ss and ss != "NONE" else None)
        if _db.needs_navmesh(etype):
            self.report({"WARNING"},
                f"Added {o.name}  —  link it to a nav-mesh: "
                f"without one it idles / notices but won't pathfind.")
        elif _db.needs_pathb(etype):
            self.report({"WARNING"},
                f"Added {o.name}  —  needs two paths: 'path' and 'pathb' "
                f"(Path panel > Add Path for the second route).")
        elif _db.needs_path(etype):
            self.report({"WARNING"},
                f"Added {o.name}  —  needs a path (waypoints or a curve in the Path panel). "
                f"It will crash or error at runtime without one.")
        elif _db.is_prop(etype):
            self.report({"INFO"}, f"Added {o.name}  (prop — idle animation only, no AI/combat)")
        else:
            self.report({"INFO"}, f"Added {o.name}")
        if ENTITY_DEFS.get(etype, {}).get("glb") and o.get("_og_no_preview"):
            self.report({"WARNING"}, f"No GLB for {etype} — delete decompiler_out/jak1/ and re-run extractor")
        o.pop("_og_no_preview", None)

        for msg in auto_connect(ctx, o, etype, pre_sel):
            self.report({"INFO"}, msg)
        select_only(o, ctx)
        return {"FINISHED"}

def auto_connect(ctx, o, etype, pre_sel):
    """Preference "Connect spawned actors to the selection": what was selected
    before spawning gets linked: curves -> path, a nav-mesh (or an actor that
    has one -> its nav-mesh-actor) -> nav-mesh, a VOL_ volume -> volume.
    Returns messages for what was linked."""
    from ..paths_core import pref
    if not pref("auto_connect_spawn", True):
        return []
    from .links import _is_navmesh
    from ..data import _actor_set_link
    done = []
    if _db.uses_waypoints(etype):
        for c in [x for x in pre_sel if x.type == "CURVE"]:
            src = o.og_waypoint_sources.add()
            src.obj = c
            done.append(f"path: {c.name}")
    if _actor_uses_navmesh(etype):
        nm = next((x for x in pre_sel if _is_navmesh(x)), None)
        owner = next((x for x in pre_sel if x.name.startswith("ACTOR_") and x.get("og_navmesh_link")), None)
        if nm is not None:
            bpy.ops.og.link_navmesh_to(actor_name=o.name, target_name=nm.name)
            done.append(f"nav-mesh: {nm.name}")
        elif owner is not None and _db.link_slot(etype, "nav-mesh-actor", 0):
            _actor_set_link(o, "nav-mesh-actor", 0, owner.name)
            done.append(f"nav-mesh-actor: {owner.name}")
    if _db.needs_vol(etype):
        for v in [x for x in pre_sel if x.type == "MESH" and x.name.startswith("VOL_")][:1]:
            bpy.ops.og.add_link_from_selection(vol_name=v.name, target_name=o.name)
            done.append(f"volume: {v.name}")
    if done:
        log(f"  [spawn] {o.name} connected to the selection: {', '.join(done)}")
    return [f"{o.name} connected to the selection: {', '.join(done)}"] if done else []


def _actor_search_items(self, ctx):
    """Every spawnable actor, plus one entry per variant ("Label — Variant")."""
    items = []
    for et, info in ENTITY_DEFS.items():
        if (_db.find_actor(et) or {}).get("category") in (None, "Hidden"):
            continue
        label = info.get("label", et)
        choices = _db.variant_choices(et)
        if choices:
            for c in choices:
                vid = c.get("id", c.get("value"))
                items.append((f"{et}|{vid}", f"{label} — {c.get('label', vid)}", et))
        else:
            items.append((et, label, et))
    _ADD_ITEMS[:] = [(a, b, c, i) for i, (a, b, c) in enumerate(sorted(items, key=lambda x: x[1].lower()))]
    return _ADD_ITEMS


_ADD_ITEMS: list = []


class OG_OT_AddActorSearch(Operator):
    """Add an OpenGOAL actor at the 3D cursor: search by name (variants listed too)"""
    bl_idname   = "og.add_actor_search"
    bl_label    = "OpenGOAL Object"
    bl_options  = {"UNDO"}          # no redo panel: everything is picked in the search
    bl_property = "etype"
    etype: bpy.props.EnumProperty(name="Actor", items=_actor_search_items)

    def invoke(self, ctx, event):
        ctx.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

    def execute(self, ctx):
        et, _, vid = self.etype.partition("|")
        ctx.scene.og_props.entity_type = et
        r = bpy.ops.og.spawn_entity()
        vf = _db.variant_field(et)
        if vid and vf and "FINISHED" in r:
            bpy.ops.og.set_actor_enum_field(prop_key=vf["key"], value=vid)
        return {"FINISHED"} if "FINISHED" in r else {"CANCELLED"}


def draw_add_menu(self, ctx):
    """Shift+A: "OpenGOAL Object" at the bottom of the Add menu (opens the
    search first; the Add menu runs operators without invoke by default)."""
    self.layout.separator()
    self.layout.operator_context = "INVOKE_REGION_WIN"
    self.layout.operator("og.add_actor_search", text="OpenGOAL Object", icon="OUTLINER_OB_EMPTY")


class OG_OT_DuplicateEntity(Operator):
    """Duplicate the selected ACTOR empty and re-attach its preview mesh."""
    bl_idname   = "og.duplicate_entity"
    bl_label    = "Duplicate Entity"
    bl_description = "Duplicate this entity and carry its preview mesh to the copy"
    bl_options  = {"UNDO"}

    def execute(self, ctx):
        srcs = [o for o in ctx.selected_objects
                if is_actor(o)]
        if not srcs:
            self.report({"ERROR"}, "Select an ACTOR_ empty first")
            return {"CANCELLED"}

        src_names = [o.name for o in srcs]
        new_names = []
        for sname in src_names:
            src = ctx.scene.objects.get(sname)
            if src is None:
                continue
            parts = src.name.split("_", 2)
            if len(parts) < 3:
                continue
            etype = parts[1]

            # Duplicate just the empty (no children) via ops.
            bpy.ops.object.select_all(action="DESELECT")
            src.select_set(True)
            ctx.view_layer.objects.active = src
            bpy.ops.object.duplicate(linked=False, mode="TRANSLATION")
            new_empty = ctx.active_object

            # Fresh unique ACTOR_<etype>_<n> name.
            prefix = f"ACTOR_{etype}_"
            existing = {o.name for o in bpy.data.objects}
            n = 0
            while f"{prefix}{n}" in existing:
                n += 1
            new_empty.name = f"{prefix}{n}"

            # Strip any preview children the duplicate inherited, then re-attach
            # a fresh independent preview.
            _mp.remove_preview(new_empty)
            for child in list(new_empty.children):
                if child.get(_mp._PREVIEW_PROP) or child.get(_mp._WAYPOINT_PREVIEW_PROP):
                    bpy.data.objects.remove(child, do_unlink=True)
            _mp.try_attach_preview(ctx, etype, new_empty, "duplicate_entity model_preview", defer=True)
            new_names.append(new_empty.name)

        # Leave the new duplicates selected.
        bpy.ops.object.select_all(action="DESELECT")
        for nm in new_names:
            o = ctx.scene.objects.get(nm)
            if o:
                o.select_set(True)
        if new_names:
            ctx.view_layer.objects.active = ctx.scene.objects.get(new_names[-1])
        self.report({"INFO"}, f"Duplicated {len(new_names)} actor(s)")
        return {"FINISHED"}

class OG_OT_ClearPreviews(Operator):
    bl_idname   = "og.clear_previews"
    bl_options = {"REGISTER", "UNDO"}
    bl_label    = "Clear Preview Models"
    bl_description = "Remove all enemy preview meshes from the scene"

    def execute(self, ctx):
        n = _mp.remove_all_previews(ctx.scene)
        self.report({"INFO"}, f"Removed {n} preview mesh{'es' if n != 1 else ''}")
        return {"FINISHED"}

def sound_radius_driver(o):
    """The emitter's sphere shows its radius: empty_display_size is driven by
    og_sound_radius (editing the radius resizes the sphere)."""
    fc = o.driver_add("empty_display_size")
    drv = fc.driver
    drv.type = "SCRIPTED"
    v = drv.variables.new()
    v.name = "r"
    v.type = "SINGLE_PROP"
    v.targets[0].id = o
    v.targets[0].data_path = '["og_sound_radius"]'
    drv.expression = "max(r, 0.1)"


class OG_OT_PickSound(Operator):
    """Open sound picker — choose a sound then click OK to place an emitter"""
    bl_idname   = "og.pick_sound"
    bl_label    = "Pick Sound"
    bl_property = "sfx_sound"

    sfx_sound: bpy.props.EnumProperty(
        name="Sound",
        description="Select a sound to place",
        items=ALL_SFX_ITEMS,
    )
    # set: change this placed emitter's sound instead of the one to place
    target_name: bpy.props.StringProperty(options={"SKIP_SAVE"})

    def execute(self, ctx):
        snd = self.sfx_sound.split("__")[0] if "__" in self.sfx_sound else self.sfx_sound
        tgt = bpy.data.objects.get(self.target_name) if self.target_name else None
        if tgt is not None:
            tgt["og_sound_name"] = snd
            self.report({"INFO"}, f"{tgt.name}: sound {snd}")
            return {"FINISHED"}
        # Just store the selected sound — emitter is placed separately via Add Emitter
        ctx.scene.og_props.sfx_sound = self.sfx_sound
        self.report({"INFO"}, f"Sound selected: {snd}")
        return {"FINISHED"}

    def invoke(self, ctx, event):
        self.sfx_sound = ctx.scene.og_props.sfx_sound
        ctx.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

class OG_OT_AddSoundEmitter(Operator):
    """Add a sound emitter empty at the 3D cursor"""
    bl_idname  = "og.add_sound_emitter"
    bl_label   = "Add Sound Emitter"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        props = ctx.scene.og_props
        snd   = props.sfx_sound.split("__")[0] if "__" in props.sfx_sound else props.sfx_sound
        if not snd:
            snd = "waterfall"
        existing = [o for o in _level_objects(ctx.scene) if o.name.startswith("AMBIENT_snd")]
        idx  = len(existing) + 1
        name = f"AMBIENT_snd{idx:03d}"

        _object_mode(ctx)
        bpy.ops.object.empty_add(type="SPHERE", location=ctx.scene.cursor.location)
        o = ctx.active_object
        o.name = name
        o.show_name = True
        o.empty_display_size = max(0.3, props.ambient_default_radius * 0.05)
        o.color = (0.2, 0.8, 1.0, 1.0)

        # Stamp editable custom props
        o["og_sound_name"]   = snd
        o["og_sound_radius"] = props.ambient_default_radius
        o["og_sound_mode"]   = "loop"
        sound_radius_driver(o)

        _link_object_to_sub_collection(ctx.scene, o, *_COL_PATH_SOUND_EMITTERS)
        self.report({"INFO"}, f"Added '{name}' → {snd}")
        return {"FINISHED"}

class OG_OT_AddMusicZone(Operator):
    """Add a music ambient zone (sphere) at the 3D cursor.
    When the player enters the bsphere the engine calls set-setting! 'music.
    One large zone covering the whole level is the standard setup."""
    bl_idname  = "og.add_music_zone"
    bl_label   = "Add Music Zone"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        props = ctx.scene.og_props
        bank     = props.og_music_amb_bank
        flava    = props.og_music_amb_flava
        priority = props.og_music_amb_priority
        radius   = props.og_music_amb_radius

        existing = [o for o in _level_objects(ctx.scene) if o.name.startswith("AMBIENT_mus")]
        idx  = len(existing) + 1
        name = f"AMBIENT_mus{idx:03d}"

        _object_mode(ctx)
        bpy.ops.object.empty_add(type="SPHERE", location=ctx.scene.cursor.location)
        o = ctx.active_object
        o.name = name
        o.show_name = True
        o.empty_display_size = max(0.3, radius * 0.04)
        o.color = (1.0, 0.85, 0.1, 1.0)   # gold — distinct from sound emitters (cyan)

        o["og_music_bank"]     = bank
        o["og_music_flava"]    = flava
        o["og_music_priority"] = priority
        o["og_music_radius"]   = radius

        _link_object_to_sub_collection(ctx.scene, o, *_COL_PATH_SOUND_EMITTERS)
        self.report({"INFO"}, f"Added '{name}' → music:{bank} flava:{flava}")
        return {"FINISHED"}

class OG_OT_SpawnCamera(Operator):
    bl_idname = "og.spawn_camera"
    bl_options = {"REGISTER", "UNDO"}
    bl_label  = "Add Camera"
    bl_description = (
        "Place a Blender camera at the 3D cursor.\n"
        "Named CAMERA_0, CAMERA_1 etc.\n"
        "Look through it with Numpad-0 to preview the game view.\n"
        "Link a trigger volume mesh with 'Link Trigger Volume'."
    )
    def execute(self, ctx):
        n = len([o for o in _level_objects(ctx.scene)
                 if o.name.startswith("CAMERA_") and o.type == "CAMERA"])
        from ..collections import free_object_name
        cam_name = free_object_name("CAMERA_", n)    # (CAMERA_n of another level / scene: no ".001")
        at = ctx.scene.og_props.camera_spawn_at
        rv3d = ctx.space_data.region_3d if ctx.space_data and ctx.space_data.type == "VIEW_3D" else None
        if rv3d is None:
            rv3d = next((a.spaces.active.region_3d for a in (ctx.screen.areas if ctx.screen else ())
                         if a.type == "VIEW_3D"), None)
        if at == "VIEWPORT" and rv3d is not None:
            # the camera where the viewport looks from (its view matrix inverted)
            m = rv3d.view_matrix.inverted()
            _object_mode(ctx)
            bpy.ops.object.camera_add(location=m.translation, rotation=m.to_euler())
        elif at == "CURSOR_DEFAULT":
            _object_mode(ctx)
            bpy.ops.object.camera_add(location=ctx.scene.cursor.location, rotation=(0.0, 0.0, 0.0), align="WORLD")
        else:   # the 3D cursor, facing the way the view looks
            rot = rv3d.view_rotation.to_euler() if rv3d is not None else (0.0, 0.0, 0.0)
            _object_mode(ctx)
            bpy.ops.object.camera_add(location=ctx.scene.cursor.location, rotation=rot)
        o = ctx.active_object
        # Set name twice: Blender resolves duplicate data-block names after the
        # first assignment, so the second set lands the exact name we want.
        o.name      = cam_name
        o.name      = cam_name
        o.data.name = cam_name
        o.show_name = True
        o.color = (0.0, 0.8, 0.9, 1.0)
        # Default custom properties — every camera field's default comes from
        # the DB "Cameras" section (follow-cam string defaults mirror the
        # engine's *CAMERA-bank*, so Follow mode starts like the normal camera).
        from .. import db as _db
        o["og_cam_mode"]    = "fixed"
        o["og_cam_look_at"] = ""
        for f in _db.cameras().get("fields", []):
            o[f["key"]] = f.get("default", 0.0)
        camera_fov_driver(o)
        _link_object_to_sub_collection(ctx.scene, o, *_COL_PATH_CAMERAS)
        self.report({"INFO"}, f"Added {o.name}  |  Numpad-0 to look through it")
        return {"FINISHED"}

def camera_fov_driver(o):
    """The Blender camera shows the game FOV: lens unit Field of View
    (horizontal), its angle driven by og_cam_fov (0 = the game's 64). The
    angle itself can't take a driver, so the focal length is driven from the
    FOV and the sensor width (angle = 2 atan(sensor / 2 lens)). The sensor
    width is written into the expression: reading it from the camera made the
    driver depend on its own camera (a dependency cycle, unstable)."""
    cam = o.data
    cam.lens_unit = "FOV"
    cam.sensor_fit = "HORIZONTAL"
    try:
        cam.driver_remove("lens")
    except TypeError:
        pass
    fc = cam.driver_add("lens")
    drv = fc.driver
    drv.type = "SCRIPTED"
    v = drv.variables.new()
    v.name = "fov"
    v.type = "SINGLE_PROP"
    v.targets[0].id_type = "OBJECT"
    v.targets[0].id = o
    v.targets[0].data_path = '["og_cam_fov"]'
    drv.expression = f"{cam.sensor_width:g} / (2 * tan(radians(fov if fov > 0 else 64.0) / 2))"


def fix_camera_drivers(*_a):
    """Cameras from older versions: their lens driver read the camera's own sensor
    width (a dependency cycle). Rebuilt without it; returns how many."""
    n = 0
    for o in bpy.data.objects:
        if o.type != "CAMERA" or not o.name.startswith("CAMERA_") or o.library is not None:
            continue
        ad = o.data.animation_data
        fc = ad and next((f for f in ad.drivers if f.data_path == "lens"), None)
        if fc is not None and any(v.name == "sw" for v in fc.driver.variables):
            camera_fov_driver(o); n += 1
    return n


class OG_OT_SpawnVolume(Operator):
    """Spawn a generic trigger volume (VOL_N wireframe cube).
    If the active object is a linkable target (CAMERA_, SPAWN_, CHECKPOINT_),
    the volume is auto-linked to it immediately on spawn."""
    bl_idname = "og.spawn_volume"
    bl_options = {"REGISTER", "UNDO"}
    bl_label  = "Add Trigger Volume"
    bl_description = (
        "Add a box mesh trigger volume at the 3D cursor. "
        "If a camera, spawn, or checkpoint is selected, it auto-links."
    )
    def execute(self, ctx):
        n = len([o for o in _level_objects(ctx.scene)
                 if o.type == "MESH" and o.name.startswith("VOL_")])
        _object_mode(ctx)
        bpy.ops.mesh.primitive_cube_add(size=4.0, location=ctx.scene.cursor.location)
        vol = ctx.active_object
        vol.name = f"VOL_{n}"
        vol["og_vol_id"] = n          # numeric id used for naming when 0 or 2+ links
        vol.show_name = True
        vol.display_type = "WIRE"
        vol.color = (0.0, 0.9, 0.3, 0.4)
        vol.set_invisible = True
        vol.set_collision = True
        vol.ignore        = True

        # Auto-link if a target name was stamped on the scene by invoke()
        target_name = ctx.scene.get("_pending_vol_target", "")
        if target_name:
            target = ctx.scene.objects.get(target_name)
            if target:
                links = _vol_links(vol)
                entry = links.add()
                entry.target_name = target_name
                entry.behaviour   = "cue-chase"
                _rename_vol_for_links(vol)
                ctx.scene["_pending_vol_target"] = ""
                _link_object_to_sub_collection(ctx.scene, vol, *_COL_PATH_TRIGGERS)
                self.report({"INFO"}, f"Added and linked {vol.name} → {target_name}")
                return {"FINISHED"}

        ctx.scene["_pending_vol_target"] = ""
        _link_object_to_sub_collection(ctx.scene, vol, *_COL_PATH_TRIGGERS)
        self.report({"INFO"}, f"Added {vol.name}  —  select volume + target → Link in Triggers panel")
        return {"FINISHED"}

    def invoke(self, ctx, event):
        # Store active object name before adding geometry changes active
        sel = ctx.active_object
        if sel and _is_linkable(sel):
            # Block duplicate camera/checkpoint links; aggro targets allow multiple
            if not _is_aggro_target(sel):
                existing = _vol_for_target(ctx.scene, sel.name)
                if existing:
                    self.report({"WARNING"}, f"{sel.name} already has {existing.name} linked — unlink first")
                    return {"CANCELLED"}
            ctx.scene["_pending_vol_target"] = sel.name
        else:
            ctx.scene["_pending_vol_target"] = ""
        return self.execute(ctx)

class OG_OT_SpawnVolumeAutoLink(Operator):
    """Internal: spawn a volume and auto-link to the given target."""
    bl_idname = "og.spawn_volume_autolink"
    bl_options = {"REGISTER", "UNDO"}
    bl_label  = "Add & Link Trigger Volume"
    bl_description = "Spawn a trigger volume and immediately link it to the active object"

    target_name: bpy.props.StringProperty()

    def execute(self, ctx):
        target = ctx.scene.objects.get(self.target_name)
        if not target:
            self.report({"ERROR"}, f"Target {self.target_name} not found")
            return {"CANCELLED"}
        # Cameras / checkpoints: 1:1 (block duplicate). Aggro enemies: allow multiple.
        if not _is_aggro_target(target):
            existing = _vol_for_target(ctx.scene, self.target_name)
            if existing:
                self.report({"WARNING"}, f"{self.target_name} already linked to {existing.name} — unlink first")
                return {"CANCELLED"}
        n = len([o for o in _level_objects(ctx.scene) if o.type == "MESH" and o.name.startswith("VOL_")])
        # Place at target location
        _object_mode(ctx)
        bpy.ops.mesh.primitive_cube_add(size=4.0, location=target.location)
        vol = ctx.active_object
        vol.name = f"VOL_{n}"   # interim — _rename_vol_for_links replaces this
        vol["og_vol_id"] = n
        vol.show_name = True
        vol.display_type = "WIRE"
        vol.set_invisible = True
        vol.set_collision = True
        vol.ignore        = True
        if target.type == "CAMERA":
            vol.color = (0.0, 0.9, 0.3, 0.4)   # green — camera
        elif _is_aggro_target(target):
            vol.color = (1.0, 0.3, 0.0, 0.4)   # red-orange — aggro
        else:
            vol.color = (1.0, 0.85, 0.0, 0.4)  # yellow — checkpoint
        links = _vol_links(vol)
        entry = links.add()
        entry.target_name = self.target_name
        entry.behaviour   = "cue-chase"
        _rename_vol_for_links(vol)
        _link_object_to_sub_collection(ctx.scene, vol, *_COL_PATH_TRIGGERS)
        self.report({"INFO"}, f"Added {vol.name} → {self.target_name}")
        return {"FINISHED"}

class OG_OT_SpawnAggroTrigger(Operator):
    """Spawn a new trigger volume at an enemy's location and link it as aggro.
    Used by the per-enemy 'Add Aggro Trigger' button in the selected-actor panel.
    Multiple aggro triggers per enemy are allowed.
    """
    bl_idname   = "og.spawn_aggro_trigger"
    bl_label    = "Add Aggro Trigger"
    bl_options  = {"REGISTER", "UNDO"}
    bl_description = "Spawn a new trigger volume at this enemy and link it as aggro"

    target_name: bpy.props.StringProperty()

    def execute(self, ctx):
        target = ctx.scene.objects.get(self.target_name)
        if not target:
            self.report({"ERROR"}, f"Target '{self.target_name}' not found")
            return {"CANCELLED"}
        if not _is_aggro_target(target):
            self.report({"ERROR"}, f"{self.target_name} is not a nav-enemy")
            return {"CANCELLED"}
        n = len([o for o in _level_objects(ctx.scene)
                 if o.type == "MESH" and o.name.startswith("VOL_")])
        _object_mode(ctx)
        bpy.ops.mesh.primitive_cube_add(size=4.0, location=target.location)
        vol = ctx.active_object
        vol.name = f"VOL_{n}"
        vol["og_vol_id"] = n
        vol.show_name = True
        vol.display_type = "WIRE"
        vol.color = (1.0, 0.3, 0.0, 0.4)   # red-orange aggro
        vol.set_invisible = True
        vol.set_collision = True
        vol.ignore        = True
        links = _vol_links(vol)
        entry = links.add()
        entry.target_name = self.target_name
        entry.behaviour   = "cue-chase"
        _rename_vol_for_links(vol)
        _link_object_to_sub_collection(ctx.scene, vol, *_COL_PATH_TRIGGERS)
        self.report({"INFO"}, f"Added {vol.name} → {self.target_name}")
        return {"FINISHED"}

class OG_OT_SpawnCamAlign(Operator):
    bl_idname = "og.spawn_cam_align"
    bl_options = {"REGISTER", "UNDO"}
    bl_label  = "Add Player Anchor"
    bl_description = (
        "Add a CAMERA_N_ALIGN empty for standoff (side-scroller) mode.\n"
        "Place this at the player position the camera tracks.\n"
        "The camera stays at a fixed offset from this anchor."
    )
    def execute(self, ctx):
        sel = ctx.active_object
        if not sel or not sel.name.startswith("CAMERA_") or sel.type != "CAMERA":
            self.report({"ERROR"}, "Select a CAMERA_N camera first")
            return {"CANCELLED"}
        align_name = sel.name + "_ALIGN"
        if bpy.data.objects.get(align_name):        # (any scene: a clash would make ".001")
            self.report({"WARNING"}, f"{align_name} already exists")
            return {"CANCELLED"}
        _object_mode(ctx)
        bpy.ops.object.empty_add(type="PLAIN_AXES", location=ctx.scene.cursor.location)
        o = ctx.active_object
        o.name = align_name
        o.show_name = True
        o.empty_display_size = 0.5
        o.color = (1.0, 0.6, 0.0, 1.0)
        _link_object_to_sub_collection(ctx.scene, o, *_COL_PATH_CAMERAS)
        self.report({"INFO"}, f"Added {align_name}  —  place at player anchor position")
        return {"FINISHED"}

class OG_OT_SpawnCamPivot(Operator):
    bl_idname = "og.spawn_cam_pivot"
    bl_options = {"REGISTER", "UNDO"}
    bl_label  = "Add Orbit Pivot"
    bl_description = (
        "Add a CAMERA_N_PIVOT empty for orbit mode.\n"
        "The camera orbits around this world position following the player angle."
    )
    def execute(self, ctx):
        sel = ctx.active_object
        if not sel or not sel.name.startswith("CAMERA_") or sel.type != "CAMERA":
            self.report({"ERROR"}, "Select a CAMERA_N camera first")
            return {"CANCELLED"}
        pivot_name = sel.name + "_PIVOT"
        if bpy.data.objects.get(pivot_name):        # (any scene: a clash would make ".001")
            self.report({"WARNING"}, f"{pivot_name} already exists")
            return {"CANCELLED"}
        _object_mode(ctx)
        bpy.ops.object.empty_add(type="SPHERE", location=ctx.scene.cursor.location)
        o = ctx.active_object
        o.name = pivot_name
        o.show_name = True
        o.empty_display_size = 0.5
        o.color = (1.0, 0.2, 0.8, 1.0)
        _link_object_to_sub_collection(ctx.scene, o, *_COL_PATH_CAMERAS)
        self.report({"INFO"}, f"Added {pivot_name}  —  place at orbit center point")
        return {"FINISHED"}

class OG_OT_SpawnCamLookAt(Operator):
    bl_idname = "og.spawn_cam_look_at"
    bl_options = {"REGISTER", "UNDO"}
    bl_label  = "Add Look-At Target"
    bl_description = (
        "Add an empty that the camera will always face.\n"
        "Bypasses quaternion export — just point the camera at a world position.\n"
        "Place the empty on the object / area you want the camera to look at."
    )
    def execute(self, ctx):
        sel = ctx.active_object
        if not sel or not sel.name.startswith("CAMERA_") or sel.type != "CAMERA":
            self.report({"ERROR"}, "Select a CAMERA_N camera first")
            return {"CANCELLED"}
        look_name = sel.name + "_LOOKAT"
        old = bpy.data.objects.get(look_name)
        if old is not None:
            # (a new one would get ".001" while the camera kept the old name: use the existing one)
            sel["og_cam_look_at"] = old.name
            self.report({"WARNING"}, f"{old.name} already exists: the camera looks at it")
            return {"FINISHED"}
        _object_mode(ctx)
        bpy.ops.object.empty_add(type="ARROWS", location=ctx.scene.cursor.location)
        o = ctx.active_object
        o.name = look_name
        look_name = o.name                  # (the name Blender really gave it)
        o.show_name = True
        o.empty_display_size = 0.4
        o.color = (1.0, 0.8, 0.0, 1.0)
        _link_object_to_sub_collection(ctx.scene, o, *_COL_PATH_CAMERAS)
        sel["og_cam_look_at"] = look_name
        self.report({"INFO"}, f"Added {look_name}  —  move it to where the camera should look")
        return {"FINISHED"}

class OG_OT_AddLauncherDest(Operator):
    """Add a DEST_ empty at the 3D cursor and link it to this launcher."""
    bl_idname  = "og.add_launcher_dest"
    bl_label   = "Add Launcher Destination"
    bl_options = {"REGISTER", "UNDO"}

    launcher_name: bpy.props.StringProperty()

    def execute(self, ctx):
        launcher = bpy.data.objects.get(self.launcher_name)
        if not launcher:
            return {"CANCELLED"}
        uid = self.launcher_name.split("_", 2)[-1] if "_" in self.launcher_name else "0"
        _object_mode(ctx)
        bpy.ops.object.empty_add(type="ARROWS", location=ctx.scene.cursor.location)
        dest = ctx.active_object
        dest.name = f"DEST_{uid}"
        dest.show_name = True
        dest.empty_display_size = 0.5
        dest.color = (1.0, 0.5, 0.0, 1.0)
        _link_object_to_sub_collection(ctx.scene, dest, *_COL_PATH_WAYPOINTS)
        launcher["og_launcher_dest"] = dest.name
        self.report({"INFO"}, f"Added {dest.name} and linked to {self.launcher_name}")
        return {"FINISHED"}

class OG_OT_AddWaterVolume(Operator):
    """Add a water volume: a water-vol actor empty plus a linked convex VOL_
mesh you can reshape. Uses the shared volume system, so any convex mesh works
(rotation and non-uniform shapes supported)."""
    bl_idname  = "og.add_water_volume"
    bl_label   = "Add Water Volume"
    bl_options = {"REGISTER", "UNDO"}

    # "water-anim": same volume, but floating / splashing actors can link it
    # (its edited code, subtypes/water-anim.gc, gives it a surface height).
    etype: bpy.props.StringProperty(default="water-vol", options={"HIDDEN"})

    def execute(self, ctx):
        scene = ctx.scene
        cur   = scene.cursor.location
        etype = self.etype or "water-vol"
        pre_sel = list(ctx.selected_objects)

        # 1) The water-vol actor empty (like any other actor).
        from ..collections import next_actor_name
        actor_name = next_actor_name(scene, etype)
        _object_mode(ctx)
        bpy.ops.object.empty_add(type="PLAIN_AXES", location=cur)
        actor = ctx.active_object
        actor.name = actor_name
        actor.name = actor_name
        actor.show_name          = True
        actor.empty_display_size = 0.8
        actor.color              = (0.1, 0.4, 1.0, 1.0)
        actor["og_water_surface"] = round(cur.z, 4)   # kept at its volume's top while Sync is on
        actor["og_water_wade"]    = 0.5
        actor["og_water_swim"]    = 1.0
        _vf = _db.variant_field(etype)   # water-anim look picked before spawning
        _sv = getattr(scene.og_props, "spawn_variant", "")
        if _vf and _sv and _sv != "NONE" and any(c.get("value") == _sv for c in _db.variant_choices(etype)):
            actor[_vf["key"]] = _sv
        _mp.try_attach_preview(ctx, etype, actor, defer=True)   # the look's mesh (none for "No look")
        _link_object_to_sub_collection(scene, actor, *_col_path_for_entity(etype))

        for msg in auto_connect(ctx, actor, etype, pre_sel):
            self.report({"INFO"}, msg)
        select_only(actor, ctx)
        self.report({"INFO"}, f"Added {actor_name} — add or link its volume in the Volume panel")
        return {"FINISHED"}

def make_volume(scene, mesh, target_name):
    """Turn a mesh into a trigger volume (VOL_ prefix, wire, invisible,
    no collision, Triggers collection) linked to target_name."""
    vn = len([o for o in _level_objects(scene) if o.type == "MESH" and o.name.startswith("VOL_")])
    if not mesh.name.startswith("VOL_"):
        mesh.name = f"VOL_{vn}"
    mesh["og_vol_id"] = mesh.get("og_vol_id", vn)
    mesh.show_name     = True
    mesh.display_type  = "WIRE"
    mesh.set_invisible = True
    mesh.set_collision = True
    mesh.ignore        = True
    if not _vol_has_link_to(mesh, target_name):
        _vol_links(mesh).add().target_name = target_name
    _rename_vol_for_links(mesh)
    _link_object_to_sub_collection(scene, mesh, *_COL_PATH_TRIGGERS)
    return mesh


class OG_OT_AddActorVolume(Operator):
    """Add a 4 m volume cube at this actor, linked to it (reshape it freely; it must stay convex)"""
    bl_idname  = "og.add_actor_volume"
    bl_label   = "Add Volume"
    bl_options = {"REGISTER", "UNDO"}

    actor_name: StringProperty()

    def execute(self, ctx):
        actor = bpy.data.objects.get(self.actor_name)
        if actor is None:
            return {"CANCELLED"}
        _object_mode(ctx)
        bpy.ops.mesh.primitive_cube_add(size=4.0, location=actor.matrix_world.translation)
        vol = make_volume(ctx.scene, ctx.active_object, actor.name)
        vol.color = (0.1, 0.4, 1.0, 0.4)
        select_only(actor, ctx)   # the new volume isn't left selected (spawn auto-connect)
        self.report({"INFO"}, f"Added {vol.name} linked to {actor.name}")
        return {"FINISHED"}


class OG_OT_MeshToVolume(Operator):
    """Turn this mesh into a volume linked to the actor (it must be convex)"""
    bl_idname  = "og.mesh_to_volume"
    bl_label   = "Use Mesh as Volume"
    bl_options = {"REGISTER", "UNDO"}

    actor_name: StringProperty()
    mesh_name:  StringProperty()

    def execute(self, ctx):
        actor = bpy.data.objects.get(self.actor_name)
        mesh = bpy.data.objects.get(self.mesh_name)
        if actor is None or mesh is None or mesh.type != "MESH":
            return {"CANCELLED"}
        vol = make_volume(ctx.scene, mesh, actor.name)
        self.report({"INFO"}, f"{vol.name} is now a volume linked to {actor.name}")
        return {"FINISHED"}


class OG_OT_SpawnPlatform(Operator):
    """Place a platform actor empty at the 3D cursor."""
    bl_idname     = "og.spawn_platform"
    bl_options = {"REGISTER", "UNDO"}
    bl_label      = "Add Platform"
    bl_description = "Place a platform actor at the 3D cursor"

    def execute(self, ctx):
        etype = ctx.scene.og_props.platform_type
        einfo = ENTITY_DEFS.get(etype, {})

        # numbered like OG_OT_SpawnEntity (collections.next_actor_name), 4 digits
        from ..collections import next_actor_name
        o_name = next_actor_name(ctx.scene, etype, width=4)

        _object_mode(ctx)
        bpy.ops.object.empty_add(type=einfo.get("shape", "SPHERE"),
                                 location=ctx.scene.cursor.location)
        o = ctx.active_object
        o.name               = o_name
        o.show_name          = True
        o.empty_display_size = _db.empty_size(etype) or 0.5
        o.color              = _db.actor_color(etype)
        if hasattr(o, "show_in_front"):
            o.show_in_front = True
        _link_object_to_sub_collection(ctx.scene, o, *_COL_PATH_SPAWNABLE_PLATFORMS)

        # ---- Set default custom props so UI fields render immediately ------
        if einfo.get("needs_sync"):
            from ..utils import sync_defaults
            for k, v in sync_defaults(etype).items():
                o[k] = int(v) if isinstance(v, bool) else v
        if einfo.get("needs_notice_dist"):
            o["og_notice_dist"] = -1.0

        self.report({"INFO"}, f"Added {o.name}")

        # ---- Model preview ------------------------------------------------
        if _mp.previews_on():
            attached = _mp.try_attach_preview(ctx, etype, o, defer=True)
            if not attached and ENTITY_DEFS.get(etype, {}).get("glb"):
                self.report({"WARNING"}, f"No GLB for {etype} — delete decompiler_out/jak1/ and re-run extractor")

        return {"FINISHED"}

class OG_OT_PickNavMesh(Operator):
    """Link the active mesh object as the navmesh for the selected enemy actor.
    Select the enemy, then shift-click the navmesh quad, then click this button."""
    bl_idname      = "og.pick_navmesh"
    bl_options = {"REGISTER", "UNDO"}
    bl_label       = "Pick NavMesh Mesh"
    bl_description = "Select enemy actor(s) + navmesh mesh (active), then click"

    actor_name: bpy.props.StringProperty()

    def execute(self, ctx):
        actor = bpy.data.objects.get(self.actor_name)
        if not actor:
            self.report({"ERROR"}, f"Actor not found: {self.actor_name}")
            return {"CANCELLED"}

        # Active object must be a mesh to use as navmesh
        active = ctx.active_object
        if not active or active.type != "MESH":
            self.report({"ERROR"}, "Make the navmesh quad the active object (shift-click it last)")
            return {"CANCELLED"}

        if active == actor:
            self.report({"ERROR"}, "Active object must be the navmesh mesh, not the enemy")
            return {"CANCELLED"}

        # Mark it as a navmesh object
        active["og_navmesh"] = True

        # Link actor to this mesh
        actor["og_navmesh_link"] = active.name
        self.report({"INFO"}, f"Linked {actor.name} → {active.name}")
        return {"FINISHED"}

class OG_OT_SpawnCustomType(bpy.types.Operator):
    """Spawn an ACTOR_ empty for a user-defined GOAL type.

    The type name must:
      • be lowercase letters, digits, and hyphens only
      • not already exist in the addon's built-in entity list
      • match the deftype name written in your GOAL code block exactly

    The empty is placed at the 3D cursor and named ACTOR_<typename>_<n>.
    Attach a GOAL code block via the GOAL Code sub-panel to define its behaviour.
    """
    bl_idname  = "og.spawn_custom_type"
    bl_label   = "Spawn Custom Type"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, ctx):
        name = (ctx.scene.og_props.custom_type_name or "").strip()
        return bool(name)

    def execute(self, ctx):
        etype = (ctx.scene.og_props.custom_type_name or "").strip().lower()

        if not etype:
            self.report({"ERROR"}, "Enter a type name first")
            return {"CANCELLED"}

        if not _VALID_ETYPE_RE.match(etype):
            self.report({"ERROR"},
                f"'{etype}' is not a valid type name. "
                "Use lowercase letters, digits, and hyphens only (e.g. 'spin-prop').")
            return {"CANCELLED"}

        if not _is_custom_type(etype):
            self.report({"ERROR"},
                f"'{etype}' is already a built-in entity type. "
                "Use the normal Spawn sub-panels to place it, or choose a different name.")
            return {"CANCELLED"}

        # yellow-green, in Props; the custom-actor parent gives it the path,
        # nav-mesh and volume panels
        o = make_actor(ctx, etype, ctx.scene.cursor.location, preview=False)
        select_only(o, ctx)

        self.report({"INFO"},
            f"Spawned '{o.name}' — open the GOAL Code panel to assign a code block, "
            f"then define 'deftype {etype}' in that block.")
        return {"FINISHED"}


class OG_OT_SpawnSelected(Operator):
    """Unified spawn dispatcher.

    Reads the highlighted item from the unified picker's UIList
    (scene.og_props.spawn_list_items[spawn_list_index]) and invokes the
    appropriate underlying operator. For entity items it first sets
    props.entity_type so og.spawn_entity reads the correct etype.

    Validation of pre-spawn fields runs here so the user gets a clear
    error message before any object is created."""
    bl_idname      = "og.spawn_selected"
    bl_label       = "Spawn"
    bl_description = "Spawn the selected object from the picker at the 3D cursor"
    bl_options     = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, ctx):
        from ..spawn_items import get_selected_spawn_item
        return get_selected_spawn_item(ctx.scene) is not None

    def execute(self, ctx):
        from ..spawn_items import get_selected_spawn_item
        props = ctx.scene.og_props
        item = get_selected_spawn_item(ctx.scene)
        if item is None:
            self.report({"ERROR"}, "No item selected in the picker")
            return {"CANCELLED"}

        err = self._validate(ctx, item)
        if err:
            self.report({"ERROR"}, err)
            return {"CANCELLED"}

        # For entity items, set entity_type so og.spawn_entity reads the
        # correct etype (it falls back to props.entity_type when no
        # source_prop kwarg is supplied).
        if item.etype is not None:
            try:
                props.entity_type = item.etype
            except Exception as e:
                self.report({"ERROR"}, f"Could not select entity type {item.etype}: {e}")
                return {"CANCELLED"}

        # Resolve the underlying operator.
        # item.operator is a string like "og.spawn_entity"; split into
        # (module, name) and dereference through bpy.ops.
        try:
            modname, opname = item.operator.split(".", 1)
            op_func = getattr(getattr(bpy.ops, modname), opname)
        except (ValueError, AttributeError) as e:
            self.report({"ERROR"}, f"Unknown spawn operator '{item.operator}': {e}")
            return {"CANCELLED"}

        kwargs = dict(item.op_kwargs)
        try:
            op_func('INVOKE_DEFAULT', **kwargs)
        except Exception as e:
            self.report({"ERROR"}, f"{item.label} spawn failed: {e}")
            return {"CANCELLED"}

        return {"FINISHED"}

    def _validate(self, ctx, item):
        """Return an error string if pre-spawn validation fails, else None.

        Validation rules:
          custom_name    — props.custom_type_name must be non-empty
          target_context — active object must be a SPAWN_/CHECKPOINT_ empty
                           (not a _CAM child)
        Other pre_spawn_fields (nav_info, crate_type, music_*, sfx_sound,
        ambient_radius) have sensible defaults and don't require validation.
        """
        props = ctx.scene.og_props
        fields = item.pre_spawn_fields

        if "custom_name" in fields:
            name = (getattr(props, "custom_type_name", "") or "").strip()
            if not name:
                return "Custom type name is required — enter it below the list"

        if "target_context" in fields:
            sel = ctx.active_object
            if sel is None or sel.type != "EMPTY":
                return "Select a checkpoint in the viewport first"
            if not sel.name.startswith("CHECKPOINT_"):
                return "Selected object must be a checkpoint"
            if sel.name.endswith("_CAM"):
                return "Selected object is already a camera anchor"

        return None


class OG_OT_ToggleSpawnCategory(Operator):
    """Toggle a spawn picker category tile with isolate-style semantics:
      Click          → solo this category (set this one, clear all others).
                       Clicking an already-soloed tile clears everything.
      Shift+Click    → toggle just this tile, preserving multi-select.

    Used by the 15 category tiles in the unified Spawn picker."""
    bl_idname      = "og.toggle_spawn_category"
    bl_label       = "Toggle Spawn Category"
    bl_description = (
        "Click: show only this category (hides others).\n"
        "Shift+Click: add/remove this category to the current selection.\n"
        "Click an active solo tile to clear the filter entirely."
    )
    bl_options     = {"INTERNAL", "UNDO"}

    prop_name: StringProperty()

    def invoke(self, ctx, event):
        from ..spawn_items import CATEGORY_TO_PROP
        props = ctx.scene.og_props
        all_props = list(CATEGORY_TO_PROP.values())

        if not self.prop_name or self.prop_name not in all_props:
            return {"CANCELLED"}

        if event.shift:
            # Multi-select: toggle just this one.
            setattr(props, self.prop_name, not getattr(props, self.prop_name))
        else:
            # Solo. If clicking an already-soloed tile, clear everything.
            currently_active = [p for p in all_props if getattr(props, p, False)]
            already_solo = (currently_active == [self.prop_name])

            for p in all_props:
                setattr(props, p, False)

            if not already_solo:
                setattr(props, self.prop_name, True)

        if ctx.area is not None:
            ctx.area.tag_redraw()
        return {"FINISHED"}

    def execute(self, ctx):
        # Fallback for non-UI invocation (e.g. scripting). Just toggle.
        if not self.prop_name:
            return {"CANCELLED"}
        props = ctx.scene.og_props
        setattr(props, self.prop_name, not getattr(props, self.prop_name, False))
        return {"FINISHED"}


class OG_OT_ToggleSpawnFavorite(Operator):
    """Toggle this item's favorite state in the unified spawn picker.
    Wired to the star icon at the start of each row in OG_UL_SpawnableItems."""
    bl_idname      = "og.toggle_spawn_favorite"
    bl_label       = "Toggle Favorite"
    bl_description = "Add or remove this item from your favorites (per-file)"
    bl_options     = {"INTERNAL", "UNDO"}

    spawn_id: StringProperty()

    def execute(self, ctx):
        from ..spawn_items import toggle_favorite
        if not self.spawn_id:
            return {"CANCELLED"}
        toggle_favorite(ctx.scene, self.spawn_id)
        # Tag the area for redraw so the star icon updates immediately
        if ctx.area is not None:
            ctx.area.tag_redraw()
        return {"FINISHED"}


class OG_OT_SpawnListPick(Operator):
    """A Spawn Objects row's name (drawn as a flat button): clicking selects the row like the list does, hovering
    shows the item's info (its etype, the code / art group files it loads, its variants) instead of the list's
    index tooltip"""
    bl_idname      = "og.spawn_list_pick"
    bl_label       = "Spawn List Item"
    bl_description = "Select this item"
    bl_options     = {"INTERNAL"}

    spawn_id: StringProperty(options={"SKIP_SAVE"})
    index:    IntProperty(default=-1, options={"SKIP_SAVE"})

    @classmethod
    def description(cls, ctx, properties):
        from ..spawn_items import spawn_item_tooltip
        return spawn_item_tooltip(properties.spawn_id) or cls.bl_description

    def execute(self, ctx):
        props = ctx.scene.og_props
        rows = props.spawn_list_items
        i = self.index
        if not (0 <= i < len(rows)) or rows[i].spawn_id != self.spawn_id:
            # the list changed since the draw: find the row by its id
            i = next((n for n, r in enumerate(rows) if r.spawn_id == self.spawn_id), -1)
        if i < 0:
            return {"CANCELLED"}
        props.spawn_list_index = i
        if ctx.area is not None:
            ctx.area.tag_redraw()
        return {"FINISHED"}


# ─── Classes to register ───────────────────────────────────────────────────
class OG_OT_RefreshPreviewModel(Operator):
    """Rebuild this actor's preview mesh from its current variant, offset and
override mesh."""
    bl_idname  = "og.refresh_preview_model"
    bl_label   = "Refresh Model"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        o = ctx.active_object
        if o is None:
            return {"CANCELLED"}
        actor = o
        if not actor.name.startswith("ACTOR_") and o.parent and o.parent.name.startswith("ACTOR_"):
            actor = o.parent
        if not actor.name.startswith("ACTOR_"):
            self.report({"WARNING"}, "Select an actor (or its preview mesh)")
            return {"CANCELLED"}
        etype = actor.name.split("_", 2)[1]
        # Reset any manual offset override so the preview snaps to the current
        # variant's default offset (e.g. switching bridge variants re-centres).
        if "_og_preview_offset_ovr" in actor:
            del actor["_og_preview_offset_ovr"]
        _mp.remove_preview(actor)
        ok = _mp.attach_preview(ctx, etype, actor)
        self.report({"INFO"}, "Preview refreshed" if ok else "No preview model for this actor")
        return {"FINISHED"}


CLASSES = (
    OG_OT_ToggleContinueFlag,
    
    OG_OT_SpawnCheckpoint,
    OG_OT_SpawnLoadBoundary,
    OG_OT_SpawnCamAnchor,
    OG_OT_SpawnEntity,
    OG_OT_DuplicateEntity,
    OG_OT_ClearPreviews,
    OG_OT_PickSound,
    OG_OT_AddSoundEmitter,
    OG_OT_AddActorSearch,
    OG_OT_AddMusicZone,
    OG_OT_SpawnCamera,
    OG_OT_SpawnVolume,
    OG_OT_SpawnVolumeAutoLink,
    OG_OT_SpawnAggroTrigger,
    OG_OT_SpawnCamAlign,
    OG_OT_SpawnCamPivot,
    OG_OT_SpawnCamLookAt,
    OG_OT_AddLauncherDest,
    OG_OT_AddWaterVolume,
    OG_OT_AddActorVolume,
    OG_OT_MeshToVolume,
    OG_OT_RefreshPreviewModel,
    OG_OT_SpawnPlatform,
    OG_OT_PickNavMesh,
    OG_OT_SpawnCustomType,
    OG_OT_SpawnSelected,
    OG_OT_ToggleSpawnCategory,
    OG_OT_ToggleSpawnFavorite,
    OG_OT_SpawnListPick,
)
