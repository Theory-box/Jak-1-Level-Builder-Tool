# ---------------------------------------------------------------------------
# model_preview.py — OpenGOAL Level Tools
# Enemy model preview — imports the decompiler's GLB as a static stand-in
# mesh parented to the ACTOR empty.  No armature, no animations, viewport only.
#
# Requires rip_levels: true in jak1_config.jsonc and a decompiler run.
# GLB path pattern:
#   <data_root>/data/decompiler_out/jak1/levels/<level>/<model>-lod0-mg.glb
# ---------------------------------------------------------------------------

import bpy
import bmesh
import mathutils
from pathlib import Path


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

_PREVIEW_COL   = "Preview Meshes"   # sub-collection name (no-export)
_PREVIEW_PROP  = "og_preview_mesh"  # custom property key on each mesh object


def _glb_path(glb_rel: str) -> Path:
    """Resolve a relative glb path (e.g. 'levels/beach/babak-lod0.glb')
    against the decompiler output directory."""
    from .build import _decompiler_path
    return _decompiler_path() / glb_rel


def _custom_glb_path(glb_rel: str) -> Path:
    """A DB "custom_glb" path (e.g. 'custom_levels/example.glb') under custom_assets/jak1/models/."""
    from .export.paths import _data
    return _data() / "custom_assets" / "jak1" / "models" / glb_rel


def models_available() -> bool:
    """Return True if at least one enemy GLB exists (rip_levels was run)."""
    probe = _glb_path("levels/beach/babak-lod0.glb")
    return probe.exists()


def models_probe_path() -> str:
    """Return the path being probed, for display in warning messages."""
    return str(_glb_path("levels/beach/babak-lod0.glb"))


def _get_viewport_override(ctx):
    """Return (window, area, region) for the first VIEW_3D area found,
    or (None, None, None) if none exists.  Required for import_scene.gltf."""
    for window in ctx.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                for region in area.regions:
                    if region.type == "WINDOW":
                        return window, area, region
    return None, None, None


_PREVIEW_COL_V2 = "_og_preview_col_v2"   # (on a Preview Meshes collection: its Disable Export is the user's choice)


def _preview_col_v2(col) -> None:
    """Preview Meshes is no longer Disable Export (a relic from before the level geometry had its own export: the
    level GLB is only <level>.Geometry, and the other exports pick objects by name / type, never a preview). One
    made before that (marked by the add-on at every preview) gets it off once; the user's later choice stays."""
    if _PREVIEW_COL_V2 not in col.keys():
        col["skip_export"] = False
        col[_PREVIEW_COL_V2] = True


def preview_collection(level_col) -> bpy.types.Collection:
    """The level's '<level>.Preview Meshes' sub-collection (created if missing)."""
    from .collections import _ensure_sub_collection
    col = _ensure_sub_collection(level_col, _PREVIEW_COL)     # (level-prefixed: my-level.Preview Meshes)
    _preview_col_v2(col)
    return col


def _ensure_preview_collection(scene) -> bpy.types.Collection:
    """Find or create the level-local 'Preview Meshes' sub-collection (not level geometry: the level GLB is the
    Geometry collection only)."""
    from .collections import _active_level_col

    level_col = _active_level_col(scene)
    if level_col is None:
        # No level collection — fall back to scene root collection
        col_name = _PREVIEW_COL
        col = bpy.data.collections.get(col_name)
        if col is None:
            col = bpy.data.collections.new(col_name)
            scene.collection.children.link(col)
        _preview_col_v2(col)
        return col
    return preview_collection(level_col)


def migrate_preview_collections() -> int:
    """Files saved before: their levels' Preview Meshes collections get Disable Export off (once). Returns how
    many were changed."""
    import re
    n = 0
    pat = re.compile(r".+\." + re.escape(_PREVIEW_COL) + r"(\.\d{3,})?")     # (a copied scene's: ".001")
    for c in bpy.data.collections:
        if c.library is None and pat.fullmatch(c.name) and _PREVIEW_COL_V2 not in c.keys():
            n += bool(c.get("skip_export"))
            _preview_col_v2(c)
    return n


def _import_glb(ctx, glb_path: Path, preview: bool = False) -> list:
    """Import a GLB file and return the list of newly created objects.
    Uses temp_override to satisfy the VIEW_3D context requirement.
    preview: only the mesh is kept: no bone shapes, the selection / active object left as they were
    (the importer selects what it made and makes its armature active)."""
    window, area, region = _get_viewport_override(ctx)

    before = set(bpy.data.objects)
    opts = {"disable_bone_shape": True, "import_select_created_objects": False} if preview else {}
    vl = getattr(ctx, "view_layer", None)
    act = vl.objects.active if preview and vl is not None else None
    # (from the view layer: a timer's context has no selected_objects)
    sel = [o.name for o in vl.objects if o.select_get()] if preview and vl is not None else None

    try:
        if window and area and region:
            with ctx.temp_override(window=window, area=area, region=region):
                bpy.ops.import_scene.gltf(filepath=str(glb_path), **opts)
        elif getattr(ctx, "window", None) is None and ctx.window_manager.windows:
            # (a timer without a 3D view: the importer still needs a window)
            with ctx.temp_override(window=ctx.window_manager.windows[0]):
                bpy.ops.import_scene.gltf(filepath=str(glb_path), **opts)
        else:
            # Fallback — may fail without a viewport, but worth trying
            bpy.ops.import_scene.gltf(filepath=str(glb_path), **opts)
    finally:
        if sel is not None:
            vl.objects.active = act if act is not None and act.name in vl.objects else None
            for n in sel:
                o = vl.objects.get(n)
                if o is not None and not o.select_get():
                    o.select_set(True)

    return [o for o in bpy.data.objects if o not in before]


def _collision_mesh(obj) -> bool:
    """A custom model's collision mesh (OpenGOAL extras, on the object, its mesh or its materials):
    set_collision on without ignore, or set_invisible. The visual meshes have ignore on or set_collision off."""
    srcs = [obj, obj.data] + [m for m in getattr(obj.data, "materials", []) if m is not None]
    def on(key):
        for s in srcs:
            try:
                v = s.get(key)
            except Exception:
                v = None
            if v is not None:
                return bool(v)
        return False
    return on("set_invisible") or (on("set_collision") and not on("ignore"))


