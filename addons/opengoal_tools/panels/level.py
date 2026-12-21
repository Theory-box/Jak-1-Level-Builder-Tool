# ───────────────────────────────────────────────────────────────────────
# panels/level.py — OpenGOAL Level Tools
#
# Level management panels: audit, music, light-baking, level flow, clean.
#
# Auto-generated from the original panels.py by the refactor split.
# Edit freely — this is no longer a generated file.
# ───────────────────────────────────────────────────────────────────────

from __future__ import annotations

from ..collections import level_name
from ..collections import frame_selected, select_only
import bpy
from bpy.types import Panel, Operator
from pathlib import Path
from ..data import SBK_SOUNDS
from ..collections import (
    _active_level_col, _all_level_collections, _classify_object, _recursive_col_objects,
    _ensure_sub_collection, _level_index_in_use, _vis_nick_in_use, _resolve_vis_nick,
)
from ..export import _iso, _lname, _ldir, _goal_src, log
from ..game_text import draw_field
from ..tasks import draw_task_pick
from ..properties import draw_command_list
from .. import model_preview as _mp
from ..audit import run_audit



# ─── Module constants (rescued from the original panels.py) ────────────────
_INC_PARSED = {}                         # the include text's last parse (key: name + text hash)

_AUDIT_ICONS = {
    "ERROR":   "ERROR",
    "WARNING": "ERROR",
    "INFO":    "INFO",
}

_AUDIT_SEVERITY_LABEL = {
    "ERROR":   "\U0001F534",  # 🔴
    "WARNING": "\U0001F7E1",  # 🟡
    "INFO":    "\u2139",      # ℹ
}


class OG_PT_Level(Panel):
    bl_label       = "⚙  Level"
    bl_idname      = "OG_PT_level"
    bl_order = 1
    bl_space_type  = "VIEW_3D"
    bl_region_type = "UI"
    bl_category    = "OpenGOAL"

    def draw(self, ctx):
        layout = self.layout
        props  = ctx.scene.og_props
        scene  = ctx.scene

        levels = _all_level_collections(scene)
        level_col = _active_level_col(scene)

        # ── No levels exist → show Add Level button only ─────────────────
        if not levels:
            layout.label(text="No levels in this file", icon="INFO")
            row = layout.row(align=True)
            row.operator("og.create_level", text="Add Level", icon="ADD")
            row.operator("og.assign_collection_as_level", text="Assign Existing", icon="OUTLINER_COLLECTION")
            return

        # ── Level selector dropdown ──────────────────────────────────────
        row = layout.row(align=True)
        row.prop(props, "active_level", text="")

        if level_col is None:
            return


# ---------------------------------------------------------------------------
# Level > Settings  (sub-panel)
# ---------------------------------------------------------------------------

