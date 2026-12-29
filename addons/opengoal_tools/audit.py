# audit.py — Level Audit checks for the OpenGOAL Blender addon.
#
# HOW TO EXTEND THIS SYSTEM
# ──────────────────────────
# 1. New actor type (standard requirements):
#    Add an "audit" block to its ENTITY_DEFS entry in data.py:
#
#      "my-actor": {
#          ...,
#          "audit": {
#              "requires_navmesh":  False,
#              "requires_path":     False,
#              "requires_pathb":    False,
#              "required_links":    [],      # lump_key strings
#              "custom_checks":     [],      # callables: (scene, obj) -> (sev, msg) | None
#          }
#      }
#    run_audit() reads this automatically.
#
# 2. New structural dependency (new prefix, scene-level rule):
#    Add a function to _REGISTERED_CHECKS at the bottom of this file.

from . import db as _db
from .data import ENTITY_DEFS, _actor_link_slots, _actor_get_link
from .collections import _level_objects, actor_etype, is_actor

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _actor_objs(scene):
    return [o for o in _level_objects(scene) if is_actor(o)]

def _vol_objs(scene):
    return [o for o in _level_objects(scene)
            if o.type == "MESH" and o.name.startswith("VOL_")]

def _spawn_objs(scene):
    """The level's "start" checkpoint(s)."""
    from .collections import spawn_uid
    return [o for o in _level_objects(scene)
            if o.name.startswith("CHECKPOINT_") and o.type == "EMPTY"
            and not o.name.endswith("_CAM") and spawn_uid(o) == "start"]

def _checkpoint_objs(scene):
    return [o for o in _level_objects(scene)
            if o.name.startswith("CHECKPOINT_") and o.type == "EMPTY"]

def _camera_objs(scene):
    return [o for o in _level_objects(scene)
            if o.name.startswith("CAMERA_") and o.type == "CAMERA"]

def _issue(severity, message, obj_name=None):
    return {"severity": severity, "message": message, "obj_name": obj_name}


# ---------------------------------------------------------------------------
# Check 2 — Nav-enemy navmesh links
# ---------------------------------------------------------------------------

def check_navmesh_links(scene):
    issues = []
    objects = scene.objects
    for o in _actor_objs(scene):
        et = actor_etype(o)
        if not et or not _db.needs_navmesh(et):
            continue
        nm_name = o.get("og_navmesh_link", "")
        src = _actor_get_link(o, "nav-mesh-actor", 0)
        if not nm_name and src:
            # nav-mesh copied from another actor: that one needs a navmesh
            t = objects.get(src.target_name)
            if t is None or not (t.get("og_navmesh_link", "") or _actor_get_link(t, "nav-mesh-actor", 0)):
                issues.append(_issue("ERROR",
                    f"'{o.name}' ({et}) uses the nav-mesh of '{src.target_name}', "
                    "which has no navmesh link.", o.name))
        elif objects.get(nm_name) is None:
            issues.append(_issue("ERROR",
                f"Nav-enemy '{o.name}' ({et}) navmesh link '{nm_name}' "
                "does not exist in the scene.", o.name))
    return issues


# ---------------------------------------------------------------------------
# Check 3 — Missing required path waypoints
# ---------------------------------------------------------------------------

def check_missing_paths(scene):
    """Required paths (required.py, shared with the panels' warnings)."""
    from .required import missing
    issues = []
    for o in _actor_objs(scene):
        for m in missing(o, scene):
            if m["panel"] == "path":
                issues.append(_issue("ERROR",
                    f"'{o.name}' ({actor_etype(o)}) requires a {m['key']} path but has none.", o.name))
    return issues


# ---------------------------------------------------------------------------
# Check 4 — Actor link slots (required unset + broken targets)
# ---------------------------------------------------------------------------