def _strip_and_keep_mesh(new_objs: list, glb_stem: str = "") -> bpy.types.Object | None:
    """From the newly imported objects, keep the primary mesh (matched by GLB stem name).
    Removes the armature modifier, deletes the armature and all other stray objects
    (icospheres etc). Returns the primary mesh Object, or None if none found."""

    mesh_obj = None

    # Pick the mesh whose base name matches the GLB stem.
    # Fall back to any non-Icosphere mesh if no exact match found.
    # Custom models: their collision meshes are skipped when the GLB has a visual one.
    meshes = [o for o in new_objs if o.type == "MESH"]
    visual = [o for o in meshes if not _collision_mesh(o)]
    for obj in (visual or meshes):
        obj_base = obj.name.split(".")[0]
        if glb_stem and obj_base == glb_stem:
            mesh_obj = obj
            break
        if mesh_obj is None and obj_base != "Icosphere":
            mesh_obj = obj

    if mesh_obj is None:
        for obj in new_objs:
            bpy.data.objects.remove(obj, do_unlink=True)
        return None

    # ---- Strip armature modifier from the chosen mesh ----
    for mod in list(mesh_obj.modifiers):
        if mod.type == "ARMATURE":
            mesh_obj.modifiers.remove(mod)

    # ---- Delete everything else (armatures, icospheres, other meshes) ----
    for obj in new_objs:
        if obj is not mesh_obj:
            bpy.data.objects.remove(obj, do_unlink=True)

    # ---- Recalculate normals ----
    bm = bmesh.new()
    bm.from_mesh(mesh_obj.data)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh_obj.data)
    bm.free()
    mesh_obj.data.update()

    return mesh_obj


def _reuse_or_import(ctx, glb_path: Path, mesh_name: str) -> bpy.types.Object | None:
    """Return a mesh object for the given GLB.
    If mesh data already exists in bpy.data.meshes (from a previous import),
    creates a linked duplicate instead of re-importing — O(1) memory cost."""

    # Check for existing mesh data (handles 'babak-lod0-mg', 'babak-lod0-mg.001', etc.): the one made from this GLB
    # as it is now (_SRC_KEY: its cache name, size + time; a re-extracted GLB is loaded again). Without the GLB:
    # any (better than none)
    src = _src_key(glb_path)
    cands = [md for md in bpy.data.meshes if md.library is None
             and (md.name == mesh_name or md.name.split(".")[0] == mesh_name)]
    if src is None:
        existing_mesh_data = next((md for md in cands if md.name == mesh_name), cands[0] if cands else None)
    else:
        existing_mesh_data = next((md for md in cands if md.get(_SRC_KEY) == src), None)

    if existing_mesh_data is not None:
        # Linked duplicate — shares mesh data, materials, etc.
        new_obj = bpy.data.objects.new(mesh_name, existing_mesh_data)
        # Link into scene so it exists
        ctx.scene.collection.objects.link(new_obj)
        return new_obj

    # Full import
    if not glb_path.exists():
        return None
    if _NO_LOAD[0]:
        raise _NeedsLoad(mesh_name)        # (try_attach_preview defer: loaded later, from a timer)

    cache = _cache_file(glb_path)
    kept = _load_cached(cache, mesh_name)
    if kept is not None:
        _name_data(kept, mesh_name)
        _tag_src(kept, src)
        ctx.scene.collection.objects.link(kept)
        return kept

    before = _data_snapshot()
    new_objs = _import_glb(ctx, glb_path, preview=True)
    if not new_objs:
        _drop_import_leftovers(before)
        return None

    kept = _strip_and_keep_mesh(new_objs, glb_stem=mesh_name)
    _drop_import_leftovers(before)
    if kept is not None:
        _name_data(kept, mesh_name)
        _tag_src(kept, src)
        _write_cache(kept, cache)
    return kept


def _name_data(obj, mesh_name) -> None:
    """The kept mesh data named after the GLB stem, so the next actor finds it (a custom GLB made in Blender has
    its mesh named "Cube" / "Mesh.001": never matched, a new copy per actor). The game's GLBs already match."""
    md = getattr(obj, "data", None)
    if md is not None and md.name != mesh_name and md.name.split(".")[0] != mesh_name:
        md.name = mesh_name


_SRC_KEY = "og_preview_src"          # (preview mesh data) the GLB it was made from: <stem>-<size>-<mtime>


def _src_key(glb_path):
    try:
        st = Path(glb_path).stat()
    except (OSError, TypeError):
        return None
    return f"{Path(glb_path).stem}-{st.st_size}-{st.st_mtime_ns}{_custom_tag(glb_path)}"


def _custom_tag(glb_path):
    """(custom_assets models) "-v2": loaded again since the preview skips their collision meshes."""
    return "-v2" if "custom_assets" in Path(glb_path).parts else ""


def _tag_src(obj, src):
    if src is not None and getattr(obj, "data", None) is not None:
        try:
            obj.data[_SRC_KEY] = src
        except (TypeError, AttributeError, RuntimeError):
            pass


# ---------------------------------------------------------------------------
# Preview cache: each model the glTF importer brought in (stripped to its mesh) is saved once in a small
# .blend in Blender's config folder; later loads (any .blend, any session) append it from there.
# The importer takes 0.15 s in an empty file and 1+ s in a big one (its operators re-evaluate the whole
# scene several times); appending takes a few ms. The file name holds the GLB's size and time, so a
# re-extracted model is imported again.
# ---------------------------------------------------------------------------

_CACHE_VERSION = 1


class _NeedsLoad(Exception):
    pass


_NO_LOAD = [False]       # set by try_attach_preview(defer=True): a model not in the file yet raises _NeedsLoad


def _cache_dir():
    try:
        return Path(bpy.utils.user_resource("CONFIG", path=f"opengoal_tools/preview_cache_v{_CACHE_VERSION}",
                                            create=True))
    except Exception:
        return None


def _cache_file(glb_path: Path):
    d = _cache_dir()
    if d is None:
        return None
    try:
        st = glb_path.stat()
    except OSError:
        return None
    return d / f"{glb_path.stem}-{st.st_size}-{st.st_mtime_ns}{_custom_tag(glb_path)}.blend"


def _load_cached(path, mesh_name):
    """The cached model object appended from its .blend (not linked to any collection), or None."""
    if path is None or not path.exists():
        return None
    libs = set(bpy.data.libraries)
    obj = None
    try:
        with bpy.data.libraries.load(str(path), link=False) as (src, dst):
            dst.objects = [n for n in src.objects if n == mesh_name] or list(src.objects[:1])
        obj = dst.objects[0] if dst.objects else None
    except Exception as e:
        from .export.paths import log
        log(f"preview cache {path.name}: {e}")
    finally:
        for lib in [l for l in bpy.data.libraries if l not in libs]:
            bpy.data.libraries.remove(lib)       # (appended: nothing uses it; it would stay listed in the file)
    return obj


def _write_cache(obj, path) -> None:
    if path is None:
        return
    tmp = path.with_suffix(".tmp")
    try:
        bpy.data.libraries.write(str(tmp), {obj}, fake_user=False, compress=False)
        import os
        os.replace(tmp, path)
    except Exception as e:
        from .export.paths import log
        log(f"preview cache write {path.name}: {e}")
        return
    _prune_cache(path)


