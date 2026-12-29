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
Depth: the overlay writes depth and tests LESS_EQUAL (opaque / mask first, blend last without depth writes), with a
small offset toward the camera (DEPTH_BIAS, NDC) so it wins over Blender's own Solid surfaces of the same meshes (Solid
mode leaves the scene depth in the buffer at POST_VIEW: checked on 4.4). The offset alone let walls up to
DEPTH_BIAS * d^2 / (2 * clip start) behind Blender's own walls through (metres at 50-100 m with clip start 0.01): with
our own depth writes the level meshes hide each other correctly; Blender's other objects (actors, empties) still test
against Blender's depth. No backface culling: the game's renderer (tfrag3 / tie3, opengl_renderer) never enables it.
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
DEPTH_BIAS = 5e-6           # NDC z offset toward the camera (x w in clip space): against z-fighting with Blender's
                            # surfaces (4.4 check: 49 fighting pixels at 0, none at 2e-5; was 2e-5 before depth writes)
PLAY_INTERVAL = 1.0 / 30.0  # play timer (s); redraws only when the drawn result changes
UI_INTERVAL = 0.5           # the panel's clock label while playing
CHECKER = (0x30, 0xE0)      # gltf_util.cpp texture_pool_debug_checker: 16x16, 4-pixel cells (material without texture)
CHUNK_TRIS = 32768          # merged world-space chunk size (triangles) per (level, material)
COMPACT_DELAY = 1.5         # s without changes before loose (moved / edited) objects are merged back into chunks
SPACE_FORGET = 60.0         # s: a 3D view not drawn for this long stops keeping objects loose (closed views)

# ── state ────────────────────────────────────────────────────────────────────

_ST = {"handle": None, "playing": False, "h0": 0.0, "t0": 0.0, "speed": 1.0, "sig": None, "ui_t": 0.0,
       "error": "", "build_ms": 0.0, "draw_ms": 0.0, "submit_ms": 0.0, "first_ms": 0.0, "tris": 0, "objects": 0,
       "draws": 0, "chunks": 0, "loose": 0, "timer": False, "last_change": 0.0, "validate": False,
       "regroup": False}
_GPU = {"shader": None, "failed": False, "checker": None, "white": None, "fmt": None}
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
            out["moods"] = True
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


def solid_everywhere():
    """Every 3D view of every screen (all windows, all workspaces) in Solid mode (Kuitar: turning the Game View on
    switches to Solid by itself)."""
    n = 0
    try:
        for scr in bpy.data.screens:
            for a in scr.areas:
                if a.type != "VIEW_3D":
                    continue
                for s in a.spaces:
                    if s.type == "VIEW_3D" and s.shading.type != "SOLID":
                        s.shading.type = "SOLID"
                        n += 1
    except Exception:
        pass
    return n


def _enabled_update(self, ctx):
    if not self.enabled:
        pause(write=False)
    else:
        solid_everywhere()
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
    _GROUPS.clear(); _HOME.clear(); _LOOSE.clear(); _MOVED.clear(); _DIRTY.clear(); _LVL.clear()
    _VIS.update(gen=_VIS["gen"] + 1, partial={}, spaces={})
    _ST.update(first_ms=0.0, build_ms=0.0, validate=False, regroup=False)


def level_objects(scene):
    """[(level col, [objects])]: each level's exported Geometry meshes that are drawn (not render-off, not
    invisible collision, not Collision Only). Cached (with the objects themselves: no name lookups per frame); rebuilt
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
        objs = [o for o in exported_meshes(col) if o not in skip and not getattr(o, "set_invisible", False)]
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
    if _GPU["fmt"] is None:
        _GPU["fmt"] = _make_vert_format()
    return _GPU["fmt"]


def _make_vert_format():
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


def _info_by_name(name):
    """material_info of a chunk group's material (by name, cached: no bpy.data lookup per frame); its GPU texture is
    kept in the info ("tex"). A name that's gone (renamed / deleted material) asks for a material re-read."""
    d = _MAT.get(name)
    if d is None:
        mat = bpy.data.materials.get(name) if name else None
        if name and mat is None:
            _ST["regroup"] = True
        d = _MAT[name] = material_info(mat)
    if "tex" not in d:
        d["tex"] = _texture(d["image"])
        d["params"] = (d["alpha_min"], d["filt"], d["wrap"], 1.0 if d["mode"] == "BLEND" else 0.0)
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


def _make_batch(pos, uv, cols, idx):
    import gpu
    vbo = gpu.types.GPUVertBuf(_vert_format(), len(pos))
    _fill(vbo, "pos", np.ascontiguousarray(pos, np.float32))
    _fill(vbo, "uv", np.ascontiguousarray(uv, np.float32))
    for k in range(SLOT_COUNT):
        _fill(vbo, f"c{k}", np.ascontiguousarray(cols[:, 4 * k:4 * k + 4]))
    return gpu.types.GPUBatch(type="TRIS", buf=vbo, elem=_index_buf(idx))


