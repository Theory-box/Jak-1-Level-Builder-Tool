# ───────────────────────────────────────────────────────────────────────
# export/actors.py — OpenGOAL Level Tools
#
# collect_actors — the main per-actor pipeline that walks the scene, reads each ACTOR_* object's og_* custom props, and emits the actor entries into actor_list.jsonc.
# Contains the per-actor branches for actors whose export needs bespoke logic (crate, launcher, water-vol, etc.).
# ───────────────────────────────────────────────────────────────────────

from __future__ import annotations

from ..coords import to_game_vec4
from ..collections import clean_level_name
import bpy, os, re, json, math, mathutils
from pathlib import Path
from ..data import (
    ENTITY_DEFS, VERTEX_EXPORT_TYPES, _actor_link_slots, _actor_get_link, _build_actor_link_lumps,
    _parse_lump_row, _LUMP_HARDCODED_KEYS,
)
from .. import db as _schema_db
from .schema_emit import emit_schema_lumps
from ..collections import _get_level_prop, _level_objects
from ..collections import _level_objects, _get_level_prop

# Cross-module imports (siblings in the export package)
from .paths import (
    log,
)
from .predicates import (
    _canonical_actor_objects,
    _classify_target,
)
from .volumes import (
    _vol_aabb,
    _vol_planes,
    _vol_links,
    _vol_link_targets,
)


# Cross-module imports (siblings in the export package)


# ═══════════════════════════════════════════════════════════════════════════
# Waypoint collection
# ───────────────────────────────────────────────────────────────────────────
# An actor's path comes from its og_waypoint_sources collection — an ordered
# list of object pointers. Each entry is either:
#   - An EMPTY (single waypoint at the empty's world position)
#   - A CURVE (one waypoint per spline control point, in spline order;
#     bezier handles are ignored, only the main control points are used)
# ═══════════════════════════════════════════════════════════════════════════


def _make_path_knots(n):
    """Clamped uniform cubic B-spline knot vector for `n` control points.

    Layout (verified by porting OpenGOAL's curve-evaluate! /
    calculate-basis-functions-vector! and checking in-bounds access,
    partition-of-unity, and endpoint interpolation):
        four leading 0.0, the interior sequence 1..n-4, then four copies
        of (n-3). Total = n + 4 values, i.e. num-knots = num-cverts + 4
        for a degree-3 (cubic) curve.

    The engine interpolates the first and last control point exactly;
    interior points are approached but not touched (the curve cuts corners).
    NOTE: this is N+4, NOT the N+8 figure in older research notes — N+8
    drives the control-vertex index out of bounds in curve-evaluate!.
    Requires n >= 4 (a cubic needs degree+1 control points).
    """
    lead = [0.0, 0.0, 0.0, 0.0]
    interior = [float(i) for i in range(1, n - 3)]  # empty when n == 4
    trail = [float(n - 3)] * 4
    return lead + interior + trail


def _curve_points_world(curve_obj):
    """Yield each spline control point of a curve object in world space.
    Handles bezier, poly, and NURBS splines. Bezier handles are ignored."""
    M = curve_obj.matrix_world
    for spline in curve_obj.data.splines:
        if spline.bezier_points:
            for bp in spline.bezier_points:
                yield M @ bp.co
        else:
            # Poly / NURBS: points are 4D (xyzw); use xyz only.
            for pt in spline.points:
                local = mathutils.Vector(pt.co[:3])
                yield M @ local


def movie_pos_vector(e):
    """[x, y, z, angle_deg] for a movie-pos empty: game-space position in
    meters and the empty's Z rotation as the facing angle."""
    import math
    t = e.matrix_world.translation
    yaw = math.degrees(e.matrix_world.to_euler("XYZ").z)
    return [round(t.x, 4), round(t.z, 4), round(-t.y, 4), round(yaw, 3)]


