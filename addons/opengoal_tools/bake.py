# ---------------------------------------------------------------------------
# bake.py — OpenGOAL Level Tools
# Light baking into vertex colours, with the level's bake options
# (Collection.og_bake on the level collection):
#   - Emit: emissive materials get a second (Emit) pass, screen-blended on top
#     (1 - (1 - light) * (1 - strength * emit)), so it can only brighten.
#   - Light curve: an RGB Curves mapping (kept in a hidden node group per
#     level, drawn with Blender's curve widget) + factor. Jak 1 shows < 0.25 as
#     black and > 0.75 as over-lit; the presets help fit the bake to that.
#   - Vertex / Face corner: which domain the next bake writes.
#   - Auto blur: averages neighbouring colours (Strength, Passes); with Keep
#     sharp edges, corners across the mesh's sharp edges (marked sharp,
#     flat-shaded faces, Auto Smooth modifier; Auto sharp: also edges sharper
#     than the angle) aren't
#     mixed, so face-corner bakes keep their clean edges.
#   - Curve presets: built-ins + your own (saved in the .blend, on the scene).
#   - Alpha: the bake writes alpha 1.0, so as the last step the alpha of the
#     user's ALPHA colour layer (ALPHA_SUNRISE ... per time of day, else
#     ALPHA) is copied into every baked layer (any domain).
#   - Light passes unplug the materials' Color Attribute nodes (they read a
#     colour layer: black colour = black surface, alpha 0 = see-through
#     surface, both bake black). The emit pass gets the colour back, not alpha.
#     Option "Ignore vertex colours in materials" (on by default).
#   - Time of day: one light pass per enabled time into _SUNRISE ... _GREENSUN
#     (the level builder's names), each with only its own light collection
#     rendering and its own world; emit / curve / blur apply to every time.
# Each pass is one Blender bake job (UI stays responsive); the modal Bake
# operator starts the next pass / the post-processing once that pass's
# object_bake_complete event came, the job is gone and data writes are allowed
# again; the emit pass only renders the emissive meshes. A status line under the Bake button shows each step / errors. Post-processing works
# on whole attribute arrays (numpy). Values are the stored (sRGB) bytes, the
# ones Blender shows / paints.
# ---------------------------------------------------------------------------
from __future__ import annotations

from .collections import select_only
from .export.paths import log
import math
import numpy as np
import bpy
from mathutils import Vector
from . import palette as _palette

BAKE_ATTR = "BakedLight"
_EMIT_ATTR = "_og_bake_emit"

_LIN = [(0.0, 0.0), (1.0, 1.0)]
_PRESETS = {
    # [R, G, B, combined] curve points (built-ins only shape the combined curve)
    "LINEAR":   [_LIN, _LIN, _LIN, _LIN],
    "JAK":      [_LIN, _LIN, _LIN, [(0.0, 0.25), (0.35, 0.4), (0.75, 0.72), (1.0, 0.9)]],
    "JAK_FULL": [_LIN, _LIN, _LIN, [(0.0, 0.25), (0.35, 0.45), (0.75, 0.78), (1.0, 1.0)]],
    "SOFT":     [_LIN, _LIN, _LIN, [(0.0, 0.1), (0.5, 0.5), (1.0, 0.9)]],
    "CONTRAST": [_LIN, _LIN, _LIN, [(0.0, 0.0), (0.25, 0.18), (0.75, 0.82), (1.0, 1.0)]],
}
_BUILTIN_ITEMS = [
    ("JAK", "Fit 0.25-0.75", "Lifts darks above 0.25 and eases highlights, keeping bright spots over 0.75"),
    ("JAK_FULL", "Fit 0.25-1.0", "Lifts darks above 0.25, brights go up to 1.0"),
    ("SOFT", "Soft", "Slightly flatter"),
    ("CONTRAST", "Contrast", "Darker darks, brighter brights"),
    ("LINEAR", "Linear", "No change (edit the curve yourself)"),
]
_USER = "USER:"   # enum ids of saved presets
_FIXED_IDS = {"JAK_FULL": 1000, "CUSTOM": 1001}


def _preset_id(ident, builtins):
    """A preset's saved number: built-ins by their place among the built-ins (a fixed list), JAK_FULL /
    Custom fixed, saved presets from their name (numbers by position repointed levels when a preset was
    saved / removed)."""
    if ident in _FIXED_IDS:
        return _FIXED_IDS[ident]
    if ident.startswith(_USER):
        import zlib
        return 2000 + (zlib.crc32(ident.encode("utf-8")) & 0x0fffffff)
    return builtins.index(ident) if ident in builtins else 0


_PRESETS_KEY = "og_bake_curve_presets"


def user_presets() -> dict:
    """Saved curves {name: [R, G, B, C points]}, kept in this .blend (on the scene)."""
    import json
    try:
        return json.loads(bpy.context.scene.get(_PRESETS_KEY, "{}"))
    except Exception:
        return {}


def _save_user_presets(d):
    import json
    bpy.context.scene[_PRESETS_KEY] = json.dumps(d)


_ITEMS: list = []


def _preset_items(self, ctx):
    items = list(_BUILTIN_ITEMS)
    items += [(_USER + n, n, "Saved curve") for n in sorted(user_presets())]
    items.append(("CUSTOM", "Custom", "Your own curve (choosing a preset overwrites it)"))
    # .blends save the number: added built-ins get their own (others keep theirs)
    builtins = [a for a, _b, _c in _BUILTIN_ITEMS if a not in _FIXED_IDS]
    _ITEMS[:] = [(a, b, c, _preset_id(a, builtins)) for a, b, c in items]
    return _ITEMS


@bpy.app.handlers.persistent
def _migrate_presets(*_args):
    """Files saved before stable preset numbers: saved presets and Custom were numbered by position after
    the built-ins: turned into their stable numbers (once per file)."""
    for sc in bpy.data.scenes:
        if sc.get("og_bake_ids"):
            continue
        try:
            names = sorted(json_loads(sc.get(_PRESETS_KEY, "{}")))
        except Exception:
            names = []
        builtins = [a for a, _b, _c in _BUILTIN_ITEMS if a not in ("JAK_FULL",)]
        old = builtins + [_USER + n for n in names] + ["CUSTOM"]
        for col in bpy.data.collections:
            st = getattr(col, "og_bake", None)
            raw = st.get("curve_preset") if st is not None else None
            if isinstance(raw, int) and len(builtins) <= raw < len(old):
                st["curve_preset"] = _preset_id(old[raw], [a for a in builtins if a != "CUSTOM"])
        sc["og_bake_ids"] = 1


def json_loads(t):
    import json
    return json.loads(t) if isinstance(t, str) else {}


def preset_points(preset):
    if preset in _PRESETS:
        return _PRESETS[preset]
    if preset.startswith(_USER):
        return user_presets().get(preset[len(_USER):])
    return None


def mapping_points(m):
    return [[list(p.location) for p in m.curves[ci].points] for ci in range(4)]


# ── settings ────────────────────────────────────────────────────────────────

def curve_group(level_col, create=False):
    name = f"OG Bake Curve {level_col.name}"
    ng = bpy.data.node_groups.get(name)
    if ng is None and create:
        ng = bpy.data.node_groups.new(name, "ShaderNodeTree")
        ng.use_fake_user = True
        ng.nodes.new("ShaderNodeRGBCurve")
        _apply_preset(ng, level_col.og_bake.curve_preset)
    return ng


def curve_mapping(level_col, create=False):
    ng = curve_group(level_col, create)
    if ng is None:
        return None
    node = next((n for n in ng.nodes if n.bl_idname == "ShaderNodeRGBCurve"), None)
    return node.mapping if node else None


def _apply_preset(ng, preset):
    pts = preset_points(preset)
    if pts is None:
        return
    node = next(n for n in ng.nodes if n.bl_idname == "ShaderNodeRGBCurve")
    m = node.mapping
    for ci in range(4):
        c = m.curves[ci]
        want = pts[ci]
        while len(c.points) > len(want):
            c.points.remove(c.points[-1])
        while len(c.points) < len(want):
            c.points.new(0.5, 0.5)
        for p, (x, y) in zip(c.points, want):
            p.location = (x, y)
    m.update()


def _preset_update(self, ctx):
    col = self.id_data
    ng = curve_group(col)
    if ng is not None:
        _apply_preset(ng, self.curve_preset)


# Time of day: the 8 colour attributes the level builder reads (jak-project
# d04ac9d; a missing one uses the closest time, none at all COLOR_0).
# (key, attribute, label, default world colour, world strength, sun elevation deg,
#  sun colour, sun strength). The default sun crosses the sky along Blender Y:
#  morning light travels toward +Y, evening light toward -Y (+Y in game).
TIMES = (
    ("sunrise",   "_SUNRISE",   "Sunrise",   (1.0, 0.62, 0.42), 0.3,   8.0, (1.0, 0.62, 0.38), 0.6),
    ("morning",   "_MORNING",   "Morning",   (0.72, 0.82, 1.0), 0.4,  35.0, (1.0, 0.92, 0.8), 0.7),
    ("noon",      "_NOON",      "Noon",      (0.8, 0.9, 1.0),   0.5,  75.0, (1.0, 1.0, 0.95), 0.8),
    ("afternoon", "_AFTERNOON", "Afternoon", (0.9, 0.86, 0.8),  0.4,  35.0, (1.0, 0.9, 0.75), 0.7),
    ("sunset",    "_SUNSET",    "Sunset",    (1.0, 0.5, 0.32),  0.3,   8.0, (1.0, 0.5, 0.25), 0.5),
    ("twilight",  "_TWILIGHT",  "Twilight",  (0.42, 0.42, 0.72), 0.2,  3.0, (0.7, 0.55, 0.9), 0.3),
    ("evening",   "_EVENING",   "Evening",   (0.14, 0.18, 0.36), 0.15, 35.0, (0.55, 0.65, 1.0), 0.3),
    ("greensun",  "_GREENSUN",  "Green Sun", (0.42, 0.9, 0.55), 0.2,  45.0, (0.55, 1.0, 0.6), 0.4),
)
# which way the light travels (horizontally): +1 toward +Y (morning side), -1 toward -Y
_SUN_SIDE = {"sunrise": 1, "morning": 1, "noon": 1, "afternoon": -1, "sunset": -1,
             "twilight": -1, "evening": -1, "greensun": 1}
TOD_ATTRS = tuple(t[1] for t in TIMES)
_ATTR_KEY = {t[1]: t[0] for t in TIMES}
# moods whose function picks a fixed time (update-mood-quick): time of day doesn't change in game
FIXED_TIME_MOODS = {"jungleb", "maincave", "darkcave", "robocave", "lavatube", "citadel"}
PARTLY_FIXED_MOODS = {"ogre", "finalboss"}


