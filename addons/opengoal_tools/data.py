# ---------------------------------------------------------------------------
# data.py — OpenGOAL Level Tools
# Tables built at import time from db.py (jak1_game_database.jsonc):
# ENTITY_DEFS, LEVEL_BANKS, ALL_SFX_ITEMS, the spawn enums, etc.
#
# No bpy imports here — safe to import anywhere.
# ---------------------------------------------------------------------------
from __future__ import annotations

from . import db as _db


# ═══════════════════════════════════════════════════════════════════════════
# PAT ENUMS
# ═══════════════════════════════════════════════════════════════════════════
_pat = _db.pat()
pat_surfaces = [(s["id"], s["label"], "", s["value"]) for s in _pat["surfaces"]]
pat_events   = [(e["id"], e["label"], "", e["value"]) for e in _pat["events"]]
pat_modes    = [(m["id"], m["label"], "", m["value"]) for m in _pat["modes"]]


# ═══════════════════════════════════════════════════════════════════════════
# ENTITY_DEFS — reconstructed from db.actors()
# ═══════════════════════════════════════════════════════════════════════════
def _entity_info_from_actor(a: dict) -> dict:
    """Build the ENTITY_DEFS entry of one Actor record."""
    info: dict = {"label": a["label"], "cat": a["category"]}
    if a.get("art_group"):    info["ag"] = a["art_group"]
    # extra_art_groups: art groups Jak/target needs bundled with the level
    # when this entity is present (e.g. swingpole requires eichar-pole+0-ag
    # because target-pole-cycle plays eichar-pole-cycle-ja). Vanilla DGOs
    # bundle these directly; custom levels need the same treatment or the
    # target's animation symbols don't link and evaluate-joint-control fires
    # "dummy-19 bad" / process-drawable-art-error.
    if a.get("extra_art_groups"): info["extras_ag"] = list(a["extra_art_groups"])
    if a.get("tpage_group"):  info["tpage_group"] = a["tpage_group"]
    if a.get("glb"):          info["glb"] = a["glb"]
    info["shape"] = a.get("shape", "SPHERE")               # empty display type; SPHERE unless set
    if a.get("is_prop"):      info["is_prop"] = True
    info["nav_safe"] = _db.is_nav_safe(a["etype"])          # nav-mesh "fallback-sphere"
    parent = a.get("parent", "prop")
    info["ai_type"] = "prop" if parent == "eco-collectable" else parent
    # Runtime-required flags — read from top-level actor record, NOT from links
    # (links are UI-availability; top-level is the old-schema runtime flag).
    info["needs_path"]  = _db.needs_path(a["etype"])     # path panel "required"
    info["needs_pathb"] = _db.needs_pathb(a["etype"])
    info["needs_sync"]  = _db.needs_sync(a["etype"])     # "sync" panel
    info["needs_notice_dist"] = bool(a.get("needs_notice_dist"))
    info["requires_navmesh"]  = _db.uses_navmesh(a["etype"])   # "nav-mesh" panel
    return info


ENTITY_DEFS: dict[str, dict] = {
    a["etype"]: _entity_info_from_actor(a) for a in _db.actors()
}


# ═══════════════════════════════════════════════════════════════════════════
# CRATE_ITEMS + CRATE_PICKUP_ITEMS
# ═══════════════════════════════════════════════════════════════════════════
CRATE_ITEMS = [(t["id"], t["label"], "", 0, i) for i, t in enumerate(_db.crate_types())]
CRATE_PICKUP_ITEMS = [
    (p["id"], p["label"], p["engine_string"], p["icon"], p["supports_multi_amount"])
    for p in _db.crate_pickups()
]


# ═══════════════════════════════════════════════════════════════════════════
# ENTITY_WIKI — images were dropped per user decision; descriptions retained.
# Includes orphan wiki entries (etypes with wiki text but not in ENTITY_DEFS).
# ═══════════════════════════════════════════════════════════════════════════
ENTITY_WIKI: dict[str, dict] = {}
for _a in _db.actors():
    if _a.get("description"):
        ENTITY_WIKI[_a["etype"]] = {"img": None, "desc": _a["description"]}
for _a in _db.orphan_etypes():
    if _a.get("description"):
        ENTITY_WIKI[_a["etype"]] = {"img": None, "desc": _a["description"]}


