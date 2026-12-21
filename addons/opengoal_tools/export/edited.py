# ───────────────────────────────────────────────────────────────────────
# export/edited.py — OpenGOAL Level Tools
#
# Edited actors: GOAL files that change a vanilla actor for custom levels
# (a child type, or a patch). Two places hold them:
#   addon   the addon's subtypes/ folder; an actor's DB record names its
#           default one ("edited": "<file stem>")
#   custom  the Custom code folder (Preferences / this .blend's folders):
#           a file's ";; edits: <etype> ..." header line says which actors
#           it's for (no header: offered for every actor)
# A file with "(deftype __TYPE__" is a child type (the actor exports as it),
# without it a patch (the actor keeps its etype).
#
# Each actor picks in GOAL Code: the DB default, Vanilla (none), or any
# file for its etype (og_edited_code = "", "vanilla" or "<source>:<stem>").
# Each file is placed (this .blend's setting, default from a ";; place:
# shared" header, else obs):
#   obs     in the level's -obs.gc, type <level>-<stem>
#   shared  its own file goal_src/levels/level-tools/edited/lt-<stem>.gc,
#           type lt-<stem>, compiled once (game.gp) and listed in the .gd of
#           every level that uses it, so levels reuse it
# ───────────────────────────────────────────────────────────────────────
from __future__ import annotations

import os
import re
from pathlib import Path

from ..collections import actor_etype

ADDON_DIR = Path(__file__).resolve().parent.parent / "subtypes"
SHARED_DIR = "levels/level-tools/edited"
_TAG = "; og-level-tools"

_CACHE = {"key": None, "files": {}}


def custom_dir():
    """The Custom code folder (this .blend's folders first, then Preferences), or None."""
    try:
        import bpy
        props = bpy.context.scene.og_props
        if getattr(props, "og_blend_paths_enabled", False) and props.og_blend_code_path.strip():
            p = bpy.path.abspath(props.og_blend_code_path.strip())
        else:
            from ..paths_core import pref
            p = bpy.path.abspath(pref("custom_code_path", "") or "")
    except Exception:
        return None
    return Path(p) if p and os.path.isdir(p) else None


def _read(source, path):
    text = path.read_text(encoding="utf-8", errors="replace")
    head = text[:4000]
    edits = []
    for m in re.finditer(r"^;;\s*edits:\s*(.+)$", head, re.M):
        edits += m.group(1).split()
    place = re.search(r"^;;\s*place:\s*(obs|shared)\b", head, re.M)
    # ";; deps: <goal-src name> ...": more game.gp dependencies of its shared file (the game code whose types
    # it uses, e.g. the cell library's collectables / process-taskable)
    deps = [d for m in re.finditer(r"^;;\s*deps:\s*(.+)$", head, re.M) for d in m.group(1).split()]
    # particle ids it defines (__PART_n__ / __GROUP_n__: the level's own, given at export)
    parts = max([int(x) + 1 for x in re.findall(r"__PART_(\d+)__", text)] or [0])
    groups = max([int(x) + 1 for x in re.findall(r"__GROUP_(\d+)__", text)] or [0])
    return {"id": f"{source}:{path.stem}", "source": source, "stem": path.stem, "path": path,
            "child": "(deftype __TYPE__" in text, "edits": edits, "deps": deps,
            "place": place.group(1) if place else "obs", "parts": parts, "groups": groups}


def files():
    """{id: file record} of the addon's and the Custom code folder's .gc files
    (cached until a file / the folder changes; files are looked at again at
    most every 2 s while the folders stay the same: panels ask every redraw)."""
    import time
    cd = custom_dir()
    dirs = [("addon", ADDON_DIR)] + ([("custom", cd)] if cd else [])
    try:
        dkey = tuple((s, str(d), d.stat().st_mtime_ns) for s, d in dirs)
    except OSError:
        dkey = None
    now = time.monotonic()
    if dkey is not None and dkey == _CACHE.get("dkey") and now - _CACHE.get("t", 0.0) < 2.0:
        return _CACHE["files"]
    _CACHE.update(dkey=dkey, t=now)
    paths = []
    for s, d in dirs:
        for p in sorted(d.glob("*.gc")):
            try:                                  # (a file deleted / locked meanwhile: left out, not an error in a draw)
                paths.append((s, p, p.stat().st_mtime))
            except OSError:
                pass
    key = tuple((s, str(p), m) for s, p, m in paths)
    if key != _CACHE["key"]:
        out = {}
        for s, p, _m in paths:
            try:
                r = _read(s, p)
            except OSError:
                continue
            out[r["id"]] = r
        # a Custom code folder file named like an addon one: its types get "-custom" (both used in one
        # level / shared, they defined the same type names)
        addon_stems = {r["stem"] for r in out.values() if r["source"] == "addon"}
        for r in out.values():
            r.setdefault("file_stem", r["stem"])
            if r["source"] != "addon" and r["file_stem"] in addon_stems:
                r["stem"] = f"{r['file_stem']}-custom"
        _CACHE.update(key=key, files=out)
    return _CACHE["files"]


