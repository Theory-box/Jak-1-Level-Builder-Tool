# ───────────────────────────────────────────────────────────────────────
# panels/tools.py — OpenGOAL Level Tools
#
# Geometry + build-tool panels: vertex export, waypoints, collision, build-and-play, dev tools + their operators.
#
# Auto-generated from the original panels.py by the refactor split.
# Edit freely — this is no longer a generated file.
# ───────────────────────────────────────────────────────────────────────

from __future__ import annotations

from ..export.paths import log
import bpy
from bpy.types import Panel, Operator
from pathlib import Path
from ..data import VERTEX_EXPORT_TYPES
from ..collections import (
    _active_level_col, _link_object_to_sub_collection, _COL_PATH_EXPORT_AS, _COL_PATH_GEO,
    mesh_panels as _mesh_panels,
)
from ..export import _lname, _ldir, _goal_src, _level_info, _game_gp, _entity_gc
from ..export.writers import _effective_nick
from ..build import _EXE, _data, _goalc, _gk, _user_dir
from .. import model_preview as _mp


_VCOUNT: dict = {}

class OG_PT_VertexExport(Panel):
    bl_label       = "Export As"
    bl_idname      = "OG_PT_vertex_export"
    bl_space_type  = "VIEW_3D"
    bl_region_type = "UI"
    bl_category    = "OpenGOAL"
    bl_parent_id   = "OG_PT_selected_object"
    bl_options     = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, ctx):
        o = ctx.active_object
        return (
            o is not None
            and o.type == "MESH"
            and not o.name.startswith(("ACTOR_", "VOL_", "NAVMESH_", "CPVOL_"))
            and not o.get("og_navmesh")
            and "EXPORT_AS" in _mesh_panels(o)
        )

    def draw(self, ctx):
        layout = self.layout
        o      = ctx.active_object

        assigned = str(o.get("og_vertex_export_etype", "")).strip()
        search   = str(o.get("og_vertex_export_search", "")).strip()

        # ── Current assignment ────────────────────────────────────────────
        if assigned and assigned in VERTEX_EXPORT_TYPES:
            info = VERTEX_EXPORT_TYPES[assigned]
            box  = layout.box()
            row  = box.row(align=True)
            row.label(text=f"{info['label']}  [{info.get('cat','')}]", icon="CHECKMARK")
            row.operator("og.clear_vertex_export", text="", icon="X")
            # Use evaluated mesh so the preview count reflects modifiers (counted again only after the scene
            # changed: copying the evaluated mesh on every redraw was slow on big meshes)
            from ..custom_actors import _GEN
            key = (o.name, _GEN[0])
            vcount = _VCOUNT.get(key)
            if vcount is None:
                try:
                    depsgraph = ctx.evaluated_depsgraph_get()
                    o_eval    = o.evaluated_get(depsgraph)
                    vcount    = len(o_eval.to_mesh().vertices)
                    o_eval.to_mesh_clear()
                except Exception:
                    vcount = len(o.data.vertices)
                _VCOUNT.clear()
                _VCOUNT[key] = vcount
            box.label(text=f"{vcount} vert{'ex' if vcount == 1 else 'ices'} → {vcount} actor{'s' if vcount != 1 else ''} (post-modifiers)", icon="INFO")
        else:
            layout.label(text="No entity assigned", icon="INFO")

        layout.separator(factor=0.3)

        # ── Search bar ────────────────────────────────────────────────────
        row = layout.row(align=True)
        # Use a temporary scene prop for the search string (Object props
        # can't drive Blender search fields directly without a UIList).
        row.prop(ctx.scene.og_props, "entity_search", icon="VIEWZOOM", text="")

        query = ctx.scene.og_props.entity_search.strip().lower()

        if query:
            matches = [
                (etype, info)
                for etype, info in VERTEX_EXPORT_TYPES.items()
                if query in info["label"].lower() or query in etype.lower()
            ]
            matches.sort(key=lambda x: x[1]["label"].lower())

            if matches:
                box = layout.box()
                for etype, info in matches[:20]:
                    cat    = info.get("cat", "")
                    label  = info["label"]
                    is_sel = (etype == assigned)
                    row2   = box.row(align=True)
                    op = row2.operator(
                        "og.assign_vertex_export",
                        text=f"{'▶ ' if is_sel else ''}{label}  [{cat}]",
                        emboss=is_sel,
                    )
                    op.etype = etype
                if len(matches) > 20:
                    layout.label(text=f"… {len(matches) - 20} more", icon="INFO")
            else:
                layout.label(text="No results", icon="QUESTION")
        else:
            layout.label(text="Search to assign an entity type", icon="INFO")