# ═══════════════════════════════════════════════════════════════════════════
# ENUM BUILDERS (unchanged from the old data.py — read from ENTITY_DEFS above)
# ═══════════════════════════════════════════════════════════════════════════
def _build_entity_enum():
    TPAGE_GROUP_ORDER = ["Beach", "Jungle", "Swamp", "Snow", "Sunken", "Ogre",
                         "Misty", "Maincave", "Robocave", "Rolling", "Lavatube", "Firecanyon",
                         "Village1", "Village2", "Village3", "Training", "Final"]
    cats: dict = {}
    for etype, info in ENTITY_DEFS.items():
        cat = info["cat"]
        cats.setdefault(cat, []).append((etype, info))
    order = ["Enemies", "Bosses", "NPCs", "Pickups", "Platforms",
             "Interactive Objects", "Obstacles", "Buttons and Doors", "Visuals",
             "Props", "Objects", "Debug", "Effects"]
    # The lists above only set display ORDER. Every DB actor must end up in this
    # enum (spawning sets entity_type to the picked etype), so any category or
    # tpage group not named above is appended rather than dropped. Only the
    # "Hidden" category stays out of the picker.
    order += sorted(c for c in cats if c not in order and c != "Hidden")
    items, i = [], 0
    for cat in order:
        if cat not in cats:
            continue
        if cat == "Enemies":
            by_group: dict = {}
            for etype, info in cats[cat]:
                g = info.get("tpage_group") or "Other"
                by_group.setdefault(g, []).append((etype, info))
            group_order = TPAGE_GROUP_ORDER + sorted(
                g for g in by_group if g not in TPAGE_GROUP_ORDER and g != "Other") + ["Other"]
            for group in group_order:
                if group not in by_group:
                    continue
                for etype, info in sorted(by_group[group], key=lambda x: x[1]["label"]):
                    nav_safe   = info.get("nav_safe", True)
                    needs_path = info.get("needs_path", False)
                    warn = "" if nav_safe else " [nav]"
                    if needs_path:
                        warn += " [path]"
                    tip = ENTITY_WIKI.get(etype, {}).get("desc", "") or etype
                    items.append((etype, f"[{group}] {info['label']}{warn}", tip, i))
                    i += 1
        else:
            for etype, info in sorted(cats[cat], key=lambda x: x[1]["label"]):
                nav_safe   = info.get("nav_safe", True)
                needs_path = info.get("needs_path", False)
                warn = "" if nav_safe else " [nav]"
                if needs_path:
                    warn += " [path]"
                tip = ENTITY_WIKI.get(etype, {}).get("desc", "") or etype
                items.append((etype, f"[{cat}] {info['label']}{warn}", tip, i))
                i += 1
    return items


ENTITY_ENUM_ITEMS = _build_entity_enum()


def _build_cat_enum(cats):
    """Return sorted enum items for the given category set."""
    items = []
    for i, (etype, info) in enumerate(
        sorted(
            [(e, inf) for e, inf in ENTITY_DEFS.items() if inf.get("cat") in cats],
            key=lambda x: (x[1].get("tpage_group", ""), x[1]["label"])
        )
    ):
        warn = ""
        if not info.get("nav_safe", True): warn += " [nav]"
        if info.get("needs_path"):         warn += " [path]"
        group = info.get("tpage_group", "")
        prefix = f"[{group}] " if group else f"[{info.get('cat','')}] "
        tip = ENTITY_WIKI.get(etype, {}).get("desc", "") or etype
        items.append((etype, f"{prefix}{info['label']}{warn}", tip, i))
    return items


ENEMY_ENUM_ITEMS        = _build_cat_enum({"Enemies", "Bosses"})
INTERACTIVE_ENUM_ITEMS  = _build_cat_enum({"Interactive Objects", "Debug"})
NPC_ENUM_ITEMS          = _build_cat_enum({"NPCs"})
PICKUP_ENUM_ITEMS       = _build_cat_enum({"Pickups"})
OBSTACLE_ENUM_ITEMS     = _build_cat_enum({"Obstacles"})
BUTTONDOOR_ENUM_ITEMS   = _build_cat_enum({"Buttons and Doors"})
VISUALS_ENUM_ITEMS      = _build_cat_enum({"Visuals"})


# ═══════════════════════════════════════════════════════════════════════════
# Tpage filter
# ═══════════════════════════════════════════════════════════════════════════
GLOBAL_TPAGE_GROUPS = set(_db.defaults().get("global_tpage_groups", []))

# Files already in GAME.CGO (always loaded). Skipped from level .gd / .jsonc
# when Developer Tools > "Ignore game.gd files" is on (see export/levels.py).
GAME_GD_FILES = frozenset(_db.defaults().get("game_gd_files", []))


def _collect_global_tpage_gos():
    """Every tpage .go file that belongs to an always-loaded global tpage group.

    These are kept resident by the engine at all times (e.g. the Village1 sky
    tpages [398,400,399,401,1470]). They must NEVER be baked into a level DGO —
    doing so duplicates the tpage object, which a single level tolerates but
    which crashes the moment two custom levels are co-resident (the second
    level re-links an already-loaded tpage). build-level auto-logins them from
    the level's textures, so the level still gets them without baking.
    """
    gos = set()
    for lv in _db.levels():
        if lv.get("always_loaded_tpage_group"):
            for tp in (lv.get("tpages", []) or []):
                gos.add(tp)
    return gos


