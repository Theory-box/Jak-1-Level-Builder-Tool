# ---------------------------------------------------------------------------
# collections.py — OpenGOAL Level Tools
# Collection path constants, level collection hierarchy helpers,
# object classification, and level property accessors.
# ---------------------------------------------------------------------------

import bpy
from .data import ENTITY_DEFS, TEXTURE_SOURCE_VALUES, SKY_SOURCE_VALUES, keep_items

_COL_PATH_SPAWNABLE_ENEMIES   = ("Spawnables", "Enemies")
_COL_PATH_SPAWNABLE_PLATFORMS = ("Spawnables", "Platforms")
_COL_PATH_SPAWNABLE_PROPS     = ("Spawnables", "Props & Objects")
_COL_PATH_SPAWNABLE_NPCS      = ("Spawnables", "NPCs")
_COL_PATH_SPAWNABLE_PICKUPS   = ("Spawnables", "Pickups")
# one per Spawn Objects category (spawn_items.TILE_CATEGORIES), + big families
_COL_PATH_SPAWNABLE_INTERACTIVE = ("Spawnables", "Interactive Objects")
_COL_PATH_SPAWNABLE_OBSTACLES   = ("Spawnables", "Obstacles")
_COL_PATH_SPAWNABLE_BUTTONS     = ("Spawnables", "Buttons and Doors")
_COL_PATH_SPAWNABLE_VISUALS     = ("Spawnables", "Visuals")
_COL_PATH_SPAWNABLE_EFFECTS     = ("Spawnables", "Effects")
_COL_PATH_SPAWNABLE_CUSTOM      = ("Spawnables", "Custom Types")
# actor types many levels place by the dozen: their own folder in their category's
_SPAWNABLE_FAMILIES = {
    "crate":        ("Spawnables", "Pickups", "Crates"),
    "money":        ("Spawnables", "Pickups", "Money"),
    "eco-blue":     ("Spawnables", "Pickups", "Eco"),
    "eco-red":      ("Spawnables", "Pickups", "Eco"),
    "eco-yellow":   ("Spawnables", "Pickups", "Eco"),
    "eco-pill":     ("Spawnables", "Pickups", "Eco"),
    "health":       ("Spawnables", "Pickups", "Eco"),
    "part-spawner": ("Spawnables", "Effects", "Particles"),
}
_COL_PATH_TRIGGERS            = ("Triggers",)
_COL_PATH_CAMERAS             = ("Cameras",)
_COL_PATH_SPAWNS              = ("Spawns",)
_COL_PATH_SOUND_EMITTERS      = ("Sound Emitters",)
_COL_PATH_WATER               = ("Water Volumes",)
_COL_PATH_GEO                 = ("Geometry",)     # where sorted meshes go (their own folders in it are kept)
_COL_PATH_GEO_SOLID           = ("Geometry", "Solid")
_COL_PATH_GEO_COLLISION       = ("Geometry", "Collision Only")
_COL_PATH_GEO_VISUAL          = ("Geometry", "Visual Only")
_COL_PATH_GEO_REFERENCE       = ("Geometry", "Reference")
_COL_PATH_WAYPOINTS           = ("Waypoints",)
_COL_PATH_PATHS               = ("Paths",)        # curves used as paths (path_curves.py)
_COL_PATH_NAVMESHES           = ("NavMeshes",)
_COL_PATH_EXPORT_AS           = ("Export As",)

# Entity category → sub-collection path
_ENTITY_CAT_TO_COL_PATH = {
    "Enemies":   _COL_PATH_SPAWNABLE_ENEMIES,
    "Bosses":    _COL_PATH_SPAWNABLE_ENEMIES,
    "Platforms":  _COL_PATH_SPAWNABLE_PLATFORMS,
    "Props":     _COL_PATH_SPAWNABLE_PROPS,
    "Objects":   _COL_PATH_SPAWNABLE_PROPS,
    "Interactive Objects": _COL_PATH_SPAWNABLE_INTERACTIVE,
    "Debug":     _COL_PATH_SPAWNABLE_INTERACTIVE,   # (the Spawn Objects panel shows it there)
    "Obstacles": _COL_PATH_SPAWNABLE_OBSTACLES,
    "Buttons and Doors": _COL_PATH_SPAWNABLE_BUTTONS,
    "Visuals":   _COL_PATH_SPAWNABLE_VISUALS,
    "Effects":   _COL_PATH_SPAWNABLE_EFFECTS,
    "Particles": _COL_PATH_SPAWNABLE_EFFECTS,
    "NPCs":      _COL_PATH_SPAWNABLE_NPCS,
    "Pickups":   _COL_PATH_SPAWNABLE_PICKUPS,
    "Cameras":   _COL_PATH_CAMERAS,          # Camera animation actors, with the cameras
}

