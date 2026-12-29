# ───────────────────────────────────────────────────────────────────────
# operators/links.py — OpenGOAL Level Tools
#
# Actor/volume/navmesh linking: set/clear links, mark navmesh groups, waypoints, clean orphaned links.
# ───────────────────────────────────────────────────────────────────────

from __future__ import annotations

from ..collections import actor_etype, free_object_name, is_actor, is_waypoint, new_empty
from ..collections import frame_selected, select_only
import bpy, os, re, json, subprocess, threading, time, math, mathutils
from pathlib import Path
from bpy.props import (StringProperty, BoolProperty, IntProperty,
                       EnumProperty, FloatProperty, CollectionProperty)
from bpy.types import Operator
from ..data import _actor_remove_link
from ..collections import (
    _level_objects, _link_object_to_sub_collection, _COL_PATH_WAYPOINTS, _COL_PATH_NAVMESHES,
    _COL_PATH_GEO,
)
from ..export import (
    _vol_links, _vol_has_link_to, _rename_vol_for_links, _vol_remove_link_to, _clean_orphaned_vol_links, log,
)
from ..utils import _is_linkable, _is_aggro_target, _vol_for_target
from .. import model_preview as _mp
import re as _re


class OG_OT_MarkNavMesh(Operator):
    bl_idname = "og.mark_navmesh"
    bl_options = {"REGISTER", "UNDO"}
    bl_label  = "Mark as NavMesh"
    bl_description = "Tag selected mesh objects as navmesh geometry and move into NavMeshes sub-collection"
    def execute(self, ctx):
        count = 0
        for o in ctx.selected_objects:
            if o.type == "MESH":
                o["og_navmesh"] = True
                if not o.name.startswith("NAVMESH_"):
                    o.name = "NAVMESH_" + o.name
                _link_object_to_sub_collection(ctx.scene, o, *_COL_PATH_NAVMESHES)
                from ..nav_ui import ensure_nav_materials
                ensure_nav_materials(o)
                count += 1
        self.report({"INFO"}, f"Tagged {count} object(s) as navmesh geometry")
        return {"FINISHED"}

class OG_OT_UnmarkNavMesh(Operator):
    bl_idname = "og.unmark_navmesh"
    bl_options = {"REGISTER", "UNDO"}
    bl_label  = "Unmark NavMesh"
    bl_description = "Remove navmesh tag and move out of NavMeshes sub-collection into Geometry"
    def execute(self, ctx):
        from ..collections import _active_level_col, mesh_feature_use
        from ..export.glb import find_sub_collection
        count = 0
        lv = _active_level_col(ctx.scene)
        for o in ctx.selected_objects:
            if "og_navmesh" in o:
                del o["og_navmesh"]
                # Strip NAVMESH_ prefix if present
                if o.name.startswith("NAVMESH_"):
                    o.name = o.name[len("NAVMESH_"):]
                # Move to Geometry: a plain mesh of the active level only (one of
                # another level, outside it or used by another feature stays put;
                # one already in a Geometry folder too)
                geo = find_sub_collection(lv, *_COL_PATH_GEO) if lv is not None else None
                if not mesh_feature_use(o, lv) and not (geo is not None and o.name in geo.all_objects):
                    _link_object_to_sub_collection(ctx.scene, o, *_COL_PATH_GEO)
                count += 1
        self.report({"INFO"}, f"Untagged {count} object(s)")
        return {"FINISHED"}

class OG_OT_LinkNavMesh(Operator):
    """Link selected enemy actor(s) to the selected navmesh mesh.
    Select any combination of enemy empties + one mesh — order doesn't matter."""
    bl_idname = "og.link_navmesh"
    bl_options = {"REGISTER", "UNDO"}
    bl_label  = "Link to NavMesh"
    bl_description = "Select enemy actor(s) + navmesh mesh (any order), then click"

    def execute(self, ctx):
        selected = ctx.selected_objects

        # Find the mesh and the enemy empties from the full selection — order irrelevant
        meshes  = [o for o in selected if o.type == "MESH"]
        enemies = [o for o in selected if o.type == "EMPTY"
                   and is_actor(o)
                   and "_wpb_" not in o.name]

        if not meshes:
            self.report({"ERROR"}, "No mesh in selection — select a navmesh quad too")
            return {"CANCELLED"}
        if len(meshes) > 1:
            self.report({"ERROR"}, "Multiple meshes selected — select only one navmesh quad")
            return {"CANCELLED"}
        if not enemies:
            self.report({"ERROR"}, "No enemy actor in selection — select the enemy empty too")
            return {"CANCELLED"}

        nm = _link_navmesh(ctx.scene, meshes[0], enemies)
        self.report({"INFO"}, f"Linked {len(enemies)} actor(s) to {nm.name}")
        return {"FINISHED"}


def _link_navmesh(scene, nm, actors):
    """Tag the mesh as a navmesh (NAVMESH_ prefix, NavMeshes collection) and
    point each actor's og_navmesh_link at it. Returns the mesh."""
    nm["og_navmesh"] = True
    if not nm.name.startswith("NAVMESH_"):
        nm.name = "NAVMESH_" + nm.name
    _link_object_to_sub_collection(scene, nm, *_COL_PATH_NAVMESHES)
    from ..nav_ui import ensure_nav_materials
    ensure_nav_materials(nm)
    for a in actors:
        a["og_navmesh_link"] = nm.name
        a.update_tag()          # (custom props don't notify the depsgraph: the panels' cached scans follow it)
    return nm


def _is_navmesh(o):
    return o.type == "MESH" and (o.get("og_navmesh") or o.name.startswith("NAVMESH_"))


def _navmesh_items(self, ctx):
    """Search list: tagged navmeshes first, then every other mesh (marked —
    linking one tags it as a navmesh). Trigger volumes are left out."""
    scene = ctx.scene if ctx else bpy.context.scene
    actor = scene.objects.get(self.actor_name)
    cur = actor.get("og_navmesh_link", "") if actor else ""
    meshes = [o for o in scene.objects if o.type == "MESH" and not o.name.startswith(("VOL_", "CPVOL_"))]
    meshes.sort(key=lambda o: (not _is_navmesh(o), o.name))
    items = [(o.name, o.name + ("" if _is_navmesh(o) else "  (not a navmesh yet)") + ("  (linked)" if o.name == cur else ""),
              f"Link nav-mesh {o.name}", "MOD_TRIANGULATE" if _is_navmesh(o) else "MESH_DATA", i)
             for i, o in enumerate(meshes)]
    if not items:
        items = [("__none__", "(no meshes in scene)", "", "ERROR", 0)]
    _SEARCH_ITEMS[:] = items
    return _SEARCH_ITEMS


class OG_OT_LinkNavMeshTo(Operator):
    """Link this actor to a navmesh: the shift-selected mesh, or one
    searched by name"""
    bl_idname   = "og.link_navmesh_to"
    bl_label    = "Link NavMesh"
    bl_options  = {"REGISTER", "UNDO"}
    bl_property = "mesh"

    actor_name:  bpy.props.StringProperty()
    # SKIP_SAVE: Blender would otherwise reuse the last direct pick on the
    # Search button and link it without opening the list.
    target_name: bpy.props.StringProperty(description="Link this mesh directly instead of searching",
                                          options={"SKIP_SAVE"})
    mesh:        bpy.props.EnumProperty(name="NavMesh", items=_navmesh_items)

    def invoke(self, ctx, event):
        if self.target_name:
            return self.execute(ctx)
        ctx.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

    def execute(self, ctx):
        actor = ctx.scene.objects.get(self.actor_name)
        nm = ctx.scene.objects.get(self.target_name or self.mesh)
        if actor is None or nm is None or nm.type != "MESH":
            self.report({"ERROR"}, "Actor or mesh not found")
            return {"CANCELLED"}
        _link_navmesh(ctx.scene, nm, [actor])
        self.report({"INFO"}, f"Linked {actor.name} to {nm.name}")
        return {"FINISHED"}

