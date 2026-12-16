"""Particle commands a level uses whose code it doesn't load (Level Audit, export log: a warning, not blocking).

A launcher's :func / :birth-func 'x (defpart) names a function. When neither the level's own loaded code nor GAME.CGO
/ the engine / the kernel defines x but another level's code file does (crystal-ca's crystalc-part.gc uses
'birth-func-random-rot, defined in citadel-part.o, which open-mines loads), the level works alone (x unbound: the
particle runs without it). Once a level loading that file was loaded and unloaded, x points at freed code: the
launcher takes it and the game crashes when the particle spawns. The add-on's particle export copies such commands
into the written file under their own names (particles_export: <file>-<command>): its files give no warning.

A level's loaded code (level_code): the code files its DGO loads, as the export writes them (shared_code's code list:
the actors' code, Always Include .o, the custom actors' files; this .blend's "with its levels" part files; the level's
own <level>-obs / -part / -nav files), without what its Always Include ignores (ignore_gd). Each .o's source: the
level's folder, the Always Include goal_src lines, game.gp's (goal-src ...) lines, else the goal_src/jak1 file of
that name.

Definitions (defun / defbehavior / define / define-perm): an index of goal_src/jak1 (every .gc but /old/ folders),
built the first time a level uses a command its own files don't define, then kept for the session. A file is read
again when its mtime changes: looked at for the files a check uses (the level's, the commands' defining files), and
for every file (a directory walk, no reading) when game.gp changes or a level's file isn't in the index.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

_DEF_RE = re.compile(r"^[ \t]*\((?:defun|defbehavior|define|define-perm|defun-debug)\s+([^\s()]+)", re.M)
_GP_RE = re.compile(r'\(goal-src\s+"([^"]+\.gc)"')
_NOT_CMD = {"none", "#f", "#t", "nothing"}

# the definition index: {"root", "files": {rel: mtime}, "defs": {rel: frozenset}, "by_name": {name: set(rel)},
# "by_stem": {stem: [rel]}, "full": built, "gp": game.gp mtime, "gp_map": {stem: rel}}
_IX: dict = {"root": None}
_FILE: dict = {}        # rel -> (mtime, defs, cmds): the files a check read (cmds: [(command, kind)])
_RES: dict = {}         # level -> (key, result)


def _root():
    from .paths import _goal_src
    return _goal_src()


def _reset(root):
    _IX.clear()
    _IX.update(root=str(root), files={}, defs={}, by_name={}, listing=None, by_stem={}, full=False, gp=None,
               gp_map={}, listed=None)
    _FILE.clear()
    _RES.clear()


def _mtime(p):
    try:
        return p.stat().st_mtime_ns
    except OSError:
        return None


def _read(p):
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _set_defs(rel, names):
    old = _IX["defs"].get(rel, ())
    for n in old:
        s = _IX["by_name"].get(n)
        if s is not None:
            s.discard(rel)
            if not s:
                del _IX["by_name"][n]
    if names is None:
        _IX["defs"].pop(rel, None)
        return
    _IX["defs"][rel] = names
    for n in names:
        _IX["by_name"].setdefault(n, set()).add(rel)


def _walk(root):
    """{rel: mtime} of every .gc under goal_src/jak1 (/old/ folders left out)."""
    out = {}
    stack = [root]
    while stack:
        d = stack.pop()
        try:
            it = os.scandir(d)
        except OSError:
            continue
        with it:
            for e in it:
                try:
                    if e.is_dir(follow_symlinks=False):
                        if e.name != "old":
                            stack.append(e.path)
                    elif e.name.endswith(".gc"):
                        out[Path(e.path).relative_to(root).as_posix()] = e.stat().st_mtime_ns
                except OSError:
                    pass
    return out


def _list(root):
    """Walk goal_src (names + mtimes, nothing read); the index (when built) follows: new / changed files read
    again, gone ones dropped."""
    import time
    now = _walk(root)
    st = {}
    for rel in now:
        st.setdefault(Path(rel).stem, []).append(rel)
    _IX["listing"], _IX["by_stem"] = now, st
    _IX["listed"] = time.monotonic()
    if _IX["full"]:
        _sync(root)


def _sync(root):
    files = _IX["files"]
    now = _IX["listing"]
    for rel in [r for r in files if r not in now]:
        del files[rel]
        _set_defs(rel, None)
    for rel, m in now.items():
        if files.get(rel) != m:
            txt = _read(root / rel)
            files[rel] = m
            _set_defs(rel, frozenset(_DEF_RE.findall(txt)) if txt is not None else frozenset())


def _index(root):
    """The definition index of every goal_src file (built once: then only what changes is read)."""
    if _IX["listing"] is None:
        _list(root)
    if not _IX["full"]:
        _sync(root)
        _IX["full"] = True


def _refresh(root, rels):
    """The index entries of these files follow their mtimes."""
    files = _IX["files"]
    for rel in rels:
        m = _mtime(root / rel)
        if m is None:
            if rel in files:
                del files[rel]
                _set_defs(rel, None)
        elif files.get(rel) != m:
            txt = _read(root / rel)
            files[rel] = m
            _set_defs(rel, frozenset(_DEF_RE.findall(txt)) if txt is not None else frozenset())


def _gp_map(root):
    """{stem: rel} of game.gp's (goal-src "x.gc" ...) lines; a changed game.gp walks goal_src again (new files of
    the add-on / the user)."""
    gp = root / "game.gp"
    m = _mtime(gp)
    if m != _IX["gp"]:
        txt = _read(gp) or ""
        _IX["gp_map"] = {Path(r).stem: r for r in _GP_RE.findall(txt)}
        if _IX["listing"] is not None:
            _list(root)
        _IX["gp"] = m
    return _IX["gp_map"]


def _file(root, rel):
    """(defs, [(command, kind)]) of a goal_src file, cached by its mtime; None when it can't be read."""
    m = _mtime(root / rel)
    if m is None:
        return None
    hit = _FILE.get(rel)
    if hit is not None and hit[0] == m:
        return hit[1], hit[2]
    txt = _read(root / rel)
    if txt is None:
        return None
    defs = frozenset(_DEF_RE.findall(txt))
    cmds = []
    if "(defpart" in txt:
        from ..particles_lib import parse_text
        try:
            parts, _g = parse_text(txt, rel)
        except Exception:
            parts = {}
        for pr in parts.values():
            for s in pr["specs"]:
                if s[0] in ("func", "birth-func") and len(s) > 1:
                    v = s[1][1] if isinstance(s[1], list) and s[1][:1] == ["quote"] and len(s[1]) > 1 else s[1]
                    if isinstance(v, str) and v not in _NOT_CMD and not v[:1].isdigit() and (v, s[0]) not in cmds:
                        cmds.append((v, s[0]))
    _FILE[rel] = (m, defs, cmds)
    return defs, cmds