# Default custom property values for level collections
_LEVEL_COL_DEFAULTS = {
    "og_is_level":          True,
    "og_level_name":        "my-level",
    "og_base_id":           10000,
    "og_level_index":       100,
    "og_bottom_height":     -20.0,
    "og_vis_nick_override": "",
    "og_sound_bank_1":      "none",
    "og_sound_bank_2":      "none",
    "og_music_bank":        "none",
    "og_mood":              "village1",
    "og_texture_source":    "village1",
    "og_actor_name_nick":   True,
    "og_include_enabled":   False,
    "og_include_text":      "",
    "og_sky_source":        "village1",
    "og_fog_override_enabled": False,
    "og_fog_color":         (0.376, 0.502, 0.627),
    "og_fog_start":         25.0,
    "og_fog_end":           200.0,
    "og_fog_max":           0.95,
    "og_fog_min":           0.10,
}


def _all_level_collections(scene):
    """Return list of top-level collections marked as levels, sorted by name."""
    result = []
    for col in scene.collection.children:
        if col.get("og_is_level", False):
            result.append(col)
    result.sort(key=lambda c: c.name)
    return result


def _active_level_col(scene):
    """Return the active level collection, or None when the file has no level."""
    levels = _all_level_collections(scene)
    if not levels:
        return None
    # Read the active_level identifier from scene props
    active_name = scene.og_props.active_level if hasattr(scene, "og_props") else ""
    for col in levels:
        if col.name == active_name:
            return col
    # active_level doesn't match any existing collection → return first
    return levels[0]


def new_empty(ctx, name, col_path, display="PLAIN_AXES", size=1.0, location=None, color=None, show_name=False):
    """A new empty in the active level's sub-collection col_path (named `name`;
    Blender adds .001 if taken: pass a free name)."""
    o = bpy.data.objects.new(name, None)
    o.empty_display_type = display
    o.empty_display_size = size
    if location is not None:
        o.location = location
    if color is not None:
        o.color = color
    o.show_name = show_name
    ctx.scene.collection.objects.link(o)          # in the scene first, then routed
    _link_object_to_sub_collection(ctx.scene, o, *col_path)
    return o


def select_only(objs, ctx=None):
    """Select only objs (an object or a list); the first becomes active."""
    ctx = ctx or bpy.context
    objs = [objs] if isinstance(objs, bpy.types.Object) else [o for o in objs if o is not None]
    for o in list(ctx.selected_objects):
        o.select_set(False)
    for o in objs:
        o.select_set(True)
    if objs:
        ctx.view_layer.objects.active = objs[0]


def frame_selected(ctx=None):
    """Frame the selection in the first 3D viewport."""
    ctx = ctx or bpy.context
    for area in (ctx.screen.areas if getattr(ctx, "screen", None) else ()):
        if area.type == "VIEW_3D":
            with ctx.temp_override(area=area, region=area.regions[-1]):
                bpy.ops.view3d.view_selected(use_all_regions=False)
            break


def clean_level_name(s) -> str:
    """A level name as the game files use it: lowercase, spaces -> dashes."""
    return str(s or "").strip().lower().replace(" ", "-")


def level_name(col) -> str:
    """The level name of a level collection (its og_level_name, else its name), cleaned."""
    return clean_level_name(col.get("og_level_name", col.name)) if col is not None else ""


def _name(o_or_name) -> str:
    return o_or_name if isinstance(o_or_name, str) else (getattr(o_or_name, "name", "") or "")


def is_waypoint(o_or_name) -> bool:
    """A path waypoint empty (<actor>_wp_NN, <actor>_wp_<path>_NN, old _wpb_)."""
    n = _name(o_or_name)
    return "_wp_" in n or "_wpb_" in n


def actor_etype(o_or_name):
    """etype of an ACTOR_<etype>_<uid> empty (or name), None for anything else
    (waypoints, other objects)."""
    # (_name / is_waypoint inline: called for every object by the level checks, thousands per redraw)
    is_str = isinstance(o_or_name, str)
    n = o_or_name if is_str else (getattr(o_or_name, "name", "") or "")
    if not n.startswith("ACTOR_") or "_wp_" in n or "_wpb_" in n:
        return None
    if not is_str and getattr(o_or_name, "type", "EMPTY") != "EMPTY":
        return None
    parts = n.split("_", 2)
    return parts[1] if len(parts) >= 3 and parts[1] else None


def is_actor(o_or_name) -> bool:
    return actor_etype(o_or_name) is not None


def active_actor_etype(ctx):
    """etype of the active object if it's an actor, else None (panel polls)."""
    return actor_etype(ctx.active_object) if ctx.active_object is not None else None


def free_object_name(prefix, n=0, width=0):
    """f"{prefix}{n}" (n zero-padded to width) with the first n not used by
    any object in the file, so a new object doesn't get Blender's ".001"."""
    while f"{prefix}{n:0{width}d}" in bpy.data.objects:
        n += 1
    return f"{prefix}{n:0{width}d}"


