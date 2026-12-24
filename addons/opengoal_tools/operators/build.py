# ───────────────────────────────────────────────────────────────────────
# operators/build.py — OpenGOAL Level Tools
#
# Build pipeline: export, goalc compile, play the level, bake lighting, open output files/folders.
# ───────────────────────────────────────────────────────────────────────

from __future__ import annotations

from ..utils import redraw
import bpy, os, re, json, subprocess, threading, time, math, mathutils
from pathlib import Path
from bpy.props import (StringProperty, BoolProperty, IntProperty,
                       EnumProperty, FloatProperty, CollectionProperty)
from bpy.types import Operator
from ..export import _lname, log, export_glb
from ..build import (
    _BUILD_STATE, _PLAY_STATE, _BUILD_PLAY_STATE, kill_gk, launch_gk, _bg_compile,
    _bg_play, _bg_build_and_play, write_level_files, patch_entity_gc,
    _file_times, LAUNCH,
)
from .. import model_preview as _mp
import re as _re


def _boot_cp(ctx, cp=None):
    """mod-base: the spawn a build writes into mod-settings.gc (the Spawn
    dropdown, or cp), None when not used."""
    from ..versions import modbase_spawn_on
    cp = cp or getattr(ctx.scene.og_props, "og_launch_checkpoint", "none")
    return cp if cp and cp != "none" and modbase_spawn_on(ctx.scene) else None


def _booted_cp(ctx):
    """mod-base: the spawn the game currently boots into, None when not used."""
    from ..versions import modbase_spawn_on, debug_continue_point
    return debug_continue_point() if modbase_spawn_on(ctx.scene) else None


def compile_running() -> bool:
    """An Export & Compile (all levels too) / Export, Build & Play compile is under way."""
    return any(st.get("status") and not st.get("done") for st in (_BUILD_STATE, _BUILD_PLAY_STATE))


def _busy(op):
    """A build is running: a second one would rewrite the shared files under it (reported)."""
    if compile_running():
        op.report({"WARNING"}, "A build is already running: wait for it to finish")
        return True
    return False


def _glb_on(ctx):
    """Build & Play > No GLB off: the exports write the levels' GLB."""
    return not getattr(ctx.scene.og_props, "og_quick_no_glb", False)


def _export_glb(op, ctx, name):
    """export_glb, skipped with No GLB on (unless the level has no GLB yet: exported, with a warning)."""
    if export_glb(ctx, name, glb=_glb_on(ctx)) == "fallback":
        op.report({"WARNING"}, f"No GLB: {name}.glb didn't exist yet, it was exported this time")


def _write_main(op, ctx, name, writer, state):
    """Export the GLB (No GLB on: only when the level has none yet) and write the level's files here, on
    the main thread (the thread only compiles). Returns False after reporting an error."""
    ctx.workspace.status_text_set(f"OpenGOAL: writing {name}'s files...")
    try:
        _export_glb(op, ctx, name)
        writer(name, ctx.scene, ctx.evaluated_depsgraph_get(), state)
    except Exception as e:
        op.report({"ERROR"}, f"Export failed: {e}")
        return False
    finally:
        ctx.workspace.status_text_set(None)
    return True


def _after_compile(ctx, ok):
    """A compile ended: launch the game when Launch Game was clicked during it
    or Auto is on."""
    want = LAUNCH["pending"] or getattr(ctx.scene.og_props, "og_auto_launch", False)
    LAUNCH["pending"] = False
    redraw(ctx)
    if ok and want:
        bpy.ops.og.play()


class _BuildWatch:
    """Modal part shared by the compile operators: shows _BUILD_STATE in the
    status bar until the build thread is done. (A plain mixin: subclassing a
    registered Operator class broke the parent operator.)"""
    _timer = None

    def modal(self, ctx, event):
        if event.type == "ESC" and event.value == "PRESS":     # stop waiting for the compile
            from ..build import BUILD_CANCEL
            BUILD_CANCEL["flag"] = True
            return {"RUNNING_MODAL"}
        if event.type == "TIMER":
            ctx.workspace.status_text_set("OpenGOAL: " + _BUILD_STATE.get("status","Working...") + "  (Esc: stop waiting)")
            if _BUILD_STATE.get("done"):
                ctx.window_manager.event_timer_remove(self._timer)
                ctx.workspace.status_text_set(None)
                if _BUILD_STATE.get("error"):
                    _after_compile(ctx, False)
                    self.report({"ERROR"}, _BUILD_STATE["error"]); return {"CANCELLED"}
                self.report({"INFO"}, _BUILD_STATE.get("status") or "Build complete!")
                _after_compile(ctx, True)
                return {"FINISHED"}
        return {"PASS_THROUGH"}

    def cancel(self, ctx):
        if self._timer is not None:       # (None: the Files of other .blends dialog was cancelled)
            ctx.window_manager.event_timer_remove(self._timer)
        ctx.workspace.status_text_set(None)