# ─── Movie Position (movie-pos) ─────────────────────────────────────────────
def _is_movie_pos_candidate(o):
    """Empties that can be a movie position: any non-actor, non-waypoint empty."""
    return (o.type == "EMPTY" and not o.name.startswith("ACTOR_")
            and not is_waypoint(o.name))


def _movie_pos_items(self, ctx):
    scene = ctx.scene if ctx else bpy.context.scene
    actor = scene.objects.get(self.actor_name)
    have = {s.obj.name for s in getattr(actor, "og_movie_pos", []) if s.obj} if actor else set()
    cands = sorted((o for o in scene.objects if _is_movie_pos_candidate(o)),
                   key=lambda o: (not o.name.startswith("MOVIEPOS_"), o.name))
    items = [(o.name, o.name + ("  (linked)" if o.name in have else ""), f"Use {o.name} as a movie position",
              "MESH_CONE", i) for i, o in enumerate(cands)]
    if not items:
        items = [("__none__", "(no empties in scene)", "", "ERROR", 0)]
    _SEARCH_ITEMS[:] = items
    return _SEARCH_ITEMS


class OG_OT_MoviePosAdd(Operator):
    """Spawn a cone empty as this actor's next movie position (at the 3D
    cursor, or at the actor with At Actor Position on). Its Z rotation is
    the facing angle"""
    bl_idname  = "og.movie_pos_add"
    bl_label   = "Add Position"
    bl_options = {"REGISTER", "UNDO"}

    actor_name: bpy.props.StringProperty()

    def execute(self, ctx):
        import math
        actor = ctx.scene.objects.get(self.actor_name)
        if actor is None:
            self.report({"ERROR"}, "Actor not found"); return {"CANCELLED"}
        base = "MOVIEPOS_" + (actor.name[len("ACTOR_"):] if actor.name.startswith("ACTOR_") else actor.name)
        at_actor = ctx.scene.og_props.waypoint_spawn_at_actor
        # the cone shows the facing axis; 1 m: smaller gets hard to select
        e = new_empty(ctx, free_object_name(base + "_", width=2), _COL_PATH_WAYPOINTS, "CONE", 1.0,
                      actor.matrix_world.translation.copy() if at_actor else ctx.scene.cursor.location.copy(),
                      (1.0, 0.85, 0.1, 1.0))
        # the empty's Z rotation is the angle
        e.rotation_euler = (0.0, 0.0, actor.matrix_world.to_euler("XYZ").z if at_actor else 0.0)
        e["og_movie_pos_for"] = actor.name
        actor.og_movie_pos.add().obj = e
        self.report({"INFO"}, f"Added movie position [{len(actor.og_movie_pos) - 1}] {e.name}")
        return {"FINISHED"}


class OG_OT_MoviePosLink(Operator):
    """Use an existing empty as a movie position: the shift-selected one, or
    one searched by name"""
    bl_idname   = "og.movie_pos_link"
    bl_label    = "Link Movie Position"
    bl_options  = {"REGISTER", "UNDO"}
    bl_property = "pick"

    actor_name:  bpy.props.StringProperty()
    target_name: bpy.props.StringProperty(options={"SKIP_SAVE"},
                                          description="Link this empty directly instead of searching")
    pick:        bpy.props.EnumProperty(name="Empty", items=_movie_pos_items)

    def invoke(self, ctx, event):
        if self.target_name:
            return self.execute(ctx)
        ctx.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

    def execute(self, ctx):
        actor = ctx.scene.objects.get(self.actor_name)
        e = ctx.scene.objects.get(self.target_name or self.pick)
        if actor is None or e is None or not _is_movie_pos_candidate(e):
            self.report({"ERROR"}, "Actor or empty not found"); return {"CANCELLED"}
        if any(s.obj is e for s in actor.og_movie_pos):
            self.report({"INFO"}, f"{e.name} is already linked"); return {"CANCELLED"}
        actor.og_movie_pos.add().obj = e
        self.report({"INFO"}, f"Linked movie position [{len(actor.og_movie_pos) - 1}] {e.name}")
        return {"FINISHED"}


class OG_OT_MoviePosRemove(Operator):
    """Remove this movie position from the list (the empty stays in the scene)"""
    bl_idname  = "og.movie_pos_remove"
    bl_label   = "Remove Movie Position"
    bl_options = {"REGISTER", "UNDO"}

    actor_name: bpy.props.StringProperty()
    index:      bpy.props.IntProperty()

    def execute(self, ctx):
        actor = ctx.scene.objects.get(self.actor_name)
        if actor is None or not (0 <= self.index < len(actor.og_movie_pos)):
            return {"CANCELLED"}
        actor.og_movie_pos.remove(self.index)
        return {"FINISHED"}


class OG_OT_UnlinkNavMesh(Operator):
    """Remove the navmesh link from this actor (or the selected actors). The
    mesh stays a navmesh: other actors may still use it."""
    bl_idname = "og.unlink_navmesh"
    bl_label  = "Unlink NavMesh"
    bl_description = "Remove the navmesh link from this actor (the mesh stays a navmesh)"
    bl_options = {"REGISTER", "UNDO"}

    actor_name: bpy.props.StringProperty(options={"SKIP_SAVE"})

    def execute(self, ctx):
        actor = bpy.data.objects.get(self.actor_name) if self.actor_name else None
        objs = [actor] if actor else ctx.selected_objects
        count = 0
        for o in objs:
            if "og_navmesh_link" in o:
                del o["og_navmesh_link"]
                o.update_tag()      # (the panels' cached scans follow it)
                count += 1
        self.report({"INFO"}, f"Unlinked {count} actor(s)")
        return {"FINISHED"}


class OG_OT_DeleteLinkedHelper(Operator):
    """Unlink this and delete the object(s) from the scene"""
    bl_idname = "og.delete_linked_helper"
    bl_label = "Delete Helper"
    bl_options = {"REGISTER", "UNDO"}

    objects: StringProperty(options={"SKIP_SAVE"})       # names, one per line
    unlink_op: StringProperty(options={"SKIP_SAVE"})     # "og.xxx" run first (the X button's operator)
    unlink_args: StringProperty(options={"SKIP_SAVE"})   # its properties as JSON
    what: StringProperty(default="helper", options={"SKIP_SAVE"})
    dont_ask: BoolProperty(name="Don't ask again", default=False, options={"SKIP_SAVE"})

    def _objs(self):
        return [o for o in (bpy.data.objects.get(n) for n in self.objects.splitlines() if n) if o is not None]

    def invoke(self, ctx, event):
        from ..paths_core import pref
        if not pref("confirm_delete_helpers", True):
            return self.execute(ctx)
        return ctx.window_manager.invoke_props_dialog(self, title=f"Delete {self.what}?", confirm_text="Delete")

    def draw(self, ctx):
        col = self.layout.column(align=True)
        objs = self._objs()
        col.label(text="Unlinks it and deletes from the scene:", icon="TRASH")
        for o in objs[:8]:
            col.label(text=f"  {o.name}")
        if len(objs) > 8:
            col.label(text=f"  … +{len(objs) - 8} more")
        names = {o.name for o in objs}
        others = [x for x in ctx.scene.objects if x.get("og_navmesh_link") in names and x is not ctx.active_object]
        if others:
            w = col.row(); w.alert = True
            w.label(text=f"{len(others)} other actor(s) use this nav-mesh too", icon="ERROR")
        self.layout.prop(self, "dont_ask")

    def execute(self, ctx):
        objs = [o.name for o in self._objs()]
        if self.unlink_op:
            mod, name = self.unlink_op.split(".", 1)
            getattr(getattr(bpy.ops, mod), name)(**(json.loads(self.unlink_args) if self.unlink_args else {}))
        for nm in objs:
            o = bpy.data.objects.get(nm)          # the unlink may have deleted it already (waypoint empties)
            if o is not None:
                bpy.data.objects.remove(o, do_unlink=True)
        if self.dont_ask:
            from ..paths_core import prefs
            p = prefs()
            if p is not None:
                p.confirm_delete_helpers = False
        self.report({"INFO"}, f"Deleted {len(objs)} object(s)")
        return {"FINISHED"}