class OG_PT_LevelSettings(Panel):
    bl_order       = 1
    bl_label       = "⚙  Settings"
    bl_idname      = "OG_PT_level_settings"
    bl_space_type  = "VIEW_3D"
    bl_region_type = "UI"
    bl_category    = "OpenGOAL"
    bl_parent_id   = "OG_PT_level"
    bl_options     = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return _active_level_col(context.scene) is not None

    def draw(self, ctx):
        layout = self.layout
        props  = ctx.scene.og_props
        scene  = ctx.scene
        col    = _active_level_col(scene)
        if col is None:
            return

        s = col.og_level

        # ── Base settings ──────────────────────────────────────────────
        layout.prop(props, "level_name")
        from ..level_rename import draw_name_warning
        draw_name_warning(layout, col)
        draw_field(layout, s, "menu_name")
        layout.prop(props, "vis_nick_override")
        layout.prop(props, "level_index")

        # Derived / read-only info
        name = level_name(col)
        nick_eff = _resolve_vis_nick(col)
        info = layout.row(); info.enabled = False
        info.label(text=f"ISO: {_iso(name)}   Effective Nick: {nick_eff}")

        # Collision + length warnings
        if len(name) > 10:
            w = layout.row(); w.alert = True
            w.label(text=f"Name too long ({len(name)}/10 chars)", icon="ERROR")

        lidx = int(col.get("og_level_index", 100))
        if _level_index_in_use(scene, lidx, exclude_col=col):
            w = layout.row(); w.alert = True
            w.label(text=f"Level index {lidx} collides with another level", icon="ERROR")

        if nick_eff and _vis_nick_in_use(scene, nick_eff, exclude_col=col):
            w = layout.row(); w.alert = True
            w.label(text=f"Nickname '{nick_eff}' collides with another level", icon="ERROR")

        # ── Sound & Music ──────────────────────────────────────────────
        head, body = layout.panel("og_lvl_sound", default_closed=True)
        head.label(text="Sound & Music", icon="SPEAKER")
        if body is not None:
            _draw_sound(body, props)

        # ── Visuals ────────────────────────────────────────────────────
        head, body = layout.panel("og_lvl_visuals", default_closed=True)
        head.label(text="Visuals", icon="LIGHT_SUN")
        if body is not None:
            r = body.row(align=True)
            r.prop(props, "mood")
            r.operator("og.level_use_mood", text="", icon="FILE_BLEND")      # this file's moods (Moods tab)
            if props.mood == "custom":
                body.prop(s, "mood_custom")
            r = body.row(align=True)
            r.prop(s, "mood_func")
            r.operator("og.level_use_mood_func", text="", icon="FILE_BLEND")
            if s.mood_func == "CUSTOM":
                body.prop(s, "mood_func_custom")
            from ..moods import level_conflicts
            from ..required import ignored as _ignored_w
            clash = [] if _ignored_w(ctx.scene, "mood_clash") else level_conflicts(ctx.scene, col)
            if clash:
                h = body.row(); h.enabled = False; h.scale_y = 0.8
                h.label(text=f"Slot {', '.join(map(str, clash))}: the mood's time of day and an effect both use it",
                        icon="ERROR")
            from ..moods import undriven_slots, level_func
            for slot, labels in ([] if _ignored_w(ctx.scene, "mood_undriven") else undriven_slots(ctx.scene, col, cached=True)):
                h = body.row(); h.alert = True; h.scale_y = 0.8
                h.label(text=f"Slot {slot} ({', '.join(labels)}) won't light: "
                             + ("add a Triggered slot effect on it to the mood function" if level_func(ctx.scene, col)
                                else "use one of this file's mood functions with a Triggered slot on it"),
                        icon="ERROR")
            from ..custom_water import drive_conflicts
            for slot, labels in ([] if _ignored_w(ctx.scene, "mood_drive_clash")
                                 else drive_conflicts(ctx.scene, col, cached=True)):
                h = body.row(); h.enabled = False; h.scale_y = 0.8
                h.label(text=f"Slot {slot}: driven differently by {', '.join(labels[:3])}"
                             + (" ..." if len(labels) > 3 else "") + " (the nearest one wins)", icon="ERROR")
            r = body.row(align=True)
            r.prop(s, "ocean")
            r.operator("og.level_use_ocean", text="", icon="FILE_BLEND")    # this file's ocean maps
            if s.ocean == "CUSTOM":
                body.prop(s, "ocean_custom")
            from ..oceans import level_warnings
            for text, red in level_warnings(ctx.scene, col):
                h = body.row(); h.scale_y = 0.8
                if red:
                    h.alert = True
                else:
                    h.enabled = False
                h.label(text=text, icon="ERROR" if red else "INFO")
            body.prop(s, "sun_fade", slider=True)
            body.prop(props, "sky_source")
            if props.sky_source == "custom":
                body.prop(s, "sky_custom")              # (a list of the known levels, any text: level_pick.py)
                from ..level_pick import draw_note
                draw_note(body, ctx.scene, s, "sky_custom")
            body.prop(props, "texture_source")
            hint = body.column(); hint.enabled = False; hint.scale_y = 0.7
            hint.label(text="Texture remap: Flut Flut eyes, water, dark eco pools,", icon="INFO")
            hint.label(text="dying enemies (things drawn with generic textures)", icon="BLANK1")
            # the fog and lights: the level's mood (Moods tab); the old Fog override's
            # values stay in the file until converted
            from ..moods import level_mood
            r = body.row(align=True)
            if level_mood(ctx.scene, col) is not None:
                r.operator("og.level_edit_mood", text="Edit Mood (fog, lights)", icon="LIGHT_SUN")
            else:
                r.operator("og.level_make_mood", text="Make a Custom Mood (fog, lights)", icon="ADD")
            if props.fog_override_enabled:
                box = body.box()
                h = box.row(); h.enabled = False
                h.label(text="Fog override was replaced by custom moods:", icon="INFO")
                box.operator("og.mood_from_fog_override", icon="FILE_REFRESH")

        # ── Gameplay ───────────────────────────────────────────────────
        head, body = layout.panel("og_lvl_gameplay", default_closed=True)
        head.label(text="Gameplay", icon="ARMATURE_DATA")
        if body is not None:
            body.prop(props, "bottom_height")
            row = body.row(align=True)
            row.prop(s, "orb_count")
            auto = col.get("og_orb_count_auto")
            row.operator("og.count_orbs", text=f"Auto: {auto}" if auto is not None else "Count", icon="FILE_REFRESH")
            if s.orb_count.strip() and not s.orb_count.strip().isdigit():
                w = body.row(); w.alert = True
                w.label(text="Orb Count: a whole number, or blank for the automatic count", icon="ERROR")
            body.prop(s, "wall_angle")
            body.prop(s, "double_sided")
            if s.double_sided:
                w = body.row(); w.alert = True
                w.label(text="Doubles the collision mesh", icon="ERROR")
            _draw_checkpoint_list(body, scene)
            _draw_tasks(body, s)

        # ── Project Settings (the whole .blend, not this level) ───────
        head, body = layout.panel("og_lvl_project", default_closed=True)
        head.label(text="Project Settings", icon="WORLD")
        if body is not None:
            ps = scene.og_project
            body.prop(ps, "retail_checkpoint")
            body.prop(ps, "new_game_checkpoint")
            body.prop(ps, "quit_checkpoint")
            body.prop(ps, "discord_status")
            hint = body.column(); hint.enabled = False; hint.scale_y = 0.7
            hint.label(text="For every level of this .blend. Blank: the game's own", icon="INFO")
            from ..project_file import draw as _draw_project
            _draw_project(body.box(), scene)

        # ── Others ─────────────────────────────────────────────────────
        head, body = layout.panel("og_lvl_others", default_closed=True)
        head.label(text="Others", icon="PREFERENCES")
        if body is not None:
            others = body
            from ..export.paths import obs_stem, obs_not_ours, obs_taken, clean_obs_name
            body.prop(s, "obs_name", placeholder=f"{name}-obs")
            stem = obs_stem(name, col)
            if clean_obs_name(s.obs_name) in obs_taken(name, col):
                w = body.row(); w.alert = True
                w.label(text=f"{clean_obs_name(s.obs_name)}.gc is another file of the level: {stem}.gc is used",
                        icon="ERROR")
            elif s.obs_name.strip() and clean_obs_name(s.obs_name) != s.obs_name.strip():
                h = body.row(); h.enabled = False; h.scale_y = 0.7
                h.label(text=f"Written as {stem}.gc", icon="INFO")
            bad = obs_not_ours(name, col)
            if bad:
                w = body.column(align=True); w.alert = True
                w.label(text=f"{stem}.gc wasn't written by the addon:", icon="ERROR")
                w.label(text="exporting overwrites it. Give the addon's file another name", icon="BLANK1")
            from ..export.paths import part_stem, part_not_ours
            body.prop(s, "part_name", placeholder=f"{name}-part")
            pstem = part_stem(name, col)
            pclean = clean_obs_name(s.part_name)
            if pclean and pclean != pstem:
                w = body.row(); w.alert = True
                w.label(text=f"{pclean}.gc is another file of the level or the game's: {pstem}.gc is used",
                        icon="ERROR")
            elif s.part_name.strip() and pclean != s.part_name.strip():
                h = body.row(); h.enabled = False; h.scale_y = 0.7
                h.label(text=f"Written as {pstem}.gc", icon="INFO")
            if part_not_ours(name, col):
                w = body.column(align=True); w.alert = True
                w.label(text=f"{pstem}.gc wasn't written by the addon:", icon="ERROR")
                w.label(text="the level's particles overwrite it. Give the addon's part file another name", icon="BLANK1")
            body.prop(s, "bsphere")
            r = body.row(align=True)
            r.prop(s, "part_start"); r.prop(s, "group_start")
            if s.bsphere is None:
                hint = body.row(); hint.enabled = False; hint.scale_y = 0.7
                hint.label(text="No sphere: computed from the checkpoints", icon="INFO")
            body.prop(props, "base_id")
            from ..actor_ids import draw_note as _draw_aid_note
            _draw_aid_note(body, ctx.scene, col)            # (ids in the game's own range: + Move to a free range)
            body.prop(props, "actor_name_nick")
            ch, cb = body.panel("og_lvl_commands", default_closed=True)
            ch.label(text="Commands", icon="CONSOLE")
            if cb is not None:
                draw_command_list(cb, s, "load_cmds", "Load Commands", owner="LEVEL")
                draw_command_list(cb, s, "alt_load_cmds", "Alt Load Commands", owner="LEVEL")
                cb.prop(s, "priority")
                cb.prop(s, "wait_for_load")
            # Always Include (export/includes.py)
            box = others.box()
            box.prop(props, "include_enabled")
            if props.include_enabled:
                row = box.row(align=True)
                row.prop_search(props, "include_text", bpy.data, "texts", text="")
                row.operator("og.include_create", text="", icon="ADD")
                row.operator("og.include_edit", text="", icon="TEXT")
                row.operator("og.include_template", text="", icon="FILE_TEXT")
                from ..export import includes as _inc
                txt = bpy.data.texts.get(props.include_text) if props.include_text else None
                if txt is None:
                    box.label(text="Pick or create an include text", icon="INFO")
                elif not txt.as_string().strip():
                    box.operator("og.include_template", text="Insert Template", icon="FILE_TEXT")
                    box.label(text="Empty — Insert Template shows every key", icon="INFO")
                else:
                    s = txt.as_string()             # (parsed again only when the text changed)
                    key = (txt.name, hash(s))
                    if _INC_PARSED.get("key") != key:
                        _INC_PARSED.update(key=key, val=_inc.parse(s))
                    data, errs = _INC_PARSED["val"]
                    st = box.column(); st.scale_y = 0.8
                    st.label(text=_inc.summary(data), icon="CHECKMARK" if not errs else "INFO")
                    for e in errs[:4]:
                        w = st.row(); w.alert = True; w.label(text=e, icon="ERROR")