def _check_name(op, name):
    if not name:
        op.report({"ERROR"}, "Enter a level name first"); return False
    if len(name) > 10:
        op.report({"ERROR"}, f"Level name '{name}' is {len(name)} chars — max 10"); return False
    return True


def _all_levels(ctx):
    """Build & Play > All levels: Export & Compile / Only Export act on every level of the .blend."""
    return bool(getattr(ctx.scene.og_props, "og_all_levels", False))


def _export_names(ctx, all_levels):
    """The level names an export writes: every level's (All levels) or the active one's."""
    if not all_levels:
        name = _lname(ctx)
        return [name] if name else []
    from ..collections import _all_level_collections, level_name
    return [n for n in (level_name(c) for c in _all_level_collections(ctx.scene)) if n]


def _others_level(op, ctx, names):
    """Hard stop: a level of another .blend of the project (og-project.jsonc) is never exported from this
    one (its folders / shared entries would be overwritten). True after reporting it."""
    from .. import project_file as _pf
    try:
        theirs = _pf._others_safe(ctx.scene)["levels"]
    except Exception:
        return False
    hit = [n for n in names if n in theirs]
    if hit:
        op.report({"ERROR"}, f"Level '{hit[0]}' is a level of '{theirs[hit[0]][0]}' (another .blend of the project): "
                             "not exported. (This .blend a copy of it? Level > Project Settings > Name in project)")
        return True
    return False


def _start_compile(op, ctx, times):
    """The build thread (mi) + the operator's modal watch (_BuildWatch)."""
    _BUILD_STATE.clear()
    _BUILD_STATE.update({"done": False, "status": "Starting...", "error": None, "ok": False})
    threading.Thread(target=_bg_compile, args=(times, _boot_cp(ctx)), daemon=True).start()
    wm = ctx.window_manager
    op._timer = wm.event_timer_add(0.5, window=ctx.window)
    wm.modal_handler_add(op)
    return {"RUNNING_MODAL"}


def _export_all(op, ctx, compile_after):
    """Export every level of this .blend (each one active in turn: the collectors read the active level), entity.gc
    once with every level's nav-meshes, then compile once (compile_after) or not (Only Export)."""
    from ..collections import _all_level_collections
    props = ctx.scene.og_props
    levels = _all_level_collections(ctx.scene)
    if not levels:
        op.report({"ERROR"}, "No level in this file"); return {"CANCELLED"}
    if compile_after and _busy(op):
        return {"CANCELLED"}
    if _others_level(op, ctx, _export_names(ctx, True)):
        return {"CANCELLED"}
    prev = props.active_level
    times = _file_times()
    navmesh, done, ranges = [], [], {}
    col = levels[0]
    try:
        for col in levels:
            props.active_level = col.name
            name = _lname(ctx)
            if not _check_name(op, name):
                return {"CANCELLED"}
            _export_glb(op, ctx, name)
            st = {}
            navmesh += write_level_files(name, ctx.scene, ctx.evaluated_depsgraph_get(), st, navmesh=False)
            done.append(name)
            # (the level's real actor count: its id range for entity.gc's nav-mesh cases)
            ranges[name] = (int(col.get("og_base_id", 10000)), st.get("aid_count", 4096))
        patch_entity_gc(navmesh, ctx.scene, ranges)  # every level's nav-meshes, not only the last one's
    except Exception as e:
        op.report({"ERROR"}, f"Export of {col.name} failed: {e}"); return {"CANCELLED"}
    finally:
        if prev in {c.name for c in levels}:
            props.active_level = prev
    log(f"[build] exported {len(done)} level(s): {', '.join(done)}")
    if not compile_after:
        op.report({"INFO"}, f"Exported {len(done)} levels (not compiled)")
        return {"FINISHED"}
    return _start_compile(op, ctx, times)