def check_actor_links(scene):
    issues = []
    objects = scene.objects
    for o in _actor_objs(scene):
        et = actor_etype(o)
        if not et:
            continue
        from .required import missing
        for m in missing(o, scene):         # shared with the panels' warnings
            if m["panel"] == "links":
                issues.append(_issue("WARNING",
                    f"'{o.name}' ({et}): required link slot '{m['key']}' is unset.",
                    o.name))
        slots = list(_actor_link_slots(et))
        for lk in getattr(o, "og_actor_links", []):
            if not lk.target_name.strip():
                continue
            tgt = objects.get(lk.target_name)
            if tgt is None:
                issues.append(_issue("ERROR",
                    f"'{o.name}' ({et}): link '{lk.lump_key}' points to "
                    f"'{lk.target_name}' which does not exist.", o.name))
                continue
            # the slot this entry belongs to (allow-multiple slots cover later indices)
            cand = [s for s in slots if s[0] == lk.lump_key and s[1] <= lk.slot_index]
            if not cand:
                continue
            accepts = max(cand, key=lambda s: s[1])[3]
            t_et = actor_etype(tgt) or ""
            if t_et and not _db.link_accepts(accepts, t_et):
                issues.append(_issue("WARNING",
                    f"'{o.name}' ({et}): link '{lk.lump_key}' → '{lk.target_name}' ({t_et}) is not an "
                    f"expected type ({_db.accepts_text(accepts)}). It may not work in game.", o.name))
    return issues


# ---------------------------------------------------------------------------
# Check 5 — Volume links
# ---------------------------------------------------------------------------

def check_volumes(scene):
    issues = []
    objects = scene.objects
    for vol in _vol_objs(scene):
        links = getattr(vol, "og_vol_links", [])
        if len(links) == 0 and not len(getattr(vol, "og_vol_task_actions", ())):
            issues.append(_issue("WARNING",
                f"Trigger volume '{vol.name}' has no links. "
                "It will export as dead weight.", vol.name))
            continue
        for lk in links:
            target = lk.target_name.strip()
            if not target:
                issues.append(_issue("WARNING",
                    f"Volume '{vol.name}' has a link with an empty target name.", vol.name))
            elif objects.get(target) is None:
                issues.append(_issue("ERROR",
                    f"Volume '{vol.name}' links to '{target}' which does not exist.", vol.name))
    return issues


def check_volume_shapes(scene):
    """VOL_ meshes: the game tests a volume as the inside of all its face planes (convex, closed,
    faces pointing out); other shapes trigger in the wrong places."""
    issues = []
    for vol in _vol_objs(scene):
        if vol.type != "MESH" or not vol.data.polygons:
            continue
        me, mw = vol.data, vol.matrix_world
        vs = [mw @ v.co for v in me.vertices]
        edges = {}
        for p in me.polygons:
            for ek in p.edge_keys:
                edges[ek] = edges.get(ek, 0) + 1
        if any(n != 2 for n in edges.values()):
            issues.append(_issue("WARNING",
                f"'{vol.name}' is not closed (the game tests it as convex).", vol.name))
            continue
        planes, svol = [], 0.0
        for p in me.polygons:
            pts = [vs[i] for i in p.vertices]
            for k in range(1, len(pts) - 1):
                svol += pts[0].dot(pts[k].cross(pts[k + 1])) / 6.0
            n = (pts[1] - pts[0]).cross(pts[2] - pts[0]) if len(pts) >= 3 else None
            if n is not None and n.length > 1e-9:
                planes.append((n.normalized(), pts[0]))
        if svol < 0:
            issues.append(_issue("WARNING",
                f"'{vol.name}': faces point inward (Recalculate Outside).", vol.name))
        elif any((v - o).dot(n) > 0.001 for n, o in planes for v in vs):
            issues.append(_issue("WARNING",
                f"'{vol.name}' is concave: the game tests it as convex.", vol.name))
    return issues


# ---------------------------------------------------------------------------
# Check 6 — Spawn points
# ---------------------------------------------------------------------------

def check_spawn_points(scene):
    issues = []
    spawns = _spawn_objs(scene)
    if len(spawns) == 0:
        issues.append(_issue("ERROR",
            "No checkpoint named \"start\". The level has no player start position "
            "(Build & Play spawns at <level>-start)."))
    return issues


# ---------------------------------------------------------------------------
# Check 7 — Duplicate actor names
# ---------------------------------------------------------------------------

