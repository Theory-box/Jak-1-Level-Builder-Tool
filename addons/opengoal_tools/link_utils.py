"""Link utilities of a nav-mesh (Object Settings > NavMesh, any mesh) and a
path curve (Object Settings > Path, any curve): link the selected actors at
once, or find the actors near it.

The list is the selection (actors that can connect): X deselects one, the
arrow makes it the top slot. The actor already using the mesh / curve (or the
top slot when none does) gets the direct link, the others a nav-mesh-actor /
path-actor link to it, so the nav-mesh / path is exported once.
"""
from __future__ import annotations

import bpy
from bpy.props import EnumProperty, StringProperty

from . import db as _db
from .collections import actor_etype, is_actor

_KINDS = [("NAV", "Nav-Mesh", ""), ("PATH", "Path", "")]
_LINK = {"NAV": "nav-mesh-actor", "PATH": "path-actor"}


def can_connect(kind, o):
    """An actor that can use this nav-mesh / path: nav-mesh users and every
    actor with a nav-mesh-actor link (nav enemies avoid them); path users."""
    et = actor_etype(o)
    if not et:
        return False
    if kind == "NAV":
        return _db.uses_navmesh(et) or bool(_db.link_slot(et, "nav-mesh-actor", 0))
    return _db.uses_waypoints(et)


def _link_of(o, kind):
    from .data import _actor_get_link
    e = _actor_get_link(o, _LINK[kind], 0)
    return e.target_name if e is not None else ""


def _uses_directly(o, kind, target):
    if kind == "NAV":
        return o.get("og_navmesh_link") == target.name
    from .operators.links import path_key
    return path_key(o) == (target.name,)


def _index(scene, kind):
    """({target name: [direct users]}, {actor name: name its nav-mesh-actor / path-actor link points at}) of
    the scene's actors: one scan for every nav-mesh / curve, done again only after an edit (not per redraw,
    not per mesh / curve clicked)."""
    from .panels.selected import _scan_cached

    def scan():
        direct, link = {}, {}
        for o in scene.objects:
            if not is_actor(o):
                continue
            if kind == "NAV":
                t = o.get("og_navmesh_link")
                if isinstance(t, str):
                    direct.setdefault(t, []).append(o.name)
            else:
                from .operators.links import path_key
                k = path_key(o)
                if len(k) == 1:
                    direct.setdefault(k[0], []).append(o.name)
            ln = _link_of(o, kind)
            if ln:
                link[o.name] = ln
        return direct, link
    return _scan_cached(("link_utils", kind, scene.name), scan)


def _scan(scene, kind, target):
    """(direct users, users through a link to one of them): names."""
    idx, link = _index(scene, kind)
    direct = sorted(idx.get(target.name, ()))
    d = set(direct)
    via = {n for n, ln in link.items() if ln in d}
    return direct, via


def plan(ctx, kind, target):
    """(rows [(actor, role)], owner name): the selected actors that can connect,
    top slot first. role: "owner" (gets / has the direct link), "has" (already
    on it), "link" (gets the nav-mesh-actor / path-actor link to the owner)."""
    direct, via = _scan(ctx.scene, kind, target)
    cands = sorted((o for o in ctx.selected_objects if o is not target and can_connect(kind, o)),
                   key=lambda o: o.name)
    top = ctx.window_manager.og_link_top
    first = next((o for o in cands if o.name == top), None)
    if first is None and kind == "NAV":     # (a nav-mesh user rather than an actor that only avoids)
        first = next((o for o in cands if _db.uses_navmesh(actor_etype(o))), None)
    if first is not None:
        cands.remove(first)
        cands.insert(0, first)
    if direct:
        owner = top if top in direct else direct[0]
    else:
        owner = cands[0].name if cands else ""
    rows = []
    for o in cands:
        if o.name == owner:
            rows.append((o, "owner"))
        elif o.name in direct or o.name in via:
            rows.append((o, "has"))
        else:
            rows.append((o, "link"))
    return rows, owner


