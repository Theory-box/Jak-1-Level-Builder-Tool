# ───────────────────────────────────────────────────────────────────────
# export/levels.py — OpenGOAL Level Tools
#
# Custom-level lifecycle: discover on disk, remove from the project, compute per-level code/art dependencies for DGO inclusion.
# ───────────────────────────────────────────────────────────────────────

from __future__ import annotations

from .fileio import atomic_write, write_text_keep, read_text as _read_text

import bpy, os, re, json, math, mathutils
from pathlib import Path
from .fileio import rewrite
from .. import db as _db
from ..data import ETYPE_CODE, ETYPE_AG, ETYPE_EXTRAS_AG, GAME_GD_FILES

# Cross-module imports (siblings in the export package)
from .paths import (
    obs_stem,
    _game_gp,
    log,
    _goal_src,
    _level_info,
    _load_boundary_data,
    _levels_dir,
    _nick,
)


# Cross-module imports (siblings in the export package)


def _in_game_gd(f):
    """True if `f` ships in GAME.CGO and the "Ignore game.gd files" toggle is on
    (default). Such files are always loaded, so they never need to go in the
    level's .gd or .jsonc. The install's game.gd counts too (the add-on's always loaded files, a mod's own); the
    add-on's shared code moved there (Add-on shared code in GAME.CGO) is never in a level, whatever the toggle."""
    from .shared_code import install_game_gd, moved
    if f in moved():
        return True
    if f not in GAME_GD_FILES and f not in install_game_gd():
        return False
    try:
        return bool(bpy.context.scene.og_props.og_ignore_game_gd)
    except Exception:
        return True


def _ag_in_game(g):
    """An actor's own art group left out of its level: only the vanilla GAME.CGO ones (their skeleton groups
    find them in the default level) and the add-on's moved shared files. An art group a mod's game.gd loads
    (mod-base keeps the flutflut / zoomer loaded) still goes in the level: initialize-skeleton looks the art
    group up in the actor's own level (process-drawable.gc) unless its skeleton group is texture-level 2, so
    without a copy there the flutflut calls loado(flut-saddle-ag) and crashes ('dummy-19 bad')."""
    from .shared_code import moved
    if g in moved():
        return True
    if "+0-ag" in g:                         # (linked animations, e.g. eichar-flut+0-ag: linked into their master
        return _in_game_gd(g)                # art group once, by GAME.CGO; a level copy would link them twice)
    if g not in GAME_GD_FILES:
        return False
    try:
        return bool(bpy.context.scene.og_props.og_ignore_game_gd)
    except Exception:
        return True


def needed_ags(actors):
    """Entity-own art groups (the visible mesh/skel for each actor).

    Used both by write_jsonc (drives merc extraction in goalc's build_level)
    and write_gd (drives DGO bundling). Animation-only art groups required
    by target/shared code (e.g. eichar-pole+0-ag for swingpole interactions)
    go through needed_extras_ags() instead — they must NOT appear in the
    JSONC art_groups field, because find_art_groups in build_level.cpp will
    try to extract merc data from them and they have none.
    """
    seen, r = set(), []
    for a in actors:
        # A variant may override the actor's art group (e.g. per-bridge variant).
        vag = a.get("art_group")
        ags = (list(vag) if isinstance(vag, list) else [vag]) if vag else ETYPE_AG.get(a.get("_db_etype") or a["etype"], [])
        for g in ags:
            if g and g not in seen and not _ag_in_game(g):
                seen.add(g); r.append(g)
    return r

def needed_extras_ags(actors):
    """Extra art groups Jak/target needs bundled when these entities are
    in the level. Goes only into the .gd (DGO contents), NOT the JSONC.

    Example: swingpole. Vanilla SWA/SNO/ROB DGOs bundle eichar-pole+0-ag.go
    because target-pole-cycle plays eichar-pole-cycle-ja (lives in that
    +0-ag, not in eichar-ag). Without it, the anim symbol doesn't link,
    evaluate-joint-control fires 'dummy-19 bad' / process-drawable-art-error,
    and Jak goes invisible / the game crashes.
    """
    seen, r = set(), []
    for a in actors:
        extras = list(ETYPE_EXTRAS_AG.get(a.get("_db_etype") or a["etype"], [])) + list(a.get("extra_art_groups", []))
        for g in extras:
            if g and g not in seen and not _in_game_gd(g):
                seen.add(g); r.append(g)
    return r