def _draw_sound(layout, props):
    """Level music + sound banks (was the Music panel)."""
    layout.prop(props, "music_bank", text="Music Bank")
    b1 = props.sound_bank_1
    b2 = props.sound_bank_2
    col2 = layout.column(align=True)
    col2.prop(props, "sound_bank_1", text="Sound Bank 1")
    col2.prop(props, "sound_bank_2", text="Sound Bank 2")
    if b1 != "none" and b1 == b2:
        layout.label(text="Bank 1 and Bank 2 are the same", icon="ERROR")
    n_common = len(SBK_SOUNDS.get("common", []))
    n_level  = len(set(SBK_SOUNDS.get(b1, [])) | set(SBK_SOUNDS.get(b2, [])))
    hint = layout.row(); hint.enabled = False
    hint.label(text=f"{n_common} common  +  {n_level} level  =  {n_common + n_level} sounds", icon="INFO")


_CPS: dict = {}


def _draw_checkpoint_list(layout, scene):
    """The level's checkpoints; clicking one selects it."""
    from ..collections import _level_objects, spawn_uid
    from ..custom_actors import _SGEN
    key = (scene.name, str(getattr(scene.og_props, "active_level", "")), _SGEN[0])
    cps = _CPS.get("v") if _CPS.get("key") == key else None   # (the level walked again only after an edit)
    try:
        if cps is not None and any(o.name is None for o in cps):
            cps = None
    except ReferenceError:                # (an object removed without an update yet)
        cps = None
    if cps is None:
        cps = sorted((o for o in _level_objects(scene)
                      if o.name.startswith("CHECKPOINT_") and o.type == "EMPTY" and not o.name.endswith("_CAM")),
                     key=lambda o: (spawn_uid(o) != "start", o.name))
        _CPS.update(key=key, v=cps)
    hd, body = layout.panel("og_lvl_checkpoints", default_closed=True)
    head = hd.row(align=True)
    head.label(text=f"Checkpoints ({len(cps)})", icon="EMPTY_SINGLE_ARROW")
    head.operator("og.spawn_checkpoint", text="", icon="ADD")
    if not any(spawn_uid(o) == "start" for o in cps):
        w = layout.row(); w.alert = True
        w.label(text='No "start" checkpoint', icon="ERROR")
    if body is None:
        return
    colm = body.column(align=True)
    for o in cps:
        row = colm.row(align=True)
        op = row.operator("og.select_and_frame", text=spawn_uid(o) or o.name,
                          icon="RADIOBUT_ON" if o.select_get() else "RADIOBUT_OFF", depress=o.select_get())
        op.obj_name = o.name