def _set_direct(scene, kind, target, o):
    from .data import _actor_remove_link
    if kind == "NAV":
        from .operators.links import _link_navmesh
        _link_navmesh(scene, target, [o])
    else:
        from .path_curves import to_paths_collection
        o.og_waypoint_sources.clear()
        o.og_waypoint_sources.add().obj = target
        o.og_waypoint_sources_index = 0
        to_paths_collection(scene, target)
    _actor_remove_link(o, _LINK[kind], 0)        # (the direct link replaces a borrowed one)
    o.update_tag()


class OG_OT_LinkUtilsAdd(bpy.types.Operator):
    """Link the listed (selected) actors: the actor already using it, or the top slot, gets the direct link;
the others use that actor's one (nav-mesh-actor / path-actor link), so it's exported once"""
    bl_idname = "og.link_utils_add"
    bl_label = "Add All Selected"
    bl_options = {"REGISTER", "UNDO"}
    kind: EnumProperty(items=_KINDS)
    target: StringProperty()

    def execute(self, ctx):
        from .data import _actor_set_link
        target = bpy.data.objects.get(self.target)
        if target is None:
            return {"CANCELLED"}
        rows, owner = plan(ctx, self.kind, target)
        if not owner:
            self.report({"WARNING"}, "No actor that can connect is selected")
            return {"CANCELLED"}
        done, skipped = 0, []
        owner_obj = bpy.data.objects.get(owner)
        for o, role in rows:
            if role == "owner" and not _uses_directly(o, self.kind, target):
                _set_direct(ctx.scene, self.kind, target, o)
                done += 1
            elif role == "link":
                if self.kind == "PATH":
                    if len(getattr(o, "og_extra_paths", ())):
                        skipped.append(o.name)   # (path-actor would replace its other paths too)
                        continue
                    o.og_waypoint_sources.clear()
                elif "og_navmesh_link" in o:
                    del o["og_navmesh_link"]
                _actor_set_link(o, _LINK[self.kind], 0, owner_obj.name)
                o.update_tag()          # (the panels' cached scans follow it)
                done += 1
        ctx.window_manager.og_link_top = ""
        msg = f"Linked {done} actor(s) to {target.name} (through {owner})"
        if skipped:
            msg += f"; kept {', '.join(skipped)} (they have more paths, path-actor would replace them all)"
        self.report({"WARNING"} if skipped else {"INFO"}, msg)
        return {"FINISHED"}


class OG_OT_LinkUtilsTop(bpy.types.Operator):
    """Put this actor in the top slot: it gets the direct link, the others link to it"""
    bl_idname = "og.link_utils_top"
    bl_label = "Top Slot"
    og_ui_only = True               # (required.track_operators: nothing to recheck)
    actor: StringProperty()

    def execute(self, ctx):
        ctx.window_manager.og_link_top = self.actor
        return {"FINISHED"}


class OG_OT_LinkUtilsDrop(bpy.types.Operator):
    """Leave this actor out (deselects it)"""
    bl_idname = "og.link_utils_drop"
    bl_label = "Leave Out"
    bl_options = {"REGISTER", "UNDO"}
    og_ui_only = True               # (a selection change)
    actor: StringProperty()

    def execute(self, ctx):
        o = bpy.data.objects.get(self.actor)
        if o is not None:
            o.select_set(False)
        return {"FINISHED"}


def _world_geometry(ctx, target):
    """World-space (verts, edges, faces) of the mesh / evaluated curve."""
    dg = ctx.evaluated_depsgraph_get()
    ev = target.evaluated_get(dg)
    me = ev.to_mesh()
    try:
        mw = target.matrix_world
        verts = [mw @ v.co for v in me.vertices]
        edges = [tuple(e.vertices) for e in me.edges]
        faces = [tuple(p.vertices) for p in me.polygons]
    finally:
        ev.to_mesh_clear()
    return verts, edges, faces