def bin_button(layout, objects, unlink_op="", what="helper", **unlink_args):
    """A bin next to an X: run unlink_op(**unlink_args), then delete objects (objects or names)."""
    names = [o if isinstance(o, str) else o.name for o in objects if o is not None]
    row = layout.row(align=True)
    row.enabled = bool(names)
    op = row.operator("og.delete_linked_helper", text="", icon="TRASH")
    op.objects = "\n".join(names)
    op.unlink_op = unlink_op
    op.unlink_args = json.dumps(unlink_args) if unlink_args else ""
    op.what = what


def navmesh_users(scene, nm_name):
    """Actors linked to the navmesh named nm_name."""
    return [o for o in scene.objects if o.get("og_navmesh_link") == nm_name]


def path_key(o):
    """The ordered path sources (curve / empty names) of an actor's main path."""
    return tuple(s.obj.name for s in getattr(o, "og_waypoint_sources", ()) if s.obj)


def path_users(scene, actor):
    """Other actors whose main path is the same list of curves / waypoints."""
    key = path_key(actor)
    if not key:
        return []
    return [o for o in scene.objects
            if o is not actor and is_actor(o)
            and path_key(o) == key]


class OG_OT_PathShare(Operator):
    """The other actors on this path use this actor's one instead (path-actor
    link), so the path is exported once"""
    bl_idname  = "og.path_share"
    bl_label   = "Make Other Connected Actors Use This as Path-Actor"
    bl_options = {"REGISTER", "UNDO"}

    actor_name: bpy.props.StringProperty()

    def execute(self, ctx):
        from ..data import _actor_set_link
        actor = bpy.data.objects.get(self.actor_name)
        if actor is None:
            return {"CANCELLED"}
        moved, skipped = [], []
        for o in path_users(ctx.scene, actor):
            if len(getattr(o, "og_extra_paths", ())):
                skipped.append(o.name)      # path-actor would replace its other paths too
                continue
            o.og_waypoint_sources.clear()
            _actor_set_link(o, "path-actor", 0, actor.name)
            o.update_tag()          # (the panels' cached scans follow it)
            moved.append(o.name)
        msg = f"{len(moved)} actor(s) now use the path of {actor.name}"
        if skipped:
            msg += f"; kept {', '.join(skipped)} (they have more paths, path-actor would replace them all)"
        self.report({"WARNING"} if skipped else {"INFO"}, msg)
        return {"FINISHED"}


class OG_OT_NavMeshShare(Operator):
    """The other actors on this navmesh use this actor's one instead
    (nav-mesh-actor link), so the navmesh is built once"""
    bl_idname  = "og.navmesh_share"
    bl_label   = "Make Other Connected Actors Use This as Nav-Mesh-Actor"
    bl_options = {"REGISTER", "UNDO"}

    actor_name: bpy.props.StringProperty()

    def execute(self, ctx):
        from ..data import _actor_set_link
        actor = bpy.data.objects.get(self.actor_name)
        nm_name = actor.get("og_navmesh_link", "") if actor else ""
        if not nm_name:
            return {"CANCELLED"}
        others = [o for o in navmesh_users(ctx.scene, nm_name) if o is not actor]
        for o in others:
            del o["og_navmesh_link"]
            _actor_set_link(o, "nav-mesh-actor", 0, actor.name)
            o.update_tag()          # (the panels' cached scans follow it)
        self.report({"INFO"}, f"{len(others)} actor(s) now use the nav-mesh of {actor.name}")
        return {"FINISHED"}


class OG_OT_AddWaypoint(Operator):
    """Add a waypoint empty linked to the selected enemy. Spawns at the 3D cursor, or at the actor position if Spawn at Position is enabled."""
    bl_idname = "og.add_waypoint"
    bl_options = {"REGISTER", "UNDO"}
    bl_label  = "Add Waypoint"

    enemy_name: bpy.props.StringProperty()
    path_index: bpy.props.IntProperty(default=-1,
        description="-1 = the main path, otherwise which extra path (og_extra_paths) to add to")

    def execute(self, ctx):
        if not self.enemy_name:
            self.report({"ERROR"}, "No enemy name provided")
            return {"CANCELLED"}

        # Find next available index for the main (_wp_NN) or an extra
        # (_wp_<lump>_NN) path.
        # Scope to level objects so multi-level .blends don't cross-count
        actor_obj = bpy.data.objects.get(self.enemy_name)
        xpath = None
        if self.path_index >= 0 and actor_obj is not None \
                and self.path_index < len(getattr(actor_obj, "og_extra_paths", [])):
            xpath = actor_obj.og_extra_paths[self.path_index]
        if xpath is not None:
            suffix = f"_wp_{xpath.name.strip() or 'path'}_"
        else:
            suffix = "_wp_"
        prefix = self.enemy_name + suffix
        existing = {o.name for o in _level_objects(ctx.scene) if o.name.startswith(prefix)}
        idx = 0
        while f"{prefix}{idx:02d}" in existing:
            idx += 1

        wp_name = f"{prefix}{idx:02d}"

        # Create empty — at actor position or 3D cursor depending on user preference
        use_actor_pos = ctx.scene.og_props.waypoint_spawn_at_actor and actor_obj is not None
        spawn_loc = actor_obj.location.copy() if use_actor_pos else ctx.scene.cursor.location.copy()

        empty = new_empty(ctx, wp_name, _COL_PATH_WAYPOINTS, "PLAIN_AXES", 0.5, spawn_loc)
        empty["og_waypoint_for"] = self.enemy_name           # links back to the actor

        # ---- Waypoint ghost preview ----------------------------------------
        # Parse the entity type from the actor name (ACTOR_<etype>_<uid>)
        # and attach a white, 50%-transparent ghost of its mesh so the user
        # can see where the entity will stand at each waypoint.
        if _mp.previews_on():
            parts = self.enemy_name.split("_")  # ["ACTOR", "<etype>", "<uid>"]
            etype = parts[1] if len(parts) >= 3 else ""
            if etype:
                try:
                    _mp.attach_waypoint_preview(ctx, etype, empty)
                except Exception as e:
                    log(f"waypoint model_preview: {e}")

        # Do NOT change active object — user needs to keep the actor selected
        # so they can quickly add more waypoints without re-selecting.
        loc_desc = "actor position" if use_actor_pos else "cursor"
        self.report({"INFO"}, f"Added {wp_name} at {loc_desc}")

        # New: also append this empty to the actor's reorderable waypoint
        # source list, so the new UI stays in sync with manual spawns.
        if xpath is not None:
            src = xpath.sources.add()
            src.obj = empty
            xpath.sources_index = len(xpath.sources) - 1
        elif actor_obj is not None:
            src = actor_obj.og_waypoint_sources.add()
            src.obj = empty
            actor_obj.og_waypoint_sources_index = len(actor_obj.og_waypoint_sources) - 1

        return {"FINISHED"}

