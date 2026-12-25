"""Level settings kept on the level collection (Collection.og_level).

The level-load-info fields written into level-info.gc that used to be
hardcoded (mood-func, ocean, sun-fade, bsphere, tasks, load-commands,
priority, wait-for-load ...) and the .jsonc collision options. Older
settings (name, index, mood, music ...) still live in the collection's
custom properties (collections.py _LEVEL_COL_DEFAULTS).
"""
from __future__ import annotations

import bpy
from bpy.props import (StringProperty, BoolProperty, IntProperty, FloatProperty,
                       EnumProperty, PointerProperty, CollectionProperty)

from . import db as _db
from .properties import OGCommandRow
from .level_pick import level_search as _level_search

# vanilla level-info.gc values
MOOD_FUNCS = ("citadel", "darkcave", "default", "finalboss", "firecanyon", "jungle", "jungleb",
              "lavatube", "maincave", "misty", "ogre", "robocave", "rolling", "snow", "sunken",
              "swamp", "training", "village1", "village2", "village3")
MOOD_FUNC_ITEMS = ([("AUTO", "Same as mood", "The mood's own update-mood-* function")]
                   + [(f, f"update-mood-{f}", f"'update-mood-{f}") for f in MOOD_FUNCS]
                   + [("CUSTOM", "Custom", "Type a function name")])
OCEAN_ITEMS = [
    ("NONE", "None", "No ocean of its own (#f): a neighbour level's ocean still shows"),
    ("village1", "Village 1", "'*ocean-map-village1* (Sandover, beach, misty ...)"),
    ("village2", "Village 2", "'*ocean-map-village2* (Rock Village, rolling)"),
    ("sunken", "Sunken", "'*ocean-map-sunken*"),
    ("CUSTOM", "Custom", "Type an ocean-map symbol"),
    # last: files store the choice's position
    ("HIDDEN", "Hidden", "No ocean while the camera is in this level, even a neighbour level's ('none)"),
]


class OGTaskRow(bpy.types.PropertyGroup):
    task: StringProperty(name="Task", default="none", description="A game task of this level (vanilla or custom)")


def _bsphere_poll(self, ob):
    return ob.type == "EMPTY"


class OGLevelSettings(bpy.types.PropertyGroup):
    menu_name: StringProperty(
        name="Menu Name", default="",
        description="Name shown in the game's menu and text popups (kept for the tasks / menu work; not exported yet)")
    mood_custom: StringProperty(name="Mood", default="",
                                description="Mood symbol, e.g. *village1-mood* (or just village1)")
    sky_custom: StringProperty(name="Sky", default="",
                               search=_level_search("sky_custom", "sky"), search_options={"SUGGESTION"},
                               description="Level whose sky is used, as the .jsonc \"sky\" (e.g. village1). "
                                           "The list: the known levels; any text works")
    mood_func: EnumProperty(name="Mood Function", items=MOOD_FUNC_ITEMS, default="AUTO",
                            description="update-mood-* function run every frame for the mood")
    mood_func_custom: StringProperty(name="Function", default="", description="e.g. update-mood-village1")
    ocean: EnumProperty(name="Ocean", items=OCEAN_ITEMS, default="NONE",
                        description="Ocean map drawn with the level")
    ocean_custom: StringProperty(name="Ocean Map", default="", description="e.g. *ocean-map-village1*")
    sun_fade: FloatProperty(name="Sun Fade", default=1.0, min=0.0, max=1.0, subtype="FACTOR",
                            description="How much of the sun is drawn (the mood / time of day code fades it with this)")
    # (no max: the table sizes are the project's, Level > Project Settings; the export checks the range)
    part_start: IntProperty(name="First particle id", default=0, min=0, max=1 << 20,
                            description="The level's own particle ids start here (race rings ... define "
                                        "theirs from it). 0: a free block (the game's go up to 2968; other "
                                        "levels of the project avoided: og-project.jsonc)")
    group_start: IntProperty(name="First particle group id", default=0, min=0, max=1 << 20,
                             description="The level's own particle group ids start here. 0: a free block (the "
                                         "game's go up to 708)")
    bsphere: PointerProperty(
        name="Bounding Sphere", type=bpy.types.Object, poll=_bsphere_poll,
        description="Empty (sphere): its position and size (display size x scale) are the level's bsphere. "
                    "The camera code uses it to find the level you're nearest to, which drives mood and sky "
                    "blending between levels. Empty field = computed from the checkpoints")
    obs_name: StringProperty(
        name="Object File Name", default="",
        description="Name of the GOAL file the addon writes for this level (goal_src/levels/<level>/<name>.gc, "
                    "listed in its .gd and game.gp). Blank: <level>-obs. Set it to keep your own <level>-obs.gc: "
                    "the addon then never writes over it (Always Include adds yours to the build)")
    part_name: StringProperty(
        name="Part File Name", default="",
        description="Name of the part file the addon writes for this level's own particles "
                    "(goal_src/levels/<level>/<name>.gc, listed in its .gd and game.gp). Blank: <level>-part. "
                    "Set it to keep your own <level>-part.gc: the addon then never writes over it or deletes it")
    tasks: CollectionProperty(type=OGTaskRow)
    load_cmds: CollectionProperty(type=OGCommandRow)
    alt_load_cmds: CollectionProperty(type=OGCommandRow)
    priority: IntProperty(name="Priority", default=100, min=0, max=1000,
                          description="Which of two loaded levels counts as the main one (lower wins). Vanilla: 100, "
                                      "some 200")
    wait_for_load: BoolProperty(name="Wait For Load", default=True,
                                description="Wait until the level is fully loaded before it's displayed")
    wall_angle: FloatProperty(name="Automatic Wall Angle", default=45.0, min=-1.0, max=90.0,
                              description="Faces steeper than this angle are walls (Jak can't stand on them). -1 = off")
    orb_count: StringProperty(
        name="Orb Count", default="",
        description="Orbs in this level (its progress page). Blank: counted from the actors (orbs, crates, orb caches, "
                    "enemy drops, pipe game, plant boss ...); a number: used as is")
    double_sided: BoolProperty(name="Double Sided Collision", default=False,
                               description="Collide with both sides of every face. Doubles the collision mesh")
    show_visuals: BoolProperty(name="Visuals", default=False)
    show_gameplay: BoolProperty(name="Gameplay", default=False)
    show_sound: BoolProperty(name="Sound & Music", default=False)
    show_others: BoolProperty(name="Others", default=False)
    show_commands: BoolProperty(name="Commands", default=False)