class OGTodTime(bpy.types.PropertyGroup):
    enabled: bpy.props.BoolProperty(name="Bake", default=True, description="Bake this time of day")
    lights: bpy.props.PointerProperty(type=bpy.types.Collection, name="Lights",
                                      description="Lights only used for this time (other times' collections are "
                                                  "off while it bakes; lights outside them light every time)")
    world: bpy.props.PointerProperty(type=bpy.types.World, name="World",
                                     description="World (environment) used while this time bakes")
    frame: bpy.props.IntProperty(name="Time frame", default=1,
                                 description="Animation frame this time bakes at (Set time frame per time of day): "
                                             "keyframe lights, meshes, emission ... to change them per time")
    show: bpy.props.BoolProperty(name="Show", default=True)
    apply_effects: bpy.props.BoolProperty(
        name="Apply effects after bake", default=True,
        description="Run the meshes' Effects After Bake on this time's layer (off: e.g. a slot a mood effect lights "
                    "on its own). An effect's Overwrite time of day decides for itself")
    ignore_curve: bpy.props.BoolProperty(
        name="Ignore curve", default=False,
        description="Bake options' curve is not applied to this time's layer (e.g. a slot holding only a lamp's "
                    "light for a mood effect). Match level lighting skips it there too")


def tod_times(settings):
    """[(key, attr, label, OGTodTime)] for the 8 times."""
    return [(k, a, l, getattr(settings, "tod_" + k)) for k, a, l, *_ in TIMES]


# (plain functions: the property annotations are evaluated where lambdas
# don't see this module's names)
def _palette_time_update(self, ctx):
    _palette.time_update(self, ctx)


def _fixes_update(self, ctx):
    _palette.fixes_update(self, ctx)


class OGBakeSettings(bpy.types.PropertyGroup):
    emit_strength: bpy.props.FloatProperty(
        name="Emit strength", default=1.0, min=0.0, soft_max=1.0,
        description="How much emissive materials brighten the bake (screen blend). 0 = no emit pass")
    use_curve: bpy.props.BoolProperty(
        name="Light curve", default=False,
        description="Remap the baked light with a curve (Jak 1: < 0.25 shows black, > 0.75 over-lit)")
    curve_preset: bpy.props.EnumProperty(name="Preset", items=_preset_items, update=_preset_update)
    curve_factor: bpy.props.FloatProperty(name="Factor", default=1.0, min=0.0, max=1.0, subtype="FACTOR",
                                          description="How much the curve affects the result")
    domain: bpy.props.EnumProperty(
        name="Bake to", default="CORNER",
        items=(("CORNER", "Face Corner", "Clean edges where the model is sharp"),
               ("POINT", "Vertex", "Smoother, no hard edges")),
        description="Domain of the next bake (existing bakes aren't changed)")
    color_depth: bpy.props.EnumProperty(
        name="Color Depth", default="8",
        items=(("8", "8 bit", "Colours as baked (256 levels per channel)"),
               ("6", "6 bit", "64 levels per channel"),
               ("5", "5 bit", "32 levels per channel"),
               ("4", "4 bit", "16 levels per channel")),
        description="Levels per colour channel in the exported level GLB (the bake isn't changed). Fewer levels make "
                    "the GLB smaller with Draco compression, but can show banding. Color Quantisation's preview "
                    "uses it too")
    auto_save: bpy.props.BoolProperty(
        name="Auto save before bake", default=False,
        description="Save the .blend before the bake changes anything (baking large files can crash Blender)")
    use_blur: bpy.props.BoolProperty(name="Auto blur", default=False,
                                     description="Smooth the bake by averaging neighbouring colours")
    blur_strength: bpy.props.FloatProperty(name="Strength", default=0.5, min=0.0, max=1.0, subtype="FACTOR")
    blur_passes: bpy.props.IntProperty(name="Passes", default=2, min=1, max=50)
    blur_keep_sharp: bpy.props.BoolProperty(name="Keep sharp edges", default=True,
                                            description="Don't mix across the mesh's sharp edges (marked sharp, or flat-shaded faces)")
    blur_auto_sharp: bpy.props.BoolProperty(name="Auto sharp", default=False,
                                            description="Also treat edges sharper than the angle as sharp")
    blur_angle: bpy.props.FloatProperty(name="Angle", default=math.radians(30.0), min=0.0, max=math.pi,
                                        subtype="ANGLE")
    ignore_vertex_colors: bpy.props.BoolProperty(
        name="Ignore vertex colours in materials", default=True,
        description="While baking light, unplug the materials' Color Attribute nodes (colour and alpha). "
                    "They read colour layers: a black layer bakes black, alpha 0 makes the surface see-through "
                    "(also black). Off: vertex colours / transparency affect the bake")
    combine: bpy.props.BoolProperty(
        name="Combine meshes while baking", default=False,
        description="Speeds up baking on large scenes: the selected meshes are baked as one temporary copy "
                    "(Blender otherwise re-prepares the whole scene for every mesh), then the colours go back "
                    "into each mesh. Your objects aren't changed")
    show_options: bpy.props.BoolProperty(name="Bake options", default=True)
    use_scene_light: bpy.props.BoolProperty(
        name="Use scene lights / world", default=False,
        description="Custom actors: bake with the scene's lights and world. Off: only ambient occlusion (the "
                    "game's mood lights the actor; the bake adds the shading of its corners and creases)")
    show_palette: bpy.props.BoolProperty(name="Color Quantisation", default=False)
    palette_time: bpy.props.EnumProperty(
        name="Show", default="2", description="Time of day the palette preview shows",
        items=[(str(i), l, f"Show the {l} colours") for i, (_k, _a, l, *_r) in enumerate(TIMES)],
        update=_palette_time_update)
    fix_dark: bpy.props.BoolProperty(
        name="Desaturate darks", default=False, update=_fixes_update,
        description="Colours darker than the level blend toward grey (fully at black): fewer tinted spots in shadows")
    fix_dark_level: bpy.props.FloatProperty(name="Level", default=0.25, min=0.0, max=1.0, subtype="FACTOR",
                                            update=_fixes_update,
                                            description="Brightness under which colours lose colour")
    fix_dark_strength: bpy.props.FloatProperty(name="Strength", default=1.0, min=0.0, max=1.0, subtype="FACTOR",
                                               update=_fixes_update)
    fix_grey: bpy.props.BoolProperty(
        name="Snap near-greys", default=False, update=_fixes_update,
        description="Colours that are almost grey become grey: fewer palette colours spent on faint tints")
    fix_grey_threshold: bpy.props.FloatProperty(name="Threshold", default=0.03, min=0.0, max=0.5,
                                                update=_fixes_update,
                                                description="Largest difference between R, G and B still snapped")
    auto_copy: bpy.props.BoolProperty(
        name="Automatically copy lighting to", default=False,
        description="Last step of every bake: the meshes of this collection (rendered or not) get the lighting of "
                    "the level's other geometry (Copy Vertex Lighting from Closest, Any geometry)")
    auto_copy_col: bpy.props.PointerProperty(type=bpy.types.Collection, name="Collection",
                                             description="Its meshes (and its sub-collections') get the copied lighting")
    apply_effects: bpy.props.BoolProperty(
        name="Apply effects", default=False,
        description="After the bake, each mesh's Effects After Bake (Object Controls > Vertex Colors) run in order "
                    "(custom actors' meshes: the OpenGOAL Actors tab's Light Baking one)")
    use_color_from: bpy.props.BoolProperty(
        name="Copy colour from", default=False,
        description="After the bake (before the effects): meshes with a colour attribute of this exact name take "
                    "its hue and saturation; the bake gives the brightness. Others keep the bake as it is")
    color_from: bpy.props.StringProperty(name="Attribute", default="",
                                         description="Name of the colour attribute painted with the colours")
    fix_after_bake: bpy.props.BoolProperty(
        name="Apply after every bake", default=False,
        description="The ticked fixes are the last step of every bake (after curve and blur)")
    show_tod: bpy.props.BoolProperty(name="Time of day", default=True)
    tod_enabled: bpy.props.BoolProperty(
        name="Time of day", default=False,
        description="Bake one colour layer per time of day (_SUNRISE ... _GREENSUN), each with its own lights / world. "
                    "Off: one BakedLight layer, as before")
    tod_show_all: bpy.props.BoolProperty(
        name="Show bake on all", default=False,
        description="The show buttons (eye) switch every mesh of the level's Geometry collection, rendered or not "
                    "(grass clumps with rendering off ...), instead of the selected meshes")
    tod_frames: bpy.props.BoolProperty(
        name="Set time frame per time of day", default=False,
        description="Each time of day bakes at its own animation frame (a Time frame field per time): keyframe "
                    "lights, meshes, emission ... on those frames. Your current frame comes back after the bake")
    emit_per_tod: bpy.props.BoolProperty(
        name="Render emit per time of day", default=False,
        description="One emit pass per time of day instead of one for all. ONLY useful when your emissive "
                    "materials change between times of day (keyframed with Set time frame per time of day, or "
                    "different per world / lights); otherwise it only adds render time for the same result")
    tod_sunrise: bpy.props.PointerProperty(type=OGTodTime)
    tod_morning: bpy.props.PointerProperty(type=OGTodTime)
    tod_noon: bpy.props.PointerProperty(type=OGTodTime)
    tod_afternoon: bpy.props.PointerProperty(type=OGTodTime)
    tod_sunset: bpy.props.PointerProperty(type=OGTodTime)
    tod_twilight: bpy.props.PointerProperty(type=OGTodTime)
    tod_evening: bpy.props.PointerProperty(type=OGTodTime)
    tod_greensun: bpy.props.PointerProperty(type=OGTodTime)



# ── post-processing (numpy) ─────────────────────────────────────────────────

def loop_verts(mesh):
    """Vertex index of every face corner of a mesh (numpy int64)."""
    lv = np.empty(len(mesh.loops), dtype=np.int64)
    mesh.loops.foreach_get("vertex_index", lv)
    return lv


def _read(attr):
    n = len(attr.data)
    arr = np.empty(n * 4, dtype=np.float32)
    key = "color_srgb" if attr.data_type == "BYTE_COLOR" else "color"
    attr.data.foreach_get(key, arr)
    return arr.reshape(n, 4), key


def _write(attr, arr, key):
    attr.data.foreach_set(key, np.ascontiguousarray(arr, dtype=np.float32).ravel())


def screen(light, emit, strength):
    out = light.copy()
    out[:, :3] = 1.0 - (1.0 - light[:, :3]) * (1.0 - np.clip(strength * emit[:, :3], 0.0, 1.0))
    return out


def curve_luts(mapping, n=1024):
    """RGB lookup tables of the curve (combined curve, then channel curve)."""
    mapping.initialize()
    xs = np.linspace(0.0, 1.0, n)
    luts = []
    for ci in range(3):
        luts.append(np.array([mapping.evaluate(mapping.curves[ci], mapping.evaluate(mapping.curves[3], float(x)))
                              for x in xs], dtype=np.float32))
    return xs, luts


def apply_curve(cols, xs, luts, factor):
    out = cols.copy()
    for ci in range(3):
        mapped = np.interp(np.clip(cols[:, ci], 0.0, 1.0), xs, luts[ci])
        out[:, ci] = cols[:, ci] + (mapped - cols[:, ci]) * factor
    return out


