# ───────────────────────────────────────────────────────────────────────
# operators/level.py — OpenGOAL Level Tools
#
# Level and collection management: create/assign/delete levels, sort objects, music-zone properties, GOAL code, lump rows.
# ───────────────────────────────────────────────────────────────────────

from __future__ import annotations

from ..collections import is_waypoint
from ..collections import clean_level_name, level_name
import bpy, os, re, json, subprocess, threading, time, math, mathutils
from pathlib import Path
from bpy.props import (StringProperty, BoolProperty, IntProperty,
                       EnumProperty, FloatProperty, CollectionProperty)
from bpy.types import Operator
from ..data import LEVEL_BANKS, TEXTURE_SOURCE_ITEMS, SKY_SOURCE_VALUES
from ..collections import (
    _active_level_col, _all_level_collections, _set_blender_active_collection, _next_free_level_index,
    _level_index_in_use, _vis_nick_in_use, _suggest_unique_vis_nick,
)
from ..export import log, remove_level
from .. import model_preview as _mp
from ..actor_ids import NEW_LEVEL_BASE_MIN, BASE_ID_MIN, BASE_ID_MAX, next_free_base
import re as _re

from .misc import _flava_items_for_active

# ─── Rescued module-level symbols (from original operators.py) ────────────
_MUSIC_BANK_ITEMS = [(b[0], b[1], b[2], b[3]) for b in LEVEL_BANKS if b[0] != "none"]
_GOAL_BOILERPLATE = """\
;;-*-Lisp-*-
(in-package goal)
;; {name}-obs.gc custom code — injected by OpenGOAL Level Tools
;; Entity type: {etype}
;;
;; Replace this with your deftype + defstate + init-from-entity!
;; See knowledge-base/research/opengoal/goal-scripting.md for reference.
;;
;; IMPORTANT:
;;   • First field starts at offset-assert 176 (end of process-drawable base)
;;   • Each state :code loop must call (suspend) or the game will freeze
;;   • Compile errors appear in the goalc build log, not in Blender
;;   • The entity type name in your deftype must match what you put in ACTOR_<n>_<uid>
;;     i.e. ACTOR_{etype}_0 expects a (deftype {etype} (process-drawable) ...)

(deftype {etype} (process-drawable)
  ()   ;; add fields here starting at :offset-assert 176
  (:states {etype}-idle))

(defstate {etype}-idle ({etype})
  :code
    (behavior ()
      (loop (suspend))))

(defmethod init-from-entity! ((this {etype}) (arg0 entity-actor))
  (set! (-> this root) (new 'process 'trsqv))
  (process-drawable-from-entity! this arg0)
  (go {etype}-idle)
  (none))
"""




def _project_owner(scene, name):
    """The other .blend (or "user") with a level of this name in og-project.jsonc ('' when none)."""
    try:
        from ..project_file import _others_safe
        return _others_safe(scene)["levels"].get(name, ("",))[0]
    except Exception:
        return ""


def _vanilla_level_names():
    """The game's level names (a custom level with one would replace its level-info entry)."""
    from .. import db
    # (and "lt": the add-on's shared files / types are lt-<name>, a level's types <level>-<name>)
    # ("common": goal_src/jak1/levels/common/ is the game's shared level code, not a level)
    return set(db.DB.get("TextureSlots", {})) | {"title", "intro", "demo", "halfpipe", "default-level", "lt"} | _GAME_FOLDERS


# the game's own goal_src/jak1/levels/ folders (Remove Level would mix with / delete their code)
_GAME_FOLDERS = frozenset((
    "beach", "citadel", "common", "darkcave", "demo", "finalboss", "firecanyon", "flut_common", "intro", "jungle",
    "jungleb", "lavatube", "maincave", "misty", "ogre", "racer_common", "robocave", "rolling", "snow", "sunken",
    "swamp", "test-zone", "title", "training", "village1", "village2", "village3", "village_common"))