def needed_code(actors):
    """Return [(o_file, None, None)] — the .o files the placed actors need in
    the level DGO, in load order, without duplicates or game.gd files.

    Every file comes from the actor's DB "code" (db.code_files) plus its
    variant's "code" (e.g. snow bridge -> target-ice.o). Vanilla game.gp
    already compiles all of them, so none needs a goal-src line (a level's
    own code goes through Level > Settings > Always Include > goal_src).
    The (o, gc, dep) tuple shape is kept for write_gd / patch_game_gp.
    """
    seen, r = set(), []
    for a in actors:
        etype = a.get("_db_etype") or a["etype"]
        variant_code = _db.code_files({"code": a.get("code")}) + list(a.get("extra_code") or [])
        for o in list(ETYPE_CODE.get(etype, [])) + variant_code + ([a["_edited_o"]] if a.get("_edited_o") else []):
            if o and o not in seen and not _in_game_gd(o):
                seen.add(o)
                r.append((o, None, None))
    return r

def discover_custom_levels():
    """Scan the filesystem and game.gp to find all custom levels.

    Returns a list of dicts:
      name        - level name (folder name)
      has_glb     - .glb exists
      has_jsonc   - .jsonc exists
      has_obs     - obs.gc exists
      has_gp      - entry found in game.gp
      conflict    - True if multiple levels share the same DGO nick
      nick        - 3-char nickname
      dgo         - DGO filename
    """
    levels_dir = _levels_dir()
    goal_levels = _goal_src() / "levels"
    gp_path = _game_gp()

    # Read game.gp entries
    gp_names = set()
    if gp_path.exists():
        txt = _read_text(gp_path)
        for m in re.finditer(r'\(build-custom-level "([^"]+)"\)', txt):
            gp_names.add(m.group(1))

    # Scan custom_assets/jak1/levels/
    found = {}
    if levels_dir.exists():
        for d in sorted(levels_dir.iterdir()):
            if not d.is_dir():
                continue
            name = d.name
            # The exported .gd is named after the level's effective nick (Vis
            # Nickname override, else auto) and write_gd sweeps stale siblings,
            # so the .gd on disk is the source of truth when present.
            gds  = sorted(d.glob("*.gd"))
            nick = gds[0].stem if gds else _nick(name)
            dgo  = f"{nick.upper()}.DGO"
            found[name] = {
                "name":      name,
                "has_glb":   (d / f"{name}.glb").exists(),
                "has_jsonc": (d / f"{name}.jsonc").exists(),
                "has_gd":    bool(gds),
                "has_obs":   (goal_levels / name / f"{obs_stem(name)}.gc").exists(),
                "has_gp":    name in gp_names,
                "nick":      nick,
                "dgo":       dgo,
                "conflict":  False,
            }

    # Detect DGO nickname conflicts
    nick_to_names = {}
    for info in found.values():
        nick_to_names.setdefault(info["dgo"], []).append(info["name"])
    for names in nick_to_names.values():
        if len(names) > 1:
            for n in names:
                found[n]["conflict"] = True

    return list(found.values())

def remove_level(name):
    """Remove all files for a custom level and clean game.gp.

    Deletes:
      custom_assets/jak1/levels/<name>/   (entire folder)
      goal_src/jak1/levels/<name>/        (entire folder)

    Removes from game.gp:
      (build-custom-level "<name>")
      (custom-level-cgo ...)
      (goal-src "levels/<name>/...")

    Returns list of log messages.
    """
    import shutil
    msgs = []

    # Delete custom_assets folder
    assets_dir = _levels_dir() / name
    if assets_dir.exists():
        shutil.rmtree(assets_dir)
        msgs.append(f"Deleted {assets_dir}")
    else:
        msgs.append(f"(not found) {assets_dir}")

    # Delete goal_src levels folder
    goal_dir = _goal_src() / "levels" / name
    if goal_dir.exists():
        shutil.rmtree(goal_dir)
        msgs.append(f"Deleted {goal_dir}")
    else:
        msgs.append(f"(not found) {goal_dir}")

    msgs += _strip_level_registrations(name)
    return msgs