_STRAY: dict = {}
_PATHS: dict = {}


def _paths_ok():
    """(gk, goalc, game.gp) exist: looked at once every 2 s, not on every redraw (the panel is always open)."""
    import time
    if time.monotonic() - _PATHS.get("t", -10) > 2.0:
        _PATHS.update(t=time.monotonic(), v=(_gk().exists(), _goalc().exists(), _game_gp().exists()))
    return _PATHS["v"]


def draw_foreign_warning(layout, scene):
    """Files of other .blends of the project an export would overwrite / remove (project_file.foreign_files_cached,
    2 s cache): a warning box under the export buttons (the export asks first)."""
    from .. import project_file as _pf
    fn = getattr(_pf, "foreign_files_cached", None)
    try:
        items = list(fn(scene)) if fn is not None else []
    except Exception:
        items = []
    if not items:
        return
    box = layout.box()
    box.alert = True
    c = box.column(align=True); c.scale_y = 0.8
    c.label(text=f"{len(items)} file(s) of other .blends would be overwritten (export asks first)", icon="ERROR")
    for owner, text in items[:3]:
        c.label(text=f"{owner}: {text}", icon="BLANK1")
    if len(items) > 3:
        c.label(text=f"... and {len(items) - 3} more", icon="BLANK1")


class OG_PT_BuildPlay(Panel):
    bl_label       = "▶  Build & Play"
    bl_idname      = "OG_PT_build_play"
    bl_order = 0
    bl_space_type  = "VIEW_3D"
    bl_region_type = "UI"
    bl_category    = "OpenGOAL"

    def draw(self, ctx):
        layout = self.layout
        gk_ok, gc_ok, gp_ok = _paths_ok()

        if not (gk_ok and gc_ok and gp_ok):
            box = layout.box()
            box.label(text="Missing paths — open Developer Tools", icon="ERROR")
            layout.separator(factor=0.3)

        props = ctx.scene.og_props
        col = layout.column(align=True)
        # Export & Compile | Only Export (double height); All levels on: every level of the .blend
        row = col.row(align=True)
        row.scale_y = 2.0
        suffix = " (all)" if props.og_all_levels else ""
        row.operator("og.export_build", text="⚙  Export & Compile" + suffix, icon="EXPORT")
        row.operator("og.export_only",  text="Only Export" + suffix,         icon="FILE_TICK")
        # All levels | No GLB (every export skips the levels' GLB: export_glb(glb=False)) | the warnings
        row = col.row(align=True)
        row.prop(props, "og_all_levels", toggle=True)
        sub = row.row(align=True)
        sub.alert = props.og_quick_no_glb
        sub.prop(props, "og_quick_no_glb", toggle=True)
        from ..required import draw_level_count
        draw_level_count(row, ctx.scene, inline=True)   # "N⚠" missing required fields / soft warnings (cached)
        draw_foreign_warning(col, ctx.scene)
        # Launch Game: waits for a running compile (hourglass); Auto launches after each compile
        from ..build import LAUNCH
        col = layout.column(align=True)                 # (own column: aligned under the fixed-width warnings,
        row = col.row(align=True)                       # the Auto toggle wasn't drawn)
        row.scale_y = 1.8
        waiting = LAUNCH["pending"]
        row.operator("og.play", text="Launch Game (after compile)" if waiting else "▶  Launch Game",
                     icon="SORTTIME" if waiting else "PLAY", depress=waiting)
        sub = row.row(align=True); sub.scale_x = 0.5
        sub.prop(ctx.scene.og_props, "og_auto_launch", toggle=True)
        # Spawn dropdown — "none" means bare launch (debug, navigate manually).
        # Selecting any continue-point loads the level and spawns Jak there.
        col.scale_y = 1.0
        col.prop(ctx.scene.og_props, "og_launch_checkpoint", text="Spawn")
        from ..versions import feature_status
        ok, why = feature_status("mod_base_spawn")
        if ok is True:
            col.prop(ctx.scene.og_props, "og_modbase_spawn")
        else:   # shown off, with the reason
            row = col.row(); row.enabled = False
            row.label(text="Boot into spawn (mod-base)", icon="CHECKBOX_DEHLT")
            sub = col.row(); sub.scale_y = 0.7
            sub.label(text=why, icon="INFO")
        col.prop(ctx.scene.og_props, "og_boot_mode")
        col.prop(ctx.scene.og_props, "og_boot_console")

        # Level GLB: the Geometry collection's exporter (Draco etc. set there)
        level_col = _active_level_col(ctx.scene)
        if level_col is not None:
            from ..export.glb import stray_meshes
            layout.separator(factor=0.3)
            layout.operator("og.glb_export_settings", text="GLB Export Settings", icon="SETTINGS")
            from ..custom_actors import _SGEN
            key = (level_col.name, _SGEN[0])         # (walked again only after an edit: not a click / move)
            if _STRAY.get("key") != key:
                _STRAY.update(key=key, v=stray_meshes(level_col))
            stray = _STRAY["v"]
            if stray:
                box = layout.box()
                box.alert = True
                box.label(text=f"{len(stray)} mesh(es) outside Geometry aren't exported", icon="ERROR")
                box.operator("og.move_to_geometry", text="Move to Geometry", icon="FORWARD")
            # code files also loaded by a level that can be loaded with this one (export/shared_code.py; cached)
            from ..export.shared_code import cached_warnings
            from ..collections import level_name as _ln
            me = _ln(level_col)
            sw = [t for a, b, _f, t in cached_warnings(ctx.scene) if me in (a, b)]
            if sw:
                import textwrap
                box = layout.box()
                for t in sw:
                    c = box.column(align=True); c.scale_y = 0.8
                    for k, line in enumerate(textwrap.wrap(t, 58)):
                        c.label(text=line, icon="ERROR" if k == 0 else "BLANK1")