def _validate_level(op, scene, raw_name, index, nick, exclude=None):
    """Checks a new / edited level's name, index and vis nickname (exclude:
    the level being edited). Returns (name, nick) or None after reporting."""
    name = clean_level_name(raw_name)
    err = None
    if not name:
        err = "Level name cannot be empty"
    elif len(name) > 10:
        err = f"Level name '{name}' is {len(name)} chars — max 10"
    elif not re.fullmatch(r"[a-z][a-z0-9-]*", name):
        # (it goes into GOAL code and file paths as is)
        err = f"Level name '{name}': letters, digits and dashes only, starting with a letter"
    elif name in _vanilla_level_names():
        err = f"'{name}' is one of the game's levels: pick another name"
    elif any(c != exclude and c.get("og_level_name", "") == name for c in _all_level_collections(scene)):
        err = f"A level named '{name}' already exists"
    elif _project_owner(scene, name):
        err = f"'{name}' is a level of another .blend of this project ('{_project_owner(scene, name)}')"
    elif _level_index_in_use(scene, index, exclude_col=exclude):
        err = f"Level index {index} is already in use by another level"
    if err is None:
        nick = nick.strip().lower() or _suggest_unique_vis_nick(scene, name, exclude_col=exclude)
        if len(nick) > 3:
            err = f"Vis nickname '{nick}' must be 3 characters or fewer"
        elif _vis_nick_in_use(scene, nick, exclude_col=exclude):
            err = f"Vis nickname '{nick}' is already used by another level"
    if err:
        op.report({"ERROR"}, err)
        return None
    if exclude is None or level_name(exclude) != name:
        # (a warning only: the folder can be the user's own Always Include code; Remove Level keeps those files)
        try:
            from ..export.levels import foreign_level_files
            foreign = foreign_level_files(name)
        except Exception:
            foreign = []
        if foreign:
            more = f" (+{len(foreign) - 1} more)" if len(foreign) > 1 else ""
            op.report({"WARNING"}, f"goal_src/jak1/levels/{name}/ already has files the add-on didn't write "
                                   f"({foreign[0].name}{more}): the level's code goes next to them")
    return name, nick


def _warn_ranges(op, scene, col):
    """After a Base Actor ID is set: a warning when the level's actor id range overlaps another level's (this .blend's
    or the project's). The value stays (Level Settings shows the warning and Move to a free range)."""
    try:
        from ..actor_ids import range_warnings
        w = range_warnings(scene, col)
    except Exception:
        return
    if w:
        op.report({"WARNING"}, f"Level '{level_name(col)}': " + "; ".join(w))
        log(f"[collections] WARNING: {level_name(col)}: " + "; ".join(w))


def _init_level_col(ctx, col, name, base_id, index, nick, texture_source):
    """Make col a new level: its settings, Geometry collection + GLB exporter,
    and the active level."""
    col["og_is_level"]          = True
    col["og_level_name"]        = name
    col["og_base_id"]           = base_id
    col["og_level_index"]       = index
    col["og_bottom_height"]     = -20.0
    col["og_vis_nick_override"] = nick
    col["og_sound_bank_1"]      = "none"
    col["og_sound_bank_2"]      = "none"
    col["og_music_bank"]        = "none"
    col["og_mood"]              = "village1"
    col["og_texture_source"]    = texture_source
    col["og_sky_source"]        = texture_source if texture_source in SKY_SOURCE_VALUES else "none"
    col["og_fog_override_enabled"] = False
    col["og_fog_color"]         = (0.376, 0.502, 0.627)
    col["og_fog_start"]         = 25.0
    col["og_fog_end"]           = 200.0
    col["og_fog_max"]           = 0.95
    col["og_fog_min"]           = 0.10
    from ..export.glb import geometry_collection, glb_exporter
    glb_exporter(geometry_collection(col))
    ctx.scene.og_props.active_level = col.name
    _set_blender_active_collection(ctx, col)


_BASE_ID_DESC = ("First actor id - 1 (the level's actors: + 1, + 2 ...). Unique per level, above the game's own actors' "
                 "ids (326-24579): the game's saved state of an actor with the same id overrides yours. Suggested: "
                 "the next free range of the project")


class OG_OT_CreateLevel(Operator):
    """Create a new level collection with default settings."""
    bl_idname   = "og.create_level"
    bl_label    = "Add Level"
    bl_options  = {"REGISTER", "UNDO"}

    level_name: StringProperty(name="Level Name", default="my-level",
                               description="Name for the new level (lowercase, dashes)")
    base_id:    IntProperty(name="Base Actor ID", default=NEW_LEVEL_BASE_MIN, min=BASE_ID_MIN, max=BASE_ID_MAX,
                            description=_BASE_ID_DESC)
    level_index: IntProperty(name="Level Index", default=100, min=1, max=10000,
                             description="Unique level-load-info :index. Must not collide with vanilla or other custom levels. Safe range: 100+")
    vis_nick:   StringProperty(name="Vis Nickname", default="",
                               description="3-letter nickname used for DGO/vis files. Auto-suggested from name; must be unique across levels")
    texture_source: EnumProperty(name="Texture Remap / Sky", items=TEXTURE_SOURCE_ITEMS, default="none",
                                 description="Vanilla level for the texture remap and the sky (both can be changed apart in "
                                             "Level Settings). Use 'None' for levels streamed alongside another custom level")

    def invoke(self, ctx, event):
        if _all_level_collections(ctx.scene):
            self.level_name = "new-level"
        self.base_id = next_free_base(ctx.scene)
        self.level_index = _next_free_level_index(ctx.scene)
        self.vis_nick = _suggest_unique_vis_nick(ctx.scene, self.level_name)
        return ctx.window_manager.invoke_props_dialog(self)

    def execute(self, ctx):
        if not self.properties.is_property_set("base_id"):
            self.base_id = next_free_base(ctx.scene)        # (run without its dialog: the next free range too)
        if not self.properties.is_property_set("level_index"):
            self.level_index = _next_free_level_index(ctx.scene)   # (and the next free index)
        ok = _validate_level(self, ctx.scene, self.level_name, self.level_index, self.vis_nick)
        if ok is None:
            return {"CANCELLED"}
        name, nick_clean = ok

        # Create the level collection
        col = bpy.data.collections.new(name)
        ctx.scene.collection.children.link(col)

        _init_level_col(ctx, col, name, self.base_id, self.level_index, nick_clean, self.texture_source)

        self.report({"INFO"}, f"Created level '{name}' (base ID {self.base_id}, index {self.level_index}, nick '{nick_clean}')")
        log(f"[collections] Created level collection '{name}' base_id={self.base_id} index={self.level_index} nick={nick_clean}")
        _warn_ranges(self, ctx.scene, col)
        return {"FINISHED"}

