"""Object Controls tools: Set to floor, Distribute along curve, Convert
entities, Export selected definitions."""
from __future__ import annotations

from .collections import is_waypoint
from .export.paths import log
import bpy
from bpy.props import FloatProperty, BoolProperty, EnumProperty, PointerProperty, StringProperty, IntProperty
from mathutils import Vector, Matrix
from . import vc_effects as _vc_effects
from . import uv_tools as _uv_tools
from . import path_curves as _path_curves
from . import actor_rename as _actor_rename
from . import lump_tools as _lump_tools

_SKIP_PREFIXES = ("VOL_", "LOADBND_")       # not ground


class OGFloorSettings(bpy.types.PropertyGroup):
    offset: FloatProperty(name="Distance", default=0.0, unit="LENGTH",
                          description="Height above the ground (e.g. floating orbs)")
    align: BoolProperty(name="Align to floor", default=False,
                        description="Tilt the object so its up axis follows the ground's slope")
    point: EnumProperty(name="Mesh point", default="BOTTOM",
                        items=[("BOTTOM", "Lowest vertex", "Meshes: their lowest point touches the ground"),
                               ("ORIGIN", "Origin", "Meshes: their origin touches the ground (like empties)")],
                        description="Which point of a mesh is put on the ground")
    above: FloatProperty(name="Search from above", default=1.0, min=0.0, unit="LENGTH",
                         description="The ray starts this far above the object, so one slightly under the ground still finds it")


def _bottom_drop(o, point):
    """Distance from the origin down to the point that goes on the ground."""
    if o.type != "MESH" or point == "ORIGIN" or not o.data.vertices:
        return 0.0
    mw = o.matrix_world
    return o.matrix_world.translation.z - min((mw @ v.co).z for v in o.data.vertices)


def _ignored(scene):
    def ignore(hit):
        return bool(hit.name.startswith(_SKIP_PREFIXES) or hit.name.startswith("NAVMESH_") or hit.get("og_navmesh")
                    or hit.get("og_preview_mesh") or hit.get("og_waypoint_preview_mesh"))
    return ignore


def find_floor(scene, depsgraph, start, skip, max_hits=32):
    """(location, normal) of the first ground below `start`, skipping objects
    in `skip` and helpers (volumes, previews ...). None if nothing below."""
    ignore = _ignored(scene)
    origin = Vector(start)
    for _ in range(max_hits):
        ok, loc, normal, _i, hit, _m = scene.ray_cast(depsgraph, origin, Vector((0, 0, -1)))
        if not ok:
            return None
        if hit in skip or (hit.parent is not None and hit.parent in skip) or ignore(hit):
            origin = loc - Vector((0, 0, 1e-4))
            continue
        return loc, normal
    return None


class OG_OT_SetToFloor(bpy.types.Operator):
    """Put the selected objects on the ground below them (Object Controls > Set to Floor settings)"""
    bl_idname = "og.set_to_floor"
    bl_label = "Set to Floor"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, ctx):
        return bool(ctx.selected_objects) and ctx.mode == "OBJECT"

    def execute(self, ctx):
        s = ctx.scene.og_floor
        dg = ctx.evaluated_depsgraph_get()
        objs = [o for o in ctx.selected_objects
                if not (o.get("og_preview_mesh") or o.get("og_waypoint_preview_mesh"))]
        objs = [o for o in objs if o.parent not in objs]          # children move with their parent
        skip = set(ctx.selected_objects)
        moved, missed = 0, []
        for o in objs:
            drop = _bottom_drop(o, s.point)
            pos = o.matrix_world.translation.copy()
            start = Vector((pos.x, pos.y, pos.z - drop + s.above))
            hit = find_floor(ctx.scene, dg, start, skip)
            if hit is None:
                missed.append(o.name)
                continue
            loc, normal = hit
            mw = o.matrix_world.copy()
            if s.align:
                q = Vector((0, 0, 1)).rotation_difference(normal)
                # keep the current turn around Z, tilt to the slope
                yaw = Matrix.Rotation(mw.to_euler().z, 4, "Z")
                rot = q.to_matrix().to_4x4() @ yaw
                scale = Matrix.Diagonal(mw.to_scale().to_4d())
                mw = rot @ scale
            new = loc + (normal if s.align else Vector((0, 0, 1))) * (s.offset + drop)
            mw.translation = new
            o.matrix_world = mw
            moved += 1
        if missed:
            self.report({"WARNING"}, f"No ground below {len(missed)} object(s): {', '.join(missed[:5])}")
        else:
            self.report({"INFO"}, f"{moved} object(s) set to the floor")
        return {"FINISHED"}


