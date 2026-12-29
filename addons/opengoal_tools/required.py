"""Required fields of actors, in one place: the panels' warning counts, the
warning next to Export & Compile and the audit all use these.

Required today: schema task/object-reference fields and link slots marked
"required" in the database, required
paths (the Path panel's "required" option: path, pathb ...), and the sound
bank of a sound emitter's / particle spawner's sound (actors' own sounds:
see community-feedback/Actor Notes.md). Results for the
whole level are cached and only recomputed after an edit (depsgraph update).

Soft warnings (soft()): setups that don't break the game or the build but
make an actor do nothing useful (a nav-enemy with no nav-mesh, nav-mesh
parts / jump areas enemies can't use). Shown as a second, grey count.

Warning types (WARNING_TYPES) can be ignored per .blend in Developer Tools ›
Warning Settings: missing() / soft() leave them out, so counts and the audit
follow.
"""
from __future__ import annotations

import bpy

from . import db as _db
from .collections import actor_etype
from .data import _actor_link_slots, _actor_get_link, _actor_multi_links


# ── Warning types (Developer Tools › Warning Settings: ignore some, per .blend) ─
# (key, label, red). Every warning dict gets "type": one of these keys.
WARNING_TYPES = (
    ("req_link", "Required link missing", True),
    ("req_path", "Required path missing", True),
    ("req_field", "Required field or task not set", True),
    ("req_sound", "Sound emitter's sound bank not loaded", True),
    ("req_nav", "Linked nav-mesh problems", True),
    ("soft_trigger", "Nothing sends it 'trigger", False),
    ("soft_sound", "Actor's sound bank not loaded (silent sounds)", False),
    ("soft_link", "Optional link missing", False),
    ("soft_linked_by", "Not linked by the actor that should link it", False),
    ("soft_no_nav", "No nav-mesh (idles, can't chase)", False),
    ("soft_nav", "Nav-mesh soft issues", False),
    # Level > Settings > Visuals (moods, oceans)
    ("mood_clash", "Mood: slot used by time of day and an effect", False),
    ("mood_undriven", "Mood: Light switch / crystal slot won't light", False),
    ("mood_drive_clash", "Mood: actors drive one light slot differently", False),
    ("ocean_map", "Ocean map not found / not exported", True),
    ("ocean_no_water", "Ocean: no water volume", False),
    ("ocean_past_grid", "Ocean: level past the ocean grid", False),
    # Level settings > Others > Base Actor ID (actor_ids.py)
    ("aid_vanilla", "Actor ids overlap the game's own actors' ids", False),
    # checkpoints / bounding sphere near the game's own load boundaries (vanilla_lb.py)
    ("vanilla_lb", "Near a base-game load boundary", False),
    # a part file the level's .gd lists that another level of the project loads too (export/part_gd.py)
    ("part_gd", "Part file another level loads too", False),
)


def ignored(scene, kind):
    """Is this warning type ignored (Warning Settings)?"""
    return kind in _ignored(scene)


def _warning_changed(self, ctx):
    mark_dirty()
    _redraw_sidebars()


OGWarningSettings = type("OGWarningSettings", (bpy.types.PropertyGroup,), {"__annotations__": {
    k: bpy.props.BoolProperty(name=label, default=False, update=_warning_changed,
                              description=("Required: the level may crash or not build. " if red else "")
                              + "On: these warnings don't show in the counts or the Level Audit")
    for k, label, red in WARNING_TYPES}})


def _ignored(scene):
    s = getattr(scene, "og_warnings", None)
    return {k for k, _l, _r in WARNING_TYPES if s is not None and getattr(s, k)}


def _keep(items, scene, kind):
    """Tag items without a type with `kind`, drop the ignored types."""
    ign = _ignored(scene)
    out = []
    for m in items:
        m.setdefault("type", kind)
        if m["type"] not in ign:
            out.append(m)
    return out


def draw_warning_settings(layout, scene):
    s = scene.og_warnings
    col = layout.column(align=True)
    col.label(text="Ignore warnings:")
    for k, label, red in WARNING_TYPES:
        r = col.row(align=True)
        r.alert = red
        r.prop(s, k, text=label + ("  (required)" if red else ""), icon="ERROR" if red else "INFO")
    h = layout.column(); h.enabled = False; h.scale_y = 0.7
    h.label(text="Red: the level may crash or not build", icon="INFO")
    h.label(text="Ignored: not counted, not in the Level Audit (this .blend)", icon="BLANK1")


def register_props():
    bpy.types.Scene.og_warnings = bpy.props.PointerProperty(type=OGWarningSettings)


def unregister_props():
    if hasattr(bpy.types.Scene, "og_warnings"):
        del bpy.types.Scene.og_warnings