class _ForeignCheck:
    """invoke of the export operators: files of other .blends of the project (project_file.foreign_files) this
    export would overwrite / remove are listed in a dialog first ("Export anyway"); none: runs at once. (A plain
    mixin, like _BuildWatch.) Each operator declares its own hidden `foreign` (owner \t text, one per line): the
    mixin's (postponed, string) annotation wasn't registered on the operators."""

    def _names(self, ctx):
        """The levels this click exports."""
        return _export_names(ctx, _all_levels(ctx))

    def invoke(self, ctx, event):
        names = self._names(ctx)
        if _others_level(self, ctx, names):
            return {"CANCELLED"}
        from .. import project_file as _pf
        fn = getattr(_pf, "foreign_files", None)
        try:
            items = list(fn(ctx.scene, names)) if fn is not None else []
        except Exception as e:
            log(f"[project] other .blends' files not checked: {e}")
            items = []
        if not items:
            return self.execute(ctx)
        self.foreign = "\n".join(f"{o}\t{t}".replace("\n", " ") for o, t in items)
        return ctx.window_manager.invoke_props_dialog(self, width=520, title="Files of other .blends",
                                                      confirm_text="Export anyway")

    def draw(self, ctx):
        col = self.layout.column(align=True)
        col.alert = True
        for line in self.foreign.split("\n")[:12]:
            owner, _t, text = line.partition("\t")
            col.label(text=f"{owner}: {text}" if owner else text, icon="ERROR")
        n = len(self.foreign.split("\n"))
        if n > 12:
            col.label(text=f"... and {n - 12} more")
        sub = self.layout.row()
        sub.label(text="These are overwritten / removed by this export", icon="INFO")


class OG_OT_ExportBuild(_ForeignCheck, _BuildWatch, Operator):
    bl_idname = "og.export_build"
    bl_label  = "Export & Build"
    bl_description = "Export GLB, write all level files, compile with GOALC (All levels on: every level of the .blend)"
    foreign: bpy.props.StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    def execute(self, ctx):
        if _all_levels(ctx):
            return _export_all(self, ctx, True)
        name = _lname(ctx)
        if not _check_name(self, name):
            return {"CANCELLED"}
        if _busy(self):
            return {"CANCELLED"}
        if _others_level(self, ctx, [name]):
            return {"CANCELLED"}
        times = _file_times()
        if not _write_main(self, ctx, name, write_level_files, {}):
            return {"CANCELLED"}
        return _start_compile(self, ctx, times)


class OG_OT_ExportOnly(_ForeignCheck, Operator):
    bl_idname = "og.export_only"
    bl_label  = "Only Export"
    bl_description = ("Export the GLB and write all of this level's files, without compiling (All levels on: every "
                      "level of the .blend)")
    foreign: bpy.props.StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    def execute(self, ctx):
        if _all_levels(ctx):
            return _export_all(self, ctx, False)
        name = _lname(ctx)
        if not _check_name(self, name):
            return {"CANCELLED"}
        if _others_level(self, ctx, [name]):
            return {"CANCELLED"}
        try:
            _export_glb(self, ctx, name)
            write_level_files(name, ctx.scene, ctx.evaluated_depsgraph_get())
        except Exception as e:
            self.report({"ERROR"}, f"Export failed: {e}"); return {"CANCELLED"}
        self.report({"INFO"}, f"Exported {name} (not compiled)")
        return {"FINISHED"}


class OG_OT_ExportBuildAll(_ForeignCheck, _BuildWatch, Operator):
    bl_idname = "og.export_build_all"
    bl_label  = "Export & Compile All Levels"
    bl_description = "Export every level in this .blend, then compile once with GOALC"
    foreign: bpy.props.StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    # (kept for the search / scripts: the panel's Export & Compile with All levels on does the same)
    def _names(self, ctx):
        return _export_names(ctx, True)

    def execute(self, ctx):
        return _export_all(self, ctx, True)