# ── Distribute along curve ───────────────────────────────────────────────────

def _is_curve(self, ob):
    return ob.type == "CURVE"


AXES = [("NONE", "No Align", "Keep the objects' rotation"),
        ("X", "X", "The object's X axis follows the curve"), ("Y", "Y", "The object's Y axis follows the curve"),
        ("Z", "Z", "The object's Z axis follows the curve"), ("-X", "-X", "The object's -X axis follows the curve"),
        ("-Y", "-Y", "The object's -Y axis follows the curve"), ("-Z", "-Z", "The object's -Z axis follows the curve")]


class OGDistributeSettings(bpy.types.PropertyGroup):
    curve: PointerProperty(name="Curve", type=bpy.types.Object, poll=_is_curve,
                           description="The curve to put the objects on (set when a curve becomes the active object)")
    method: EnumProperty(name="Method", default="DISTANCE", items=[
        ("DISTANCE", "Distance", "The same distance along the curve between the objects, first to last end"),
        ("POINTS", "Per segment", "Along the curve, each segment between two curve points gets the same share of "
                                  "the objects whatever its length: points close together pack the objects closer"),
        ("SPACING", "Fixed spacing", "One object every N meters from the curve's start (stops at its end)")])
    spacing: FloatProperty(name="Spacing", default=2.0, min=0.01, unit="LENGTH",
                           description="Distance between two objects along the curve")
    align: EnumProperty(name="Align", items=AXES, default="NONE",
                        description="Turn the objects so this axis follows the curve (up stays up)")


def _polyline(points, cyclic):
    """(points, cumulative lengths) of a polyline (closed: back to the start)."""
    pts = list(points) + ([points[0]] if cyclic and len(points) > 1 else [])
    acc = [0.0]
    for a, b in zip(pts, pts[1:]):
        acc.append(acc[-1] + (b - a).length)
    return pts, acc


def _at_length(pts, acc, s):
    """(position, tangent) at arc length s of a polyline."""
    s = max(0.0, min(s, acc[-1]))
    for i in range(1, len(pts)):
        if acc[i] >= s or i == len(pts) - 1:
            seg = acc[i] - acc[i - 1]
            t = (s - acc[i - 1]) / seg if seg > 0 else 0.0
            d = pts[i] - pts[i - 1]
            return pts[i - 1] + d * t, (d.normalized() if d.length else Vector((1, 0, 0)))
    return pts[0], Vector((1, 0, 0))


def curve_samples(curve, depsgraph):
    """(smooth points, control points, cyclic) of a curve's first spline, world space."""
    mw = curve.matrix_world
    sp = curve.data.splines[0]
    if sp.type == "BEZIER":
        ctrl = [mw @ p.co for p in sp.bezier_points]
    else:
        ctrl = [mw @ Vector(p.co[:3]) for p in sp.points]
    ev = curve.evaluated_get(depsgraph)
    me = ev.to_mesh()
    smooth = [mw @ v.co for v in me.vertices] if me is not None else []
    ev.to_mesh_clear()
    return smooth or ctrl, ctrl, bool(sp.use_cyclic_u)


def distribute_positions(curve, depsgraph, n, method, spacing=2.0):
    """[(position, tangent)] for n objects; fewer with Fixed spacing past the end."""
    smooth, ctrl, cyclic = curve_samples(curve, depsgraph)
    if method == "POINTS":
        # Blender samples every segment between two curve points with the same
        # number of steps (resolution), so equal steps through the samples give
        # each segment the same share, along the curve's shape.
        pts = list(smooth) + ([smooth[0]] if cyclic and len(smooth) > 1 else [])
        segs = len(pts) - 1
        if segs < 1:
            return [(pts[0], Vector((1, 0, 0)))] * n if pts else []
        out = []
        for i in range(n):
            u = (i * segs / n) if cyclic else (i * segs / (n - 1) if n > 1 else 0.0)
            k = min(int(u), segs - 1)
            t = u - k
            d = pts[k + 1] - pts[k]
            out.append((pts[k] + d * t, d.normalized() if d.length else Vector((1, 0, 0))))
        return out
    pts, acc = _polyline(smooth, cyclic)
    total = acc[-1]
    if method == "SPACING":
        return [_at_length(pts, acc, i * spacing) for i in range(n) if i * spacing <= total + 1e-6]
    step = total / n if cyclic else (total / (n - 1) if n > 1 else 0.0)
    return [_at_length(pts, acc, i * step) for i in range(n)]


def _natural(name):
    import re
    return [(0, int(t), "") if t.isdigit() else (1, 0, t) for t in re.split(r"(\d+)", name)]


