# ---------------------------------------------------------------------------
# spawn_items.py — OpenGOAL Level Tools
#
# Unified spawnable index — single source of truth for what can be placed
# via the Spawn panel.
#
# Items come from two sources:
#   - ENTITY_DEFS (entities defined in jak1_game_database.jsonc)
#   - Hard-coded synthetic items (player spawn, checkpoint, camera, etc.)
#
# The index (dict keyed by spawn_id) is built once at addon register and
# cached at module level. The Spawn panel's UIList reads from a per-scene
# CollectionProperty (OGSpawnListRow) whose spawn_id values reference this
# dict, allowing draw_item / filter_items to look up full SpawnItem metadata
# without storing it on every row.
# ---------------------------------------------------------------------------

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import bpy
from bpy.app.handlers import persistent

from . import db as _db
from .data import ENTITY_DEFS, ENTITY_WIKI


# ---------------------------------------------------------------------------
# Tile categories — the 15 tiles shown in the picker grid (order matters)
# ---------------------------------------------------------------------------
TILE_CATEGORIES = (
    "Enemies",
    "Platforms",
    "Interactive Objects",
    "Obstacles",
    "Buttons and Doors",
    "Visuals",
    "NPCs",
    "Pickups",
    "Effects",
    "Volumes",
    "Triggers",
    "Level Flow",
    "Cameras",
    "Custom Types",
    "Favorites",
)

# DB category (ENTITY_DEFS info["cat"]) → tile category
DB_CAT_TO_TILE = {
    "Enemies":             "Enemies",
    "Bosses":              "Enemies",
    "Platforms":           "Platforms",
    "Interactive Objects": "Interactive Objects",
    "Debug":               "Interactive Objects",
    "Obstacles":           "Obstacles",
    "Buttons and Doors":   "Buttons and Doors",
    "Visuals":             "Visuals",
    "Particles":           "Effects",
    "Effects":             "Effects",
    "NPCs":                "NPCs",
    "Pickups":             "Pickups",
    "Cameras":             "Cameras",
}

# Tile category → BoolProperty attribute name on OGProperties
CATEGORY_TO_PROP = {
    "Enemies":             "cat_enemies",
    "Platforms":           "cat_platforms",
    "Interactive Objects": "cat_interactive",
    "Obstacles":           "cat_obstacles",
    "Buttons and Doors":   "cat_buttons_doors",
    "Visuals":             "cat_visuals",
    "NPCs":                "cat_npcs",
    "Pickups":             "cat_pickups",
    "Effects":             "cat_audio",
    "Volumes":             "cat_volumes",
    "Triggers":            "cat_triggers",
    "Level Flow":          "cat_flow",
    "Cameras":             "cat_cameras",
    "Custom Types":        "cat_custom",
    "Favorites":           "cat_favorites",
}

# Tile category → Blender icon shown on the tile button
CATEGORY_ICONS = {
    "Enemies":             "MOD_ARMATURE",
    "Platforms":           "MESH_PLANE",
    "Interactive Objects": "PACKAGE",
    "Obstacles":           "MOD_TRIANGULATE",
    "Buttons and Doors":   "EVENT_RETURN",
    "Visuals":             "BRUSH_DATA",
    "NPCs":                "USER",
    "Pickups":             "OUTLINER_OB_LIGHT",
    "Effects":             "OUTLINER_OB_SPEAKER",
    "Volumes":             "MOD_FLUIDSIM",
    "Triggers":            "MESH_CUBE",
    "Level Flow":          "PLAY",
    "Cameras":             "CAMERA_DATA",
    "Custom Types":        "SCRIPT",
    "Favorites":           "SOLO_ON",
}


# ---------------------------------------------------------------------------
# SpawnItem — one placeable thing
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class SpawnItem:
    """A single placeable item in the unified picker.

    For entity items (sourced from ENTITY_DEFS) the etype is set; for
    synthetic items (player spawn, checkpoint, etc.) it's None.

    pre_spawn_fields is a tuple of field IDs the dynamic settings area
    should render between the list and the spawn button. Each field ID
    maps to a draw function in panels/spawn.py.

    op_kwargs is a tuple of (key, value) pairs passed to the underlying
    operator. Used to pass e.g. source_prop="entity_type" to og.spawn_entity.
    """
    spawn_id: str
    label: str
    category: str
    art_group: Optional[str] = None
    tpage_group: Optional[str] = None
    description: str = ""
    operator: str = "og.spawn_entity"
    op_kwargs: tuple = ()
    pre_spawn_fields: tuple = ()
    needs_target_sel: bool = False
    icon: str = "EMPTY_DATA"
    etype: Optional[str] = None
    # special items whose pre-spawn "variant" list comes from this etype's
    # variant field (Water Anim looks) without selecting it as an entity
    variant_etype: Optional[str] = None