_CACHE_KEEP = 2                      # older cache files of a model kept besides the newest (other installs' GLBs)


def _prune_cache(path):
    """The model's older cache files (a GLB extracted again: a new name) go, but the newest _CACHE_KEEP others
    (another install's version of the model)."""
    import re
    # (custom_assets models: "-v2" before .blend, _custom_tag)
    m = re.fullmatch(r"(.+)-\d+-\d+(?:-v\d+)?\.blend", path.name)
    if not m:
        return
    pat = re.compile(re.escape(m.group(1)) + r"-\d+-\d+(?:-v\d+)?\.blend")
    try:
        old = [p for p in path.parent.iterdir() if p != path and pat.fullmatch(p.name)]
        old.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        for p in old[_CACHE_KEEP:]:
            p.unlink()
    except OSError:
        pass


# The glTF importer leaves things behind: a "glTF_not_exported" collection and
# the mesh / armature data of the objects we delete (icospheres, armatures).
_IMPORT_DATA = ("collections", "meshes", "armatures", "materials", "images")


def _data_snapshot():
    return {k: set(getattr(bpy.data, k)) for k in _IMPORT_DATA}


def _drop_import_leftovers(before) -> None:
    """Remove what the import created that nothing uses (empty new collections,
    data blocks without users)."""
    for c in [c for c in bpy.data.collections if c not in before["collections"]]:
        if not c.all_objects and not c.children:
            bpy.data.collections.remove(c)
    for k in ("meshes", "armatures", "materials", "images"):
        coll = getattr(bpy.data, k)
        for d in [d for d in coll if d not in before[k]]:
            if d.users == 0:
                coll.remove(d)


def clean_level(scene, level_col, previews=True, collections=True, data=True, keep_obj=None, keep_col=None) -> dict:
    """Sort & Clean: remove what the addon leaves behind. Returns counts:
    previews  - preview meshes / ghosts whose actor is gone
    collections - the level's empty sub-collections the addon made, empty unlinked
                  collections, the importer's empty glTF_not_exported
    data      - meshes / armatures / materials / images nobody uses
    previews / collections / data: off = that part is skipped (Sort & Clean settings); keep_obj(o) / keep_col(c)
    True: that preview / empty collection stays (the settings' "Don't sort from disabled collections" ...)."""
    out = {"previews": 0, "collections": 0, "data": 0}
    gone = []
    for o in ([o for o in bpy.data.objects if _is_any_preview(o)] if previews else ()):
        # (gone = no actor in any scene; another scene's actors keep theirs)
        if (o.parent is None or not o.parent.users_scene) and not (keep_obj is not None and keep_obj(o)):
            gone.append(o)
    if gone:
        bpy.data.batch_remove(gone)                     # (one pass over the file, not one per preview)
        out["previews"] = len(gone)
    if not collections:
        level_col = None
    prefix = f"{level_col.get('og_level_name', level_col.name)}." if level_col is not None else ""

    def empty_subs(col):
        for ch in list(col.children):
            empty_subs(ch)
            # (only the add-on's own: "<level>.<Segment>" with skip_export; user collections stay)
            if not ch.objects and not ch.children and "skip_export" in ch.keys() \
                    and ch.name.startswith(prefix) and not (keep_col is not None and keep_col(ch)):
                bpy.data.collections.remove(ch)
                out["collections"] += 1
    if level_col is not None:
        empty_subs(level_col)
    if not collections and not data:
        return out
    linked = set()

    def walk(c):
        linked.add(c)
        for ch in c.children:
            walk(ch)
    for sc in bpy.data.scenes:
        walk(sc.collection)
    # still used though in no scene: a fake user, an object's instance (a custom actor's "<coll>.Preview" before its
    # Model has meshes, the user's own instances), a Collection Info node ... (users beyond its parent collections)
    insts = {o.instance_collection for o in bpy.data.objects if o.instance_collection is not None} \
        if collections else set()
    parents = {}
    for p in (list(bpy.data.collections) + [sc.collection for sc in bpy.data.scenes]) if collections else ():
        for ch in p.children:
            parents[ch] = parents.get(ch, 0) + 1

    def used(c):
        return c.use_fake_user or c in insts or c.users - parents.get(c, 0) > 0
    for c in (list(bpy.data.collections) if collections else ()):
        if c.library is None and not c.all_objects and not c.children and not used(c) and \
                (c not in linked or c.name.startswith("glTF_not_exported")):
            bpy.data.collections.remove(c)
            out["collections"] += 1
    for k in (("meshes", "armatures", "materials", "images") if data else ()):
        coll = getattr(bpy.data, k)
        for d in [d for d in coll if d.users == 0 and not d.use_fake_user and d.library is None]:
            coll.remove(d)
            out["data"] += 1
    return out



def _fit_empty_to_mesh(actor_empty: bpy.types.Object, mesh_obj: bpy.types.Object) -> None:
    """Resize the actor empty so its display gizmo wraps the viz mesh bounds.
    Uses the mesh local bounding box (8 corners) to find the largest half-extent
    across all axes, then sets empty_display_size to that value.
    No-ops if the mesh has zero-size bounds (degenerate geometry)."""
    corners = [mathutils.Vector(c) for c in mesh_obj.bound_box]
    if not corners:
        return
    # Find min/max per axis
    xs = [c.x for c in corners]
    ys = [c.y for c in corners]
    zs = [c.z for c in corners]
    half_x = (max(xs) - min(xs)) * 0.5
    half_y = (max(ys) - min(ys)) * 0.5
    half_z = (max(zs) - min(zs)) * 0.5
    size = max(half_x, half_y, half_z)
    if size > 0.001:  # guard against degenerate/empty mesh
        actor_empty.empty_display_size = size

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def special_on(o) -> bool:
    """Show the actor's special preview (plat grid, race rings, extra copies)? Its
    Show preview checkbox; off skips building them at all."""
    return bool(getattr(o, "og_special_preview", True))


def refresh_special(self, ctx):
    """Show preview toggled: rebuild the actor's previews (or drop the special ones)."""
    if not self.name.startswith("ACTOR_"):
        return
    from . import overlay
    etype = self.name.split("_", 2)[1]
    overlay.mark([self.name])                # race-ring circles / platform ghosts (drawn)
    if previews_on():
        remove_preview(self)
        try_attach_preview(ctx, etype, self, defer=True)


def draw_special_toggle(layout, o):
    """The Show preview checkbox at the bottom of an actor's special-preview panel."""
    layout.separator(factor=0.5)
    layout.prop(o, "og_special_preview", text="Show preview")