def _find_layer_col(lc, col):
    if lc.collection == col:
        return lc
    for ch in lc.children:
        r = _find_layer_col(ch, col)
        if r:
            return r
    return None


class OG_OT_GlbExportSettings(Operator):
    """Show the level GLB export settings: the glTF exporter of the level's
    Geometry collection (Properties > Collection > Exporters). Draco compression
    and the other glTF options are set there"""
    bl_idname  = "og.glb_export_settings"
    bl_label   = "GLB Export Settings"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        from ..export.glb import geometry_collection, glb_exporter
        level_col = _active_level_col(ctx.scene)
        if level_col is None:
            self.report({"ERROR"}, "No active level"); return {"CANCELLED"}
        geo = geometry_collection(level_col)
        glb_exporter(geo)
        lc = _find_layer_col(ctx.view_layer.layer_collection, geo)
        if lc:
            ctx.view_layer.active_layer_collection = lc
        for area in ctx.screen.areas:
            if area.type == "PROPERTIES":
                for sp in area.spaces:
                    if sp.type == "PROPERTIES":
                        try: sp.context = "COLLECTION"
                        except TypeError: pass
                area.tag_redraw()
        self.report({"INFO"}, f"Properties > Collection ({geo.name}) > Exporters > glTF 2.0")
        return {"FINISHED"}


class OG_OT_MoveToGeometry(Operator):
    """Move the level's meshes that are outside the Geometry collection into
    Geometry so they are exported"""
    bl_idname  = "og.move_to_geometry"
    bl_label   = "Move to Geometry"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        from ..export.glb import stray_meshes
        level_col = _active_level_col(ctx.scene)
        objs = stray_meshes(level_col)
        for o in objs:
            _link_object_to_sub_collection(ctx.scene, o, *_COL_PATH_GEO)
        self.report({"INFO"}, f"Moved {len(objs)} mesh(es) to Geometry")
        return {"FINISHED"}