def sharp_arrays(obj):
    """(sharp edges, flat faces) as Blender shades the object: from the
    evaluated mesh when its topology matches (Auto Smooth / Smooth by Angle is
    a modifier since 4.1), else from the mesh itself."""
    def read(m):
        se = np.zeros(len(m.edges), dtype=bool)
        if "sharp_edge" in m.attributes:
            m.attributes["sharp_edge"].data.foreach_get("value", se)
        sf = np.zeros(len(m.polygons), dtype=bool)
        if "sharp_face" in m.attributes:
            m.attributes["sharp_face"].data.foreach_get("value", sf)
        return se, sf
    me = obj.data
    try:
        ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
        if (len(ev.edges), len(ev.polygons), len(ev.loops)) == (len(me.edges), len(me.polygons), len(me.loops)):
            return read(ev)
    except Exception:
        pass
    return read(me)


def _corner_groups(mesh, keep_sharp, angle=None, sharp_flat=None):
    """Group id per face corner: corners at one vertex joined across smooth
    edges: not marked sharp, neither face flat-shaded, and (angle given)
    faces less than `angle` apart."""
    nl = len(mesh.loops)
    lv = loop_verts(mesh)
    le = np.empty(nl, dtype=np.int64); mesh.loops.foreach_get("edge_index", le)
    if not keep_sharp:
        return lv, int(lv.max()) + 1 if nl else 0
    npoly = len(mesh.polygons)
    ls = np.empty(npoly, dtype=np.int64); mesh.polygons.foreach_get("loop_start", ls)
    lt = np.empty(npoly, dtype=np.int64); mesh.polygons.foreach_get("loop_total", lt)
    poly_of = np.repeat(np.arange(npoly), lt)
    nxt = np.arange(nl) + 1
    ends = ls + lt
    nxt[ends - 1] = ls                                   # wrap inside each face
    pn = np.empty(npoly * 3, dtype=np.float32); mesh.polygons.foreach_get("normal", pn); pn = pn.reshape(-1, 3)
    if sharp_flat is not None:
        sharp, flat = sharp_flat
    else:
        sharp = np.zeros(len(mesh.edges), dtype=bool)
        if "sharp_edge" in mesh.attributes:
            mesh.attributes["sharp_edge"].data.foreach_get("value", sharp)
        flat = np.zeros(npoly, dtype=bool)
        if "sharp_face" in mesh.attributes:
            mesh.attributes["sharp_face"].data.foreach_get("value", flat)
    parent = np.arange(nl)

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    order = np.argsort(le, kind="stable")
    se = le[order]
    cos_lim = math.cos(angle) if angle is not None else -2.0
    i = 0
    while i < nl:
        j = i
        while j + 1 < nl and se[j + 1] == se[i]:
            j += 1
        if j == i + 1 and not sharp[se[i]]:              # manifold edge shared by two faces
            a, b = order[i], order[j]
            if (not flat[poly_of[a]] and not flat[poly_of[b]]
                    and float(np.dot(pn[poly_of[a]], pn[poly_of[b]])) >= cos_lim):
                for x, y in ((a, nxt[b]), (b, nxt[a])):  # same vertex on both faces
                    if lv[x] != lv[y]:                   # (flipped face: corners don't line up)
                        continue
                    rx, ry = find(x), find(y)
                    if rx != ry:
                        parent[rx] = ry
        i = j + 1
    roots = np.array([find(k) for k in range(nl)])
    _, gid = np.unique(roots, return_inverse=True)
    return gid, int(gid.max()) + 1 if nl else 0


def blur(mesh, cols, domain, strength, passes, keep_sharp=True, angle=None, sharp_flat=None):
    """Average neighbouring colours `passes` times."""
    if domain == "POINT":
        ne = len(mesh.edges)
        ev = np.empty(ne * 2, dtype=np.int64); mesh.edges.foreach_get("vertices", ev); ev = ev.reshape(-1, 2)
        gid, ng = np.arange(len(cols)), len(cols)
        a, b = ev[:, 0], ev[:, 1]
        vals = cols.copy()
    else:
        gid, ng = _corner_groups(mesh, keep_sharp, angle, sharp_flat)
        nl = len(mesh.loops)
        npoly = len(mesh.polygons)
        ls = np.empty(npoly, dtype=np.int64); mesh.polygons.foreach_get("loop_start", ls)
        lt = np.empty(npoly, dtype=np.int64); mesh.polygons.foreach_get("loop_total", lt)
        nxt = np.arange(nl) + 1
        nxt[ls + lt - 1] = ls
        a, b = gid, gid[nxt]                             # neighbours along each face edge
        cnt = np.bincount(gid, minlength=ng).astype(np.float32)[:, None]
        vals = np.zeros((ng, 4), dtype=np.float32)
        np.add.at(vals, gid, cols)
        vals /= np.maximum(cnt, 1)
    for _ in range(passes):
        acc = np.zeros_like(vals)
        n = np.zeros((len(vals), 1), dtype=np.float32)
        np.add.at(acc, a, vals[b]); np.add.at(acc, b, vals[a])
        np.add.at(n, a, 1.0); np.add.at(n, b, 1.0)
        mean = np.where(n > 0, acc / np.maximum(n, 1), vals)
        vals = vals + (mean - vals) * strength
    return vals[gid] if domain != "POINT" else vals


ALPHA_ATTR = "ALPHA"


def alpha_source(mesh, attr_name):
    """The user's alpha layer for a baked layer: ALPHA_SUNRISE ... for a time
    of day layer when it exists, else ALPHA. None when there's none."""
    cas = mesh.color_attributes
    if attr_name.startswith("_") and (ALPHA_ATTR + attr_name) in cas:
        return cas[ALPHA_ATTR + attr_name]
    return cas.get(ALPHA_ATTR)


def layer_values(mesh, src, domain):
    """The source layer's RGBA on `domain` (face corners / points)."""
    vals, _ = _read(src)
    if src.domain == domain:
        return vals
    lv = loop_verts(mesh)
    if src.domain == "POINT" and domain == "CORNER":
        return vals[lv]
    if src.domain == "CORNER" and domain == "POINT":   # mean of each vertex's corners
        n = np.bincount(lv, minlength=len(mesh.vertices))
        out = np.stack([np.bincount(lv, weights=vals[:, c], minlength=len(mesh.vertices)) for c in range(4)], 1)
        return np.where(n[:, None] > 0, out / np.maximum(n, 1)[:, None], 1.0).astype(np.float32)
    return None


def color_from(cols, src):
    """Copy colour from: the source's hue and saturation with the bake's value (HSV), rgb only.
    (rgb = V * (1 - S + S * C), C = the source's colour stretched to 0..1: no hue maths, greys stay grey)"""
    rgb = src[:, :3]
    mx, mn = rgb.max(1), rgb.min(1)
    rng = mx - mn
    s = np.where(mx > 0, rng / np.maximum(mx, 1e-8), 0.0)
    c = np.where(rng[:, None] > 0, (rgb - mn[:, None]) / np.maximum(rng, 1e-8)[:, None], 1.0)
    v = cols[:, :3].max(1)
    out = cols.copy()
    out[:, :3] = v[:, None] * (1.0 - s[:, None] + s[:, None] * c)
    return out


def alpha_values(mesh, src, domain):
    """The source layer's alpha on `domain` (face corners / points)."""
    vals, _ = _read(src)
    a = vals[:, 3]
    if src.domain == domain:
        return a
    lv = loop_verts(mesh)
    if src.domain == "POINT" and domain == "CORNER":
        return a[lv]
    if src.domain == "CORNER" and domain == "POINT":   # mean of each vertex's corners
        s = np.bincount(lv, weights=a, minlength=len(mesh.vertices))
        n = np.bincount(lv, minlength=len(mesh.vertices))
        return np.where(n > 0, s / np.maximum(n, 1), 1.0)
    return None


def _curve_ignored(settings, attr):
    """A time of day layer with Ignore curve on."""
    k = _ATTR_KEY.get(attr)
    return k is not None and getattr(settings, "tod_" + k).ignore_curve


def post_process(obj, settings, mapping, emitted, attrs=(BAKE_ATTR,), luts=None):
    """Emit combine, curve, blur on each baked layer (BakedLight, or the time
    of day layers)."""
    mesh = obj.data
    em = None
    if emitted and _EMIT_ATTR in mesh.color_attributes:
        em, _ = _read(mesh.color_attributes[_EMIT_ATTR])
    sf = None
    for name in attrs:
        attr = mesh.color_attributes.get(name)
        if attr is None:
            continue
        cols, key = _read(attr)
        # this time's own emit pass (Render emit per time of day), else the shared one
        own = mesh.color_attributes.get(_EMIT_ATTR + name) if emitted else None
        e = _read(own)[0] if own is not None else em
        if e is not None:
            cols = screen(cols, e, settings.emit_strength)
        if settings.use_curve and mapping is not None and settings.curve_factor > 0 and not _curve_ignored(settings, name):
            xs, lu = luts if luts is not None else curve_luts(mapping)
            cols = apply_curve(cols, xs, lu, settings.curve_factor)
        if settings.use_blur and settings.blur_strength > 0:
            if sf is None and settings.blur_keep_sharp:
                sf = sharp_arrays(obj)              # once per object
            cols = blur(mesh, cols, attr.domain, settings.blur_strength, settings.blur_passes,
                        settings.blur_keep_sharp, settings.blur_angle if settings.blur_auto_sharp else None, sf)
        if settings.fix_after_bake and _palette.fixes_on(settings):
            cols = _palette.apply_fixes(cols, settings)
        # Copy colour from: the painted layer's hue / saturation (before the effects, which run after this)
        cname = settings.color_from.strip() if settings.use_color_from else ""
        csrc = mesh.color_attributes.get(cname) if cname and cname != name else None
        if csrc is not None:
            cv = layer_values(mesh, csrc, attr.domain)
            if cv is not None and len(cv) == len(cols):
                cols = color_from(cols, cv)
        # last step: the user's alpha (the bake writes 1.0)
        src = alpha_source(mesh, name)
        if src is not None:
            al = alpha_values(mesh, src, attr.domain)
            if al is not None and len(al) == len(cols):
                cols[:, 3] = al
        _write(attr, np.clip(cols, 0.0, 1.0), key)
    for n in [a.name for a in mesh.color_attributes if a.name.startswith(_EMIT_ATTR)]:
        mesh.color_attributes.remove(mesh.color_attributes[n])
    use_baked(mesh, "_NOON" if "_NOON" in attrs else attrs[0])   # shown in the viewport / COLOR_0
    mesh.update()


def use_baked(mesh, name=None):
    """The baked layer becomes the active and render colour layer: what the
    viewport shows and the GLB exports as COLOR_0. Default: BakedLight, else
    a time of day layer (noon first)."""
    cas = mesh.color_attributes
    if name is None:
        name = next((n for n in (BAKE_ATTR, "_NOON") + TOD_ATTRS if n in cas), None)
    a = cas.get(name) if name else None
    if a is None:
        return False
    cas.active_color = a
    idx = next(i for i, x in enumerate(cas) if x.name == name)
    cas.active_color_index = idx
    cas.render_color_index = idx
    return True