def next_actor_name(scene, etype, n=None, taken=(), freed=(), width=0):
    """The name a new actor of etype gets: ACTOR_<etype>_<n>, n from the number of the level's actors of that
    type (n=None; waypoints not counted), then the first number no object uses. taken: names already handed
    out (Auto Rename), freed: names about to be given up (they count as free). width: zero padding (the old
    platform names, 0003)."""
    if n is None:
        n = sum(1 for o in _level_objects(scene) if actor_etype(o) == etype)
    while True:
        name = f"ACTOR_{etype}_{n:0{width}d}"
        if name not in taken and (name in freed or name not in bpy.data.objects):
            return name
        n += 1


def spawn_uid(o):
    """Checkpoint name of a CHECKPOINT_ empty: the object name after the
    prefix, without a leading "<level vis-nick>_" (objects are named
    CHECKPOINT_<nick>_start so two levels can each have a "start"). It's
    exported as the continue point "<level>-<name>". None for other objects."""
    if o.name.startswith("CHECKPOINT_"):
        rest, dflt = o.name[11:], "start"
    else:
        return None
    head, sep, tail = rest.partition("_")
    if sep and tail:
        nicks = {_resolve_vis_nick(c) for c in _all_level_collections(bpy.context.scene)}
        if head in nicks:
            rest = tail
    return rest or dflt


def _get_actor_name_nick_live(self):
    col = _active_level_col(bpy.context.scene)
    return bool(col.get("og_actor_name_nick", True)) if col is not None else True


def _set_actor_name_nick_live(self, value):
    col = _active_level_col(bpy.context.scene)
    if col is not None:
        col["og_actor_name_nick"] = bool(value)


def actor_name_prefix(scene=None):
    """"<nick>-" when the active level's "Level nick in actor names" is on
    (default), else "". Exported actor names become <nick>-<etype>-<n> so they
    can't clash with vanilla actors (babak-1 ...) or other custom levels."""
    scene = scene or bpy.context.scene
    col = _active_level_col(scene)
    if col is None or not bool(col.get("og_actor_name_nick", True)):
        return ""
    return _resolve_vis_nick(col) + "-"


def actor_lump_name(obj_name, scene=None):
    """Exported 'name lump of an ACTOR_<etype>_<n> object (also used for every
    link that points at it)."""
    parts = obj_name.split("_", 2)
    if len(parts) < 3 or parts[0] != "ACTOR":
        return obj_name
    return f"{actor_name_prefix(scene)}{parts[1]}-{parts[2]}"


def _col_is_no_export(col):
    """A collection is left out of the level export when its "skip_export"
    custom property is on (Properties > Collection > Custom Properties, or
    Level > Collections > Disable Export)."""
    return bool(col.get("skip_export", False))


def _recursive_col_objects(col, exclude_no_export=True):
    """Return all objects in a collection and its children, deduplicated.

    If exclude_no_export=True, skips sub-collections with skip_export on.
    """
    seen = set()
    result = []
    def _walk(c):
        if exclude_no_export and _col_is_no_export(c):
            return
        for o in c.objects:
            if o.name not in seen:
                seen.add(o.name)
                result.append(o)
        for child in c.children:
            _walk(child)
    _walk(col)
    return result


def _level_objects(scene, level_col=None, exclude_no_export=True):
    """Return all objects belonging to the active level collection ([] without a level)."""
    if level_col is None:
        level_col = _active_level_col(scene)
    if level_col is None:
        return []
    return _recursive_col_objects(level_col, exclude_no_export=exclude_no_export)


def retarget_tasks(scene, old, new):
    """Custom tasks store their level's collection name: follow a rename."""
    n = 0
    for t in getattr(getattr(scene, "og_tasks", None), "tasks", ()):
        if old and t.level == old and old != new:
            t.level = new
            n += 1
    return n


def rename_sub_collections(level_col):
    """Give the level's own sub-collections (made by _ensure_sub_collection:
    they carry "skip_export") the level's current name: <name>.Geometry,
    <name>.Spawnables.Enemies ... After a rename they still had the old
    prefix, so the export made new empty ones (no geometry exported). A new
    empty one already made that way is merged into the old one. Returns how
    many were renamed."""
    prefix = str(level_col.get("og_level_name", level_col.name))
    count = 0

    def fix(parent, parent_name):
        nonlocal count
        for ch in list(parent.children):
            try:
                if "skip_export" not in ch.keys() or "." not in ch.name:
                    continue
            except ReferenceError:              # an empty duplicate merged away just before
                continue
            seg = ch.name.rsplit(".", 1)[1] if parent is not level_col else ch.name.split(".", 1)[1]
            want = f"{parent_name}.{seg}"
            if ch.name != want:
                dup = next((c for c in parent.children if c.name == want), None) or bpy.data.collections.get(want)
                if dup is not None and dup is not ch:
                    for o in list(dup.objects):          # what the wrong export put in it
                        if o.name not in ch.objects:
                            ch.objects.link(o)
                    for c in list(dup.children):
                        if c.name not in ch.children:
                            ch.children.link(c)
                    bpy.data.collections.remove(dup)
                ch.name = want
                count += 1
            fix(ch, want)
    fix(level_col, prefix)
    return count


def _is_numbered_copy(name: str, base: str) -> bool:
    """name is base with Blender's ".001" style suffix (a copy / duplicate of it)."""
    head, _, num = name.rpartition(".")
    return head == base and len(num) >= 3 and num.isdigit()


