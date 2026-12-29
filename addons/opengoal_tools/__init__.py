bl_info = {
    "name": "OpenGOAL Level Tools",
    "author": "John Cheathem",
    "version": (2026, 12, 24),
    "blender": (4, 4, 0),
    "location": "View3D > N-Panel > OpenGOAL",
    "description": "Jak 1 level export, actor placement, build and launch tools",
    "category": "Development",
}

import bpy, os, re, json, socket, subprocess, threading, time, math, mathutils
from pathlib import Path
from bpy.props import (StringProperty, BoolProperty, IntProperty,
                       EnumProperty, PointerProperty, FloatProperty,
                       CollectionProperty)
from bpy.types import Panel, Operator, PropertyGroup, AddonPreferences

from .data import (
    AGGRO_EVENT_ENUM_ITEMS,
    ALL_SFX_ITEMS,
    CRATE_ITEMS,
    CRATE_PICKUP_ITEMS,
    ENEMY_ENUM_ITEMS,
    ENTITY_DEFS,
    ENTITY_ENUM_ITEMS,
    ENTITY_WIKI,
    ETYPE_AG,
    ETYPE_CODE,
    ETYPE_EXTRAS_AG,
    LEVEL_BANKS,
    
    LUMP_TYPE_ITEMS,
    NPC_ENUM_ITEMS,
    PICKUP_ENUM_ITEMS,
    PLATFORM_ENUM_ITEMS,

    SBK_SOUNDS,
    _LUMP_HARDCODED_KEYS,
    _actor_get_link,
    _actor_has_links,
    _actor_link_slots,
    _actor_links,
    _actor_remove_link,
    _actor_set_link,
    _aggro_event_id,
    _build_actor_link_lumps,
    _lump_ref_for_etype,
    _parse_lump_row,
    needed_tpages,
    pat_events,
    pat_modes,
    pat_surfaces,
)
from .collections import (
    _COL_PATH_SPAWNABLE_ENEMIES, _COL_PATH_SPAWNABLE_PLATFORMS,
    _COL_PATH_SPAWNABLE_PROPS, _COL_PATH_SPAWNABLE_NPCS,
    _COL_PATH_SPAWNABLE_PICKUPS, _COL_PATH_TRIGGERS, _COL_PATH_CAMERAS,
    _COL_PATH_SPAWNS, _COL_PATH_SOUND_EMITTERS, _COL_PATH_GEO_SOLID,
    _COL_PATH_GEO_COLLISION, _COL_PATH_GEO_VISUAL, _COL_PATH_GEO_REFERENCE,
    _COL_PATH_WAYPOINTS, _COL_PATH_NAVMESHES, _COL_PATH_EXPORT_AS,
    _ENTITY_CAT_TO_COL_PATH, _LEVEL_COL_DEFAULTS,
    _all_level_collections, _active_level_col, _col_is_no_export,
    _recursive_col_objects, _level_objects, _ensure_sub_collection,
    _link_object_to_sub_collection, _col_path_for_entity, _classify_object,
    _get_level_prop, _set_level_prop, _active_level_items,
    _set_blender_active_collection, _get_death_plane, _set_death_plane,
    _on_active_level_changed,
)
from .export import (
    # Navmesh geometry
    nav_compute, _navmesh_to_goal,
    # Core collect / write pipeline
    _canonical_actor_objects, _collect_navmesh_actors,
    _camera_aabb_to_planes, collect_aggro_triggers, collect_cameras,
    collect_spawns, collect_actors, collect_ambients, collect_nav_mesh_geometry,
    needed_ags, needed_code, write_jsonc, write_gd, _make_continues,
    patch_level_info, patch_game_gp, discover_custom_levels,
    remove_level, export_glb,
    # Actor-type predicates
    _actor_uses_waypoints, _actor_uses_navmesh, _actor_is_platform,
    _actor_is_launcher, _actor_is_spawner, _actor_is_enemy,
    _actor_supports_aggro_trigger,
    # Volume link helpers
    _vol_links, _vol_link_targets, _vol_has_link_to, _rename_vol_for_links,
    _vols_linking_to, _vol_get_link_to, _vol_remove_link_to, _classify_target,
    _clean_orphaned_vol_links,
    # Name / path helpers used by operators and panels
    _nick, _iso, _lname, _ldir, _goal_src, _level_info, _game_gp,
    _levels_dir, _entity_gc,
)
from .build import (
    _EXE, GOALC_PORT, GOALC_TIMEOUT,
    _BUILD_STATE, _PLAY_STATE,
    _exe_root, _gk, _goalc,
    _user_dir, kill_gk, launch_gk,
    goalc_send, goalc_ok, launch_goalc,
    _bg_compile, _bg_play, _bg_build_and_play,
)
from .properties import (
    OGPreferences, OGProperties,
    OGLumpRow, OG_OT_AddLumpRow, OG_OT_RemoveLumpRow,
    OGCommandRow, OG_OT_CommandAdd, OG_OT_CommandRemove,
    OG_UL_LumpRows, OGActorLink, OGCustomLinkSlot, OGVolLink, OGAuditResult, OGGoalCodeRef,
    OGSpawnListRow, OGSpawnFavorite,
    OGWaypointSource, OGKnot, OGExtraPath, OGBattleLurker,
    _cp_lev0_items, _cp_lev1_items, CP_DISP_ITEMS,
    _lb_level_items, LB_CMD_ITEMS, LB_DISP_ITEMS,
)
from .spawn_items import (
    populate_spawn_list, register_handlers as _spawn_register_handlers,
    unregister_handlers as _spawn_unregister_handlers,
)
from .operators import ALL_CLASSES as _OPS_CLASSES
from .operators.misc import _draw_mat
from .panels import ALL_CLASSES as _PANELS_CLASSES
from .versions import CLASSES as _VERSION_CLASSES
from . import plat_grid as _plat_grid
from . import connect_neighbours as _connect_neighbours
from . import link_order as _link_order
from . import distribute as _distribute
from . import bake as _bake
# Blender's glTF exporter calls this on every mesh (level GLBs: 8-bit colours, glb_colors.py)
from .glb_colors import glTF2ExportUserExtension
from . import level_settings as _level_settings
from . import required as _required_mod
from . import settings_import as _settings_import
from . import guide_links as _guide_links
from . import pov as _pov_mod
from . import moods as _moods
from . import oceans as _oceans
from . import visual_overlay as _visual_overlay
from . import custom_actors as _custom_actors
from . import cell as _cell_mod
from . import particles as _particles
from . import particles_ui as _particles_ui
from . import particles_preview as _particles_preview
from . import project_file as _project_file
from . import tasks as _tasks
from . import game_text as _game_text
from . import hints as _hints
from . import object_tools as _object_tools
from . import sort_clean as _sort_clean
from . import export_filter as _export_filter
from . import level_rename as _level_rename
from . import nav_ui as _nav_ui
from . import link_utils as _link_utils
from . import goal_import as _goal_import
from . import level_pick as _level_pick
from . import copy_selected as _copy_selected

