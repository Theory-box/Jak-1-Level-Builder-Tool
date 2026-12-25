"""OpenGOAL Actors tab: the Water template (a custom actor whose code is a child of the game's water-vol).

Its model is a plane (Generate Water Plane: a grid of Mesh resolution cells) skinned to a regular grid of bones (Wave
resolution, at most MAX_BONES with the root) with barycentric weights (each vertex: the 3 bones of the bone triangle it
is in, so the surface interpolates smoothly between them). The generated code (export/water_gc.py) moves each bone up /
down every frame by the wave formula (the game's ripple waves: up to 4 waves, scale / xdiv / zdiv / speed, a global
scale, fading with the camera's distance), floaters linked to it (water-actor) and Jak swimming in it follow the same
formula. Custom models can't use the game's ripple effect itself (build-actor writes no ripple data), hence the bones.

Liquids: water / mud / tar / lava / dark eco: the Water Volume liquids' flags and attack event, a default material each
(the game's texture when extracted, else the add-on's file, else generated; water and dark eco reflect: build-actor's
env map from a metallic texture + a Specular Tint texture; change the material freely), the vanilla wave settings.
Electric water: Lost Precursor City's (sunken-water.gc): deadly while on (always, on / off times, or a placed one
following a palette slot of the level's mood), its colour / sparks / sounds while on, optionally driving a light slot
(its palette fade control, for a mood Triggered slot effect) (export/water_gc.py).
See-through liquids (water, electric water) are built into the level's water bucket (build-actor :texture-bucket 2)
with an alpha blended default material; lava / mud / tar / dark eco: the normal bucket, opaque.
"""
from __future__ import annotations

import math

import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty, FloatVectorProperty,
                       IntProperty, PointerProperty, StringProperty)

MAX_WAVES = 4
ROOT_BONE = "root"
BONE_PREFIX = "wave_"
TILE_M = 4.0                          # the default textures repeat every 4 m
WATER_KEY = "og_ca_water"             # the generated mesh / rig objects' tag
SIG_KEY = "og_ca_water_sig"           # the mesh as generated (to tell it was edited)
MAT_KEY = "og_water_default"          # the default materials' tag (their liquid)

LIQUIDS = [("WATER", "Water", "Wade / swim, splashes; drowning below the surface (the game's water)"),
           ("MUD", "Mud", "Wade only, slows Jak (misty's mud): put ground within the wade depth under it"),
           ("TAR", "Tar", "Wade only, hurts Jak when he touches it (like Boggy Swamp's tar)"),
           ("LAVA", "Lava", "Instant death on touching it"),
           ("DARK_ECO", "Dark eco", "Instant death on touching it; its waves pulse (the game's dark eco pools)"),
           ("ELECTRIC", "Electric water", "Water that shocks Jak while it is on (Lost Precursor City's electric "
                                          "water): always on, on / off times, or (placed) following a mood effect; "
                                          "it changes colour, sparks and buzzes while on")]
# Electric water: how it turns on (template; a placed one can follow a mood effect instead: Water Settings)
EL_MODES = [("ALWAYS", "Always on", "Always shocking"),
            ("TIMED", "On / off times", "On for On time, off for Off time, again and again (like the game's: the "
                                        "'sync lump's period and phase, 'percent: the on part)")]
# Sunken's electric water (sunken-water.gc): sparks (part 1736 at the ripple vertices; its group 446), sounds
# (water-loop while on, water-on / water-off, get-shocked when it hits), the colour (color-emissive 0.33 0.6 0 added
# while on, seek 8 a second), 5 s period half on (load-params! 1500 ticks, 'percent default 0.5)
EL_PART = "group-sunken-water-deadly-water"
EL_THRESHOLD = 0.5      # a placed one following a mood effect: on while the slot is stronger (unless its own)
# its sounds (sunken-water.gc): Turn on / While on (a loop) / Turn off ("": none); get-shocked always when it hits
EL_SOUND_DEFAULTS = {"el_snd_on": "water-on", "el_snd_loop": "water-loop", "el_snd_off": "water-off"}
EL_SHOCK_SOUND = "get-shocked"
# the see-through liquids: drawn in the level's water bucket (build-actor :texture-bucket 2: after actors / Jak, no
# depth writes) with an alpha blended material; the others are opaque, in the normal bucket
TRANSPARENT_LIQUIDS = ("WATER", "ELECTRIC")
WAVE_DIRS = [("RANDOM", "Random", "The game's way: each wave its own direction (its X / Z div), no main direction"),
             ("ANGLE", "Angle", "The waves travel in one direction (Direction, each wave turned a little by Spread) "
                                "at one speed (m/s)"),
             ("CENTER_IN", "Center in", "Rings travelling toward a center (an empty) at one speed (Irregularity: "
                                        "each wave's center, length and speed a little off)"),
             ("CENTER_OUT", "Center out", "Rings travelling away from a center (an empty) at one speed "
                                          "(Irregularity: each wave's center, length and speed a little off)")]
# Angle: each wave's turn from the main direction, x Spread (Spread 20 deg: -15, +10, -5, +20 deg)
SPREAD_OFFS = (-0.75, 0.5, -0.25, 1.0)
# Center in / out, per wave slot at Irregularity 1 (x it): its ring center moved (direction (rad), x its wavelength),
# its wavelength and speed changed (fractions). Fixed: the same rings every export.
RING_JIT = ((0.6, 0.20, 0.12, -0.10), (2.7, 0.16, -0.10, 0.12), (4.3, 0.24, 0.06, 0.08), (5.6, 0.12, -0.14, -0.06))
MESH_MODES = [("REPLACE", "Replace it", "A new grid of the Size / Mesh resolution (your edits are lost)"),
              ("KEEP", "Keep my mesh", "Only the rig and the weights again: the bones on a grid over your mesh's bounds")]

# Water-height flags (water-h.gc water-flag bit names wtNN, as the Water Volume panel writes them) and attack event
# (wt19 deadly: water-vol update! sends Jak 'attack with the attack event while his feet are under the surface).
# Tar: the game's own tar hurt (water.gc water-control-method-10: 'attack mode 'tar) only fires below world Y -0.1 m
# (Boggy Swamp's tar water-vols: water-height 0.1 m, flags can-wade + tar), so here deadly + 'tar: hurts at any height
LIQUID_FLAGS = {"WATER": ("wt02", "wt03"), "MUD": ("wt02", "wt18"), "TAR": ("wt02", "wt17", "wt19"),
                "LAVA": ("wt03", "wt19"), "DARK_ECO": ("wt03", "wt19"),
                "ELECTRIC": ("wt02", "wt03")}     # (deadly: set / cleared by its code while on / off)
# (electric: no attack-event: the game's default 'drown, as sunken's water: hurts, kills at the last hit point)
LIQUID_ATTACK = {"LAVA": "lava", "DARK_ECO": "dark-eco-pool", "TAR": "tar"}
# the flag the game's own liquid actors set in their code (part-water cleared: no water splashes)
LIQUID_CODE_FLAG = {"MUD": "mud", "LAVA": "lava", "DARK_ECO": "dark-eco"}

# Vanilla ripple settings per liquid: waves (scale, xdiv, zdiv, speed), global scale (m), wave grid (m: the ripple
# grid of the game's water meshes), fade start / end (m), wade / swim / volume depth (m), pulse.
#   water: training-obs.gc ripple-for-training-water (3072; the water meshes' grid: 2 m)
#   mud: mud.gc ripple-for-mud (3072)
#   tar: no rippling tar in the game: mud's waves, slower and lower
#   lava: ogre-obs.gc ripple-for-ogre-lava (2048, the ogre lava's 4 m grid)
#   dark eco: dark-eco-pool.gc ripple-for-misty-dark-eco-pool (1.5 m x (1 + cos^2): the pulse)
#   electric: sunken-water.gc ripple-for-sunken-water (training's waves, 3072)
# Fade: 100-150 m for all (the game's water / dark eco / sunken fade at 40-60 m, its mud / lava don't fade: here
# the waves stay visible further; one water's 99 tilted bones: about 7 us a frame)
# Volume depth: 10 m for all (shallower volumes let a falling Jak drop through their bottom)
VOL_DEPTH = 10.0
FADE = (100.0, 150.0)
PRESETS = {
    "WATER": dict(waves=((40, 1, 0, 1.5), (40, -1, 1, 1.5), (20, 5, 3, 0.75)), scale=0.75, cell=2.0,
                  fade=FADE, wade=0.5, swim=1.5, depth=VOL_DEPTH, pulse=False),
    "MUD": dict(waves=((40, 1, 0, 1.5), (40, -1, 1, 1.5), (20, 5, 3, 0.75)), scale=0.75, cell=2.0,
                fade=FADE, wade=0.5, swim=0.0, depth=VOL_DEPTH, pulse=False),
    "TAR": dict(waves=((40, 1, 0, 0.5), (40, -1, 1, 0.5), (20, 5, 3, 0.25)), scale=0.25, cell=2.0,
                fade=FADE, wade=0.5, swim=0.0, depth=VOL_DEPTH, pulse=False),
    "LAVA": dict(waves=((40, 2, 0, 3.0), (40, -2, 2, 1.8)), scale=0.5, cell=4.0,
                 fade=FADE, wade=0.0, swim=1.5, depth=VOL_DEPTH, pulse=False),
    "DARK_ECO": dict(waves=((40, 2, 0, 0.5), (15, -2, 2, 2.0), (3, 5, 3, 2.0)), scale=1.5, cell=2.0,
                     fade=FADE, wade=0.0, swim=1.5, depth=VOL_DEPTH, pulse=True),
    "ELECTRIC": dict(waves=((40, 1, 0, 1.5), (40, -1, 1, 1.5), (20, 5, 3, 0.75)), scale=0.75, cell=2.0,
                     fade=FADE, wade=0.5, swim=1.5, depth=VOL_DEPTH, pulse=False),
}
# default materials: (base colour, highlight colour, alpha: < 1 = alpha blended; only water: the game's only
# see-through liquid)
LOOKS = {"WATER": ((0.07, 0.36, 0.46), (0.40, 0.76, 0.84), 0.6),
         "MUD": ((0.22, 0.14, 0.07), (0.36, 0.25, 0.13), 1.0),
         "TAR": ((0.02, 0.02, 0.025), (0.12, 0.12, 0.14), 1.0),
         "LAVA": ((0.75, 0.12, 0.01), (1.0, 0.7, 0.1), 1.0),
         "DARK_ECO": ((0.12, 0.02, 0.25), (0.45, 0.2, 0.85), 1.0),
         "ELECTRIC": ((0.05, 0.24, 0.26), (0.30, 0.62, 0.60), 0.6)}   # (sunken's darker green-blue water)
# Reflection (the reflecting liquids, per actor): the metallic texture's blue. In game (build-actor) that blue / 4
# replaces the colour texture's alpha: the surface's alpha ~ blue / 2, and the env map is added x that alpha
# (emerc: blend DST_ALPHA, ONE); alpha blended water is also that see-through (alpha = how opaque), opaque dark eco
# only reflects that much.
REFLECTION = {"WATER": 0.55, "DARK_ECO": 0.6, "ELECTRIC": 0.55}


def label(liquid):
    return next((x[1] for x in LIQUIDS if x[0] == liquid), liquid)


def transparent(liquid):
    """A see-through liquid (water, electric water): the water bucket + an alpha blended default material."""
    return liquid in TRANSPARENT_LIQUIDS


def _from_node(s):
    """The node feeding input socket s (through reroutes), or None."""
    seen = 0
    while s is not None and s.is_linked and seen < 32:
        lk = s.links[0] if len(s.links) else None
        n = lk.from_node if lk is not None else None
        if n is None:
            return None
        if n.type != "REROUTE":
            return n
        s = n.inputs[0] if len(n.inputs) else None
        seen += 1
    return None


def _alpha_clip(s):
    """The glTF exporter's detect_alpha_clip: an Alpha fed by a Math Round / Greater Than / Less Than, or by
    1 - (x < cutoff) (Subtract fed by a Less Than): exported MASK (alpha clipped), not BLEND."""
    n = _from_node(s)
    if n is None or n.type != "MATH":
        return False
    if n.operation in ("ROUND", "GREATER_THAN", "LESS_THAN"):
        return True
    if n.operation == "SUBTRACT":
        m = _from_node(n.inputs[1])
        return m is not None and m.type == "MATH" and m.operation == "LESS_THAN"
    return False


def material_blended(m):
    """Is the material exported alpha blended (glTF BLEND: build-actor blends it)? The glTF exporter (Blender 4.2+)
    decides by the shader: a Principled BSDF's Alpha linked (not an alpha clip setup: MASK) or below 1 (0 unlinked:
    not blended)."""
    if m is None:
        return False
    # (Blender 5: use_nodes deprecated, always on)
    nt = m.node_tree if m.node_tree is not None and getattr(m, "use_nodes", True) else None
    if nt is None:
        return m.diffuse_color[3] < 1.0
    for n in nt.nodes:
        if n.type == "BSDF_PRINCIPLED":
            s = n.inputs.get("Alpha")
            if s is None:
                continue
            if s.is_linked:
                if not _alpha_clip(s):
                    return True
            elif 0.0 < s.default_value < 1.0:
                return True
    return False


# ── properties ─────────────────────────────────────────────────────────────