class OG_OT_DistributeAlongCurve(bpy.types.Operator):
    """Put the selected objects along the curve (Object Controls > Distribute Along Curve settings),
in name order"""
    bl_idname = "og.distribute_along_curve"
    bl_label = "Distribute Along Curve"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, ctx):
        return ctx.mode == "OBJECT" and ctx.scene.og_distribute.curve is not None

    def execute(self, ctx):
        s = ctx.scene.og_distribute
        curve = s.curve
        if curve is None or not curve.data.splines:
            self.report({"ERROR"}, "Pick a curve with points")
            return {"CANCELLED"}
        objs = distribute_targets(ctx, curve)
        if not objs:
            self.report({"WARNING"}, "Select the objects to distribute")
            return {"CANCELLED"}
        objs.sort(key=lambda o: _natural(o.name))
        dg = ctx.evaluated_depsgraph_get()
        placed = distribute_positions(curve, dg, len(objs), s.method, s.spacing)
        for o, (pos, tan) in zip(objs, placed):
            mw = o.matrix_world.copy()
            if s.align != "NONE":
                axis = s.align
                up = "Y" if axis.endswith("Z") else "Z"
                q = tan.to_track_quat(axis, up)
                mw = q.to_matrix().to_4x4() @ Matrix.Diagonal(mw.to_scale().to_4d())
            mw.translation = pos
            o.matrix_world = mw
        left = len(objs) - len(placed)
        if left:
            self.report({"WARNING"}, f"{left} object(s) didn't fit on the curve with this spacing")
        else:
            self.report({"INFO"}, f"{len(placed)} object(s) distributed")
        return {"FINISHED"}


def distribute_targets(ctx, curve=None):
    """The selected objects to distribute: not the curve, not previews,
    not children of other selected objects."""
    sel = [o for o in ctx.selected_objects if o is not curve and o.type != "CURVE"
           and not (o.get("og_preview_mesh") or o.get("og_waypoint_preview_mesh"))]
    return _top_level(sel)


def _top_level(sel):
    """sel without the objects whose parent is in sel too (a set of pointers: panel draws with thousands
    selected)."""
    ids = {o.as_pointer() for o in sel}
    return [o for o in sel if o.parent is None or o.parent.as_pointer() not in ids]


def _on_active_change():
    """A curve becoming the active object fills Distribute's curve."""
    ctx = bpy.context
    ob = getattr(ctx, "active_object", None)
    sc = getattr(ctx, "scene", None)
    if ob is not None and ob.type == "CURVE" and sc is not None and hasattr(sc, "og_distribute") \
            and sc.og_distribute.curve is not ob:
        sc.og_distribute.curve = ob


_MSGBUS_OWNER = object()


def subscribe():
    bpy.msgbus.clear_by_owner(_MSGBUS_OWNER)
    bpy.msgbus.subscribe_rna(key=(bpy.types.LayerObjects, "active"), owner=_MSGBUS_OWNER, args=(),
                             notify=_on_active_change)


@bpy.app.handlers.persistent
def _resubscribe(*_a):
    subscribe()


class OG_OT_EditDistributeCurve(bpy.types.Operator):
    """Edit this curve: make it the active object (the selection stays) and switch to Edit Mode"""
    bl_idname = "og.edit_distribute_curve"
    bl_label = "Edit Curve"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, ctx):
        return ctx.scene.og_distribute.curve is not None

    def execute(self, ctx):
        c = ctx.scene.og_distribute.curve
        if ctx.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        if c.name not in ctx.view_layer.objects:
            self.report({"ERROR"}, f"{c.name} isn't in this view layer")
            return {"CANCELLED"}
        c.hide_set(False)
        c.select_set(True)
        ctx.view_layer.objects.active = c
        bpy.ops.object.mode_set(mode="EDIT")
        return {"FINISHED"}


# ── Convert entities ─────────────────────────────────────────────────────────

_SPECIAL = ("CHECKPOINT_", "AMBIENT_", "CAMERA_", "VOL_", "LOADBND_", "NAVMESH_")
_HELPER_ENDS = ("_CAM", "_ALIGN", "_PIVOT", "_LOOKAT")


def _convertible(o, mode):
    """Is this selected object converted in this mode?"""
    if o.get("og_preview_mesh") or o.get("og_waypoint_preview_mesh"):
        return False
    n = o.name
    if is_waypoint(n) or n.startswith(_SPECIAL) or n.endswith(_HELPER_ENDS):
        return False
    if n.startswith("ACTOR_") and o.type == "EMPTY":
        return True
    if mode == "ACTORS":
        return False
    if o.type == "EMPTY":
        return True
    return mode == "ALL"