def _computed_lumps(o, etype):
    """Lumps computed from Blender object/scene/link state that the pure schema
    emitter can't produce. Declared in the DB, so any actor can opt in by adding
    the field — no per-actor code.

    Supported:
      - object_ref field + vector lump -> "target-vector": xyz = the linked
        object's game-space location (Blender x,z,-y, x4096), w = the paired time
        field in seconds (default 0.5s). Used by launcher's alt-vector.
      - lump_bit fields with key "flags" -> a uint32 bitfield OR-accumulated from
        bool props and link presence (lump_bit.set_if_link). Emitted only when
        nonzero. Used by the eco-door family. perm-status value_if_true handled.
    (Volume lumps for need_vol actors are handled in collect_actors from linked
    VOL_ meshes — the shared volume system — not here.)
    """
    out = {}
    fields = _schema_db.inherited_fields(etype)
    flags = 0
    have_flags = False
    for f in fields:
        lp = f.get("lump")
        lb = f.get("lump_bit")
        # target-vector from a linked object
        if f.get("type") == "object_ref" and isinstance(lp, dict) and lp.get("type") == "vector":
            dest_name = o.get(f["key"], "")
            dest_obj  = bpy.data.objects.get(dest_name) if dest_name else None
            fb = lp.get("fallback")   # "forward": no object -> fallback_m metres ahead of the actor
            if dest_obj or fb == "forward":
                if dest_obj:
                    dl = dest_obj.matrix_world.translation   # world position (it may be parented)
                else:                                        # game +Z = Blender -Y, rotated
                    from mathutils import Vector as _V
                    dl = o.matrix_world @ _V((0.0, -float(lp.get("fallback_m", 100.0)) / max(o.scale.y, 1e-6), 0.0))
                dx = round(dl.x * 4096, 2)
                dy = round(dl.z * 4096, 2)
                dz = round(-dl.y * 4096, 2)
                if lp.get("w") == "yaw" and dest_obj:   # W = the object's facing (Z rotation), game angle units
                    import math as _m
                    fw = round(dest_obj.matrix_world.to_euler("XYZ").z * 65536.0 / (2 * _m.pi), 3)
                else:
                    tkey = lp.get("pairs_with")
                    t    = float(o.get(tkey, -1.0)) if tkey else -1.0
                    fw   = t if t >= 0 else 0.5   # fly time in seconds (engine reads W as seconds)
                out[lp["key"]] = ["vector", [dx, dy, dz, fw]]
        # an object's entity name (e.g. a built-in camera's) from a linked object
        elif f.get("type") == "object_ref" and isinstance(lp, dict) and lp.get("type") == "string":
            dest_name = str(o.get(f["key"], "") or "").strip()
            if dest_name and bpy.data.objects.get(dest_name):
                from ..collections import actor_lump_name
                out[lp["key"]] = ["string", actor_lump_name(dest_name)]
        # flags bitfield: prop bits + link-derived bits
        elif isinstance(lb, dict) and lb.get("key") == "flags":
            have_flags = True
            bit = int(lb.get("bit_value", 0))
            link = lb.get("set_if_link")
            if link:
                if _actor_get_link(o, link, 0):
                    flags |= bit
            elif bool(o.get(f.get("key"), f.get("default", False))):   # (never set: its database default)
                flags |= bit
        # perm-status: value_if_true bool -> fixed uint (starts-open door)
        elif (isinstance(lp, dict) and lp.get("key") == "perm-status"
              and f.get("value_if_true") is not None):
            if bool(o.get(f.get("key"), f.get("default", False))):
                out["perm-status"] = [lp.get("type", "uint32"), int(f["value_if_true"])]
    if have_flags and flags:
        out["flags"] = ["uint32", flags]
    return out


def checkpoint_has_trigger(o, vol_by_cp=None):
    """A checkpoint gets a trigger actor when its Trigger option is on or a
    volume is linked to it."""
    if getattr(o, "og_cp_trigger", False):
        return True
    if vol_by_cp is not None:
        return o.name in vol_by_cp
    for v in bpy.data.objects:
        if v.type == "MESH" and v.name.startswith("VOL_"):
            if any(e.target_name == o.name for e in _vol_links(v)):
                return True
    return False


def _game_copies(scene, level_objs, out):
    """Developer Tools > Game particles: Copy: part-spawners on a game file whose group the level copies play the
    copy (art-name <level>-<group>) and need no -part.o (export/particles_export.py: GameCopies)."""
    from .particles_export import game_copies
    gc = game_copies(scene, level_objs)
    if gc is None or not gc.groups:
        return
    for a in out:
        if a.get("_db_etype") != "part-spawner":
            continue
        an = (a.get("lump") or {}).get("art-name")
        g = an[-1] if isinstance(an, list) and an else an
        if not isinstance(g, str) or g not in gc.names:
            continue
        from .. import custom_actors as _CA
        pf = _CA.part_file(g)              # (the game file it is listed under: its .o files)
        want = _schema_db.code_files(_schema_db.actor_variant(
            "part-spawner", lambda k, d=None, pf=pf: pf if k == "og_part_file" else d))
        if not pf or _schema_db.code_files({"code": a.get("code")}) != want:
            continue                       # (Custom: the user's own file, kept as it is)
        a["lump"]["art-name"] = ["string", gc.names[g]]
        a["code"] = None
        log(f"  [particles] {a['lump'].get('name', '?')}  art-name {gc.names[g]} (the level's copy of {g})")


def _blend_names(scene, level_objs, out):
    """Part-spawners on This .blend's particles naming a group in no part file: art-name the level's name of it
    (<level nick>-<group>: each level writes its own copy, particles_export.level_group_name)."""
    from .particles_export import level_none_map
    m = level_none_map(scene)
    if not m:
        return
    for a in out:
        if a.get("_db_etype") != "part-spawner":
            continue
        an = (a.get("lump") or {}).get("art-name")
        g = an[-1] if isinstance(an, list) and an else an
        if not isinstance(g, str) or g not in m:
            continue
        a["lump"]["art-name"] = ["string", m[g]]
        log(f"  [particles] {a['lump'].get('name', '?')}  art-name {m[g]} (the level's {g}: no part file)")