def _draw_tasks(layout, s):
    from ..level_settings import auto_tasks
    auto = auto_tasks(s)
    hd, body = layout.panel("og_lvl_tasks", default_closed=True)
    head = hd.row(align=True)
    n = len(s.tasks) + len(auto)
    head.label(text=f"Tasks ({n})" if n else "Tasks", icon="CHECKBOX_HLT")
    head.operator("og.level_task_add", text="", icon="ADD")
    if body is None:
        return
    colm = body.column(align=True)
    for name, i in auto:
        r = colm.row(); r.enabled = False
        r.label(text=f"{name}  ({i}, custom task of this level)", icon="CHECKMARK")
    for i, r in enumerate(s.tasks):
        row = draw_task_pick(colm, r, "task")
        row.operator("og.level_task_remove", text="", icon="REMOVE").index = i


class OG_PT_LevelManagerSub(Panel):
    bl_label       = "🗂  Level Manager"
    bl_idname      = "OG_PT_level_manager"
    bl_space_type  = "VIEW_3D"
    bl_region_type = "UI"
    bl_category    = "OpenGOAL"
    bl_parent_id   = "OG_PT_level"
    bl_order       = 0
    bl_options     = {"DEFAULT_CLOSED"}

    def draw(self, ctx):
        # the active level is picked in the drop-down at the top of the Level panel
        layout = self.layout
        row = layout.row(align=True)
        row.operator("og.create_level",               text="Add Level",       icon="ADD")
        row.operator("og.assign_collection_as_level", text="Assign Existing", icon="OUTLINER_COLLECTION")