def convert_targets(ctx, mode):
    sel = [o for o in ctx.selected_objects if _convertible(o, mode)]
    return _top_level(sel)


def _plain(v):
    """A custom property value, detached from its owner (to copy it)."""
    if hasattr(v, "to_dict"):
        return v.to_dict()
    if hasattr(v, "to_list"):
        return v.to_list()
    if isinstance(v, list):
        return [_plain(x) for x in v]
    return v


def _copy_struct(a, b):
    """Every editable property of a (PropertyGroup) into b, collections and
    nested groups included."""
    for p in a.bl_rna.properties:
        k = p.identifier
        if k == "rna_type":
            continue
        try:
            if p.type == "COLLECTION":
                dst = getattr(b, k)
                dst.clear()
                for it in getattr(a, k):
                    _copy_struct(it, dst.add())
            elif p.type == "POINTER" and isinstance(getattr(a, k), bpy.types.PropertyGroup):
                _copy_struct(getattr(a, k), getattr(b, k))
            elif not p.is_readonly:
                setattr(b, k, getattr(a, k))
        except (AttributeError, TypeError, ValueError) as e:
            log(f"convert: {k} not copied: {e}")


def _same(a, b):
    """a == b for plain property values (anything not comparable: False, so it's set)."""
    try:
        return bool(a == b) if isinstance(a, (str, int, float, bool)) or a is None or isinstance(a, bpy.types.ID) \
            else False
    except Exception:
        return False


def _og_object_props():
    """The add-on's og_* properties registered on Object (not the og_preview ones)."""
    return [p for p in bpy.types.Object.bl_rna.properties
            if p.identifier.startswith("og_") and not p.identifier.startswith("og_preview")]


def _copy_rna_props(src, new, props=None):
    """The addon's og_* properties registered on Object, src -> new (props: _og_object_props(), worked out once
    by a caller converting many objects). Returns their names."""
    done = set()
    for p in (_og_object_props() if props is None else props):
        k = p.identifier
        done.add(k)
        try:
            if p.type == "COLLECTION":
                dst, items = getattr(new, k), getattr(src, k)
                if not len(items) and not len(dst):
                    continue                   # (most of them: nothing to copy)
                dst.clear()
                for it in items:
                    _copy_struct(it, dst.add())
            elif p.type == "POINTER" and isinstance(getattr(src, k), bpy.types.PropertyGroup):
                _copy_struct(getattr(src, k), getattr(new, k))
            elif not p.is_readonly:
                v = getattr(src, k)
                if _same(getattr(new, k), v):
                    continue                   # (no update callback run for a value it already has)
                setattr(new, k, v)
        except (AttributeError, TypeError, ValueError) as e:
            log(f"convert: {k} not copied: {e}")
    return done


def _repoint(mapping):
    """Links / name references to each old name ({old: new}) point at the new one (volume links, actor
    links, string properties holding the name, custom lump rows; helpers, waypoints, path curves and movie
    positions take the new name: actor_rename). One pass over the file for all of them."""
    from .actor_rename import apply_renames
    apply_renames(mapping)


CONVERT_MODES = [("ACTORS", "Actors only", "Convert the selected actors"),
                 ("ACTORS_EMPTIES", "Actors and empties", "Also turn plain empties into actors"),
                 ("ALL", "All objects", "Also replace meshes, curves ... with actors: those objects are DELETED")]
_MODE_WORD = {"ACTORS": "Actor(s)", "ACTORS_EMPTIES": "Actor(s) & Empties", "ALL": "Object(s)"}


class OGConvertSettings(bpy.types.PropertyGroup):
    mode: EnumProperty(name="Convert", items=CONVERT_MODES, default="ACTORS")
    target: StringProperty(name="Target actor", default="", description="The actor type to convert to")


_TARGET_ITEMS: list = []   # search-popup items must stay referenced


class OG_OT_PickConvertTarget(bpy.types.Operator):
    """Pick the actor type to convert to (search)"""
    bl_idname = "og.pick_convert_target"
    bl_label = "Target Actor"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}
    bl_property = "etype"

    def _items(self, context):
        if not _TARGET_ITEMS:
            from .spawn_items import get_spawn_index
            items = sorted({(it.etype, f"{it.label}  ({it.etype})", it.category)
                            for it in get_spawn_index().values() if it.etype}, key=lambda t: t[1].lower())
            _TARGET_ITEMS[:] = [(a, b, c, i) for i, (a, b, c) in enumerate(items)]
        return _TARGET_ITEMS

    etype: EnumProperty(name="Actor", items=_items)

    def invoke(self, context, event):
        context.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        context.scene.og_convert.target = self.etype
        return {"FINISHED"}