GLOBAL_TPAGE_GOS = _collect_global_tpage_gos()


# Texture/sky source options for a custom level. "none" borrows nothing (vertex
# colors only) and is REQUIRED for levels streamed alongside another custom
# level — two co-resident levels sharing a source link the same tpage objects
# and crash on load. Other entries borrow that vanilla level's textures + sky.
TEXTURE_SOURCE_ITEMS = [
    ("none",     "None",
     "No texture remap. Required for any level streamed alongside another custom level "
     "(loaded at the same time)."),
    ("village1", "Village1",         "Borrow Village1 textures + sky"),
    ("village2", "Village2",         "Borrow Village2 textures + sky"),
    ("village3", "Village3",         "Borrow Village3 textures + sky"),
    ("beach",    "Sentinel Beach",   "Borrow Beach textures + sky"),
    ("jungle",   "Forbidden Jungle", "Borrow Jungle textures + sky"),
    ("misty",    "Misty Island",     "Borrow Misty textures + sky"),
    ("rolling",  "Rolling Hills",    "Borrow Rolling Hills textures + sky"),
    ("snow",     "Snowy Mountain",   "Borrow Snowy Mountain textures + sky"),
    ("training", "Geyser Rock",      "Borrow Geyser Rock textures + sky"),
    ("firecanyon", "Fire Canyon",    "Borrow Fire Canyon textures + sky"),
    ("swamp",    "Boggy Swamp",      "Borrow Boggy Swamp textures + sky"),
    ("sunken",   "Lost Precursor City", "Borrow Lost Precursor City textures + sky"),
    ("sunkenb",  "Lost Precursor City (helix)", "Borrow Lost Precursor City (helix part) textures + sky"),
    ("ogre",     "Mountain Pass",    "Borrow Mountain Pass textures + sky"),
    ("maincave", "Spider Cave",      "Borrow Spider Cave textures + sky"),
    ("darkcave", "Spider Cave (dark)", "Borrow Spider Cave (dark part) textures + sky"),
    ("robocave", "Spider Cave (robot)", "Borrow Spider Cave (robot part) textures + sky"),
    ("lavatube", "Lava Tube",        "Borrow Lava Tube textures + sky"),
    ("citadel",  "Gol and Maia's Citadel", "Borrow Citadel textures + sky"),
    ("finalboss", "Final Boss",      "Borrow Final Boss textures + sky"),
]
TEXTURE_SOURCE_VALUES = [it[0] for it in TEXTURE_SOURCE_ITEMS]

# Levels whose sky can be used (custom_assets/jak1/levels/test-zone/test-zone.jsonc)
_SKY_LEVELS = ("training", "village1", "beach", "jungle", "misty", "firecanyon", "village2",
               "rolling", "sunkenb", "swamp", "ogre", "village3", "snow", "finalboss")
SKY_SOURCE_ITEMS = [("none", "None (no sky)", "No sky (caves, interiors): :sky #f")] + [
    (v, label, f"Use {label}'s sky (its sky textures and texture page are added to the level)")
    for v, label, _d in TEXTURE_SOURCE_ITEMS if v in _SKY_LEVELS] + [
    ("custom", "Custom", "Type a level name for the .jsonc \"sky\" (its texture pages aren't known: "
                         "fill \"tpages\" with Always Include if needed)")]
SKY_SOURCE_VALUES = [it[0] for it in SKY_SOURCE_ITEMS]


def _build_tpage_filter_items():
    seen = set()
    for info in ENTITY_DEFS.values():
        g = info.get("tpage_group")
        if g and g not in GLOBAL_TPAGE_GROUPS:
            seen.add(g)
    order = ["Beach", "Jungle", "Swamp", "Snow", "Sunken", "Ogre",
             "Misty", "Maincave", "Robocave", "Rolling", "Lavatube",
             "Firecanyon", "Final"]
    ordered = [g for g in order if g in seen]
    ordered += sorted(seen - set(ordered))
    items = [("NONE", "— None —", "No filter")]
    for i, g in enumerate(ordered, 1):
        items.append((g, g, f"Show only {g} tpage group", i))
    return items


TPAGE_FILTER_ITEMS = _build_tpage_filter_items()


_ENUM_KEEP: dict = {}


def keep_items(fn):
    """Dynamic EnumProperty items callback whose strings are built on each
    call: the list is kept referenced here, or Blender can show garbled labels
    once Python frees the strings."""
    def items(self, context):
        out = fn(self, context)
        _ENUM_KEEP[fn.__module__ + "." + fn.__qualname__] = out
        return out
    items.__name__, items.__doc__ = fn.__name__, fn.__doc__
    return items