from .utils import _preview_collections, _load_previews, _unload_previews
from . import model_preview as _mp
from . import boundary_viz as _bviz
from .textures import (
    TEXTURING_CLASSES,
    register_texturing, unregister_texturing,
)

# bpy.utils.previews is the correct Blender API for custom images in panels.
# icon_id is just an integer texture lookup — zero overhead in draw().


# ---------------------------------------------------------------------------
# REGISTER / UNREGISTER
# ---------------------------------------------------------------------------

classes = (
    *_OPS_CLASSES,
    OGCommandRow,
    OG_OT_CommandAdd,
    OG_OT_CommandRemove,
    OGLumpRow,
    OG_OT_AddLumpRow,
    OG_OT_RemoveLumpRow,
    OGActorLink,
    OGCustomLinkSlot,
    OGVolLink,
    OGGoalCodeRef,
    OGAuditResult,
    OGSpawnListRow,
    OGSpawnFavorite,
    OGWaypointSource,
    OGKnot,
    OGExtraPath,
    OGBattleLurker,
    OGPreferences, OGProperties,
    OG_UL_LumpRows,
    *_PANELS_CLASSES,
    *TEXTURING_CLASSES,              # its panel sits in the Import panel
    *_goal_import.CLASSES,
    *_VERSION_CLASSES,
    *_plat_grid.CLASSES,
    *_connect_neighbours.CLASSES,
    *_link_order.CLASSES,
    *_bake.CLASSES,
    *_level_settings.CLASSES,
    *_required_mod.CLASSES,
    *_settings_import.CLASSES,
    *_guide_links.CLASSES,
    *_pov_mod.CLASSES,
    *_moods.CLASSES,
    *_oceans.CLASSES,
    *_visual_overlay.CLASSES,        # Game View panel (order 6: under Moods / Oceans)
    # sidebar tabs: OpenGOAL, OpenGOAL Actors, OpenGOAL Particles. Blender sorts the region's panels by bl_order, then
    # registration order, and shows the tabs in their first panel's order: the main tab's panels come first (order 0),
    # the Actors tab's before the Particles tab's (registered first, and the Particles panels' orders start above
    # the Actors': particles_ui.TAB_ORDER)
    *_custom_actors.CLASSES,
    *_cell_mod.CLASSES,              # (its panel: the Actors tab's template panel, Cell animation)
    *_particles.CLASSES,
    *_particles_ui.CLASSES,          # the OpenGOAL Particles tab
    *_particles_preview.CLASSES,     # its Preview panel (Play / Pause / Stop)
    *_project_file.CLASSES,
    *_tasks.CLASSES,
    *_game_text.CLASSES,
    *_hints.CLASSES,
    *_object_tools.CLASSES,
    *_sort_clean.CLASSES,
    *_export_filter.CLASSES,
    *_level_rename.CLASSES,
    *_nav_ui.CLASSES,
    *_link_utils.CLASSES,
    *_copy_selected.CLASSES,
)