def _animated(sock) -> bool:
    """The socket's value is keyframed (it may emit on another frame)."""
    tree = sock.id_data
    ad = getattr(tree, "animation_data", None)
    if ad is None or ad.action is None:
        return False
    path = sock.path_from_id("default_value")
    # Blender 5 only has layered actions (no Action.fcurves): the curves are in
    # the channelbag of the tree's slot
    from bpy_extras.anim_utils import action_get_channelbag_for_slot
    bag = action_get_channelbag_for_slot(ad.action, ad.action_slot)
    return bag is not None and any(fc.data_path == path for fc in bag.fcurves)


def _lit(sock, colour=False):
    """The socket carries something: linked (texture, nodes), keyframed, or a
    non-zero value."""
    if sock is None:
        return False
    if sock.is_linked or _animated(sock):
        return True
    v = sock.default_value
    return any(float(x) > 0 for x in list(v)[:3]) if colour else float(v) > 0


def _tree_emits(tree, seen) -> bool:
    if tree is None or tree.name in seen:
        return False
    seen.add(tree.name)
    for n in tree.nodes:
        if n.mute:
            continue
        if n.bl_idname == "ShaderNodeBsdfPrincipled":
            st = n.inputs.get("Emission Strength")
            co = n.inputs.get("Emission Color") or n.inputs.get("Emission")
            if _lit(st) and _lit(co, colour=True):
                return True
        elif n.bl_idname == "ShaderNodeEmission":
            if _lit(n.inputs.get("Strength")) and _lit(n.inputs.get("Color"), colour=True):
                return True
        elif n.bl_idname == "ShaderNodeGroup" and _tree_emits(n.node_tree, seen):
            return True
    return False


def has_emission(obj) -> bool:
    """A material of the object emits light (Principled emission or an Emission
    node, plain values or driven by textures / nodes, also inside groups)."""
    for slot in obj.material_slots:
        m = slot.material
        if m and m.use_nodes and m.node_tree and _tree_emits(m.node_tree, set()):
            return True
    return False


# ── combined bake ───────────────────────────────────────────────────────────
# Blender bakes the selected objects one by one and prepares the whole scene
# for each, so N meshes cost about N renders. With "Combine meshes while
# baking" the meshes are copied into temporary combined meshes (world space,
# materials, corner normals, UV maps, colour layers the materials may read),
# the originals are hidden from render meanwhile, and after the last pass the
# copies' colours are cut back into each mesh by corner / vertex ranges.

_COMBINED = "OG_BakeCombined"
_CHUNK_TRIS = 2_000_000          # triangles per temporary mesh


# object settings a copy takes from its meshes (meshes are only combined when they match)
_RAY_PROPS = ("visible_camera", "visible_diffuse", "visible_glossy", "visible_transmission",
              "visible_volume_scatter", "visible_shadow", "is_shadow_catcher", "is_holdout")


def _ray_key(o):
    return tuple(bool(getattr(o, p, True)) for p in _RAY_PROPS)


def _chunks(objs):
    """Groups of meshes for the combined copies: same ray visibility, up to
    _CHUNK_TRIS triangles each."""
    groups = {}
    for o in objs:
        groups.setdefault(_ray_key(o), []).append(o)
    out = []
    for grp in groups.values():
        cur, n = [], 0
        for o in grp:
            t = sum(len(p.vertices) - 2 for p in o.data.polygons)
            if cur and n + t > _CHUNK_TRIS:
                out.append(cur); cur, n = [], 0
            cur.append(o); n += t
        if cur:
            out.append(cur)
    return out


def _skip_layer(name):
    return name == BAKE_ATTR or name.startswith(_EMIT_ATTR) or name in TOD_ATTRS


def _flip_order(m, starts):
    """Each corner's position once every face's winding is reversed (the
    first corner stays): corner k of an n-corner face goes to (n - k) % n."""
    tot = np.empty(len(starts), np.int32); m.polygons.foreach_get("loop_total", tot)
    poly = np.repeat(np.arange(len(starts)), tot)
    k = np.arange(len(m.loops)) - starts[poly]
    return starts[poly] + (tot[poly] - k) % tot[poly]


def _combined_mesh(objs, index):
    """One temporary object holding objs' meshes. Returns (object, parts):
    parts = [(object name, first corner, corners, first vertex, vertices,
    each corner's place in the copy after the first corner)]."""
    me = bpy.data.meshes.new(f"{_COMBINED}{index}")
    nv = sum(len(o.data.vertices) for o in objs)
    nl = sum(len(o.data.loops) for o in objs)
    npl = sum(len(o.data.polygons) for o in objs)
    me.vertices.add(nv); me.loops.add(nl); me.polygons.add(npl)
    co = np.empty(nv * 3, np.float32); lv = np.empty(nl, np.int32)
    ls = np.empty(npl, np.int32); mi = np.empty(npl, np.int32)
    nrm = np.empty((nl, 3), np.float32)
    mats, parts = [], []
    uv_names = sorted({u.name for o in objs for u in o.data.uv_layers})
    col_names = sorted({c.name for o in objs for c in o.data.color_attributes if not _skip_layer(c.name)})
    uvs = {n: np.zeros(nl * 2, np.float32) for n in uv_names}
    cols = {n: np.ones(nl * 4, np.float32) for n in col_names}
    v0 = l0 = p0 = 0
    dg = bpy.context.evaluated_depsgraph_get()
    for o in objs:
        m = o.data
        a, b, c = len(m.vertices), len(m.loops), len(m.polygons)
        mw = np.array(o.matrix_world, np.float32)
        x = np.empty(a * 3, np.float32); m.vertices.foreach_get("co", x)
        x = x.reshape(a, 3) @ mw[:3, :3].T + mw[:3, 3]
        co[v0 * 3:(v0 + a) * 3] = x.ravel()
        pst = np.empty(c, np.int32); m.polygons.foreach_get("loop_start", pst); ls[p0:p0 + c] = pst + l0
        # mirrored (negative scale): faces wound the other way, each corner's place in the copy
        pos = _flip_order(m, pst) if np.linalg.det(mw[:3, :3]) < 0 else np.arange(b)
        at = l0 + pos
        t = np.empty(b, np.int32); m.loops.foreach_get("vertex_index", t); lv[at] = t + v0
        # material slots -> the combined mesh's slots
        remap = []
        for s in o.material_slots or [None]:
            mat = s.material if s else None
            if mat not in mats:
                mats.append(mat)
            remap.append(mats.index(mat))
        t = np.empty(c, np.int32); m.polygons.foreach_get("material_index", t)
        mi[p0:p0 + c] = np.array(remap, np.int32)[np.clip(t, 0, len(remap) - 1)]
        # shading: the corner normals (sharp edges, flat faces, custom normals)
        # (the evaluated mesh's when its corners match: Smooth by Angle modifier ...)
        em = o.evaluated_get(dg).data
        n = np.empty(b * 3, np.float32)
        (em if len(em.loops) == b else m).corner_normals.foreach_get("vector", n)
        n = n.reshape(b, 3) @ np.linalg.inv(mw[:3, :3])     # rows: n' = (M^-1)^T n
        nrm[at] = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-8)
        for u in m.uv_layers:
            t = np.empty(b * 2, np.float32); u.data.foreach_get("uv", t); uvs[u.name].reshape(-1, 2)[at] = t.reshape(b, 2)
        for ca in m.color_attributes:
            if ca.name not in cols:
                continue
            arr = np.empty(len(ca.data) * 4, np.float32)
            ca.data.foreach_get("color", arr)       # linear, like the copy's float layer
            arr = arr.reshape(-1, 4)
            if ca.domain == "POINT":
                vi = np.empty(b, np.int32); m.loops.foreach_get("vertex_index", vi); arr = arr[vi]
            cols[ca.name].reshape(-1, 4)[at] = arr
        parts.append((o.name, l0, b, v0, a, pos))
        v0 += a; l0 += b; p0 += c
    me.vertices.foreach_set("co", co)
    me.loops.foreach_set("vertex_index", lv)
    me.polygons.foreach_set("loop_start", ls)
    me.polygons.foreach_set("material_index", mi)
    me.polygons.foreach_set("use_smooth", np.ones(npl, bool))
    me.update(calc_edges=True)
    for mat in mats:
        me.materials.append(mat)
    for n in uv_names:
        me.uv_layers.new(name=n).data.foreach_set("uv", uvs[n])
    if not uv_names:
        me.uv_layers.new(name="UVMap")           # Blender's bake wants one on a mesh it didn't make
    for o in objs:                               # the same render UV map as the meshes
        r = next((u.name for u in o.data.uv_layers if u.active_render), None)
        if r and r in me.uv_layers:
            me.uv_layers[r].active_render = True
            break
    for n in col_names:
        ca = me.color_attributes.new(n, "FLOAT_COLOR", "CORNER")
        ca.data.foreach_set("color", cols[n])
    for o in objs:                               # Color Attribute nodes without a name read the render one
        cas = o.data.color_attributes
        if 0 <= cas.render_color_index < len(cas) and cas[cas.render_color_index].name in me.color_attributes:
            name = cas[cas.render_color_index].name
            me.color_attributes.render_color_index = next(
                i for i, x in enumerate(me.color_attributes) if x.name == name)
            break
    me.normals_split_custom_set(nrm.tolist())
    ob = bpy.data.objects.new(me.name, me)
    for p in _RAY_PROPS:                         # the meshes' ray visibility (all the same, _chunks)
        if hasattr(ob, p):
            setattr(ob, p, getattr(objs[0], p))
    bpy.context.scene.collection.objects.link(ob)
    return ob, parts


def _make_copies(objs, first=0):
    """[{"name", "parts"}] of new combined copies of objs."""
    out = []
    for i, ch in enumerate(_chunks(objs)):
        ob, parts = _combined_mesh(ch, first + i)
        out.append({"name": ob.name, "parts": parts})
    return out


def _combine(job, objs):
    """Temporary combined meshes for the bake; the originals stop rendering."""
    job["combined"] = _make_copies(objs)
    job["baked"] = []                    # layers baked on these copies (copied back at the end)
    job["copies_frame"] = bpy.context.scene.frame_current
    job["hidden"] = {o.name: o.hide_render for o in objs}
    for o in objs:
        o.hide_render = True


def _delete_copies(copies):
    for c in copies:
        ob = bpy.data.objects.get(c["name"])
        if ob is not None:
            me = ob.data
            bpy.data.objects.remove(ob)
            if me.users == 0:
                bpy.data.meshes.remove(me)


def _recombine(job):
    """Set time frame per time of day: the copies follow the meshes to this
    frame (layers baked so far go back to the meshes first)."""
    _uncombine(job, job.get("baked", []))
    _delete_copies(job.get("combined", []))
    job["combined"] = _make_copies(_objs(job["objs"]))
    job["baked"] = []
    job["copies_frame"] = bpy.context.scene.frame_current


def _close_emit_copies(job):
    """After an emit pass on its own small copy: its layer to the meshes, copy gone."""
    copies = job.pop("emit_copies", None)
    if copies:
        _uncombine(job, [job.pop("emit_attr")], copies)
        _delete_copies(copies)


