"""Object Controls > Custom Lump Tools: the custom lumps (og_lump_rows: key /
type / value) of every selected actor at once.

- Add: a custom lump on every selected actor (an actor that already has one
  with that name gets the new type / value)
- Edit: one lump (by name) on every selected actor: new name, type, value
  (empty = kept)
- Delete: one lump (by name) from every selected actor
- Convert: one lump into what the add-on makes for it: a database field of
  the actor, a path (a curve + its mode / knots, from <name>-k) or actor
  links (the actors found by their exported name, with or without the
  level nick). The GOAL importer's converters do the work
  (goal_import_actors.apply_fields ...).
"""
from __future__ import annotations

import json

import bpy
from bpy.props import StringProperty, BoolProperty, EnumProperty
from bpy.types import Operator, PropertyGroup

from .collections import actor_etype
from .data import LUMP_TYPE_ITEMS


# ── Selection / rows ─────────────────────────────────────────────────────────

def selected_actors(context):
    return sorted((o for o in (getattr(context, "selected_objects", None) or ())
                   if actor_etype(o) and hasattr(o, "og_lump_rows") and o.library is None),
                  key=lambda o: o.name)


def rows_named(o, name):
    return [r for r in o.og_lump_rows if r.key.strip() == name]


def lump_names(actors):
    """{lump name: how many of the actors have it}."""
    out = {}
    for o in actors:
        for k in {r.key.strip() for r in o.og_lump_rows if r.key.strip()}:
            out[k] = out.get(k, 0) + 1
    return out


def _fix_index(o):
    o.og_lump_rows_index = max(0, min(o.og_lump_rows_index, len(o.og_lump_rows) - 1))


def remove_rows(o, name):
    n = 0
    for i in reversed(range(len(o.og_lump_rows))):
        if o.og_lump_rows[i].key.strip() == name:
            o.og_lump_rows.remove(i)
            n += 1
    if n:
        _fix_index(o)
    return n


def row_value(row):
    """(typed lump value, error) of a row: ["meters", 4.0], ["vector4m", [..], ..] ..."""
    from .data import _parse_lump_row
    typed, err = _parse_lump_row(row.key, row.ltype, row.value)
    if err:
        return None, err
    if isinstance(typed, str):                     # plain text: its JSON
        try:
            typed = json.loads(typed)
        except ValueError as e:
            return None, str(e)
    return typed, None


def _base_type(typed):
    if isinstance(typed, list) and typed and isinstance(typed[0], str):
        return typed[0].partition("@")[0], typed[0].partition("@")[2]
    if isinstance(typed, str) and typed.startswith("'"):
        return "symbol", ""
    return "", ""


# ── Fields ───────────────────────────────────────────────────────────────────

_NO_FIELD = {"link_slot", "pov_camera", "cell_anim", "object_ref", "mood_slot", "const"}


def convertible_fields(etype):
    """The actor's DB fields a lump can be converted into."""
    from . import db as _db
    out = []
    for f in _db.inherited_fields(etype):
        if not f.get("key") or f.get("type") in _NO_FIELD:
            continue
        lp = f.get("lump") if isinstance(f.get("lump"), dict) else {}
        if lp.get("type") == "const":
            continue
        out.append(f)
    return out


def _label(f):
    return str(f.get("label") or "").strip().rstrip(":").strip()


def find_field(etype, name):
    """The field by its key (og_...) or its label, else None."""
    name = (name or "").strip()
    if not name or not etype:
        return None
    fields = convertible_fields(etype)
    f = next((f for f in fields if f["key"] == name), None)
    if f is None:
        low = name.rstrip(":").strip().lower()
        f = next((f for f in fields if _label(f).lower() == low), None)
    return f


def _lp_lb(f):
    lp = f.get("lump") if isinstance(f.get("lump"), dict) else None
    lb = f.get("lump_bit") if isinstance(f.get("lump_bit"), dict) else None
    return lp, lb


def field_lump_key(f):
    """The lump key field f is converted from (its lump or its lump bit), else None."""
    lp, lb = _lp_lb(f)
    return (lp or lb or {}).get("key")


def _reads_key(f, key):
    """True when the importer (apply_fields) sets field f from lump key."""
    lp, lb = _lp_lb(f)
    return bool((lp and lp.get("key") == key)
                or (lb and lb.get("key") == key and not lb.get("set_if_link")))