class OG_OT_DeleteWaypoint(Operator):
    """Remove a waypoint empty."""
    bl_idname = "og.delete_waypoint"
    bl_options = {"REGISTER", "UNDO"}
    bl_label  = "Delete Waypoint"

    wp_name: bpy.props.StringProperty()

    def execute(self, ctx):
        ob = bpy.data.objects.get(self.wp_name)
        if ob:
            bpy.data.objects.remove(ob, do_unlink=True)
            self.report({"INFO"}, f"Deleted {self.wp_name}")
        return {"FINISHED"}


# ───────────────────────────────────────────────────────────────────────
# Waypoint-source list operators (the new reorderable list)
# These operate on the active ACTOR_ empty's og_waypoint_sources collection.
# ───────────────────────────────────────────────────────────────────────

def _get_actor_for_waypoint_ops(ctx):
    """Return the ACTOR_ / CAMERA_ object whose path lists we're editing, or
    None. Used by the source-list operators below."""
    sel = ctx.active_object
    if sel is None:
        return None
    if not (sel.name.startswith("ACTOR_") or sel.name.startswith("CAMERA_")):
        return None
    if is_waypoint(sel.name):
        return None
    return sel


def _path_list(actor, path_index):
    """(sources collection, owner, index attribute) for the main path
    (path_index -1) or an extra path."""
    if path_index is not None and path_index >= 0:
        xps = getattr(actor, "og_extra_paths", None)
        if xps is None or path_index >= len(xps):
            return None, None, None
        return xps[path_index].sources, xps[path_index], "sources_index"
    return actor.og_waypoint_sources, actor, "og_waypoint_sources_index"


class OG_OT_WaypointSourceRemove(Operator):
    """Remove the highlighted entry from the actor's waypoint source list.
    If the entry points to an addon-created _wp_NN empty, the empty is also
    deleted from the scene (it has no other use). Curves are never deleted
    — they may be reused or are user-authored data; only the list entry
    is removed."""
    bl_idname  = "og.waypoint_source_remove"
    bl_label   = "Remove Waypoint Source"
    bl_options = {"REGISTER", "UNDO"}

    path_index: bpy.props.IntProperty(default=-1)

    @classmethod
    def poll(cls, ctx):
        return _get_actor_for_waypoint_ops(ctx) is not None

    def execute(self, ctx):
        actor = _get_actor_for_waypoint_ops(ctx)
        coll, owner, attr = _path_list(actor, self.path_index)
        if coll is None:
            return {"CANCELLED"}
        idx = getattr(owner, attr)
        if not (0 <= idx < len(coll)):
            return {"CANCELLED"}
        src_obj = coll[idx].obj
        coll.remove(idx)
        setattr(owner, attr, max(0, min(idx, len(coll) - 1)))

        # Delete the underlying object IF it's an addon-created waypoint
        # empty (matches the ACTOR_*_wp_NN convention). Curves and other
        # user-linked objects are left alone — the user can delete them
        # via the normal viewport workflow if they want to.
        def _users(ob):
            """Objects whose paths still list ob (a duplicated actor shares the original's waypoints)."""
            out = 0
            for x in bpy.data.objects:
                out += sum(1 for e in getattr(x, "og_waypoint_sources", ()) if e.obj == ob)
                for ep in getattr(x, "og_extra_paths", ()):
                    out += sum(1 for e in ep.sources if e.obj == ob)
            return out
        if (src_obj is not None
                and src_obj.type == "EMPTY"
                and src_obj.name.startswith("ACTOR_")
                and "_wp_" in src_obj.name
                and _users(src_obj) == 0):
            try:
                bpy.data.objects.remove(src_obj, do_unlink=True)
            except ReferenceError:
                pass  # already gone

        return {"FINISHED"}


class OG_OT_WaypointSourceMove(Operator):
    """Reorder the active waypoint source up or down in the list. The list
    order is the export order — moving a curve earlier means its points are
    emitted earlier in the actor's path."""
    bl_idname  = "og.waypoint_source_move"
    bl_label   = "Move Waypoint Source"
    bl_options = {"REGISTER", "UNDO"}

    direction: bpy.props.EnumProperty(
        items=[("UP", "Up", ""), ("DOWN", "Down", "")],
    )
    path_index: bpy.props.IntProperty(default=-1)

    @classmethod
    def poll(cls, ctx):
        return _get_actor_for_waypoint_ops(ctx) is not None

    def execute(self, ctx):
        actor = _get_actor_for_waypoint_ops(ctx)
        sources, owner, attr = _path_list(actor, self.path_index)
        if sources is None:
            return {"CANCELLED"}
        idx = getattr(owner, attr)
        if not (0 <= idx < len(sources)):
            return {"CANCELLED"}
        if self.direction == "UP" and idx > 0:
            sources.move(idx, idx - 1)
            setattr(owner, attr, idx - 1)
        elif self.direction == "DOWN" and idx < len(sources) - 1:
            sources.move(idx, idx + 1)
            setattr(owner, attr, idx + 1)
        return {"FINISHED"}


def reverse_curve(cu):
    """Reverse a curve's direction: its splines' point order (and the spline order)."""
    data = []
    for sp in cu.splines:
        d = {"type": sp.type, "cyclic": sp.use_cyclic_u, "order": sp.order_u, "endpoint": sp.use_endpoint_u,
             "bezier": sp.use_bezier_u, "res": sp.resolution_u, "mat": sp.material_index, "smooth": sp.use_smooth}
        if sp.type == "BEZIER":
            d["pts"] = [(p.co.copy(), p.handle_right.copy(), p.handle_left.copy(), p.handle_right_type,
                         p.handle_left_type, p.tilt, p.radius, p.weight_softbody) for p in reversed(sp.bezier_points)]
        else:
            d["pts"] = [(tuple(p.co), p.tilt, p.radius, p.weight, p.weight_softbody) for p in reversed(sp.points)]
        data.append(d)
    cu.splines.clear()
    for d in reversed(data):
        sp = cu.splines.new(d["type"])
        if d["type"] == "BEZIER":
            sp.bezier_points.add(len(d["pts"]) - 1)
            # reversed: the old right handle is the new left one
            for p, (co, hl, hr, tl, tr, tilt, rad, ws) in zip(sp.bezier_points, d["pts"]):
                p.handle_left_type, p.handle_right_type = tl, tr
                p.co, p.handle_left, p.handle_right = co, hl, hr
                p.tilt, p.radius, p.weight_softbody = tilt, rad, ws
        else:
            sp.points.add(len(d["pts"]) - 1)
            for p, (co, tilt, rad, w, ws) in zip(sp.points, d["pts"]):
                p.co, p.tilt, p.radius, p.weight, p.weight_softbody = co, tilt, rad, w, ws
            sp.order_u = d["order"]
            sp.use_endpoint_u, sp.use_bezier_u = d["endpoint"], d["bezier"]
        sp.use_cyclic_u, sp.resolution_u = d["cyclic"], d["res"]
        sp.material_index, sp.use_smooth = d["mat"], d["smooth"]


