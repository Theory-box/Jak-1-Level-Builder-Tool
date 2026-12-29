"""Game View (Kuitar's 1:1 visual overlay), step 1: the level overlay.

Drawn over the 3D view in Solid mode with the GPU (nothing is created: materials, colour layers and the GLB export are
never touched): each level's exported Geometry meshes as the game draws its background (tfrag3.vert / .frag):
    out = saturate(T * 2 * C), C = sum_k w_k * palette_k (the 8 time-of-day layers as the GLB carries them: game bytes,
    palette.mesh_vectors: the builder's fallback rules, Color Depth), then the fog mix.
The slot weights w_k come from the level's mood at the hour (mood.gc update-mood-palette: two slots at a time, rounded
to 1/64; fixed-slot mood functions: one slot), the fog from the active level's mood (update-mood-fog: unrounded lerp of
the fog table; clear = lerp(clear at start, clear at end) over start..end, clamped; mix = (255 - clear) / 255).
Textures: the material's Base Color image, raw bytes (Image.pixels), sampled like the game (nearest / linear by the
image node, repeat / clamp); no texture: the builder's 16x16 debug checkerboard. Alpha: the glTF mode the exporter
derives from the material (OPAQUE: none; MASK: discard below int(cutoff * 127) / 127; BLEND: blended, no depth write).

Speed (Kuitar: only recompute what was edited): one GPU vertex buffer per object (8 colour layers as U8x4 attributes),
keyed by (mesh pointer, loops, an edit generation bumped by the depsgraph for that object only); the world matrix, the
hour, the weights and the fog are uniforms (moving an object / playing the clock rebuild nothing). Textures cached per
image, material info per material, the object list per level (rebuilt on collection / object property changes), the
mood tables per level (re-read on scene edits).
Depth: Blender's own Solid surfaces stay beneath; the overlay is depth tested LESS_EQUAL against them with a small
offset toward the camera (DEPTH_BIAS, in clip space) and doesn't write depth (Blender's buffer is left as it was).
"""
from __future__ import annotations

import math
import time

import bpy
import numpy as np
from bpy.props import BoolProperty, FloatProperty, PointerProperty

# ── constants found in the game ──────────────────────────────────────────────

# time-of-day.gc time-of-day-tick: frame += time-ratio (300) * time-adjust-ratio (1 at 60 fps) per frame, 300 ticks a
# second -> one game second per frame: 60 game seconds a real second -> 1 game hour = 60 real seconds (a day 24 min)
GAME_HOURS_PER_SECOND = 1.0 / 60.0
SLOT_COUNT = 8
DEPTH_BIAS = 2e-5           # clip-space z offset toward the camera (x w): against z-fighting with Blender's surfaces
PLAY_INTERVAL = 1.0 / 30.0  # play timer (s); redraws only when the drawn result changes
UI_INTERVAL = 0.5           # the panel's clock label while playing
CHECKER = (0x30, 0xE0)      # gltf_util.cpp texture_pool_debug_checker: 16x16, 4-pixel cells (material without texture)

# ── state ────────────────────────────────────────────────────────────────────

_ST = {"handle": None, "playing": False, "h0": 0.0, "t0": 0.0, "speed": 1.0, "sig": None, "ui_t": 0.0,
       "error": "", "build_ms": 0.0, "draw_ms": 0.0, "tris": 0, "objects": 0, "timer": False}
_GPU = {"shader": None, "failed": False, "checker": None, "white": None}
_LIST: dict = {}       # "levels": [(level col name, [object names])], "key": (scene, active level, n objects)
_MESH_USERS: dict = {}  # mesh name -> object names (depsgraph Mesh updates -> those objects)
_GEN: dict = {}        # object name -> edit generation
_OBJ: dict = {}        # object name -> {"key", "vbo", "groups": [(material index, batch)], "tris"}
_MAT: dict = {}        # material name -> info dict
_TEX: dict = {}        # (image name, pointer) -> GPUTexture
_MOOD: dict = {}       # level col name -> resolved mood (plain data)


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


def clock_hour(h0, seconds, speed):
    """The play clock: the hour after this many real seconds at this speed (1 = the game's clock)."""
    return (h0 + seconds * speed * GAME_HOURS_PER_SECOND) % 24.0


def hour_text(h):
    m = int(round((h % 24.0) * 60.0)) % (24 * 60)
    return f"{m // 60:02d}:{m % 60:02d}"


