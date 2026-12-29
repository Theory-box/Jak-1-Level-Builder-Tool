# ───────────────────────────────────────────────────────────────────────
# export/writers.py — OpenGOAL Level Tools
#
# File writers and patchers: write the GOAL source / JSONC / DGO spec files, patch the engine's level-info.gc and game.gp, generate continue-points, export collision/visibility geometry as GLB.
# ───────────────────────────────────────────────────────────────────────

from __future__ import annotations

from .fileio import atomic_write, write_text_keep, read_text as _read_text

import bpy, os, re, json, math, mathutils
from .. import boundary_viz as _bviz
from .fileio import write_if_changed, same_on_disk, FileLock, decode as _decode, encode as _encode
from pathlib import Path
from ..data import MOOD_FUNC_OVERRIDES, GLOBAL_TPAGE_GOS
from ..collections import _get_level_prop, _level_objects, _active_level_col
from ..collections import _active_level_col, _level_objects, _get_level_prop

# Cross-module imports (siblings in the export package)
from .levels import (
    needed_ags,
    needed_custom_models,
)
from .paths import (
    _game_gp,
    _goal_src,
    _iso,
    _ldir,
    _level_info,
    _load_boundary_data,
    _nick,
    log,
)



def goal_balanced(text):
    """'' when the GOAL text's parentheses and strings close, else what's wrong (user-typed commands, flags,
    names go into the shared level-info.gc / load-boundary-data.gc: one typo breaks every level's build)."""
    depth, i, n = 0, 0, len(text)
    while i < n:
        c = text[i]
        if c == ";":
            while i < n and text[i] != "\n":
                i += 1
            continue
        if c == "#" and text[i + 1:i + 2] == "\\":
            i += 3                                   # a character literal (#\( ...)
            continue
        if c == '"':
            i += 1
            while i < n and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
            if i >= n:
                return "a string isn't closed (a \" missing)"
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth < 0:
                return "a ) closes nothing"
        i += 1
    return "" if depth == 0 else f"{depth} ( not closed"


def level_info_re(name):
    """A level's own level-info.gc entry: its (define <name> ...) up to its (cons! *level-load-list* '<name>),
    never running into another define (so 'foo' doesn't match 'foo-b' or eat the entries between them)."""
    n = re.escape(name)
    return re.compile(rf"\n\(define {n}\s(?:(?!\n\(define ).)*?\n\(cons! \*level-load-list\* '{n}\)[ \t]*(?:\n|\Z)",
                      re.DOTALL)                       # (\Z: the file's last entry without a newline after it)

def place_level_info(txt, name, block):
    """level-info.gc text with level `name`'s entry set to block: replaced where it is (a single level's export
    doesn't move it above the others; copies an older version piled up further down go), a new level's after
    the ;;;;; CUSTOM LEVELS marker."""
    m = level_info_re(name).search(txt)
    if m:
        return txt[:m.start()] + block + level_info_re(name).sub("", txt[m.end():])
    marker = ";;;;; CUSTOM LEVELS"
    return (txt.replace(marker, marker + block, 1) if marker in txt
            else txt + "\n;;;;; CUSTOM LEVELS\n" + block)


def _effective_nick(scene, name):
    """Resolve the active level's vis-nick: explicit override if set, else auto-derived from name.

    Mirrors collections._resolve_vis_nick but operates via _get_level_prop so it sees
    the override of the level currently being exported (which is always the active level
    in single-level export flows). Falls back to the safe auto-derived value when
    scene is None or the override is unset/empty.
    """
    if scene is not None:
        try:
            ov = str(_get_level_prop(scene, "og_vis_nick_override", "") or "").strip().lower()
            if ov:
                return ov
        except Exception:
            pass
    return _nick(name)


# Cross-module imports (siblings in the export package)


def _level_type_prefix(name):
    """Sanitize a level name into a valid GOAL symbol prefix.

    Used to scope per-level trigger type names so they never collide across
    levels. Mirrors nothing else — must be identical on the write_gc (deftype)
    and write_jsonc (etype) sides, which is why both call this one helper.
    """
    s = "".join(c if (c.isalnum() or c == "-") else "-" for c in str(name).lower())
    while "--" in s:
        s = s.replace("--", "-")
    s = s.strip("-") or "lvl"
    if s[0].isdigit():
        s = "l-" + s
    return s


# Addon-defined trigger types that are embedded per-level. Their names are
# scoped to the level (e.g. camera-trigger -> my-level-camera-trigger)
# so two levels built with different addon versions / volume layouts can never
# collide on a shared global type name in the same goalc image. camera-marker
# is intentionally left unscoped (stable, never layout-changed).
_TRIGGER_ETYPES = ("camera-trigger", "aggro-trigger", "vol-trigger")


