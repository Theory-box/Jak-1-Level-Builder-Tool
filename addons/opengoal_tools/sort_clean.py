"""Level > Collections > Sort & Clean: the level's objects into their sub-collections, then the add-on's leftovers
removed. Its settings (the gear right of the button, saved in the .blend): which kinds of objects are sorted, the
"Disable Export" collections' rules, objects outside the levels."""
from __future__ import annotations

import bpy
from bpy.props import BoolProperty

from .collections import (
    _COL_PATH_GEO, _COL_PATH_TRIGGERS, _COL_PATH_NAVMESHES, _COL_PATH_WAYPOINTS, _COL_PATH_SPAWNS,
    _COL_PATH_SOUND_EMITTERS, _COL_PATH_CAMERAS, _COL_PATH_PATHS, _all_level_collections, _classify_object,
    _col_is_no_export, _ensure_sub_collection, _feature_cols, _recursive_col_objects, is_actor, mesh_feature_use,
    spawnable_family_paths,
)
from .export.paths import log

# (settings key, label, description): one per kind of object Sort & Clean moves
CATEGORIES = (
    ("geometry", "Geometry", "Level meshes go into Geometry (its folders are kept)"),
    ("spawns", "Spawns", "Checkpoints (CHECKPOINT_) go into Spawns"),
    ("triggers", "Triggers", "Volumes (VOL_) and load boundaries (LOADBND_) go into Triggers"),
    ("spawnables", "Spawnables", "Actors go into Spawnables / their Spawn Objects category (crates, money, eco, "
                                 "particles: their own folders; Camera animation actors: Cameras)"),
    ("previews", "Preview Meshes", "Actor / waypoint preview models go into Preview Meshes, and the ones whose actor "
                                   "is gone are removed"),
    ("waypoints", "Waypoints", "Waypoints (_wp_) and launcher destinations (DEST_) go into Waypoints"),
    ("cameras", "Cameras", "Cameras (CAMERA_) and their helpers go into Cameras"),
    ("paths", "Paths", "Curves used as actor paths go into Paths"),
    ("navmeshes", "NavMeshes", "Nav-meshes (NAVMESH_) go into NavMeshes"),
    ("sounds", "Sound Emitters", "Sound emitters (AMBIENT_) go into Sound Emitters"),
)
_BY_PATH = {_COL_PATH_GEO: "geometry", _COL_PATH_TRIGGERS: "triggers", _COL_PATH_NAVMESHES: "navmeshes",
            _COL_PATH_WAYPOINTS: "waypoints", _COL_PATH_SPAWNS: "spawns", _COL_PATH_SOUND_EMITTERS: "sounds",
            _COL_PATH_CAMERAS: "cameras", _COL_PATH_PATHS: "paths"}
_PREVIEW_PATH = ("Preview Meshes",)


def _cat_props():
    return {k: BoolProperty(name=label, default=True, description=desc) for k, label, desc in CATEGORIES}


OGSortSettings = type("OGSortSettings", (bpy.types.PropertyGroup,), {"__annotations__": {
    **_cat_props(),
    "empty_collections": BoolProperty(
        name="Empty collections", default=True,
        description="Remove the level's empty sub-collections the add-on made and empty collections in no scene"),
    "unused_data": BoolProperty(
        name="Unused data", default=True,
        description="Remove meshes, armatures, materials and images nothing uses"),
    "from_disabled": BoolProperty(
        name="Don't sort from disabled collections", default=True,
        description="Objects inside a collection with Disable Export on (or inside one in such a collection) are "
                    "left where they are"),
    "into_disabled": BoolProperty(
        name="Don't sort into disabled collections", default=False,
        description="Objects aren't put into a collection with Disable Export on (or one inside such a "
                    "collection): they stay where they are"),
    "outside": BoolProperty(
        name="Objects outside of levels", default=False,
        description="Also sort this scene's objects that aren't in any level: they go into the active level"),
}})


class _Defaults:
    """The settings' defaults (a scene without them)."""
    def __getattr__(self, k):
        return OGSortSettings.__annotations__[k].keywords["default"]


