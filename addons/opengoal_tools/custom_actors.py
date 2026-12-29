"""OpenGOAL Actors tab: custom actors (your own art groups: model, skeleton, animations).

Each custom actor is a collection under "Custom Actors" (not part of any level) with a Model
collection (meshes + their armature) and a Collision collection (simple meshes, optional). The
export (export/actors_export.py) writes custom_assets/jak1/models/custom_levels/<name>.glb and a
(build-actor "<name>") line in game.gp; a level that places it (an ACTOR_<name>_ empty) gets it in
its custom_models and its <name>-ag.go in the .gd. Templates: Art group (no code: the game's
viewer process shows it playing its first animation), Basic actor (generated code), Camera
animation (a 'camera' bone: pickable in the pov-camera choices, pov.py; a level that plays it
loads it like a placed one), Cell animation (cell.py: one rig with root, the shot camera and the fuel
cell's bones, split by the export into two art groups <name> and <name>-cell; pickable in the actors'
cell animation choices).

OpenGOAL v0.3.6 to 0.3.x binds each vertex to the bone before its own (PR #4371, fixed by #4492 /
commit ef0f1af, release 0.4.0): the export counters it on the exported file (Bone index fix, Build
Settings; Auto asks versions.bone_shift_bug).
"""
from __future__ import annotations

import re

import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty, FloatVectorProperty,
                       IntProperty,
                       PointerProperty, StringProperty)

from . import custom_water as CW

ROOT_COL = "Custom Actors"
MAX_BONES = 100
# The template list. A .blend stores an actor's template as the item's NUMBER (the 5th field), so every item keeps
# its number for good: 0-10 are the ones of release 2026.12.05 (art_group ... bridge, camera); a new template takes
# the next free number (water: 11; then 12 ...). The list order is only the display order (the Template menus): new
# templates go at the bottom, except water (shown above Camera animation).
TEMPLATES = [("art_group", "Art group", "Only the art group (model, skeleton, animations): no code. In a level "
                                        "it plays its first animation", "BRUSH_DATA", 0),
             ("basic", "Basic actor", "An actor with code: plays its idle animation, an animation when triggered, "
                                      "collision from the Collision meshes and spheres", "PACKAGE", 1),
             ("platform", "Platform", "A floating platform (a child of the game's plat): your model and "
                                      "collision; placed, it gets the Path / Sync settings like the Floating "
                                      "Platform, Jak rides it, it bobs when landed on", "MESH_PLANE", 2),
             ("nav_enemy", "Nav enemy", "An enemy (a child of the game's nav-enemy, like babak): walks its nav "
                                        "mesh, notices and chases Jak, dies when attacked; its animations by role",
              "MOD_ARMATURE", 3),
             ("button", "Button", "A button (a child of the game's basebutton): Jak flops on it (or punches, "
                                  "shoots it ... Button panel; or it gets 'trigger) and it plays its press animation, "
                                  "then notifies; the Wall Button's "
                                  "settings (timeout, notify actor, chain)", "EVENT_RETURN", 4),
             ("crate", "Crate", "A crate (a child of the game's crate): your model and collision; placed, the "
                                "Crate settings (type = what breaks it: wood / iron / steel / dark eco, contents)",
              "OUTLINER_OB_LIGHT", 5),
             ("door", "Door", "A door (a child of the game's eco-door): opens with blue eco / when Jak comes close / "
                              "on 'trigger, closes by itself or after a time; placed, the Eco Door settings (one-way, "
                              "auto-close, lock by a button)", "EVENT_RETURN", 6),
             ("collectable", "Collectable", "A collectable item: collected on touch or attack (or pulled by "
                                            "blue eco), gives a game pickup / triggers an actor / counts itself, "
                                            "respawns as you choose", "OUTLINER_OB_LIGHT", 7),
             ("rigid", "Rigid body", "A physics platform (a child of the game's rigid-body-platform, like the "
                                    "pontoons): floats on water or in mid-air, tilts and sinks under Jak, pushed "
                                    "by flops / bonks; collision like a Basic actor's (stand on it, hurts, breaks)",
              "PHYSICS", 8),
             ("bridge", "Rope bridge", "A rope bridge (a child of the game's ropebridge): planks on bones that "
                                       "sag and swing under Jak (Make Bridge Rig makes the skeleton, placeholder "
                                       "planks / ropes and the plank collision)", "MOD_ARRAY", 9),
             ("water", "Water", "Water / mud / tar / lava / dark eco / electric water (a child of the game's water-vol): a plane with "
                                "waves (a grid of bones the code moves like the game's ripples; Generate Water "
                                "Plane), Jak wades / swims in it, floaters linked to it follow its waves",
              "MOD_OCEAN", 11),
             ("camera", "Camera animation", "A camera art group: a bone named 'camera' (its animations are the "
                                            "shots). Played by a Camera animation actor or an actor's camera choice",
              "CAMERA_DATA", 10),
             ("cell", "Cell animation", "A power cell animation (cell.py): the fuel cell's skeleton (Make Cell Rig; "
                                        "its shell opens with an Open / close value) and an optional camera. Played "
                                        "by an actor giving a cell (race ring ...) or a Cell animation actor",
              "SOLO_ON", 12)]
TEMPLATE_LABELS = {t[0]: t[1] for t in TEMPLATES}
TEMPLATE_PARENT = {"platform": "plat", "nav_enemy": "nav-enemy", "button": "basebutton", "crate": "crate", "door": "eco-door",
                   "rigid": "rigid-body-platform", "bridge": "process-drawable",
                   "water": "water-vol"}   # the game type placed actors are a child of
# the list's / spawn list's icon per template: the Spawn Objects category icons (spawn_items.CATEGORY_ICONS)
TEMPLATE_ICONS = {t[0]: t[3] for t in TEMPLATES}
# nav enemy animation roles: (role, nav-enemy-info field, needed: True / "jump" (Can jump) / False, fallback role)
NAV_ROLES = [("idle", "idle-anim", True, None), ("walk", "walk-anim", True, "idle"),
             ("notice", "notice-anim", True, "idle"), ("run", "run-anim", True, "walk"),
             ("die", "die-anim", True, "idle"), ("turn", "turn-anim", False, "walk"),
             ("victory", "victory-anim", False, "idle"), ("taunt", "taunt-anim", False, "victory"),
             ("jump", "jump-anim", "jump", "run"), ("jump-land", "jump-land-anim", "jump", "idle")]
NAV_KINDS = [("WALK", "Walking", "Walks its nav mesh (like babak)"),
             ("FLOAT", "Floating", "Flies over its nav mesh, bobbing, and climbs / dives after Jak (like the "
                                   "puffer)"),
             ("SWIM", "Swimming", "Swims at a depth below the water surface over its nav mesh (like the "
                                  "jungle fish); placed: its Water height")]
# templates getting the Idle & Death panel, and which parts of it
LIFE = ("basic", "platform", "button", "crate", "door", "collectable", "rigid")
IDLE_ANIM = ("basic", "platform", "crate", "collectable", "rigid")     # (door: its open animation; button: its press)
DYING = ("basic", "crate", "collectable", "rigid")                     # (basic: when a collision breaks it)
SYNCED = ("basic", "crate", "collectable")
EXPLODING = ("basic", "crate", "collectable", "rigid")                 # Explode on death
CAM_BONE = "camera"
FOV_K = 14.941477 / 20.3          # the game's FOV from the camera joint's x scale: 2 atan(FOV_K / sx)
ORIGINS = [("MODEL", "Model's position", "The model mesh's origin (the first mesh of the Model collection)"),
           ("ARMATURE", "Armature's position", "The armature's origin"),
           ("CENTER", "Collection's center of mass", "The middle of all the model's vertices"),
           ("WORLD", "Blender origin", "The scene's origin (0, 0, 0)")]
SOLIDS = [("SOLID", "Solid", "Jak stands on it, it blocks him"),
          ("RIDE", "Solid, carries Jak", "Solid, and Jak moves with it when standing on it"),
          ("NONE", "Not solid", "Jak goes through (for touch reactions)")]
TOUCHES = [("NONE", "Nothing", "Touching it does nothing"),
           ("HURT", "Hurts Jak", "Jak takes a hit when touching it"),
           ("DEADLY", "Deadly", "Jak dies when touching it"),
           ("TRIGGER", "Plays 'trigger anim", "Touching it plays the actor's 'trigger animation")]
ATTACKS = [("NONE", "Nothing", "Jak's attacks do nothing to it"),
           ("TRIGGER", "Plays 'trigger anim", "Punching / spinning / flopping it plays the actor's 'trigger animation"),
           ("BREAK", "Breaks the actor", "Attacking it removes the actor (for good: saved with the game)")]
# prim-id bits the generated code tests (touching-shapes-entry prims-touching?)
PRIM_BITS = {("touch", "HURT"): 1, ("touch", "DEADLY"): 2, ("touch", "TRIGGER"): 4,
             ("attack", "TRIGGER"): 8, ("attack", "BREAK"): 16}
BONE_FIX = [("AUTO", "Auto", "On only for an OpenGOAL with the bone shift: releases 0.3.6 to 0.3.x, or a dev / "
                             "mod-base clone without the upstream fix (jak-project commit ef0f1af, release 0.4.0)"),
            ("ON", "Always", "Always counter the bone shift"),
            ("OFF", "Never", "Never (an OpenGOAL with the upstream fix)")]
# The render bucket: build-actor's :texture-bucket N (the art group's 'texture-bucket lump), the level bucket the game
# draws the actor in (process-drawable.gc: foreground-sink-group N; 4 counts as 2): it sets the draw order. The number
# is the value written (and stored in the .blend). Background is build-actor's default (game.gp; no option written).
BUCKETS = [("BACKGROUND", "Background (0)",
            "Drawn with the level's background meshes (tfrag), before Jak and the other actors and before the shadows: "
            "shadows fall on it. build-actor's default (game.gp) and every custom actor's so far: solid models "
            "(platforms, crates, doors, rocks)", 0),
           ("ACTORS", "Actors (1)",
            "Where the game draws its own actors (the default of an art group without the setting: Jak, Daxter, the "
            "enemies, most game objects), after the shadows: no shadow falls on it", 1),
           ("WATER", "Water / see-through (2)",
            "The water bucket: drawn after every actor and Jak, blended and without depth writes, so what is behind "
            "it (Jak half under it) shows through. The game's water surfaces (water-anim, e.g. the Lost Precursor "
            "City water); for alpha blended materials (water, glass, ghosts). Opaque parts stay opaque but can draw "
            "over each other in the wrong order", 2)]


def clean(s):
    return re.sub(r"[^a-z0-9-]+", "-", s.strip().lower()).strip("-")


def export_inputs(a):
    """What an export depends on besides the meshes / bones (those mark needs_export through the
    depsgraph handler): animations, origin, collision choice, template."""
    parts = [a.template, a.origin, str(a.coll_meshes), a.armature.name if a.armature else ""]
    parts += [f"{x.track}:{int(x.include)}" for x in a.anims]
    n = render_bucket(a)                           # (its build line's :texture-bucket, Auto or picked: a liquid /
    if n:                                          # material change shows; bucket 0: the signature as before)
        parts.append(f"bucket:{n}")
    if is_view(a):                                 # (a variant: its own tracks too)
        parts += ["variant", art_name(a)] + export_tracks(a)
    return "|".join(parts)


def code_signature(scene, a):
    """The code the actor gets now (to tell an always-loaded one needs exporting again)."""
    if a.template not in CODED:
        return ""
    if a.code_text is not None:
        return str(hash(a.code_text.as_string()))
    try:
        from .export.actors_export import actor_gc
        return str(hash("\n".join(actor_gc(scene, a))))
    except Exception:
        return "?"


def changed(scene, a):
    """'' when the exported files are up to date, else what changed (model / code; with variants: the first
    variant that changed)."""
    if uses_variants(a) and not is_view(a):
        views = variant_views(a)
        if not views:
            return "no variant yet"
        for va in views:
            why = _model_changed(scene, va)
            if why:
                return f"variant '{va.variant.name}': {why}"
    else:
        why = _model_changed(scene, a)
        if why:
            return why
    if a.code_place in ("ALWAYS", "OWN") and a.code_sig != code_signature(scene, a):
        return "code changed"
    return ""


def changed_cached(scene, a):
    """changed() for panel / list draws (every row, every redraw: file checks and code generation per variant): kept
    until an edit (_SGEN), an object of it changing (_DIRTY) or its export state (signatures, needs_export) moves;
    every add-on operator (an export too) drops it (required.track_operators: bump)."""
    key = (scene.name, a.as_pointer(), _SGEN[0], len(_DIRTY), a.name, a.needs_export, a.export_sig, a.code_sig,
           tuple((v.needs_export, v.export_sig) for v in a.variants))
    c = _CHANGED.get(key)
    if c is None:
        if len(_CHANGED) > 256:
            _CHANGED.clear()
        c = _CHANGED[key] = changed(scene, a)
    return c


_CHANGED: dict = {}


def _model_changed(scene, a):
    if not glb_exported(a):
        return "never exported"
    if is_dirty(scene, a) or a.export_sig != export_inputs(a):
        return "model, collision or animations changed"
    return ""


def glb_exported(a):
    try:
        from .export.actors_export import glb_path
        return glb_path(art_name(a)).exists()
    except Exception:
        return True


_EXPORTING = []

# What the last depsgraph update was (the first add-on handler works it out; the others read it):
#   "select": only the selection / active object changed (a click)
#   "light":  only moves (transform-only updates) and geometry edits of plain level meshes
#             (collections.mesh_panels: Collision / NavMesh / Export As: not a nav-mesh, volume, custom
#             actor mesh ...), e.g. every frame of a drag or of an Edit Mode vertex move
#   "edit":   anything else
CHANGE = ["edit"]
_SEL = [None]                 # selection signature at the last update
EXPECT_FLIP = [False]         # model_preview._snap_later's own update (previews' hide_select) is running


def _sel_sig():
    """(active object, number selected, active level): cheap on every update (no list of the selection; a
    selection change it misses only counts as an edit: caches rebuilt, as before)."""
    ctx = bpy.context
    vl = getattr(ctx, "view_layer", None)
    if vl is None:
        return None
    act = vl.objects.active
    props = getattr(getattr(ctx, "scene", None), "og_props", None)
    return (act.as_pointer() if act is not None else 0, len(vl.objects.selected),
            str(getattr(props, "active_level", "") or "") if props is not None else "")


def _plain_mesh(o):
    from .collections import mesh_panels, MESH_PANELS_ALL
    return o.type == "MESH" and mesh_panels(o) == MESH_PANELS_ALL


def classify(depsgraph):
    """"select" / "light" / "edit" (see CHANGE) for this depsgraph update."""
    sig, old = _sel_sig(), _SEL[0]
    # (the selection changed, the active level didn't: switching levels counts as an edit)
    sel_changed = sig is not None and old is not None and sig[:2] != old[:2] and sig[2] == old[2]
    _SEL[0] = sig
    ups = list(depsgraph.updates)
    if not ups:
        return "edit"
    if EXPECT_FLIP[0] and all(
            (isinstance(u.id, bpy.types.Scene) and not (u.is_updated_transform or u.is_updated_geometry
                                                         or u.is_updated_shading))
            or (isinstance(u.id, bpy.types.Collection) and not (u.is_updated_transform or u.is_updated_shading))
            or (isinstance(u.id, bpy.types.Object) and not (u.is_updated_transform or u.is_updated_geometry))
            for u in ups):
        return "select"           # (model_preview's snapping flags after a click: the relations, nothing edited)
    if all(isinstance(u.id, bpy.types.Scene) and not (u.is_updated_transform or u.is_updated_geometry
                                                      or u.is_updated_shading) for u in ups):
        return "select" if sel_changed else "edit"
    plain_data, meshes = set(), []
    for u in ups:
        if u.is_updated_shading:
            return "edit"
        idd = u.id.original
        if isinstance(idd, bpy.types.Object):
            if u.is_updated_transform and not u.is_updated_geometry:
                continue                          # (parenting rebuilds relations: every object gets a shading update)
            if u.is_updated_geometry and _plain_mesh(idd):
                plain_data.add(idd.data)
                continue
            return "edit"
        if isinstance(idd, bpy.types.Mesh) and u.is_updated_geometry and not u.is_updated_transform:
            meshes.append(idd)
            continue
        return "edit"
    return "light" if all(m in plain_data for m in meshes) else "edit"


@bpy.app.handlers.persistent
def _on_depsgraph_first(scene, depsgraph):
    """First add-on depsgraph handler: what changed (CHANGE) and the cache generations. A click (selection) bumps
    neither, a move / plain level mesh edit only _GEN (caches that follow positions or geometry), anything else
    both (_SGEN: caches of names, links, properties, collections)."""
    _PASS["ids"] = None                     # (updated_ids: this pass's own)
    try:
        kind = classify(depsgraph)
    except Exception:
        kind = "edit"
    CHANGE[0] = kind
    if kind != "select":
        _GEN[0] += 1
    if kind == "edit":
        _SGEN[0] += 1


_PASS = {"ids": None, "key": None, "moved": set(), "rebuild": False}


def updated_ids(depsgraph):
    """{ID type (bpy.types.Object, Mesh ...): set of original IDs} updated in this depsgraph pass, built once
    for every handler that needs it (adding / deleting an object rebuilds the relations: every object of the
    file is in the updates, thousands). _on_depsgraph_first starts each pass without it."""
    ups = depsgraph.updates
    key = (depsgraph.as_pointer(), len(ups))
    g = _PASS["ids"]
    if g is None or _PASS["key"] != key:
        g, moved, rebuild = {}, set(), False
        for u in ups:
            i = u.id
            if i is not None:
                i = i.original
                g.setdefault(type(i), set()).add(i)
                if isinstance(i, bpy.types.Object):
                    if u.is_updated_transform or u.is_updated_geometry:
                        moved.add(i)
                    else:
                        rebuild = True
        _PASS.update(ids=g, key=key, moved=set() if rebuild else moved, rebuild=rebuild)
    return g


def edited_objects(depsgraph):
    """The objects of this pass that moved or whose geometry changed. None in a relations rebuild (an object added
    / deleted anywhere: every object is in the updates, the untouched ones shading-only; Blender 5 re-evaluates
    deformed meshes' geometry and the rigs' actions too): _on_depsgraph then goes by each actor's members."""
    updated_ids(depsgraph)
    return _PASS["moved"]


def bump():
    """Something changed outside a depsgraph update (an add-on operator, a property without one): drop every
    draw cache."""
    _GEN[0] += 1
    _SGEN[0] += 1


@bpy.app.handlers.persistent              # (kept through File > Open: else no dirty tracking after a load)
def _on_depsgraph(scene, depsgraph):
    """Marks custom actors whose objects / actions changed (needs exporting again)."""
    if _EXPORTING or CHANGE[0] == "select" or not getattr(scene, "og_custom_actors", None):
        return
    # (mesh / armature / curve data too: an edit-mode vertex or bone edit can update only the data)
    upd = updated_ids(depsgraph)
    obj_ids = edited_objects(depsgraph)
    act_ids = upd.get(bpy.types.Action, set())
    data_ids = set()
    for t, s in upd.items():
        if issubclass(t, (bpy.types.Mesh, bpy.types.Armature, bpy.types.Curve)):
            data_ids |= s
    if not (upd.get(bpy.types.Object) or act_ids or data_ids):
        return
    if _PASS.get("rebuild"):
        act_ids, data_ids = set(), set()            # (a relations rebuild: only added / removed members count)
    for a0 in scene.og_custom_actors:
        for a in variant_views(a0) or [a0]:         # (variants: each its own export state)
            key = (scene.name, art_name(a))
            if key in _DIRTY or a.needs_export:
                continue
            if is_view(a):
                objs = {o for c in (sub(a, "Model"), sub(a, "Collision")) if c is not None for o in c.all_objects}
            elif a.collection is None:
                continue
            else:
                objs = set(a.collection.all_objects)
            members = frozenset(o.as_pointer() for o in objs)
            gone = _MEMBERS.get(key, members) != members       # (an object added / deleted / unlinked)
            _MEMBERS[key] = members
            datas = {o.data for o in objs if o.data is not None}
            acts = set()
            for arm in (a.armature, getattr(a, "cell_rig", None)):      # (a Cell animation's cell rig too)
                if arm is not None and arm.animation_data:
                    acts |= {s.action for t in arm.animation_data.nla_tracks for s in t.strips if s.action}
            if gone or not objs.isdisjoint(obj_ids) or not acts.isdisjoint(act_ids) or not datas.isdisjoint(data_ids):
                # (only noted here: writing a property inside this handler can recurse and overflow
                # Blender's stack; saved into needs_export on save, cleared by an export)
                _DIRTY.add(key)
                _MEMBERS.pop(key, None)         # (taken again once exported)


_DIRTY: set = set()
_MEMBERS: dict = {}                         # (scene, art name): its objects at the last pass


def is_dirty(scene, a):
    return a.needs_export or (scene.name, art_name(a)) in _DIRTY


@bpy.app.handlers.persistent
def _on_save(*_args):
    for sc in bpy.data.scenes:
        for a0 in getattr(sc, "og_custom_actors", ()):
            for a in [a0] + variant_views(a0):
                if (sc.name, art_name(a)) in _DIRTY:
                    a.needs_export = True


def _custom(etype):
    sc = getattr(bpy.context, "scene", None)
    return next((a for a in getattr(sc, "og_custom_actors", ()) if clean(a.name) == etype), None)


def actor_parent(a):
    """The game type the actor's code is a child of (by its template and options), or None."""
    if a.template == "platform" and a.plat_blue:
        return "plat-eco"
    if a.template == "nav_enemy" and a.nav_kind == "SWIM":
        return "junglefish"                   # (its Water height setting)
    return TEMPLATE_PARENT.get(a.template)


def template_parent(etype):
    """The game type a placed custom actor inherits its settings from (db.parent_chain), or None."""
    a = _custom(etype)
    return actor_parent(a) if a is not None else None


def template_extra_parents(etype):
    """Database parents a placed custom actor also gets by its options (its Sync setting)."""
    a = _custom(etype)
    out = ["custom-actor-sync"] if a is not None and a.use_sync and a.template in SYNCED else []
    if a is not None and a.template == "rigid" and a.rb_float == "OCEAN":
        out.append("custom-actor-water")          # (its water-actor link)
    if a is not None and a.template == "water":
        out.append("custom-water-actor")          # (water-vol's own Water Volume panel off; floaters link it)
    return out


EXPLODE_RE = re.compile(r"_explode", re.I)


def explode_bones(a):
    """The armature's bones that fly apart (name with '_explode')."""
    return [b.name for b in a.armature.data.bones if EXPLODE_RE.search(b.name)] if a.armature is not None else []


def life_props(a):
    """(idle particles, idle sound, dying particles, dying sound) property names: the collectable's are
    its own (collect particles / sound)."""
    if a.template == "collectable":
        return "col_idle_part", "col_idle_sound", "col_collect_part", "col_collect_sound"
    return "idle_part", "idle_sound", "die_part", "die_sound"


def part_props(a):
    """Every particle property its code uses (their level particle files load with the level)."""
    ip, _is, dp, _ds = life_props(a)
    return (ip, dp) + (("button_press_part", "button_down_part") if a.template == "button" else ())


def part_groups(a, objs=None):
    """The particle groups its code uses (non-empty values): the Idle & Death / Button ones, an electric water's
    sparks (their level particle files load with the level, game level groups are copied into its code); objs (a
    level's objects): + the groups its placed electric waters there picked themselves (Water Settings > Sparks)."""
    if a.template == "water":
        w = a.water
        if w.liquid != "ELECTRIC":
            return []
        out = [w.el_part] if w.el_part else []
        if objs is not None:
            from .collections import actor_etype
            from . import custom_water as CW
            n = clean(a.name)
            for o in objs:
                if CW.EL_PART_KEY in o and actor_etype(o) == n:
                    g = CW.el_value(o, w, CW.EL_PART_KEY, "el_part")
                    if g and g not in out:
                        out.append(g)
        return out
    if a.template not in LIFE:
        return []
    return [g for g in (getattr(a, p) for p in part_props(a)) if g]


# the Button panel's "Pressed by": its rows of toggles, then the checkboxes with their own attacks
BUTTON_ROWS = (("button_flop", "button_punch", "button_uppercut", "button_spin"),
               ("button_touch", "button_yellow", "button_nav"))
BUTTON_GROUPS = (("button_red", ("button_red_flop", "button_red_punch", "button_red_uppercut", "button_red_spin")),
                 ("button_flut", ("button_flut_touch", "button_flut_air", "button_flut_run")))


def button_presses(a):
    """The ways a Button is pressed (Button panel): any of them on."""
    return (a.button_touch or a.button_flop or a.button_spin or a.button_punch or a.button_uppercut
            or a.button_yellow or a.button_nav or (a.button_red and button_red_modes(a)) or button_flut_ways(a))


def button_red_modes(a):
    """The attacks pressing it with red eco (Red eco on) that don't press it without."""
    if not a.button_red:
        return []
    return [m for m, red, plain in (("flop", a.button_red_flop, a.button_flop), ("punch", a.button_red_punch, a.button_punch),
                                    ("uppercut", a.button_red_uppercut, a.button_uppercut), ("spin", a.button_red_spin, a.button_spin))
            if red and not plain]


def button_flut_ways(a):
    """How Jak on the Flut Flut presses it (Flut Flut on): 'touch' (standing on it), 'air' (its air attack: the dive
    and its landing), 'run' (its running attack); [] when off. (Touch on already presses it for any Jak.)"""
    if not a.button_flut:
        return []
    return [w for w, on in (("touch", a.button_flut_touch and not a.button_touch), ("air", a.button_flut_air),
                            ("run", a.button_flut_run)) if on]


def _db_changed(self, ctx):
    from . import db
    db.invalidate()                       # the placed actors' settings follow the template
    _rename_collections(self)
    CW.ensure_template(self)
    try:
        from .spawn_items import populate_spawn_list
        if ctx is not None and ctx.scene is not None:
            populate_spawn_list(ctx.scene)   # its Custom Types row
    except Exception:
        pass


def _rename_collections(a):
    """The actor's collections follow its name (<name>, <name>.Model ...); its placed ACTOR_<old>_
    empties become ACTOR_<new>_ (their etype is the name)."""
    c = a.collection
    n = clean(a.name)
    if c is None or not n or c.name == n or n in bpy.data.collections:
        return
    old = c.name
    # (its variants' collections too: <name>.Model.<variant> ..., and the previews: <name>.Preview[.<variant>])
    for ch in list(c.children_recursive) + [x for x in bpy.data.collections if x.name.startswith(f"{old}.Preview")]:
        if ch.name.startswith(old + "."):
            ch.name = n + ch.name[len(old):]
    c.name = n
    # the placed actors: their links / waypoints / previews follow (actor_rename); then anything else left with
    # the old prefix (a deleted actor's waypoints ...)
    from .actor_rename import rename_objects
    from .collections import is_actor
    pre = f"ACTOR_{old}_"
    rename_objects({o: f"ACTOR_{n}_" + o.name[len(pre):] for o in bpy.data.objects
                    if o.library is None and is_actor(o) and o.name.startswith(pre)})
    for o in bpy.data.objects:
        if o.name.startswith(pre):
            o.name = f"ACTOR_{n}_" + o.name[len(pre):]


def _armature_poll(self, ob):
    return ob.type == "ARMATURE"


# ── variants ───────────────────────────────────────────────────────────────
# An actor with Use variants on has one code (its etype) and an art group per variant (<name>-<variant>-ag: its
# own model, collision, armature); a placed one picks its variant with the 'variant lump (a symbol). The code
# picks the variant's skeleton group and collision setup (export/actors_export.py: variant_code).

VARIANT_LUMP = "variant"
VARIANT_KEY = "og_ca_variant"            # the placed actor's field (Actor Settings / Spawn Objects)
# per-variant data a VariantView reads / writes on the variant (the rest: the actor's)
_VFIELDS = ("armature", "needs_export", "export_sig", "coll_data", "anim_reach")