class OGCaWave(bpy.types.PropertyGroup):
    """One of the game's ripple waves (merc-h.gc ripple-wave)."""
    scale: FloatProperty(name="Height", default=40.0, min=0.0, max=127.0,
                         description="The wave's height (the game's ripple scale, 0-127: the waves' sum is limited to "
                                     "127, softly above 100, then x Global scale / 128)")
    xdiv: IntProperty(name="X div", default=1, min=-16, max=16,
                      description="Waves across the X axis in 16 cells of the Wave grid (with Z div: the direction "
                                  "and length; Angle / Center: only the length)")
    zdiv: IntProperty(name="Z div", default=0, min=-16, max=16,
                      description="Waves across the Z axis (Blender -Y) in 16 cells of the Wave grid")
    speed: FloatProperty(name="Speed", default=1.5, min=-20.0, max=20.0,
                         description="Wave grid cells a second (Random only: Angle / Center use their speed)")


def _owner(w):
    """The custom actor holding these water settings (its RNA path: og_custom_actors[i].water)."""
    import re
    try:
        m = re.match(r"og_custom_actors\[(\d+)\]", w.path_from_id())
        return w.id_data.og_custom_actors[int(m.group(1))] if m else None
    except (AttributeError, ValueError, IndexError, TypeError):
        return None


def _liquid_changed(self, ctx):
    apply_preset(self, self.liquid)
    self["reflection"] = REFLECTION.get(self.liquid, REFLECTION["WATER"])
    _material_now(self)
    _bump()


def _material_now(w):
    """The plane's default material for its liquid / Reflection (a material of its own stays), then the default
    materials / textures no longer used purged."""
    a = _owner(w)
    if a is not None:
        me = water_mesh(a)
        if me is not None:
            set_default_material(me, w.liquid, replace_user=False, refl=w.reflection)
    purge_unused()


_MAT_DUE: set = set()       # (scene name, actor name) of the waters whose Reflection changed (applied by the timer)
MAT_DELAY = 0.25            # s: dragging the Reflection slider makes one material at the end, not one per step
DEBOUNCE_BACKGROUND = [False]   # (background: no event loop runs the timer, so applied at once; tests set it)


def _materials_flush():
    """Timer: the Reflection changes of the last MAT_DELAY s applied."""
    due = list(_MAT_DUE)
    _MAT_DUE.clear()
    for sn, an in due:
        sc = bpy.data.scenes.get(sn)
        a = next((x for x in getattr(sc, "og_custom_actors", ()) if x.name == an), None) if sc is not None else None
        if a is None or a.template != "water":
            continue
        me = water_mesh(a)
        if me is not None:
            try:
                set_default_material(me, a.water.liquid, replace_user=False, refl=a.water.reflection)
            except Exception:
                pass
    purge_unused()
    _bump()
    return None


def _material_again(w, ctx=None):
    """Reflection changed: the plane's default material again after MAT_DELAY s without another change (each
    Reflection makes its own material / metallic texture: a drag made dozens)."""
    a = _owner(w)
    if a is not None:
        _MAT_DUE.add((w.id_data.name, a.name))
        if bpy.app.background and not DEBOUNCE_BACKGROUND[0]:
            _materials_flush()
            return
        try:
            if bpy.app.timers.is_registered(_materials_flush):
                bpy.app.timers.unregister(_materials_flush)
            bpy.app.timers.register(_materials_flush, first_interval=MAT_DELAY)
        except Exception:
            _materials_flush()
            return
    _bump()


def purge_unused():
    """The water default materials of a Reflection (OG Water - <liquid> N%, tagged MAT_KEY) and their metallic
    textures (og-water-<liquid>-metal-N...) nothing uses any more removed: each Reflection value makes its own, a
    slider drag left dozens behind. (The liquids' plain default materials / shared textures stay: few, and made
    again on every liquid switch otherwise.)"""
    for m in [m for m in bpy.data.materials if m.name.startswith("OG Water") and m.get(MAT_KEY) is not None
              and str(m.get(MAT_KEY + "_name") or m.name).endswith("%") and m.users == 0 and m.library is None]:
        bpy.data.materials.remove(m)
    for im in [im for im in bpy.data.images if im.name.startswith("og-water-") and "-metal-" in im.name
               and im.users == 0 and im.library is None]:
        bpy.data.images.remove(im)


def _bump(self=None, ctx=None):
    try:
        from .custom_actors import bump
        bump()
    except Exception:
        pass


def floor_auto(w):
    """The automatic Floor depth (m): Volume depth - 0.5 (at least 0.5)."""
    return max(0.5, float(w.depth) - 0.5)


def _floor_get(self):
    """Floor depth: the one set by hand (floor_own), else Volume depth - 0.5 (follows it)."""
    return float(self.floor_own) if self.floor_own > 0 else floor_auto(self)


def _floor_set(self, v):
    self.floor_own = max(0.1, float(v))
    _bump()


class OGCaWater(bpy.types.PropertyGroup):
    """The Water template's settings (custom actor .water)."""
    liquid: EnumProperty(name="Liquid", items=LIQUIDS, default="WATER", update=_liquid_changed,
                         description="Its flags / attack (as the Water Volume liquids), default material and waves")
    reflection: FloatProperty(name="Reflection", default=REFLECTION["WATER"], min=0.0, max=1.0, subtype="FACTOR",
                              update=_material_again,
                              description="Water / dark eco / electric water: how much it reflects (the default material's metallic "
                                          "texture blue). In game it is also the surface's alpha (about half of it): "
                                          "water is that opaque (lower: clearer and less shiny); dark eco stays opaque")
    size_x: FloatProperty(name="Size X (m)", default=30.0, min=1.0, max=1000.0)
    size_y: FloatProperty(name="Size Y (m)", default=30.0, min=1.0, max=1000.0)
    mesh_res: FloatProperty(name="Mesh resolution (m)", default=2.0, min=0.1, max=50.0,
                            description="The plane's cell size (the game's water meshes: 2 m mostly). Finer: "
                                        "smoother, not more detailed (the bones move it)")
    wave_res: FloatProperty(name="Wave resolution (m)", default=3.0, min=0.25, max=100.0,
                            description="Spacing of the wave bones (a regular grid over the plane: wave details "
                                        "need about 2 spacings). Made coarser when the grid would pass the bone "
                                        "limit")
    wade: FloatProperty(name="Wade depth (m)", default=0.5, min=0.0,
                        description="Jak wades this deep (0: no wading)")
    swim: FloatProperty(name="Swim depth (m)", default=1.5, min=0.0,
                        description="Jak swims this deep under the surface (0: no swimming)")
    depth: FloatProperty(name="Volume depth (m)", default=VOL_DEPTH, min=0.1,
                         description="The water volume reaches this far below the surface (its top: the surface): "
                                     "Jak is in the water while his feet are inside it. A VOL_ mesh linked to a "
                                     "placed one replaces it")
    dive_floor: BoolProperty(name="Floor for diving", default=True,
                             description="A diving Jak stops on a flat floor Floor depth under the placed water's "
                                         "height (not following the waves). "
                                         "Off: no floor (written 10000 m deep: the game's own 8 m floor doesn't "
                                         "apply either), he dives out through the volume's bottom and falls - put "
                                         "ground or a death plane under it")
    floor_own: FloatProperty(default=-1.0, options={"HIDDEN"})     # (Floor depth set by hand; <= 0: automatic)
    floor_depth: FloatProperty(name="Floor depth (m)", min=0.1, soft_max=100.0, get=_floor_get, set=_floor_set,
                               description="Floor for diving: a diving Jak stops this far under the placed water's "
                                           "height, flat (the waves don't move it). Unset: Volume depth - 0.5 m "
                                           "(follows it). Keep it inside the volume (or the linked VOL_ mesh)")
    waves: CollectionProperty(type=OGCaWave)
    wave_count: IntProperty(name="Waves", default=3, min=0, max=MAX_WAVES, update=_bump)
    global_scale: FloatProperty(name="Global scale (m)", default=0.75, min=0.0, max=20.0,
                                description="The waves' height: their sum (at most 127) x this / 128")
    cell: FloatProperty(name="Wave grid (m)", default=2.0, min=0.05, max=50.0,
                        description="The game's ripple grid: X / Z div and speed count in these cells (the game's "
                                    "water: 2 m, the ogre lava: 4 m)")
    fade_start: FloatProperty(name="Fade start (m)", default=FADE[0], min=0.0,
                              description="The waves fade from this camera distance ...")
    fade_end: FloatProperty(name="Fade end (m)", default=FADE[1], min=0.0,
                            description="... to nothing at this one (and stop being computed)")
    direction: EnumProperty(name="Wave direction", items=WAVE_DIRS, default="RANDOM", update=_bump)
    angle: FloatProperty(name="Direction", default=0.0, subtype="ANGLE",
                         description="Where the waves travel (top view: 0 = +X, 90 = +Y)")
    speed: FloatProperty(name="Speed (m/s)", default=2.0, min=-50.0, max=50.0,
                         description="How fast the waves travel")
    spread: FloatProperty(name="Spread", default=math.radians(20.0), min=0.0, max=math.radians(60.0),
                          subtype="ANGLE", update=_bump,
                          description="Angle: each wave travels a little off the main direction (waves 1-4: "
                                      "-0.75, +0.5, -0.25, +1 x Spread), so they cross instead of all running "
                                      "parallel. 0: all the same direction")
    irregular: FloatProperty(name="Irregularity", default=0.5, min=0.0, max=1.0, subtype="FACTOR", update=_bump,
                             description="Center in / out: each wave's ring center moves off the center (up to a "
                                         "quarter of its length), its length and speed change a little (up to "
                                         "14%), so the rings aren't perfect circles. 0: plain rings round the "
                                         "center")
    center: PointerProperty(type=bpy.types.Object, name="Center",
                            description="Center in / out: the waves' center (an empty; relative to the plane, it "
                                        "moves / turns with each placed one)")
    push: FloatProperty(name="Pushes Jak", default=0.0, min=0.0, max=10.0,
                        description="Pushes Jak along the waves while he is in it: 1 = the waves' speed (Random: "
                                    "their average drift), 0 = no push. It fades with his depth: none until he "
                                    "wades, growing from Wade to Swim depth, full when deeper / swimming")
    pulse: BoolProperty(name="Pulse", default=False,
                        description="The waves' height swells and calms (x 1 to 2, about 22 s) like the game's dark "
                                    "eco pools")
    # electric water (liquid ELECTRIC)
    el_mode: EnumProperty(name="Turns on", items=EL_MODES, default="TIMED", update=_bump,
                          description="Electric water: always on, or on / off times (a placed one can follow a mood "
                                      "effect instead: Water Settings)")
    el_on: FloatProperty(name="On time (s)", default=5.0, min=0.05, max=3600.0,
                         description="How long it stays on (shocking) each time (Lost Precursor City: 2.5 s). A "
                                     "mood function's Timed switch effect with the same times and offset lights "
                                     "the area in step with it")
    el_off: FloatProperty(name="Off time (s)", default=5.0, min=0.0, max=3600.0,
                          description="How long it stays off between (0: always on; Lost Precursor City: 2.5 s)")
    el_delay: FloatProperty(name="Offset (s)", default=0.0, min=0.0, max=3600.0,
                            description="Its on / off cycle starts this much later (the game's clock: waters with the "
                                        "same times and offset switch together; give another one an offset to "
                                        "alternate)")
    el_color: FloatVectorProperty(name="On colour", subtype="COLOR", size=3, min=0.0, max=1.0,
                                  default=(0.55, 1.0, 0.0),
                                  description="The colour it turns into while on: its colour multiplier (like a light "
                                              "crystal's draw color-mult; the texture x this) ...")
    el_glow: FloatProperty(name="Glow", default=0.6, min=0.0, max=2.0,
                           description="... + this x the colour added as glow (color-emissive; Lost Precursor City: "
                                       "0.33 0.6 0 = 0.6 x the default colour)")
    el_switch: FloatProperty(name="Switch time (s)", default=0.125, min=0.0, max=10.0,
                             description="The colour fades in / out over this (the game's: 1/8 s); it shocks once "
                                         "fully on, and stops at once when it turns off")
    el_part: StringProperty(name="Sparks", default=EL_PART,
                            description="Particle group spawned over the surface while it is on (default: Lost "
                                        "Precursor City's electric water sparks, copied into the level's code)")
    el_rate: FloatProperty(name="Sparks a second", default=12.0, min=0.0, max=500.0,
                           description="Spark groups launched a second per 100 m2 of the plane while it is on, at "
                                       "random points of its surface (the game's: about 12)")
    el_snd_on: StringProperty(name="Turn on", default=EL_SOUND_DEFAULTS["el_snd_on"],
                              description="Played once when it turns on (none: silent; Lost Precursor City: water-on)")
    el_snd_loop: StringProperty(name="While on", default=EL_SOUND_DEFAULTS["el_snd_loop"],
                                description="Looped while it is on, at the plane's point nearest the camera (none: "
                                            "silent; Lost Precursor City: water-loop)")
    el_snd_off: StringProperty(name="Turn off", default=EL_SOUND_DEFAULTS["el_snd_off"],
                               description="Played once when it turns off (none: silent; Lost Precursor City: "
                                           "water-off)")
    el_drive: IntProperty(name="Drive a light slot", default=0, min=0, max=8,
                          description="1 + the palette slot it drives (0: none): it sets that slot's palette fade "
                                      "control to its own on / off (faded over its Switch time, like its colour), so "
                                      "a level mood's Triggered slot effect on that slot lights up with it")
    show_waves: BoolProperty(name="Wave settings", default=True)
    show_plane: BoolProperty(name="Plane", default=True,
                             description="The plane's settings (closes once Generate Water Plane made it)")
    show_electric: BoolProperty(name="Electric water", default=True,
                                description="The electric water's settings (liquid Electric water)")


def ensure_waves(w):
    while len(w.waves) < MAX_WAVES:
        w.waves.add()