# ── a level's code ───────────────────────────────────────────────────────────

def level_code(scene, col, code=None):
    """[.o] the level's DGO loads (code: shared_code's list when already known: the export's)."""
    from ..collections import _level_objects, level_name
    from .shared_code import code_objects
    from .particles_export import gd_objects
    from .includes import ignored_gd
    from .paths import obs_stem
    ln = level_name(col)
    out = list(code) if code is not None else list(code_objects(scene, col))
    try:
        part = gd_objects(scene, _level_objects(scene, col), name=ln)
    except Exception:
        part = []
    own = [f"{ln}-nav.o"] + part + [f"{obs_stem(ln, col)}.o"]
    for f in own:
        if f not in out:
            out.append(f)
    ig = ignored_gd(col)
    return [f for f in out if f not in ig]


def _sources(root, col, ln, files):
    """{.o: rel .gc} of the level's code files (the ones whose source is found)."""
    from .includes import col_data
    gp = _gp_map(root)
    inc = {Path(p).stem: p for p, _d in col_data(col)["goal_src"]}
    out = {}
    walked = False
    for f in files:
        s = f[:-2]
        cand = [f"levels/{ln}/{s}.gc", inc.get(s), gp.get(s)]
        rel = next((r for r in cand if r and (root / r).is_file()), None)
        if rel is None:
            if _IX["listing"] is None or (s not in _IX["by_stem"] and not walked):
                _list(root)
                walked = True
            rels = _IX["by_stem"].get(s) or []
            rel = sorted(rels, key=lambda r: (not r.startswith("levels/"), r))[0] if rels else None
        if rel:
            out[f] = rel
    return out


