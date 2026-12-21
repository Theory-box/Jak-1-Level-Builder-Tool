"""Custom levels near the base game's load boundaries.

Jak crossing one of the game's own load boundaries runs its commands (load / display another vanilla level,
change the checkpoint ...): a custom level placed over or next to one can swap to village1 / beach and crash. The
vanilla boundaries are read from the install's load-boundary-data.gc (without the add-on's
";; ===== OG CUSTOM BOUNDARIES" blocks of the custom levels), cached by the file's path + mtime; no file: no check.

Warned (Level Audit, the level's soft warning, Warning Settings type "vanilla_lb"):
- a checkpoint within NEAR m (horizontally) of a boundary whose height range (bot - NEAR .. top + NEAR) holds it;
- the level's bounding sphere (the one the export writes: level_settings.level_bsphere) touched / crossed by a
  boundary wall, or within NEAR m of its surface. No checkpoints and no linked sphere: no sphere check (the
  export's fallback sphere is 40 km).
"""
from __future__ import annotations

import math
import time

WARNING_TYPE = "vanilla_lb"
NEAR = 50.0                     # metres
_M = 4096.0
_MARK = ";; ===== OG CUSTOM"


def path():
    from .export.paths import _load_boundary_data
    return _load_boundary_data()


# ── parsing ─────────────────────────────────────────────────────────────────