class OG_OT_ReloadAddon(Operator):
    """Hot-reload the OpenGOAL addon from disk — clears all Python module caches.
    Use this after updating the .py file instead of restarting Blender."""
    bl_idname = "og.reload_addon"
    bl_label  = "Reload Addon"
    bl_description = "Reload the OpenGOAL addon from disk without restarting Blender"

    def execute(self, ctx):
        mod = _addon_module()
        # (after this operator returns: every opengoal_tools.* module is dropped and imported again,
        # not only the package; a failing new version is reported and the previous one put back)
        bpy.app.timers.register(lambda: (_reload_addon_checked(mod), None)[1], first_interval=0.05)
        self.report({"INFO"}, f"Reloading {mod} from disk…")
        return {"FINISHED"}


def _reload_addon_checked(mod: str) -> None:
    """reload_addon_full; if the new version fails to enable, the error is shown
    and the modules that were loaded before are enabled again."""
    import os, sys, traceback, addon_utils
    old = {n: m for n, m in sys.modules.items() if n == mod or n.startswith(mod + ".")}
    errors = []
    ok = reload_addon_full(mod, handle_error=lambda ex: errors.append(
        "".join(traceback.format_exception(type(ex), ex, ex.__traceback__))))
    if ok is not None:
        print(f"[OpenGOAL] Reloaded {mod} from disk")
        return
    msg = (errors[-1].strip().splitlines() or ["unknown error"])[-1] if errors else "unknown error"
    for e in errors:
        print(f"[OpenGOAL] Reload failed:\n{e}")
    restored = False
    try:
        for n in [n for n in sys.modules if n == mod or n.startswith(mod + ".")]:
            del sys.modules[n]
        sys.modules.update(old)
        pkg = old.get(mod)
        if pkg is not None and getattr(pkg, "__file__", None):
            pkg.__time__ = os.path.getmtime(pkg.__file__)    # (else enable() reloads the failing file again)
        restored = addon_utils.enable(mod, default_set=False) is not None
    except Exception as ex:
        print(f"[OpenGOAL] Putting the previous version back failed: {ex}")
    state = "the previous version is enabled again" if restored else \
        "the add-on is off: fix the error, then enable it in Preferences > Add-ons"
    print(f"[OpenGOAL] Reload failed ({msg}); {state}")

    def _popup(menu, _ctx):
        menu.layout.label(text=msg[:200], icon="ERROR")
        menu.layout.label(text=state)
        menu.layout.label(text="Full error: Window > Toggle System Console")
    try:
        wm = bpy.context.window_manager
        with bpy.context.temp_override(window=wm.windows[0]):     # (a timer has no window)
            wm.popup_menu(_popup, title="Reload Addon failed", icon="ERROR")
    except Exception:
        pass


def reload_addon_full(mod: str, handle_error=None):
    """Disable the addon, drop every one of its modules, enable it again — so
    db.py re-reads the database and every table built from it is rebuilt.
    Preference values are carried over. Returns the enabled module (None if
    enabling failed; handle_error(exception) gets the error)."""
    import sys, addon_utils
    a = bpy.context.preferences.addons.get(mod)
    keep = {}
    if a:
        for k in a.preferences.bl_rna.properties.keys():
            if k != "rna_type":
                try:
                    keep[k] = getattr(a.preferences, k)
                except Exception:
                    pass
    addon_utils.disable(mod, default_set=False)
    for name in [n for n in sys.modules if n == mod or n.startswith(mod + ".")]:
        del sys.modules[name]
    new = addon_utils.enable(mod, default_set=False, handle_error=handle_error)
    a2 = bpy.context.preferences.addons.get(mod)
    if a2 and new is not None:
        for k, v in keep.items():
            try:
                if getattr(a2.preferences, k) != v:
                    setattr(a2.preferences, k, v)
            except Exception:
                pass
    return new


def _addon_module() -> str:
    return __package__.rsplit(".", 1)[0]          # "opengoal_tools"