def _level_bake(col):
    b = getattr(col, "og_bake", None)
    return (bool(getattr(b, "tod_enabled", False)), int(getattr(b, "color_depth", 8))) if b is not None else (False, 8)


def _slot_names(o):
    return [s.material.name if s.material is not None else "" for s in o.material_slots]


def _okey(o, bake):
    return (o.data.as_pointer(), len(o.data.loops), _GEN.get(o.name, 0)) + bake


def split_parts(pos, uv, cols, tris, mi, names):
    """{material name: (pos, uv, cols, idx)}: an object's triangles per material (material indices without a slot /
    material: ""), each with only the corners it uses (idx: (n, 3) int32 into its own arrays)."""
    by = {}
    for m in np.unique(mi):
        m = int(m)
        by.setdefault(names[m] if m < len(names) else "", []).append(tris[mi == m])
    parts = {}
    for nm, lst in by.items():
        t = (np.concatenate(lst) if len(lst) > 1 else lst[0]).ravel()
        used, inv = np.unique(t, return_inverse=True)
        parts[nm] = (pos[used], uv[used], cols[used], inv.reshape(-1, 3).astype(np.int32))
    return parts


def _build_entry(o, bake):
    """An object's per-material arrays (object space)."""
    me, tmp = o.data, None
    if any(m.show_viewport for m in o.modifiers):
        try:
            ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
            me, tmp = ev.to_mesh(), ev
        except Exception:
            me, tmp = o.data, None
    try:
        pos, uv, cols, tris, mi = mesh_arrays(me, bake[0], bake[1])
    finally:
        if tmp is not None:
            tmp.to_mesh_clear()
    names = _slot_names(o)
    return {"key": _okey(o, bake), "parts": split_parts(pos, uv, cols, tris, mi, names) if len(tris) else {},
            "mats": names, "tris": len(tris), "mw": None, "lb": None}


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
        ch = lst[-1] if lst and (lst[-1]["tris"] + t <= CHUNK_TRIS or not lst[-1]["members"]) else None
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
    P, U, C, I = [], [], [], []
    base = total = 0
    for n in ch["members"]:
        e = _OBJ.get(n)
        p = e["parts"].get(m) if e is not None else None
        if p is None:
            continue
        total += len(p[3])
        if n in _LOOSE or e["mw"] is None:
            continue
        M = np.array(e["mw"], np.float64)
        P.append((p[0] @ M[:3, :3].T + M[:3, 3]).astype(np.float32))
        U.append(p[1]); C.append(p[2]); I.append(p[3] + base)
        base += len(p[0])
    ch["tris"], ch["dirty"] = total, False
    ch["batch"] = _make_batch(np.concatenate(P), np.concatenate(U), np.concatenate(C), np.concatenate(I)) \
        if P else None


def _loose_batches(e):
    if e["lb"] is None:
        e["lb"] = {m: _make_batch(*p) for m, p in e["parts"].items() if len(p[3])}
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
    _DIRTY.update(n for n in level_of if n not in _OBJ)
    if _ST["validate"]:
        _ST["validate"] = False
        _DIRTY.update(level_of)


def _process_dirty(now):
    """The objects the depsgraph touched (and new ones): re-read the changed meshes; an object that changed leaves its
    chunks (drawn on its own until merged back). The first build (no chunks yet) merges directly."""
    objs, level_of, cols = _LIST.get("objs", {}), _LIST.get("level_of", {}), _LIST.get("cols", {})
    initial = not _GROUPS
    names, n_built = list(_DIRTY), 0
    _DIRTY.clear()
    for n in names:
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


def _update(space, now):
    """Everything the caches need before a frame; returns whether anything was (re)built."""
    if _LIST.pop("fresh", False):
        _sync_list(now)
    if _ST["regroup"]:
        _ST["regroup"] = False
        for n, o in _LIST.get("objs", {}).items():
            e = _OBJ.get(n)
            if e is not None and _slot_names(o) != e["mats"]:
                _GEN[n] = _GEN.get(n, 0) + 1
                _DIRTY.add(n)
    work = _process_dirty(now) if _DIRTY else 0
    hidden = _scan_visibility(space, now)
    if _MOVED and now - _ST["last_change"] > COMPACT_DELAY:
        _compact(now)
    nchunks = 0
    for gk in list(_GROUPS):
        lst = _GROUPS[gk]
        for ch in list(lst):
            if ch["dirty"]:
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
    return work, hidden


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
        levels = level_objects(sc)
        work, hidden = _update(space, t0)
        t1 = time.perf_counter()
        if work:
            _ST["build_ms"] = (t1 - t0) * 1000.0
            if not _ST["first_ms"]:
                _ST["first_ms"] = _ST["build_ms"]
        _ST["draws"] = _submit(sh, sc, vo, rv3d, levels, hidden)
        t2 = time.perf_counter()
        _ST.update(error="", submit_ms=(t2 - t1) * 1000.0, draw_ms=(t2 - t0) * 1000.0, loose=len(_LOOSE))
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