class OG_OT_AssignCollectionAsLevel(Operator):
    """Assign an existing Blender collection as a level."""
    bl_idname   = "og.assign_collection_as_level"
    bl_label    = "Assign Collection as Level"
    bl_options  = {"REGISTER", "UNDO"}

    col_name:   StringProperty(name="Collection",
                               description="Existing collection to designate as a level")
    level_name: StringProperty(name="Level Name", default="my-level",
                               description="Level name (max 10 chars, lowercase with dashes)")
    base_id:    IntProperty(name="Base Actor ID", default=NEW_LEVEL_BASE_MIN, min=BASE_ID_MIN, max=BASE_ID_MAX,
                            description=_BASE_ID_DESC)
    level_index: IntProperty(name="Level Index", default=100, min=1, max=10000,
                             description="Unique level-load-info :index. Must not collide with vanilla or other custom levels. Safe range: 100+")
    vis_nick:   StringProperty(name="Vis Nickname", default="",
                               description="3-letter nickname used for DGO/vis files. Auto-suggested from name; must be unique across levels")
    texture_source: EnumProperty(name="Texture Remap / Sky", items=TEXTURE_SOURCE_ITEMS, default="none",
                                 description="Vanilla level for the texture remap and the sky (both can be changed apart in "
                                             "Level Settings). Use 'None' for levels streamed alongside another custom level")

    def invoke(self, ctx, event):
        self.base_id = next_free_base(ctx.scene)
        self.level_index = _next_free_level_index(ctx.scene)
        self.vis_nick = _suggest_unique_vis_nick(ctx.scene, self.level_name)
        return ctx.window_manager.invoke_props_dialog(self)

    def draw(self, ctx):
        layout = self.layout
        layout.prop_search(self, "col_name", bpy.data, "collections", text="Collection")
        layout.prop(self, "level_name")
        layout.prop(self, "base_id")
        layout.prop(self, "level_index")
        layout.prop(self, "vis_nick")
        layout.prop(self, "texture_source")

    def execute(self, ctx):
        if not self.col_name:
            self.report({"ERROR"}, "No collection selected"); return {"CANCELLED"}
        col = bpy.data.collections.get(self.col_name)
        if col is None:
            self.report({"ERROR"}, f"Collection '{self.col_name}' not found"); return {"CANCELLED"}
        if col.get("og_is_level", False):
            self.report({"ERROR"}, f"'{self.col_name}' is already a level"); return {"CANCELLED"}
        if not self.properties.is_property_set("base_id"):
            self.base_id = next_free_base(ctx.scene)        # (run without its dialog: the next free range too)

        ok = _validate_level(self, ctx.scene, self.level_name, self.level_index, self.vis_nick)
        if ok is None:
            return {"CANCELLED"}
        name, nick_clean = ok

        # Ensure collection is a direct child of the scene collection
        if col.name not in [c.name for c in ctx.scene.collection.children]:
            # It might be nested — link to scene root
            ctx.scene.collection.children.link(col)
        # ...and out of its old parents (else it's in two places: its objects in two levels)
        for parent in bpy.data.collections:
            if parent.library is None and parent.children.get(col.name) is col:
                try:
                    parent.children.unlink(col)
                except Exception as e:
                    log(f"[collections] could not unlink '{col.name}' from '{parent.name}': {e}")

        _init_level_col(ctx, col, name, self.base_id, self.level_index, nick_clean, self.texture_source)

        self.report({"INFO"}, f"Assigned '{self.col_name}' as level '{name}' (index {self.level_index}, nick '{nick_clean}')")
        log(f"[collections] Assigned existing collection '{self.col_name}' as level '{name}' index={self.level_index} nick={nick_clean}")
        return {"FINISHED"}