def sync_blend_db(force_reload: bool = False) -> bool:
    """Point the database at what the open .blend asks for (Project Folders >
    Database override, when enabled) and reload the addon if that changes the
    file in use. Returns True if a reload was scheduled."""
    import os
    from .. import db as _db
    want = ""
    try:
        props = bpy.context.scene.og_props
        if props.og_blend_paths_enabled and props.og_blend_db_override_path.strip():
            want = str(_db._abspath(props.og_blend_db_override_path.strip()))
    except Exception:
        return False
    if want:
        os.environ[_db.BLEND_DB_ENV] = want
    else:
        os.environ.pop(_db.BLEND_DB_ENV, None)
    # Level > Project Settings > Database additions (og-project.jsonc): merged at the reload (db.apply_additions)
    try:
        from ..project_file import db_additions_path
        add = db_additions_path()
    except Exception:
        add = None
    add = str(add) if add else ""
    if add:
        os.environ[_db.ADDITIONS_ENV] = add
    else:
        os.environ.pop(_db.ADDITIONS_ENV, None)
    # Compare with what the loaded database was ASKED to be — a missing or
    # broken override falls back to the bundled file, and must not trigger a
    # reload on every check. The additions: their path and mtime (an edited file is merged again).
    target, _src = _db.wanted_override()
    tried = _db.DB_WANTED
    same = (str(target) if target else None) == (str(tried) if tried else None)
    same = same and _db.additions_key(add) == _db.ADDITIONS_KEY
    if same and not force_reload:
        return False
    mod = _addon_module()

    def _later():
        reload_addon_full(mod)
        from importlib import import_module
        _d = import_module(mod + ".db")
        log(f"Database reloaded from {_d.DB_PATH} ({_d.DB_SOURCE})"
            + (f" + additions {_d.ADDITIONS_PATH.name}: {_d.ADDITIONS_SUMMARY or 'nothing merged'}"
               + (f" ({len(_d.ADDITIONS_ERRORS)} problem(s))" if _d.ADDITIONS_ERRORS else "")
               if _d.ADDITIONS_PATH else ""))
        return None

    # After the current operator / handler returns — this module gets unloaded.
    bpy.app.timers.register(_later, first_interval=0.05)
    return True


from bpy.app.handlers import persistent as _persistent


@_persistent
def _db_on_load_post(_dummy=None):
    sync_blend_db()


def register_db_handlers():
    if _db_on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_db_on_load_post)
    # Addon enabled with a file already open (startup / reload): check once
    # the register() restrictions are lifted.
    bpy.app.timers.register(lambda: (sync_blend_db(), None)[1], first_interval=0.0)


def unregister_db_handlers():
    if _db_on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_db_on_load_post)


class OG_OT_ReloadDatabase(Operator):
    """Re-read the game database (bundled or the Preferences override) by fully
    re-enabling the addon, so every table built from it is rebuilt."""
    bl_idname = "og.reload_database"
    bl_label  = "Reload Database"
    bl_description = "Reload the game database (and the addon) from disk — use after editing the database or changing the override"

    def execute(self, ctx):
        # Picks up the open .blend's override (if any), then reloads.
        sync_blend_db(force_reload=True)
        self.report({"INFO"}, "Reloading database…")
        return {"FINISHED"}


class OG_OT_BlendPathsFromPrefs(Operator):
    """Copy the folders currently in use into this .blend's Project Folders."""
    bl_idname = "og.blend_paths_from_prefs"
    bl_label  = "Copy From Preferences"
    bl_description = "Fill this .blend's folders with the ones the addon preferences currently resolve to"

    def execute(self, ctx):
        from .. import paths_core as _pc
        props = ctx.scene.og_props
        props.og_blend_paths_enabled = False         # resolve from preferences only
        try:
            props.og_blend_exe_path        = str(_pc.exe_root())
            props.og_blend_data_path       = str(_pc.data_root())
            props.og_blend_decompiler_path = str(_pc.decompiler_path())
            pr = _pc.prefs()
            if pr and pr.db_override_path.strip() and not props.og_blend_db_override_path.strip():
                props.og_blend_db_override_path = pr.db_override_path.strip()
        finally:
            props.og_blend_paths_enabled = True   # copied -> use them
        self.report({"INFO"}, "Project folders saved in this .blend")
        return {"FINISHED"}