def _uncombine(job, attrs, copies=None):
    """Copy the baked layers of the combined meshes back into each mesh."""
    for c in job.get("combined", []) if copies is None else copies:
        ob = bpy.data.objects.get(c["name"])
        if ob is None:
            continue
        cas = ob.data.color_attributes
        for name in attrs:
            src = cas.get(name)
            if src is None:
                continue
            arr, key = _read(src)
            for oname, l0, nl, v0, nv, pos in c["parts"]:
                o = bpy.data.objects.get(oname)
                if o is None or (name.startswith(_EMIT_ATTR) and oname not in job["emit_objs"]):
                    continue
                dst = o.data.color_attributes
                if name in dst and (dst[name].domain != src.domain or dst[name].data_type != "BYTE_COLOR"):
                    dst.remove(dst[name])
                if name not in dst:
                    dst.new(name=name, type="BYTE_COLOR", domain=src.domain)
                part = arr[l0 + pos] if src.domain == "CORNER" else arr[v0:v0 + nv]
                _write(dst[name], part, key)


def _drop_combined(job):
    _delete_copies(job.pop("combined", []))
    _delete_copies(job.pop("emit_copies", []))
    for n, h in job.pop("hidden", {}).items():
        o = bpy.data.objects.get(n)
        if o is not None:
            o.hide_render = h


def _bake_objs(job, emit=False):
    """The objects a pass bakes: the combined meshes (emit: a small combined
    copy of only the emissive meshes, made for this pass), else the meshes."""
    if "combined" in job:
        if emit:
            job["emit_copies"] = _make_copies(_objs(job["emit_objs"]), first=100)
            return _objs([c["name"] for c in job["emit_copies"]])
        return _objs([c["name"] for c in job["combined"]])
    return _objs(job["emit_objs"] if emit else job["objs"])


# ── copy lighting from the closest geometry ─────────────────────────────────
# Grass / plants standing on the ground light differently from it; this gives
# their vertices the ground's baked colour. Each target vertex looks straight
# down and up for a source face (the nearer hit), else takes the closest point
# (Search: Closest point only skips the rays); the colour is interpolated on
# that triangle. Done for BakedLight and every time of day layer; alpha comes
# from the target's ALPHA_<TIME> / ALPHA layer like a bake, else stays.

LIGHT_LAYERS = (BAKE_ATTR,) + TOD_ATTRS


def copy_alpha(mesh, src_name):
    """The alpha of colour layer src_name into BakedLight and every time of
    day layer of the mesh. Returns how many layers changed."""
    cas = mesh.color_attributes
    src = cas.get(src_name)
    if src is None:
        return 0
    n = 0
    for name in LIGHT_LAYERS:
        a = cas.get(name)
        if a is None or name == src_name:
            continue
        al = alpha_values(mesh, src, a.domain)
        if al is None:
            continue
        cols, key = _read(a)
        cols[:, 3] = al
        _write(a, cols, key)
        n += 1
    if n:
        mesh.update()
    return n


def _world_box(o, pad):
    mw = o.matrix_world
    pts = np.array([mw @ Vector(c) for c in o.bound_box])
    return pts.min(0) - pad, pts.max(0) + pad


def _sources_near(sources, targets, dist):
    """Sources whose bounding box comes within dist of the targets'."""
    if not targets:
        return []
    boxes = [_world_box(t, dist) for t in targets]
    lo = np.min([b[0] for b in boxes], 0); hi = np.max([b[1] for b in boxes], 0)
    out = []
    for s in sources:
        a, b = _world_box(s, 0.0)
        if np.all(a <= hi) and np.all(b >= lo):
            out.append(s)
    return out


def copy_lighting(targets, sources, search="VERTICAL", dist=5.0):
    """Copy the baked light layers from `sources` onto `targets` (meshes).
    Returns {"vertical": n, "closest": n, "missed": n, "layers": [...]}."""
    from mathutils.bvhtree import BVHTree
    sources = _sources_near([s for s in sources if s not in targets and s.type == "MESH"], targets, dist)
    out = {"vertical": 0, "closest": 0, "missed": 0, "layers": []}
    layers = [n for n in LIGHT_LAYERS if any(n in s.data.color_attributes for s in sources)]
    if not sources or not layers:
        return out
    # all source triangles, world space; per triangle its 3 corners' colours per layer
    verts, tris, cols = [], [], {n: [] for n in layers}
    v0 = 0
    for s in sources:
        m = s.data
        m.calc_loop_triangles()
        nv = len(m.vertices)
        co = np.empty(nv * 3, np.float32); m.vertices.foreach_get("co", co)
        mw = np.array(s.matrix_world, np.float32)
        verts.append(co.reshape(nv, 3) @ mw[:3, :3].T + mw[:3, 3])
        nt = len(m.loop_triangles)
        tv = np.empty(nt * 3, np.int32); m.loop_triangles.foreach_get("vertices", tv)
        tl = np.empty(nt * 3, np.int32); m.loop_triangles.foreach_get("loops", tl)
        tris.append(tv.reshape(nt, 3) + v0)
        lv = loop_verts(m)
        for n in layers:
            ca = m.color_attributes.get(n)
            if ca is None:
                cols[n].append(np.full((nt, 3, 3), np.nan, np.float32))
                continue
            arr = np.empty(len(ca.data) * 4, np.float32); ca.data.foreach_get("color_srgb", arr)
            arr = arr.reshape(-1, 4)[:, :3]
            idx = tl if ca.domain == "CORNER" else lv[tl]
            cols[n].append(arr[idx].reshape(nt, 3, 3))
        v0 += nv
    verts = np.concatenate(verts); tris = np.concatenate(tris)
    cols = {n: np.concatenate(c) for n, c in cols.items()}
    bvh = BVHTree.FromPolygons(verts.tolist(), tris.tolist(), all_triangles=True)
    down, up = Vector((0, 0, -1)), Vector((0, 0, 1))
    out["layers"] = layers
    for t in targets:
        m = t.data
        nv = len(m.vertices)
        co = np.empty(nv * 3, np.float32); m.vertices.foreach_get("co", co)
        mw = np.array(t.matrix_world, np.float32)
        pts = co.reshape(nv, 3) @ mw[:3, :3].T + mw[:3, 3]
        hit_tri = np.full(nv, -1, np.int64); hit_loc = np.zeros((nv, 3), np.float32)
        for i, p in enumerate(pts):
            p = Vector(p)
            best = None
            if search == "VERTICAL":
                for d in (down, up):
                    loc, _n, idx, dd = bvh.ray_cast(p, d, dist)
                    if idx is not None and (best is None or dd < best[2]):
                        best = (loc, idx, dd)
            if best is not None:
                out["vertical"] += 1
            else:
                loc, _n, idx, dd = bvh.find_nearest(p, dist)
                if idx is None:
                    out["missed"] += 1
                    continue
                best = (loc, idx, dd)
                out["closest"] += 1
            hit_tri[i] = best[1]; hit_loc[i] = best[0]
        ok = hit_tri >= 0
        if not ok.any():
            continue
        # barycentric weights of each hit on its triangle
        tri = verts[tris[hit_tri[ok]]]                      # (k, 3, 3)
        a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
        v0_, v1_, v2_ = b - a, c - a, hit_loc[ok] - a
        d00 = (v0_ * v0_).sum(1); d01 = (v0_ * v1_).sum(1); d11 = (v1_ * v1_).sum(1)
        d20 = (v2_ * v0_).sum(1); d21 = (v2_ * v1_).sum(1)
        den = np.where(np.abs(d00 * d11 - d01 * d01) < 1e-12, 1.0, d00 * d11 - d01 * d01)
        wv = (d11 * d20 - d01 * d21) / den; ww = (d00 * d21 - d01 * d20) / den
        w = np.clip(np.stack([1 - wv - ww, wv, ww], 1), 0, 1)
        w /= np.maximum(w.sum(1, keepdims=True), 1e-8)
        lv = loop_verts(m)
        cas = m.color_attributes
        for n in layers:
            rgb = np.full((nv, 3), np.nan, np.float32)
            rgb[ok] = (cols[n][hit_tri[ok]] * w[:, :, None]).sum(1)
            if np.isnan(rgb).all():
                continue
            if n not in cas:
                cas.new(name=n, type="BYTE_COLOR", domain="CORNER")
            ca = cas[n]
            arr = np.empty(len(ca.data) * 4, np.float32); ca.data.foreach_get("color_srgb", arr)
            arr = arr.reshape(-1, 4)
            new = rgb if ca.domain == "POINT" else rgb[lv]
            keep = np.isnan(new[:, 0])
            arr[~keep, :3] = new[~keep]
            src = alpha_source(m, n)                # the bake's alpha (ALPHA_<TIME> / ALPHA), else the layer's
            if src is not None:
                al = alpha_values(m, src, ca.domain)
                if al is not None and len(al) == len(arr):
                    arr[:, 3] = al
            ca.data.foreach_set("color_srgb", np.clip(arr, 0, 1).ravel())
        m.update()
    return out


def auto_copy_lighting(level_col, target_col):
    """Bake option "Automatically copy lighting to": every mesh of target_col
    (rendered or not) gets the lighting of the level's other exported meshes,
    with the Copy Vertex Lighting search / max distance. Returns the count."""
    from .export.glb import exported_meshes
    targets = [o for o in target_col.all_objects if o.type == "MESH" and not o.data.library]
    if not targets:
        return 0
    sources = [o for o in exported_meshes(level_col) if o not in targets]
    s = bpy.context.scene.og_copy_light
    copy_lighting(targets, sources, s.search, s.distance)
    return len(targets)


# ── the pass queue ──────────────────────────────────────────────────────────

_JOB: dict = {}


def _status(msg):
    try:
        bpy.context.window_manager.og_bake_status = msg
        for w in bpy.context.window_manager.windows:
            for a in w.screen.areas:
                if a.type == "VIEW_3D":
                    a.tag_redraw()
    except Exception:
        pass


def _prepare(objs, name, domain):
    for o in objs:
        cas = o.data.color_attributes
        if name in cas and (cas[name].domain != domain or cas[name].data_type != "BYTE_COLOR"):
            cas.remove(cas[name])
        if name not in cas:
            cas.new(name=name, type="BYTE_COLOR", domain=domain)
        cas.active_color = cas[name]


def _cut_colour_links(job, objs):
    """Light passes: unplug the outputs of the materials' Color Attribute nodes
    (also inside groups). They read a colour layer (the render one, or a named
    one like ALPHA): its colour into Base Color makes a black layer a black
    surface, its alpha into Alpha makes alpha 0 a see-through one, and either
    bakes black. Put back by _relink."""
    if "links" in job:
        return
    cut, seen = [], set()
    def walk(tree, ref):
        if tree is None or ref in seen:
            return
        seen.add(ref)
        for lk in list(tree.links):
            if lk.from_node.bl_idname == "ShaderNodeVertexColor":
                cut.append((ref, lk.from_node.name, lk.from_socket.identifier, lk.to_node.name, lk.to_socket.identifier))
                tree.links.remove(lk)
        for n in tree.nodes:
            if n.bl_idname == "ShaderNodeGroup" and n.node_tree:
                walk(n.node_tree, ("G", n.node_tree.name))
    for o in objs:
        for slot in o.material_slots:
            m = slot.material
            if m and m.use_nodes and m.node_tree and not m.library:
                walk(m.node_tree, ("M", m.name))
    job["links"] = cut


