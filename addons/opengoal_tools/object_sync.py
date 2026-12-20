"""Blender's own Delete (X) and Duplicate (Shift+D) on the addon's objects.

A depsgraph handler that only works when the number of objects changes
(moving / editing costs one len() per update). Then, in a timer (data can't
change inside the handler):
- deleted objects: their previews, helper empties (_CAM, _ALIGN, _PIVOT,
  _LOOKAT) and the volume links pointing at them go too
- duplicated objects ("<name>.001"): renamed with the addon's scheme
  (ACTOR_babak_3, CHECKPOINT_<nick>_cp2, CAMERA_4, AMBIENT_snd005), their
  duplicated helpers follow, and actors get their own preview
Objects are tracked by pointer, so a renamed object isn't seen as deleted.
"""
from __future__ import annotations

from .collections import free_object_name
from .export.paths import log
from .actor_rename import note_name
import re

import bpy

_PREFIXES = ("ACTOR_", "CHECKPOINT_", "CAMERA_", "AMBIENT_")
HELPERS = ("_CAM", "_ALIGN", "_PIVOT", "_LOOKAT")
_DUP_RE = re.compile(r"^(.*)\.\d{3,}$")

_STATE = {"count": -1, "objs": {}}      # pointer -> name of the tracked objects


def _tracked():
    # preview meshes are named "<actor>_preview(.001)": not actors (renaming one as a
    # copied actor gave it a preview of its own: the ghost platforms / buttons)
    return {o.as_pointer(): o.name for o in bpy.data.objects
            if o.name.startswith(_PREFIXES) and o.library is None
            and not (o.get("og_preview_mesh") or o.get("og_waypoint_preview_mesh"))}


def _helper_suffix(name):
    return next((s for s in HELPERS if name.endswith(s)), None)


def _new_name(base, o):
    """The addon name for a copy of the object named `base`, or None."""
    if "_wp_" in base or _helper_suffix(base):
        return None
    if base.startswith("ACTOR_"):
        parts = base.split("_", 2)
        return free_object_name(f"ACTOR_{parts[1]}_") if len(parts) == 3 else None
    if base.startswith("CHECKPOINT_"):
        from .collections import spawn_uid
        src = bpy.data.objects.get(base)
        uid = spawn_uid(src) if src is not None else None
        head = base[:len(base) - len(uid)] if uid and base.endswith(uid) else "CHECKPOINT_"
        n = 1
        while f"{head}cp{n}" in bpy.data.objects:
            n += 1
        return f"{head}cp{n}"
    if base.startswith("CAMERA_") and o.type == "CAMERA":
        return free_object_name("CAMERA_")
    m = re.match(r"^(AMBIENT_[a-z]+?)(\d+)$", base)
    if m:
        return free_object_name(m.group(1), width=len(m.group(2)))
    return None


def _on_deleted(names):
    from .export.volumes import _vol_remove_link_to
    from .model_preview import _is_any_preview
    for o in [o for o in bpy.data.objects if _is_any_preview(o) and o.parent is None]:
        bpy.data.objects.remove(o, do_unlink=True)
    vols = [o for o in bpy.data.objects if o.type == "MESH" and o.name.startswith("VOL_")]
    for name in names:
        if _helper_suffix(name):
            continue
        for suf in HELPERS:
            h = bpy.data.objects.get(name + suf)
            if h is not None:
                bpy.data.objects.remove(h, do_unlink=True)
        for v in vols:
            _vol_remove_link_to(v, name)


def _on_added(objs):
    """Rename Blender's copies; helpers follow their owner's new name."""
    renamed = {}                     # old base name -> new name
    later = []
    for o in objs:
        m = _DUP_RE.match(o.name)
        if not m:
            continue
        base = m.group(1)
        if _helper_suffix(base):
            later.append((o, base))
            continue
        new = _new_name(base, o)
        if new is None:
            continue
        o.name = new
        note_name(o)                 # (its own name: not a rename for the links to follow)
        renamed.setdefault(base, new)
        if new.startswith("ACTOR_"):
            _ensure_preview(o)
    for o, base in later:
        suf = _helper_suffix(base)
        owner = o.parent.name if o.parent is not None and o.parent.name in renamed.values() else renamed.get(base[:-len(suf)])
        if owner and (owner + suf) not in bpy.data.objects:
            o.name = owner + suf
            note_name(o)
            src = bpy.data.objects.get(owner)
            if suf == "_LOOKAT" and src is not None and src.get("og_cam_look_at"):
                src["og_cam_look_at"] = o.name


def _ensure_preview(o):
    from .model_preview import _is_any_preview, attach_preview
    if any(_is_any_preview(c) for c in o.children):
        return
    from .model_preview import previews_on
    if not previews_on():
        return
    etype = o.name.split("_", 2)[1]
    try:
        attach_preview(bpy.context, etype, o)
    except Exception as e:          # a preview failing must not break the duplicate
        log(f"preview for {o.name}: {e}")


def _sync():
    before = _STATE["objs"]
    now = _tracked()
    gone = [n for p, n in before.items() if p not in now and n not in bpy.data.objects]
    added = [bpy.data.objects.get(n) for p, n in now.items() if p not in before]
    n0 = len(bpy.data.objects)
    names0 = {o.name for o in added if o is not None}
    if gone:
        _on_deleted(gone)
    if added:
        _on_added([o for o in added if o is not None])
    changed = len(bpy.data.objects) != n0 or names0 != {o.name for o in added if o is not None}
    # (nothing deleted, removed or renamed here: the tracked objects are the ones just read)
    _STATE["objs"] = _tracked() if gone or changed else now
    _STATE["count"] = len(bpy.data.objects)
    if changed:
        _undo_push("OpenGOAL: copies / clean up")
    return None


def _undo_push(message):
    """Objects made / deleted / renamed in a timer are outside Blender's last undo
    step; Ctrl+Z on such a state can crash. A step after the change keeps undo
    consistent (Ctrl+Z then goes back to before the copy / delete)."""
    try:
        if bpy.context.mode != "OBJECT":
            return
        wm = bpy.context.window_manager
        win = wm.windows[0] if wm.windows else None
        if win is None:
            return
        with bpy.context.temp_override(window=win, screen=win.screen):
            bpy.ops.ed.undo_push(message=message)
    except Exception as e:
        log(f"undo push: {e}")


@bpy.app.handlers.persistent
def _on_depsgraph(scene, depsgraph):
    n = len(bpy.data.objects)
    if n == _STATE["count"]:
        return
    if _STATE["count"] < 0:
        _STATE["objs"] = _tracked()
        _STATE["count"] = n
        return
    _STATE["count"] = n
    if not bpy.app.timers.is_registered(_sync):
        bpy.app.timers.register(_sync, first_interval=0.0)


@bpy.app.handlers.persistent
def _on_load(*_a):
    """File load / undo / redo: every object is new; track again from scratch."""
    _STATE["count"] = -1
    _STATE["objs"] = {}


def register():
    if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)
    for h in (bpy.app.handlers.load_post, bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        if _on_load not in h:
            h.append(_on_load)


def unregister():
    if _on_depsgraph in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph)
    for h in (bpy.app.handlers.load_post, bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        if _on_load in h:
            h.remove(_on_load)