def _make_filtered_enum(base_items, cats):
    def _callback(self, context):
        if context is None:
            return base_items
        try:
            props   = context.scene.og_props
            enabled = props.tpage_limit_enabled
            g1      = props.tpage_filter_1
            g2      = props.tpage_filter_2
        except Exception:
            return base_items
        if not enabled:
            return base_items
        allowed = {g for g in (g1, g2) if g != "NONE"}
        if not allowed:
            return base_items
        result = []
        for item in base_items:
            etype = item[0]
            info  = ENTITY_DEFS.get(etype, {})
            grp   = info.get("tpage_group")
            if grp is None or grp in GLOBAL_TPAGE_GROUPS:
                result.append(item)
            elif grp in allowed:
                result.append(item)
        return result if result else [("__none__", "— No matches —", "", 0)]
    return _callback


_enemy_enum_cb        = _make_filtered_enum(ENEMY_ENUM_ITEMS,        {"Enemies", "Bosses"})
_interactive_enum_cb  = _make_filtered_enum(INTERACTIVE_ENUM_ITEMS,  {"Interactive Objects", "Debug"})
_npc_enum_cb          = _make_filtered_enum(NPC_ENUM_ITEMS,          {"NPCs"})
_pickup_enum_cb       = _make_filtered_enum(PICKUP_ENUM_ITEMS,       {"Pickups"})
_obstacle_enum_cb     = _make_filtered_enum(OBSTACLE_ENUM_ITEMS,     {"Obstacles"})
_buttondoor_enum_cb   = _make_filtered_enum(BUTTONDOOR_ENUM_ITEMS,   {"Buttons and Doors"})
_visuals_enum_cb      = _make_filtered_enum(VISUALS_ENUM_ITEMS,      {"Visuals"})


# ═══════════════════════════════════════════════════════════════════════════
# Search results enum
# ═══════════════════════════════════════════════════════════════════════════
_search_enum_cache: dict = {"key": None, "items": [("__empty__", "Type to search…", "", 0)]}


def _search_results_cb(self, context):
    if context is None:
        return _search_enum_cache["items"]
    try:
        props   = context.scene.og_props
        query   = props.entity_search.strip().lower()
        enabled = props.tpage_limit_enabled
        g1      = props.tpage_filter_1
        g2      = props.tpage_filter_2
    except Exception:
        return _search_enum_cache["items"]

    key = (query, enabled, g1, g2)
    if key == _search_enum_cache["key"]:
        return _search_enum_cache["items"]

    if not query:
        items = [("__empty__", "Type to search…", "", 0)]
    else:
        allowed = None
        if enabled:
            allowed = {g for g in (g1, g2) if g != "NONE"} or None

        matches = []
        for etype, info in ENTITY_DEFS.items():
            lbl = info["label"]
            if query not in lbl.lower() and query not in etype.lower():
                continue
            grp = info.get("tpage_group")
            if allowed is not None and grp is not None and grp not in GLOBAL_TPAGE_GROUPS:
                if grp not in allowed:
                    continue
            matches.append((etype, info))
        matches.sort(key=lambda x: x[1]["label"].lower())

        if matches:
            items = [
                (etype, f"{info['label']}  [{info.get('cat','')}]",
                 ENTITY_WIKI.get(etype, {}).get("desc", "") or etype, i)
                for i, (etype, info) in enumerate(matches)
            ]
        else:
            items = [("__empty__", "No results found", "", 0)]

    _search_enum_cache["key"]   = key
    _search_enum_cache["items"] = items
    return items


# ═══════════════════════════════════════════════════════════════════════════
# Vertex-export whitelist
# ═══════════════════════════════════════════════════════════════════════════
_VERTEX_EXPORT_EXCLUDE = set(_db.vertex_export_excluded_etypes())

VERTEX_EXPORT_TYPES = {
    etype: info
    for etype, info in ENTITY_DEFS.items()
    if (
        info.get("cat") in ("Pickups", "Props", "Objects")
        and etype not in _VERTEX_EXPORT_EXCLUDE
        and (info.get("is_prop", False) or info.get("cat") == "Pickups")
    )
}


# Platform-only enum for the Platforms panel spawn dropdown
PLATFORM_ENUM_ITEMS = [
    (etype, info["label"], info.get("label", etype), i)
    for i, (etype, info) in enumerate(
        sorted(
            [(e, inf) for e, inf in ENTITY_DEFS.items() if inf.get("cat") == "Platforms"],
            key=lambda x: x[1]["label"]
        )
    )
]
_platform_enum_cb = _make_filtered_enum(PLATFORM_ENUM_ITEMS, {"Platforms"})