def settings(scene):
    return getattr(scene, "og_sort", None) or _Defaults()


def _category(obj, path):
    from .model_preview import _is_any_preview
    if _is_any_preview(obj):
        return "previews"
    if is_actor(obj) or (path and path[0] == "Spawnables"):
        return "spawnables"
    return _BY_PATH.get(path)


def _chain(level_col, path):
    """The existing collections of a sub-collection path (as _ensure_sub_collection names them), outermost first."""
    name = str(level_col.get("og_level_name", level_col.name))
    cur, acc, out = level_col, "", []
    for seg in path:
        acc = f"{name}.{seg}" if not acc else f"{acc}.{seg}"
        cur = next((c for c in cur.children if c.name == acc), None)
        if cur is None:
            break
        out.append(cur)
    return out


def sort_and_clean(scene, level_col, s=None):
    """Sort & Clean with settings s (scene.og_sort). Returns {"moved": [text], "skipped": [names],
    "cleaned": clean_level's counts}."""
    from .model_preview import clean_level, _is_any_preview, preview_collection
    from .path_curves import path_curves_of, TAG
    s = s or settings(scene)
    on = {k: bool(getattr(s, k)) for k, _l, _d in CATEGORIES}
    level_tree = [level_col] + list(level_col.children_recursive)

    # the level's collections with Disable Export on, and the ones inside them
    disabled = set()

    def walk(c, dis):
        for ch in c.children:
            d = dis or _col_is_no_export(ch)
            if d:
                disabled.add(ch)
            walk(ch, d)
    walk(level_col, _col_is_no_export(level_col))
    owners = {}                                      # object -> the level's collections holding it (one walk)
    for c in level_tree:
        for x in c.objects:
            owners.setdefault(x, []).append(c)

    def in_disabled(o):
        return any(c in disabled for c in owners.get(o, ()))

    all_objs = list(_recursive_col_objects(level_col, exclude_no_export=False))
    if s.from_disabled:
        all_objs = [o for o in all_objs if not in_disabled(o)]
    # curves used by the level's paths go to Paths (also ones outside the level)
    if on["paths"]:
        known = set(all_objs)
        for c in path_curves_of(all_objs):
            if s.from_disabled and in_disabled(c):
                continue
            c[TAG] = True
            if c not in known:
                all_objs.append(c)
                known.add(c)
    outside = []
    if s.outside:                                    # this scene's objects in no level: into the active one
        in_levels = set()
        for lv in _all_level_collections(scene):
            in_levels.update(lv.all_objects)
        known = set(all_objs)
        outside = [o for o in scene.objects if o.library is None and o not in in_levels and o not in known]
        if s.from_disabled and outside:              # (the user's own Disable Export collections outside the levels)
            out_off = set()

            def walk_out(c, dis):
                for ch in c.children:
                    d = dis or _col_is_no_export(ch)
                    if d:
                        out_off.update(ch.objects)
                    walk_out(ch, d)
            walk_out(scene.collection, False)
            outside = [o for o in outside if o not in out_off]
        all_objs += outside
    outside = set(outside)
    scene_cols = [scene.collection] + list(scene.collection.children_recursive)

    moved, skipped = [], []
    feature_cols = _feature_cols(level_col)
    # the family folders (Pickups / Crates ...) inside a category: another type in one is sorted out
    _lv = str(level_col.get("og_level_name", level_col.name))
    _fam = {p: bpy.data.collections.get(f"{_lv}." + ".".join(p)) for p in spawnable_family_paths()}
    target_off = {}                                  # path -> it's (inside) a Disable Export collection
    # all_objects is worked out on every access: each collection's set built once (an object's own membership
    # only changes in its own turn; links added below)
    _members = {}

    def members(c):
        m = _members.get(c)
        if m is None:
            m = _members[c] = set(c.all_objects)
        return m

    def _in_other_family(obj, target_path):
        return any(c is not None and p != target_path and p[:len(target_path)] == target_path
                   and obj in members(c) for p, c in _fam.items())

    for obj in all_objs:
        prev = _is_any_preview(obj)
        target_path = _PREVIEW_PATH if prev else _classify_object(obj)
        if target_path is None:
            if obj not in outside:
                skipped.append(obj.name)
            continue
        cat = _category(obj, target_path)
        if cat is not None and not on.get(cat, True):
            continue                                 # (that kind is left alone: settings)
        # meshes used by another feature (ocean grids, custom actors' meshes,
        # Disable Export folders ...) stay where they are
        if target_path == _COL_PATH_GEO and mesh_feature_use(
                obj, level_col, feature_cols, level_cols=owners.get(obj, ()) if obj not in outside else ()) \
                not in ("", "outside the level"):
            continue
        if s.into_disabled:
            off = target_off.get(target_path)
            if off is None:
                off = target_off[target_path] = (_col_is_no_export(level_col)
                                                 or any(_col_is_no_export(c) for c in _chain(level_col, target_path)))
            if off:
                continue
        target_col = preview_collection(level_col) if prev else _ensure_sub_collection(level_col, *target_path)

        # Already in the right collection, or a folder of it (the user's own
        # Geometry folders) — skip
        if obj in members(target_col) and not _in_other_family(obj, target_path):
            continue
        target_col.objects.link(obj)
        members(target_col).add(obj)
        # out of the scene root, the level's other collections (other levels', scenes' and the user's own
        # collections keep it; a linked library one can't be changed: skipped, the rest go on); an object from
        # outside the levels: out of this scene's other collections
        users = set(obj.users_collection)
        for col in (scene_cols if obj in outside else [scene.collection] + level_tree):
            if col == target_col or col not in users or col.library is not None:
                continue
            try:
                col.objects.unlink(obj)
            except RuntimeError as e:
                log(f"[sort] {obj.name}: not unlinked from {col.name} ({e})")
        moved.append(f"{obj.name} → {'/'.join(target_path)}")

    keep_obj = keep_col = None
    if s.from_disabled:
        keep_obj = lambda o: any(c in disabled for c in o.users_collection)      # noqa: E731
        keep_col = lambda c: c in disabled                                       # noqa: E731
    cleaned = clean_level(scene, level_col, previews=on["previews"], collections=bool(s.empty_collections),
                          data=bool(s.unused_data), keep_obj=keep_obj, keep_col=keep_col)
    return {"moved": moved, "skipped": skipped, "cleaned": cleaned}