def _has_path(o, name):
    from . import db as _db
    if name == "path" or name == _db.main_path_lump(o):        # (the main path: patha for some custom actors)
        return bool(len(getattr(o, "og_waypoint_sources", ())))
    return any(p.name.strip() == name and len(p.sources) for p in getattr(o, "og_extra_paths", ()))


def _sound_banks(scene):
    """(banks the level loads, {sound: banks it's in})."""
    from .collections import _get_level_prop
    loaded = {"common"} | {str(_get_level_prop(scene, k, "none") or "none").lower()
                           for k in ("og_sound_bank_1", "og_sound_bank_2")}
    where = {}
    for bank, sounds in _db.bank_sfx().items():
        for s in sounds:
            where.setdefault(s, set()).add(bank)
    return loaded, where


def object_sound(o):
    """The sound a sound emitter / particle spawner plays, else None."""
    if o.name.startswith("AMBIENT_") and o.get("og_sound_name"):
        return str(o["og_sound_name"]).split("__")[0]
    if actor_etype(o) == "part-spawner" and str(o.get("og_part_sound", "none")) not in ("", "none"):
        return str(o["og_part_sound"]).split("__")[0]
    return None


def missing_bank(o, scene, banks=None):
    """[{"panel": "sound", ...}] when the object's sound is in a bank the level
    doesn't load (common or one of its two sound banks)."""
    snd = object_sound(o)
    if not snd:
        return []
    loaded, where = banks or _sound_banks(scene)
    found = where.get(snd)
    if found and not (found & loaded):
        b = " / ".join(sorted(found))
        return _keep([{"panel": "sound", "key": b, "sound": snd, "label": f"sound bank {b} (for {snd})"}],
                     scene, "req_sound")
    return []


def _pov_missing(o, et):
    """A camera choice that needs something: Camera animation with no animation picked,
    Camera animation actor with none linked."""
    from . import pov as _pov
    out = []
    get = lambda k, d=None: o.get(k, d)
    for f in _pov.fields_of(et):
        if _pov._active(o, f):
            g, a = _pov.picked(get, f["key"])
            if not (g and a):
                out.append({"panel": "custom-fields", "key": f["key"], "label": "camera animation not picked",
                            "type": "req_field"})
    if _pov._has_pov_choices(et):
        for f in _db.inherited_fields(et):
            ch = f.get("choices") if f.get("type") == "enum" else None
            if isinstance(ch, list) and any(c.get("pov") == 3 and c.get("value") == o.get(f["key"], f.get("default"))
                                            for c in ch):
                if not _actor_get_link(o, "pov-actor", 0):
                    out.append({"panel": "links", "key": "pov-actor", "slot": 0,
                                "label": "pov-actor (Camera animation actor to trigger)", "type": "req_link"})
    return out


def _cell_missing(o, et):
    """A cell animation choice that needs something: a custom one not picked / not a Cell animation actor's,
    a Cell animation actor not linked."""
    from . import cell as _cell
    if not _cell.has_choices(et):
        return []
    out = []
    get = lambda k, d=None: o.get(k, d)
    cat = None
    for f in _cell.fields_of(et):
        if _cell._active(o, f):
            n, an, _g = _cell.picked(get, f["key"])
            cat = _cell.catalogue() if cat is None else cat
            if not (n and an):
                out.append({"panel": "custom-fields", "key": f["key"], "label": "cell animation not picked",
                            "type": "req_field"})
            elif an not in (cat.get(n) or {}).get("anims", []):
                out.append({"panel": "custom-fields", "key": f["key"],
                            "label": f"cell animation {n}: {an} (no such Cell animation custom actor / animation)",
                            "type": "req_field"})
    if _cell.choice_needs_link(o, et) is not None and not _actor_get_link(o, "cell-actor", 0):
        out.append({"panel": "links", "key": "cell-actor", "slot": 0,
                    "label": "cell-actor (Cell animation actor to play)", "type": "req_link"})
    return out


_LOOKUP: dict = {}        # {"scene": scene, "map": {name: object}} while a level check runs


def _scene_obj(scene, name):
    """scene.objects.get(name): from a name map during a level check (scene.objects.get walks the scene's
    objects: thousands of lookups per check)."""
    m = _LOOKUP.get("map")
    if m is not None and _LOOKUP.get("scene") is scene:
        return m.get(name)
    return scene.objects.get(name)


