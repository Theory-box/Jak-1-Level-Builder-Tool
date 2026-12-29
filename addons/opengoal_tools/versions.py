# ---------------------------------------------------------------------------
# versions.py — OpenGOAL Level Tools
# Which Blender / OpenGOAL the user has, and which addon features it supports.
#
# OpenGOAL comes three ways:
#   release      a jak-project release (launcher / zip): version from gk --version
#   jak-project  a dev clone: git commit
#   mod-base     the modding fork (has engine/mods/mod-settings.gc): git commit
# FEATURES says per kind what a feature needs: a minimum release, a commit
# (the clone must contain it), False (never there) or True (always there).
# A "probe" (looks at the game source) wins over the version rules.
# ---------------------------------------------------------------------------
from __future__ import annotations

from .export.fileio import atomic_write, write_text_keep

import re
import subprocess
from pathlib import Path

import bpy

KINDS = {"release": "Release", "jak-project": "jak-project dev", "mod-base": "mod-base dev", "unknown": "Unknown"}

FEATURES = {
    "builtin_cameras": {
        "label": "Built-in cameras",
        "release": "0.3.4", "jak-project": True, "mod-base": True,
        "probe": "builtin_cameras",
    },
    "mod_base_spawn": {
        "label": "Boot straight into the spawn (mod-settings.gc)",
        "release": False, "jak-project": False, "mod-base": True,
        "probe": "mod_settings",
    },
    "custom_tasks": {
        "label": "Custom tasks (needs mod-base: its task code uses (game-task max))",
        "release": False, "jak-project": False, "mod-base": True,
        "probe": "task_max_enum",
    },
    "scale_override": {
        "label": "Scale any actor (scale-override, mod-base)",
        "release": False, "jak-project": False, "mod-base": True,
        "probe": "scale_override",
    },
    "time_of_day": {
        "label": "Time of day",
        "release": "0.3.8", "jak-project": "d04ac9d", "mod-base": "3a0aadf",
    },
}

_CACHE: dict = {}
_FAILED_AT: dict = {}          # key -> time a detection failed (tried again after _RETRY seconds)
_RETRY = 60.0


def clear_cache():
    _CACHE.clear()
    _FAILED_AT.clear()


def _failed(v):
    return v is None or (isinstance(v, dict) and v.get("kind") == "unknown" and not v.get("ran_gk"))


def _cached(key, fn):
    import time
    now = time.monotonic()
    if key in _FAILED_AT and now - _FAILED_AT[key] > _RETRY:
        _CACHE.pop(key, None)                # (a failure isn't kept until Re-check: paths set later are seen)
        del _FAILED_AT[key]
    if key not in _CACHE:
        try:
            _CACHE[key] = fn()
        except Exception:
            _CACHE[key] = None
        if _failed(_CACHE[key]):
            _FAILED_AT[key] = now
    return _CACHE[key]


def blender_version() -> tuple:
    return tuple(bpy.app.version)


def _vtuple(s) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", str(s))[:3])


def _git_root(start: Path):
    """The jak-project / mod-base clone the data folder is (or is right inside): not any git folder further
    up (a release unpacked inside a versioned project folder was taken for a dev build)."""
    for d in [start, start.parent]:
        if (d / ".git").exists() and ((d / "goal_src").is_dir() or (d / "decompiler").is_dir()):
            return d
    return None


def _git(root: Path, *args, timeout=5):
    """git in the clone (a result with returncode 127 and no output when git isn't installed)."""
    try:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=timeout,
                              encoding="utf-8", errors="replace",
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (FileNotFoundError, OSError):
        return subprocess.CompletedProcess(["git", *args], 127, "", "git not found")


def mod_settings_path() -> Path:
    from .paths_core import data
    return data() / "goal_src" / "jak1" / "engine" / "mods" / "mod-settings.gc"


_DCP_RE = re.compile(r'\(define\s+\*debug-continue-point\*\s+"([^"]*)"\)')


def debug_continue_point():
    """mod-base: the continue point the game boots into (mod-settings.gc), or None."""
    try:
        m = _DCP_RE.search(mod_settings_path().read_text(encoding="utf-8"))
    except OSError:
        return None
    return m.group(1) if m else None


def set_debug_continue_point(cp) -> bool:
    """Write cp into mod-settings.gc's *debug-continue-point* (mod-base boots
    there, no teleport). True when the file now holds cp."""
    p = mod_settings_path()
    try:
        raw = p.read_bytes()
    except OSError:
        return False
    try:
        txt = raw.decode("utf-8")
    except UnicodeDecodeError:
        return False
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", cp or ""):
        return False                                 # (a quote / backslash would break mod-settings.gc)
    m = _DCP_RE.search(txt)
    if not m:
        return False
    if m.group(1) != cp:
        txt = txt[:m.start(1)] + cp + txt[m.end(1):]
        atomic_write(p, txt.encode("utf-8"))
    return True


def modbase_spawn_on(scene) -> bool:
    """The "Boot into spawn (mod-base)" setting is on and this OpenGOAL has it."""
    return bool(getattr(scene.og_props, "og_modbase_spawn", True)) and feature_status("mod_base_spawn")[0] is True