class VariantView:
    """A custom actor seen through one of its variants: the variant's Model / Collision collections (sub), its
    armature and export data (coll_data, anim_reach, export state); every other setting is the actor's. The
    add-on's functions taking an actor work on it as on the actor (checks, export, code, bounds, origin)."""
    __slots__ = ("actor", "variant")

    def __init__(self, a, v):
        object.__setattr__(self, "actor", a)
        object.__setattr__(self, "variant", v)

    def __getattr__(self, k):
        return getattr(self.variant if k in _VFIELDS else self.actor, k)

    def __setattr__(self, k, val):
        setattr(self.variant if k in _VFIELDS else self.actor, k, val)
        if k == "armature":
            _sync_main(self.actor)


def is_view(a):
    return isinstance(a, VariantView)


def uses_variants(a):
    """Use variants on (templates with code only: an art group / camera has no code to pick one)."""
    return bool(getattr(a, "use_variants", False)) and a.template in CODED and a.template != "water"


def variant_views(a):
    """A view per variant ([] without variants; a view itself: [])."""
    if is_view(a) or not uses_variants(a):
        return []
    return [VariantView(a, v) for v in a.variants]


def variant_names(a):
    return [clean(v.name) for v in a.variants] if uses_variants(a) else []


def art_name(a):
    """Its art group's name (<name>-ag): <name>, a variant's <name>-<variant>."""
    if is_view(a):
        return f"{clean(a.actor.name)}-{clean(a.variant.name)}"
    return clean(a.name)


def art_names(a):
    """Every art group the actor exports."""
    vs = variant_views(a)
    if a.template == "cell" and not vs:            # (the cell's animations: a second art group)
        return [clean(a.name), f"{clean(a.name)}-cell"]
    return [art_name(v) for v in vs] if vs else ([] if uses_variants(a) else [clean(a.name)])


def view_of(a, variant):
    """The view of the named variant (None: no such variant)."""
    return next((v for v in variant_views(a) if clean(v.variant.name) == variant), None)


def cur(a):
    """What the panels / operators show and edit: the active variant's view (Use variants), else the actor."""
    vs = variant_views(a)
    if not vs:
        return a
    return vs[min(max(a.variant_index, 0), len(vs) - 1)]


def actor_of(a):
    return a.actor if is_view(a) else a


def _sync_main(a):
    """The actor's armature follows its first variant's (the Animations list, the track operators, the bone
    pickers use it)."""
    if uses_variants(a) and len(a.variants):
        arm = a.variants[0].armature
        if a.armature != arm:
            a.armature = arm


def _variant_owner(v):
    """The actor holding variant v (its RNA path: og_custom_actors[i].variants[j])."""
    try:
        m = re.match(r"og_custom_actors\[(\d+)\]", v.path_from_id())
        return v.id_data.og_custom_actors[int(m.group(1))] if m else None
    except (AttributeError, ValueError, IndexError, TypeError):
        return None


def _variants_changed(a, ctx=None):
    """The variant list / a variant's pointers changed: armature, placed settings (the Variant field), spawn list."""
    if a is None:
        return
    _sync_main(a)
    from . import db
    db.invalidate()
    bump()
    try:
        from .spawn_items import populate_spawn_list
        sc = ctx.scene if ctx is not None else bpy.context.scene
        if sc is not None:
            populate_spawn_list(sc)
    except Exception:
        pass


def _variant_ptr_changed(self, ctx):
    _variants_changed(_variant_owner(self), ctx)


def _use_variants_changed(self, ctx):
    _variants_changed(self, ctx)


def _variant_renamed(self, ctx):
    """A variant's name is cleaned (it is a GOAL symbol and part of its art group's name); its collections
    (<actor>.Model.<old> ...) and the placed actors picking it follow."""
    n = clean(self.name)
    if n != self.name:
        self["name"] = n                        # (no callback: we are in it)
    old = self.prev
    a = _variant_owner(self)
    if a is not None and old and n and old != n:
        pv = bpy.data.collections.get(f"{a.collection.name}.Preview.{old}") if a.collection is not None else None
        for c in (self.model, self.collision, pv):
            if c is not None and c.name.endswith("." + old):
                c.name = c.name[:-len(old)] + n
        et = clean(a.name)
        for o in bpy.data.objects:
            if o.name.startswith(f"ACTOR_{et}_") and o.get(VARIANT_KEY) == old:
                o[VARIANT_KEY] = n
    self.prev = n
    _variants_changed(a, ctx)


class OGCustomActorVariant(bpy.types.PropertyGroup):
    """A variant of a custom actor: its own art group (<actor>-<name>-ag) from its own model, collision and
    armature; the code and settings are the actor's."""
    name: StringProperty(name="Name", default="", update=_variant_renamed,
                         description="The variant's name: written in the placed actor's 'variant lump (all variants "
                                     "share the etype); its art group is <actor>-<name>-ag")
    prev: StringProperty(options={"HIDDEN"})
    model: PointerProperty(type=bpy.types.Collection, name="Model", update=_variant_ptr_changed,
                           description="The collection holding this variant's model meshes (and its armature)")
    collision: PointerProperty(type=bpy.types.Collection, name="Collision", update=_variant_ptr_changed,
                               description="The collection holding this variant's collision meshes / spheres")
    armature: PointerProperty(type=bpy.types.Object, name="Armature", poll=_armature_poll,
                              update=_variant_ptr_changed, description="This variant's skeleton (none: one fixed joint)")
    show: BoolProperty(name="Show", default=True)
    needs_export: BoolProperty(default=False, options={"HIDDEN"})
    export_sig: StringProperty(default="", options={"HIDDEN"})
    coll_data: StringProperty(default="", options={"HIDDEN"})
    anim_reach: FloatProperty(default=0.0, options={"HIDDEN"})


def variant_parent_record(etype):
    """The database parent a placed custom actor with variants gets: its Variant field (the 'variant lump), or
    None."""
    a = _custom(etype)
    if a is None or not uses_variants(a) or not len(a.variants):
        return None
    names = [clean(v.name) for v in a.variants if clean(v.name)]
    if not names:
        return None
    return {"etype": "custom-actor-variant", "label": "Custom actor variant",
            "panels": [{"panel": "custom-fields", "fields": [{
                "key": VARIANT_KEY, "label": "Variant", "type": "enum", "default": names[0], "variant": True,
                "lump": {"key": VARIANT_LUMP, "type": "symbol"}, "write_if": "always",
                "note": "Which variant of the custom actor (its model, collision, armature); the first when the "
                        "name is unknown",
                "choices": [{"id": x, "value": x, "label": x} for x in names]}]}]}


def placed_variant(a, o):
    """The variant a placed actor (object o) uses: its Variant field, else (none / unknown) the first."""
    names = variant_names(a)
    if not names:
        return ""
    v = o.get(VARIANT_KEY) if o is not None else None
    return v if v in names else names[0]


AUTO_SIZE_KEY = "og_ca_auto_size"        # a placed actor's automatic empty size (refreshed while it is unchanged)
OLD_AUTO_SIZE = 0.5                      # (placed before automatic sizes: the fixed size they got)


def placed_empty_size(a, o=None):
    """A placed actor's empty size, like the vanilla actors' (model_preview._fit_empty_to_mesh): half the largest
    dimension of its Model meshes (the placed variant's with variants), 2 m with no model / a camera."""
    from mathutils import Vector
    if a is None or a.template in ("camera", "cell"):
        return 2.0
    if variant_names(a):
        a = view_of(a, placed_variant(a, o)) or a
    lo, hi = None, None
    for m in model_objects(a):
        if m.type != "MESH" or m.data is None or not len(m.data.polygons):
            continue
        mw = m.matrix_world
        for c in m.bound_box:
            p = mw @ Vector(c)
            lo = list(p) if lo is None else [min(x, y) for x, y in zip(lo, p)]
            hi = list(p) if hi is None else [max(x, y) for x, y in zip(hi, p)]
    size = max(h - l for h, l in zip(hi, lo)) * 0.5 if lo is not None else 0.0
    return size if size > 0.001 else 2.0


def size_placed_empty(a, o):
    """Give placed actor o its automatic size (remembered: refresh_placed_sizes keeps a size set by hand)."""
    s = placed_empty_size(a, o)
    o.empty_display_size = s
    o[AUTO_SIZE_KEY] = s


def refresh_placed_sizes(a):
    """After an export: the actor's placed empties still at their automatic size follow the model."""
    et = clean(a.name)
    if not et:
        return 0
    n = 0
    for o in bpy.data.objects:
        if o.type != "EMPTY" or not o.name.startswith(f"ACTOR_{et}_") or o.get("og_preview_mesh"):
            continue
        auto = o.get(AUTO_SIZE_KEY, OLD_AUTO_SIZE)
        if abs(o.empty_display_size - float(auto)) > 1e-4:
            continue                             # (set by hand: kept)
        size_placed_empty(a, o)
        n += 1
    return n


def _rename_track(self, ctx):
    """The list's name field renames the armature's NLA track."""
    a = next((x for x in ctx.scene.og_custom_actors if any(e == self for e in x.anims)), None) if ctx else None
    t = track_of(a, self) if a is not None else None
    if t is not None and self.name and t.name != self.name:
        old = t.name
        t.name = self.name
        self.track = t.name
        if self.name != t.name:
            self.name = t.name                          # Blender made it unique
        for p in REF_PROPS:                             # picks naming the old track follow it
            if getattr(a, p, None) == old:
                setattr(a, p, t.name)
        for va in variant_views(a)[1:]:                 # the other variants' track of that name too
            ad = va.armature.animation_data if va.armature is not None and va.armature != a.armature else None
            vt = ad.nla_tracks.get(old) if ad is not None else None
            if vt is not None and ad.nla_tracks.get(t.name) is None:
                vt.name = t.name


class OGCustomActorAnim(bpy.types.PropertyGroup):
    """One NLA track of the actor's armature (an animation)."""
    name: StringProperty(name="Name", update=_rename_track, description="The NLA track's name (the animation's)")
    track: StringProperty(options={"HIDDEN"})
    include: BoolProperty(name="Export", default=True)
    blend: FloatProperty(name="Blend (s)", default=0.0, min=0.0, max=5.0, step=5, precision=2,
                         description="Seconds blending from the previous animation into this one when the actor "
                                     "switches to it (0: at once)")


# string properties naming a track (followed on rename)
REF_PROPS = ("trigger_anim", "button_press", "button_idle_anim", "button_pressed_anim", "idle_anim", "die_anim", "door_open_anim", "nav_idle", "nav_walk", "nav_notice_anim", "nav_run", "nav_die",
             "nav_turn", "nav_victory", "nav_taunt", "nav_jump", "nav_jump_land")


def _crate_type_items(self, ctx):
    return _crate_types()


def _crate_pickup_items(self, ctx):
    return _crate_pickups()


def _sfx_enum(self, ctx):
    return _sfx_items()


class OGCustomActor(bpy.types.PropertyGroup):
    name: StringProperty(name="Name", default="", update=_db_changed,
                         description="The art group is <name>-ag; placed actors are etype <name>")
    template: EnumProperty(name="Template", items=TEMPLATES, default="art_group", update=_db_changed)
    collection: PointerProperty(type=bpy.types.Collection, name="Collection")
    armature: PointerProperty(type=bpy.types.Object, name="Armature", poll=_armature_poll,
                              description="The skeleton (none: one fixed joint)")
    cell_rig: PointerProperty(type=bpy.types.Object, name="Cell rig", poll=_armature_poll,
                              description="Cell animation template, first (two-rig) dev version only: its second rig, "
                                          "merged into the armature by Make Cell Rig (cell.py)")
    anims: CollectionProperty(type=OGCustomActorAnim)
    anim_index: IntProperty()
    use_variants: BoolProperty(name="Use variants", default=False, update=_use_variants_changed,
                               description="Variants: the same actor (code, settings, etype) with several models: each "
                                           "variant its own model, collision and armature (its own art group); a "
                                           "placed one picks its variant (its 'variant lump)")
    variants: CollectionProperty(type=OGCustomActorVariant)
    variant_index: IntProperty(description="The variant the panels show (Collision, spheres, bounds)")
    origin: EnumProperty(name="Export origin", items=ORIGINS, default="MODEL",
                         description="The point of the model that is the actor's position in game")
    bounds_auto: BoolProperty(name="Auto", default=True, description="From the model's size")
    bounds: FloatProperty(name="Bounds (m)", default=5.0, min=0.1, unit="LENGTH",
                          description="Radius of the sphere around the actor: too small and it disappears early")
    bucket_auto: BoolProperty(name="Auto render bucket", default=True,
                              description="The render bucket: the level bucket the game draws the actor in, so when "
                                          "it is drawn (before / after Jak, the other actors, the shadows; see-through "
                                          "or not). Auto: the Water template's see-through liquids (water, electric "
                                          "water) and models with an alpha blended material: Water / see-through; "
                                          "the rest: Background (build-actor's default). Off: the one picked here")
    bucket: EnumProperty(name="Render bucket", items=BUCKETS, default="BACKGROUND",
                         description="The level bucket the game draws it in (build-actor :texture-bucket)")
    show_advanced: BoolProperty(name="Advanced settings", default=False)
    # Basic actor
    anim_reach: FloatProperty(default=0.0, options={"HIDDEN"},
                              description="Written by the export: how far its bones move in its animations")
    # Nav enemy
    nav_can_jump: BoolProperty(name="Can jump", default=False,
                               description="It jumps over gaps / up ledges of its nav mesh (needs jump + jump-land)")
    nav_walk_speed: FloatProperty(name="Walk speed (m/s)", default=3.0, min=0.1)
    nav_run_speed: FloatProperty(name="Run speed (m/s)", default=6.0, min=0.1)
    nav_notice: FloatProperty(name="Notice distance (m)", default=30.0, min=0.0,
                              description="It notices Jak this close (in view)")
    nav_proximity: FloatProperty(name="Proximity notice (m)", default=20.0, min=0.0,
                                 description="It notices Jak this close, even behind it")
    nav_stop_chase: FloatProperty(name="Stop chase distance (m)", default=40.0, min=0.0)
    nav_radius: FloatProperty(name="Nav radius (m)", default=1.5, min=0.1,
                              description="Its size on the nav mesh (how close it gets to walls / others)")
    nav_neck: StringProperty(name="Head bone", default="",
                             description="A bone that turns toward Jak: its Z axis (the bone's local Z in Blender) "
                                         "points at him, its Y axis stays up (empty: none)")
    button_press: StringProperty(name="Press", default="",
                                 description="The press animation: up at its first frame, down at its last (empty: "
                                             "the first exported animation)")
    # Door
    door_blue_eco: BoolProperty(name="Blue eco", default=True, description="Opens when Jak comes close with blue eco")
    door_proximity: BoolProperty(name="Proximity", default=False, description="Opens when Jak comes close")
    door_trigger: EnumProperty(name="On 'trigger", items=DOOR_TRIGGER, default="OPEN")
    door_timeout: FloatProperty(name="Close after (s)", default=0.0, min=0.0,
                                description="Closes this long after opening (0: it doesn't)")
    door_hide_open: BoolProperty(name="Hide when open", default=True,
                                 description="Hidden once fully open (the game's doors); off: stays drawn open")
    door_remember: BoolProperty(name="Remember open", default=True,
                                description="Once opened, it opens again when Jak comes close (saved with the game)")
    door_open_dist: FloatProperty(name="Open distance (m)", default=8.0, min=0.5)
    door_close_dist: FloatProperty(name="Close distance (m)", default=12.0, min=0.5,
                                   description="Auto-close (placed setting): closes once Jak is this far")
    door_speed: FloatProperty(name="Speed", default=1.0, min=0.05, description="Speed the open animation plays at")
    door_open_sound: StringProperty(name="Open sound", default="", description="A game sound (empty: none)")
    door_close_sound: StringProperty(name="Close sound", default="", description="A game sound (empty: none)")
    door_lock_sound: StringProperty(name="Lock sound", default="door-lock", description="A game sound (empty: none)")
    door_unlock_sound: StringProperty(name="Unlock sound", default="door-unlock",
                                      description="A game sound (empty: none)")
    door_remove_coll: BoolProperty(name="Remove collision when open", default=True,
                                   description="No collision while open (the game's doors); off: it stays solid")
    # Crate (defaults given to a placed one: its Crate settings)
    crate_type: EnumProperty(name="Type", items=_crate_type_items, description="What breaks it")
    crate_pickup: EnumProperty(name="Contents", items=_crate_pickup_items)
    crate_amount: IntProperty(name="Amount", default=1, min=1, max=5)
    # Where its code goes; export bookkeeping
    code_place: EnumProperty(name="Code", items=CODE_PLACES, default="LEVEL", update=_place_changed)
    # the main collision sphere (the game first checks Jak is inside it) and the nav sphere
    main_mode: EnumProperty(name="Main sphere", items=MAIN_MODES, default="AUTO_ANIM")
    main_bone: StringProperty(name="Follows", default="",
                              description="Bone it moves with (empty: the actor's position); Manual: the sphere's bone")
    nav_mode: EnumProperty(name="Nav sphere", items=NAV_MODES, default="AUTO")
    nav_value: FloatProperty(name="Radius (m)", default=1.0, min=0.1, unit="LENGTH")
    nav_avoid: BoolProperty(name="Avoided by nav enemies", default=False,
                            description="Nav enemies on the same nav mesh walk around it (it needs a nav mesh: its "
                                        "placed settings)")
    needs_export: BoolProperty(default=False, options={"HIDDEN"})
    export_sig: StringProperty(default="", options={"HIDDEN"})
    code_sig: StringProperty(default="", options={"HIDDEN"})
    # Collectable
    col_respawn: EnumProperty(name="Respawn", items=RESPAWNS, default="SAVED")
    col_timer: FloatProperty(name="Respawn after (s)", default=10.0, min=0.1)
    col_give: EnumProperty(name="Gives", items=GIVES, default="NONE")
    col_amount: FloatProperty(name="Amount", default=1.0, min=0.0)
    col_trigger: BoolProperty(name="Send 'trigger to its alt-actor", default=False,
                              description="Collecting it sends 'trigger to the placed one's alt-actor link")
    col_count: BoolProperty(name="Count it (new collectable)", default=False,
                            description="*<name>-count* counts the collected ones (saved with the game when it "
                                        "respawns 'Saved', else for the session) for your own code")
    col_on: EnumProperty(name="Collected by", items=COLLECT_ON, default="TOUCH")
    col_blue: BoolProperty(name="Pulled by blue eco", default=True)
    col_radius: FloatProperty(name="Pickup radius (m)", default=0.8, min=0.1,
                              description="Without collision spheres / meshes: a sphere this size")
    col_idle_part: StringProperty(name="Idle particles", default="")
    col_collect_part: StringProperty(name="Collect particles", default="")
    col_idle_sound: StringProperty(name="Idle sound", default="", description="A looping sound while it waits")
    col_collect_sound: StringProperty(name="Collect sound", default="")
    button_touch: BoolProperty(name="Touch", default=False, description="Jak walking onto it presses it")
    button_flop: BoolProperty(name="Flop", default=True, description="Jak's ground pound presses it (the game's buttons)")
    button_flut: BoolProperty(name="Flut Flut", default=False,
                              description="Jak on the Flut Flut presses it the ways picked here (Touch: walking onto "
                                          "it; its Air attack / Running attack)")
    # (the Flut Flut's ways: Touch on by default, so a button made before them (Flut Flut = walking onto it) is the same)
    button_flut_touch: BoolProperty(name="Touch", default=True,
                                    description="Jak on the Flut Flut walking onto it presses it")
    button_flut_air: BoolProperty(name="Air attack", default=False,
                                  description="The Flut Flut's air attack presses it (its dive and its landing: the "
                                              "game's 'flut-attack in target-flut-air-attack / -hit-ground)")
    button_flut_run: BoolProperty(name="Running attack", default=False,
                                  description="The Flut Flut's running attack presses it (the game's 'flut-attack in "
                                              "target-flut-running-attack)")
    button_spin: BoolProperty(name="Spin", default=False,
                              description="Jak's spin kick presses it (on the ground or in the air: the game's 'spin / "
                                          "'spin-air)")
    button_speed: FloatProperty(name="Press speed", default=2.0, min=0.1,
                                description="Speed the press animation plays at (the game's buttons: 2)")
    # more ways to press it (Jak's attack modes the game sends with 'attack; a nav enemy close)
    button_punch: BoolProperty(name="Punch", default=False, description="Jak's punch presses it (a button on a wall)")
    button_uppercut: BoolProperty(name="Uppercut", default=False,
                                  description="Jak's uppercut presses it (a button on a ceiling)")
    button_yellow: BoolProperty(name="Yellow eco", default=False,
                                description="A yellow eco shot presses it (from a distance)")
    button_nav: BoolProperty(name="Nav enemy", default=False,
                             description="A nav enemy walking onto it presses it")
    button_nav_radius: FloatProperty(name="Nav enemy distance (m)", default=1.5, min=0.1,
                                     description="A nav enemy this close to its position (sideways, up to 2 m "
                                                 "above / below) presses it")
    button_red: BoolProperty(name="Red eco", default=False,
                             description="The attacks picked here press it only while Jak has red eco")
    button_red_flop: BoolProperty(name="Flop", default=False, description="A flop with red eco presses it")
    button_red_punch: BoolProperty(name="Punch", default=False, description="A punch with red eco presses it")
    button_red_uppercut: BoolProperty(name="Uppercut", default=False,
                                      description="An uppercut with red eco presses it")
    button_red_spin: BoolProperty(name="Spin", default=False, description="A spin kick with red eco presses it")
    # idle / pressing / pressed (idle particles / sound: idle_part / idle_sound)
    button_idle_anim: StringProperty(name="Animation", default="",
                                      description="Looped while it is up (empty: it stays at the press "
                                                  "animation's first frame)")
    button_pressed_anim: StringProperty(name="Animation", default="",
                                         description="Looped while it is down (empty: it stays at the press "
                                                     "animation's last frame)")
    button_press_part: StringProperty(name="Pressing particles", default="")
    button_press_sound: StringProperty(name="Pressing sound", default="silo-button",
                                       description="Played when it goes down or up (the game's buttons: "
                                                   "silo-button)")
    button_down_part: StringProperty(name="Pressed particles", default="")
    button_down_sound: StringProperty(name="Pressed sound", default="",
                                      description="A looping sound while it is down")
    snd_idle: StringProperty(name="idle", default="", description="Sound played when its idle animation starts (empty: none)")
    snd_walk: StringProperty(name="walk", default="", description="Sound played when its walk animation starts (empty: none)")
    snd_notice: StringProperty(name="notice", default="", description="Sound played when its notice animation starts (empty: none)")
    snd_run: StringProperty(name="run", default="", description="Sound played when its run animation starts (empty: none)")
    snd_die: StringProperty(name="die", default="", description="Sound played when its die animation starts (empty: none)")
    snd_turn: StringProperty(name="turn", default="", description="Sound played when its turn animation starts (empty: none)")
    snd_victory: StringProperty(name="victory", default="", description="Sound played when its victory animation starts (empty: none)")
    snd_taunt: StringProperty(name="taunt", default="", description="Sound played when its taunt animation starts (empty: none)")
    snd_jump: StringProperty(name="jump", default="", description="Sound played when its jump animation starts (empty: none)")
    snd_jump_land: StringProperty(name="jump-land", default="", description="Sound played when its jump-land animation starts (empty: none)")
    show_nav_anims: BoolProperty(name="Animations", default=True)
    show_nav_sounds: BoolProperty(name="Sounds", default=False)
    nav_idle: StringProperty(name="idle", default="")
    nav_walk: StringProperty(name="walk", default="")
    nav_notice_anim: StringProperty(name="notice", default="")
    nav_run: StringProperty(name="run", default="")
    nav_die: StringProperty(name="die", default="")
    nav_turn: StringProperty(name="turn", default="")
    nav_victory: StringProperty(name="victory", default="")
    nav_taunt: StringProperty(name="taunt", default="")
    nav_jump: StringProperty(name="jump", default="")
    nav_jump_land: StringProperty(name="jump-land", default="")
    plat_particles: BoolProperty(name="Eco particles", default=False,
                                 description="The Floating Platform's blue eco particles under it")
    coll_meshes: BoolProperty(name="Collision meshes", default=False,
                              description="The meshes of its Collision collection are collision (255 vertices each "
                                          "at most; invisible in game)")
    code_text: PointerProperty(type=bpy.types.Text, name="Code",
                               description="Its own code (a text you edit): the level uses it instead of generating "
                                           "the code, so your changes stay")
    coll_data: StringProperty(default="", options={"HIDDEN"},
                              description="Written by the export: the collision prims (joint, sphere positions ...)")
    trigger_anim: StringProperty(name="On 'trigger", default="",
                                 description="Animation played once when another actor sends it 'trigger "
                                             "(a button's notify list ...), then back to the idle (empty: none)")
    # Idle & death (every template with code but the nav enemy; the collectable's particles / sounds are its
    # col_ ones)
    idle_anim: StringProperty(name="Idle", default="",
                              description="The animation it loops while idle (empty: the first exported one)")
    die_anim: StringProperty(name="Dying", default="",
                             description="Played once when it is destroyed / collected, before it disappears "
                                         "(empty: none)")
    idle_part: StringProperty(name="Idle particles", default="")
    idle_sound: StringProperty(name="Idle sound", default="", description="A looping sound while it is there")
    die_part: StringProperty(name="Dying particles", default="")
    die_sound: StringProperty(name="Dying sound", default="")
    part_follow_rot: BoolProperty(name="Follow actor rotation", default=False,
                                  description="Its idle particles turn with it (placed rotation, and when its code "
                                              "turns it): launch offsets, velocities and accelerations but the "
                                              "global ones (the game's launch rotation, lt-part-spawn-rotated). "
                                              "Dying / collect particles are launched unturned")
    use_sync: BoolProperty(name="Sync", default=False, update=_db_changed,
                           description="Placed ones get a Sync setting: the idle animation's speed (1: as made) "
                                       "and phase (0-1: where it starts, to play copies in or out of step)")
    door_open_anim: StringProperty(name="Open", default="",
                                   description="The open animation: closed at its first frame, open at its last "
                                               "(empty: the first exported one)")
    # Exploder joints (the game's joint-exploder: bones named <bone>_explode fly apart)
    exploder: BoolProperty(name="Exploder joints", default=False,
                           description="Bones whose name has '_explode' (arm_explode, arm_explode.01 ...) fly "
                                       "apart when it explodes (<name>-explode in its code)")
    explode_death: BoolProperty(name="Explode on death", default=True,
                                description="It explodes when destroyed / collected")
    explode_time: FloatProperty(name="Pieces last (s)", default=2.0, min=0.1, max=5.0,
                                description="How long the pieces fly before disappearing")
    show_explode_bones: BoolProperty(name="Bones", default=False,
                                     description="The bones found (each: select it in Edit Mode)")
    # Platform: Blue eco (a child of the game's plat-eco)
    plat_blue: BoolProperty(name="Activated by blue eco", default=False, update=_db_changed,
                            description="Still until Jak touches it with blue eco (or comes within its notice "
                                        "distance with it), then it follows its path (the Eco Platform: a child "
                                        "of the game's plat-eco)")
    # Nav enemy kinds
    nav_kind: EnumProperty(name="Kind", items=NAV_KINDS, default="WALK", update=_db_changed)
    float_low: FloatProperty(name="Lowest (m)", default=-2.0, max=0.0,
                             description="How far below its placed height it goes after Jak")
    float_high: FloatProperty(name="Highest (m)", default=4.0, min=0.0,
                              description="How far above its placed height it goes after Jak")
    float_bob: FloatProperty(name="Bob (m)", default=0.5, min=0.0,
                             description="How far it bobs up and down while not chasing")
    swim_depth: FloatProperty(name="Depth (m)", default=1.0, min=0.0,
                              description="How far below the water surface (placed: Water height) it swims")
    # Crate: a custom collectable as its contents
    # Rigid body (rigid-body-platform: where it floats, its control points, its constants)
    rb_float: EnumProperty(name="Floats", items=RB_FLOATS, default="PLACED", update=_db_changed)
    rb_offset: FloatProperty(name="Surface offset (m)", default=1.5,
                             description="Raises the surface it floats on (the default buoyancy holds its control "
                                         "points 1.5 m under the surface: 1.5 rests it at its placed height)")
    rb_wave: FloatProperty(name="Wave (m)", default=0.0, min=0.0,
                           description="Its placed-height surface waves up and down this much (the tar platforms)")
    rb_anchor: BoolProperty(name="Stays in place", default=True,
                            description="A spring pulls it back to its placed position (it only tilts / bobs); off: "
                                        "it drifts when pushed")
    rb_points: IntProperty(name="Control points", default=4, min=1, max=16,
                           description="Points around it where the surface holds it up (in a ring)")
    rb_radius: FloatProperty(name="Ring radius (m)", default=3.0, min=0.0)
    rb_point_y: FloatProperty(name="Ring height (m)", default=0.0,
                              description="The control points' height from its origin")
    show_rb_constants: BoolProperty(name="Constants", default=False)
    rb_drag: FloatProperty(name="Drag", default=2.0, min=0.0, description="Slows its movement in the water")
    rb_buoyancy: FloatProperty(name="Buoyancy", default=2.0, min=0.0,
                               description="Upward push (it rests with its points max depth / buoyancy under the "
                                           "surface)")
    rb_max_depth: FloatProperty(name="Max buoyancy depth (m)", default=3.0, min=0.01)
    rb_gravity_factor: FloatProperty(name="Gravity factor", default=1.0, min=0.0)
    rb_gravity: FloatProperty(name="Gravity (m)", default=80.0, min=0.0)
    rb_weight: FloatProperty(name="Jak's weight (m)", default=35.0, min=0.0,
                             description="How hard Jak standing / hanging on it pushes it down")
    rb_bonk: FloatProperty(name="Bonk factor", default=1.0, min=0.0)
    rb_dive: FloatProperty(name="Flop factor", default=1.0, min=0.0)
    rb_force_dist: FloatProperty(name="Force distance (m)", default=1000.0, min=0.0)
    rb_force_clamp: FloatProperty(name="Force clamp (m)", default=1000000.0, min=0.0)
    rb_force_timeout: FloatProperty(name="Force timeout (s)", default=0.1, min=0.0)
    rb_explosion: FloatProperty(name="Explosion force (m)", default=1000.0, min=0.0)
    rb_lin_damp: FloatProperty(name="Linear damping", default=1.0, min=0.0, max=1.0)
    rb_ang_damp: FloatProperty(name="Angular damping", default=1.0, min=0.0, max=1.0)
    rb_mass: FloatProperty(name="Mass", default=2.0, min=0.01)
    rb_inertia: FloatVectorProperty(name="Inertia (m)", size=3, default=(3.0, 2.0, 3.0), min=0.01,
                                    description="The inertial tensor's x / y / z (game axes)")
    rb_cm: FloatVectorProperty(name="Centre of mass (m)", size=3, default=(0.0, 0.0, 0.0),
                               description="Offset from its origin (game axes: x, y up, z)")
    rb_idle_dist: FloatProperty(name="Wake distance (m)", default=50.0, min=1.0,
                                description="It simulates while Jak is this close")
    rb_sound: StringProperty(name="Push sound", default="", description="Played when Jak pushes it (empty: none)")
    # Rope bridge (ropebridge-tuning)
    br_planks: IntProperty(name="Planks", default=16, min=2, max=35,
                           description="Number of planks (springs; the game allows 35)")
    br_plank_len: FloatProperty(name="Plank length (m)", default=2.0, min=0.25, max=10.0,
                                description="Length of each plank along the bridge (the game's: 2 m)")
    br_width: FloatProperty(name="Width (m)", default=6.0, min=0.25,
                            description="Width of the placeholder planks (Make Bridge Rig)")
    br_show_holes: BoolProperty(name="Add holes", default=False,
                                description="Pick planks to leave out (holes, like the game's bridges)")
    br_holes: StringProperty(default="", options={"HIDDEN"}, description="The planks left out (1-based, comma list)")
    br_sag: FloatProperty(name="Sag (m)", default=1.0, min=0.0,
                          description="How far its middle hangs below its ends at rest (where it starts)")
    show_br_tuning: BoolProperty(name="Tuning", default=False)
    br_gravity: FloatProperty(name="Gravity", default=-22.755556, description="Pull on the planks (the game's: -22.76)")
    br_spring: FloatProperty(name="Spring coefficient", default=0.16384, min=0.0,
                             description="How stiffly the planks pull on each other (the game's: 0.16384)")
    br_mass: FloatProperty(name="Spring mass", default=0.018, min=0.0001, precision=4,
                           description="The planks' mass (the game's: 0.018)")
    br_friction: FloatProperty(name="Friction", default=0.97, min=0.0, max=1.0,
                               description="Velocity kept each step (the game's: 0.97; lower: calmer)")
    br_influence: FloatProperty(name="Rider reach (m)", default=12.0, min=0.0,
                                description="How far along the bridge Jak's weight pulls planks down")
    br_rider_gravity: FloatProperty(name="Rider weight", default=-56.88889,
                                    description="Pull of Jak's weight (the game's: -56.89)")
    br_bonk_dist: FloatProperty(name="Bonk reach (m)", default=12.0, min=0.0)
    br_bonk_force: FloatProperty(name="Bonk force (m)", default=12.0, min=0.0)
    br_bonk_min: FloatProperty(name="Bonk min (m)", default=2.0, min=0.0)
    br_bonk_max: FloatProperty(name="Bonk max (m)", default=19.0, min=0.0)
    water: PointerProperty(type=CW.OGCaWater)          # Water template
    crate_custom: StringProperty(name="Custom contents", default="",
                                 description="A Collectable custom actor it releases when broken (instead of its "
                                             "Crate settings' contents; empty: those)")