def missing(o, scene=None, banks=None):
    """Missing required fields of an actor (and the sound bank a sound
    emitter / particle spawner needs): [{"panel": "links" | "path" | "sound",
    "key": lump / bank name, "label": text}] (empty when nothing is missing)."""
    scene = scene or bpy.context.scene
    et = actor_etype(o)
    if not et:
        return missing_bank(o, scene, banks)
    out = []
    # Required schema fields work for custom actors too; no per-etype rules.
    get = _db.prop_getter(o)
    for field in _db.inherited_fields(et):
        key = field.get("key")
        if not key or not field.get("required"):
            continue
        if field.get("type") == "object_ref":
            name = str(get(key, "") or "")
            target = _scene_obj(scene, name)
            kind = field.get("pick", "EMPTY")
            valid = target is not None and (target.name.startswith("CAMERA_") if kind == "CAMERA" else target.type == "EMPTY")
        elif field.get("type") == "task":
            valid = _db.task_expression(get, key) is not None
        else:
            continue
        if not valid:
            out.append({"panel": "game-task" if key == "og_game_task" else "custom-fields",
                        "key": key, "label": field.get("label", key), "type": "req_field"})
    for slot in _actor_link_slots(et):
        lkey, sidx = slot[0], slot[1]
        label = slot[2] if len(slot) > 2 else lkey
        required = slot[4] if len(slot) > 4 else False
        if not required:
            continue
        if _db.link_slot(et, lkey, sidx).get("allow-multiple"):
            filled = bool(_actor_multi_links(o, lkey, sidx))
        else:
            e = _actor_get_link(o, lkey, sidx)
            filled = bool(e and e.target_name and _scene_obj(scene, e.target_name))
        if not filled:
            out.append({"panel": "links", "key": lkey, "slot": sidx, "label": f"{lkey} ({label})" if label != lkey else lkey,
                        "type": "req_link"})
    out += _pov_missing(o, et)
    out += _cell_missing(o, et)
    nm = _scene_obj(scene, o.get("og_navmesh_link", "") or "")
    if nm is not None:                                # the linked nav-mesh's problems
        from .export.navmesh import nav_issues
        for issue in nav_issues(nm):
            out.append({"panel": "nav", "key": nm.name, "label": f"nav-mesh: {issue}", "type": "req_nav"})
    if not _actor_get_link(o, "path-actor", 0):      # path-actor: every path read from that actor
        for name in _db._path_required(et):
            if not _has_path(o, name):
                help_text = _db.panel_option(et, "path", "path_help", {}).get(name, "")
                out.append({"panel": "path", "key": name, "label": f"{name}: {help_text}" if help_text else f"{name} (path)",
                            "type": "req_path"})
    return _keep(out, scene, "req_field") + missing_bank(o, scene, banks)


def actor_banks_missing(et, scene, banks=None):
    """[(bank choices, [sounds])] for the actor's sounds (DB "sounds": the ones
    its code and art play that aren't in common) whose bank the level doesn't
    load. A sound in several banks needs any one of them."""
    snds = (_db.find_actor(et) or {}).get("sounds") or []
    if not snds:
        return []
    loaded, where = banks or _sound_banks(scene)
    groups = {}
    for x in snds:
        b = where.get(x)
        if b and not (b & loaded):
            groups.setdefault(tuple(sorted(b)), []).append(x)
    return sorted(groups.items())


def trigger_senders(scene, objects=None):
    """{actor name: [sender names]}: actors an actor link sends 'trigger to
    (a link slot that accepts "event:trigger", e.g. a button's notify list)."""
    from .collections import _level_objects
    out = {}
    for s in (objects if objects is not None else _level_objects(scene)):
        et = actor_etype(s)
        if not et:
            continue
        slots = {(sl[0], sl[1]) for sl in _actor_link_slots(et) if any(str(a).startswith("event:trigger") for a in (sl[3] or []))}
        if not slots:
            continue
        for e in getattr(s, "og_actor_links", ()):
            if (e.lump_key, e.slot_index) in slots or (e.lump_key, 0) in slots:
                out.setdefault(e.target_name, []).append(s.name)
    return out


def _needs_trigger(o, et):
    """DB "needs_trigger": true, or {"unless_field": key} (that field set = it runs on its own)."""
    v = (_db.find_actor(et) or {}).get("needs_trigger")
    if isinstance(v, dict) and v.get("unless_field"):
        try:
            return not float(o.get(v["unless_field"], 0) or 0)
        except (TypeError, ValueError):
            return True
    return bool(v)


def linked_index(objects):
    """{(source etype, lump key): {target names}} of the given actors' links
    (built once per level check instead of scanning every object per actor)."""
    out = {}
    for x in objects:
        if not x.name.startswith("ACTOR_"):
            continue                          # (not an actor: most of the scene's objects)
        et = actor_etype(x)
        if et:
            for e in getattr(x, "og_actor_links", ()):
                if e.target_name:
                    out.setdefault((et, e.lump_key), set()).add(e.target_name)
    return out