def target_label(etype):
    from .data import ENTITY_DEFS
    return ENTITY_DEFS.get(etype, {}).get("label", etype) if etype else ""


class OG_OT_ConvertEntities(bpy.types.Operator):
    """Turn the selection into actors of the target type: new names as if spawned, the properties that
still apply are kept, previews updated. "All objects" deletes the converted meshes / curves"""
    bl_idname = "og.convert_entities"
    bl_label = "Convert Entities"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, ctx):
        s = ctx.scene.og_convert
        return ctx.mode == "OBJECT" and bool(s.target)

    def invoke(self, ctx, event):
        s = ctx.scene.og_convert
        n = sum(1 for o in convert_targets(ctx, s.mode) if o.type != "EMPTY") if s.mode == "ALL" else 0
        if n:                                  # (meshes / curves are deleted: ask first)
            return ctx.window_manager.invoke_confirm(self, event, title="Convert Entities",
                                                     message=f"{n} mesh / curve object(s) are replaced and DELETED",
                                                     confirm_text="Convert", icon="WARNING")
        return self.execute(ctx)

    def execute(self, ctx):
        from .data import ENTITY_DEFS
        s = ctx.scene.og_convert
        etype = s.target
        if etype not in ENTITY_DEFS:
            self.report({"ERROR"}, f"Unknown actor type '{etype}'")
            return {"CANCELLED"}
        objs = convert_targets(ctx, s.mode)
        if not objs:
            self.report({"WARNING"}, "Nothing to convert in the selection")
            return {"CANCELLED"}
        new_objs = convert_objects(ctx, objs, etype)
        self.report({"INFO"}, f"Converted {len(new_objs)} to {target_label(etype)}")
        return {"FINISHED"}


def convert_objects(ctx, objs, etype):
    """objs replaced by new actors of etype (named as if spawned, the Spawn panel's variant): same position,
    rotation and scale, the properties that still apply copied, references repointed. The expensive steps run
    once for the whole list: the actors are made directly (no Add Entity operator call per object: no undo /
    selection / auto-connect work each time), the links follow in one pass over the file, the sources go in one
    batch delete (each single delete scans the whole file). Returns the new actors (selected, the last active)."""
    from .model_preview import _is_any_preview
    from .operators.spawn import make_actor
    from .spawn_items import get_selected_spawn_item
    props = ctx.scene.og_props
    # the Spawn panel's variant when its highlighted item is the target type (its list is that item's variants:
    # another type's variant id would be wrong here)
    variant = variant_sub = None
    item = get_selected_spawn_item(ctx.scene)
    if item is not None and (getattr(item, "etype", None) or getattr(item, "variant_etype", None)) == etype:
        sv = getattr(props, "spawn_variant", "")
        ss = getattr(props, "spawn_variant_sub", "")
        variant = sv if sv and sv != "NONE" else None
        variant_sub = ss if ss and ss != "NONE" else None
    og_props = _og_object_props()
    skip_keys = {"_RNA_UI", _actor_rename.STAMP, "_og_no_preview"}
    if variant:                                # (the Spawn panel's pick wins over a variant key the source has)
        from . import db as _db
        from .data import spawn_sub_field
        vf = _db.variant_field(etype)
        if vf and vf.get("key"):
            skip_keys.add(vf["key"])
            sf = spawn_sub_field(etype, variant) if variant_sub else None
            if sf and sf.get("key"):
                skip_keys.add(sf["key"])
    from . import model_preview as _mp
    previews = _mp.previews_on()
    # the new actor stays in its source's level (Kuitar): collection -> level once for the whole list; a source
    # in two levels: the active one first (like level_switch.level_of); in no level: the active level, as before
    from .collections import _all_level_collections, _active_level_col
    act = _active_level_col(ctx.scene)
    col_level = {}
    for lv in (_all_level_collections(ctx.scene) if act is not None else ()):
        col_level[lv] = lv
        for c in lv.children_recursive:
            col_level[c] = lv
    mapping, new_objs = {}, []
    for src in objs:
        old = src.name
        loc, rot, scale = src.matrix_world.decompose()
        levels = {col_level[c] for c in src.users_collection if c in col_level}
        level = None if (not levels or act in levels) else min(levels, key=lambda lv: lv.name)
        # no preview yet: it's built below from the copied properties (variant, preview offset ...)
        new = make_actor(ctx, etype, loc, variant=variant, variant_sub=variant_sub, preview=False,
                         level=level)              # (None: the active level, as Add Entity)
        mode = new.rotation_mode if new.rotation_mode in ("XYZ", "XZY", "YXZ", "YZX", "ZXY", "ZYX") else "XYZ"
        new.rotation_euler = rot.to_euler(mode)
        new.scale = scale                      # (kept like the position and rotation)
        # the addon's registered properties (links, paths, nav-mesh, path
        # mode, lump rows ...) copied as properties; the plain custom ones below
        rna = _copy_rna_props(src, new, og_props)
        for k in src.keys():
            if k in skip_keys or k.startswith(("og_preview", "_og_preview")) or k in rna:
                continue
            try:
                new[k] = _plain(src[k])
            except (TypeError, ValueError) as e:
                log(f"convert: {old}.{k} not copied: {e}")
        if previews:
            try:
                _mp.try_attach_preview(ctx, etype, new, defer=True)
            except Exception as e:             # (never fails the convert)
                log(f"convert: {new.name} preview: {e}")
        mapping[old] = new.name
        new_objs.append(new)
    # the sources go (their previews with them; other children stay where they are), then the links follow
    gone = []
    for src in objs:
        for c in list(src.children):
            if _is_any_preview(c):
                gone.append(c)
                continue
            mw = c.matrix_world.copy()
            c.parent = src.parent
            c.matrix_world = mw
        gone.append(src)
    bpy.data.batch_remove(gone)
    _repoint(mapping)
    from . import race_rings
    race_rings.invalidate_candidates()         # (new race-ring / place-on-path actors: found by the handlers)
    for o in list(ctx.selected_objects):
        o.select_set(False)
    for o in new_objs:
        o.select_set(True)
    if new_objs:
        ctx.view_layer.objects.active = new_objs[-1]
    return new_objs