class OG_PT_DevTools(Panel):
    bl_label       = "🔧  Developer Tools"
    bl_idname      = "OG_PT_dev_tools"
    bl_order = 8
    bl_space_type  = "VIEW_3D"
    bl_region_type = "UI"
    bl_category    = "OpenGOAL"
    bl_options     = {"DEFAULT_CLOSED"}

    def draw(self, ctx):
        layout = self.layout

        # ── Reload / Clean ───────────────────────────────────────────────────
        row = layout.row()
        row.scale_y = 1.4
        row.operator("og.clean_level_files",  text="🗑  Clean Files",  icon="TRASH")
        layout.separator(factor=0.5)

        # Paths (closed sub-menu): the paths, this .blend's folders
        head, body = layout.panel("og_dev_paths", default_closed=True)
        head.label(text="Paths", icon="PREFERENCES")
        if body:
            self._paths(body, ctx)
        # Addon settings (closed sub-menu): launch timing, build settings, versions
        head, body = layout.panel("og_dev_settings", default_closed=True)
        head.label(text="Addon Settings", icon="SETTINGS")
        if body:
            self._settings(body, ctx)
        # Warning settings (closed sub-menu): warning types to ignore in this .blend
        head, body = layout.panel("og_dev_warnings", default_closed=True)
        from ..required import draw_warning_settings, WARNING_TYPES
        n_ign = sum(1 for k, _l, _r in WARNING_TYPES if getattr(ctx.scene.og_warnings, k))
        head.label(text=f"Warning Settings ({n_ign} ignored)" if n_ign else "Warning Settings", icon="ERROR")
        if body:
            draw_warning_settings(body, ctx.scene)
        # Quick Open (closed sub-menu)
        head, body = layout.panel("og_dev_quick_open", default_closed=True)
        head.label(text="Quick Open", icon="FILE_FOLDER")
        if body:
            self._quick_open(body, _lname(ctx), ctx.scene)

    def _paths(self, layout, ctx):
        layout.label(text="Paths", icon="PREFERENCES")
        box = layout.box()
        gk_ok = _gk().exists()
        gc_ok = _goalc().exists()
        gp_ok = _game_gp().exists()
        box.label(text=f"gk{_EXE}:    {'✓ OK' if gk_ok else '✗ NOT FOUND'}", icon="CHECKMARK" if gk_ok else "ERROR")
        box.label(text=f"goalc{_EXE}: {'✓ OK' if gc_ok else '✗ NOT FOUND'}", icon="CHECKMARK" if gc_ok else "ERROR")
        box.label(text=f"game.gp:   {'✓ OK' if gp_ok else '✗ NOT FOUND'}", icon="CHECKMARK" if gp_ok else "ERROR")
        box.operator("preferences.addon_show", text="Set EXE / Data Paths", icon="PREFERENCES").module = __package__.rsplit(".", 1)[0]

        # Project Folders — saved in this .blend, override the preferences
        props = ctx.scene.og_props
        layout.label(text="Project Folders (this .blend)", icon="FILE_BLEND")
        box = layout.box()
        box.prop(props, "og_blend_paths_enabled")
        col = box.column()
        col.enabled = props.og_blend_paths_enabled
        col.prop(props, "og_blend_exe_path")
        col.prop(props, "og_blend_data_path")
        col.prop(props, "og_blend_decompiler_path")
        col.prop(props, "og_blend_code_path")
        row = col.row(align=True)
        row.prop(props, "og_blend_db_override_path")
        row.operator("og.reload_database", text="", icon="FILE_REFRESH")
        box.operator("og.blend_paths_from_prefs", icon="IMPORT")
        from ..properties import draw_db_status
        draw_db_status(box)

    def _settings(self, layout, ctx):
        # Launch Timing — tune for slower / faster machines. Default 4s
        # boot wait + 1s listener wait works on the dev machine; user
        # bumps boot wait if Launch Game hangs at "Waiting for version".
        layout.label(text="Launch Timing", icon="TIME")
        props = ctx.scene.og_props
        box = layout.box()
        box.prop(props, "og_launch_boot_wait")
        box.prop(props, "og_launch_listener_wait")

        layout.separator()

        layout.label(text="Levels", icon="SCENE_DATA")
        layout.box().prop(props, "og_auto_switch_level")

        layout.separator()

        # Build — what goes into the level's .gd / .jsonc
        layout.label(text="Build Settings", icon="MODIFIER")
        box = layout.box()
        box.prop(props, "og_ignore_game_gd")
        box.prop(props, "og_clean_renamed")
        box.prop(props, "og_navmesh_system")
        box.prop(props, "og_game_particles")
        from ..export.shared_code import draw_setting as _draw_shared_code
        _draw_shared_code(box, ctx.scene)
        box.prop(props, "og_line_endings")
        from ..export.fileio import eol_setting, auto_eol
        sub = box.column(); sub.scale_y = 0.75
        if eol_setting() == "AUTO":
            _eol = "CRLF" if auto_eol() == "\r\n" else "LF"
            sub.label(text=f"Auto: {_eol}, like the install's game.gp (git text=auto checkouts)", icon="INFO")
        sub.label(text="New files / the add-on's own; patched game files keep theirs")
        from ..level_rename import draw_leftovers
        draw_leftovers(box, ctx.scene)
        from ..export.scene import builtin_cameras_supported, camera_system
        row = box.row(align=True)
        row.prop(props, "og_camera_system")
        sub = box.column(); sub.scale_y = 0.8
        sub.label(text=("Built-in cameras supported by this OpenGOAL" if builtin_cameras_supported()
                        else "This OpenGOAL predates built-in cameras (needs v0.3.4+)"),
                  icon="CHECKMARK" if builtin_cameras_supported() else "INFO")
        sub.label(text=f"Exporting cameras as: {camera_system(ctx.scene)}")
        box.prop(props, "og_scale_export")
        if props.og_scale_export == "AUTO":
            from ..export.scene import scale_mode
            sub = box.column(); sub.scale_y = 0.8
            sub.label(text={"OVERRIDE": "Exporting scale as scale-override (mod-base)",
                            "SUPPORTED": "Exporting scale only on supported actors"}[scale_mode(ctx.scene)])
        from ..export_filter import draw as _draw_filter
        _draw_filter(box, ctx.scene)

        layout.separator()

        # Versions — Blender / OpenGOAL and the features they support
        layout.label(text="Versions", icon="INFO")
        from ..versions import draw_versions
        draw_versions(layout)

        layout.separator()
        layout.operator("og.import_settings_pick", icon="IMPORT")
        h = layout.row(); h.enabled = False; h.scale_y = 0.7
        h.label(text="Settings, Project Folders and Warning Settings of another .blend", icon="INFO")

    def _btn(self, layout, label, icon, path, is_file=False):
        p = Path(path) if path else None
        row = layout.row(align=True)
        row.enabled = bool(path)
        if is_file:
            op = row.operator("og.open_file",   text=label, icon=icon)
            op.filepath = str(p) if p else ""
        else:
            op = row.operator("og.open_folder", text=label, icon=icon)
            op.folder = str(p) if p else ""
        if p and not p.exists():
            row.label(text="", icon="ERROR")

    def _quick_open(self, layout, name, scene=None):
        col = layout.column(align=True)
        self._btn(col, "goal_src/",    "FILE_FOLDER", str(_goal_src()) if _goal_src().parent.exists() else "")
        self._btn(col, "game.gp",      "FILE_SCRIPT", str(_game_gp()), is_file=True)
        self._btn(col, "level-info.gc","FILE_SCRIPT", str(_level_info()), is_file=True)
        self._btn(col, "entity.gc",    "FILE_SCRIPT", str(_entity_gc()), is_file=True)

        if name:
            layout.separator(factor=0.3)
            ldir       = _ldir(name)
            goal_level = _goal_src() / "levels" / name
            col2 = layout.column(align=True)
            self._btn(col2, f"{name}/",           "FILE_FOLDER", str(ldir))
            self._btn(col2, f"{name}.jsonc",      "FILE_TEXT",   str(ldir / f"{name}.jsonc"), is_file=True)
            self._btn(col2, f"{name}.glb",        "FILE_3D",     str(ldir / f"{name}.glb"),   is_file=True)
            nick = _effective_nick(scene, name)   # same name write_gd uses
            self._btn(col2, f"{nick}.gd",  "FILE_SCRIPT", str(ldir / f"{nick}.gd"), is_file=True)
            from ..export.paths import obs_stem
            lc = _active_level_col(scene) if scene is not None else None
            obs = obs_stem(name, lc) if lc is not None else f"{name}-obs"     # (no file lookup per redraw)
            self._btn(col2, f"{obs}.gc",     "FILE_SCRIPT", str(goal_level / f"{obs}.gc"), is_file=True)
            from ..export.paths import part_stem
            part = part_stem(name, lc) if lc is not None else f"{name}-part"
            if (goal_level / f"{part}.gc").exists():
                self._btn(col2, f"{part}.gc", "FILE_SCRIPT", str(goal_level / f"{part}.gc"), is_file=True)

        layout.separator(factor=0.3)
        col3 = layout.column(align=True)
        self._btn(col3, "custom_assets/", "FILE_FOLDER", str(_data() / "custom_assets" / "jak1" / "levels"))
        self._btn(col3, "Game logs",      "SCRIPT",      str(_data() / "log"))
        self._btn(col3, "startup.gc",     "FILE_SCRIPT", str(_user_dir() / "startup.gc"), is_file=True)