def apply_preset(w, liquid=None):
    """The liquid's vanilla wave settings, depths, fade (Reset Waves / a liquid picked)."""
    p = PRESETS.get(liquid or w.liquid, PRESETS["WATER"])
    ensure_waves(w)
    for i in range(MAX_WAVES):
        s, x, z, sp = p["waves"][i] if i < len(p["waves"]) else (0.0, 0, 0, 0.0)
        wv = w.waves[i]
        wv.scale, wv.xdiv, wv.zdiv, wv.speed = float(s), int(x), int(z), float(sp)
    w["wave_count"] = len(p["waves"])
    w.global_scale, w.cell = p["scale"], p["cell"]
    w.fade_start, w.fade_end = p["fade"]
    w.wade, w.swim, w.depth = p["wade"], p["swim"], p["depth"]
    w.pulse = p["pulse"]


# ── wave model (the same numbers the GOAL code uses) ────────────────────────

def _used(w):
    """[(slot, scale, xdiv, zdiv, speed)] of the waves in use (Waves count; a wave without X / Z div left out)."""
    out = []
    for i, wv in enumerate(list(w.waves)[:w.wave_count]):
        if (wv.xdiv or wv.zdiv) and wv.scale > 0:
            out.append((i, float(wv.scale), int(wv.xdiv), int(wv.zdiv), float(wv.speed)))
    return out


def used_waves(w):
    """[(scale, xdiv, zdiv, speed)] of the waves in use."""
    return [x[1:] for x in _used(w)]


def wave_offsets(w):
    """Each used wave's turn (radians) from the main direction (Angle: SPREAD_OFFS x Spread; else 0)."""
    if w.direction != "ANGLE":
        return [0.0 for _ in _used(w)]
    return [SPREAD_OFFS[i % len(SPREAD_OFFS)] * w.spread for i, *_ in _used(w)]


def _radial(w):
    return w.direction in ("CENTER_IN", "CENTER_OUT")


def wave_terms(w):
    """[(scale, wavelength m, direction (gx, gz) in the plane's game axes (x, z = -Blender y), speed m/s)]: the game's
    ripple conversion (ripple.cpp ripple-create-wave-table: wavelength 16 cells / |div|, speed in cells a second)
    with Wave direction applied (Angle: Direction turned by the wave's spread, one speed; Center: radial (direction
    0, 0), the length / speed a little off per wave by Irregularity: RING_JIT)."""
    out = []
    for (i, s, x, z, sp), off in zip(_used(w), wave_offsets(w)):
        n = math.hypot(x, z)
        L = 16.0 * w.cell / n
        if w.direction == "RANDOM":
            d, v = (x / n, z / n), sp * w.cell
        elif w.direction == "ANGLE":
            d, v = (math.cos(w.angle + off), -math.sin(w.angle + off)), w.speed
        else:
            j = RING_JIT[i % len(RING_JIT)]
            L *= 1.0 + w.irregular * j[2]
            d, v = (0.0, 0.0), w.speed * (1.0 + w.irregular * j[3])
        out.append((s, L, d, v))
    return out


def ring_offsets(w):
    """Center in / out: each used wave's ring center relative to the center (game axes x, z, m): Irregularity x
    RING_JIT (a fraction of its wavelength, in a fixed direction per wave); (0, 0) otherwise."""
    if not _radial(w):
        return [(0.0, 0.0) for _ in _used(w)]
    out = []
    for (i, *_), (s, L, d, v) in zip(_used(w), wave_terms(w)):
        j = RING_JIT[i % len(RING_JIT)]
        r = w.irregular * j[1] * L
        out.append((r * math.cos(j[0]), r * math.sin(j[0])))
    return out


def main_direction(w):
    """Angle: the main travel direction (game axes x, z)."""
    return math.cos(w.angle), -math.sin(w.angle)


def drift(w):
    """Random: the waves' mean travel (m/s, game axes), weighted by their height (Pushes Jak's direction)."""
    terms = wave_terms(w)
    tot = sum(s for s, *_ in terms)
    if w.direction != "RANDOM" or tot <= 0:
        return 0.0, 0.0
    return (sum(s * v * d[0] for s, _L, d, v in terms) / tot, sum(s * v * d[1] for s, _L, d, v in terms) / tot)


# The waves' sum (scale units) is limited to 127 like the game's ripples, but softly: above KNEE it bends toward 127
# (KNEE + C u / (u + C), C = 127 - KNEE, u = the part over KNEE) instead of the game's hard clip, whose flat crests have
# a kink where the tilted bones snapped flat in one frame (in game: up to 6.6 deg a frame). Heights up to KNEE (all
# the presets' sums) are unchanged.
KNEE = 100.0


def knee(h):
    """The waves' sum softly limited to 127 (the GOAL's <name>-knee)."""
    u = abs(h) - KNEE
    if u <= 0:
        return h
    c = 127.0 - KNEE
    return math.copysign(KNEE + c * u / (u + c), h)


def knee_slope(h):
    """d knee(h) / dh (1 up to KNEE, then (C / (u + C))^2)."""
    c = 127.0 - KNEE
    return (c / (max(0.0, abs(h) - KNEE) + c)) ** 2


def max_height(w):
    """The highest the waves get (m)."""
    s = knee(sum(x[0] for x in used_waves(w)))
    return s / 128.0 * w.global_scale * (2.0 if w.pulse else 1.0)


def height(w, gx, gz, t, center=(0.0, 0.0)):
    """Python reference of the wave height (m) at plane-local game x / z (m), t seconds (no fade). center: Center
    in / out's center (each wave's rings round it + its ring_offsets)."""
    h = 0.0
    terms = wave_terms(w)
    for (s, L, d, v), (ox, oz) in zip(terms, ring_offsets(w)):
        if _radial(w):
            r = math.hypot(gx - center[0] - ox, gz - center[1] - oz)
            p = (r if w.direction == "CENTER_OUT" else -r) / L - v * t / L
        else:
            p = (gx * d[0] + gz * d[1]) / L - v * t / L
        h += s * math.cos(2 * math.pi * p)
    return knee(h) / 128.0 * w.global_scale * _pulse(w, t)


def _pulse(w, t):
    return (1.0 + math.cos(2 * math.pi * 5.0 * ((t * 300.0) % 65536) / 65536.0) ** 2) if w.pulse else 1.0


def slope(w, gx, gz, t, center=(0.0, 0.0)):
    """Python reference of the waves' slope (dh/dx, dh/dz) at plane-local game x / z, t seconds (no fade): the
    analytic derivative the GOAL's <name>-wave-slope tilts the bones by (x the knee's slope above KNEE)."""
    h = sx = sz = 0.0
    for (s, L, d, v), (ox, oz) in zip(wave_terms(w), ring_offsets(w)):
        if _radial(w):
            dx, dz = gx - center[0] - ox, gz - center[1] - oz
            r = max(math.hypot(dx, dz), 1e-3)
            sg = 1.0 if w.direction == "CENTER_OUT" else -1.0
            p = sg * r / L - v * t / L
            px, pz = sg * dx / r / L, sg * dz / r / L
        else:
            p = (gx * d[0] + gz * d[1]) / L - v * t / L
            px, pz = d[0] / L, d[1] / L
        h += s * math.cos(2 * math.pi * p)
        k = -s * math.sin(2 * math.pi * p) * 2 * math.pi
        sx += k * px
        sz += k * pz
    f = w.global_scale / 128.0 * _pulse(w, t) * knee_slope(h)
    return sx * f, sz * f


# ── the bone grid and weights ──────────────────────────────────────────────

def axis_points(lo, hi, spacing):
    n = max(2, int(math.ceil((hi - lo) / max(spacing, 1e-6) - 1e-6)) + 1)
    return n


SMALL_TRANS = 31.99                   # build-actor packs a joint's translation in 6 bytes within 32 m, else 12
ANIM_FIXED = 2000                     # bytes of the animation's constant data for the non-matrix joints (2128 - 2 x 64)


def anim_bytes(xs, ys):
    """build-actor's constant animation data of the rig (bytes): per wave bone its translation (6 / 12) + quat (8) +
    scale (6), + the export's end joint (20). Above ANIM_FIXED build-actor stops (fixed sizes)."""
    return 20 + sum(14 + (6 if abs(x) <= SMALL_TRANS and abs(y) <= SMALL_TRANS else 12) for y in ys for x in xs)


def bone_grid(x0, x1, y0, y1, spacing, limit=None):
    """(xs, ys, spacing used): a regular grid of bone positions over the bounds, at least 2 x 2, at most `limit`
    bones (default MAX_BONES - 1: the root is one) and within build-actor's animation data (anim_bytes: bones
    over 32 m from the root take more), the spacing grown until it fits."""
    from .custom_actors import MAX_BONES
    limit = limit or (MAX_BONES - 1)
    s = max(spacing, 1e-3)
    for _ in range(400):
        nx, ny = axis_points(x0, x1, s), axis_points(y0, y1, s)
        if nx * ny <= limit:
            xs = [x0 + (x1 - x0) * i / (nx - 1) for i in range(nx)]
            ys = [y0 + (y1 - y0) * j / (ny - 1) for j in range(ny)]
            if anim_bytes(xs, ys) <= ANIM_FIXED:
                break
        s *= 1.05
    xs = [x0 + (x1 - x0) * i / (nx - 1) for i in range(nx)]
    ys = [y0 + (y1 - y0) * j / (ny - 1) for j in range(ny)]
    return xs, ys, s


def bone_name(i, j):
    return f"{BONE_PREFIX}{j:02d}_{i:02d}"


def bary_weights(x, y, xs, ys):
    """[(bone, weight)] of a point: the 3 bones of the bone triangle it is in (each grid cell split along its
    diagonal), barycentric: they sum to 1 and the surface is linear between the bones."""
    def cell(v, arr):
        k = 0
        while k < len(arr) - 2 and v > arr[k + 1]:
            k += 1
        t = (v - arr[k]) / (arr[k + 1] - arr[k]) if arr[k + 1] != arr[k] else 0.0
        return k, min(1.0, max(0.0, t))
    i, u = cell(x, xs)
    j, v = cell(y, ys)
    if u >= v:
        w = [((i, j), 1.0 - u), ((i + 1, j), u - v), ((i + 1, j + 1), v)]
    else:
        w = [((i, j), 1.0 - v), ((i, j + 1), v - u), ((i + 1, j + 1), u)]
    return [(bone_name(a, b), wt) for (a, b), wt in w if wt > 1e-6]


# ── objects ─────────────────────────────────────────────────────────────────

def water_mesh(a):
    """The actor's water plane: its tagged mesh, else its first model mesh."""
    from .custom_actors import model_objects
    ms = sorted((o for o in model_objects(a) if o.type == "MESH"), key=lambda o: o.name)
    return next((o for o in ms if o.get(WATER_KEY)), ms[0] if ms else None)


def mesh_sig(me):
    """The mesh's shape (vertex / face counts, rounded positions): tells an edited plane from a generated one."""
    import hashlib
    h = hashlib.md5()
    for v in me.vertices:
        h.update(("%.3f,%.3f,%.3f;" % tuple(v.co)).encode())
    return f"{len(me.vertices)}|{len(me.polygons)}|{h.hexdigest()[:12]}"


def edited(o):
    return o is not None and o.get(SIG_KEY) != mesh_sig(o.data)


def grid_mesh(name, sx, sy, res):
    """A flat grid sx x sy (m) centred on the origin, cells of about res (m), UVs repeating every TILE_M."""
    nx, ny = max(1, int(round(sx / res))), max(1, int(round(sy / res)))
    verts = [(-sx / 2 + sx * i / nx, -sy / 2 + sy * j / ny, 0.0) for j in range(ny + 1) for i in range(nx + 1)]
    faces = [(j * (nx + 1) + i, j * (nx + 1) + i + 1, (j + 1) * (nx + 1) + i + 1, (j + 1) * (nx + 1) + i)
             for j in range(ny) for i in range(nx)]
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    uv = me.uv_layers.new(name="UVMap")
    for lp in me.loops:
        co = me.vertices[lp.vertex_index].co
        uv.data[lp.index].uv = (co.x / TILE_M, co.y / TILE_M)
    for p in me.polygons:
        p.use_smooth = True
    return me


# The game's textures of each liquid (textures.gc def-tex: tpage, name), looked for in the add-on's texture folder
# (decompiler_out/jak1/textures/<tpage>/<name>.png, the decompiler's texture PNGs; then any tpage folder holding it)
GAME_TEX = {
    # water: the common tpage's beach water (textures.gc: v1-bch-water common 79), else the cv-water of the levels
    "WATER": (("common", "v1-bch-water"), ("training-vis-water", "cv-water"), ("jungle-vis-water", "cv-water"),
              ("village1-vis-water", "cv-water"), ("sunken-vis-water", "cv-water"), ("maincave-vis-water", "cv-water")),
    "MUD": (("misty-vis-tfrag", "mis-quicksand-temp"),),
    "TAR": (("swamp-vis-tfrag", "swp-tar"),),
    "LAVA": (("lavatube-vis-tfrag", "lava-thicklava"), ("village3-vis-pris", "lava-floor"),
             ("lavatube-vis-tfrag", "lava-floor")),
    "DARK_ECO": (("maincave-vis-pris", "cv-darkecowater"), ("sunken-vis-pris", "cv-darkecowater"),
                 ("robocave-vis-pris", "cv-darkecowater"), ("finalboss-vis-pris", "cv-darkecowater")),
    "ELECTRIC": (("sunken-vis-water", "sun-water"), ("sunkenb-vis-water", "sun-water"),
                 ("sunken-vis-water", "cv-water"), ("sunkenb-vis-water", "cv-water")),
}
# what the reflective liquids reflect (their env-map textures)
GAME_ENV = {
    "WATER": (("environment-generic", "environment-ocean"),),
    "DARK_ECO": (("maincave-vis-pris", "environment-darkeco"), ("sunken-vis-pris", "environment-darkeco"),
                 ("misty-vis-tfrag", "environment-darkeco"), ("ogre-vis-pris", "environment-darkeco")),
    "ELECTRIC": (("sunken-vis-water", "environment-darkwater"), ("sunkenb-vis-water", "environment-darkwater"),
                 ("maincave-vis-water", "environment-darkwater")),
}
ENV_LIQUIDS = ("WATER", "DARK_ECO", "ELECTRIC")   # the liquids whose default material reflects
ADDON_TEX = ("textures", "water")     # the add-on's own files: <add-on>/textures/water/<liquid>[_env|_metal].png