def settings(col):
    return col.og_level if col is not None else None


def mood_name(col):
    """The level's mood name (village1, or the custom one without *...-mood*)."""
    m = str(col.get("og_mood", "village1") or "village1") if col is not None else "village1"
    if m == "custom":
        v = col.og_level.mood_custom.strip().lstrip("'")
        if v.startswith("*") and v.endswith("-mood*"):
            v = v[1:-len("-mood*")]
        return v or "village1"
    return m


_SYMBOL_RX = r"[^\s()\"';]+"


def goal_symbol_ok(v) -> bool:
    """v can be written as a GOAL symbol (no spaces, brackets, quotes or ;): what goes into the shared files
    (level-info.gc, load-boundary-data.gc) as 'name / name."""
    import re as _re
    return bool(v) and _re.fullmatch(_SYMBOL_RX, v) is not None


def _not_symbol(what, v, used):
    from .export.paths import log
    log(f"WARNING: {what} '{v}' isn't a symbol (no spaces, brackets or quotes): not written, {used} used")


def mood_value(col):
    """level-info :mood symbol (a custom name that isn't a GOAL symbol: village1's, with a warning)."""
    m = str(col.get("og_mood", "village1") or "village1") if col is not None else "village1"
    if m == "custom":
        v = col.og_level.mood_custom.strip().lstrip("'")
        if v.startswith("*"):
            if goal_symbol_ok(v):
                return f"'{v}"
            _not_symbol("Custom mood", v, "*village1-mood*")
            return "'*village1-mood*"
    v = mood_name(col)
    if not goal_symbol_ok(v):
        _not_symbol("Custom mood", v, "*village1-mood*")
        return "'*village1-mood*"
    return f"'*{v}-mood*"


def mood_func_value(s, mood_default):
    """level-info :mood-func symbol (a custom name that isn't a GOAL symbol: skipped with a warning, the
    default function used)."""
    def _auto():
        # "Same as mood" with a custom mood: the game has no update-mood-<custom> (a crash at level load):
        # the game's default function
        from .data import MOOD_LEVELS
        if mood_default not in {x[0] for x in MOOD_LEVELS} | {"village1"} or not goal_symbol_ok(mood_default):
            return "'update-mood-default"
        return f"'update-mood-{mood_default}"
    if s is None or s.mood_func == "AUTO":
        return _auto()
    if s.mood_func == "CUSTOM":
        v = s.mood_func_custom.strip().lstrip("'")
        if v and not goal_symbol_ok(v):
            out = _auto()
            _not_symbol("Mood function", v, out.lstrip("'"))
            return out
        if v:
            return f"'{v}"
        return f"'update-mood-{mood_default}" if goal_symbol_ok(mood_default) else "'update-mood-default"
    return f"'update-mood-{s.mood_func}"