def _ensure_sub_collection(level_col, *path):
    """Find or create nested sub-collections under a level collection.

    Sub-collection names are prefixed with the level name to guarantee
    global uniqueness when multiple levels share a .blend file.

    Example: _ensure_sub_collection(level_col, "Spawnables", "Enemies")
    creates level_col > {level}.Spawnables > {level}.Spawnables.Enemies
    Returns the innermost collection.
    """
    level_name = str(level_col.get("og_level_name", level_col.name))
    current = level_col
    accumulated = ""
    for segment in path:
        # Build a globally unique name: level.Segment or level.Parent.Segment
        accumulated = f"{level_name}.{segment}" if not accumulated else f"{accumulated}.{segment}"
        unique_name = accumulated
        # (exact, else a copy's: Scene > Full Copy names the copied level's children "<name>.001" while its
        # og_level_name stays: a new collection per attach otherwise)
        child = next((c for c in current.children if c.name == unique_name), None) \
            or next((c for c in current.children if _is_numbered_copy(c.name, unique_name)), None)
        if child is None:
            child = bpy.data.collections.new(unique_name)
            child["skip_export"] = False   # visible in Custom Properties, ready to turn on
            current.children.link(child)
        current = child
    return current


def _link_object_to_sub_collection(scene, obj, *col_path):
    """Link an object into the correct sub-collection of the active level.

    Without a level, does nothing (object stays wherever Blender put it).
    Unlinks from Scene Collection root if linked there.
    """
    level_col = _active_level_col(scene)
    if level_col is None:
        return
    target = _ensure_sub_collection(level_col, *col_path)
    # Link to target if not already there
    if obj.name not in target.objects:
        target.objects.link(obj)
    # Unlink from scene root collection if present
    if obj.name in scene.collection.objects:
        scene.collection.objects.unlink(obj)
    # Unlink from any other collections that aren't in our target path
    # (Blender auto-links new objects to the active collection)
    for col in bpy.data.collections:
        if col == target:
            continue
        if obj.name in col.objects:
            col.objects.unlink(obj)


def _col_path_for_entity(etype):
    """Return the sub-collection path tuple for a given entity type: Spawnables /
    its Spawn Objects category (/ its family's folder: crates, money, eco, particles);
    a type the database doesn't know (custom GOAL types, OpenGOAL Actors tab): Custom Types."""
    if etype in _SPAWNABLE_FAMILIES:
        return _SPAWNABLE_FAMILIES[etype]
    if etype not in ENTITY_DEFS:
        return _COL_PATH_SPAWNABLE_CUSTOM
    cat = ENTITY_DEFS[etype].get("cat", "")
    return _ENTITY_CAT_TO_COL_PATH.get(cat, _COL_PATH_SPAWNABLE_PROPS)


def spawnable_family_paths():
    """The family folders (Pickups / Crates ...): an actor inside one that isn't its own is re-sorted."""
    return set(_SPAWNABLE_FAMILIES.values())


def _classify_object(obj):
    """Return the correct _COL_PATH_* tuple for an object based on name/type.

    Returns None if the object cannot be classified (e.g. unknown empty type).
    This is used by the Sort Collection Objects operator to route loose objects
    into the correct sub-collection.
    """
    name = obj.name
    otype = obj.type

    # ── Meshes → Geometry (default; any folder inside it is kept) ───────────
    # VOL_ meshes are trigger volumes — they live in Triggers, not Geometry
    # NAVMESH_ meshes live in NavMeshes
    # Preview/viz meshes (og_preview_mesh or og_waypoint_preview_mesh) are
    # unselectable viewport helpers — leave them in their Preview collection.
    if otype == "MESH":
        if obj.get("og_preview_mesh") or obj.get("og_waypoint_preview_mesh"):
            return None  # unclassifiable — leave in place
        if name.startswith("VOL_"):
            return _COL_PATH_TRIGGERS
        if name.startswith("LOADBND_"):
            return _COL_PATH_TRIGGERS
        if name.startswith("NAVMESH_") or obj.get("og_navmesh", False):
            return _COL_PATH_NAVMESHES
        return _COL_PATH_GEO

    # ── Empties by name prefix ───────────────────────────────────────────────
    if otype == "EMPTY":
        # Waypoints — must be checked before ACTOR_ since they share the prefix
        if "_wp_" in name or "_wpb_" in name:
            return _COL_PATH_WAYPOINTS

        # Actors
        if name.startswith("ACTOR_"):
            parts = name.split("_", 2)
            if len(parts) >= 3:
                etype = parts[1]
                return _col_path_for_entity(etype)
            return _COL_PATH_SPAWNABLE_PROPS

        # Checkpoint empties and their CAM anchors
        if name.startswith("CHECKPOINT_"):
            return _COL_PATH_SPAWNS

        # Sound emitters
        if name.startswith("AMBIENT_"):
            return _COL_PATH_SOUND_EMITTERS

        # Camera helpers (_ALIGN, _PIVOT, _LOOKAT) with their camera
        if name.startswith("CAMERA_"):
            return _COL_PATH_CAMERAS

        # Launcher destinations with the waypoints
        if name.startswith("DEST_"):
            return _COL_PATH_WAYPOINTS

        return None  # Unknown empty — leave in place

    # ── Curves used as paths (tagged by path_curves / Sort & Clean) ─────────
    if otype == "CURVE" and obj.get("og_path_curve"):
        return _COL_PATH_PATHS

    # ── Cameras ─────────────────────────────────────────────────────────────
    if otype == "CAMERA":
        if name.startswith("CAMERA_"):
            return _COL_PATH_CAMERAS
        return None

    return None  # Any other type — leave in place