def check_duplicate_names(scene):
    """Actors whose exported name clashes (the engine finds actors by name), and
    Blender ".001" copies (exported as "<etype>-0.001")."""
    import re
    from .collections import actor_lump_name
    issues = []
    seen = {}
    for o in _actor_objs(scene):
        seen.setdefault(actor_lump_name(o.name, scene), []).append(o.name)
        if re.search(r"\.\d{3,}$", o.name):
            issues.append(_issue("WARNING",
                f"'{o.name}' has a Blender copy name: rename it (or duplicate with Shift+D / the addon's Duplicate).",
                o.name))
    for lump, objs in seen.items():
        if len(objs) > 1:
            issues.append(_issue("ERROR",
                f"{len(objs)} actors export as '{lump}' ({', '.join(objs)}). "
                "The engine resolves actors by name — duplicates cause wrong-entity lookups.",
                objs[0]))
    return issues


# ---------------------------------------------------------------------------
# Check 8 — Camera targets in volumes
# ---------------------------------------------------------------------------

def check_camera_targets(scene):
    issues = []
    objects = scene.objects
    for vol in _vol_objs(scene):
        for lk in getattr(vol, "og_vol_links", []):
            target = lk.target_name.strip()
            if not target:
                continue
            obj = objects.get(target)
            if obj is None:
                continue  # caught by check_volumes
            if target.startswith("CAMERA_") and obj.type != "CAMERA":
                issues.append(_issue("WARNING",
                    f"Volume '{vol.name}' links to '{target}' "
                    "which is named like a camera but is not a Camera object.", vol.name))
    return issues


# ---------------------------------------------------------------------------
# Check 9 — Door system checks (v1.7.0)
# ---------------------------------------------------------------------------

def _is_eco_door(et):
    """eco-door and its children (DB parent tree, not a list)."""
    return et == "eco-door" or any(r.get("etype") == "eco-door" for r in _db.parent_chain(et))

def check_doors(scene):
    issues  = []
    objects = scene.objects
    actors  = _actor_objs(scene)

    # Build set of basebutton names that ARE targeted by a door's state-actor
    used_buttons = set()
    for o in actors:
        et = actor_etype(o)
        if not _is_eco_door(et):
            continue
        link = _actor_get_link(o, "state-actor", 0)
        if link and link.target_name.strip():
            used_buttons.add(link.target_name.strip())

    for o in actors:
        et = actor_etype(o)
        if not et:
            continue

        # eco-door family: state-actor target should be a basebutton
        if _is_eco_door(et):
            link = _actor_get_link(o, "state-actor", 0)
            target_name = link.target_name.strip() if link else ""
            if target_name:
                try:
                    target_obj = objects.get(target_name)
                except Exception:
                    target_obj = None
                if target_obj:
                    target_et = actor_etype(target_obj)
                    if target_et and target_et != "basebutton":
                        issues.append(_issue("INFO",
                            f"'{o.name}' ({et}): state-actor target '{target_name}' "
                            f"is a '{target_et}', not a basebutton. "
                            "This can work but basebutton is the standard controller.",
                            o.name))

        # launcherdoor: needs a continue-name pointing to a real checkpoint
        if et == "launcherdoor":
            cp_name = str(o.get("og_continue_name", "")).strip()
            if not cp_name:
                issues.append(_issue("WARNING",
                    f"'{o.name}' (launcherdoor) has no continue-name set. "
                    "The door won't know which checkpoint to activate when opened.",
                    o.name))
            else:
                # checkpoints export as "<level>-<uid>" (CHECKPOINT_<uid>)
                lvl = str(scene.get("og_level_name", "") or getattr(scene.og_props, "level_name", "")).strip().lower()
                from .collections import spawn_uid
                cps = {spawn_uid(o) for o in objects if o.name.startswith("CHECKPOINT_")}
                ok = (cp_name in cps or any(cp_name == f"{lvl}-{u}" for u in cps)
                      or any(cp_name.endswith("-" + u) for u in cps) or objects.get(cp_name) is not None)
                if not ok:
                    issues.append(_issue("ERROR",
                        f"'{o.name}' (launcherdoor) continue-name '{cp_name}' "
                        "does not exist in the scene.", o.name))

        # basebutton: warn if nothing is listening to it
        if et == "basebutton":
            if o.name not in used_buttons and not _actor_get_link(o, "alt-actor", 0)                     and not _actor_get_link(o, "next-actor", 0) and not _actor_get_link(o, "prev-actor", 0):
                issues.append(_issue("WARNING",
                    f"'{o.name}' (basebutton) has no notify actor or chain and no door uses it "
                    "as state-actor. The button will animate but trigger nothing.",
                    o.name))

    return issues