# ---------------------------------------------------------------------------
# Synthetic items — not derived from ENTITY_DEFS
# ---------------------------------------------------------------------------
_SYNTHETIC_ITEMS: tuple[SpawnItem, ...] = (
    SpawnItem(
        spawn_id="special:checkpoint",
        label="Checkpoint",
        category="Level Flow",
        description="Continue point (where Jak spawns / respawns). The level's first "
                    "one is \"start\" (Build & Play spawns there). Trigger option: "
                    "becomes the checkpoint when Jak enters it.",
        operator="og.spawn_checkpoint",
        icon="EMPTY_SINGLE_ARROW",
    ),
    SpawnItem(
        spawn_id="special:hint",
        label="Hint",
        category="Level Flow",
        description="A text shown at the top of the screen when the camera gets close "
                    "(once per save). Commands can check a task's stage first and "
                    "close task stages when it shows.",
        operator="og.spawn_hint",
        icon="QUESTION",
    ),
    SpawnItem(
        spawn_id="special:load_boundary",
        label="Load Boundary",
        category="Level Flow",
        description="A plane the player/camera crosses to load, display, or vis "
                    "levels (or set a checkpoint). Draw an edge/polyline for a "
                    "vertical wall, or a flat face with the Closed flag for an "
                    "area. Configure forward/backward commands in Object Settings.",
        operator="og.spawn_load_boundary",
        icon="MOD_EDGESPLIT",
    ),
    SpawnItem(
        spawn_id="special:camera",
        label="Camera",
        category="Cameras",
        description="A standalone camera, at the 3D cursor or the viewport's "
                    "view (Spawn at). After "
                    "spawn, configure mode / FOV / look-at and link to a "
                    "trigger volume via the Object Settings panel.\n"
                    "\n"
                    "Tip: to add a camera tied to a SPAWN_/CHECKPOINT_ "
                    "respawn point, select that empty first and use the "
                    "'Add Camera' button under Object Settings.",
        operator="og.spawn_camera",
        pre_spawn_fields=("camera_spawn",),
        icon="CAMERA_DATA",
    ),
    SpawnItem(
        spawn_id="special:trigger_volume",
        label="Trigger volume",
        category="Triggers",
        description="A box mesh that fires when the player enters its "
                    "bounds. After spawn, scale it to cover the area you "
                    "want, then link it to a target (camera, checkpoint, "
                    "enemy) via the Object Settings panel.",
        operator="og.spawn_volume",
        icon="MESH_CUBE",
    ),
    SpawnItem(
        spawn_id="special:water_volume",
        label="Water volume",
        category="Volumes",
        description="Water actor (swim / wade). Add or link its area in its "
                    "Volume panel; the surface height is set per object.",
        operator="og.add_water_volume",
        icon="MOD_FLUIDSIM",
    ),
    SpawnItem(
        spawn_id="special:water_anim",
        label="Water Anim",
        category="Volumes",
        description="Water with a vanilla look (mesh + ripples) or none. Other "
                    "actors can use it as their water surface (ogre isles / steps "
                    "float on it, square platforms splash in it).",
        operator="og.add_water_volume",
        op_kwargs=(("etype", "water-anim"),),
        pre_spawn_fields=("variant",),
        variant_etype="water-anim",
        icon="MOD_OCEAN",
    ),
    SpawnItem(
        spawn_id="special:music_zone",
        label="Music zone",
        category="Effects",
        description="Ambient music trigger. Uses the bank / flava / priority / "
                    "radius fields as defaults.",
        operator="og.add_music_zone",
        pre_spawn_fields=("music_bank", "music_flava", "music_priority",
                          "music_radius"),
        icon="PLAY_SOUND",
    ),
    SpawnItem(
        spawn_id="special:sound_emitter",
        label="Sound emitter",
        category="Effects",
        description="Point sound source. Pick a sound + default radius below; "
                    "an emitter is added at the 3D cursor.",
        operator="og.add_sound_emitter",
        pre_spawn_fields=("sfx_sound", "ambient_radius"),
        icon="OUTLINER_OB_SPEAKER",
    ),
    SpawnItem(
        spawn_id="special:custom_type",
        label="Custom type",
        category="Custom Types",
        description="Custom GOAL deftype. Enter the deftype name (must match "
                    "obs.gc exactly). After spawn, write the type + states in "
                    "a GOAL code block via the Object Settings panel.",
        operator="og.spawn_custom_type",
        pre_spawn_fields=("custom_name",),
        icon="SCRIPT",
    ),
)