# ── Meshes used by another feature (never moved into Geometry) ──────────────
# Sort & Clean / Move to Geometry / Unmark NavMesh only move plain level
# geometry: a mesh of the level's tree, not in one of these collections (or a
# skip_export one: ocean, preview, time-of-day, custom actors, the user's
# Disable Export folders ...), without these names / tags, not an ocean grid,
# a custom actor's mesh or a mesh parented to an actor.
_FEATURE_COL_SEGMENTS = ("Ocean", "Preview Meshes", "Time of Day", "Export As", "Custom Actors")
_FEATURE_MESH_PREFIXES = ("VOL_", "WATER_", "CPVOL_", "NAVMESH_", "LOADBND_", "OCEAN_",
                          "OG_BakeCombined", "og-camera-stub")
_FEATURE_MESH_TAGS = ("og_preview_mesh", "og_waypoint_preview_mesh", "og_navmesh", "og_vertex_export_etype",
                      "og_ca_main", "og_ca_nav")


def _feature_cols(level_col):
    """The level's collections whose meshes stay where they are (a feature's
    or skip_export, with everything inside them)."""
    out = set()

    def walk(c, inside):
        for ch in c.children:
            seg = ch.name.rsplit(".", 1)[-1]
            prot = inside or _col_is_no_export(ch) or seg in _FEATURE_COL_SEGMENTS
            if prot:
                out.add(ch)
            walk(ch, prot)
    if level_col is not None:
        walk(level_col, False)
    return out


def mesh_feature_use(obj, level_col, feature_cols=None, ignore_tags=(), level_cols=None):
    """Why obj isn't plain level geometry ("" = it is: Sort & Clean / Move to
    Geometry may put it in the level's Geometry). feature_cols: _feature_cols
    (level_col), worked out once by callers looping over many objects; level_cols: the
    level's collections holding obj (users_collection walks every collection of the file:
    slow per object), in any order (the "in <collection>" text may then name another one)."""
    if obj.type != "MESH":
        return "not a mesh"
    if obj.name.startswith(_FEATURE_MESH_PREFIXES):
        return "add-on helper (" + obj.name.split("_", 1)[0] + "_)"
    for k in _FEATURE_MESH_TAGS:
        if k not in ignore_tags and obj.get(k):
            return f"tagged {k}"
    if any(getattr(x, "grid", None) == obj for sc in bpy.data.scenes for x in getattr(sc, "og_oceans", ())):
        return "ocean map grid"
    if getattr(obj, "og_vol_links", None) is not None and len(obj.og_vol_links):
        return "volume"
    for sc in bpy.data.scenes:
        for a in getattr(sc, "og_custom_actors", ()):
            c = getattr(a, "collection", None)
            if c is not None and obj.name in c.all_objects:
                return "custom actor mesh"
    p = obj.parent
    if p is not None and (p.name.startswith("ACTOR_") or p.type == "ARMATURE"):
        return "parented to " + p.name
    if level_col is None:
        return "no level"
    if level_cols is not None:
        cols = list(level_cols)
    else:
        tree = {level_col, *level_col.children_recursive}
        cols = [c for c in obj.users_collection if c in tree]
    if not cols:
        return "outside the level"
    fc = _feature_cols(level_col) if feature_cols is None else feature_cols
    hit = next((c for c in cols if c in fc), None)
    if hit is not None:
        return "in " + hit.name
    return ""


MESH_PANELS_ALL = frozenset(("COLLISION", "NAVMESH", "EXPORT_AS"))
_MESH_PANELS: dict = {}


def mesh_panels(obj):
    """Object Settings sub-panels that apply to this mesh, by what it is (same detection as
    mesh_feature_use): plain geometry: Collision, NavMesh, Export As; a nav-mesh: NavMesh; an Export As
    mesh: Export As; a custom actor's mesh: Collision (build-actor reads it); a load boundary, volume, water,
    ocean grid, preview ...: none. Cached until something is edited (custom_actors._SGEN: not a click, a move or
    a plain mesh's geometry): drawn per redraw."""
    from .custom_actors import _SGEN
    key = (obj.as_pointer(), obj.name, _SGEN[0])
    hit = _MESH_PANELS.get(key)
    if hit is not None:
        return hit
    if len(_MESH_PANELS) > 256:
        _MESH_PANELS.clear()
    _MESH_PANELS[key] = out = _mesh_panels(obj)
    return out