class OGExportDefsSettings(bpy.types.PropertyGroup):
    path: StringProperty(name="Write to", subtype="FILE_PATH", default="",
                         description="A text file (rewritten each export) or a folder (a new file each export). "
                                     "Empty: clipboard only")
    comments: BoolProperty(name="Add comments", default=True,
                           description="The ;; lines saying what each part is and where it goes")
    format: EnumProperty(
        name="Format", default="BRACKET",
        items=[("CATEGORY", "Bracket & category", 'Each .jsonc list with its key: "actors": [ ... ]'),
               ("BRACKET", "Bracket", "Each .jsonc list in brackets: [ ... ]"),
               ("NONE", "No brackets", "Only the entries, to paste between other entries of a list")])
    trailing_comma: BoolProperty(name="End with a comma", default=True,
                                 description="No brackets: a comma after the last entry, to paste between other "
                                             "entries (off when pasting as a list's last entry)")
    indent: IntProperty(name="Indentation offset", default=1, min=0, max=8,
                        description="Extra indentation of the .jsonc parts, in levels of 2 spaces "
                                    "(1: entries line up inside a level file's \"actors\" / \"cameras\")")


def export_target(path, now=None):
    """The file to write: the path itself, or a new dated file in a folder."""
    import os
    import time
    p = bpy.path.abspath(path.strip())
    if not p:
        return None
    if os.path.isdir(p) or p.endswith(("/", "\\")):
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
        base = os.path.join(p, f"og-definitions-{stamp}")
        f, n = base + ".txt", 1
        while os.path.exists(f):
            f, n = f"{base}-{n}.txt", n + 1
        return f
    return p