def default_id(etype):
    """The DB's edited file of an etype ("edited": "<stem>"), as an id, or None."""
    from .. import db
    rec = db.find_actor(etype) or {}
    stem = rec.get("edited")
    return f"addon:{stem}" if stem else None


def custom_actor(etype) -> bool:
    """An addon-made actor ("custom_actor": true, e.g. Actor Light): no vanilla type,
    its file is always shared (lt-<stem>)."""
    from .. import db
    return bool((db.find_actor(etype) or {}).get("custom_actor"))


def choices(etype):
    """[(id, label, description)] for an actor's Code picker."""
    d = default_id(etype)
    out = [("", "Default" + (f" ({d.split(':', 1)[1]}.gc)" if d else " (vanilla)"),
            "The database's choice for this actor")]
    if not custom_actor(etype):
        out.append(("vanilla", "Vanilla", "No edited code: the game's own type"))
    for fid, r in files().items():
        if fid == d:
            continue
        if r["source"] == "addon":
            continue                      # addon files are the DB defaults of their actors
        if r["edits"] and etype not in r["edits"]:
            continue
        out.append((fid, f"{r['stem']}.gc", f"Custom code folder: {r['path']}"))
    return out


def resolve(o, etype):
    """The file record an actor uses, or None (vanilla)."""
    sel = str(getattr(o, "og_edited_code", "") or "")
    if sel == "vanilla" and not custom_actor(etype):
        return None
    if sel == "vanilla":
        sel = ""
    fid = sel or option_id(o, etype) or _variant_id(o, etype) or default_id(etype)
    return files().get(fid) if fid else None


def option_id(o, etype):
    """The edited file an option of the actor turns on (a bool field with "edited_when": "<stem>", e.g. the
    Particle Spawner's Follow actor rotation), as an id, or None. Not when its variant exports another etype
    (the Custom particles' own type)."""
    from .. import db
    get = db.prop_getter(o)
    for f in db.inherited_fields(etype):
        stem = f.get("edited_when")
        if not stem or not get(f.get("key"), db.field_default(f, etype)):
            continue
        var = db.actor_variant(etype, get)
        if var.get("etype_from") and str(get(var["etype_from"], "") or "").strip() not in ("", etype):
            return None
        return f"addon:{stem}"
    return None


def _variant_id(o, etype):
    """A variant's own edited file ("edited" on the chosen choice, e.g. the red / blue /
    yellow caged sages), as an id, or None."""
    from .. import db
    stem = db.actor_variant(etype, lambda k, d=None: o.get(k, d)).get("edited")
    return f"addon:{stem}" if stem else None


def place(scene, rec):
    """obs / shared for a file (this .blend's setting, else the file's header)."""
    if rec.get("parts") or rec.get("groups"):
        return "obs"                 # (its particles take the level's own ids: in each level's code)
    if scene is None or any(custom_actor(e) for e in rec["edits"]):
        return rec["place"]
    return str(scene.get("og_edited_place", {}).get(rec["id"], rec["place"]))


def type_name(scene, rec, level_prefix):
    if not rec["child"]:
        return None
    return f"lt-{rec['stem']}" if place(scene, rec) == "shared" else f"{level_prefix}-{rec['stem']}"


def used(scene, objects):
    """{id: record} of the files the level's actors use (and the camera shot
    library lt-pov-play when an actor's camera choice needs it, the cell animation
    library lt-cell-play when an actor's cell animation choice does)."""
    out = {}
    for o in objects:
        et = actor_etype(o)
        if et:
            r = resolve(o, et)
            if r is not None:
                out[r["id"]] = r
    from .. import pov as _pov
    from .. import cell as _cell
    for need, lid in ((_pov.library_needed, "addon:pov-play"), (_cell.library_needed, "addon:cell-play")):
        if out and need(objects):
            lib = files().get(lid)
            if lib is not None:
                out[lib["id"]] = lib
    return out