class OG_OT_SetActiveLevel(Operator):
    """Set a level collection as the active level."""
    bl_idname   = "og.set_active_level"
    bl_label    = "Set Active Level"
    bl_options  = {"REGISTER", "UNDO"}

    col_name: StringProperty(name="Collection Name")

    def execute(self, ctx):
        col = None
        for c in _all_level_collections(ctx.scene):
            if c.name == self.col_name:
                col = c
                break
        if col is None:
            self.report({"ERROR"}, f"Level collection '{self.col_name}' not found")
            return {"CANCELLED"}
        ctx.scene.og_props.active_level = col.name
        _set_blender_active_collection(ctx, col)
        lname = level_name(col)
        self.report({"INFO"}, f"Active level: {lname}")
        return {"FINISHED"}

class OG_OT_NudgeLevelProp(Operator):
    """Nudge a numeric property on the active level collection."""
    bl_idname   = "og.nudge_level_prop"
    bl_label    = "Nudge Level Property"
    bl_options  = {"REGISTER", "UNDO"}

    prop_name: StringProperty()
    delta:     FloatProperty()
    val_min:   FloatProperty(default=-999999.0)
    val_max:   FloatProperty(default=999999.0)

    def execute(self, ctx):
        col = _active_level_col(ctx.scene)
        if col is None:
            self.report({"ERROR"}, "No active level"); return {"CANCELLED"}
        cur = float(col.get(self.prop_name, 0.0))
        col[self.prop_name] = max(self.val_min, min(self.val_max, cur + self.delta))
        return {"FINISHED"}

class OG_OT_DeleteLevel(Operator):
    """Remove a collection from the level list (does not delete the collection)."""
    bl_idname   = "og.delete_level"
    bl_label    = "Remove Level"
    bl_options  = {"REGISTER", "UNDO"}

    col_name: StringProperty(name="Collection Name")

    def invoke(self, ctx, event):
        # (it wipes the level's settings: tasks, mood, commands ...)
        return ctx.window_manager.invoke_confirm(self, event, title="Remove Level",
                                                 message=f"Remove '{self.col_name}' from the levels and clear its "
                                                         "level settings? (Its objects stay)")

    def execute(self, ctx):
        target = None
        for c in _all_level_collections(ctx.scene):
            if c.name == self.col_name:
                target = c
                break
        if target is None:
            self.report({"ERROR"}, f"Level '{self.col_name}' not found")
            return {"CANCELLED"}

        lname = level_name(target)

        # Just remove the level marker — collection stays intact
        if "og_is_level" in target:
            del target["og_is_level"]
        for key in list(target.keys()):
            if key.startswith("og_"):
                del target[key]

        self.report({"INFO"}, f"Removed '{lname}' from levels (collection preserved)")
        return {"FINISHED"}

class OG_OT_AddCollectionToLevel(Operator):
    """Search for and add a collection from inside the level to the managed list."""
    bl_idname   = "og.add_collection_to_level"
    bl_label    = "Add Collection"
    bl_options  = {"REGISTER", "UNDO"}

    col_name: StringProperty(name="Collection",
                             description="Name of the collection to add")

    def invoke(self, ctx, event):
        self.col_name = ""
        return ctx.window_manager.invoke_props_dialog(self)

    def draw(self, ctx):
        level_col = _active_level_col(ctx.scene)
        if level_col is not None:
            self.layout.prop_search(self, "col_name", level_col, "children",
                                    text="Collection")
        else:
            self.layout.label(text="No active level", icon="ERROR")

    def execute(self, ctx):
        level_col = _active_level_col(ctx.scene)
        if level_col is None:
            self.report({"ERROR"}, "No active level"); return {"CANCELLED"}
        if not self.col_name:
            self.report({"ERROR"}, "No collection selected"); return {"CANCELLED"}
        # Verify the collection is actually a child of the level
        found = False
        for c in level_col.children:
            if c.name == self.col_name:
                found = True
                break
        if not found:
            self.report({"ERROR"}, f"'{self.col_name}' is not inside this level"); return {"CANCELLED"}
        # Select it in the panel
        ctx.scene.og_props.selected_collection = self.col_name
        self.report({"INFO"}, f"Selected '{self.col_name}'")
        return {"FINISHED"}

class OG_OT_RemoveCollectionFromLevel(Operator):
    """Remove a collection from the active level (moves it back to scene root)."""
    bl_idname   = "og.remove_collection_from_level"
    bl_label    = "Remove Collection"
    bl_options  = {"REGISTER", "UNDO"}

    col_name: StringProperty(name="Collection Name")

    def execute(self, ctx):
        level_col = _active_level_col(ctx.scene)
        if level_col is None:
            self.report({"ERROR"}, "No active level"); return {"CANCELLED"}
        col = None
        for c in level_col.children:
            if c.name == self.col_name:
                col = c
                break
        if col is None:
            self.report({"ERROR"}, f"Collection '{self.col_name}' not in this level"); return {"CANCELLED"}
        level_col.children.unlink(col)
        # Re-link to scene root so it doesn't vanish
        ctx.scene.collection.children.link(col)
        self.report({"INFO"}, f"Removed '{self.col_name}' from level")
        return {"FINISHED"}