def _strip_level_registrations(name):
    """Strip a level's build registrations (level-info.gc, game.gp,
    load-boundary-data.gc) WITHOUT touching any files on disk.

    Shared by remove_level (which also deletes the folders) and by
    prune_orphaned_levels (which only un-registers levels whose files are
    already gone). Returns list of log messages.
    """
    msgs = []

    # Patch level-info.gc — strip the define block and cons! entry
    li_path = _level_info()
    if li_path.exists():
        txt = _read_text(li_path)
        from .writers import level_info_re
        new_txt = level_info_re(name).sub("", txt)
        if new_txt != txt:
            write_text_keep(li_path, new_txt)
            msgs.append(f"Cleaned level-info.gc entry for '{name}'")
        else:
            msgs.append(f"level-info.gc had no entry for '{name}'")
    else:
        msgs.append("level-info.gc not found")

    # Patch game.gp — strip all entries for this level
    gp_path = _game_gp()
    if gp_path.exists():
        def strip_level(txt):
            txt = re.sub(r'\(build-custom-level "' + re.escape(name) + r'"\)\n', '', txt)
            txt = re.sub(r'\(custom-level-cgo "[^"]*" "' + re.escape(name) + r'/[^"]+\"\)\n', '', txt)
            # (Always Include goal-src lines can name any path: they go by their "; og-include <level>" tag)
            txt = re.sub(r'(?m)^[^\n]*; og-include ' + re.escape(name) + r'\n', '', txt)
            return re.sub(r'\(goal-src "levels/' + re.escape(name) + r'/[^"]+\"[^)]*\)\n', '', txt)
        if rewrite(gp_path, strip_level):
            msgs.append(f"Cleaned game.gp entries for '{name}'")
        else:
            msgs.append(f"game.gp had no entries for '{name}'")
    else:
        msgs.append("game.gp not found")

    # Strip this level's custom load-boundary block (matches patch_load_boundaries markers)
    lb_path = _load_boundary_data()
    if lb_path.exists():
        from .writers import strip_lb_block, _LB_BEGIN
        txt = _read_text(lb_path)
        new_txt = strip_lb_block(txt, name)
        if _LB_BEGIN.format(n=name) in txt and new_txt != txt:
            write_text_keep(lb_path, new_txt)
            msgs.append(f"Cleaned load-boundary-data.gc block for '{name}'")
        else:
            msgs.append(f"load-boundary-data.gc had no boundaries for '{name}'")

    return msgs


def prune_orphaned_levels():
    """Self-heal the build: drop registrations for any custom level whose
    generated files no longer exist on disk.

    Scans game.gp for (custom-level-cgo ...) entries and, for each, checks that
    both the referenced .gd (custom_assets) and the level's -obs.gc (goal_src)
    still exist. If either is missing, the level's registrations are stripped
    from game.gp / level-info.gc / load-boundary-data.gc so (mi) won't choke on
    a file the user deleted by hand. Does NOT delete any files. Idempotent.

    Returns list of pruned level names.
    """
    gp_path = _game_gp()
    if not gp_path.exists():
        return []
    try:
        txt = gp_path.read_bytes().decode("utf-8", errors="ignore").replace("\r\n", "\n")
    except Exception:
        return []

    pruned = []
    for m in re.finditer(r'\(custom-level-cgo "[^"]*" "([^"/]+)/([^"]+)"\)', txt):
        name, gd_rel = m.group(1), m.group(2)
        if name in pruned:
            continue
        gd_path  = _levels_dir() / name / gd_rel
        obs_path = _goal_src() / "levels" / name / f"{obs_stem(name)}.gc"
        if (not gd_path.exists()) or (not obs_path.exists()):
            _strip_level_registrations(name)
            pruned.append(name)
            log(f"[prune] '{name}' files missing — removed stale build registration")
    return pruned