def _relink(job, output=None):
    """Put the cut links back (only those from `output`, e.g. "Color")."""
    links = job.get("links", [])
    back = [x for x in links if output is None or x[2] == output]
    job["links"] = [x for x in links if x not in back]
    if not job["links"]:
        job.pop("links")
    for (kind, tname), fn, fs, tn, ts in back:
        idb = (bpy.data.materials if kind == "M" else bpy.data.node_groups).get(tname)
        tree = idb.node_tree if kind == "M" and idb else idb
        if tree is None or fn not in tree.nodes or tn not in tree.nodes:
            continue
        a = next((s for s in tree.nodes[fn].outputs if s.identifier == fs), None)
        b = next((s for s in tree.nodes[tn].inputs if s.identifier == ts), None)
        if a is not None and b is not None:
            tree.links.new(a, b)


def _objs(names):
    return [o for o in (bpy.data.objects.get(n) for n in names) if o is not None]


def _run_pass():
    job = _JOB
    kind = job["passes"][job["i"]]
    if kind.startswith("light"):
        attr = kind[6:] or BAKE_ATTR       # "light" or "light:_SUNRISE"
        if attr != BAKE_ATTR:
            _tod_setup(job, attr)
        if "combined" in job and job.get("copies_frame") != bpy.context.scene.frame_current:
            _recombine(job)                # Set time frame per time of day: copies at this frame
        objs = _bake_objs(job)
        if "combined" in job:
            job["baked"].append(attr)
        _prepare(objs, attr, job["domain"])
        if job.get("ignore_vc", True):
            _cut_colour_links(job, objs)
        args = dict(type="AO") if job.get("ao") else dict(type="DIFFUSE", pass_filter={"DIRECT", "INDIRECT"})
    else:   # only the meshes with an emissive material render the emit pass
        # "emit", or "emit:_SUNRISE" (Render emit per time of day: that time's setup and layer)
        attr = _EMIT_ATTR + (kind[5:] if kind.startswith("emit:") else "")
        if kind.startswith("emit:"):
            _tod_setup(job, kind[5:])
        _relink(job, "Color")              # emission may come from vertex colours (alpha stays off)
        objs = _bake_objs(job, emit=True)
        if "emit_copies" in job:
            job["emit_attr"] = attr
        _prepare(objs, attr, job["domain"])
        args = dict(type="EMIT")
    select_only(objs)
    import time
    job["evt"] = False                     # set by object_bake_complete for this pass
    job["pass_t"] = time.time()
    job["seen"] = False
    names = {a: l for _k, a, l, *_r in TIMES}
    label = (names.get(kind[6:], kind) if kind.startswith("light:")
             else f"{names.get(kind[5:], kind)} emit" if kind.startswith("emit:") else kind)
    what = (f"{len(job['objs'])} mesh(es) as {len(objs)} combined" if "combined" in job
            else f"{len(objs)} mesh(es)")
    _status(f"Baking: {label} pass ({what}) — {job['i'] + 1} of {len(job['passes'])}")
    if job["blocking"]:
        bpy.ops.object.bake("EXEC_DEFAULT", target="VERTEX_COLORS", save_mode="INTERNAL", **args)
        _next()
    else:
        # started from the modal Bake operator (operators/build.py), which
        # calls step() on its timer events
        bpy.ops.object.bake("INVOKE_DEFAULT", target="VERTEX_COLORS", save_mode="INTERNAL", **args)


def step() -> bool:
    """Called by the modal Bake operator on its timer: start the next pass /
    post-process once this pass's bake has really finished (its
    object_bake_complete event came, the job is gone and Blender accepts data
    writes again). False when the whole bake is over (or failed)."""
    import time
    if not _JOB:
        return False                      # finished / cancelled / error
    job_running = bpy.app.is_job_running("OBJECT_BAKE")
    refused = _still_rendering(_JOB["objs"])
    running = job_running or refused
    if running:
        _JOB["seen"] = True
    if running or not _JOB.get("evt"):
        waited = time.time() - _JOB.get("pass_t", 0)
        if not running and not _JOB["seen"] and waited > 120:
            _status("Bake error: the bake job never started (see the system console)")
            log("bake: the bake job never started")
            _restore(_JOB)
            _JOB.clear()
            return False
        if waited > 60 and not _JOB.get("told"):
            _JOB["told"] = True           # one diagnostic line for long waits
            log(f"bake: still waiting on the {_JOB['passes'][_JOB['i']]} pass after {waited:.0f}s "
                  f"(job running {job_running}, finished event {bool(_JOB.get('evt'))}, writes refused {refused})")
        return True
    _JOB["told"] = False
    _safe(_next)
    return bool(_JOB)


def _still_rendering(names) -> bool:
    """Blender refuses data writes while a bake is still rendering ("Writing to
    ID classes in this context is not allowed"). A no-op write tells us,
    whatever the job / event signals say."""
    for o in _objs(names[:1]):
        cas = o.data.color_attributes
        try:
            cas.active_color_index = cas.active_color_index
        except Exception as e:            # anything else (linked data ...) isn't "still rendering"
            return "not allowed" in str(e)
    return False


@bpy.app.handlers.persistent
def _on_complete(_scene, *args):
    if _JOB:
        _JOB["evt"] = True


def _level_settings(job):
    col = bpy.data.collections.get(job.get("level", "")) if job.get("level") else None
    return col, (col.og_bake if col is not None else None)


def _tod_setup(job, attr):
    """Only this time's light collection renders; its world is the scene's."""
    col, s = _level_settings(job)
    if s is None:
        return
    sc = bpy.context.scene
    if "restore" not in job:                 # put back after the bake
        job["restore"] = {"world": sc.world.name if sc.world else "",
                          "hide": {t.lights.name: t.lights.hide_render for _k, _a, _l, t in tod_times(s) if t.lights},
                          "frame": sc.frame_current}
    for _k, a, _l, t in tod_times(s):
        if t.lights:
            t.lights.hide_render = (a != attr)
    cur = next(t for _k, a, _l, t in tod_times(s) if a == attr)
    if cur.world:
        sc.world = cur.world
    else:                                    # (no world of its own: the scene's, not the last time's)
        w = job["restore"]["world"]
        sc.world = bpy.data.worlds.get(w) if w else None
    if s.tod_frames and sc.frame_current != cur.frame:
        sc.frame_set(cur.frame)              # Set time frame per time of day


def _restore(job):
    _relink(job)
    _drop_combined(job)
    r = job.get("restore")
    if not r:
        return
    for n, h in r["hide"].items():
        c = bpy.data.collections.get(n)
        if c is not None:
            c.hide_render = h
    bpy.context.scene.world = bpy.data.worlds.get(r["world"]) if r["world"] else None
    if r.get("frame") is not None and bpy.context.scene.frame_current != r["frame"]:
        bpy.context.scene.frame_set(r["frame"])


def _finish():
    import time
    job = dict(_JOB)
    _JOB.clear()
    attrs = tuple(p[6:] or BAKE_ATTR for p in job["passes"] if p.startswith("light"))
    _uncombine(job, job.get("baked", []))    # the layers still on the copies (emit: back already)
    _restore(job)
    _status("Baking: post-processing…")
    select_only(_objs(job["objs"]))       # the selection the bake started with
    col = bpy.data.collections.get(job.get("level", "")) if job.get("level") else None
    settings = col.og_bake if col is not None else None
    if settings is None:
        _status("Baking done (no level: no curve / blur / effects)")   # (the status stayed at post-processing)
        return
    mapping = curve_mapping(col) if settings.use_curve else None
    luts = curve_luts(mapping) if mapping is not None else None
    fx_ran = 0
    done_meshes = set()
    for n in job["objs"]:
        o = bpy.data.objects.get(n)
        # (objects sharing a mesh, Alt+D: its colours are processed once, not once per object)
        if o is not None and o.data not in done_meshes:
            done_meshes.add(o.data)
            post_process(o, settings, mapping, o.name in job["emit_objs"], attrs, luts)
            if settings.apply_effects:
                from .vc_effects import apply_stack
                fx_ran += apply_stack(o, settings)
    copied = None
    if settings.auto_copy and settings.auto_copy_col is not None:
        copied = auto_copy_lighting(col, settings.auto_copy_col)
    labels = {a: l for _k, a, l, *_r in TIMES}
    times = [labels[p[6:]] for p in job["passes"] if p.startswith("light:")]
    n_emit = sum(1 for p in job["passes"] if p.startswith("emit"))
    extra = [x for x, on in (("emit" if n_emit == 1 else f"{n_emit} emit passes", n_emit), ("curve", settings.use_curve),
                             ("blur", settings.use_blur),
                             ("fixes", settings.fix_after_bake and _palette.fixes_on(settings)),
                             (f"{fx_ran} effect(s)", fx_ran),
                             (f"lighting copied to {copied} mesh(es)", copied is not None)) if on]
    m, s = divmod(int(round(time.time() - job["t0"])), 60)
    msg = f"Baked {len(job['objs'])} mesh(es)"
    if times:
        msg += f", {len(times)} time(s) of day"
    msg += f" in {m:02d}:{s:02d}"
    if job.get("was_combined"):
        msg += " (combined)"
    if times or extra:
        msg += f": {', '.join(times + extra)}"
    _status(msg)
    log(msg)


def _safe(fn):
    """Run a queue step; on error drop the job so later bakes aren't blocked."""
    try:
        fn()
    except Exception as e:
        _restore(_JOB)
        _JOB.clear()
        _status(f"Bake error: {e}")
        import traceback
        log("bake: " + traceback.format_exc())
        raise


def _next():
    import time
    _close_emit_copies(_JOB)                 # the emit pass just done: its copy's layer back
    _JOB["t"] = time.time()
    _JOB["i"] += 1
    if _JOB["i"] < len(_JOB["passes"]):
        _run_pass()
    else:
        _finish()


@bpy.app.handlers.persistent
def _on_cancel(_scene, *args):
    if _JOB:
        _status("Bake cancelled")
        _restore(_JOB)
    _JOB.clear()


def _auto_save() -> bool:
    """Auto save before bake: save the .blend first (False: not baking)."""
    if not bpy.data.filepath:
        _status("Bake error: Auto save before bake is on but the .blend was never saved (save it once first)")
        return False
    _status("Baking: saving the .blend…")
    try:
        bpy.ops.wm.save_mainfile()
    except RuntimeError as e:
        _status(f"Bake error: auto save failed ({e})")
        return False
    return True