def _game_tex_root():
    try:
        from .textures import _tex_root
        return _tex_root()
    except Exception:
        return None


def find_texture(liquid, kind=""):
    """(path, 'game' / 'add-on') of the liquid's texture file (kind '' the colour, 'env' what it reflects, 'metal'
    how much it reflects), or (None, 'generated'): the game's (its texture folder), else the add-on's bundled one."""
    from pathlib import Path
    table = {"": GAME_TEX, "env": GAME_ENV}.get(kind, {})
    root = _game_tex_root()
    if root is not None and table.get(liquid):
        try:
            if root.is_dir():
                for tp, nm in table[liquid]:
                    p = root / tp / f"{nm}.png"
                    if p.is_file():
                        return p, "game"
                for _tp, nm in table[liquid]:
                    p = next(iter(sorted(root.glob(f"*/{nm}.png"))), None)
                    if p is not None:
                        return p, "game"
        except OSError:
            pass
    p = Path(__file__).parent.joinpath(*ADDON_TEX) / f"{liquid.lower()}{'_' + kind if kind else ''}.png"
    if p.is_file():
        return p, "add-on"
    return None, "generated"


def _load(path):
    """A texture file as an image (one per file; packed into the .blend so it travels with it)."""
    for im in bpy.data.images:
        try:
            if im.get(MAT_KEY + "_file") == str(path):
                return im
        except (AttributeError, TypeError):
            pass
    img = bpy.data.images.load(str(path), check_existing=False)
    img[MAT_KEY + "_file"] = str(path)
    try:
        img.pack()
    except RuntimeError:
        pass
    return img


def texture_sources(liquid):
    """{kind: (path or None, source)} of the liquid's default material's textures."""
    kinds = ("", "env", "metal") if liquid in ENV_LIQUIDS else ("",)
    return {k: find_texture(liquid, k) for k in kinds}


# generated reflections (sphere maps): (sky top, horizon, below) as seen in game; the metallic texture's blue
# (x Reflection) min / max over its ripples
ENV_LOOKS = {"WATER": ((0.16, 0.30, 0.55), (0.40, 0.55, 0.72), (0.04, 0.09, 0.16)),
             "DARK_ECO": ((0.30, 0.04, 0.45), (0.70, 0.35, 0.80), (0.06, 0.0, 0.12)),
             "ELECTRIC": ((0.10, 0.24, 0.30), (0.30, 0.45, 0.45), (0.02, 0.07, 0.08))}
METAL_LOOKS = {"WATER": (0.8, 1.0), "DARK_ECO": (0.85, 1.0), "ELECTRIC": (0.8, 1.0)}
# build-actor's env map tint (build_actor.cpp gen_dummy_extra_info: rgb ff a1 66, warm: a blue sky turns grey /
# white): the generated env textures are divided by it (then scaled to fit) so they show their own colours
ENV_TINT = (1.0, 0xa1 / 255.0, 0x66 / 255.0)


def _ripple(x, y, n):
    t = 2 * math.pi / n
    f = (math.sin(t * (2 * x + y)) + math.sin(t * (x - 3 * y) + 1.3) + 0.6 * math.sin(t * (5 * x + 2 * y))) / 2.6
    return max(0.0, min(1.0, 0.5 + 0.5 * f))


def _gen_pixels(liquid, kind, n, refl=None):
    px = []
    if kind == "env":                 # a sphere map: up = the sky, the rim = the horizon, down = below
        top, hor, low = ENV_LOOKS[liquid]
        for y in range(n):
            for x in range(n):
                u, v = (x + 0.5) / n * 2 - 1, (y + 0.5) / n * 2 - 1
                r = min(1.0, math.hypot(u, v))
                if v >= 0:
                    c = [hor[k] + (top[k] - hor[k]) * (1 - r) ** 0.7 for k in range(3)]
                else:
                    c = [hor[k] + (low[k] - hor[k]) * min(1.0, -v * 2.5) for k in range(3)]
                if liquid == "DARK_ECO":      # glowing swirls
                    s = 0.5 + 0.5 * math.sin(9 * math.atan2(v, u) + 12 * r)
                    c = [min(1.0, c[k] * (0.6 + 0.6 * s ** 3)) for k in range(3)]
                else:                         # a sun / bright clouds
                    s = math.exp(-((u - 0.35) ** 2 + (v - 0.45) ** 2) * 30)
                    c = [min(1.0, c[k] + 0.6 * s) for k in range(3)]
                c = [c[k] / ENV_TINT[k] for k in range(3)]       # (build-actor's warm tint undone, hue kept)
                top_c = max(c)
                if top_c > 1.0:
                    c = [x_ / top_c for x_ in c]
                px += c + [1.0]
        return px
    if kind == "metal":               # glTF metallic-roughness: blue = metallic (how much reflects), green = roughness
        lo, hi = METAL_LOOKS[liquid]
        r = REFLECTION[liquid] if refl is None else refl
        for y in range(n):
            for x in range(n):
                px += [0.0, 0.2, r * (lo + (hi - lo) * _ripple(x, y, n)), 1.0]
        return px
    base, hi, alpha = LOOKS[liquid]
    for y in range(n):
        for x in range(n):
            f = _ripple(x, y, n) ** (3.0 if liquid in ("LAVA", "DARK_ECO") else 1.5)
            px += [base[k] + (hi[k] - base[k]) * f for k in range(3)] + [min(1.0, alpha + 0.25 * f) if alpha < 1 else 1.0]
    return px


def _pct(refl):
    return int(round(max(0.0, min(1.0, refl)) * 100))


def _texture(liquid, src=None, kind="", refl=None):
    """The liquid's default texture (kind '' its colour, 'env' what it reflects, 'metal' how much): the game's /
    the add-on's file (find_texture), else a generated 64 x 64 image (packed into the .blend). 'metal': its blue x
    Reflection (refl; a file's: a scaled copy)."""
    p, _s = src if src is not None else find_texture(liquid, kind)
    pct = _pct(REFLECTION.get(liquid, 1.0) if refl is None else refl)
    base = f"og-water-{liquid.lower().replace('_', '-')}" + (f"-{kind}" if kind else "")
    if p is not None:
        img = _load(p)
        if kind != "metal":
            return img
        name = f"{base}-{pct}-{p.stem}"
        old = bpy.data.images.get(name)
        if old is not None and old.get(MAT_KEY + "_file") == str(p) + "*":
            return old
        w_, h_ = img.size
        px = list(img.pixels[:])
        for i in range(2, len(px), 4):
            px[i] *= pct / 100.0
        out = old or bpy.data.images.new(name, w_, h_, alpha=True)
        if tuple(out.size) != (w_, h_):
            out.scale(w_, h_)
        out[MAT_KEY + "_file"] = str(p) + "*"
        _fill(out, px, True)
        return out
    name = base + (f"-{pct}" if kind == "metal" else "")
    img = bpy.data.images.get(name)
    if img is not None:
        return img
    n = 64
    img = bpy.data.images.new(name, n, n, alpha=True)
    _fill(img, _gen_pixels(liquid, kind, n, pct / 100.0), kind == "metal")
    return img


def _fill(img, px, non_color):
    if non_color:
        img.colorspace_settings.name = "Non-Color"
    img.pixels.foreach_set(px)
    img.update()
    try:
        img.pack()
    except RuntimeError:
        pass


def _sig(srcs):
    return "|".join(f"{k}={s}={p or ''}" for k, (p, s) in sorted(srcs.items()))


def default_material(liquid, refl=None):
    """The liquid's default material (shared by the actors using it with the same Reflection: edit it, or give the
    plane your own). Made again (the same material) when its texture files changed (a game texture folder / add-on
    file appeared). refl: Reflection (the reflecting liquids; None: the liquid's default)."""
    env = liquid in ENV_LIQUIDS
    pct = _pct(REFLECTION.get(liquid, 1.0) if refl is None or not env else refl)
    name = f"OG Water - {label(liquid)}"
    if env and pct != _pct(REFLECTION[liquid]):
        name += f" {pct}%"
    srcs = texture_sources(liquid)
    sig = _sig(srcs) + (f"|refl={pct}" if env else "")
    # found by its tags (liquid + the name it was made as), not its name: a user's material of that name isn't
    # taken over, a renamed default one is still found (older ones without the name tag: by name)
    m = next((x for x in bpy.data.materials if x.library is None and x.get(MAT_KEY) == liquid
              and x.get(MAT_KEY + "_name") == name), None)
    if m is None:
        x = bpy.data.materials.get((name, None))
        m = x if x is not None and x.get(MAT_KEY) == liquid and x.get(MAT_KEY + "_name") is None else None
    if m is not None and m.get(MAT_KEY + "_src") == sig:
        if m.get(MAT_KEY + "_name") is None:
            m[MAT_KEY + "_name"] = name
        return m
    if m is None:
        m = bpy.data.materials.new(name)
    m[MAT_KEY] = liquid
    m[MAT_KEY + "_name"] = name
    m[MAT_KEY + "_src"] = sig
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (300, 300)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs[0], out.inputs["Surface"])
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = _texture(liquid, srcs[""])
    tex.location = (-400, 300)
    if bsdf is not None:
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
        bsdf.inputs["Roughness"].default_value = 0.2
        if transparent(liquid):
            nt.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])    # (glTF BLEND: build-actor alpha blends it)
    if liquid in ENV_LIQUIDS:
        # build-actor's reflection (env map): the glTF metallic-roughness texture (blue: how much reflects; it also
        # becomes the colour texture's alpha in game) + KHR_materials_specular's colour texture (what is reflected)
        mt = nt.nodes.new("ShaderNodeTexImage")
        mt.image = _texture(liquid, srcs["metal"], "metal", pct / 100.0)
        mt.location = (-700, 0)
        sep = nt.nodes.new("ShaderNodeSeparateColor")
        sep.location = (-400, 0)
        nt.links.new(mt.outputs["Color"], sep.inputs["Color"])
        nt.links.new(sep.outputs["Blue"], bsdf.inputs["Metallic"])
        et = nt.nodes.new("ShaderNodeTexImage")
        et.image = _texture(liquid, srcs["env"], "env")
        et.location = (-400, -300)
        nt.links.new(et.outputs["Color"], bsdf.inputs["Specular Tint"])
    blend = transparent(liquid)                       # (glTF BLEND; else OPAQUE: dark eco only reflects)
    done = False
    if hasattr(m, "surface_render_method"):           # (EEVEE Next, 4.2+)
        try:
            m.surface_render_method = "BLENDED" if blend else "DITHERED"
            done = True
        except (AttributeError, TypeError):
            pass
    if not done and hasattr(m, "blend_method"):       # (legacy EEVEE: may be gone in 5.x)
        try:
            m.blend_method = "BLEND" if blend else "OPAQUE"
        except (AttributeError, TypeError):
            pass
    m.diffuse_color = tuple(LOOKS[liquid][0]) + (LOOKS[liquid][2],)
    return m


def is_default_material(m):
    return m is not None and m.get(MAT_KEY) in LOOKS


def set_default_material(o, liquid, replace_user=False, refl=None):
    """The plane gets the liquid's default material (refl: its Reflection) unless it has one of its own
    (replace_user: always)."""
    me = o.data
    cur = me.materials[0] if len(me.materials) else None
    if cur is not None and not is_default_material(cur) and not replace_user:
        return False
    m = default_material(liquid, refl)
    if len(me.materials):
        for i in range(len(me.materials)):
            if me.materials[i] is None or is_default_material(me.materials[i]) or replace_user:
                me.materials[i] = m
    else:
        me.materials.append(m)
    return True


def _face_verts(me):
    """The mesh's vertices used by a face (loose vertices / edges aren't exported: no bounds of theirs); all of them
    when it has no face."""
    if not len(me.polygons):
        return list(me.vertices)
    used = {i for p in me.polygons for i in p.vertices}
    return [me.vertices[i] for i in sorted(used)]


def _rest_bounds(o, arm):
    """(x0, x1, y0, y1) of a mesh's (face) vertices in the armature's space (Blender axes)."""
    mw = arm.matrix_world.inverted() @ o.matrix_world if arm is not None else o.matrix_world
    pts = [mw @ v.co for v in _face_verts(o.data)]
    if not pts:
        return -1.0, 1.0, -1.0, 1.0
    return min(p.x for p in pts), max(p.x for p in pts), min(p.y for p in pts), max(p.y for p in pts)


def rig_bones(arm):
    """The rig's wave bones (children of its root)."""
    return [b for b in arm.data.bones if b.name.startswith(BONE_PREFIX)] if arm is not None else []


def plane_bounds(a):
    """(x0, x1, y0, y1): the plane's bounds (its face vertices) relative to its export origin (Blender axes, m)."""
    from .custom_actors import origin_point
    o = water_mesh(a)
    if o is None:
        return -1.0, 1.0, -1.0, 1.0
    p = origin_point(a)
    pts = [o.matrix_world @ v.co - p for v in _face_verts(o.data)]
    if not pts:
        return -1.0, 1.0, -1.0, 1.0
    return min(q.x for q in pts), max(q.x for q in pts), min(q.y for q in pts), max(q.y for q in pts)