def soft(o, scene=None, banks=None, senders=None, linked=None):
    """Soft warnings of an actor: [{"panel", "key", "label"}]."""
    scene = scene or bpy.context.scene
    et = actor_etype(o)
    if not et:
        return []
    out = []
    if _needs_trigger(o, et):
        snd = (senders if senders is not None else trigger_senders(scene)).get(o.name)
        if not snd:
            out.append({"panel": "links", "key": "trigger", "type": "soft_trigger",
                        "label": "nothing sends it 'trigger: it stays put (link it from a button's notify list)"})
    for choice, snds in actor_banks_missing(et, scene, banks):   # silent sounds
        b = " / ".join(choice)
        more = f" +{len(snds) - 3}" if len(snds) > 3 else ""
        out.append({"panel": "sound", "key": b, "sound": snds[0], "type": "soft_sound",
                    "label": f"sound bank {b} not loaded: no {', '.join(snds[:3])}{more}"})
    for sl in _db.link_slots(et):                          # links that only make it do less
        if sl.get("soft") and not _actor_get_link(o, sl["lump_key"], int(sl.get("slot", 0))):
            out.append({"panel": "links", "key": sl["lump_key"], "label": sl["soft"], "type": "soft_link"})
    lb = (_db.find_actor(et) or {}).get("soft_linked_by")   # an actor that should link this one
    if lb and not (lb.get("unless") and o.get(lb["unless"])):
        if linked is None:
            linked = linked_index(scene.objects)
        if o.name not in linked.get((lb["etype"], lb["lump_key"]), ()):
            out.append({"panel": "links", "key": lb["etype"], "label": lb["label"], "type": "soft_linked_by"})
    if _db.needs_navmesh(et):
        nm = _scene_obj(scene, o.get("og_navmesh_link", "") or "")
        if nm is None and not _actor_get_link(o, "nav-mesh-actor", 0):
            out.append({"panel": "nav", "key": "", "label": "no nav-mesh: it idles / notices Jak but can't pathfind",
                        "type": "soft_no_nav"})
        if nm is not None:
            from .export.navmesh import nav_soft_issues
            for issue in nav_soft_issues(nm):
                out.append({"panel": "nav", "key": nm.name, "label": f"nav-mesh: {issue}", "type": "soft_nav"})
    try:                                                 # an electric water driving a light slot others write too
        from .custom_actors import _custom
        a = _custom(et)
        if a is not None and a.template == "water" and a.water.liquid == "ELECTRIC":
            from .custom_water import drive_clash
            t = drive_clash(scene, o, a.water)    # (walks the level only for a driving one; soft() is cached)
            if t:
                out.append({"panel": "water", "key": "drive", "label": t, "type": "mood_drive_clash"})
    except Exception:
        pass
    return _keep(out, scene, "soft_link")


def summary(items, header="Missing"):
    n = len(items)
    lines = [f"{header} {n} required field{'s' if n != 1 else ''}:"]
    lines += [f"- {m['label']}" for m in items]
    return "\n".join(lines)


def draw_header_count(layout, obj, panel=None):
    """Panel header: "N ⚠" when the actor misses required fields (panel =
    "links" / "path" / "nav" / None for all). Hover lists them, click opens a popup
    to fill them in."""
    items = [m for m in actor_missing(obj) if panel is None or m["panel"] == panel]
    if items:
        row = layout.row(align=True)
        row.alert = True
        row.ui_units_x = 1.2 + 0.4 * len(str(len(items)))     # as wide as "N⚠"
        op = row.operator("og.required_popup", text=f"{len(items)}⚠", emboss=False)
        op.actor_name = obj.name
        op.panel = panel or ""
    sitems = [m for m in actor_soft(obj) if panel is None or m["panel"] == panel]
    if sitems:                                           # soft: yellow triangle, no red
        row = layout.row(align=True)
        row.ui_units_x = 1.2 + 0.4 * len(str(len(sitems)))
        op = row.operator("og.required_popup", text=f"{len(sitems)}⚠", emboss=False)
        op.actor_name = obj.name
        op.panel = panel or ""
        op.soft = True