class OG_OT_ExportSelectedDefs(bpy.types.Operator):
    """Export the selected actors, cameras, checkpoints and load boundaries as the level files write
them (with the art groups / code the actors need): to the clipboard and the file / folder set below"""
    bl_idname = "og.export_selected_defs"
    bl_label = "Export Selected Definitions"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, ctx):
        return bool(ctx.selected_objects)

    def execute(self, ctx):
        import os
        from .export.selected_defs import build
        _actor_rename.check(push=False)      # (a rename not followed yet: links written with the new names)
        s = ctx.scene.og_export_defs
        text, counts = build(ctx.scene, ctx.evaluated_depsgraph_get(), list(ctx.selected_objects),
                             {"comments": s.comments, "format": s.format, "trailing_comma": s.trailing_comma,
                              "indent": s.indent})
        if not counts:
            self.report({"WARNING"}, "Nothing to export: select actors, cameras, checkpoints or load boundaries")
            return {"CANCELLED"}
        ctx.window_manager.clipboard = text
        what = ", ".join(f"{n} {k}" for k, n in counts.items())
        f = export_target(ctx.scene.og_export_defs.path)
        if f:
            try:
                os.makedirs(os.path.dirname(f) or ".", exist_ok=True)
                with open(f, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(text)
            except OSError as e:
                self.report({"ERROR"}, f"Couldn't write {f}: {e}")
                return {"CANCELLED"}
            self.report({"INFO"}, f"Exported {what} to {f} (and the clipboard)")
        else:
            self.report({"INFO"}, f"Copied {what} to the clipboard")
        return {"FINISHED"}


class OGCopyLightSettings(bpy.types.PropertyGroup):
    mode: EnumProperty(name="Copy", default="ANY",
                       items=[("ANY", "Any geometry to selected",
                               "The selected meshes get the light of the level's other meshes"),
                              ("ACTIVE", "Selected to active",
                               "The active mesh gets the light of the other selected meshes")])
    search: EnumProperty(name="Search", default="VERTICAL",
                         items=[("VERTICAL", "Down / up, then closest",
                                 "Straight down and up (the nearer hit), else the closest point"),
                                ("CLOSEST", "Closest point", "The closest point of the source geometry")])
    distance: FloatProperty(name="Max distance", default=5.0, min=0.0, unit="LENGTH",
                            description="Vertices with no source geometry this close keep their colour")
    alpha_layer: StringProperty(name="Alpha from", default="ALPHA",
                                description="Colour layer whose alpha goes into BakedLight and every time of day layer")
    delete_layer: StringProperty(name="Layer", default="",
                                 description="Name of the colour layer to delete from the selected meshes")


def copy_light_targets(ctx):
    """(targets, sources) for Copy Lighting's mode."""
    s = ctx.scene.og_copy_light
    sel = [o for o in ctx.selected_objects if o.type == "MESH" and not o.get("og_preview_mesh")]
    if s.mode == "ACTIVE":
        act = ctx.view_layer.objects.active
        if act is None or act.type != "MESH":
            return [], []
        return [act], [o for o in sel if o != act]
    from .collections import _active_level_col
    from .export.glb import exported_meshes
    lv = _active_level_col(ctx.scene)
    pool = exported_meshes(lv) if lv is not None else [o for o in ctx.scene.objects if o.type == "MESH"]
    return sel, [o for o in pool if o not in sel]


class OG_OT_CopyLighting(bpy.types.Operator):
    """Copy the baked light (BakedLight and the time of day layers) from the nearby geometry onto the vertices
(Object Controls > Copy Vertex Lighting settings)"""
    bl_idname = "og.copy_lighting"
    bl_label = "Copy Vertex Lighting"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, ctx):
        return ctx.mode == "OBJECT" and bool(ctx.selected_objects)

    def execute(self, ctx):
        from . import bake
        s = ctx.scene.og_copy_light
        targets, sources = copy_light_targets(ctx)
        if not targets or not sources:
            self.report({"WARNING"}, "Nothing to copy from" if targets else "No target mesh")
            return {"CANCELLED"}
        r = bake.copy_lighting(targets, sources, s.search, s.distance)
        if not r["layers"]:
            self.report({"WARNING"}, "No baked light layer on the source meshes in range")
            return {"CANCELLED"}
        msg = f"Copied {', '.join(r['layers'])} to {len(targets)} mesh(es): "
        msg += (f"{r['vertical']} vertices down / up, " if s.search == "VERTICAL" else "")
        msg += f"{r['closest']} closest" + (f", {r['missed']} too far (kept)" if r["missed"] else "")
        self.report({"WARNING"} if r["missed"] else {"INFO"}, msg)
        return {"FINISHED"}


def float_color_layers(objs):
    """[(mesh, layer name)] of the float ("Color") colour layers of the meshes."""
    seen, out = set(), []
    for o in objs:
        if o.type != "MESH" or o.data.name in seen:
            continue
        seen.add(o.data.name)
        out += [(o.data, a.name) for a in o.data.color_attributes if a.data_type == "FLOAT_COLOR"]
    return out


def to_byte_color(mesh, name):
    """A float colour layer as a Byte Color one (same name, domain, values;
    a quarter of the size). The active / render layer stays the same."""
    import numpy as np
    cas = mesh.color_attributes
    a = cas[name]
    dom = a.domain
    vals = np.empty(len(a.data) * 4, np.float32)
    a.data.foreach_get("color", vals)                 # linear
    act = cas.active_color.name if cas.active_color else None
    ren = cas[cas.render_color_index].name if 0 <= cas.render_color_index < len(cas) else None
    cas.remove(a)
    b = cas.new(name, "BYTE_COLOR", dom)
    b.data.foreach_set("color", np.clip(vals, 0.0, 1.0))
    names = [x.name for x in cas]
    if act in names:
        cas.active_color = cas[act]
        cas.active_color_index = names.index(act)
    if ren in names:
        cas.render_color_index = names.index(ren)


