"""Right-click > Copy to Selected (OpenGOAL).

Blender's own Copy to Selected is greyed on most of the add-on's actor
settings: they are custom properties of the object (obj["og_..."], drawn
with layout.prop(obj, '["og_..."]')) that the other selected actors often
don't have yet (a field's default is only written when its panel is first
drawn on that actor), or buttons that are operators (dropdowns / radio
buttons / checkboxes of the Actor Settings: og.pick_enum_field,
og.set_actor_enum_field, og.toggle_actor_bool_field, og.pick_task ...).

This adds "Copy to Selected (OpenGOAL)" to the button context menu. From the
hovered button (context.button_pointer / button_prop, or button_operator's
prop_key) it copies the active object's value to every other selected object
that has the property, or (an actor setting) whose actor type has that field.
"""
from __future__ import annotations

import re

import bpy
from bpy.props import StringProperty
from bpy.types import Operator

# kinds: IDPROP  a custom property (obj["og_x"], or of a struct at <path>)
#        RNA     a registered property (obj.og_x, or <path>.og_x)
#        OPKEY   an operator button of an actor setting (its prop_key: obj["og_x"])
_SIBLINGS = ("_custom", "_direct")       # a task field's custom text / direct-number flag go with it


def _owner(obj, path):
    if obj is None:
        return None
    if not path:
        return obj
    try:
        return obj.path_resolve(path)
    except (ValueError, AttributeError, TypeError):
        return None


def _is_idprop(owner, name):
    try:
        if name in owner.bl_rna.properties:
            return False
    except AttributeError:
        pass
    try:
        return name in owner.keys()
    except (TypeError, AttributeError):
        return False


def _actor_has_field(o, key):
    from .collections import actor_etype
    et = actor_etype(o)
    if not et:
        return False
    try:
        from . import db as _db
        return any(f.get("key") == key for f in _db.inherited_fields(et))
    except Exception:
        return False


_SEG = re.compile(r'\.?([A-Za-z_]\w*)(?:\[(\d+)\]|\["((?:[^"\\]|\\.)*)"\])?')


def _target_owner(src, o, path):
    """The struct at `path` of target o. A collection item (og_extra_paths[1]) is the target's item of the
    same name as the source's item (not the same index: another actor's [1] can be another path); an item
    without a name (a waypoint source) -> None (not copied)."""
    if "[" not in path:
        return _owner(o, path)
    if src is None or o is None:
        return None
    s_own, t_own, pos = src, o, 0
    while pos < len(path):
        m = _SEG.match(path, pos)
        if m is None or m.end() == pos:
            return None
        pos = m.end()
        attr, idx, key = m.group(1), m.group(2), m.group(3)
        try:
            s_c, t_c = getattr(s_own, attr), getattr(t_own, attr)
        except AttributeError:
            return None
        if idx is None and key is None:
            s_own, t_own = s_c, t_c
            continue
        try:
            if key is not None:
                nm = key.replace('\\"', '"').replace("\\\\", "\\")
            else:
                nm = getattr(s_c[int(idx)], "name", "") or ""
        except (IndexError, TypeError, KeyError):
            return None
        if not nm:
            return None
        t_own = next((x for x in t_c if getattr(x, "name", "") == nm), None)
        s_own = next((x for x in s_c if getattr(x, "name", "") == nm), None)
        if t_own is None or s_own is None:
            return None
    return t_own


def _lib_key(idd):
    """The library filepath of a linked object ("" local): with the name it picks the object."""
    lib = getattr(idd, "library", None)
    return lib.filepath if lib is not None else ""


def find_object(name, lib=""):
    """The object of that name in that library ("" = local): a local and a linked object can share a name."""
    try:
        return bpy.data.objects.get((name, lib or None))
    except (TypeError, KeyError, ValueError):
        return next((o for o in bpy.data.objects if o.name == name and _lib_key(o) == (lib or "")), None)


def button_source(context):
    """(object name, path, property, kind) of the hovered button, or None
    when it isn't an add-on setting of an object."""
    got = button_source_lib(context)
    return got[:4] if got is not None else None


def button_source_lib(context):
    """button_source + the object's library filepath ("" local)."""
    got = _button_source(context)
    if got is None:
        return None
    idd, rest = got
    return rest + (_lib_key(idd),)


def _button_source(context):
    ptr = getattr(context, "button_pointer", None)
    prop = getattr(context, "button_prop", None)
    if ptr is not None and prop is not None:
        idd = getattr(ptr, "id_data", None)
        name = getattr(prop, "identifier", "") or ""
        if not isinstance(idd, bpy.types.Object) or not name:
            return None
        path = ""
        if ptr != idd:                                   # a struct of the object (a property group ...)
            try:
                path = ptr.path_from_id()
            except (ValueError, AttributeError, TypeError):
                return None
        if _is_idprop(ptr, name):
            return idd, (idd.name, path, name, "IDPROP")
        if getattr(prop, "type", "") == "COLLECTION":
            return None
        if getattr(prop, "type", "") == "POINTER" and not isinstance(getattr(ptr, name, None), (bpy.types.ID, type(None))):
            return None                                  # (a nested struct: not a value)
        if name.startswith("og_") or path.startswith("og_"):
            return idd, (idd.name, path, name, "RNA")    # (Blender's own entry covers its own properties)
        return None
    op = getattr(context, "button_operator", None)
    key = getattr(op, "prop_key", "") if op is not None else ""
    obj = getattr(context, "active_object", None)
    if key and obj is not None and key in obj.keys() and not getattr(op, "data_path", ""):
        return obj, (obj.name, "", key, "OPKEY")
    return None