class OG_PT_SortSettings(bpy.types.Panel):
    """Sort & Clean settings (the gear right of the button)"""
    bl_label = "Sort & Clean Settings"
    bl_idname = "OG_PT_sort_settings"
    bl_space_type = "VIEW_3D"
    bl_region_type = "HEADER"                       # (a popover only)
    bl_ui_units_x = 13

    def draw(self, ctx):
        s = getattr(ctx.scene, "og_sort", None)
        layout = self.layout
        if s is None:
            return
        layout.label(text="Sort", icon="SORTSIZE")
        col = layout.column(align=True)
        for k, _l, _d in CATEGORIES:
            col.prop(s, k)
        layout.label(text="Clean", icon="BRUSH_DATA")
        col = layout.column(align=True)
        col.prop(s, "empty_collections")
        col.prop(s, "unused_data")
        layout.label(text="Disable Export collections", icon="CHECKBOX_HLT")
        col = layout.column(align=True)
        col.prop(s, "from_disabled")
        col.prop(s, "into_disabled")
        layout.separator()
        layout.prop(s, "outside")
        if s.outside:
            box = layout.box(); box.alert = True
            c = box.column(align=True)
            c.label(text="Everything in this scene that isn't in a level", icon="ERROR")
            c.label(text="is sorted into the active level", icon="BLANK1")


CLASSES = (OGSortSettings, OG_PT_SortSettings)


def register_props():
    bpy.types.Scene.og_sort = bpy.props.PointerProperty(type=OGSortSettings)


def unregister_props():
    if hasattr(bpy.types.Scene, "og_sort"):
        del bpy.types.Scene.og_sort