_SPAWN_VARIANT_CACHE: list = []


def _spawn_variant_cb(self, context):
    """Dynamic pre-spawn variant dropdown: the variant choices of whichever
    spawn item is currently highlighted (crate types, bridge variants, ...)."""
    global _SPAWN_VARIANT_CACHE
    from . import db as _db
    from .spawn_items import get_selected_spawn_item
    items = []
    item = get_selected_spawn_item(context.scene)
    vet = (getattr(item, "etype", None) or getattr(item, "variant_etype", None)) if item is not None else None
    if vet:
        for c in _db.variant_choices(vet):
            vid = c.get("id", c.get("value"))
            items.append((vid, c.get("label", vid), ""))
    if not items:
        items = [("NONE", "\u2014", "")]
    _SPAWN_VARIANT_CACHE = items   # hold a reference (Blender enum-GC workaround)
    return items


_SPAWN_SUB_CACHE: list = []


def spawn_sub_field(etype, variant_value):
    """The field marked "spawn_pick" (picked before spawning, next to the
    variant) whose visible_if matches the picked variant, or None."""
    from . import db as _db
    vf = _db.variant_field(etype)
    for f in _db.inherited_fields(etype):
        if not f.get("spawn_pick"):
            continue
        cond = (f.get("visible_if") or {}).get(vf["key"]) if vf else None
        if cond is None or cond == variant_value or (isinstance(cond, list) and variant_value in cond):
            return f
    return None


def _spawn_variant_sub_cb(self, context):
    """Second pre-spawn dropdown: the choices of the "spawn_pick" field that
    belongs to the picked variant (e.g. a particle file's groups)."""
    global _SPAWN_SUB_CACHE
    from .spawn_items import get_selected_spawn_item
    from .panels.actor_fields import _resolve_choices
    items = []
    item = get_selected_spawn_item(context.scene)
    vet = (getattr(item, "etype", None) or getattr(item, "variant_etype", None)) if item is not None else None
    if vet:
        f = spawn_sub_field(vet, getattr(context.scene.og_props, "spawn_variant", ""))
        if f:
            items = [(c.get("value"), c.get("label", c.get("value")), "") for c in _resolve_choices(f.get("choices", []))]
    if not items:
        items = [("NONE", "—", "")]
    _SPAWN_SUB_CACHE = items
    return items


# ═══════════════════════════════════════════════════════════════════════════
# Derived lookup sets
# ═══════════════════════════════════════════════════════════════════════════
# Trait sets moved to db.py: use db.nav_unsafe / db.needs_path / db.needs_pathb /
# db.is_prop (per-etype), or db.*_types() for the whole set. No shim constants.
# art_group may be a single file or a list (actors whose children need their own
# model art groups, e.g. double-lurker + double-lurker-top).
ETYPE_AG          = {e: (list(info["ag"]) if isinstance(info["ag"], list) else [info["ag"]])
                     for e, info in ENTITY_DEFS.items() if info.get("ag")}
ETYPE_EXTRAS_AG   = {e: list(info["extras_ag"]) for e, info in ENTITY_DEFS.items() if info.get("extras_ag")}


# ═══════════════════════════════════════════════════════════════════════════
# ETYPE_CODE + ETYPE_TPAGES (Actors[].code; explicit DB tpages, see db.actor_tpages)
# ═══════════════════════════════════════════════════════════════════════════
# etype -> .o files for the level DGO, in load order (dependencies first,
# e.g. mother-spider-h.o ... mother-spider.o). See db.code_files().
ETYPE_CODE: dict[str, list] = {
    a["etype"]: _db.code_files(a) for a in _db.actors() if _db.code_files(a)
}

ETYPE_TPAGES: dict[str, list] = {
    a["etype"]: _db.actor_tpages(a["etype"]) for a in _db.actors() if _db.actor_tpages(a["etype"])
}


# ═══════════════════════════════════════════════════════════════════════════
# Music + audio
# ═══════════════════════════════════════════════════════════════════════════
MUSIC_FLAVA_TABLE: dict[str, list] = _db.music_flava_table()


@keep_items
def _music_flava_items_cb(self, context):
    bank = getattr(self, "og_music_amb_bank", "none") if self else "none"
    flavas = MUSIC_FLAVA_TABLE.get(bank, ["default"])
    return [(f, f, "", i) for i, f in enumerate(flavas)]


def needed_tpages(actors):
    """Return de-duplicated ordered list of tpage .go files needed for placed entities."""
    seen, r = set(), []
    for a in actors:
        # extra_tpages: tpages of actors this one spawns (battlecontroller lurkers)
        for tp in list(ETYPE_TPAGES.get(a.get("_db_etype") or a["etype"], [])) + list(a.get("extra_tpages") or []):
            if tp not in seen:
                seen.add(tp)
                r.append(tp)
    return r