# ---------------------------------------------------------------------------
# Index construction
# ---------------------------------------------------------------------------
def _icon_for_shape(shape: str) -> str:
    """Map ENTITY_DEFS info["shape"] to a Blender icon name."""
    return {
        "CUBE":       "MESH_CUBE",
        "SPHERE":     "MESH_UVSPHERE",
        "CONE":       "MESH_CONE",
        "PLAIN_AXES": "EMPTY_AXIS",
    }.get(shape, "EMPTY_DATA")


def build_spawn_index() -> dict[str, SpawnItem]:
    """Build the full spawn index. Called once at addon register.

    Returns a dict keyed by spawn_id. Insertion order: entity items first
    (ENTITY_DEFS iteration order), then synthetic items.
    """
    idx: dict[str, SpawnItem] = {}

    for etype, info in ENTITY_DEFS.items():
        db_cat = info.get("cat")
        if not db_cat:
            continue
        if db_cat == "Hidden":
            continue
        # Any DB category gets a tile: a known mapping, a tile of the same name
        # (e.g. "Volumes"), or "Custom Types" — never silently dropped, so
        # actors added to the database always show up in the picker.
        tile = DB_CAT_TO_TILE.get(db_cat) or (
            db_cat if db_cat in TILE_CATEGORIES else "Custom Types")

        pre_fields: list[str] = []
        if _db.actor_has_variant(etype):
            pre_fields.append("variant")
        if _db.needs_navmesh(etype):
            pre_fields.append("nav_info")

        idx[f"entity:{etype}"] = SpawnItem(
            spawn_id=f"entity:{etype}",
            label=info.get("label", etype),
            category=tile,
            art_group=(info.get("ag")[0] if isinstance(info.get("ag"), list) else info.get("ag")),
            tpage_group=info.get("tpage_group"),
            description=ENTITY_WIKI.get(etype, {}).get("desc", "") or "",
            operator="og.spawn_entity",
            op_kwargs=(("source_prop", "entity_type"),),
            pre_spawn_fields=tuple(pre_fields),
            icon=_icon_for_shape(info.get("shape", "")),
            etype=etype,
        )

    for item in _SYNTHETIC_ITEMS:
        idx[item.spawn_id] = item

    return idx


# Module-level cache — built lazily on first access.
SPAWN_INDEX: dict[str, SpawnItem] = {}


def get_spawn_index() -> dict[str, SpawnItem]:
    """Return the (lazily-built) spawn index, with the scene's custom actors (OpenGOAL Actors tab)
    at the end of Custom Types."""
    global SPAWN_INDEX
    if not SPAWN_INDEX:
        SPAWN_INDEX = build_spawn_index()
    extra = _custom_actor_items()
    if not extra:
        return SPAWN_INDEX
    key = (tuple(extra), _CA_ITEMS.get("key"))     # (an item's variants changed: rebuilt too)
    if _WITH_CUSTOM.get("key") != key or _WITH_CUSTOM.get("base") is not SPAWN_INDEX:
        merged = dict(SPAWN_INDEX)
        merged.update(extra)
        _WITH_CUSTOM.update(key=key, base=SPAWN_INDEX, index=merged)
    return _WITH_CUSTOM["index"]


_WITH_CUSTOM: dict = {}
_CA_ITEMS: dict = {}