def center_offset(a):
    """Center in / out: the center empty relative to the export origin, in game axes (x, z = -Blender y) (m)."""
    from .custom_actors import origin_point
    c = a.water.center
    if c is None:
        return 0.0, 0.0
    d = c.matrix_world.translation - origin_point(a)
    return d.x, -d.y


def bone_spacing(a):
    """The rig's bone spacing (m) along x and y (0 when it has no grid)."""
    bs = rig_bones(a.armature)
    xs = sorted({round(b.head_local.x, 4) for b in bs})
    ys = sorted({round(b.head_local.y, 4) for b in bs})
    return (xs[1] - xs[0] if len(xs) > 1 else 0.0), (ys[1] - ys[0] if len(ys) > 1 else 0.0)


REST_TRACK = "idle"


def rest_track(arm, n):
    """The rig's NLA track 'idle': every bone at rest (2 frames, constant). The code plays it (the skeleton's
    frame the waves move); without an animation build-actor writes none and the joints read garbage."""
    ad = arm.animation_data or arm.animation_data_create()
    for t in list(ad.nla_tracks):
        if t.name == REST_TRACK or any(s.action is not None and s.action.get(WATER_KEY) for s in t.strips):
            ad.nla_tracks.remove(t)
    old = bpy.data.actions.get(f"{n}-idle")
    if old is not None and old.get(WATER_KEY) and old.users == 0:
        bpy.data.actions.remove(old)
    act = bpy.data.actions.new(f"{n}-idle")
    act[WATER_KEY] = True
    act.use_fake_user = False
    prev = ad.action
    ad.action = act
    try:
        for pb in arm.pose.bones:
            pb.location = (0.0, 0.0, 0.0)
            pb.rotation_mode = "QUATERNION"
            pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
            pb.scale = (1.0, 1.0, 1.0)
            for f in (1, 2):
                for path in ("location", "rotation_quaternion", "scale"):
                    pb.keyframe_insert(path, frame=f, group=pb.name)
    finally:
        ad.action = prev
    t = ad.nla_tracks.new()
    t.name = REST_TRACK
    t.strips.new(REST_TRACK, 1, act)
    return t


# ── placed depths ──────────────────────────────────────────────────────────
# A placed Water actor's own Wade / Swim depth (the Water Volume panel's og_water_wade / og_water_swim of the game's
# water-vol actors): unset = the template's (water_lumps writes them; the push fade's GOAL reads the volume's
# wade-height / swim-height, so it follows them too).
PLACED_DEPTHS = (("og_water_wade", "wade", "Wade depth (m)"), ("og_water_swim", "swim", "Swim depth (m)"))
# its own Floor depth (Floor for diving on: the flat floor under its placed height; unset: the template's)
PLACED_FLOOR = ("og_water_floor", "floor_depth", "Floor depth (m)")


def placed_floor(o, w):
    """Floor depth (m) of a placed Water actor (object o; None: the template's): its own when set, else the
    template's Floor depth."""
    v = o.get(PLACED_FLOOR[0]) if o is not None else None
    try:
        f = float(v) if v is not None else float(w.floor_depth)
    except (TypeError, ValueError):
        f = float(w.floor_depth)
    return max(0.1, f)


_LINKED_VOLS = {"key": None, "levels": {}, "owner": {}}


def _vols_by_target(scene, level_col):
    """{target name: VOL_ name} of a level, the export's rule (export/actors.collect_actors: the level's exported
    objects in order, the first VOL_ linking a target wins)."""
    from .collections import _level_objects
    from .export.volumes import _vol_link_targets
    objs = _level_objects(scene, level_col) if level_col is not None else list(scene.objects)
    m = {}
    for v in objs:
        if v.type == "MESH" and v.name.startswith("VOL_"):
            for tn in _vol_link_targets(v):
                m.setdefault(tn, v.name)
    return m


def linked_vol(o):
    """The VOL_ mesh linked to placed actor o (its volume instead of the plane's box), or None. The one the export
    uses (its level's objects, first VOL_ linking it). Cached (panel draws): built again only after an edit
    (custom_actors._SGEN: links, renames, load / undo; not a click or a move)."""
    sc = getattr(bpy.context, "scene", None)
    if o is None or sc is None:
        return None
    from .custom_actors import _SGEN
    key = (sc.name, _SGEN[0], len(bpy.data.objects))
    c = _LINKED_VOLS
    if c["key"] != key:
        c.update(key=key, levels={}, owner={})
    on = o.name
    if on not in c["owner"]:
        from .level_switch import level_of
        lv = level_of(sc, o)
        c["owner"][on] = lv.name if lv is not None else None
    ln = c["owner"][on]
    if ln not in c["levels"]:
        lv = bpy.data.collections.get(ln) if ln is not None else None
        c["levels"][ln] = _vols_by_target(sc, lv)
    vn = c["levels"][ln].get(on)
    return bpy.data.objects.get(vn) if vn else None


def floor_warnings(o, w, vol=None):
    """[text] when the diving floor (Floor for diving on) is outside the volume: deeper than Volume depth, or (a
    placed one with a VOL_ mesh linked: vol) below that mesh's bottom: a dive leaves the volume and Jak falls."""
    if not w.dive_floor:
        return []
    f = placed_floor(o, w)
    if vol is not None and o is not None and vol.type == "MESH":
        from mathutils import Vector
        mw = vol.matrix_world
        bottom = min((mw @ Vector(c)).z for c in vol.bound_box)
        under = o.matrix_world.translation.z - bottom          # (the VOL_ mesh's bottom under the surface, m)
        if f > under + 1e-4:
            return [f"Floor depth {f:g} m: below the linked VOL_ mesh's bottom ({under:.2f} m under the surface): "
                    "a diving Jak leaves the volume and falls (a shallower Floor depth)"]
        return []
    if f > w.depth + 1e-4:
        return [f"Floor depth {f:g} m: deeper than the Volume depth ({w.depth:g} m): a diving Jak leaves the volume "
                "and falls (a shallower Floor depth or a deeper volume)"]
    return []


SCALED_WARNING = ("Scaled water: the waves Jak and floaters feel and the auto volume stay at the template's size — "
                  "make the plane the size you want, or link a VOL_ mesh")
SCALED_WARNING_VOL = ("Scaled water: the waves Jak and floaters feel stay at the template's size (its volume: the "
                      "linked VOL_ mesh) — make the plane the size you want")


def scaled_warning(vol=None):
    """The scaled water warning: with a linked VOL_ mesh its volume isn't the plane's box (no auto volume)."""
    return SCALED_WARNING_VOL if vol is not None else SCALED_WARNING


def vol_top(o, vol):
    """How far a linked VOL_ mesh's top is over placed water o's surface (m), None without one."""
    if vol is None or o is None or vol.type != "MESH":
        return None
    from mathutils import Vector
    mw = vol.matrix_world
    return max((mw @ Vector(c)).z for c in vol.bound_box) - o.matrix_world.translation.z


def is_scaled(o):
    """A placed actor scaled (not 1, 1, 1: its world scale)."""
    return o is not None and any(abs(s - 1.0) > 1e-4 for s in o.matrix_world.to_scale())


def placed_depths(o, w):
    """(wade, swim) of a placed Water actor (object o): its own when set, else the template's (w)."""
    out = []
    for key, attr, _lab in PLACED_DEPTHS:
        v = o.get(key) if o is not None else None
        try:
            out.append(max(0.0, float(v)) if v is not None else float(getattr(w, attr)))
        except (TypeError, ValueError):
            out.append(float(getattr(w, attr)))
    return tuple(out)


# A placed electric water's own settings (unset: the template's): how it turns on (Always on / On / off times), its
# times and offset, its look (On colour, Glow, Switch time), its sparks (group, rate), its sounds (Turn on / While
# on / Turn off: a sound name, "" none) and the light slot it drives (og_water_el_drive: 1 + the palette slot, 0
# none). Only on placed ones (the level's mood, not the template's): the mood effect it follows
# (og_water_el_follow: 1 + the palette slot, 0 / unset: none; the actor light's Follow effect picker) and its
# threshold (unset: EL_THRESHOLD). Follow (the mood -> the water) and Drive (the water -> the mood) are opposite
# directions: a water that follows a slot drives none.
PLACED_EL = (("og_water_el_on", "el_on", "On time (s)"), ("og_water_el_off", "el_off", "Off time (s)"),
             ("og_water_el_delay", "el_delay", "Offset (s)"))
PLACED_EL_LOOK = (("og_water_el_color", "el_color", "On colour"), ("og_water_el_glow", "el_glow", "Glow"),
                  ("og_water_el_switch", "el_switch", "Switch time (s)"))
EL_MODE_KEY = "og_water_el_mode"
EL_PART_KEY = "og_water_el_part"
EL_RATE = ("og_water_el_rate", "el_rate", "Sparks a second")
EL_SOUNDS = (("og_water_el_snd_on", "el_snd_on", "Turn on"), ("og_water_el_snd_loop", "el_snd_loop", "While on"),
             ("og_water_el_snd_off", "el_snd_off", "Turn off"))
EL_SOUND_LUMPS = {"el_snd_on": "elec-snd-on", "el_snd_loop": "elec-snd-loop", "el_snd_off": "elec-snd-off"}
EL_THRESHOLD_KEY = "og_water_el_threshold"
EL_FOLLOW = "og_water_el_follow"
EL_DRIVE = ("og_water_el_drive", "el_drive", "Drive a light slot")
# (the look / sparks / sounds: a placed one's own ones become lumps, el_own)
EL_OWN = PLACED_EL_LOOK + (EL_RATE, (EL_PART_KEY, "el_part", "Sparks")) + EL_SOUNDS
PLACED_VALUES = PLACED_DEPTHS + (PLACED_FLOOR,) + PLACED_EL + PLACED_EL_LOOK + EL_SOUNDS + (
    EL_RATE, (EL_MODE_KEY, "el_mode", "Turns on"), (EL_PART_KEY, "el_part", "Sparks"), EL_DRIVE,
    (EL_THRESHOLD_KEY, None, "Mood threshold"))
_STR_ATTRS = ("el_part", "el_snd_on", "el_snd_loop", "el_snd_off")


EL_ON_MIN = 0.05           # On time's minimum (s): the template's, a placed one's own too