class OG_OT_PathReverse(Operator):
    """Reverse the path: the list order of its waypoints / curves, and the direction of its curves
    (a curve shared with another actor's path is reversed there too). Manual knots are mirrored"""
    bl_idname  = "og.path_reverse"
    bl_label   = "Reverse Path"
    bl_options = {"REGISTER", "UNDO"}

    path_index: bpy.props.IntProperty(default=-1)

    @classmethod
    def poll(cls, ctx):
        return _get_actor_for_waypoint_ops(ctx) is not None

    def execute(self, ctx):
        actor = _get_actor_for_waypoint_ops(ctx)
        sources, owner, attr = _path_list(actor, self.path_index)
        if sources is None or not len(sources):
            return {"CANCELLED"}
        n = len(sources)
        for i in range(n - 1):                 # reverse the list: move each last one to position i
            sources.move(n - 1, i)
        setattr(owner, attr, n - 1 - getattr(owner, attr))
        done = set()
        for s in sources:
            o = s.obj
            if o is not None and o.type == "CURVE" and o.data.name not in done:
                reverse_curve(o.data)
                done.add(o.data.name)
        kname = "knots" if self.path_index >= 0 else "og_path_knots"
        knots = getattr(owner, kname, None)
        if knots is not None and len(knots):
            vals = [k.value for k in knots]
            lo, hi = min(vals), max(vals)
            for k, v in zip(knots, reversed(vals)):
                k.value = lo + hi - v
        self.report({"INFO"}, f"Reversed the path ({n} source(s), {len(done)} curve(s))")
        return {"FINISHED"}


class OG_OT_WaypointSourceFrame(Operator):
    """Frame the active waypoint source's object in the viewport without
    losing the actor selection. Mirror of the 🔍 button on each existing
    waypoint row in the old layout."""
    bl_idname  = "og.waypoint_source_frame"
    bl_label   = "Frame Waypoint Source"
    bl_options = {"INTERNAL"}
    og_ui_only = True               # (selection + view: required.track_operators rechecks nothing)

    path_index: bpy.props.IntProperty(default=-1)

    @classmethod
    def poll(cls, ctx):
        return _get_actor_for_waypoint_ops(ctx) is not None

    def execute(self, ctx):
        actor = _get_actor_for_waypoint_ops(ctx)
        sources, owner, attr = _path_list(actor, self.path_index)
        if sources is None:
            return {"CANCELLED"}
        idx = getattr(owner, attr)
        if not (0 <= idx < len(sources)) or sources[idx].obj is None \
                or sources[idx].obj.name not in ctx.scene.objects:
            return {"CANCELLED"}
        src_obj = sources[idx].obj
        # Save the actor as active so it gets re-selected after the frame op
        actor_name = actor.name
        # Select only the source object, frame it, then restore actor selection
        select_only(src_obj, ctx)
        frame_selected(ctx)
        # Restore selection on the actor
        src_obj.select_set(False)
        actor_back = bpy.data.objects.get(actor_name)
        if actor_back is not None:
            actor_back.select_set(True)
            ctx.view_layer.objects.active = actor_back
        return {"FINISHED"}


# Search-popup enum items must stay referenced while the popup is open
# (Blender keeps only pointers to the strings).
_SEARCH_ITEMS: list = []


def _curve_items_in_scene(self, ctx):
    """EnumProperty items callback: every CURVE object in the scene, the
    ones already in this path marked. Used by the Link Curve search popup."""
    actor = bpy.data.objects.get(self.actor_name)
    coll = _path_list(actor, self.path_index)[0] if actor else None
    have = {s.obj.name for s in coll if s.obj} if coll is not None else set()
    scene = ctx.scene if ctx else bpy.context.scene
    items = [(o.name, o.name + ("  (already in this path)" if o.name in have else ""), f"Link curve {o.name}", "CURVE_DATA", i)
             for i, o in enumerate(sorted((o for o in scene.objects if o.type == "CURVE"), key=lambda o: o.name))]
    if not items:
        items = [("__none__", "(no curves in scene)", "Add a curve via Add > Curve > Bezier first", "ERROR", 0)]
    _SEARCH_ITEMS[:] = items
    return _SEARCH_ITEMS


class OG_OT_WaypointSourceLinkCurve(Operator):
    """Append a curve to this actor's path: the shift-selected one, or one
    searched by name. At export, each spline control point becomes one
    waypoint in the actor's path, in spline order."""
    bl_idname      = "og.waypoint_source_link_curve"
    bl_label       = "Link Curve"
    bl_description = "Link a curve to this path (search by name). Each control point becomes a waypoint at export"
    bl_options     = {"REGISTER", "UNDO"}
    bl_property    = "curve_name"

    actor_name: bpy.props.StringProperty()
    path_index: bpy.props.IntProperty(default=-1)
    # SKIP_SAVE: otherwise Blender reuses the last direct pick when the
    # Search button is clicked, linking that curve instead of searching.
    target_name: bpy.props.StringProperty(
        description="Link this curve directly (shift-selected) instead of searching",
        options={"SKIP_SAVE"})
    curve_name: bpy.props.EnumProperty(
        name="Curve",
        description="Which curve to link",
        items=_curve_items_in_scene,
    )

    def invoke(self, ctx, event):
        if not self.actor_name:
            self.report({"ERROR"}, "No actor specified")
            return {"CANCELLED"}
        if self.target_name:
            return self.execute(ctx)
        ctx.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

    def execute(self, ctx):
        actor = bpy.data.objects.get(self.actor_name)
        if actor is None:
            self.report({"ERROR"}, f"Actor '{self.actor_name}' not found")
            return {"CANCELLED"}
        name = self.target_name or self.curve_name
        if name in ("", "__none__"):
            self.report({"ERROR"}, "No curve selected — add a curve to the scene first")
            return {"CANCELLED"}
        curve = bpy.data.objects.get(name)
        if curve is None or curve.type != "CURVE":
            self.report({"ERROR"}, f"'{name}' is not a curve")
            return {"CANCELLED"}
        # Append a row pointing to the curve, make it the active row.
        coll, owner, attr = _path_list(actor, self.path_index)
        if coll is None:
            self.report({"ERROR"}, "That path no longer exists")
            return {"CANCELLED"}
        src = coll.add()
        src.obj = curve
        setattr(owner, attr, len(coll) - 1)
        from ..path_curves import to_paths_collection
        to_paths_collection(ctx.scene, curve)
        self.report({"INFO"}, f"Linked curve '{curve.name}' to {actor.name}")
        return {"FINISHED"}


def _add_path_name_items(self, ctx):
    """Names for a new extra path: the ones this actor's DB entry lists that
    it doesn't have yet first, then the standard engine names, then Custom."""
    from .. import db as _db
    from ..export.path_modes import STANDARD_PATH_NAMES
    actor = bpy.data.objects.get(self.actor_name)
    have = ({_db.main_path_lump(actor)} | {p.name for p in actor.og_extra_paths}) if actor else set()
    etype = (actor_etype(actor) or "") if actor else ""
    wanted = [n for n in _db.path_names(etype) if n not in have]
    rest = [n for n in STANDARD_PATH_NAMES if n not in have and n not in wanted]
    items = [(n, n, f"{n} (this actor reads it)", i) for i, n in enumerate(wanted)]
    items += [(n, n, n, len(items) + i) for i, n in enumerate(rest)]
    items.append(("__custom__", "Custom…", "Type a lump name below", len(items)))
    _ADD_PATH_ITEMS[:] = items          # (kept: Blender reads the strings after this returns)
    return _ADD_PATH_ITEMS


_ADD_PATH_ITEMS: list = []


