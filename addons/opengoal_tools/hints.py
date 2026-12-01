"""Hint volumes (Level Flow): the vanilla 'hint ambient (engine/entity/ambient.gc).

An AMBIENT_hint* empty (sphere). When the camera is inside its radius the game
shows its text at the top of the screen, once per save (the text is marked as
seen). Before showing, its commands run in order: an "If" command that fails
stops the hint; "Close" commands close a task's stage. The text goes in the
.blend's text file (tasks_export), like the task names.
"""
from __future__ import annotations

import os

import bpy
from bpy.props import StringProperty, FloatProperty, EnumProperty, IntProperty, CollectionProperty, PointerProperty

from .game_text import draw_field
from .tasks import draw_task_pick, task_value

PREFIX = "AMBIENT_hint"

# (id, label, description, hint command number: level-hint-process-cmd)
CMDS = [
    ("if-unknown", "If task hidden", "Only if the task isn't known yet (still need-hint / unknown)", 0),
    ("if-known", "If task known", "Only if the task is known (in the menu)", 1),
    ("if-resolved", "If task done", "Only if every stage of the task is closed", 2),
    ("if-need-introduction", "If at need-introduction", "Only if the task's current stage is need-introduction", 3),
    ("if-need-reminder", "If at need-reminder", "Only if the task's current stage is need-reminder", 4),
    ("if-need-reminder-a", "If at need-reminder-a", "Only if the task's current stage is need-reminder-a", 5),
    ("if-need-reward-speech", "If at need-reward-speech", "Only if the task's current stage is need-reward-speech", 6),
    ("if-at-most-need-reminder-a", "If not past need-reminder-a", "Only if the task is at need-hint .. need-reminder-a", 13),
    ("close-need-hint", "Close need-hint", "Close the task's need-hint stage (shows it in the menu)", 7),
    ("close-need-introduction", "Close need-introduction", "Close the task's need-introduction stage", 8),
    ("close-need-reminder-a", "Close need-reminder-a", "Close the task's need-reminder-a stage", 10),
    ("close-need-reminder", "Close need-reminder", "Close the task's need-reminder stage", 9),
    ("close-need-reward-speech", "Close need-reward-speech", "Close the task's need-reward-speech stage", 11),
    ("close-need-resolution", "Close need-resolution", "Close the task's need-resolution stage", 12),
]
_CMD_NUM = {c[0]: c[3] for c in CMDS}


def _radius_update(self, ctx):
    o = self.id_data
    if isinstance(o, bpy.types.Object) and o.type == "EMPTY":
        o.empty_display_size = self.radius


class OGHintCmd(bpy.types.PropertyGroup):
    cmd: EnumProperty(name="Command", items=[c[:3] for c in CMDS], default="if-unknown")
    task: StringProperty(name="Task", default="none")


class OGHint(bpy.types.PropertyGroup):
    text: StringProperty(name="Text", default="", description="Shown at the top of the screen (once per save)")
    voice: StringProperty(name="Voice line", default="",
                          description="Optional: a vanilla voice line (e.g. sksp0096) played instead of showing the text. "
                                      "Names starting with sa / as play as a voicebox. Needs the game's Hints option on")
    radius: FloatProperty(name="Radius", default=10.0, min=0.5, max=500.0, unit="LENGTH", update=_radius_update,
                          description="Shown when the camera is this close")
    cmds: CollectionProperty(type=OGHintCmd)


def is_hint(o):
    return o is not None and o.type == "EMPTY" and o.name.startswith(PREFIX)


def hint_objects(scene):
    """[(hint object, its level collection name)] with a text, in a stable order."""
    from .collections import _all_level_collections
    out = []
    for col in _all_level_collections(scene):
        for o in sorted(col.all_objects, key=lambda o: o.name):
            if is_hint(o) and o.og_hint.text.strip():
                out.append((o, col.name))
    return out


def hint_texts(scene):
    return [o.og_hint.text for o, _c in hint_objects(scene)]