def _submit(sh, sc, vo, rv3d, levels, hidden):
    """The frame's draw calls: opaque / mask chunks then loose objects (depth written), then the blend ones (depth
    tested, not written). Uniforms are set only when they change. Returns the number of draw calls."""
    import gpu
    hour = current_hour(vo)
    from .collections import _active_level_col
    act = _active_level_col(sc)
    fog = level_state(sc, act, hour)[1] if act is not None and vo.show_fog else None
    weights = {col.name: level_state(sc, col, hour)[0] for col, _objs in levels}
    pm, vm = rv3d.perspective_matrix, rv3d.view_matrix
    row = tuple(vm[2])
    solid, blend = [], []
    for gk, chunks in _GROUPS.items():
        info = _info_by_name(gk[1])
        if not info["hidden"] and gk[0] in weights:
            (blend if info["mode"] == "BLEND" else solid).append((gk[0], info, chunks))
    lsolid, lblend = [], []
    if _LOOSE:
        objs, level_of = _LIST.get("objs", {}), _LIST.get("level_of", {})
        for n in _LOOSE:
            e = _OBJ.get(n)
            if n in hidden or e is None:
                continue
            o = objs.get(n)
            lvl = level_of.get(n)
            if o is None or lvl not in weights:
                continue
            mw = o.matrix_world
            m = (pm @ mw, tuple((vm @ mw)[2]))
            for mname, b in _loose_batches(e).items():
                info = _info_by_name(mname)
                if not info["hidden"]:
                    (lblend if info["mode"] == "BLEND" else lsolid).append((lvl, info, m, b))
    gpu.state.depth_test_set("LESS_EQUAL")
    gpu.state.depth_mask_set(True)
    sh.bind()
    if fog is not None:
        sh.uniform_float("fogColor", (fog[0] / 255.0, fog[1] / 255.0, fog[2] / 255.0, 1.0))
        sh.uniform_float("fogDists", fog[3:7])
    else:
        sh.uniform_float("fogColor", (0.0, 0.0, 0.0, 0.0))
        sh.uniform_float("fogDists", (0.0, 1.0, 255.0, 255.0))
    sh.uniform_float("misc", (DEPTH_BIAS, 1.0 if vo.linear_fix else 0.0, 0.0, 0.0))
    cur = {"lvl": None, "info": None, "m": None}
    draws = 0

    def state(lvl, info, m):
        if lvl != cur["lvl"]:
            w = weights[lvl]
            sh.uniform_float("w0", w[0:4])
            sh.uniform_float("w1", w[4:8])
            cur["lvl"] = lvl
        if info is not cur["info"]:
            sh.uniform_float("params", info["params"])
            sh.uniform_sampler("image", info["tex"])
            cur["info"] = info
        if m is not cur["m"]:
            sh.uniform_float("mvp", m[0])
            sh.uniform_float("depthRow", m[1])
            cur["m"] = m

    world = (pm, row)
    for phase, (groups, loose) in enumerate(((solid, lsolid), (blend, lblend))):
        if phase == 1:
            if not groups and not loose:
                break
            gpu.state.depth_mask_set(False)
            gpu.state.blend_set("ALPHA")
        for lvl, info, chunks in groups:
            first = True
            for ch in chunks:
                b = ch["batch"]
                if b is None:
                    continue
                if first:
                    state(lvl, info, world)
                    first = False
                b.draw(sh)
                draws += 1
        for lvl, info, m, b in loose:
            state(lvl, info, m)
            b.draw(sh)
            draws += 1
    return draws


def stats():
    """The Game View's counters (also printed by the panel's Print timings button)."""
    return {k: _ST[k] for k in ("objects", "tris", "chunks", "loose", "draws", "draw_ms", "submit_ms", "build_ms",
                                "first_ms")}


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
        _grey(layout, f"{_ST['objects']} meshes, {_ST['tris']:,} triangles: {_ST['chunks']} chunks + "
                      f"{_ST['loose']} single, {_ST['draws']} draws", "TIME")
        _grey(layout, f"Frame {_ST['draw_ms']:.1f} ms (submit {_ST['submit_ms']:.1f}), build {_ST['build_ms']:.0f} "
                      f"ms (first {_ST['first_ms']:.0f})", "BLANK1")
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
    _GPU.update(shader=None, failed=False, checker=None, white=None, fmt=None)
    if hasattr(bpy.types.Scene, "og_game_view"):
        del bpy.types.Scene.og_game_view