class OGCustomActorSettings(bpy.types.PropertyGroup):
    bone_fix: EnumProperty(name="Bone index fix", items=BONE_FIX, default="AUTO",
                           description="OpenGOAL 0.3.6 to 0.3.x (before the upstream fix, release 0.4.0) binds each "
                                       "vertex to the bone before its own: the export "
                                       "adds an end joint and shifts the bone indices by one to counter it")
    apply_modifiers: BoolProperty(name="Apply modifiers", default=True,
                                  description="Export the models with their modifiers applied (Smooth by Angle's "
                                              "sharp edges, Mirror, Bevel ...; the Armature one stays the skinning)")
    auto_switch: BoolProperty(name="Auto switch actor on selection", default=False,
                              description="Selecting a model / collision object or armature of another custom actor "
                                          "(or of another of its variants) makes it the active one in the list")


# ── collections / objects ──────────────────────────────────────────────────

def root_collection(scene, create=False):
    c = bpy.data.collections.get(ROOT_COL)
    if c is None and create:
        c = bpy.data.collections.new(ROOT_COL)
        c["skip_export"] = True
        scene.collection.children.link(c)
    return c


def sub(a, kind, create=False):
    """The actor's Model / Collision collection (a variant's view: the variant's own; create: a new one under the
    actor's)."""
    if is_view(a):
        v = a.variant
        if kind in ("Model", "Collision"):
            c = v.model if kind == "Model" else v.collision
            if c is None and create:
                c = variant_collection(a.actor, kind, clean(v.name))
                setattr(v, kind.lower(), c)
            return c
        a = a.actor
    if a.collection is None:
        return None
    name = f"{a.collection.name}.{kind}"
    c = next((x for x in a.collection.children if x.name == name), None)
    if c is None and create:
        c = bpy.data.collections.new(name)
        if kind == "Collision":
            c.hide_render = True     # collision shapes stay out of renders (still seen in the viewport)
        a.collection.children.link(c)
    return c


def variant_collection(a, kind, vname):
    """A new <actor>.<kind>.<variant> collection under the actor's Model / Collision one."""
    parent = sub(a, kind, create=True)
    if parent is None:
        return None
    name = f"{parent.name}.{vname}"
    c = bpy.data.collections.new(name)
    if kind == "Collision":
        c.hide_render = True
    parent.children.link(c)
    return c


def stray_objects(a):
    """Objects of a variant actor's Model / Collision collections in no variant's collection (not exported)."""
    if not variant_views(a):
        return []
    mine = {o for v in a.variants for c in (v.model, v.collision) if c is not None for o in c.all_objects}
    if a.armature is not None:
        mine.add(a.armature)
    return [o for k in ("Model", "Collision") for c in [sub(a, k)] if c is not None
            for o in c.all_objects if o not in mine and o.type in ("MESH", "EMPTY", "ARMATURE")]


def model_objects(a):
    c = sub(a, "Model")
    return list(c.all_objects) if c is not None else []


def actor_model_meshes(scene, a=None):
    """The models' meshes of one custom actor (a) or of every one (light baking)."""
    acts = [a] if a is not None else list(scene.og_custom_actors)
    return [o for x in acts for o in model_objects(x) if o.type == "MESH" and o.data and len(o.data.polygons)]


def collision_objects(a):
    """The Collision collection's meshes (in name order)."""
    c = sub(a, "Collision")
    return sorted((o for o in c.all_objects if o.type == "MESH"), key=lambda o: o.name) if c is not None else []


def collision_spheres(a):
    """The Collision collection's sphere empties (in name order)."""
    c = sub(a, "Collision")
    return (sorted((o for o in c.all_objects if o.type == "EMPTY" and o.empty_display_type == "SPHERE"
                    and not o.get("og_ca_main") and not o.get("og_ca_nav")), key=lambda o: o.name)
            if c is not None else [])


def main_sphere_object(a):
    """The Manual main sphere's empty (og_ca_main), or None."""
    c = sub(a, "Collision")
    return next((o for o in c.all_objects if o.type == "EMPTY" and o.get("og_ca_main")), None) if c else None


def nav_sphere_object(a):
    """The Manual nav sphere's empty (og_ca_nav), or None."""
    c = sub(a, "Collision")
    return next((o for o in c.all_objects if o.type == "EMPTY" and o.get("og_ca_nav")), None) if c else None


def nav_radius(a):
    """The nav sphere's radius in m (Manual: its empty; older files: the typed radius), None when None."""
    if a.nav_mode == "NONE":
        return None
    if a.nav_mode == "MANUAL":
        o = nav_sphere_object(a)
        return sphere_radius(o) if o is not None else a.nav_value
    return 0.0                                  # (Auto: 3/4 of the main sphere, in the code)


def sphere_radius(o):
    return o.empty_display_size * max(abs(s) for s in o.matrix_world.to_scale())


def used_meshes(a):
    """Collision meshes that become collision (Basic actor, Collision meshes on)."""
    return collision_objects(a) if a.template in COLLIDING and a.coll_meshes else []


COLLIDING = ("basic", "platform", "nav_enemy", "button", "crate", "door", "collectable", "rigid", "bridge")
# (named so the exporter keeps them in order: it sorts the root's children by name)
BRIDGE_START, BRIDGE_END = "bridge_a_start", "bridge_z_end"


def plank_bone(i):
    """The i-th plank's bone (1-based)."""
    return f"bridge_p{i:02d}"


def bridge_holes(a):
    """The planks left out (1-based numbers within the plank count)."""
    out = set()
    for x in (a.br_holes or "").split(","):
        if x.strip().isdigit() and 1 <= int(x) <= a.br_planks:
            out.add(int(x))
    return out


def bridge_bones(a):
    """The bones a bridge needs, in skeleton order (after the root)."""
    return [BRIDGE_START] + [plank_bone(i + 1) for i in range(a.br_planks)] + [BRIDGE_END]
RB_FLOATS = [("PLACED", "Its placed height", "Floats at the height it is placed at: on water placed at the surface, "
                                             "or in mid-air (an optional wave)"),
             ("OCEAN", "Ocean / water actor", "Floats on the level's ocean (Oceans tool; Y = 0 without one) or on a "
                                              "linked Water Anim (placed: water-actor link)")]
RESPAWNS = [("RELOAD", "Entity reload", "Back when Jak respawns / the level reloads"),
            ("SAVED", "Saved", "Never again on this save file (like orbs, flies, cells)"),
            ("ECO", "Eco runs out", "Back once Jak's eco of the kind it gives runs out (like eco blobs)"),
            ("TIMER", "Timer", "Back after a time (default here; a placed one's 'respawn-time' lump overrides it)"),
            ("STAY", "Stay", "Never disappears (like an eco vent)")]
GIVES = [("NONE", "Nothing", ""), ("money", "Precursor orbs", ""), ("eco-yellow", "Yellow eco", ""),
         ("eco-red", "Red eco", ""), ("eco-blue", "Blue eco", ""), ("eco-green", "Green eco (health)", ""),
         ("eco-pill", "Green eco pill", ""), ("buzzer", "Scout fly (spawned: its game task)", ""),
         ("fuel-cell", "Power cell (spawned: its game task)", "")]
COLLECT_ON = [("TOUCH", "Touch", "Touching it (or attacking it) collects it"),
              ("ATTACK", "Attack", "Only an attack collects it")]
GAME_PARTS = ["group-eco-yellow", "group-eco-red", "group-eco-blue", "group-eco-green", "group-eco-green-pill",
              "group-yellow-collect", "group-red-collect", "group-blue-collect", "group-green-collect",
              "group-eco-yellow-collect", "group-eco-red-collect", "group-eco-blue-collect",
              "group-eco-green-collect", "group-eco-green-pill-collect"]
CODED = COLLIDING + ("water",)          # templates with generated code
MAIN_MODES = [("AUTO_ANIM", "Auto, with animations", "Holds the model, its collision and how far its bones move"),
              ("AUTO", "Auto, without animations", "Holds the model and its collision at rest (with a bone to follow, "
                                                   "it moves with the bone)"),
              ("MANUAL", "Manual", "A sphere empty you place / scale (it can follow a bone like the others)")]
NAV_MODES = [("AUTO", "Auto", "3/4 of the main sphere's radius (the game's default)"),
             ("MANUAL", "Manual", "A sphere empty you scale (Add the Nav Sphere): its radius; the game centres it "
                                  "on the main sphere"),
             ("NONE", "None", "No nav sphere: nav enemies walk through it")]
CODE_PLACES = [("LEVEL", "In the level's -obs", "Written into each level that places it, at the level's build"),
               ("OWN", "Own file, in the levels that place it", "Its own file (lt-ca-<name>.gc), loaded with each "
                                                               "level that places it (like the game's enemies): one "
                                                               "definition, only in those levels"),
               ("ALWAYS", "Own file, always loaded", "Its own file (lt-ca-<name>.gc) in GAME.CGO, written when you "
                                                     "export it: one definition however many levels place it")]
_CRATE_ITEMS: list = []
_PICKUP_ITEMS: list = []


def _crate_types():
    if not _CRATE_ITEMS:
        from .data import CRATE_ITEMS
        _CRATE_ITEMS[:] = [(x[0], x[1], "", i) for i, x in enumerate(CRATE_ITEMS)]
    return _CRATE_ITEMS


def _crate_pickups():
    if not _PICKUP_ITEMS:
        from .data import CRATE_PICKUP_ITEMS
        _PICKUP_ITEMS[:] = [(x[0], x[1], "", i) for i, x in enumerate(CRATE_PICKUP_ITEMS)]
    return _PICKUP_ITEMS


def _place_changed(self, ctx):
    self.code_sig = ""                    # (shows as needing an export)
DOOR_TRIGGER = [("OPEN", "Opens it", "'trigger opens the door, 'untrigger closes it (like the iris doors)"),
                ("LOCK", "Toggles the lock", "'trigger locks / unlocks it (the game's eco-door)")]


def used_spheres(a):
    return collision_spheres(a) if a.template in COLLIDING else []


def role_prop(role):
    return {"notice": "nav_notice_anim", "jump-land": "nav_jump_land"}.get(role, "nav_" + role)


def role_track(a, role):
    """The track playing a nav enemy role: the picked one, else one named like the role ('walk',
    '<anything>-walk'); '' when none."""
    inc = [x.track for x in a.anims if x.include and x.track]
    pick = getattr(a, role_prop(role), "")
    if pick in inc:
        return pick
    for t in inc:
        c = clean(t)
        if c == role or c.endswith("-" + role):
            return t
    return ""


def role_tracks(a):
    """{role: track} with the fallbacks applied (a missing role plays another one)."""
    out = {}
    for role, _f, _need, _fb in NAV_ROLES:
        out[role] = role_track(a, role)
    for role, _f, _need, fb in NAV_ROLES:
        r = role
        seen = set()
        while not out[r] and fb and r not in seen:
            seen.add(r)
            r = fb
            fb = next(x[3] for x in NAV_ROLES if x[0] == r)
        out[role] = out[role] or out.get(r) or out["idle"]
    return out


def collision_signature(a):
    """What the exported collision depends on (to tell when it needs exporting again)."""
    p = origin_point(a)
    out = []
    for o in used_meshes(a) + used_spheres(a):
        t = rest_world(o).translation - p
        out.append([o.name, o.type, collision_bone(o), [round(v, 3) for v in t],
                    round(sphere_radius(o), 3) if o.type == "EMPTY" else len(o.data.vertices),
                    o.og_ca_solid, o.og_ca_touch, o.og_ca_attack])
    import json
    return json.dumps(out)


def collision_bone(o):
    """The armature bone a collision mesh / sphere follows ('' = the whole actor): its bone parent."""
    return o.parent_bone if o.parent_type == "BONE" and o.parent is not None and o.parent_bone else ""


def rest_world(o):
    """The object's world matrix with its armature at rest (a bone parent posed or not)."""
    from mathutils import Matrix
    if o.parent_type == "BONE" and o.parent is not None and o.parent_bone in getattr(o.parent.data, "bones", {}):
        b = o.parent.data.bones[o.parent_bone]
        return (o.parent.matrix_world @ b.matrix_local @ Matrix.Translation((0, b.length, 0))
                @ o.matrix_parent_inverse @ o.matrix_basis)
    return o.matrix_world.copy()


def _get_bone(self):
    return collision_bone(self)


def _set_bone(self, value):
    """Picking a bone parents the object to it (world position kept); empty unparents it."""
    arm = None
    for sc in bpy.data.scenes:
        for a0 in getattr(sc, "og_custom_actors", ()):
            for a in variant_views(a0) or [a0]:              # (variants: the one holding it, its armature)
                c = sub(a, "Collision")
                if c is not None and self.name in c.all_objects and a.armature is not None:
                    arm = a.armature
    from mathutils import Matrix
    # (unparented: its own transform, up to date even before the scene updates)
    mw = self.matrix_basis.copy() if self.parent is None else self.matrix_world.copy()
    if value and arm is not None and value in arm.data.bones:
        # where it is now, under the bone as it is now (posed or not), like Blender's Ctrl+P > Bone
        pb = arm.pose.bones[value]
        space = arm.matrix_world @ pb.matrix @ Matrix.Translation((0, pb.bone.length, 0))
        self.parent = arm
        self.parent_type = "BONE"
        self.parent_bone = value
        self.matrix_parent_inverse = Matrix.Identity(4)
        self.matrix_basis = space.inverted() @ mw
    elif not value and self.parent_type == "BONE":
        self.parent = None
        self.parent_type = "OBJECT"
        self.matrix_parent_inverse = Matrix.Identity(4)
        self.matrix_basis = mw


def fcurves(act, slot=None):
    """An action's F-curves (Blender 4.4+ layered actions too: Blender 5 has no Action.fcurves). slot: only
    that slot's (the one an object uses; a layered action can hold other IDs' slots)."""
    # (Blender 4.4's legacy Action.fcurves is the first slot's: left out when a slot is asked for)
    layered = bool(getattr(act, "layers", None))
    out = [] if slot is not None and layered else list(getattr(act, "fcurves", None) or ())
    seen = {fc.as_pointer() for fc in out}          # (a set: the list test was quadratic)
    for layer in getattr(act, "layers", ()):
        for strip in layer.strips:
            if slot is not None and hasattr(strip, "channelbag"):
                cbs = [cb for cb in [strip.channelbag(slot)] if cb is not None]
            else:
                cbs = getattr(strip, "channelbags", ())
            for cb in cbs:
                for fc in cb.fcurves:
                    k = fc.as_pointer()
                    if k not in seen:
                        seen.add(k)
                        out.append(fc)
    return out


def compatible_actions(arm):
    """Actions animating this armature's bones (by their bone names)."""
    if arm is None:
        return []
    bones = {b.name for b in arm.data.bones}
    out = []
    for act in bpy.data.actions:
        if any(fc.data_path.startswith('pose.bones["') and fc.data_path.split('"')[1] in bones for fc in fcurves(act)):
            out.append(act)
    return out


def tracks(a):
    """The armature's NLA tracks, top first (as the NLA editor shows them)."""
    ad = a.armature.animation_data if a is not None and a.armature is not None else None
    return list(reversed(ad.nla_tracks)) if ad else []


def track_of(a, entry):
    ad = a.armature.animation_data if a is not None and a.armature is not None else None
    return ad.nla_tracks.get(entry.track) if ad and entry.track else None


def track_range(t):
    """(first frame, last frame) of a track's strips."""
    if not t.strips:
        return 0.0, 0.0
    return min(s.frame_start for s in t.strips), max(s.frame_end for s in t.strips)


def export_tracks(a):
    """The NLA tracks exported, in order: the list's ticked ones. A variant: its own armature's tracks, the list's
    ticked names first (in the list's order), then its tracks the list doesn't have (in NLA order); the code plays
    them by position (variant_anim_notes)."""
    inc = [x.track for x in a.anims if x.include and x.track]
    if not is_view(a):
        return inc
    have = [t.name for t in tracks(a)]
    listed = {x.track for x in a.anims}
    return [t for t in inc if t in have] + [t for t in have if t not in listed]


def sync_anims(a):
    """The list follows the armature's NLA tracks: new tracks added at the end, deleted ones dropped
    (the list keeps its own order: the export order)."""
    names = [t.name for t in tracks(a)]
    for i in range(len(a.anims) - 1, -1, -1):
        if a.anims[i].track not in names:
            a.anims.remove(i)
    have = {x.track for x in a.anims}
    for n in names:
        if n not in have:
            e = a.anims.add()
            e.track = n
            e["name"] = n                       # (no rename callback)


def fov_to_scale(deg):
    import math
    return FOV_K / math.tan(math.radians(max(1.0, min(170.0, deg))) / 2)


def scale_to_fov(sx):
    import math
    return math.degrees(2 * math.atan(FOV_K / max(1e-4, sx)))


def camera_bone(a):
    """The armature's pose bone named 'camera' (Camera animation template), or None."""
    arm = a.armature
    return arm.pose.bones.get(CAM_BONE) if arm is not None and arm.pose else None


def _meshes(a):
    return sorted((o for o in model_objects(a) if o.type == "MESH"), key=lambda o: o.name)


def origin_point(a):
    """World point that becomes the actor's position (Export origin)."""
    from mathutils import Vector
    meshes = _meshes(a)
    if a.origin == "ARMATURE" and a.armature is not None:
        return a.armature.matrix_world.translation.copy()
    if a.origin == "CENTER" and meshes:
        import numpy as np                       # (every vertex: foreach_get, not a Python loop per vertex)
        s, n = np.zeros(3), 0
        for o in meshes:
            nv = len(o.data.vertices)
            if not nv:
                continue
            co = np.empty(nv * 3, dtype=np.float32)
            o.data.vertices.foreach_get("co", co)
            m = np.array(o.matrix_world, dtype=np.float64)
            s += (co.reshape(-1, 3).astype(np.float64) @ m[:3, :3].T).sum(axis=0) + m[:3, 3] * nv
            n += nv
        return Vector((s / max(1, n)).tolist())
    if a.origin in ("MODEL", "ARMATURE") and meshes:
        return meshes[0].matrix_world.translation.copy()
    if a.origin != "WORLD" and a.armature is not None:          # no mesh (a camera): the armature
        return a.armature.matrix_world.translation.copy()
    return Vector()


def auto_bounds(a, anim=True):
    """Radius (m) of a sphere at the actor's origin holding every model vertex and its collision, plus
    the farthest its bones move in its animations (measured by the export: anim_reach). The game
    culls the model and looks for riders with it."""
    from mathutils import Vector
    p = origin_point(a)
    r = 0.0
    for o in model_objects(a) + used_meshes(a):
        if o.type == "MESH":
            w = rest_world(o)
            for c in o.bound_box:
                r = max(r, (w @ Vector(c) - p).length)
    for o in used_spheres(a):
        r = max(r, (rest_world(o).translation - p).length + sphere_radius(o))
    if a.template == "water":
        r += CW.max_height(a.water)               # (its bones move up / down by the waves)
    return round((r + (a.anim_reach if anim else 0.0)) * 1.1 + 0.5, 1)


def bounds(a):
    return auto_bounds(a) if a.bounds_auto else a.bounds


def auto_bounds_cached(a):
    """auto_bounds() for panel draws (Advanced settings): kept until something moves or is edited (_GEN)."""
    key = (actor_of(a).as_pointer(), art_name(a), _GEN[0], a.anim_reach)
    r = _BOUNDS.get(key)
    if r is None:
        if len(_BOUNDS) > 64:
            _BOUNDS.clear()
        r = _BOUNDS[key] = auto_bounds(a)
    return r


_BOUNDS: dict = {}


def restore_solo(ad, solo):
    """The NLA tracks' solo back ({track name: is_solo}). Setting is_solo (True or False) clears it on every
    track of the AnimData first: all off, then on for the soloed ones only."""
    for t in ad.nla_tracks:
        t.is_solo = False
    for t in ad.nla_tracks:
        if solo.get(t.name):
            t.is_solo = True


def measure_anim_reach(scene, a, step=3):
    """How far (m) any bone gets from its rest place in the exported animations (each track played
    alone, every few frames). Leaves the frame and the tracks' solo as they were."""
    arm = a.armature
    ad = arm.animation_data if arm is not None else None
    tr = [ad.nla_tracks.get(t) for t in export_tracks(a)] if ad is not None else []
    tr = [t for t in tr if t is not None]
    if not tr:
        return 0.0
    mw = arm.matrix_world
    rest = {pb.name: (mw @ pb.bone.head_local, mw @ pb.bone.tail_local) for pb in arm.pose.bones}
    solo = {t.name: t.is_solo for t in ad.nla_tracks}
    frame = scene.frame_current
    reach = 0.0
    # (the active action / a tweaked strip would mix into the soloed track: off while measuring)
    tweak = ad.use_tweak_mode
    act, slot = ad.action, getattr(ad, "action_slot", None)
    stash = stash_slot = None
    try:
        if tweak:
            ad.use_tweak_mode = False
            stash, stash_slot = ad.action, getattr(ad, "action_slot", None)   # (the active action under the tweak)
        if ad.action is not None:
            ad.action = None
        for t in tr:
            t.is_solo = True
            f0, f1 = track_range(t)
            for f in list(range(int(f0), int(f1) + 1, step)) + [int(f1)]:
                scene.frame_set(f)
                for pb in arm.pose.bones:
                    h, tl = rest[pb.name]
                    reach = max(reach, (mw @ pb.head - h).length, (mw @ pb.tail - tl).length)
            t.is_solo = False
    finally:
        restore_solo(ad, solo)
        try:
            if tweak:
                if stash is not None and ad.action is None:      # (re-entering stashes ad.action again)
                    ad.action = stash
                    if stash_slot is not None and getattr(ad, "action_slot", stash_slot) != stash_slot:
                        ad.action_slot = stash_slot
                ad.use_tweak_mode = True            # (sets the tweaked strip's action back itself)
            elif act is not None and ad.action is None:
                ad.action = act
                if slot is not None and getattr(ad, "action_slot", slot) != slot:
                    ad.action_slot = slot
        except Exception as e:                      # (keep the frame restore below)
            from .export.paths import log
            log(f"[custom actor] couldn't restore the active action: {e}")
        scene.frame_set(frame)
    return round(reach, 3)