class OG_OT_Play(Operator):
    """Launch the game.

    Reads scene.og_props.og_launch_checkpoint:
      "none"            → bare GK launch (debug mode). Navigate via debug menu.
      "<level>-<uid>"   → full flow: write startup.gc with (lt), relaunch
                          GOALC + GK, poll for *game-info* ready, send
                          (start 'play (get-continue-by-name *game-info* "<cp>")).
                          The continue-point has :lev0 baked in so this
                          single (start) call loads the level AND spawns Jak.
    """
    bl_idname      = "og.play"
    bl_label       = "Launch Game"
    bl_description = "Launch GK. If a continue-point is selected in the dropdown, also load the level and spawn there."
    _timer = None

    def execute(self, ctx):
        if compile_running():
            # wait for the compile; clicking again cancels the wait
            LAUNCH["pending"] = not LAUNCH["pending"]
            redraw(ctx)
            self.report({"INFO"}, "The game will launch once the compile is done" if LAUNCH["pending"]
                        else "Launch after the compile cancelled")
            return {"FINISHED"}
        cp = getattr(ctx.scene.og_props, "og_launch_checkpoint", "none")
        from ..build import BOOT
        BOOT["mode"] = ctx.scene.og_props.og_boot_mode
        BOOT["console"] = bool(getattr(ctx.scene.og_props, "og_boot_console", False))

        # Bare-launch path: synchronous, no GOALC (the debugger mode needs it:
        # it goes through _bg_play with no spawn)
        if BOOT["mode"] == "RETAIL" or (cp == "none" and BOOT["mode"] != "DEBUGGER"):
            kill_gk()
            ok, msg = launch_gk()
            if not ok:
                self.report({"ERROR"}, msg); return {"CANCELLED"}
            if BOOT["mode"] == "RETAIL":
                self.report({"INFO"}, "Game launched in retail mode (no listener, so no spawn: Level > Project "
                                      "Settings > Retail Boot Checkpoint starts it in your level)")
            else:
                self.report({"INFO"}, "Game launched in debug mode — select your level manually")
            return {"FINISHED"}

        # Spawn-at-checkpoint path: modal, runs _bg_play in a background thread.
        # Guard against double-click while a launch is already in flight —
        # without this, a second click during the cold-start window queues
        # another (start) that re-loads the level after the first one fires.
        if _PLAY_STATE.get("done") is False and _PLAY_STATE.get("status"):
            self.report({"INFO"}, "Launch already in progress — please wait")
            return {"CANCELLED"}

        name = _lname(ctx)
        if cp != "none":
            if not name:
                self.report({"ERROR"}, "Enter a level name first"); return {"CANCELLED"}
            if len(name) > 10:
                self.report({"ERROR"}, f"Level name '{name}' is {len(name)} chars — max 10"); return {"CANCELLED"}
        _PLAY_STATE.clear()
        _PLAY_STATE.update({"done":False,"error":None,"status":"Starting..."})
        # Read tunables from properties (settable in Developer Tools).
        props = ctx.scene.og_props
        boot_wait = float(getattr(props, "og_launch_boot_wait", 4.0))
        listener_wait = float(getattr(props, "og_launch_listener_wait", 1.0))
        threading.Thread(
            target=_bg_play,
            args=(name, cp, boot_wait, listener_wait, _booted_cp(ctx)),
            daemon=True,
        ).start()
        wm = ctx.window_manager
        self._timer = wm.event_timer_add(0.5, window=ctx.window)
        wm.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, ctx, event):
        if event.type == "TIMER":
            ctx.workspace.status_text_set("OpenGOAL: " + _PLAY_STATE.get("status","..."))
            if _PLAY_STATE.get("done"):
                ctx.window_manager.event_timer_remove(self._timer)
                ctx.workspace.status_text_set(None)
                if _PLAY_STATE.get("error"):
                    self.report({"ERROR"}, _PLAY_STATE["error"]); return {"CANCELLED"}
                self.report({"INFO"}, "Game launched!")
                return {"FINISHED"}
        return {"PASS_THROUGH"}

    def cancel(self, ctx):
        ctx.window_manager.event_timer_remove(self._timer)
        ctx.workspace.status_text_set(None)

class OG_OT_OpenFolder(Operator):
    """Open a folder in the system file explorer."""
    bl_idname  = "og.open_folder"
    bl_label   = "Open Folder"
    bl_description = "Open folder in system file explorer"

    folder: bpy.props.StringProperty()

    def execute(self, ctx):
        p = Path(self.folder)
        if not p.exists():
            try:
                p.mkdir(parents=True, exist_ok=True)
            except Exception:
                self.report({"WARNING"}, f"Folder not found: {p}")
                return {"CANCELLED"}
        try:
            if os.name == "nt":
                os.startfile(str(p))
            elif os.uname().sysname == "Darwin":
                subprocess.Popen(["open", str(p)])
            else:
                subprocess.Popen(["xdg-open", str(p)])
        except Exception as e:
            self.report({"ERROR"}, f"Could not open folder: {e}")
            return {"CANCELLED"}
        return {"FINISHED"}