class OG_OT_RemoveCollectionFromLevelActive(Operator):
    """Remove the selected collection from the active level."""
    bl_idname   = "og.remove_collection_from_level_active"
    bl_label    = "Remove Selected Collection"
    bl_options  = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        props = ctx.scene.og_props
        level_col = _active_level_col(ctx.scene)
        if level_col is None:
            self.report({"ERROR"}, "No active level"); return {"CANCELLED"}
        if not props.col_list or props.col_list_index >= len(props.col_list):
            self.report({"ERROR"}, "No collection selected"); return {"CANCELLED"}
        col_name = props.col_list[props.col_list_index].name
        col = None
        for c in level_col.children:
            if c.name == col_name:
                col = c
                break
        if col is None:
            self.report({"ERROR"}, f"'{col_name}' not found"); return {"CANCELLED"}
        level_col.children.unlink(col)
        ctx.scene.collection.children.link(col)
        # Remove from UIList
        props.col_list.remove(props.col_list_index)
        if props.col_list_index >= len(props.col_list):
            props.col_list_index = max(0, len(props.col_list) - 1)
        self.report({"INFO"}, f"Removed '{col_name}' from level")
        return {"FINISHED"}

class OG_OT_ToggleCollectionNoExport(Operator):
    """Toggle the no-export flag on a collection."""
    bl_idname   = "og.toggle_collection_no_export"
    bl_label    = "Toggle Exclude from Export"
    bl_options  = {"REGISTER", "UNDO"}

    col_name: StringProperty(name="Collection Name")

    def execute(self, ctx):
        col = bpy.data.collections.get(self.col_name)
        if col is None:
            self.report({"ERROR"}, f"Collection '{self.col_name}' not found"); return {"CANCELLED"}
        cur = bool(col.get("skip_export", False))
        col["skip_export"] = not cur
        state = "excluded" if not cur else "included"
        self.report({"INFO"}, f"'{self.col_name}' now {state} from export")
        return {"FINISHED"}

class OG_OT_SelectLevelCollection(Operator):
    """Select a sub-collection in the Collection Properties panel."""
    bl_idname   = "og.select_level_collection"
    bl_label    = "Select Collection"

    col_name: StringProperty(name="Collection Name")

    def execute(self, ctx):
        props = ctx.scene.og_props
        # Toggle: clicking the already-selected collection deselects it
        if props.selected_collection == self.col_name:
            props.selected_collection = ""
        else:
            props.selected_collection = self.col_name
        return {"FINISHED"}

class OG_OT_EditLevel(Operator):
    """Edit the active level's name, base actor ID, level index, nickname, and death plane."""
    bl_idname   = "og.edit_level"
    bl_label    = "Edit Level Settings"
    bl_options  = {"REGISTER", "UNDO"}

    level_name:   StringProperty(name="Level Name", default="")
    base_id:      IntProperty(name="Base Actor ID", default=10000, min=BASE_ID_MIN, max=BASE_ID_MAX,
                              description=_BASE_ID_DESC)   # (invoke: the level's own; a level without one: 10000)
    level_index:  IntProperty(name="Level Index", default=100, min=1, max=10000,
                              description="Unique level-load-info :index. Must not collide with vanilla or other custom levels. Safe range: 100+")
    vis_nick:     StringProperty(name="Vis Nickname", default="",
                                 description="3-letter nickname used for DGO/vis files. Must be unique across levels")
    bottom_height: FloatProperty(name="Death Plane (m)", default=-20.0, unit="LENGTH",
                                 description="Height (Blender Z) below which the player gets an endless-fall death")
    texture_source: EnumProperty(name="Texture Remap", items=TEXTURE_SOURCE_ITEMS, default="village1",
                                 description="Vanilla level whose texture remap the level uses. Use 'None' for levels streamed alongside another custom level (two co-resident levels sharing one crash on load)")

    def invoke(self, ctx, event):
        col = _active_level_col(ctx.scene)
        if col is None:
            self.report({"ERROR"}, "No active level"); return {"CANCELLED"}
        self.level_name    = level_name(col)
        self.base_id       = int(col.get("og_base_id", 10000))
        self.level_index   = int(col.get("og_level_index", 100))
        self.vis_nick      = str(col.get("og_vis_nick_override", "") or "")
        self.bottom_height = float(col.get("og_bottom_height", -20.0))
        self.texture_source = str(col.get("og_texture_source", "village1") or "village1")
        return ctx.window_manager.invoke_props_dialog(self)

    def execute(self, ctx):
        col = _active_level_col(ctx.scene)
        if col is None:
            self.report({"ERROR"}, "No active level"); return {"CANCELLED"}
        ok = _validate_level(self, ctx.scene, self.level_name, self.level_index, self.vis_nick, exclude=col)
        if ok is None:
            return {"CANCELLED"}
        name, nick_clean = ok

        from ..collections import _resolve_vis_nick, renick_checkpoints
        old_nick = _resolve_vis_nick(col)
        col["og_level_name"]        = name
        col["og_base_id"]           = self.base_id
        col["og_level_index"]       = self.level_index
        col["og_vis_nick_override"] = nick_clean
        col["og_bottom_height"]     = float(self.bottom_height)
        col["og_texture_source"]    = self.texture_source
        col.name = name  # Keep collection name in sync
        renick_checkpoints(col, old_nick)
        # Update active_level reference since collection name changed
        ctx.scene.og_props.active_level = col.name
        self.report({"INFO"}, f"Level updated: '{name}' (ID {self.base_id}, index {self.level_index}, nick '{nick_clean}')")
        _warn_ranges(self, ctx.scene, col)
        return {"FINISHED"}