def write_gc(name, has_triggers=False, has_aggro_triggers=False, has_custom_triggers=False, scene=None):
    """Write obs.gc: always emits camera-marker type; if has_triggers also
    emits camera-trigger type (checkpoint triggers are the shared lt-checkpoint,
    level_tools.py); if has_aggro_triggers emits aggro-trigger type;
    if has_custom_triggers emits vol-trigger type (sends 'trigger/'untrigger to custom actors).
    If scene is provided, any ACTOR_ empties with an og_goal_code_ref text block
    assigned (and enabled) have their code appended after the addon's types.
    All types birth automatically via entity-actor.birth! — no nREPL needed.
    """
    from ..export_filter import allowed as _allowed
    if not _allowed("obs", scene):
        return None
    d = _goal_src() / "levels" / name
    d.mkdir(parents=True, exist_ok=True)
    from .paths import obs_stem
    stem = obs_stem(name, _active_level_col(scene) if scene is not None else None)
    p = d / f"{stem}.gc"

    lines = [
        ";;-*-Lisp-*-",
        "(in-package goal)",
        f";; {stem}.gc -- auto-generated by OpenGOAL Level Tools",
        "",
        ";; camera-marker: inert entity that holds camera position/rotation.",
        "(deftype camera-marker (process-drawable)",
        "  ()",
        "  (:states camera-marker-idle))",
        "",
        "(defstate camera-marker-idle (camera-marker)",
        "  :code (behavior () (loop (suspend))))",
        "",
        "(defmethod init-from-entity! ((this camera-marker) (arg0 entity-actor))",
        "  (set! (-> this root) (new (quote process) (quote trsqv)))",
        "  (process-drawable-from-entity! this arg0)",
        "  (go camera-marker-idle)",
        "  (none))",
        "",
    ]

    if has_triggers or has_aggro_triggers or has_custom_triggers:
        lines += [
            ";; point-in-planes? -- convex half-space test shared by all trigger volumes.",
            ";; Planes come from the 'vol res-lump (vector-vol): outward unit normals,",
            ";; distance pre-scaled to internal units by the build. A point is inside iff",
            ";; dot(N,P) - w <= 0 for EVERY plane. Zero planes -> not inside.",
            "(defun point-in-planes? ((planes (inline-array vector)) (num-planes int) (pt vector))",
            "  (if (zero? num-planes)",
            "    #f",
            "    (let ((inside #t))",
            "      (dotimes (i num-planes)",
            "        (let ((pl (-> planes i)))",
            "          (if (< 0.0 (- (+ (* (-> pt x) (-> pl x))",
            "                           (* (-> pt y) (-> pl y))",
            "                           (* (-> pt z) (-> pl z)))",
            "                        (-> pl w)))",
            "            (set! inside #f))))",
            "      inside)))",
            "",
        ]

    if has_triggers:
        lines += [
            ";; camera-trigger: convex volume entity that switches the active camera.",
            ";; Volume is a (quote vol) res-lump (vector-vol planes) -- any convex shape.",
            "(deftype camera-trigger (process-drawable)",
            "  ((cam-name    string)",
            "   (cull-radius float)",
            "   (num-planes  int32)",
            "   (planes      (inline-array vector))",
            "   (inside      symbol))",
            "  :heap-base #x70",
            "  (:states camera-trigger-active))",
            "",
            "(defstate camera-trigger-active (camera-trigger)",
            "  :code",
            "  (behavior ()",
            "    (loop",
            "      (when (and *target* (zero? (mod (-> *display* base-frame-counter) 4)))",
            "        (let* ((pos  (-> *target* control trans))",
            "               (dx   (- (-> pos x) (-> self root trans x)))",
            "               (dy   (- (-> pos y) (-> self root trans y)))",
            "               (dz   (- (-> pos z) (-> self root trans z)))",
            "               (cr   (-> self cull-radius))",
            "               (in-vol (and",
            "                 (< (+ (* dx dx) (* dy dy) (* dz dz)) (* cr cr))",
            "                 (point-in-planes? (-> self planes) (-> self num-planes) pos))))",
            "          (cond",
            "            ((and in-vol (not (-> self inside)))",
            "             (set! (-> self inside) #t)",
            "             (format 0 \"[cam-trigger] enter -> ~A~%\" (-> self cam-name))",
            "             (send-event *camera* (quote change-to-entity-by-name) (-> self cam-name)))",
            "            ((and (not in-vol) (-> self inside))",
            "             (set! (-> self inside) #f)",
            "             (format 0 \"[cam-trigger] exit ~A~%\" (-> self cam-name))",
            "             (send-event *camera* (quote clear-entity))))))",
            "      (suspend))))",
            "",
            "(defmethod init-from-entity! ((this camera-trigger) (arg0 entity-actor))",
            "  (set! (-> this root) (new (quote process) (quote trsqv)))",
            "  (process-drawable-from-entity! this arg0)",
            "  (set! (-> this cam-name) (res-lump-struct arg0 (quote cam-name) string))",
            "  (set! (-> this cull-radius) (res-lump-float arg0 (quote cull-radius) :default 122880.0))",
            "  (let ((tag (new (quote static) (quote res-tag))))",
            "    (let ((data (res-lump-data arg0 (quote vol) (inline-array vector) :tag-ptr (& tag))))",
            "      (cond",
            "        (data",
            "         (set! (-> this planes) (the-as (inline-array vector) data))",
            "         (set! (-> this num-planes) (the-as int (-> tag elt-count))))",
            "        (else",
            "         (set! (-> this planes) (the-as (inline-array vector) #f))",
            "         (set! (-> this num-planes) 0)))))",
            "  (set! (-> this inside) #f)",
            "  (format 0 \"[cam-trigger] armed: ~A planes ~D~%\" (-> this cam-name) (-> this num-planes))",
            "  (go camera-trigger-active)",
            "  (none))",
            "",
        ]
        log(f"  [write_gc] camera-trigger type embedded")


    if has_aggro_triggers:
        lines += [
            ";; aggro-trigger: convex volume that sends a wakeup event to a target enemy.",
            ";; Re-fires every time the player re-enters (inside flag clears on exit).",
            ";; Only nav-enemies respond to these events (engine: nav-enemy.gc line 142).",
            "(deftype aggro-trigger (process-drawable)",
            "  ((target-name string)",
            "   (cull-radius float)",
            "   (event-id    int32)",
            "   (num-planes  int32)",
            "   (planes      (inline-array vector))",
            "   (inside      symbol))",
            "  :heap-base #x70",
            "  (:states aggro-trigger-active))",
            "",
            "(defstate aggro-trigger-active (aggro-trigger)",
            "  :code",
            "  (behavior ()",
            "    (loop",
            "      (when (and *target* (zero? (mod (-> *display* base-frame-counter) 4)))",
            "        (let* ((pos  (-> *target* control trans))",
            "               (dx   (- (-> pos x) (-> self root trans x)))",
            "               (dy   (- (-> pos y) (-> self root trans y)))",
            "               (dz   (- (-> pos z) (-> self root trans z)))",
            "               (cr   (-> self cull-radius))",
            "               (in-vol (and",
            "                 (< (+ (* dx dx) (* dy dy) (* dz dz)) (* cr cr))",
            "                 (point-in-planes? (-> self planes) (-> self num-planes) pos))))",
            "          (cond",
            "            ((and in-vol (not (-> self inside)))",
            "             (set! (-> self inside) #t)",
            "             (format 0 \"[aggro-trigger] enter -> ~A~%\" (-> self target-name))",
            "             (let ((proc (process-by-ename (-> self target-name))))",
            "               (when proc",
            "                 (cond",
            "                   ((zero? (-> self event-id))",
            "                    (send-event proc (quote cue-chase)))",
            "                   ((= (-> self event-id) 1)",
            "                    (send-event proc (quote cue-patrol)))",
            "                   ((= (-> self event-id) 2)",
            "                    (send-event proc (quote go-wait-for-cue)))))))",
            "            ((and (not in-vol) (-> self inside))",
            "             (set! (-> self inside) #f)",
            "             (format 0 \"[aggro-trigger] exit ~A~%\" (-> self target-name))))))",
            "      (suspend))))",
            "",
            "(defmethod init-from-entity! ((this aggro-trigger) (arg0 entity-actor))",
            "  (set! (-> this root) (new (quote process) (quote trsqv)))",
            "  (process-drawable-from-entity! this arg0)",
            "  (set! (-> this target-name) (res-lump-struct arg0 (quote target-name) string))",
            "  (set! (-> this event-id)    (the int (res-lump-value arg0 (quote event-id) uint128)))",
            "  (set! (-> this cull-radius) (res-lump-float arg0 (quote cull-radius) :default 122880.0))",
            "  (let ((tag (new (quote static) (quote res-tag))))",
            "    (let ((data (res-lump-data arg0 (quote vol) (inline-array vector) :tag-ptr (& tag))))",
            "      (cond",
            "        (data",
            "         (set! (-> this planes) (the-as (inline-array vector) data))",
            "         (set! (-> this num-planes) (the-as int (-> tag elt-count))))",
            "        (else",
            "         (set! (-> this planes) (the-as (inline-array vector) #f))",
            "         (set! (-> this num-planes) 0)))))",
            "  (set! (-> this inside)      #f)",
            "  (format 0 \"[aggro-trigger] armed: ~A planes ~D~%\" (-> this target-name) (-> this num-planes))",
            "  (go aggro-trigger-active)",
            "  (none))",
            "",
        ]
        log(f"  [write_gc] aggro-trigger type embedded")

    if has_custom_triggers:
        lines += [
            ";; vol-trigger: convex volume that sends (quote trigger)/(quote untrigger) to a custom actor.",
            ";; On enter -> (quote trigger); on exit -> (quote untrigger). Target looked up each poll.",
            "(deftype vol-trigger (process-drawable)",
            "  ((target-name string)",
            "   (cull-radius float)",
            "   (num-planes  int32)",
            "   (planes      (inline-array vector))",
            "   (inside      symbol))",
            "  :heap-base #x70",
            "  (:states vol-trigger-active))",
            "",
            "(defstate vol-trigger-active (vol-trigger)",
            "  :code",
            "  (behavior ()",
            "    (loop",
            "      (when (and *target* (zero? (mod (-> *display* base-frame-counter) 4)))",
            "        (let* ((pos  (-> *target* control trans))",
            "               (dx   (- (-> pos x) (-> self root trans x)))",
            "               (dy   (- (-> pos y) (-> self root trans y)))",
            "               (dz   (- (-> pos z) (-> self root trans z)))",
            "               (cr   (-> self cull-radius))",
            "               (in-vol (and",
            "                 (< (+ (* dx dx) (* dy dy) (* dz dz)) (* cr cr))",
            "                 (point-in-planes? (-> self planes) (-> self num-planes) pos))))",
            "          (cond",
            "            ((and in-vol (not (-> self inside)))",
            "             (set! (-> self inside) #t)",
            "             (format 0 \"[vol-trigger] enter -> ~A~%\" (-> self target-name))",
            "             (let ((proc (process-by-ename (-> self target-name))))",
            "               (when proc (send-event proc (quote trigger)))))",
            "            ((and (not in-vol) (-> self inside))",
            "             (set! (-> self inside) #f)",
            "             (format 0 \"[vol-trigger] exit ~A~%\" (-> self target-name))",
            "             (let ((proc (process-by-ename (-> self target-name))))",
            "               (when proc (send-event proc (quote untrigger))))))))",
            "      (suspend))))",
            "",
            "(defmethod init-from-entity! ((this vol-trigger) (arg0 entity-actor))",
            "  (set! (-> this root) (new (quote process) (quote trsqv)))",
            "  (process-drawable-from-entity! this arg0)",
            "  (set! (-> this target-name) (res-lump-struct arg0 (quote target-name) string))",
            "  (set! (-> this cull-radius) (res-lump-float arg0 (quote cull-radius) :default 122880.0))",
            "  (let ((tag (new (quote static) (quote res-tag))))",
            "    (let ((data (res-lump-data arg0 (quote vol) (inline-array vector) :tag-ptr (& tag))))",
            "      (cond",
            "        (data",
            "         (set! (-> this planes) (the-as (inline-array vector) data))",
            "         (set! (-> this num-planes) (the-as int (-> tag elt-count))))",
            "        (else",
            "         (set! (-> this planes) (the-as (inline-array vector) #f))",
            "         (set! (-> this num-planes) 0)))))",
            "  (set! (-> this inside)      #f)",
            "  (format 0 \"[vol-trigger] armed -> ~A planes ~D~%\" (-> this target-name) (-> this num-planes))",
            "  (go vol-trigger-active)",
            "  (none))",
            "",
        ]
        log(f"  [write_gc] vol-trigger type embedded")

    # ── Custom GOAL code injection ────────────────────────────────────────
    # Scan all ACTOR_ empties in the scene for text blocks assigned via
    # og_goal_code_ref.  Deduplicate by text block name so shared blocks are
    # only emitted once.  Each block is appended verbatim after the addon's
    # own generated types.
    if scene is not None:
        seen_blocks   = set()
        custom_blocks = []
        for obj in _level_objects(scene):
            if not (obj.type == "EMPTY"
                    and obj.name.startswith("ACTOR_")
                    and "_wp_" not in obj.name
                    and "_wpb_" not in obj.name):
                continue
            ref = getattr(obj, "og_goal_code_ref", None)
            if ref is None:
                continue
            txt = ref.text_block
            if txt is None or not ref.enabled:
                continue
            if txt.name in seen_blocks:
                continue
            seen_blocks.add(txt.name)
            custom_blocks.append((txt.name, txt.as_string()))

        if custom_blocks:
            lines += [
                "",
                f";; --- custom GOAL code ({len(custom_blocks)} block(s)) ---",
            ]
            for block_name, block_code in custom_blocks:
                lines += [
                    "",
                    f";; block: {block_name}",
                    "",
                ]
                lines += block_code.splitlines()
            log(f"  [write_gc] injected {len(custom_blocks)} custom GOAL code block(s): "
                f"{', '.join(n for n, _ in custom_blocks)}")

    # Battlecontrollers with an intro camera: their child types (already level-scoped).
    _pfx = _level_type_prefix(name)
    if scene is not None:
        from . import battlecontroller as _bc
        _bcl = _bc.gc_lines(_pfx, _level_objects(scene))
        if _bcl:
            lines += ["", ";; --- battlecontrollers with an intro camera ---"] + _bcl
            log(f"  [write_gc] {sum(1 for l in _bcl if l.startswith('(deftype'))} battlecontroller type(s)")
        # (camera animations' skeleton groups: pov.write_global, in GAME.CGO: defined by each level they
        # pointed at freed memory once one of two levels using them unloaded)
        from . import edited as _ed
        _sl = _ed.gc_lines(scene, _pfx, _level_objects(scene))
        if _sl:
            lines += ["", ";; --- edited actors (export/edited.py) ---"] + _sl
            log(f"  [write_gc] {sum(1 for l in _sl if l.startswith('(deftype'))} edited actor type(s)")
        # the custom actors' code (OpenGOAL Actors tab: Basic actor)
        from .actors_export import level_code as _ca_code
        _cl = _ca_code(scene, _level_objects(scene))
        if _cl:
            lines += ["", ";; --- custom actors (OpenGOAL Actors tab) ---"] + _cl
        # the level's ocean map when it is loaded with its levels (Oceans panel)
        from .oceans_export import level_lines as _ocean_lines
        _ol = _ocean_lines(scene, _active_level_col(scene))
        if _ol:
            lines += ["", ";; --- ocean map (Oceans panel) ---"] + _ol

    new_text = "\n".join(lines)
    # Level-scope the addon's trigger type names (and the shared plane-test
    # helper) so this level's types can never clash with another level's copy
    # in the same compile. Replacing the bare base name also catches its states
    # (e.g. "checkpoint-trigger-active" -> "<pfx>-checkpoint-trigger-active") and
    # init/go references, since those contain the base name as a prefix.
    for _base in (*_TRIGGER_ETYPES, "point-in-planes?"):
        new_text = new_text.replace(_base, f"{_pfx}-{_base}")
    old_text = _read_text(p) if p.exists() else ""
    from .paths import OBS_MARK
    if old_text and OBS_MARK not in old_text[:1024]:
        log(f"  [write_gc] WARNING: {p.name} wasn't written by the addon; overwritten "
            f"(Level > Settings > Others: Object File Name keeps it)")
    if old_text == new_text and same_on_disk(p, new_text, ours=True):     # (line ends too: Build Settings)
        log(f"Skipped {p} (unchanged)")
    else:
        # A running GOALC refuses a deftype that differs from the one it
        # already compiled ("Inconsistent type definition"), so the build
        # restarts GOALC when this level's types changed (see build.py).
        global TYPES_CHANGED
        if old_text and _deftypes(old_text) != _deftypes(new_text):
            TYPES_CHANGED = True
            log("  [write_gc] level type definitions changed — GOALC will be restarted before (mi)")
        write_text_keep(p, new_text, ours=True)
        log(f"Wrote {p}")