def start(objs, level_col, blocking=False):
    """Bake the passes for objs (names kept), then post-process."""
    s = level_col.og_bake if level_col is not None else None
    if s is not None and s.auto_save and not _auto_save():
        return []
    from .custom_actors import ROOT_COL
    ao = level_col is not None and level_col.name == ROOT_COL and not s.use_scene_light
    emit_objs = [o.name for o in objs if has_emission(o)] if s is not None and s.emit_strength > 0 and not ao else []
    passes = ["light"]
    if s is not None and s.tod_enabled and level_col.name != ROOT_COL:      # (custom actors: no time of day)
        times = [a for _k, a, _l, t in tod_times(s) if t.enabled]
        if not times:
            _status("Bake error: time of day is on but every time is off")
            return []
        per = bool(s.emit_per_tod and emit_objs)
        # each time's light pass (+ its emit pass): its frame / world / lights set once
        passes = [p for a in times for p in ([f"light:{a}"] + ([f"emit:{a}"] if per else []))]
    if emit_objs and not any(p.startswith("emit:") for p in passes):
        passes.append("emit")
    _JOB.clear()
    import time
    _JOB.update({"t": time.time(), "t0": time.time(), "objs": [o.name for o in objs], "emit_objs": emit_objs,
                 "passes": passes, "i": 0, "ao": ao,
                 "domain": s.domain if s is not None else "CORNER",
                 "ignore_vc": s.ignore_vertex_colors if s is not None else True,
                 "level": level_col.name if level_col is not None else "", "blocking": blocking})
    if s is not None and s.combine and len(objs) > 1:
        _JOB["was_combined"] = True
        _status("Baking: combining meshes…")
        _safe(lambda: _combine(_JOB, objs))
    _safe(_run_pass)
    return passes


def busy() -> bool:
    """A bake queue is running. A leftover queue (an error, a reload) with no
    Blender bake job behind it is dropped."""
    if _JOB and not _JOB.get("blocking") and not bpy.app.is_job_running("OBJECT_BAKE"):
        import time
        # a finished event and nothing for 5 s, or no Blender bake for 60 s (the operator was cancelled: a
        # file opened / the window closed mid-bake, no event came): the originals back, the queue dropped
        if time.time() - _JOB.get("t", 0) > (5.0 if _JOB.get("evt") else 60.0):
            try:
                _restore(dict(_JOB))
            except Exception:
                pass
            _JOB.clear()
    return bool(_JOB)


@bpy.app.handlers.persistent
def _on_load(*_args):
    """Another file: a bake queue of the old one is gone with it."""
    _JOB.clear()


# ── UI ──────────────────────────────────────────────────────────────────────

def draw_options(layout, level_col, scene=None, actors=False):
    """The Bake options box (actors: the custom actors' bake: no colour depth, it's the level GLB's)."""
    s = level_col.og_bake
    box = layout.box()
    box.prop(s, "show_options", emboss=False, icon="TRIA_DOWN" if s.show_options else "TRIA_RIGHT")
    if not s.show_options:
        return
    if scene is not None:
        box.prop(scene.og_props, "lightbake_samples")
    box.prop(s, "combine")
    box.row().prop(s, "domain", expand=True)
    if not actors:
        row = box.row()
        row.label(text="Color Depth")
        row.row().prop(s, "color_depth", expand=True)
    if not actors and s.color_depth != "8":
        n = 1 << int(s.color_depth)
        r = box.row(); r.alert = True
        r.label(text=f"{n} colours per channel ({n ** 3:,} in all) in the GLB: may show banding", icon="ERROR")
    box.prop(s, "auto_save")
    box.prop(s, "emit_strength")
    r = box.row(); r.enabled = False
    r.label(text=f"Alpha: from an '{ALPHA_ATTR}' colour layer (or {ALPHA_ATTR}_SUNRISE ... per time)", icon="INFO")
    col = box.column()
    col.prop(s, "use_curve")
    if s.use_curve:
        m = curve_mapping(level_col)
        row = col.row(align=True)
        cn = level_col.name if actors else ""        # (the curve operators' collection)
        row.prop(s, "curve_preset", text="")
        row.operator("og.bake_curve_save", text="", icon="ADD").col = cn
        if s.curve_preset.startswith(_USER):
            row.operator("og.bake_curve_update", text="", icon="FILE_REFRESH").col = cn
            row.operator("og.bake_curve_remove", text="", icon="REMOVE").col = cn
        col.prop(s, "curve_factor")
        if m is None:
            col.operator("og.bake_curve_init", icon="FCURVE").col = cn
        else:
            node = next(n for n in curve_group(level_col).nodes if n.bl_idname == "ShaderNodeRGBCurve")
            col.template_curve_mapping(node, "mapping", type="COLOR")
    col = box.column()
    col.prop(s, "use_blur")
    if s.use_blur:
        row = col.row(align=True)
        row.prop(s, "blur_strength")
        row.prop(s, "blur_passes")
        if s.domain == "CORNER":
            col.prop(s, "blur_keep_sharp")
            if s.blur_keep_sharp:
                row = col.row(align=True)
                row.prop(s, "blur_auto_sharp")
                sub = row.row(); sub.enabled = s.blur_auto_sharp
                sub.prop(s, "blur_angle")
    box.prop(s, "ignore_vertex_colors")
    row = box.row(align=True)
    row.prop(s, "use_color_from")
    sub = row.row(align=True); sub.enabled = s.use_color_from
    sub.prop(s, "color_from", text="")
    box.prop(s, "apply_effects")
    row = box.row(align=True)
    row.prop(s, "auto_copy", text="")
    row.label(text="Automatically copy lighting to")
    if s.auto_copy:
        col = box.column(align=True)
        col.prop(s, "auto_copy_col", text="")
        if scene is not None:                      # the same settings as Object Controls > Copy Vertex Lighting
            col.prop(scene.og_copy_light, "search")
            col.prop(scene.og_copy_light, "distance")


def draw_tod(layout, level_col):
    s = level_col.og_bake
    box = layout.box()
    row = box.row(align=True)
    row.prop(s, "show_tod", text="", emboss=False, icon="TRIA_DOWN" if s.show_tod else "TRIA_RIGHT")
    row.prop(s, "tod_enabled", icon="TIME")
    if not (s.tod_enabled and s.show_tod):
        return
    from .versions import draw_feature_note
    draw_feature_note(box, "time_of_day")
    from .level_settings import mood_name
    mood = mood_name(level_col)
    if mood in FIXED_TIME_MOODS or mood in PARTLY_FIXED_MOODS:
        r = box.row(); r.alert = True
        r.label(text=(f"Mood '{mood}' uses a fixed time: time of day won't change in game" if mood in FIXED_TIME_MOODS
                      else f"Mood '{mood}' switches to a fixed time in places"), icon="ERROR")
    row = box.row(align=True)
    row.operator("og.tod_default_worlds", icon="WORLD")
    row.operator("og.tod_default_suns", icon="LIGHT_SUN")
    box.operator_menu_enum("og.tod_copy_from", "level", text="Copy Worlds / Collections from", icon="COPYDOWN")
    from .moods import slot_uses
    uses = slot_uses(bpy.context.scene, level_col)      # labels only: the attributes keep their names
    for n, (k, a, l, t) in enumerate(tod_times(s)):
        col = box.column(align=True)
        row = col.row(align=True)
        row.prop(t, "show", text="", emboss=False, icon="TRIA_DOWN" if (t.show and t.enabled) else "TRIA_RIGHT")
        row.prop(t, "enabled", text=f"{n} {l}" + (f": {uses[n]}" if uses[n] else "") + f"  ({a})")
        op = row.operator("og.show_bake_attr", text="", icon="HIDE_OFF"); op.attr = a
        if not (t.show and t.enabled):
            continue
        r = col.row(align=True)
        r.prop(t, "lights", text="Lights")
        op = r.operator("og.tod_new_lights", text="", icon="ADD"); op.time = k
        sub = r.row(align=True); sub.enabled = t.lights is not None
        op = sub.operator("og.tod_select_lights", text="", icon="RESTRICT_SELECT_OFF"); op.time = k
        r = col.row(align=True)
        r.prop(t, "world", text="World")
        op = r.operator("og.tod_new_world", text="", icon="ADD"); op.time = k
        sub = r.row(align=True); sub.enabled = t.world is not None
        op = sub.operator("og.tod_use_world", text="", icon="RESTRICT_SELECT_OFF",
                          depress=t.world is not None and bpy.context.scene.world == t.world); op.time = k
        if s.tod_frames:
            col.prop(t, "frame")
        r = col.row(align=True)
        sub = r.row(); sub.enabled = s.apply_effects
        sub.prop(t, "apply_effects")
        sub = r.row(); sub.enabled = s.use_curve
        sub.prop(t, "ignore_curve")
    box.prop(s, "tod_show_all")
    box.prop(s, "tod_frames")
    box.prop(s, "emit_per_tod")


def _tod_level(ctx):
    from .collections import _active_level_col
    return _active_level_col(ctx.scene)


def _time_row(key):
    return next(t for t in TIMES if t[0] == key)


def _new_lights(level_col, key):
    from .collections import _ensure_sub_collection
    label = _time_row(key)[2]
    c = _ensure_sub_collection(level_col, "Time of Day", label)
    c["skip_export"] = True                       # lights aren't level geometry
    getattr(level_col.og_bake, "tod_" + key).lights = c
    return c


def _new_world(level_col, key):
    _k, _a, label, colour, strength, *_r = _time_row(key)
    w = bpy.data.worlds.new(f"{level_col.name} {label}")
    w.use_nodes = True
    bg = w.node_tree.nodes.get("Background")
    if bg is not None:
        bg.inputs["Color"].default_value = (*colour, 1.0)
        bg.inputs["Strength"].default_value = strength
    w.color = colour
    getattr(level_col.og_bake, "tod_" + key).world = w
    return w


def _new_sun(level_col, key):
    import math as _m
    _k, _a, label, _c, _s, elev, scol, sstr = _time_row(key)
    t = getattr(level_col.og_bake, "tod_" + key)
    col = t.lights or _new_lights(level_col, key)
    d = bpy.data.lights.new(f"{level_col.name} {label} Sun", "SUN")
    d.color = scol; d.energy = sstr; d.angle = _m.radians(2.0)
    o = bpy.data.objects.new(d.name, d)
    # a sun shines along its -Z: tilting it by (90 - elevation) about X sends
    # the light toward +Y and down; turned 180 deg about Z it goes toward -Y
    o.rotation_euler = (_m.radians(90 - elev), 0.0, 0.0 if _SUN_SIDE[key] > 0 else _m.pi)
    o.location = (0.0, 0.0, 20.0)
    col.objects.link(o)
    return o


class OG_OT_ShowBakeAttr(bpy.types.Operator):
    """Show this bake on the selected meshes (Show bake on all: every mesh of the level's Geometry): makes it
their active and render color attribute (Solid shading with Attribute color, and materials reading the render
color attribute, show it)"""
    bl_idname = "og.show_bake_attr"
    bl_label = "Show Bake"
    bl_options = {"REGISTER", "UNDO"}
    attr: bpy.props.StringProperty()

    def execute(self, ctx):
        from .collections import _active_level_col
        lv = _active_level_col(ctx.scene)
        if lv is not None and lv.og_bake.tod_show_all:
            from .export.glb import geometry_collection
            geo = geometry_collection(lv, create=False)
            meshes = [o for o in (geo.all_objects if geo else ()) if o.type == "MESH"]
        else:
            meshes = [o for o in ctx.selected_objects if o.type == "MESH"]
        shown = {}                                  # mesh data -> has the layer
        for o in meshes:
            if o.data.name not in shown:
                shown[o.data.name] = use_baked(o.data, self.attr)
        done = sum(1 for o in meshes if shown[o.data.name])
        if not meshes:
            self.report({"WARNING"}, "No meshes in the level's Geometry" if lv is not None and lv.og_bake.tod_show_all
                        else "Select the meshes to show")
            return {"CANCELLED"}
        missing = len(meshes) - done
        self.report({"WARNING"} if missing else {"INFO"},
                    f"{self.attr} shown on {done} mesh(es)" + (f"; {missing} not baked for it" if missing else ""))
        for a in ctx.screen.areas if ctx.screen else ():
            if a.type == "VIEW_3D":
                a.tag_redraw()
        return {"FINISHED"}