class OG_OT_RequiredPopup(bpy.types.Operator):
    bl_idname = "og.required_popup"
    bl_label = "Missing Required Fields"
    actor_name: bpy.props.StringProperty()
    panel: bpy.props.StringProperty()        # "" = every panel
    soft: bpy.props.BoolProperty()           # the soft warnings instead

    @classmethod
    def description(cls, ctx, props):
        ob = bpy.data.objects.get(props.actor_name)
        if props.soft:
            items = [m for m in soft(ob) if not props.panel or m["panel"] == props.panel] if ob else []
            return soft_summary(items)
        items = [m for m in missing(ob) if not props.panel or m["panel"] == props.panel] if ob else []
        return summary(items) + "\nClick to fill them in."

    def invoke(self, ctx, event):
        return ctx.window_manager.invoke_popup(self, width=380)

    def execute(self, ctx):
        return {"FINISHED"}

    def draw(self, ctx):
        layout = self.layout
        ob = bpy.data.objects.get(self.actor_name)
        if ob is None:
            layout.label(text="Actor not found", icon="ERROR")
            return
        if self.soft:
            items = [m for m in soft(ob, ctx.scene) if not self.panel or m["panel"] == self.panel]
            layout.label(text=f"{ob.name}: {len(items)} soft warning(s)", icon="ERROR")
            layout.label(text="It works, but this setup makes it do less than it could:", icon="INFO")
            for m in items:
                layout.box().label(text=m["label"], icon="DOT")
            return
        items = [m for m in missing(ob, ctx.scene) if not self.panel or m["panel"] == self.panel]
        layout.label(text=f"{ob.name}: {len(items)} required field(s) missing", icon="ERROR")
        if not items:
            layout.label(text="Nothing missing", icon="CHECKMARK")
            return
        from .panels.selected import _draw_link_slot
        from .panels.actor import _draw_path_add
        et = actor_etype(ob)
        sel_actors = [o for o in ctx.selected_objects if o != ob and actor_etype(o)]
        for m in items:
            box = layout.box()
            if m["panel"] == "links":
                slot = next((s for s in _actor_link_slots(et) if s[0] == m["key"] and s[1] == m.get("slot", 0)), None)
                if slot:
                    box.label(text=m["key"], icon="LINKED")
                    _draw_link_slot(box, ob, ctx.scene, et, slot[0], slot[1], slot[2], slot[3], True, sel_actors)
            elif m["panel"] == "sound":
                box.label(text=f"'{m['sound']}' is in the {m['key']} sound bank", icon="SPEAKER")
                box.label(text="Load it: Level > Settings > Sound & Music", icon="INFO")
            elif m["panel"] == "nav":
                box.label(text=f"{m['key']}: {m['label'][len('nav-mesh: '):]}", icon="MOD_MESHDEFORM")
            elif m["panel"] == "path":
                box.label(text=f"Missing {m['label']}", icon="ANIM")
                if m["key"] == "path":
                    _draw_path_add(box, ob, ctx.scene, ob.og_waypoint_sources)
                else:
                    box.label(text="Add it in the Path panel (Add Path)", icon="INFO")
            elif m["panel"] in ("game-task", "custom-fields"):
                from .panels.actor_fields import _draw_field
                field = next((f for f in _db.inherited_fields(et) if f.get("key") == m["key"]), None)
                if field:
                    _draw_field(box, ob, field)


def soft_summary(items):
    n = len(items)
    return "\n".join([f"{n} soft warning{'s' if n != 1 else ''} (works, but does less):"] + [f"- {m['label']}" for m in items])


def level_summary(by_actor):
    n = sum(len(v) for v in by_actor.values())
    lines = [f"{n} required field{'s' if n != 1 else ''} missing:"]
    for name, items in by_actor.items():
        lines.append(f"{name} is missing {len(items)}:")
        lines += [f"  - {m['label']}" for m in items]
    return "\n".join(lines)


def draw_level_count(layout, scene, row_scale=1.0, inline=False):
    """Next to Export & Compile: the level's warnings ("N⚠", cached) in one
    column as wide as the text. One kind of warning takes the row's full
    height; more kinds later split it (row_scale: unused, kept for callers).
    inline: the kinds side by side in one row, each at the row's full height."""
    by_actor = level_missing(scene)
    n = sum(len(v) for v in by_actor.values())
    ns = sum(len(v) for v in level_soft(scene).values())
    entries = ([(False, f"{n}⚠")] if n else []) + ([(True, f"{ns}⚠")] if ns else [])
    if not entries:
        return
    if inline:
        row = layout.row(align=True)
        for is_soft, text in entries:
            r = row.row(align=True)
            r.ui_units_x = 1.6 + 0.4 * (len(text) - 1)
            r.alert = not is_soft                            # required red, soft a yellow triangle
            op = r.operator("og.required_level_popup", text=text, emboss=False)
            op.soft = is_soft
        return
    col = layout.column(align=True)
    col.ui_units_x = 1.6 + 0.4 * max(len(t) - 1 for _s, t in entries)
    for is_soft, text in entries:
        r = col.row(align=True)
        r.scale_y = 1.0 / len(entries)
        r.alert = not is_soft                                # required red, soft a yellow triangle
        op = r.operator("og.required_level_popup", text=text, emboss=False)
        op.soft = is_soft