TYPES_CHANGED = False


def _deftypes(text: str) -> list[str]:
    """Every (deftype ...) form in a GOAL file, as written (paren-matched)."""
    out, i = [], text.find("(deftype")
    while i >= 0:
        d = 0
        for j in range(i, len(text)):
            if text[j] == "(":
                d += 1
            elif text[j] == ")":
                d -= 1
                if d == 0:
                    out.append(" ".join(text[i:j + 1].split()))
                    break
        i = text.find("(deftype", i + 1)
    return out

# Keys collect_actors puts on actor dicts for the build (needed_ags/needed_code)
# that are not part of the level format — never written to the .jsonc.
_INTERNAL_ACTOR_KEYS = ("_db_etype", "_export_as", "_edited_obs", "_edited_o", "art_group", "custom_models", "code", "extra_art_groups", "extra_code", "extra_tpages", "_textures")


def _dumps_with_raw_lumps(data):
    """json.dumps, but "plain-text" custom lumps (data.RawLump) are written
    exactly as typed: each is swapped for a placeholder string, then the
    placeholder (with its quotes) is replaced by the raw text."""
    from ..data import RawLump
    raws = []
    for a in data.get("actors", []):
        lump = a.get("lump") if isinstance(a, dict) else None
        if not isinstance(lump, dict) or not any(isinstance(v, RawLump) for v in lump.values()):
            continue
        lump = a["lump"] = dict(lump)        # don't touch the caller's actor dicts
        for k, v in list(lump.items()):
            if isinstance(v, RawLump):
                raws.append(str(v))
                lump[k] = f"__OG_RAW_LUMP_{len(raws) - 1}__"
    text = json.dumps(data, indent=2)
    for i, raw in enumerate(raws):
        text = text.replace(f'"__OG_RAW_LUMP_{i}__"', raw, 1)
    if raws:
        try:
            json.loads(text)
        except ValueError as e:
            log(f"  [WARNING] plain-text custom lump(s) make the .jsonc invalid: {e}")
    return text


def texture_sources(scene):
    """(texture remap level, sky level) of the active level; "none" = not used."""
    remap = str(_get_level_prop(scene, "og_texture_source", "village1") or "none").strip().lower()
    sky = str(_get_level_prop(scene, "og_sky_source", "village1") or "none").strip().lower()
    if sky == "custom":
        col = _active_level_col(scene)
        sky = (col.og_level.sky_custom.strip().lower() if col is not None else "") or "none"
    return remap or "none", sky or "none"


def texture_pages(scene):
    """(the .jsonc "tpages", every texture page the level logs in).

    The builder fills the level's 5 texture-page slots [tfrag, pris, shrub,
    alpha, water] itself only when the texture remap and the sky are the same
    level ("tpages": []). Otherwise they're written here: the remap level's
    slots (or the sky level's when there's no remap) with the sky level's
    page in the alpha slot."""
    from .. import db as _sdb
    remap, sky = texture_sources(scene)
    if remap == "none" and sky == "none":
        return [], []
    if remap == sky:
        return [], [t for t in (_sdb.texture_slots(remap) or []) if t]
    slots = list(_sdb.texture_slots(remap if remap != "none" else sky) or [0, 0, 0, 0, 0])
    if sky != "none":
        sky_slots = _sdb.texture_slots(sky) or []
        if len(sky_slots) > 3 and len(slots) > 3:
            slots[3] = sky_slots[3]
    return slots, [t for t in slots if t]


