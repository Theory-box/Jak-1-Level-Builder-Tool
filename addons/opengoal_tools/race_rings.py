# ---------------------------------------------------------------------------
# race_rings.py — OpenGOAL Level Tools
# A race-ring with a path exports one ring per path point (DB path panel
# option "rings"): linked next / prev, alt-actor = the first ring, the actor's
# settings and task on every ring, timeout = the actor's time x the point's
# Radius, rotoffset = the point's Tilt (+ the actor's extra yaw), movie-pos on
# the last ring only.
#
# Ring facing (rolling-race-ring.gc init-from-entity!): yaw rot-y from the
# neighbours, flattened to the ground:
#   middle ring: s = norm(prev - here) + norm(next - here) (bisector);
#                rot-y = angle of s from +z (negative when s.x < 0)
#   end rings:   face = next - here (first) or here - prev (last);
#                rot-y = angle of face from +z + 90 deg
#   rot-y += rotoffset; the ring's axis is (cos rot-y, 0, -sin rot-y).
# Each point gets a circle (overlay.py, drawn in its XZ plane: local Y = the
# ring's axis), 4.5 m like the ring particles.
# ---------------------------------------------------------------------------
from __future__ import annotations

import math
import bpy
import mathutils

from .coords import to_game

RING_RADIUS = 4.5     # m, the particle ring (the pass-through cylinder is 6 m)
_PREVIEW_PROP = "og_preview_mesh"


def uses_rings(o) -> bool:
    from . import db
    p = o.name.split("_", 2)
    return (len(p) >= 3 and p[0] == "ACTOR"
            and db.panel_option(p[1], "path", "rings", False) is True)


def points(o) -> list:
    """[{co (Blender world), tilt (rad), weight}] — one per path point."""
    out = []
    for src in getattr(o, "og_waypoint_sources", []):
        s = src.obj
        if s is None or s.name not in bpy.data.objects:
            continue
        if s.type == "EMPTY":
            out.append({"co": s.matrix_world.translation.copy(), "tilt": 0.0, "weight": 1.0})
        elif s.type == "CURVE":
            M = s.matrix_world
            for sp in s.data.splines:
                for p in (sp.bezier_points if sp.type == "BEZIER" else sp.points):
                    co = mathutils.Vector(p.co[:3])
                    # the point's Radius (every curve type, default 1) multiplies the time
                    out.append({"co": M @ co, "tilt": float(p.tilt), "weight": max(0.0, float(p.radius))})
    return out


def _flat_norm(v):
    v = mathutils.Vector((v.x, 0.0, v.z))
    return v.normalized() if v.length > 1e-9 else v


def yaws(pts, extra=0.0) -> list:
    """Game rot-y (radians) per ring, without / with each point's tilt."""
    g = [to_game(p["co"]) for p in pts]
    n = len(g)
    out = []
    for i in range(n):
        prv = g[i - 1] if i > 0 else None
        nxt = g[i + 1] if i < n - 1 else None
        if nxt is not None:
            face = _flat_norm(nxt - g[i])
        elif prv is not None:
            face = _flat_norm(g[i] - prv)
        else:
            face = mathutils.Vector((0, 0, 1))
        if prv is not None and nxt is not None:
            s = _flat_norm(_flat_norm(prv - g[i]) + face)
            r = math.acos(max(-1.0, min(1.0, s.z)))
            if s.x < 0:
                r = -r
        else:
            r = math.acos(max(-1.0, min(1.0, face.z)))
            if face.x < 0:
                r = -r
            r += math.pi / 2
        out.append(r + pts[i]["tilt"] + extra)
    return out


def straight_rings(pts) -> list:
    """Indices of middle rings whose neighbours are in a straight line through
    them: the game's bisector is then zero and it falls back to 90 deg (axis
    along game Z), so the ring is edge-on unless the line runs along Z."""
    g = [to_game(p["co"]) for p in pts]
    bad = []
    for i in range(1, len(g) - 1):
        a, b = _flat_norm(g[i - 1] - g[i]), _flat_norm(g[i + 1] - g[i])
        if (a + b).length < 1e-3 and abs(b.z) < 0.999:
            bad.append(i)
    return bad