def _num(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _placed(o, w, key, attr):
    lo = EL_ON_MIN if attr == "el_on" else 0.0
    v = o.get(key) if o is not None else None
    try:
        return max(lo, float(v)) if v is not None else float(getattr(w, attr))
    except (TypeError, ValueError):
        return float(getattr(w, attr))


def _template_value(w, attr):
    """The template's value of an electric setting (attr None: the mood threshold, EL_THRESHOLD)."""
    if attr is None:
        return EL_THRESHOLD
    v = getattr(w, attr)
    if attr == "el_color":
        return tuple(round(float(c), 4) for c in v)
    return v


def el_value(o, w, key, attr):
    """A placed electric water's own value of key (its custom property) when set, else the template's (attr)."""
    t = _template_value(w, attr)
    v = o.get(key) if o is not None else None
    if v is None:
        return t
    try:
        if attr == "el_color":
            c = [max(0.0, min(1.0, float(x))) for x in v]
            return tuple(round(x, 4) for x in c[:3]) if len(c) >= 3 else t
        if attr == "el_mode":
            return str(v) if str(v) in ("ALWAYS", "TIMED") else t
        if attr in _STR_ATTRS:
            return str(v).strip()
        if attr == "el_drive":
            return max(0, min(8, int(v)))
        return max(EL_ON_MIN if attr == "el_on" else 0.0, float(v))
    except (TypeError, ValueError):
        return t


def el_settings(o, w):
    """{attr: value} of a placed electric water's look, sparks and sounds (its own, else the template's)."""
    return {attr: el_value(o, w, key, attr) for key, attr, _l in EL_OWN}


def el_own(o, w):
    """{attr: value} of the look / sparks / sounds a placed electric water sets itself, different from the
    template's (their lumps; the rest: the template's, compiled into its code)."""
    out = {}
    if o is None:
        return out
    for key, attr, _l in EL_OWN:
        if key not in o:
            continue
        v, t = el_value(o, w, key, attr), _template_value(w, attr)
        same = (all(abs(a - b) < 1e-4 for a, b in zip(v, t)) if attr == "el_color"
                else abs(v - t) < 1e-4 if isinstance(v, float) and not isinstance(v, bool) else v == t)
        if not same:
            out[attr] = v
    return out


def electric(o, w):
    """How a placed electric water (o; None: the template's settings) turns on: {mode: 'MOOD' (follows palette slot
    'slot' of the level's mood: on while > threshold) / 'TIMED' (period s, phase 0-1 and percent: the game's 'sync /
    'percent lumps, on while the sync phase < percent) / 'ALWAYS', ...}."""
    v = {k: _placed(o, w, key, k) for key, k, _l in PLACED_EL}
    f = el_follow(o)
    if f:
        return {"mode": "MOOD", "slot": f - 1, "threshold": el_value(o, w, EL_THRESHOLD_KEY, None)}
    on, off = max(0.05, v["el_on"]), v["el_off"]
    if el_value(o, w, EL_MODE_KEY, "el_mode") == "ALWAYS" or off <= 0:
        return {"mode": "ALWAYS"}
    period = on + off
    # (sync phase p: on while ((t + p P) mod P) / P < percent; the cycle Offset s later: p = -offset / P)
    return {"mode": "TIMED", "on": on, "off": off, "delay": v["el_delay"], "period": period,
            "phase": (-v["el_delay"] / period) % 1.0, "percent": on / period}


def electric_on(t, e):
    """Python reference: is a TIMED / ALWAYS electric water (electric()) on at game time t (s)?"""
    if e["mode"] == "ALWAYS":
        return True
    P = e["period"]
    return ((t + e["phase"] * P) % P) / P < e["percent"]


# ── driving a light slot (the water -> the level's mood) ───────────────────
# A driving electric water sets its slot's palette fade control (set-fade!) every frame to its el-fade (0 off .. 1
# on, faded over its Switch time: its colour's fade), like sunken-water.gc does for slot 3 and the Light switch for
# its slot; a level mood function's Triggered slot effect on that slot copies it into the slot's strength. Several
# actors writing one control: the nearest to the camera wins each frame (set-fade!'s actor-dist).

def el_follow(o):
    """1 + the palette slot a placed electric water follows (Follow effect; 0: none)."""
    try:
        f = int(o.get(EL_FOLLOW, 0) or 0) if o is not None else 0
    except (TypeError, ValueError):
        return 0
    return f if 0 < f <= 8 else 0


def el_drive(o, w):
    """1 + the palette slot a placed electric water (o; None: the template) drives (0: none): its own when set, else
    the template's; none while it follows a mood slot (the opposite direction: not both)."""
    if el_follow(o):
        return 0
    return el_value(o, w, EL_DRIVE[0], "el_drive")


def drive_signature(o, w):
    """What a driving electric water writes into its slot: equal signatures switch in step (same mode, times,
    offset, Switch time)."""
    e = electric(o, w)
    if e["mode"] != "TIMED":
        return ("electric", "always")
    return ("electric", "timed", round(e["period"], 4), round(e["phase"], 6), round(e["percent"], 6),
            round(el_value(o, w, PLACED_EL_LOOK[2][0], "el_switch"), 4))


def drive_slot(o, et=None):
    """The palette slot (0-7) a placed object drives as an electric water (None: not one / none)."""
    from .custom_actors import _custom
    from .collections import actor_etype
    a = _custom(et if et is not None else (actor_etype(o) or ""))
    if a is None or a.template != "water" or a.water.liquid != "ELECTRIC":
        return None
    d = el_drive(o, a.water)
    return d - 1 if d else None


_DRIVERS: dict = {}


def palette_drivers(scene, col=None, cached=False):
    """{slot: [(object name, label, signature, etype)]} of the level's actors writing a palette fade control:
    electric waters driving a light slot, Light switches, Cave Crystals with a slot picked (chained crystals: their
    chain place, not known here). cached (panel draws): walked again only after an edit (custom_actors._SGEN)."""
    if col is None:
        from .collections import _active_level_col
        col = _active_level_col(scene)
    if cached:
        from .custom_actors import _SGEN
        if _DRIVERS.get("gen") != _SGEN[0]:
            _DRIVERS.clear()
            _DRIVERS["gen"] = _SGEN[0]
        key = (scene.name, col.name if col is not None else None)    # (per level: placed waters of several levels)
        if key not in _DRIVERS:
            _DRIVERS[key] = _palette_drivers(scene, col)
        return _DRIVERS[key]
    return _palette_drivers(scene, col)


def object_level(scene, o):
    """The level collection holding placed object o (the active level first), else the active level."""
    from .collections import _all_level_collections, _active_level_col
    act = _active_level_col(scene)
    if o is None:
        return act
    for c in ([act] if act is not None else []) + [c for c in _all_level_collections(scene) if c is not act]:
        if c.all_objects.get(o.name) is o:
            return c
    return act


def _palette_drivers(scene, col):
    from .collections import _level_objects, actor_etype
    from .custom_actors import _custom
    out = {}
    for o in _level_objects(scene, col):
        et = actor_etype(o)
        if not et:
            continue
        if et == "light-switch":
            try:
                s = int(o.get("og_ls_slot", 5))
            except (TypeError, ValueError):
                continue
            out.setdefault(s, []).append((o.name, "Light switch", ("light-switch", o.name), et))
        elif et == "cavecrystal":
            v = str(o.get("og_crystal_slot", "chain"))
            if v[:1] == "s" and v[1:].isdigit():
                out.setdefault(int(v[1:]), []).append((o.name, "Cave Crystal", ("cavecrystal", o.name), et))
        else:
            a = _custom(et)
            if a is not None and a.template == "water" and a.water.liquid == "ELECTRIC":
                d = el_drive(o, a.water)
                if d:
                    out.setdefault(d - 1, []).append((o.name, "Electric water", drive_signature(o, a.water), et))
    return out


def _names(xs):
    return ", ".join(xs[:3]) + (f" (+{len(xs) - 3})" if len(xs) > 3 else "")


def drive_conflicts(scene, col=None, cached=False):
    """[(slot, [labels])]: slots an electric water drives that other actors (other electric waters with other times /
    offset / Switch time, Light switches, Cave Crystals) write differently."""
    out = []
    for s, ds in sorted(palette_drivers(scene, col, cached).items()):
        if any(d[1] == "Electric water" for d in ds) and len({d[2] for d in ds}) > 1:
            out.append((s, [f"{lab} '{n}'" for n, lab, _sig, _et in ds]))
    return out


def drive_clash(scene, o, w, cached=False):
    """'' or why a placed electric water's light slot jumps: other actors write it differently."""
    d = el_drive(o, w)
    if not d:
        return ""
    me = drive_signature(o, w)
    col = object_level(scene, o)          # (its own level's actors, not the active level's)
    others = [f"{lab} '{n}'" for n, lab, sig, _et in palette_drivers(scene, col, cached).get(d - 1, ())
              if n != o.name and sig != me]
    if not others:
        return ""
    return (f"light slot {d - 1} is also driven by {_names(others)} with other settings: in game the one nearest the "
            "camera wins, the light jumps between them (same times / offset / Switch time, or another slot)")


def drive_warnings(scene, o, w, cached=False):
    """[text] of a placed electric water driving a light slot: other actors writing that slot differently (the one
    nearest the camera wins each frame: the light jumps between them), no Triggered slot effect on it."""
    d = el_drive(o, w)
    if not d:
        return []
    s = d - 1
    clash = drive_clash(scene, o, w, cached)
    out = [clash] if clash else []
    try:
        from .moods import level_func, effect_slots
        f = level_func(scene, object_level(scene, o))
        if not any(e.enabled and e.kind == "actor" and s in effect_slots(e) for e in (f.effects if f else ())):
            out.append(f"light slot {s}: the level's mood function has no Triggered slot effect on it (Moods tab): "
                       "nothing lights up")
    except Exception:
        pass
    return out


def depth_warnings(w, wade, swim, above=None):
    """[(text, red)] of these Wade / Swim depths with the template's liquid and waves. above: a placed one's linked
    VOL_ mesh's top over its surface (m; vol_top), None: the plane's box (its top is the surface)."""
    out = []
    if wade <= 0 and swim <= 0 and w.liquid not in ("LAVA", "DARK_ECO"):
        out.append(("Wade and Swim depth 0: Jak neither wades nor swims in it", False))
    if above is None and swim > 0 and max_height(w) >= swim:
        out.append((f"waves up to {max_height(w):.2f} m, Swim depth {swim:.2f} m: swimming on a crest Jak leaves the "
                    "volume (its top is the surface): lower Global scale, a deeper Swim depth, or link a VOL_ mesh",
                    False))
    elif above is not None and swim > 0 and max_height(w) >= swim + above:
        out.append((f"waves up to {max_height(w):.2f} m, Swim depth {swim:.2f} m: swimming on a crest Jak leaves the "
                    f"linked VOL_ mesh (its top {above:.2f} m over the surface): lower Global scale, a deeper Swim "
                    "depth, or a taller VOL_ mesh", False))
    if w.liquid in ("MUD", "TAR") and swim > 0:
        out.append((f"{label(w.liquid)}: the game's only lets Jak wade (Swim depth 0)", False))
    return out


class OG_OT_CaWaterDepth(bpy.types.Operator):
    """Give this placed water its own value (starting from the template's)"""
    bl_idname = "og.ca_water_depth"
    bl_label = "Own Value"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}
    key: StringProperty(options={"SKIP_SAVE"})
    clear: BoolProperty(options={"SKIP_SAVE"})
    value: StringProperty(options={"SKIP_SAVE"})       # (a text value: Turns on's Always on / On / off times)

    @classmethod
    def description(cls, ctx, props):
        if props.value:
            return dict((k, d) for k, _l, d in EL_MODES).get(props.value, "Set this placed water's own value")
        return ("Back to the template's value (its own one removed)" if props.clear
                else "Give this placed water its own value (starting from the template's)")

    def execute(self, ctx):
        from .custom_actors import _custom
        from .collections import actor_etype
        o = ctx.active_object
        a = _custom(actor_etype(o) or "") if o is not None else None
        hit = next(((k, at) for k, at, _l in PLACED_VALUES if k == self.key), None)
        if a is None or a.template != "water" or hit is None:
            return {"CANCELLED"}
        attr = hit[1]
        if self.clear:
            o.pop(self.key, None)
        elif self.value:
            o[self.key] = self.value
        else:
            v = _template_value(a.water, attr)
            if attr == "el_color":
                o[self.key] = [float(c) for c in v]
                o.id_properties_ui(self.key).update(subtype="COLOR", min=0.0, max=1.0, soft_min=0.0, soft_max=1.0)
            elif attr == "el_mode" or attr in _STR_ATTRS:
                o[self.key] = str(v)
            elif attr == "el_drive":
                o[self.key] = int(v)
            else:
                lo = EL_ON_MIN if attr == "el_on" else 0.0      # (On time: the code's shortest, as the template's)
                o[self.key] = max(lo, round(float(v), 4))
                rna = a.water.bl_rna.properties.get(attr) if attr else None
                hi = (10.0 if attr in ("wade", "swim") else min(float(rna.soft_max), 100.0) if rna is not None
                      else 2.0)
                o.id_properties_ui(self.key).update(min=lo, soft_min=lo, soft_max=hi, step=10,
                                                    precision=3 if attr in ("el_switch",) else 2)
        o.update_tag()
        return {"FINISHED"}


def draw_placed(l, o, a):
    """A placed Water actor's settings (Actor Settings > Water): its Wade / Swim depth (template's when unset) and
    the warnings with them."""
    w = a.water
    vol = linked_vol(o)                  # (a linked VOL_ mesh: its only volume, the plane's box isn't used)
    if is_scaled(o):
        _wrapped(l, scaled_warning(vol))
    c = l.column(align=True)
    for key, attr, lab in PLACED_DEPTHS:
        _own_row(c, o, w, key, attr, lab)
    if w.dive_floor:
        _own_row(c, o, w, *PLACED_FLOOR)
    wade, swim = placed_depths(o, w)
    for t, red in depth_warnings(w, wade, swim, vol_top(o, vol)):
        r = l.row(); r.alert = red
        r.label(text=t, icon="ERROR")
    for t in floor_warnings(o, w, vol):
        _wrapped(l, t)
    if w.liquid == "ELECTRIC":
        draw_placed_electric(l, o, w)
    g = l.column(); g.enabled = False; g.scale_y = 0.7
    if vol is not None:
        g.label(text="Liquid, waves: the template's", icon="INFO")
        g.label(text=f"Its volume: {vol.name} only (not the plane's box)", icon="BLANK1")
    else:
        g.label(text=f"Liquid, waves, Volume depth ({w.depth:g} m): the template's", icon="INFO")


def _wrapped(l, text, width=58):
    """A yellow warning (ERROR icon, not red) over a few short lines (the sidebar cuts long labels)."""
    import textwrap
    col = l.column(align=True); col.scale_y = 0.8
    for i, line in enumerate(textwrap.wrap(text, width)):
        col.label(text=line, icon="ERROR" if i == 0 else "BLANK1")


def _fmt(attr, v):
    """A placed setting's value as text (the template's / default one, greyed)."""
    if attr == "el_color":
        return " ".join(f"{c:g}" for c in v)
    if attr == "el_mode":
        return dict((k, lab) for k, lab, _d in EL_MODES).get(v, v)
    if attr in _STR_ATTRS:
        return v or "(none)"
    if attr == "el_drive":
        return f"slot {v - 1}" if v else "none"
    return f"{v:g}"


def _own_row(c, o, w, key, attr, lab):
    """A placed value: its own (editable, back to the template's) or the template's (greyed, give it its own;
    attr None: the mood threshold, its default)."""
    r = c.row(align=True)
    if key in o:
        if attr == "el_mode":
            cur = el_value(o, w, key, attr)
            r.label(text=f"{lab}:")
            for k, t, _d in EL_MODES:
                op = r.operator("og.ca_water_depth", text=t, depress=cur == k)
                op.key, op.value = key, k
        elif attr == "el_part":
            r.label(text=f"{lab}:")
            r.operator("og.ca_pick_part", text=el_value(o, w, key, attr) or "(none)", icon="PARTICLES").obj_key = key
        elif attr in EL_SOUND_LUMPS:
            r.label(text=f"{lab}:")
            r.operator("og.ca_pick_sound", text=el_value(o, w, key, attr) or "(none)", icon="SOUND").obj_key = key
        elif attr == "el_drive":
            from .moods import mood_slot_label
            r.label(text=f"{lab}:")
            op = r.operator("og.pick_mood_slot", text=mood_slot_label(bpy.context.scene, el_value(o, w, key, attr)),
                            icon="OUTLINER_OB_LIGHT")
            op.prop_key, op.drive = key, True
        else:
            r.prop(o, f'["{key}"]', text=lab)
            if attr == "el_on" and _num(o.get(key), EL_ON_MIN) < EL_ON_MIN:
                r.label(text=f"({EL_ON_MIN:g} used)")       # (an own On time set below the minimum before)
        op = r.operator("og.ca_water_depth", text="", icon="LOOP_BACK")
        op.key, op.clear = key, True
    else:
        s = r.row(align=True); s.enabled = False
        s.label(text=f"{lab}: {_fmt(attr, _template_value(w, attr))} ({'template' if attr else 'default'})")
        op = r.operator("og.ca_water_depth", text="", icon="GREASEPENCIL")
        op.key = key