def _mesh_panels(obj):
    if obj.type != "MESH":
        return frozenset()
    nm = obj.name
    if nm.startswith("NAVMESH_") or obj.get("og_navmesh"):
        return frozenset(("NAVMESH",))
    if nm.startswith(_FEATURE_MESH_PREFIXES):
        return frozenset()                                  # (boundary, volume, water, ocean, bake ...)
    if obj.get("og_preview_mesh") or obj.get("og_waypoint_preview_mesh"):
        return frozenset()
    if obj.get("og_vertex_export_etype"):
        return frozenset(("EXPORT_AS",))
    p = obj.parent
    if p is not None and p.name.startswith("ACTOR_"):
        return frozenset()                                  # (an actor's preview model)
    if getattr(obj, "og_vol_links", None) is not None and len(obj.og_vol_links):
        return frozenset()
    if any(getattr(x, "grid", None) == obj for sc in bpy.data.scenes for x in getattr(sc, "og_oceans", ())):
        return frozenset()
    for sc in bpy.data.scenes:
        for a in getattr(sc, "og_custom_actors", ()):
            c = getattr(a, "collection", None)
            if c is not None and nm in c.all_objects:
                return frozenset(("COLLISION",))
    return MESH_PANELS_ALL


def _get_level_prop(scene, key, default=None):
    """Read a property of the active level (default without a level)."""
    col = _active_level_col(scene)
    if col is not None:
        return col.get(key, _LEVEL_COL_DEFAULTS.get(key, default))
    return default


def _set_level_prop(scene, key, value):
    """Write a property of the active level (nothing without a level)."""
    col = _active_level_col(scene)
    if col is not None:
        col[key] = value
        # Keep collection name in sync with level name
        if key == "og_level_name":
            col.name = clean_level_name(value) or "unnamed-level"


# Dynamic enum callback for active_level selector
@keep_items
def _active_level_items(self, context):
    """Populate the active_level dropdown from level collections."""
    scene = context.scene if context else None
    if scene is None:
        return [("NONE", "No Levels", "", 0)]
    levels = _all_level_collections(scene)
    if not levels:
        return [("NONE", "No Levels", "", 0)]
    items = []
    for i, col in enumerate(levels):
        lname = level_name(col)
        items.append((col.name, lname, f"Switch to level '{lname}'", "SCENE_DATA", i))
    return items


def _set_blender_active_collection(context, col):
    """Set Blender's active collection in the view layer so new objects land here.

    Walks the layer_collection tree to find the matching LayerCollection.
    """
    def _find_lc(lc, target_name):
        if lc.collection.name == target_name:
            return lc
        for child in lc.children:
            found = _find_lc(child, target_name)
            if found:
                return found
        return None

    if context.view_layer:
        lc = _find_lc(context.view_layer.layer_collection, col.name)
        if lc:
            context.view_layer.active_layer_collection = lc


def _get_death_plane(self):
    col = _active_level_col(bpy.context.scene) if bpy.context else None
    if col is not None:
        return float(col.get("og_bottom_height", -20.0))
    return -20.0

def _set_death_plane(self, value):
    col = _active_level_col(bpy.context.scene) if bpy.context else None
    if col is not None:
        col["og_bottom_height"] = float(value)


# ---------------------------------------------------------------------------
# Level-index and nickname helpers
# ---------------------------------------------------------------------------

def _next_free_level_index(scene, exclude_col=None):
    """Smallest unused level index >= 100, scanning every level collection.

    `exclude_col` lets callers ignore a specific collection — needed by the
    Edit flow so a level's own current index doesn't appear "in use" to itself.
    """
    used = set()
    for c in _all_level_collections(scene):
        if exclude_col is not None and c.name == exclude_col.name:
            continue
        idx = c.get("og_level_index", None)
        if isinstance(idx, int) and idx > 0:
            used.add(idx)
    try:                                       # (and the rest of the project: og-project.jsonc)
        from .project_file import _others_safe
        used |= set(_others_safe(scene)["indexes"])
    except Exception:
        pass
    i = 100
    while i in used:
        i += 1
    return i


def _level_index_in_use(scene, idx, exclude_col=None):
    """True if another level collection already uses `idx`."""
    for c in _all_level_collections(scene):
        if exclude_col is not None and c.name == exclude_col.name:
            continue
        if int(c.get("og_level_index", -1)) == int(idx):
            return True
    try:                                       # another .blend's level (og-project.jsonc)
        from .project_file import _others_safe
        own = level_name(exclude_col) if exclude_col is not None else None
        o = _others_safe(scene)["indexes"].get(int(idx))
        if o is not None and o != own:
            return True
    except Exception:
        pass
    return False


def _resolve_vis_nick(col):
    """Effective 3-letter vis nickname for a level collection.

    Uses og_vis_nick_override if set, else derives from og_level_name.
    """
    override = str(col.get("og_vis_nick_override", "") or "").strip().lower()
    if override:
        return override
    name = level_name(col)
    return name.replace("-", "")[:3].lower()