def _attach_custom_preview(ctx, etype: str, actor_empty: bpy.types.Object) -> bool:
    """A custom actor of this file (OpenGOAL Actors tab): an instance of its Model collection, its export
    origin at the actor's position (live: edits to the model show at once)."""
    from . import custom_actors as CA
    a = CA.actor_by_name(ctx.scene, etype) if getattr(ctx.scene, "og_custom_actors", None) else None
    base = a
    if a is not None and CA.variant_names(a):          # (variants: the placed one's: its Variant field)
        vn = CA.placed_variant(a, actor_empty)
        a, suffix = CA.view_of(a, vn), f".{vn}"
    else:
        suffix = ""
    model = CA.sub(a, "Model") if a is not None and a.template not in ("camera", "cell") else None
    if model is None:
        return False
    # (the placed variant's model: its empty sized to it, unless set by hand: a Variant field change rebuilds this)
    try:
        auto = actor_empty.get(CA.AUTO_SIZE_KEY)
        if auto is not None and abs(actor_empty.empty_display_size - float(auto)) < 1e-4:
            CA.size_placed_empty(base, actor_empty)
    except Exception:
        pass
    # its meshes only (not the armature): a collection outside the scene holding them, kept in step (named after the
    # base actor's collection; an actor whose collection is gone, with variants elsewhere: after its name)
    cname = base.collection.name if base.collection is not None else CA.clean(base.name)
    name = f"{cname}.Preview{suffix}"
    shown = bpy.data.collections.get(name) or bpy.data.collections.new(name)
    shown["skip_export"] = True
    meshes = {o for o in model.all_objects if o.type == "MESH"}
    for o in list(shown.objects):
        if o not in meshes:
            shown.objects.unlink(o)
    for o in meshes:
        if o.name not in shown.objects:
            shown.objects.link(o)
    # the export origin: the collection's instance offset, the instance itself on the actor (an offset instance
    # drew a relationship line from it to the actor)
    off = CA.origin_point(a)
    if tuple(shown.instance_offset) != tuple(off):
        shown.instance_offset = off
    # (named PREVIEW_<actor>, not <actor>_preview: an empty named ACTOR_... is taken for a placed actor by the name
    # checks (actor_etype, volume / entity link pickers): a VOL_ or a link could be given to the preview)
    inst = bpy.data.objects.new(custom_preview_name(actor_empty.name), None)
    inst.instance_type = "COLLECTION"
    inst.instance_collection = shown
    inst.empty_display_size = 0.01
    inst.parent = actor_empty
    inst.matrix_parent_inverse = mathutils.Matrix()
    inst[_PREVIEW_PROP] = True
    _ensure_preview_collection(ctx.scene).objects.link(inst)
    inst.hide_select = not _select_via_preview()
    return True


def attach_preview(ctx, etype: str, actor_empty: bpy.types.Object) -> bool:
    """Import and attach a preview mesh to the given ACTOR empty.

    Returns True if a preview was attached, False if GLBs aren't available
    or this etype has no GLB mapping.

    Handles both single-GLB enemies and double-lurker (list of GLBs).
    """
    from . import db as _db

    if _DUE_PROP in actor_empty:
        del actor_empty[_DUE_PROP]           # (a queued load: done here; deferred again: set again)
    if _attach_custom_preview(ctx, etype, actor_empty):
        return True
    # DB "glb" (decompiler_out/jak1/...) and "custom_glb" (custom_assets/jak1/models/...). Variant override: a field
    # marked "variant" (e.g. crate type) can select a different model per instance, so the preview matches the
    # chosen variant.
    glb_rels = _db.preview_glbs(etype, lambda k, d=None: actor_empty.get(k, d))

    if _db.has_panel(etype, "plat-grid"):   # one model per platform slot
        if not special_on(actor_empty):
            return False
        from . import plat_grid
        return plat_grid.build_preview(ctx, actor_empty)

    preview_col = _ensure_preview_collection(ctx.scene)
    attached    = False

    # Preview offset in Blender metres: a manual override (set in Mesh Preview
    # Settings) wins over the DB/variant default (e.g. bridge centring).
    _ovr = actor_empty.get("_og_preview_offset_ovr")
    if _ovr is not None:
        _off = list(_ovr)
    else:
        _off = _db.preview_offset(etype, lambda k, d=None: actor_empty.get(k, d))
    _off = [float(_off[0]), float(_off[1]), float(_off[2])] if _off and len(_off) >= 3 else [0.0, 0.0, 0.0]

    # Override mesh (Mesh Preview Settings): use a user-picked mesh as the preview
    # instead of the actor/variant model. Works even for etypes with no GLB.
    override = getattr(actor_empty, "og_preview_override", None)
    if override is not None and override.type == "MESH" and not _is_any_preview(override):
        dup = override.copy()
        dup.data = override.data.copy()
        dup.name = f"{actor_empty.name}_preview"
        dup.location              = (_off[0], _off[1], _off[2])
        dup.parent                = actor_empty
        dup.matrix_parent_inverse = mathutils.Matrix()
        dup[_PREVIEW_PROP]        = True
        preview_col.objects.link(dup)
        dup.show_in_front = False
        dup.display_type  = "TEXTURED"
        dup.hide_select   = not _select_via_preview()
        _fit_empty_to_mesh(actor_empty, dup)
        _apply_db_display(etype, actor_empty, [dup])
        return True

    if not glb_rels:
        return False  # etype has no GLB (lightning-mole, ice-cube, etc.)

    # (a list: double-lurker's two models, or a game model + a custom one)
    meshes = []
    for rel, custom in glb_rels:
        glb_path  = _custom_glb_path(rel) if custom else _glb_path(rel)
        mesh_name = Path(rel).stem  # e.g. "babak-lod0-mg"

        mesh_obj = _reuse_or_import(ctx, glb_path, mesh_name)
        if mesh_obj is None:
            continue

        # ---- Parent to actor empty ----
        # The actor_empty is already at cursor_loc.
        # Set mesh local position to (0,0,0) so it sits exactly at the empty,
        # then use identity matrix_parent_inverse so no extra offset is applied.
        mesh_obj.location              = (_off[0], _off[1], _off[2])
        mesh_obj.parent                = actor_empty
        mesh_obj.matrix_parent_inverse = mathutils.Matrix()  # identity

        # ---- Tag as preview (export exclusion + identification) ----
        mesh_obj[_PREVIEW_PROP] = True

        # ---- Move into preview collection ----
        # Unlink from wherever Blender auto-placed it, re-link into preview col
        for col in list(mesh_obj.users_collection):
            col.objects.unlink(mesh_obj)
        preview_col.objects.link(mesh_obj)

        # ---- Display settings ----
        mesh_obj.show_in_front     = False
        mesh_obj.display_type      = "TEXTURED"
        mesh_obj.hide_select       = not _select_via_preview()   # clicks select the ACTOR (handler)

        # ---- Fit empty display size to mesh bounds (first GLB only) ----
        if not attached:  # only on the first mesh so double-lurker doesn't overwrite
            _fit_empty_to_mesh(actor_empty, mesh_obj)

        attached = True
        meshes.append(mesh_obj)

    # DB "preview_copies": more copies of the model at these offsets (Blender m, in
    # the actor's space; e.g. the pipe game's side buttons)
    _copies = ((_db.find_actor(etype) or {}).get("preview_copies") or []) if meshes and special_on(actor_empty) else []
    for _old in [c for c in actor_empty.children if c.get("_og_preview_copy") is not None and c not in meshes]:
        bpy.data.objects.remove(_old, do_unlink=True)      # never two sets of copies
    for _c in _copies:
        dup = meshes[0].copy()
        dup.name = f"{actor_empty.name}_preview"
        # kept relative to the main preview: the offset setter moves it by the same amount
        dup["_og_preview_copy"] = [float(_c[i]) - _off[i] for i in range(3)]
        dup.location = (float(_c[0]), float(_c[1]), float(_c[2]))
        dup.parent = actor_empty
        dup.matrix_parent_inverse = mathutils.Matrix()
        dup[_PREVIEW_PROP] = True
        preview_col.objects.link(dup)
        meshes.append(dup)

    # DB "preview_extra": other models at these offsets (e.g. the oracle's eye cells)
    for _x in ((_db.find_actor(etype) or {}).get("preview_extra") or []) if meshes else []:
        _rel = _x.get("glb")
        m = _reuse_or_import(ctx, _glb_path(_rel), Path(_rel).stem) if _rel else None
        if m is None:
            continue
        for col in list(m.users_collection):
            col.objects.unlink(m)
        preview_col.objects.link(m)
        _c = _x.get("offset") or (0.0, 0.0, 0.0)
        m.name = f"{actor_empty.name}_preview"
        m["_og_preview_copy"] = [float(_c[i]) - _off[i] for i in range(3)]
        m.location = (float(_c[0]), float(_c[1]), float(_c[2]))
        m.parent = actor_empty
        m.matrix_parent_inverse = mathutils.Matrix()
        m[_PREVIEW_PROP] = True
        m.hide_select = not _select_via_preview()
        meshes.append(m)

    _apply_db_display(etype, actor_empty, meshes)
    return attached


