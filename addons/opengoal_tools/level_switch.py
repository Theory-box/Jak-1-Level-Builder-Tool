"""Level auto switching (Developer Tools > Addon Settings, off by default):
selecting an object of another level (actor, checkpoint, load boundary,
geometry ...) makes that level the active one.

Cheap: the depsgraph handler only looks further when the active object
changed; the switch itself runs from a timer (not while the depsgraph is
being updated).
"""
from __future__ import annotations

import bpy
from bpy.app.handlers import persistent

_LAST = [None]          # the active object last looked at (pointer)
_PENDING = [None]       # (scene name, level collection name) to switch to


def level_of(scene, obj):
    """The level collection obj is in (the active level first: an object in
    two levels doesn't switch), or None."""
    from .collections import _all_level_collections, _active_level_col
    cols = set(obj.users_collection)
    if not cols:
        return None
    act = _active_level_col(scene)
    levels = _all_level_collections(scene)
    if act is not None:
        levels = [act] + [lv for lv in levels if lv is not act]
    for lv in levels:
        if lv in cols or any(c in cols for c in lv.children_recursive):
            return lv
    return None


def check(scene, obj):
    """The level to switch to for this active object, or None."""
    from .collections import _active_level_col
    if obj is None:
        return None
    lv = level_of(scene, obj)
    return lv if lv is not None and lv is not _active_level_col(scene) else None


def apply_pending():
    """Timer: make the pending level the active one."""
    p, _PENDING[0] = _PENDING[0], None
    if p is None:
        return None
    sc = bpy.data.scenes.get(p[0])
    if sc is not None and p[1] in bpy.data.collections:
        sc.og_props.active_level = p[1]      # (its update syncs Blender's active collection, lighting)
    return None


@persistent
def _on_depsgraph(scene, _depsgraph):
    props = getattr(scene, "og_props", None)
    if props is None or not props.og_auto_switch_level:
        return
    vl = getattr(bpy.context, "view_layer", None)
    o = vl.objects.active if vl is not None else None
    key = o.as_pointer() if o is not None else None
    if key == _LAST[0]:
        return                                   # (same active object: nothing to look at)
    _LAST[0] = key
    lv = check(scene, o)
    if lv is not None:
        _PENDING[0] = (scene.name, lv.name)
        if not bpy.app.timers.is_registered(apply_pending):
            bpy.app.timers.register(apply_pending, first_interval=0.0)


def register():
    if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)


def unregister():
    if _on_depsgraph in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph)
    if bpy.app.timers.is_registered(apply_pending):
        bpy.app.timers.unregister(apply_pending)
