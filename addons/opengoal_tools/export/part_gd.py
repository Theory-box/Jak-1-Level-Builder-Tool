"""Particle part files (.o) a level's .gd lists that another level of the project loads too.

A part file's defparts fill *part-id-table* slots with launchers in the heap of the level whose DGO loaded it. When a
second level's DGO lists the same file (another level's own <level>-part.o, a .blend part file lt-part-<file>.o, any
-part.o another level's .gd lists), the slots are filled again from the second level's heap; when that level unloads
while the first stays loaded, they point into freed memory: a crash in sp-relaunch-particle-3d / sp-init-fields!
(e.g. energy-bay listing crescent-t-part.o while crescent-t, always loaded with it, loads its own copy).

Warned (export log WARNING, Level Audit, the level's soft warning, Warning Settings type "part_gd") on the level of this
.blend listing a file that isn't its own: not its own part file, not one of its "with its levels" files (two levels
using one of those: particles_export.shared_file_warnings). Fix: add the file to the level's Always Include ignore_gd
(Add to ignore) when the other level is always loaded with it, or put it in Always loaded / GAME.CGO. Files in GAME.CGO
are never a problem; a code file both levels' code lists have and that shared_code already warns about isn't warned
twice. Vanilla part files only vanilla levels load aren't this check's business: only the project's levels count.

The other levels' .gd lists: this .blend's levels live (shared_code.code_objects + their own part files), the other
.blends' (og-project.jsonc) from their .gd on disk (custom_assets/jak1/levels/<name>/*.gd, cached by mtime) and their
record's "code". Computed at export / audit / the first soft-warning check after a file load (check()); the soft
warning reads the last result, without what the level's ignore_gd now leaves out (live).
"""
from __future__ import annotations

WARNING_TYPE = "part_gd"
_RES: dict = {}          # scene name -> {level: [{"file", "others", "label"}]} (the last check)
_GDF: dict = {}          # .gd path -> ((path, mtime), frozenset of files)


def is_part_file(f):
    """A particle part file name: <x>-part.o, or lt-part-<file>.o (not the add-on's own lt-part-rotate / edited
    lt-part-spawner-rot: GAME.CGO / shared code)."""
    if not isinstance(f, str) or not f.endswith(".o"):
        return False
    s = f[:-2]
    if s.startswith("lt-part-"):
        from .particles_export import RESERVED_FILES
        if s[len("lt-part-"):] in RESERVED_FILES:
            return False
        try:
            from .shared_code import is_shared_edited
            return not is_shared_edited(f)
        except Exception:
            return True
    return s.endswith("-part")


def level_parts(scene, col, code=None):
    """(listed, own, code) of a level of this .blend: the part files its .gd lists (set), its own of them (its level
    part file, its "with its levels" files), its code list (code: shared_code's when already known)."""
    from ..collections import _level_objects, level_name
    from . import particles_export as PE
    from .paths import part_stem
    from .includes import ignored_gd
    ln = level_name(col)
    own = set()
    try:
        if len(getattr(scene, "og_part_groups", ())):
            own.update(f"{PE.stem(f)}.o" for f in PE.level_files(scene, _level_objects(scene, col)))
    except Exception:
        pass
    try:
        if PE.level_part_written(ln, col):
            own.add(f"{part_stem(ln, col)}.o")
    except Exception:
        pass
    if code is None:
        from .shared_code import code_objects
        code = code_objects(scene, col)
    from .includes import col_data
    ig = ignored_gd(col)
    own = {f for f in own if f not in ig}
    inc = [f for f in col_data(col)["gd"] if f.endswith(".o")]   # (lt-part-<file>.o: not in the code list)
    listed = {f for f in list(code) + inc if f not in ig and is_part_file(f)} | own
    return listed, own, set(code)