# ---------------------------------------------------------------------------
# Check 10 — Data-driven custom_checks from ENTITY_DEFS audit blocks
# (future-proof: new features declare their checks in data.py, not here)
# ---------------------------------------------------------------------------

def check_entity_defs_audit_blocks(scene):
    issues = []
    for o in _actor_objs(scene):
        et = actor_etype(o)
        if not et:
            continue
        info  = ENTITY_DEFS.get(et, {})
        audit = info.get("audit", {})
        for check_fn in audit.get("custom_checks", []):
            try:
                result = check_fn(scene, o)
                if result:
                    sev, msg = result
                    issues.append(_issue(sev, msg, o.name))
            except Exception as exc:
                issues.append(_issue("WARNING",
                    f"Custom audit check for '{et}' raised: {exc}", o.name))
    return issues


def check_axis_not_vertical(scene):
    """DB "axis_not_vertical": "x"|"y"|"z" (game axis): the actor uses that
    local axis as a horizontal direction (swingpole: its pole), so it must
    not point straight up or down."""
    col = {"x": 0, "y": 2, "z": 1}   # game axis -> Blender local axis (game Y = Blender Z)
    issues = []
    for o in _actor_objs(scene):
        ax = (_db.find_actor(actor_etype(o)) or {}).get("axis_not_vertical")
        if ax in col:
            d = o.matrix_world.to_3x3().col[col[ax]].normalized()
            if abs(d.z) > 0.98:
                issues.append(_issue("WARNING",
                    f"{o.name}: its local {ax.upper()} axis (game) points straight up/down, "
                    f"so it won't work. Rotate it (swingpole: spawn turns it 90° on X).", o.name))
    return issues


def check_sync_period(scene):
    """A sync period under one frame (1/300 s) divides by zero in the game's
    sync code (citb-arm, citb-disc ... crash on load)."""
    issues = []
    for o in _actor_objs(scene):
        v = o.get("og_sync_period")
        if v is not None and _db.has_panel(actor_etype(o), "sync") and abs(float(v)) < 1.0 / 300.0:
            issues.append(_issue("ERROR", f"{o.name}: sync period {float(v):g} s crashes the game (divide by zero). "
                                          f"Use at least 0.01 s (negative turns the other way).", o.name))
    return issues


def check_texture_sources(scene):
    """DB "texture_sources" (actor or selected variant): textures that only
    draw when the level borrows one of those levels' textures (Level settings
    > Texture source), e.g. Flut Flut eyes, transparent water looks."""
    from .collections import _get_level_prop
    src = str(_get_level_prop(scene, "og_texture_source", "village1") or "village1").strip().lower()
    issues = []
    for o in _actor_objs(scene):
        et = actor_etype(o)
        var = _db.actor_variant(et, lambda k, d=None: o.get(k, d))
        need = var.get("texture_sources") or (_db.find_actor(et) or {}).get("texture_sources")
        if need and src not in need:
            what = var.get("texture_note") or (_db.find_actor(et) or {}).get("texture_note") or "some of its textures"
            issues.append(_issue("WARNING",
                f"{o.name}: {what} only show with the texture source {' / '.join(need)} "
                f"(Level settings; this level uses {src}). They stay blank otherwise.", o.name))
    return issues