def copy_targets(context, src, path, prop, kind):
    """The other selected objects that take the value."""
    out = []
    for o in getattr(context, "selected_objects", None) or ():
        if o == src or o.library is not None:
            continue
        own = _target_owner(src, o, path)
        if own is None:
            continue
        if kind == "RNA":
            if hasattr(own, prop):
                out.append(o)
            continue
        try:
            has = prop in own.keys()
        except (TypeError, AttributeError):
            continue
        if has or (not path and _actor_has_field(o, prop)):
            out.append(o)
    return out


def _plain(v):
    """A custom property's value as plain Python (a copy, not a view of the source)."""
    if hasattr(v, "to_dict"):
        return v.to_dict()
    if hasattr(v, "to_list"):
        return v.to_list()
    return v


def copy_value(context, src_name, path, prop, kind, lib=""):
    """Copy src's value to the targets (lib: src's library filepath, "" local). Returns (copied, skipped)."""
    src = find_object(src_name, lib)
    s_own = _owner(src, path)
    if s_own is None:
        return 0, 0
    copied = skipped = 0
    if kind == "RNA":
        if not hasattr(s_own, prop):
            return 0, 0
        v = getattr(s_own, prop)
        if not isinstance(v, (str, bytes, int, float, bool, set, bpy.types.ID, type(None))):
            try:
                v = tuple(v)                             # (arrays: vectors, colours)
            except TypeError:
                pass
        for o in copy_targets(context, src, path, prop, kind):
            try:
                setattr(_target_owner(src, o, path), prop, v)
                o.update_tag()
                copied += 1
            except (TypeError, AttributeError, ValueError):
                skipped += 1                              # (a value its list doesn't have ...)
        return copied, skipped
    if prop not in s_own.keys():
        return 0, 0
    keys = [prop] + ([prop + s for s in _SIBLINGS if (prop + s) in s_own.keys()] if kind == "OPKEY" else [])
    for o in copy_targets(context, src, path, prop, kind):
        own = _target_owner(src, o, path)
        try:
            for k in keys:
                new = k not in own.keys()
                own[k] = _plain(s_own[k])
                if new:
                    try:                                  # (a colour keeps its colour picker ...)
                        own.id_properties_ui(k).update_from(s_own.id_properties_ui(k))
                    except (TypeError, AttributeError, ValueError, RuntimeError):
                        pass
            o.update_tag()
            copied += 1
        except (TypeError, AttributeError, ValueError, RuntimeError):
            skipped += 1
            continue
        if kind == "OPKEY" and not path:
            try:                                          # (a variant: its preview model follows)
                from .panels.actor_fields import _refresh_variant_preview
                _refresh_variant_preview(context, o, prop)
            except Exception:
                pass
    return copied, skipped


class OG_OT_CopyToSelected(Operator):
    """Copy this setting's value from the active object to the other selected objects that have it
(text fields, dropdowns, checkboxes; actor settings also go to selected actors of a type with the field)"""
    bl_idname = "og.copy_to_selected"
    bl_label = "Copy to Selected (OpenGOAL)"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    src: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    path: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    prop: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    kind: StringProperty(default="IDPROP", options={"HIDDEN", "SKIP_SAVE"})
    lib: StringProperty(options={"HIDDEN", "SKIP_SAVE"})      # (src's library filepath, "" local)

    def execute(self, context):
        if not self.src or not self.prop:
            got = button_source_lib(context)
            if got is None:
                self.report({"WARNING"}, "No setting under the mouse")
                return {"CANCELLED"}
            self.src, self.path, self.prop, self.kind, self.lib = got
        n, bad = copy_value(context, self.src, self.path, self.prop, self.kind, self.lib)
        if not n and not bad:
            self.report({"WARNING"}, f"No other selected object has '{self.prop}'")
            return {"CANCELLED"}
        self.report({"WARNING"} if bad else {"INFO"},
                    f"'{self.prop}' copied to {n} object(s)" + (f"; {bad} couldn't take the value" if bad else ""))
        for a in context.screen.areas if context.screen else ():
            a.tag_redraw()
        return {"FINISHED"}


def draw_menu(self, context):
    try:
        got = button_source_lib(context)
    except Exception:
        return
    if got is None:
        return
    src = find_object(got[0], got[4])
    n = len(copy_targets(context, src, got[1], got[2], got[3]))
    layout = self.layout
    layout.separator()
    row = layout.row()
    row.enabled = n > 0
    op = row.operator(OG_OT_CopyToSelected.bl_idname, icon="COPYDOWN",
                      text=f"Copy to Selected (OpenGOAL, {n})" if n else "Copy to Selected (OpenGOAL)")
    op.src, op.path, op.prop, op.kind, op.lib = got


CLASSES = (OG_OT_CopyToSelected,)


def register_menu():
    m = getattr(bpy.types, "UI_MT_button_context_menu", None)
    if m is not None:
        unregister_menu()                # (a reload: not twice)
        m.append(draw_menu)


def unregister_menu():
    m = getattr(bpy.types, "UI_MT_button_context_menu", None)
    if m is not None:
        try:
            m.remove(draw_menu)
        except (ValueError, RuntimeError):
            pass