# ── checks ─────────────────────────────────────────────────────────────────

def bone_fix_on(scene) -> bool:
    mode = scene.og_ca_settings.bone_fix
    if mode != "AUTO":
        return mode == "ON"
    from .versions import bone_shift_bug
    bug = bone_shift_bug()
    return True if bug is None else bug           # can't tell: counter it (as before the upstream fix)


_GAME_NAMES: dict = {}


def game_names():
    """Names the game already uses: its art groups (the install's extracted *-ag.go) and the database's
    actor types. A custom actor with one of these names can't build (two ways to make <name>-ag.go)."""
    from .export.paths import _data
    try:
        root = _data() / "decompiler_out" / "jak1" / "raw_obj"
    except Exception:
        root = None
    key = (str(root), bool(root is not None and root.is_dir()))
    if _GAME_NAMES.get("key") != key:
        names = set()
        if root is not None and root.is_dir():
            names = {p.name[:-len("-ag.go")] for p in root.glob("*-ag.go")}
        from . import db
        names |= {r.get("etype") for r in db.all_actors_including_orphans() + db.parents() if r.get("etype")}
        _GAME_NAMES.update(key=key, names=names)
    return _GAME_NAMES["names"]


_ENGINE: dict = {}


def engine_names():
    """Functions / types / globals the game's code defines (scanned once from the install's goal_src)."""
    from .export.paths import _goal_src
    try:
        root = _goal_src()
    except Exception:
        return set()
    key = str(root)
    if _ENGINE.get("key") != key:
        import re as _re
        rx = _re.compile(r"^\((?:defun|defbehavior|deftype|define|define-extern|defstate|defmacro|define-perm)\s+(\S+)", _re.M)
        names = set()
        if root.is_dir():
            for f in list((root / "engine").rglob("*.gc")) + list((root / "kernel").rglob("*.gc")):
                try:
                    names.update(rx.findall(f.read_text(encoding="utf-8", errors="ignore")))
                except OSError:
                    pass
        _ENGINE.update(key=key, names=names)
    return _ENGINE["names"]


def engine_clash(n):
    """A generated name of actor n the engine already defines ('' if none)."""
    mine = [n, f"{n}-post", f"{n}-event", f"{n}-idle", f"{n}-play", f"{n}-die", f"*{n}-sg*",
            f"*{n}-nav-enemy-info*", f"{n}-variant", f"{n}-variant-skel"]
    eng = engine_names()
    return next((x for x in mine if x in eng), "")


def _project_actors():
    """{name: owner} of the other .blends' custom actors (og-project.jsonc)."""
    try:
        from .project_file import _others_safe
        return _others_safe(None)["custom_actors"]
    except Exception:
        return {}


def checks(scene, a):
    """[(text, red)] for the actor."""
    return _checks(scene, a)


def checks_cached(scene, a):
    """checks() for panel draws: kept until something in the scene changes (depsgraph update)."""
    key = (a.as_pointer(), _SGEN[0], export_inputs(a), a.name, a.template, a.trigger_anim, a.coll_meshes,
           tuple((v.name, v.model, v.collision, v.armature) for v in a.variants) if uses_variants(a) else ())
    c = _CHECKS.get(key)
    if c is None:
        if len(_CHECKS) > 64:
            _CHECKS.clear()
        c = _CHECKS[key] = _checks(scene, a)
    return list(c)


_CHECKS: dict = {}
_GEN = [0]       # bumped by every depsgraph update but a selection change (cache key: follows moves / geometry)
_SGEN = [0]      # bumped by edits only: not a selection change, a move, a plain level mesh's geometry (cache key)


def _checks(scene, a):
    if uses_variants(a) and not is_view(a):
        return _variant_checks(scene, a)
    return _name_checks(scene, a) + _body_checks(scene, a) + _variants_off_checks(a)


def _variants_off_checks(a):
    """Use variants off (or a template without variants) while variant collections are inside its Model: their meshes
    are all exported as one model (yellow)."""
    if is_view(a) or uses_variants(a) or not len(getattr(a, "variants", ())):
        return []
    model = sub(a, "Model")
    if model is None:
        return []
    inside = set(model.children_recursive)
    hit = [v.name for v in a.variants if v.model is not None and v.model in inside]
    if not hit:
        return []
    why = "Use variants is off" if a.template in CODED and a.template != "water" else "this template has no variants"
    return [(f"{why}: its Model collection holds variant collections ({', '.join(hit[:3])}"
             f"{' ...' if len(hit) > 3 else ''}): all their meshes are exported together as one model", False)]


def _variant_checks(scene, a):
    """A variant actor's checks: each variant's (shown once when every variant has it, else with its name), its
    name / collections / armature, and what differs between the variants."""
    out = _name_checks(scene, a)
    views = variant_views(a)
    if not views:
        return out + [("Use variants: no variant yet (Add Variant: its name, its Model / Collision collections)",
                       True)]
    n = clean(a.name)
    names = [clean(v.name) for v in a.variants]
    first = views[0]
    per = []
    for va in views:
        v, vn, msgs = va.variant, clean(va.variant.name), []
        if not vn:
            msgs.append(("needs a name", True))
        elif not vn[0].isalpha():
            # (its name is a symbol in the code's variant case ('<variant>): digits read as a number there)
            msgs.append((f"the name '{vn}' must start with a letter (a name of digits / starting with a digit "
                         "breaks the generated code)", True))
        elif names.count(vn) > 1:
            msgs.append((f"another variant is also named '{vn}'", True))
        elif n:
            an = f"{n}-{vn}"
            if an in game_names():
                msgs.append((f"the game already has '{an}' (its art group's name): pick another name", True))
            elif scene is not None and actor_by_name(scene, an) is not None:
                msgs.append((f"a custom actor is named '{an}' (this variant's art group): rename one", True))
            elif an in _project_actors():
                msgs.append((f"another .blend of the project has a custom actor '{an}' (this variant's art "
                             "group): rename one", True))
        if v.model is None:
            msgs.append(("no Model collection (pick one)", True))
        if v.collision is None and a.template in COLLIDING:
            msgs.append(("no Collision collection (pick one)", True))
        if (first.armature is None) != (v.armature is None):
            msgs.append(("no armature, the first variant has one: pick one (the code plays the same animations)"
                         if v.armature is None else "an armature, the first variant has none: give it one too (its "
                         "animations are the code's)", True))
        msgs += _body_checks(scene, va)
        per.append(msgs)
    common = set(per[0]).intersection(*per[1:]) if len(per) > 1 else set(per[0])
    for m in [m for m in per[0] if m in common]:
        if m not in out:
            out.append(m)
    for va, msgs in zip(views, per):
        out += [(f"variant '{va.variant.name}': {t}", r) for t, r in msgs if (t, r) not in common]
    out += _art_elt_clashes(a, views)
    out += variant_anim_notes(a, views)
    counts = [len(used_meshes(va)) for va in views]
    if len(set(counts)) > 1:
        out.append(("variants have different collision mesh counts ("
                    + ", ".join(f"{va.variant.name} {c}" for va, c in zip(views, counts))
                    + "): each variant gets its own collision setup in the code, check that's what you want", False))
    bones = [[b.name for b in va.armature.data.bones] if va.armature is not None else [] for va in views]
    if any(b != bones[0] for b in bones[1:]) and (a.exploder or (a.template == "nav_enemy" and a.nav_neck)):
        out.append(("variants' skeletons differ: the code's bone numbers (exploder joints / head bone) are the first "
                    "variant's", False))
    stray = stray_objects(a)
    if stray:
        out.append((f"{len(stray)} object(s) of its Model / Collision collections in no variant's collection "
                    f"('{stray[0].name}' ...): not exported", False))
    return out


def _art_elt_clashes(a, views):
    """[(text, red)]: art element names (def-art-elt) a variant actor's code defines twice with different indices:
    each variant's def-actor (<name>-<variant>-lod0-jg 0, -lod0-mg 1, -<anim>-ja 2 ...) and the code's own constants
    (<name>-<anim>-ja of the first variant): a variant name + animation name spelling another's (variant 'a' with
    animation 'b-idle' and variant 'a-b' with 'idle': both <name>-a-b-idle-ja). The game would play the wrong one."""
    n = clean(a.name)
    if not n or not views:
        return []
    try:
        from .export.actors_export import _art
    except Exception:
        return []
    elts = {}
    for va in views:
        vn = clean(va.variant.name)
        if not vn:
            continue
        for j, x in enumerate(["lod0-jg", "lod0-mg"] + _art(va)[2]):
            elts.setdefault(f"{n}-{vn}-{x}", {}).setdefault(j, f"variant '{vn}'")
    for j, x in enumerate(_art(views[0])[2]):
        elts.setdefault(f"{n}-{x}", {}).setdefault(j + 2, "the code's")
    out = []
    for k, by in sorted(elts.items()):
        if len(by) > 1:
            (i1, w1), (i2, w2) = sorted(by.items())[:2]
            out.append((f"art name {k} is {w1} ({i1}) and {w2} ({i2}): a variant / animation name spells another's: "
                        "rename the variant or the animation", True))
    return out[:3]


def variant_anim_notes(a, views=None):
    """Warnings for variants whose exported animations differ from the first's (names / order / count): the code
    knows each animation by its number in the art group (def-art-elt <name>-<anim>-ja = the same index in every
    variant), so another one plays in its place."""
    views = views if views is not None else variant_views(a)
    if len(views) < 2:
        return []
    from .export.actors_export import anim_name
    ref = [anim_name(t) for t in export_tracks(views[0])]
    out = []
    for va in views[1:]:
        got = [anim_name(t) for t in export_tracks(va)]
        if got == ref:
            continue
        diffs = []
        for i in range(max(len(ref), len(got))):
            r = ref[i] if i < len(ref) else None
            g = got[i] if i < len(got) else None
            if r == g:
                continue
            if r is None:
                diffs.append(f"its '{g}' is never played (the code has no animation {i + 1})")
            elif g is None:
                diffs.append(f"'{r}' has nothing (an animation past its last: broken / a crash)")
            else:
                diffs.append(f"'{r}' plays its '{g}'")
        out.append((f"variant '{va.variant.name}': animations differ from '{views[0].variant.name}''s "
                    f"({', '.join(ref) or 'none'} vs {', '.join(got) or 'none'}): the code knows them by their "
                    f"number (each <name>-<anim>-ja is a def-art-elt index, the same in every variant), so "
                    + "; ".join(diffs[:3]) + (" ..." if len(diffs) > 3 else ""), False))
    return out


def _name_checks(scene, a):
    out = []
    n = clean(a.name)
    if not n:
        out.append(("needs a name", True))
    elif n in game_names():
        out.append((f"the game already has '{n}' (an art group or actor type): pick another name", True))
    elif n[0].isdigit():
        out.append(("the name can't start with a digit (it is a GOAL type name)", True))
    elif scene is not None and sum(1 for x in scene.og_custom_actors if clean(x.name) == n) > 1:
        out.append((f"another custom actor is also named '{n}' once cleaned (they'd overwrite each other)", True))
    elif engine_clash(n):
        out.append((f"'{n}' makes names the game already uses ({engine_clash(n)}): pick another name", True))
    elif n in _project_actors():
        out.append((f"another .blend of the project ('{_project_actors()[n]}') has a custom actor '{n}': their "
                    "files would overwrite each other (rename one)", True))
    elif scene is not None and any(n in art_names(x) for x in scene.og_custom_actors if x != a and uses_variants(x)):
        out.append((f"'{n}' is another custom actor's variant art group: rename one", True))
    return out


def _body_checks(scene, a):
    out = []
    meshes = [o for o in model_objects(a) if o.type == "MESH"]
    arm = a.armature
    if a.template == "camera":
        if arm is None or CAM_BONE not in arm.data.bones:
            out.append(("needs an armature with a bone named 'camera' (Make Camera Rig)", True))
        elif arm.data.bones[CAM_BONE].parent is None:
            out.append(("the 'camera' bone needs a parent bone: the game reads no FOV on the first one "
                        "(Repair Camera Rig)", True))
        elif not [x for x in a.anims if x.include]:
            out.append(("no animation: each exported NLA track is a camera shot", True))
    elif a.template == "cell":                      # (no model: the game's fuel cell; cell.py)
        from . import cell as _cell
        out += _cell.checks(a)
    elif not meshes:
        out.append(("no mesh in its Model collection", True))
    if arm is not None:
        n = len(arm.data.bones)
        if n > MAX_BONES:
            out.append((f"{n} bones: the game allows about {MAX_BONES}", True))
        skinned = [o for o in meshes if any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers)]
        if len(skinned) < len(meshes):
            out.append((f"{len(meshes) - len(skinned)} mesh(es) not skinned to the armature (Armature modifier)", True))
        if len(skinned) > 1 and bone_fix_on(scene):
            out.append((f"{len(skinned)} skinned meshes: OpenGOAL 0.3.6 to 0.3.x places only one of them right "
                        "(upstream bug, fixed in 0.4.0; an older OpenGOAL works)", False))
        many = unweighted = 0
        for o in skinned:
            names = {g.index: g.name for g in o.vertex_groups}
            bones = set(arm.data.bones.keys())
            for v in o.data.vertices:
                w = [g for g in v.groups if g.weight > 0 and names.get(g.group) in bones]
                if not w:
                    unweighted += 1
                elif len(w) > 3:
                    many += 1
        if unweighted:
            out.append((f"{unweighted} vertex(es) without a bone weight", True))
        if many:
            out.append((f"{many} vertex(es) with more than 3 bone weights (the game keeps 3)", False))
        for o in [arm] + meshes:
            ad = o.animation_data
            # (with the slot each uses: a slotted action's other slots animate other IDs)
            acts = ([(ad.action, getattr(ad, "action_slot", None))] if ad and ad.action else []) + [
                (s.action, getattr(s, "action_slot", None)) for t in (ad.nla_tracks if ad else ())
                for s in t.strips if s.action]
            # (a Cell animation's rig keys its Open / close value: the drivers bake it into the cell's glb)
            free = {'["og_cell_open"]'} if a.template == "cell" and o == arm else set()
            if any(not fc.data_path.startswith("pose.") and fc.data_path not in free
                   for act, slot in acts for fc in fcurves(act, slot)):
                out.append((f"'{o.name}' itself is animated: only bones may be (the build crashes)", True))
                break
        if not [x for x in a.anims if x.include] and a.template not in ("camera", "water", "cell"):
            out.append(("no animation (NLA track): it gets a still idle", False))
    if meshes and not any(o.data.color_attributes for o in meshes) and not _has_textures(meshes):
        out.append(("no colour attribute or texture: material colours are ignored (white)", False))
    if a.template == "nav_enemy":
        if not (used_meshes(a) or used_spheres(a)):
            out.append(("a nav enemy needs collision (Collision panel spheres: its body; 'Hurts Jak' ones attack)", True))
        if a.armature is None:
            out.append(("a nav enemy needs an armature (its animations)", True))
        for role, _f, need, fb in NAV_ROLES:
            if (need is True or (need == "jump" and a.nav_can_jump)) and not role_track(a, role):
                out.append((f"no '{role}' animation (a track named {role}, or pick one): it plays "
                            f"'{fb or 'the idle'}' instead", False))
        if a.nav_neck and (a.armature is None or a.nav_neck not in a.armature.data.bones):
            out.append((f"head bone '{a.nav_neck}' isn't in the armature", True))
        if any(o.og_ca_touch not in ("NONE", "HURT") or o.og_ca_attack != "NONE" for o in used_meshes(a) + used_spheres(a)):
            out.append(("a nav enemy only uses 'Hurts Jak' (its attack); any attack kills it", False))
    if a.template == "button":
        if not (used_meshes(a) or used_spheres(a)):
            out.append(("a button needs collision (Collision panel): what Jak stands on / hits to press it", True))
        if a.armature is None or not [x for x in a.anims if x.include]:
            out.append(("a button needs a press animation (up at its first frame, down at its last)", True))
        if any(o.og_ca_touch != "NONE" or o.og_ca_attack != "NONE" for o in used_meshes(a) + used_spheres(a)):
            out.append(("touch / attack reactions only work on a Basic actor", False))
        if not button_presses(a):
            out.append(("no way to press it: only another actor's 'trigger will", False))
        if a.button_red and not (a.button_red_flop or a.button_red_punch or a.button_red_uppercut or a.button_red_spin):
            out.append(("Red eco: pick the attacks that press it with red eco", False))
        both = [m for m, red, plain in (("Flop", a.button_red_flop, a.button_flop), ("Punch", a.button_red_punch, a.button_punch),
                                        ("Uppercut", a.button_red_uppercut, a.button_uppercut),
                                        ("Spin", a.button_red_spin, a.button_spin)) if a.button_red and red and plain]
        if both:
            out.append((f"{', '.join(both)} also on without red eco: it presses it without red eco too "
                        "(turn it off in 'Pressed by' for red eco only)", False))
        if a.button_flut and not (a.button_flut_touch or a.button_flut_air or a.button_flut_run):
            out.append(("Flut Flut: pick how Jak on the Flut Flut presses it (Touch / Air attack / Running attack)",
                        False))
        if a.button_nav and a.nav_mode != "NONE":
            out.append(("Nav enemy: placed with a nav mesh link, nav enemies walk around its nav sphere (never "
                        "onto it): set Nav sphere None (Collision panel)", False))
        inc = {clean(x.track) for x in a.anims if x.include and x.track}
        for p, what in (("button_idle_anim", "Idle"), ("button_pressed_anim", "Pressed")):
            v = getattr(a, p)
            if v and clean(v) not in inc:
                out.append((f"{what} animation '{v}' isn't exported (ticked in Animations): it stays at the "
                            "press animation's frame", False))
    if a.template == "door":
        if not (used_meshes(a) or used_spheres(a)):
            out.append(("a door needs collision (Collision panel): what blocks Jak while it is closed", True))
        if a.armature is None or not [x for x in a.anims if x.include]:
            out.append(("a door needs an open animation (closed at its first frame, open at its last)", True))
        if not (a.door_blue_eco or a.door_proximity or a.door_trigger == "OPEN"):
            out.append(("nothing opens it here: only Starts open / one-way (placed settings) will", False))
    if a.template == "collectable":
        if a.col_respawn == "ECO" and not a.col_give.startswith("eco-"):
            out.append(("'Eco runs out' needs it to give eco (Gives)", True))
        if any(o.og_ca_touch != "NONE" or o.og_ca_attack != "NONE" for o in used_meshes(a) + used_spheres(a)):
            out.append(("touch / attack reactions only work on a Basic actor (it is collected instead)", False))
    if a.template == "crate":
        if not (used_meshes(a) or used_spheres(a)):
            out.append(("a crate needs collision (Collision panel): what Jak hits and stands on", True))
        if any(o.og_ca_touch != "NONE" or o.og_ca_attack != "NONE" for o in used_meshes(a) + used_spheres(a)):
            out.append(("touch / attack reactions only work on a Basic actor (a crate breaks by its type)", False))
        if a.crate_pickup in ("fuel-cell", "buzzer"):
            out.append(("power cell / fly crates: the game's crate-buzzer setup isn't copied (use a vanilla crate "
                        "for those)", False))
    if a.template == "bridge":
        bones = set(arm.data.bones.keys()) if arm is not None else set()
        missing = [b for b in bridge_bones(a) if b not in bones]
        if arm is None or missing:
            out.append((f"a bridge needs its rig: Make Bridge Rig (missing: {', '.join(missing[:3]) or 'an armature'}"
                        f"{' ...' if len(missing) > 3 else ''})", True))
        elif len(bones) != len(bridge_bones(a)) + 1:
            out.append((f"the bridge armature has {len(bones)} bones; it should have {len(bridge_bones(a)) + 1} "
                        "(root, start, a plank each, end): the game moves them by their order", True))
        ms = used_meshes(a)
        if not ms:
            out.append(("a bridge needs a plank collision mesh (Collision meshes on, a mesh parented to a plank "
                        "bone)", True))
        elif not collision_bone(ms[0]).startswith("bridge_p"):
            out.append((f"collision '{ms[0].name}' should follow a plank bone (it is used on every plank)", True))
        if used_spheres(a):
            out.append(("a bridge only uses its collision mesh (spheres are left out)", False))
    if a.template == "water":
        out += CW.checks(scene, a)
    if a.template == "rigid":
        if not (used_meshes(a) or used_spheres(a)):
            out.append(("a rigid body needs collision (Collision panel): what Jak stands on", True))
        if any(o.og_ca_touch == "TRIGGER" or o.og_ca_attack == "TRIGGER" for o in used_meshes(a) + used_spheres(a)):
            out.append(("a rigid body has no 'trigger animation: 'Plays trigger anim' does nothing", False))
    if a.template == "platform" and not (used_meshes(a) or used_spheres(a)):
        out.append(("a platform needs collision (Collision panel: meshes or spheres)", True))
    if a.template == "platform" and any(o.og_ca_touch != "NONE" or o.og_ca_attack != "NONE"
                                        for o in used_meshes(a) + used_spheres(a)):
        out.append(("touch / attack reactions only work on a Basic actor", False))
    inc = [clean(x.track) for x in a.anims if x.include and x.track]
    for p, label in (("idle_anim", "Idle"), ("die_anim", "Dying"), ("door_open_anim", "Open")):
        v = getattr(a, p)
        if v and clean(v) not in inc and (p != "door_open_anim" or a.template == "door"):
            out.append((f"{label} animation '{v}' isn't exported (ticked in Animations): "
                        + ("nothing played" if p == "die_anim" else "the first one plays"), False))
    if a.template == "basic" and (a.die_anim or a.die_part or a.die_sound) and not (
            any(o.og_ca_attack == "BREAK" for o in used_meshes(a) + used_spheres(a)) or a.exploder):
        out.append(("Dying: nothing destroys it (a collision 'Breaks the actor', or Exploder joints: 'explode)",
                    False))
    if a.exploder and a.template in CODED:
        eb = explode_bones(a)
        if not eb:
            out.append(("Exploder joints: no bone with '_explode' in its name", False))
        elif not inc:
            out.append(("Exploder joints need an animation (the pieces' skeleton plays the first one)", True))
        else:
            try:
                import json
                got = json.loads(a.coll_data).get("bones") or {}
            except (ValueError, AttributeError):
                got = {}
            if any(b not in got for b in eb):
                out.append(("Exploder joints: export it again (its _explode bones aren't in the last export)", False))
            if len(eb) > 40:
                out.append((f"Exploder joints: {len(eb)} bones fly apart (the game's use about 10-20)", False))
    if a.template in CODED and a.code_place != "ALWAYS" and clean(a.name):
        try:
            from .project_file import levels_placing
            lv = levels_placing(scene, clean(a.name)) if scene is not None else []
        except Exception:
            lv = []
        if len(lv) > 1:
            out.append((f"placed in {len(lv)} levels ({', '.join(lv[:3])}): each defines it, and when one unloads "
                        "next to the other its actors can crash: Code: Own file, always loaded", False))
    if a.template == "crate" and a.crate_custom:
        c = actor_by_name(scene, clean(a.crate_custom)) if scene is not None else None
        if c is None or c.template != "collectable":
            out.append((f"Custom contents '{a.crate_custom}' isn't a Collectable custom actor", True))
        elif (c.code_place == "LEVEL") != (a.code_place == "LEVEL") or (
                a.code_place == "ALWAYS" and c.code_place != "ALWAYS"):
            out.append((f"Custom contents: '{clean(c.name)}' needs a Code placement matching the crate's "
                        "(both in the level's -obs, or both in own files; an always-loaded crate: an always-"
                        "loaded collectable)", True))
    if a.template in COLLIDING and a.template not in ("nav_enemy", "bridge") and a.nav_mode == "MANUAL" \
            and nav_sphere_object(a) is None:
        out.append((f"Nav sphere is Manual without its sphere: {a.nav_value:.2f} m (Collision panel: Add the "
                    "Nav Sphere)", False))
    if a.template in COLLIDING and a.main_mode == "MANUAL" and main_sphere_object(a) is None:
        out.append(("Main sphere is Manual but there is no main sphere (Collision panel: Add the Main Sphere)", True))
    if a.template in COLLIDING and a.coll_meshes and not collision_objects(a):
        out.append(("Collision meshes: its Collision collection has no mesh", True))
    for o in used_meshes(a) + used_spheres(a):
        b = collision_bone(o)
        if b and (arm is None or b not in arm.data.bones):
            out.append((f"collision '{o.name}' follows bone '{b}', which the armature doesn't have", True))
    if a.template in COLLIDING:
        prims = used_meshes(a) + used_spheres(a)
        if any("TRIGGER" in (o.og_ca_touch, o.og_ca_attack) for o in prims) and a.trigger_anim in ("", "NONE"):
            out.append(("a collision plays the 'trigger animation, but none is picked (Basic Actor)", False))
        stored = _stored_sig(a)
        if prims and stored is None:
            # (no coll_data: the code gets an empty prim group, its sphere the bounds)
            out.append(("export it first: its collision isn't exported yet", False))
        elif prims and stored != collision_signature(a):
            out.append(("collision changed since the last export: Export it again", False))
    for o in used_meshes(a):
        if _inward(o):
            out.append((f"collision '{o.name}': most faces point inward (Jak goes through): "
                        "Mesh > Normals > Recalculate Outside", False))
        if len(o.data.loops) > 255:
            out.append((f"collision '{o.name}' may have more than 255 vertices once exported", True))
    return out


def _stored_sig(a):
    import json
    try:
        return json.loads(a.coll_data).get("sig")
    except (ValueError, AttributeError):
        return None


def _inward(o):
    """The faces point inward (collision is one-sided): the closed mesh's signed volume is negative (the
    old test against the centre was wrong for L-shapes and rings). Open meshes (no volume) aren't judged."""
    me = o.data
    if not me.polygons:
        return False
    vol = 0.0
    co = [v.co for v in me.vertices]
    for f in me.polygons:
        vs = f.vertices
        a = co[vs[0]]
        for i in range(1, len(vs) - 1):
            vol += a.dot(co[vs[i]].cross(co[vs[i + 1]]))
    from collections import Counter
    use = Counter(k for f in me.polygons for k in f.edge_keys)
    closed = use and all(n == 2 for n in use.values())
    return bool(closed) and vol < -1e-9


def _has_textures(meshes):
    for o in meshes:
        for m in o.data.materials:
            if m and m.use_nodes and any(n.type == "TEX_IMAGE" and n.image for n in m.node_tree.nodes):
                return True
    return False


# ── operators ──────────────────────────────────────────────────────────────

def _unique(scene, base):
    names = {x.name for x in scene.og_custom_actors}
    return base if base not in names else next(f"{base}-{k}" for k in range(2, 999) if f"{base}-{k}" not in names)


class OG_OT_CaAdd(bpy.types.Operator):
    """Add a custom actor: its collection (Model, Collision) under Custom Actors"""
    bl_idname = "og.ca_add"
    bl_label = "Add Custom Actor"
    bl_options = {"REGISTER", "UNDO"}
    name: StringProperty(name="Name", default="my-actor",
                         description="The art group is <name>-ag; placed actors are etype <name>")
    template: EnumProperty(name="Template", items=TEMPLATES, default="basic")

    def invoke(self, ctx, event):
        self.name = _unique(ctx.scene, "my-actor")
        return ctx.window_manager.invoke_props_dialog(self)

    def draw(self, ctx):
        self.layout.prop(self, "name")
        self.layout.prop(self, "template")
        n = clean(self.name)
        if n != self.name:
            r = self.layout.row(); r.enabled = False
            r.label(text=f"Saved as '{n}'", icon="INFO")

    def execute(self, ctx):
        sc = ctx.scene
        n = _unique(sc, clean(self.name) or "my-actor")
        while n in bpy.data.collections:
            n = n + "-2"
        a = sc.og_custom_actors.add()
        a["name"] = n                                    # (no callbacks yet: no collection)
        a.template = self.template
        CW.ensure_template(a)
        root = root_collection(sc, create=True)
        c = bpy.data.collections.new(a.name)
        c["skip_export"] = True
        root.children.link(c)
        a.collection = c
        sub(a, "Model", create=True)
        sub(a, "Collision", create=True)
        sc.og_custom_actor_index = len(sc.og_custom_actors) - 1
        _db_changed(a, ctx)
        return {"FINISHED"}