def check_sound_banks(scene):
    """A sound (sound emitter, particle spawner) only plays if its bank is
    loaded: common, or one of the level's two sound banks (required.py,
    shared with the warnings next to Export & Compile). Warn only."""
    from .collections import _level_objects
    from .required import missing_bank, _sound_banks
    banks = _sound_banks(scene)
    loaded = banks[0]
    issues = []
    for o in _level_objects(scene):
        for m in missing_bank(o, scene, banks):
            issues.append(_issue("WARNING",
                f"{o.name}: sound '{m['sound']}' is in the {m['key']} sound bank, which this level doesn't load "
                f"(common + {' / '.join(sorted(loaded - {'common', 'none'})) or 'no level banks'}). Set it as one of the "
                f"level's sound banks or it won't play.", o.name))
    return issues


def check_particle_files(scene):
    """Each vanilla particle file used here is also loaded by its vanilla
    level; if both levels are in memory together, unloading one clears the
    shared particle definitions and can break the other's particles."""
    seen = {}
    # (Developer Tools > Game particles: Copy: the groups the level copies load no game file)
    from .export.particles_export import game_copies, spawner_game_group
    try:
        gc = game_copies(scene, list(_actor_objs(scene)))
    except Exception:
        gc = None
    copied = gc.names if gc is not None else {}
    for o in _actor_objs(scene):
        if actor_etype(o) != "part-spawner":
            continue
        var = _db.actor_variant("part-spawner", lambda k, d=None: o.get(k, d))
        if var and var.get("value") not in ("custom", "blend"):
            fg = spawner_game_group(o) if copied else None
            if fg and fg[1] in copied:
                continue
            seen.setdefault(var.get("value"), var.get("label", "").split(" (")[0])
    # this .blend's particles: a spawner without its group stops the build
    from .export.particles_export import level_uses
    probs = level_uses(scene, list(_actor_objs(scene)))[1]
    return [_issue("ERROR", f"{t}: the level doesn't build with it.", t.split(":")[0]) for t in probs] + \
        [_issue("INFO", f"Particle file {f} is also used by vanilla {lvl}: if both levels are loaded at the same "
                        f"time, unloading one can break the other's particles.", None)
         for f, lvl in sorted(seen.items())]


def check_shared_part_files(scene):
    """A "with its levels" part file of this .blend used by this level and a level that can be loaded with it
    (a boundary / continue point names it): unloading one unlinks the groups the other uses. A warning: the
    build goes on."""
    from .collections import _active_level_col, level_name
    from .export.particles_export import shared_file_warnings
    me = level_name(_active_level_col(scene))
    try:
        w = shared_file_warnings(scene)
    except Exception:
        return []
    return [_issue("WARNING", t, None) for _f, a, b, t in w if me in (a, b)]


def check_shared_code(scene):
    """A code file (.o) this level's DGO loads that a level which can be loaded with it loads too (not in
    GAME.CGO): when one unloads, the other's actors use freed code. A warning: the build goes on."""
    from .collections import _active_level_col, level_name
    from .export.shared_code import level_warnings
    try:
        return [_issue("WARNING", t, None) for _a, _b, _f, t in level_warnings(scene, level_name(_active_level_col(scene)))]
    except Exception:
        return []


def check_part_gd(scene):
    """A particle part file this level's .gd lists that another level of the project loads too (its own part file,
    or its .gd lists it): when both are loaded, the ids are defined twice and freed with the first to unload
    (export/part_gd.py). A warning: the build goes on. Runs the check again (the soft warning shows its result)."""
    from .collections import _active_level_col, level_name
    from .required import ignored
    from .export import part_gd
    col = _active_level_col(scene)
    if col is None:
        return []
    res = part_gd.check(scene)
    if ignored(scene, part_gd.WARNING_TYPE):
        return []
    try:
        from .required import mark_dirty
        mark_dirty()                    # (the soft count follows the new result)
    except Exception:
        pass
    return [_issue("WARNING", m["label"], None) for m in part_gd.level_items(scene, col)] if res.get(level_name(col)) else []


def check_part_commands(scene):
    """A particle command (:func / :birth-func) this level's code uses but only a file it doesn't load defines (or
    none): after a level loading that file unloads, the symbol points at freed code. A warning: the build goes on."""
    from .collections import _active_level_col
    from .export.part_commands import check
    col = _active_level_col(scene)
    if col is None:
        return []
    try:
        return [_issue("INFO" if r["soft"] else "WARNING", r["text"], None) for r in check(scene, col)]
    except Exception as e:
        print(f"[OpenGOAL] particle commands not checked: {e}")
        return []