class OG_OT_AddExtraPath(Operator):
    """Add another path lump to this object (swamp-bat pathb, battlecontroller
    patha..pathh, pathspawn, or any custom name). Each path has its own
    waypoints / curves and mode, and exports to <name> (+ <name>-k)."""
    bl_idname  = "og.add_extra_path"
    bl_label   = "Add Path"
    bl_options = {"REGISTER", "UNDO"}

    actor_name: bpy.props.StringProperty()
    path_name: bpy.props.EnumProperty(name="Lump", items=_add_path_name_items)
    custom_name: bpy.props.StringProperty(name="Custom name", default="")

    def invoke(self, ctx, event):
        return ctx.window_manager.invoke_props_dialog(self, width=280)

    def draw(self, ctx):
        col = self.layout.column()
        col.prop(self, "path_name")
        if self.path_name == "__custom__":
            col.prop(self, "custom_name")

    def execute(self, ctx):
        actor = bpy.data.objects.get(self.actor_name)
        if actor is None:
            return {"CANCELLED"}
        name = (self.custom_name if self.path_name == "__custom__" else self.path_name).strip()
        if not name:
            self.report({"ERROR"}, "Enter a lump name"); return {"CANCELLED"}
        from .. import db as _db
        if name == _db.main_path_lump(actor) or any(p.name == name for p in actor.og_extra_paths):
            self.report({"ERROR"}, f"'{name}' already exists on this object"); return {"CANCELLED"}
        p = actor.og_extra_paths.add()
        p.name = name
        self.report({"INFO"}, f"Added path '{name}'")
        return {"FINISHED"}


def path_knot_target(actor, path_index):
    """(owner, manual_attr, list_attr, index_attr, built) for a path's manual
    knot editor; built = path_modes.build() output for that path."""
    from ..export import path_modes as _pm
    from .. import db as _db
    lin = _db.path_linear_only((actor_etype(actor) or ""))
    if 0 <= path_index < len(getattr(actor, "og_extra_paths", [])):
        xp = actor.og_extra_paths[path_index]
        built = _pm.build(_pm.gather_from(xp.sources), xp.mode, linear_only=lin)
        return xp, "knots_manual", "knots", "knots_index", built
    built = _pm.build(_pm.gather_sources(actor), actor.og_path_mode, linear_only=lin)
    return actor, "og_path_knots_manual", "og_path_knots", "og_path_knots_index", built


class OG_OT_PathKnotsPreset(Operator):
    """Fill a path's manual knot list (path-k) from a preset and turn manual
    knots on. Clamped = starts/ends on the end points; Uniform = unclamped;
    Automatic = what the path mode exports now; Fit = keep your values but
    match the current point count"""
    bl_idname  = "og.path_knots_preset"
    bl_label   = "Set Knots"
    bl_options = {"REGISTER", "UNDO"}

    actor_name: bpy.props.StringProperty()
    path_index: bpy.props.IntProperty(default=-1)
    preset: bpy.props.EnumProperty(items=[
        ("AUTO", "Automatic", "Copy the knots the current path mode would export"),
        ("CLAMPED", "Clamped", "0 0 0 0 1 2 ... n n n n — reaches both end points"),
        ("UNIFORM", "Uniform", "Unclamped uniform — smooth, doesn't reach the end points"),
        ("FIT", "Fit", "Keep the values, add/remove entries to match the current points"),
    ], default="AUTO")

    def execute(self, ctx):
        from ..export import path_modes as _pm
        actor = bpy.data.objects.get(self.actor_name)
        if actor is None:
            return {"CANCELLED"}
        owner, man_attr, list_attr, idx_attr, (pts, auto_k, _m, _w) = path_knot_target(actor, self.path_index)
        if not auto_k:
            self.report({"WARNING"}, "This path has no knots (Linear) — pick a curve path mode first")
            return {"CANCELLED"}
        coll = getattr(owner, list_attr)
        if self.preset == "FIT":
            vals = _pm.resize_knots([k.value for k in coll], len(auto_k))
        else:
            vals = _pm.knot_presets(len(pts), auto_k).get(self.preset)
            if vals is None or len(vals) != len(auto_k):
                self.report({"WARNING"}, f"'{self.preset}' doesn't fit this path ({len(pts)} points) — using Automatic")
                vals = list(auto_k)
        coll.clear()
        for v in vals:
            coll.add().value = v
        setattr(owner, idx_attr, 0)
        setattr(owner, man_attr, True)
        return {"FINISHED"}


class OG_OT_RemoveExtraPath(Operator):
    """Remove an extra path. Its addon-made waypoint empties are deleted;
    linked curves are kept."""
    bl_idname  = "og.remove_extra_path"
    bl_label   = "Remove Path"
    bl_options = {"REGISTER", "UNDO"}

    actor_name: bpy.props.StringProperty()
    path_index: bpy.props.IntProperty()

    def execute(self, ctx):
        actor = bpy.data.objects.get(self.actor_name)
        if actor is None or not (0 <= self.path_index < len(actor.og_extra_paths)):
            return {"CANCELLED"}
        p = actor.og_extra_paths[self.path_index]
        doomed = {s.obj for s in p.sources
                  if s.obj is not None and s.obj.type == "EMPTY" and s.obj.name.startswith(actor.name + "_wp_")}
        # plus this path's own spawned empties that were dropped from the list
        if p.name.strip():
            own = f"{actor.name}_wp_{p.name.strip()}_"
            doomed |= {o for o in bpy.data.objects if o.type == "EMPTY" and o.name.startswith(own)}
        for o in doomed:
            try:
                bpy.data.objects.remove(o, do_unlink=True)
            except ReferenceError:
                pass
        actor.og_extra_paths.remove(self.path_index)
        return {"FINISHED"}


class OG_OT_LinkVolume(Operator):
    """Append a link from a VOL_ mesh to a camera, checkpoint, or nav-enemy.
    Select the VOL_ mesh first, then shift-click the target, then click Link.
    A volume can hold multiple links — each fires its own action on enter."""
    bl_idname   = "og.link_volume"
    bl_options = {"REGISTER", "UNDO"}
    bl_label    = "Link Volume"
    bl_description = "Select VOL_ mesh first, then shift-click the target (camera/checkpoint/enemy), then click"

    def execute(self, ctx):
        selected = ctx.selected_objects
        vols    = [o for o in selected if o.type == "MESH" and o.name.startswith("VOL_")]
        targets = [o for o in selected if _is_linkable(o)]

        if not vols:
            self.report({"ERROR"}, "No VOL_ mesh in selection")
            return {"CANCELLED"}
        if len(vols) > 1:
            self.report({"ERROR"}, "Multiple volumes selected — select exactly one")
            return {"CANCELLED"}
        if not targets:
            self.report({"ERROR"}, "No linkable target (camera, checkpoint, or nav-enemy) in selection")
            return {"CANCELLED"}
        if len(targets) > 1:
            self.report({"ERROR"}, "Multiple targets selected — select exactly one")
            return {"CANCELLED"}

        vol    = vols[0]
        target = targets[0]
        links  = _vol_links(vol)

        # Block duplicate link to the same camera/checkpoint on this vol
        # (Scenario B from design — pointless duplicate). Aggro enemy targets
        # are also blocked from exact duplicates: each link entry must have
        # a unique target_name on a given vol.
        if _vol_has_link_to(vol, target.name):
            self.report({"WARNING"}, f"{vol.name} is already linked to {target.name}")
            return {"CANCELLED"}

        # For cameras/checkpoints, also block the cross-volume duplicate
        # (one camera/checkpoint should have one trigger volume system-wide).
        if not _is_aggro_target(target):
            existing = _vol_for_target(ctx.scene, target.name)
            if existing and existing != vol:
                self.report({"WARNING"},
                    f"{target.name} already has {existing.name} linked — unlink first")
                return {"CANCELLED"}

        entry = links.add()
        entry.target_name = target.name
        entry.behaviour   = "cue-chase"
        _rename_vol_for_links(vol)
        self.report({"INFO"}, f"Linked {vol.name} → {target.name}  ({len(links)} link{'s' if len(links)!=1 else ''})")
        return {"FINISHED"}