def sharing_fields(etype, f, key):
    """The actor's other convertible fields that read the same lump as f (the bits of one
    bit-field lump: movie-mask, crystal-flags, cam-flags, options ...; the slots of one vector)."""
    if not key:
        return []
    return [g for g in convertible_fields(etype) if g["key"] != f["key"] and _reads_key(g, key)]


def covers(key, typed, fields):
    """True when these fields (set from lump key) give back its whole value: every bit of a
    bit-field lump / every slot of a split one. Else the lump holds more than the fields."""
    from .goal_import_actors import _bits, _scalars
    mask, slots, bits = 0, set(), False
    for g in fields:
        lp, lb = _lp_lb(g)
        if lp and lp.get("key") == key:
            if lp.get("type") == "const":
                continue
            if lp.get("slot") is None:
                return True                        # (a field that takes the whole value)
            slots.add(int(lp["slot"]))
        elif lb and lb.get("key") == key:
            bits = True
            mask |= int(lb.get("bit_value", 0))
    if slots:
        return slots >= set(range(len(_scalars(typed))))
    if bits:
        n = _bits(key, typed)
        return n is not None and (n & ~mask) == 0
    return True


def to_field(o, etype, f, typed):
    """Set field f of o from a typed lump value, and every other field of the actor that
    reads the same lump (all the bits of a bit-field lump) ->
    (took it, [the other fields set], whether the fields give back the lump's whole value)."""
    from .goal_import_actors import apply_fields, _scalars, _set, _enum_from
    key = field_lump_key(f)
    if key:
        if key not in apply_fields(o, etype, {key: typed}, fields=[f]):
            return False, [], False
        extra = [g for g in sharing_fields(etype, f, key)
                 if key in apply_fields(o, etype, {key: typed}, fields=[g])]
        return True, extra, covers(key, typed, [f] + extra)
    vals = _scalars(typed)
    if len(vals) != 1:
        return False, [], False
    v = vals[0]
    if f.get("type") == "enum":
        v = _enum_from(f, v)
        if v is None:
            return False, [], False
    _set(o, f, v)
    return True, [], True


# ── Paths ────────────────────────────────────────────────────────────────────

def path_points(typed):
    """(Blender points, keyframe, error) of a vector lump (vector4m: meters; vector: game units)."""
    from .coords import M, to_blender
    t, kf = _base_type(typed)
    if t not in ("vector4m", "vector"):
        return None, "", f"not a list of points ({t or 'no type'}; a path is vector4m)"
    pts = [p for p in typed[1:] if isinstance(p, list) and len(p) >= 3
           and all(isinstance(x, (int, float)) for x in p[:3])]
    if t == "vector":
        pts = [[p[0] / M, p[1] / M, p[2] / M] for p in pts]
    if not pts:
        return None, "", "no points"
    return [tuple(to_blender(p)) for p in pts], kf, None


def knot_values(typed):
    if typed is None:
        return None
    vals = typed[1:] if isinstance(typed, list) else []
    if isinstance(typed, list) and len(typed) == 2 and isinstance(typed[1], list):
        vals = typed[1]
    out = [float(x) for x in vals if isinstance(x, (int, float)) and not isinstance(x, bool)]
    return out or None


def _close(a, b, eps=1e-3):
    return all(abs(x - y) <= eps for x, y in zip(a[:3], b[:3]))


def _same(a, b, eps=1e-4):
    return len(a) == len(b) and all(abs(x - y) <= eps for x, y in zip(a, b))


def _mirror(anchor, handle):
    return tuple(2 * anchor[i] - handle[i] for i in range(3))