class OG_OT_RequiredLevelPopup(bpy.types.Operator):
    bl_idname = "og.required_level_popup"
    bl_label = "Missing Required Fields (Level)"
    soft: bpy.props.BoolProperty()

    @classmethod
    def description(cls, ctx, props):
        if props.soft:
            by = level_soft(ctx.scene)
            n = sum(len(v) for v in by.values())
            return "\n".join([f"{n} soft warning{'s' if n != 1 else ''} (works, but does less):"]
                             + [f"{a}: {m['label']}" for a, v in by.items() for m in v]) + "\nClick to see them."
        return level_summary(level_missing(ctx.scene)) + "\nClick to see them."

    def invoke(self, ctx, event):
        return ctx.window_manager.invoke_popup(self, width=POPUP_WIDTH)

    def execute(self, ctx):
        return {"FINISHED"}

    def draw(self, ctx):
        layout = self.layout
        by_actor = level_soft(ctx.scene) if self.soft else level_missing(ctx.scene)
        if not by_actor:
            layout.label(text="Nothing missing", icon="CHECKMARK")
            return
        if self.soft:
            layout.label(text="Soft warnings: these work, but do less than they could", icon="ERROR")
            for name, items in by_actor.items():
                box = layout.box()
                if any(m.get("level") for m in items):           # (level-wide: no object to select)
                    box.label(text=name, icon="OUTLINER_COLLECTION")
                else:
                    op = box.row().operator("og.select_and_frame", text=name, icon="RESTRICT_SELECT_OFF")
                    op.obj_name = name
                col = box.column(align=True); col.scale_y = 0.8
                for m in items:
                    draw_two_lines(col, m["label"], button=_select_button(m.get("obj")))
                    if m.get("type") == "aid_vanilla":
                        box.operator("og.level_move_aid_range", text="Move to a free range", icon="FORWARD")
                    elif m.get("type") == "part_gd":
                        op = box.operator("og.part_gd_ignore", text=f"Add {m['file']} to ignore_gd", icon="ADD")
                        op.col_name = m.get("col", ""); op.file = m["file"]
            return
        layout.label(text="Click an actor to select it; its header warning fills the fields in", icon="INFO")
        for name, items in by_actor.items():
            box = layout.box()
            row = box.row(align=True)
            op = row.operator("og.select_and_frame", text=name, icon="RESTRICT_SELECT_OFF")
            op.obj_name = name
            op = row.operator("og.required_popup", text=f"{len(items)} ⚠")
            op.actor_name = name; op.panel = ""
            col = box.column(align=True); col.scale_y = 0.8
            for m in items:
                draw_two_lines(col, m["label"])


POPUP_WIDTH = 720       # the level popup (px)
LINE_CHARS = 110        # ~ the characters of a label line that fit in it


def two_lines(text, w=LINE_CHARS):
    """[text] when it fits on a line (w characters), else [first, rest]: split after a sentence (". ") ending past
    30 % of the line, else a ": " / "; " in its second half, else at the last space that fits (the rest: Blender
    clips it if too long)."""
    text = str(text)
    if len(text) <= w:
        return [text]
    for seps in ((". ",), (": ", "; ")):
        cut = max((text.rfind(s, 0, w) for s in seps), default=-1)
        if cut >= (w * 0.3 if seps == (". ",) else w * 0.5):
            return [text[:cut + 1], text[cut + 2:].strip()]
    cut = text.rfind(" ", 0, w + 1)
    if cut <= 0:
        cut = w
    return [text[:cut].rstrip(), text[cut:].strip()]


def draw_two_lines(layout, text, icon="DOT", button=None):
    """A warning on (up to) two label rows; button(row): drawn at the end of the first one."""
    lines = two_lines(text)
    row = layout.row(align=True)
    row.label(text=lines[0], icon=icon)
    if button is not None:
        button(row)
    for t in lines[1:]:
        layout.label(text=t, icon="BLANK1")
    return row


def _select_button(name):
    """button for draw_two_lines: select / frame the object the warning is about (a checkpoint near a
    base-game load boundary); None without one."""
    if not name:
        return None

    def draw(row):
        row.operator("og.select_and_frame", text="", icon="RESTRICT_SELECT_OFF").obj_name = name
    return draw


def draw_object_notes(layout, scene, obj):
    """An object's level-wide soft warnings (a checkpoint near a base-game load boundary) in its Object
    Settings: from the cache (level_soft; Warning Settings filter applied)."""
    items = object_notes(scene, obj.name)
    if not items:
        return
    from .panels.spawn import _wrap_text
    box = layout.box()
    col = box.column(align=True); col.scale_y = 0.8
    for m in items:                                  # (the sidebar: wrapped, each sentence on its own lines)
        first = True
        for part in two_lines(m["label"]):
            for t in _wrap_text(part, width=40):
                col.label(text=t, icon="ERROR" if first else "BLANK1")
                first = False


class OG_OT_PartGdIgnore(bpy.types.Operator):
    """Add the part file to this level's Always Include ignore_gd: its .gd no longer lists it (do it when the level
    that loads the file is always loaded with this one). Makes / turns on the include text when needed"""
    bl_idname = "og.part_gd_ignore"
    bl_label = "Add to ignore_gd"
    bl_options = {"REGISTER", "UNDO"}
    col_name: bpy.props.StringProperty(options={"SKIP_SAVE"})
    file: bpy.props.StringProperty(options={"SKIP_SAVE"})

    def execute(self, ctx):
        from .export.includes import add_ignore
        col = bpy.data.collections.get(self.col_name)
        if col is None or not self.file:
            self.report({"WARNING"}, "Level not found")
            return {"CANCELLED"}
        try:
            note = add_ignore(col, self.file)
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        self.report({"INFO"}, f"{self.file} added to ignore_gd" + (f" ({note})" if note else "")
                    + ": export the level again")
        return {"FINISHED"}