def _custom_actor_items() -> dict:
    """{"custom_actor:<name>": SpawnItem} for the scene's placeable custom actors (cached per names)."""
    sc = getattr(bpy.context, "scene", None)
    acts = getattr(sc, "og_custom_actors", None)
    if not acts:
        return {}
    from .custom_actors import clean, TEMPLATE_ICONS, TEMPLATES, variant_names
    key = tuple((clean(a.name), a.template, tuple(variant_names(a))) for a in acts
                if clean(a.name) and a.template not in ("camera", "cell"))
    if _CA_ITEMS.get("key") != key:
        labels = {t[0]: t[1] for t in TEMPLATES}
        _CA_ITEMS["key"] = key
        # (variants: Spawn Objects' Variant list before placing, from its Variant field: variant_etype)
        _CA_ITEMS["items"] = {
            f"custom_actor:{n}": SpawnItem(
                spawn_id=f"custom_actor:{n}", label=n, category="Custom Types",
                description=f"Custom actor ({labels.get(t, t)}) from the OpenGOAL Actors tab. Export it there "
                            "before building the level." + (f" Variants: {', '.join(vs)}" if vs else ""),
                operator="og.ca_place", op_kwargs=(("name", n),), icon=TEMPLATE_ICONS.get(t, "OBJECT_DATA"),
                pre_spawn_fields=("variant",) if vs else (), variant_etype=n if vs else None)
            for n, t, vs in key}
    return _CA_ITEMS["items"]


# ---------------------------------------------------------------------------
# Row tooltips (hovering a Spawn Objects row's name: og.spawn_list_pick's description)
# ---------------------------------------------------------------------------
_TOOLTIPS: dict = {"gen": 0, "marker": None, "tips": {}}


def _db_gen() -> int:
    """A database generation: goes up after db.reload() / db.invalidate() (they clear db._CACHE, and with it the
    marker kept there), so a tooltip never outlives the database it was made from (no id(): a freed dict's
    address can be reused)."""
    c = getattr(_db, "_CACHE", None)
    if c is None:
        return 0
    m = c.get("spawn_tooltip_marker")
    if m is None or m is not _TOOLTIPS["marker"]:
        m = c.setdefault("spawn_tooltip_marker", {})
        _TOOLTIPS["marker"] = m
        _TOOLTIPS["gen"] += 1
        _TOOLTIPS["tips"] = {}
    return _TOOLTIPS["gen"]


def spawn_item_etype(item) -> Optional[str]:
    """The actor type an item places: its etype, or the one its operator is given (Water Anim: water-anim)."""
    return getattr(item, "etype", None) or dict(getattr(item, "op_kwargs", ()) or ()).get("etype")


def _entity_tooltip(etype: str) -> str:
    from .data import GAME_GD_FILES
    rec = _db.find_actor(etype) or {}
    lines = [etype]
    code = _db.code_files(rec)
    lines.append("Code: " + (", ".join(f + (" (GAME.CGO)" if f in GAME_GD_FILES else "") for f in code)
                             if code else "none (engine / always loaded)"))
    ags = [a for a in _db._names(rec.get("art_group")) if a]
    ags += [a for a in _db._names(rec.get("extra_art_groups")) if a not in ags]
    lines.append("Art groups: " + (", ".join(ags) if ags else "none"))
    cms = _db.actor_custom_models(etype)
    if cms:
        lines.append("Custom models: " + ", ".join(cms))
    if _db.actor_has_variant(etype):
        ch = _db.variant_choices(etype)
        f = _db.variant_field(etype) or {}
        own = any(("code" in c or "art_group" in c or "custom_model" in c) for c in ch)
        lines.append(f"Variants: {len(ch)}" + (f" ({f['label']})" if f.get("label") else "")
                     + ("; some load their own code / art groups" if own else ""))
    return "\n".join(lines)


def spawn_item_tooltip(spawn_id: str) -> str:
    """A Spawn Objects row's hover text: the etype on top, the code / art group files it loads, its variants.
    Computed on hover only, cached per item (entity items: per etype and database)."""
    item = get_spawn_index().get(spawn_id)
    if item is None:
        return ""
    gen = _db_gen()
    tips = _TOOLTIPS["tips"]
    key = (spawn_id, gen, item.etype, item.label, item.description)
    tip = tips.get(key)
    if tip is None:
        et = spawn_item_etype(item)
        if item.etype:
            tip = _entity_tooltip(item.etype)
        elif spawn_id.startswith("custom_actor:"):
            tip = f"{item.label} (custom actor)\n{item.description}"
        else:
            tip = (f"{et}\n" if et else "") + f"{item.label}: add-on item\n{item.description}"
            if et and _db.actor_has_variant(et):
                tip += f"\nVariants: {len(_db.variant_choices(et))}"
        if len(tips) > 2000:
            tips.clear()
        tips[key] = tip
    return tip