def classify(updates):
    """What depsgraph updates mean for the caches. updates: [(kind, name, geometry, shading, transform)] ->
    {"list": rebuild the object lists, "objects": names to rebuild, "meshes": mesh names, "materials": material info
    to re-read, "images": textures to reload, "moods": re-read the moods}.
    Moving an object (transform only) changes nothing (its matrix is a uniform)."""
    out = {"list": False, "objects": set(), "meshes": set(), "materials": False, "images": set(), "moods": False}
    for kind, name, geom, shading, transform in updates:
        if kind == "Collection":
            out["list"] = True
        elif kind == "Scene":
            out["moods"] = True
        elif kind == "Object":
            if geom or shading:
                out["objects"].add(name)
            elif not transform:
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


def resolve_mood(scene, col):
    """{label, palette, fog_rows, fog, fixed, lock} of a level: its custom mood (this file) or the game's mood by name;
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
                   fog_rows=_interp(v, m.fog_interp, m), fog=_custom_fog_table(scene, m, v))
    else:
        name = mood_name(col)
        info = v.get("moods", {}).get(name)
        label = f"{name} (game)"
        if info is None:
            info = v.get("moods", {}).get("default", {})
            label = f"{name} (not a game mood: the default one)"
        out = dict(label=label, palette=interp.get(info.get("palette-interp"), default_rows),
                   fog_rows=interp.get(info.get("fog-interp"), default_rows),
                   fog=[_vanilla_fog(e) for e in (v.get("fog", {}).get(info.get("mood-fog-table", name)) or [None] * 8)])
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


# ── scene properties ─────────────────────────────────────────────────────────

def _upd_redraw(self, context):
    """(a property update: a named function, not a lambda: with string annotations a lambda gets no module globals)"""
    _redraw()


def _redraw(ui=False):
    try:
        for w in bpy.context.window_manager.windows:
            for a in w.screen.areas:
                if a.type != "VIEW_3D":
                    continue
                for r in a.regions:
                    if r.type == "WINDOW" or (ui and r.type == "UI"):
                        r.tag_redraw()
    except Exception:
        pass


def _enabled_update(self, ctx):
    if not self.enabled:
        pause(write=False)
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
    _ST.update(playing=True, h0=vo.hour % 24.0, t0=time.perf_counter(), speed=vo.speed, sig=None)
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
        sig = _signature(sc, current_hour(vo, now))
        if sig != _ST["sig"]:
            _ST["sig"] = sig
            _redraw()
        if now - _ST["ui_t"] >= UI_INTERVAL:
            _ST["ui_t"] = now
            _redraw(ui=True)
    except Exception:
        import traceback
        traceback.print_exc()
        _ST["playing"] = _ST["timer"] = False
        return None
    return PLAY_INTERVAL


# ── caches ──────────────────────────────────────────────────────────────────

def clear_caches():
    _LIST.clear(); _MESH_USERS.clear(); _OBJ.clear(); _MAT.clear(); _TEX.clear(); _MOOD.clear()


def level_objects(scene):
    """[(level col, [objects])]: each level's exported Geometry meshes that are drawn (not render-off, not
    invisible collision, not Collision Only). Cached; rebuilt when the depsgraph says collections / object
    properties changed, the active level changed or an object is gone."""
    from .collections import _all_level_collections
    key = (scene.name, getattr(getattr(scene, "og_props", None), "active_level", ""), len(bpy.data.objects))
    if _LIST.get("key") != key:
        _LIST.pop("levels", None)
    levels = _LIST.get("levels")
    if levels is not None:
        out = []
        for cname, names in levels:
            col = bpy.data.collections.get(cname)
            objs = [bpy.data.objects.get(n) for n in names]
            if col is None or any(o is None for o in objs):
                break
            out.append((col, objs))
        else:
            return out
    from .export.glb import exported_meshes, find_sub_collection
    out, levels = [], []
    _MESH_USERS.clear()
    for col in _all_level_collections(scene):
        coll_only = find_sub_collection(col, "Geometry", "Collision Only")
        skip = set(coll_only.all_objects) if coll_only is not None else set()
        objs = [o for o in exported_meshes(col) if o not in skip and not getattr(o, "set_invisible", False)]
        for o in objs:
            _MESH_USERS.setdefault(o.data.name, []).append(o.name)
        out.append((col, objs))
        levels.append((col.name, [o.name for o in objs]))
    _LIST.update(levels=levels, key=key)
    keep = {n for _c, ns in levels for n in ns}
    for n in [n for n in _OBJ if n not in keep]:
        del _OBJ[n]
    return out


def apply_updates(c):
    """Apply classify()'s result to the caches."""
    if c["list"]:
        _LIST.pop("levels", None)
    if c["moods"] or c["list"]:
        _MOOD.clear()
    for n in c["objects"]:
        _GEN[n] = _GEN.get(n, 0) + 1
    for mn in c["meshes"]:
        for n in _MESH_USERS.get(mn, ()):
            _GEN[n] = _GEN.get(n, 0) + 1
    if c["materials"]:
        _MAT.clear()
    if c["images"]:
        for k in [k for k in _TEX if k[0] in c["images"]]:
            del _TEX[k]
        _MAT.clear()