def _ring_matrix(co, yaw):
    """Circle empty: local Y on the ring's axis (game (cos, 0, -sin) ->
    Blender (cos, sin, 0))."""
    ax, ay = math.cos(yaw), math.sin(yaw)
    rot = mathutils.Matrix.Rotation(math.atan2(-ax, ay), 4, "Z")
    return mathutils.Matrix.Translation(co) @ rot


def _extra_yaw(o):
    return math.radians(float(o.get("og_ring_rot", 0.0)))


def _travel(prev, last):
    """Signed angle (radians) of the flat way prev -> last (game x, z) from +Z (x < 0 negative): the last ring's
    rot-y - 90 deg when it has no tilt / extra yaw."""
    return math.atan2(last[0] - prev[0], last[1] - prev[1])


# The purple / blue animations play from the last ring's root (ja-play-spooled-anim on its race-ring-sg skeleton;
# the camera is its joint 4, the cell a clone of it), so the last ring's entity quat turns cell path + camera.
# Vanilla rolling's last rings have quat identity: the animations were authored for rolling's layout. Their travel
# direction there (game x, z in m, bsphere centres from decompiler_out/jak1/entities/rolling-actors.json):
#   purple: race-ring-24 (aid 14904, task 58)  prev aid 14903 (-287.0243, -1622.4366) -> (-372.0, -1542.0150)
#           atan2(-84.976, 80.422) = -46.6 deg
#   blue:   race-ring-53 (aid 15633, task 59)  prev aid 15632 (-362.6499, -1453.7332) -> (-393.1317, -1517.5151)
#           atan2(-30.482, -63.782) = -154.5 deg
# "Turn with the last ring" on: yaw = rotation + (this level's last-ring facing - rolling's), so a ring chain laid
# out like rolling's plays the animation like vanilla. (No rotoffset on either rolling last ring.)
_VANILLA_FACE = {
    "purple": _travel((-287.0243, -1622.4366), (-372.0, -1542.0150)),
    "blue": _travel((-362.6499, -1453.7332), (-393.1317, -1517.5151)),
}


def cell_yaw(o, pts=None):
    """The last ring's yaw (game, radians) for its cell animation. Custom: by default its facing (the animation's
    front, Blender -Y / game +Z, along Jak's way through it: rot-y - 90 deg), plus the extra rotation; Follow off:
    the extra rotation alone. Purple / blue (the vanilla animations): the extra rotation, plus with their own
    "Turn with the last ring" (og_ring_cell_follow_vanilla, default off) the last ring's facing minus rolling's
    (_VANILLA_FACE). None: the last ring keeps no rotation (None / Cell animation actor; purple / blue with follow
    off and 0 deg: identity as before)."""
    anim = str(o.get("og_ring_cell_anim", "purple"))
    if anim not in ("custom", "purple", "blue"):
        return None
    pts = points(o) if pts is None else pts
    a = math.radians(float(o.get("og_ring_cell_yaw", 0.0)))
    if anim == "custom":
        if bool(o.get("og_ring_cell_follow", True)) and pts:
            a += yaws(pts, _extra_yaw(o))[-1] - math.pi / 2
        return a
    # vanilla: follow needs a direction (2+ rings); off + 0 deg = no quat change (existing levels unchanged)
    if bool(o.get("og_ring_cell_follow_vanilla", False)) and len(pts) >= 2:
        a += yaws(pts, _extra_yaw(o))[-1] - math.pi / 2 - _VANILLA_FACE[anim]
    elif abs(a) < 1e-9:
        return None
    return a


def yaw_quat(a):
    """Game quaternion [x, y, z, w] turning by a about +Y (+X -> (cos a, 0, -sin a): the ring's rot-y sense)."""
    return [0.0, round(math.sin(a / 2), 6), 0.0, round(math.cos(a / 2), 6)]


def wanted(o) -> list:
    pts = points(o)
    return [_ring_matrix(p["co"], y) for p, y in zip(pts, yaws(pts, _extra_yaw(o)))]


def changed(depsgraph):
    """(object names, curve data names) this update touched."""
    from .custom_actors import updated_ids
    upd = updated_ids(depsgraph)            # (shared with the other handlers: built once per update)
    return {o.name for o in upd.get(bpy.types.Object, ())}, {c.name for c in upd.get(bpy.types.Curve, ())}