def particle_layout(scene, objects):
    """The level's own particle ids, one allocation (Level Settings range / a free block): its obs-placed edited
    files' __PART_n__ / __GROUP_n__ first, then this .blend's groups in no part file (nu), then its copies of the
    game's groups (gc; Developer Tools > Game particles: Copy). The edited files go in the -obs (gc_lines), nu and
    gc in the level's part file (particles_export.write_level_part). -> {"recs", "nu", "gc", "p0", "g0",
    "after_edited": (particle, group) ids the edited files take}."""
    recs = list(used(scene, objects).values())
    need = particle_needs(recs)
    after = need
    from .particles_export import none_unit, game_copies
    nu = none_unit(scene, objects)
    if nu is not None:
        need = (need[0] + nu.need[0], need[1] + nu.need[1])
    gc = game_copies(scene, objects)
    if gc is not None and not gc.groups:
        gc = None
    if gc is not None:
        need = (need[0] + gc.need[0], need[1] + gc.need[1])
    p0 = g0 = 0
    if need != (0, 0):
        from ..project_file import particle_bases
        from ..collections import _active_level_col
        try:
            p0, g0 = particle_bases(scene, _active_level_col(scene), need)
        except RuntimeError as e:
            if gc is None:
                raise
            raise RuntimeError(f"{e}. {gc.need[0]} particle / {gc.need[1]} group ids of them are the level's copies "
                               f"of the game's groups: Developer Tools > Build Settings > Game particles > "
                               f"\"Include the game's -part files\" needs none (or raise the id table sizes: "
                               f"Level > Project Settings)") from None
    return {"recs": recs, "nu": nu, "gc": gc, "p0": p0, "g0": g0, "after_edited": after}


def gc_lines(scene, pfx, objects):
    """GOAL of the level's obs-placed edited files (__TYPE__ = <level>-<stem>)."""
    lines = []
    lay = particle_layout(scene, objects)
    p0, g0 = lay["p0"], lay["g0"]
    po = go = 0
    for r in lay["recs"]:
        if place(scene, r) != "obs":
            continue
        text = r["path"].read_text(encoding="utf-8").replace("__TYPE__", f"{pfx}-{r['stem']}")
        if r.get("parts") or r.get("groups"):
            text = re.sub(r"__PART_(\d+)__", lambda m: str(p0 + po + int(m.group(1))), text)
            text = re.sub(r"__GROUP_(\d+)__", lambda m: str(g0 + go + int(m.group(1))), text)
            po += r.get("parts", 0)
            go += r.get("groups", 0)
        lines += [""] + text.rstrip("\n").split("\n")
    return lines


def particle_needs(recs):
    """(particle ids, group ids) the files define (their __PART_n__ / __GROUP_n__)."""
    return (sum(r.get("parts", 0) for r in recs), sum(r.get("groups", 0) for r in recs))


def shared_objects(scene, objects):
    """[.o] of the level's shared edited files (its .gd lists them after the actor code)."""
    return [f"lt-{r['stem']}.o" for r in used(scene, objects).values() if place(scene, r) == "shared"]


def ensure_shared(scene, objects):
    """Write the level's shared edited files (only when changed) and register
    them once in game.gp (goal-src after their actor's code)."""
    from .paths import _goal_src, _game_gp
    from .fileio import write_if_changed, patch
    from ..data import ETYPE_CODE
    lines = []
    for r in used(scene, objects).values():
        if place(scene, r) != "shared":
            continue
        text = r["path"].read_text(encoding="utf-8").replace("__TYPE__", f"lt-{r['stem']}")
        write_if_changed(_goal_src() / SHARED_DIR / f"lt-{r['stem']}.gc", text, ours=True)
        etypes = r["edits"] or [r.get("file_stem", r["stem"])]
        deps = ["process-drawable"] + [Path(o).stem for e in etypes for o in ETYPE_CODE.get(e, [])]
        deps = list(dict.fromkeys(deps + list(r.get("deps") or [])))
        lines.append(f'(goal-src "{SHARED_DIR}/lt-{r["stem"]}.gc" {" ".join(chr(34) + d + chr(34) for d in deps)}) {_TAG}')
    gp = _game_gp()
    if lines and gp.exists():
        # Dependencies can change when the database or custom header changes.
        # Replace our previous registration by source path, not by whole line:
        # appending a second goal-src for one output makes GOALC reject game.gp.
        from .fileio import rewrite

        def fn(text):
            for line in lines:
                source = line.split('"', 2)[1]
                pattern = re.compile(r'^[ \t]*\(goal-src "' + re.escape(source)
                                     + r'"[^\n]*\) ' + re.escape(_TAG) + r'[^\n]*$', re.M)
                matches = list(pattern.finditer(text))
                if matches:
                    first = matches[0].start()
                    text = pattern.sub(lambda m, line=line, first=first: line if m.start() == first else "", text)
            return text
        rewrite(gp, fn, f"Wrote {gp}")           # (under game.gp's lock; its own line ends / bytes kept)
        patch(gp, lines, '(group-list "all-code"', "shared edited actors")