class OG_OT_UnlinkVolume(Operator):
    """Unlink a VOL_ mesh from its target. Works on selected VOL_ meshes."""
    bl_idname   = "og.unlink_volume"
    bl_options = {"REGISTER", "UNDO"}
    bl_label    = "Unlink Volume"
    bl_description = "Remove the link from the selected VOL_ mesh and restore its generic name"
    vol_name: bpy.props.StringProperty(options={"HIDDEN", "SKIP_SAVE"},
                                       description="Only this volume (the panel's): else the selected ones")

    def invoke(self, ctx, event):
        n = 1 if self.vol_name else sum(1 for o in ctx.selected_objects if o.name.startswith("VOL_"))
        return ctx.window_manager.invoke_confirm(self, event, title="Clear All Links",
                                                 message=f"Remove every link of {n} volume(s)?")

    def execute(self, ctx):
        count = 0
        objs = [bpy.data.objects[self.vol_name]] if self.vol_name in bpy.data.objects else (
            [] if self.vol_name else ctx.selected_objects)
        for o in objs:
            if o.type == "MESH" and o.name.startswith("VOL_"):
                links = _vol_links(o)
                if len(links) > 0:
                    links.clear()
                    _rename_vol_for_links(o)
                    count += 1
        if count:
            self.report({"INFO"}, f"Unlinked all entries from {count} volume(s)")
        else:
            self.report({"WARNING"}, "No linked VOL_ meshes in selection")
        return {"FINISHED"}

class OG_OT_CleanOrphanedLinks(Operator):
    """Remove link entries from VOL_ meshes whose targets have been deleted."""
    bl_idname   = "og.clean_orphaned_links"
    bl_options = {"REGISTER", "UNDO"}
    bl_label    = "Clean Orphaned Links"
    bl_description = "Remove links from volumes whose target (camera/checkpoint/enemy) has been deleted"

    def execute(self, ctx):
        cleaned = _clean_orphaned_vol_links(ctx.scene)
        if cleaned:
            msg = ", ".join(f"{v}→{t}" for v, t in cleaned)
            self.report({"INFO"}, f"Cleaned {len(cleaned)} orphaned link(s): {msg}")
        else:
            self.report({"INFO"}, "No orphaned links found")
        return {"FINISHED"}

class OG_OT_RemoveVolLink(Operator):
    """Remove a single link entry from a volume.
    Used by per-link X buttons in the volume / camera / checkpoint / enemy panels.
    Volume is renamed automatically based on remaining link count.
    Removing the last link leaves the volume orphaned (per design — user
    can re-link or delete it manually).
    """
    bl_idname   = "og.remove_vol_link"
    bl_label    = "Remove Link"
    bl_options  = {"REGISTER", "UNDO"}
    bl_description = "Remove this single link from the volume"

    vol_name:    bpy.props.StringProperty()
    target_name: bpy.props.StringProperty()

    def execute(self, ctx):
        vol = ctx.scene.objects.get(self.vol_name)
        if not vol:
            self.report({"ERROR"}, f"Volume '{self.vol_name}' not found")
            return {"CANCELLED"}
        if _vol_remove_link_to(vol, self.target_name):
            self.report({"INFO"}, f"Removed link {self.vol_name} → {self.target_name}")
        else:
            self.report({"WARNING"}, f"No link to {self.target_name} on {self.vol_name}")
        return {"FINISHED"}

class OG_OT_AddLinkFromSelection(Operator):
    """Append a link from a volume to a target (specified by name).
    Used by panel buttons that have both objects in scope.
    """
    bl_idname   = "og.add_link_from_selection"
    bl_label    = "Link"
    bl_options  = {"REGISTER", "UNDO"}
    bl_description = "Append a link from this volume to the named target"

    vol_name:    bpy.props.StringProperty()
    target_name: bpy.props.StringProperty()

    def execute(self, ctx):
        vol    = ctx.scene.objects.get(self.vol_name)
        target = ctx.scene.objects.get(self.target_name)
        if not vol:
            self.report({"ERROR"}, f"Volume '{self.vol_name}' not found")
            return {"CANCELLED"}
        if not target:
            self.report({"ERROR"}, f"Target '{self.target_name}' not found")
            return {"CANCELLED"}
        if not _is_linkable(target):
            self.report({"ERROR"}, f"{self.target_name} is not linkable")
            return {"CANCELLED"}
        if _vol_has_link_to(vol, self.target_name):
            self.report({"WARNING"}, f"{self.vol_name} already linked to {self.target_name}")
            return {"CANCELLED"}
        # Cross-volume duplicate check for camera/checkpoint
        if not _is_aggro_target(target):
            existing = _vol_for_target(ctx.scene, self.target_name)
            if existing and existing != vol:
                self.report({"WARNING"},
                    f"{self.target_name} already linked to {existing.name} — unlink first")
                return {"CANCELLED"}
        links = _vol_links(vol)
        entry = links.add()
        entry.target_name = self.target_name
        entry.behaviour   = "cue-chase"
        _rename_vol_for_links(vol)
        self.report({"INFO"}, f"Linked {vol.name} → {self.target_name}")
        return {"FINISHED"}

def _vol_search_items(self, ctx):
    """Search list for volume links. search_for "target": everything the
    volume can link to (cameras, checkpoints, nav-enemies ...); "volume":
    every VOL_ mesh, for linking one to the target. Linked ones marked."""
    scene = ctx.scene if ctx else bpy.context.scene
    if self.search_for == "volume":
        cands = sorted((o for o in scene.objects if o.type == "MESH" and o.name.startswith("VOL_")), key=lambda o: o.name)
        linked = {o.name for o in cands if _vol_has_link_to(o, self.target_name)}
        icon = "MESH_CUBE"
    else:
        vol = scene.objects.get(self.vol_name)
        cands = sorted((o for o in scene.objects if o is not vol and _is_linkable(o)), key=lambda o: o.name)
        linked = {o.name for o in cands if vol and _vol_has_link_to(vol, o.name)}
        icon = "LINKED"
    items = [(o.name, o.name + ("  (linked)" if o.name in linked else ""), f"Link {o.name}", icon, i)
             for i, o in enumerate(cands)]
    if not items:
        items = [("__none__", "(nothing to link)", "", "ERROR", 0)]
    _SEARCH_ITEMS[:] = items
    return _SEARCH_ITEMS


class OG_OT_VolLinkSearch(Operator):
    """Search by name and link a trigger volume: a target for this volume,
    or a volume for this target"""
    bl_idname   = "og.vol_link_search"
    bl_label    = "Search"
    bl_options  = {"REGISTER", "UNDO"}
    bl_property = "pick"

    vol_name:    bpy.props.StringProperty(options={"SKIP_SAVE"})
    target_name: bpy.props.StringProperty(options={"SKIP_SAVE"})
    search_for:  bpy.props.EnumProperty(items=[("target", "Target", ""), ("volume", "Volume", "")],
                                        options={"SKIP_SAVE"})
    pick:        bpy.props.EnumProperty(name="Link", items=_vol_search_items)

    def invoke(self, ctx, event):
        ctx.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

    def execute(self, ctx):
        if self.pick in ("", "__none__"):
            return {"CANCELLED"}
        vol, tgt = (self.pick, self.target_name) if self.search_for == "volume" else (self.vol_name, self.pick)
        return bpy.ops.og.add_link_from_selection(vol_name=vol, target_name=tgt)