def problems(o):
    out = []
    if not o.og_hint.text.strip():
        out.append("no text: the hint isn't exported")
    from .game_text import unknown_refs
    for n in unknown_refs(o.og_hint.text):
        out.append(f"no game text named '{n}'")
    for i, c in enumerate(o.og_hint.cmds):
        if task_value(c.task) in (None, 0):
            out.append(f"command {i + 1}: pick a task")
    return out


def ambient_entry(o, text_ids):
    """The jsonc ambient of a hint, or None (no text)."""
    h = o.og_hint
    tid = text_ids.get(o.name)
    if tid is None:
        return None
    cmds = []
    for c in h.cmds:
        t = task_value(c.task)
        if t:
            cmds += [_CMD_NUM[c.cmd], t]
    l = o.matrix_world.translation   # (world: a parented one too)
    gx, gy, gz = round(l.x, 4), round(l.z, 4), round(-l.y, 4)
    lump = {
        "name": o.name[8:].lower() or "hint",
        "type": "'hint",
        "text-id": ["uint32", tid],
    }
    if h.voice.strip():
        lump["sound-name"] = h.voice.strip().lower()   # no play-mode: voice (sidekick / voicebox)
    else:
        lump["play-mode"] = "'notice"
    if cmds:
        lump["cmds"] = ["int32"] + cmds
    r = h.radius * max(abs(v) for v in o.matrix_world.to_scale())     # (its scale too, like it is drawn)
    return {"trans": [gx, gy, gz, r], "bsphere": [gx, gy, gz, r], "lump": lump}


class OG_OT_SpawnHint(bpy.types.Operator):
    """Add a hint volume at the 3D cursor: shows a text when the camera gets close, and can
check / close task stages"""
    bl_idname = "og.spawn_hint"
    bl_label = "Add Hint"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        from .collections import _link_object_to_sub_collection, _COL_PATH_SPAWNS
        from .export.scene import _level_objects
        n = 1
        names = {o.name for o in _level_objects(ctx.scene)}
        while f"{PREFIX}{n:03d}" in names:
            n += 1
        bpy.ops.object.empty_add(type="SPHERE", location=ctx.scene.cursor.location)
        o = ctx.active_object
        o.name = f"{PREFIX}{n:03d}"
        o.show_name = True
        o.color = (1.0, 0.6, 0.1, 1.0)
        o.og_hint.radius = 10.0
        o.empty_display_size = o.og_hint.radius
        _link_object_to_sub_collection(ctx.scene, o, *_COL_PATH_SPAWNS)
        return {"FINISHED"}


_VOICES = {"key": None, "lines": []}
_VOICE_ITEMS: list = []   # search-popup items must stay referenced


def voice_lines():
    """[(name, speaker, English subtitle)] of the game's voiced hints, from
    OpenGOAL's subtitle files (cached until they change)."""
    import json
    from .export.paths import _data
    d = _data() / "game" / "assets" / "jak1" / "subtitle"
    lines_p, meta_p = d / "subtitle_lines_en-US.json", d / "subtitle_meta_en-US.json"
    key = tuple(os.path.getmtime(p) if p.exists() else 0 for p in (lines_p, meta_p)) + (str(d),)
    if key == _VOICES["key"]:
        return _VOICES["lines"]
    out = []
    try:
        lines = json.loads(lines_p.read_text(encoding="utf-8")).get("hints", {}) if lines_p.exists() else {}
        meta = json.loads(meta_p.read_text(encoding="utf-8")).get("hints", {}) if meta_p.exists() else {}
    except (OSError, ValueError):
        lines, meta = {}, {}
    for name, txt in lines.items():
        spk = next((l.get("speaker", "") for l in meta.get(name, {}).get("lines", []) if l.get("speaker")), "")
        out.append((name.lower(), spk, " ".join(txt) if isinstance(txt, list) else str(txt)))
    out.sort()
    _VOICES.update(key=key, lines=out)
    return out


def voice_text(name):
    name = (name or "").strip().lower()
    return next(((spk, t) for n, spk, t in voice_lines() if n == name), None)