def near_actors(ctx, kind, target, dist):
    """The actors of the level that can connect, within dist of the mesh / curve."""
    from mathutils import geometry
    from mathutils.bvhtree import BVHTree
    from .collections import _level_objects
    verts, edges, faces = _world_geometry(ctx, target)
    if not verts:
        return []
    tree = BVHTree.FromPolygons(verts, faces) if faces else None

    def d(p):
        best = float("inf")
        if tree is not None:
            hit = tree.find_nearest(p, dist)
            if hit[0] is not None:
                best = hit[3]
        for a, b in edges:
            q, t = geometry.intersect_point_line(p, verts[a], verts[b])
            q = verts[a] if t < 0 else verts[b] if t > 1 else q
            best = min(best, (p - q).length)
        if not edges and tree is None:
            best = min((p - v).length for v in verts)
        return best
    objs = _level_objects(ctx.scene) or list(ctx.scene.objects)
    return [o for o in objs if o is not target and can_connect(kind, o)
            and d(o.matrix_world.translation) <= dist]


class OG_OT_LinkUtilsFind(bpy.types.Operator):
    """Select the actors of the level that can connect and are within the distance of it
(they show in the list; leave some out, then Add All Selected)"""
    bl_idname = "og.link_utils_find"
    bl_label = "Find Actors On It"
    bl_options = {"REGISTER", "UNDO"}
    og_ui_only = True               # (a selection change)
    kind: EnumProperty(items=_KINDS)
    target: StringProperty()

    def execute(self, ctx):
        target = bpy.data.objects.get(self.target)
        if target is None:
            return {"CANCELLED"}
        dist = ctx.scene.og_props.link_scan_dist
        found = near_actors(ctx, self.kind, target, dist)
        for o in list(ctx.selected_objects):
            o.select_set(False)
        for o in found:
            try:
                o.select_set(True)
            except RuntimeError:
                pass                    # (not in this view layer)
        target.select_set(True)
        ctx.view_layer.objects.active = target
        self.report({"INFO"}, f"{len(found)} actor(s) within {dist:g} m of {target.name}")
        return {"FINISHED"}


_ROLE = {"owner": ("direct link", "PINNED"), "has": ("already linked", "CHECKMARK")}


def draw_link_utils(layout, ctx, kind, target):
    """Link Actors sub-menu of the NavMesh / Path panel."""
    head, body = layout.panel(f"og_link_utils_{kind}", default_closed=False)
    head.label(text="Link Actors", icon="LINKED")
    if body is None:
        return
    rows, owner = plan(ctx, kind, target)
    n = sum(1 for _o, r in rows if r != "has")
    r = body.row()
    r.enabled = n > 0
    op = r.operator("og.link_utils_add", text=f"Add All Selected ({n})", icon="ADD")
    op.kind = kind; op.target = target.name
    if rows:
        col = body.column(align=True)
        for o, role in rows:
            rr = col.row(align=True)
            txt, ic = _ROLE.get(role, (f"{_LINK[kind]} → {owner}", "LINKED"))
            rr.label(text=f"{o.name}  ({txt})", icon=ic)
            if role != "owner":
                rr.operator("og.link_utils_top", text="", icon="TRIA_UP_BAR").actor = o.name
            rr.operator("og.link_utils_drop", text="", icon="X").actor = o.name
        if owner and not any(o.name == owner for o, _r in rows):
            h = body.row(); h.enabled = False
            h.label(text=f"Already used by {owner}: the others link to it", icon="INFO")
    else:
        h = body.row(); h.enabled = False; h.scale_y = 0.8
        h.label(text="Shift-select actors (this stays active)", icon="INFO")
    r = body.row(align=True)
    op = r.operator("og.link_utils_find", text="Find Actors On It", icon="VIEWZOOM")
    op.kind = kind; op.target = target.name
    r.prop(ctx.scene.og_props, "link_scan_dist", text="")


CLASSES = (OG_OT_LinkUtilsAdd, OG_OT_LinkUtilsTop, OG_OT_LinkUtilsDrop, OG_OT_LinkUtilsFind)


def register_props():
    bpy.types.WindowManager.og_link_top = StringProperty(
        description="Top slot of the Link Actors list (gets the direct link)")


def unregister_props():
    if hasattr(bpy.types.WindowManager, "og_link_top"):
        del bpy.types.WindowManager.og_link_top