class OG_OT_OpenFile(Operator):
    """Open a specific file in the default system editor."""
    bl_idname  = "og.open_file"
    bl_label   = "Open File"
    bl_description = "Open file in default editor"

    filepath: bpy.props.StringProperty()

    def execute(self, ctx):
        p = Path(self.filepath)
        if not p.exists():
            self.report({"WARNING"}, f"File not found: {p}")
            return {"CANCELLED"}
        try:
            if os.name == "nt":
                os.startfile(str(p))
            elif os.uname().sysname == "Darwin":
                subprocess.Popen(["open", str(p)])
            else:
                subprocess.Popen(["xdg-open", str(p)])
        except Exception as e:
            self.report({"ERROR"}, f"Could not open file: {e}")
            return {"CANCELLED"}
        return {"FINISHED"}

class OG_OT_ExportBuildPlay(_ForeignCheck, Operator):
    bl_idname      = "og.export_build_play"
    bl_label       = "Export, Build & Play"
    bl_description = "Export GLB, write level files, compile with GOALC, then launch the game"
    foreign: bpy.props.StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    _timer = None

    def _names(self, ctx):
        return _export_names(ctx, False)       # (the active level only)

    def execute(self, ctx):
        name = _lname(ctx)
        if not _check_name(self, name):
            return {"CANCELLED"}
        if _busy(self):
            return {"CANCELLED"}
        if _others_level(self, ctx, [name]):
            return {"CANCELLED"}
        times = _file_times()
        if not _write_main(self, ctx, name, write_level_files, {}):
            return {"CANCELLED"}
        _BUILD_PLAY_STATE.clear()
        _BUILD_PLAY_STATE.update({"done": False, "status": "Starting...", "error": None, "ok": False})
        from ..build import BOOT
        props = ctx.scene.og_props
        BOOT["mode"] = props.og_boot_mode
        BOOT["console"] = bool(getattr(props, "og_boot_console", False))
        # the Spawn dropdown's checkpoint (none: the level's start)
        cp = getattr(props, "og_launch_checkpoint", "none")
        spawn = cp if cp and cp != "none" else f"{name}-start"
        threading.Thread(target=_bg_build_and_play,
                         args=(name, times, _boot_cp(ctx, spawn), float(getattr(props, "og_launch_boot_wait", 4.0)),
                               float(getattr(props, "og_launch_listener_wait", 1.0)), spawn),
                         daemon=True).start()
        wm = ctx.window_manager
        self._timer = wm.event_timer_add(0.5, window=ctx.window)
        wm.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, ctx, event):
        if event.type == "ESC" and event.value == "PRESS" and compile_running():   # stop waiting for the compile
            from ..build import BUILD_CANCEL
            BUILD_CANCEL["flag"] = True
            return {"RUNNING_MODAL"}
        if event.type == "TIMER":
            ctx.workspace.status_text_set("OpenGOAL: " + _BUILD_PLAY_STATE.get("status", "Working..."))
            if _BUILD_PLAY_STATE.get("done"):
                ctx.window_manager.event_timer_remove(self._timer)
                ctx.workspace.status_text_set(None)
                if _BUILD_PLAY_STATE.get("error"):
                    self.report({"ERROR"}, _BUILD_PLAY_STATE["error"])
                    return {"CANCELLED"}
                self.report({"INFO"}, "Build & launch complete!")
                return {"FINISHED"}
        return {"PASS_THROUGH"}

    def cancel(self, ctx):
        if self._timer is not None:
            ctx.window_manager.event_timer_remove(self._timer)
        ctx.workspace.status_text_set(None)

def _bakeable_meshes(objects):
    """Return the subset of `objects` that can actually receive a vertex-color bake.

    Filters out:
      • non-MESH types (lights, curves, empties, etc.)
      • mesh objects whose data block has zero polygons (empty placeholder
        meshes — common when users add dummy/marker meshes to the scene)

    Used by both OG_OT_BakeLighting and the Lighting panel so the displayed
    count and the actual bake target list stay in sync.
    """
    return [o for o in objects
            if o.type == "MESH"
            and o.data is not None
            and len(o.data.polygons) > 0]