@bpy.app.handlers.persistent
def _on_depsgraph(scene, depsgraph):
    if _ST["handle"] is None:
        _MOOD.clear()                          # (the panel's mood line; nothing else is cached while off)
        return
    items = []
    for u in depsgraph.updates:
        i = u.id
        items.append((type(getattr(i, "original", i)).__name__ if not isinstance(i, bpy.types.Object) else "Object",
                      i.name, u.is_updated_geometry, u.is_updated_shading, u.is_updated_transform))
    apply_updates(classify(items))


@bpy.app.handlers.persistent
def _on_undo(*_a):
    # (undo keeps unchanged IDs where they were: their batches stay; re-read ones have new mesh pointers -> rebuilt)
    _LIST.clear(); _MAT.clear(); _MOOD.clear()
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
  gl_Position.z -= misc.x * gl_Position.w;
}
"""
_FRAG = """
vec4 fetch_wrapped(ivec2 p, ivec2 sz)
{
  if (params.z < 0.5) {
    p = p - sz * ivec2(floor(vec2(p) / vec2(sz)));
  }
  else {
    p = clamp(p, ivec2(0), sz - ivec2(1));
  }
  return texelFetch(image, p, 0);
}

vec4 sample_tex(vec2 uv)
{
  ivec2 sz = max(textureSize(image, 0), ivec2(1));
  vec2 st = uv * vec2(sz);
  if (params.y < 0.5) {
    return fetch_wrapped(ivec2(floor(st)), sz);
  }
  vec2 f = st - 0.5;
  ivec2 i = ivec2(floor(f));
  vec2 fr = f - floor(f);
  vec4 a = mix(fetch_wrapped(i, sz), fetch_wrapped(i + ivec2(1, 0), sz), fr.x);
  vec4 b = mix(fetch_wrapped(i + ivec2(0, 1), sz), fetch_wrapped(i + ivec2(1, 1), sz), fr.x);
  return mix(a, b, fr.y);
}