class OG_OT_LevelMoveAidRange(Operator):
    """Give the level's actors ids above the game's own (326-24579): its Base Actor ID becomes the next free range
    of the project (this .blend's other levels, the project file's). The actors' ids change: save files made with the
    old ids won't match them"""
    bl_idname   = "og.level_move_aid_range"
    bl_label    = "Move to a Free Range"
    bl_options  = {"REGISTER", "UNDO"}

    col_name: StringProperty(name="Level", description="The level collection (empty: the active level)")

    def _col(self, ctx):
        if self.col_name:
            return next((c for c in _all_level_collections(ctx.scene) if c.name == self.col_name), None)
        return _active_level_col(ctx.scene)

    def invoke(self, ctx, event):
        from ..actor_ids import base_id, actor_count, id_range
        col = self._col(ctx)
        if col is None:
            self.report({"ERROR"}, "No level"); return {"CANCELLED"}
        n = actor_count(col)
        lo, hi = id_range(base_id(col), n)
        nlo, nhi = id_range(next_free_base(ctx.scene, exclude=col), n)
        return ctx.window_manager.invoke_confirm(
            self, event, title="Move Actor Ids", confirm_text="Move",
            message=f"'{level_name(col)}': actor ids {lo}..{hi} become {nlo}..{nhi}. The actors' ids change: save "
                    f"files made with the old ids won't match these actors (their saved tasks, opened crates, "
                    f"collectables start fresh). Export the level again after")

    def execute(self, ctx):
        from ..actor_ids import base_id
        col = self._col(ctx)
        if col is None:
            self.report({"ERROR"}, "No level"); return {"CANCELLED"}
        old = base_id(col)
        col["og_base_id"] = new = next_free_base(ctx.scene, exclude=col)
        self.report({"INFO"}, f"'{level_name(col)}': Base Actor ID {old} -> {new} (export the level again)")
        log(f"[collections] {level_name(col)}: base_id {old} -> {new} (Move to a free range)")
        return {"FINISHED"}

class OG_OT_SetMusicZoneBank(bpy.types.Operator):
    """Pick a music bank for the selected music zone"""
    bl_idname   = "og.set_music_zone_bank"
    bl_options = {"REGISTER", "UNDO"}
    bl_label    = "Set Music Bank"
    bl_property = "bank"

    bank: bpy.props.EnumProperty(
        name="Music Bank",
        description="Select music bank for this zone",
        items=_MUSIC_BANK_ITEMS,
    )

    def execute(self, ctx):
        sel = ctx.active_object
        if sel and sel.name.startswith("AMBIENT_mus"):
            sel["og_music_bank"]  = self.bank
            sel["og_music_flava"] = "default"   # reset flava when bank changes
        return {"FINISHED"}

    def invoke(self, ctx, event):
        sel = ctx.active_object
        cur = sel.get("og_music_bank", "village1") if sel else "village1"
        if cur in [b[0] for b in _MUSIC_BANK_ITEMS]:
            self.bank = cur
        ctx.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

class OG_OT_SetMusicZoneFlava(bpy.types.Operator):
    """Pick a flava variant for the selected music zone"""
    bl_idname   = "og.set_music_zone_flava"
    bl_options = {"REGISTER", "UNDO"}
    bl_label    = "Set Music Flava"
    bl_property = "flava"

    flava: bpy.props.EnumProperty(
        name="Flava",
        description="Select music variant for this zone",
        items=_flava_items_for_active,
    )

    def execute(self, ctx):
        sel = ctx.active_object
        if sel and sel.name.startswith("AMBIENT_mus"):
            sel["og_music_flava"] = self.flava
        return {"FINISHED"}

    def invoke(self, ctx, event):
        ctx.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

class OG_OT_RemoveLevel(Operator):
    """Remove a custom level and all its files from the project."""
    bl_idname   = "og.remove_level"
    bl_label    = "Remove Level"
    bl_options  = {"REGISTER", "UNDO"}
    level_name: bpy.props.StringProperty()

    def invoke(self, ctx, event):
        return ctx.window_manager.invoke_confirm(self, event)

    def execute(self, ctx):
        if not self.level_name:
            self.report({"ERROR"}, "No level name given")
            return {"CANCELLED"}
        msgs = remove_level(self.level_name)
        for m in msgs:
            log(m)
        self.report({"INFO"}, f"Removed level '{self.level_name}'")
        return {"FINISHED"}