class OG_OT_CaRemove(bpy.types.Operator):
    """Remove the active custom actor from the list (its collection and objects stay)"""
    bl_idname = "og.ca_remove"
    bl_label = "Remove Custom Actor"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        sc = ctx.scene
        i = sc.og_custom_actor_index
        if 0 <= i < len(sc.og_custom_actors):
            n = clean(sc.og_custom_actors[i].name)
            placed = [o for o in sc.objects if o.name.startswith(f"ACTOR_{n}_")]
            sc.og_custom_actors.remove(i)
            sc.og_custom_actor_index = max(0, i - 1)
            from .spawn_items import populate_spawn_list
            from . import db
            db.invalidate()
            populate_spawn_list(sc)
            if placed:
                self.report({"WARNING"}, f"{len(placed)} placed '{n}' left in the level: they won't build "
                                         "until you delete them (or add the actor back)")
        return {"FINISHED"}


class OG_OT_CaDelete(bpy.types.Operator):
    """Delete the active custom actor: its list entry, its collections and every object in them (placed ones in
    levels stay: delete those yourself)"""
    bl_idname = "og.ca_delete"
    bl_label = "Delete Custom Actor"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, ctx):
        return active(ctx.scene) is not None

    def invoke(self, ctx, event):
        a = active(ctx.scene)
        objs = len(a.collection.all_objects) if a.collection is not None else 0
        return ctx.window_manager.invoke_confirm(
            self, event, title=f"Delete '{a.name}'?", confirm_text="Delete", icon="WARNING",
            message=f"The custom actor, its collections and their {objs} object(s) are deleted")

    def execute(self, ctx):
        sc = ctx.scene
        a = active(sc)
        if a is None:
            return {"CANCELLED"}
        if ctx.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        c = a.collection
        if c is not None:
            cols = [c] + list(c.children_recursive)
            for o in {o for x in cols for o in x.objects}:
                data = o.data
                bpy.data.objects.remove(o, do_unlink=True)
                if data is not None and data.users == 0:          # (its mesh / armature ... too)
                    for kind, coll in ((bpy.types.Mesh, bpy.data.meshes), (bpy.types.Armature, bpy.data.armatures),
                                       (bpy.types.Camera, bpy.data.cameras), (bpy.types.Curve, bpy.data.curves)):
                        if isinstance(data, kind):
                            coll.remove(data)
                            break
            # (its placed ones' preview meshes: <name>.Preview, a variant's <name>.Preview.<variant>)
            pv = [x for x in bpy.data.collections if x.name == f"{c.name}.Preview"
                  or x.name.startswith(f"{c.name}.Preview.")]
            for x in reversed(cols + [x for x in pv if x not in cols]):
                bpy.data.collections.remove(x)
        return bpy.ops.og.ca_remove()


# ── duplicate / select an actor ────────────────────────────────────────────

_COPY_RE = re.compile(r"^(.*)-copy(?:\.(\d+))?$")


def copy_name(scene, name):
    """The duplicate's name: <name>-copy; a name already ending in -copy (or -copy.N): <base>-copy.1, .2 ... (the
    first free: no actor of that name or cleaned name, no collection of its cleaned name)."""
    taken = {x.name for x in scene.og_custom_actors}
    taken_clean = {clean(x.name) for x in scene.og_custom_actors}

    def free(n):
        return n not in taken and clean(n) not in taken_clean and clean(n) not in bpy.data.collections
    m = _COPY_RE.match(name)
    base = m.group(1) if m else name
    if not m and free(f"{base}-copy"):
        return f"{base}-copy"
    return next(f"{base}-copy.{k}" for k in range(1, 100000) if free(f"{base}-copy.{k}"))


def _name_re(old):
    """old as a whole name part: not inside a longer word (neither letter / digit / '-' before it, nor a letter /
    digit after it: 'my-actor' in 'my-actor-rig', '*my-actor-count*', not in 'other-my-actor' / 'my-actor2')."""
    return re.compile(r"(?<![A-Za-z0-9_-])" + re.escape(old) + r"(?![A-Za-z0-9_])")


def _copy_record(src, dst, idmap):
    """Every property of src into dst (raw ID properties: no update callbacks), nested groups / collections too;
    pointers to IDs through idmap (the copies) when they are in it."""
    for p in src.bl_rna.properties:
        k = p.identifier
        if k == "rna_type":
            continue
        if p.type == "COLLECTION":
            dc = getattr(dst, k)
            dc.clear()
            for it in getattr(src, k):
                _copy_record(it, dc.add(), idmap)
        elif p.type == "POINTER":
            v = getattr(src, k)
            if isinstance(v, bpy.types.ID):
                dst[k] = idmap.get(v, v)
            elif v is not None and isinstance(v, bpy.types.PropertyGroup):
                _copy_record(v, getattr(dst, k), idmap)
        elif k in src.keys():
            v = src[k]
            dst[k] = v.to_list() if hasattr(v, "to_list") else v


def _remap(s, idmap, skip=(), depth=0):
    """s's pointers (and its collections' items', e.g. a constraint's targets) to IDs copied (in idmap) point at
    the copies."""
    for p in s.bl_rna.properties:
        k = p.identifier
        if k in skip or k == "rna_type":
            continue
        if p.type == "POINTER" and not p.is_readonly:
            v = getattr(s, k, None)
            if isinstance(v, bpy.types.ID) and v in idmap:
                try:
                    setattr(s, k, idmap[v])
                except (AttributeError, TypeError, ValueError, RuntimeError):
                    pass
        elif p.type == "COLLECTION" and depth < 1:
            for it in getattr(s, k):
                _remap(it, idmap, depth=depth + 1)


def _remap_drivers(idb, idmap):
    """idb's (an object / its data / shape keys) driver variables' targets that were copied (in idmap): the copies."""
    ad = getattr(idb, "animation_data", None) if idb is not None else None
    for fc in (ad.drivers if ad is not None else ()):
        for var in fc.driver.variables:
            for t in var.targets:
                if t.id is not None and t.id in idmap:
                    try:
                        t.id = idmap[t.id]
                    except (AttributeError, TypeError, ValueError):
                        pass


def _layer_collection(lc, col):
    if lc.collection == col:
        return lc
    for ch in lc.children:
        r = _layer_collection(ch, col)
        if r is not None:
            return r
    return None


def duplicate_actor(scene, a):
    """A copy of custom actor a (see OG_OT_CaDuplicate): its record and its collection tree with copies of its
    objects. Returns (the copy, notes)."""
    notes = []
    i = list(scene.og_custom_actors).index(a)
    old, new_name = clean(a.name), copy_name(scene, a.name)
    new = clean(new_name)
    src_root = a.collection
    old_col = src_root.name if src_root is not None else old
    rx_obj, rx_col = _name_re(old), _name_re(old_col)

    def rename(rx, s):
        return rx.sub(new, s) if rx.search(s) else None
    idmap = {}
    # collections: the tree under the actor's (<name>, <name>.Model, <name>.Model.<variant> ...)
    cols = [src_root] + list(src_root.children_recursive) if src_root is not None else []
    # + variant collections picked from outside that tree: copied too (beside the original's), not shared
    extra = []
    for v in (a.variants if uses_variants(a) else ()):
        for c in (v.model, v.collision):
            if c is None or c in cols or c in extra:
                continue
            if src_root is not None and src_root in c.children_recursive:
                notes.append(f"variant collection '{c.name}' holds the actor's collection: shared with the copy")
                continue
            extra.append(c)
    extra = [c for c in extra if not any(c in r.children_recursive for r in extra if r != c)]   # (the outer ones)
    for r in extra:
        cols += [c for c in [r] + list(r.children_recursive) if c not in cols]
    for c in cols:
        nc = bpy.data.collections.new(new if c == src_root else
                                      (rename(rx_col, c.name) or rename(rx_obj, c.name) or c.name))
        for attr in ("hide_render", "hide_viewport", "hide_select", "color_tag", "instance_offset", "lineart_usage"):
            if hasattr(c, attr):
                try:
                    setattr(nc, attr, getattr(c, attr))
                except (AttributeError, TypeError, ValueError):
                    pass
        for k in c.keys():
            v = c[k]
            nc[k] = v.to_dict() if hasattr(v, "to_dict") else v.to_list() if hasattr(v, "to_list") else v
        idmap[c] = nc
    for c in cols:
        for ch in c.children:
            if ch in idmap and idmap[ch].name not in idmap[c].children:
                idmap[c].children.link(idmap[ch])
    if src_root is not None:
        parents = [p for p in bpy.data.collections if src_root.name in p.children] or [root_collection(scene, True)]
        for p in parents:
            p.children.link(idmap[src_root])
        if scene.collection.children.get(src_root.name) is not None:
            scene.collection.children.link(idmap[src_root])
    for r in extra:
        parents = [p for p in bpy.data.collections if r.name in p.children and p not in idmap]
        for p in parents:
            p.children.link(idmap[r])
        in_scene = scene.collection.children.get(r.name) is not None
        if in_scene:
            scene.collection.children.link(idmap[r])
        if not parents and not in_scene:
            (idmap[src_root] if src_root is not None else scene.collection).children.link(idmap[r])
        notes.append(f"variant collection '{r.name}' (outside the actor's collections) copied as '{idmap[r].name}'")
    # objects: those in the tree, plus the ones the record points at from outside it (armatures, water center)
    objs = {}
    for c in cols:
        for o in c.objects:
            objs.setdefault(o, []).append(idmap[c])
    va = variant_views(a)
    outside = [(a.armature, sub(a, "Model") or src_root)]
    outside += [(v.armature, v.variant.model or sub(a, "Model") or src_root) for v in va]
    outside.append((a.water.center, src_root))
    for o, home in outside:
        if o is not None and o not in objs and home in idmap:
            objs[o] = [idmap[home]]
            notes.append(f"'{o.name}' (outside the actor's collections) copied into '{idmap[home].name}'")
    datas = {}
    for o, homes in objs.items():
        no = o.copy()
        n = rename(rx_obj, o.name)
        if n:
            no.name = n
        if o.data is not None:
            d = datas.get(o.data)
            if d is None:
                d = datas[o.data] = o.data.copy()
                dn = rename(rx_obj, o.data.name)
                if dn:
                    d.name = dn
            no.data = d
        for h in homes:
            h.objects.link(no)
        idmap[o] = no
    for d, nd in datas.items():
        idmap[d] = nd
    # references between the copies: parents (bone parents kept), modifiers, constraints, drivers, custom props
    for o in objs:
        no = idmap[o]
        if o.parent is not None and o.parent in idmap:
            mpi = o.matrix_parent_inverse.copy()
            ptype, pbone = o.parent_type, o.parent_bone
            no.parent = idmap[o.parent]
            no.parent_type, no.parent_bone = ptype, pbone
            no.matrix_parent_inverse = mpi
        _remap(no, idmap, skip=("parent", "data"), depth=1)     # (its own pointers: instance collection ...)
        for m in no.modifiers:
            _remap(m, idmap)
        for c in no.constraints:
            _remap(c, idmap)
        if no.pose is not None:
            for pb in no.pose.bones:
                for c in pb.constraints:
                    _remap(c, idmap)
        _remap_drivers(no, idmap)
        for k in no.keys():
            v = no[k]
            if isinstance(v, bpy.types.ID) and v in idmap:
                no[k] = idmap[v]
    # the copied data's drivers (a camera's lens driven by its rig, shape keys driven by bones ...): the copies'
    for d, nd in datas.items():
        _remap_drivers(nd, idmap)
        _remap_drivers(getattr(nd, "shape_keys", None), idmap)
    # view layers: the copy's collections excluded / hidden as the original's
    if src_root is not None:
        for vl in scene.view_layers:
            for c in cols:
                lc, nlc = _layer_collection(vl.layer_collection, c), _layer_collection(vl.layer_collection, idmap[c])
                if lc is not None and nlc is not None:
                    nlc.exclude = lc.exclude
                    if not lc.exclude:
                        nlc.hide_viewport = lc.hide_viewport
    # its own code text: a copy for the new name (a file on disk: dropped, it defines the original's type)
    if a.code_text is not None:
        t = a.code_text
        if t.filepath and not t.is_in_memory:
            notes.append(f"code file '{t.name}' not copied (it defines '{old}'): the copy uses the generated code")
        else:
            nt = bpy.data.texts.new(f"{new}.gc")
            nt.from_string(_name_re(old).sub(new, t.as_string()))
            idmap[t] = nt
    # the record (a stale reference to a dropped code file: none)
    scene.og_custom_actors.add()
    a = scene.og_custom_actors[i]                      # (add() may move the items)
    dst = scene.og_custom_actors[-1]
    _copy_record(a, dst, idmap)
    if a.code_text is not None and a.code_text not in idmap:
        dst.code_text = None
    dst["name"] = new_name
    if src_root is not None:
        dst.collection = idmap[src_root]
    # not exported yet (like a new actor)
    for r in [dst] + list(dst.variants):
        r["needs_export"], r["export_sig"], r["coll_data"], r["anim_reach"] = False, "", "", 0.0
    dst["code_sig"] = ""
    scene.og_custom_actors.move(len(scene.og_custom_actors) - 1, i + 1)
    scene.og_custom_actor_index = i + 1
    dst = scene.og_custom_actors[i + 1]
    for an in art_names(dst):
        _DIRTY.discard((scene.name, an))
    return dst, notes


class OG_OT_CaDuplicate(bpy.types.Operator):
    """Duplicate the active custom actor: its settings (animations, variants, template settings) and its collections
    with copies of their objects (models, armatures, collision, helpers), named <name>-copy. The copies' meshes /
    armatures are their own; the animations (actions) are shared with the original. Not exported yet"""
    bl_idname = "og.ca_duplicate"
    bl_label = "Duplicate Custom Actor"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, ctx):
        return active(ctx.scene) is not None

    def execute(self, ctx):
        sc = ctx.scene
        a = active(sc)
        if a is None:
            return {"CANCELLED"}
        if ctx.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
            a = active(sc)
        old = a.name
        dst, notes = duplicate_actor(sc, a)
        _db_changed(dst, ctx)
        _variants_changed(dst, ctx)
        msg = f"'{old}' duplicated as '{dst.name}' (its animations' actions are shared with '{old}')"
        self.report({"WARNING"} if notes else {"INFO"}, msg + ("; " + "; ".join(notes) if notes else ""))
        return {"FINISHED"}


def actor_objects(a):
    """Everything in the actor's collection tree (models, armatures, collision, helpers like the water center
    empty), plus every variant's collections and armatures kept elsewhere."""
    out = list(a.collection.all_objects) if a.collection is not None else []
    if a.template == "water" and getattr(a.water, "center", None) is not None and a.water.center not in out:
        out.append(a.water.center)                # (the wave center, wherever it is)
    for k in ("Model", "Collision"):
        c = sub(a, k)
        if c is not None:
            out += [o for o in c.all_objects if o not in out]
    views = variant_views(a)
    for v in views:
        for c in (v.variant.model, v.variant.collision):
            if c is not None:
                out += [o for o in c.all_objects if o not in out]
    for arm in [a.armature] + [v.armature for v in views]:
        if arm is not None and arm not in out:
            out.append(arm)
    return out


def _unselectable(o, vl):
    """Why object o can't be selected in view layer vl ('' = it can)."""
    if vl.objects.get(o.name) is None:
        return "excluded collection"
    if o.hide_viewport:
        return "disabled in viewports"
    if o.hide_get(view_layer=vl):
        return "hidden"
    if not o.visible_get(view_layer=vl):
        return "hidden collection"
    if o.hide_select:
        return "not selectable"
    return ""


class OG_OT_CaSelectActor(bpy.types.Operator):
    """Select everything in the active custom actor's collections (models, armatures, collision, helpers like the
    water center; every variant's); the armature (else the first model) becomes active. Hidden / unselectable ones
    are listed"""
    bl_idname = "og.ca_select_actor"
    bl_label = "Select Actor's Objects"
    bl_options = {"REGISTER", "UNDO"}
    og_ui_only = True               # (a selection change)

    @classmethod
    def poll(cls, ctx):
        return active(ctx.scene) is not None

    def execute(self, ctx):
        a = active(ctx.scene)
        if a is None:
            return {"CANCELLED"}
        if ctx.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        vl = ctx.view_layer
        objs = actor_objects(a)
        for o in list(ctx.selected_objects):
            o.select_set(False)
        picked, skipped = [], []
        for o in objs:
            why = _unselectable(o, vl)
            if not why:
                try:
                    o.select_set(True, view_layer=vl)
                except RuntimeError as e:
                    why = str(e)
            if why:
                skipped.append(f"{o.name} ({why})")
            else:
                picked.append(o)
        arms = [o for o in picked if o.type == "ARMATURE"]
        arms.sort(key=lambda o: o != a.armature)
        mine = set(model_objects(a))              # (with variants: their collections are in it)
        models = [o for o in picked if o.type == "MESH" and o in mine]
        first = (arms or models or picked or [None])[0]
        if first is not None:
            vl.objects.active = first
        msg = f"Selected {len(picked)} object(s) of '{a.name}'"
        if skipped:
            more = f" and {len(skipped) - 8} more" if len(skipped) > 8 else ""
            self.report({"WARNING"}, f"{msg}; couldn't select {len(skipped)}: " + ", ".join(skipped[:8]) + more)
        elif not objs:
            self.report({"WARNING"}, f"'{a.name}' has no objects")
        else:
            self.report({"INFO"}, msg)
        return {"FINISHED"}


class OG_OT_CaSyncAnims(bpy.types.Operator):
    """List the armature's NLA tracks (new ones added at the end, deleted ones removed)"""
    bl_idname = "og.ca_sync_anims"
    bl_label = "Refresh Animations"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        a = active(ctx.scene)
        if a is None:
            return {"CANCELLED"}
        sync_anims(a)
        return {"FINISHED"}


class OG_OT_CaMoveAnim(bpy.types.Operator):
    """Move the animation up / down (the first exported one is the idle)"""
    bl_idname = "og.ca_move_anim"
    bl_label = "Move Animation"
    bl_options = {"REGISTER", "UNDO"}
    up: BoolProperty()

    def execute(self, ctx):
        a = active(ctx.scene)
        if a is None:
            return {"CANCELLED"}
        i = a.anim_index
        j = i - 1 if self.up else i + 1
        if 0 <= j < len(a.anims):
            a.anims.move(i, j)
            a.anim_index = j
        return {"FINISHED"}


def _action_items(self, ctx):
    a = active(ctx.scene) if ctx else None
    acts = compatible_actions(a.armature) if a is not None else []
    cur = a.armature.animation_data.action if a is not None and a.armature and a.armature.animation_data else None
    acts.sort(key=lambda x: (x != cur, x.name))
    _ACT_ITEMS[:] = [(x.name, x.name, "", i) for i, x in enumerate(acts)] or [("", "(no action for this armature)", "", 0)]
    return _ACT_ITEMS


_ACT_ITEMS: list = []


def _strip_copy(src, dst_track):
    s = dst_track.strips.new(src.name, int(src.frame_start), src.action)
    for k in ("action_frame_start", "action_frame_end", "scale", "repeat", "blend_type", "extrapolation",
              "use_reverse", "influence", "use_animated_influence"):
        try:
            setattr(s, k, getattr(src, k))
        except (AttributeError, TypeError, RuntimeError):
            pass
    return s


class OG_OT_CaTrackAdd(bpy.types.Operator):
    """Add an animation: a new NLA track (at the top) holding an action of this armature"""
    bl_idname = "og.ca_track_add"
    bl_label = "Add Animation"
    bl_options = {"REGISTER", "UNDO"}
    bl_property = "action"
    action: EnumProperty(name="Action", items=_action_items)

    def invoke(self, ctx, event):
        ctx.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

    def execute(self, ctx):
        a = active(ctx.scene)
        act = bpy.data.actions.get(self.action)
        if a is None or a.armature is None or act is None:
            return {"CANCELLED"}
        ad = a.armature.animation_data or a.armature.animation_data_create()
        if ad.use_tweak_mode:
            ad.use_tweak_mode = False
        t = ad.nla_tracks.new()
        t.name = clean(act.name) or "anim"
        t.strips.new(act.name, int(act.frame_range[0]), act)
        if ad.action == act:                              # like Push Down: it now plays from the track
            ad.action = None
        sync_anims(a)
        a.anim_index = len(a.anims) - 1
        return {"FINISHED"}


class OG_OT_CaTrackRemove(bpy.types.Operator):
    """Delete the selected animation's NLA track (its action stays)"""
    bl_idname = "og.ca_track_remove"
    bl_label = "Delete Animation"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, ctx):
        a = active(ctx.scene)                   # (F3: no actor / armature)
        return a is not None and a.armature is not None and 0 <= a.anim_index < len(a.anims)

    def execute(self, ctx):
        a = active(ctx.scene)
        if a is None or a.armature is None or not (0 <= a.anim_index < len(a.anims)):
            return {"CANCELLED"}
        t = track_of(a, a.anims[a.anim_index])
        ad = a.armature.animation_data
        if t is not None and ad is not None:
            if ad.use_tweak_mode:
                ad.use_tweak_mode = False
            ad.nla_tracks.remove(t)
        sync_anims(a)
        a.anim_index = min(a.anim_index, len(a.anims) - 1)
        return {"FINISHED"}


class OG_OT_CaTrackDuplicate(bpy.types.Operator):
    """Duplicate the selected animation's NLA track (same strips, same actions)"""
    bl_idname = "og.ca_track_duplicate"
    bl_label = "Duplicate Animation"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        a = active(ctx.scene)
        if a is None or not (0 <= a.anim_index < len(a.anims)):
            return {"CANCELLED"}
        t = track_of(a, a.anims[a.anim_index])
        if t is None:
            return {"CANCELLED"}
        ad = a.armature.animation_data
        if ad.use_tweak_mode:
            ad.use_tweak_mode = False
        n = ad.nla_tracks.new(prev=t)
        n.name = t.name + "-copy"
        for s in t.strips:
            _strip_copy(s, n)
        sync_anims(a)
        a.anim_index = len(a.anims) - 1
        return {"FINISHED"}


class OG_OT_CaTrackEdit(bpy.types.Operator):
    """Edit the animation: tweak mode on its strip (its keys editable in the timeline), the scene's frame
    range set to it. Again to stop editing"""
    bl_idname = "og.ca_track_edit"
    bl_label = "Edit Animation"
    bl_options = {"REGISTER", "UNDO"}
    index: IntProperty(default=-1, options={"SKIP_SAVE"})

    def execute(self, ctx):
        a = active(ctx.scene)
        if a is None or a.armature is None or a.armature.animation_data is None:
            return {"CANCELLED"}
        ad = a.armature.animation_data
        if ad.use_tweak_mode:
            ad.use_tweak_mode = False
            return {"FINISHED"}
        i = self.index if self.index >= 0 else a.anim_index
        t = track_of(a, a.anims[i]) if 0 <= i < len(a.anims) else None
        if t is None or not t.strips:
            self.report({"ERROR"}, "This track has no strip")
            return {"CANCELLED"}
        a.anim_index = i
        for tt in ad.nla_tracks:
            tt.select = tt == t
            for s in tt.strips:
                s.select = False
        t.strips[0].select = True
        ad.nla_tracks.active = t
        ad.use_tweak_mode = True
        f0, f1 = track_range(t)
        ctx.scene.frame_start, ctx.scene.frame_end = int(f0), int(f1)
        return {"FINISHED"}


class OG_OT_CaTrackPlay(bpy.types.Operator):
    """Play this animation alone (its track solo, the scene's frame range set to it). Again to stop"""
    bl_idname = "og.ca_track_play"
    bl_label = "Play Animation"
    bl_options = {"REGISTER"}
    index: IntProperty(default=-1, options={"SKIP_SAVE"})

    def execute(self, ctx):
        a = active(ctx.scene)
        i = self.index if self.index >= 0 else (a.anim_index if a is not None else -1)
        t = track_of(a, a.anims[i]) if a is not None and 0 <= i < len(a.anims) else None
        if t is None:
            return {"CANCELLED"}
        playing = ctx.screen is not None and ctx.screen.is_animation_playing
        if t.is_solo and playing:                           # pause: this track, this frame
            bpy.ops.screen.animation_cancel(restore_frame=False)
            return {"FINISHED"}
        if not t.is_solo:                                   # another track: from its start
            t.is_solo = True
            f0, f1 = track_range(t)
            ctx.scene.frame_start, ctx.scene.frame_end = int(f0), int(f1)
            ctx.scene.frame_set(int(f0))
        if not playing and ctx.screen is not None:
            bpy.ops.screen.animation_play()
        return {"FINISHED"}


class OG_OT_CaTrackStart(bpy.types.Operator):
    """Stop and go back to the animation's first frame (it stays the one shown)"""
    bl_idname = "og.ca_track_start"
    bl_label = "To First Frame"
    bl_options = {"REGISTER"}
    index: IntProperty(default=-1, options={"SKIP_SAVE"})

    def execute(self, ctx):
        a = active(ctx.scene)
        i = self.index if self.index >= 0 else (a.anim_index if a is not None else -1)
        t = track_of(a, a.anims[i]) if a is not None and 0 <= i < len(a.anims) else None
        if t is None:
            return {"CANCELLED"}
        if ctx.screen is not None and ctx.screen.is_animation_playing:
            bpy.ops.screen.animation_cancel(restore_frame=False)
        t.is_solo = True
        f0, f1 = track_range(t)
        ctx.scene.frame_start, ctx.scene.frame_end = int(f0), int(f1)
        ctx.scene.frame_set(int(f0))
        return {"FINISHED"}


class OG_OT_CaCodeEdit(bpy.types.Operator):
    """Use your own code for this actor: a text (<name>.gc) made from the generated code, opened in a Text
    Editor. The level uses the text from then on, so your edits stay"""
    bl_idname = "og.ca_code_edit"
    bl_label = "Edit Code"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        a = active(ctx.scene)
        if a is None or a.template not in CODED:
            return {"CANCELLED"}
        if a.code_text is None:
            from .export.actors_export import actor_gc
            t = bpy.data.texts.new(f"{clean(a.name)}.gc")
            t.from_string("\n".join([";; your own code for this custom actor (OpenGOAL Actors tab > Basic Actor >",
                                      ";; Edit Code): the level uses this text instead of the generated code"]
                                     + actor_gc(ctx.scene, a)) + "\n")
            a.code_text = t
        for area in (ctx.screen.areas if ctx.screen else ()):
            if area.type == "TEXT_EDITOR":
                area.spaces.active.text = a.code_text
                break
        else:
            self.report({"INFO"}, f"Code in the text '{a.code_text.name}' (open it in a Text Editor)")
        return {"FINISHED"}


class OG_OT_CaCodeOpen(bpy.types.Operator):
    """Use a .gc file on disk as this actor's code (opened as a text linked to the file: the level build reads
    the text; reload it in the Text Editor after editing the file elsewhere)"""
    bl_idname = "og.ca_code_open"
    bl_label = "Link a Code File"
    bl_options = {"REGISTER", "UNDO"}
    filepath: StringProperty(subtype="FILE_PATH")
    filter_glob: StringProperty(default="*.gc", options={"HIDDEN"})

    def invoke(self, ctx, event):
        ctx.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, ctx):
        a = active(ctx.scene)
        if a is None or a.template not in CODED or not self.filepath:
            return {"CANCELLED"}
        import os
        path = bpy.path.abspath(self.filepath)
        t = next((x for x in bpy.data.texts if x.filepath and os.path.normcase(bpy.path.abspath(x.filepath))
                  == os.path.normcase(path)), None)
        if t is None:
            try:
                t = bpy.data.texts.load(path)
            except (OSError, RuntimeError) as e:
                self.report({"ERROR"}, f"Can't open {path}: {e}")
                return {"CANCELLED"}
        a.code_text = t
        self.report({"INFO"}, f"Code: {t.name} ({path})")
        return {"FINISHED"}