def collect_actors(scene, depsgraph=None):
    """Build actor list from ACTOR_ empties."""
    out = []
    _extra_actors = []   # entities generated for an actor (citadel BC camera position)
    level_objs = _level_objects(scene)
    # Shared volume system: VOL_ meshes link to target actors; any need_vol actor
    # gets its convex `vol` (via _vol_planes) from the VOL_ linked to it — same
    # mechanism cameras/checkpoints use.
    vol_by_target = {}
    for _v in level_objs:
        if _v.type == "MESH" and _v.name.startswith("VOL_"):
            for _tn in _vol_link_targets(_v):
                vol_by_target.setdefault(_tn, _v)
    from .navmesh import nav_actor_lumps
    _nav_lumps = nav_actor_lumps(scene, str(_get_level_prop(scene, "og_level_name", "") or ""))
    from .scene import scale_mode
    _scale_mode = scale_mode(scene)
    for o in _canonical_actor_objects(scene, objects=level_objs):
        p = o.name.split("_", 2)
        etype, uid = p[1], p[2]

        # Abstract actors export as a concrete subclass (DB `export_as`), e.g.
        # eco-door → jng-iris-door (a real skeleton + art group).
        _rec0 = _schema_db.find_actor(etype)
        if _rec0 and _rec0.get("export_as"):
            etype = _rec0["export_as"]
        l = o.matrix_world.translation   # (world: a parented one too)
        gx, gy, gz = round(l.x, 4), round(l.z, 4), round(-l.y, 4)

        # ── Facing quaternion ────────────────────────────────────────────────
        # Remap Blender rotation into game space: game_rot = R @ bl_rot @ R^T
        # where R maps Blender(x,y,z) → game(x,z,-y).
        # No conjugate — the similarity transform R @ bl_rot @ R^T already
        # produces the correct game-space orientation. The previous negate-xyz
        # was erroneously borrowed from the camera system and inverted facing for
        # all non-0/180 angles (same fix already applied to the spawn path).
        from ..coords import R as _R
        _m3 = o.matrix_world.to_3x3()
        _gq = (_R @ _m3 @ _R.transposed()).to_quaternion()
        aqx = round(_gq.x, 6)
        aqy = round(_gq.y, 6)
        aqz = round(_gq.z, 6)
        aqw = round(_gq.w, 6)

        from ..collections import actor_lump_name
        lump = {"name": actor_lump_name(o.name)}

        einfo = ENTITY_DEFS.get(etype, {})

        # Collect waypoints. Reads from the actor's og_waypoint_sources
        # collection (Phase 4 of waypoint-link-source) — each source is an
        # empty (single point) or a curve (one point per spline control
        # point).
        # Path mode (AUTO / LINEAR / SMOOTH / BEZIER ... — export/path_modes.py)
        # decides the control points and, for curve-control actors, path-k.
        # Actors flagged path_linear_only in the DB (path-control readers that
        # ignore path-k) always get the straight-line reading.
        from . import path_modes as _pm
        _arec_p = _schema_db.find_actor(etype) or {}
        _ppts, path_knots, _pmode, _pwarn = _pm.build(
            _pm.gather_sources(o), getattr(o, "og_path_mode", "AUTO"),
            linear_only=_schema_db.path_linear_only(etype))
        path_pts = [to_game_vec4(p) for p in _ppts]
        if _pwarn and path_pts:
            log(f"  [path] {o.name}: {_pwarn}")
        if path_knots and getattr(o, "og_path_knots_manual", False):
            path_knots, _kn = _pm.manual_knots(path_knots, [k.value for k in o.og_path_knots])
            log(f"  [path-k] {o.name}: manual knots" + (f" — {_kn}" if _kn else ""))

        # ── Nav-mesh: custom-nav name (custom-nav system) + the mesh's spheres ─
        for _nk, _nv in _nav_lumps.get(o.name, {}).items():
            lump[_nk] = _nv

        # ── Path lump (DB "path" panel) ───────────────────────────────────────
        # Any actor with the path panel exports its waypoints/curves as 'path'
        # (patrolling nav-enemies, process-drawable enemies, sync platforms,
        # plat-button ...). "required" actors error at runtime without one.
        # "export": false on the panel turns the lump off.
        _rings = _schema_db.panel_option(etype, "path", "rings", False) is True
        if _schema_db.panel_exports(etype, "path") and not _rings:
            if path_pts:
                lump["path"] = ["vector4m"] + path_pts
                log(f"  [path] {o.name}  {len(path_pts)} points")
            elif _actor_get_link(o, "path-actor", 0):
                log(f"  [path] {o.name}  uses the path of {_actor_get_link(o, 'path-actor', 0).target_name}")
            elif einfo.get("needs_path"):
                log(f"  [WARNING] {o.name} needs a path but has no waypoints — will crash/error at runtime!")

        # swamp-bat's second route ('pathb') is an extra path (og_extra_paths).
        if einfo.get("needs_pathb") and not _actor_get_link(o, "path-actor", 0) and not any(
                p.name.strip() == "pathb" and len(p.sources) for p in getattr(o, "og_extra_paths", [])):
            log(f"  [WARNING] {o.name} needs a 'pathb' path (Path panel > Add Path) — will error at runtime!")

        # ── Sync ──────────────────────────────────────────────────────────────
        # The 'sync' lump comes from the sync panel's fields (schema block
        # below): [period, phase, ease out, ease in]. Both eases have a 0.001
        # minimum: an ease out of 0 makes sync-info-eased divide by zero
        # (y-end 0, sync-info.gc setup-params!); the game clamps ease in itself.
        # Leaving them out makes the game use the actor's default eases (0.15).
        if einfo.get("needs_sync") and not path_pts and _schema_db.has_panel(etype, "path"):
            log(f"  [sync-platform] {o.name}  no waypoints — will spawn idle (add ≥2 waypoints to make it move)")


        # ── Smooth-curve knots (path-k) ──────────────────────────────────────
        # When Path Mode = SMOOTH and a 'path' lump was emitted, also emit the
        # matching 'path-k' knot vector. curve-control actors (plat, plat-eco,
        # plat-button, and curve-control enemies) then load as a cubic B-spline
        # and glide along the path. Without path-k they silently downgrade to a
        # linear path-control (path-h.gc: "downgrade us to a path-control, we
        # got cverts but no knots"). Emitting it for a plain path-control actor
        # is harmless — only curve-control reads path-k.
        # A cubic needs >= 4 control points; fewer falls back to linear.
        if path_knots and "path" in lump:
            lump["path-k"] = ["float"] + path_knots
            log(f"  [path-k] {o.name}  {_pm.MODE_LABELS.get(_pmode, _pmode)}  "
                f"{len(path_pts)} cverts  {len(path_knots)} knots")

        # Bsphere radius controls vis-culling distance.  nav-enemy run-logic?
        # only processes AI/collision events when draw-status was-drawn is set,
        # which requires the bsphere to pass the renderer's cull test.
        # Custom levels lack a proper BSP vis system.
        bsph_r = 10.0  # Rockpool uses 10m for all entities; 120m caused merc renderer crashes

        # need_vol actors: bsphere must enclose the linked volume so the process
        # isn't culled before it can run point-in-vol checks each frame. Size it
        # from the linked VOL_ mesh's AABB (same as the checkpoint/WATER path).
        if _schema_db.needs_vol(etype):
            _volm = vol_by_target.get(o.name)
            if _volm:
                _xn, _xx, _yn, _yx, _zn, _zx, _cx, _cy, _cz, _rad = _vol_aabb(_volm)
                bsph_r = round((((_xx-_xn)/2)**2 + ((_yx-_yn)/2)**2 + ((_zx-_zn)/2)**2) ** 0.5 + 5.0, 2)

        # ── Movie Position panel: 'movie-pos' (one vector per position, in order) ─
        if _schema_db.panel_exports(etype, "movie-pos"):
            _mp_list = [s.obj for s in getattr(o, "og_movie_pos", []) if s.obj and s.obj.name in bpy.data.objects]
            if _mp_list:
                lump["movie-pos"] = ["movie-pos"] + [movie_pos_vector(e) for e in _mp_list]
                log(f"  [movie-pos] {o.name}  {len(_mp_list)} position(s)")
            else:
                height = _schema_db.panel_option(etype, "movie-pos", "default_height", None)
                if height is not None:
                    pos = movie_pos_vector(o)
                    pos[1] += float(height) * o.matrix_world.to_scale().z
                    lump["movie-pos"] = ["movie-pos", pos]

        # ── Platform grid panel (citb-drop-plat): 'count + 'plat-type ──────────
        if _schema_db.panel_exports(etype, "plat-grid"):
            from .. import plat_grid as _pg
            lump.update(_pg.lumps(o))

        # ── Oracle / pontoon: alt-task ────────────────────────────────────────
        if etype == "pontoon":  # oracle is schema-driven; pontoon not yet migrated
            task = _schema_db.task_expression(_schema_db.prop_getter(o), "og_alt_task")
            if task is not None:
                # (a direct number: a plain uint32, the enum lump type takes names only)
                lump["alt-task"] = ["uint32", task] if isinstance(task, int) else ["enum-uint32", task]
                log(f"  [{etype}] {o.name}  alt-task={task}")

        # ── Entity links (alt-actor, water-actor, state-actor, etc.) ─────────
        # Build string-array lumps from og_actor_links CollectionProperty.
        # These are merged before custom lump rows so rows can override them.
        link_lumps = _build_actor_link_lumps(o, etype)
        # Keys that must outrank the schema: computed entity links and (below)
        # user custom lump rows. The schema overrides only the hardcoded values.
        _protected_keys = set(link_lumps.keys())
        for lkey, lval in link_lumps.items():
            lump[lkey] = lval
            names = lval[1:]  # strip "string" prefix
            log(f"  [entity-link] {o.name}  '{lkey}' → {names}")

        # Warn about required slots that are unset
        for (lkey, sidx, label, _accepted, required) in _actor_link_slots(etype):
            if required and not _actor_get_link(o, lkey, sidx):
                log(f"  [WARNING] {o.name} required link '{lkey}[{sidx}]' ({label}) is not set — may crash at runtime!")

        # ── Custom lump rows (assisted panel) ────────────────────────────────
        # Merge OGLumpRow entries into the lump dict. Rows take priority over
        # hardcoded values above — any conflict logs a warning but the row wins.
        for row in getattr(o, "og_lump_rows", []):
            value, err = _parse_lump_row(row.key, row.ltype, row.value)
            if err:
                log(f"  [WARNING] {o.name} lump row '{row.key}': {err} — skipped")
                continue
            key = row.key.strip()
            if key in _LUMP_HARDCODED_KEYS and key in lump:
                log(f"  [WARNING] {o.name} lump row '{key}' overrides addon default")
            lump[key] = value
            _protected_keys.add(key)
            log(f"  [lump-row] {o.name}  '{key}' = {value}")

        # ── Schema-driven lumps (every actor) ────────────────────────────────
        # The fields of all the actor's panels (its own + its parents') drive
        # its value lumps directly. Authoritative over the hardcoded
        # branches above, but yields to computed entity links and to explicit
        # user custom lump rows (both in _protected_keys).
        _arec = _schema_db.find_actor(etype)
        for _lk, _lv in emit_schema_lumps(
                _schema_db.prop_getter(o),
                _schema_db.inherited_fields(etype),
                etype=etype,
                choice_tables={"CratePickups": _schema_db.crate_pickups()}).items():
            if _lk not in _protected_keys:
                lump[_lk] = _lv
                log(f"  [schema] {o.name}  '{_lk}' = {_lv}")

        # Computed lumps needing object/scene/link context (skipped by emitter).
        for _lk, _lv in _computed_lumps(o, etype).items():
            if _lk not in _protected_keys:
                lump[_lk] = _lv
                log(f"  [computed] {o.name}  '{_lk}' = {_lv}")

        # Game Task panel: cells / scout flies (and crates holding one) carry
        # the task in their eco-info (panel option "eco-info").
        _gt_task = None
        if _schema_db.panel_exports(etype, "game-task"):
            _get = _schema_db.prop_getter(o)
            _gt_task = _schema_db.task_expression(_get, "og_game_task")
            _eco = _schema_db.panel_option(etype, "game-task", "eco-info")
            if _eco == "pickup":       # crate / pickup-spawner: by its contents
                _eco = {"fuel-cell": "cell-info", "buzzer": "buzzer-info"}.get(str(_get("og_crate_pickup", "")))
            if _eco and "eco-info" not in _protected_keys:
                _t = _gt_task if _gt_task is not None else "(game-task none)"
                if _eco == "cell-info":
                    lump["eco-info"] = ["cell-info", _t]
                elif _eco == "buzzer-info":
                    # fly 1-7 in the UI; the game counts them 0-6
                    _n = max(1, min(7, int(_get("og_buzzer_index", 1) or 1)))
                    if isinstance(_t, int):     # (buzzer-info takes a task name only: the same two ints)
                        lump["eco-info"] = ["int32", 8, _t + (_n - 1) * 65536]
                    else:
                        lump["eco-info"] = ["buzzer-info", _t, _n - 1]
                log(f"  [game-task] {o.name}  {_t}  eco-info={lump['eco-info']}")

        # need_vol: convex `vol` from the VOL_ mesh linked to this actor.
        if _schema_db.needs_vol(etype) and "vol" not in _protected_keys:
            _volm = vol_by_target.get(o.name)
            if _volm:
                _planes, _cr = _vol_planes(_volm)
                if _planes:
                    lump["vol"] = ["vector-vol"] + _planes
                    log(f"  [need_vol] {o.name} <- {_volm.name} ({len(_planes)} planes)")

        # Water custom actors (OpenGOAL Actors tab): water-height / attack-event from the template, a vol box over
        # the plane unless a VOL_ gave one, a bsphere holding it (export/water_gc.py)
        from .water_gc import water_lumps as _water_lumps
        _wl, _wr = _water_lumps(o, etype, has_vol="vol" in lump or "vol" in _protected_keys)
        for _lk, _lv in _wl.items():
            if _lk not in _protected_keys:
                lump[_lk] = _lv
        if _wl:
            bsph_r = max(bsph_r, _wr)
            _wvol = vol_by_target.get(o.name)
            log(f"  [water] {o.name}  water-height {_wl['water-height'][1:]}"
                + ("  vol: the plane" if "vol" in _wl else f"  vol: {_wvol.name}" if _wvol is not None and
                   "vol" in lump else "  vol: its custom lump" if "vol" in _protected_keys else ""))
            if "vol" in _wl and _wvol is not None:
                log(f"  [water] WARNING {o.name}: its linked {_wvol.name} gave no volume planes (not a closed convex "
                    f"mesh?): the plane's box is used instead")
            from .. import custom_water as _CW
            from ..custom_actors import _custom as _cust
            _wa = _cust(etype)
            if _wa is not None and _wa.water.liquid == "ELECTRIC":
                for _t in _CW.drive_warnings(scene, o, _wa.water, cached=True):
                    log(f"  [water] WARNING {o.name}: {_t}")
            if _wa is not None:
                for _t in _CW.floor_warnings(o, _wa.water, _wvol):
                    log(f"  [water] WARNING {o.name}: {_t}")
                if _CW.is_scaled(o):
                    log(f"  [water] WARNING {o.name}: {_CW.scaled_warning(_wvol)}")

        # Main path under another lump name (some actors start at 'patha'; a record whose "paths" list has no
        # 'path' starts at its first name: db.main_path_lump) and optional keyframe ("vector4m@<kf>"; blank =
        # default res time).
        _main_name = _schema_db.main_path_lump(o)
        if _main_name and _main_name != "path" and "path" in lump and _main_name not in _protected_keys:
            lump[_main_name] = lump.pop("path")
            if "path-k" in lump:
                lump[_main_name + "-k"] = lump.pop("path-k")
            log(f"  [path] {o.name} main path exported as '{_main_name}'")
        _main_kf = _pm.keyframe_suffix(getattr(o, "og_path_keyframe", ""))
        if _main_kf and _main_name in lump:
            lump[_main_name][0] += _main_kf
            if _main_name + "-k" in lump:
                lump[_main_name + "-k"][0] += _main_kf

        # ── Extra paths (og_extra_paths: pathb, patha..pathh, pathspawn ...) ──
        # Same sources + modes as the main path; each exports to <name> and,
        # for curve modes, <name>-k (path-h.gc reads knots as "<name>-k").
        # A .jsonc lump holds one entry per name, so two paths can't share a
        # name (even with different keyframes) — the first one wins.
        for _xp in getattr(o, "og_extra_paths", []):
            _xn = _xp.name.strip()
            if not _xn or _xn in _protected_keys:
                continue
            if _xn in lump:
                log(f"  [WARNING] {o.name}: path name '{_xn}' used twice — only the first is exported")
                continue
            _xkf = _pm.keyframe_suffix(getattr(_xp, "keyframe", ""))
            _xpts, _xk, _xmode, _xwarn = _pm.build(
                _pm.gather_from(_xp.sources), _xp.mode,
                linear_only=_schema_db.path_linear_only(etype))
            if _xwarn and _xpts:
                log(f"  [path] {o.name} '{_xn}': {_xwarn}")
            if _xk and getattr(_xp, "knots_manual", False):
                _xk, _kn = _pm.manual_knots(_xk, [k.value for k in _xp.knots])
                log(f"  [{_xn}-k] {o.name}: manual knots" + (f" — {_kn}" if _kn else ""))
            if _xpts:
                lump[_xn] = ["vector4m" + _xkf] + [to_game_vec4(p) for p in _xpts]
                lump.pop(_xn + "-k", None)
                if _xk:
                    lump[_xn + "-k"] = ["float" + _xkf] + _xk
                log(f"  [{_xn}] {o.name}  {_pm.MODE_LABELS.get(_xmode, _xmode)}  {len(_xpts)} points"
                    + (f"  {len(_xk)} knots" if _xk else ""))
            else:
                log(f"  [WARNING] {o.name} path '{_xn}' has no waypoints — not exported")

        # Variant art-group/code override (e.g. per-bridge art group). Falls back
        # to the actor's own art group/code when the variant doesn't specify one.
        _variant = _schema_db.actor_variant(etype, _schema_db.prop_getter(o))

        # A variant may also switch the exported etype (e.g. OgreStepVariants:
        # ogre-step -> ogre-step-a). The DB lookups (code, tpages, art groups)
        # keep using the DB actor's etype via _db_etype.
        if "options" in lump and "options" not in _protected_keys:
            lump["options"] = _schema_db.options_enum_lump(lump["options"])
        # Scale panel: the empty's Blender scale -> 'scale' / 'scale-override' lump.
        _sc = _schema_db.scale_lump(etype, o.matrix_world.to_scale(), _scale_mode)
        if _sc and _sc[0] not in _protected_keys:
            lump[_sc[0]] = _sc[1]
            log(f"  [{_sc[0]}] {o.name}  {_sc[1][1:4]}")
        # Battlecontroller camera variants (export/battlecontroller.py)
        _out_etype = _variant.get("etype") or etype
        # A variant may take its etype / extra code file from text fields
        # (custom particles: "etype_from" / "code_from" = field keys).
        _vget = _schema_db.prop_getter(o)
        if _variant.get("etype_from"):
            _out_etype = str(_vget(_variant["etype_from"], "") or "").strip() or _out_etype
        _var_code = _variant.get("code")
        if _variant.get("code_from"):
            _cf = str(_vget(_variant["code_from"], "") or "").strip()
            if _cf:
                _var_code = [_cf if _cf.endswith(".o") else _cf + ".o"]
        _out_ag = _variant.get("art_group")
        if _out_ag is None and "custom_model" in _variant:
            _out_ag = []                     # (a variant with its own custom model only: none of the actor's art groups)
        _custom_models = _schema_db.actor_custom_models(etype, _variant)
        _bc_campos = None
        _extra = {}
        if etype == "battlecontroller":
            from . import battlecontroller as _bc
            for _lk, _lv in _bc.lumps(o).items():
                if _lk not in _protected_keys:
                    lump[_lk] = _lv
            for _w in _bc.percent_problems(o):
                log(f"  [WARNING] {o.name}: {_w}")
            _cag, _canim = _bc.camera(o)
            _gen = _bc.type_base(o, level_objs)
            if _gen:
                _out_etype = _gen                           # write_jsonc adds the level prefix
                from .. import pov as _pov
                _out_ag = _pov.art_file(_cag, scene)
            elif _bc.is_custom(o):
                log(f"  [WARNING] {o.name}: custom camera needs a camera art group and animation")
            if _variant.get("needs_citadel_camera"):
                _cam = _bc.citadel_camera_object(o)
                if _cam is None:
                    log(f"  [WARNING] {o.name}: the citadel camera variant needs a camera position "
                        f"('{_bc.CITADEL_CAM_NAME}') — the game crashes without it")
                else:
                    _ct = _cam.matrix_world.translation
                    _cx, _cy, _cz = round(_ct.x, 4), round(_ct.z, 4), round(-_ct.y, 4)
                    _bc_campos = {"trans": [_cx, _cy, _cz], "etype": "process-hidden",
                                  "game_task": "(game-task none)", "quat": [0.0, 0.0, 0.0, 1.0], "vis_id": 0,
                                  "bsphere": [_cx, _cy, _cz, 10.0], "lump": {"name": _bc.CITADEL_CAM_NAME},
                                  "_db_etype": "process-hidden"}
            # the lurkers it spawns need their code / art / textures in the level
            _lc, _lag, _ltp = _bc.lurker_assets(o)
            _out_ag = ([_out_ag] if _out_ag else []) + [g for g in _lag if g != _out_ag] or None
            _extra = {"extra_code": _lc, "extra_tpages": _ltp}
        # GOAL Code > Code: an edited child type (obs: <level>-<stem>, written
        # by write_jsonc; shared: lt-<stem>); a patch keeps the etype
        from . import edited as _ed
        _edrec = _ed.resolve(o, etype)
        _edited_obs = _edited_o = None
        if _edrec is not None:
            if _ed.place(scene, _edrec) == "shared":
                _edited_o = f"lt-{_edrec['stem']}.o"
                if _edrec["child"]:
                    _out_etype = f"lt-{_edrec['stem']}"
            elif _edrec["child"]:
                _edited_obs = _edrec["stem"]
        # Camera animations it plays (pov_camera fields): their art group in the level
        from .. import pov as _pov
        _pov_files = [f for f in (_pov.art_file(g, scene) for g, _a in _pov.used(o)) if f]
        if _pov_files:
            from ..data import ETYPE_AG as _EAG
            _base = ((list(_out_ag) if isinstance(_out_ag, list) else [_out_ag]) if _out_ag is not None
                     else list(_EAG.get(etype, [])))
            _out_ag = _base + [f for f in _pov_files if f not in _base]
        # Custom Lumps > Export as: another etype, everything else unchanged
        _export_as = str(getattr(o, "og_export_as", "") or "").strip()
        if _export_as:
            _out_etype = _export_as
            log(f"  [export-as] {o.name}  etype {_export_as}")
        out.append({
            "trans":     [gx, gy, gz],
            "etype":     _out_etype,
            "game_task": _gt_task if _gt_task is not None else "(game-task none)",
            "quat":      [aqx, aqy, aqz, aqw],
            "vis_id":    0,
            "bsphere":   [gx, gy, gz, bsph_r],
            "lump":      lump,
            # Internal build bookkeeping below — stripped by write_jsonc.
            "_db_etype": etype,
            "_export_as": bool(_export_as) or _out_etype.startswith("lt-"),   # write_jsonc: no level prefix
            "_edited_obs": None if _export_as else _edited_obs,   # write_jsonc: <level>-<stem>
            "_edited_o": _edited_o,             # needed_code: a shared edited file's .o
            "art_group": _out_ag,   # None -> fall back to ETYPE_AG
            "custom_models": _custom_models,   # DB "custom_model": .jsonc custom_models + <name>-ag.go in the .gd
            "code":      _var_code,   # variant's extra .o files (db.code_files)
            "extra_art_groups": _variant.get("extra_art_groups") or [],
            "_textures": [list(x) for x in _variant.get("textures") or []],   # variant's .jsonc textures
            **_extra,
        })
        # its camera choice uses the shared lt-pov-play code (its edited code does: Vanilla code doesn't, and
        # the library isn't built for it then)
        if _edrec is not None and _pov.library_needed([o]):
            out[-1]["extra_code"] = list(out[-1].get("extra_code") or []) + ["lt-pov-play.o"]
        from .. import cell as _cell                 # (its cell animation choice: lt-cell-play, the same way)
        if _edrec is not None and _cell.library_needed([o]):
            out[-1]["extra_code"] = list(out[-1].get("extra_code") or []) + ["lt-cell-play.o"]
        from .. import distribute as _dist
        if _dist.enabled(o, etype):   # copies spread along the path (sync phase)
            _copies = _dist.entities(o, out[-1])
            # (after all the actors: an actor's id is its place in the list, and nav meshes / links are
            # given by those ids)
            _extra_actors.extend(_copies)
            if _copies:
                log(f"  [distribute] {o.name}  +{len(_copies)} platforms")
        if _rings:   # race-ring with a path: one ring per point instead
            from .. import race_rings as _rr
            _chain = _rr.entities(o, out[-1])
            if _chain:
                out[-1:] = _chain[:1]                # (the first ring in its place, the others after all actors)
                _extra_actors.extend(_chain[1:])
                log(f"  [race-ring] {o.name}  {len(_chain)} rings")
        if _bc_campos is not None and not any(x["lump"]["name"] == _bc_campos["lump"]["name"] for x in _extra_actors):
            _extra_actors.append(_bc_campos)   # after all actors (AIDs follow the canonical order); one per name

    out += _extra_actors
    _game_copies(scene, level_objs, out)
    _blend_names(scene, level_objs, out)

    # ── Checkpoint trigger actors ─────────────────────────────────────────────
    # CHECKPOINT_ empties with Trigger on (or a linked volume) export as two things:
    #   1. A continue-point record in level-info.gc (via collect_spawns) — the
    #      spawn data the engine uses on respawn.
    #   2. An lt-checkpoint actor in the JSONC (here, code in level_tools.py) — an invisible entity
    #      that calls set-continue! when Jak enters it.
    # Both are needed: the actor does the triggering, the continue-point holds
    # the spawn position. The actor's continue-name lump must match the
    # continue-point name exactly: "{level_name}-{uid}".
    #
    # Volume mode: if a CPVOL_ mesh is linked (og_cp_link = checkpoint name),
    # the actor uses AABB bounds instead of sphere radius. The GOAL code reads
    # a 'has-volume' lump (uint32 1) to choose AABB vs sphere.
    level_name_for_cp = clean_level_name(_get_level_prop(scene, "og_level_name", ""))

    # Build cp_name → first linked vol_obj from og_vol_links collections.
    # Checkpoint links are soft-enforced 1:1 at link time (block duplicates),
    # so first() is the same as only() in well-formed scenes.
    vol_by_cp = {}
    for o in level_objs:
        if o.type == "MESH" and o.name.startswith("VOL_"):
            for entry in _vol_links(o):
                if _classify_target(entry.target_name) == "checkpoint":
                    vol_by_cp.setdefault(entry.target_name, o)

    for o in sorted(level_objs, key=lambda o: o.name):
        if not (o.name.startswith("CHECKPOINT_") and o.type == "EMPTY"):
            continue
        if o.name.endswith("_CAM"):
            continue
        if not checkpoint_has_trigger(o, vol_by_cp):
            continue                      # plain continue point
        from ..collections import spawn_uid
        uid = spawn_uid(o)
        l   = o.matrix_world.translation   # (world: a parented one too)
        gx  = round(l.x,  4)
        gy  = round(l.z,  4)
        gz  = round(-l.y, 4)
        r   = float(o.get("og_checkpoint_radius", 3.0))
        cp_name = f"{level_name_for_cp}-{uid}"
        lump = {
            "name":          f"checkpoint-trigger-{uid}",
            "continue-name": cp_name,
        }

        vol_obj = vol_by_cp.get(o.name)
        if vol_obj:
            # Volume mode — convex half-space planes from the linked mesh.
            xmin, xmax, ymin, ymax, zmin, zmax, cx, cy, cz, rad = _vol_aabb(vol_obj)
            planes, cull_r = _vol_planes(vol_obj)
        if vol_obj and planes:
            lump["has-volume"]  = ["uint32", 1]
            lump["cull-radius"] = ["meters", cull_r]
            lump["vol"]         = ["vector-vol"] + planes
            out.append({
                "trans":     [cx, cy, cz],
                "etype":     "lt-checkpoint",
                "game_task": "(game-task none)",
                "quat":      [0, 0, 0, 1],
                "vis_id":    0,
                "bsphere":   [cx, cy, cz, rad],
                "lump":      lump,
            })
            log(f"  [checkpoint] {o.name} → '{cp_name}'  vol={vol_obj.name} ({len(planes)} planes)")
        else:
            # Sphere mode — use og_checkpoint_radius
            lump["radius"] = ["meters", r]
            out.append({
                "trans":     [gx, gy, gz],
                "etype":     "lt-checkpoint",
                "game_task": "(game-task none)",
                "quat":      [0, 0, 0, 1],
                "vis_id":    0,
                "bsphere":   [gx, gy, gz, max(r, 3.0)],
                "lump":      lump,
            })
            log(f"  [checkpoint] {o.name} → '{cp_name}'  sphere r={r}m")

    # ── Vertex-export meshes ─────────────────────────────────────────────────
    # Plain MESH objects tagged with og_vertex_export_etype emit one actor per
    # vertex at world-space position. Modifiers are evaluated via the dependency
    # graph so the final post-modifier mesh is used — the original is untouched.
    # This lets you use Subdivision Surface / Array / Curve modifiers to control
    # point density non-destructively.
    #
    # depsgraph must be fetched on the main thread and passed in — calling
    # bpy.context from a background thread is unsafe and causes intermittent
    # Blender crashes (~25% of compile runs). Falls back to bpy.context only
    # when called directly from a panel (i.e. on the main thread).
    if depsgraph is None:
        depsgraph = bpy.context.evaluated_depsgraph_get()
    ve_counter = 0
    for o in _level_objects(scene):
        if o.type != "MESH":
            continue
        etype = str(o.get("og_vertex_export_etype", "")).strip()
        if not etype or etype not in VERTEX_EXPORT_TYPES:
            continue
        # Evaluate with modifiers applied — safe, does not modify the original
        o_eval = o.evaluated_get(depsgraph)
        mesh_eval = o_eval.to_mesh()
        mat  = o.matrix_world
        verts = mesh_eval.vertices
        for v in verts:
            wco  = mat @ v.co
            gx_v = round(wco.x, 4)
            gy_v = round(wco.z, 4)
            gz_v = round(-wco.y, 4)
            uid  = f"ve{ve_counter}"
            ve_counter += 1
            from ..collections import actor_name_prefix
            lump_v = {"name": f"{actor_name_prefix()}{etype}-{uid}"}
            for _lk, _lv in emit_schema_lumps(
                    _schema_db.prop_getter(o),
                    _schema_db.inherited_fields(etype),
                    etype=etype,
                    choice_tables={"CratePickups": _schema_db.crate_pickups()}).items():
                lump_v[_lk] = _lv
            if "options" in lump_v:
                lump_v["options"] = _schema_db.options_enum_lump(lump_v["options"])
            out.append({
                "trans":     [gx_v, gy_v, gz_v],
                "etype":     etype,
                "game_task": "(game-task none)",
                "quat":      [0, 0, 0, 1],
                "vis_id":    0,
                "bsphere":   [gx_v, gy_v, gz_v, 3.0],
                "lump":      lump_v,
            })
        log(f"  [vertex-export] {o.name} → {len(verts)} × {etype} (modifiers applied)")
        o_eval.to_mesh_clear()  # free the temporary evaluated mesh

    return out