# ---------------------------------------------------------------------------
# Convenience helpers used by the panel and operators
# ---------------------------------------------------------------------------
def get_active_categories(props) -> set[str]:
    """Return the set of currently-active tile category names.

    Empty set means "no filter" → show everything. Full set is functionally
    identical: filter_items treats both as pass-through.
    """
    return {
        cat for cat, prop_name in CATEGORY_TO_PROP.items()
        if getattr(props, prop_name, False)
    }


def is_favorited(scene, spawn_id: str) -> bool:
    """True if spawn_id is in this scene's favorites collection."""
    props = getattr(scene, "og_props", None)
    if props is None:
        return False
    favs = getattr(props, "spawn_favorites", None)
    if favs is None:
        return False
    return any(f.spawn_id == spawn_id for f in favs)


def toggle_favorite(scene, spawn_id: str) -> bool:
    """Add or remove spawn_id from the favorites collection.

    Returns True if the item is now favorited, False if it was un-favorited.
    """
    favs = scene.og_props.spawn_favorites
    for i, f in enumerate(favs):
        if f.spawn_id == spawn_id:
            favs.remove(i)
            return False
    new = favs.add()
    new.spawn_id = spawn_id
    return True


def get_selected_spawn_item(scene) -> Optional[SpawnItem]:
    """Return the currently-highlighted SpawnItem from the UIList, or None.

    Reads scene.og_props.spawn_list_index → spawn_list_items[idx].spawn_id →
    SPAWN_INDEX[spawn_id]. Returns None if no valid selection.
    """
    props = scene.og_props
    idx = props.spawn_list_index
    rows = props.spawn_list_items
    if idx < 0 or idx >= len(rows):
        return None
    return get_spawn_index().get(rows[idx].spawn_id)


def count_filtered(scene) -> tuple[int, int]:
    """Return (visible_count, total_count) accounting for category and
    favorites filters. Does NOT include the UIList's native search-text
    filter — that's per-UIList-instance state not visible from a panel
    draw() context. Used by the panel header to show an "X of N" hint."""
    props = scene.og_props
    total = len(props.spawn_list_items)
    active_cats = get_active_categories(props)
    if not active_cats:
        return total, total
    favorites_only = "Favorites" in active_cats
    regular_cats = active_cats - {"Favorites"}
    index = get_spawn_index()
    visible = 0
    for row in props.spawn_list_items:
        sp = index.get(row.spawn_id)
        if sp is None:
            continue
        if favorites_only and not is_favorited(scene, row.spawn_id):
            continue
        if regular_cats and sp.category not in regular_cats:
            continue
        visible += 1
    return visible, total


# ---------------------------------------------------------------------------
# Scene population — handler + helpers
# ---------------------------------------------------------------------------
def populate_spawn_list(scene) -> None:
    """Fill scene.og_props.spawn_list_items from SPAWN_INDEX. Idempotent —
    skips work if the collection already holds exactly the index's ids (the
    list is saved in the .blend; same size alone isn't enough when actors
    were swapped in the DB).

    Called:
      - At addon register for the current scene
      - From the load_post handler for every loaded scene
    """
    props = getattr(scene, "og_props", None)
    if props is None:
        return
    index = get_spawn_index()
    if [r.spawn_id for r in props.spawn_list_items] == list(index.keys()):
        return   # already current
    props.spawn_list_items.clear()
    for spawn_id in index.keys():
        row = props.spawn_list_items.add()
        row.spawn_id = spawn_id


@persistent
def _on_load_post(_dummy):
    """Handler: re-populate every scene's spawn list after blend file load."""
    for scene in bpy.data.scenes:
        populate_spawn_list(scene)


def register_handlers() -> None:
    """Register load_post handler. Idempotent — won't double-register."""
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)


def unregister_handlers() -> None:
    """Remove load_post handler. Safe to call if not registered."""
    if _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
