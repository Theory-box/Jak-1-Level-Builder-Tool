"""Game View (Kuitar's 1:1 visual overlay), step 1: the level overlay.

Drawn over the 3D view in Solid mode with the GPU (nothing is created: materials, colour layers and the GLB export are
never touched): each level's exported Geometry meshes as the game draws its background (tfrag3.vert / .frag):
    out = saturate(T * 2 * C), C = sum_k w_k * palette_k (the 8 time-of-day layers as the GLB carries them: game bytes,
    palette.mesh_vectors: the builder's fallback rules, Color Depth), then the fog mix.
The slot weights w_k come from the level's mood at the hour (mood.gc update-mood-palette: two slots at a time, rounded
to 1/64; fixed-slot mood functions: one slot), the fog from the active level's mood (update-mood-fog: unrounded lerp of
the fog table; clear = lerp(clear at start, clear at end) over start..end, clamped; mix = (255 - clear) / 255).
Textures: Blender's own GPU texture of the material's Base Color image (gpu.texture.from_image: Blender's mipmaps and
anisotropic filtering as set in the preferences; nothing uploaded by the add-on); Blender decodes sRGB images to linear
(SRGB8_A8) and may premultiply: the shader undoes both, so the game's bytes come out (texture_flags). Closest images:
texelFetch at full size (the game's GL_NEAREST, no mipmaps); Linear: textureGrad (mipmaps) of the repeated / clamped
UV. No texture: the builder's 16x16 debug checkerboard. Alpha: the glTF mode Blender's exporter derives from the nodes
(4.2+: no blend_method; asked to Blender's exporter itself: io_scene_gltf2 search_node_tree.gather_alpha_info, a port
when it can't be imported; OPAQUE: none; MASK: discard below int(cutoff * 127) / 127; BLEND: src-alpha blend, no depth
write, drawn last back to front by centre: BLEND objects aren't merged, a chunk each). Vertex colours / alpha: the time
of day layers when the level has them (export_attributes), else COLOR_0 as the exporter writes it (Vertex Color
"Active": the render layer with alpha when the material reads no colour attribute; the material's colour attribute,
alpha only when the alpha reads one and the mode isn't OPAQUE; alpha read from a colour attribute but colour not: no
COLOR_0 at all, the builder's grey 0x80 / alpha 0xff). Game alpha = texture alpha x vertex alpha (the PS2 halvings
cancel: texture alpha >> 1, palette alpha / 2, x 4 in tfrag3.vert). Meshes: what the GLB export writes
(export/glb.exported_meshes with render-off ones: use_renderable is off). Blender's own Solid surface of
a BLEND or MASK mesh sits in the depth buffer (it would hide what's behind a glass / a hole and show its grey through:
up close, where the depth offset is tiny): when BLEND / MASK chunks are drawn, the level is drawn first into an
offscreen buffer of our own (opaque / mask, then the blended ones over it) and the BLEND / MASK surfaces copy that
buffer onto the view (depth tested against Blender's depth: Blender's objects in front stay; one behind a BLEND
surface or a MASK hole is hidden).
Environment maps (gltf_mesh_extract.cpp: a material with KHR_materials_specular = Specular Tint image (what is
reflected) and a metallic-roughness texture (Metallic image's blue / 4 = the reflection strength) becomes a TIE draw +
an ETIE second draw): added in the same pass, the game's etie.vert sphere-map UV from the camera-space normal and
position, x the mood's current-sun env colour (x 128/255, / 128 x 2) x the base draw's alpha (DST_ALPHA blend).

Speed (Kuitar: only recompute what was edited; big levels: thousands of objects): each object's mesh is read once into
numpy arrays per material (positions, UVs, the 8 colour layers as U8x4), keyed by (mesh pointer, loops, an edit
generation bumped by the depsgraph for that object only, the level's time of day / Color Depth). Static objects are
merged in world space into chunks per (level, material) of up to CHUNK_TRIS triangles: a frame is one draw per chunk
(a few hundred for a whole level) with the shader bound once, the per-frame uniforms set once, the per-level weights
and the per-material texture / alpha set when they change. An object that changes (moved, edited, unhidden, new) leaves
its chunks ("loose": its chunks are rebuilt once without it) and is drawn on its own with its matrix as a uniform, so
dragging / editing it rebuilds nothing more; after COMPACT_DELAY seconds without changes the loose objects are merged
back (their chunks rebuilt once). Hidden objects (per 3D view: local view, viewport visibility, Edit Mode) are re-read
only when the depsgraph says something other than a move changed, never on navigation. The hour, the weights and the
fog are uniforms (playing the clock rebuilds nothing). Textures cached per image, material info per material, the
object list per level, the mood tables per level. Nothing here writes properties or tags redraws from the draw.
Depth: the overlay writes depth and tests LESS_EQUAL (opaque / mask first, blend last without depth writes), each
vertex pulled toward the camera so it wins over Blender's own Solid surfaces of the same meshes (Solid mode leaves the
scene depth in the buffer at POST_VIEW: checked on 4.4): a constant DEPTH_BIAS (NDC: depth-buffer precision far away)
plus the depth of BIAS_M + BIAS_REL x the level's size in metres (-B c / w^2 in NDC: the chunks are in world space,
float32 rounding of world coordinates differs from Blender's object x matrix by about that much: near the camera a
constant NDC offset is a tiny distance and Blender's surface showed through), clamped half way to the near plane
(never clipped). Both grow with distance monotonically: the level's own depth order is kept. No backface culling: the
game's renderer (tfrag3 / tie3, opengl_renderer) never enables it.
Anti-aliasing (Features: Off / 2x / 4x / 8x; Blender's Python gpu API has no multisampled buffers: GPUOffScreen /
GPUTexture take no samples): supersampling. The level is drawn into a buffer of our own sqrt(n) times the view's
size a side (an RGBA16F colour texture + a depth texture in a GPUFrameBuffer: opaque / mask, the BLEND ones blended
over them, then the BLEND surfaces' and the MASK surfaces' depth alone, holes too), then the level's own geometry
is drawn again into the view with the "aares" shader (no alpha test: a MASK hole shows the level behind it): each
fragment box-averages its pixel's texels of the buffer (display values averaged like the
game's framebuffer, then the linear conversion), depth tested / written like a direct draw, so Blender's objects in
front still hide the level. (Not a full-view quad writing gl_FragDepth: Blender 4.4's GPUShaderCreateInfo has no
depth_write, so its GL backend declares gl_FragDepth depth_unchanged and the written depth was ignored: the level was
drawn over everything.) Edge pixels: only the ones the geometry covers are drawn (as Blender's own Solid surface of
the mesh), so the coverage c (0.5-1 there) is stretched to 0-1: the level's average mixed with the background colour
by 2 c - 1 (the full edge gradient, the silhouette half a pixel in). The buffer is kept per (window, view
size) and made again only when that or the setting changes; freed when the Game View is turned off / unregistered.
Off: the level is drawn into a scale-1 offscreen and every level surface (all modes, no alpha test) copies it onto
the view (the cover: Blender's own Solid surface of a level mesh never shows, holes / glass / edges show the game's
colour: the level behind, else the background / fog colour); with AA on, the resolve is that cover.
Edges (Cover edges): Blender's Solid surface is anti-aliased by Blender (its sample jitter / filter colours pixels whose
centre is outside the triangles; the outline option draws next to them), so a cover of the same triangles leaves a
thin ring of Blender's colour; the cover also draws every triangle edge as a 1-pixel line (GL lines touch the pixels an
edge passes through: about half a pixel of dilation) with the same shader: there the pixel's own coverage mixes the
level with the background colour (the AA gradient: coverage c, not stretched).
Material Preview: drawn there too with "Also in Material Preview" (off by default).
Building (big levels): the object arrays and chunks are built from the draw within BUILD_BUDGET seconds per frame
(nearest objects first; a timer redraws until done; chunks drawn as soon as they're full), kept when the Game View is
turned off (Keep built data) and freed on file load / unregister.
Play: the clock runs in the add-on; the panel's Hour slider shows a window-manager copy written LIVE_INTERVAL (no scene
property write: no depsgraph update, no add-on handlers run).
"""
from __future__ import annotations

import math
import time

import bpy
import numpy as np
from bpy.props import BoolProperty, EnumProperty, FloatProperty, PointerProperty

# ── constants found in the game ──────────────────────────────────────────────

# time-of-day.gc time-of-day-tick: frame += time-ratio (300) * time-adjust-ratio (1 at 60 fps) per frame, 300 ticks a
# second -> one game second per frame: 60 game seconds a real second -> 1 game hour = 60 real seconds (a day 24 min)
GAME_HOURS_PER_SECOND = 1.0 / 60.0
SLOT_COUNT = 8
DEPTH_BIAS = 5e-6           # NDC z offset toward the camera (x w in clip space): against z-fighting with Blender's
                            # surfaces (4.4 check: 49 fighting pixels at 0, none at 2e-5; was 2e-5 before depth writes)
BIAS_M = 1e-4               # + this many metres toward the camera (perspective views) ...
BIAS_REL = 5e-7             # ... + this x the largest world coordinate of the level (float32 rounding of world space)
PLAY_INTERVAL = 1.0 / 30.0  # play timer (s); redraws only when the drawn result changes
LIVE_INTERVAL = 0.1         # the panel's live Hour slider while playing (window-manager property, ~10 Hz)
BUILD_BUDGET = 0.010        # s of building per frame (objects' arrays, chunks): the rest in the next frames
BUILD_TICK = 1.0 / 60.0     # redraw timer while building
CHECKER = (0x30, 0xE0)      # gltf_util.cpp texture_pool_debug_checker: 16x16, 4-pixel cells (material without texture)
CHUNK_TRIS = 32768          # merged world-space chunk size (triangles) per (level, material)
COMPACT_DELAY = 1.5         # s without changes before loose (moved / edited) objects are merged back into chunks
SPACE_FORGET = 60.0         # s: a 3D view not drawn for this long stops keeping objects loose (closed views)
AA_SAMPLES = {"OFF": 1, "2X": 2, "4X": 4, "8X": 8}   # Anti-aliasing: samples per pixel (supersampled: sqrt(n) a side)
AA_MAX_PIXELS = 3840 * 2160 * 4   # the supersampled buffer's pixels at most (a 4K view at 4x; bigger: fewer samples)
AA_MAX_SCALE = 3.0          # (the resolve reads up to 4 x 4 texels per pixel: scale <= 3)

# ── state ────────────────────────────────────────────────────────────────────

_ST = {"handle": None, "playing": False, "h0": 0.0, "t0": 0.0, "speed": 1.0, "sig": None, "ui_t": 0.0,
       "error": "", "build_ms": 0.0, "draw_ms": 0.0, "submit_ms": 0.0, "first_ms": 0.0, "tris": 0, "objects": 0,
       "draws": 0, "chunks": 0, "loose": 0, "timer": False, "last_change": 0.0, "validate": False,
       "regroup": False, "pending": False, "initial": False, "order": None, "btimer": False, "bui_t": 0.0,
       "session": False, "build_frames": 0, "build_t0": 0.0, "build_wall_ms": 0.0, "extent": 0.0, "live_guard": False,
       "built": 0, "total": 0, "env_dirty": set(), "offscreen": False, "aa": 1, "aa_size": (0, 0)}
_GPU = {"shader": None, "env": None, "comp": None, "aares": None, "failed": False, "checker": None, "white": None,
        "fmt": None, "fmt_n": None, "offs": {}, "aa": {}, "aa_bad": False}
_ENV_SEEN: dict = {}   # material name -> its envmap state the objects' arrays were built with (normals or not)
_LIST: dict = {}       # "levels": [(level col name, [object names])], "key", "out": [(col, [objects])],
                       # "objs": {name: object}, "cols": {name: col}, "level_of": {object name: level col name}
_MESH_USERS: dict = {}  # mesh name -> object names (depsgraph Mesh updates -> those objects)
_GEN: dict = {}        # object name -> edit generation
_OBJ: dict = {}        # object name -> {"key", "parts": {material name: (pos, uv, cols, idx)}, "mats", "tris",
                       #                 "mw": matrix the chunks use, "lb": {material name: batch} (loose drawing)}
_MAT: dict = {}        # material name -> info dict
_TEX: dict = {}        # (image name, pointer) -> GPUTexture
_MOOD: dict = {}       # level col name -> resolved mood (plain data)
_GROUPS: dict = {}     # (level col name, material name) -> [chunk {"gk", "members", "tris", "batch", "dirty"}]
_HOME: dict = {}       # object name -> [its chunks]
_LOOSE: set = set()    # objects left out of their chunks (drawn one by one, or hidden)
_MOVED: set = set()    # loose objects waiting to be merged back (not hidden)
_DIRTY: set = set()    # objects the depsgraph touched since the last draw
_LVL: dict = {}        # level col name -> (time of day, color depth) the entries were built with
_VIS = {"gen": 0, "pgen": 0, "partial": {}, "spaces": {}}   # hidden objects per 3D view (space pointer)


# ── pure parts (tested headless) ─────────────────────────────────────────────

def timeline_rows(preset, fixed_slot, times):
    """24 palette rows (slot 1, slot 2, morph start, morph end) of a custom mood's timeline: the same as
    export/moods_export.timeline_rows, on plain data (times: [(enabled, hour)], padded to 8 like moods._fill)."""
    from .moods import DEFAULT_HOURS
    times = list(times) + [(True, DEFAULT_HOURS[i]) for i in range(len(times), 8)]
    if preset == "fixed":
        return [(fixed_slot, fixed_slot, 0.0, 0.0)] * 24
    peaks = sorted((h, i) for i, (on, h) in enumerate(times) if on)
    if not peaks:
        return [(0, 0, 0.0, 0.0)] * 24
    if len(peaks) == 1:
        return [(peaks[0][1], peaks[0][1], 0.0, 0.0)] * 24
    rows = []
    for h in range(24):
        prev = max((p for p in peaks if p[0] <= h), default=peaks[-1])
        k = peaks.index(prev)
        nxt = peaks[(k + 1) % len(peaks)]
        gap = (nxt[0] - prev[0]) % 24 or 24
        since = (h - prev[0]) % 24
        rows.append((prev[1], nxt[1], round(since / gap, 4), round(min(1.0, (since + 1) / gap), 4)))
    return rows


def _row_at(rows, hour):
    """(slot 1, slot 2, f) of an hour table at an hour (mood.gc: row int(h) mod 24, f = lerp(start, end, frac))."""
    h = int(math.floor(hour))
    frac = hour - h
    s1, s2, a, b = rows[h % 24]
    return int(s1), int(s2), (1.0 - frac) * a + frac * b


def palette_weights(rows, hour, fixed=None):
    """The 8 slot weights (times[k].w) at an hour: update-mood-palette (two slots, n = int(0.5 + 64 f): (64 - n) / 64
    and n / 64; one slot: 1); fixed (update-mood-quick moods): that slot only. Clamped 0-2 (the game's range)."""
    w = [0.0] * SLOT_COUNT
    if fixed is not None:
        w[int(fixed)] = 1.0
        return w
    s1, s2, f = _row_at(rows, hour)
    if s1 == s2:
        w[s1] = 1.0
    else:
        n = int(math.floor(0.5 + 64.0 * f))
        w[s1] = min(2.0, max(0.0, (64 - n) / 64.0))
        w[s2] = min(2.0, max(0.0, n / 64.0))
    return w


_NO_FOG = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)   # an empty mood-fog entry (all zero: fully fogged, like the game)


def fog_at(rows, table, hour, fixed=None):
    """The fog at an hour: (r, g, b bytes, start m, end m, clear at start, clear at end) lerped by the fog hour table
    (update-mood-fog, unrounded); fixed: that slot's entry (update-mood-quick)."""
    if fixed is not None:
        return tuple(table[int(fixed)] or _NO_FOG)
    s1, s2, f = _row_at(rows, hour)
    a, b = table[s1] or _NO_FOG, table[s2] or _NO_FOG
    return tuple(x + (y - x) * f for x, y in zip(a, b))