void main()
{
  vec4 T = sample_tex(vuv);
  float a = T.a * vcol.a;
  if (a < params.x) {
    discard;
  }
  vec3 rgb = clamp(T.rgb * 2.0 * vcol.rgb, 0.0, 1.0);
  rgb = mix(rgb, fogColor.rgb, vfog);
  if (misc.y > 0.5) {
    rgb = mix(rgb / 12.92, pow((rgb + 0.055) / 1.055, vec3(2.4)), step(vec3(0.04045), rgb));
  }
  FragColor = vec4(rgb, params.w > 0.5 ? clamp(a, 0.0, 1.0) : 1.0);
}
"""


def _shader():
    if _GPU["shader"] is None and not _GPU["failed"] and not bpy.app.background:
        import gpu
        try:
            info = gpu.types.GPUShaderCreateInfo()
            info.push_constant("MAT4", "mvp")
            info.push_constant("VEC4", "depthRow")
            info.push_constant("VEC4", "w0")
            info.push_constant("VEC4", "w1")
            info.push_constant("VEC4", "fogColor")       # rgb 0-1, w: fog on (1) / off (0)
            info.push_constant("VEC4", "fogDists")       # start m, end m, clear at start, clear at end
            info.push_constant("VEC4", "params")         # alpha min, linear filter, clamp, blend
            info.push_constant("VEC4", "misc")           # depth bias, linear framebuffer
            info.sampler(0, "FLOAT_2D", "image")
            info.vertex_in(0, "VEC3", "pos")
            info.vertex_in(1, "VEC2", "uv")
            for k in range(SLOT_COUNT):
                info.vertex_in(2 + k, "VEC4", f"c{k}")
            iface = gpu.types.GPUStageInterfaceInfo("og_game_view_iface")
            iface.smooth("VEC4", "vcol")
            iface.smooth("VEC2", "vuv")
            iface.smooth("FLOAT", "vfog")
            info.vertex_out(iface)
            info.fragment_out(0, "VEC4", "FragColor")
            info.vertex_source(_VERT)
            info.fragment_source(_FRAG)
            _GPU["shader"] = gpu.shader.create_from_info(info)
        except Exception:
            import traceback
            traceback.print_exc()
            _GPU["failed"] = True
            _ST["error"] = "The Game View shader didn't compile (see the console)"
    return _GPU["shader"]


def _vert_format():
    import gpu
    fmt = gpu.types.GPUVertFormat()
    fmt.attr_add(id="pos", comp_type="F32", len=3, fetch_mode="FLOAT")
    fmt.attr_add(id="uv", comp_type="F32", len=2, fetch_mode="FLOAT")
    for k in range(SLOT_COUNT):
        fmt.attr_add(id=f"c{k}", comp_type="U8", len=4, fetch_mode="INT_TO_FLOAT_UNIT")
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


def image_pixels(img):
    """(w, h, float32 RGBA) of an image as the GLB carries it: 8-bit images: their stored bytes / 255 (Image.pixels
    isn't colour managed); float images in a non-linear space are stored linear: back to sRGB."""
    w, h = img.size
    if not w or not h:
        return 0, 0, None
    px = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(px)
    if img.is_float and img.colorspace_settings.name not in ("Linear", "Linear Rec.709", "Non-Color", "Raw"):
        rgb = px.reshape(-1, 4)[:, :3]
        rgb[:] = np.where(rgb <= 0.0031308, rgb * 12.92, 1.055 * np.power(np.maximum(rgb, 0.0), 1 / 2.4) - 0.055)
    return w, h, np.clip(px, 0.0, 1.0)


def _texture(img):
    if img is None:
        return _checker()
    key = (img.name, img.as_pointer())
    t = _TEX.get(key)
    if t is None:
        try:
            w, h, px = image_pixels(img)
        except Exception:
            w = h = 0
        t = _TEX[key] = _gpu_texture(w, h, px) if w and h else _checker()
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


def _alpha_mode(mat, bsdf):
    """(mode, cutoff) like Blender's glTF exporter: alpha not linked and 1: OPAQUE; a Round / Greater Than / 1 - Less
    Than math node on the alpha: MASK (its cutoff); legacy Alpha Clip: MASK; else BLEND."""
    if getattr(mat, "blend_method", "") == "CLIP":
        return "MASK", float(getattr(mat, "alpha_threshold", 0.5))
    inp = bsdf.inputs.get("Alpha") if bsdf is not None else None
    if inp is None:
        return "OPAQUE", 0.0
    if not inp.is_linked:
        return ("OPAQUE", 0.0) if inp.default_value >= 1.0 else ("BLEND", 0.0)
    n = inp.links[0].from_node
    if n.type == "MATH":
        if n.operation == "ROUND":
            return "MASK", 0.5
        if n.operation == "GREATER_THAN":
            return "MASK", float(n.inputs[1].default_value)
        if n.operation == "SUBTRACT" and n.inputs[1].is_linked:
            m = n.inputs[1].links[0].from_node
            if m.type == "MATH" and m.operation == "LESS_THAN":
                return "MASK", float(m.inputs[1].default_value)
    return "BLEND", 0.0


def material_info(mat):
    """{image, mode, alpha_min, filt, wrap, hidden} of a material (cached per material)."""
    if mat is None:
        return {"image": None, "mode": "OPAQUE", "alpha_min": 0.0, "filt": 1.0, "wrap": 0.0, "hidden": False}
    d = _MAT.get(mat.name)
    if d is not None:
        return d
    img_node = bsdf = None
    if mat.use_nodes and mat.node_tree is not None:
        nodes = mat.node_tree.nodes
        bsdf = next((n for n in nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf is not None and bsdf.inputs.get("Base Color") is not None:
            img_node = _upstream(bsdf.inputs["Base Color"], {"TEX_IMAGE"})
    mode, cutoff = _alpha_mode(mat, bsdf)
    d = _MAT[mat.name] = {
        "image": img_node.image if img_node is not None else None, "mode": mode,
        "alpha_min": (int(cutoff * 127) / 127.0) if mode == "MASK" else 0.0,      # (aref = cutoff * 127, / 127)
        "filt": 0.0 if img_node is not None and img_node.interpolation == "Closest" else 1.0,
        "wrap": 0.0 if img_node is None or img_node.extension == "REPEAT" else 1.0,
        "hidden": bool(getattr(mat, "set_invisible", False)),
    }
    return d


# ── per-object batches ──────────────────────────────────────────────────────

def mesh_arrays(me, tod, bits):
    """(positions (loops, 3) f32, uvs (loops, 2) f32, colours (loops, 32) u8, triangles (n, 3) loop indices,
    material index per triangle) of a mesh."""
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
    cols = np.ascontiguousarray(mesh_vectors(me, tod, True, bits), dtype=np.uint8) if nl else \
        np.zeros((0, 32), np.uint8)
    return pos, uv, cols, tl.reshape(-1, 3), mi


def _fill(vbo, name, arr):
    try:
        vbo.attr_fill(name, arr)
    except Exception:
        vbo.attr_fill(name, arr.tolist())


def _index_buf(idx):
    import gpu
    try:
        return gpu.types.GPUIndexBuf(type="TRIS", seq=np.ascontiguousarray(idx, np.int32))
    except Exception:
        return gpu.types.GPUIndexBuf(type="TRIS", seq=idx.tolist())


def _build(o, col):
    import gpu
    me, tmp = o.data, None
    if any(m.show_viewport for m in o.modifiers):
        try:
            ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
            me, tmp = ev.to_mesh(), ev
        except Exception:
            me, tmp = o.data, None
    try:
        b = col.og_bake
        pos, uv, cols, tris, mi = mesh_arrays(me, bool(b.tod_enabled), int(b.color_depth))
    finally:
        if tmp is not None:
            tmp.to_mesh_clear()
    e = {"groups": [], "tris": len(tris), "vbo": None}
    if not len(tris):
        return e
    vbo = gpu.types.GPUVertBuf(_vert_format(), len(pos))
    _fill(vbo, "pos", pos)
    _fill(vbo, "uv", uv)
    for k in range(SLOT_COUNT):
        _fill(vbo, f"c{k}", np.ascontiguousarray(cols[:, 4 * k:4 * k + 4]))
    e["vbo"] = vbo
    for m in np.unique(mi):
        e["groups"].append((int(m), gpu.types.GPUBatch(type="TRIS", buf=vbo, elem=_index_buf(tris[mi == m]))))
    return e


def _entry(o, col):
    key = (o.data.as_pointer(), len(o.data.loops), _GEN.get(o.name, 0))
    e = _OBJ.get(o.name)
    if e is None or e["key"] != key:
        t = time.perf_counter()
        e = _build(o, col)
        e["key"] = key
        _OBJ[o.name] = e
        _ST["build_ms"] = (time.perf_counter() - t) * 1000.0
    return e


# ── drawing ─────────────────────────────────────────────────────────────────

def _draw():
    ctx = bpy.context
    vo = settings(ctx.scene)
    if vo is None or not vo.enabled or not vo.show_geometry:
        return
    space, rv3d = ctx.space_data, getattr(ctx, "region_data", None)
    if rv3d is None or space is None or getattr(space.shading, "type", "") != "SOLID":
        return
    sh = _shader()
    if sh is None:
        return
    import gpu
    t0 = time.perf_counter()
    depth0, blend0 = gpu.state.depth_test_get(), gpu.state.blend_get()
    mask_get = getattr(gpu.state, "depth_mask_get", None)
    mask0 = mask_get() if mask_get is not None else True
    try:
        sc = ctx.scene
        hour = current_hour(vo)
        from .collections import _active_level_col
        act = _active_level_col(sc)
        fog = level_state(sc, act, hour)[1] if act is not None and vo.show_fog else None
        pm, vm = rv3d.perspective_matrix, rv3d.view_matrix
        gpu.state.depth_test_set("LESS_EQUAL")
        gpu.state.depth_mask_set(False)
        sh.bind()
        if fog is not None:
            sh.uniform_float("fogColor", (fog[0] / 255.0, fog[1] / 255.0, fog[2] / 255.0, 1.0))
            sh.uniform_float("fogDists", fog[3:7])
        else:
            sh.uniform_float("fogColor", (0.0, 0.0, 0.0, 0.0))
            sh.uniform_float("fogDists", (0.0, 1.0, 255.0, 255.0))
        sh.uniform_float("misc", (DEPTH_BIAS, 1.0 if vo.linear_fix else 0.0, 0.0, 0.0))
        later, tris, n = [], 0, 0
        for col, objs in level_objects(sc):
            w = level_state(sc, col, hour)[0]
            for o in objs:
                if o.mode == "EDIT" or not o.visible_get(viewport=space):
                    continue
                e = _entry(o, col)
                if not e["groups"]:
                    continue
                n += 1
                tris += e["tris"]
                mw = o.matrix_world
                mv = vm @ mw
                for mi, batch in e["groups"]:
                    slots = o.material_slots
                    info = material_info(slots[mi].material if mi < len(slots) else None)
                    if info["hidden"]:
                        continue
                    item = (pm @ mw, tuple(mv[2]), w, info, batch)
                    if info["mode"] == "BLEND":
                        later.append(item)
                    else:
                        _draw_item(sh, item)
        if later:
            gpu.state.blend_set("ALPHA")
            for item in later:
                _draw_item(sh, item)
        _ST.update(tris=tris, objects=n, error="", draw_ms=(time.perf_counter() - t0) * 1000.0)
    except Exception as ex:
        msg = f"Game View draw failed: {ex}"
        if msg != _ST["error"]:                # (printed once, not every redraw)
            import traceback
            traceback.print_exc()
        _ST["error"] = msg
    finally:
        gpu.state.blend_set(blend0)
        gpu.state.depth_mask_set(mask0)
        gpu.state.depth_test_set(depth0)


def _draw_item(sh, item):
    mvp, row, w, info, batch = item
    sh.uniform_float("mvp", mvp)
    sh.uniform_float("depthRow", row)
    sh.uniform_float("w0", w[0:4])
    sh.uniform_float("w1", w[4:8])
    sh.uniform_float("params", (info["alpha_min"], info["filt"], info["wrap"], 1.0 if info["mode"] == "BLEND" else 0.0))
    sh.uniform_sampler("image", _texture(info["image"]))
    batch.draw(sh)


# ── handlers on / off ───────────────────────────────────────────────────────

def any_enabled():
    try:
        return any(getattr(s, "og_game_view", None) is not None and s.og_game_view.enabled for s in bpy.data.scenes)
    except Exception:
        return False


def sync_handlers():
    """The draw handler is there only while a scene has the Game View on (caches start fresh when it comes on)."""
    on = any_enabled() and not bpy.app.background
    if on and _ST["handle"] is None:
        clear_caches()
        _ST["handle"] = bpy.types.SpaceView3D.draw_handler_add(_draw, (), "WINDOW", "POST_VIEW")
    elif not on and _ST["handle"] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_ST["handle"], "WINDOW")
        _ST["handle"] = None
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
            and space.shading.type != "SOLID":
        _grey(layout, "Shown in Solid mode only", "INFO")
    head, body = layout.panel("og_game_view_features", default_closed=True)
    head.label(text="Features")
    if body is not None:
        body.prop(vo, "show_geometry")
        r = body.row()
        r.active = vo.show_geometry
        r.prop(vo, "show_fog")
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
        _grey(layout, f"{_ST['objects']} meshes, {_ST['tris']:,} triangles, draw {_ST['draw_ms']:.1f} ms", "TIME")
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


CLASSES = (OGGameView, OG_OT_GameViewPlay, OG_PT_GameView)


def _deferred_sync():
    try:
        sync_handlers()
    except Exception:
        pass
    return None


def register_props():
    bpy.types.Scene.og_game_view = PointerProperty(type=OGGameView)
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
    _ST["timer"] = False
    if _ST["handle"] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_ST["handle"], "WINDOW")
        _ST["handle"] = None
    for lst, fn in ((bpy.app.handlers.load_post, _on_load), (bpy.app.handlers.depsgraph_update_post, _on_depsgraph),
                    (bpy.app.handlers.undo_post, _on_undo), (bpy.app.handlers.redo_post, _on_undo)):
        if fn in lst:
            lst.remove(fn)
    clear_caches()
    _GEN.clear()
    _GPU.update(shader=None, failed=False, checker=None, white=None)
    if hasattr(bpy.types.Scene, "og_game_view"):
        del bpy.types.Scene.og_game_view