class OG_OT_SortLevelObjects(Operator):
    """Sort all loose objects in the active level into the correct sub-collections.

    'Loose' means either:
      - Directly in the level collection (no sub-collection), OR
      - In a sub-collection but the wrong one (e.g. a mesh in Spawnables)

    Classification rules:
      MESH, not VOL_          → Geometry (its folders kept)
      VOL_                    → Triggers
      ACTOR_ empty            → Spawnables / (Spawn Objects category) [/ Crates, Money, Eco, Particles]
      SPAWN_ / CHECKPOINT_    → Spawns
      *_wp_* / *_wpb_*        → Waypoints
      AMBIENT_                → Sound Emitters
      CAMERA_ (camera)        → Cameras
    Objects that can't be classified are left in place with a warning.
    """
    bl_idname   = "og.sort_level_objects"
    bl_label    = "Sort & Clean"
    bl_options  = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        from ..model_preview import clean_level, _is_any_preview
        scene     = ctx.scene
        level_col = _active_level_col(scene)
        if level_col is None:
            self.report({"ERROR"}, "No active level collection")
            return {"CANCELLED"}

        # Gather every object in the level (all sub-collections included)
        all_objs = list(_recursive_col_objects(level_col, exclude_no_export=False))
        # curves used by the level's paths go to Paths (also ones outside the level)
        from ..path_curves import path_curves_of, TAG
        for c in path_curves_of(all_objs):
            c[TAG] = True
            if c not in all_objs:
                all_objs.append(c)

        moved   = []
        skipped = []
        level_tree = [level_col] + list(level_col.children_recursive)
        from ..collections import mesh_feature_use, _feature_cols, _COL_PATH_GEO, spawnable_family_paths
        feature_cols = _feature_cols(level_col)
        # the family folders (Pickups / Crates ...) inside a category: another type in one is sorted out
        _lv = str(level_col.get("og_level_name", level_col.name))
        _fam = {p: bpy.data.collections.get(f"{_lv}." + ".".join(p)) for p in spawnable_family_paths()}

        def _in_other_family(obj, target_path):
            return any(c is not None and p != target_path and p[:len(target_path)] == target_path
                       and obj.name in c.all_objects for p, c in _fam.items())

        for obj in all_objs:
            target_path = _classify_object(obj)
            if target_path is None:
                if not _is_any_preview(obj):
                    skipped.append(obj.name)
                continue
            # meshes used by another feature (ocean grids, custom actors' meshes,
            # Disable Export folders ...) stay where they are
            if target_path == _COL_PATH_GEO and mesh_feature_use(obj, level_col, feature_cols):
                continue

            # Find where the object currently lives within the level
            target_col = _ensure_sub_collection(level_col, *target_path)

            # Already in the right collection, or a folder of it (the user's own
            # Geometry folders) — skip
            if obj.name in target_col.all_objects and not _in_other_family(obj, target_path):
                continue

            # Link into target
            target_col.objects.link(obj)

            # Unlink from scene root if present
            if obj.name in scene.collection.objects:
                scene.collection.objects.unlink(obj)

            # Unlink from the level's other collections (other levels', scenes' and the user's own
            # collections keep it; a linked library one can't be changed: skipped, the rest go on)
            for col in level_tree:
                if col == target_col or col.library is not None or obj.name not in col.objects:
                    continue
                try:
                    col.objects.unlink(obj)
                except RuntimeError as e:
                    log(f"[sort] {obj.name}: not unlinked from {col.name} ({e})")

            moved.append(f"{obj.name} → {'/'.join(target_path)}")
            log(f"[sort] {obj.name} → {target_path}")

        if moved:
            self.report({"INFO"}, f"Sorted {len(moved)} object(s)")
            for m in moved:
                log(f"  [sort] {m}")
        else:
            self.report({"INFO"}, "Everything already sorted")

        c = clean_level(scene, level_col)
        cleaned = [f"{n} {k}" for k, n in (("preview(s)", c["previews"]), ("empty collection(s)", c["collections"]),
                                          ("unused data block(s)", c["data"])) if n]
        if cleaned:
            log(f"[clean] removed {', '.join(cleaned)}")
            self.report({"INFO"}, ("Sorted " + str(len(moved)) + " object(s); " if moved else "") + "removed " + ", ".join(cleaned))

        if skipped:
            self.report({"WARNING"}, f"Could not classify {len(skipped)} object(s): {', '.join(skipped[:5])}")

        return {"FINISHED"}