def _always(rel, cgo):
    """A file always loaded: the kernel, the engine, GAME.CGO (the database's game_gd_files + the install's game.gd:
    the add-on's GAME.CGO files too)."""
    return rel.startswith(("kernel/", "engine/")) or f"{Path(rel).stem}.o" in cgo


def check(scene, col, code=None):
    """[{"cmd", "kind", "files": [rel using it], "defined": [rel], "soft": bool, "text"}] of a level: commands its
    particles use that no file it loads (nor GAME.CGO / the engine / the kernel) defines. Cached by the files' mtimes."""
    from ..collections import level_name
    from .shared_code import game_cgo
    from .level_tools import ADDON_COMMANDS
    root = _root()
    if _IX.get("root") != str(root):
        _reset(root)
    ln = level_name(col)
    files = level_code(scene, col, code)
    srcs = _sources(root, col, ln, files)
    rels = list(dict.fromkeys(srcs.values()))
    own, uses = set(), {}
    for rel in rels:
        r = _file(root, rel)
        if r is None:
            continue
        own |= r[0]
        for c, kind in r[1]:
            uses.setdefault(c, [kind, []])[1].append(rel)
    todo = {c: v for c, v in uses.items() if c not in own and c not in ADDON_COMMANDS}
    if not todo:
        return []
    _index(root)
    cgo = game_cgo()
    key = (tuple((r, _FILE.get(r, (None,))[0]) for r in rels), frozenset(cgo))
    defined = {}
    for c in todo:
        d = sorted(_IX["by_name"].get(c, ()))
        _refresh(root, d)                          # (a defining file changed: read again)
        defined[c] = sorted(_IX["by_name"].get(c, ()))
    import time
    if any(not d for d in defined.values()) and time.monotonic() - (_IX.get("listed") or -1e9) > 5.0:
        # (defined nowhere: a file added since the last listing may define it; walked again at most every 5 s)
        _list(root)
        for c in todo:
            defined[c] = sorted(_IX["by_name"].get(c, ()))
    key += (tuple((c, tuple(d), tuple(_IX["files"].get(r) for r in d)) for c, d in sorted(defined.items())),)
    hit = _RES.get(ln)
    if hit is not None and hit[0] == key:
        return hit[1]
    out = []
    for c, (kind, using) in sorted(todo.items()):
        d = defined[c]
        if any(_always(r, cgo) for r in d):
            continue
        where = ", ".join(using)
        if d:
            text = (f"Level {ln}'s particles use '{c}' (in {where}), defined only in {' / '.join(d)}, which this "
                    f"level doesn't load: if a level that loads it was loaded before, the game crashes when the "
                    f"particle spawns. Copy the function into this level's file under its own name (or load "
                    f"{Path(d[0]).stem}.o with the level).")
        else:
            text = f"Level {ln}'s particles use '{c}' (in {where}), not defined anywhere: the particle runs without it."
        out.append({"cmd": c, "kind": kind, "files": using, "defined": d, "soft": not d, "text": text})
    _RES[ln] = (key, out)
    return out


def level_check(scene, name, code=None):
    """check() of the level of this .blend named name ([] when there is none)."""
    from ..collections import _all_level_collections, level_name
    col = next((c for c in _all_level_collections(scene) if level_name(c) == name), None)
    return check(scene, col, code) if col is not None else []