class OG_OT_CaCodeReset(bpy.types.Operator):
    """Go back to the generated code (the text stays in the file, unused)"""
    bl_idname = "og.ca_code_reset"
    bl_label = "Use Generated Code"
    bl_options = {"REGISTER", "UNDO"}

    def invoke(self, ctx, event):
        return ctx.window_manager.invoke_confirm(self, event)

    def execute(self, ctx):
        a = active(ctx.scene)
        if a is None:
            return {"CANCELLED"}
        a.code_text = None
        return {"FINISHED"}


class OG_OT_CaSphereAdd(bpy.types.Operator):
    """Add a collision sphere (a sphere empty in the Collision collection, at the actor's origin): move /
    scale it in the viewport, parent it to a bone or pick one"""
    bl_idname = "og.ca_sphere_add"
    bl_label = "Add Collision Sphere"
    bl_options = {"REGISTER", "UNDO"}
    main: BoolProperty(options={"SKIP_SAVE"}, description="The main sphere (Manual)")
    nav: BoolProperty(options={"SKIP_SAVE"}, description="The nav sphere (Manual)")

    def execute(self, ctx):
        a = active(ctx.scene)
        if a is None or a.collection is None:
            return {"CANCELLED"}
        a = cur(a)                              # (variants: the active one's Collision collection)
        c = sub(a, "Collision", create=True)
        kind = "main-" if self.main else ("nav-" if self.nav else "")
        o = bpy.data.objects.new(f"{clean(a.name) or 'actor'}-{kind}sphere", None)
        o.empty_display_type = "SPHERE"
        o.empty_display_size = auto_bounds(a) if self.main else (0.75 * auto_bounds(a) if self.nav else 1.0)
        o.location = origin_point(a)
        if self.nav:                            # (at the main sphere's centre: where the game puts it)
            mo = main_sphere_object(a) if a.main_mode == "MANUAL" else None
            if mo is not None:
                o.location = rest_world(mo).translation
            o.empty_display_size = a.nav_value if a.nav_value != 1.0 else o.empty_display_size
        if self.main:
            o["og_ca_main"] = 1
            o.show_name = True
        if self.nav:
            o["og_ca_nav"] = 1
            o.show_name = True
        c.objects.link(o)
        from .collections import select_only
        select_only(o, ctx)
        return {"FINISHED"}


class OG_OT_CaSphereRemove(bpy.types.Operator):
    """Delete this collision sphere"""
    bl_idname = "og.ca_sphere_remove"
    bl_label = "Delete Collision Sphere"
    bl_options = {"REGISTER", "UNDO"}
    name: StringProperty(options={"SKIP_SAVE"})

    def execute(self, ctx):
        o = bpy.data.objects.get(self.name)
        if o is None or o.type != "EMPTY":
            return {"CANCELLED"}
        bpy.data.objects.remove(o)
        return {"FINISHED"}


class OG_OT_CaSelect(bpy.types.Operator):
    """Select this object"""
    bl_idname = "og.ca_select"
    bl_label = "Select"
    bl_options = {"REGISTER", "UNDO"}
    og_ui_only = True               # (a selection change: required.track_operators rechecks nothing)
    name: StringProperty(options={"SKIP_SAVE"})

    def execute(self, ctx):
        o = bpy.data.objects.get(self.name)
        if o is None:
            return {"CANCELLED"}
        from .collections import select_only
        select_only(o, ctx)
        return {"FINISHED"}


class OG_OT_CaSelectBone(bpy.types.Operator):
    """Select this bone: the actor's armature (the active variant's) becomes the active object, in Edit Mode, with
    only this bone selected (active)"""
    bl_idname = "og.ca_select_bone"
    bl_label = "Select Bone"
    bl_options = {"REGISTER", "UNDO"}
    og_ui_only = True               # (a selection change)
    bone: StringProperty(options={"SKIP_SAVE"})

    def execute(self, ctx):
        a = active(ctx.scene)
        arm = cur(a).armature if a is not None else None
        if arm is None or arm.data.bones.get(self.bone) is None:
            self.report({"WARNING"}, f"No bone '{self.bone}'")
            return {"CANCELLED"}
        vl = ctx.view_layer
        why = _unselectable(arm, vl)
        if why:
            self.report({"WARNING"}, f"Can't select {arm.name} ({why})")
            return {"CANCELLED"}
        if ctx.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        for o in list(ctx.selected_objects):
            o.select_set(False)
        arm.select_set(True)
        vl.objects.active = arm
        bpy.ops.object.mode_set(mode="EDIT")
        ebs = arm.data.edit_bones
        for eb in ebs:
            eb.select = eb.select_head = eb.select_tail = False
        eb = ebs.get(self.bone)
        eb.select = eb.select_head = eb.select_tail = True
        ebs.active = eb
        return {"FINISHED"}


_PARTS: list = []


def part_items():
    """(group, label, part file) of the particle groups: the game's always-loaded eco ones, then each
    level particle file's (Part spawner's list)."""
    if not _PARTS:
        from . import db
        out = [(g, f"{g[6:]}  (game)", "") for g in GAME_PARTS]
        rec = db.find_actor("part-spawner") or {}
        for panel in rec.get("panels", []):
            for f in panel.get("fields", []) or []:
                k = f.get("key", "")
                if k.startswith("og_part_group_") and isinstance(f.get("choices"), list):
                    pf = (f.get("visible_if") or {}).get("og_part_file", "")
                    for c in f["choices"]:
                        v = c.get("value", "")
                        if v.startswith("group-"):
                            out.append((v, f"{c.get('label', v)}  ({pf})", pf if isinstance(pf, str) else ""))
        _PARTS[:] = out
    return _PARTS


def blend_part_items(scene):
    """(group, label, '') of this .blend's part groups (OpenGOAL Particles tab; their code: its part file / the
    level's code)."""
    return [(g.name, f"{g.name}  (this .blend{': ' + g.file if g.file else ''})", "")
            for g in getattr(scene, "og_part_groups", ())]


def _part_enum(self, ctx):
    game = part_items()
    have = {g for g, _l, _p in game}
    mine = [x for x in blend_part_items(ctx.scene) if x[0] not in have]
    items = [("__none", "(none)", "", 0)] + [(g, lab, pf, i + 1) for i, (g, lab, pf) in enumerate(mine + game)]
    _PART_ENUM[:] = items
    return _PART_ENUM


_PART_ENUM: list = []


class OG_OT_CaPickPart(bpy.types.Operator):
    """Pick a particle group (this .blend's: OpenGOAL Particles tab; the game's eco ones; or a level particle
    file's: that file is loaded with the level)"""
    bl_idname = "og.ca_pick_part"
    bl_label = "Pick Particles"
    bl_property = "group"
    prop: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    obj_key: StringProperty(options={"HIDDEN", "SKIP_SAVE"})     # (a placed actor's own: its custom property)
    group: EnumProperty(name="Particles", items=_part_enum)

    def invoke(self, ctx, event):
        ctx.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

    def execute(self, ctx):
        if self.obj_key:
            o = ctx.active_object
            if o is None:
                return {"CANCELLED"}
            o[self.obj_key] = "" if self.group == "__none" else self.group
            o.update_tag()
            return {"FINISHED"}
        a = active(ctx.scene)
        *path, last = self.prop.split(".")           # (a sub-record's: "water.el_part")
        for p in path:
            a = getattr(a, p, None) if a is not None else None
        if a is None or not hasattr(a, last):
            return {"CANCELLED"}
        setattr(a, last, "" if self.group == "__none" else self.group)
        return {"FINISHED"}


def part_file(group):
    """The level particle file (.o) a group needs ('' for the game's)."""
    return next((pf for g, _l, pf in part_items() if g == group), "")


class OG_OT_CaPickSound(bpy.types.Operator):
    """Pick a game sound (the same list as the sound emitter)"""
    bl_idname = "og.ca_pick_sound"
    bl_label = "Pick Sound"
    bl_property = "sound"
    prop: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    obj_key: StringProperty(options={"HIDDEN", "SKIP_SAVE"})     # (a placed actor's own: its custom property)
    sound: EnumProperty(name="Sound", items=_sfx_enum)

    def invoke(self, ctx, event):
        ctx.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

    def execute(self, ctx):
        v = "" if self.sound == "__none" else self.sound.split("__")[0]
        if self.obj_key:
            o = ctx.active_object
            if o is None:
                return {"CANCELLED"}
            o[self.obj_key] = v
            o.update_tag()
            return {"FINISHED"}
        a = active(ctx.scene)
        *path, last = self.prop.split(".")           # (a sub-record's: "water.el_snd_on")
        for p in path:
            a = getattr(a, p, None) if a is not None else None
        if a is None or not hasattr(a, last):
            return {"CANCELLED"}
        setattr(a, last, v)
        return {"FINISHED"}


_SFX: list = []


def _sfx_items():
    if not _SFX:
        from .data import ALL_SFX_ITEMS
        _SFX[:] = [("__none", "(none)", "No sound", 0)] + [(x[0], x[1], x[2], i + 1) for i, x in enumerate(ALL_SFX_ITEMS)]
    return _SFX


def sound_row(l, a, prop, label):
    r = l.row(align=True)
    r.label(text=label)
    v = getattr(a, prop)
    r.operator("og.ca_pick_sound", text=v or "(none)", icon="SOUND").prop = prop


def enemy_sounds():
    """{etype: {"label", "roles": {role: [{"frame", "sound"}]}, "banks"}} of the game's nav enemies
    (nav_enemy_sounds.json: decoded from their art groups' animation sound tags)."""
    if "data" not in _ENEMY_SOUNDS:
        import json
        from pathlib import Path
        p = Path(__file__).parent / "nav_enemy_sounds.json"
        try:
            _ENEMY_SOUNDS["data"] = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _ENEMY_SOUNDS["data"] = {}
    return _ENEMY_SOUNDS["data"]


_ENEMY_SOUNDS: dict = {}
_ENEMY_ITEMS: list = []


def _enemy_items(self, ctx):
    d = enemy_sounds()
    _ENEMY_ITEMS[:] = [(k, f"{v.get('label', k)}  ({', '.join(v.get('banks', []))})", k, i)
                       for i, (k, v) in enumerate(sorted(d.items()))] or [("", "(no data)", "", 0)]
    return _ENEMY_ITEMS


class OG_OT_CaCopyEnemySounds(bpy.types.Operator):
    """Copy a game enemy's sounds for each action (the first sound of each of its animations)"""
    bl_idname = "og.ca_copy_enemy_sounds"
    bl_label = "Copy from Existing"
    bl_options = {"REGISTER", "UNDO"}
    bl_property = "enemy"
    enemy: EnumProperty(name="Enemy", items=_enemy_items)

    def invoke(self, ctx, event):
        ctx.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

    def execute(self, ctx):
        a = active(ctx.scene)
        e = enemy_sounds().get(self.enemy)
        if a is None or not e:
            return {"CANCELLED"}
        n = 0
        for role, _f, _need, _fb in NAV_ROLES:
            tags = (e.get("roles") or {}).get(role) or []
            silent = set(e.get("silent") or [])         # (tags in no sound bank: silent in the game too)
            snd = next((t.get("sound") for t in tags if t.get("sound") and t.get("sound") not in silent), "")
            setattr(a, "snd_" + role.replace("-", "_"), snd)
            n += bool(snd)
        banks = ", ".join(x for x in e.get("banks", []) if x != "common")
        self.report({"INFO"}, f"{n} sound(s) from {e.get('label', self.enemy)}"
                              + (f" (needs the {banks} sound bank)" if banks else ""))
        return {"FINISHED"}


class OG_OT_CaExport(bpy.types.Operator):
    """Write the custom actor's model file and its build line (all of them: every exported actor)"""
    bl_idname = "og.ca_export"
    bl_label = "Export"
    bl_options = {"REGISTER"}
    all: BoolProperty()
    glb_only: BoolProperty(description="Only the model file: no build line, the collision data kept as it was")

    def execute(self, ctx):
        from .export.actors_export import export_actor
        sc = ctx.scene
        acts = list(sc.og_custom_actors) if self.all else [active(sc)]
        done, errs = 0, []
        for a in acts:
            if a is None:
                continue
            _EXPORTING.append(1)
            try:
                e = export_actor(sc, a, glb_only=self.glb_only)
                ctx.view_layer.update()                  # (its own edits don't mark it changed)
            finally:
                _EXPORTING.clear()
            if e:
                errs.append(f"{a.name}: {e}")
            else:
                a.needs_export = False
                _DIRTY.discard((sc.name, clean(a.name)))
                a.export_sig = export_inputs(a)
                if not self.glb_only:
                    a.code_sig = code_signature(sc, a)
                refresh_placed_sizes(a)              # (its placed empties at their automatic size: the new model's)
                done += 1
        if done:
            from .project_file import record_blend
            record_blend(sc)                  # (its custom actors in the project file; its former actors' build lines go first)
        if errs:
            self.report({"ERROR"}, "; ".join(errs[:3]))
            return {"CANCELLED"} if not done else {"FINISHED"}
        self.report({"INFO"}, f"{done} custom actor(s) exported (build the level to compile them)")
        return {"FINISHED"}


class OG_OT_CaPlace(bpy.types.Operator):
    """Place this custom actor in the active level at the 3D cursor"""
    bl_idname = "og.ca_place"
    bl_label = "Place in Level"
    bl_options = {"REGISTER", "UNDO"}
    name: StringProperty(options={"SKIP_SAVE"}, description="The custom actor (empty: the active one)")
    variant: StringProperty(options={"SKIP_SAVE"},
                            description="Its variant (empty: Spawn Objects' Variant from the list, the active "
                                        "variant from the OpenGOAL Actors tab)")

    def execute(self, ctx):
        a = actor_by_name(ctx.scene, self.name) if self.name else active(ctx.scene)
        from .collections import _active_level_col
        if a is None or not clean(a.name) or _active_level_col(ctx.scene) is None:
            self.report({"ERROR"}, "Needs a named custom actor and a level")
            return {"CANCELLED"}
        from .operators.spawn import make_actor
        from .collections import select_only
        var = None
        names = variant_names(a)
        if names:
            pick = self.variant
            if not pick and self.name:                    # (Spawn Objects: its Variant list)
                pick = str(getattr(ctx.scene.og_props, "spawn_variant", "") or "")
            if not pick and not self.name:
                pick = clean(cur(a).variant.name) if is_view(cur(a)) else ""
            var = pick if pick in names else names[0]
        # (its preview: the Model collection / its variant's)
        o = make_actor(ctx, clean(a.name), ctx.scene.cursor.location, variant=var)
        if a.template == "crate":                         # its Crate settings start from the template's
            o["og_crate_type"] = a.crate_type
            o["og_crate_pickup"] = a.crate_pickup
            o["og_crate_pickup_amount"] = a.crate_amount
        select_only(o, ctx)
        return {"FINISHED"}


class OG_OT_CaVariantAdd(bpy.types.Operator):
    """Add a variant: its name, and its own Model / Collision collections (under the actor's), picked in its fields.
    The first one takes the meshes already in the actor's Model / Collision collections and its armature"""
    bl_idname = "og.ca_variant_add"
    bl_label = "Add Variant"
    bl_options = {"REGISTER", "UNDO"}
    name: StringProperty(name="Name", default="",
                         description="The variant's name: the placed actor's 'variant lump; its art group is "
                                     "<actor>-<name>-ag")

    @classmethod
    def poll(cls, ctx):
        a = active(ctx.scene)
        return a is not None and a.collection is not None and a.template in CODED and a.template != "water"

    def invoke(self, ctx, event):
        a = active(ctx.scene)
        have = {clean(v.name) for v in a.variants}
        self.name = next(f"v{k}" for k in range(1, 999) if f"v{k}" not in have)
        return ctx.window_manager.invoke_props_dialog(self)

    def draw(self, ctx):
        self.layout.prop(self, "name")
        n = clean(self.name)
        if n != self.name:
            r = self.layout.row(); r.enabled = False
            r.label(text=f"Saved as '{n}'", icon="INFO")

    def execute(self, ctx):
        a = active(ctx.scene)
        if a is None or a.collection is None or a.template not in CODED or a.template == "water":
            return {"CANCELLED"}
        have = {clean(v.name) for v in a.variants}
        base = clean(self.name) or "v"
        vn = base if base not in have else next(f"{base}-{k}" for k in range(2, 999) if f"{base}-{k}" not in have)
        first = not len(a.variants)
        model, coll = sub(a, "Model", create=True), sub(a, "Collision", create=True)
        mc = variant_collection(a, "Model", vn)
        cc = variant_collection(a, "Collision", vn)
        if first:
            # an actor made before its variants: what it has becomes its first variant
            for parent, dst in ((model, mc), (coll, cc)):
                for o in list(parent.objects):
                    if o.name not in dst.objects:
                        dst.objects.link(o)
                    parent.objects.unlink(o)
        arm = a.armature if first else None
        v = a.variants.add()
        v["name"] = vn                                   # (no callbacks: set below)
        v.prev = vn
        v.model, v.collision = mc, cc
        if arm is not None:
            v.armature = arm
        a.variant_index = len(a.variants) - 1
        if not a.use_variants:
            a["use_variants"] = True
        _variants_changed(a, ctx)
        self.report({"INFO"}, f"Variant '{vn}': collections {mc.name}, {cc.name}"
                              + (" (the actor's model / collision moved in)" if first else ""))
        return {"FINISHED"}


class OG_OT_CaVariantRemove(bpy.types.Operator):
    """Remove this variant from the list (its collections and objects stay; placed actors using it fall back to the
    first variant)"""
    bl_idname = "og.ca_variant_remove"
    bl_label = "Remove Variant"
    bl_options = {"REGISTER", "UNDO"}
    index: IntProperty(options={"SKIP_SAVE"})

    def execute(self, ctx):
        a = active(ctx.scene)
        if a is None or not (0 <= self.index < len(a.variants)):
            return {"CANCELLED"}
        a.variants.remove(self.index)
        a.variant_index = min(a.variant_index, max(0, len(a.variants) - 1))
        _variants_changed(a, ctx)
        return {"FINISHED"}


class OG_OT_CaVariantActive(bpy.types.Operator):
    """Show / edit this variant in the panels (Collision, spheres, bounds; Place in Level places it)"""
    bl_idname = "og.ca_variant_active"
    bl_label = "Active Variant"
    bl_options = {"REGISTER", "UNDO"}
    og_ui_only = True
    index: IntProperty(options={"SKIP_SAVE"})

    def execute(self, ctx):
        a = active(ctx.scene)
        if a is None or not (0 <= self.index < len(a.variants)):
            return {"CANCELLED"}
        a.variant_index = self.index
        bump()
        return {"FINISHED"}


class OG_OT_CaCameraRig(bpy.types.Operator):
    """Make the camera rig: an armature with a 'camera' bone (animate it) and a Blender camera that
    follows the bone, its FOV from the bone's X scale, to look through it"""
    bl_idname = "og.ca_camera_rig"
    bl_label = "Make Camera Rig"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, ctx):
        a = active(ctx.scene)                   # (F3: no actor)
        return a is not None and a.collection is not None

    def execute(self, ctx):
        a = active(ctx.scene)
        if a is None or a.collection is None:
            return {"CANCELLED"}
        if a.armature is not None and a.armature.type != "ARMATURE":
            self.report({"ERROR"}, f"'{a.armature.name}' isn't an armature")
            return {"CANCELLED"}
        n = clean(a.name) or "camera"
        model = sub(a, "Model", create=True)
        arm = a.armature
        if arm is None:
            arm = bpy.data.objects.new(f"{n}-rig", bpy.data.armatures.new(f"{n}-rig"))
            model.objects.link(arm)
            arm.location = ctx.scene.cursor.location
            a.armature = arm
        cb = arm.data.bones.get(CAM_BONE)
        if cb is None or cb.parent is None:
            vl = ctx.view_layer
            vl.update()                          # (a rig just made isn't in vl.objects until then)
            if vl.objects.get(arm.name) is None:
                # (Edit Mode needs it in the view layer: an excluded collection can't be entered)
                self.report({"ERROR"}, f"'{arm.name}' isn't in this view layer (its collection is excluded): "
                                       "include it, then Make Camera Rig again")
                return {"CANCELLED"}
            prev = vl.objects.active
            if prev is not None and prev.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
            # (a hidden armature can't enter Edit Mode: shown for it, hidden again after)
            hid = (arm.hide_get(view_layer=vl), arm.hide_viewport)
            arm.hide_set(False, view_layer=vl)
            arm.hide_viewport = False
            vl.objects.active = arm
            try:
                bpy.ops.object.mode_set(mode="EDIT")
                eb = arm.data.edit_bones
                b = eb.get(CAM_BONE)
                if b is None:
                    b = eb.new(CAM_BONE)
                    b.head = (0, 0, 0)
                    b.tail = (0, 0, 0.5)     # pointing up: the view (the bone's -Z) looks along +Y, up +Z
                if b.parent is None:
                    # the game's first bone is a matrix joint, whose scale (the FOV) it never reads:
                    # the camera goes under a still root bone (rest = no turn, so the shots don't move)
                    r = eb.get("root") or eb.new("root")
                    r.head, r.tail, r.roll = (0, 0, 0), (0, 0.25, 0), 0.0
                    b.parent = r
                bpy.ops.object.mode_set(mode="OBJECT")
            except RuntimeError as e:
                self.report({"ERROR"}, f"couldn't edit '{arm.name}'s bones: {e}")
                return {"CANCELLED"}
            finally:
                if arm.mode != "OBJECT":
                    try:
                        bpy.ops.object.mode_set(mode="OBJECT")
                    except RuntimeError:
                        pass
                arm.hide_viewport = hid[1]
                arm.hide_set(hid[0], view_layer=vl)
                vl.objects.active = prev if prev is not None else arm
        cam = view_camera(a)
        if cam is None:
            cc = sub(a, "Camera", create=True)
            cam = bpy.data.objects.new(f"{n}-view", bpy.data.cameras.new(f"{n}-view"))
            cc.objects.link(cam)
        for kind in ("COPY_LOCATION", "COPY_ROTATION"):
            c = next((c for c in cam.constraints if c.type == kind), None) or cam.constraints.new(kind)
            c.target, c.subtarget = arm, CAM_BONE
        cam.data.sensor_fit = "HORIZONTAL"
        cam.data.lens_unit = "FOV"
        cam.data.driver_remove("lens")
        d = cam.data.driver_add("lens").driver           # FOV 2 atan(FOV_K / sx) as a focal length
        d.type = "SCRIPTED"
        v = d.variables.new()
        v.name, v.type = "sx", "TRANSFORMS"
        v.targets[0].id = arm
        v.targets[0].bone_target = CAM_BONE
        v.targets[0].transform_type = "SCALE_X"
        v.targets[0].transform_space = "LOCAL_SPACE"
        # (a fixed sensor width: a driver reading the camera's own sensor_width is a dependency cycle)
        cam.data.sensor_width = 36.0
        d.expression = f"18.0 * max(sx, 0.0001) / {FOV_K:.6f}"
        sync_anims(a)
        return {"FINISHED"}


def view_camera(a):
    c = sub(a, "Camera")
    return next((o for o in c.all_objects if o.type == "CAMERA"), None) if c is not None else None


class OG_OT_CaCameraView(bpy.types.Operator):
    """Look through the rig's camera (the scene camera becomes it)"""
    bl_idname = "og.ca_camera_view"
    bl_label = "Look Through"
    bl_options = {"REGISTER"}

    def execute(self, ctx):
        a = active(ctx.scene)
        cam = view_camera(a) if a is not None else None
        if cam is None:
            self.report({"ERROR"}, "No rig camera: Make Camera Rig first")
            return {"CANCELLED"}
        ctx.scene.camera = cam
        for area in (ctx.screen.areas if ctx.screen else ()):
            if area.type == "VIEW_3D":
                area.spaces.active.region_3d.view_perspective = "CAMERA"
                break
        return {"FINISHED"}


class OG_OT_CaCameraFov(bpy.types.Operator):
    """Set the shot's field of view at this frame (the camera bone's X scale, which the game reads as the FOV)"""
    bl_idname = "og.ca_camera_fov"
    bl_label = "Set FOV"
    bl_options = {"REGISTER", "UNDO"}
    fov: FloatProperty(name="FOV (degrees)", default=72.7, min=10.6, max=170.0,
                       description="Horizontal field of view")
    key: BoolProperty(name="Insert keyframe", default=True)

    def invoke(self, ctx, event):
        a = active(ctx.scene)
        pb = camera_bone(a) if a is not None else None
        if pb is not None:
            self.fov = round(scale_to_fov(pb.scale.x), 1)
        return ctx.window_manager.invoke_props_dialog(self)

    def execute(self, ctx):
        a = active(ctx.scene)
        pb = camera_bone(a) if a is not None else None
        if pb is None:
            return {"CANCELLED"}
        pb.scale.x = fov_to_scale(self.fov)
        if self.key:
            pb.keyframe_insert("scale", index=0)
        return {"FINISHED"}


def active(scene):
    i = scene.og_custom_actor_index
    return scene.og_custom_actors[i] if 0 <= i < len(scene.og_custom_actors) else None


def actor_by_name(scene, name):
    return next((a for a in scene.og_custom_actors if clean(a.name) == name), None)


# ── panels (the OpenGOAL Actors tab) ───────────────────────────────────────

def variants_label(a):
    """'X variants' for the list ('' without variants)."""
    n = len(a.variants) if uses_variants(a) else 0
    return f"{n} variant{'' if n == 1 else 's'}" if n else ""


def list_filter_match(a, flt):
    """The list's search: the actor's name or its template's name (e.g. 'water' shows every Water actor);
    * and ? work as in Blender's own filter."""
    import fnmatch
    flt = flt.strip().lower()
    if not flt:
        return True
    pat = flt if any(c in flt for c in "*?[") else f"*{flt}*"
    return any(fnmatch.fnmatchcase(s.lower(), pat) for s in (a.name, TEMPLATE_LABELS.get(a.template, ""), a.template))


class OG_UL_CustomActors(bpy.types.UIList):
    def draw_item(self, ctx, layout, data, item, icon, active_data, active_propname):
        r = layout.row(align=True)
        r.prop(item, "name", text="", emboss=False, icon=TEMPLATE_ICONS.get(item.template, "OBJECT_DATA"))
        vt = variants_label(item)
        if vt:
            s = r.row(align=True); s.enabled = False
            s.label(text=vt)
        if changed_cached(ctx.scene, item):
            r.label(text="", icon="FILE_REFRESH")         # changed since its last export

    def filter_items(self, ctx, data, propname):
        """The search matches the name or the template's name; sort by name as Blender's own list does."""
        items = getattr(data, propname)
        flags = []
        if self.filter_name:
            flags = [self.bitflag_filter_item if list_filter_match(a, self.filter_name) else 0 for a in items]
        order = []
        if self.use_filter_sort_alpha:
            order = bpy.types.UI_UL_list.sort_items_by_name(items, "name")
        return flags, order