def detect_path(pts, knots):
    """The path mode that exports these points (+ knots) again (export/path_modes.build
    in reverse). -> {"mode", "points", "spline", "cyclic", "endpoint", "handles",
    "manual": knots kept by hand (not recognised) or None, "note"}."""
    from .export import path_modes as pm
    pts = [tuple(p) for p in pts]
    n = len(pts)
    d = {"points": pts, "spline": "POLY", "cyclic": False, "endpoint": False, "handles": None, "manual": None,
         "note": ""}
    if not knots:
        if n > 2 and _close(pts[0], pts[-1]):
            d.update(mode="LINEAR_LOOP", points=pts[:-1], cyclic=True, note="last point = first: looped")
        else:
            d.update(mode="LINEAR")
        return d
    k = list(knots)
    if n >= 4 and _same(k, pm.knots_clamped(n)):
        if n >= 5 and _close(pts[0], pts[-1]):
            d.update(mode="SMOOTH_CLAMPED_LOOP", points=pts[:-1], spline="NURBS", cyclic=True, endpoint=True,
                     note="-k recognised (clamped), last point = first: looped")
        else:
            d.update(mode="SMOOTH_CLAMPED", spline="NURBS", endpoint=True, note="-k recognised (clamped)")
        return d
    if n >= 4 and _same(k, pm.knots_uniform(n)):
        if n >= 6 and all(_close(pts[i], pts[n - 3 + i]) for i in range(3)):
            d.update(mode="SMOOTH_LOOP", points=pts[:-3], spline="NURBS", cyclic=True,
                     note="-k recognised (uniform), last 3 points = first 3: looped")
        else:
            d.update(mode="SMOOTH", spline="NURBS", note="-k recognised (uniform)")
        return d
    if n >= 4 and n % 4 == 0 and _same(k, pm.knots_bezier(n // 4)):
        segs = [pts[i:i + 4] for i in range(0, n, 4)]
        if all(_close(segs[i][3], segs[i + 1][0]) for i in range(len(segs) - 1)):
            loop = len(segs) >= 2 and _close(segs[-1][3], segs[0][0])
            anchors = [s[0] for s in segs] + ([] if loop else [segs[-1][3]])
            m = len(anchors)
            handles = []
            for i in range(m):
                right = segs[i][1] if i < len(segs) else None
                left = segs[i - 1][2] if (i > 0 or loop) else None
                if right is None:
                    right = _mirror(anchors[i], left)
                if left is None:
                    left = _mirror(anchors[i], right)
                handles.append((left, right))
            d.update(mode="BEZIER_LOOP" if loop else "BEZIER", points=anchors, spline="BEZIER", cyclic=loop,
                     handles=handles, note="-k recognised (Bezier)" + (", looped" if loop else ""))
            return d
    note = "-k not recognised: kept as manual knots"
    if len(k) != n + 4:
        note += f" ({len(k)} knots for {n} points: resized at export)"
    d.update(mode="SMOOTH_CLAMPED", spline="NURBS", endpoint=True, manual=k, note=note)
    return d


def path_target(o, etype, name):
    """"main" (the actor's path panel) or "extra" (an extra path of that name)."""
    from . import db as _db
    main = (getattr(o, "og_path_lump", "path") or "path").strip() or "path"
    return "main" if name == main and _db.panel_exports(etype, "path") else "extra"


def path_plan(o, etype, name):
    """(detected path dict, keyframe, error) of the actor's lump `name` (+ <name>-k)."""
    rows = rows_named(o, name)
    if not rows:
        return None, "", "no such lump"
    typed, err = row_value(rows[-1])
    if err:
        return None, "", err
    pts, kf, err = path_points(typed)
    if err:
        return None, "", err
    krows = rows_named(o, name + "-k")
    knots = None
    if krows:
        kt, kerr = row_value(krows[-1])
        if kerr:
            return None, "", f"{name}-k: {kerr}"
        knots = knot_values(kt)
    return detect_path(pts, knots), kf, None


def make_path(scene, o, etype, name, det, kf=""):
    """The curve of a detected path (PATH_<actor>_<lump>, in the level's Paths
    collection like Add Path's curves), set as the actor's main / extra path."""
    from .path_curves import to_paths_collection
    cname = f"PATH_{o.name[len('ACTOR_'):] if o.name.startswith('ACTOR_') else o.name}_{name}"
    cu = bpy.data.curves.new(cname, "CURVE")
    cu.dimensions = "3D"
    pts = det["points"]
    if det["spline"] == "BEZIER":
        sp = cu.splines.new("BEZIER")
        sp.bezier_points.add(len(pts) - 1)
        for bp, co, (hl, hr) in zip(sp.bezier_points, pts, det["handles"]):
            bp.handle_left_type = bp.handle_right_type = "FREE"
            bp.co = co
            bp.handle_left = hl
            bp.handle_right = hr
    else:
        sp = cu.splines.new(det["spline"])
        sp.points.add(len(pts) - 1)
        for p, co in zip(sp.points, pts):
            p.co = (co[0], co[1], co[2], 1.0)
        if det["spline"] == "NURBS":
            sp.order_u = 4
            sp.use_endpoint_u = bool(det.get("endpoint"))
    sp.use_cyclic_u = bool(det.get("cyclic"))
    c = bpy.data.objects.new(cname, cu)
    from .level_switch import level_of
    lv = level_of(scene, o)
    if lv is None:                                 # (no level: the active level's Paths, else the scene root)
        scene.collection.objects.link(c)
        to_paths_collection(scene, c)
    else:                                          # the actor's own level's Paths (not the active level's)
        from .path_curves import TAG
        from .collections import _ensure_sub_collection, _COL_PATH_PATHS
        c[TAG] = True
        _ensure_sub_collection(lv, *_COL_PATH_PATHS).objects.link(c)
    manual = det.get("manual")
    if path_target(o, etype, name) == "main":
        o.og_waypoint_sources.clear()              # (the lump was what got exported: the curve replaces it)
        o.og_waypoint_sources.add().obj = c
        o.og_path_mode = det["mode"]
        o.og_path_knots_manual = bool(manual)
        o.og_path_knots.clear()
        for k in manual or ():
            o.og_path_knots.add().value = float(k)
        if kf:
            o.og_path_keyframe = kf
    else:
        xp = next((x for x in o.og_extra_paths if x.name.strip() == name), None) or o.og_extra_paths.add()
        xp.name = name
        xp.sources.clear()
        xp.sources.add().obj = c
        xp.mode = det["mode"]
        xp.knots_manual = bool(manual)
        xp.knots.clear()
        for k in manual or ():
            xp.knots.add().value = float(k)
        if kf:
            xp.keyframe = kf
    return c


# ── Actor links ──────────────────────────────────────────────────────────────

def link_names(typed):
    t, _kf = _base_type(typed)
    if t not in ("string", "symbol", "type"):
        return None, f"not a list of names ({t or 'no type'}; links are string)"
    if isinstance(typed, str):
        return [typed[1:]], None
    names = [x for x in typed[1:] if isinstance(x, str) and x]
    return (names, None) if names else (None, "no names")


class LinkFinder:
    """Actors of the owner's level (the actor whose lump it is; the active level
    without one) by their exported name: <nick>-<etype>-<n> and <etype>-<n> (the
    one matching the level's 'Level nick in actor names' first), their name in
    imported game files, or the object name. Each level's names are built once."""

    def __init__(self, scene):
        from .collections import _active_level_col
        self.scene = scene
        self.active = _active_level_col(scene)
        self._orders = {}

    def _order(self, col):
        k = col.name if col is not None else None
        if k in self._orders:
            return self._orders[k]
        from .collections import _resolve_vis_nick, _level_objects
        nick_on = col is not None and bool(col.get("og_actor_name_nick", True))
        nick = _resolve_vis_nick(col) if col is not None else ""
        objs = _level_objects(self.scene, col, exclude_no_export=False) if col is not None else self.scene.objects
        plain, nicked, imported = {}, {}, {}
        for o in objs:
            if not o.name.startswith("ACTOR_"):
                continue
            parts = o.name.split("_", 2)
            if len(parts) < 3:
                continue
            p = f"{parts[1]}-{parts[2]}"
            plain.setdefault(p, o)
            if nick:
                nicked.setdefault(f"{nick}-{p}", o)
            imp = o.get("og_import_name")
            if isinstance(imp, str):
                imported.setdefault(imp, o)
        order = (nicked, plain, imported) if nick_on else (plain, nicked, imported)
        self._orders[k] = order
        return order

    def find(self, name, owner=None):
        o = bpy.data.objects.get(name)
        if o is not None and actor_etype(o):
            return o
        col = self.active
        if owner is not None:
            from .level_switch import level_of
            col = level_of(self.scene, owner) or self.active
        for d in self._order(col):
            if name in d:
                return d[name]
        return None


def to_links(o, etype, key, names, finder):
    """Link o's slot `key` to the named actors (index = position); a name with
    no actor is kept as typed (a missing link). Returns [(name, object or None)]."""
    from . import db as _db
    from .data import _actor_set_link
    for i in reversed(range(len(o.og_actor_links))):
        if o.og_actor_links[i].lump_key == key:
            o.og_actor_links.remove(i)
    if not _db.link_slot(etype, key, 0):
        s = next((s for s in o.og_custom_link_slots if s.lump_key.strip() == key), None)
        if s is None:
            s = o.og_custom_link_slots.add()       # (no slot of the actor's type: a custom link)
            s.lump_key = key
            s.multiple = len(names) > 1
        elif len(names) > 1 and not s.multiple:
            s.multiple = True                      # (an existing single slot: else only the first is shown)
    out = []
    for i, n in enumerate(names):
        t = finder.find(n, o)
        _actor_set_link(o, key, i, t.name if t is not None else n)
        out.append((n, t))
    return out


# ── Convert plan (the panel's info and the operator) ─────────────────────────

_PLAN = {"key": None, "v": None}


def _name_gens():
    """(edit generation, rename generation): a renamed object (the count unchanged) builds the plan again."""
    from .custom_actors import _SGEN
    from .actor_rename import RGEN
    return _SGEN[0], RGEN[0]


def convert_plan(context, s):
    """{"n": actors with the lump, "lines": [(level, text)], "skipped": actors without it}
    level: OK / WARN / INFO."""
    name = s.conv_name.strip()
    acts = selected_actors(context)
    have = [o for o in acts if rows_named(o, name)] if name else []
    key = (name, s.conv_field, s.conv_path, s.conv_link, s.conv_delete,
           tuple((o.name, tuple((r.key, r.ltype, r.value) for r in o.og_lump_rows), len(o.og_waypoint_sources),
                  o.og_path_lump) for o in have),
           len(acts), len(bpy.data.objects), bool(getattr(context.scene.og_props, "actor_name_nick", True)),
           _name_gens())
    if _PLAN["key"] == key:
        return _PLAN["v"]
    lines = []
    if not name:
        v = {"n": 0, "lines": [], "skipped": 0}
        _PLAN.update(key=key, v=v)
        return v
    if s.conv_path:
        from .export.path_modes import MODE_LABELS
        for o in have:
            et = actor_etype(o)
            det, kf, err = path_plan(o, et, name)
            if err:
                lines.append(("WARN", f"{o.name}: {err}"))
                continue
            where = "main path" if path_target(o, et, name) == "main" else f"extra path '{name}'"
            if where == "main path" and len(o.og_waypoint_sources):
                where += " (replaces its sources)"
            lines.append(("WARN" if det["manual"] else "OK",
                          f"{o.name}: {len(det['points'])} points, {MODE_LABELS.get(det['mode'], det['mode'])}, {where}"))
            lines.append(("WARN" if det["manual"] else "INFO", "   " + (det["note"] or "no -k: linear")))
    elif s.conv_link:
        finder = LinkFinder(context.scene)
        found, missing, bad = {}, [], []
        for o in have:
            typed, err = row_value(rows_named(o, name)[-1])
            names, err = link_names(typed) if not err else (None, err)
            if err:
                bad.append(f"{o.name}: {err}")
                continue
            for n in names:
                t = finder.find(n, o)
                if t is not None:
                    found[n] = t.name
                elif n not in missing:
                    missing.append(n)
        lines += [("OK", f"{n} → {t}") for n, t in sorted(found.items())]
        lines += [("WARN", f"{n}: not found (added as a missing link)") for n in missing]
        lines += [("WARN", b) for b in bad]
    else:
        fname = s.conv_field.strip()
        if not fname:
            lines.append(("INFO", "Pick the destination field"))
        else:
            lack = []
            for o in have:
                f = find_field(actor_etype(o), fname)
                if f is None:
                    lack.append(o.name)
                    continue
                lines.append(("OK", f"{o.name} → {_label(f) or f['key']}"))
                key = field_lump_key(f)
                extra = sharing_fields(actor_etype(o), f, key)
                if extra:
                    labels = [_label(g) or g["key"] for g in extra]
                    lines.append(("INFO", f"   + {len(extra)} field(s) of the same lump: " + ", ".join(labels[:4])
                                  + (" …" if len(labels) > 4 else "")))
                if key and s.conv_delete:
                    typed, err = row_value(rows_named(o, name)[-1])
                    if not err and not covers(key, typed, [f] + extra):
                        lines.append(("WARN", "   lump kept: its value has bits / parts no field holds"))
            if lack:
                lines.insert(0, ("WARN", f"{len(lack)} selected actor(s) have no field '{fname}':"))
                lines[1:1] = [("WARN", "   " + n) for n in lack]
    v = {"n": len(have), "lines": lines, "skipped": len(acts) - len(have)}
    _PLAN.update(key=key, v=v)
    return v


# ── Settings ─────────────────────────────────────────────────────────────────

def _lump_search(self, context, edit_text):
    acts = selected_actors(context)
    t = (edit_text or "").lower()
    return [(k, f"on {n} of {len(acts)} selected actor(s)")
            for k, n in sorted(lump_names(acts).items()) if t in k.lower()]


def _field_search(self, context, edit_text):
    acts = selected_actors(context)
    t = (edit_text or "").lower()
    seen = {}
    for o in acts:
        for f in convertible_fields(actor_etype(o)):
            seen.setdefault(f["key"], [f, 0])[1] += 1
    out = []
    for k, (f, n) in sorted(seen.items()):
        lp = f.get("lump") if isinstance(f.get("lump"), dict) else {}
        if t in k.lower() or t in _label(f).lower():
            out.append((k, f"{_label(f) or k}" + (f"  (lump {lp['key']})" if lp.get("key") else "")
                        + f"  on {n} of {len(acts)}"))
    return out


def _edit_name_update(self, context):
    """New type defaults to the lump's own type (the active actor's, else the first selected one with it)."""
    name = self.edit_name.strip()
    act = getattr(context, "active_object", None)
    for o in ([act] if act is not None and actor_etype(act) else []) + selected_actors(context):
        rows = rows_named(o, name)
        if rows:
            self.edit_type = rows[-1].ltype
            self.edit_orig_type = rows[-1].ltype
            return


def _path_update(self, context):
    if self.conv_path and self.conv_link:
        self.conv_link = False


def _link_update(self, context):
    if self.conv_link and self.conv_path:
        self.conv_path = False


class OGLumpToolSettings(PropertyGroup):
    add_key: StringProperty(name="Key", description="The lump's name (e.g. notice-dist)")
    add_type: EnumProperty(name="Type", items=LUMP_TYPE_ITEMS, default="meters", description="The lump's value type")
    add_value: StringProperty(name="Value", description="Value(s), space-separated for several")
    edit_name: StringProperty(name="Lump", search=_lump_search, search_options={"SUGGESTION"},
                              update=_edit_name_update,
                              description="The custom lump to edit (the list: the selected actors' lumps)")
    edit_key: StringProperty(name="New Key", description="Its new name (empty: kept)")
    edit_type: EnumProperty(name="New Type", items=LUMP_TYPE_ITEMS, default="meters",
                            description="Its type (picking the lump sets its own type: kept unless changed)")
    edit_orig_type: StringProperty(options={"HIDDEN"})
    edit_value: StringProperty(name="New Value", description="Its new value (empty: kept)")
    del_name: StringProperty(name="Lump", search=_lump_search, search_options={"SUGGESTION"},
                             description="The custom lump to delete (the list: the selected actors' lumps)")
    conv_name: StringProperty(name="Lump to convert", search=_lump_search, search_options={"SUGGESTION"},
                              description="The custom lump to convert (the list: the selected actors' lumps)")
    conv_field: StringProperty(name="Destination Field", search=_field_search, search_options={"SUGGESTION"},
                               description="The actor setting that takes the value: its key (og_...) or label "
                                           "(the list: the selected actors' fields)")
    conv_delete: BoolProperty(name="Delete custom lump after conversion", default=True,
                              description="Remove the custom lump from the actors it was converted on "
                                          "(a custom lump wins over the field / path / links at export). "
                                          "A bit-field lump is kept when its value has bits no field holds")
    conv_path: BoolProperty(name="Is a path", default=False, update=_path_update,
                            description="Make a curve through the lump's points, set as the actor's path (the main "
                                        "one, or an extra path of that name); its <name>-k lump picks the path mode "
                                        "(kept as manual knots when not recognised)")
    conv_link: BoolProperty(name="Is actor link", default=False, update=_link_update,
                            description="Link the actors the lump names (by their exported name, with or without the "
                                        "level nick); names with no actor are added as missing links")


# ── Operators ────────────────────────────────────────────────────────────────

class OG_OT_LumpToolAdd(Operator):
    """Add this custom lump to every selected actor (one that already has it gets this type and value)"""
    bl_idname = "og.lump_tool_add"
    bl_label = "Add Custom Lump"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.og_lump_tools
        key = s.add_key.strip()
        acts = selected_actors(context)
        if not key or not acts:
            self.report({"WARNING"}, "Type a key and select actors"); return {"CANCELLED"}
        added = updated = 0
        for o in acts:
            rows = rows_named(o, key)
            if rows:
                for r in rows:
                    r.ltype, r.value = s.add_type, s.add_value
                updated += 1
            else:
                r = o.og_lump_rows.add()
                r.key, r.ltype, r.value = key, s.add_type, s.add_value
                added += 1
        from .data import _parse_lump_row
        _v, err = _parse_lump_row(key, s.add_type, s.add_value)
        msg = f"'{key}' added to {added} actor(s)" + (f", updated on {updated}" if updated else "")
        self.report({"WARNING"} if err else {"INFO"}, msg + (f" (not exported until fixed: {err})" if err else ""))
        return {"FINISHED"}


class OG_OT_LumpToolEdit(Operator):
    """Change this custom lump on every selected actor that has it (empty fields keep the original)"""
    bl_idname = "og.lump_tool_edit"
    bl_label = "Edit Custom Lump"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.og_lump_tools
        name = s.edit_name.strip()
        new_key, new_val = s.edit_key.strip(), s.edit_value
        # (no original type: the lump was typed before any actor had it, the type wasn't picked from a row: kept)
        type_changed = bool(s.edit_orig_type) and s.edit_type != s.edit_orig_type
        n = 0
        clash = []
        for o in selected_actors(context):
            rows = rows_named(o, name) if name else []
            if rows and new_key and new_key != name and rows_named(o, new_key):
                clash.append(o.name)               # (two rows of new_key: the export keeps only one)
                continue
            for r in rows:
                if new_key:
                    r.key = new_key
                if type_changed:
                    r.ltype = s.edit_type
                if new_val.strip():
                    r.value = new_val
            n += bool(rows)
        skip = (f"; skipped {len(clash)} that already have '{new_key}': " + ", ".join(clash[:3])
                + (" …" if len(clash) > 3 else "")) if clash else ""
        if not n:
            self.report({"WARNING"}, (f"No selected actor has '{name}'" if not clash else f"'{name}' not edited")
                        + skip)
            return {"CANCELLED"}
        if new_key:
            s.edit_name = new_key
        self.report({"WARNING"} if clash else {"INFO"}, f"'{name}' edited on {n} actor(s)" + skip)
        return {"FINISHED"}


class OG_OT_LumpToolDelete(Operator):
    """Delete this custom lump from every selected actor"""
    bl_idname = "og.lump_tool_delete"
    bl_label = "Delete Custom Lump"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        name = context.scene.og_lump_tools.del_name.strip()
        n = sum(1 for o in selected_actors(context) if name and remove_rows(o, name))
        if not n:
            self.report({"WARNING"}, f"No selected actor has '{name}'"); return {"CANCELLED"}
        self.report({"INFO"}, f"'{name}' deleted from {n} actor(s)")
        return {"FINISHED"}


class OG_OT_LumpToolConvert(Operator):
    """Convert this custom lump on every selected actor that has it: into a field of the actor, a path or actor links"""
    bl_idname = "og.lump_tool_convert"
    bl_label = "Convert Custom Lump"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        s = context.scene.og_lump_tools
        name = s.conv_name.strip()
        acts = [o for o in selected_actors(context) if name and rows_named(o, name)]
        if not acts:
            self.report({"WARNING"}, f"No selected actor has '{name}'"); return {"CANCELLED"}
        if name.endswith("-k") and s.conv_path:
            self.report({"WARNING"}, f"Pick the path lump ({name[:-2]}), its -k goes with it"); return {"CANCELLED"}
        fname = s.conv_field.strip()
        if not (s.conv_path or s.conv_link) and not fname:
            self.report({"WARNING"}, "Pick the destination field"); return {"CANCELLED"}
        finder = LinkFinder(context.scene) if s.conv_link else None
        done, fails, missing, kept, extras = 0, [], 0, [], 0
        for o in acts:
            et = actor_etype(o)
            keep = False
            if s.conv_path:
                det, kf, err = path_plan(o, et, name)
                if err:
                    fails.append(f"{o.name}: {err}"); continue
                make_path(context.scene, o, et, name, det, kf)
                if s.conv_delete:
                    remove_rows(o, name + "-k")
            else:
                typed, err = row_value(rows_named(o, name)[-1])
                if err:
                    fails.append(f"{o.name}: {err}"); continue
                if s.conv_link:
                    names, err = link_names(typed)
                    if err:
                        fails.append(f"{o.name}: {err}"); continue
                    missing += sum(1 for _n, t in to_links(o, et, name, names, finder) if t is None)
                else:
                    f = find_field(et, fname)
                    if f is None:
                        fails.append(f"{o.name}: no field '{fname}'"); continue
                    ok, extra, covered = to_field(o, et, f, typed)
                    if not ok:
                        fails.append(f"{o.name}: '{fname}' can't take {json.dumps(typed)[:60]}"); continue
                    extras += len(extra)
                    keep = not covered
                    o.update_tag()
            if s.conv_delete:
                if keep:
                    kept.append(o.name)
                else:
                    remove_rows(o, name)
            done += 1
        msg = f"'{name}' converted on {done} actor(s)"
        if extras:
            msg += f" (+{extras} field(s) of the same lump)"
        if kept:
            msg += (f"; lump kept on {len(kept)} ({', '.join(kept[:3])}{' …' if len(kept) > 3 else ''}): "
                    "its value has bits / parts no field holds")
        if missing:
            msg += f"; {missing} link(s) to no actor (shown as missing)"
        if fails:
            msg += f"; {len(fails)} not converted: " + "; ".join(fails[:3]) + (" …" if len(fails) > 3 else "")
        self.report({"WARNING"} if (fails or missing or kept) else {"INFO"}, msg)
        _PLAN["key"] = None
        return {"FINISHED"} if done else {"CANCELLED"}


# ── Panel drawing (panels/object_controls.py) ───────────────────────────────

def _hint(layout, text, icon="INFO"):
    r = layout.row(); r.enabled = False; r.scale_y = 0.7
    r.label(text=text, icon=icon)


def draw_add(layout, context):
    s = context.scene.og_lump_tools
    col = layout.column(align=True)
    col.prop(s, "add_key")
    col.prop(s, "add_type")
    col.prop(s, "add_value")
    n = len(selected_actors(context))
    r = layout.row(); r.enabled = bool(n and s.add_key.strip())
    r.operator("og.lump_tool_add", icon="ADD", text=f"Add to {n} Actor(s)" if n else "Add Custom Lump")


def _count(context, name):
    return sum(1 for o in selected_actors(context) if name and rows_named(o, name))


def draw_edit(layout, context):
    s = context.scene.og_lump_tools
    layout.prop(s, "edit_name", icon="VIEWZOOM")
    col = layout.column(align=True)
    col.prop(s, "edit_key", placeholder="(kept)")
    col.prop(s, "edit_type")
    col.prop(s, "edit_value", placeholder="(kept)")
    n = _count(context, s.edit_name.strip())
    r = layout.row(); r.enabled = n > 0
    r.operator("og.lump_tool_edit", icon="GREASEPENCIL", text=f"Edit on {n} Actor(s)" if n else "Edit Custom Lump")


def draw_delete(layout, context):
    s = context.scene.og_lump_tools
    layout.prop(s, "del_name", icon="VIEWZOOM")
    n = _count(context, s.del_name.strip())
    r = layout.row(); r.enabled = n > 0; r.alert = n > 0
    r.operator("og.lump_tool_delete", icon="TRASH", text=f"Delete from {n} Actor(s)" if n else "Delete Custom Lump")


_MAX_LINES = 14


def draw_convert(layout, context):
    s = context.scene.og_lump_tools
    layout.prop(s, "conv_name", icon="VIEWZOOM")
    col = layout.column(align=True)
    col.prop(s, "conv_path")
    col.prop(s, "conv_link")
    if not (s.conv_path or s.conv_link):
        layout.prop(s, "conv_field", icon="VIEWZOOM")
    layout.prop(s, "conv_delete")
    plan = convert_plan(context, s)
    if plan["lines"]:
        box = layout.box()
        col = box.column(align=True); col.scale_y = 0.8
        for lvl, text in plan["lines"][:_MAX_LINES]:
            r = col.row(); r.alert = lvl == "WARN"
            r.label(text=text, icon={"OK": "CHECKMARK", "WARN": "ERROR"}.get(lvl, "BLANK1"))
        if len(plan["lines"]) > _MAX_LINES:
            col.label(text=f"… +{len(plan['lines']) - _MAX_LINES} more")
    n = plan["n"]
    r = layout.row(); r.enabled = n > 0; r.scale_y = 1.2
    what = "Path" if s.conv_path else "Actor Link" if s.conv_link else "Field"
    r.operator("og.lump_tool_convert", icon="FILE_REFRESH",
               text=f"Convert on {n} Actor(s) to {what}" if n else f"Convert to {what}")
    if plan["skipped"] and s.conv_name.strip():
        _hint(layout, f"{plan['skipped']} selected actor(s) don't have it")


CLASSES = (OGLumpToolSettings, OG_OT_LumpToolAdd, OG_OT_LumpToolEdit, OG_OT_LumpToolDelete, OG_OT_LumpToolConvert)


def register_props():
    bpy.types.Scene.og_lump_tools = bpy.props.PointerProperty(type=OGLumpToolSettings)


def unregister_props():
    if hasattr(bpy.types.Scene, "og_lump_tools"):
        del bpy.types.Scene.og_lump_tools
