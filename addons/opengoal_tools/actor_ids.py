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


def actor_count(col):
    """The level's actors (each gets an id)."""
    return sum(1 for o in _recursive_col_objects(col) if is_actor(o)) if col is not None else 0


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