class OG_OT_RefreshLevels(Operator):
    """Refresh the custom levels list."""
    bl_idname = "og.refresh_levels"
    bl_label  = "Refresh"
    def execute(self, ctx):
        return {"FINISHED"}

class OG_OT_CreateGoalCodeBlock(bpy.types.Operator):
    """Create a new Blender text block pre-filled with GOAL boilerplate and assign it to this actor"""
    bl_idname = "og.create_goal_code_block"
    bl_label  = "Create GOAL Code Block"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, ctx):
        sel = ctx.active_object
        if not sel or sel.type != "EMPTY":
            return False
        parts = sel.name.split("_", 2)
        return (len(parts) >= 3 and parts[0] == "ACTOR"
                and not is_waypoint(sel.name))

    def execute(self, ctx):
        sel   = ctx.active_object
        parts = sel.name.split("_", 2)
        etype = parts[1]
        uid   = parts[2] if len(parts) >= 3 else "0"

        # Generate a unique text block name
        block_name = f"{etype}-goal-code"
        counter    = 0
        base_name  = block_name
        while block_name in bpy.data.texts:
            counter   += 1
            block_name = f"{base_name}-{counter}"

        # Create and fill the text block
        txt = bpy.data.texts.new(block_name)
        txt.write(_GOAL_BOILERPLATE.format(name=etype, etype=etype, uid=uid))
        txt.cursor_set(0)

        # Assign to this object
        sel.og_goal_code_ref.text_block = txt
        sel.og_goal_code_ref.enabled    = True

        self.report({"INFO"}, f"Created GOAL code block '{block_name}' — open it in the Text Editor to edit")
        return {"FINISHED"}

class OG_OT_ClearGoalCodeBlock(bpy.types.Operator):
    """Disconnect the GOAL code block from this actor (does not delete the text block)"""
    bl_idname  = "og.clear_goal_code_block"
    bl_label   = "Disconnect GOAL Code"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, ctx):
        sel = ctx.active_object
        return (sel is not None
                and sel.type == "EMPTY"
                and hasattr(sel, "og_goal_code_ref")
                and sel.og_goal_code_ref.text_block is not None)

    def execute(self, ctx):
        ctx.active_object.og_goal_code_ref.text_block = None
        return {"FINISHED"}

class OG_OT_OpenGoalCodeInEditor(bpy.types.Operator):
    """Switch an open Text Editor area to show this actor's GOAL code block, or report instructions if none is open"""
    bl_idname  = "og.open_goal_code_in_editor"
    bl_label   = "Open in Text Editor"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, ctx):
        sel = ctx.active_object
        return (sel is not None
                and hasattr(sel, "og_goal_code_ref")
                and sel.og_goal_code_ref.text_block is not None)

    def execute(self, ctx):
        txt = ctx.active_object.og_goal_code_ref.text_block
        for window in ctx.window_manager.windows:
            for area in window.screen.areas:
                if area.type == "TEXT_EDITOR":
                    area.spaces.active.text = txt
                    self.report({"INFO"}, f"Showing '{txt.name}' in Text Editor")
                    return {"FINISHED"}
        self.report({"INFO"},
                    f"Open a Text Editor area (Shift+F11) then re-click. "
                    f"Block name: '{txt.name}'")
        return {"FINISHED"}

class OG_OT_ScanPaths(bpy.types.Operator):
    bl_idname   = "og.scan_paths"
    bl_label    = "Find Files"
    bl_description = "Recursively scan the root folder for OpenGOAL executables and game source folders"

    def execute(self, ctx):
        import re
        from pathlib import Path
        from ..paths_core import prefs as _prefs_of
        p = _prefs_of()
        if not p:
            self.report({"ERROR"}, "Addon preferences not found"); return {"CANCELLED"}
        raw = p.og_root_path.strip().rstrip("\\/")
        if not raw:
            self.report({"WARNING"}, "Set the OpenGOAL Root folder first"); return {"CANCELLED"}
        root = Path(raw)
        if not root.exists():
            self.report({"WARNING"}, f"Folder not found: {root}"); return {"CANCELLED"}

        from .. import paths_core as _pc
        exe_folders, data_folders = _pc.cached_scan(root, refresh=True)

        if not exe_folders and not data_folders:
            self.report({"WARNING"},
                "Nothing found — no exe folders (gk+goalc) or data folders (goal_src) "
                "under the root. Use Manual path overrides below.")
            return {"CANCELLED"}

        _pc.auto_select(p, root, exe_folders, data_folders)

        parts = []
        if exe_folders:
            parts.append(f"{len(exe_folders)} exe folder(s) — selected: {p.og_active_version}")
        if data_folders:
            parts.append(f"{len(data_folders)} data folder(s) — selected: {p.og_active_data}")
        self.report({"INFO"}, "Found " + " | ".join(parts))
        return {"FINISHED"}