class OG_OT_PickVoiceLine(bpy.types.Operator):
    """Pick a voice line (search by name, speaker or words)"""
    bl_idname = "og.pick_voice_line"
    bl_label = "Pick Voice Line"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}
    bl_property = "line"

    def _items(self, context):
        items = [("", "(none: show the text)", "")]
        items += [(n, f"{n}  ·  {spk}: {t[:70]}" if spk else f"{n}  ·  {t[:70]}", t) for n, spk, t in voice_lines()]
        items = [(a, b, c, i) for i, (a, b, c) in enumerate(items)]
        if items != _VOICE_ITEMS:
            _VOICE_ITEMS[:] = items
        return _VOICE_ITEMS

    line: EnumProperty(name="Voice line", items=_items)

    def invoke(self, context, event):
        context.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        o = context.active_object
        if not is_hint(o):
            return {"CANCELLED"}
        o.og_hint.voice = self.line
        return {"FINISHED"}


class OG_OT_HintCmdAdd(bpy.types.Operator):
    """Add a command: check a task's status before showing, or close one of its stages"""
    bl_idname = "og.hint_cmd_add"
    bl_label = "Add Command"
    bl_options = {"UNDO"}

    def execute(self, ctx):
        o = ctx.active_object
        if not is_hint(o):
            return {"CANCELLED"}
        o.og_hint.cmds.add()
        return {"FINISHED"}


class OG_OT_HintCmdRemove(bpy.types.Operator):
    """Remove this command"""
    bl_idname = "og.hint_cmd_remove"
    bl_label = "Remove Command"
    bl_options = {"UNDO"}
    index: IntProperty()

    def execute(self, ctx):
        o = ctx.active_object
        if not is_hint(o) or not 0 <= self.index < len(o.og_hint.cmds):
            return {"CANCELLED"}
        o.og_hint.cmds.remove(self.index)
        return {"FINISHED"}


class OG_PT_HintVolume(bpy.types.Panel):
    bl_label = "Hint"
    bl_idname = "OG_PT_hint_volume"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "OpenGOAL"
    bl_parent_id = "OG_PT_selected_object"

    @classmethod
    def poll(cls, ctx):
        return is_hint(ctx.active_object)

    def draw(self, ctx):
        o = ctx.active_object
        h = o.og_hint
        layout = self.layout
        draw_field(layout, h, "text")
        r = layout.row(align=True)
        r.prop(h, "voice")
        r.operator("og.pick_voice_line", text="", icon="VIEWZOOM")
        vt = voice_text(h.voice) if h.voice.strip() else None
        if vt:
            r = layout.row(); r.enabled = False; r.scale_y = 0.7
            r.label(text=(f"{vt[0]}: " if vt[0] else "") + vt[1][:90], icon="SPEAKER")
        elif h.voice.strip():
            w = layout.row(); w.alert = True
            w.label(text="Not a known voice line", icon="ERROR")
        layout.prop(h, "radius")
        box = layout.box()
        box.label(text=f"Commands ({len(h.cmds)})" if len(h.cmds) else "Commands", icon="CHECKMARK")
        for i, c in enumerate(h.cmds):
            col = box.column(align=True)
            r = col.row(align=True)
            r.prop(c, "cmd", text="")
            r.operator("og.hint_cmd_remove", text="", icon="X").index = i
            draw_task_pick(col, c, "task", "Task:")
        box.operator("og.hint_cmd_add", text="Add Command", icon="ADD")
        for x in problems(o):
            w = layout.row(); w.alert = True
            w.label(text=x, icon="ERROR")
        if h.voice.strip():
            r = layout.row(); r.enabled = False; r.scale_y = 0.6
            r.label(text="Voice line: plays the sound, the text isn't shown")
        for line in ("Shown once per save, when the camera is inside the radius.",
                     "Commands run in order: a failed If skips the hint,",
                     "Close commands run when it shows."):
            r = layout.row(); r.enabled = False; r.scale_y = 0.6
            r.label(text=line)


CLASSES = (OGHintCmd, OGHint, OG_OT_SpawnHint, OG_OT_PickVoiceLine, OG_OT_HintCmdAdd, OG_OT_HintCmdRemove, OG_PT_HintVolume)


def register_props():
    bpy.types.Object.og_hint = PointerProperty(type=OGHint)


def unregister_props():
    if hasattr(bpy.types.Object, "og_hint"):
        del bpy.types.Object.og_hint
