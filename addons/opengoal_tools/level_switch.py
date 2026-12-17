"""Level auto switching (Developer Tools > Addon Settings, off by default):
selecting an object of another level (actor, checkpoint, load boundary,
geometry ...) makes that level the active one.

Custom actor auto switching (OpenGOAL Actors > Custom actor settings, off by
default): selecting a model / collision object or armature of another custom
actor (or of another of its variants) makes it the active one in the list.

Cheap: the depsgraph handlers only look further when the active object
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


# ── custom actors ───────────────────────────────────────────────────────────

_LAST_CA = [None]       # the active object last looked at (pointer)
_PENDING_CA = [None]    # (scene name, actor index, variant index or -1)


def _in(cols, c):
    return c is not None and (c in cols or any(ch in cols for ch in c.children_recursive))


def custom_actor_of(scene, obj):
    """(actor index, variant index or -1) of the custom actor whose model / collision object or armature obj is
    (a variant's collections / armature: that variant), or None. The active actor first: an object shared by two
    actors doesn't switch."""
    acts = getattr(scene, "og_custom_actors", None)
    if obj is None or not acts:
        return None
    from .custom_actors import uses_variants
    cols = set(obj.users_collection)
    cur = scene.og_custom_actor_index
    for i in ([cur] if 0 <= cur < len(acts) else []) + [k for k in range(len(acts)) if k != cur]:
        a = acts[i]
        if uses_variants(a):                     # (the setting on a template without variants: none)
            for j, v in enumerate(a.variants):
                if obj == v.armature or _in(cols, v.model) or _in(cols, v.collision):
                    return i, j
        if obj == a.armature or _in(cols, a.collection):
            return i, -1
    return None


def check_custom_actor(scene, obj):
    """(actor index, variant index or -1) to switch to for this active object, or None (none / already active)."""
    hit = custom_actor_of(scene, obj)
    if hit is None:
        return None
    i, j = hit
    a = scene.og_custom_actors[i]
    if i == scene.og_custom_actor_index and (j < 0 or j == a.variant_index):
        return None
    return hit


def apply_pending_ca():
    """Timer: make the pending custom actor (and variant) the active one."""
    p, _PENDING_CA[0] = _PENDING_CA[0], None
    if p is None:
        return None
    sc = bpy.data.scenes.get(p[0])
    if sc is not None and 0 <= p[1] < len(sc.og_custom_actors):
        if sc.og_custom_actor_index != p[1]:
            sc.og_custom_actor_index = p[1]
        a = sc.og_custom_actors[p[1]]
        if 0 <= p[2] < len(a.variants) and a.variant_index != p[2]:
            a.variant_index = p[2]
        for area in getattr(bpy.context.screen, "areas", ()):
            if area.type == "VIEW_3D":
                area.tag_redraw()
    return None


@persistent
def _on_depsgraph_ca(scene, _depsgraph):
    st = getattr(scene, "og_ca_settings", None)
    if st is None or not st.auto_switch:
        return
    vl = getattr(bpy.context, "view_layer", None)
    o = vl.objects.active if vl is not None else None
    key = o.as_pointer() if o is not None else None
    if key == _LAST_CA[0]:
        return                                   # (same active object: nothing to look at)
    _LAST_CA[0] = key
    hit = check_custom_actor(scene, o)
    if hit is not None:
        _PENDING_CA[0] = (scene.name, *hit)
        if not bpy.app.timers.is_registered(apply_pending_ca):
            bpy.app.timers.register(apply_pending_ca, first_interval=0.0)


def register():
    for h in (_on_depsgraph, _on_depsgraph_ca):
        if h not in bpy.app.handlers.depsgraph_update_post:
            bpy.app.handlers.depsgraph_update_post.append(h)


def unregister():
    for h in (_on_depsgraph, _on_depsgraph_ca):
        if h in bpy.app.handlers.depsgraph_update_post:
            bpy.app.handlers.depsgraph_update_post.remove(h)
    for t in (apply_pending, apply_pending_ca):
        if bpy.app.timers.is_registered(t):
            bpy.app.timers.unregister(t)