def _lb_name_search(prefix):
    """Load boundary Name field (any text still works): checkpt -> the checkpoints (this .blend's, the
    project's, the game's), vis -> the vis nicknames (level in parentheses)."""
    nicks = _level_pick.nick_search(prefix + "_name")

    def search(self, ctx, edit_text):
        cmd = getattr(self, prefix + "_cmd", "")
        if cmd == "vis":
            return nicks(self, ctx, edit_text)
        if cmd != "checkpt":
            return []
        from .project_settings import _checkpoint_names
        return _checkpoint_names(self, ctx, edit_text)
    return search


def _level_field(prop, name, kind, description):
    """A level text field (level_pick.py): suggestions, any text; reads the old enum until set."""
    return bpy.props.StringProperty(
        name=name, get=_level_pick.getter(prop), set=_level_pick.setter(prop),
        search=_level_pick.level_search(prop, kind), search_options={"SUGGESTION"},
        description=description)


def register():
    _load_previews()
    _mp.register_handler()
    from . import object_sync as _osync
    _osync.register()
    from . import actor_rename as _arename
    _arename.register()              # (links follow renames)
    from . import level_switch as _lswitch
    _lswitch.register()           # (Developer Tools: switch level on selection)
    from . import overlay as _overlay
    _overlay.register()              # race-ring circles / platform ghosts, drawn
    _bviz.register_handler()
    from .operators.misc import register_water_handler
    register_water_handler()
    from .operators.spawn import draw_add_menu
    bpy.types.VIEW3D_MT_add.append(draw_add_menu)
    register_texturing()
    _plat_grid.register_props()
    _distribute.register_props()
    from .required import track_operators
    track_operators(classes)          # every operator refreshes the level checks when it finishes
    _guide_links.attach(classes)      # ? buttons in the panel headers -> the user guide
    for cls in classes:
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass
        bpy.utils.register_class(cls)
    bpy.types.Scene.og_props = PointerProperty(type=OGProperties)
    _link_order.register_props()
    _bake.register_props()   # needs OGBakeSettings registered
    _level_settings.register_props()
    _tasks.register_props()
    _hints.register_props()
    _object_tools.register_props()
    _sort_clean.register_props()
    _nav_ui.register_props()
    _link_utils.register_props()
    _goal_import.register_props()
    _export_filter.register_props()
    from . import required as _required
    _required.register_props()
    _moods.register_props()
    _oceans.register_props()
    _visual_overlay.register_props()
    _custom_actors.register_props()
    _particles.register_props()
    _particles_ui.register_props()
    _particles_preview.register_props()
    _required.register_handlers()
    _copy_selected.register_menu()   # right-click > Copy to Selected (OpenGOAL)

    # Audit results — registered after OGAuditResult is in classes tuple.
    bpy.types.Scene.og_audit_results       = bpy.props.CollectionProperty(type=OGAuditResult)
    bpy.types.Scene.og_audit_results_index = bpy.props.IntProperty(name="Active Audit Result", default=0)

    bpy.types.Material.set_invisible    = bpy.props.BoolProperty(name="Invisible")
    bpy.types.Material.set_collision    = bpy.props.BoolProperty(name="Apply Collision Properties")
    bpy.types.Material.ignore           = bpy.props.BoolProperty(name="ignore")
    bpy.types.Material.noedge           = bpy.props.BoolProperty(name="No-Edge")
    bpy.types.Material.noentity         = bpy.props.BoolProperty(name="No-Entity")
    bpy.types.Material.nolineofsight    = bpy.props.BoolProperty(name="No-LOS")
    bpy.types.Material.nocamera         = bpy.props.BoolProperty(name="No-Camera")
    bpy.types.Material.collide_material = bpy.props.EnumProperty(items=pat_surfaces, name="Material")
    bpy.types.Material.collide_event    = bpy.props.EnumProperty(items=pat_events,   name="Event")
    bpy.types.Material.collide_mode     = bpy.props.EnumProperty(items=pat_modes,    name="Mode")
    bpy.types.MATERIAL_PT_custom_props.prepend(_draw_mat)
    from .panels.level import draw_text_editor_header as _draw_txt_hdr
    bpy.types.TEXT_HT_header.append(_draw_txt_hdr)

    bpy.types.Object.set_invisible         = bpy.props.BoolProperty(name="Invisible")
    bpy.types.Object.set_collision         = bpy.props.BoolProperty(name="Apply Collision Properties")
    bpy.types.Object.enable_custom_weights = bpy.props.BoolProperty(name="Use Custom Bone Weights")
    bpy.types.Object.copy_eye_draws        = bpy.props.BoolProperty(name="Copy Eye Draws")
    bpy.types.Object.copy_mod_draws        = bpy.props.BoolProperty(name="Copy Mod Draws")
    bpy.types.Object.ignore                = bpy.props.BoolProperty(name="ignore")
    bpy.types.Object.noedge                = bpy.props.BoolProperty(name="No-Edge")
    bpy.types.Object.noentity              = bpy.props.BoolProperty(name="No-Entity")
    bpy.types.Object.nolineofsight         = bpy.props.BoolProperty(name="No-LOS")
    bpy.types.Object.nocamera              = bpy.props.BoolProperty(name="No-Camera")
    bpy.types.Object.collide_material      = bpy.props.EnumProperty(items=pat_surfaces, name="Material")
    bpy.types.Object.collide_event         = bpy.props.EnumProperty(items=pat_events,   name="Event")
    bpy.types.Object.collide_mode          = bpy.props.EnumProperty(items=pat_modes,    name="Mode")

    # Mesh Preview Settings: per-object preview offset (metres) and an optional
    # override mesh (blank = auto from actor/variant). The offset getter shows
    # the DB/variant default until the user edits it (which stores an override).
    def _prev_off_get(self):
        ov = self.get("_og_preview_offset_ovr")
        if ov is not None:
            return tuple(float(x) for x in ov)
        if self.name.startswith("ACTOR_"):
            from . import db as _dbmod
            try:
                et = self.name.split("_", 2)[1]
                return tuple(float(x) for x in _dbmod.preview_offset(et, lambda k, d=None: self.get(k, d)))
            except Exception:
                pass
        return (0.0, 0.0, 0.0)

    def _prev_off_set(self, value):
        self["_og_preview_offset_ovr"] = [float(v) for v in value]
        # Live-move any existing preview meshes so the offset updates without a
        # full re-import (Refresh Model re-imports for model/override changes).
        for c in self.children:
            if c.get("og_preview_mesh") or c.get("og_waypoint_preview_mesh"):
                d = c.get("_og_preview_copy") or (0.0, 0.0, 0.0)   # extra copies keep their spot
                c.location = (float(value[0]) + d[0], float(value[1]) + d[1], float(value[2]) + d[2])

    from .model_preview import refresh_special as _refresh_special
    bpy.types.Object.og_special_preview = bpy.props.BoolProperty(
        name="Show preview", default=True, update=_refresh_special,
        description="Show this actor's special preview (platform grid, race rings, extra models). "
                    "Off: nothing of it is built or updated")
    bpy.types.Object.og_preview_offset     = bpy.props.FloatVectorProperty(
        name="Preview Offset", subtype="TRANSLATION", size=3,
        get=_prev_off_get, set=_prev_off_set,
        description="Shift the preview mesh from the actor centre (Blender metres)")
    bpy.types.Object.og_preview_override   = bpy.props.PointerProperty(
        name="Override Mesh", type=bpy.types.Object,
        description="Use this mesh as the preview instead of the actor/variant model; leave blank to automate")

    # Trigger volume link collection — registered after OGVolLink is in classes tuple.
    # Each VOL_ mesh holds a list of (target_name, behaviour) entries.
    bpy.types.Object.og_vol_links          = bpy.props.CollectionProperty(type=OGVolLink)

    # Actor entity links — registered after OGActorLink is in classes tuple.
    # Each ACTOR_ empty holds a list of (lump_key, slot_index, target_name) entries.
    bpy.types.Object.og_actor_links        = bpy.props.CollectionProperty(type=OGActorLink)
    # Link slots the user added on this actor (Entity Links > Other links > Add custom link)
    bpy.types.Object.og_custom_link_slots  = bpy.props.CollectionProperty(type=OGCustomLinkSlot)

    # Custom lump rows — registered after OGLumpRow is in classes tuple.
    # Each ACTOR_ empty holds a list of (key, ltype, value) assisted lump entries.
    bpy.types.Object.og_lump_rows          = bpy.props.CollectionProperty(type=OGLumpRow)
    bpy.types.Object.og_lump_rows_index    = bpy.props.IntProperty(name="Active Lump Row", default=0)
    bpy.types.Object.og_edited_code        = bpy.props.StringProperty(
        name="Code", default="",
        description="Edited code of this actor: blank = the database's, vanilla, or <source>:<file>")
    bpy.types.Object.og_export_as          = bpy.props.StringProperty(
        name="Export as", default="",
        description="Export this actor with another etype (e.g. your own child type of it); everything "
                    "else (lumps, art group, code, textures) stays the spawned actor's. Blank = its own etype")

    # Reorderable waypoint sources — registered after OGWaypointSource is in
    # the classes tuple. Each ACTOR_ empty holds an ordered list of links to
    # empties (single waypoint) or curves (each control point is a waypoint).
    bpy.types.Object.og_waypoint_sources       = bpy.props.CollectionProperty(type=OGWaypointSource)
    bpy.types.Object.og_waypoint_sources_index = bpy.props.IntProperty(
        name="Active Waypoint Source", default=0)
    # Movie Position panel: arrow empties, in order, exported as 'movie-pos'
    # (index 0, 1, ... — some actors pick an entry by index).
    bpy.types.Object.og_movie_pos = bpy.props.CollectionProperty(type=OGWaypointSource)
    # Battlecontroller lurker types (lurker-type / percent / pickup lumps)
    bpy.types.Object.og_bc_lurkers = bpy.props.CollectionProperty(type=OGBattleLurker)
    # Path mode — see export/path_modes.py. Item numbers are fixed so files
    # saved before the expanded list keep their value: 0 = Linear, 1 = the old
    # "Smooth", which was the clamped B-spline (now "Smooth Clamped").
    from .export.path_modes import MODE_ITEMS as _PM_ITEMS
    bpy.types.Object.og_path_mode = bpy.props.EnumProperty(
        name="Path Mode",
        description="How the path's points are turned into the 'path' (and 'path-k' curve) lumps",
        items=_PM_ITEMS,
        default="AUTO",
    )
    # Main path's lump name ("path" for nearly everything; some actors start
    # at "patha") and the extra path lumps (pathb, patha..pathh, pathspawn).
    bpy.types.Object.og_path_lump = bpy.props.StringProperty(
        name="Lump", default="path",
        description="Lump name the main path exports to (knots go to <name>-k). Normally 'path'")
    bpy.types.Object.og_path_keyframe = bpy.props.StringProperty(
        name="Keyframe", default="",
        description="Main path lump keyframe (e.g. 1). Blank = default; exported as vector4m@<keyframe>")
    bpy.types.Object.og_extra_paths = bpy.props.CollectionProperty(type=OGExtraPath)
    # Manual knot list for the main path (path-k); off = automatic.
    bpy.types.Object.og_path_knots_manual = bpy.props.BoolProperty(
        name="Manual Knots", default=False,
        description="Export the knot list below instead of the automatic one")
    bpy.types.Object.og_path_knots = bpy.props.CollectionProperty(type=OGKnot)
    bpy.types.Object.og_path_knots_index = bpy.props.IntProperty(default=0)
    bpy.types.Object.og_path_knots_open = bpy.props.BoolProperty(default=False)

    # GOAL code injection — registered after OGGoalCodeRef is in classes tuple.
    # Each ACTOR_ empty can reference a Blender text block to inject into obs.gc.
    bpy.types.Object.og_goal_code_ref      = bpy.props.PointerProperty(type=OGGoalCodeRef)

    # Vertex-export: mesh objects tagged with an entity type export each vertex as an actor.
    bpy.types.Object.og_vertex_export_etype  = bpy.props.StringProperty(name="Export As Entity", default="")
    bpy.types.Object.og_vertex_export_search = bpy.props.StringProperty(name="", default="")

    # Checkpoint (continue-point) settings. CHECKPOINT_ empties export as
    # continue points; these drive which levels are resident (and displayed)
    # when respawning at this point.
    from .operators.spawn import _cp_name_get, _cp_name_set
    bpy.types.Object.og_cp_name = bpy.props.StringProperty(
        name="Name", get=_cp_name_get, set=_cp_name_set,
        description="Checkpoint name: the continue point is <level>-<name> "
                    "(\"start\" is where Build & Play spawns). Renames the object")
    bpy.types.Object.og_cp_trigger = bpy.props.BoolProperty(
        name="Trigger", default=False,
        description="Add an invisible trigger that makes this the checkpoint when Jak enters its "
                    "radius / volume. Off: a plain continue point (load boundaries, death, "
                    "set-continue! choose it)")
    # Note: EnumProperty with a dynamic items callback can't take default= —
    # the first item ("self" / "none") is the effective default.
    # og_cp_lev0 / lev1 (+ _custom): the old pickers, kept for older files and
    # scripts (setting one sets og_cp_level0 / 1 to its value); the panel and
    # the export use the text fields og_cp_level0 / 1 (level_pick.py).
    _lu = _level_pick.legacy_update
    bpy.types.Object.og_cp_lev0  = bpy.props.EnumProperty(
        name="Load Level 0 (old)", items=_cp_lev0_items, update=_lu("og_cp_level0"),
        description="Primary level kept resident when respawning here")
    bpy.types.Object.og_cp_disp0 = bpy.props.EnumProperty(
        name="Display 0", items=CP_DISP_ITEMS, default="display",
        description="Display mode for slot 0")
    bpy.types.Object.og_cp_lev1  = bpy.props.EnumProperty(
        name="Load Level 1 (old)", items=_cp_lev1_items, update=_lu("og_cp_level1"),
        description="Optional second resident level (e.g. an adjacent level)")
    bpy.types.Object.og_cp_lev0_custom = bpy.props.StringProperty(
        name="Level 0 Name (old)", default="", update=_lu("og_cp_level0"),
        description="Custom level symbol for slot 0 (used when Load Level 0 = Custom)")
    bpy.types.Object.og_cp_lev1_custom = bpy.props.StringProperty(
        name="Level 1 Name (old)", default="", update=_lu("og_cp_level1"),
        description="Custom level symbol for slot 1 (used when Load Level 1 = Custom)")
    bpy.types.Object.og_cp_level0 = _level_field(
        "og_cp_level0", "Load Level 0", "cp0",
        "Primary level kept resident when respawning here: self (this checkpoint's level), a level name "
        "(the list: this .blend's, the project's, the game's) or any typed level symbol")
    bpy.types.Object.og_cp_level1 = _level_field(
        "og_cp_level1", "Load Level 1", "cp1",
        "Optional second resident level (e.g. an adjacent level): none, a level name or any typed level symbol")
    bpy.types.Object.og_cp_disp1 = bpy.props.EnumProperty(
        name="Display 1", items=CP_DISP_ITEMS, default="off",
        description="Display mode for slot 1")
    bpy.types.Object.og_cp_vis_nick = bpy.props.StringProperty(
        name="Vis Nickname", default="",
        search=_level_pick.nick_search("og_cp_vis_nick"), search_options={"SUGGESTION"},
        description="Vis nick set on respawn (blank = this level's nickname). "
                    "Used for music/menu context, not only visibility data. "
                    "The list: the known nicknames (their level in parentheses); any text works")
    from . import db as _cdb
    _flags = [(f["id"], f["label"], f["desc"], 1 << i) for i, f in enumerate(_cdb.continue_flags())]
    bpy.types.Object.og_cp_flags = bpy.props.EnumProperty(
        name="Continue Flags", items=_flags, options={"ENUM_FLAG"}, default=set(),
        description="continue-flags of this continue point (most are for vanilla sequences)")
    bpy.types.Object.og_cp_load_cmds = bpy.props.CollectionProperty(type=OGCommandRow)

    # Load boundary (LOADBND_ mesh) settings → static-load-boundary entries.
    bpy.types.Object.og_lb_closed = bpy.props.BoolProperty(
        name="Closed Area", default=False,
        description="Closed: points are a flat horizontal polygon (area test). "
                    "Open (default): points are a polyline extruded into a wall",
        update=_bviz.lb_setting_update)
    # Wall extents (Blender metres) — exported to :top/:bot (metres * 4096) and
    # read by the OG Boundary Viz modifier. top above the floor, bot below.
    bpy.types.Object.og_lb_top = bpy.props.FloatProperty(
        name="Top", default=_bviz.DEFAULT_TOP,
        description="Top of the boundary wall, in metres (exported to :top)",
        update=_bviz.lb_setting_update)
    bpy.types.Object.og_lb_bot = bpy.props.FloatProperty(
        name="Bottom", default=_bviz.DEFAULT_BOT,
        description="Bottom of the boundary wall, in metres (exported to :bot). "
                    "Usually negative (below the floor)",
        update=_bviz.lb_setting_update)
    # Cosmetic, viewport only — never exported.
    bpy.types.Object.og_lb_flip = bpy.props.BoolProperty(
        name="Flip", default=False,
        description="Viewport only: turn the wall's normals round (by default they point along "
                    "a forward crossing). The side colours stay: each side shows the command "
                    "fired when crossing from it",
        update=_bviz.lb_setting_update)
    bpy.types.Object.og_lb_wireframe = bpy.props.BoolProperty(
        name="Wireframe", default=False,
        description="Viewport only: show the boundary as a wireframe (no faces)",
        update=_bviz.lb_setting_update)
    bpy.types.Object.og_lb_player = bpy.props.BoolProperty(
        name="Player Cross", default=True,
        description="Activate when the player crosses (off = camera crosses)")
    bpy.types.Object.og_lb_custom_flags = bpy.props.StringProperty(
        name="Custom Flags", default="",
        description="Advanced: extra space-separated load-boundary-flags symbols. "
                    "Must exist in the build's enum (e.g. TFL custom flags)")
    # Forward command (crossing along the plane normal).
    bpy.types.Object.og_lb_fwd_cmd  = bpy.props.EnumProperty(
        name="Forward", items=LB_CMD_ITEMS, default="none",
        update=_bviz.lb_command_update)
    # og_lb_<dir>_lev0 / lev1 (+ _custom): the old pickers (like og_cp_lev0); the
    # panel and the export use the text fields og_lb_<dir>_level0 / 1.
    bpy.types.Object.og_lb_fwd_lev0 = bpy.props.EnumProperty(
        name="Fwd Level 0 (old)", items=_lb_level_items, update=_lu("og_lb_fwd_level0"))
    bpy.types.Object.og_lb_fwd_lev1 = bpy.props.EnumProperty(
        name="Fwd Level 1 (old)", items=_lb_level_items, update=_lu("og_lb_fwd_level1"))
    for _d in ("fwd", "bwd"):
        for _i in (0, 1):
            setattr(bpy.types.Object, f"og_lb_{_d}_lev{_i}_custom", bpy.props.StringProperty(
                name=f"Level {_i} Name (old)", default="", update=_lu(f"og_lb_{_d}_level{_i}"),
                description=f"Level symbol for level {_i} (used when it's set to Custom)"))
    bpy.types.Object.og_lb_fwd_disp = bpy.props.EnumProperty(
        name="Fwd Display", items=LB_DISP_ITEMS, default="display",
        update=_bviz.lb_command_update)
    bpy.types.Object.og_lb_fwd_name = bpy.props.StringProperty(
        name="Fwd Name", default="", search=_lb_name_search("og_lb_fwd"), search_options={"SUGGESTION"},
        description="continue-name (checkpt: this .blend's, the project's and the game's checkpoints) or vis "
                    "nick (vis: the known nicknames, their level in parentheses); any text works")
    # Backward command (crossing against the plane normal).
    bpy.types.Object.og_lb_bwd_cmd  = bpy.props.EnumProperty(
        name="Backward", items=LB_CMD_ITEMS, default="none",
        update=_bviz.lb_command_update)
    bpy.types.Object.og_lb_bwd_lev0 = bpy.props.EnumProperty(
        name="Bwd Level 0 (old)", items=_lb_level_items, update=_lu("og_lb_bwd_level0"))
    bpy.types.Object.og_lb_bwd_lev1 = bpy.props.EnumProperty(
        name="Bwd Level 1 (old)", items=_lb_level_items, update=_lu("og_lb_bwd_level1"))
    # the text fields after every old key: code copying the properties in their order (Convert Entities:
    # object_tools._copy_rna_props) sets an old one first (its update sets the text from the old pair), then
    # the text field (the source's own text wins)
    for _d in ("fwd", "bwd"):
        for _i in (0, 1):
            setattr(bpy.types.Object, f"og_lb_{_d}_level{_i}", _level_field(
                f"og_lb_{_d}_level{_i}", f"{_d.capitalize()} Level {_i}", "lb",
                f"Level {_i} of the command: none (#f), self (this boundary's level), a level name (the list: "
                "this .blend's, the project's, the game's) or any typed level symbol"))
    bpy.types.Object.og_lb_bwd_disp = bpy.props.EnumProperty(
        name="Bwd Display", items=LB_DISP_ITEMS, default="display",
        update=_bviz.lb_command_update)
    bpy.types.Object.og_lb_bwd_name = bpy.props.StringProperty(
        name="Bwd Name", default="", search=_lb_name_search("og_lb_bwd"), search_options={"SUGGESTION"},
        description="continue-name (checkpt: this .blend's, the project's and the game's checkpoints) or vis "
                    "nick (vis: the known nicknames, their level in parentheses); any text works")

    # Unified spawn picker — register the load_post handler so freshly-loaded
    # blend files get their spawn list populated. The initial population for
    # any already-open scenes has to be deferred because bpy.data is wrapped
    # in _RestrictData during register() and bpy.data.scenes is inaccessible.
    # A zero-delay timer fires on the next tick when restrictions are lifted.
    _spawn_register_handlers()
    from .panels.tools import register_db_handlers
    register_db_handlers()
    _level_pick.register()           # (a file's old level picks -> the text fields, on load)

    def _deferred_populate_spawn_lists():
        try:
            for _scene in bpy.data.scenes:
                populate_spawn_list(_scene)
        except Exception:
            # If the addon was already unregistered before this fired, or any
            # other unexpected state — fail silently. load_post will catch
            # the next scene load anyway.
            pass
        return None  # one-shot; don't re-schedule

    bpy.app.timers.register(_deferred_populate_spawn_lists, first_interval=0.0)