def _collision_json(scene):
    """automatic_wall_detection / _angle (-1 = off) and double_sided_collide."""
    from .. import level_settings as _ls
    st = _ls.settings(_active_level_col(scene)) if scene is not None else None
    ang = float(st.wall_angle) if st is not None else 45.0
    return {"automatic_wall_detection": ang >= 0.0, "automatic_wall_angle": ang if ang >= 0.0 else 45.0,
            "double_sided_collide": bool(st.double_sided) if st is not None else False}


def write_jsonc(name, actors, ambients, camera_actors=None, base_id=10000, scene=None):
    from ..export_filter import allowed as _allowed
    if not _allowed("jsonc", scene):
        return None
    d = _ldir(name); d.mkdir(parents=True, exist_ok=True)
    all_actors = list(actors) + (camera_actors or [])
    # Match the per-level type scoping done in write_gc: a trigger actor's etype
    # must point at the level-scoped type name so the engine births the right type.
    _pfx = _level_type_prefix(name)
    from .battlecontroller import GEN_PREFIX as _BC_GEN
    for _a in all_actors:
        if _a.get("_export_as"):
            continue                                  # an Export as / shared edited etype is written as typed
        if _a.get("_edited_obs"):
            _a["etype"] = f"{_pfx}-{_a['_edited_obs']}"   # edited child type in this level's -obs
            continue
        if _a.get("etype") in _TRIGGER_ETYPES or str(_a.get("etype", "")).startswith(_BC_GEN):
            _a["etype"] = f"{_pfx}-{_a['etype']}"
    ags = needed_ags(actors)  # camera-tracker has no art group, so only scan regular actors
    # Texture/sky source. Borrowing a vanilla level's textures + sky auto-logins
    # that level's tpages. Two co-resident (streamed) custom levels that borrow
    # the SAME source both try to link those tpage objects -> crash. So levels
    # streamed together must use distinct sources, or "none" (vertex colors only).
    _tex_remap, _sky_src = texture_sources(scene)
    # The sky's textures. The builder only reads sky / tex_remap when the level
    # has art groups or textures, so a remap with no sky brings its own
    # -vis-alpha textures (water, eyes ... live there anyway).
    _tex_src = _sky_src if _sky_src != "none" else _tex_remap
    _textures = [[f"{_tex_src}-vis-alpha"]] if _tex_src != "none" else []
    _tpages, _ = texture_pages(scene)
    from . import includes as _inc
    _incl, _incl_err = _inc.load(scene)
    # Built-in camera entities (OpenGOAL v0.3.4+). In legacy mode
    # collect_cameras() produced camera-marker/trigger actors instead.
    cameras = []
    if scene is not None:
        from .scene import camera_system, collect_builtin_cameras
        if camera_system(scene) == "builtin":
            cameras = collect_builtin_cameras(scene)
            if cameras and not all_actors and not _inc.addable_actors(_incl):
                # OpenGOAL build_level (v0.3.4-v0.3.8) numbers cameras from the
                # max actor id and dereferences max_element() of an EMPTY list
                # when the level has no actors -> goalc segfaults. Skip cameras
                # rather than hand goalc a level that crashes it.
                log(f"  [camera] WARNING: {len(cameras)} built-in camera(s) NOT exported — "
                    f"the level has no actors, and OpenGOAL's build_level crashes on "
                    f"cameras without actors. Add at least one actor.")
                cameras = []
    # Level > Settings > Always Include (export/includes.py): extra art
    # groups, textures, actors and ambients added as-is.
    for _e in _incl_err:
        log(f"  [include] WARNING: {_e}")
    _ag_names = [g.replace(".go", "") for g in ags]
    _ag_names += [g for g in _incl["json_ag"] if g not in _ag_names]
    _textures = list(_textures) + [t for t in _incl["json_texture"] if t not in _textures]
    from .. import db as _tdb
    for _a in all_actors:
        for _t in _tdb.actor_textures(_a.get("_db_etype") or _a.get("etype", "")) + list(_a.get("_textures") or []):
            if _t not in _textures:
                _textures.append(_t)
    ambients = list(ambients) + _incl["ambients"]
    if _incl["cameras"]:
        # Included cameras go in with either camera system; same no-actor
        # guard as above (build_level crashes on cameras without actors).
        if all_actors or _inc.addable_actors(_incl):
            cameras = list(cameras) + _incl["cameras"]
        else:
            log(f"  [include] WARNING: {len(_incl['cameras'])} included camera(s) skipped — the level has no actors")
    _models = _custom_models(scene)
    if _incl["custom_models"]:
        from .actors_export import glb_path as _ca_glb
        # the level build reads each custom_models .glb (build_level add_model_to_level): missing -> failed build
        _miss = [n for n in _incl["custom_models"] if not _ca_glb(n).exists()
                 and not _inc.ignores(_incl, "custom_models", n)]
        if _miss:
            raise RuntimeError(f"Always Include: custom model(s) {', '.join(_miss)}: no "
                               f"custom_assets/jak1/models/custom_levels/<name>.glb")
        _models = _models + [n for n in _incl["custom_models"] if n not in _models]
    # the DB "custom_model" of the placed actors (database additions: a custom model + the actor's own code)
    _db_models = [n for n in needed_custom_models(actors) if n not in _models]
    if _db_models:
        from .actors_export import glb_path as _ca_glb
        _miss = [n for n in _db_models if not _ca_glb(n).exists() and not _inc.ignores(_incl, "custom_models", n)]
        if _miss:
            _who = {n: next((a.get("_db_etype") or a.get("etype") for a in actors if n in (a.get("custom_models") or [])),
                            "?") for n in _miss}
            raise RuntimeError("Database custom_model: " + ", ".join(f"{n} ({_who[n]})" for n in _miss)
                               + ": no custom_assets/jak1/models/custom_levels/<name>.glb")
        _models = _models + _db_models
        log(f"  [custom model] .jsonc custom_models: +{', '.join(_db_models)} (database custom_model)")
    # Always Include actors: one named like an exported actor overrides it in place (its id / links kept),
    # the others are added at the end (includes.merge_actors)
    _exp_actors = [{k: v for k, v in a.items() if k not in _INTERNAL_ACTOR_KEYS} for a in all_actors]
    _out_actors, _ovr, _ovr_w = _inc.merge_actors(_exp_actors, _incl["actors"])
    for _n, _keys in _ovr:
        log(f"  [include] override {_n}: {', '.join(_keys) or 'nothing'}")
    for _w in _ovr_w:
        log(f"  [include] WARNING: {_w}")
    _n_added = len(_out_actors) - len(_exp_actors)
    if any(_incl[k] for k in ("json_ag", "json_texture", "actors", "ambients", "cameras", "custom_models")):
        log(f"  [include] .jsonc: +{len(_incl['json_ag'])} art groups, +{len(_incl['json_texture'])} textures, "
            f"+{_n_added} actors" + (f" ({len(_ovr)} overridden)" if _ovr else "")
            + f", +{len(_incl['ambients'])} ambients, +{len(_incl['cameras'])} cameras, "
            f"+{len(_incl['custom_models'])} custom models")
    # Always Include ignore_<category>: left out of the final lists, whoever added them
    _ag_names, _d1 = _inc.drop_ignored(_incl, "json_ag", _ag_names)
    _textures, _d2 = _inc.drop_ignored(_incl, "json_texture", _textures)
    _models, _d3 = _inc.drop_ignored(_incl, "custom_models", _models)
    if _d1 or _d2 or _d3:
        log(f"  [include] .jsonc: ignored {', '.join([*_d1, *(t[0] for t in _d2), *_d3])}")
    data = {
        "long_name": name, "iso_name": _iso(name), "nickname": _effective_nick(scene, name),
        "gltf_file": f"custom_assets/jak1/levels/{name}/{name}.glb",
        **_collision_json(scene), "base_id": base_id,
        "art_groups": _ag_names,
        "custom_models": _models, "textures": _textures,
        "tex_remap": _tex_remap, "sky": _sky_src, "tpages": _tpages,
        "ambients": ambients,
        "actors": _out_actors,
        **({"cameras": cameras} if cameras else {}),
    }
    p = d / f"{name}.jsonc"
    new_text = f"// OpenGOAL custom level: {name}\n" + _dumps_with_raw_lumps(data)
    write_if_changed(p, new_text, skipped=f"Skipped {p} (unchanged)", ours=True,
                     wrote=f"Wrote {p}  ({len(actors)} actors + {len(camera_actors or [])} camera/trigger actors"
                           f" + {len(cameras)} built-in cameras)")

from .navmesh import nav_gc_path as _nav_gc_path, nav_gc_deps as _nav_gc_deps