def ocean_value(s):
    if s is None or s.ocean == "NONE":
        return "#f"
    if s.ocean == "HIDDEN":
        return "'none"
    if s.ocean == "CUSTOM":
        v = s.ocean_custom.strip().lstrip("'")
        if v and not goal_symbol_ok(v):
            raise RuntimeError(f"Ocean name '{v}' isn't a symbol (no spaces, brackets or quotes): it goes into the "
                               "shared level-info.gc")
        return f"'{v}" if v else "#f"
    return f"'*ocean-map-{s.ocean}*"


def auto_tasks(s):
    """[(name, id)] of the custom tasks set to this level (added to its tasks)."""
    from .tasks import settings
    col = s.id_data if s is not None else None
    ts = settings()
    if col is None or not ts.enabled:
        return []
    return [(t.name, t.task_id) for t in ts.tasks if t.name and t.level == col.name]


def tasks_value(s):
    """level-info :tasks: the custom tasks of the level, then the listed ones."""
    if s is None:
        return "'()"
    from .tasks import task_value
    nums = [i for _n, i in auto_tasks(s)]
    for v in (task_value(r.task) for r in s.tasks):
        if v and v not in nums:
            nums.append(v)
    return f"'({' '.join(str(n) for n in nums)})" if nums else "'()"


def bsphere_linked(s):
    """(x, y, z, r) game metres of the linked sphere empty, None when not set."""
    ob = s.bsphere if s is not None else None
    if ob is None:
        return None
    p = ob.matrix_world.translation
    r = ob.empty_display_size * max(ob.matrix_world.to_scale())
    return p.x, p.z, -p.y, r             # Blender -> game axes


def bsphere_auto(points):
    """(x, y, z, r) game metres computed from the checkpoints' game positions [(x, y, z)]: centre = their mean
    (y + 2 m), radius = the farthest one + 64 m (the engine counts the level "nearby" before the player reaches it).
    None without checkpoints (the export then writes a ~40 km sphere that always passes)."""
    if not points:
        return None
    import math
    cx = sum(p[0] for p in points) / len(points)
    cy = sum(p[1] for p in points) / len(points) + 2.0
    cz = sum(p[2] for p in points) / len(points)
    r = max(math.sqrt((p[0] - cx) ** 2 + (p[1] - cy) ** 2 + (p[2] - cz) ** 2) for p in points) + 64.0
    return cx, cy, cz, r


def level_bsphere(points, s):
    """The level-info :bsphere (x, y, z, r) game metres the export writes: the linked empty, else computed from
    the checkpoints; None: neither (the export's always-passing fallback)."""
    return bsphere_linked(s) or bsphere_auto(points)


def sphere_form(sp):
    """(new 'static 'sphere ...) of (x, y, z, r) game metres."""
    gx, gy, gz, r = sp
    return (f"(new 'static 'sphere :x {round(gx * 4096.0, 1)} :y {round(gy * 4096.0, 1)}"
            f" :z {round(gz * 4096.0, 1)} :w {round(r * 4096.0, 1)})")


def bsphere_value(s):
    """(new 'static 'sphere ...) from the linked empty, None when not set."""
    sp = bsphere_linked(s)
    return sphere_form(sp) if sp is not None else None


class OG_OT_LevelTaskAdd(bpy.types.Operator):
    """Add a task of this level"""
    bl_idname = "og.level_task_add"
    bl_label = "Add Task"
    bl_options = {"UNDO"}

    def execute(self, ctx):
        from .collections import _active_level_col
        col = _active_level_col(ctx.scene)
        if col is None:
            return {"CANCELLED"}
        col.og_level.tasks.add()
        return {"FINISHED"}


class OG_OT_LevelTaskRemove(bpy.types.Operator):
    """Remove this task"""
    bl_idname = "og.level_task_remove"
    bl_label = "Remove Task"
    bl_options = {"UNDO"}
    index: IntProperty()

    def execute(self, ctx):
        from .collections import _active_level_col
        col = _active_level_col(ctx.scene)
        if col is None or not (0 <= self.index < len(col.og_level.tasks)):
            return {"CANCELLED"}
        col.og_level.tasks.remove(self.index)
        return {"FINISHED"}


from . import level_counts as _level_counts
from . import project_settings as _project

CLASSES = (OGTaskRow, OGLevelSettings, OG_OT_LevelTaskAdd, OG_OT_LevelTaskRemove,
           *_level_counts.CLASSES, *_project.CLASSES)


def register_props():
    bpy.types.Collection.og_level = PointerProperty(type=OGLevelSettings)
    _project.register_props()


def unregister_props():
    _project.unregister_props()
    if hasattr(bpy.types.Collection, "og_level"):
        del bpy.types.Collection.og_level