def game_info() -> dict:
    """{"kind", "version" (release, e.g. "0.3.8"), "commit" (dev), "root"}."""
    from .paths_core import data, exe_root, EXE
    d, gk = data(), exe_root() / f"gk{EXE}"
    key = ("game", str(d), str(gk))

    def _detect():
        info = {"kind": "unknown", "version": None, "commit": None, "root": None}
        mod_base = mod_settings_path().exists()
        root = _git_root(d) if d.exists() else None
        if root is not None:
            info["kind"] = "mod-base" if mod_base else "jak-project"
            info["root"] = str(root)
            r = _git(root, "rev-parse", "--short", "HEAD")
            info["commit"] = r.stdout.strip() or None
            return info
        if mod_base:
            info["kind"] = "mod-base"
            return info
        if gk.exists():
            # the launcher keeps each release in a folder named after it (versions/official/v0.3.8):
            # read that first, no process started from a panel draw
            m = re.fullmatch(r"v?(\d+\.\d+\.\d+)", gk.parent.name)
            if m:
                info["kind"], info["version"] = "release", m.group(1)
                return info
            # (3 s at most: this can run from a panel draw, on the UI thread; not
            # retried every minute like other failures, only by Re-check)
            info["ran_gk"] = True
            try:
                r = subprocess.run([str(gk), "--version"], capture_output=True, text=True, timeout=3,
                                   encoding="utf-8", errors="replace",
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except (subprocess.SubprocessError, OSError):
                return info
            m = re.search(r"v(\d+\.\d+\.\d+)", (r.stdout or "") + (r.stderr or ""))
            if m:
                info["kind"], info["version"] = "release", m.group(1)
        return info
    info = _cached(key, _detect) or {"kind": "unknown", "version": None, "commit": None, "root": None}
    ov, rel = _override()
    if ov != "AUTO":
        # the user's choice; a dev build's git clone is still used for commit checks
        info = {"kind": ov, "version": rel if ov == "release" else None,
                "commit": info["commit"] if info["kind"] == ov else None,
                "root": info["root"] if info["kind"] == ov else None, "override": True}
    return info


def _override():
    """(Preferences "OpenGOAL version" override, its release) or ("AUTO", "")."""
    from .paths_core import pref
    return pref("version_override", "AUTO"), (pref("version_override_release", "") or "").strip()


def game_label() -> str:
    g = game_info()
    extra = f" v{g['version']}" if g["version"] else (f" @ {g['commit']}" if g["commit"] else "")
    return KINDS[g["kind"]] + extra + (" (set by hand)" if g.get("override") else "")


def _has_commit(root, commit):
    """True / False when the clone contains commit; None if git can't tell."""
    def _q():
        r = _git(root, "merge-base", "--is-ancestor", commit, "HEAD")
        return {0: True, 1: False}.get(r.returncode)
    return _cached(("commit", root, commit), _q)


# build-actor's bone shift: jak-project #4371 (v0.3.6) made convert_per_vertex_data (common/util/gltf_util.cpp)
# add 1 to a vertex's glTF joint instead of 2, so every skinned vertex follows the bone one index lower; #4492
# (commit ef0f1af, release 0.4.0, merged into mod-base too) fixed it.
BONE_SHIFT_RELEASES = ("0.3.6", "0.4.0")          # [first with the bug, first with the fix)
BONE_SHIFT_FIX_COMMIT = "ef0f1af"
_BONE_SHIFT_LINE = "joints[src] + 1;"             # the buggy line (v0.3.5 and older: "+ 2")


def _bone_shift_source(g):
    """A dev / mod-base folder's common/util/gltf_util.cpp, or None."""
    from .paths_core import data
    dirs = [Path(g["root"])] if g.get("root") else []
    try:
        d = data()
        dirs += [d, d.parent]
    except Exception:
        pass
    for d in dirs:
        p = d / "common" / "util" / "gltf_util.cpp"
        if p.is_file():
            return p
    return None


def bone_shift_bug():
    """Does this OpenGOAL's build-actor draw skinned vertices with the bone one index lower? True / False, None
    when it can't tell. Releases: by version (0.3.6 up to 0.4.0). Dev / mod-base: the clone has commit ef0f1af
    -> False; else its source: gltf_util.cpp still has the "+ 1" line -> True (an old one with "+ 2" -> False)."""
    g = game_info()
    if g["kind"] == "unknown":
        return None
    if g["kind"] == "release":
        if not g["version"]:
            return None
        v = (_vtuple(g["version"]) + (0, 0, 0))[:3]
        lo, hi = (_vtuple(x) for x in BONE_SHIFT_RELEASES)
        return lo <= v < hi
    if g.get("root") and _has_commit(g["root"], BONE_SHIFT_FIX_COMMIT) is True:
        return False
    p = _bone_shift_source(g)
    if p is None:
        return None
    try:
        mt = p.stat().st_mtime_ns
    except OSError:
        return None
    return _cached(("probe", "bone_shift", str(p), mt),
                   lambda: _BONE_SHIFT_LINE in p.read_text(encoding="utf-8", errors="replace"))


def _probe(name):
    # with the version set by hand, a probe whose file is missing can't tell
    # (None: the override's version rules decide) instead of saying "no"
    by_hand = _override()[0] != "AUTO"
    if name == "builtin_cameras":
        from .export.scene import builtin_cameras_supported
        ok = builtin_cameras_supported()
        if not ok and by_hand:
            from .export.paths import _goal_src
            if not (_goal_src() / "engine" / "entity" / "entity-h.gc").exists():
                return None
        return ok
    if name == "mod_settings":
        if mod_settings_path().exists():
            return True
        return None if by_hand else False
    files = {"task_max_enum": (("engine", "game", "game-info.gc"), "(the int (game-task max))"),
             # (mod-base: process-drawable-from-entity! scales any actor with this lump)
             "scale_override": (("engine", "entity", "entity.gc"), "'scale-override")}
    if name in files:
        from .paths_core import data
        parts, text = files[name]
        p = data() / "goal_src" / "jak1" / Path(*parts)
        try:
            mt = p.stat().st_mtime_ns          # read again only when the file changed
        except OSError:
            return None
        return _cached(("probe", name, str(p), mt),
                       lambda: text in p.read_text(encoding="utf-8", errors="replace"))
    return None


def feature_status(key) -> tuple:
    """(available, reason): available is True, False or None (can't tell)."""
    f = FEATURES[key]
    if f.get("blender") and blender_version() < tuple(f["blender"]):
        return False, f"needs Blender {'.'.join(map(str, f['blender']))}+"
    if f.get("probe"):
        ok = _probe(f["probe"])
        if ok is not None:
            return ok, ("found in this OpenGOAL's game code" if ok else _need_text(f))
    g = game_info()
    need = f.get(g["kind"])
    if g["kind"] == "unknown":
        return None, "OpenGOAL version not detected (set the paths in Developer Tools)"
    if need is True:
        return True, ""
    if need is False or need is None:
        return False, f"not available on {KINDS[g['kind']]}"
    if g["kind"] == "release":
        if not g["version"]:
            return None, "release version not set"
        ok = _vtuple(g["version"]) >= _vtuple(need)
        return ok, ("" if ok else f"needs release v{need}+ (you have v{g['version']}): update OpenGOAL")
    if not g["root"]:
        if g.get("override"):
            return True, ""                     # set by hand: taken as up to date
        return None, f"needs {KINDS[g['kind']]} from commit {need} or later; can't check without git: keep it up to date"
    ok = _has_commit(g["root"], need)
    if ok is None:
        return None, f"needs commit {need}; git couldn't check it: pull the latest {KINDS[g['kind']]}"
    return ok, ("" if ok else f"needs commit {need} or later: pull the latest {KINDS[g['kind']]}")


def _need_text(f):
    parts = []
    if isinstance(f.get("release"), str):
        parts.append(f"release v{f['release']}+")
    for k in ("jak-project", "mod-base"):
        if f.get(k) is True:
            parts.append(KINDS[k])
        elif isinstance(f.get(k), str):
            parts.append(f"{KINDS[k]} from {f[k]}")
    return "needs " + " or ".join(parts) if parts else "not available"


def feature_available(key) -> bool:
    """Treats "can't tell" as available (the user is expected to be up to date)."""
    return feature_status(key)[0] is not False


def draw_feature_note(layout, key):
    """A warning line under a feature's UI when this setup doesn't support it."""
    ok, why = feature_status(key)
    if ok is False:
        layout.label(text=f"{FEATURES[key]['label']}: {why}", icon="ERROR")
    elif ok is None:
        layout.label(text=why, icon="QUESTION")


def draw_versions(layout):
    box = layout.box()
    box.label(text=f"Blender {bpy.app.version_string}", icon="BLENDER")
    box.label(text=f"OpenGOAL: {game_label()}", icon="CONSOLE")
    col = box.column(align=True)
    for key, f in FEATURES.items():
        ok, why = feature_status(key)
        icon = "CHECKMARK" if ok else ("QUESTION" if ok is None else "X")
        col.label(text=f["label"], icon=icon)
        if why and ok is not True:
            sub = col.row(); sub.scale_y = 0.7
            sub.label(text="      " + why)
    box.operator("og.recheck_versions", icon="FILE_REFRESH")
    from .paths_core import prefs
    p = prefs()
    if p is None:
        return
    row = box.row(align=True)
    row.prop(p, "version_override", text="Overwrite")
    if p.version_override == "release":
        row.prop(p, "version_override_release", text="v")


class OG_OT_RecheckVersions(bpy.types.Operator):
    """Detect the OpenGOAL version again (after updating or changing paths)"""
    bl_idname = "og.recheck_versions"
    bl_label  = "Re-check Versions"

    def execute(self, ctx):
        clear_cache()
        self.report({"INFO"}, f"OpenGOAL: {game_label()}")
        return {"FINISHED"}


CLASSES = (OG_OT_RecheckVersions,)