class OG_PT_CollectionProperties(Panel):
    bl_label       = "📂  Collections"
    bl_idname      = "OG_PT_collection_props"
    bl_space_type  = "VIEW_3D"
    bl_region_type = "UI"
    bl_category    = "OpenGOAL"
    bl_parent_id   = "OG_PT_level"
    bl_order       = 2
    bl_options     = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, ctx):
        return _active_level_col(ctx.scene) is not None

    def draw(self, ctx):
        layout = self.layout
        layout.operator("og.sort_level_objects", text="Sort & Clean", icon="SORTSIZE")
        r = layout.row(); r.enabled = False; r.scale_y = 0.7
        r.label(text="Sorts objects; removes orphan previews, empty collections, unused data")



class OG_PT_DisableExport(Panel):
    bl_label       = "Disable Export"
    bl_idname      = "OG_PT_disable_export"
    bl_space_type  = "VIEW_3D"
    bl_region_type = "UI"
    bl_category    = "OpenGOAL"
    bl_parent_id   = "OG_PT_collection_props"
    bl_options     = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, ctx):
        return _active_level_col(ctx.scene) is not None

    def draw(self, ctx):
        layout = self.layout
        level_col = _active_level_col(ctx.scene)
        if level_col is None:
            return

        children = sorted(level_col.children, key=lambda c: c.name)

        if not children:
            layout.label(text="No sub-collections")
        else:
            for col in children:
                _draw_skip_tree(layout, col, 0)


_TREE_OPEN: set = set()   # Disable Export list: expanded collections (UI only)


def _draw_skip_tree(layout, c, depth):
    """One row per collection (its "skip_export" custom property), children
    under an arrow, at any depth."""
    row = layout.row(align=True)
    if depth:
        row.separator(factor=1.5 * depth)
    if c.children:
        op = row.operator("og.toggle_skip_tree", text="", emboss=False,
                          icon="DISCLOSURE_TRI_DOWN" if c.name in _TREE_OPEN else "DISCLOSURE_TRI_RIGHT")
        op.col_name = c.name
    else:
        row.label(text="", icon="BLANK1")
    on = bool(c.get("skip_export", False))
    op = row.operator("og.toggle_collection_no_export", text=c.name, emboss=False,
                      icon="CHECKBOX_HLT" if on else "CHECKBOX_DEHLT")
    op.col_name = c.name
    if c.name in _TREE_OPEN:
        for ch in sorted(c.children, key=lambda x: x.name):
            _draw_skip_tree(layout, ch, depth + 1)