class OG_OT_UseLumpRef(bpy.types.Operator):
    """Add a new lump row pre-filled with this reference entry's key and type."""
    bl_idname  = "og.use_lump_ref"
    bl_label   = "Use This"
    bl_options = {"REGISTER", "UNDO"}

    lump_key:   bpy.props.StringProperty()
    lump_ltype: bpy.props.StringProperty()

    def execute(self, ctx):
        obj = ctx.active_object
        if obj is None:
            self.report({"ERROR"}, "No active object"); return {"CANCELLED"}
        row = obj.og_lump_rows.add()
        row.key   = self.lump_key
        row.ltype = self.lump_ltype
        obj.og_lump_rows_index = len(obj.og_lump_rows) - 1
        return {"FINISHED"}



class OG_OT_AssignVertexExport(bpy.types.Operator):
    bl_idname      = "og.assign_vertex_export"
    bl_label       = "Assign Entity"
    bl_description = "Set this entity type as the vertex-export target for this mesh"
    bl_options     = {"UNDO"}

    etype: bpy.props.StringProperty()

    def execute(self, ctx):
        o = ctx.active_object
        if o:
            o["og_vertex_export_etype"]  = self.etype
            o["og_vertex_export_search"] = ""
            ctx.scene.og_props.entity_search = ""   # clear the shared search bar
            # Move into the Export As sub-collection so it stays organised
            _link_object_to_sub_collection(ctx.scene, o, *_COL_PATH_EXPORT_AS)
        return {"FINISHED"}


# Object Settings sub-panels  (mesh context, collapsible)
# ---------------------------------------------------------------------------

class OG_OT_ClearVertexExport(bpy.types.Operator):
    bl_idname      = "og.clear_vertex_export"
    bl_label       = "Clear Export As"
    bl_description = "Remove the vertex-export entity assignment from this mesh"
    bl_options     = {"UNDO"}

    def execute(self, ctx):
        o = ctx.active_object
        if o:
            o["og_vertex_export_etype"]  = ""
            o["og_vertex_export_search"] = ""
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# Object Settings > Export As  (sub-panel — only on plain MESH objects)
# ---------------------------------------------------------------------------

# ─── Classes to register ───────────────────────────────────────────────────
CLASSES = (
    OG_OT_ClearVertexExport,
    OG_OT_AssignVertexExport,
    OG_OT_UseLumpRef,
    OG_PT_VertexExport,
    OG_PT_BuildPlay,
    OG_OT_GlbExportSettings,
    OG_OT_MoveToGeometry,
    OG_OT_ReloadAddon,
    OG_OT_ReloadDatabase,
    OG_OT_BlendPathsFromPrefs,
    OG_PT_DevTools,
)