def unregister():
    from .panels.tools import unregister_db_handlers
    unregister_db_handlers()
    _level_pick.unregister()
    _spawn_unregister_handlers()
    _unload_previews()
    _mp.unregister_handler()
    from . import object_sync as _osync
    _osync.unregister()
    from . import actor_rename as _arename
    _arename.unregister()
    from . import level_switch as _lswitch
    _lswitch.unregister()
    from . import overlay as _overlay
    _overlay.unregister()
    _bviz.unregister_handler()
    from .operators.misc import unregister_water_handler
    unregister_water_handler()
    from .operators.spawn import draw_add_menu
    bpy.types.VIEW3D_MT_add.remove(draw_add_menu)
    unregister_texturing()
    _plat_grid.unregister_props()
    _distribute.unregister_props()
    _link_order.unregister_props()
    _bake.unregister_props()
    _level_settings.unregister_props()
    _tasks.unregister_props()
    _hints.unregister_props()
    _object_tools.unregister_props()
    _sort_clean.unregister_props()
    _nav_ui.unregister_props()
    _link_utils.unregister_props()
    _goal_import.unregister_props()
    _export_filter.unregister_props()
    from . import required as _required
    _required.unregister_handlers()
    _required.unregister_props()
    _moods.unregister_props()
    _oceans.unregister_props()
    _visual_overlay.unregister_props()
    _custom_actors.unregister_props()
    _particles.unregister_props()
    _particles_ui.unregister_props()
    _particles_preview.unregister_props()
    _copy_selected.unregister_menu()
    bpy.types.MATERIAL_PT_custom_props.remove(_draw_mat)
    try:
        from .panels.level import draw_text_editor_header as _draw_txt_hdr
        bpy.types.TEXT_HT_header.remove(_draw_txt_hdr)
    except Exception:
        pass
    for cls in reversed(classes):
        try:                                   # (one failing class no longer leaves the rest registered)
            bpy.utils.unregister_class(cls)
        except Exception as e:
            print(f"[OpenGOAL] unregister {cls.__name__}: {e}")
    if hasattr(bpy.types.Scene, "og_props"):
        del bpy.types.Scene.og_props
    if hasattr(bpy.types.Scene, "og_audit_results"):
        del bpy.types.Scene.og_audit_results
    if hasattr(bpy.types.Scene, "og_audit_results_index"):
        del bpy.types.Scene.og_audit_results_index
    for a in ("set_invisible","set_collision","ignore","noedge","noentity",
              "nolineofsight","nocamera","collide_material","collide_event","collide_mode"):
        try: delattr(bpy.types.Material, a)
        except Exception: pass
    for a in ("set_invisible","set_collision","ignore","noedge","noentity",
              "nolineofsight","nocamera","collide_material","collide_event","collide_mode",
              "enable_custom_weights","copy_eye_draws","copy_mod_draws","og_vol_links",
              "og_actor_links","og_custom_link_slots","og_lump_rows","og_lump_rows_index","og_export_as","og_edited_code","og_goal_code_ref",
              "og_vertex_export_etype","og_vertex_export_search",
              "og_cp_lev0","og_cp_disp0","og_cp_lev1","og_cp_disp1",
              "og_cp_vis_nick","og_cp_flags","og_cp_load_cmds","og_cp_name","og_cp_trigger",
              "og_cp_lev0_custom","og_cp_lev1_custom",
              "og_lb_closed","og_lb_player","og_lb_custom_flags",
              "og_lb_top","og_lb_bot","og_lb_flip","og_lb_wireframe",
              "og_lb_fwd_cmd","og_lb_fwd_lev0","og_lb_fwd_lev1","og_lb_fwd_disp","og_lb_fwd_name",
              "og_lb_bwd_cmd","og_lb_bwd_lev0","og_lb_bwd_lev1","og_lb_bwd_disp","og_lb_bwd_name",
              "og_lb_fwd_lev0_custom","og_lb_fwd_lev1_custom","og_lb_bwd_lev0_custom","og_lb_bwd_lev1_custom",
              *_level_pick.FIELDS,
              "og_waypoint_sources","og_waypoint_sources_index", "og_movie_pos", "og_bc_lurkers",
              "og_path_mode", "og_path_lump", "og_path_keyframe", "og_extra_paths",
              "og_path_knots_manual", "og_path_knots", "og_path_knots_index", "og_path_knots_open",
              "og_special_preview", "og_preview_offset", "og_preview_override"):
        try: delattr(bpy.types.Object, a)
        except Exception: pass

if __name__ == "__main__":
    register()