_CAND = {"n": -1, "rings": [], "place": []}


def candidates():
    """(race-ring actor names, place-on-path actor names): the only actors the
    depsgraph handlers look at, found by one scan when the number of objects
    or custom_actors._SGEN changes (an edit: Convert Entities, a rename, a
    property, load / undo; not a click or a move), or after
    invalidate_candidates()."""
    from .custom_actors import _SGEN
    n = (len(bpy.data.objects), _SGEN[0])
    if _CAND["n"] != n:
        rings, place = [], []
        for o in bpy.data.objects:
            if o.type != "EMPTY" or not o.name.startswith("ACTOR_") or o.get(_PREVIEW_PROP):
                continue
            if o.name.startswith("ACTOR_race-ring_"):
                rings.append(o.name)
            if getattr(o, "og_place_on_path", False):
                place.append(o.name)
        _CAND.update(n=n, rings=rings, place=place)
    return _CAND["rings"], _CAND["place"]


def invalidate_candidates():
    _CAND["n"] = -1


def touched(o, objs, curves) -> bool:
    """The actor itself, one of its path empties / curves, or a curve's points."""
    if o.name in objs:
        return True
    for s in getattr(o, "og_waypoint_sources", []):
        p = s.obj
        if p is not None and (p.name in objs or (p.type == "CURVE" and p.data.name in curves)):
            return True
    return False


def sync_now(ctx):
    """After an addon operator: redraw the race-ring / ghost previews (overlay.py,
    drawn, so nothing is created inside or outside the operator's undo step)."""
    from . import overlay
    rings, place = candidates()
    overlay.mark(set(rings) | set(place))


def on_depsgraph(scene, depsgraph, objs=None, curves=None):
    """Called from the preview depsgraph handler: only race-rings whose actor
    or path was edited are redrawn."""
    if objs is None:
        objs, curves = changed(depsgraph)
    if not objs and not curves:
        return
    obs = (bpy.data.objects.get(n) for n in candidates()[0])
    todo = [o.name for o in obs if o is not None and touched(o, objs, curves)]
    if todo:
        from . import overlay
        overlay.mark(todo)


def entities(o, base: dict) -> list:
    """The JSONC entries for a ring chain built from base (the actor's own
    entry). [] when the actor has no path."""
    import copy
    pts = points(o)
    if not pts:
        return []
    name = base["lump"]["name"]
    names = [f"{name}-{i}" for i in range(len(pts))]
    timeout = float(o.get("og_ring_timeout", 8.0))
    cy = cell_yaw(o, pts)
    out = []
    for i, p in enumerate(pts):
        e = copy.deepcopy(base)
        g = to_game(p["co"])
        t = [round(g.x, 4), round(g.y, 4), round(g.z, 4)]
        e["trans"] = t
        # (only the cell animations read the last ring's rotation: custom / purple / blue play turned like it)
        e["quat"] = yaw_quat(cy) if cy is not None and i == len(pts) - 1 else [0.0, 0.0, 0.0, 1.0]
        e["bsphere"] = t + [base["bsphere"][3]]
        L = e["lump"]
        for k in ("next-actor", "prev-actor", "alt-actor", "movie-pos", "alt-task", "rotoffset"):
            L.pop(k, None)
        L["name"] = names[i]
        L["timeout"] = ["float", round(timeout * p["weight"], 4)]
        rot = math.degrees(p["tilt"] + _extra_yaw(o))
        if abs(rot) > 1e-6:
            L["rotoffset"] = ["degrees", round(rot, 4)]
        if i > 0:
            L["prev-actor"] = ["string", names[i - 1]]
            L["alt-actor"] = ["string", names[0]]
        if i < len(pts) - 1:
            L["next-actor"] = ["string", names[i + 1]]
        if i == 0 and "alt-task" in base["lump"]:
            L["alt-task"] = base["lump"]["alt-task"]
        if i == len(pts) - 1 and "movie-pos" in base["lump"]:
            L["movie-pos"] = base["lump"]["movie-pos"]
        out.append(e)
    return out