def fog_mix(depth, fog):
    """How much fog colour a point at this camera depth (m) gets: clear = lerp(clear at start, clear at end) over
    start..end, clamped between the two; mix = (255 - clear) / 255 (fog intensity 1)."""
    _r, _g, _b, start, end, cs, ce = fog
    span = end - start
    t = (depth - start) / span if span > 0.0 else (0.0 if depth < start else 1.0)
    clear = cs + (ce - cs) * t
    clear = min(max(clear, min(cs, ce)), max(cs, ce))
    return min(1.0, max(0.0, (255.0 - clear) / 255.0))


def env_at(rows, table, hour, fixed=None):
    """The envmap tint at an hour (Tie3 envmap_tod_tint): the mood's current-sun env colour (update-mood-sky-texture:
    the sun table lerped by the sky hour table, unrounded; fixed: that slot), x 0.5019608 (time-of-day.gc), / 128 x 2
    (Tie3.cpp, Jak 1) -> (r, g, b, 0) multipliers. table: [(r, g, b) bytes or None] x 8."""
    if fixed is not None:
        c = table[int(fixed)] or (0.0, 0.0, 0.0)
    else:
        s1, s2, f = _row_at(rows, hour)
        a, b = table[s1] or (0.0, 0.0, 0.0), table[s2] or (0.0, 0.0, 0.0)
        c = tuple(x + (y - x) * f for x, y in zip(a, b))
    k = 0.5019608 / 128.0 * 2.0
    return (c[0] * k, c[1] * k, c[2] * k, 0.0)


_LINEAR_SPACES = ("Non-Color", "Raw", "Generic Data", "ACEScg", "ACES2065-1", "Utility - Raw")


def texture_flags(fmt, is_float, space, alpha_mode):
    """(decode, unpremultiply) for Blender's GPU texture of an image (gpu.texture.from_image: "colors in scene linear,
    premultiplied or straight matching the image's alpha mode"), so the shader gets the stored values back (what the
    GLB carries): SRGB8_A8 (8-bit sRGB images): linear -> sRGB; a float texture of a non-linear image (Blender
    converted it): linear -> sRGB; RGBA8 (Non-Color / data bytes) or linear images: as is. Premultiplied
    (BKE_image_has_gpu_texture_premultiplied_alpha): float buffers unless Straight, byte buffers when Premultiplied."""
    fmt = str(fmt or "").upper()
    linear_space = str(space).startswith("Linear") or str(space) in _LINEAR_SPACES
    if fmt.startswith("SRGB"):
        dec = 1.0
    elif (fmt.endswith("F") or is_float) and not linear_space:
        dec = 1.0
    else:
        dec = 0.0
    if alpha_mode in ("CHANNEL_PACKED", "NONE"):
        pre = False                 # (alpha doesn't affect the colours: never premultiplied, float or byte)
    else:
        pre = (alpha_mode != "STRAIGHT") if is_float else (alpha_mode == "PREMUL")
    return dec, 1.0 if pre else 0.0


def depth_offset(zn, w, neg_b, metres, bias=None):
    """The vertex shader's depth offset (NDC z after the offset) of a point at NDC z zn, clip w (= view depth in a
    perspective view): zn - DEPTH_BIAS - (-B) x metres / w^2 (the depth of `metres` closer at this distance; B: the
    projection's [2][3]), never past half way to the near plane. neg_b 0 (orthographic): the constant only."""
    bias = DEPTH_BIAS if bias is None else bias
    if neg_b > 0.0 and w > 1e-6:
        return max(zn - bias - neg_b * metres / (w * w), 0.5 * (zn - 1.0))
    return zn - bias


def aa_target(vw, vh, mode, max_size=16384, max_pixels=AA_MAX_PIXELS):
    """The supersampled buffer for the Anti-aliasing setting: (width, height, scale) for a view of vw x vh pixels
    (scale = sqrt(samples) a side, lowered to fit the GPU's texture size / AA_MAX_PIXELS), None for Off (or when
    the view is too big for any gain: drawn directly)."""
    n = AA_SAMPLES.get(mode, 1)
    vw, vh = int(vw), int(vh)
    if n <= 1 or vw < 1 or vh < 1:
        return None
    s = min(math.sqrt(n), AA_MAX_SCALE, max_size / vw, max_size / vh, math.sqrt(max_pixels / float(vw * vh)))
    if s < 1.05:
        return None
    return min(int(math.ceil(vw * s - 1e-6)), max_size), min(int(math.ceil(vh * s - 1e-6)), max_size), s


def resolve_taps(x, s):
    """The resolve's box filter along one axis (the shader does the same): view pixel x covers [x s, (x + 1) s) of
    the supersampled buffer: [(texel, weight)], weights = the overlap (sum = s)."""
    a, b = x * s, (x + 1) * s
    i0 = int(math.floor(a))
    out = []
    for i in range(i0, i0 + 4):
        w = min(b, i + 1.0) - max(a, float(i))
        if w > 0.0:
            out.append((i, w))
    return out


def clock_hour(h0, seconds, speed):
    """The play clock: the hour after this many real seconds at this speed (1 = the game's clock)."""
    return (h0 + seconds * speed * GAME_HOURS_PER_SECOND) % 24.0


def hour_text(h):
    m = int(round((h % 24.0) * 60.0)) % (24 * 60)
    return f"{m // 60:02d}:{m % 60:02d}"


def classify(updates):
    """What depsgraph updates mean for the caches. updates: [(kind, name, geometry, shading, transform)] ->
    {"list": rebuild the object lists, "objects": names to rebuild, "meshes": mesh names, "materials": material info
    to re-read, "images": textures to reload, "moods": re-read the moods, "moved": objects whose matrix may have
    changed}. Moving an object rebuilds no mesh (it leaves its chunk and is drawn with its matrix as a uniform)."""
    out = {"list": False, "objects": set(), "meshes": set(), "materials": False, "images": set(), "moods": False,
           "moved": set()}
    for kind, name, geom, shading, transform in updates:
        if kind == "Collection":
            out["list"] = True
        elif kind == "Scene":
            out["moods"] = True                 # (the playing clock writes no scene property: not from playing)
        elif kind == "Object":
            if geom or shading:
                out["objects"].add(name)
            elif transform:
                out["moved"].add(name)
            else:
                out["list"] = True          # (hide_render, set_invisible ...: re-read which objects are drawn)
        elif kind == "Mesh":
            out["meshes"].add(name)
        elif kind in ("Material", "ShaderNodeTree", "NodeTree"):
            out["materials"] = True
        elif kind == "Image":
            out["images"].add(name)
    return out


# ── mood resolution (plain data from the scene) ─────────────────────────────

def _vanilla_fog(e):
    if not e:
        return None
    c, d = e["fog_color"], e["fog_dists"]
    return (float(c[0]), float(c[1]), float(c[2]), d[0] / 4096.0, d[1] / 4096.0, float(d[2]), float(d[3]))


def _interp(v, pick, m):
    if pick.startswith("vanilla:"):
        rows = v.get("interp", {}).get(pick[8:])
        if rows:
            return rows
    return timeline_rows(m.time_preset, m.fixed_slot, [(t.enabled, t.hour) for t in m.times])


def _custom_fog_table(scene, m, v, seen=()):
    from .moods import table_source
    src = table_source(m, "fog")
    if src.startswith("vanilla:"):
        return [_vanilla_fog(e) for e in (v.get("fog", {}).get(src[8:]) or [None] * 8)]
    if src.startswith("mood:"):
        o = next((x for x in scene.og_moods if x.name == src[5:]), None)
        if o is not None and o.name not in seen:
            return _custom_fog_table(scene, o, v, seen + (m.name,))
        return [None] * 8
    over = [None] * 8
    if m.match_level and m.match_fog:
        try:
            from .moods import level_lighting
            over = [(g or {}).get("fog") for g in level_lighting(m, scene)]
        except Exception:
            pass
    out = []
    for i in range(8):
        if i >= len(m.fog):                    # (a new mood's missing slots: the defaults, like moods._fill)
            out.append((0.63 * 255, 0.59 * 255, 0.78 * 255, 64.0, 1640.0, 255.0, 25.5))
            continue
        e = m.fog[i]
        if not e.enabled:
            out.append(None)
            continue
        c = over[i] or e.color
        out.append((c[0] * 255.0, c[1] * 255.0, c[2] * 255.0, e.start, e.end, e.clear_start, e.clear_end))
    return out


def _vanilla_env(rows):
    return [tuple(float(x) for x in e["env_color"][:3]) if e and e.get("env_color") else None
            for e in (rows or [None] * 8)]


def _custom_env_table(scene, m, v, seen=()):
    """The env colours (bytes) of a custom mood's sun table (export/moods_export: e.env x 255; disabled: None)."""
    from .moods import table_source
    src = table_source(m, "sun")
    if src.startswith("vanilla:"):
        return _vanilla_env(v.get("sun", {}).get(src[8:]))
    if src.startswith("mood:"):
        o = next((x for x in scene.og_moods if x.name == src[5:]), None)
        if o is not None and o.name not in seen:
            return _custom_env_table(scene, o, v, seen + (m.name,))
        return [None] * 8
    out = []
    for i in range(8):
        if i >= len(m.sun):                    # (a new mood's missing slots: the defaults)
            out.append((255.0, 0.88 * 255, 0.38 * 255))
            continue
        e = m.sun[i]
        out.append(tuple(c * 255.0 for c in e.env) if e.enabled else None)
    return out


def resolve_mood(scene, col):
    """{label, palette, fog_rows, fog, sky_rows, env, fixed, lock} of a level: its custom mood (this file) or the game's
    mood by name;
    fixed: the slot of a fixed-time mood function (bake.FIXED_TIME_MOODS: update-mood-quick slot 0); lock: a custom
    mood function's Lock time hour."""
    from . import db, moods
    from .level_settings import mood_name, mood_func_value
    from .bake import FIXED_TIME_MOODS
    v = db.vanilla_moods()
    interp = v.get("interp", {})
    default_rows = interp.get("default-interp-table") or [(2, 2, 0.0, 0.0)] * 24
    m = moods.level_mood(scene, col)
    if m is not None:
        out = dict(label=f"{m.name} (this file)", palette=_interp(v, m.palette_interp, m),
                   fog_rows=_interp(v, m.fog_interp, m), fog=_custom_fog_table(scene, m, v),
                   sky_rows=_interp(v, m.sky_interp, m), env=_custom_env_table(scene, m, v))
    else:
        name = mood_name(col)
        info = v.get("moods", {}).get(name)
        label = f"{name} (game)"
        if info is None:
            info = v.get("moods", {}).get("default", {})
            label = f"{name} (not a game mood: the default one)"
        out = dict(label=label, palette=interp.get(info.get("palette-interp"), default_rows),
                   fog_rows=interp.get(info.get("fog-interp"), default_rows),
                   fog=[_vanilla_fog(e) for e in (v.get("fog", {}).get(info.get("mood-fog-table", name)) or [None] * 8)],
                   sky_rows=interp.get(info.get("sky-texture-interp"), default_rows),
                   env=_vanilla_env(v.get("sun", {}).get(info.get("mood-sun-table", name))))
    out["fixed"] = out["lock"] = None
    try:
        fn = mood_func_value(getattr(col, "og_level", None), mood_name(col)).lstrip("'")
        if fn.startswith("update-mood-") and fn[len("update-mood-"):] in FIXED_TIME_MOODS:
            out["fixed"] = 0
            out["label"] += ", fixed time"
        f = moods.level_func(scene, col)
        if f is not None and f.time_mode == "lock":
            out["lock"] = float(f.lock_hour)
    except Exception:
        pass
    return out


def level_mood(scene, col):
    d = _MOOD.get(col.name)
    if d is None:
        d = _MOOD[col.name] = resolve_mood(scene, col)
    return d


def level_state(scene, col, hour):
    """(weights, fog) of a level at an hour."""
    d = level_mood(scene, col)
    h = d["lock"] if d["lock"] is not None else hour
    return palette_weights(d["palette"], h, d["fixed"]), fog_at(d["fog_rows"], d["fog"], h, d["fixed"])


def level_env(scene, col, hour):
    """The envmap tint of a level at an hour (env_at)."""
    d = level_mood(scene, col)
    h = d["lock"] if d["lock"] is not None else hour
    return env_at(d["sky_rows"], d["env"], h, d["fixed"])


# ── scene properties ─────────────────────────────────────────────────────────

def _upd_redraw(self, context):
    """(a property update: a named function, not a lambda: with string annotations a lambda gets no module globals)"""
    _redraw()


def _redraw(ui=False, view=True):
    try:
        for w in bpy.context.window_manager.windows:
            for a in w.screen.areas:
                if a.type != "VIEW_3D":
                    continue
                for r in a.regions:
                    if (view and r.type == "WINDOW") or (ui and r.type == "UI"):
                        r.tag_redraw()
    except Exception:
        pass


def solid_everywhere(keep_material=False):
    """Every 3D view of every screen (all windows, all workspaces) in Solid mode (Kuitar: turning the Game View on
    switches to Solid by itself); keep_material (Also in Material Preview): those stay."""
    n = 0
    try:
        for scr in bpy.data.screens:
            for a in scr.areas:
                if a.type != "VIEW_3D":
                    continue
                for s in a.spaces:
                    if s.type == "VIEW_3D" and s.shading.type != "SOLID" and \
                            not (keep_material and s.shading.type == "MATERIAL"):
                        s.shading.type = "SOLID"
                        n += 1
    except Exception:
        pass
    return n


def _enabled_update(self, ctx):
    if not self.enabled:
        pause(write=False)
    else:
        solid_everywhere(self.also_material)
    sync_handlers()
    _redraw(ui=True)


def _hour_update(self, ctx):
    if _ST["playing"]:
        _ST["h0"], _ST["t0"] = self.hour % 24.0, time.perf_counter()
    _redraw()


def _speed_update(self, ctx):
    if _ST["playing"]:
        now = time.perf_counter()
        _ST["h0"], _ST["t0"], _ST["speed"] = current_hour(self, now), now, self.speed
    _redraw()


def _live_update(self, ctx):
    """The live Hour slider (window manager) dragged while playing: the clock goes on from there (the timer's own
    writes are ignored)."""
    if _ST["live_guard"] or not _ST["playing"]:
        return
    _ST["h0"], _ST["t0"] = float(self.og_game_view_hour) % 24.0, time.perf_counter()
    _redraw()


def _aa_update(self, ctx):
    """(the old setting's buffers are freed: the next frame makes the new size)"""
    _free_aa()
    _GPU["aa_bad"] = False
    _redraw(ui=True)


def _set_live(h):
    """Write the live Hour (window-manager property: not in the depsgraph, so no depsgraph update / handlers)."""
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None or not hasattr(wm, "og_game_view_hour"):
        return
    _ST["live_guard"] = True
    try:
        wm.og_game_view_hour = h % 24.0
    except Exception:
        pass
    finally:
        _ST["live_guard"] = False