class OG_OT_BakeLighting(Operator):
    """Bake Cycles lighting to vertex colors on each selected mesh object."""
    bl_idname      = "og.bake_lighting"
    bl_label       = "Bake Lighting"
    bl_description = "Bake Cycles lighting to vertex colors on each selected mesh object"

    actors: bpy.props.BoolProperty(options={"HIDDEN"})   # (the custom actors' models, with their bake settings)

    def execute(self, ctx):
        scene   = ctx.scene
        props   = scene.og_props
        samples = props.lightbake_samples

        # Filter selection to mesh objects with actual geometry.
        # Non-meshes (lights, empties, curves) and zero-polygon "empty" meshes
        # are silently skipped so users can do a quick Select-All -> Bake
        # without having to manually deselect non-bakeable items.
        sel = list(ctx.selected_objects)
        targets = _bakeable_meshes(sel)
        if self.actors:
            from ..custom_actors import actor_model_meshes, root_collection
            mine = set(actor_model_meshes(scene))
            targets = [o for o in targets if o in mine]
            if root_collection(scene) is None:
                self.report({"ERROR"}, "No custom actors"); return {"CANCELLED"}
        if not targets:
            self.report({"ERROR"}, "No bakeable meshes selected (nothing with polygons)")
            return {"CANCELLED"}
        skipped = len(sel) - len(targets)

        # Configure Cycles for the bake. We deliberately don't restore
        # these afterwards — the bake runs asynchronously as a modal job
        # (see INVOKE_DEFAULT below), so the execute method returns before
        # baking finishes. Restoring on exit would yank the render engine
        # out from under the in-flight job.
        scene.render.engine  = "CYCLES"
        scene.cycles.samples = samples

        # Deselect non-bakeable items first so the bake jobs never see them,
        # and make sure the active object is a bakeable mesh (Blender needs it).
        for o in sel:
            if o not in targets:
                o.select_set(False)
        if ctx.view_layer.objects.active not in targets:
            ctx.view_layer.objects.active = targets[0]

        # bake.py: light pass (+ emit pass), then the level's bake options
        # (emit blend, curve, blur). One Blender bake job per pass.
        from .. import bake as _bake
        from ..collections import _active_level_col
        if _bake.busy():
            self.report({"WARNING"}, "A bake is still running"); return {"CANCELLED"}
        if self.actors:
            from ..custom_actors import root_collection
            settings_col = root_collection(scene)
        else:
            settings_col = _active_level_col(scene)
        passes = _bake.start(targets, settings_col, blocking=bpy.app.background)
        modal = _bake.busy() and not bpy.app.background
        if not passes:
            self.report({"WARNING"}, ctx.window_manager.og_bake_status or "Bake didn't start")
            return {"CANCELLED"}

        names = ", ".join(o.name for o in targets)
        msg = f"Baking {len(targets)} mesh(es) ({' + '.join(passes)}"
        if any(p.startswith("emit") for p in passes):
            msg += f", emit on {len(_bake._JOB.get('emit_objs', []))}"
        msg += ")"
        if skipped:
            msg += f" (skipped {skipped} non-mesh / empty)"
        msg += f": {names}"
        self.report({"INFO"}, msg)
        if modal:
            # the next passes + post-processing run from this operator (modal,
            # timer events): Blender always allows data changes here
            wm = ctx.window_manager
            self._timer = wm.event_timer_add(0.5, window=ctx.window)
            wm.modal_handler_add(self)
            return {"RUNNING_MODAL"}
        return {"FINISHED"}

    def modal(self, ctx, event):
        if event.type == "TIMER":
            from .. import bake as _bake
            try:
                more = _bake.step()
            except Exception as e:
                import traceback
                log("bake: " + traceback.format_exc())
                _bake._JOB.clear()
                _bake._status(f"Bake error: {e}")
                more = False
            if not more:
                ctx.window_manager.event_timer_remove(self._timer)
                st = getattr(ctx.window_manager, "og_bake_status", "")
                self.report({"ERROR"} if st.startswith("Bake error") else {"INFO"}, st or "Bake finished")
                return {"FINISHED"}
        return {"PASS_THROUGH"}

    def cancel(self, ctx):
        if getattr(self, "_timer", None):
            ctx.window_manager.event_timer_remove(self._timer)


# ─── Classes to register ───────────────────────────────────────────────────
CLASSES = (
    OG_OT_ExportBuild,
    OG_OT_ExportOnly,
    OG_OT_ExportBuildAll,
    OG_OT_Play,
    OG_OT_OpenFolder,
    OG_OT_OpenFile,
    OG_OT_ExportBuildPlay,
    OG_OT_BakeLighting,
)