class OG_OT_ColorLayersToByte(bpy.types.Operator):
    """Turn the float ("Color") colour layers of the selected meshes into Byte Color: a quarter of the
size in the .blend, the same 8 bits the game uses"""
    bl_idname = "og.color_layers_to_byte"
    bl_label = "Convert Float Colors to Byte"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        todo = float_color_layers(ctx.selected_objects)
        for mesh, name in todo:
            to_byte_color(mesh, name)
            mesh.update()
        self.report({"INFO"} if todo else {"WARNING"},
                    f"{len(todo)} colour layer(s) converted to Byte Color" if todo else "No float colour layer selected")
        return {"FINISHED"} if todo else {"CANCELLED"}


class OG_OT_DeleteColorAttribute(bpy.types.Operator):
    """Delete the colour layer with this name from every selected mesh"""
    bl_idname = "og.delete_color_attribute"
    bl_label = "Delete Color Attribute"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, ctx):
        return ctx.mode == "OBJECT" and bool(ctx.scene.og_copy_light.delete_layer.strip())

    def execute(self, ctx):
        name = ctx.scene.og_copy_light.delete_layer.strip()
        done, n = set(), 0
        for o in ctx.selected_objects:
            if o.type != "MESH" or o.data.name in done or o.data.library:
                continue
            done.add(o.data.name)
            cas = o.data.color_attributes
            if name in cas:
                cas.remove(cas[name])
                o.data.update()
                n += 1
        self.report({"INFO"} if n else {"WARNING"}, f"'{name}' deleted from {n} mesh(es)" if n
                    else f"No selected mesh has '{name}'")
        return {"FINISHED"} if n else {"CANCELLED"}


class OG_OT_CopyAlpha(bpy.types.Operator):
    """Copy the alpha of the chosen colour layer into BakedLight and every time of day layer of the selected
meshes (Object Controls > Vertex Colors)"""
    bl_idname = "og.copy_alpha"
    bl_label = "Copy Alpha to All Times"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, ctx):
        return ctx.mode == "OBJECT" and bool(ctx.selected_objects)

    def execute(self, ctx):
        from . import bake
        name = ctx.scene.og_copy_light.alpha_layer
        done, layers, missing = set(), 0, 0
        for o in ctx.selected_objects:
            if o.type != "MESH" or o.data.name in done or o.data.library:
                continue
            done.add(o.data.name)
            if name not in o.data.color_attributes:
                missing += 1; continue
            layers += bake.copy_alpha(o.data, name)
        if not layers:
            self.report({"WARNING"}, f"No mesh with '{name}' and a baked layer selected"); return {"CANCELLED"}
        self.report({"WARNING"} if missing else {"INFO"},
                    f"Alpha of '{name}' copied into {layers} layer(s)" + (f"; {missing} mesh(es) without '{name}'" if missing else ""))
        return {"FINISHED"}


CLASSES = (OGFloorSettings, OG_OT_SetToFloor, OGDistributeSettings, OG_OT_DistributeAlongCurve,
           OG_OT_EditDistributeCurve, OGConvertSettings, OG_OT_PickConvertTarget, OG_OT_ConvertEntities,
           OGExportDefsSettings, OG_OT_ExportSelectedDefs, OGCopyLightSettings, OG_OT_CopyLighting, OG_OT_CopyAlpha, OG_OT_DeleteColorAttribute, OG_OT_ColorLayersToByte,
           *_vc_effects.CLASSES, *_uv_tools.CLASSES,
           *_path_curves.CLASSES, *_actor_rename.CLASSES, *_lump_tools.CLASSES)


def register_props():
    _vc_effects.register_props()
    _uv_tools.register_props()
    _lump_tools.register_props()
    bpy.types.Scene.og_floor = PointerProperty(type=OGFloorSettings)
    bpy.types.Scene.og_distribute = PointerProperty(type=OGDistributeSettings)
    bpy.types.Scene.og_convert = PointerProperty(type=OGConvertSettings)
    bpy.types.Scene.og_export_defs = PointerProperty(type=OGExportDefsSettings)
    bpy.types.Scene.og_copy_light = PointerProperty(type=OGCopyLightSettings)
    bpy.types.Scene.og_rename = PointerProperty(type=_actor_rename.OGRenameSettings)
    subscribe()
    if _resubscribe not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_resubscribe)       # msgbus subscriptions are cleared on file load


def unregister_props():
    _vc_effects.unregister_props()
    _uv_tools.unregister_props()
    _lump_tools.unregister_props()
    bpy.msgbus.clear_by_owner(_MSGBUS_OWNER)
    if _resubscribe in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_resubscribe)
    for p in ("og_floor", "og_distribute", "og_convert", "og_export_defs", "og_copy_light", "og_rename"):
        if hasattr(bpy.types.Scene, p):
            delattr(bpy.types.Scene, p)