class OGGameView(bpy.types.PropertyGroup):
    """Game View: the scene's overlay settings (saved with the file)."""
    enabled: BoolProperty(name="Game View", default=False, update=_enabled_update,
                          description="Draw the level as the game shows it over the 3D view (Solid mode): textures x "
                                      "the time of day vertex colours x 2, the mood's fog. Viewport only: nothing in "
                                      "the file or the export changes")
    hour: FloatProperty(name="Hour", default=12.0, min=0.0, max=24.0, precision=2, step=10, update=_hour_update,
                        description="The time of day shown (0-24, the whole scene). Each level mixes its colour "
                                    "layers by its mood's hour table")
    speed: FloatProperty(name="Speed", default=1.0, min=0.0, soft_max=120.0, precision=1, step=100,
                         update=_speed_update,
                         description="Play speed: 1 = the game's clock (a game hour is 60 real seconds, a day 24 "
                                     "minutes); 60 = an hour a second")
    show_geometry: BoolProperty(name="Level geometry", default=True, update=_upd_redraw,
                                description="The levels' exported Geometry meshes: texture x vertex colours")
    show_fog: BoolProperty(name="Fog", default=True, update=_upd_redraw,
                           description="The active level's mood fog at the hour (distance from the view)")
    aa: EnumProperty(name="Anti-aliasing", default="4X", update=_aa_update,   # (4X once the window check passes)
                     items=(("OFF", "Off", "No smoothing: the level is drawn straight into the 3D view (fastest)"),
                            ("2X", "2x", "2 samples a pixel (1.4 x the view's size a side): light smoothing"),
                            ("4X", "4x", "4 samples a pixel (2 x 2): smooth edges, the texels stay sharp"),
                            ("8X", "8x", "8 samples a pixel (2.8 x 2.8): smoothest, the most GPU work")),
                     description="Smooth the level's edges: drawn into a bigger buffer of its own (supersampled), "
                                 "then averaged down onto the 3D view (Blender's objects in front still hide it). "
                                 "Costs GPU time and memory per sample; Off draws directly")
    edge_cover: BoolProperty(name="Cover edges", default=True, update=_upd_redraw,
                             description="Also draw the level's triangle edges (1-pixel lines) over Blender's own "
                                         "anti-aliased edge of the meshes: no ring of Blender's Solid colour around "
                                         "them (one more line draw per chunk)")
    also_material: BoolProperty(name="Also in Material Preview", default=False, update=_upd_redraw,
                                description="Draw the Game View in Material Preview too (else Solid only; turning "
                                            "the Game View on leaves Material Preview views as they are)")
    keep_cache: BoolProperty(name="Keep built data", default=True,
                             description="Keep the meshes' arrays and GPU chunks when the Game View is turned off "
                                         "(turning it on again is instant; uses memory). Freed on file load")
    linear_fix: BoolProperty(name="Linear framebuffer", default=True,   # (checked: linear on 4.4 OpenGL and 5.3 Vulkan)
                             update=_upd_redraw,
                             description="Developer: the 3D view's draw buffer is linear on this Blender / GPU: the "
                                         "overlay's colours are converted so the screen shows the game's bytes")


def settings(scene=None):
    sc = scene or getattr(bpy.context, "scene", None)
    return getattr(sc, "og_game_view", None) if sc is not None else None


def current_hour(vo, now=None):
    if _ST["playing"]:
        return clock_hour(_ST["h0"], (time.perf_counter() if now is None else now) - _ST["t0"], _ST["speed"])
    return (vo.hour if vo is not None else 12.0) % 24.0


# ── play ────────────────────────────────────────────────────────────────────

def play(vo):
    if _ST["playing"]:
        return
    _ST.update(playing=True, h0=vo.hour % 24.0, t0=time.perf_counter(), speed=vo.speed, sig=None, ui_t=0.0)
    _set_live(vo.hour)
    if not _ST["timer"] and not bpy.app.background:
        _ST["timer"] = True
        bpy.app.timers.register(_tick, first_interval=0.0)
    _redraw(ui=True)


def pause(write=True):
    """Stop the clock (write: the hour it reached goes into the Hour field)."""
    if not _ST["playing"]:
        return
    h = current_hour(None)
    _ST["playing"] = False
    if write:
        vo = settings()
        if vo is not None:
            vo.hour = h
    _redraw(ui=True)


def _signature(scene, hour):
    """What the drawn result depends on at this hour (rounded): the timer redraws only when it changes."""
    from .collections import _all_level_collections
    out = []
    for col in _all_level_collections(scene):
        w, f = level_state(scene, col, hour)
        out.append((tuple(w), tuple(round(x, 2) for x in f)))
    return tuple(out)


def _tick():
    if not _ST["playing"]:
        _ST["timer"] = False
        return None
    try:
        sc = bpy.context.scene
        vo = settings(sc)
        if vo is None or not vo.enabled:
            _ST["playing"] = _ST["timer"] = False
            return None
        now = time.perf_counter()
        hour = current_hour(vo, now)
        sig = _signature(sc, hour)
        if sig != _ST["sig"]:
            _ST["sig"] = sig
            _redraw()
        if now - _ST["ui_t"] >= LIVE_INTERVAL:      # (the live Hour slider: a window-manager property, ~10 Hz)
            _ST["ui_t"] = now
            _set_live(hour)
            _redraw(ui=True, view=False)
    except Exception:
        import traceback
        traceback.print_exc()
        _ST["playing"] = _ST["timer"] = False
        return None
    return PLAY_INTERVAL


# ── caches ──────────────────────────────────────────────────────────────────

def clear_caches():
    _LIST.clear(); _MESH_USERS.clear(); _OBJ.clear(); _MAT.clear(); _TEX.clear(); _MOOD.clear()
    _GROUPS.clear(); _HOME.clear(); _LOOSE.clear(); _MOVED.clear(); _DIRTY.clear(); _LVL.clear(); _ENV_SEEN.clear()
    _VIS.update(gen=_VIS["gen"] + 1, partial={}, spaces={})
    _ST.update(first_ms=0.0, build_ms=0.0, validate=False, regroup=False, pending=False, initial=False, order=None,
               session=False, build_frames=0, build_wall_ms=0.0, extent=0.0, built=0, total=0, env_dirty=set())
    _free_offscreens()


def _free_offscreens():
    for o in _GPU["offs"].values():
        try:
            o.free()
        except Exception:
            pass
    _GPU["offs"] = {}
    _free_aa()


def _free_aa():
    """The Anti-aliasing buffers (framebuffer + colour / depth textures; textures are freed with their last
    reference)."""
    for t in _GPU.get("aa", {}).values():
        free = getattr(t.get("fb"), "free", None)
        if free is not None:
            try:
                free()
            except Exception:
                pass
    _GPU["aa"] = {}


def level_objects(scene):
    """[(level col, [objects])]: each level's meshes the GLB export writes (export/glb.exported_meshes with the
    render-off ones: the collection exporter runs with use_renderable / use_visible off, so render-off objects and
    collections are exported and drawn by the game; skip_export folders aren't), without invisible collision
    (set_invisible) and Collision Only. Cached (with the objects themselves: no name lookups per frame); rebuilt
    when the depsgraph says collections / object properties changed, on undo / load, when the active level or the
    number of objects changed. A rebuild sets _LIST["fresh"] (the chunks sync with it at the next draw)."""
    from .collections import _all_level_collections
    key = (scene.name, getattr(getattr(scene, "og_props", None), "active_level", ""), len(bpy.data.objects))
    if _LIST.get("key") == key and _LIST.get("levels") is not None and _LIST.get("out") is not None:
        return _LIST["out"]
    from .export.glb import exported_meshes, find_sub_collection
    out, levels, objs_by, cols, level_of = [], [], {}, {}, {}
    _MESH_USERS.clear()
    for col in _all_level_collections(scene):
        coll_only = find_sub_collection(col, "Geometry", "Collision Only")
        skip = set(coll_only.all_objects) if coll_only is not None else set()
        objs = [o for o in exported_meshes(col, render_off=True)
                if o not in skip and not getattr(o, "set_invisible", False)]
        for o in objs:
            _MESH_USERS.setdefault(o.data.name, []).append(o.name)
            objs_by[o.name] = o
            level_of.setdefault(o.name, col.name)
        out.append((col, objs))
        cols[col.name] = col
        levels.append((col.name, [o.name for o in objs]))
    _LIST.update(levels=levels, key=key, out=out, objs=objs_by, cols=cols, level_of=level_of, fresh=True)
    return out


def apply_updates(c):
    """Apply classify()'s result to the caches (marks only: the work happens at the next draw)."""
    if c["list"]:
        _LIST.pop("levels", None)
    if c["moods"] or c["list"]:
        _MOOD.clear()
    touched = set(c["objects"])
    for mn in c["meshes"]:
        touched.update(_MESH_USERS.get(mn, ()))
    for n in touched:
        _GEN[n] = _GEN.get(n, 0) + 1
    _DIRTY.update(touched)
    if touched or c.get("moved"):
        _ST["pending"] = True
    _DIRTY.update(c.get("moved", ()))
    if c["list"] or c["moods"]:              # (hide / unhide, local collections, mode changes: every object again)
        _VIS["gen"] += 1
        _VIS["partial"] = {}
    elif touched:                            # (Edit Mode in / out: those objects only)
        _VIS["pgen"] += 1
        for n in touched:
            _VIS["partial"][n] = _VIS["pgen"]
    if c["materials"]:
        _MAT.clear()
        _ST["c0_check"] = True               # (the vertex colour rules read the materials: checked at the next draw)
    if c["images"]:
        for k in [k for k in _TEX if k[0] in c["images"]]:
            del _TEX[k]
        _MAT.clear()


@bpy.app.handlers.persistent
def _on_depsgraph(scene, depsgraph):
    if _ST["handle"] is None and not _OBJ:
        _MOOD.clear()                          # (the panel's mood line; nothing else is cached while off)
        return
    # (off with Keep built data: the marks go on, so turning it on again rebuilds only what changed meanwhile)
    items = []
    for u in depsgraph.updates:
        i = u.id
        items.append((type(getattr(i, "original", i)).__name__ if not isinstance(i, bpy.types.Object) else "Object",
                      i.name, u.is_updated_geometry, u.is_updated_shading, u.is_updated_transform))
    apply_updates(classify(items))


@bpy.app.handlers.persistent
def _on_undo(*_a):
    # (undo keeps unchanged IDs where they were: their arrays / chunks stay; every object's key and matrix are compared
    # once at the next draw: re-read meshes (new pointers) are rebuilt, restored matrices leave their chunks)
    _LIST.clear(); _MAT.clear(); _MOOD.clear()
    _ST["validate"] = True
    _VIS["gen"] += 1
    _VIS["partial"] = {}
    _redraw()


@bpy.app.handlers.persistent
def _on_load(*_a):
    pause(write=False)
    clear_caches()
    _GEN.clear()
    sync_handlers()


# ── GPU ─────────────────────────────────────────────────────────────────────

_VERT = """
void main()
{
  vec4 C = c0 * w0.x + c1 * w0.y + c2 * w0.z + c3 * w0.w + c4 * w1.x + c5 * w1.y + c6 * w1.z + c7 * w1.w;
  vcol = min(C, vec4(1.0));
  vuv = uv;
  float d = -dot(depthRow, vec4(pos, 1.0));
  float span = fogDists.y - fogDists.x;
  float t = span > 0.0 ? (d - fogDists.x) / span : (d < fogDists.x ? 0.0 : 1.0);
  float clr = mix(fogDists.z, fogDists.w, t);
  clr = clamp(clr, min(fogDists.z, fogDists.w), max(fogDists.z, fogDists.w));
  vfog = clamp((255.0 - clr) / 255.0, 0.0, 1.0) * fogColor.w;
  gl_Position = mvp * vec4(pos, 1.0);
  /* toward the camera: misc.x NDC (precision far away) + misc.w metres (perspective: misc.z = -B of the projection,
     the NDC depth of a distance at depth w is -B / w^2 per metre), never past half way to the near plane */
  float w = gl_Position.w;
  if (misc.z > 0.0 && w > 1e-6) {
    float zn = gl_Position.z / w;
    float zb = zn - misc.x - misc.z * misc.w / (w * w);
    gl_Position.z = max(zb, 0.5 * (zn - 1.0)) * w;
  }
  else {
    gl_Position.z -= misc.x * w;
  }
#ifdef ENVMAP
  /* etie.vert (Tie3 envmap second draw) in the game's camera space (x right, y down, z forward) */
  vec3 p = (mv * vec4(pos, 1.0)).xyz;
  vec3 n = mat3(mv) * nrm;
  float ln = length(n);
  n = ln > 1e-12 ? n / ln : vec3(0.0, 0.0, 1.0);
  p = vec3(p.x, -p.y, -p.z);
  n = vec3(n.x, -n.y, -n.z);
  n.z -= 1.0;
  float nd = dot(p, n);
  vec3 r = p * n.z;
  float q = -0.5 / max(length(r), 1e-12);
  vec2 e = (n.xy * nd + r.xy) * q + 0.5;
  venv = vec2(e.x, 1.0 - e.y); /* (the game's t = 0 is the image's top row, Blender's v = 0 its bottom) */
#endif
}
"""
_FRAG_LIB = """
vec3 og_to_srgb(vec3 c)
{
  c = max(c, vec3(0.0));
  return mix(c * 12.92, 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055, step(vec3(0.0031308), c));
}

/* Blender's texture -> the stored values: f.y premultiplied (divide), f.x decoded to linear (encode again) */
vec4 og_decode(vec4 t, vec2 f)
{
  if (f.y > 0.5 && t.a > 0.0) {
    t.rgb /= t.a;
  }
  if (f.x > 0.5) {
    t.rgb = og_to_srgb(t.rgb);
  }
  return t;
}

vec4 og_fetch(sampler2D s, ivec2 p, ivec2 sz, float clampm)
{
  if (clampm < 0.5) {
    p = p - sz * ivec2(floor(vec2(p) / vec2(sz)));
  }
  else {
    p = clamp(p, ivec2(0), sz - ivec2(1));
  }
  return texelFetch(s, p, 0);
}

/* filt 0: the game's GL_NEAREST (full size texel); 1: Blender's sampler (linear, mipmaps, anisotropic per the
   preferences) on the repeated / clamped UV, mip level from the unwrapped UV (no seam lines) */
vec4 og_sample(sampler2D s, vec2 uv, float filt, float clampm)
{
  vec2 gx = dFdx(uv);
  vec2 gy = dFdy(uv);
  if (filt < 0.5) {
    ivec2 sz = max(textureSize(s, 0), ivec2(1));
    return og_fetch(s, ivec2(floor(uv * vec2(sz))), sz, clampm);
  }
  vec2 st = clampm < 0.5 ? fract(uv) : clamp(uv, 0.0, 1.0);
  return textureGrad(s, st, gx, gy);
}
"""
_FRAG = """
void main()
{
  vec4 T = og_decode(og_sample(image, vuv, params.y, params.z), texfx.xy);
  float a = T.a * vcol.a;
#ifdef ENVMAP
  /* the base draw's texture alpha = the metallic texture's blue / 4 (texture_pool_add_envmap_control_texture),
     x the vertex alpha x 2 (tfrag colours x 2, alpha x 2 more, halved in the palette) */
  float ctl = envp.y;
  if (envp.x > 0.5) {
    ctl = og_decode(og_sample(ctrl, vuv, params.y, params.z), texfx.zw).b;
  }
  ctl = floor(floor(ctl * 255.0 + 0.5) / 4.0) / 255.0;
  a = 2.0 * vcol.a * ctl;
#endif
  if (a < params.x) {
    discard;
  }
  vec3 rgb = clamp(T.rgb * 2.0 * vcol.rgb, 0.0, 1.0);
  rgb = mix(rgb, fogColor.rgb, vfog);
#ifdef ENVMAP
  /* the ETIE draw: env texture x tint (no fog), added with GL_DST_ALPHA (the base draw's alpha) */
  vec3 E = og_decode(og_sample(envtex, venv, envp.z, envp.w), envfx.xy).rgb;
  vec3 add = E * envTint.rgb * clamp(a, 0.0, 1.0);
  if (params.w > 0.5) {
    add /= max(a, 1.0 / 255.0); /* (blended: added after the blend in the game) */
  }
  rgb = clamp(rgb + add, 0.0, 1.0);
#endif
  if (misc.y > 0.5) {
    rgb = mix(rgb / 12.92, pow((rgb + 0.055) / 1.055, vec3(2.4)), step(vec3(0.04045), rgb));
  }
  FragColor = vec4(rgb, params.w > 0.5 ? clamp(a, 0.0, 1.0) : 1.0);
}
"""
_FRAG_COMP = """
void main()
{
  /* a BLEND surface shows the offscreen level (blended over what's behind it) at this pixel */
  vec4 B = texelFetch(behind, ivec2(gl_FragCoord.xy - texfx.xy), 0);
  if (misc.y < -1.0) {
    B += vcol * vfog * fogColor + vec4(vuv, params.x, texfx.z); /* (never: keeps the shared uniforms alive) */
  }
  /* (the offscreen holds the game's display values, blended like the game's bytes: linear framebuffer here) */
  vec3 rgb = clamp(B.rgb, 0.0, 1.0);
  if (misc.y > 0.5) {
    rgb = mix(rgb / 12.92, pow((rgb + 0.055) / 1.055, vec3(2.4)), step(vec3(0.04045), rgb));
  }
  FragColor = vec4(rgb, 1.0);
}
"""
_FRAG_AA = """
void main()
{
  /* Anti-aliasing, drawn with the level's own geometry (depth tested / written by the rasterizer like a direct draw:
     Blender's objects in front hide it). aaScl.z = 1: the alpha test again (unused: 0, a MASK surface's holes show
     the buffer, the level behind them, over Blender's own Solid surface of the mesh). This view pixel = the box
     average of the supersampled level buffer's texels it covers (aaScl.xy texels a side, weighted by the overlap);
     covered = the level drew there (depth < 1). */
  if (params.x > 0.0 && aaScl.z > 0.5) {
    vec4 T = og_decode(og_sample(image, vuv, params.y, params.z), texfx.xy);
    if (T.a * vcol.a < params.x) {
      discard;
    }
  }
  vec2 p = floor(gl_FragCoord.xy - aaRes.xy);
  vec2 s = aaScl.xy;
  vec2 a = p * s;
  vec2 b = a + s;
  ivec2 i0 = ivec2(floor(a));
  ivec2 sz = textureSize(aaCol, 0);
  vec3 sum = vec3(0.0);
  float cov = 0.0;
  float tot = 0.0;
  for (int j = 0; j < 4; j++) {
    float y0 = float(i0.y + j);
    float wy = min(b.y, y0 + 1.0) - max(a.y, y0);
    if (wy <= 0.0) {
      continue;
    }
    for (int i = 0; i < 4; i++) {
      float x0 = float(i0.x + i);
      float wx = min(b.x, x0 + 1.0) - max(a.x, x0);
      if (wx <= 0.0) {
        continue;
      }
      ivec2 q = clamp(i0 + ivec2(i, j), ivec2(0), sz - ivec2(1));
      float w = wx * wy;
      tot += w;
      float d = texelFetch(aaDep, q, 0).r;
      if (d < 1.0) {
        sum += w * texelFetch(aaCol, q, 0).rgb;
        cov += w;
      }
    }
  }
  /* aaScl.w = 0: only pixels whose centre the geometry covers are drawn, c >= ~0.5 at an edge: stretched to the
     full 0-1 gradient (the rest of the pixel is the background, Blender's own Solid surface of this mesh is under it).
     aaScl.w = 1 (Cover edges: the triangles' edges are drawn as lines too, the pixels outside the centres as well):
     the coverage as it is, and a pixel the level doesn't reach shows the background colour (over Blender's own
     anti-aliased edge of the mesh) */
  vec3 rgb = behindC.rgb;
  if (cov > 0.0) {
    float c = clamp(cov / max(tot, 1e-6), 0.0, 1.0);
    float k = aaScl.w > 0.5 ? c : clamp(2.0 * c - 1.0, 0.0, 1.0);
    rgb = mix(behindC.rgb, clamp(sum / cov, 0.0, 1.0), k);
  }
  else if (aaScl.w < 0.5) {
    discard;
  }
  if (misc.y < -1.0) {
    rgb += vfog * fogColor.rgb + vec3(vuv, texfx.z); /* (never: keeps the shared uniforms alive) */
  }
  if (misc.y > 0.5) {
    rgb = mix(rgb / 12.92, pow((rgb + 0.055) / 1.055, vec3(2.4)), step(vec3(0.04045), rgb));
  }
  FragColor = vec4(rgb, 1.0);
}
"""
_SHADER_KEY = {"base": "shader", "env": "env", "comp": "comp", "aares": "aares"}