def _custom_models(scene):
    """The custom actors (OpenGOAL Actors tab) the level places: their models go in its FR3 (variants: the used
    variants' models)."""
    if scene is None:
        return []
    from .actors_export import level_art
    return level_art(scene, _level_objects(scene))


def write_gd(name, ags, code_deps, tpages=None, scene=None, extras_ags=None):
    """Write .gd file.

    code_deps is a list of (o_file, gc_path, dep) from needed_code().
    Each enemy .o is inserted before the art groups so it links first.

    ags          — entity-own art groups (from needed_ags). Drives DGO bundling
                   AND the JSONC art_groups field (which controls merc extraction
                   in goalc's build_level).
    extras_ags   — extra art groups Jak/target needs bundled (from
                   needed_extras_ags). DGO-only — NEVER goes in the JSONC
                   because build_level.cpp's find_art_groups would then try to
                   extract merc data from them and animation-only +0-ag files
                   have none. Bundled at the end of the file list so they link
                   after entity art (order doesn't matter for the loader, but
                   keeping vanilla-like ordering helps readability).

    FIX v0.5.0 (Bug 1): The opening paren for the inner file list is now its
    own line so that the first file entry keeps correct indentation.  The old
    code concatenated ' (' + files[0].lstrip() which produced a malformed
    S-expression when enemy .o entries were present and caused GOALC to crash.

    FIX (vis-nick): DGO name (e.g. MYL.DGO) and on-disk .gd filename now honor
    og_vis_nick_override, so two levels with colliding auto-derived nicks
    (e.g. my-level and my-level2 both auto-derive to 'myl') can build
    alongside each other. Also sweeps stale .gd siblings from previous
    exports with a different nick — leaving them in place causes the build
    to see two .gd files producing the same DGO and abort with
    'multiple ways to make output'.
    """
    from ..export_filter import allowed as _allowed
    if not _allowed("gd", scene):
        return None
    d = _ldir(name); d.mkdir(parents=True, exist_ok=True)
    nick     = _effective_nick(scene, name)
    dgo_name = f"{nick.upper()}.DGO"
    code_o   = [f'  "{o}"' for o, _, _ in code_deps]
    # Global (always-loaded) tpages — e.g. the Village1 sky tpages
    # [398,400,399,401,1470] — must NOT be baked into a level DGO. The engine
    # keeps them resident at all times and build-level auto-logins them from the
    # level's textures, so the level still gets them. Baking them duplicates the
    # tpage object: a single level tolerates the duplicate, but two co-resident
    # custom levels crash when the second re-links an already-loaded tpage
    # (segfault right after <name>-obs, on tpage-398). So exclude every global
    # tpage from the DGO file list.
    _, _tex_ids = texture_pages(scene) if scene is not None else ([], [])
    tpages = list(tpages or []) + [f"tpage-{t}.go" for t in _tex_ids if f"tpage-{t}.go" not in (tpages or [])]
    level_tpages = [f'  "{tp}"' for tp in tpages
                    if tp not in GLOBAL_TPAGE_GOS]
    extras_lines = [f'  "{g}"' for g in (extras_ags or [])]
    # Always Include: code (.o) links with the actor code, everything else
    # after the art groups; skips files the actors already bring.
    from . import includes as _inc
    _incl, _ = _inc.load(scene)
    _have = {f.strip().strip('"') for f in code_o + level_tpages + extras_lines} | set(ags)
    inc_o   = [f'  "{f}"' for f in _incl["gd"] if f.endswith(".o") and f not in _have]
    inc_go  = [f'  "{f}"' for f in _incl["gd"] if not f.endswith(".o") and f not in _have]
    # Always Include custom models: their art group (built by the user's game.gp build-actor line)
    inc_go += [f'  "{m}-ag.go"' for m in _incl["custom_models"]
               if f"{m}-ag.go" not in _have and f'  "{m}-ag.go"' not in inc_go]
    if inc_o or inc_go:
        log(f"  [include] .gd: +{len(inc_o) + len(inc_go)} file(s)")
    # this .blend's part files loaded with the level (OpenGOAL Particles tab: lt-part-<file>.o), then the level's
    # own part file (<name>-part.o: its no-file groups, its copies of the game's groups)
    _part_o = []
    if scene is not None:
        from .particles_export import gd_objects as _pgd
        _part_o = [f'  "{o}"' for o in _pgd(scene, name=name)]
    from .paths import obs_stem as _obs_stem
    # <name>-obs.o links after the actor code: its generated types (e.g. a
    # generated battlecontroller) need their parent type already loaded.
    files = (
        code_o
        + ([f'  "{name}-nav.o"'] if _nav_gc_path(name).exists() else [])
        + _part_o
        + [f'  "{_obs_stem(name, _active_level_col(scene) if scene is not None else None)}.o"']
        + inc_o
        + level_tpages
        + [f'  "{g}"' for g in ags]
        + extras_lines + inc_go
        + [f'  "{name}.go"']
    )
    # Always Include ignore_gd (and ignore_custom_models' <name>-ag.go): left out, whoever added them
    _ig_ag = {f"{m}-ag.go" for m in _incl["ignore"]["custom_models"]}
    files, _ign = _inc.drop_ignored(_incl, "gd", files, key=lambda l: l.strip().strip('"'))
    _ign += [l for l in files if l.strip().strip('"') in _ig_ag]
    files = [l for l in files if l.strip().strip('"') not in _ig_ag]
    if _ign:
        log(f"  [include] .gd: ignored {', '.join(l.strip() for l in _ign)}")
    lines = (
        [f';; DGO for {name}', f'("{dgo_name}"', ' (']
        + files
        + ['  )', ' )']
    )
    p = d / f"{nick}.gd"
    # Sweep stale .gd siblings left by previous exports with a different nick.
    for stale in d.glob("*.gd"):
        if stale.name != p.name:
            try:
                stale.unlink()
                log(f"Removed stale {stale}")
            except OSError as e:
                log(f"WARNING: could not remove stale {stale}: {e}")
    write_if_changed(p, "\n".join(lines) + "\n", skipped=f"Skipped {p} (unchanged)", ours=True,
                     wrote=f"Wrote {p}  (enemy .o files: {[o for o,_,_ in code_deps]})")