# ─── Classes to register ───────────────────────────────────────────────────
class OG_OT_IncludeCreate(Operator):
    """Create an include text for the active level from the template and
    select it (Level > Settings > Always Include)"""
    bl_idname  = "og.include_create"
    bl_label   = "New Include Text"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        from ..export import includes as _inc
        col = _active_level_col(ctx.scene)
        if col is None:
            return {"CANCELLED"}
        name = level_name(col)
        txt = bpy.data.texts.new(f"{name}-include.jsonc")
        txt.from_string(_inc.TEMPLATE)
        txt.use_fake_user = True
        col["og_include_text"] = txt.name
        col["og_include_enabled"] = True
        self.report({"INFO"}, f"Created '{txt.name}' — edit it in the Text Editor")
        return {"FINISHED"}


def _include_text_for(ctx, text_name=""):
    if text_name:
        return bpy.data.texts.get(text_name)
    col = _active_level_col(ctx.scene)
    return bpy.data.texts.get(str(col.get("og_include_text", "") or "")) if col else None


class OG_OT_IncludeTemplate(Operator):
    """Fill the include text with the commented template that shows every
    key with an example. Asks first if the text already has content (it
    is replaced)"""
    bl_idname  = "og.include_template"
    bl_label   = "Insert Include Template"
    bl_options = {"REGISTER", "UNDO"}

    text_name: bpy.props.StringProperty(default="", options={"SKIP_SAVE"})

    def invoke(self, ctx, event):
        txt = _include_text_for(ctx, self.text_name)
        if txt is not None and txt.as_string().strip():
            return ctx.window_manager.invoke_confirm(
                self, event, title="Replace with template?",
                message=f"'{txt.name}' already has content. Replace it with the template?",
                confirm_text="Replace")
        return self.execute(ctx)

    def execute(self, ctx):
        from ..export import includes as _inc
        txt = _include_text_for(ctx, self.text_name)
        if txt is None:
            self.report({"WARNING"}, "No include text selected")
            return {"CANCELLED"}
        txt.from_string(_inc.TEMPLATE)
        txt.use_fake_user = True
        return {"FINISHED"}


class OG_OT_IncludeEdit(Operator):
    """Show the level's include text in a Text Editor (opens one in a new
    window if none is visible)"""
    bl_idname  = "og.include_edit"
    bl_label   = "Edit Include Text"

    def execute(self, ctx):
        col = _active_level_col(ctx.scene)
        txt = bpy.data.texts.get(str(col.get("og_include_text", "") or "")) if col else None
        if txt is None:
            self.report({"WARNING"}, "No include text selected")
            return {"CANCELLED"}
        for win in ctx.window_manager.windows:
            for area in win.screen.areas:
                if area.type == "TEXT_EDITOR":
                    area.spaces.active.text = txt
                    area.tag_redraw()
                    return {"FINISHED"}
        bpy.ops.wm.window_new()
        new_win = ctx.window_manager.windows[-1]
        area = new_win.screen.areas[0]
        area.type = "TEXT_EDITOR"
        name = txt.name

        # A brand-new window finishes setting up its areas after this
        # operator returns, which drops a text assigned now (blank editor).
        # Assign it again on the next tick, to every empty Text Editor.
        def _assign():
            t = bpy.data.texts.get(name)
            if t is None:
                return None
            for w in bpy.context.window_manager.windows:
                for a in w.screen.areas:
                    if a.type != "TEXT_EDITOR":
                        continue
                    for sp in a.spaces:
                        if sp.type == "TEXT_EDITOR" and sp.text is None:
                            sp.text = t
                    a.tag_redraw()
            return None
        _assign()
        bpy.app.timers.register(_assign, first_interval=0.05)
        bpy.app.timers.register(_assign, first_interval=0.3)
        return {"FINISHED"}


CLASSES = (
    OG_OT_IncludeCreate,
    OG_OT_IncludeEdit,
    OG_OT_IncludeTemplate,
    OG_OT_CreateLevel,
    OG_OT_AssignCollectionAsLevel,
    OG_OT_SetActiveLevel,
    OG_OT_NudgeLevelProp,
    OG_OT_DeleteLevel,
    OG_OT_AddCollectionToLevel,
    OG_OT_RemoveCollectionFromLevel,
    OG_OT_RemoveCollectionFromLevelActive,
    OG_OT_ToggleCollectionNoExport,
    OG_OT_SelectLevelCollection,
    OG_OT_EditLevel,
    OG_OT_LevelMoveAidRange,
    OG_OT_SetMusicZoneBank,
    OG_OT_SetMusicZoneFlava,
    OG_OT_RemoveLevel,
    OG_OT_RefreshLevels,
    OG_OT_CreateGoalCodeBlock,
    OG_OT_ClearGoalCodeBlock,
    OG_OT_OpenGoalCodeInEditor,
    OG_OT_ScanPaths,
)