def renick_checkpoints(col, old_nick):
    """The level's nickname changed: its CHECKPOINT_<old>_x objects become CHECKPOINT_<new>_x (else they were no
    longer seen as its "start" / continue points), links to them follow. Returns how many were renamed."""
    new = _resolve_vis_nick(col)
    if not old_nick or new == old_nick:
        return 0
    pre_o, pre_n = f"CHECKPOINT_{old_nick}_", f"CHECKPOINT_{new}_"
    moves = {}
    for o in list(col.all_objects):
        if not o.name.startswith(pre_o) or o.name.endswith("_CAM"):
            continue                            # (the _CAM anchors follow their checkpoint)
        want = pre_n + o.name[len(pre_o):]
        if want in bpy.data.objects:            # (taken: left as it is)
            continue
        moves[o] = want
    from .actor_rename import rename_objects
    done, _w = rename_objects(moves)            # (links, _CAM anchors and the other name references follow)
    return sum(1 for v in done.values() if v.startswith(pre_n))


def _vis_nick_in_use(scene, nick, exclude_col=None):
    """True if another level collection already resolves to the same nickname."""
    nick_clean = str(nick or "").strip().lower()
    if not nick_clean:
        return False
    for c in _all_level_collections(scene):
        if exclude_col is not None and c.name == exclude_col.name:
            continue
        if _resolve_vis_nick(c) == nick_clean:
            return True
    try:                                   # another .blend's level (og-project.jsonc)
        from .project_file import _others_safe
        own = level_name(exclude_col) if exclude_col is not None else None
        o = _others_safe(scene)["nicks"].get(nick_clean)
        if o is not None and o != own:
            return True
    except Exception:
        pass
    return False


def _suggest_unique_vis_nick(scene, base_name, exclude_col=None):
    """Suggest a unique 3-char nickname seeded from base_name.

    Tries the plain 3-char trim first. If taken, replaces the last char with
    0..9 to find a free slot. Falls back to the plain trim if nothing is free
    (caller should still validate).
    """
    plain = str(base_name or "").replace("-", "")[:3].lower()
    if not plain:
        plain = "lvl"
    if not _vis_nick_in_use(scene, plain, exclude_col=exclude_col):
        return plain
    stem = plain[:2] if len(plain) >= 2 else plain
    for d in range(0, 10):
        candidate = (stem + str(d))[:3]
        if not _vis_nick_in_use(scene, candidate, exclude_col=exclude_col):
            return candidate
    return plain



# ---------------------------------------------------------------------------
# Live get/set proxies for the Settings subpanel
# ---------------------------------------------------------------------------

def _get_level_name_live(self):
    col = _active_level_col(bpy.context.scene) if bpy.context else None
    if col is not None:
        return level_name(col)
    return ""

def _set_level_name_live(self, value):
    col = _active_level_col(bpy.context.scene) if bpy.context else None
    if col is None:
        return
    clean = clean_level_name(value)
    if not clean:
        return  # Refuse to blank the name
    clean = clean[:10]  # Silent cap; subpanel shows a warning if over
    import re as _re
    from .operators.level import _vanilla_level_names
    if (not _re.fullmatch(r"[a-z][a-z0-9-]*", clean) or clean in _vanilla_level_names()
            or any(c is not col and level_name(c) == clean for c in _all_level_collections(bpy.context.scene))
            or (clean in bpy.data.collections and bpy.data.collections[clean] is not col)):
        return  # Refused: bad characters, a game level's name, or another level's / collection's name
    old = col.name
    old_nick = _resolve_vis_nick(col)
    col["og_level_name"] = clean
    col.name = clean
    renick_checkpoints(col, old_nick)
    rename_sub_collections(col)
    retarget_tasks(bpy.context.scene, old, col.name)
    try:
        bpy.context.scene.og_props.active_level = col.name
    except Exception:
        pass


def _get_base_id_live(self):
    col = _active_level_col(bpy.context.scene) if bpy.context else None
    if col is not None:
        return int(col.get("og_base_id", 10000))
    return 10000

def _set_base_id_live(self, value):
    col = _active_level_col(bpy.context.scene) if bpy.context else None
    if col is not None:
        from .actor_ids import BASE_ID_MIN, BASE_ID_MAX
        col["og_base_id"] = max(BASE_ID_MIN, min(BASE_ID_MAX, int(value)))
        from .required import mark_dirty
        mark_dirty()                # (the level's actor id warning)


def _get_level_index_live(self):
    col = _active_level_col(bpy.context.scene) if bpy.context else None
    if col is not None:
        return int(col.get("og_level_index", 100))
    return 100

def _set_level_index_live(self, value):
    col = _active_level_col(bpy.context.scene) if bpy.context else None
    if col is not None:
        col["og_level_index"] = max(1, min(10000, int(value)))


def _get_vis_nick_live(self):
    col = _active_level_col(bpy.context.scene) if bpy.context else None
    if col is not None:
        return str(col.get("og_vis_nick_override", "") or "")
    return ""