def draw_placed_electric(l, o, w):
    """A placed electric water: its mood link (Follow a mood slot: the mood -> the water, only here: the level's
    mood; or Drive a light slot: the water -> the mood; not both), the follow threshold, else how it turns on and its
    times; its look, sparks and sounds (each its own or the template's)."""
    from .moods import mood_slot_label
    box = l.box()
    box.label(text="Electric water", icon="LIGHT_SUN")
    mb = box.box()
    mb.label(text="Mood link (one way or the other, not both):", icon="LINKED")
    f = el_follow(o)
    r = mb.row(align=True)
    r.label(text="Follow a mood slot:")
    r.operator("og.pick_mood_slot", text=mood_slot_label(bpy.context.scene, f), icon="LIGHT_SUN").prop_key = EL_FOLLOW
    cc = mb.column(align=True)
    if f:
        g = cc.row(); g.enabled = False
        g.label(text="Drive a light slot: none (it follows a slot: clear Follow first)")
    else:
        _own_row(cc, o, w, *EL_DRIVE)
    g = mb.column(); g.enabled = False; g.scale_y = 0.7
    d = el_drive(o, w)
    if f:
        g.label(text="Follow: the mood's slot turns the water on (mood -> water)", icon="INFO")
    elif d:
        g.label(text=f"Drive: the water lights slot {d - 1} with its on / off and Switch", icon="INFO")
        g.label(text="time (water -> mood): a Triggered slot effect on that slot", icon="BLANK1")
    else:
        g.label(text="Follow: the mood turns it on; Drive: it lights a mood slot", icon="INFO")
    for t in drive_warnings(bpy.context.scene, o, w, cached=True):
        r = mb.row()
        r.label(text=t, icon="ERROR")
    e = electric(o, w)
    c = box.column(align=True)
    if e["mode"] == "MOOD":
        _own_row(c, o, w, EL_THRESHOLD_KEY, None, "Mood threshold")
        g = box.column(); g.enabled = False; g.scale_y = 0.7
        g.label(text=f"On while palette slot {e['slot']} of the level's mood is", icon="INFO")
        g.label(text=f"stronger than {e['threshold']:g}: light an area with the same effect", icon="BLANK1")
        g.label(text="(mood function: Flicker, Pulse ...) and it turns on with it", icon="BLANK1")
    else:
        _own_row(c, o, w, EL_MODE_KEY, "el_mode", "Turns on")
        if el_value(o, w, EL_MODE_KEY, "el_mode") == "TIMED":
            for key, attr, lab in PLACED_EL:
                _own_row(c, o, w, key, attr, lab)
        g = box.column(); g.enabled = False; g.scale_y = 0.7
        g.label(text=("Always on; or follow a mood effect" if e["mode"] == "ALWAYS" else
                      f"On {e['on']:g} s, off {e['off']:g} s (every {e['period']:g} s)"), icon="INFO")
        if e["mode"] == "TIMED":
            g.label(text="(a mood Timed switch with these times + offset lights in step)", icon="BLANK1")
    c = box.column(align=True)
    for key, attr, lab in PLACED_EL_LOOK:
        _own_row(c, o, w, key, attr, lab)
    c = box.column(align=True)
    _own_row(c, o, w, EL_PART_KEY, "el_part", "Sparks")
    part = el_value(o, w, EL_PART_KEY, "el_part")
    if part:
        _own_row(c, o, w, *EL_RATE)
    c = box.column(align=True)
    c.label(text="Sounds:", icon="SPEAKER")
    for key, attr, lab in EL_SOUNDS:
        _own_row(c, o, w, key, attr, lab)
    why = electric_part_usable(bpy.context.scene, part) if EL_PART_KEY in o else ""
    if why:
        r = box.row()
        r.label(text=why, icon="ERROR")


# ── checks ─────────────────────────────────────────────────────────────────

def _identity_3x3(o):
    """No rotation / scale in the object's world matrix (the wave bones' grid and the code's wave positions assume
    none: only a translation)."""
    m = o.matrix_world.to_3x3()
    return all(abs(m[i][j] - (1.0 if i == j else 0.0)) < 1e-4 for i in range(3) for j in range(3))


def checks(scene, a):
    """[(text, red)] of a Water actor."""
    w = a.water
    out = []
    arm = a.armature
    o = water_mesh(a)
    if o is None or arm is None or not rig_bones(arm):
        out.append(("no water plane / wave rig yet: Generate Water Plane", True))
        return out
    if arm.data.bones.get(ROOT_BONE) is None or any(b.parent is None or b.parent.name != ROOT_BONE
                                                    for b in rig_bones(arm)):
        out.append(("the wave bones must be children of the 'root' bone (Generate Water Plane again)", True))
    from .custom_actors import export_tracks
    if not export_tracks(a):
        out.append(("no animation exported: the rig's 'idle' track (its rest pose) is missing or unticked "
                    "(Generate Water Plane again)", True))
    if 20 + sum(14 + (6 if abs(b.head_local.x) <= SMALL_TRANS and abs(b.head_local.y) <= SMALL_TRANS else 12)
                for b in rig_bones(arm)) > ANIM_FIXED:
        out.append(("too many wave bones for build-actor (bones over 32 m from the root take more room): "
                    "Generate Water Plane again", True))
    if a.origin != "ARMATURE":
        out.append(("Export origin should be the armature's position (the bones' grid is relative to it)", False))
    if not (_identity_3x3(arm) and _identity_3x3(o)):
        out.append(("Apply rotation / scale (Ctrl+A) to the water plane and rig: the waves are placed wrong", False))
    if not used_waves(w):
        out.append(("no wave (Waves 0, or no X / Z div): a flat surface", False))
    sx, sy = bone_spacing(a)
    sp = max(sx, sy)
    if sp > 0:
        short = [i + 1 for i, (s, L, d, v) in enumerate(wave_terms(w)) if L < 2 * sp - 1e-6]
        if short:
            out.append((f"wave(s) {', '.join(map(str, short))} shorter than 2 bone spacings ({2 * sp:.1f} m): they show "
                        "coarser (finer Wave resolution, a smaller plane, or longer waves)", False))
    if w.direction in ("CENTER_IN", "CENTER_OUT") and w.center is None:
        out.append(("Center in / out without a center: the plane's origin is used (Add Center)", False))
    if w.fade_end <= w.fade_start:
        out.append(("Fade end should be past Fade start (the waves stop at Fade start)", False))
    out += depth_warnings(w, w.wade, w.swim)
    out += [(t, False) for t in floor_warnings(None, w)]
    if not transparent(w.liquid) and any(material_blended(m) for m in o.data.materials):
        out.append((f"{label(w.liquid)} is drawn opaque (the normal bucket, not the water one) but the plane's "
                    "material is alpha blended (Alpha linked or below 1): make it opaque, or it sorts wrong with "
                    "what's behind it", False))
    if w.liquid == "ELECTRIC":
        out += electric_warnings(a, scene)
    if o.get(SIG_KEY) and edited(o):
        out.append(("plane edited since generated: fine (its weights stay; Generate again asks before replacing it)",
                    False))
    return out


# ── operators ──────────────────────────────────────────────────────────────

def _active_water(ctx):
    from .custom_actors import active
    a = active(ctx.scene)
    return a if a is not None and a.template == "water" and a.collection is not None else None


def _in_view_layer(lc, coll):
    """coll is under layer collection lc with nothing on the way excluded (objects linked into it are in the view
    layer)."""
    if lc.collection == coll:
        return not lc.exclude
    return any(not ch.exclude and _in_view_layer(ch, coll) for ch in lc.children)


class OG_OT_CaWaterPlane(bpy.types.Operator):
    """Generate the water plane (a grid of Size / Mesh resolution), its wave rig (a root and a regular grid of bones
    over the plane, Wave resolution) and the weights (each vertex: the 3 bones around it). Your material stays; an
    edited plane is only replaced if you say so"""
    bl_idname = "og.ca_water_plane"
    bl_label = "Generate Water Plane"
    bl_options = {"REGISTER", "UNDO"}
    mesh_mode: EnumProperty(name="Your edited plane", items=MESH_MODES, default="KEEP")

    @classmethod
    def poll(cls, ctx):
        return _active_water(ctx) is not None

    def invoke(self, ctx, event):
        a = _active_water(ctx)
        o = water_mesh(a) if a is not None else None
        if o is not None and (edited(o) or not o.get(SIG_KEY)):
            return ctx.window_manager.invoke_props_dialog(self, title="The water plane was edited")
        self.mesh_mode = "REPLACE"
        return self.execute(ctx)

    def draw(self, ctx):
        self.layout.label(text="Its mesh changed since it was generated:", icon="QUESTION")
        self.layout.prop(self, "mesh_mode", expand=True)

    def _problem(self, ctx, a):
        """Why the plane / rig can't be made ('' none): checked before anything changes."""
        from .custom_actors import sub
        o = water_mesh(a)
        arm = a.armature if a.armature is not None and a.armature.type == "ARMATURE" else None
        vl = ctx.view_layer
        for x in (o, arm, arm.data if arm is not None else None, o.data if o is not None else None):
            if x is not None and x.library is not None:
                return f"'{x.name}' is linked from another .blend: make it local"
        if arm is not None:
            if vl.objects.get(arm.name) is None:
                return f"'{arm.name}' isn't in this view layer (its collection is excluded): include it"
        else:
            # (the new rig goes into the actor's Model collection, or the actor's collection when it has none)
            home = sub(a, "Model") or a.collection
            if home is None or not _in_view_layer(vl.layer_collection, home):
                return (f"'{home.name if home is not None else a.name}' isn't in this view layer (excluded): include "
                        "it")
        return ""

    def execute(self, ctx):
        a = _active_water(ctx)
        if a is None:
            return {"CANCELLED"}
        why = self._problem(ctx, a)
        if why:
            self.report({"ERROR"}, why)
            return {"CANCELLED"}
        try:
            return self._generate(ctx, a)
        except Exception as e:
            # (FINISHED: the undo step is kept, Ctrl+Z goes back to before the partial change)
            self.report({"ERROR"}, f"Generate Water Plane failed: {e} (Ctrl+Z undoes what it changed)")
            return {"FINISHED"}

    def _generate(self, ctx, a):
        from .custom_actors import sub, clean
        if ctx.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        w = a.water
        n = clean(a.name) or "water"
        model = sub(a, "Model", True)
        o = water_mesh(a)
        arm = a.armature if a.armature is not None and a.armature.type == "ARMATURE" else None
        keep = o is not None and self.mesh_mode == "KEEP" and (edited(o) or not o.get(SIG_KEY))
        vl = ctx.view_layer
        # the armature: the actor's (its bones made again), else a new one at the 3D cursor
        if arm is None:
            arm = bpy.data.objects.new(f"{n}-rig", bpy.data.armatures.new(f"{n}-rig"))
            model.objects.link(arm)
            arm.location = o.matrix_world.translation.copy() if o is not None else ctx.scene.cursor.location.copy()
        arm[WATER_KEY] = True
        arm.show_in_front = True
        vl.update()
        if vl.objects.get(arm.name) is None:
            raise RuntimeError(f"'{arm.name}' isn't in this view layer (its collection is excluded): include it")
        # the plane
        if keep:
            x0, x1, y0, y1 = _rest_bounds(o, arm)
        else:
            me = grid_mesh(f"{n}-water", w.size_x, w.size_y, w.mesh_res)
            x0, x1, y0, y1 = -w.size_x / 2, w.size_x / 2, -w.size_y / 2, w.size_y / 2
            if o is None:
                o = bpy.data.objects.new(f"{n}-water", me)
                model.objects.link(o)
            else:
                old = o.data
                for m in old.materials:                   # (the user's material stays)
                    me.materials.append(m)
                o.data = me
                if old.users == 0:
                    bpy.data.meshes.remove(old)
            o.parent = arm
            o.parent_type = "OBJECT"
            o.matrix_parent_inverse.identity()
            o.matrix_basis.identity()
            o[SIG_KEY] = mesh_sig(o.data)
        o[WATER_KEY] = True
        set_default_material(o, w.liquid, refl=w.reflection)
        # the rig: root + the bone grid (bones pointing up, no roll: identity joints once exported)
        xs, ys, used = bone_grid(x0, x1, y0, y1, w.wave_res)
        prev = vl.objects.active
        hid = (arm.hide_get(view_layer=vl), arm.hide_viewport)
        arm.hide_set(False, view_layer=vl)
        arm.hide_viewport = False
        vl.objects.active = arm
        try:
            bpy.ops.object.mode_set(mode="EDIT")
            eb = arm.data.edit_bones
            for b in list(eb):
                eb.remove(b)
            r = eb.new(ROOT_BONE)
            r.head, r.tail, r.roll = (0, 0, 0), (0, 0, 0.3), 0.0
            for j, y in enumerate(ys):
                for i, x in enumerate(xs):
                    b = eb.new(bone_name(i, j))
                    b.head, b.tail, b.roll = (x, y, 0.0), (x, y, 0.3), 0.0
                    b.parent = r
            bpy.ops.object.mode_set(mode="OBJECT")
        except RuntimeError as e:
            raise RuntimeError(f"couldn't edit '{arm.name}'s bones: {e}")
        finally:
            if arm.mode != "OBJECT":
                try:
                    bpy.ops.object.mode_set(mode="OBJECT")
                except RuntimeError:
                    pass
            arm.hide_viewport = hid[1]
            arm.hide_set(hid[0], view_layer=vl)
            vl.objects.active = prev if prev is not None else arm
        # the weights: barycentric in the bone triangle of each vertex (in the armature's space)
        o.vertex_groups.clear()
        groups = {}
        mw = arm.matrix_world.inverted() @ o.matrix_world
        for v in o.data.vertices:
            p = mw @ v.co
            for bn, wt in bary_weights(p.x, p.y, xs, ys):
                g = groups.get(bn)
                if g is None:
                    g = groups[bn] = o.vertex_groups.new(name=bn)
                g.add([v.index], wt, "REPLACE")
        mod = next((m for m in o.modifiers if m.type == "ARMATURE"), None) or o.modifiers.new("Armature", "ARMATURE")
        mod.object = arm
        rest_track(arm, n)
        a.armature = arm
        a.origin = "ARMATURE"
        w.show_plane = False                              # (its fold closes: the plane is made)
        try:
            from .custom_actors import sync_anims, bump
            sync_anims(a)
            bump()
        except Exception:
            pass
        self.report({"INFO"}, f"Water plane: {len(o.data.vertices)} vertices, {len(xs)} x {len(ys)} wave bones "
                              f"({used:.2f} m apart)" + (" (your mesh kept)" if keep else ""))
        return {"FINISHED"}