class OG_OT_TodNewLights(bpy.types.Operator):
    """New light collection for this time of day (in <level>.Time of Day)"""
    bl_idname = "og.tod_new_lights"
    bl_label = "New Light Collection"
    bl_options = {"REGISTER", "UNDO"}
    time: bpy.props.StringProperty()

    def execute(self, ctx):
        lv = _tod_level(ctx)
        if lv is None:
            return {"CANCELLED"}
        _new_lights(lv, self.time)
        return {"FINISHED"}


class OG_OT_TodNewWorld(bpy.types.Operator):
    """New world for this time of day (outdoor-looking default colour)"""
    bl_idname = "og.tod_new_world"
    bl_label = "New World"
    bl_options = {"REGISTER", "UNDO"}
    time: bpy.props.StringProperty()

    def execute(self, ctx):
        lv = _tod_level(ctx)
        if lv is None:
            return {"CANCELLED"}
        _new_world(lv, self.time)
        return {"FINISHED"}


class OG_OT_TodSelectLights(bpy.types.Operator):
    """Select the objects of this time of day's light collection (and its sub-collections')"""
    bl_idname = "og.tod_select_lights"
    bl_label = "Select Lights"
    bl_options = {"REGISTER", "UNDO"}
    og_ui_only = True               # (a selection change: required.track_operators rechecks nothing)
    time: bpy.props.StringProperty()

    def execute(self, ctx):
        lv = _tod_level(ctx)
        c = getattr(lv.og_bake, "tod_" + self.time).lights if lv is not None else None
        if c is None:
            return {"CANCELLED"}
        vl = ctx.view_layer
        objs = [o for o in c.all_objects if o.name in vl.objects and o.visible_get(view_layer=vl)]
        hidden = sum(1 for o in c.all_objects) - len(objs)
        select_only(objs, ctx)
        self.report({"WARNING"} if hidden else {"INFO"},
                    f"Selected {len(objs)} object(s) of {c.name}" + (f"; {hidden} hidden" if hidden else ""))
        return {"FINISHED"}


class OG_OT_TodUseWorld(bpy.types.Operator):
    """Make this time of day's world the scene's world"""
    bl_idname = "og.tod_use_world"
    bl_label = "Use World"
    bl_options = {"REGISTER", "UNDO"}
    time: bpy.props.StringProperty()

    def execute(self, ctx):
        lv = _tod_level(ctx)
        w = getattr(lv.og_bake, "tod_" + self.time).world if lv is not None else None
        if w is None:
            return {"CANCELLED"}
        ctx.scene.world = w
        return {"FINISHED"}


class OG_OT_TodDefaultWorlds(bpy.types.Operator):
    """Give every time of day without a world a default outdoor world"""
    bl_idname = "og.tod_default_worlds"
    bl_label = "Default Worlds"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        lv = _tod_level(ctx)
        if lv is None:
            return {"CANCELLED"}
        n = 0
        for k, *_r in TIMES:
            if getattr(lv.og_bake, "tod_" + k).world is None:
                _new_world(lv, k); n += 1
        self.report({"INFO"}, f"Created {n} world(s)")
        return {"FINISHED"}


class OG_OT_TodDefaultSuns(bpy.types.Operator):
    """Add a default sun to every time of day's light collection (angle and
    colour per time, for an outdoor look like Sandover's)"""
    bl_idname = "og.tod_default_suns"
    bl_label = "Default Suns"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        lv = _tod_level(ctx)
        if lv is None:
            return {"CANCELLED"}
        for k, *_r in TIMES:
            _new_sun(lv, k)
        self.report({"INFO"}, "Added 8 suns (one per time of day)")
        return {"FINISHED"}


def _other_levels(self, ctx):
    from .collections import _all_level_collections
    cur = _tod_level(ctx)
    items = [(c.name, c.name, "Use this level's time of day worlds and light collections")
             for c in _all_level_collections(ctx.scene) if c != cur]
    _OTHER_LEVELS[:] = items or [("", "No other level", "")]
    return _OTHER_LEVELS


_OTHER_LEVELS: list = []


class OG_OT_TodCopyFrom(bpy.types.Operator):
    """Use another level's time of day worlds and light collections (the same
    ones, not copies)"""
    bl_idname = "og.tod_copy_from"
    bl_label = "Copy Worlds / Collections"
    bl_options = {"REGISTER", "UNDO"}
    level: bpy.props.EnumProperty(name="Level", items=_other_levels)

    def execute(self, ctx):
        lv = _tod_level(ctx)
        src = bpy.data.collections.get(self.level) if self.level else None
        if lv is None or src is None:
            self.report({"WARNING"}, "No other level to copy from")
            return {"CANCELLED"}
        for k, *_r in TIMES:
            a, b = getattr(src.og_bake, "tod_" + k), getattr(lv.og_bake, "tod_" + k)
            b.world, b.lights = a.world, a.lights
        self.report({"INFO"}, f"Time of day worlds / light collections now the same as {src.name}'s")
        return {"FINISHED"}


class OG_OT_BakeCurveInit(bpy.types.Operator):
    """Create the level's light curve (kept in a hidden node group)"""
    bl_idname = "og.bake_curve_init"
    bl_label = "Set Up Curve"
    bl_options = {"REGISTER", "UNDO"}

    col: bpy.props.StringProperty(options={"HIDDEN"})   # (a collection's: the custom actors'; empty: the level's)

    def execute(self, ctx):
        col, _m = _level_curve(ctx, self.col)
        if col is None:
            return {"CANCELLED"}
        curve_group(col, create=True)
        return {"FINISHED"}


def _level_curve(ctx, name=""):
    """The bake settings' collection (`name`: the custom actors' one, else the active level) and its curve."""
    if name:
        col = bpy.data.collections.get(name)
    else:
        from .collections import _active_level_col
        col = _active_level_col(ctx.scene)
    return col, (curve_mapping(col) if col is not None else None)


class OG_OT_BakeCurveSave(bpy.types.Operator):
    """Save the current curve as a preset (kept in this .blend file)"""
    bl_idname = "og.bake_curve_save"
    bl_label = "Save Curve Preset"
    bl_options = {"REGISTER", "UNDO"}

    name: bpy.props.StringProperty(name="Name", default="My curve")
    col: bpy.props.StringProperty(options={"HIDDEN"})

    def invoke(self, ctx, event):
        return ctx.window_manager.invoke_props_dialog(self)

    def execute(self, ctx):
        col, m = _level_curve(ctx, self.col)
        name = self.name.strip()
        if m is None or not name:
            return {"CANCELLED"}
        d = user_presets(); d[name] = mapping_points(m); _save_user_presets(d)
        col.og_bake.curve_preset = _USER + name
        self.report({"INFO"}, f"Saved curve preset '{name}'")
        return {"FINISHED"}


class OG_OT_BakeCurveUpdate(bpy.types.Operator):
    """Overwrite the selected saved preset with the current curve"""
    bl_idname = "og.bake_curve_update"
    bl_label = "Update Curve Preset"
    bl_options = {"REGISTER", "UNDO"}

    col: bpy.props.StringProperty(options={"HIDDEN"})

    def execute(self, ctx):
        col, m = _level_curve(ctx, self.col)
        if m is None or not col.og_bake.curve_preset.startswith(_USER):
            return {"CANCELLED"}
        name = col.og_bake.curve_preset[len(_USER):]
        d = user_presets(); d[name] = mapping_points(m); _save_user_presets(d)
        self.report({"INFO"}, f"Updated curve preset '{name}'")
        return {"FINISHED"}


class OG_OT_BakeCurveRemove(bpy.types.Operator):
    """Delete the selected saved preset (the curve itself stays)"""
    bl_idname = "og.bake_curve_remove"
    bl_label = "Remove Curve Preset"
    bl_options = {"REGISTER", "UNDO"}

    col: bpy.props.StringProperty(options={"HIDDEN"})

    def execute(self, ctx):
        col, m = _level_curve(ctx, self.col)
        p = col.og_bake.curve_preset if col is not None else ""
        if not p.startswith(_USER):
            return {"CANCELLED"}
        d = user_presets(); d.pop(p[len(_USER):], None); _save_user_presets(d)
        col.og_bake["curve_preset"] = _FIXED_IDS["CUSTOM"]           # -> Custom (keeps the curve)
        self.report({"INFO"}, f"Removed curve preset '{p[len(_USER):]}'")
        return {"FINISHED"}


CLASSES = (*_palette.CLASSES, OGTodTime, OGBakeSettings, OG_OT_ShowBakeAttr, OG_OT_TodNewLights, OG_OT_TodNewWorld, OG_OT_TodSelectLights, OG_OT_TodUseWorld, OG_OT_TodDefaultWorlds,
           OG_OT_TodDefaultSuns, OG_OT_TodCopyFrom, OG_OT_BakeCurveInit, OG_OT_BakeCurveSave, OG_OT_BakeCurveUpdate, OG_OT_BakeCurveRemove)


def register_props():
    bpy.types.Collection.og_bake = bpy.props.PointerProperty(type=OGBakeSettings)
    # an addon reload can leave the previous module's handlers registered
    for hl in (bpy.app.handlers.object_bake_cancel, bpy.app.handlers.object_bake_complete):
        for f in [f for f in hl if getattr(f, "__module__", "").endswith(".bake")]:
            hl.remove(f)
    bpy.types.WindowManager.og_bake_status = bpy.props.StringProperty(default="")
    if _on_cancel not in bpy.app.handlers.object_bake_cancel:
        bpy.app.handlers.object_bake_cancel.append(_on_cancel)
    if _on_complete not in bpy.app.handlers.object_bake_complete:
        bpy.app.handlers.object_bake_complete.append(_on_complete)
    if _on_load not in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.append(_on_load)
    if _migrate_presets not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_migrate_presets)


def unregister_props():
    if _on_cancel in bpy.app.handlers.object_bake_cancel:
        bpy.app.handlers.object_bake_cancel.remove(_on_cancel)
    if _on_complete in bpy.app.handlers.object_bake_complete:
        bpy.app.handlers.object_bake_complete.remove(_on_complete)
    if _on_load in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(_on_load)
    if _migrate_presets in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_migrate_presets)
    try: _palette.cancel_timers()            # (a pending palette preview refresh)
    except Exception: pass
    try: del bpy.types.WindowManager.og_bake_status
    except Exception: pass
    try: del bpy.types.Collection.og_bake
    except Exception: pass