class OG_OT_ClearActorLink(Operator):
    """Remove an entity link slot from an ACTOR_ empty."""
    bl_idname   = "og.clear_actor_link"
    bl_label    = "Clear Actor Link"
    bl_options  = {"REGISTER", "UNDO"}

    source_name: bpy.props.StringProperty()
    lump_key:    bpy.props.StringProperty()
    slot_index:  bpy.props.IntProperty(default=0)
    first_slot:  bpy.props.IntProperty(default=-1,
        description="allow-multiple slot start: re-pack the list after removing")

    def execute(self, ctx):
        obj = ctx.scene.objects.get(self.source_name)
        if not obj:
            self.report({"ERROR"}, f"Source '{self.source_name}' not found")
            return {"CANCELLED"}
        if self.first_slot >= 0:
            from ..data import _actor_remove_multi_link
            _actor_remove_multi_link(obj, self.lump_key, self.first_slot, self.slot_index)
        else:
            _actor_remove_link(obj, self.lump_key, self.slot_index)
        self.report({"INFO"}, f"Cleared {self.source_name} [{self.lump_key}[{self.slot_index}]]")
        return {"FINISHED"}


class OG_OT_AddCustomLink(Operator):
    """Add a link slot of your own to this actor (any lump name): exported like the
    actor's other links, lump name: ["string", actor names...]"""
    bl_idname   = "og.add_custom_link"
    bl_label    = "Add Custom Link"
    bl_options  = {"REGISTER", "UNDO"}

    source_name: bpy.props.StringProperty(options={"HIDDEN"})
    lump_name:   bpy.props.StringProperty(
        name="Lump Name", description="The res-lump key the link is written to (e.g. my-target-actor)")
    multiple:    bpy.props.BoolProperty(
        name="Multiple", default=False, description="Several actors can be linked (a list), not just one")
    auto_link:   bpy.props.BoolProperty(
        name="Auto link selected", default=False, options={"SKIP_SAVE"},
        description="Link the shift-selected actors to the new link (Multiple off: only the first one)")
    # the shift-selected ACTOR_ empties when the dialog opened, in name order (one per line)
    selected_names: bpy.props.StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    def invoke(self, ctx, event):
        from .actors import _selected_actor_empties
        self.lump_name = ""
        self.multiple = False
        src = bpy.data.objects.get(self.source_name)
        self.selected_names = "\n".join(o.name for o in _selected_actor_empties(ctx, exclude=src))
        return ctx.window_manager.invoke_props_dialog(self, width=320, title="Add Custom Link")

    def _names(self):
        return [n for n in self.selected_names.split("\n") if n]

    def draw(self, ctx):
        col = self.layout.column()
        col.prop(self, "lump_name")
        col.prop(self, "multiple")
        n = len(self._names())
        r = col.row()
        r.enabled = n > 0
        r.prop(self, "auto_link", text=f"Auto link selected ({n} actor{'' if n == 1 else 's'})")
        if self.auto_link and n > 1 and not self.multiple:
            h = col.row(); h.enabled = False
            h.label(text="Multiple off: only the first is linked", icon="INFO")

    def execute(self, ctx):
        from ..collections import actor_etype
        from ..data import _actor_link_slots, custom_link_slots
        obj = bpy.data.objects.get(self.source_name)
        if obj is None:
            self.report({"ERROR"}, f"Actor '{self.source_name}' not found")
            return {"CANCELLED"}
        key = self.lump_name.strip()
        if not key or any(c.isspace() or c in '"()\'' for c in key):
            self.report({"ERROR"}, "Lump name: one word, no spaces, quotes or parentheses")
            return {"CANCELLED"}
        if any(s[0] == key for s in _actor_link_slots(actor_etype(obj) or "")):
            self.report({"ERROR"}, f"'{key}' is already a link of this actor: use it (Other links)")
            return {"CANCELLED"}
        if any(k == key for k, _m in custom_link_slots(obj)):
            self.report({"ERROR"}, f"'{key}' is already a custom link of this actor")
            return {"CANCELLED"}
        s = obj.og_custom_link_slots.add()
        s.lump_key = key
        s.multiple = self.multiple
        # Auto link selected: the selection when the dialog opened (still existing, not this actor)
        names = [n for n in self._names() if n != obj.name and n in bpy.data.objects] if self.auto_link else []
        linked = 0
        if names and self.multiple:
            from ..data import _actor_add_multi_link
            linked = sum(1 for n in names if _actor_add_multi_link(obj, key, 0, n))
        elif names:
            from ..data import _actor_set_link
            _actor_set_link(obj, key, 0, names[0])
            linked = 1
        msg = f"Added custom link '{key}'" + (" (multiple)" if self.multiple else "")
        if linked:
            msg += f", linked {linked}"
        if any(r.key.strip() == key for r in getattr(obj, "og_lump_rows", ())):
            self.report({"WARNING"}, f"{msg}; a custom lump row '{key}' replaces it at export")
        elif len(names) > 1 and not self.multiple:
            self.report({"WARNING"}, f"{msg} ({names[0]}): Multiple is off, the other "
                                     f"{len(names) - 1} selected not linked")
        else:
            self.report({"INFO"}, msg)
        return {"FINISHED"}


class OG_OT_RemoveCustomLink(Operator):
    """Remove this custom link slot and its links"""
    bl_idname   = "og.remove_custom_link"
    bl_label    = "Remove Custom Link"
    bl_options  = {"REGISTER", "UNDO", "INTERNAL"}

    source_name: bpy.props.StringProperty()
    lump_key:    bpy.props.StringProperty()

    def execute(self, ctx):
        obj = bpy.data.objects.get(self.source_name)
        if obj is None:
            return {"CANCELLED"}
        slots = obj.og_custom_link_slots
        for i in reversed(range(len(slots))):
            if slots[i].lump_key.strip() == self.lump_key:
                slots.remove(i)
        links = obj.og_actor_links
        for i in reversed(range(len(links))):
            if links[i].lump_key == self.lump_key:
                links.remove(i)
        self.report({"INFO"}, f"Removed custom link '{self.lump_key}'")
        return {"FINISHED"}


# ─── Classes to register ───────────────────────────────────────────────────
CLASSES = (
    OG_OT_AddCustomLink,
    OG_OT_RemoveCustomLink,
    OG_OT_PathShare,
    OG_OT_MarkNavMesh,
    OG_OT_UnmarkNavMesh,
    OG_OT_LinkNavMesh,
    OG_OT_LinkNavMeshTo,
    OG_OT_VolLinkSearch,
    OG_OT_MoviePosAdd,
    OG_OT_MoviePosLink,
    OG_OT_MoviePosRemove,
    OG_OT_UnlinkNavMesh,
    OG_OT_DeleteLinkedHelper,
    OG_OT_NavMeshShare,
    OG_OT_AddWaypoint,
    OG_OT_DeleteWaypoint,
    OG_OT_WaypointSourceRemove,
    OG_OT_WaypointSourceMove,
    OG_OT_PathReverse,
    OG_OT_WaypointSourceFrame,
    OG_OT_WaypointSourceLinkCurve,
    OG_OT_AddExtraPath,
    OG_OT_RemoveExtraPath,
    OG_OT_PathKnotsPreset,
    OG_OT_LinkVolume,
    OG_OT_UnlinkVolume,
    OG_OT_CleanOrphanedLinks,
    OG_OT_RemoveVolLink,
    OG_OT_AddLinkFromSelection,
    OG_OT_ClearActorLink,
)
