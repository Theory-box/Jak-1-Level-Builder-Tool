"""Actor ids (aid) of the levels: each level's actors get Base Actor ID + 1, + 2 ... (og_base_id).

The game keeps each actor's saved state (*game-info* perm-list: entity-perm task / status: a race ring's task done,
a crate opened, a collectable picked up) by actor id and puts it back on any entity with the same id when a level
loads; entity-by-aid (actor links) finds the first loaded entity with the id too. So a custom level's ids must not be
the game's own: once a vanilla level was loaded (village1 / beach load at boot), its records override the custom
actors' (rings that never appear, crates already open ...).

New levels get a range above the game's (next_free_base); a level made before keeps its ids (they're in its users'
save files): it gets a warning (Level Audit, the level's soft warning, Level Settings > Others) and Level Settings'
"Move to a free range" (og.level_move_aid_range).
"""
from __future__ import annotations

from .collections import _all_level_collections, _recursive_col_objects, is_actor, level_name

# The game's own actor ids (min, max): every aid in the decompiler's entity dumps
# (decompiler_out/jak1/entities/*-actors.json and *-ambients.json, all vanilla levels).
VANILLA_AID_RANGE = (326, 24579)

NEW_LEVEL_BASE_MIN = 25000      # new levels' lowest Base Actor ID: above VANILLA_AID_RANGE, a round number
OLD_DEFAULT_BASE = 10000        # a level without og_base_id (the old default: its ids must not change silently)
BASE_ID_MIN = 1000
# (aid: uint32 in the game (actor-id, entity-perm, the level builder); Blender's IntProperty: int32. 1,000,000
# leaves ~975 levels of 1000 ids above the game's)
BASE_ID_MAX = 1000000
STEP = 1000                     # new ranges start on a multiple of this
SLACK = 64                      # ids kept free after a level's actors (it grows; cameras get ids after them)

WARNING_TYPE = "aid_vanilla"


def base_id(col):
    return int(col.get("og_base_id", OLD_DEFAULT_BASE)) if col is not None else OLD_DEFAULT_BASE


def _include_ids(col):
    """Always Include actors + cameras of a level (each takes an id in the .jsonc; an override-only actor, no
    trans / etype, takes none; a full one overriding an exported actor is still counted: a few spare ids)."""
    try:
        from .export.includes import col_data, addable_actors
        d = col_data(col)
        return len(addable_actors(d)) + len(d.get("cameras") or ())
    except Exception:
        return 0


def actor_count(col):
    """Every id the level's export can give out (never fewer): ACTOR_ objects, CAMERA_ cameras (a built-in camera:
    one entry per "vol" volume; a legacy one: its camera-marker + one camera-trigger per volume link), VOL_ meshes
    (one aggro- / vol- / camera-trigger per link, a task-trigger when it has task actions) and the Always Include
    actors / cameras. (The export's exact count: export_aid_count; build uses the larger of the two.)"""
    if col is None:
        return 0
    n = 0
    for o in _recursive_col_objects(col):
        if is_actor(o):
            n += 1
        elif o.type == "CAMERA" and o.name.startswith("CAMERA_"):
            n += 1                                # (its volumes' links: counted on the VOL_ meshes)
        elif o.type == "MESH" and o.name.startswith("VOL_"):
            n += len(getattr(o, "og_vol_links", ()) or ())
            n += 1 if len(getattr(o, "og_vol_task_actions", ()) or ()) else 0
    return n + _include_ids(col)


def export_aid_count(scene, actors_and_triggers):
    """The ids an export of the active level gives out: its actors + triggers (collect_actors + the _trig list:
    camera / aggro / vol / task triggers, legacy camera-markers), + the Always Include actors and cameras, + the
    built-in cameras (build_level numbers them after the actors: one entry per "vol" volume)."""
    n = int(actors_and_triggers)
    from .collections import _active_level_col
    col = _active_level_col(scene)
    n += _include_ids(col) if col is not None else 0
    try:
        from .export.scene import camera_system, _cam_vols_by_role
        if camera_system(scene) == "builtin" and col is not None:
            objs = list(_recursive_col_objects(col))
            vols = _cam_vols_by_role(objs)
            n += sum(max(1, len((vols.get(o.name) or {}).get("vol") or ()))
                     for o in objs if o.type == "CAMERA" and o.name.startswith("CAMERA_"))
    except Exception:
        pass
    return n


def id_range(base, count):
    """The level's first and last actor id (at least one id)."""
    return base + 1, base + max(int(count), 1)


def overlaps_vanilla(base, count):
    lo, hi = id_range(base, count)
    return lo <= VANILLA_AID_RANGE[1] and hi >= VANILLA_AID_RANGE[0]


def warning_text(base, count):
    lo, hi = id_range(base, count)
    return (f"Actor ids {lo}..{hi} overlap the game's own actors' ids ({VANILLA_AID_RANGE[0]}-{VANILLA_AID_RANGE[1]}): "
            "the game's saved state of those actors (tasks, crates, collectables) can override yours — "
            "Move to a free range")