CLASSES = (OGWarningSettings, OG_OT_RequiredPopup, OG_OT_RequiredLevelPopup, OG_OT_PartGdIgnore)


# ── level-wide, cached ──────────────────────────────────────────────────────
# Rebuilt after an edit: any depsgraph update that isn't only a move (see
# _on_depsgraph), any addon operator (track_operators: link / path list edits
# send no depsgraph update), undo / redo, file load.
_CACHE = {"dirty": True, "by_actor": {}, "soft": {}, "names": set(), "key": None}


def mark_dirty(*_a):
    _CACHE["dirty"] = True


def _cache_key(scene):
    # (another scene / active level shows its own warnings: switching sends no edit)
    props = getattr(scene, "og_props", None)
    return (scene.name, str(getattr(props, "active_level", "") or "") if props is not None else "")


def level_missing(scene):
    """{actor name: missing list} for every actor of the active level with
    something missing. Cached until the next edit (or another scene / level)."""
    key = _cache_key(scene)
    if _CACHE["dirty"] or _CACHE["key"] != key:
        from .export.navmesh import nav_pass
        nav_pass(True)
        m = {}
        for o in scene.objects:
            m.setdefault(o.name, o)       # (like scene.objects.get: the first one of a name)
        _LOOKUP.update(scene=scene, map=m)
        try:
            _rebuild(scene)
        finally:
            nav_pass(False)
            _LOOKUP.clear()
    return _CACHE["by_actor"]


def _rebuild(scene):
    """Recompute every level object's missing / soft lists."""
    from .collections import _level_objects
    res = {}
    objs = _level_objects(scene)
    banks = _sound_banks(scene)
    senders = trigger_senders(scene, objs)
    # (the scene's links are only read for an actor with a "soft_linked_by" rule: none in most levels)
    lb = _db._cached("soft_linked_by", 0,
                     lambda: {e for e, r in _db._index("actor").items() if r.get("soft_linked_by")})
    linked = linked_index(scene.objects) if any(actor_etype(o) in lb for o in objs) else {}
    sres = {}
    for o in objs:
        m = missing(o, scene, banks=banks)
        if m:
            res[o.name] = m
        s = soft(o, scene, banks, senders, linked)
        if s:
            sres[o.name] = s
    # level-wide: its actor ids in the game's own range (actor_ids.py)
    from .collections import _active_level_col
    from . import actor_ids as _aid
    col = _active_level_col(scene)
    n = _aid.actor_count(col)        # (every id-taking object: actors, cameras, VOL_ links, Always Include)
    text = _aid.level_warning(scene, col, n)
    if text and col is not None:
        sres[_aid.level_key(col)] = [{"panel": "level", "type": _aid.WARNING_TYPE, "level": True, "label": text,
                                      "range": _aid.id_range(_aid.base_id(col), n)}]
    # level-wide: part files its .gd lists that another level loads too (export/part_gd.py: the last export /
    # audit's result, computed here only once after a file load)
    if col is not None and not ignored(scene, "part_gd"):
        try:
            from .export import part_gd as _pg
            items = [{"panel": "level", "type": _pg.WARNING_TYPE, "level": True, "label": m["label"],
                      "file": m["file"], "col": col.name} for m in _pg.level_items(scene, col)]
            if items:
                sres.setdefault(_aid.level_key(col), []).extend(items)
        except Exception as e:
            print(f"[OpenGOAL] part files not checked: {e}")
    _CACHE["by_actor"] = res
    _CACHE["soft"] = sres
    _CACHE["names"] = {o.name for o in objs}
    # (vanilla load boundaries: added by level_soft, which follows checkpoint moves too)
    from .vanilla_lb import checkpoint_names
    _CACHE["vlb_cps"] = checkpoint_names(objs)
    _CACHE["vlb_key"] = None
    _CACHE["key"] = _cache_key(scene)
    _CACHE["dirty"] = False


def actor_missing(o, scene=None):
    """missing(o) from the level cache (computed directly for an object
    outside the active level)."""
    scene = scene or bpy.context.scene
    level_missing(scene)
    if o is not None and o.name in _CACHE["names"]:
        return _CACHE["by_actor"].get(o.name, [])
    return missing(o, scene)


def actor_soft(o, scene=None):
    """soft(o) from the level cache (computed directly outside the level)."""
    scene = scene or bpy.context.scene
    level_missing(scene)
    if o is not None and o.name in _CACHE["names"]:
        return _CACHE["soft"].get(o.name, [])
    return soft(o, scene)