def _shader(kind="base"):
    """The overlay's shaders: base (texture x colours x 2, fog), env (+ the envmap), comp (BLEND surfaces: copy the
    offscreen level)."""
    key = _SHADER_KEY[kind]
    bad = _GPU.setdefault("bad", set())
    if _GPU[key] is None and not _GPU["failed"] and kind not in bad and not bpy.app.background:
        try:
            _GPU[key] = _make_shader(kind)
        except Exception:
            import traceback
            traceback.print_exc()
            if kind == "base":
                _GPU["failed"] = True
                _ST["error"] = "The Game View shader didn't compile (see the console)"
            else:                               # (env: drawn without the envmap; comp: BLEND blended directly;
                bad.add(kind)                   #  aares: no anti-aliasing, drawn directly)
                _ST["error"] = f"The Game View {kind} shader didn't compile (see the console)"
    return _GPU[key]


def _make_shader(kind):
    """aares (the Anti-aliasing resolve, the base shader's inputs): the depth texture read as DEPTH_2D (plain reads,
    not a comparison sampler), else as FLOAT_2D (older builds)."""
    if kind != "aares":
        return _make_shader_dt(kind, None)
    err = None
    for dtype in ("DEPTH_2D", "FLOAT_2D"):
        try:
            return _make_shader_dt(kind, dtype)
        except Exception as ex:
            err = ex
    raise err


def _make_shader_dt(kind, dtype):
    import gpu
    env = kind == "env"
    info = gpu.types.GPUShaderCreateInfo()
    info.push_constant("MAT4", "mvp")
    info.push_constant("VEC4", "depthRow")
    info.push_constant("VEC4", "w0")
    info.push_constant("VEC4", "w1")
    info.push_constant("VEC4", "fogColor")       # rgb 0-1, w: fog on (1) / off (0)
    info.push_constant("VEC4", "fogDists")       # start m, end m, clear at start, clear at end
    info.push_constant("VEC4", "params")         # alpha min, linear filter, clamp, blend
    info.push_constant("VEC4", "misc")           # depth bias NDC, linear framebuffer, -B (perspective), bias metres
    info.push_constant("VEC4", "texfx")          # base: decode, unpremultiply; ctrl: decode, unpremultiply
    if env:                                      # (comp: texfx.xy = the viewport's origin)
        info.push_constant("MAT4", "mv")
        info.push_constant("VEC4", "envTint")
        info.push_constant("VEC4", "envp")       # ctrl texture, metallic (no texture), env filter, env clamp
        info.push_constant("VEC4", "envfx")      # env texture: decode, unpremultiply
    if kind == "aares":
        info.push_constant("VEC4", "aaRes")      # view origin x, y
        info.push_constant("VEC4", "aaScl")      # buffer texels a view pixel: x, y; z: alpha test (1) / not (0)
        info.push_constant("VEC4", "behindC")    # the background (display values)
    if kind == "comp":
        info.sampler(0, "FLOAT_2D", "behind")
    else:
        info.sampler(0, "FLOAT_2D", "image")
        if kind == "aares":
            info.sampler(1, "FLOAT_2D", "aaCol")
            info.sampler(2, dtype, "aaDep")
        if env:
            info.sampler(1, "FLOAT_2D", "ctrl")
            info.sampler(2, "FLOAT_2D", "envtex")
    info.vertex_in(0, "VEC3", "pos")
    info.vertex_in(1, "VEC2", "uv")
    for k in range(SLOT_COUNT):
        info.vertex_in(2 + k, "VEC4", f"c{k}")
    if env:
        info.vertex_in(2 + SLOT_COUNT, "VEC3", "nrm")
    iface = gpu.types.GPUStageInterfaceInfo(f"og_game_view_{kind}_iface")
    iface.smooth("VEC4", "vcol")
    iface.smooth("VEC2", "vuv")
    iface.smooth("FLOAT", "vfog")
    if env:
        iface.smooth("VEC2", "venv")
    info.vertex_out(iface)
    info.fragment_out(0, "VEC4", "FragColor")
    head = "#define ENVMAP\n" if env else ""
    info.vertex_source(head + _VERT)
    info.fragment_source(head + {"comp": _FRAG_COMP, "aares": _FRAG_LIB + _FRAG_AA}.get(kind, _FRAG_LIB + _FRAG))
    return gpu.shader.create_from_info(info)


def _vert_format(normals=False):
    key = "fmt_n" if normals else "fmt"
    if _GPU[key] is None:
        _GPU[key] = _make_vert_format(normals)
    return _GPU[key]


def _make_vert_format(normals=False):
    import gpu
    fmt = gpu.types.GPUVertFormat()
    fmt.attr_add(id="pos", comp_type="F32", len=3, fetch_mode="FLOAT")
    fmt.attr_add(id="uv", comp_type="F32", len=2, fetch_mode="FLOAT")
    for k in range(SLOT_COUNT):
        fmt.attr_add(id=f"c{k}", comp_type="U8", len=4, fetch_mode="INT_TO_FLOAT_UNIT")
    if normals:
        fmt.attr_add(id="nrm", comp_type="F32", len=3, fetch_mode="FLOAT")
    return fmt


def _gpu_texture(w, h, px):
    import gpu
    try:
        buf = gpu.types.Buffer("FLOAT", w * h * 4, px)
    except Exception:
        buf = gpu.types.Buffer("FLOAT", w * h * 4, px.tolist())
    return gpu.types.GPUTexture((w, h), format="RGBA16F", data=buf)