class OG_UL_CaAnims(bpy.types.UIList):
    def draw_item(self, ctx, layout, data, item, icon, active_data, active_propname, index):
        r = layout.row(align=True)
        r.prop(item, "include", text="")
        r.prop(item, "name", text="", emboss=False, icon="NLA")
        t = track_of(data, item)
        if t is None:
            r.label(text="(no track)")
            return
        f0, f1 = track_range(t)
        # (the glTF keys are in seconds at the scene's frame rate; the game plays them at 60 fps)
        fps = ctx.scene.render.fps / (ctx.scene.render.fps_base or 1.0)
        r.label(text=("idle  " if index == _first_included(data) else "") + f"{(f1 - f0) / fps:.1f} s")
        b = r.row(align=True); b.scale_x = 0.55
        b.prop(item, "blend", text="")
        ad = data.armature.animation_data
        editing = ad.use_tweak_mode and ad.nla_tracks.active == t
        playing = t.is_solo and ctx.screen is not None and ctx.screen.is_animation_playing
        r.operator("og.ca_track_start", text="", icon="REW", emboss=False).index = index
        r.operator("og.ca_track_play", text="", icon="PAUSE" if playing else "PLAY", emboss=False).index = index
        r.operator("og.ca_track_edit", text="", icon="CHECKMARK" if editing else "GREASEPENCIL",
                   emboss=False).index = index


def _first_included(a):
    return next((i for i, x in enumerate(a.anims) if x.include), -1)


class _Tab:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "OpenGOAL Actors"


class OG_PT_CaList(_Tab, bpy.types.Panel):
    bl_label = "Custom Actors"
    bl_idname = "OG_PT_ca_list"
    bl_order = 1

    def draw(self, ctx):
        sc = ctx.scene
        l = self.layout
        r = l.row()
        r.template_list("OG_UL_CustomActors", "", sc, "og_custom_actors", sc, "og_custom_actor_index", rows=5)
        c = r.column(align=True)
        c.operator("og.ca_add", text="", icon="ADD")
        c.operator("og.ca_remove", text="", icon="REMOVE")
        c.operator("og.ca_delete", text="", icon="TRASH")
        c.separator()
        c.operator("og.ca_duplicate", text="", icon="DUPLICATE")
        c.operator("og.ca_select_actor", text="", icon="RESTRICT_SELECT_OFF")
        r = l.row(align=True)
        r.operator("og.ca_export", text="Export This", icon="EXPORT").all = False
        op = r.operator("og.ca_export", text="GLB Only")
        op.all, op.glb_only = False, True
        r.operator("og.ca_export", text="Export All").all = True
        a = active(sc)
        why = changed_cached(sc, a) if a is not None else ""
        if why:
            g = l.row(); g.alert = True
            g.label(text=f"Not exported yet: {why}", icon="FILE_REFRESH")
            if why == "code changed" or (why == "never exported"):
                g = l.row(); g.enabled = False; g.scale_y = 0.7
                g.label(text="GLB Only won't write its build line / code: use Export This", icon="INFO")


class OG_PT_CaSettings(_Tab, bpy.types.Panel):
    bl_label = "Settings"
    bl_idname = "OG_PT_ca_settings"
    bl_order = 2

    @classmethod
    def poll(cls, ctx):
        return active(ctx.scene) is not None

    def draw(self, ctx):
        a = active(ctx.scene)
        l = self.layout
        cv = cur(a)
        l.operator("og.ca_place", icon="EMPTY_ARROWS",
                   text=f"Place in Level ({cv.variant.name})" if is_view(cv) else "Place in Level")
        l.prop(a, "name")
        l.prop(a, "template")
        l.prop(a, "collection")
        variants = uses_variants(a)
        if not variants:
            l.prop(a, "armature")
        if a.template in CODED and a.template != "water":
            l.prop(a, "use_variants")
        if variants:
            _draw_variants(l, a)
        l.prop(a, "origin")
        for text, red in checks_cached(ctx.scene, a):
            r = l.row()
            if red:
                r.alert = True
            else:
                r.enabled = False
            r.label(text=text, icon="ERROR" if red else "INFO")
        box = l.box()
        box.prop(a, "show_advanced", icon="TRIA_DOWN" if a.show_advanced else "TRIA_RIGHT", emboss=False)
        if a.show_advanced:
            _draw_advanced(box, a, cv)


def bucket_number(a):
    """The render bucket picked (Auto off) as its :texture-bucket number."""
    return next(t[3] for t in BUCKETS if t[0] == a.bucket)


def blended_materials(a):
    """The model meshes' alpha blended materials (glTF BLEND) of actor / variant view a: names."""
    out = []
    for o in model_objects(a):
        if o.type != "MESH":
            continue
        for s in o.material_slots:
            m = s.material
            if m is not None and m.name not in out and CW.material_blended(m):
                out.append(m.name)
    return out


def auto_bucket(a):
    """(number, why) of the Auto render bucket: the Water template's see-through liquids and models with an alpha
    blended material: the water bucket (2); else the background one (0, build-actor's default)."""
    if a.template == "water":
        if CW.transparent(a.water.liquid):
            return 2, "a see-through liquid"
        return 0, "an opaque liquid"
    bl = blended_materials(a)
    if bl:
        return 2, f"alpha blended material {bl[0]}" + (f" (+{len(bl) - 1})" if len(bl) > 1 else "")
    return 0, "no alpha blended material"


def render_bucket(a):
    """The :texture-bucket of its build line: None for the background bucket (0: build-actor's default, nothing
    written), else the number (Auto: auto_bucket; else the one picked)."""
    n = auto_bucket(a)[0] if a.bucket_auto else bucket_number(a)
    return n or None


def _draw_advanced(l, a, cv):
    """Settings > Advanced settings: Code, Auto bounds, Auto render bucket."""
    if a.template in CODED:
        l.prop(a, "code_place")
    r = l.row(align=True)
    r.prop(a, "bounds_auto", text="Auto bounds")
    sub_ = r.row(align=True); sub_.enabled = not a.bounds_auto
    sub_.prop(a, "bounds", text="Bounds")
    if a.bounds_auto:
        g = l.row(); g.enabled = False; g.scale_y = 0.7
        g.label(text=(f"{cv.variant.name}: " if is_view(cv) else "") + f"Bounds: {auto_bounds_cached(cv)} m (model, collision"
                     + (f", animations +{cv.anim_reach:.1f} m)" if cv.anim_reach else "; animations: at export)"),
                icon="INFO")
    r = l.row(align=True)
    r.prop(a, "bucket_auto", text="Auto render bucket")
    sub_ = r.row(align=True); sub_.enabled = not a.bucket_auto
    sub_.prop(a, "bucket", text="")
    if a.bucket_auto:
        n, why = auto_bucket(cv)
        g = l.row(); g.enabled = False; g.scale_y = 0.7
        g.label(text=f"Render bucket: {next(t[1] for t in BUCKETS if t[3] == n)} ({why})", icon="INFO")


def _draw_variants(l, a):
    """Settings > Use variants: a collapsible box per variant (name, Model / Collision collections, armature), the
    active one (the other panels show it) picked by its dot, then Add Variant."""
    col = l.column(align=True)
    for i, v in enumerate(a.variants):
        box = col.box()
        r = box.row(align=True)
        r.prop(v, "show", text="", icon="TRIA_DOWN" if v.show else "TRIA_RIGHT", emboss=False)
        r.operator("og.ca_variant_active", text="", emboss=False,
                   icon="RADIOBUT_ON" if i == a.variant_index else "RADIOBUT_OFF").index = i
        r.label(text=(v.name or "(no name)") + ("  (default)" if i == 0 else ""), icon="OUTLINER_COLLECTION")
        r.operator("og.ca_variant_remove", text="", icon="X", emboss=False).index = i
        if v.show:
            c = box.column(align=True)
            c.prop(v, "name")
            c.prop(v, "model")
            c.prop(v, "collision")
            c.prop(v, "armature")
    l.operator("og.ca_variant_add", icon="ADD")
    g = l.column(); g.enabled = False; g.scale_y = 0.7
    if not len(a.variants):
        g.label(text="No variant yet: Add Variant names the first one", icon="INFO")
    g.label(text="Each variant: its own art group (<name>-<variant>-ag), same code", icon="INFO")
    g.label(text="Placed: its Variant setting ('variant lump; unknown: the first)", icon="BLANK1")
    g.label(text="Animations: the first variant's list; the others the same names / order", icon="BLANK1")


class OG_PT_CaBasic(_Tab, bpy.types.Panel):
    bl_label = "Basic Actor"
    bl_idname = "OG_PT_ca_basic"
    bl_order = 3

    @classmethod
    def poll(cls, ctx):
        a = active(ctx.scene)
        return a is not None and a.template == "basic"

    def draw(self, ctx):
        a = active(ctx.scene)
        l = self.layout
        if a.armature is not None:
            l.prop_search(a, "trigger_anim", a, "anims", icon="NLA")
        g = l.column(); g.enabled = False; g.scale_y = 0.7
        g.label(text="Loops its idle (Idle & Death panel; empty: the first exported one)", icon="INFO")
        g.label(text="'trigger (a button's notify list ...) plays the 'trigger animation", icon="BLANK1")
        _code_box(l, a)


def _prim_box(l, a, o, sphere):
    box = l.box()
    r = box.row(align=True)
    r.operator("og.ca_select", text="", icon="RESTRICT_SELECT_OFF", emboss=False).name = o.name
    r.label(text=o.name + (f"  ({sphere_radius(o):.2f} m)" if sphere else ""),
            icon="SPHERE" if sphere else "MESH_CUBE")
    if sphere:
        r.operator("og.ca_sphere_remove", text="", icon="X", emboss=False).name = o.name
    r = box.row(align=True)
    r.label(text="Follows")
    if a.armature is not None:
        r.prop_search(o, "og_ca_bone", a.armature.data, "bones", text="")
    else:
        r.label(text="the actor")
    c = box.column(align=True)
    if a.template == "nav_enemy":
        c.prop(o, "og_ca_touch", text="Touched")
        return
    if a.template not in ("button", "crate", "door", "bridge"):
        c.prop(o, "og_ca_solid", text="Acts as")
    if a.template in ("basic", "rigid"):
        c.prop(o, "og_ca_touch", text="Touched")
        c.prop(o, "og_ca_attack", text="Attacked")


class OG_PT_CaCollision(_Tab, bpy.types.Panel):
    bl_label = "Collision"
    bl_idname = "OG_PT_ca_collision"
    bl_order = 4
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, ctx):
        a = active(ctx.scene)
        return a is not None and a.template in COLLIDING

    def draw(self, ctx):
        a = active(ctx.scene)
        cv = cur(a)                     # (variants: the active one's collision)
        l = self.layout
        if is_view(cv):
            r = l.row(); r.enabled = False
            r.label(text=f"Variant '{cv.variant.name}' (pick another in Settings)", icon="OUTLINER_COLLECTION")
        l.prop(a, "coll_meshes")
        if a.coll_meshes:
            ms = collision_objects(cv)
            for o in ms:
                _prim_box(l, cv, o, False)
            if not ms:
                r = l.row(); r.alert = True
                r.label(text="No mesh in the Collision collection", icon="ERROR")
        if a.template == "bridge":
            g = l.column(); g.enabled = False; g.scale_y = 0.7
            g.label(text="A bridge: one collision mesh, parented to a plank bone (each plank uses it)", icon="INFO")
            return
        r = l.row()
        r.label(text=f"Spheres ({len(collision_spheres(cv))})", icon="SPHERE")
        r.operator("og.ca_sphere_add", text="", icon="ADD")
        for o in collision_spheres(cv):
            _prim_box(l, cv, o, True)
        box = l.box()
        box.prop(a, "main_mode")
        if a.main_mode == "MANUAL":
            mo = main_sphere_object(cv)
            if mo is None:
                box.operator("og.ca_sphere_add", text="Add the Main Sphere", icon="ADD").main = True
            else:
                r = box.row(align=True)
                r.operator("og.ca_select", text="", icon="RESTRICT_SELECT_OFF", emboss=False).name = mo.name
                r.label(text=f"{mo.name}  ({sphere_radius(mo):.2f} m)", icon="SPHERE")
                if cv.armature is not None:
                    box.prop_search(mo, "og_ca_bone", cv.armature.data, "bones", text="Follows")
        else:
            if cv.armature is not None:
                box.prop_search(a, "main_bone", cv.armature.data, "bones")
            g = box.row(); g.enabled = False; g.scale_y = 0.7
            g.label(text=f"Radius {auto_bounds(cv, a.main_mode == 'AUTO_ANIM')} m", icon="INFO")
        g = box.column(); g.enabled = False; g.scale_y = 0.7
        g.label(text="The game checks Jak is inside it before the other collision", icon="INFO")
        box = l.box()
        if a.template == "nav_enemy":
            # (a nav enemy's nav sphere is its Nav radius: the nav sphere settings aren't used for it)
            g = box.column(); g.enabled = False; g.scale_y = 0.7
            g.label(text=f"Nav sphere: the Nav Enemy panel's Nav radius ({a.nav_radius:.2f} m)", icon="INFO")
        else:
            _draw_nav_sphere(box, a, cv)
        g = l.column(); g.enabled = False; g.scale_y = 0.7
        g.label(text="Follows: empty = the whole actor; or parent it to a bone", icon="INFO")
        g.label(text="Carries Jak: he moves with it as it moves / animates", icon="BLANK1")
        g.label(text="Collision meshes are invisible in game; the model's meshes have none", icon="BLANK1")
        g.label(text="Spheres: move / scale the empties (radius = display size x scale)", icon="BLANK1")


def _draw_nav_sphere(box, a, cv=None):
    """The Collision panel's nav sphere box (Auto / Manual / None); cv: the variant shown."""
    r = box.row(align=True)
    r.prop(a, "nav_mode")
    if a.nav_mode == "MANUAL":
        no = nav_sphere_object(cv if cv is not None else a)
        if no is None:
            box.operator("og.ca_sphere_add", text="Add the Nav Sphere", icon="ADD").nav = True
            g = box.row(); g.enabled = False; g.scale_y = 0.7
            g.label(text=f"Until then: {a.nav_value:.2f} m", icon="INFO")
        else:
            r = box.row(align=True)
            r.operator("og.ca_select", text="", icon="RESTRICT_SELECT_OFF", emboss=False).name = no.name
            r.label(text=f"{no.name}  ({sphere_radius(no):.2f} m)", icon="SPHERE")
            r.operator("og.ca_sphere_remove", text="", icon="X", emboss=False).name = no.name
    g = box.column(); g.enabled = False; g.scale_y = 0.7
    if a.nav_mode == "NONE":
        g.label(text="No nav sphere: nav enemies walk through it", icon="INFO")
    else:
        g.label(text="Nav sphere: nav enemies keep out (the game centres it on the main", icon="INFO")
        g.label(text="sphere: only its radius counts)", icon="BLANK1")
        g.label(text="Placed: link a nav mesh (Nav Mesh settings / nav-mesh-actor link)", icon="BLANK1")


def part_row(l, a, prop, label):
    r = l.row(align=True)
    r.label(text=label)
    r.operator("og.ca_pick_part", text=getattr(a, prop) or "(none)", icon="PARTICLES").prop = prop


class OG_PT_CaLife(_Tab, bpy.types.Panel):
    bl_label = "Idle & Death"
    bl_idname = "OG_PT_ca_life"
    bl_order = 6

    @classmethod
    def poll(cls, ctx):
        a = active(ctx.scene)
        # (the button's idle / pressing / pressed: its Button panel)
        return a is not None and a.template in LIFE and a.template != "button"

    def draw(self, ctx):
        a = active(ctx.scene)
        l = self.layout
        ip, isnd, dp, dsnd = life_props(a)
        box = l.box()
        box.label(text="Idle", icon="LOOP_FORWARDS")
        if a.template in IDLE_ANIM and a.armature is not None:
            box.prop_search(a, "idle_anim", a, "anims", icon="NLA")
        part_row(box, a, ip, "Particles")
        if getattr(a, ip):
            box.prop(a, "part_follow_rot")
        sound_row(box, a, isnd, "Sound")
        if a.template in SYNCED:
            box.prop(a, "use_sync")
            if a.use_sync:
                g = box.column(); g.enabled = False; g.scale_y = 0.7
                g.label(text="Placed: Sync = speed (1 = as made) and phase (0-1)", icon="INFO")
        if a.template in DYING:
            box = l.box()
            box.label(text="Collected" if a.template == "collectable" else "Dying", icon="GHOST_DISABLED")
            if a.armature is not None:
                box.prop_search(a, "die_anim", a, "anims", icon="NLA", text="Animation")
            part_row(box, a, dp, "Particles")
            sound_row(box, a, dsnd, "Sound")
            g = box.column(); g.enabled = False; g.scale_y = 0.7
            g.label(text={"basic": "When a collision 'Breaks the actor' (or 'explode)",
                           "crate": "When it breaks (before the game's break particles / sound)",
                           "rigid": "When a collision 'Breaks the actor' (or 'explode)",
                           "collectable": "When collected (then hidden)"}.get(a.template, ""), icon="INFO")
        g = l.column(); g.enabled = False; g.scale_y = 0.7
        if a.template == "door":
            g.label(text="Its open animation: the Door panel", icon="INFO")
        elif a.template == "platform":
            g.label(text="Idle particles replace the Eco particles", icon="INFO")
        g.label(text="Particles from a level file load that file with the level", icon="BLANK1")


class OG_PT_CaExploder(_Tab, bpy.types.Panel):
    bl_label = "Exploder Joints"
    bl_idname = "OG_PT_ca_exploder"
    bl_order = 7
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, ctx):
        a = active(ctx.scene)
        # (a rope bridge's code has no exploder: its planks are its joints)
        return a is not None and a.template in CODED and a.template not in ("bridge", "water")

    def draw_header(self, ctx):
        self.layout.prop(active(ctx.scene), "exploder", text="")

    def draw(self, ctx):
        a = active(ctx.scene)
        eb = explode_bones(cur(a))
        box = self.layout.box()                  # (the bones: selectable with Exploder joints off too)
        r = box.row()
        if not eb:
            r.alert = a.exploder
        r.prop(a, "show_explode_bones", text=f"{len(eb)} bone(s) found", emboss=False,
               icon="TRIA_DOWN" if a.show_explode_bones else "TRIA_RIGHT")
        if a.show_explode_bones and eb:
            c = box.column(align=True)
            for b in eb:
                r = c.row(align=True)
                r.operator("og.ca_select_bone", text="", icon="RESTRICT_SELECT_OFF", emboss=False).bone = b
                r.label(text=b, icon="BONE_DATA")
        l = self.layout.column()
        l.enabled = a.exploder
        g = l.column(); g.enabled = False; g.scale_y = 0.7
        g.label(text="Bones with '_explode' in their name fly apart:", icon="INFO")
        g.label(text="e.g. arm_explode, lid_explode.01 (Blender's .001 copies count)", icon="BLANK1")
        l.prop(a, "explode_time")
        if a.template in EXPLODING:
            l.prop(a, "explode_death")
        g = l.column(); g.enabled = False; g.scale_y = 0.7
        g.label(text=f"Its code gets ({clean(a.name)}-explode): call it from your own code", icon="INFO")
        if a.template == "basic":
            g.label(text="'explode (an event) makes it explode and disappear", icon="BLANK1")
        if a.template == "nav_enemy":
            g.label(text="Not on death (it plays its die animation)", icon="BLANK1")


def _code_box(l, a):
    box = l.box()
    if a.code_text is None:
        box.label(text="Code: generated at each level build", icon="FILE_SCRIPT")
        r = box.row(align=True)
        r.operator("og.ca_code_edit", text="Edit Code (make it my own)", icon="GREASEPENCIL")
        r.operator("og.ca_code_open", text="", icon="FILE_FOLDER")
        box.prop(a, "code_text", text="Or a text")
    else:
        box.prop(a, "code_text", text="Code")
        t = a.code_text
        g = box.row(); g.enabled = False; g.scale_y = 0.7
        g.label(text=(f"File: {t.filepath}" if t.filepath and not t.is_in_memory else "In this .blend (no file)"),
                icon="FILE" if t.filepath and not t.is_in_memory else "BLENDER")
        r = box.row(align=True)
        r.operator("og.ca_code_edit", text="Open", icon="GREASEPENCIL")
        r.operator("og.ca_code_open", text="Link a File", icon="FILE_FOLDER")
        r.operator("og.ca_code_reset", icon="FILE_REFRESH")
        g = box.column(); g.enabled = False; g.scale_y = 0.7
        g.label(text="Settings above no longer change its code", icon="INFO")


class OG_PT_CaNavEnemy(_Tab, bpy.types.Panel):
    bl_label = "Nav Enemy"
    bl_idname = "OG_PT_ca_nav_enemy"
    bl_order = 3

    @classmethod
    def poll(cls, ctx):
        a = active(ctx.scene)
        return a is not None and a.template == "nav_enemy"

    def draw(self, ctx):
        a = active(ctx.scene)
        l = self.layout
        l.prop(a, "nav_kind")
        if a.nav_kind == "FLOAT":
            c = l.column(align=True)
            c.prop(a, "float_low"); c.prop(a, "float_high"); c.prop(a, "float_bob")
        elif a.nav_kind == "SWIM":
            l.prop(a, "swim_depth")
        c = l.column(align=True)
        c.prop(a, "nav_walk_speed"); c.prop(a, "nav_run_speed")
        c = l.column(align=True)
        c.prop(a, "nav_notice"); c.prop(a, "nav_proximity"); c.prop(a, "nav_stop_chase")
        l.prop(a, "nav_radius")
        if a.armature is not None:
            l.prop_search(a, "nav_neck", a.armature.data, "bones", icon="BONE_DATA")
        if a.nav_kind == "WALK":
            l.prop(a, "nav_can_jump")
        box = l.box()
        r = box.row()
        r.prop(a, "show_nav_anims", icon="TRIA_DOWN" if a.show_nav_anims else "TRIA_RIGHT", emboss=False)
        if a.show_nav_anims:
            g = box.row(); g.enabled = False; g.scale_y = 0.7
            g.label(text="Empty: a track named like the role", icon="INFO")
            res = role_tracks(a)
            for role, _f, need, _fb in NAV_ROLES:
                if need == "jump" and not a.nav_can_jump:
                    continue
                r = box.row(align=True)
                r.prop_search(a, role_prop(role), a, "anims", text=role)
                got = role_track(a, role)
                r2 = r.row(); r2.enabled = False
                r2.label(text=got if got else f"-> {res[role] or '?'}",
                         icon="CHECKMARK" if got else ("ERROR" if need is True or need == "jump" else "BLANK1"))
        box = l.box()
        r = box.row()
        r.prop(a, "show_nav_sounds", icon="TRIA_DOWN" if a.show_nav_sounds else "TRIA_RIGHT", emboss=False)
        if a.show_nav_sounds:
            box.operator("og.ca_copy_enemy_sounds", icon="DUPLICATE")
            for role, _f, need, _fb in NAV_ROLES:
                if need == "jump" and not a.nav_can_jump:
                    continue
                sound_row(box, a, "snd_" + role.replace("-", "_"), role)
            g = box.column(); g.enabled = False; g.scale_y = 0.7
            g.label(text="Played when the role's animation starts", icon="INFO")
            g.label(text="A sound only plays if its bank is loaded (level sound banks)", icon="BLANK1")
        g = l.column(); g.enabled = False; g.scale_y = 0.7
        g.label(text="Placed: it needs a nav mesh and a path (its patrol points)", icon="INFO")
        if a.nav_kind == "FLOAT":
            g.label(text="Flies above its nav mesh (within 'Highest' + 2 m of it)", icon="BLANK1")
        elif a.nav_kind == "SWIM":
            g.label(text="Placed: its Water height (the surface); the nav mesh within 10 m", icon="BLANK1")
        g.label(text="Jak's attacks kill it; 'Hurts Jak' collision is its bite", icon="BLANK1")
        _code_box(l, a)


class OG_PT_CaDoor(_Tab, bpy.types.Panel):
    bl_label = "Door"
    bl_idname = "OG_PT_ca_door"
    bl_order = 3

    @classmethod
    def poll(cls, ctx):
        a = active(ctx.scene)
        return a is not None and a.template == "door"

    def draw(self, ctx):
        a = active(ctx.scene)
        l = self.layout
        if a.armature is not None:
            l.prop_search(a, "door_open_anim", a, "anims", icon="NLA")
        r = l.row(align=True)
        r.label(text="Opens with:")
        r.prop(a, "door_blue_eco", toggle=True)
        r.prop(a, "door_proximity", toggle=True)
        l.prop(a, "door_trigger")
        c = l.column(align=True)
        c.prop(a, "door_open_dist"); c.prop(a, "door_close_dist")
        l.prop(a, "door_timeout")
        r = l.row(align=True)
        r.prop(a, "door_hide_open"); r.prop(a, "door_remember"); r.prop(a, "door_remove_coll", text="No collision")
        l.prop(a, "door_speed")
        c = l.column(align=True)
        for p_, t_ in (("door_open_sound", "Open"), ("door_close_sound", "Close"),
                       ("door_lock_sound", "Lock"), ("door_unlock_sound", "Unlock")):
            sound_row(c, a, p_, t_)
        g = l.column(); g.enabled = False; g.scale_y = 0.7
        g.label(text="Open animation: closed at its first frame, open at its last", icon="INFO")
        g.label(text="Placed: the Eco Door settings (one-way, auto-close, lock by a button,", icon="BLANK1")
        g.label(text="starts open); nav enemies go through it while open", icon="BLANK1")
        _code_box(l, a)


class OG_PT_CaCollectable(_Tab, bpy.types.Panel):
    bl_label = "Collectable"
    bl_idname = "OG_PT_ca_collectable"
    bl_order = 3

    @classmethod
    def poll(cls, ctx):
        a = active(ctx.scene)
        return a is not None and a.template == "collectable"

    def draw(self, ctx):
        a = active(ctx.scene)
        l = self.layout
        r = l.row(align=True)
        r.prop(a, "col_respawn")
        if a.col_respawn == "TIMER":
            r.prop(a, "col_timer", text="")
        box = l.box()
        box.label(text="On collect", icon="FUND")
        r = box.row(align=True)
        r.prop(a, "col_give")
        if a.col_give not in ("NONE", "buzzer", "fuel-cell"):
            r.prop(a, "col_amount", text="")
        box.prop(a, "col_trigger")
        box.prop(a, "col_count")
        if a.col_count:
            g = box.row(); g.enabled = False; g.scale_y = 0.7
            g.label(text=f"*{clean(a.name)}-count*: " + ("saved with the game" if a.col_respawn == "SAVED"
                                                          else "for the session"), icon="INFO")
        r = l.row(align=True)
        r.prop(a, "col_on", expand=True)
        r = l.row(align=True)
        r.prop(a, "col_blue"); r.prop(a, "col_radius")
        g = l.column(); g.enabled = False; g.scale_y = 0.7
        g.label(text="Animations, particles, sounds: the Idle & Death panel", icon="INFO")
        g.label(text="Flies / cells: the placed one's game task (Actor Settings)", icon="BLANK1")
        _code_box(l, a)


class OG_PT_CaCrate(_Tab, bpy.types.Panel):
    bl_label = "Crate"
    bl_idname = "OG_PT_ca_crate"
    bl_order = 3

    @classmethod
    def poll(cls, ctx):
        a = active(ctx.scene)
        return a is not None and a.template == "crate"

    def draw(self, ctx):
        a = active(ctx.scene)
        l = self.layout
        c = l.column(align=True)
        c.prop(a, "crate_type"); c.prop(a, "crate_pickup"); c.prop(a, "crate_amount")
        l.prop_search(a, "crate_custom", ctx.scene, "og_custom_actors", icon="OUTLINER_OB_LIGHT")
        if a.crate_custom:
            g = l.column(); g.enabled = False; g.scale_y = 0.7
            g.label(text="Broken, it releases that collectable instead of its contents", icon="INFO")
            g.label(text="(released ones: gone once collected; its game task: the crate's)", icon="BLANK1")
        g = l.column(); g.enabled = False; g.scale_y = 0.7
        g.label(text="Defaults of a placed one: then its Crate settings (Actor Settings)", icon="INFO")
        g.label(text="Type = what breaks it: wood (any attack), iron (flop, uppercut ...),", icon="BLANK1")
        g.label(text="steel (yellow eco / explosions), dark eco (explodes, hurts Jak)", icon="BLANK1")
        g.label(text="Contents: the crate's pickups; it bounces when hit and not broken", icon="BLANK1")
        _code_box(l, a)