def level_warning(scene, col, count=None):
    """The level's warning text (None: its ids are its own, or the warning type is ignored)."""
    if col is None:
        return None
    from .required import ignored
    if ignored(scene, WARNING_TYPE):
        return None
    b = base_id(col)
    n = actor_count(col) if count is None else count
    return warning_text(b, n) if overlaps_vanilla(b, n) else None


def level_key(col):
    """The level's entry in required.level_soft (next to the actors' names)."""
    return f"Level '{level_name(col)}'"


def used_ranges(scene, exclude=None):
    """[(base, count, level name)]: this .blend's levels (but exclude) and the project file's other .blends' /
    user section's levels."""
    out = [(base_id(c), actor_count(c), level_name(c)) for c in _all_level_collections(scene) if c is not exclude]
    try:
        from .project_file import _others_safe
        out += [(int(b), int(n or 0), ln) for b, n, ln in _others_safe(scene)["aids"]]
    except Exception:
        pass
    return out


def _overlap(base, count, b, n):
    """The ranges base+1..base+count and b+1..b+n share an id."""
    return base < b + max(n, 1) and b < base + max(count, 1)


def overlap_text(base, count, other, b, n):
    lo, hi = id_range(base, count)
    olo, ohi = id_range(b, n)
    return f"actor ids {lo}-{hi} overlap level '{other}'s ({olo}-{ohi}): change Base Actor ID (or Move to a free range)"


def blend_overlaps(scene, name, base, count):
    """[text]: this .blend's other levels (not `name`) whose actor id ranges share an id with base+1..base+count
    (their saved state and entity-by-aid links would mix; Export All Levels' entity.gc would give the ids to the
    first). Warnings only: an older file's levels keep their ids (the Move button moves one)."""
    out = []
    for c in _all_level_collections(scene):
        ln = level_name(c)
        if ln == name:
            continue
        b, n = base_id(c), actor_count(c)
        if _overlap(base, count, b, n):
            out.append(overlap_text(base, count, ln, b, n))
    return out


def range_warnings(scene, col, base=None, count=None):
    """[text]: a level's (base: the value about to be set) range vs this .blend's other levels and the project
    file's other .blends' / user section's levels (cached: project_file._others_safe)."""
    if col is None:
        return []
    name = level_name(col)
    base = base_id(col) if base is None else int(base)
    count = actor_count(col) if count is None else int(count)
    out = blend_overlaps(scene, name, base, count)
    try:
        from .project_file import _others_safe
        for b, n, ln in _others_safe(scene)["aids"]:
            if ln != name and _overlap(base, count, int(b), int(n or 0)):
                out.append(overlap_text(base, count, ln, int(b), int(n or 0)) + " (another .blend of the project)")
    except Exception:
        pass
    return out


_RW_CACHE: dict = {}


def cached_range_warnings(scene, col):
    """range_warnings for the panel (drawn on every redraw): looked up again when a level's Base Actor ID / name
    changes, or after 2 s (objects added / removed)."""
    import time
    if col is None:
        return []
    key = (scene.name, col.name, tuple((level_name(c), base_id(c)) for c in _all_level_collections(scene)))
    now = time.monotonic()
    hit = _RW_CACHE.get("v")
    if hit is None or hit[0] != key or now - hit[1] > 2.0:
        hit = (key, now, range_warnings(scene, col))
        _RW_CACHE["v"] = hit
    return hit[2]


def draw_overlap_note(layout, scene, col):
    """Level Settings, under Base Actor ID: the level's range overlaps another level's (this .blend's or the
    project's) + the Move button."""
    w = cached_range_warnings(scene, col)
    if not w:
        return
    box = layout.column(align=True); box.alert = True; box.scale_y = 0.8
    for t in w[:3]:
        box.label(text=t, icon="ERROR")
    op = layout.operator("og.level_move_aid_range", text="Move to a free range", icon="FORWARD")
    op.col_name = col.name


def next_free_base(scene, exclude=None):
    """A new range's Base Actor ID: past every used range (with SLACK ids to grow), rounded up to STEP, never
    below NEW_LEVEL_BASE_MIN (the game's ids)."""
    top = max([b + max(n, 0) + SLACK for b, n, _l in used_ranges(scene, exclude)], default=0)
    nxt = -(-(top + 1) // STEP) * STEP
    return min(BASE_ID_MAX, max(NEW_LEVEL_BASE_MIN, nxt))


def draw_note(layout, scene, col):
    """Level Settings, under Base Actor ID: the warning (from the level's cached soft warnings) + the Move button."""
    from .required import level_soft
    m = next((m for m in level_soft(scene).get(level_key(col), ()) if m.get("type") == WARNING_TYPE), None)
    if m is None:
        return
    lo, hi = m["range"]
    w = layout.column(align=True); w.alert = True; w.scale_y = 0.8
    w.label(text=f"Actor ids {lo}..{hi} overlap the game's own actors' ids "
                 f"({VANILLA_AID_RANGE[0]}-{VANILLA_AID_RANGE[1]}):", icon="ERROR")
    w.label(text="the game's saved state of those actors (tasks, crates,", icon="BLANK1")
    w.label(text="collectables) can override yours", icon="BLANK1")
    op = layout.operator("og.level_move_aid_range", text="Move to a free range", icon="FORWARD")
    op.col_name = col.name