def _apply_db_display(etype, actor_empty, meshes):
    """DB display settings after a preview is attached: an "empty_size" set
    in the DB wins over the mesh fit, and the preview meshes get the
    category color (visible with Viewport Shading > Color: Object)."""
    from . import db as _db
    size = _db.empty_size(etype)
    if size is not None:
        actor_empty.empty_display_size = size
    color = _db.actor_color(etype)
    for m in meshes:
        m.color = color


_WAYPOINT_PREVIEW_PROP = "og_waypoint_preview_mesh"
_WAYPOINT_GHOST_MAT    = "OG_WaypointGhost"


def _get_or_create_ghost_material() -> bpy.types.Material:
    """Return the shared waypoint ghost material (white, 50% transparent, no textures).
    Creates it once and reuses across all waypoint previews."""
    mat = bpy.data.materials.get(_WAYPOINT_GHOST_MAT)
    if mat is not None:
        return mat

    mat = bpy.data.materials.new(name=_WAYPOINT_GHOST_MAT)
    mat.use_nodes = True
    # alpha blend, no shadow: the legacy EEVEE settings (blend_method / shadow_method) and the 4.2+ ones, whichever
    # this Blender has (as boundary_viz)
    for attr, val in (("blend_method", "BLEND"), ("shadow_method", "NONE"), ("surface_render_method", "BLENDED"),
                      ("use_backface_culling", False)):
        if hasattr(mat, attr):
            try:
                setattr(mat, attr, val)
            except Exception:
                pass

    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()

    # Principled BSDF — white, no roughness texture, 50% alpha
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (0, 0)
    bsdf.inputs["Base Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    bsdf.inputs["Roughness"].default_value  = 0.8
    bsdf.inputs["Metallic"].default_value   = 0.0
    bsdf.inputs["Alpha"].default_value      = 0.5

    output = nodes.new("ShaderNodeOutputMaterial")
    output.location = (300, 0)
    links.new(bsdf.outputs["BSDF"], output.inputs["Surface"])

    return mat


def _apply_ghost_material(mesh_obj: bpy.types.Object) -> None:
    """Replace all materials on mesh_obj with the ghost material."""
    ghost = _get_or_create_ghost_material()
    mesh_obj.data.materials.clear()
    mesh_obj.data.materials.append(ghost)


def attach_waypoint_preview(ctx, etype: str, waypoint_empty: bpy.types.Object) -> bool:
    """Import and attach a ghost (white, 50% transparent) preview mesh to the
    given WAYPOINT empty.

    Mirrors attach_preview() but uses a unique property tag and ghost material
    so the two types can be cleaned up independently.

    Returns True if a preview was attached.
    """
    from . import db as _db

    # the actor's first preview model (double-lurker has two GLBs; a DB "custom_glb": under custom_assets)
    glbs = _db.preview_glbs(etype)
    if not glbs:
        return False
    glb_rel, custom = glbs[0]

    glb_path  = _custom_glb_path(glb_rel) if custom else _glb_path(glb_rel)
    mesh_name = Path(glb_rel).stem + "_wp_ghost"  # distinct name so mesh data is separate

    # --- Reuse existing ghost mesh data if already in bpy.data.meshes ---
    existing_mesh_data = None
    for md in bpy.data.meshes:
        if md.name.split(".")[0] == mesh_name:
            existing_mesh_data = md
            break

    if existing_mesh_data is not None:
        mesh_obj = bpy.data.objects.new(mesh_name, existing_mesh_data)
        ctx.scene.collection.objects.link(mesh_obj)
        before = None
    else:
        if not glb_path.exists():
            return False
        # as the actor previews: from the preview cache, or imported in preview mode (selection / active object
        # kept), the importer's leftovers (glTF_not_exported, armature / material / image data) removed
        raw_stem = Path(glb_rel).stem
        before = _data_snapshot()
        cache = _cache_file(glb_path)
        mesh_obj = _load_cached(cache, raw_stem)
        if mesh_obj is not None:
            ctx.scene.collection.objects.link(mesh_obj)
        else:
            new_objs = _import_glb(ctx, glb_path, preview=True)
            mesh_obj = _strip_and_keep_mesh(new_objs, glb_stem=raw_stem) if new_objs else None
            if mesh_obj is None:
                _drop_import_leftovers(before)
                return False
            _name_data(mesh_obj, raw_stem)
            _tag_src(mesh_obj, _src_key(glb_path))
            _write_cache(mesh_obj, cache)        # (before the ghost material: the actor previews read it too)
        # Rename mesh data so future waypoints reuse it cleanly
        mesh_obj.data.name = mesh_name
        mesh_obj.name      = mesh_name
        if _SRC_KEY in mesh_obj.data:
            del mesh_obj.data[_SRC_KEY]          # (a ghost: never taken for the actor preview's mesh)

    # ---- Apply ghost material (white, 50% alpha, no textures) ----
    _apply_ghost_material(mesh_obj)
    if before is not None:
        _drop_import_leftovers(before)           # (the model's own materials / images: unused now)

    # ---- Parent to waypoint empty ----
    mesh_obj.location              = (0.0, 0.0, 0.0)
    mesh_obj.parent                = waypoint_empty
    mesh_obj.matrix_parent_inverse = mathutils.Matrix()

    # ---- Tag as waypoint preview ----
    mesh_obj[_WAYPOINT_PREVIEW_PROP] = True

    # ---- Route into preview collection ----
    preview_col = _ensure_preview_collection(ctx.scene)
    for col in list(mesh_obj.users_collection):
        col.objects.unlink(mesh_obj)
    preview_col.objects.link(mesh_obj)

    # ---- Display settings ----
    mesh_obj.show_in_front = False
    mesh_obj.display_type  = "TEXTURED"
    mesh_obj.hide_select   = True

    return True


def previews_on() -> bool:
    """Preference "Preview models" (actor meshes in the viewport)."""
    from .paths_core import pref
    return bool(pref("preview_models", False))


def try_attach_preview(ctx, etype, obj, what="model_preview", defer=False):
    """attach_preview when previews are on; a failure is logged, never raised.
    Returns attach_preview's result (None when off / failed).
    defer: a model that isn't in the file yet is loaded a moment later from a timer (the actor can be
    moved / edited meanwhile); returns True for it. Models already in the file are attached at once."""
    if not previews_on():
        return None
    try:
        if defer and _DEFER[0]:
            _NO_LOAD[0] = True
            try:
                return attach_preview(ctx, etype, obj)
            except _NeedsLoad:
                remove_preview(obj)          # (what was attached before the model that needs loading)
                queue_preview(obj)
                return True
            finally:
                _NO_LOAD[0] = False
        return attach_preview(ctx, etype, obj)
    except Exception as e:
        from .export.paths import log
        log(f"{what}: {e}")
        return None


# ---------------------------------------------------------------------------
# Deferred previews: spawning puts the actor in at once; a model the file doesn't have yet is loaded from a
# timer right after (a few per run, so the viewport keeps drawing). The actor carries _DUE_PROP until its
# preview is attached: the undo step of the spawn holds it, so undo / redo back to that step (or opening a
# file saved meanwhile) queues the load again. The load itself pushes no undo step (the next operation's
# step holds the preview). Background mode (scripts, tests) has no timers: loads at once there, or
# flush_previews().
# ---------------------------------------------------------------------------

_DUE_PROP = "_og_preview_due"
_DEFER = [not bpy.app.background]
_QUEUE: list = []                 # actor names, in spawn order
_QUEUE_DUE = [False]
_BUDGET = 0.03                    # s of loading per timer run


_DUE_FLAG = "_og_preview_due_any"   # (on the scenes) a preview is waiting: undo / redo scans the objects only then


def _set_due_flag(on: bool) -> None:
    """The scenes' "a preview is waiting" mark: in the undo steps with it, so undo / redo knows if any actor of that
    step still waits (no scan of every object otherwise)."""
    for sc in bpy.data.scenes:
        if sc.library is not None or bool(sc.get(_DUE_FLAG)) == on:
            continue
        try:
            if on:
                sc[_DUE_FLAG] = True
            else:
                del sc[_DUE_FLAG]
        except (AttributeError, RuntimeError, TypeError, KeyError):
            pass


def queue_preview(obj) -> None:
    obj[_DUE_PROP] = True
    _set_due_flag(True)
    if obj.name not in _QUEUE:
        _QUEUE.append(obj.name)
    if not _DEFER[0]:
        return
    # (the timer itself, not a flag: a file load drops non-persistent timers, a flag left set stopped every later
    # preview of the session)
    if not bpy.app.timers.is_registered(_load_queued):
        _QUEUE_DUE[0] = True
        bpy.app.timers.register(_load_queued, first_interval=0.01)


def _busy(ctx) -> bool:
    """A transform (grab / rotate / scale) running, or not Object Mode (the importer switches modes):
    loaded when it ends."""
    if getattr(ctx, "mode", "OBJECT") != "OBJECT":
        return True
    for win in ctx.window_manager.windows:
        for op in getattr(win, "modal_operators", ()):
            if op.bl_idname.startswith("TRANSFORM_OT"):
                return True
    return False


def _load_one(ctx, name) -> None:
    o = bpy.data.objects.get(name)
    if o is None or not o.get(_DUE_PROP):
        # deleted, renamed (found below), or attached meanwhile
        if o is None:
            for x in bpy.data.objects:
                if x.get(_DUE_PROP) and x.name not in _QUEUE and x.library is None:
                    _load_one(ctx, x.name)
        return
    if not previews_on() or not o.name.startswith("ACTOR_") or any(_is_any_preview(c) for c in o.children):
        del o[_DUE_PROP]
        return
    try:
        attach_preview(ctx, o.name.split("_", 2)[1], o)
    except Exception as e:
        o.pop(_DUE_PROP, None)
        from .export.paths import log
        log(f"model_preview {o.name}: {e}")


def flush_previews() -> int:
    """Load every queued preview now (tests, background scripts, operations that need them).
    Returns how many actors were looked at."""
    n = 0
    ctx = bpy.context
    while _QUEUE:
        _load_one(ctx, _QUEUE.pop(0))
        n += 1
    _set_due_flag(False)
    return n


def _load_queued():
    ctx = bpy.context
    try:
        if _busy(ctx):
            return 0.2
        import time
        t0 = time.perf_counter()
        while _QUEUE and time.perf_counter() - t0 < _BUDGET:
            _load_one(ctx, _QUEUE.pop(0))
        for win in ctx.window_manager.windows:
            for area in win.screen.areas:
                if area.type in ("VIEW_3D", "OUTLINER"):
                    area.tag_redraw()
    except Exception as e:
        from .export.paths import log
        log(f"model_preview queue: {e}")
    if _QUEUE:
        return 0.0                   # (the rest after a redraw)
    _QUEUE_DUE[0] = False
    try:
        _set_due_flag(False)
    except Exception:
        pass
    return None


@bpy.app.handlers.persistent
def _requeue_due(*_a, full=False):
    """Undo / redo: actors whose preview was still loading at that step get it again. Only a step with a preview
    waiting (the scenes' _DUE_FLAG) is scanned (Kuitar: only recompute what changed). full: every object (file load:
    files saved before the flag)."""
    _QUEUE.clear()
    if not previews_on():
        return
    if not full and not any(sc.get(_DUE_FLAG) for sc in bpy.data.scenes):
        return
    found = False
    for o in bpy.data.objects:
        if o.get(_DUE_PROP) and o.library is None and not any(_is_any_preview(c) for c in o.children):
            queue_preview(o)
            found = True
    if not found:
        _set_due_flag(False)
    if not _DEFER[0]:
        flush_previews()


@bpy.app.handlers.persistent
def _requeue_due_load(*_a):
    """File load: every object looked at (a file saved before the scenes' flag)."""
    _requeue_due(full=True)


def _select_via_preview() -> bool:
    from .paths_core import pref
    return bool(pref("select_via_preview", True))


def set_previews_selectable(flag: bool) -> None:
    """Preference toggle: actor previews (not waypoint ghosts) selectable."""
    for o in bpy.data.objects:
        if o.get(_PREVIEW_PROP):
            o.hide_select = not flag


_REDIRECTING = False


def _redirect_preview_selection():
    """A selected actor preview selects its actor instead (click, shift-click,
    box select). Active preview -> its actor becomes active."""
    global _REDIRECTING
    if _REDIRECTING or not _select_via_preview():
        return
    ctx = bpy.context
    vl = getattr(ctx, "view_layer", None)
    if vl is None:
        return
    picked = [o for o in ctx.selected_objects if o.get(_PREVIEW_PROP) and o.parent is not None]
    if not picked:
        return
    _REDIRECTING = True
    try:
        act = vl.objects.active
        for o in picked:
            o.select_set(False)
            o.parent.select_set(True)
        if act is not None and act.get(_PREVIEW_PROP) and act.parent is not None:
            vl.objects.active = act.parent
    finally:
        _REDIRECTING = False


_SNAP_SEL: set = set()      # actors whose previews are kept out of snapping


def _snap_skip_own_previews(vl):
    """Snapping ignores the selected actors' own previews (they move with the
    actor, so it snapped onto itself) but still uses the others': selected
    actors' previews are made non-selectable and Blender's snapping excludes
    non-selectable objects. Only the actors whose selection changed are touched.
    Returns how many previews were changed."""
    global _SNAP_SEL
    from .paths_core import pref
    on = _select_via_preview()
    if not on and not _SNAP_SEL:
        return 0
    sc0 = bpy.context.scene
    # Kuitar: snapping always skips the moved actor's own preview. The option "also with Ctrl" (on by default)
    # keeps it skipped all the time, so Ctrl-snapping (the toggle off) skips it too; off: only while the snapping
    # toggle is on (each flip makes Blender rebuild the whole scene graph, ~0.4 s per actor click in a file of
    # 8000 objects; turning the toggle on / off re-applies it: _on_snap_toggle)
    always = pref("snap_skip_own_preview", True)
    snapping = on and sc0 is not None and (always or sc0.tool_settings.use_snap)
    sel = {o.name for o in bpy.context.selected_objects if o.name.startswith("ACTOR_")} if snapping else set()
    if not sel and not _SNAP_SEL:
        return 0
    flipped = 0
    # every selected actor (a preview rebuilt while selected too), the deselected ones back
    for n, hide in [(n, True) for n in sel] + [(n, False) for n in _SNAP_SEL - sel]:
        o = bpy.data.objects.get(n)
        if o is None:
            continue
        for c in o.children:
            if c.get(_PREVIEW_PROP) and c.hide_select != hide:
                c.hide_select = hide
                flipped += 1
    if sel and bpy.context.scene is not None:
        sc = bpy.context.scene
        ts = sc.tool_settings
        # "Exclude Non-Selectable": turned on once per file (turned off later = the user's choice)
        if not ts.use_snap_selectable and not sc.get("og_snap_selectable_set"):
            ts.use_snap_selectable = True
            sc["og_snap_selectable_set"] = True
            from .export.paths import log
            log("snapping: 'Exclude Non-Selectable' turned on (selected actors' previews skipped)")
    _SNAP_SEL = sel
    return flipped


_SNAP_DUE = [False]
_SNAP_DEFER = [not bpy.app.background]   # (a script / test without an event loop: done at once)


def _snap_schedule(vl):
    """_snap_skip_own_previews after a selection change, from a timer: changing hide_select makes Blender
    rebuild the depsgraph relations and evaluate every object again (~100+ ms in a file with thousands of
    objects); done in the click's own update, the click waited for it. From the timer the selection is drawn
    first."""
    if not _SNAP_DEFER[0]:
        _snap_skip_own_previews(vl)
        return
    if not bpy.app.timers.is_registered(_snap_later):      # (as queue_preview: a load drops the timer)
        _SNAP_DUE[0] = True
        bpy.app.timers.register(_snap_later, first_interval=0.0)


def _snap_later():
    _SNAP_DUE[0] = False
    vl = getattr(bpy.context, "view_layer", None)
    if vl is None:
        return None
    try:
        # (an edit still pending (made since the last update) is evaluated first, in an update of its own: else it
        # came in the flag update below and was taken for a selection change)
        vl.update()
        if _snap_skip_own_previews(vl):
            # evaluated here, so the add-on's handlers know this update (every object: the relations) is only
            # these flags (custom_actors.classify: a selection change, no cache rebuilt)
            from . import custom_actors as CA
            CA.EXPECT_FLIP[0] = True
            try:
                vl.update()
            finally:
                CA.EXPECT_FLIP[0] = False
    except Exception as e:
        from .export.paths import log
        log(f"snapping previews: {e}")
    return None


def _is_any_preview(obj) -> bool:
    """Return True if obj is either an actor preview or a waypoint ghost preview."""
    return bool(obj.get(_PREVIEW_PROP) or obj.get(_WAYPOINT_PREVIEW_PROP))


CUSTOM_PREVIEW_PREFIX = "PREVIEW_"


def custom_preview_name(actor_name: str) -> str:
    """The name of a custom actor's preview (the collection instance on its ACTOR_ empty): PREVIEW_<actor name>.
    Never ACTOR_...: an empty with that name passed for a placed actor (pickers, volume links)."""
    return CUSTOM_PREVIEW_PREFIX + actor_name


def is_custom_preview(o) -> bool:
    """A custom actor's preview: the collection instance empty on its actor."""
    return (o is not None and o.type == "EMPTY" and o.instance_type == "COLLECTION" and bool(o.get(_PREVIEW_PROP))
            and o.parent is not None)


def migrate_custom_preview_names() -> int:
    """Files saved before custom previews were named PREVIEW_<actor>: their previews were <actor>_preview, which the
    add-on's name checks took for a placed actor (a VOL_ mesh or an entity link could be given to it, and the export
    then missed the actor's own volume). Renamed, and the VOL_ links / entity links naming one given to its actor.
    Returns how many were renamed."""
    old = {}
    for o in bpy.data.objects:
        if o.library is None and is_custom_preview(o) and o.name.startswith("ACTOR_"):
            old[o.name] = o
    if not old:
        return 0
    for o in old.values():
        o.name = custom_preview_name(o.parent.name)
    # links naming an old preview -> its actor (an unambiguous fix: the preview is never an entity)
    owner = {name: o.parent.name for name, o in old.items()}
    from .export.volumes import _vol_links, _rename_vol_for_links
    for v in bpy.data.objects:
        if v.library is not None:
            continue
        if v.type == "MESH" and v.name.startswith("VOL_"):
            hit = False
            for e in _vol_links(v) or ():
                t = owner.get(e.target_name)
                if t is not None:
                    e.target_name = t
                    hit = True
            if hit:
                _rename_vol_for_links(v)
                print(f"[OpenGOAL] {v.name}: its link to an actor's preview now goes to the actor")
        for e in getattr(v, "og_actor_links", ()) or ():
            t = owner.get(getattr(e, "target_name", ""))
            if t is not None:
                e.target_name = t
                print(f"[OpenGOAL] {v.name}: its entity link to an actor's preview now goes to the actor")
    return len(old)


def remove_preview(actor_empty: bpy.types.Object) -> None:
    """Remove all preview mesh children from the given ACTOR or WAYPOINT empty."""
    children = [c for c in actor_empty.children if _is_any_preview(c)]
    for child in children:
        bpy.data.objects.remove(child, do_unlink=True)


def remove_all_previews(scene) -> int:
    """Remove every preview mesh (actor or waypoint ghost) in the scene.
    Returns count removed."""
    count = 0
    _QUEUE.clear()                                  # (still loading: not loaded either)
    for obj in list(scene.objects):
        if _DUE_PROP in obj:
            del obj[_DUE_PROP]
        if _is_any_preview(obj):
            bpy.data.objects.remove(obj, do_unlink=True)
            count += 1
    return count


# ---------------------------------------------------------------------------
# Depsgraph handler (previews of deleted actors: object_sync.py)
# ---------------------------------------------------------------------------


_SEL_SIG = [None]


def _selection_signature():
    """Active object, selection and object count: the preview selection
    handling only runs when one of them changed (not on every drag frame)."""
    ctx = bpy.context
    act = getattr(getattr(ctx, "view_layer", None), "objects", None)
    act = act.active.name if act is not None and act.active is not None else ""
    sel = ctx.selected_objects
    # a selected object that is (or just became) a preview counts as a change
    return act, tuple(o.name for o in sel), any(o.get(_PREVIEW_PROP) for o in sel), len(bpy.data.objects)


@bpy.app.handlers.persistent
def _on_depsgraph_update(scene, depsgraph):
    """Depsgraph handler: preview selection (only when the selection changed),
    race-ring / place-on-path actors whose path was edited."""
    sig = _selection_signature()
    if sig != _SEL_SIG[0]:
        _redirect_preview_selection()
        vl = getattr(bpy.context, "view_layer", None)
        if vl is not None:
            _snap_schedule(vl)
        _SEL_SIG[0] = _selection_signature()      # after the redirect changed it
        from . import custom_actors as CA
        CA._SEL[0] = CA._sel_sig()                 # (so the next update doesn't count the redirect as a click)
    from .custom_actors import CHANGE
    if CHANGE[0] == "select":
        return                                     # (no actor / path edited)
    from . import race_rings, distribute
    objs, curves = race_rings.changed(depsgraph)   # only edited actors / paths are looked at
    if objs or curves:
        race_rings.on_depsgraph(scene, depsgraph, objs, curves)
        distribute.on_depsgraph(scene, depsgraph, objs, curves)
    # previews whose actor was deleted: object_sync (only when objects are removed)


_LOAD_HANDLERS = ("undo_post", "redo_post", "load_post")
_SNAP_OWNER = object()


def _on_snap_toggle(*_args):
    """Snapping turned on / off: the selected actors' previews out of / back into snapping."""
    vl = getattr(bpy.context, "view_layer", None)
    if vl is not None:
        _snap_schedule(vl)


@bpy.app.handlers.persistent
def _subscribe_snap(*_args):
    # (a load clears every message bus subscription: made again after each one)
    bpy.msgbus.clear_by_owner(_SNAP_OWNER)
    # previews left unselectable in the saved file (by the snapping option at save time) are selectable again:
    # clicking a preview selects its actor; the selected ones are made unselectable again when needed
    global _SNAP_SEL
    _SNAP_SEL = set()
    try:                                   # (at add-on register bpy.data can't be read: nothing to do then)
        for o in bpy.data.objects:
            if o.hide_select and o.library is None and o.get(_PREVIEW_PROP):
                o.hide_select = False
    except AttributeError:
        pass
    try:
        migrate_custom_preview_names()     # (custom previews of older files: <actor>_preview -> PREVIEW_<actor>)
    except AttributeError:
        pass
    except Exception as e:
        print(f"[OpenGOAL] custom preview names: {type(e).__name__}: {e}")
    try:
        migrate_preview_collections()      # (Preview Meshes: Disable Export off, once)
    except AttributeError:
        pass
    except Exception as e:
        print(f"[OpenGOAL] preview collections: {type(e).__name__}: {e}")
    bpy.msgbus.subscribe_rna(key=(bpy.types.ToolSettings, "use_snap"), owner=_SNAP_OWNER, args=(),
                             notify=_on_snap_toggle)


def register_handler() -> None:
    """Call from addon register() to enable auto-cleanup."""
    if _on_depsgraph_update not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph_update)
    for h in _LOAD_HANDLERS:
        hs = getattr(bpy.app.handlers, h)
        fn = _requeue_due_load if h == "load_post" else _requeue_due
        if fn not in hs:
            hs.append(fn)
    _subscribe_snap()
    if _subscribe_snap not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_subscribe_snap)


def unregister_handler() -> None:
    """Call from addon unregister() to remove the handler cleanly."""
    if _on_depsgraph_update in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph_update)
    for h in _LOAD_HANDLERS:
        hs = getattr(bpy.app.handlers, h)
        for fn in (_requeue_due, _requeue_due_load):
            if fn in hs:
                hs.remove(fn)
    if _subscribe_snap in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_subscribe_snap)
    bpy.msgbus.clear_by_owner(_SNAP_OWNER)
    if bpy.app.timers.is_registered(_snap_later):
        bpy.app.timers.unregister(_snap_later)
    _SNAP_DUE[0] = False
    if bpy.app.timers.is_registered(_load_queued):
        bpy.app.timers.unregister(_load_queued)
    _QUEUE_DUE[0] = False
    _QUEUE.clear()