def _set_vis_nick_live(self, value):
    col = _active_level_col(bpy.context.scene) if bpy.context else None
    if col is not None:
        clean = str(value).strip().lower()[:3]
        old = _resolve_vis_nick(col)
        col["og_vis_nick_override"] = clean
        renick_checkpoints(col, old)


def _get_include_enabled_live(self):
    col = _active_level_col(bpy.context.scene) if bpy.context else None
    return bool(col.get("og_include_enabled", False)) if col is not None else False

def _set_include_enabled_live(self, value):
    col = _active_level_col(bpy.context.scene) if bpy.context else None
    if col is not None:
        col["og_include_enabled"] = bool(value)


def _get_include_text_live(self):
    col = _active_level_col(bpy.context.scene) if bpy.context else None
    return str(col.get("og_include_text", "") or "") if col is not None else ""

def _set_include_text_live(self, value):
    col = _active_level_col(bpy.context.scene) if bpy.context else None
    if col is not None:
        col["og_include_text"] = str(value)
        # A freshly made (empty) text gets the commented template right away.
        txt = bpy.data.texts.get(str(value)) if value else None
        if txt is not None and not txt.as_string().strip():
            from .export.includes import TEMPLATE
            txt.from_string(TEMPLATE)
            txt.use_fake_user = True


def _on_active_level_changed(self, context):
    """Called when active_level enum changes — sync Blender's active collection."""
    col = _active_level_col(context.scene)
    if col is not None:
        _set_blender_active_collection(context, col)
        # Pull the active collection's lighting values into scene props so the
        # Lighting panel reflects the level we just switched to.  Reading uses
        # _LEVEL_COL_DEFAULTS so collections that pre-date the lighting feature
        # come up with sensible defaults.  setattr will re-fire the per-prop
        # update callback once with the same value -- harmless one-shot.
        props = context.scene.og_props
        if hasattr(props, "mood"):
            mood_val = col.get("og_mood", _LEVEL_COL_DEFAULTS["og_mood"])
            try:
                setattr(props, "mood", mood_val)
            except Exception:
                pass
        # Fog override — same pattern, six values to sync
        for attr, key in (
            ("fog_override_enabled", "og_fog_override_enabled"),
            ("fog_color",            "og_fog_color"),
            ("fog_start",            "og_fog_start"),
            ("fog_end",              "og_fog_end"),
            ("fog_max",              "og_fog_max"),
            ("fog_min",              "og_fog_min"),
        ):
            if not hasattr(props, attr):
                continue
            val = col.get(key, _LEVEL_COL_DEFAULTS[key])
            if attr == "fog_override_enabled":
                val = bool(val)
            elif attr == "fog_color":
                # IDProperty arrays come back as IDPropertyArray — coerce to tuple
                val = tuple(val)
            else:
                val = float(val)
            try:
                setattr(props, attr, val)
            except Exception:
                pass


def _on_mood_changed(self, context):
    """Mood EnumProperty update callback: persist into active level collection."""
    col = _active_level_col(context.scene)
    if col is not None:
        col["og_mood"] = self.mood


def _get_sky_source_live(self):
    """EnumProperty get: index of the active level's og_sky_source."""
    col = _active_level_col(bpy.context.scene) if bpy.context else None
    val = str(col.get("og_sky_source", "village1")) if col is not None else "village1"
    return SKY_SOURCE_VALUES.index(val) if val in SKY_SOURCE_VALUES else 0


def _set_sky_source_live(self, value):
    col = _active_level_col(bpy.context.scene) if bpy.context else None
    if col is not None and 0 <= value < len(SKY_SOURCE_VALUES):
        col["og_sky_source"] = SKY_SOURCE_VALUES[value]


def _get_texture_source_live(self):
    """EnumProperty get: index of the active level's og_texture_source."""
    col = _active_level_col(bpy.context.scene) if bpy.context else None
    val = str(col.get("og_texture_source", "village1")) if col is not None else "village1"
    try:
        return TEXTURE_SOURCE_VALUES.index(val)
    except ValueError:
        return TEXTURE_SOURCE_VALUES.index("village1")

def _set_texture_source_live(self, value):
    """EnumProperty set: persist the chosen source into the active level."""
    col = _active_level_col(bpy.context.scene) if bpy.context else None
    if col is not None and 0 <= value < len(TEXTURE_SOURCE_VALUES):
        col["og_texture_source"] = TEXTURE_SOURCE_VALUES[value]


def _on_fog_override_changed(self, context):
    """Update callback shared by all six fog-override props.  Persists every
    fog-related value into the active level collection on every change.
    Fired by toggle, color picker, start/end/max/min sliders alike."""
    col = _active_level_col(context.scene)
    if col is None:
        return
    col["og_fog_override_enabled"] = bool(self.fog_override_enabled)
    col["og_fog_color"]            = tuple(self.fog_color)
    col["og_fog_start"]            = float(self.fog_start)
    col["og_fog_end"]              = float(self.fog_end)
    col["og_fog_max"]              = float(self.fog_max)
    col["og_fog_min"]              = float(self.fog_min)