class OG_OT_ToggleSkipTree(Operator):
    """Show / hide this collection's sub-collections"""
    bl_idname = "og.toggle_skip_tree"
    bl_label  = "Expand"
    bl_options = {"INTERNAL"}

    col_name: bpy.props.StringProperty()

    def execute(self, ctx):
        _TREE_OPEN.symmetric_difference_update({self.col_name})
        for area in ctx.screen.areas:
            area.tag_redraw()
        return {"FINISHED"}



class OG_OT_RunAudit(Operator):
    """Scan the active level for configuration errors, warnings, and info"""
    bl_idname  = "og.run_audit"
    bl_label   = "Run Audit"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        scene   = ctx.scene
        results = scene.og_audit_results
        results.clear()
        scene.og_audit_results_index = 0

        issues = run_audit(scene)
        for issue in issues:
            item          = results.add()
            item.severity = issue["severity"]
            item.message  = issue["message"]
            item.obj_name = issue.get("obj_name") or ""

        self.report({"INFO"}, f"Audit complete — {len(issues)} issue(s) found.")
        return {"FINISHED"}



class OG_OT_AuditSelectObject(Operator):
    """Select and frame the object linked to this audit result"""
    bl_idname  = "og.audit_select_object"
    bl_label   = "Select"
    bl_options = {"REGISTER", "UNDO"}
    og_ui_only = True               # (selection + view: required.track_operators rechecks nothing)

    obj_name: bpy.props.StringProperty()

    def execute(self, ctx):
        obj = ctx.scene.objects.get(self.obj_name)
        if obj is None:
            self.report({"WARNING"}, f"Object '{self.obj_name}' not found.")
            return {"CANCELLED"}
        select_only(obj, ctx)
        frame_selected(ctx)
        return {"FINISHED"}



class OG_PT_LevelAudit(Panel):
    bl_label       = "🔍  Level Audit"
    bl_idname      = "OG_PT_level_audit"
    bl_space_type  = "VIEW_3D"
    bl_region_type = "UI"
    bl_category    = "OpenGOAL"
    bl_parent_id   = "OG_PT_level"
    bl_order       = 3
    bl_options     = {"DEFAULT_CLOSED"}

    def draw_header(self, ctx):
        results  = ctx.scene.og_audit_results
        errors   = sum(1 for r in results if r.severity == "ERROR")
        warnings = sum(1 for r in results if r.severity == "WARNING")
        if errors:
            self.layout.label(text=f"{errors}E {warnings}W", icon="ERROR")
        elif warnings:
            self.layout.label(text=f"{warnings}W", icon="ERROR")

    def draw(self, ctx):
        layout  = self.layout
        scene   = ctx.scene
        results = scene.og_audit_results

        layout.operator("og.run_audit", text="Run Audit", icon="VIEWZOOM")

        if not results:
            layout.label(text="Press Run Audit to check the level.", icon="INFO")
            return

        errors   = sum(1 for r in results if r.severity == "ERROR")
        warnings = sum(1 for r in results if r.severity == "WARNING")
        infos    = sum(1 for r in results if r.severity == "INFO")

        row = layout.row()
        row.enabled = False
        row.label(text=f"{errors} error(s)  ·  {warnings} warning(s)  ·  {infos} info")

        layout.separator(factor=0.5)

        for r in results:
            box    = layout.box()
            header = box.row(align=True)
            icon   = _AUDIT_ICONS.get(r.severity, "DOT")
            prefix = _AUDIT_SEVERITY_LABEL.get(r.severity, "")
            header.label(text=f"{prefix}  {r.severity}", icon=icon)
            if r.obj_name:
                op = header.operator("og.audit_select_object", text="", icon="RESTRICT_SELECT_OFF")
                op.obj_name = r.obj_name

            # Word-wrap message into ~55-char lines
            col   = box.column(align=True)
            col.scale_y = 0.85
            words = r.message.split(" ")
            line  = ""
            for word in words:
                test = (line + " " + word).strip()
                if len(test) > 55 and line:
                    col.label(text=line)
                    line = word
                else:
                    line = test
            if line:
                col.label(text=line)

            if r.obj_name:
                sub = box.row()
                sub.enabled = False
                sub.scale_y = 0.75
                sub.label(text=f"  {r.obj_name}", icon="OBJECT_DATA")