def _f(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _cmd(form):
    """(cmd args ...) -> ("load beach village1", [levels]); None for none / invalid."""
    if not isinstance(form, list) or not form or not isinstance(form[0], str):
        return None
    c = form[0]
    args = [a.strip('"') for a in form[1:] if isinstance(a, str) and a not in ("#f", "#t")]
    if c in ("invalid", "none"):
        return None
    levels = []
    if c == "load":
        levels = args[:2]
    elif c in ("display", "force-vis"):
        levels = args[:1]
    return " ".join([c] + args), levels


def parse_text(text):
    """[boundary dict] of load-boundary-data.gc text: the static-load-boundary forms outside the add-on's
    custom levels' blocks, before any other ";; ===== OG CUSTOM" marker (a block missing its end line: the
    rest is a custom level's)."""
    from .goal_import import read_sexprs, _walk, _LB_BLOCK
    text = _LB_BLOCK.sub("", text)
    i = text.find(_MARK)
    if i >= 0:
        text = text[:i]
    out = []
    for top in read_sexprs(text):
        for f in _walk(top):
            if not (isinstance(f, list) and f and f[0] == "static-load-boundary"):
                continue
            kv, j = {}, 1
            while j < len(f):
                k = f[j]
                if isinstance(k, str) and k.startswith(":") and j + 1 < len(f):
                    kv[k[1:]] = f[j + 1]
                    j += 2
                else:
                    j += 1
            raw = [_f(v) for v in kv.get("points") or () if isinstance(v, str)]
            pts = [(raw[k] / _M, raw[k + 1] / _M) for k in range(0, len(raw) - 1, 2)]
            if len(pts) < 2:
                continue
            flags = [x for x in kv.get("flags") or () if isinstance(x, str)] if isinstance(kv.get("flags"), list) else []
            cmds, levels = [], []
            for d in ("fwd", "bwd"):
                c = _cmd(kv.get(d))
                if c:
                    cmds.append(f"{d} {c[0]}")
                    levels += [l for l in c[1] if l not in levels]
            closed = "closed" in flags
            segs = list(zip(pts, pts[1:])) + ([(pts[-1], pts[0])] if closed and len(pts) > 2 else [])
            xs, zs = [p[0] for p in pts], [p[1] for p in pts]
            out.append({"index": len(out), "points": pts, "segs": segs, "closed": closed, "flags": flags,
                        "top": _f(kv.get("top"), 128.0 * _M) / _M, "bot": _f(kv.get("bot"), -128.0 * _M) / _M,
                        "cmds": cmds, "levels": levels, "box": (min(xs), max(xs), min(zs), max(zs))})
    return out


_PARSED: dict = {}
_FILE = {"path": None, "t": -1e9, "key": None}


def _file_key():
    """(path, mtime) of load-boundary-data.gc, None when missing (stat again after 2 s or another path)."""
    try:
        p = path()
    except Exception:
        return None
    now = time.monotonic()
    if _FILE["path"] != str(p) or now - _FILE["t"] > 2.0:
        try:
            key = (str(p), p.stat().st_mtime_ns)
        except OSError:
            key = None
        _FILE.update(path=str(p), t=now, key=key)
    return _FILE["key"]


def boundaries(key=None):
    """The vanilla boundaries ([] without the file), parsed once per file version."""
    key = key or _file_key()
    if key is None:
        return []
    if _PARSED.get("key") != key:
        try:
            with open(key[0], encoding="utf-8", errors="replace") as fh:
                v = parse_text(fh.read())
        except OSError:
            v = []
        _PARSED.update(key=key, v=v)
    return _PARSED["v"]


def describe(b):
    """"beach/village1: fwd load beach village1" (the levels its commands name, then the commands)."""
    c = "; ".join(b["cmds"]) or "no commands"
    return f"{'/'.join(b['levels'])}: {c}" if b["levels"] else c


# ── geometry (game metres, XZ plane) ────────────────────────────────────────

def _seg_dist(px, pz, a, b):
    """(distance, closest point) from (px, pz) to segment a-b."""
    ax, az = a
    dx, dz = b[0] - ax, b[1] - az
    L = dx * dx + dz * dz
    t = 0.0 if L <= 0.0 else max(0.0, min(1.0, ((px - ax) * dx + (pz - az) * dz) / L))
    cx, cz = ax + t * dx, az + t * dz
    return math.hypot(px - cx, pz - cz), (cx, cz)


def xz_distance(b, px, pz, limit=math.inf):
    """(distance, closest point) from (px, pz) to boundary b's footprint; (inf, None) when its box is farther
    than limit."""
    x0, x1, z0, z1 = b["box"]
    if max(x0 - px, px - x1, z0 - pz, pz - z1, 0.0) > limit:
        return math.inf, None
    best = (math.inf, None)
    for a, c in b["segs"]:
        d = _seg_dist(px, pz, a, c)
        if d[0] < best[0]:
            best = d
    return best


def nearest_to_point(bs, p, near=NEAR):
    """(distance, boundary, closest point) of the boundary nearest to game point p (x, y, z) within near metres
    whose height range (bot - near .. top + near) holds p; None when none."""
    best = None
    for b in bs:
        if not (b["bot"] - near <= p[1] <= b["top"] + near):
            continue
        d, q = xz_distance(b, p[0], p[2], near)
        if d <= near and (best is None or d < best[0]):
            best = (d, b, q)
    return best


def near_sphere(bs, sp, near=NEAR):
    """[(distance to the sphere surface (<= 0: touching / crossing), boundary, closest point)] of the boundary walls
    within near metres of the sphere sp (x, y, z, r), nearest first (3D distance from the centre to the wall:
    footprint distance + height outside bot .. top)."""
    cx, cy, cz, r = sp
    out = []
    for b in bs:
        dy = max(0.0, b["bot"] - cy, cy - b["top"])
        if dy > r + near:
            continue
        d, q = xz_distance(b, cx, cz, r + near)
        if q is None:
            continue
        s = math.hypot(d, dy) - r
        if s <= near:
            out.append((s, b, q))
    out.sort(key=lambda e: e[0])
    return out


# ── the level ───────────────────────────────────────────────────────────────

def checkpoint_names(objs):
    return [o.name for o in objs if o.type == "EMPTY" and o.name.startswith("CHECKPOINT_")
            and not o.name.endswith("_CAM")]


def _where(q):
    return f"Blender X {q[0]:.0f}, Y {-q[1]:.0f}"


_MEMO = {"key": None, "v": []}


def warnings(scene, names=None):
    """(key, [{"label", "obj"}]) for the active level (not filtered by Warning Settings). names: its CHECKPOINT_
    empties (None: looked up). Recomputed only when the checkpoints / the sphere / the file change."""
    from .collections import _active_level_col, _level_objects
    from . import level_settings as _ls
    col = _active_level_col(scene)
    fkey = _file_key()
    if col is None or fkey is None:
        return None, []
    if names is None:
        names = checkpoint_names(_level_objects(scene, col))
    cps = []
    for n in names:
        o = scene.objects.get(n)
        if o is not None:
            t = o.matrix_world.translation
            cps.append((n, (t.x, t.z, -t.y)))
    linked = _ls.bsphere_linked(_ls.settings(col))
    key = (fkey, col.name, tuple((n, tuple(round(v, 2) for v in p)) for n, p in cps),
           tuple(round(v, 2) for v in linked) if linked else None)
    if _MEMO["key"] == key:
        return key, _MEMO["v"]
    bs = boundaries(fkey)
    out = []
    for n, p in cps:
        hit = nearest_to_point(bs, p)
        if hit:
            d, b, q = hit
            out.append({"obj": n, "label": f"Checkpoint '{n}' is {d:.0f} m from a base-game load boundary "
                                           f"({describe(b)}; at {_where(q)}): crossing it in game runs its commands"})
    sp = _ls.level_bsphere([p for _n, p in cps], _ls.settings(col))
    if sp is not None:
        hits = near_sphere(bs, sp)
        if hits:
            s, b, q = hits[0]
            more = f" (+{len(hits) - 1} more)" if len(hits) > 1 else ""
            what = ("touches / crosses the level's bounding sphere" if s <= 0
                    else f"is {s:.0f} m from the level's bounding sphere")
            out.append({"obj": None, "label": f"A base-game load boundary ({describe(b)}; at {_where(q)}) {what} "
                                              f"(radius {sp[3]:.0f} m){more}: Jak crossing it runs its commands"})
    _MEMO.update(key=key, v=out)
    return key, out


def level_warnings(scene, names=None):
    """(key, items) like warnings(); no items when Warning Settings ignores the type."""
    from .required import ignored
    if ignored(scene, WARNING_TYPE):
        return ("ignored",), []
    return warnings(scene, names)