LEVEL_BANKS = [(b["id"], b["label"], "", i) for i, b in enumerate(_db.sound_banks())]

SBK_SOUNDS: dict[str, list] = _db.bank_sfx()


# ─── Mood / lighting ──────────────────────────────────────────────────────
# 21 stock mood-context globals available in jak-project. The selected ID
# is written to level-info.gc as `:mood '*ID-mood*` and `:mood-func
# 'update-mood-FUNC` (FUNC defaults to ID; see MOOD_FUNC_OVERRIDES below).
# Source: knowledge-base/research/opengoal/lighting-system.md "Per-Level Mood
# Callbacks" table.
MOOD_LEVELS = [
    ("training",   "Training",          "Training course mood",                              0),
    ("village1",   "Village 1 (Sandover)", "Sandover Village — bright, warm, daytime cycle",  1),
    ("beach",      "Beach (Sentinel)",  "Sentinel Beach — shares update-mood-village1 callback", 2),
    ("jungle",     "Jungle (Forbidden)", "Forbidden Jungle",                                 3),
    ("jungleb",    "Jungle B",          "Jungle B (alternate)",                              4),
    ("misty",      "Misty Island",      "Misty Island — overcast, low sun-fade",             5),
    ("firecanyon", "Fire Canyon",       "Fire Canyon — perpetual orange daytime",            6),
    ("village2",   "Village 2 (Rock)",  "Rock Village",                                      7),
    ("swamp",      "Swamp",             "Boggy Swamp — pitch-dependent fog override",        8),
    ("sunken",     "Sunken (Lost Precursor City)", "Lost Precursor City — underwater caustics", 9),
    ("rolling",    "Rolling Hills",     "Precursor Basin",                                  10),
    ("ogre",       "Ogre (Mountain Pass)", "Mountain Pass",                                 11),
    ("village3",   "Village 3 (Volcanic Crater)", "Volcanic Crater village",                12),
    ("snow",       "Snow (Mountain)",   "Snowy Mountain — toggles weather via *weather-off*", 13),
    ("maincave",   "Main Cave",         "Spider Cave — single-slot cave lighting",          14),
    ("darkcave",   "Dark Cave",         "Dark Cave — single-slot cave lighting",            15),
    ("robocave",   "Robo Cave",         "Robot Cave — single-slot cave lighting",           16),
    ("lavatube",   "Lava Tube",         "Lava Tube — animated lava glow effects",           17),
    ("citadel",    "Citadel",           "Gol & Maia's Citadel",                             18),
    ("finalboss",  "Final Boss",        "Final Boss arena",                                 19),
    ("default",    "Default (fallback)", "Generic fallback — uses village1 fog/light/sun tables", 20),
    ("custom",     "Custom",            "Type a mood (Level Settings > Visuals)",            21),
]

# Most levels' mood-func name matches their mood ID. Beach is the only stock
# exception: it uses *beach-mood* tables but update-mood-village1 as the
# callback. Source: jak-project engine/level/level-info.gc.
MOOD_FUNC_OVERRIDES: dict[str, str] = {
    "beach": "village1",
}


# ALL_SFX_ITEMS — preserved verbatim from DB.AllSFX (not derived — see audit v2
# addendum §C.Q3 + the rebuild notes: BankSFX is NOT a superset of the legacy
# flat list, so derivation would lose ~577 entries).
ALL_SFX_ITEMS = [
    (s["id"], s["label"], "", s["index"]) for s in _db.all_sfx()
]


# ═══════════════════════════════════════════════════════════════════════════
# Lump reference (read from the actor's panels / fields / links — db.lump_reference)
# ═══════════════════════════════════════════════════════════════════════════
def _lump_ref_for_etype(etype):
    """[{key, type, row_type, desc, source}] — see db.lump_reference."""
    return _db.lump_reference(etype)


# ═══════════════════════════════════════════════════════════════════════════
# ACTOR_LINK_DEFS — link slots per etype
# ═══════════════════════════════════════════════════════════════════════════
ACTOR_LINK_DEFS: dict[str, list] = {}
for _actor in _db.all_actors_including_orphans():
    _slots = _db.link_slots(_actor["etype"])        # "actor-link" panel "slots"
    if not _slots:
        continue
    ACTOR_LINK_DEFS[_actor["etype"]] = [
        (s["lump_key"], s["slot"], s["label"], s["accepts"], s["required"])
        for s in _slots
    ]