def _make_continues(name, spawns, vis_nick=None):
    """Build the GOAL :continues list for level-load-info.

    Each spawn dict carries full quat + camera data from collect_spawns, plus
    per-checkpoint continue-point settings (cp_lev0/disp0/lev1/disp1/vis_nick/
    flags/load_commands). Spawns include both SPAWN_ (primary) and CHECKPOINT_
    empties.

    Defaults preserve a working single-level checkpoint: lev0 = this level
    (displayed), lev1 = none, vis-nick = this level's nickname.

    vis-nick: defaults to the level nickname (NOT 'none). Per Kuitar, vis is
    also how the engine tracks which level you're "in" (music / which menu
    opens), so a real nick is wanted even though custom levels lack vis BSP
    data. Override per-checkpoint via the Vis Nickname field.
    """
    # Level's vis-nick (honours the Vis Nickname override when the caller
    # passes it) - default for checkpoints that leave their own vis-nick blank.
    _default_vnick = vis_nick or _nick(name)
    def _lev(val):
        v = (val or "").strip()
        if v in ("", "none", "#f"):
            return "#f"
        if v == "self":
            return f"'{name}"
        return f"'{v}"

    def _disp(val, lev_sym):
        if lev_sym == "#f":
            return "#f"
        v = (val or "").strip()
        if v in ("", "off", "#f"):
            return "#f"
        return f"'{v}"            # 'display or 'special

    def cp(sp):
        cr = sp.get("cam_rot", [1,0,0, 0,1,0, 0,0,1])
        cr_str = " ".join(str(v) for v in cr)
        # Resident-level slots. lev0 should always name a level (respawn needs
        # the home level at minimum); "self"/blank → this level.
        lev0 = _lev(sp.get("cp_lev0", "self"))
        if lev0 == "#f":
            lev0 = f"'{name}"
        lev1  = _lev(sp.get("cp_lev1", "none"))
        disp0 = _disp(sp.get("cp_disp0", "display"), lev0)
        disp1 = _disp(sp.get("cp_disp1", "off"),     lev1)
        # vis-nick: blank → this level's nickname. Per Kuitar, vis is also how
        # the game knows which level you're in (music/menu), so don't use 'none.
        vn = (sp.get("cp_vis_nick") or "").strip()
        vis_nick = f"'{vn}" if vn else f"'{_default_vnick}"
        # load-commands: the quoted list built from the checkpoint's command rows
        load_cmds = (sp.get("cp_load_commands") or "").strip() or "'()"
        # flags: optional continue-flags passthrough (advanced).
        fl = (sp.get("cp_flags") or "").strip()
        flags_line = f"             :flags (continue-flags {fl})\n" if fl else ""
        return (f"(new 'static 'continue-point\n"
                f"             :name \"{name}-{sp['name']}\"\n"
                f"             :level '{name}\n"
                f"{flags_line}"
                f"             :trans (new 'static 'vector"
                f" :x (meters {sp['x']:.4f}) :y (meters {sp['y']:.4f}) :z (meters {sp['z']:.4f}) :w 1.0)\n"
                f"             :quat (new 'static 'quaternion"
                f" :x {sp.get('qx',0.0)} :y {sp.get('qy',0.0)} :z {sp.get('qz',0.0)} :w {sp.get('qw',1.0)})\n"
                f"             :camera-trans (new 'static 'vector"
                f" :x (meters {sp.get('cam_x', sp['x']):.4f})"
                f" :y (meters {sp.get('cam_y', sp['y']+4.0):.4f})"
                f" :z (meters {sp.get('cam_z', sp['z']):.4f}) :w 1.0)\n"
                f"             :camera-rot (new 'static 'array float 9 {cr_str})\n"
                f"             :load-commands {load_cmds}\n"
                f"             :vis-nick {vis_nick}\n"
                f"             :lev0 {lev0}\n"
                f"             :disp0 {disp0}\n"
                f"             :lev1 {lev1}\n"
                f"             :disp1 {disp1})")

    if spawns:
        return "'(" + "\n             ".join(cp(s) for s in spawns) + ")"

    # No spawns placed — emit a safe default at origin + 10m up
    return (f"'((new 'static 'continue-point\n"
            f"             :name \"{name}-start\"\n"
            f"             :level '{name}\n"
            f"             :trans (new 'static 'vector :x 0.0 :y (meters 10.) :z 0.0 :w 1.0)\n"
            f"             :quat (new 'static 'quaternion :w 1.0)\n"
            f"             :camera-trans (new 'static 'vector :x 0.0 :y (meters 14.) :z 0.0 :w 1.0)\n"
            f"             :camera-rot (new 'static 'array float 9 1.0 0.0 0.0 0.0 1.0 0.0 0.0 0.0 1.0)\n"
            f"             :load-commands '()\n"
            f"             :vis-nick '{_default_vnick}\n"
            f"             :lev0 '{name}\n"
            f"             :disp0 'display\n"
            f"             :lev1 #f\n"
            f"             :disp1 #f))")

def patch_level_info(name, spawns, scene=None):
    p = _level_info()
    if not p.exists(): log(f"WARNING: {p} not found"); return
    # Audio settings from scene props (if scene provided)
    if scene is not None:
        _bank      = str(_get_level_prop(scene, "og_music_bank",    "none") or "none")
        _music_val = f"'{_bank}" if _bank and _bank != "none" else "#f"
        _sb1       = str(_get_level_prop(scene, "og_sound_bank_1",  "none") or "none")
        _sb2       = str(_get_level_prop(scene, "og_sound_bank_2",  "none") or "none")
        _sb_list   = [s for s in [_sb1, _sb2] if s and s != "none"]
        _sbanks    = " ".join(_sb_list)
        _sbanks_val = f"'({_sbanks})" if _sbanks else "'()"
        _bot_h     = float(_get_level_prop(scene, "og_bottom_height", -20.0))
        _vis_ov    = str(_get_level_prop(scene, "og_vis_nick_override", "") or "").strip()
        _vnick     = _vis_ov if _vis_ov else _nick(name)
        _lindex    = int(_get_level_prop(scene, "og_level_index", 100))
        # Lighting (mood + sky)
        from .. import level_settings as _lsm
        _mood      = _lsm.mood_name(_active_level_col(scene))
        _mood_sym  = _lsm.mood_value(_active_level_col(scene))
        _sky_bool  = texture_sources(scene)[1] != "none"
    else:
        _music_val = "#f"
        _sbanks_val = "'()"
        _bot_h   = -20.0
        _vnick   = _nick(name)
        _lindex  = 100
        _mood    = "village1"
        _mood_sym = "'*village1-mood*"
        _sky_bool = True
    from .. import level_settings as _ls
    _s = _ls.settings(_active_level_col(scene)) if scene is not None else None
    _mood_func = _ls.mood_func_value(_s, MOOD_FUNC_OVERRIDES.get(_mood, _mood))
    _ocean     = _ls.ocean_value(_s)
    _sun_fade  = float(_s.sun_fade) if _s is not None else 1.0
    _tasks     = _ls.tasks_value(_s)
    from ..properties import command_list_value
    _lcmds     = command_list_value(_s.load_cmds) if _s is not None else "'()"
    _alt_lcmds = command_list_value(_s.alt_load_cmds) if _s is not None else "'()"
    _priority  = int(_s.priority) if _s is not None else 100
    _wait_load = "#t" if (_s is None or _s.wait_for_load) else "#f"
    _sky_val   = "#t" if _sky_bool else "#f"

    # ── bsphere: a linked sphere empty, else computed from the spawns (level_settings.level_bsphere: the
    # vanilla load boundary check uses the same sphere). Fallback when neither: a very large sphere (40km
    # radius) that always passes.
    _sp = _ls.level_bsphere([(s["x"], s["y"], s["z"]) for s in spawns or ()], _s)
    bsphere_str = _ls.sphere_form(_sp) if _sp is not None else "(new 'static 'sphere :w 167772160000.0)"

    block = (f"\n(define {name}\n"
             f"  (new 'static 'level-load-info\n"
             f"       :index {_lindex}\n"
             f"       :name '{name}\n"
             f"       :visname '{name}-vis\n"
             f"       :nickname '{_vnick}\n"
             f"       :packages '()\n"
             f"       :sound-banks {_sbanks_val}\n"
             f"       :music-bank {_music_val}\n"
             f"       :ambient-sounds '()\n"
             f"       :mood {_mood_sym}\n"
             f"       :mood-func {_mood_func}\n"
             f"       :ocean {_ocean}\n"
             f"       :sky {_sky_val}\n"
             f"       :sun-fade {_sun_fade}\n"
             f"       :continues\n"
             f"       {_make_continues(name, spawns, _vnick)}\n"
             f"       :tasks {_tasks}\n"
             f"       :priority {_priority}\n"
             f"       :load-commands {_lcmds}\n"
             f"       :alt-load-commands {_alt_lcmds}\n"
             f"       :bsp-mask #xffffffffffffffff\n"
             f"       :bsphere {bsphere_str}\n"
             f"       :bottom-height (meters {_bot_h:.1f})\n"
             f"       :run-packages '()\n"
             f"       :wait-for-load {_wait_load}))\n"
             f"\n(cons! *level-load-list* '{name})\n")
    from ..export_filter import allowed as _allowed
    _keep_settings, _keep_cps = _allowed("level_settings", scene), _allowed("checkpoints", scene)
    if not (_keep_settings or _keep_cps):
        return
    # (read-change-write under the file's lock: two Blenders exporting at once don't lose each other's entries;
    # read_text / write_if_changed: a non-UTF-8 byte kept, the file's own line ends)
    with FileLock(p):
        txt = _read_text(p)
        if not (_keep_settings and _keep_cps):
            # one part filtered: that part comes from the level's current entry
            _old = level_info_re(name).search(txt)
            if _old:
                _cont = re.compile(r":continues\n.*?\n       :tasks", re.DOTALL)
                _old_m = _cont.search(_old.group(0))
                if _old_m is None:
                    # (an entry in another format: hand-edited, an older version's, another tool's)
                    log(f"WARNING: level-info.gc: the current entry of '{name}' isn't in the add-on's format: "
                        "the whole new entry is written (the filtered-out part too)")
                elif _keep_settings:                 # new settings, old checkpoints
                    _old_c = _old_m.group(0)
                    block = _cont.sub(lambda m: _old_c, block, count=1)
                else:                                # old settings, new checkpoints
                    _new_c = _cont.search(block).group(0)
                    block = _cont.sub(lambda m: _new_c, _old.group(0), count=1)
        _bad = goal_balanced(block)
        if _bad:
            raise RuntimeError(f"level-info.gc entry of '{name}' not written: {_bad} (Level Settings: load commands, "
                               "checkpoint commands / flags, ocean / mood names you typed)")
        new_txt = place_level_info(txt, name, block)
        write_if_changed(p, new_txt, wrote="Patched level-info.gc", skipped="Skipped level-info.gc (unchanged)")