def checker_pixels():
    """The builder's debug checkerboard (16x16, 4-pixel cells, 0x30 / 0xe0 grey), opaque, as floats."""
    i = np.arange(16)
    on = ((i[:, None] // 4) & 1) ^ ((i[None, :] // 4) & 1)
    g = np.where(on, CHECKER[1], CHECKER[0]).astype(np.float32) / 255.0
    px = np.ones((16, 16, 4), np.float32)
    px[..., 0] = px[..., 1] = px[..., 2] = g
    return px.ravel()


def _checker():
    if _GPU["checker"] is None:
        _GPU["checker"] = _gpu_texture(16, 16, checker_pixels())
    return _GPU["checker"]


def _texture(img):
    """(GPU texture, (decode, unpremultiply)) of an image: Blender's own (gpu.texture.from_image: shared with the
    viewport, mipmapped / filtered per the preferences, nothing uploaded here); no image / an empty one: the checker."""
    if img is None:
        return _checker(), (0.0, 0.0)
    key = (img.name, img.as_pointer())
    t = _TEX.get(key)
    if t is None:
        t = (_checker(), (0.0, 0.0))
        try:
            if img.size[0] and img.size[1]:
                import gpu
                tex = gpu.texture.from_image(img)
                t = (tex, texture_flags(getattr(tex, "format", ""), bool(img.is_float),
                                        img.colorspace_settings.name, getattr(img, "alpha_mode", "STRAIGHT")))
        except Exception:
            import traceback
            traceback.print_exc()
        _TEX[key] = t
    return t


# ── materials ───────────────────────────────────────────────────────────────

def _upstream(sock, want, depth=8):
    """The first node of a type (want) feeding a socket (breadth first, depth-limited)."""
    todo, seen = [(sock, 0)], set()
    while todo:
        s, d = todo.pop(0)
        for link in s.links:
            n = link.from_node
            if n.name in seen:
                continue
            seen.add(n.name)
            if n.type in want:
                return n
            if d < depth:
                todo += [(i, d + 1) for i in n.inputs if i.is_linked]
    return None


_GLTF = {"mod": None, "tried": False}


def _gltf_search():
    """Blender's own glTF exporter node-tree search (io_scene_gltf2/blender/exp/material/search_node_tree.py, 4.2+:
    get_socket, gather_alpha_info, gather_color_info): the overlay asks it what the level export asks it. None when
    it can't be imported (the port below is used)."""
    if not _GLTF["tried"]:
        _GLTF["tried"] = True
        import importlib
        try:
            m = importlib.import_module("io_scene_gltf2.blender.exp.material.search_node_tree")
            if all(hasattr(m, k) for k in ("get_socket", "gather_alpha_info", "gather_color_info")):
                _GLTF["mod"] = m
        except Exception:
            pass
    return _GLTF["mod"]


class _Nav:
    """A port of the exporter's NodeNav (search_node_tree.py:203; reroutes followed, node groups not)."""
    __slots__ = ("node", "ins", "outs", "moved")

    def __init__(self, node, ins=None, outs=None):
        self.node, self.ins, self.outs, self.moved = node, ins, outs, False

    def copy(self):
        n = _Nav(self.node, self.ins, self.outs)
        n.moved = self.moved
        return n

    def assign(self, o):
        self.node, self.ins, self.outs, self.moved = o.node, o.ins, o.outs, o.moved

    def sel(self, s):
        if s is None:
            return
        if isinstance(s, int):
            self.ins = self.node.inputs[s]
        elif isinstance(s, str):
            if s.startswith("#"):
                x = next((i for i in self.node.inputs if i.identifier == s[1:]), None)
                if x is not None:
                    self.ins = x
                    return
            self.ins = self.node.inputs.get(s)
        else:
            self.ins = s

    def back(self, s=None):
        self.moved = False
        self.sel(s)
        i = self.ins
        if i is None or not i.is_linked:
            return
        lk = i.links[0]
        self.node, self.outs, self.ins, self.moved = lk.from_node, lk.from_socket, None, True
        if self.node.type == "REROUTE":
            self.back(0)

    def peek(self, s=None):
        n = self.copy()
        n.sel(s)
        n.back()
        return n

    def const(self, s=None):
        self.sel(s)
        i = self.ins
        if i is None:
            return None
        if not i.is_linked:
            if i.type == "RGBA":
                return list(i.default_value)[:3]
            return i.default_value if i.type == "VALUE" else None
        n = self.peek()
        if n.moved:
            if i.type == "RGBA" and n.node.type == "RGB":
                return list(n.outs.default_value)[:3]
            if i.type == "VALUE" and n.node.type == "VALUE":
                return n.outs.default_value
        return None


def _p_alpha_clip(nav):
    """detect_alpha_clip (search_node_tree.py:536): Round -> 0.5; 1 - (x < c) / 1 - (c > x) -> c; x > c / c < x -> c
    (nav moves to x)."""
    n = nav.peek()
    if not n.moved or n.node.type != "MATH":
        return None
    op = n.node.operation
    if op == "ROUND":
        n.sel(0)
        nav.assign(n)
        return 0.5
    if op == "SUBTRACT" and n.const(0) == 1.0:
        n2 = n.peek(1)
        if n2.moved and n2.node.type == "MATH":
            in0, in1 = n2.const(0), n2.const(1)
            if n2.node.operation == "LESS_THAN" and in0 is None and in1 is not None:
                n2.sel(0)
                nav.assign(n2)
                return in1
            if n2.node.operation == "GREATER_THAN" and in0 is not None and in1 is None:
                n2.sel(1)
                nav.assign(n2)
                return in0
    in0, in1 = n.const(0), n.const(1)
    if op == "GREATER_THAN" and in1 is not None:
        n.sel(0)
        nav.assign(n)
        return in1
    if op == "LESS_THAN" and in0 is not None:
        n.sel(1)
        nav.assign(n)
        return in0
    return None


def _p_mul_factors(nav):
    """get_multiply_factors (:588): a Mix Multiply (factor 1) on a colour, a Math Multiply on a value."""
    prev = nav.peek()
    if prev.moved and nav.ins is not None:
        nd = prev.node
        if nav.ins.type == "RGBA":
            if nd.type == "MIX" and getattr(nd, "data_type", "") == "RGBA" and \
                    getattr(nd, "blend_type", "") == "MULTIPLY" and prev.copy().const("Factor") == 1:
                f2 = prev.copy()
                prev.sel("#A_Color")
                f2.sel("#B_Color")
                return prev, f2
        elif nav.ins.type == "VALUE" and nd.type == "MATH" and nd.operation == "MULTIPLY":
            f2 = prev.copy()
            prev.sel(0)
            f2.sel(1)
            return prev, f2
    return None, None


def _p_color_attrib(nav):
    """get_color_attrib (:672): a Color Attribute node (its layer, "" = the active render one) / an Attribute node
    (Geometry)."""
    n = nav.peek()
    if not n.moved:
        return None
    if n.node.type == "VERTEX_COLOR":
        return n.node.layer_name
    if n.node.type == "ATTRIBUTE" and n.node.attribute_type == "GEOMETRY":
        return n.node.attribute_name
    return None


def _p_factor_attrib(nav, info, fk, ak):
    """The two passes of gather_color_info / gather_alpha_info (:414 / :482): [x constant] [x colour attribute]."""
    for _ in range(2):
        if info[fk] is None:
            a = nav.const()
            if a is not None:
                info[fk] = a
                break
            f1, f2 = _p_mul_factors(nav)
            if f1 is not None:
                for x, y in ((f1, f2), (f2, f1)):
                    a = x.const()
                    if a is not None:
                        info[fk] = a
                        nav.assign(y)
                        break
                if info[fk] is not None:
                    continue
        if info[ak] is None:
            a = _p_color_attrib(nav)
            if a is not None:
                info[ak] = a
                break
            f1, f2 = _p_mul_factors(nav)
            if f1 is not None:
                for x, y in ((f1, f2), (f2, f1)):
                    a = _p_color_attrib(x)
                    if a is not None:
                        info[ak] = a
                        nav.assign(y)
                        break
                if info[ak] is not None:
                    continue
        break
    return info


def _p_alpha_info(sock):
    """gather_alpha_info (:455): constant 1 -> OPAQUE; an alpha clip -> MASK (its cutoff); a factor 0 -> MASK 0.5;
    anything else (an image's alpha, x a colour attribute's alpha, Mix nodes ...) -> BLEND."""
    info = {"alphaMode": None, "alphaCutoff": None, "alphaFactor": None, "alphaColorAttrib": None}
    if sock is None:
        return info
    nav = _Nav(sock.node, ins=sock)
    if nav.const() == 1:
        info["alphaMode"] = "OPAQUE"
        return info
    cut = _p_alpha_clip(nav)
    if cut is not None:
        info.update(alphaMode="MASK", alphaCutoff=cut)
    _p_factor_attrib(nav, info, "alphaFactor", "alphaColorAttrib")
    if info["alphaMode"] is None:
        if info["alphaFactor"] == 0:
            info.update(alphaMode="MASK", alphaCutoff=0.5)
        else:
            info["alphaMode"] = "BLEND"
    return info


def _p_color_info(sock):
    """gather_color_info (:403): the colour attribute multiplied into Base Color (None: none)."""
    info = {"colorFactor": None, "colorAttrib": None}
    if sock is None:
        return info
    return _p_factor_attrib(_Nav(sock.node, ins=sock), info, "colorFactor", "colorAttrib")


def gltf_rules(mat, bsdf=None):
    """What Blender's glTF exporter writes for a material (materials.py:97-105 alphaMode / alphaCutoff from
    gather_alpha_info of the Principled BSDF's Alpha linked to the active output; pbr_metallic_roughness.py:74-95 the
    vertex colour use): {"mode": OPAQUE / MASK / BLEND, "cutoff", "alpha_attr", "color_attr" (None: no colour
    attribute; "": the active render one; else its name), "via": "exporter" / "port"}. No nodes: OPAQUE, no
    attribute."""
    out = {"mode": "OPAQUE", "cutoff": 0.5, "alpha_attr": None, "color_attr": None, "via": "none"}
    if mat is None or not mat.use_nodes or mat.node_tree is None:
        return out
    ai = ci = None
    m = _gltf_search()
    if m is not None:
        try:
            nt = mat.node_tree
            s = m.get_socket(nt, True, "Alpha")
            ai = m.gather_alpha_info(s.to_node_nav() if isinstance(s.socket, bpy.types.NodeSocket) else None)
            s = m.get_socket(nt, True, "Base Color")
            ci = m.gather_color_info(s.to_node_nav()) if isinstance(s.socket, bpy.types.NodeSocket) else {}
            out["via"] = "exporter"
        except Exception:
            import traceback
            traceback.print_exc()
            ai = ci = None
    if ai is None:
        ai = _p_alpha_info(bsdf.inputs.get("Alpha") if bsdf is not None else None)
        ci = _p_color_info(bsdf.inputs.get("Base Color") if bsdf is not None else None)
        out["via"] = "port"
    cut = ai.get("alphaCutoff")
    out.update(mode=ai.get("alphaMode") or "OPAQUE", cutoff=0.5 if cut is None else float(cut),
               alpha_attr=ai.get("alphaColorAttrib"), color_attr=(ci or {}).get("colorAttrib"))
    return out


def _env_nodes(bsdf):
    """The envmap of a material like build_level reads it from the GLB (envmap_is_valid): KHR_materials_specular's
    specularColorTexture (Blender's exporter: an image on Specular Tint) + a metallic-roughness texture (an image on
    Metallic or Roughness). -> (env image node, metallic image node or None, metallic value) or None."""
    if bsdf is None:
        return None
    st, mi, ri = (bsdf.inputs.get(k) for k in ("Specular Tint", "Metallic", "Roughness"))
    env = _upstream(st, {"TEX_IMAGE"}) if st is not None and st.is_linked else None
    if env is None or env.image is None:
        return None
    metal = _upstream(mi, {"TEX_IMAGE"}) if mi is not None and mi.is_linked else None
    rough = _upstream(ri, {"TEX_IMAGE"}) if ri is not None and ri.is_linked else None
    if metal is None and rough is None:
        return None                           # ("specular set but no metallic roughness texture: ignoring envmap")
    if metal is not None and metal.image is None:
        metal = None
    return env, metal, float(mi.default_value) if mi is not None and not mi.is_linked else 0.0


def material_info(mat):
    """{image, mode, alpha_min, filt, wrap, hidden, env, ctrl_image, metal, env_image, env_filt, env_wrap} of a
    material (cached per material)."""
    if mat is None:
        return {"image": None, "mode": "OPAQUE", "alpha_min": 0.0, "filt": 1.0, "wrap": 0.0, "hidden": False,
                "env": False, "color_attr": "", "alpha_attr": "", "via": "none"}
    d = _MAT.get(mat.name)
    if d is not None:
        return d
    img_node = bsdf = None
    if mat.use_nodes and mat.node_tree is not None:
        nodes = mat.node_tree.nodes
        bsdf = next((n for n in nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf is not None and bsdf.inputs.get("Base Color") is not None:
            img_node = _upstream(bsdf.inputs["Base Color"], {"TEX_IMAGE"})
    r = gltf_rules(mat, bsdf)
    mode, cutoff = r["mode"], r["cutoff"]
    d = _MAT[mat.name] = {
        "image": img_node.image if img_node is not None else None, "mode": mode,
        "color_attr": r["color_attr"], "alpha_attr": r["alpha_attr"], "via": r["via"],
        "alpha_min": (int(cutoff * 127) / 127.0) if mode == "MASK" else 0.0,      # (aref = cutoff * 127, / 127)
        "filt": 0.0 if img_node is not None and img_node.interpolation == "Closest" else 1.0,
        "wrap": 0.0 if img_node is None or img_node.extension == "REPEAT" else 1.0,
        "hidden": bool(getattr(mat, "set_invisible", False)),
        "env": False,
    }
    en = _env_nodes(bsdf) if img_node is not None else None    # (no base texture: the checker, no envmap draw)
    if en is not None:
        env, metal, mval = en
        d.update(env=True, env_image=env.image, ctrl_image=metal.image if metal is not None else None, metal=mval,
                 env_filt=0.0 if env.interpolation == "Closest" else 1.0,
                 env_wrap=0.0 if env.extension == "REPEAT" else 1.0)
    return d


def _info_by_name(name):
    """material_info of a chunk group's material (by name, cached: no bpy.data lookup per frame); its GPU textures are
    kept in the info ("tex", "ctrl", "envt"). A name that's gone (renamed / deleted material) asks for a material
    re-read; a material that gained / lost its envmap has its objects re-read (normals)."""
    d = _MAT.get(name)
    if d is None:
        mat = bpy.data.materials.get(name) if name else None
        if name and mat is None:
            _ST["regroup"] = True
        d = _MAT[name] = material_info(mat)
    if "tex" not in d:
        d["tex"], fx = _texture(d["image"])
        d["params"] = (d["alpha_min"], d["filt"], d["wrap"], 1.0 if d["mode"] == "BLEND" else 0.0)
        cfx = (0.0, 0.0)
        if d["env"]:
            d["envt"], efx = _texture(d["env_image"])
            d["envfx"] = (efx[0], efx[1], 0.0, 0.0)
            has_ctrl = d["ctrl_image"] is not None
            d["ctrl"], cfx = _texture(d["ctrl_image"]) if has_ctrl else (d["tex"], (0.0, 0.0))
            d["envp"] = (1.0 if has_ctrl else 0.0, d["metal"], d["env_filt"], d["env_wrap"])
        d["fx"] = (fx[0], fx[1], cfx[0], cfx[1])
        if _ENV_SEEN.get(name, d["env"]) != d["env"]:
            _ST["env_dirty"].add(name)
        _ENV_SEEN[name] = d["env"]
    return d


# ── per-object batches ──────────────────────────────────────────────────────

def color0_source(o, me, mat_indices):
    """COLOR_0 as the level export writes it (Blender's glTF exporter, Vertex Color "Active", primitive_extract.py
    511-614: the first of the mesh's materials (in index order) that makes one decides): (colour layer, alpha layer or
    None, alpha written), or None (no COLOR_0: the builder's grey 0x80 / alpha 0xff, gltf_util.cpp:298).
    - the material reads no colour attribute: the render colour layer, with its alpha (:517-555);
    - it reads one in Base Color (x a Color Attribute / Mix Multiply): that layer; alpha from the one the Alpha reads,
      written only when the material isn't OPAQUE (:569-611; else VEC3 -> the builder's 255);
    - only its Alpha reads one: nothing ("not managing this case", :565-567);
    - no material: the render layer with its alpha (materials.py:703-709).
    The render layer: the bake's (bake.use_baked, run by the export: BakedLight, else a time of day layer), else the
    mesh's own."""
    from .bake import BAKE_ATTR, TOD_ATTRS
    cas = me.color_attributes
    render = next((n for n in (BAKE_ATTR, "_NOON") + TOD_ATTRS if n in cas), None)
    if render is None:
        ri = cas.render_color_index
        render = cas[ri].name if 0 <= ri < len(cas) else None
    slots = o.material_slots if o is not None else ()
    for k in sorted(int(x) for x in np.unique(mat_indices)):
        mat = slots[k].material if k < len(slots) else None
        if mat is None:
            ct = at = ""
            mode = "BLEND"
        else:
            r = material_info(mat)
            ct, at, mode = r.get("color_attr"), r.get("alpha_attr"), r["mode"]
            if ct is None and at is None:
                if render is not None:
                    return render, render, True
                continue
        if ct is None:
            continue
        cn = render if ct == "" else ct
        an = None if at is None else (render if at == "" else at)
        if cn is None:
            continue
        return cn, an, an is not None and mode != "OPAQUE"
    return None


def export_colours(o, me, tod, bits, mat_indices):
    """(corners, 32) u8: the 8 colour layers the builder gets for this mesh: the time of day layers when the level
    exports them and the mesh has one (palette.mesh_vectors: closest time for the missing ones), else COLOR_0 for all
    8 (color0_source)."""
    from .palette import mesh_vectors, _bytes, _corner_colours
    from .bake import TOD_ATTRS
    cas = me.color_attributes
    n = len(me.loops)
    if tod and any(a in cas for a in TOD_ATTRS):
        return mesh_vectors(me, True, True, bits)
    src = color0_source(o, me, mat_indices)
    rgba = None
    if src is not None and src[0] in cas:
        rgba = _bytes(_corner_colours(me, cas[src[0]]), bits)
        if not src[2]:
            rgba[:, 3] = 255
        elif src[1] != src[0]:
            a = cas.get(src[1])
            rgba[:, 3] = _bytes(_corner_colours(me, a))[:, 3] if a is not None else 255
    if rgba is None:
        rgba = np.tile(np.array([0x80, 0x80, 0x80, 0xFF], np.uint8), (n, 1))
    return np.tile(rgba, (1, 8))


def mesh_arrays(me, tod, bits, obj=None):
    """(positions (loops, 3) f32, uvs (loops, 2) f32, colours (loops, 32) u8, triangles (n, 3) loop indices,
    material index per triangle) of a mesh; obj (its object: the materials): the colours by the export's vertex
    colour rules (export_colours), else palette.mesh_vectors."""
    from .palette import mesh_vectors
    if hasattr(me, "calc_loop_triangles"):
        try:
            me.calc_loop_triangles()
        except Exception:
            pass
    nt, nl = len(me.loop_triangles), len(me.loops)
    tl = np.empty(nt * 3, np.int32)
    me.loop_triangles.foreach_get("loops", tl)
    mi = np.empty(nt, np.int32)
    me.loop_triangles.foreach_get("material_index", mi)
    vi = np.empty(nl, np.int32)
    me.loops.foreach_get("vertex_index", vi)
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    pos = np.ascontiguousarray(co.reshape(-1, 3)[vi])
    uv = np.zeros((nl, 2), np.float32)
    lay = next((l for l in me.uv_layers if l.active_render), None) or me.uv_layers.active
    if lay is not None and nl:
        lay.data.foreach_get("uv", uv.ravel())
    if not nl:
        cols = np.zeros((0, 32), np.uint8)
    elif obj is not None:
        cols = np.ascontiguousarray(export_colours(obj, me, tod, bits, mi), dtype=np.uint8)
    else:
        cols = np.ascontiguousarray(mesh_vectors(me, tod, True, bits), dtype=np.uint8)
    return pos, uv, cols, tl.reshape(-1, 3), mi


def corner_normals(me):
    """(loops, 3) f32 corner normals (the GLB's NORMAL: smooth / flat / custom as Blender shows them)."""
    nl = len(me.loops)
    n = np.zeros(nl * 3, np.float32)
    try:
        cn = getattr(me, "corner_normals", None)          # (4.1+)
        if cn is not None and len(cn) == nl:
            cn.foreach_get("vector", n)
        else:
            if hasattr(me, "calc_normals_split"):
                me.calc_normals_split()
            me.loops.foreach_get("normal", n)
    except Exception:
        pass
    return n.reshape(-1, 3)


def _fill(vbo, name, arr):
    try:
        vbo.attr_fill(name, arr)
    except Exception:
        vbo.attr_fill(name, arr.tolist())


def _index_buf(idx, kind="TRIS"):
    import gpu
    try:
        return gpu.types.GPUIndexBuf(type=kind, seq=np.ascontiguousarray(idx, np.int32))
    except Exception:
        return gpu.types.GPUIndexBuf(type=kind, seq=idx.tolist())


def edge_index(idx):
    """(m, 2) int32: the distinct edges of triangles (n, 3) (the cover's 1-pixel lines)."""
    idx = np.asarray(idx)
    if not len(idx):
        return np.zeros((0, 2), np.int32)
    e = idx.astype(np.int64)[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2)
    e.sort(axis=1)
    n = int(e.max()) + 1
    k = np.unique(e[:, 0] * n + e[:, 1])
    return np.stack([k // n, k % n], axis=1).astype(np.int32)


def _make_batch(pos, uv, cols, idx, nrm=None):
    """(triangles batch, edges batch or None): one vertex buffer for both."""
    import gpu
    vbo = gpu.types.GPUVertBuf(_vert_format(nrm is not None), len(pos))
    _fill(vbo, "pos", np.ascontiguousarray(pos, np.float32))
    _fill(vbo, "uv", np.ascontiguousarray(uv, np.float32))
    for k in range(SLOT_COUNT):
        _fill(vbo, f"c{k}", np.ascontiguousarray(cols[:, 4 * k:4 * k + 4]))
    if nrm is not None:
        _fill(vbo, "nrm", np.ascontiguousarray(nrm, np.float32))
    tri = gpu.types.GPUBatch(type="TRIS", buf=vbo, elem=_index_buf(idx))
    e = edge_index(idx)
    lines = gpu.types.GPUBatch(type="LINES", buf=vbo, elem=_index_buf(e, "LINES")) if len(e) else None
    return tri, lines


def _level_bake(col):
    b = getattr(col, "og_bake", None)
    return (bool(getattr(b, "tod_enabled", False)), int(getattr(b, "color_depth", 8))) if b is not None else (False, 8)


def _slot_names(o):
    return [s.material.name if s.material is not None else "" for s in o.material_slots]


def _okey(o, bake):
    return (o.data.as_pointer(), len(o.data.loops), _GEN.get(o.name, 0)) + bake


def _part(pos, uv, cols, idx, nrm):
    """(pos, uv, cols, idx, normals or None, centre of its box)."""
    ctr = ((pos.min(0) + pos.max(0)) * 0.5).astype(np.float64) if len(pos) else np.zeros(3)
    return pos, uv, cols, idx, nrm, ctr


def split_parts(pos, uv, cols, tris, mi, names, nrm=None):
    """{material name: (pos, uv, cols, idx, nrm, centre)}: an object's triangles per material (material indices
    without a slot / material: ""), each with only the corners it uses (idx: (n, 3) int32 into its own arrays);
    one material: the arrays as they are (every corner is in a triangle)."""
    by = {}
    for m in np.unique(mi):
        m = int(m)
        by.setdefault(names[m] if m < len(names) else "", []).append(m)
    if len(by) == 1:
        return {next(iter(by)): _part(pos, uv, cols, np.ascontiguousarray(tris, np.int32), nrm)}
    parts = {}
    for nm, ms in by.items():
        t = tris[np.isin(mi, ms) if len(ms) > 1 else (mi == ms[0])].ravel()
        used, inv = np.unique(t, return_inverse=True)
        parts[nm] = _part(pos[used], uv[used], cols[used], inv.reshape(-1, 3).astype(np.int32),
                          nrm[used] if nrm is not None else None)
    return parts


def _build_entry(o, bake):
    """An object's per-material arrays (object space; corner normals only if one of its materials has an envmap)."""
    me, tmp = o.data, None
    if any(m.show_viewport for m in o.modifiers):
        try:
            ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
            me, tmp = ev.to_mesh(), ev
        except Exception:
            me, tmp = o.data, None
    try:
        pos, uv, cols, tris, mi = mesh_arrays(me, bake[0], bake[1], o)
        want_n = any(material_info(s.material)["env"] for s in o.material_slots if s.material is not None)
        nrm = corner_normals(me) if want_n and len(tris) else None
        mis = tuple(sorted(int(x) for x in np.unique(mi)))
        c0 = _c0_sig(o, me, bake[0], mis)
    finally:
        if tmp is not None:
            tmp.to_mesh_clear()
    names = _slot_names(o)
    return {"key": _okey(o, bake), "parts": split_parts(pos, uv, cols, tris, mi, names, nrm) if len(tris) else {},
            "mats": names, "tris": len(tris), "mw": None, "lb": None, "mis": mis, "c0": c0}


def _c0_sig(o, me, tod, mis):
    """Which colour source the object's arrays used ("tod": the time of day layers; else color0_source): a material
    edit that changes it re-reads the object."""
    from .bake import TOD_ATTRS
    if tod and any(a in me.color_attributes for a in TOD_ATTRS):
        return "tod"
    return color0_source(o, me, np.array(mis, np.int32))


def _recheck_colours():
    """After a material edit: objects whose COLOR_0 source changed (the exporter's vertex colour rules read the
    materials) are re-read; the others keep their arrays."""
    objs, level_of, cols = _LIST.get("objs", {}), _LIST.get("level_of", {}), _LIST.get("cols", {})
    for n, e in _OBJ.items():
        o = objs.get(n)
        col = cols.get(level_of.get(n))
        if o is None or col is None or e.get("c0") == "tod":
            continue
        try:
            if _c0_sig(o, o.data, _level_bake(col)[0], e.get("mis", ())) != e.get("c0"):
                _GEN[n] = _GEN.get(n, 0) + 1
                _DIRTY.add(n)
        except ReferenceError:
            continue


# ── chunks (static objects merged in world space) ───────────────────────────

def _dirty_homes(n):
    for ch in _HOME.get(n, ()):
        ch["dirty"] = True


def _make_loose(n):
    if n not in _LOOSE:
        _LOOSE.add(n)
        _dirty_homes(n)


def _hidden_any(n):
    return any(n in r["hidden"] for r in _VIS["spaces"].values())


def _unassign(n):
    for ch in _HOME.pop(n, ()):
        if n in ch["members"]:
            ch["members"].remove(n)
        ch["dirty"] = True


def _blend_material(name):
    """A material (by name) blended (glTF BLEND): its objects aren't merged with each other (material_info cached;
    no GPU work)."""
    d = _MAT.get(name)
    if d is None:
        mat = bpy.data.materials.get(name) if name else None
        if mat is None:
            return False
        d = material_info(mat)
    return d["mode"] == "BLEND"


def _assign(n):
    """Put an object in a chunk of each (level, material) it has (keeps the chunks it's already in)."""
    e = _OBJ.get(n)
    lvl = _LIST.get("level_of", {}).get(n)
    if e is None or lvl is None:
        _unassign(n)
        return
    want = {(lvl, m) for m in e["parts"]}
    homes = _HOME.setdefault(n, [])
    for ch in list(homes):
        if ch["gk"] not in want:
            homes.remove(ch)
            if n in ch["members"]:
                ch["members"].remove(n)
            ch["dirty"] = True
    have = {ch["gk"] for ch in homes}
    for gk in want - have:
        t = len(e["parts"][gk[1]][3])
        lst = _GROUPS.setdefault(gk, [])
        # (BLEND: a chunk per object, so the back-to-front sort is per object: merged, every glass mesh of a
        #  material was one draw in a fixed order sorted by the whole group's centre: wrong layering up close)
        cap = 0 if _blend_material(gk[1]) else CHUNK_TRIS
        ch = lst[-1] if lst and (lst[-1]["tris"] + t <= cap or not lst[-1]["members"]) else None
        if ch is None:
            ch = {"gk": gk, "members": [], "tris": 0, "batch": None, "dirty": True}
            lst.append(ch)
        ch["members"].append(n)
        ch["tris"] += t
        homes.append(ch)
    if n not in _LOOSE:
        for ch in homes:
            ch["dirty"] = True


def _build_chunk(ch):
    """A chunk's batch: its members that aren't loose, in world space (the matrix each had when merged)."""
    m = ch["gk"][1]
    P, U, C, I, N = [], [], [], [], []
    base = total = 0
    normals = True
    for n in ch["members"]:
        e = _OBJ.get(n)
        p = e["parts"].get(m) if e is not None else None
        if p is None:
            continue
        total += len(p[3])
        if n in _LOOSE or e["mw"] is None:
            continue
        M = np.array(e["mw"], np.float64)
        M3 = M[:3, :3]
        P.append((p[0] @ M3.T + M[:3, 3]).astype(np.float32))
        U.append(p[1]); C.append(p[2]); I.append(p[3] + base)
        if p[4] is None:
            normals = False
        elif normals:
            try:
                Ni = np.linalg.inv(M3)               # (normals: row @ inverse = inverse transpose @ column)
            except np.linalg.LinAlgError:
                Ni = M3.T
            N.append((p[4] @ Ni).astype(np.float32))
        base += len(p[0])
    ch["tris"], ch["dirty"] = total, False
    ch["nrm"] = bool(P) and normals
    if P:
        PP = np.concatenate(P)
        lo, hi = PP.min(0), PP.max(0)
        ch["ctr"] = tuple(float(x) for x in (lo + hi) * 0.5)
        _ST["extent"] = max(_ST["extent"], float(np.abs(lo).max()), float(np.abs(hi).max()))
        ch["batch"], ch["lines"] = _make_batch(PP, np.concatenate(U), np.concatenate(C), np.concatenate(I),
                                               np.concatenate(N) if ch["nrm"] else None)
    else:
        ch["batch"] = ch["lines"] = None


def _loose_batches(e):
    """{material: (batch, edges batch, centre (object space), has normals)} of a loose object."""
    if e["lb"] is None:
        e["lb"] = {m: _make_batch(p[0], p[1], p[2], p[3], p[4]) + (p[5], p[4] is not None)
                   for m, p in e["parts"].items() if len(p[3])}
    return e["lb"]


def _sync_list(now):
    """After an object list rebuild: objects gone leave their chunks, new ones get arrays, a level's bake settings
    change re-reads its objects, undo compares every object once."""
    level_of = _LIST.get("level_of", {})
    for n in [n for n in _OBJ if level_of.get(n) is None]:
        _unassign(n)
        del _OBJ[n]
        _LOOSE.discard(n); _MOVED.discard(n); _DIRTY.discard(n)
        for r in _VIS["spaces"].values():
            r["hidden"].discard(n)
    for n, ch_list in list(_HOME.items()):   # (moved to another level: new chunks)
        if ch_list and ch_list[0]["gk"][0] != level_of.get(n):
            _unassign(n)
            _OBJ.pop(n, None)
    for cname, col in _LIST.get("cols", {}).items():
        b = _level_bake(col)
        if _LVL.get(cname, b) != b:
            _DIRTY.update(n for n, l in level_of.items() if l == cname)
        _LVL[cname] = b
    if not _GROUPS and not _ST["initial"]:     # (the first build, or every object was gone: merged directly)
        _ST.update(initial=True, order=None)
    _DIRTY.update(n for n in level_of if n not in _OBJ)
    if _ST["validate"]:
        _ST["validate"] = False
        _DIRTY.update(level_of)
    _ST["total"] = len(level_of)


def _nearest_first(names, objs, eye):
    if eye is None:
        return list(names)

    def d2(n):
        o = objs.get(n)
        try:
            t = o.matrix_world.translation
            return (t[0] - eye[0]) ** 2 + (t[1] - eye[1]) ** 2 + (t[2] - eye[2]) ** 2
        except Exception:
            return 0.0
    return sorted(names, key=d2)


def _process_dirty(now, deadline=None, eye=None):
    """The objects the depsgraph touched (and new ones): re-read the changed meshes; an object that changed leaves its
    chunks (drawn on its own until merged back). The first build merges directly, nearest objects first. Stops after
    the deadline (perf_counter; at least one mesh read per call): the rest stay in _DIRTY for the next frames."""
    objs, level_of, cols = _LIST.get("objs", {}), _LIST.get("level_of", {}), _LIST.get("cols", {})
    initial = _ST["initial"]
    if initial:
        if _ST["order"] is None:
            _ST["order"] = _nearest_first(_DIRTY, objs, eye)
        names = _ST["order"]
    else:
        names = list(_DIRTY)
    n_built = 0
    done = len(names)
    for i, n in enumerate(names):
        if n not in _DIRTY:
            continue
        if n_built and deadline is not None and time.perf_counter() > deadline:
            done = i
            break
        _DIRTY.discard(n)
        o = objs.get(n)
        lvl = level_of.get(n)
        if o is None or lvl is None:
            continue
        bake = _level_bake(cols[lvl])
        e = _OBJ.get(n)
        changed = e is None or e["key"] != _okey(o, bake)
        if changed:
            if o.mode == "EDIT":               # (hidden while edited: read when it leaves Edit Mode)
                _make_loose(n)
                continue
            if e is not None and not initial:
                _make_loose(n)
            old = e
            e = _OBJ[n] = _build_entry(o, bake)
            if old is not None:
                e["mw"] = old["mw"]
            n_built += 1
        if initial or (e["mw"] is None and n not in _HOME):
            e["mw"] = o.matrix_world.copy()
            if not initial:                  # (a new object: drawn on its own first, merged after COMPACT_DELAY)
                _LOOSE.add(n)
                _MOVED.add(n)
                _ST["last_change"] = now
            _assign(n)
            continue
        if changed or e["mw"] is None or o.matrix_world != e["mw"]:
            _make_loose(n)
            _MOVED.add(n)
            _ST["last_change"] = now
    if initial:
        rest = [n for n in names[done:] if n in _DIRTY]
        if len(rest) != len(_DIRTY):            # (touched meanwhile: after the ordered ones)
            seen = set(rest)
            rest += [n for n in _DIRTY if n not in seen]
        _ST["order"] = rest
        if not _DIRTY:
            _ST.update(initial=False, order=None)
    return n_built


def _scan_visibility(space, now):
    """Which listed objects this 3D view hides (viewport visibility, local view, local collections, Edit Mode):
    every object after a scene / collection change, the touched ones after an object change, nothing otherwise."""
    objs = _LIST.get("objs", {})
    sp = space.as_pointer()
    sig = (space.local_view is not None, bool(getattr(space, "use_local_collections", False)))
    rec = _VIS["spaces"].get(sp)
    if rec is None or rec["sig"] != sig or rec["gen"] < _VIS["gen"]:
        names, full = objs.keys(), True
    elif rec["pgen"] < _VIS["pgen"]:
        names, full = [n for n, g in _VIS["partial"].items() if g > rec["pgen"]], False
    else:
        rec["t"] = now
        return rec["hidden"]
    old = rec["hidden"] if rec is not None else set()
    if full:
        new = {n for n, o in objs.items() if o.mode == "EDIT" or not o.visible_get(viewport=space)}
    else:
        new = set(old)
        for n in names:
            o = objs.get(n)
            if o is None:
                continue
            if o.mode == "EDIT" or not o.visible_get(viewport=space):
                new.add(n)
            else:
                new.discard(n)
    _VIS["spaces"][sp] = {"sig": sig, "gen": _VIS["gen"], "pgen": _VIS["pgen"], "hidden": new, "t": now}
    for n in new - old:
        _make_loose(n)
    for n in old - new:
        if n in _LOOSE and not _hidden_any(n):
            _MOVED.add(n)                    # (shown again: drawn on its own, merged back after COMPACT_DELAY)
            _ST["last_change"] = now
    return new


def _compact(now):
    """Merge the loose objects back into their chunks (after COMPACT_DELAY seconds without changes); 3D views not
    drawn for SPACE_FORGET seconds stop keeping objects hidden."""
    for sp in [sp for sp, r in _VIS["spaces"].items() if now - r["t"] > SPACE_FORGET]:
        for n in _VIS["spaces"].pop(sp)["hidden"]:
            if n in _LOOSE:
                _MOVED.add(n)
    objs = _LIST.get("objs", {})
    for n in list(_MOVED):
        e, o = _OBJ.get(n), objs.get(n)
        if e is None or o is None or _hidden_any(n) or o.mode == "EDIT":
            continue
        e["mw"] = o.matrix_world.copy()
        _LOOSE.discard(n)
        _assign(n)                           # (marks its chunks dirty)
        e["lb"] = None                       # (its own batches aren't needed any more)
    _MOVED.clear()


def _update(space, now, rv3d=None, budget=None):
    """Everything the caches need before a frame, within the build budget (s; None: all of it): mesh reads, then the
    dirty chunks (during the first build the last, still filling chunk of each group waits until every object is
    read: each chunk is built once). Returns (work done, hidden objects); _ST["pending"]: work left for next frames."""
    deadline = None if budget is None else now + budget
    if _LIST.pop("fresh", False):
        _sync_list(now)
    if _ST.get("c0_check"):
        _ST["c0_check"] = False
        _recheck_colours()
    if _ST["regroup"]:
        _ST["regroup"] = False
        for n, o in _LIST.get("objs", {}).items():
            e = _OBJ.get(n)
            if e is not None and _slot_names(o) != e["mats"]:
                _GEN[n] = _GEN.get(n, 0) + 1
                _DIRTY.add(n)
    if _ST["env_dirty"]:                        # (a material gained / lost its envmap: its objects need normals)
        names = _ST["env_dirty"]
        _ST["env_dirty"] = set()
        for n, e in _OBJ.items():
            if names.intersection(e["mats"]):
                _GEN[n] = _GEN.get(n, 0) + 1
                _DIRTY.add(n)
    eye = None
    if _DIRTY and _ST["initial"] and _ST["order"] is None and rv3d is not None:
        try:
            eye = tuple(rv3d.view_matrix.inverted().translation)
        except Exception:
            eye = None
    work = _process_dirty(now, deadline, eye) if _DIRTY else 0
    if _ST["initial"] and not _DIRTY:
        _ST.update(initial=False, order=None)
    hidden = _scan_visibility(space, now)
    if _MOVED and now - _ST["last_change"] > COMPACT_DELAY:
        _compact(now)
    nchunks = left = 0
    for gk in list(_GROUPS):
        lst = _GROUPS[gk]
        for ch in list(lst):
            if ch["dirty"] and ch["members"]:
                if _ST["initial"] and ch is lst[-1]:
                    left += 1                   # (still filling)
                elif work and deadline is not None and time.perf_counter() > deadline:
                    left += 1
                else:
                    _build_chunk(ch)
                    work += 1
            if not ch["members"]:
                lst.remove(ch)
        if not lst:
            del _GROUPS[gk]
        nchunks += len(lst)
    if work:
        _ST["tris"] = sum(e["tris"] for e in _OBJ.values())
        _ST["objects"] = len(_OBJ)
    _ST["chunks"] = nchunks
    _ST["built"] = len(_OBJ)
    _ST["pending"] = bool(_DIRTY) or left > 0
    return work, hidden


def _build_tick():
    """Redraws the 3D views while a build is spread over frames (the draw does the work: it has the GPU context)."""
    if not _ST["pending"] or _ST["handle"] is None:
        _ST["btimer"] = False
        _redraw(ui=True, view=False)            # (the panel's "building" line goes)
        return None
    _redraw()
    now = time.perf_counter()
    if now - _ST["bui_t"] > 0.25:
        _ST["bui_t"] = now
        _redraw(ui=True, view=False)
    return BUILD_TICK


# ── drawing ─────────────────────────────────────────────────────────────────

def _draw():
    ctx = bpy.context
    vo = settings(ctx.scene)
    if vo is None or not vo.enabled or not vo.show_geometry:
        return
    space, rv3d = ctx.space_data, getattr(ctx, "region_data", None)
    if rv3d is None or space is None:
        return
    st = getattr(space.shading, "type", "")
    if st != "SOLID" and not (st == "MATERIAL" and vo.also_material):
        return
    sh = _shader()
    if sh is None:
        return
    import gpu
    t0 = time.perf_counter()
    depth0, blend0 = gpu.state.depth_test_get(), gpu.state.blend_get()
    mask_get = getattr(gpu.state, "depth_mask_get", None)
    mask0 = mask_get() if mask_get is not None else True
    lw_get = getattr(gpu.state, "line_width_get", None)
    lw0 = lw_get() if lw_get is not None else 1.0
    try:
        sc = ctx.scene
        levels = level_objects(sc)
        work, hidden = _update(space, t0, rv3d, BUILD_BUDGET)
        t1 = time.perf_counter()
        if work:
            if not _ST["session"]:                # (a build spread over frames: its total and frame count)
                _ST.update(session=True, build_ms=0.0, build_frames=0, build_t0=t0)
            _ST["build_ms"] += (t1 - t0) * 1000.0
            _ST["build_frames"] += 1
        if _ST["session"] and not _ST["pending"]:
            _ST.update(session=False, build_wall_ms=(t1 - _ST["build_t0"]) * 1000.0)
        if _ST["pending"] and not _ST["btimer"]:
            _ST["btimer"] = True
            bpy.app.timers.register(_build_tick, first_interval=BUILD_TICK)
        _ST["draws"] = _submit(sc, vo, rv3d, levels, hidden)
        if _ST["env_dirty"] and not _ST["btimer"]:   # (a material gained / lost its envmap: re-read next frame)
            _ST.update(pending=True, btimer=True)
            bpy.app.timers.register(_build_tick, first_interval=BUILD_TICK)
        t2 = time.perf_counter()
        _ST.update(error="", submit_ms=(t2 - t1) * 1000.0, draw_ms=(t2 - t0) * 1000.0, loose=len(_LOOSE))
        if not _ST["first_ms"]:
            _ST["first_ms"] = _ST["draw_ms"]
    except Exception as ex:
        msg = f"Game View draw failed: {ex}"
        if msg != _ST["error"]:                # (printed once, not every redraw)
            import traceback
            traceback.print_exc()
        _ST["error"] = msg
        if isinstance(ex, ReferenceError):     # (an object removed under us: the list is read again)
            _LIST.clear()
    finally:
        gpu.state.blend_set(blend0)
        gpu.state.depth_mask_set(mask0)
        gpu.state.depth_test_set(depth0)
        try:
            gpu.state.line_width_set(lw0)
        except Exception:
            pass


def _offscreen(w, h):
    """An offscreen buffer (colour RGBA16F + depth) of the view's size, kept per size (a few at most)."""
    key = (int(w), int(h))
    o = _GPU["offs"].get(key)
    if o is None:
        import gpu
        if len(_GPU["offs"]) >= 3:
            _free_offscreens()
        try:
            o = gpu.types.GPUOffScreen(key[0], key[1], format="RGBA16F")
        except TypeError:
            o = gpu.types.GPUOffScreen(key[0], key[1])
        _GPU["offs"][key] = o
    return o


_AA_DEPTH_FORMATS = ("DEPTH_COMPONENT32F", "DEPTH32F_STENCIL8", "DEPTH24_STENCIL8", "DEPTH_COMPONENT24")


def _aa_buffers(vw, vh, mode):
    """The supersampled level buffer for a view of vw x vh and the Anti-aliasing setting: {"fb", "col", "dep", "w",
    "h", "s"} (a framebuffer of our own: GPUOffScreen has no readable depth and no samples option), kept per (window,
    size): made again only when the view's size or the setting changes; None for Off."""
    t = aa_target(vw, vh, mode, _max_texture_size())
    if t is None:
        return None
    w, h, s = t
    win = getattr(bpy.context, "window", None)
    key = (win.as_pointer() if win is not None else 0, int(vw), int(vh), w, h)   # (a framebuffer belongs to its
                                                                                 #  window's context)
    b = _GPU["aa"].get(key)
    if b is None:
        import gpu
        if len(_GPU["aa"]) >= 3:
            _free_aa()
        col = gpu.types.GPUTexture((w, h), format="RGBA16F")
        dep, err = None, None
        for f in _AA_DEPTH_FORMATS:
            try:
                dep = gpu.types.GPUTexture((w, h), format=f)
                break
            except Exception as ex:
                err = ex
        if dep is None:
            raise RuntimeError(f"no depth texture format for the anti-aliasing buffer ({err})")
        fb = gpu.types.GPUFrameBuffer(depth_slot=dep, color_slots=col)
        b = {"fb": fb, "col": col, "dep": dep, "w": w, "h": h, "s": s, "fmt": f,
             "scl": (w / float(vw), h / float(vh))}       # (the exact texels a pixel per axis: sizes rounded up)
        _GPU["aa"][key] = b
    return b


def _max_texture_size():
    m = _GPU.get("max_tex")
    if m is None:
        try:
            import gpu
            m = int(gpu.capabilities.max_texture_size_get())
        except Exception:
            m = 8192
        _GPU["max_tex"] = m
    return m


def _behind_colour(fog):
    """What a BLEND surface shows where no level mesh is behind it (display values, like the offscreen): the fog
    colour (the game's sky / erase colour is usually close), else the 3D view's background (its Viewport colour when
    the shading's Background is Viewport, else the theme's). Also the anti-aliasing edges' background."""
    if fog is not None:
        c = (fog[0] / 255.0, fog[1] / 255.0, fog[2] / 255.0)
    else:
        c = None
        try:
            sh = bpy.context.space_data.shading
            if sh.background_type == "VIEWPORT":
                c = tuple(sh.background_color)[:3]
        except Exception:
            c = None
        if c is None:
            try:
                c = tuple(bpy.context.preferences.themes[0].view_3d.space.gradients.high_gradient)[:3]
            except Exception:
                c = (0.24, 0.24, 0.24)
    return (c[0], c[1], c[2], 1.0)


def _submit(sc, vo, rv3d, levels, hidden):
    """The frame's draw calls: opaque / mask chunks and loose objects (depth written; envmap materials with the env
    shader), then the BLEND ones back to front by centre (depth tested, not written), into an offscreen buffer; then
    every level surface copies it onto the view (the cover: Blender's own Solid surface of a level mesh never shows:
    not through a glass / hole, not at its edges with Cover edges: the triangles' edges as lines too). Without the
    copy shader: drawn directly. Uniforms are set only when they change. Returns the number of draw calls."""
    import gpu
    from mathutils import Vector
    hour = current_hour(vo)
    from .collections import _active_level_col
    act = _active_level_col(sc)
    fog = level_state(sc, act, hour)[1] if act is not None and vo.show_fog else None
    lv = {col.name: (level_state(sc, col, hour)[0], level_env(sc, col, hour)) for col, _objs in levels}
    pm, vm, wmx = rv3d.perspective_matrix, rv3d.view_matrix, rv3d.window_matrix
    row = tuple(vm[2])
    persp = abs(wmx[3][3]) < 0.5
    misc = (DEPTH_BIAS, 1.0 if vo.linear_fix else 0.0, -wmx[2][3] if persp else 0.0,
            BIAS_M + BIAS_REL * _ST["extent"])
    if fog is not None:
        fog_c, fog_d = (fog[0] / 255.0, fog[1] / 255.0, fog[2] / 255.0, 1.0), tuple(fog[3:7])
    else:
        fog_c, fog_d = (0.0, 0.0, 0.0, 0.0), (0.0, 1.0, 255.0, 255.0)

    def depth_of(c):
        return -(row[0] * c[0] + row[1] * c[1] + row[2] * c[2] + row[3])

    world = (pm, row, vm)
    solid, blend = [], []                      # (depth, kind, level, info, matrices, batch, edges batch)
    for gk, chunks in _GROUPS.items():
        info = _info_by_name(gk[1])
        if info["hidden"] or gk[0] not in lv:
            continue
        isb = info["mode"] == "BLEND"
        for ch in chunks:
            b = ch["batch"]
            if b is None:
                continue
            kind = "env" if info["env"] and ch.get("nrm") else "base"
            if isb:
                blend.append((depth_of(ch.get("ctr", (0.0, 0.0, 0.0))), kind, gk[0], info, world, b, ch.get("lines")))
            else:
                solid.append((0.0, kind, gk[0], info, world, b, ch.get("lines")))
    solid.sort(key=lambda t: t[1] == "env")    # (stable: groups stay together, one shader switch)
    if _LOOSE:
        objs, level_of = _LIST.get("objs", {}), _LIST.get("level_of", {})
        for n in _LOOSE:
            e = _OBJ.get(n)
            if n in hidden or e is None:
                continue
            o = objs.get(n)
            lvl = level_of.get(n)
            if o is None or lvl not in lv:
                continue
            mw = o.matrix_world
            mvm = vm @ mw
            m = (pm @ mw, tuple(mvm[2]), mvm)
            for mname, (b, lb, ctr, has_n) in _loose_batches(e).items():
                info = _info_by_name(mname)
                if info["hidden"]:
                    continue
                kind = "env" if info["env"] and has_n else "base"
                if info["mode"] == "BLEND":
                    blend.append((depth_of(mw @ Vector(ctr)), kind, lvl, info, m, b, lb))
                else:
                    solid.append((0.0, kind, lvl, info, m, b, lb))
    blend.sort(key=lambda t: -t[0])            # (far first)
    # MASK surfaces: drawn with the solid ones (alpha tested, depth written), then their whole surface copies the
    # offscreen / supersampled level like BLEND: Blender's own Solid surface of the mesh is opaque in the depth
    # buffer at the holes and hid the level behind them (far away the constant NDC offset is metres and the level
    # behind won anyway; up close it's a fraction of a millimetre: Blender's colour showed through the holes)
    cut = [t for t in solid if t[3]["mode"] == "MASK"]

    cover = bool(getattr(vo, "edge_cover", True))
    cur = {"sh": None, "kind": None, "lvl": None, "info": None, "m": None, "behind": None,
           "cover": 1.0 if cover else 0.0,
           "misc": (misc[0], 0.0, misc[2], misc[3])}   # (offscreen: display values, blended like the game's bytes)
    origin = (0.0, 0.0)

    def use(kind):
        sh = _shader(kind)
        if sh is None:
            return None
        if cur["sh"] is not sh:
            sh.bind()
            cur.update(sh=sh, kind=kind, lvl=None, info=None, m=None)
            sh.uniform_float("fogColor", fog_c)
            sh.uniform_float("fogDists", fog_d)
            sh.uniform_float("misc", cur["misc"])
            if kind == "comp":
                sh.uniform_float("texfx", (origin[0], origin[1], 0.0, 0.0))
                sh.uniform_sampler("behind", cur["behind"])
                for nm in ("params", "w0", "w1"):   # (unused by the copy: a driver may drop them)
                    try:
                        sh.uniform_float(nm, (0.0, 0.0, 0.0, 0.0))
                    except Exception:
                        pass
            elif kind == "aares":
                aa = cur["aa"]
                sh.uniform_float("aaRes", (origin[0], origin[1], 0.0, 0.0))
                sh.uniform_float("behindC", cur["behindC"])
                sh.uniform_sampler("aaCol", aa["col"])
                sh.uniform_sampler("aaDep", aa["dep"])
        return sh

    def run(items, comp=False, noat=False, lines=False):
        """comp: True = the copy shader (the cover), "aa" = the Anti-aliasing resolve (every item with the aares
        shader); noat: no alpha test (the depth-only pass of the see-through surfaces); lines: the items' edges
        (1-pixel lines) instead of their triangles."""
        n = 0
        cur["info"] = None                     # (params set again: noat changes them)
        for it in items:
            _d, kind, lvl, info, m, b = it[:6]
            if lines:
                b = it[6]
                if b is None:
                    continue
            sh = use("aares" if comp == "aa" else "comp" if comp else kind)
            if sh is None and kind == "env" and not comp:
                sh = use("base")
            if sh is None:
                continue
            k = cur["kind"]
            if k != "comp":
                if lvl != cur["lvl"]:
                    w, tint = lv[lvl]
                    sh.uniform_float("w0", w[0:4])
                    sh.uniform_float("w1", w[4:8])
                    if k == "env":
                        sh.uniform_float("envTint", tint)
                    cur["lvl"] = lvl
                if info is not cur["info"]:
                    p = info["params"]
                    sh.uniform_float("params", (0.0, p[1], p[2], p[3]) if noat else p)
                    if k == "aares":         # (no alpha test: the buffer holds the level behind a MASK hole)
                        sh.uniform_float("aaScl", (cur["aa"]["scl"][0], cur["aa"]["scl"][1], 0.0, cur["cover"]))
                    sh.uniform_float("texfx", info["fx"])
                    sh.uniform_sampler("image", info["tex"])
                    if k == "env":
                        sh.uniform_sampler("ctrl", info["ctrl"])
                        sh.uniform_sampler("envtex", info["envt"])
                        sh.uniform_float("envp", info["envp"])
                        sh.uniform_float("envfx", info["envfx"])
                    cur["info"] = info
            if m is not cur["m"]:
                sh.uniform_float("mvp", m[0])
                sh.uniform_float("depthRow", m[1])
                if k == "env":
                    sh.uniform_float("mv", m[2])
                cur["m"] = m
            b.draw(sh)
            n += 1
        return n

    draws = 0
    aa = None
    if vo.aa != "OFF" and not _GPU["aa_bad"]:
        try:
            if _shader("aares") is None:
                raise RuntimeError("the resolve shader didn't compile (see the console)")
            vx, vy, vw, vh = gpu.state.viewport_get()
            origin = (float(vx), float(vy))
            aa = _aa_buffers(vw, vh, vo.aa)
        except Exception as ex:
            import traceback
            traceback.print_exc()
            _GPU["aa_bad"] = f"Anti-aliasing off: {ex}"       # (drawn directly until the setting is changed)
            aa = None
    _ST["aa"] = 1 if aa is None else AA_SAMPLES.get(vo.aa, 1)
    _ST["aa_size"] = (0, 0) if aa is None else (aa["w"], aa["h"])
    if aa is not None:
        _ST["offscreen"] = True
        return draws + _submit_aa(aa, run, cur, solid, blend, cut, fog, misc, origin, vo, (vx, vy, vw, vh))
    offs = None
    if (solid or blend) and _shader("comp") is not None:    # (every frame: the cover copies it, all modes)
        try:
            vx, vy, vw, vh = gpu.state.viewport_get()
            origin = (float(vx), float(vy))
            offs = _offscreen(vw, vh)
        except Exception:
            import traceback
            traceback.print_exc()
            offs = None
    _ST["offscreen"] = offs is not None
    if offs is not None:
        with offs.bind():
            fb = gpu.state.active_framebuffer_get()
            fb.clear(color=_behind_colour(fog), depth=1.0)
            gpu.state.blend_set("NONE")
            gpu.state.depth_test_set("LESS_EQUAL")
            gpu.state.depth_mask_set(True)
            draws += run(solid)
            gpu.state.depth_mask_set(False)
            gpu.state.blend_set("ALPHA")
            draws += run(blend)
        cur["behind"] = offs.texture_color
    cur.update(sh=None, misc=misc)             # (bindings again after the framebuffer switch; the view's buffer)
    gpu.state.blend_set("NONE")
    gpu.state.depth_test_set("LESS_EQUAL")
    gpu.state.depth_mask_set(True)
    if offs is not None:
        # the cover: every level surface (no alpha test) copies the offscreen (no order needed: every one shows the
        # final level there; Blender's objects in front still win the depth test); its edges too (Cover edges)
        draws += run(solid, comp=True)
        if cover:
            gpu.state.line_width_set(1.0)
            draws += run(solid, comp=True, lines=True)
        gpu.state.depth_mask_set(False)
        draws += run(blend, comp=True)
        if cover:
            draws += run(blend, comp=True, lines=True)
        return draws
    draws += run(solid)                        # (no copy shader: drawn directly)
    if blend:
        gpu.state.depth_mask_set(False)
        gpu.state.blend_set("ALPHA")
        draws += run(blend)
    return draws


def _submit_aa(aa, run, cur, solid, blend, cut, fog, misc, origin, vo, vp):
    """Anti-aliasing: the whole level into the supersampled buffer (its own depth: opaque / mask, the BLEND ones
    blended over them, then the BLEND surfaces' depth alone and the MASK surfaces' depth without the alpha test:
    they replace Blender's own Solid surface of a glass / cut-out mesh like the copy does, their holes count as
    covered), then the same items again into the view with the aares shader (each fragment averages its pixel's
    texels; depth from the rasterizer: Blender's objects in front stay; no alpha test: a MASK surface's holes show
    the buffer, the level behind). Returns the draw calls."""
    import gpu
    draws = 0
    fb = aa["fb"]
    behind = _behind_colour(fog)
    try:
        with fb.bind():
            # (gpu.state: GPUFrameBuffer.viewport_set takes no arguments in 4.4)
            gpu.state.viewport_set(0, 0, aa["w"], aa["h"])
            fb.clear(color=behind, depth=1.0)
            gpu.state.blend_set("NONE")
            gpu.state.depth_test_set("LESS_EQUAL")
            gpu.state.depth_mask_set(True)
            draws += run(solid)
            if blend:
                gpu.state.depth_mask_set(False)
                gpu.state.blend_set("ALPHA")
                draws += run(blend)
            if blend or cut:
                gpu.state.color_mask_set(False, False, False, False)
                gpu.state.blend_set("NONE")
                gpu.state.depth_mask_set(True)
                try:
                    draws += run(blend + cut, noat=True)
                finally:
                    gpu.state.color_mask_set(True, True, True, True)
    except Exception as ex:
        _GPU["aa_bad"] = f"Anti-aliasing off: {ex}"
        raise
    gpu.state.viewport_set(*vp)
    # (the resolve: the level's geometry again, straight into the view, depth tested / written by the rasterizer)
    cur.update(sh=None, misc=misc, aa=aa, behindC=behind)
    gpu.state.blend_set("NONE")
    gpu.state.depth_test_set("LESS_EQUAL")
    gpu.state.depth_mask_set(True)
    draws += run(solid, comp="aa")
    if blend:
        draws += run(blend, comp="aa")
    if cur["cover"] > 0.5:                     # (Cover edges: the pixels the edges touch, outside the centres too)
        gpu.state.line_width_set(1.0)
        draws += run(solid + blend, comp="aa", lines=True)
    return draws


def stats():
    """The Game View's counters (also printed by the panel's Print timings button)."""
    out = {k: _ST[k] for k in ("objects", "tris", "chunks", "loose", "draws", "draw_ms", "submit_ms", "build_ms",
                               "first_ms", "build_frames", "build_wall_ms", "pending", "built", "total", "offscreen",
                               "aa", "aa_size")}
    vo = settings()
    out["cover_edges"] = bool(getattr(vo, "edge_cover", False)) if vo is not None else False
    return out


# ── handlers on / off ───────────────────────────────────────────────────────

def any_enabled():
    try:
        return any(getattr(s, "og_game_view", None) is not None and s.og_game_view.enabled for s in bpy.data.scenes)
    except Exception:
        return False


def _keep_cache():
    try:
        return any(getattr(s, "og_game_view", None) is not None and s.og_game_view.keep_cache for s in bpy.data.scenes)
    except Exception:
        return False


def sync_handlers():
    """The draw handler is there only while a scene has the Game View on. Turning it off keeps the built arrays /
    chunks (Keep built data: the depsgraph marks go on, so turning on again re-reads only what changed; every object's
    key and matrix are compared once); else they're freed."""
    on = any_enabled() and not bpy.app.background
    if on and _ST["handle"] is None:
        if _OBJ:
            _LIST.pop("levels", None)          # (the object list again; changed objects re-read)
            _ST["validate"] = True
            _VIS.update(gen=_VIS["gen"] + 1, partial={})
        else:
            clear_caches()
        _ST.update(first_ms=0.0, btimer=False)
        _GPU["aa_bad"] = False                 # (anti-aliasing tried again)
        _ST["handle"] = bpy.types.SpaceView3D.draw_handler_add(_draw, (), "WINDOW", "POST_VIEW")
    elif not on and _ST["handle"] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_ST["handle"], "WINDOW")
        _ST["handle"] = None
        _free_offscreens()
        if not _keep_cache():
            clear_caches()


# ── operators / panel ───────────────────────────────────────────────────────

class OG_OT_GameViewPlay(bpy.types.Operator):
    """Play / pause the Game View's clock (its own clock: the timeline doesn't move)"""
    bl_idname = "og.game_view_play"
    bl_label = "Play / Pause Game View"

    def execute(self, ctx):
        vo = settings(ctx.scene)
        if vo is None:
            return {"CANCELLED"}
        if _ST["playing"]:
            pause()
        else:
            if not vo.enabled:
                vo.enabled = True
            play(vo)
        return {"FINISHED"}


class OG_OT_GameViewStats(bpy.types.Operator):
    """Print the Game View's counters to the console (last frame: whole draw / draw calls only; last build)"""
    bl_idname = "og.game_view_stats"
    bl_label = "Print Game View Timings"

    def execute(self, ctx):
        s = stats()
        print("[Game View] " + ", ".join(f"{k} {v:.2f}" if isinstance(v, float) else f"{k} {v}" for k, v in s.items()))
        self.report({"INFO"}, f"Game View: frame {s['draw_ms']:.1f} ms, submit {s['submit_ms']:.1f} ms, "
                              f"{s['draws']} draws")
        return {"FINISHED"}


def _grey(layout, text, icon="NONE"):
    r = layout.row()
    r.enabled = False
    r.label(text=text, icon=icon)


def _slot_text(w):
    from .moods import SLOT_NAMES
    parts = [f"{SLOT_NAMES[k]} {x:.2f}" for k, x in enumerate(w) if x > 0.0]
    return " + ".join(parts) or "no slot"


def draw_panel(layout, ctx):
    sc = ctx.scene
    vo = settings(sc)
    if vo is None:
        return
    r = layout.row()
    r.scale_y = 1.3
    r.prop(vo, "enabled", text="Game View: On" if vo.enabled else "Game View: Off", toggle=True,
           icon="HIDE_OFF" if vo.enabled else "HIDE_ON")
    c = layout.column(align=True)
    r = c.row(align=True)
    wm = getattr(ctx, "window_manager", None)
    if _ST["playing"] and wm is not None and hasattr(wm, "og_game_view_hour"):
        r.prop(wm, "og_game_view_hour", text="Hour", slider=True)    # (live while playing)
    else:
        r.prop(vo, "hour", slider=True)
    r = c.row(align=True)
    r.operator("og.game_view_play", text="Pause" if _ST["playing"] else "Play",
               icon="PAUSE" if _ST["playing"] else "PLAY", depress=_ST["playing"])
    r.prop(vo, "speed", text="Speed")
    hour = current_hour(vo)
    if _ST["playing"]:
        _grey(layout, f"Playing: {hour_text(hour)}", "TIME")
    space = getattr(ctx, "space_data", None)
    if vo.enabled and space is not None and getattr(space, "type", "") == "VIEW_3D" \
            and space.shading.type != "SOLID" and not (vo.also_material and space.shading.type == "MATERIAL"):
        _grey(layout, "Shown in Solid mode (and Material Preview if ticked) only", "INFO")
    head, body = layout.panel("og_game_view_features", default_closed=True)
    head.label(text="Features")
    if body is not None:
        body.prop(vo, "show_geometry")
        r = body.row()
        r.active = vo.show_geometry
        r.prop(vo, "show_fog")
        r = body.row()
        r.active = vo.show_geometry
        r.prop(vo, "aa")
        if _GPU["aa_bad"] and vo.aa != "OFF":
            _grey(body, str(_GPU["aa_bad"]), "ERROR")
        r = body.row()
        r.active = vo.show_geometry
        r.prop(vo, "edge_cover")
        body.prop(vo, "also_material")
        body.prop(vo, "keep_cache")
        body.prop(vo, "linear_fix")
    from .collections import _active_level_col
    act = _active_level_col(sc)
    if act is not None:
        try:
            d = level_mood(sc, act)
            w, _f = level_state(sc, act, hour)
            _grey(layout, f"Mood: {d['label']}", "LIGHT_SUN")
            _grey(layout, _slot_text(w) + (f"  (locked at {hour_text(d['lock'])})" if d["lock"] is not None else ""),
                  "BLANK1")
        except Exception as ex:
            _grey(layout, f"Mood: {ex}", "ERROR")
    else:
        _grey(layout, "No level in this file", "INFO")
    if vo.enabled and _ST["handle"] is not None:
        if _ST["pending"]:
            _grey(layout, f"Building {_ST['built']}/{_ST['total']} meshes ({_ST['chunks']} chunks shown)", "SORTTIME")
        _grey(layout, f"{_ST['objects']} meshes, {_ST['tris']:,} triangles: {_ST['chunks']} chunks + "
                      f"{_ST['loose']} single, {_ST['draws']} draws", "TIME")
        _grey(layout, f"Frame {_ST['draw_ms']:.1f} ms (submit {_ST['submit_ms']:.1f}), build {_ST['build_ms']:.0f} "
                      f"ms in {_ST['build_frames']} frames (first frame {_ST['first_ms']:.0f})", "BLANK1")
        if _ST["aa"] > 1:
            _grey(layout, f"Anti-aliasing {_ST['aa']}x: {_ST['aa_size'][0]} x {_ST['aa_size'][1]} buffer", "BLANK1")
        r = layout.row()
        r.operator("og.game_view_stats", text="Print timings", icon="CONSOLE")
    if _ST["error"]:
        layout.label(text=_ST["error"], icon="ERROR")


class OG_PT_GameView(bpy.types.Panel):
    bl_label = "Game View"
    bl_idname = "OG_PT_game_view"
    bl_order = 6                 # (registered after Moods / Oceans: drawn under them)
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "OpenGOAL"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, ctx):
        draw_panel(self.layout, ctx)


CLASSES = (OGGameView, OG_OT_GameViewPlay, OG_OT_GameViewStats, OG_PT_GameView)


def _deferred_sync():
    try:
        sync_handlers()
    except Exception:
        pass
    return None


def register_props():
    bpy.types.Scene.og_game_view = PointerProperty(type=OGGameView)
    bpy.types.WindowManager.og_game_view_hour = FloatProperty(
        name="Hour", default=12.0, min=0.0, max=24.0, precision=2, step=10, update=_live_update,
        description="The time of day shown, live while playing (drag to jump; Pause writes it into the scene's Hour)")
    for lst, fn in ((bpy.app.handlers.load_post, _on_load), (bpy.app.handlers.depsgraph_update_post, _on_depsgraph),
                    (bpy.app.handlers.undo_post, _on_undo), (bpy.app.handlers.redo_post, _on_undo)):
        if fn not in lst:
            lst.append(fn)
    if not bpy.app.background:
        bpy.app.timers.register(_deferred_sync, first_interval=0.0)   # (bpy.data is restricted during register)


def unregister_props():
    _ST["playing"] = False
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)
    if bpy.app.timers.is_registered(_deferred_sync):
        bpy.app.timers.unregister(_deferred_sync)
    if bpy.app.timers.is_registered(_build_tick):
        bpy.app.timers.unregister(_build_tick)
    _ST["timer"] = _ST["btimer"] = False
    if _ST["handle"] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_ST["handle"], "WINDOW")
        _ST["handle"] = None
    for lst, fn in ((bpy.app.handlers.load_post, _on_load), (bpy.app.handlers.depsgraph_update_post, _on_depsgraph),
                    (bpy.app.handlers.undo_post, _on_undo), (bpy.app.handlers.redo_post, _on_undo)):
        if fn in lst:
            lst.remove(fn)
    clear_caches()
    _GEN.clear()
    _GPU.update(shader=None, env=None, comp=None, aares=None, failed=False, bad=set(), checker=None, white=None,
                fmt=None, fmt_n=None, aa_bad=False)
    if hasattr(bpy.types.Scene, "og_game_view"):
        del bpy.types.Scene.og_game_view
    if hasattr(bpy.types.WindowManager, "og_game_view_hour"):
        del bpy.types.WindowManager.og_game_view_hour