def _actor_link_slots(etype):
    if etype in ACTOR_LINK_DEFS:
        return ACTOR_LINK_DEFS[etype]
    if etype and etype not in ENTITY_DEFS:
        # custom types: their own chain's slots (a Door's state-actor, a Button's notify ...; the database
        # caches them per etype and forgets them when a template changes)
        return [(s["lump_key"], s["slot"], s["label"], s["accepts"], s["required"]) for s in _db.link_slots(etype)]
    return []


def _actor_has_links(etype):
    return bool(_actor_link_slots(etype))


def custom_link_slots(obj):
    """The link slots the user added on this actor (Other links > Add custom link): [(lump_key, multiple)]."""
    out = []
    for s in (getattr(obj, "og_custom_link_slots", None) or ()):
        k = s.lump_key.strip()
        if k and all(k != o[0] for o in out):
            out.append((k, bool(s.multiple)))
    return out


def _object_link_slots(obj, etype):
    """_actor_link_slots + this actor's custom ones (a key its type already has keeps the database's slot)."""
    slots = list(_actor_link_slots(etype))
    have = {s[0] for s in slots}
    return slots + [(k, 0, k, ["any"], False) for k, _m in custom_link_slots(obj) if k not in have]


def _object_link_slot(obj, etype, lkey, sidx):
    """_db.link_slot, or the custom slot's settings ({"allow-multiple": ...})."""
    s = _db.link_slot(etype, lkey, sidx)
    if s:
        return s
    for k, multi in custom_link_slots(obj):
        if k == lkey:
            return {"label": k, "accepts": ["any"], "allow-multiple": multi, "custom": True}
    return {}


def _actor_links(obj):
    return getattr(obj, "og_actor_links", None)


def _actor_get_link(obj, lump_key, slot_index):
    links = _actor_links(obj)
    if not links:
        return None
    for entry in links:
        if entry.lump_key == lump_key and entry.slot_index == slot_index:
            return entry
    return None


def _actor_set_link(obj, lump_key, slot_index, target_name):
    links = _actor_links(obj)
    if links is None:
        return
    for entry in links:
        if entry.lump_key == lump_key and entry.slot_index == slot_index:
            entry.target_name = target_name
            return
    entry = links.add()
    entry.lump_key    = lump_key
    entry.slot_index  = slot_index
    entry.target_name = target_name


def _actor_remove_link(obj, lump_key, slot_index):
    links = _actor_links(obj)
    if links is None:
        return False
    for i, entry in enumerate(links):
        if entry.lump_key == lump_key and entry.slot_index == slot_index:
            links.remove(i)
            return True
    return False


def _actor_multi_links(obj, lump_key, first_slot):
    """Entries of an "allow-multiple" slot: lump_key entries with slot_index
    >= first_slot, in order."""
    return sorted((e for e in (_actor_links(obj) or []) if e.lump_key == lump_key and e.slot_index >= first_slot),
                  key=lambda e: e.slot_index)


def _actor_add_multi_link(obj, lump_key, first_slot, target_name):
    """Append target to an "allow-multiple" slot (next free index). Returns
    False if it's already linked there."""
    ents = _actor_multi_links(obj, lump_key, first_slot)
    if any(e.target_name == target_name for e in ents):
        return False
    nxt = (ents[-1].slot_index + 1) if ents else first_slot
    _actor_set_link(obj, lump_key, nxt, target_name)
    return True


def _actor_remove_multi_link(obj, lump_key, first_slot, slot_index):
    """Remove one entry of an "allow-multiple" slot and close the gap so the
    exported list stays in order."""
    _actor_remove_link(obj, lump_key, slot_index)
    for i, e in enumerate(_actor_multi_links(obj, lump_key, first_slot)):
        e.slot_index = first_slot + i


NO_LINK = "og-no-link"           # an empty link slot before a set one (no actor is named this)


def _build_actor_link_lumps(obj, etype):
    """Build dict of lump_key → ["string", name0, name1, ...] for all set links (the
    database's slots and the actor's custom ones)."""
    slots = _object_link_slots(obj, etype)
    if not slots:
        return {}

    from collections import defaultdict
    by_key = defaultdict(dict)
    for (lkey, sidx, _label, _accepted, _required) in slots:
        by_key[lkey]

    links = _actor_links(obj)
    if links:
        for entry in links:
            if entry.target_name and entry.lump_key in by_key:
                # (a deleted actor's link is left out: its slot keeps its place as an empty one, like
                # an unset link; any other text is kept as typed)
                import bpy
                if entry.target_name.startswith("ACTOR_") and entry.target_name not in bpy.data.objects:
                    continue
                from .collections import actor_lump_name
                by_key[entry.lump_key][entry.slot_index] = actor_lump_name(entry.target_name)

    result = {}
    for lkey, slot_map in by_key.items():
        if not slot_map:
            continue
        max_idx = max(slot_map.keys())
        names = []
        for i in range(max_idx + 1):
            # the game reads links by index (alt-actor 0 / 1 ...): an empty slot keeps its place with a
            # name no actor has (its lookup finds nothing, like an unset link)
            names.append(slot_map.get(i, NO_LINK))
        # "append_self" slots (spike): the actor's own name goes last, once.
        if names and _db.link_slot(etype, lkey, 0).get("append_self"):
            from .collections import actor_lump_name
            me = actor_lump_name(obj.name)
            if names[-1] != me:
                names.append(me)
        if names:
            result[lkey] = ["string"] + names
    return result