class OG_OT_CaWaterReset(bpy.types.Operator):
    """The liquid's vanilla wave settings, depths and fade again"""
    bl_idname = "og.ca_water_reset"
    bl_label = "Reset Waves"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        a = _active_water(ctx)
        if a is None:
            return {"CANCELLED"}
        apply_preset(a.water)
        _bump()
        return {"FINISHED"}


class OG_OT_CaWaterFloorAuto(bpy.types.Operator):
    """Floor depth back to automatic: Volume depth - 0.5 m (follows it)"""
    bl_idname = "og.ca_water_floor_auto"
    bl_label = "Automatic Floor Depth"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    def execute(self, ctx):
        a = _active_water(ctx)
        if a is None:
            return {"CANCELLED"}
        a.water.floor_own = -1.0
        _bump()
        return {"FINISHED"}


class OG_OT_CaWaterCenter(bpy.types.Operator):
    """Add the waves' center (an empty at the plane's origin; move it where the rings start / end)"""
    bl_idname = "og.ca_water_center"
    bl_label = "Add Center"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        from .custom_actors import clean, origin_point
        a = _active_water(ctx)
        if a is None:
            return {"CANCELLED"}
        e = bpy.data.objects.new(f"{clean(a.name) or 'water'}-wave-center", None)
        e.empty_display_type = "SINGLE_ARROW"
        e.empty_display_size = 2.0
        e.location = origin_point(a)
        a.collection.objects.link(e)
        a.water.center = e
        return {"FINISHED"}


def ensure_template(a):
    """A water actor's settings start from its liquid's preset (new actor / template switched to Water)."""
    if a.template == "water" and len(a.water.waves) < MAX_WAVES:
        apply_preset(a.water)


# ── panel ──────────────────────────────────────────────────────────────────

def draw(l, a):
    """The Water panel's body (custom_actors.OG_PT_CaWater)."""
    w = a.water
    l.prop(w, "liquid")
    box = l.box()
    box.prop(w, "show_plane", icon="TRIA_DOWN" if w.show_plane else "TRIA_RIGHT", emboss=False)
    if w.show_plane:
        draw_plane(box, a)
    if w.liquid == "ELECTRIC":
        draw_electric(l, a)
    box = l.box()
    box.label(text="Jak in it", icon="MOD_FLUIDSIM")
    c = box.column(align=True)
    c.prop(w, "wade"); c.prop(w, "swim"); c.prop(w, "depth")
    box.prop(w, "dive_floor")
    if w.dive_floor:
        r = box.row(align=True)
        r.prop(w, "floor_depth")
        if w.floor_own > 0:
            r.operator("og.ca_water_floor_auto", text="", icon="LOOP_BACK")
        g = box.column(); g.enabled = False; g.scale_y = 0.7
        g.label(text="A flat floor this far under the placed height" + ("" if w.floor_own > 0 else
                     " (Volume depth - 0.5 m)"), icon="INFO")
        for t in floor_warnings(None, w):
            _wrapped(box, t)
    draw_waves(l, w)
    g = l.column(); g.enabled = False; g.scale_y = 0.7
    g.label(text="Placed: Jak wades / swims at the waves' height; link it as", icon="INFO")
    g.label(text="a floater's water (water-actor: Rigid body, ogre-step ...)", icon="BLANK1")
    g.label(text="Its volume: the plane, Volume depth deep (a placed one with", icon="BLANK1")
    g.label(text="a linked VOL_ mesh: only that mesh)", icon="BLANK1")
    g.label(text="Wade / Swim / Floor depth: a placed one can have its own (Water Settings)", icon="BLANK1")


def draw_electric(l, a):
    """The Electric water fold (liquid Electric water; under Plane): when it is on, its colour, sparks and sounds."""
    w = a.water
    box = l.box()
    box.prop(w, "show_electric", icon="TRIA_DOWN" if w.show_electric else "TRIA_RIGHT", emboss=False)
    if not w.show_electric:
        return
    box.row().prop(w, "el_mode", expand=True)
    if w.el_mode == "TIMED":
        c = box.column(align=True)
        c.prop(w, "el_on"); c.prop(w, "el_off"); c.prop(w, "el_delay")
    c = box.column(align=True)
    c.prop(w, "el_color"); c.prop(w, "el_glow"); c.prop(w, "el_switch")
    r = box.row(align=True)
    r.label(text="Sparks")
    r.operator("og.ca_pick_part", text=w.el_part or "(none)", icon="PARTICLES").prop = "water.el_part"
    if w.el_part:
        box.prop(w, "el_rate")
    c = box.column(align=True)
    c.label(text="Sounds:", icon="SPEAKER")
    for _k, attr, lab in EL_SOUNDS:
        r = c.row(align=True)
        r.label(text=lab)
        r.operator("og.ca_pick_sound", text=getattr(w, attr) or "(none)", icon="SOUND").prop = f"water.{attr}"
    from .moods import mood_slot_label
    r = box.row(align=True)
    r.label(text="Drive a light slot")
    op = r.operator("og.pick_mood_slot", text=mood_slot_label(bpy.context.scene, w.el_drive), icon="OUTLINER_OB_LIGHT")
    op.ca_prop, op.drive = "water.el_drive", True
    for t, red in electric_warnings(a):
        r = box.row(); r.alert = red
        r.label(text=t, icon="ERROR")
    g = box.column(); g.enabled = False; g.scale_y = 0.7
    g.label(text="It shocks Jak while on (the game's 'drown hit: hurts; at the", icon="INFO")
    g.label(text="last hit point he drowns). Drive a light slot: it sets that", icon="BLANK1")
    g.label(text="palette slot on / off with it (a mood Triggered slot effect)", icon="BLANK1")
    g.label(text="Placed (Water Settings): any of these its own, or follow", icon="BLANK1")
    g.label(text="a mood slot instead of driving one (the other direction)", icon="BLANK1")


def electric_part_usable(scene, g):
    """'' when the particle group g can be launched by the generated code, else why not: this .blend's group, an
    always loaded game group, a level particle file's (loaded with the level), or a game group copied into the
    level's code (Game particles: Copy, the default)."""
    if not g:
        return ""
    if g in getattr(scene, "og_part_groups", {}):
        return ""
    if not g.startswith("group-"):
        return f"'{g}' isn't a particle group (group-...) nor one of this .blend's"
    from .custom_actors import GAME_PARTS, part_file
    if g in GAME_PARTS or part_file(g):
        return ""
    try:
        from .export.particles_export import copy_mode
        if not copy_mode(scene):
            return (f"'{g}' (a game level's group) needs Game particles: Copy (Developer Tools) to be copied into "
                    "the level: no sparks")
    except Exception:
        pass
    return ""


def electric_warnings(a, scene=None):
    """[(text, red)] of an electric water's settings."""
    w = a.water
    out = []
    why = electric_part_usable(scene or bpy.context.scene, w.el_part)
    if why:
        out.append((why, False))
    if w.el_mode == "TIMED" and w.el_off <= 0:
        out.append(("Off time 0: always on", False))
    try:
        from .custom_actors import clean
        et = clean(a.name)
        for s, ds in sorted(palette_drivers(scene or bpy.context.scene, None, cached=True).items()):
            if any(d[3] == et for d in ds) and any(d[1] == "Electric water" for d in ds) and len({d[2] for d in ds}) > 1:
                out.append((f"light slot {s} is driven differently by {_names([f'{d[1]} {d[0]!r}' for d in ds])}: "
                            "in game the one nearest the camera wins (same times / offset / Switch time, or another "
                            "slot)", False))
    except Exception:
        pass
    return out


def draw_plane(box, a):
    """The Plane fold: size, resolutions, Reflection, Generate Water Plane and its notes."""
    w = a.water
    c = box.column(align=True)
    c.prop(w, "size_x"); c.prop(w, "size_y")
    c = box.column(align=True)
    c.prop(w, "mesh_res"); c.prop(w, "wave_res")
    if w.liquid in ENV_LIQUIDS:
        box.prop(w, "reflection", slider=True)
    box.operator("og.ca_water_plane", icon="MOD_OCEAN")
    o = water_mesh(a)
    g = box.column(); g.enabled = False; g.scale_y = 0.7
    bs = rig_bones(a.armature)
    if o is not None and bs:
        sx, sy = bone_spacing(a)
        g.label(text=f"{len(o.data.vertices)} vertices, {len(bs)} wave bones ({max(sx, sy):.2f} m apart)", icon="INFO")
    g.label(text="Delete the faces you don't need in Edit Mode (the bones stay)", icon="BLANK1")
    g.label(text="Its material: the liquid's default (change it freely);", icon="BLANK1")
    m = o.data.materials[0] if o is not None and len(o.data.materials) else None
    src = (m.get(MAT_KEY + "_src") or "") if is_default_material(m) else ""
    if src:
        what = {"": "colour", "env": "reflection", "metal": "reflect mask"}
        parts = [x.split("=", 2) for x in src.split("|")]
        g.label(text="  textures: " + ", ".join(f"{what.get(p[0], p[0])} {p[1]}" for p in parts if len(p) == 3),
                icon="BLANK1")
    if w.liquid in ENV_LIQUIDS:
        g.label(text="It reflects: a Metallic texture (its blue: how much) + a", icon="BLANK1")
        g.label(text="Specular Tint texture (what: an environment map). In game", icon="BLANK1")
        g.label(text="the metallic map's blue replaces the colour's alpha (~blue / 2):", icon="BLANK1")
        g.label(text="water that opaque, dark eco opaque (only its reflection)", icon="BLANK1")
    g.label(text="(game textures: decompile with textures; else textures/water in", icon="BLANK1")
    g.label(text="the add-on's folder, see its README.txt; else generated)", icon="BLANK1")


def draw_waves(l, w):
    """The Wave settings fold."""
    box = l.box()
    r = box.row(align=True)
    r.prop(w, "show_waves", icon="TRIA_DOWN" if w.show_waves else "TRIA_RIGHT", emboss=False)
    r.operator("og.ca_water_reset", text="", icon="LOOP_BACK")
    if w.show_waves:
        c = box.column(align=True)
        c.prop(w, "global_scale"); c.prop(w, "cell"); c.prop(w, "wave_count")
        if len(w.waves) < MAX_WAVES:
            box.label(text="Reset Waves (the arrow) to set its waves", icon="ERROR")
        else:
            terms = wave_terms(w)
            radial = _radial(w)
            rings = ring_offsets(w)
            k = 0
            for i, wv in enumerate(list(w.waves)[:w.wave_count]):
                r = box.row(align=True)
                r.label(text=f"{i + 1}")
                r.prop(wv, "scale", text="")
                r.prop(wv, "xdiv", text="X")
                r.prop(wv, "zdiv", text="Z")
                if w.direction == "RANDOM":
                    r.prop(wv, "speed", text="")
                if (wv.xdiv or wv.zdiv) and wv.scale > 0 and k < len(terms):
                    s, L, d, v = terms[k]
                    off = math.hypot(*rings[k])
                    k += 1
                    g = box.row(); g.enabled = False; g.scale_y = 0.6
                    txt = f"    {L:.1f} m long, {s / 128 * w.global_scale:.2f} m high"
                    if not radial:
                        txt += f", {v:.1f} m/s toward {math.degrees(math.atan2(-d[1], d[0])) % 360:.0f} deg"
                    else:
                        txt += f", rings {'in' if w.direction == 'CENTER_IN' else 'out'} {abs(v):.1f} m/s"
                        if off > 0.005:
                            txt += f", {off:.1f} m off center"
                    g.label(text=txt)
        c = box.column(align=True)
        c.prop(w, "direction")
        if w.direction == "ANGLE":
            c.prop(w, "angle"); c.prop(w, "speed"); c.prop(w, "spread")
        elif w.direction != "RANDOM":
            r = c.row(align=True)
            r.prop(w, "center")
            r.operator("og.ca_water_center", text="", icon="EMPTY_SINGLE_ARROW")
            c.prop(w, "speed"); c.prop(w, "irregular", slider=True)
        c.prop(w, "push")
        c = box.column(align=True)
        c.prop(w, "fade_start"); c.prop(w, "fade_end")
        box.prop(w, "pulse")
        g = box.column(); g.enabled = False; g.scale_y = 0.7
        g.label(text=f"Highest: {max_height(w):.2f} m (the game's ripple waves; up / down only)", icon="INFO")


CLASSES = (OGCaWave, OGCaWater)
OPERATORS = (OG_OT_CaWaterPlane, OG_OT_CaWaterReset, OG_OT_CaWaterCenter, OG_OT_CaWaterDepth, OG_OT_CaWaterFloorAuto)