# ---------------------------------------------------------------------------
# Load boundaries  (feature/load-boundaries-checkpoints — Task 2)
# ---------------------------------------------------------------------------
# Boundaries are static data, not runtime entities. The engine's
# load-boundary-data.gc defines *static-load-boundary-list* via the
# static-lb-list / static-load-boundary macros, then runs
#   (doarray (i ...) (load-boundary-from-template (the-as (array object) i)))
# to build runtime boundaries into *load-boundary-list*. This is exactly what
# the in-game editor (---lb-save) regenerates and what shipped mods edit.
#
# Rather than splice into the stock static-lb-list, we append our own managed
# per-level block (its own static-lb-list + doarray). Stock entries untouched;
# idempotent re-export via per-level markers.

def _lb_cmd_form(cmd, lev0, lev1, disp, name, level):
    """Return the GOAL (cmd a1 a2) form for a boundary direction, or None.

    Level args are emitted as BARE symbols (the macro quotes the whole list).
    "self" -> this level, ""/"none" -> #f. A name that isn't a GOAL symbol (spaces, brackets, quotes: the
    level_settings.goal_symbol_ok check the ocean name uses): the command is skipped with a warning (it would
    break the shared load-boundary-data.gc).
    """
    try:
        return _lb_cmd_form_checked(cmd, lev0, lev1, disp, name, level)
    except _NotSymbol as e:
        log(f"WARNING: load boundary of '{level}': '{e}' isn't a level name (no spaces, brackets or quotes): "
            f"its {(cmd or '').strip()} command is skipped (not written)")
        return None


class _NotSymbol(Exception):
    pass


def _lb_cmd_form_checked(cmd, lev0, lev1, disp, name, level):
    from ..level_settings import goal_symbol_ok

    def _sym(v):
        v = (v or "").strip()
        if v in ("", "none", "#f"):
            return "#f"
        if v == "self":
            return level
        if not goal_symbol_ok(v):
            raise _NotSymbol(v)
        return v
    cmd = (cmd or "none").strip()
    if cmd in ("", "none", "invalid"):
        return None
    if cmd == "load":
        return f"(load {_sym(lev0)} {_sym(lev1)})"
    if cmd == "display":
        d = (disp or "").strip()
        d = "#f" if d in ("", "off", "#f") else d           # display / display-no-wait
        if not goal_symbol_ok(d):
            raise _NotSymbol(d)
        return f"(display {_sym(lev0)} {d})"
    if cmd == "vis":
        # (the level's own vis nickname: its override too)
        nick = (name or "").strip() or _effective_nick(bpy.context.scene, level)
        return f"(vis {nick} #f)"
    if cmd == "force-vis":
        return f"(force-vis {_sym(lev0)} #t)"
    if cmd == "checkpt":
        cn = (name or "").strip()
        if not cn:
            return None                               # (no checkpoint named: nothing, not checkpt "")
        cn = cn.replace("\\", "").replace('"', "")
        return f'(checkpt "{cn}" #f)'
    return None


def _make_static_boundary(b, level):
    """One (static-load-boundary ...) form from a collected boundary dict.

    b keys: closed(bool), player(bool), custom_flags(str), top, bot (game units),
            points (flat list of game-unit floats x0 z0 x1 z1 ...),
            fwd_*/bwd_* command fields.
    """
    flags = []
    if b.get("player", True):
        flags.append("player")
    if b.get("closed", False):
        flags.append("closed")
    cf = (b.get("custom_flags") or "").strip()
    if cf:
        flags.extend(cf.split())
    flags_str = " ".join(flags)

    pts = " ".join(f"{v:.4f}" for v in b.get("points", []))

    fwd = _lb_cmd_form(b.get("fwd_cmd"), b.get("fwd_lev0"), b.get("fwd_lev1"),
                       b.get("fwd_disp"), b.get("fwd_name"), level)
    bwd = _lb_cmd_form(b.get("bwd_cmd"), b.get("bwd_lev0"), b.get("bwd_lev1"),
                       b.get("bwd_disp"), b.get("bwd_name"), level)

    lines = [f"(static-load-boundary :flags ({flags_str})",
             f"                      :top {b.get('top', 524288.0):.4f}"
             f" :bot {b.get('bot', -524288.0):.4f}",
             f"                      :points ({pts})"]
    if fwd:
        lines.append(f"                      :fwd {fwd}")
    if bwd:
        lines.append(f"                      :bwd {bwd}")
    return "\n          ".join(lines) + ")"


_LB_BEGIN = ";; ===== OG CUSTOM BOUNDARIES: {n} ====="
_LB_END   = ";; ===== END OG CUSTOM BOUNDARIES: {n} ====="


def strip_lb_block(txt, name):
    """load-boundary-data.gc text without level `name`'s block (its blank lines before it too: the block
    appended again brings its own). Then self-heals blank lines piled up before any block by older
    versions (each export of a block that wasn't the last one added one) down to one."""
    begin = re.escape(_LB_BEGIN.format(n=name))
    end = re.escape(_LB_END.format(n=name))
    txt = re.sub(rf"\n*{begin}.*?{end}[ \t]*(?:\n|$)", "\n", txt, flags=re.DOTALL)
    return re.sub(r"\n{3,}(?=;; ===== OG CUSTOM BOUNDARIES: )", "\n\n", txt)


def patch_load_boundaries(name, boundaries, scene=None):
    """Insert/replace this level's load boundaries in load-boundary-data.gc.

    Appends a managed block (own static-lb-list + doarray) keyed by level name.
    Empty `boundaries` removes the block. Stock entries are never touched.
    """
    from ..export_filter import allowed as _allowed
    if not _allowed("load_boundaries", scene):
        return None
    p = _load_boundary_data()
    if not p.exists():
        log(f"WARNING: {p} not found — skipping load boundaries")
        return
    # (read-change-write under the file's lock: two Blenders exporting at once don't lose each other's blocks)
    with FileLock(p):
        return _patch_load_boundaries_locked(p, name, boundaries)


def _patch_load_boundaries_locked(p, name, boundaries):
    """patch_load_boundaries' read-change-write (the caller holds the file's lock; read_text / write_if_changed:
    a non-UTF-8 byte kept, the file's own line ends)."""
    txt = _read_text(p)

    begin = _LB_BEGIN.format(n=name)
    end   = _LB_END.format(n=name)
    _pat = re.compile(rf"\n*{re.escape(begin)}.*?{re.escape(end)}[ \t]*(?:\n|$)", re.DOTALL)
    _m = _pat.search(txt) if boundaries else None
    # Strip any existing block for this level (+ blank lines older versions piled up); an existing block is
    # replaced where it is (a single level's export doesn't move it below the others), a new one is appended.
    head, tail = (txt[:_m.start()], _pat.sub("\n", txt[_m.end():])) if _m else (strip_lb_block(txt, name), None)

    if boundaries:
        entries = "\n        ".join(_make_static_boundary(b, name) for b in boundaries)
        sym = "*og-custom-lb-" + re.sub(r"[^a-z0-9-]", "-", name.lower()) + "*"
        # Match the stock pattern: define a named static list, then doarray over
        # the symbol. doarray substitutes its array arg multiple times, so it
        # must be a variable, not an inline (static-lb-list ...) expression.
        block = (f"\n{begin}\n"
                 f"(define {sym}\n"
                 f"  (static-lb-list\n        {entries}))\n"
                 f"(doarray (i {sym}) (load-boundary-from-template (the-as (array object) i)))\n"
                 f"{end}\n")
        _bad = goal_balanced(block)
        if _bad:
            raise RuntimeError(f"load-boundary-data.gc block of '{name}' not written: {_bad} (load boundary "
                               "commands / flags you typed)")
        if tail is None:
            txt = head.rstrip() + "\n" + block
        else:
            txt = head.rstrip("\n") + "\n" + block + tail.lstrip("\n")
            txt = re.sub(r"\n{3,}(?=;; ===== OG CUSTOM BOUNDARIES: )", "\n\n", txt)
            txt = re.sub(r"(;; ===== END OG CUSTOM BOUNDARIES: [^\n]*\n)(?=[^\n])", r"\1\n", txt)
    else:
        txt = head

    write_if_changed(p, txt, wrote=f"Patched load-boundary-data.gc ({len(boundaries)} boundaries for {name})",
                     skipped="Skipped load-boundary-data.gc (unchanged)")