def check_stray_geometry(scene):
    """Only the Geometry collection is exported to the level GLB."""
    from .collections import _active_level_col
    from .export.glb import stray_meshes
    objs = stray_meshes(_active_level_col(scene))
    if not objs:
        return []
    return [_issue("WARNING", f"{len(objs)} mesh(es) outside the Geometry collection aren't exported "
                              f"({', '.join(o.name for o in objs[:4])}{' ...' if len(objs) > 4 else ''}). "
                              f"Build & Play > Move to Geometry.", objs[0].name)]


# ---------------------------------------------------------------------------
# Check 11 — Scene summary (always INFO, always last)
# ---------------------------------------------------------------------------

def check_scene_summary(scene):
    issues  = []
    actors  = _actor_objs(scene)
    vols    = _vol_objs(scene)
    cameras = _camera_objs(scene)
    checkpts= _checkpoint_objs(scene)
    spawns  = _spawn_objs(scene)

    cats = {}
    for o in actors:
        et   = actor_etype(o)
        info = ENTITY_DEFS.get(et, {}) if et else {}
        cat  = info.get("cat", "Unknown")
        cats[cat] = cats.get(cat, 0) + 1
    cat_str = ", ".join(f"{v} {k}" for k, v in sorted(cats.items())) or "none"

    issues.append(_issue("INFO",
        f"Scene: {len(actors)} actor(s) ({cat_str}), "
        f"{len(vols)} volume(s), {len(cameras)} camera(s), "
        f"{len(checkpts)} checkpoint(s), {len(spawns)} spawn(s)."))

    return issues


# ---------------------------------------------------------------------------
# Registry — all active checks. Append here to add new ones.
# ---------------------------------------------------------------------------

def check_load_boundaries(scene):
    issues = []
    for o in scene.objects:
        if o.type != "MESH" or not o.name.startswith("LOADBND_"):
            continue
        if getattr(o, "og_lb_closed", False):
            continue                     # a closed boundary is flat: Top / Bottom aren't used (0 and 0 is fine)
        top = float(getattr(o, "og_lb_top",  400.0))
        bot = float(getattr(o, "og_lb_bot", -400.0))
        if top <= bot:
            issues.append(_issue("ERROR",
                f"'{o.name}': Top ({top:g} m) must be above Bottom ({bot:g} m). "
                "The boundary wall has zero or inverted height.", o.name))
    return issues


_BC_SPAWN_PATHS = ("patha", "pathb", "pathc", "pathd", "pathe", "pathf", "pathg", "pathh")


def check_battlecontrollers(scene):
    """Battlecontroller setup: a spawn path, chances, camera variant needs."""
    from .export import battlecontroller as _bc
    issues, citadel = [], []
    for o in _actor_objs(scene):
        if actor_etype(o) != "battlecontroller":
            continue
        spawn = [p.name.strip() for p in getattr(o, "og_extra_paths", [])
                 if p.name.strip() in _BC_SPAWN_PATHS and len(p.sources)]
        if not spawn:
            issues.append(_issue("ERROR", f"'{o.name}' needs at least one spawn path (patha .. pathh) — "
                                          "Path panel > Add Path.", o.name))
        for w in _bc.percent_problems(o):
            issues.append(_issue("WARNING", f"'{o.name}': {w}.", o.name))
        var = _bc.variant(o)
        if var.get("custom_camera") and not all(_bc.camera(o)):
            issues.append(_issue("ERROR", f"'{o.name}': the custom camera needs a camera art group and an animation.", o.name))
        if var.get("needs_citadel_camera"):
            citadel.append(o)
            if _bc.citadel_camera_object(o) is None:
                issues.append(_issue("ERROR", f"'{o.name}': the citadel camera needs a camera position "
                                              f"({_bc.CITADEL_CAM_NAME}) — the game crashes without it.", o.name))
    if len(citadel) > 1:
        issues.append(_issue("WARNING", f"{len(citadel)} citadel-camera battlecontrollers: they all use the one "
                                        f"'{_bc.CITADEL_CAM_NAME}' position (the first one exported)."))
    return issues