class OG_OT_CleanLevelFiles(Operator):
    """Delete generated files for the current level so the next build writes them fresh.
    Removes: obs.gc, .jsonc, .glb, .gd — forces a clean compile without stale cached data."""
    bl_idname = "og.clean_level_files"
    bl_label  = "Clean Level Files"
    bl_description = "Delete generated level files to force a clean rebuild (obs.gc, jsonc, glb, gd): asks first, listing them"

    @staticmethod
    def targets(name):
        # goal_src obs.gc — the one that causes stale compile errors; custom_assets files
        from ..export.paths import obs_stem, part_stem, file_not_ours, PART_MARK
        obs_gc = _goal_src() / "levels" / name / f"{obs_stem(name)}.gc"
        part_gc = obs_gc.with_name(f"{part_stem(name)}.gc")
        assets = _ldir(name)
        out = [obs_gc] + ([] if file_not_ours(part_gc, PART_MARK) else [part_gc])     # (a user's own: kept)
        out += [assets / f"{name}.jsonc", assets / f"{name}.glb"]
        # .gd is named after the effective nick (override or auto) - remove any.
        if assets.exists():
            out += sorted(assets.glob("*.gd"))
        return out

    def invoke(self, ctx, event):
        if not _lname(ctx):
            self.report({"ERROR"}, "No level name set")
            return {"CANCELLED"}
        return ctx.window_manager.invoke_props_dialog(self, width=420, title="Clean Level Files",
                                                      confirm_text="Delete")

    def draw(self, ctx):
        name = _lname(ctx)
        have = [p for p in self.targets(name) if p.exists()]
        col = self.layout.column(align=True)
        if not have:
            col.label(text=f"No generated files of '{name}' to delete", icon="INFO")
            return
        col.label(text="These files will be deleted:", icon="TRASH")
        for p in have:
            col.label(text=str(p), icon="FILE")
        col.separator()
        col.label(text="The next build writes them again.", icon="INFO")

    def execute(self, ctx):
        name = _lname(ctx)
        if not name:
            self.report({"ERROR"}, "No level name set")
            return {"CANCELLED"}

        deleted = []
        skipped = []
        locked = []
        for p in self.targets(name):
            if p.exists():
                try:
                    p.unlink()
                    deleted.append(p.name)
                except OSError:              # (open elsewhere, e.g. the .glb in a viewer: the rest still go)
                    locked.append(p.name)
            else:
                skipped.append(p.name)
        if locked:
            self.report({"WARNING"}, f"In use, not deleted: {', '.join(locked)}")

        if deleted:
            self.report({"INFO"}, f"Deleted: {', '.join(deleted)}" +
                        (f"  (not found: {', '.join(skipped)})" if skipped else ""))
        else:
            self.report({"WARNING"}, f"Nothing to delete — files not found for '{name}'")
        return {"FINISHED"}




# ─── Classes to register ───────────────────────────────────────────────────
CLASSES = (
    OG_PT_Level,
    OG_PT_LevelSettings,
    OG_PT_LevelManagerSub,
    OG_OT_SortLevelObjects,
    OG_PT_CollectionProperties,
    OG_PT_DisableExport,
    OG_OT_ToggleSkipTree,
    OG_OT_RunAudit,
    OG_OT_AuditSelectObject,
    OG_PT_LevelAudit,
    OG_OT_CleanLevelFiles,
)


def draw_text_editor_header(self, ctx):
    """Text Editor header: Insert Template button while editing a level's
    include text (Level > Settings > Always Include)."""
    space = ctx.space_data
    txt = getattr(space, "text", None)
    if txt is None:
        return
    for col in bpy.data.collections:
        if col.get("og_is_level") and col.get("og_include_text") == txt.name:
            op = self.layout.operator("og.include_template", text="Insert Template", icon="FILE_TEXT")
            op.text_name = txt.name
            return