def track_operators(classes):
    """Every addon operator marks the level checks dirty when it finishes
    (call before the classes are registered), and redraws the sidebars: an operator that only sets ID
    properties / list entries sends Blender no notifier, so its panel showed the result only at the next
    redraw (a mouse move). An operator class with og_ui_only = True only changes the selection or the UI
    (WindowManager properties): nothing is marked (a selection change is handled by the depsgraph handlers)."""
    def wrap(f, ui_only):
        def execute(self, ctx):
            try:
                return f(self, ctx)
            finally:
                if not ui_only:
                    _CACHE["dirty"] = True
                    try:                      # the panels' cached scans too (an operator may only set ID properties)
                        from .custom_actors import bump
                        bump()
                    except Exception:
                        pass
                    try:                      # race-ring circles inside this operator's undo step
                        from . import race_rings
                        race_rings.sync_now(ctx)
                    except Exception:
                        pass
                _redraw_sidebars()
        execute._og_dirty = True
        execute.__doc__ = f.__doc__
        return execute
    for c in classes:
        if issubclass(c, bpy.types.Operator) and "execute" in c.__dict__ and not getattr(c.execute, "_og_dirty", False):
            c.execute = wrap(c.execute, bool(c.__dict__.get("og_ui_only", False)))


def level_soft(scene):
    """{actor name: soft warnings} of the active level (same cache as level_missing)."""
    level_missing(scene)
    _vanilla_lb(scene)
    return _CACHE["soft"]


def object_notes(scene, name):
    """The level-wide soft warnings about one of its objects ("obj": a checkpoint near a base-game load
    boundary), from the cache."""
    soft = level_soft(scene)
    lk = _CACHE.get("vlb_lk")
    items = soft.get(lk, ()) if lk else ()
    return [m for m in items if m.get("obj") == name]


def _vanilla_lb(scene):
    """The level's entry: its checkpoints / bounding sphere near the game's own load boundaries (vanilla_lb.py).
    Checked again when a checkpoint / the sphere moves (moves don't mark the cache dirty) or the file changes:
    the key is a few positions, the distances are only computed when it changes."""
    from . import vanilla_lb as _vlb
    try:
        key, items = _vlb.level_warnings(scene, _CACHE.get("vlb_cps", ()))
    except Exception:
        return
    if key == _CACHE.get("vlb_key"):
        return
    _CACHE["vlb_key"] = key
    from .collections import _active_level_col
    from . import actor_ids as _aid
    col = _active_level_col(scene)
    if col is None:
        return
    soft, lk = _CACHE["soft"], _aid.level_key(col)
    _CACHE["vlb_lk"] = lk
    new = [m for m in soft.get(lk, ()) if m.get("type") != _vlb.WARNING_TYPE]
    new += [{"panel": "level", "type": _vlb.WARNING_TYPE, "level": True, "label": m["label"], "obj": m["obj"]}
            for m in items]
    if new:
        soft[lk] = new
    else:
        soft.pop(lk, None)


@bpy.app.handlers.persistent
def _on_depsgraph(scene, depsgraph):
    """Any edit may change what's missing, except a click (selection), moving things (transform-only updates,
    every frame while dragging) and editing a plain level mesh's geometry (Edit Mode): custom_actors.CHANGE,
    worked out by the add-on's first depsgraph handler."""
    if _CACHE["dirty"]:
        return
    from .custom_actors import CHANGE
    if CHANGE[0] == "edit":
        _CACHE["dirty"] = True
        _redraw_sidebars()              # the Export & Compile count shows the new list


def _redraw_sidebars():
    try:
        for w in bpy.context.window_manager.windows:
            for a in w.screen.areas:
                if a.type == "VIEW_3D":
                    for r in a.regions:
                        if r.type == "UI":
                            r.tag_redraw()
    except Exception:
        pass


@bpy.app.handlers.persistent
def _on_load(*_a):
    _CACHE["dirty"] = True
    try:                                # (the part file check runs again: another file / undo)
        from .export import part_gd
        part_gd.clear()
    except Exception:
        pass


_HANDLERS = lambda: ((bpy.app.handlers.depsgraph_update_post, _on_depsgraph), (bpy.app.handlers.load_post, _on_load),
                     (bpy.app.handlers.undo_post, _on_load), (bpy.app.handlers.redo_post, _on_load))


def register_handlers():
    for hl, f in _HANDLERS():
        for old in [x for x in hl if getattr(x, "__name__", "") == f.__name__ and getattr(x, "__module__", "").endswith(".required")]:
            hl.remove(old)
        hl.append(f)


def unregister_handlers():
    for hl, f in _HANDLERS():
        if f in hl:
            hl.remove(f)