# ═══════════════════════════════════════════════════════════════════════════
# LUMP ROW SYSTEM — type registry + parser
# ═══════════════════════════════════════════════════════════════════════════
LUMP_TYPE_ITEMS = [
    (t["id"], t["label"], t["description"]) for t in _db.lump_types()
]

_LUMP_HARDCODED_KEYS = frozenset(_db.hardcoded_lump_keys())


class RawLump(str):
    """A "plain-text" custom lump value: the text after "key": in the .jsonc,
    written exactly as typed (export/writers.py splices it in after
    json.dumps). Validated as JSON when parsed."""


def _parse_lump_row(key, ltype, value_str):
    """Parse an OGLumpRow into a JSONC lump value, or return None on error."""
    s = value_str.strip()
    if not s:
        return None, "empty value"
    if not key.strip():
        return None, "empty key"

    try:
        if ltype == "plain-text":
            # Written to the .jsonc exactly as typed; must be valid JSON on
            # its own or the whole level file breaks.
            import json as _json
            try:
                _json.loads(s)
            except ValueError as e:
                return None, f"not valid JSON — would break the level file ({e})"
            return RawLump(s), None

        if ltype == "string":
            # space-separated, one string per value (like the number types)
            return ["string"] + s.split(), None

        if ltype in ("symbol", "type", "enum-int32", "enum-uint32",
                     "cell-info"):
            return [ltype, s], None

        if ltype == "buzzer-info":
            parts = s.split()
            if len(parts) == 1:
                return ["buzzer-info", parts[0], 1], None
            return ["buzzer-info", parts[0], int(parts[1])], None

        if ltype == "eco-info":
            s_stripped = s.strip()
            if ")" in s_stripped:
                paren_end = s_stripped.index(")") + 1
                pickup_type = s_stripped[:paren_end].strip()
                remainder = s_stripped[paren_end:].strip()
                if not remainder:
                    return None, "eco-info needs '(pickup-type ...) amount'"
                return ["eco-info", pickup_type, int(remainder)], None
            else:
                parts = s_stripped.split()
                if len(parts) < 2:
                    return None, "eco-info needs 'pickup-type amount'"
                return ["eco-info", parts[0], int(parts[1])], None

        if ltype in ("meters", "degrees"):
            return [ltype, float(s)], None

        if ltype == "float":
            nums = [float(x) for x in s.split()]
            return ["float"] + nums, None

        if ltype == "int32":
            nums = [int(x) for x in s.split()]
            return ["int32"] + nums, None

        if ltype == "uint32":
            nums = [int(x) for x in s.split()]
            return ["uint32"] + nums, None

        if ltype == "vector3m":
            nums = [float(x) for x in s.split()]
            if len(nums) != 3:
                return None, f"vector3m needs 3 values, got {len(nums)}"
            return ["vector3m", nums], None

        if ltype in ("vector4m", "vector", "movie-pos", "vector-vol"):
            nums = [float(x) for x in s.split()]
            if len(nums) != 4:
                return None, f"{ltype} needs 4 values, got {len(nums)}"
            return [ltype, nums], None

        if ltype == "water-height":
            parts = s.split()
            if len(parts) < 4:
                return None, "water-height needs at least 4 values"
            return ["water-height"] + [float(p) if i != 3 else p
                                       for i, p in enumerate(parts)], None

    except (ValueError, IndexError) as e:
        return None, str(e)

    return None, f"unknown type '{ltype}'"


# ═══════════════════════════════════════════════════════════════════════════
# Aggro trigger events
# ═══════════════════════════════════════════════════════════════════════════
AGGRO_TRIGGER_EVENTS = [
    (e["id"], e["label"], e["description"]) for e in _db.aggro_events()
]

AGGRO_EVENT_ENUM_ITEMS = [(n, lbl, desc) for n, lbl, desc in AGGRO_TRIGGER_EVENTS]


def _aggro_event_id(name):
    for i, (n, _, _) in enumerate(AGGRO_TRIGGER_EVENTS):
        if n == name:
            return i
    return 0


def _is_custom_type(etype):
    """Return True if etype is not a known ENTITY_DEFS entry."""
    return etype not in ENTITY_DEFS