class OG_PT_CaButton(_Tab, bpy.types.Panel):
    bl_label = "Button"
    bl_idname = "OG_PT_ca_button"
    bl_order = 3

    @classmethod
    def poll(cls, ctx):
        a = active(ctx.scene)
        return a is not None and a.template == "button"

    def draw(self, ctx):
        a = active(ctx.scene)
        l = self.layout
        box = l.box()
        box.label(text="Pressed by", icon="HAND")
        c = box.column(align=True)
        for row in BUTTON_ROWS:
            r = c.row(align=True)
            for p in row:
                r.prop(a, p, toggle=True)
        if a.button_nav:
            box.prop(a, "button_nav_radius")
        for chk, subs in BUTTON_GROUPS:
            r = box.row(align=True)
            r.prop(a, chk)
            s = r.row(align=True); s.enabled = getattr(a, chk)
            for p in subs:
                s.prop(a, p, toggle=True)
        has_arm = a.armature is not None
        for title, icon, anim, part, snd in (("Idle (up)", "LOOP_FORWARDS", "button_idle_anim", "idle_part", "idle_sound"),
                                             ("Pressing", "TRIA_DOWN", "button_press", "button_press_part", "button_press_sound"),
                                             ("Pressed (down)", "LOOP_FORWARDS", "button_pressed_anim", "button_down_part", "button_down_sound")):
            box = l.box()
            box.label(text=title, icon=icon)
            if has_arm:
                box.prop_search(a, anim, a, "anims", icon="NLA", text="Animation")
            if anim == "button_press":
                box.prop(a, "button_speed")
            part_row(box, a, part, "Particles")
            sound_row(box, a, snd, "Sound")
        g = l.column(); g.enabled = False; g.scale_y = 0.7
        g.label(text="Pressing: up at its first frame, down at its last (back up: played back)", icon="INFO")
        g.label(text="No Idle / Pressed animation: it stays at that frame of Pressing", icon="BLANK1")
        g.label(text="Red eco: the picked attacks press it only while Jak has red eco", icon="BLANK1")
        g.label(text="Flut Flut: Jak on the Flut Flut walking onto it / its attacks", icon="BLANK1")
        g.label(text="Placed: the Wall Button's settings (timeout, notify actor, chain)", icon="BLANK1")
        g.label(text="Another actor's 'trigger presses it too", icon="BLANK1")
        _code_box(l, a)


class OG_PT_CaPlatform(_Tab, bpy.types.Panel):
    bl_label = "Platform"
    bl_idname = "OG_PT_ca_platform"
    bl_order = 3

    @classmethod
    def poll(cls, ctx):
        a = active(ctx.scene)
        return a is not None and a.template == "platform"

    def draw(self, ctx):
        a = active(ctx.scene)
        l = self.layout
        l.prop(a, "plat_particles")
        l.prop(a, "plat_blue")
        g = l.column(); g.enabled = False; g.scale_y = 0.7
        if a.plat_blue:
            g.label(text="Placed: the Eco Platform settings (notice distance, linked platforms)", icon="INFO")
            g.label(text="Still until Jak brings blue eco, then follows its path", icon="BLANK1")
        g.label(text="Placed: Path / Sync / Options like the Floating Platform", icon="INFO")
        g.label(text="No path: it stays put; Jak rides all its collision", icon="BLANK1")
        g.label(text="Plays its idle animation (Idle & Death panel)", icon="BLANK1")
        _code_box(l, a)


class OG_PT_CaRigid(_Tab, bpy.types.Panel):
    bl_label = "Rigid Body"
    bl_idname = "OG_PT_ca_rigid"
    bl_order = 3

    @classmethod
    def poll(cls, ctx):
        a = active(ctx.scene)
        return a is not None and a.template == "rigid"

    def draw(self, ctx):
        a = active(ctx.scene)
        l = self.layout
        l.prop(a, "rb_float")
        c = l.column(align=True)
        c.prop(a, "rb_offset")
        if a.rb_float == "PLACED":
            c.prop(a, "rb_wave")
        l.prop(a, "rb_anchor")
        c = l.column(align=True)
        c.prop(a, "rb_points"); c.prop(a, "rb_radius"); c.prop(a, "rb_point_y")
        sound_row(l, a, "rb_sound", "Push sound")
        box = l.box()
        box.prop(a, "show_rb_constants", icon="TRIA_DOWN" if a.show_rb_constants else "TRIA_RIGHT", emboss=False)
        if a.show_rb_constants:
            for grp in (("rb_drag", "rb_buoyancy", "rb_max_depth"), ("rb_gravity_factor", "rb_gravity"),
                        ("rb_weight", "rb_bonk", "rb_dive"), ("rb_force_dist", "rb_force_clamp", "rb_force_timeout",
                                                             "rb_explosion"),
                        ("rb_lin_damp", "rb_ang_damp"), ("rb_mass", "rb_inertia", "rb_cm"), ("rb_idle_dist",)):
                c = box.column(align=True)
                for p_ in grp:
                    c.prop(a, p_)
            g = box.column(); g.enabled = False; g.scale_y = 0.7
            g.label(text="The game's rigid-body-platform-constants (pontoons: drag 4, buoyancy 3,", icon="INFO")
            g.label(text="max depth 3 m, gravity 80 m, Jak's weight 35 m, damping 0.98)", icon="BLANK1")
        g = l.column(); g.enabled = False; g.scale_y = 0.7
        g.label(text="Jak riding / hanging / flopping on it pushes it down and tilts it", icon="INFO")
        g.label(text="Collision: stand on it, or Touched / Attacked reactions (hurts, breaks)", icon="BLANK1")
        if a.rb_float == "OCEAN":
            g.label(text="Placed: link a Water Anim (water-actor) or it floats at the ocean height", icon="BLANK1")
        else:
            g.label(text="It floats where it is placed (water surface or mid-air)", icon="BLANK1")
        g.label(text="It doesn't rest on the ground (the game's rigid bodies don't collide)", icon="BLANK1")
        _code_box(l, a)


def _boxes_mesh(name, boxes, color):
    """One mesh of boxes [(x0, x1, y0, y1, z0, z1, weights(v) -> [(bone, w)])] with a colour attribute and
    the bones' vertex groups."""
    me = bpy.data.meshes.new(name)
    verts, faces, wts = [], [], []
    for x0, x1, y0, y1, z0, z1, weigh in boxes:
        b = len(verts)
        for z in (z0, z1):
            for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
                verts.append((x, y, z))
                wts.append(weigh((x, y, z)))
        faces += [(b, b + 3, b + 2, b + 1), (b + 4, b + 5, b + 6, b + 7), (b, b + 1, b + 5, b + 4),
                  (b + 1, b + 2, b + 6, b + 5), (b + 2, b + 3, b + 7, b + 6), (b + 3, b, b + 4, b + 7)]
    me.from_pydata(verts, [], faces)
    me.update()
    if color is not None:
        ca = me.color_attributes.new("Col", "BYTE_COLOR", "CORNER")
        for i in range(len(ca.data)):
            ca.data[i].color = color
    ob = bpy.data.objects.new(name, me)
    for i, ws in enumerate(wts):
        for bone, w in ws:
            g = ob.vertex_groups.get(bone) or ob.vertex_groups.new(name=bone)
            g.add([i], w, "ADD")
    return ob


class OG_OT_CaBridgeRig(bpy.types.Operator):
    """Make the bridge's skeleton (root, start anchor, a bone per plank, end anchor; the game moves them by this
    order), placeholder planks / ropes / posts on it and the plank collision mesh. An existing armature and
    meshes are kept (unlinked from the actor)"""
    bl_idname = "og.ca_bridge_rig"
    bl_label = "Make Bridge Rig"
    bl_options = {"REGISTER", "UNDO"}

    def invoke(self, ctx, event):
        a = active(ctx.scene)
        if a is not None and (a.armature is not None or model_objects(a)):
            return ctx.window_manager.invoke_confirm(self, event, title="Make Bridge Rig",
                                                     message="Make a new rig? Its current armature / meshes "
                                                             "stay in the file but leave the actor's collections")
        return self.execute(ctx)

    def execute(self, ctx):
        a = active(ctx.scene)
        if a is None or a.template != "bridge":
            return {"CANCELLED"}
        a = cur(a)                              # (variants: the active one's rig)
        if ctx.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        n = clean(a.name) or "bridge"
        model, coll = sub(a, "Model", True), sub(a, "Collision", True)
        for c in (model, coll):                       # the old rig leaves the actor (kept in the file)
            for o in list(c.objects):
                c.objects.unlink(o)
                if not o.users_collection:
                    ctx.scene.collection.objects.link(o)
        N, L, w = a.br_planks, a.br_plank_len, a.br_width
        half = N * L / 2
        ys = [half - i * L for i in range(N + 1)]      # spring points (Blender y; the bridge runs along -Y)
        arm_d = bpy.data.armatures.new(f"{n}-rig")
        arm = bpy.data.objects.new(f"{n}-rig", arm_d)
        arm.location = ctx.scene.cursor.location          # (at the 3D cursor: its export origin)
        model.objects.link(arm)
        vl = ctx.view_layer
        prev = vl.objects.active
        vl.objects.active = arm
        bpy.ops.object.mode_set(mode="EDIT")
        root = arm_d.edit_bones.new("root"); root.head = (0, 0, 0); root.tail = (0, 0, 0.3)
        # bones pointing up, no roll: identity joints once exported (the bridge sets their rotation itself)
        for nm, y in [(BRIDGE_START, half + L)] + [(plank_bone(i + 1), ys[i]) for i in range(N)] + [(BRIDGE_END, ys[N])]:
            b = arm_d.edit_bones.new(nm); b.head = (0, y, 0); b.tail = (0, y, 0.3); b.parent = root
        bpy.ops.object.mode_set(mode="OBJECT")
        vl.objects.active = prev
        bones = [plank_bone(i + 1) for i in range(N)] + [BRIDGE_END]
        boxes = []
        holes = bridge_holes(a)
        for i in range(N):
            y0, y1 = ys[i], ys[i + 1] + 0.05 * L
            if i + 1 not in holes:                    # (a hole: its bone stays, no plank)
                boxes.append((-w / 2, w / 2, y1, y0, -0.12, 0.0, lambda v, b=bones[i]: [(b, 1.0)]))
            for x in (-w / 2, w / 2):                 # ropes: bend between this plank and the next
                def rope(v, i=i):
                    t = max(0.0, min(1.0, (ys[i] - v[1]) / L))
                    return [(bones[i], 1.0 - t), (bones[i + 1], t)] if 0 < t < 1 else [(bones[i] if t == 0 else bones[i + 1], 1.0)]
                boxes.append((x - 0.04, x + 0.04, ys[i + 1], ys[i], 0.95, 1.03, rope))
        for x in (-w / 2, w / 2):                     # posts at both ends
            boxes.append((x - 0.1, x + 0.1, ys[0] - 0.1, ys[0] + 0.1, -0.5, 1.2, lambda v: [(BRIDGE_START, 1.0)]))
            boxes.append((x - 0.1, x + 0.1, ys[N] - 0.1, ys[N] + 0.1, -0.5, 1.2, lambda v: [(BRIDGE_END, 1.0)]))
        mo = _boxes_mesh(f"{n}-planks", boxes, (0.45, 0.28, 0.12, 1.0))
        model.objects.link(mo)
        mo.parent = arm
        mo.modifiers.new("Armature", "ARMATURE").object = arm
        # the plank collision (on plank_01; each plank uses it)
        co = _boxes_mesh(f"{n}-plank-collision", [(-w / 2, w / 2, ys[1], ys[0], -0.3, 0.0, lambda v: [])], None)
        co.location = arm.location
        coll.objects.link(co)
        co.display_type = "WIRE"
        a.armature = arm
        a.origin = "ARMATURE"
        a.coll_meshes = True
        vl.update()
        co.og_ca_bone = plank_bone(1)
        self.report({"INFO"}, f"Bridge rig: {N} planks of {L:g} m ({N * L:g} m)"
                              + (f", {len(holes)} hole(s)" if holes else ""))
        return {"FINISHED"}


class OG_OT_CaBridgeHole(bpy.types.Operator):
    """Plank in (pressed) or a hole (no plank there, no collision): Make Bridge Rig uses it"""
    bl_idname = "og.ca_bridge_hole"
    bl_label = "Bridge Plank / Hole"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}
    plank: IntProperty()

    def execute(self, ctx):
        a = active(ctx.scene)
        if a is None or a.template != "bridge":
            return {"CANCELLED"}
        h = bridge_holes(a)
        h.symmetric_difference_update({self.plank})
        if len(h) >= a.br_planks:
            self.report({"WARNING"}, "A bridge needs at least one plank")
            return {"CANCELLED"}
        a.br_holes = ",".join(str(x) for x in sorted(h))
        return {"FINISHED"}


class OG_PT_CaBridge(_Tab, bpy.types.Panel):
    bl_label = "Rope Bridge"
    bl_idname = "OG_PT_ca_bridge"
    bl_order = 3

    @classmethod
    def poll(cls, ctx):
        a = active(ctx.scene)
        return a is not None and a.template == "bridge"

    def draw(self, ctx):
        a = active(ctx.scene)
        l = self.layout
        c = l.column(align=True)
        c.prop(a, "br_planks"); c.prop(a, "br_plank_len"); c.prop(a, "br_width")
        box = l.box()
        box.prop(a, "br_show_holes", icon="TRIA_DOWN" if a.br_show_holes else "TRIA_RIGHT", emboss=False)
        if a.br_show_holes:
            holes = bridge_holes(a)
            g = box.grid_flow(row_major=True, columns=8, even_columns=True, align=True)
            for i in range(1, a.br_planks + 1):
                g.operator("og.ca_bridge_hole", text=str(i), depress=i not in holes).plank = i
            r = box.row(); r.enabled = False; r.scale_y = 0.7
            r.label(text=f"Unpressed: a hole ({len(holes)}); Make Bridge Rig uses them", icon="INFO")
        g = l.row(); g.enabled = False; g.scale_y = 0.7
        g.label(text=f"Length: {a.br_planks * a.br_plank_len:g} m (placed: its middle; it runs along its -Y)",
                icon="INFO")
        l.operator("og.ca_bridge_rig", icon="ARMATURE_DATA")
        l.prop(a, "br_sag")
        box = l.box()
        box.prop(a, "show_br_tuning", icon="TRIA_DOWN" if a.show_br_tuning else "TRIA_RIGHT", emboss=False)
        if a.show_br_tuning:
            for grp in (("br_gravity", "br_spring", "br_mass", "br_friction"), ("br_influence", "br_rider_gravity"),
                        ("br_bonk_dist", "br_bonk_force", "br_bonk_min", "br_bonk_max")):
                c = box.column(align=True)
                for p_ in grp:
                    c.prop(a, p_)
        g = l.column(); g.enabled = False; g.scale_y = 0.7
        g.label(text="Model each plank on its bridge_pNN bone; ropes weighted between planks bend", icon="INFO")
        g.label(text="The game sets the plank bones (animations don't move them)", icon="BLANK1")
        g.label(text="Planks / length changed: Make Bridge Rig again (the game uses the bones by order)", icon="BLANK1")
        _code_box(l, a)


class OG_PT_CaWater(_Tab, bpy.types.Panel):
    bl_label = "Water"
    bl_idname = "OG_PT_ca_water"
    bl_order = 3

    @classmethod
    def poll(cls, ctx):
        a = active(ctx.scene)
        return a is not None and a.template == "water"

    def draw(self, ctx):
        a = active(ctx.scene)
        CW.draw(self.layout, a)
        _code_box(self.layout, a)


class OG_PT_CaCamera(_Tab, bpy.types.Panel):
    bl_label = "Camera Animation"
    bl_idname = "OG_PT_ca_camera"
    bl_order = 3

    @classmethod
    def poll(cls, ctx):
        a = active(ctx.scene)
        return a is not None and a.template == "camera"

    def draw(self, ctx):
        a = active(ctx.scene)
        l = self.layout
        pb = camera_bone(a)
        l.operator("og.ca_camera_rig", icon="OUTLINER_OB_CAMERA",
                   text="Make Camera Rig" if pb is None else "Repair Camera Rig")
        if pb is not None:
            r = l.row(align=True)
            r.operator("og.ca_camera_view", icon="HIDE_OFF")
            r.operator("og.ca_camera_fov", icon="KEYFRAME")
            g = l.row(); g.enabled = False; g.scale_y = 0.7
            g.label(text=f"FOV here: {scale_to_fov(pb.scale.x):.1f} degrees (bone X scale {pb.scale.x:.3f})", icon="INFO")
        g = l.column(); g.enabled = False; g.scale_y = 0.7
        g.label(text="Animate the 'camera' bone: each NLA track is a shot", icon="INFO")
        g.label(text="The view looks down the bone's -Z (the rig camera shows it)", icon="BLANK1")
        g.label(text="Plays from the Camera animation actor's position: the armature's origin", icon="BLANK1")
        g.label(text=f"Pick '{clean(a.name)}' in a Camera animation's Camera list", icon="BLANK1")


class OG_PT_CaAnims(_Tab, bpy.types.Panel):
    bl_label = "Animations"
    bl_idname = "OG_PT_ca_anims"
    bl_order = 5

    @classmethod
    def poll(cls, ctx):
        a = active(ctx.scene)
        return a is not None and a.armature is not None

    def draw(self, ctx):
        a = active(ctx.scene)
        l = self.layout
        if uses_variants(a) and len(a.variants):
            g = l.column(); g.enabled = False; g.scale_y = 0.7
            g.label(text=f"The first variant's ('{a.variants[0].name}') armature: the other variants export", icon="INFO")
            g.label(text="their tracks of these names in this order (then their others)", icon="BLANK1")
        if _anims_stale(a):
            r = l.row(); r.alert = True
            r.operator("og.ca_sync_anims", text="NLA tracks changed: Refresh", icon="FILE_REFRESH")
        r = l.row()
        r.template_list("OG_UL_CaAnims", "", a, "anims", a, "anim_index", rows=4)
        c = r.column(align=True)
        c.operator("og.ca_track_add", text="", icon="ADD")
        c.operator("og.ca_track_remove", text="", icon="REMOVE")
        c.separator()
        c.operator("og.ca_move_anim", text="", icon="TRIA_UP").up = True
        c.operator("og.ca_move_anim", text="", icon="TRIA_DOWN").up = False
        c.separator()
        c.operator("og.ca_track_duplicate", text="", icon="DUPLICATE")
        c.operator("og.ca_sync_anims", text="", icon="FILE_REFRESH")
        ad = a.armature.animation_data
        if ad is not None and ad.use_tweak_mode:
            r = l.row(); r.alert = True
            r.operator("og.ca_track_edit", text="Stop Editing", icon="CHECKMARK")
        g = l.column(); g.enabled = False; g.scale_y = 0.7
        g.label(text="Each NLA track is an animation (60 frames a second in game)", icon="INFO")
        g.label(text="The first exported one is the idle (played when placed)", icon="BLANK1")
        g.label(text="+ makes a track from an action; the list order is the export order", icon="BLANK1")
        g.label(text="Number: blend time (s) into it when the actor switches to it", icon="BLANK1")
        if a.template == "nav_enemy":
            g.label(text="(nav enemies blend the way the game's enemies do)", icon="BLANK1")


def _anims_stale(a):
    """The list doesn't match the armature's tracks (cheap: names only)."""
    return sorted(x.track for x in a.anims) != sorted(t.name for t in tracks(a))


class OG_PT_CaBuild(_Tab, bpy.types.Panel):
    bl_label = "Custom actor settings"
    bl_idname = "OG_PT_ca_build"
    bl_order = 9
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, ctx):
        sc = ctx.scene
        l = self.layout
        l.prop(sc.og_ca_settings, "auto_switch")
        l.prop(sc.og_ca_settings, "bone_fix")
        l.prop(sc.og_ca_settings, "apply_modifiers")
        from .versions import game_label
        g = l.column(); g.enabled = False; g.scale_y = 0.7
        g.label(text=f"OpenGOAL: {game_label()}", icon="INFO")
        g.label(text="Bone index fix: " + ("on" if bone_fix_on(sc) else "off"), icon="BLANK1")


class OG_OT_CaSelectModels(bpy.types.Operator):
    """Select the model meshes to bake: the selected custom actor's, or every custom actor's"""
    bl_idname = "og.ca_select_models"
    bl_label = "Select Models"
    bl_options = {"REGISTER", "UNDO"}
    og_ui_only = True               # (a selection change)

    all_actors: BoolProperty(name="All actors", default=False)

    @classmethod
    def poll(cls, ctx):
        return ctx.mode == "OBJECT" and len(ctx.scene.og_custom_actors) > 0

    def execute(self, ctx):
        a = None if self.all_actors else active(ctx.scene)
        if not self.all_actors and a is None:
            return {"CANCELLED"}
        vl = ctx.view_layer
        for o in ctx.selected_objects:
            o.select_set(False)
        picked = [o for o in actor_model_meshes(ctx.scene, a)
                  if o.name in vl.objects and o.visible_get() and not o.hide_select]
        for o in picked:
            o.select_set(True)
        if picked:
            vl.objects.active = picked[0]
        self.report({"INFO"} if picked else {"WARNING"},
                    f"Selected {len(picked)} model mesh(es)" if picked else "No visible model meshes")
        return {"FINISHED"}


class OG_PT_CaBake(_Tab, bpy.types.Panel):
    bl_label = "Light Baking"
    bl_idname = "OG_PT_ca_bake"
    bl_order = 8
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, ctx):
        sc = ctx.scene
        l = self.layout
        rc = root_collection(sc)
        if rc is None or not len(sc.og_custom_actors):
            l.label(text="Add a custom actor first", icon="INFO")
            return
        s = rc.og_bake
        l.prop(s, "use_scene_light")
        g = l.column(); g.enabled = False; g.scale_y = 0.7
        if s.use_scene_light:
            g.label(text="Bakes the scene's lights and world, like the level's bake", icon="INFO")
        else:
            g.label(text="Off: only ambient occlusion (the mood lights the actor in game;", icon="INFO")
            g.label(text="the bake adds the shading of its corners and creases)", icon="BLANK1")
        r = l.row(align=True)
        r.operator("og.ca_select_models", text="Select Actor's Models", icon="RESTRICT_SELECT_OFF").all_actors = False
        r.operator("og.ca_select_models", text="All Actors' Models", icon="SELECT_EXTEND").all_actors = True
        mine = set(actor_model_meshes(sc))
        n = sum(1 for o in ctx.selected_objects if o in mine)
        r = l.row()
        r.scale_y = 1.4
        r.enabled = n > 0
        r.operator("og.bake_lighting", text=f"Bake {n} Model Mesh(es)" if n else "Select model meshes to bake",
                   icon="LIGHT_SUN").actors = True
        from . import bake as _bake
        _bake.draw_options(l, rc, sc, actors=True)
        g = l.column(); g.enabled = False; g.scale_y = 0.7
        g.label(text="The bake becomes the model's colour (exported with it)", icon="INFO")


CLASSES = (*CW.CLASSES, OGCustomActorAnim, OGCustomActorVariant, OGCustomActor, OGCustomActorSettings, OG_OT_CaVariantAdd,
           OG_OT_CaVariantRemove, OG_OT_CaVariantActive, OG_OT_CaAdd, OG_OT_CaRemove, OG_OT_CaDelete, OG_OT_CaDuplicate,
           OG_OT_CaSelectActor, OG_OT_CaSyncAnims,
           OG_OT_CaMoveAnim, OG_OT_CaPickSound, OG_OT_CaPickPart, OG_OT_CaCopyEnemySounds, OG_OT_CaTrackAdd, OG_OT_CaTrackRemove, OG_OT_CaTrackDuplicate, OG_OT_CaTrackEdit,
           OG_OT_CaTrackPlay, OG_OT_CaTrackStart, OG_OT_CaCodeEdit, OG_OT_CaCodeOpen, OG_OT_CaCodeReset, OG_OT_CaSphereAdd, OG_OT_CaSphereRemove, OG_OT_CaSelect, OG_OT_CaSelectBone, OG_OT_CaExport,
           OG_OT_CaPlace, OG_OT_CaBridgeRig, OG_OT_CaBridgeHole, OG_OT_CaCameraRig, OG_OT_CaCameraView, OG_OT_CaCameraFov, OG_UL_CustomActors, OG_UL_CaAnims,
           OG_OT_CaSelectModels, *CW.OPERATORS,
           # the tab's panels, in their bl_order: list 1, Settings 2, the template's panel 3 (template order), Collision
           # 4, Animations 5, Idle & Death 6, Exploder Joints 7, Light Baking 8, Custom actor settings 9
           OG_PT_CaList, OG_PT_CaSettings, OG_PT_CaBasic, OG_PT_CaPlatform, OG_PT_CaNavEnemy, OG_PT_CaButton, OG_PT_CaCrate,
           OG_PT_CaDoor, OG_PT_CaCollectable, OG_PT_CaRigid, OG_PT_CaBridge, OG_PT_CaWater, OG_PT_CaCamera, OG_PT_CaCollision,
           OG_PT_CaAnims, OG_PT_CaLife, OG_PT_CaExploder, OG_PT_CaBake, OG_PT_CaBuild)


def register_props():
    bpy.types.Object.og_ca_bone = StringProperty(
        name="Bone", get=_get_bone, set=_set_bone,
        description="Custom actor collision mesh / sphere: the bone it moves with (empty: the whole actor)")
    bpy.types.Object.og_ca_solid = EnumProperty(name="Acts as", items=SOLIDS, default="SOLID")
    bpy.types.Object.og_ca_touch = EnumProperty(name="When touched", items=TOUCHES, default="NONE")
    bpy.types.Object.og_ca_attack = EnumProperty(name="When attacked", items=ATTACKS, default="NONE")
    bpy.types.Scene.og_custom_actors = CollectionProperty(type=OGCustomActor)
    bpy.types.Scene.og_custom_actor_index = IntProperty()
    bpy.types.Scene.og_ca_settings = PointerProperty(type=OGCustomActorSettings)
    if _on_depsgraph_first in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph_first)
    bpy.app.handlers.depsgraph_update_post.insert(0, _on_depsgraph_first)    # (before the add-on's other handlers)
    if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)
    for h in _REFRESH:
        if _on_load_or_undo not in h:
            h.append(_on_load_or_undo)
    if _on_save not in bpy.app.handlers.save_pre:
        bpy.app.handlers.save_pre.append(_on_save)


@bpy.app.handlers.persistent
def _on_load_or_undo(*_args):
    """Template-dependent database lookups and the spawn list follow the file / undo state."""
    from . import db
    db.invalidate()
    from . import pov
    pov._POV_ETYPES.clear()               # (camera choices per etype: a custom type's template may differ)
    from . import cell
    cell._CELL_ETYPES.clear()             # (cell animation choices, the same)
    _SEL[0] = None
    _MEMBERS.clear()                      # (object pointers of another file / undo step)
    bump()


_REFRESH =(bpy.app.handlers.load_post, bpy.app.handlers.undo_post, bpy.app.handlers.redo_post)


def unregister_props():
    if _on_depsgraph_first in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph_first)
    if _on_depsgraph in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph)
    for h in _REFRESH:
        if _on_load_or_undo in h:
            h.remove(_on_load_or_undo)
    if _on_save in bpy.app.handlers.save_pre:
        bpy.app.handlers.save_pre.remove(_on_save)
    for p in ("og_ca_bone", "og_ca_solid", "og_ca_touch", "og_ca_attack"):
        if hasattr(bpy.types.Object, p):
            delattr(bpy.types.Object, p)
    for p in ("og_custom_actors", "og_custom_actor_index", "og_ca_settings"):
        if hasattr(bpy.types.Scene, p):
            delattr(bpy.types.Scene, p)