def _disk_files(ln):
    """The files a level's .gd on disk lists (commented lines left out), cached by mtime."""
    from .paths import _ldir
    from .shared_code import _O_RE
    out = set()
    try:
        d = _ldir(ln)
        gds = sorted(d.glob("*.gd")) if d.is_dir() else []
    except Exception:
        return out
    for p in gds:
        try:
            key = (str(p), p.stat().st_mtime_ns)
        except OSError:
            continue
        hit = _GDF.get(str(p))
        if hit is None or hit[0] != key:
            try:
                txt = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            hit = (key, frozenset(m for l in txt.splitlines() for m in _O_RE.findall(l.split(";", 1)[0])))
            _GDF[str(p)] = hit
        out |= hit[1]
    return out


def message(ln, f, who, own_of):
    w = ", ".join(who)
    own = f" ({', '.join(own_of)}'s own part file)" if own_of else ""
    return (f"Level {ln}'s .gd lists part file {f}, which level{'s' if len(who) > 1 else ''} {w} also load"
            f"{'' if len(who) > 1 else 's'}{own}: when both are loaded, its particles are defined twice and freed with "
            f"the first to unload (crash in sp-relaunch-particle-3d). If {w} {'are' if len(who) > 1 else 'is'} always "
            f"loaded with {ln}, add {f} to {ln}'s Always Include ignore_gd (Add to ignore); else put the file in "
            f"Always loaded / GAME.CGO.")


def warnings(scene, data=None, codes=None):
    """{level of this .blend: [{"file", "others", "label"}]}. codes: {level: code list} when known (the export's)."""
    from ..collections import _all_level_collections, level_name
    from .shared_code import game_cgo
    cols = {level_name(c): c for c in _all_level_collections(scene)}
    codes = codes or {}
    lists, owns, code = {}, {}, {}
    for ln, c in cols.items():
        lists[ln], owns[ln], code[ln] = level_parts(scene, c, codes.get(ln))
    try:
        from ..project_file import others
        oth = others(scene, data)
    except Exception:
        oth = {}
    for sec in oth.values():
        for ln, r in ((sec or {}).get("levels") or {}).items():
            if ln in lists or not isinstance(r, dict):
                continue
            rc = {f for f in (r.get("code") or []) if isinstance(f, str)}
            fs = rc | _disk_files(ln)
            lists[ln] = {f for f in fs if is_part_file(f)}
            owns[ln] = {f for f in lists[ln] if f == f"{ln}-part.o"}
            code[ln] = rc
    cgo = game_cgo()
    out, sc_pairs = {}, None
    for ln in cols:
        for f in sorted(lists[ln] - owns[ln]):
            if f in cgo:
                continue
            who = sorted(o for o in lists if o != ln and f in lists[o])
            if who and f in code[ln] and any(f in code.get(o, ()) for o in who):
                if sc_pairs is None:                 # (shared_code warns for a code file both code lists have)
                    try:
                        from .shared_code import warnings as _scw
                        sc_pairs = {(frozenset((a, b)), x) for a, b, fs, _t in _scw(scene, data, None) for x in fs}
                    except Exception:
                        sc_pairs = set()
                who = [o for o in who if (frozenset((ln, o)), f) not in sc_pairs]
            if who:
                own_of = [o for o in who if f in owns.get(o, ())]
                out.setdefault(ln, []).append({"file": f, "others": who, "label": message(ln, f, who, own_of)})
    return out


def check(scene, data=None, codes=None):
    """warnings(), kept for the soft warnings (level_items)."""
    try:
        v = warnings(scene, data, codes)
    except Exception as e:
        print(f"[OpenGOAL] part files not checked: {e}")
        v = {}
    _RES[scene.name] = v
    return v


def level_items(scene, col):
    """The last check's warnings of a level (the first call after a file load / undo checks), without the files its
    ignore_gd now leaves out."""
    from ..collections import level_name
    from .includes import ignored_gd
    if col is None:
        return []
    v = _RES.get(scene.name)
    if v is None:
        v = check(scene)
    ig = ignored_gd(col)
    return [m for m in v.get(level_name(col), ()) if m["file"] not in ig]


def clear(*_a):
    _RES.clear()