def check_soft_warnings(scene):
    """Soft warnings (required.py soft(), the yellow count): works, does less."""
    from .required import soft
    return [_issue("WARNING", f"'{o.name}' ({actor_etype(o)}): {m['label']}", o.name)
            for o in _actor_objs(scene) for m in soft(o, scene)]


def check_actor_id_range(scene):
    """The level's actor ids (Base Actor ID + 1 ...) in the game's own range: the game's saved state of those
    actors overrides the level's (actor_ids.py)."""
    from .collections import _active_level_col
    from .actor_ids import level_warning
    text = level_warning(scene, _active_level_col(scene))
    return [_issue("WARNING", text + " (Level > Settings > Others)", None)] if text else []


def check_vanilla_load_boundaries(scene):
    """Checkpoints / the level's bounding sphere within 50 m of the game's own load boundaries: Jak crossing one
    runs its commands (loads / displays a vanilla level) (vanilla_lb.py)."""
    from .vanilla_lb import level_warnings
    _key, items = level_warnings(scene)
    return [_issue("WARNING", m["label"], m["obj"]) for m in items]


def check_include_overrides(scene):
    """Always Include actors named like an actor of the level override it (export/includes.py merge_actors): an
    info line per override, warnings for duplicates / ignored keys / an etype change / an entry matching nothing
    that can't be added (no trans / etype)."""
    import re
    from .collections import _active_level_col, actor_lump_name
    from .export import includes as _inc
    incl = _inc.col_data(_active_level_col(scene))["actors"]
    if not incl:
        return []
    objs = _actor_objs(scene)
    fake = [{"etype": actor_etype(o), "lump": {"name": actor_lump_name(o.name, scene)}} for o in objs]
    first = {}
    for i, a in enumerate(fake):
        first.setdefault(a["lump"]["name"], i)

    def _copy_of(n):                          # ring chain / distribute copies: <name>-<n>
        m = re.fullmatch(r"(.+)-\d+", n)
        return first.get(m.group(1)) if m else None

    _out, ovr, warns = _inc.merge_actors(fake, incl, fuzzy=_copy_of)
    issues = []
    for w in warns:
        if "matches no exported actor" in w:
            w += " — unless the export makes an actor with that name (camera / trigger actors)"
        issues.append(_issue("WARNING", f"Always Include actors: {w}", None))
    for n, keys in ovr:
        i = first.get(n, _copy_of(n))
        issues.append(_issue("INFO", f"'{n}' overridden by Always Include: {', '.join(keys) or 'nothing'}",
                             objs[i].name if i is not None else None))
    return issues


_REGISTERED_CHECKS = [
    check_actor_id_range,
    check_include_overrides,
    check_vanilla_load_boundaries,
    check_navmesh_links,
    check_soft_warnings,
    check_missing_paths,
    check_battlecontrollers,
    check_actor_links,
    check_volumes,
    check_volume_shapes,
    check_spawn_points,
    check_duplicate_names,
    check_camera_targets,
    check_doors,
    check_load_boundaries,
    check_entity_defs_audit_blocks,
    check_axis_not_vertical,
    check_sync_period,
    check_texture_sources,
    check_sound_banks,
    check_particle_files,
    check_shared_part_files,
    check_shared_code,
    check_part_gd,
    check_part_commands,
    check_stray_geometry,
    check_scene_summary,   # always last
]

_SEVERITY_ORDER = {"ERROR": 0, "WARNING": 1, "INFO": 2}


def run_audit(scene):
    """Run all registered checks. Returns issues sorted ERROR → WARNING → INFO."""
    issues = []
    for check in _REGISTERED_CHECKS:
        try:
            issues.extend(check(scene))
        except Exception as exc:
            issues.append(_issue("WARNING",
                f"Audit check '{check.__name__}' raised an unexpected error: {exc}"))
    issues.sort(key=lambda i: _SEVERITY_ORDER.get(i["severity"], 99))
    return issues