def patch_game_gp(name, code_deps=None, scene=None):
    """Patch game.gp to build our custom level and compile enemy code files.

    code_deps: list of (o_file, gc_path, dep) from needed_code().
    For each enemy type not in GAME.CGO we add a goal-src line so GOALC
    compiles and links its code into our DGO.  Without this the type is
    undefined at runtime and the entity spawns as a do-nothing process.

    FIX (vis-nick): the DGO name and .gd path referenced from game.gp now
    honor og_vis_nick_override so multi-level blends with colliding
    auto-derived nicks build cleanly.
    """
    from ..export_filter import allowed as _allowed
    if not _allowed("gamegp", scene):
        return None
    p = _game_gp()
    if not p.exists(): log(f"WARNING: {p} not found"); return
    # (read-change-write under game.gp's lock, like its other writers: two Blenders exporting at once don't lose
    # each other's lines)
    with FileLock(p):
        return _patch_game_gp_locked(p, name, code_deps, scene)


def _patch_game_gp_locked(p, name, code_deps, scene):
    """patch_game_gp's read-change-write (the caller holds game.gp's lock). A byte that isn't UTF-8 (a mod's
    comment saved in another encoding) is kept (fileio.decode / encode), the file's own line ends too."""
    raw  = p.read_bytes()
    crlf = b"\r\n" in raw
    txt  = _decode(raw, p).replace("\r\n", "\n")
    nick = _effective_nick(scene, name)
    dgo  = f"{nick.upper()}.DGO"

    # goal-src lines for enemy code (de-duplicated)
    # Skip entries with no gc (all DB code) — vanilla game.gp already has their goal-src lines.
    # Always Include: ignore_goal_src leaves lines out (the actors' code, the include's own)
    from . import includes as _inc
    _incl, _ = _inc.load(scene)
    _ign = []
    extra_goal_src = ""
    if code_deps:
        seen_gc = set()
        for o, gc, dep in code_deps:
            if gc is None:
                continue  # .o injected into DGO only, no goal-src needed
            if gc not in seen_gc:
                seen_gc.add(gc)
                if _inc.ignores(_incl, "goal_src", gc):
                    _ign.append(gc); continue
                extra_goal_src += f'(goal-src "{gc}" "{dep}")\n'

    # Always Include goal_src lines, tagged so the next export of this level
    # replaces them (other levels' lines are never touched).
    _tag = f"; og-include {name}"
    for _gc, _dep in _incl["goal_src"]:
        if _inc.ignores(_incl, "goal_src", _gc):
            _ign.append(_gc); continue
        extra_goal_src += f'(goal-src "{_gc}" "{_dep}") {_tag}\n'
    if _ign:
        log(f"  [include] game.gp: ignored {', '.join(_ign)}")

    # a generated battlecontroller type in the -obs needs its parents compiled first
    _obs_deps = '"process-drawable"'
    if scene is not None:
        from . import battlecontroller as _bc
        if _bc.generated_types(_level_objects(scene)):
            _obs_deps += ' "battlecontroller" "pov-camera"'
    from .particles_export import level_part_written as _lpw
    from .paths import obs_stem as _obs_stem, part_stem as _part_stem
    _lcol = _active_level_col(scene) if scene is not None else None
    correct_block = (
        f'(build-custom-level "{name}")\n'
        f'(custom-level-cgo "{dgo}" "{name}/{nick}.gd")\n'
        f'(goal-src "levels/{name}/{_obs_stem(name, _lcol)}.gc" {_obs_deps})\n'
        + (f'(goal-src "levels/{name}/{name}-nav.gc" {_nav_gc_deps()})\n' if _nav_gc_path(name).exists() else "")
        + (f'(goal-src "levels/{name}/{_part_stem(name, _lcol)}.gc" "process-drawable")\n'
           if _lpw(name, _lcol) else "")
        + extra_goal_src
    )

    # This level's lines (a previous block) are replaced where they are, so an
    # unchanged level gives the same game.gp; a new level goes before the anchor.
    # FIX v0.5.0 (Bug 2): the goal-src pattern was r'/[^"]+\"[^)]*\)' — the \"
    # was a literal backslash+quote so it never matched, leaving stale goal-src
    # lines in game.gp across exports which caused duplicate-compile crashes.
    own = [re.compile(r'\(build-custom-level "' + re.escape(name) + r'"\)$'),
           re.compile(r'\(custom-level-cgo "[^"]*" "' + re.escape(name) + r'/[^"]+"\)$'),
           re.compile(r'\(goal-src "levels/' + re.escape(name) + r'/[^"]+"[^)]*\)'),
           re.compile(r'.*; og-include ' + re.escape(name) + r'$')]
    lines = txt.split("\n")
    mine = [any(r.match(l) for r in own) for l in lines]
    if any(mine):
        at = mine.index(True)
        kept = [l for l, m in zip(lines, mine) if not m]
        txt = "\n".join(kept[:at] + correct_block.rstrip("\n").split("\n") + kept[at:])
    else:
        for anchor in ['(build-custom-level "test-zone")', '(group-list "all-code"']:
            if anchor in txt:
                txt = txt.replace(anchor, correct_block + "\n" + anchor, 1)
                break
        else:
            txt += "\n" + correct_block

    # (removed levels left their block's blank line: runs of them grew with every level added again)
    txt = re.sub(r"\n{4,}", "\n\n\n", txt)
    if crlf:
        txt = txt.replace("\n", "\r\n")
    # (mi) goes by file times: an unchanged game.gp must not be rewritten
    if _encode(txt) == raw:
        log("game.gp already correct"); return
    atomic_write(p, _encode(txt))
    log(f"Patched game.gp  (extra goal-src: {[gc for _,gc,_ in (code_deps or []) if gc is not None]})")

def export_glb(ctx, name, glb=True):
    """Every export starts here (main thread). glb=False (Build & Play > No GLB, any export): the level's files
    without its GLB, unless it has none yet (then exported anyway: returns "fallback")."""
    # clean a renamed level's old files first
    from ..level_rename import before_export, pending_old_name, old_name_owner, KEY as _OLD_KEY
    _col = _active_level_col(ctx.scene)
    _old = pending_old_name(_col) if _col is not None else ""
    if _old and _old != name:
        # (a copy (Save As) of another .blend renamed its level: the old name's files are that .blend's
        # (its og-project.jsonc section records them), so they stay; only this level forgets the old name)
        _owner = old_name_owner(ctx.scene, _old)
        if _owner:
            from ..collections import retarget_tasks
            if retarget_tasks(ctx.scene, _old, _col.name):
                log(f"[rename clean] tasks of '{_old}' now belong to '{_col.name}'")
            log(f"[rename clean] '{_old}' is a level of '{_owner}' in the project: its files stay")
            _col[_OLD_KEY] = name
    before_export(ctx.scene, _col, name)
    from ..export_filter import allowed as _allowed
    if not _allowed("glb", ctx.scene):
        return None
    ret = None
    if not glb:
        if (_ldir(name) / f"{name}.glb").exists():
            log("Skipped GLB (No GLB)")
            _check_custom_actors(ctx)
            return None
        log(f"No GLB: {name}.glb doesn't exist yet: exported this time")
        ret = "fallback"
    # The OG Boundary Viz modifier is viewport-only. Strip it from all
    # boundaries during geometry export and restore it afterwards (runs on the
    # main thread; restore is guaranteed via finally even on failure).
    _stripped = _bviz.strip_viz_modifiers(ctx.scene)
    try:
        _export_glb_impl(ctx, name)
    finally:
        _bviz.restore_viz_modifiers(_stripped)
    _check_custom_actors(ctx)
    return ret


def _check_custom_actors(ctx):
    # the custom actors the level places are exported from the OpenGOAL Actors tab only
    from .actors_export import missing_for_level
    miss = missing_for_level(ctx.scene, _level_objects(ctx.scene))
    if miss:
        raise RuntimeError(f"Custom actor(s) {', '.join(miss)} not exported yet: OpenGOAL Actors tab > Export")


def _export_glb_impl(ctx, name):
    """The level's Geometry collection exporter writes <level>.glb (see glb.py)."""
    from .glb import export_level_glb
    level_col = _active_level_col(ctx.scene)
    if level_col is None:
        raise RuntimeError("Add a level first (Level panel > Add Level)")
    d = _ldir(name); d.mkdir(parents=True, exist_ok=True)
    export_level_glb(level_col, d / f"{name}.glb")
    log("Exported GLB")
