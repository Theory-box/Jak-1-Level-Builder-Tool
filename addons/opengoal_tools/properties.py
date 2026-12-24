# ---------------------------------------------------------------------------
# properties.py — OpenGOAL Level Tools
# Blender PropertyGroups, AddonPreferences, and UILists.
# ---------------------------------------------------------------------------

from .data import keep_items
from .collections import clean_level_name, level_name
import bpy
from bpy.props import (StringProperty, BoolProperty, IntProperty,
                       EnumProperty, PointerProperty, FloatProperty,
                       FloatVectorProperty, CollectionProperty)
from bpy.types import Panel, Operator, PropertyGroup, AddonPreferences
from .data import (
    ENTITY_ENUM_ITEMS, CRATE_ITEMS, LUMP_TYPE_ITEMS, AGGRO_EVENT_ENUM_ITEMS, ALL_SFX_ITEMS, LEVEL_BANKS,
    MOOD_LEVELS, _music_flava_items_cb, TEXTURE_SOURCE_ITEMS, SKY_SOURCE_ITEMS, TPAGE_FILTER_ITEMS,
    _enemy_enum_cb, _interactive_enum_cb, _npc_enum_cb, _pickup_enum_cb, _platform_enum_cb,
    _spawn_variant_cb, _spawn_variant_sub_cb, _obstacle_enum_cb, _buttondoor_enum_cb, _visuals_enum_cb,
    _search_results_cb, _parse_lump_row,
)
from .collections import (
    _all_level_collections,
    _active_level_items, _on_active_level_changed,
    _get_death_plane, _set_death_plane,
    _get_level_name_live, _set_level_name_live,
    _get_base_id_live, _set_base_id_live,
    _get_level_index_live, _set_level_index_live,
    _get_vis_nick_live, _set_vis_nick_live,
    _get_include_enabled_live, _set_include_enabled_live,
    _get_include_text_live, _set_include_text_live,
    _on_mood_changed, _get_sky_source_live, _set_sky_source_live,
    _get_texture_source_live, _set_texture_source_live,
    _get_actor_name_nick_live, _set_actor_name_nick_live,
    _on_fog_override_changed,
)

# ---------------------------------------------------------------------------
# Checkpoint (continue-point) level/display settings
#   feature/load-boundaries-checkpoints
# ---------------------------------------------------------------------------
# Every SPAWN_/CHECKPOINT_ empty exports as a continue-point. lev0/lev1 are the
# (up to two) levels the engine keeps resident when the player respawns here;
# disp0/disp1 control whether each is displayed. On death the respawn is a
# teleport that bypasses load boundaries entirely, so it relies solely on these
# values to reconstruct the resident-level set.
# The level enums below are the old pickers: kept registered (older files and
# scripts), no longer drawn; the text fields og_cp_level0 ... (level_pick.py)
# read them until set.

CP_DISP_ITEMS = [
    ("display", "Display",         "Loaded and rendered"),
    ("special", "Special",         "Special display mode"),
    ("off",     "Off (load only)", "Resident in memory but not displayed"),
]

def _cp_level_items_base(context):
    """All project levels as (lname, lname, desc) tuples for the pickers."""
    items = []
    scene = context.scene if context else None
    if scene is not None:
        for col in _all_level_collections(scene):
            lname = level_name(col)
            if lname:
                items.append((lname, lname, f"Keep level '{lname}' resident"))
    return items

@keep_items
def _cp_lev0_items(self, context):
    # Slot 0 always names a level; defaults to the checkpoint's own level.
    return [("self", "(This level)", "The level this checkpoint belongs to")] \
        + _cp_level_items_base(context) \
        + [("custom", "Custom\u2026", "Type a level name below")]

@keep_items
def _cp_lev1_items(self, context):
    # Slot 1 is optional (e.g. an adjacent custom level streamed alongside).
    return [("none", "(None)", "No second resident level")] \
        + _cp_level_items_base(context) \
        + [("custom", "Custom\u2026", "Type a level name below")]


# ---------------------------------------------------------------------------
# Load boundary commands (Task 2)
# ---------------------------------------------------------------------------
LB_CMD_ITEMS = [
    ("none",      "(None)",      "No command in this direction"),
    ("load",      "Load",        "Load level(s) — lev0 (+ optional lev1)"),
    ("display",   "Display",     "Display lev0 in the chosen mode"),
    ("vis",       "Vis",         "Set vis nickname (Name field = nick)"),
    ("force-vis", "Force Vis",   "Force-load vis data for lev0"),
    ("checkpt",   "Checkpoint",  "Set the continue point (Name field = continue-name)"),
]

LB_DISP_ITEMS = [
    ("display",         "Display",          "Display immediately"),
    ("display-no-wait", "Display (no wait)", "Display without waiting for load"),
    ("off",             "Off",              "Stop displaying (#f)"),
]

@keep_items
def _lb_level_items(self, context):
    # Boundary command level args: none / this level / any project level.
    return [("none", "(None)", "No level (#f)"),
            ("self", "(This level)", "The level this boundary belongs to")] \
        + _cp_level_items_base(context) \
        + [("custom", "Custom\u2026", "Type a level name below (e.g. a vanilla level)")]

def _on_root_path_changed(self, context):
    """Scan the new root once (result cached for the panel) and auto-pick an
    exe + data folder if none is picked yet — e.g. a dev clone picked as the
    root selects itself as data and out/build/Release/bin as exe."""
    from pathlib import Path
    from . import paths_core as _pc
    raw = _pc.strip(self.og_root_path)
    if not raw or not Path(raw).exists():
        return
    root = Path(raw)
    exe_folders, data_folders = _pc.cached_scan(root, refresh=True)
    _pc.auto_select(self, root, exe_folders, data_folders, only_if_empty=True)


def _on_db_override_changed(self, context):
    # db.py loads before the preferences exist, so it reads the override from
    # a settings file — keep that file in sync with this field.
    from . import db as _db
    _db.write_settings(db_override_path=self.db_override_path.strip())


def draw_db_status(layout):
    """'In use: <path> (source)' + any override error. Shared by Preferences
    and Developer Tools > Project Folders."""
    from . import db as _db
    sub = layout.column(); sub.scale_y = 0.8
    src = {"blend": "this .blend", "preferences": "preferences override",
           "bundled": "bundled"}.get(_db.DB_SOURCE, _db.DB_SOURCE)
    sub.label(text=f"In use ({src}): {_db.DB_PATH}",
              icon="CHECKMARK" if not _db.DB_OVERRIDE_ERROR else "ERROR")
    if _db.DB_OVERRIDE_ERROR:
        sub.label(text=_db.DB_OVERRIDE_ERROR, icon="ERROR")
    draw_additions_status(sub)


def draw_additions_status(layout, setting=None):
    """Database additions (Level > Project Settings): the file merged, what it changed, its problems."""
    from . import db as _db
    if _db.ADDITIONS_PATH is not None:
        layout.label(text=f"+ additions {_db.ADDITIONS_PATH.name}: {_db.ADDITIONS_SUMMARY or 'nothing merged'}",
                     icon="CHECKMARK" if not _db.ADDITIONS_ERRORS else "ERROR")
        for e in _db.ADDITIONS_ERRORS[:6]:
            r = layout.row(); r.alert = True
            r.label(text=e, icon="BLANK1")
        if len(_db.ADDITIONS_ERRORS) > 6:
            layout.label(text=f"... {len(_db.ADDITIONS_ERRORS) - 6} more (console)", icon="BLANK1")
    if setting is not None and str(setting or "") != str(_db.ADDITIONS_PATH or ""):
        layout.label(text="Not merged yet: Reload Database" if setting else "Additions removed: Reload Database",
                     icon="INFO")


# --- OGPreferences ---
def _version_override_changed(self, ctx):
    from .versions import clear_cache
    clear_cache()


class OGPreferences(AddonPreferences):
    bl_idname = "opengoal_tools"


    # ── Auto-detect fields ────────────────────────────────────────────────────
    og_root_path: StringProperty(
        name="OpenGOAL Root",
        description=(
            "Parent folder of your OpenGOAL install — the one whose subfolders contain "
            "gk / goalc. E.g. if your exe is at .../OpenGOAL/jak1/v0.2.29/gk.exe, "
            "point this at .../OpenGOAL/jak1/"
        ),
        subtype="DIR_PATH",
        default="",
        update=_on_root_path_changed,
    )
    og_active_version: StringProperty(
        name="Active Version",
        description="Relative path from root to the folder containing gk/goalc",
        default="",
    )
    og_active_data: StringProperty(
        name="Active Data Folder",
        description="Relative path from root to the folder containing goal_src or data/goal_src",
        default="",
    )
    show_manual_paths: BoolProperty(
        name="Manual path overrides (advanced)",
        default=False,
    )
    # versions.py: use this instead of the detected OpenGOAL (features follow it)
    version_override: EnumProperty(
        name="OpenGOAL version",
        items=[("AUTO", "Detected", "Use the detected OpenGOAL"),
               ("release", "Release", "A release (launcher / zip) of the version below"),
               ("jak-project", "jak-project dev", "An up to date jak-project dev build"),
               ("mod-base", "mod-base dev", "An up to date mod-base dev build")],
        default="AUTO",
        description="Overwrite the detected OpenGOAL version (when the detection is wrong for your setup)",
        update=_version_override_changed,
    )
    version_override_release: StringProperty(
        name="Release", default="0.3.8",
        description="Release version used when the override is Release (e.g. 0.3.8)",
        update=_version_override_changed,
    )

    # ── Manual overrides ──────────────────────────────────────────────────────
    exe_path: StringProperty(
        name="EXE folder (override)",
        description="Override: folder containing gk / goalc. Leave blank to use auto-detected version.",
        subtype="DIR_PATH",
        default="",
    )
    data_path: StringProperty(
        name="Data folder (override)",
        description=(
            "Override: release build = parent of data/, dev build = repository root. "
            "Leave blank to use auto-detected data folder."
        ),
        subtype="DIR_PATH",
        default="",
    )
    decompiler_path: StringProperty(
        name="Decompiler output (override)",
        description=(
            "Override: path to decompiler_out/jak1/. "
            "Leave blank to auto-detect from the active data folder."
        ),
        subtype="DIR_PATH",
        default="",
    )
    custom_code_path: StringProperty(
        name="Custom code folder", subtype="DIR_PATH", default="",
        description="A folder of your own edited-actor .gc files (__TYPE__ for the type name, "
                    "';; edits: <etype>' for the actors they're for); picked in an actor's GOAL Code")
    db_override_path: StringProperty(
        name="Database override",
        description=(
            "A .jsonc that replaces the bundled jak1_game_database.jsonc — edit a copy "
            "without touching or reinstalling the addon. Click Reload Database after changing it"
        ),
        subtype="FILE_PATH",
        default="",
        update=_on_db_override_changed,
    )
    preview_models: BoolProperty(
        name="Preview Models",
        description="Automatically show the enemy's game model as a viewport stand-in when spawning",
        default=True,
    )
    select_via_preview: BoolProperty(
        name="Select actors by their preview model",
        description=("Clicking (or box-selecting) an actor's preview model selects the actor instead. "
                     "Turn off to select preview meshes themselves"),
        default=True,
        update=lambda self, ctx: __import__(__package__ + ".model_preview", fromlist=["x"]).set_previews_selectable(self.select_via_preview),
    )
    glb_colors_all_exports: BoolProperty(
        name="8-bit colours in every glTF export",
        description=("Level exports always write vertex colours as 8-bit (what the game keeps) and leave out COLOR_0 "
                     "when all 8 time of day layers are there. On: also glTF exports made by hand (File > Export > "
                     "glTF), e.g. a level not set up with the addon yet"),
        default=False,
    )
    snap_skip_own_preview: BoolProperty(
        name="Skip own preview with Ctrl snapping too",
        description=("Snapping never snaps a moved actor onto its own preview (other actors' previews still can; "
                     "Blender's snapping option Exclude Non-Selectable is turned on). On: also when snapping with Ctrl "
                     "(the snapping toggle off). Off: only while the snapping toggle is on, and clicking actors is "
                     "faster in very big files (each change makes Blender rebuild the whole scene). "
                     "Needs 'Select actors by their preview model'"),
        default=True,
    )
    auto_connect_spawn: BoolProperty(
        name="Connect spawned actors to the selection",
        description=("When spawning an actor, link what was selected: curves become its path, a nav-mesh "
                     "(or an actor that has one) its nav-mesh, a VOL_ volume its volume"),
        default=True,
    )
    confirm_delete_helpers: BoolProperty(
        name="Ask before deleting linked helpers",
        description=("The bin button next to a linked path, position empty, nav-sphere or nav-mesh unlinks it and "
                     "deletes the object. On: it asks first"),
        default=True,
    )

    def draw(self, ctx):
        import sys
        from pathlib import Path
        layout = self.layout

        # ── Root path + scan button ───────────────────────────────────────────
        row = layout.row(align=True)
        row.prop(self, "og_root_path", text="OpenGOAL Root")
        row.operator("og.scan_paths", text="Find Files", icon="VIEWZOOM")

        if not self.og_root_path.strip():
            layout.separator()
            layout.prop(self, "preview_models")
            layout.prop(self, "select_via_preview")
            layout.prop(self, "snap_skip_own_preview")
            layout.prop(self, "auto_connect_spawn")
            layout.prop(self, "confirm_delete_helpers")
            layout.prop(self, "glb_colors_all_exports")
            # Advanced — always last, and doesn't need any folder set.
            layout.separator()
            self._draw_database(layout)
            return

        root    = Path(self.og_root_path.strip().rstrip("\\/"))
        exe_ext = ".exe" if sys.platform == "win32" else ""

        # Cached: scanned once per root (or on Find Files), never per redraw —
        # walking the install tree on every draw made this panel lag.
        from . import paths_core as _pc
        exe_folders, data_folders = _pc.cached_scan(root)

        def _rel(p: Path) -> str:
            return _pc.rel_to(root, p)

        # ── EXE picker ────────────────────────────────────────────────────────
        box = layout.box()
        box.label(text="Executables (gk + goalc):", icon="PLAY")
        if exe_folders:
            for d in exe_folders:
                rel       = _rel(d)
                is_active = (rel == self.og_active_version)
                row = box.row(align=True)
                op  = row.operator("og.set_version_field", text=rel,
                                   icon="CHECKMARK" if is_active else "RADIOBUT_OFF",
                                   emboss=is_active)
                op.field = "og_active_version"
                op.value = rel
        elif root.exists():
            box.label(text="None found — click Find Files or use overrides below", icon="ERROR")
        else:
            box.label(text="Root folder not found", icon="ERROR")

        # ── Data folder picker ────────────────────────────────────────────────
        box2 = layout.box()
        box2.label(text="Game source / data folder:", icon="FILE_FOLDER")
        if data_folders:
            for d in data_folders:
                rel       = _rel(d)
                is_active = (rel == self.og_active_data)
                row = box2.row(align=True)
                op  = row.operator("og.set_version_field", text=rel,
                                   icon="CHECKMARK" if is_active else "RADIOBUT_OFF",
                                   emboss=is_active)
                op.field = "og_active_data"
                op.value = rel
        elif root.exists():
            box2.label(text="None found — click Find Files or use overrides below", icon="ERROR")

        # ── Status summary ────────────────────────────────────────────────────
        if self.og_active_version or self.og_active_data or self.exe_path.strip() or self.data_path.strip():
            sbox = layout.box()
            sbox.scale_y = 0.8
            if self.og_active_version:
                vp = root / self.og_active_version
                ok = (vp / f"gk{exe_ext}").exists() and (vp / f"goalc{exe_ext}").exists()
                sbox.label(text=f"EXE: {self.og_active_version}",
                           icon="CHECKMARK" if ok else "ERROR")
            elif self.exe_path.strip():
                sbox.label(text="EXE: manual override", icon="CHECKMARK")
            if self.og_active_data or self.data_path.strip():
                try:
                    from .build import _data, _decompiler_path
                    dp     = _data()
                    decomp = _decompiler_path()
                    is_dev = (dp / "goal_src" / "jak1").exists()
                    layout_txt = "dev" if is_dev else "release"
                    sbox.label(
                        text=f"Data: {self.og_active_data or 'manual'} ({layout_txt} layout)",
                        icon="CHECKMARK" if dp.exists() else "ERROR",
                    )
                    sbox.label(
                        text=f"Decompiler: {decomp}",
                        icon="CHECKMARK" if decomp.exists() else "INFO",
                    )
                except Exception:
                    pass

        # ── Manual overrides (collapsible) ────────────────────────────────────
        layout.separator()
        row = layout.row()
        row.prop(self, "show_manual_paths",
                 icon="TRIA_DOWN" if self.show_manual_paths else "TRIA_RIGHT",
                 emboss=False)
        if self.show_manual_paths:
            col = layout.column()
            col.label(text="EXE folder (overrides auto-detected version):")
            col.prop(self, "exe_path", text="")
            col.separator()
            col.label(text="Data folder (release: parent of data/  |  dev: repo root):")
            col.prop(self, "data_path", text="")
            if self.data_path.strip():
                r = Path(self.data_path.strip().rstrip("\\/"))
                b = col.box(); b.scale_y = 0.75
                if (r / "goal_src" / "jak1").exists():
                    b.label(text="Dev layout detected", icon="CHECKMARK")
                elif (r / "data" / "goal_src" / "jak1").exists():
                    b.label(text=f"Release layout detected — using: {r / 'data'}", icon="CHECKMARK")
                else:
                    b.label(text="goal_src/jak1/ not found — check path", icon="ERROR")
            col.separator()
            col.label(text="Decompiler output (leave blank to auto-detect):")
            col.prop(self, "decompiler_path", text="")
            col.separator()
            col.label(text="Custom code folder (edited actors):")
            col.prop(self, "custom_code_path", text="")

        layout.separator()
        layout.prop(self, "preview_models")
        layout.prop(self, "select_via_preview")
        layout.prop(self, "snap_skip_own_preview")
        layout.prop(self, "auto_connect_spawn")
        layout.prop(self, "confirm_delete_helpers")
        layout.prop(self, "glb_colors_all_exports")

        # Advanced — always last.
        layout.separator()
        self._draw_database(layout)

    def _draw_database(self, layout):
        from . import db as _db
        box = layout.box()
        box.label(text="Game database", icon="FILE_TEXT")
        row = box.row(align=True)
        row.prop(self, "db_override_path", text="Override")
        row.operator("og.reload_database", text="Reload Database", icon="FILE_REFRESH")
        draw_db_status(box)
        layout.separator()



# --- Level sound / music banks (live on the active level collection) ---
_BANK_IDS = [b[0] for b in LEVEL_BANKS]


def _bank_live(key):
    """(get, set) for a bank EnumProperty stored as the level collection's
    custom property `key` (og_music_bank, og_sound_bank_1/2)."""
    def get(self):
        from .collections import _active_level_col
        col = _active_level_col(bpy.context.scene) if bpy.context else None
        v = str(col.get(key, "none") or "none") if col is not None else "none"
        return _BANK_IDS.index(v) if v in _BANK_IDS else (_BANK_IDS.index("none") if "none" in _BANK_IDS else 0)

    def set(self, i):
        from .collections import _active_level_col
        col = _active_level_col(bpy.context.scene) if bpy.context else None
        if col is not None and 0 <= i < len(_BANK_IDS):
            col[key] = _BANK_IDS[i]
    return get, set


# --- Launch checkpoint dropdown ---
@keep_items
def _launch_checkpoint_items(self, context):
    """Items for the og.play launch dropdown.

    Always offers "(none)" — bare GK launch, navigate manually. Then lists
    every checkpoint of the active level as a continue point the launcher
    can spawn at directly ("<level>-<name>", as _make_continues writes it
    into level-info.gc). Only existing checkpoints are listed.
    """
    from .collections import _active_level_col, _recursive_col_objects
    items = [("none", "(None — bare launch)", "Launch GK only; navigate via debug menu")]

    scene = context.scene if context else bpy.context.scene
    col = _active_level_col(scene) if scene else None
    if col is None:
        return items

    level_name = clean_level_name(col.get("og_level_name", ""))
    if not level_name:
        return items

    seen_uids = set()
    spawn_uids = []
    for o in _recursive_col_objects(col, exclude_no_export=True):
        if o.type != "EMPTY" or o.name.endswith("_CAM"):
            continue
        from .collections import spawn_uid
        uid = spawn_uid(o)
        if uid is None:
            continue
        if uid in seen_uids:
            continue
        seen_uids.add(uid)
        spawn_uids.append(uid)

    # only the level's own checkpoints ("start" first)
    for uid in sorted(spawn_uids, key=lambda u: (u != "start", u)):
        cp_name = f"{level_name}-{uid}"
        items.append((cp_name, cp_name, f"Spawn at continue-point {cp_name}"))
    return items


# ---------------------------------------------------------------------------
# Spawn picker — backing PropertyGroups
# ---------------------------------------------------------------------------

def _shared_code_get():
    """Add-on shared code in GAME.CGO: the project's setting (export/shared_code.py)."""
    try:
        from .export.shared_code import enabled
        return enabled()
    except Exception:
        return True


def _shared_code_set(v):
    from .export.paths import log
    try:
        from .export.shared_code import set_enabled
        set_enabled(v)
    except Exception as e:
        log(f"[shared code] setting not changed: {e}")


def _eol_get():
    """Build Settings > Line endings: the project's setting (export/fileio.py), as the enum's index."""
    try:
        from .export.fileio import eol_setting, EOL_MODES
        return EOL_MODES.index(eol_setting())
    except Exception:
        return 0


def _eol_set(v):
    from .export.paths import log
    try:
        from .export.fileio import set_eol_setting, EOL_MODES
        set_eol_setting(EOL_MODES[v])
    except Exception as e:
        log(f"[line endings] setting not changed: {e}")


class OGSpawnListRow(PropertyGroup):
    """One row in the unified spawn picker UIList.

    Stores just a spawn_id — the full SpawnItem metadata is looked up in
    spawn_items.SPAWN_INDEX. The collection is populated once at addon
    register (and per scene-load via a handler) from build_spawn_index().
    """
    spawn_id: StringProperty(default="")


class OGSpawnFavorite(PropertyGroup):
    """One favorited spawn item. Stored as a per-file CollectionProperty
    on the scene so favorites live alongside the level data."""
    spawn_id: StringProperty(default="")


# --- OGProperties ---
class OGProperties(PropertyGroup):
    # Collection-based level selection
    active_level:   EnumProperty(name="Active Level", items=_active_level_items,
                                 update=_on_active_level_changed,
                                 description="Select which level collection is active")
    level_name:  StringProperty(name="Name", description="Lowercase with dashes (max 10 chars)", default="my-level",
                                get=_get_level_name_live, set=_set_level_name_live)
    # Launch dropdown: pick a continue-point to spawn at, or "none" for bare launch.
    og_launch_checkpoint: EnumProperty(
        name="Spawn",
        description="Pick a continue-point to spawn at after launch, or (None) to just launch GK",
        items=_launch_checkpoint_items,
    )
    og_auto_launch: BoolProperty(
        name="Auto", default=False,
        description="Launch the game (as Launch Game does) as soon as a compile has finished")
    og_all_levels: BoolProperty(
        name="All levels", default=False,
        description="Export & Compile and Only Export act on every level of this .blend")
    # (named for the removed Quick Level Export: kept, .blends store it)
    og_quick_no_glb: BoolProperty(
        name="No GLB", default=False,
        description="Every export (Export & Compile, Only Export, all levels too, Export, Build & Play) writes "
                    "the code / .jsonc only, not the levels' GLB (geometry): faster on big levels when only "
                    "actors / settings / code changed. A level with no GLB yet still gets one (warning)")
    # Entity Links > Connect all (slot option "connect", connect_neighbours.py)
    og_connect_max_dist: FloatProperty(
        name="Max distance", default=15.0, min=0.0, subtype="DISTANCE",
        description="Only neighbours closer than this are linked")
    og_connect_max: IntProperty(
        name="Max links", default=4, min=1, max=16,
        description="Links per actor (closest first)")
    og_modbase_spawn: BoolProperty(
        name="Boot into spawn (mod-base)",
        description="mod-base only: builds write the spawn into engine/mods/mod-settings.gc "
                    "(*debug-continue-point*) so the game boots straight there instead of teleporting Jak "
                    "after the boot. Not available on jak-project releases / dev clones",
        default=True,
    )
    camera_spawn_at: EnumProperty(
        name="Camera spawn", default="CURSOR_VIEW",
        items=[("CURSOR_VIEW", "3D cursor (aligned view)", "At the 3D cursor, facing the way the viewport looks"),
               ("CURSOR_DEFAULT", "3D cursor (default view)", "At the 3D cursor, rotation 0, 0, 0"),
               ("VIEWPORT", "Viewport view", "Where the viewport looks from: the camera sees what the viewport shows")],
        description="Where a new camera is placed")
    og_boot_mode: EnumProperty(
        name="Boot", default="DEBUG",
        items=[("DEBUG", "Debug Mode", "The game boots in debug mode (as before)"),
               ("DEBUGGER", "Debug Mode (attached debugger)",
                "The game waits, goalc attaches its debugger, then (test-play) boots it: a crash while booting "
                "stops in goalc's debugger (its console shows where)"),
               ("RETAIL", "Retail Mode", "The game boots without debug mode, to test it like players will. A retail "
                "game has no listener, so no spawn is sent: Level > Project Settings > Retail Boot Checkpoint "
                "starts it in your level")],
        description="How Launch Game / Build & Play start the game")
    og_boot_console: BoolProperty(
        name="Boot with console", default=False,
        description="Launch Game / Build & Play start the game with its console window shown (gk's log: "
                    "useful for debugging). Windows only: elsewhere gk's output goes to the terminal "
                    "Blender was started from")
    # Launch timing — exposed in Developer Tools for tuning per-machine.
    # See _bg_play in build.py for how these are used.
    og_launch_boot_wait: FloatProperty(
        name="GK Boot Wait (s)",
        description="Seconds to wait after launching GK before sending the first listener command. Bump up if Launch Game hangs at 'Waiting for version...' on cold start; the GOAL kernel needs this much time to be ready for listener protocol. Has no effect when GK is already running.",
        default=4.0, min=0.0, max=60.0, soft_min=1.0, soft_max=20.0,
    )
    og_launch_listener_wait: FloatProperty(
        name="Listener Settle (s)",
        description="Seconds to wait between sending (lt) and (start). Usually fine at 2s; bump if the spawn occasionally misses on cold start.",
        default=2.0, min=0.0, max=10.0, soft_min=0.5, soft_max=5.0,
    )
    # Project Folders — saved in this .blend, override the addon preferences
    # (see paths_core). Handy for several projects / after reinstalling.
    og_blend_paths_enabled: BoolProperty(
        name="Use this .blend's folders",
        description="Use the folders below (saved in this .blend) instead of the addon preferences. Empty fields fall back to the preferences",
        default=False,
    )
    og_blend_exe_path: StringProperty(
        name="EXE folder", subtype="DIR_PATH", default="",
        description="Folder containing gk / goalc for this project (dev clone: <repo>/out/build/Release/bin)",
    )
    og_blend_data_path: StringProperty(
        name="Data folder", subtype="DIR_PATH", default="",
        description="Release install: parent of data/. Dev clone: the repository root",
    )
    og_blend_decompiler_path: StringProperty(
        name="Decompiler output", subtype="DIR_PATH", default="",
        description="decompiler_out/jak1/ for this project. Blank = <data>/decompiler_out/jak1",
    )
    og_blend_code_path: StringProperty(
        name="Custom code folder", subtype="DIR_PATH", default="",
        description="Edited-actor .gc files for this project (GOAL Code > Code). Blank = preferences",
    )
    og_blend_db_override_path: StringProperty(
        name="Database override", subtype="FILE_PATH", default="",
        description="A .jsonc used instead of the game database while this .blend is open "
                    "(switched to automatically when the file is opened). Blank = preferences / bundled",
    )
    og_camera_system: EnumProperty(
        name="Camera system",
        items=[
            ("AUTO",    "Auto",     "Built-in camera entities when this OpenGOAL supports them (v0.3.4+), else the legacy camera actors"),
            ("BUILTIN", "Built-in", "Level .jsonc \"cameras\" (OpenGOAL v0.3.4+): pvol / cut-out volumes, flags, path cameras"),
            ("LEGACY",  "Legacy",   "camera-marker + camera-trigger actors (works on any OpenGOAL version)"),
        ],
        default="AUTO",
    )
    og_scale_export: EnumProperty(
        name="Scale export",
        items=[
            ("AUTO",      "Auto",              "As scale-override on mod-base (its entity.gc scales any actor with it), "
                                               "else only on supported actors"),
            ("SUPPORTED", "Supported actors",  "Only actors whose own code uses their scale get it (eco-door, citb-plat, "
                                               "orbit-plat, sharkey ...)"),
            ("OVERRIDE",  "As scale-override", "Supported actors get their scale, any other scaled actor a "
                                               "scale-override (mod-base scales them)"),
            ("ALL",       "Scale on all",      "Every scaled actor gets a scale (most of them ignore it)"),
        ],
        default="AUTO",
    )
    og_auto_switch_level: BoolProperty(
        name="Switch level on selection", default=False,
        description="Selecting an actor, checkpoint, load boundary, geometry ... of another level makes that "
                    "level the active one",
    )
    og_cam_show_flags: BoolProperty(name="Camera flags", default=False)
    og_navmesh_system: EnumProperty(
        name="Nav-mesh system",
        items=[("AID", "Current (entity.gc)", "Each linked actor gets its mesh by actor id in entity.gc (rebuilt every export)"),
               ("CUSTOM", "custom-nav (TFL)", "The Forgotten Lands' way: each level's meshes in <level>-nav.gc, actors pick one "
                                             "with a 'custom-nav' lump; entity.gc gets a fixed hook once")],
        default="AID",
        description="How nav-meshes are exported",
    )
    og_clean_renamed: BoolProperty(
        name="Clean renamed levels",
        description="When a level's name changed since its last export, the next export removes the old name's "
                    "files and build entries (and points this .blend's references at the new name)",
        default=True,
    )
    og_game_particles: EnumProperty(
        name="Game particles",
        items=[("FILES", "Include the game's -part files",
                "The level's .gd lists the game's whole particle files (-part.o) its part-spawners' / custom actors' "
                "game groups are in (the way it always was)"),
               ("COPY", "Copy only the used groups into the level",
                "The level's own part file (<level>-part.gc, loaded before its -obs) gets copies of just the game's "
                "groups it uses (named <level>-<group>, ids from the level's particle range): no -part.o for them, "
                "and no clash with the vanilla level loaded next to it. Custom actors with their code in their own "
                "file / always loaded, or their own code text, and Custom particles part-spawners keep their files "
                "(the default)")],
        default="COPY",
        description="How a level gets the game's particle groups its part-spawners / custom actors use",
    )
    og_ignore_game_gd: BoolProperty(
        name="Ignore game.gd files",
        description="Don't add code / art group files that are already in GAME.CGO (game.gd) to the level's .gd or .jsonc — they're always loaded. "
                    "The list: the database's (Defaults > game_gd_files) and the install's game.gd. Turn off to get the old behaviour",
        default=True,
    )
    og_shared_code_game: BoolProperty(
        name="Add-on shared code in GAME.CGO",
        description=("The add-on's shared code files (lt-actor-light, lt-light-switch, lt-camera-animation, "
                     "lt-pov-play, lt-part-spawner-rot, edited actors placed shared) go in GAME.CGO (always loaded) "
                     "instead of in the DGO of every level using them: two levels loaded together can't free each "
                     "other's copy. Only files whose dependencies are in GAME.CGO (an edited actor deriving from a "
                     "level's code stays in the levels). For the whole project (og-project.jsonc: every .blend of "
                     "the install); the levels' .gd follow at once. GAME.CGO changes: restart the game after the "
                     "compile. On by default (older projects too: their levels' .gd are fixed at the next "
                     "export). Off: each level's DGO lists them"),
        get=lambda self: _shared_code_get(),
        set=lambda self, v: _shared_code_set(v),
    )
    og_line_endings: EnumProperty(
        name="Line endings",
        items=[("AUTO", "Auto", "Like the install's own files: its goal_src/jak1/game.gp's line endings (a git "
                                "checkout of jak-project / mod-base on Windows is CRLF: its .gitattributes is "
                                "text=auto)"),
               ("LF", "LF", "Unix line endings (\\n)"),
               ("CRLF", "CRLF", "Windows line endings (\\r\\n)")],
        description=("Line endings of the files the add-on writes in the install (a level's -obs.gc / .gd / .jsonc, "
                     "the lt-*.gc files, og-project.jsonc ...): git (GitHub Desktop) warns about LF files in a CRLF "
                     "checkout. The game's files the add-on only patches (game.gp, game.gd, level-info.gc ...) keep "
                     "their own. A change rewrites the add-on's files at the next export. For the whole project "
                     "(og-project.jsonc: every .blend of the install)"),
        get=lambda self: _eol_get(),
        set=lambda self, v: _eol_set(v),
    )
    entity_type:    EnumProperty(name="Entity Type",    items=ENTITY_ENUM_ITEMS)
    # Search bar (Spawn Objects panel)
    entity_search:          StringProperty(name="", description="Search all spawnable objects by name", default="")
    entity_search_selected: StringProperty(name="", description="Currently selected search result", default="")
    show_search_results:    BoolProperty(name="Results", default=True)
    entity_search_results:  EnumProperty(
                                name="",
                                description="Matching spawnable objects — select one then hit Spawn",
                                items=_search_results_cb,
                                update=lambda self, ctx: setattr(
                                    self, "entity_search_selected",
                                    self.entity_search_results
                                    if self.entity_search_results != "__empty__" else ""
                                ),
                            )
    tpage_limit_enabled:    BoolProperty(name="Enable Limit Search", default=False,
                                description="Hide spawnable objects outside the selected tpage groups")
    tpage_filter_1:         EnumProperty(name="Group 1", items=TPAGE_FILTER_ITEMS, default="NONE",
                                description="First tpage group to allow")
    tpage_filter_2:         EnumProperty(name="Group 2", items=TPAGE_FILTER_ITEMS, default="NONE",
                                description="Second tpage group to allow")

    # -----------------------------------------------------------------------
    # Unified Spawn picker — tile multi-select toggles (14 categories)
    # -----------------------------------------------------------------------
    cat_enemies:         BoolProperty(default=False, name="Enemies",
                                      description="Show Enemies in the picker list")
    cat_platforms:       BoolProperty(default=False, name="Platforms",
                                      description="Show Platforms in the picker list")
    cat_interactive:     BoolProperty(default=False, name="Interactive Objects",
                                      description="Show Interactive Objects in the picker list")
    cat_obstacles:       BoolProperty(default=False, name="Obstacles",
                                      description="Show Obstacles in the picker list")
    cat_buttons_doors:   BoolProperty(default=False, name="Buttons and Doors",
                                      description="Show Buttons and Doors in the picker list")
    cat_visuals:         BoolProperty(default=False, name="Visuals",
                                      description="Show Visuals in the picker list")
    cat_npcs:            BoolProperty(default=False, name="NPCs",
                                      description="Show NPCs in the picker list")
    cat_pickups:         BoolProperty(default=False, name="Pickups",
                                      description="Show Pickups in the picker list")
    cat_audio:           BoolProperty(default=False, name="Effects",
                                      description="Show Effects (sound emitters, music zones, particle spawners) in the picker list")
    cat_volumes:         BoolProperty(default=False, name="Volumes",
                                      description="Show Volumes (water) in the picker list")
    cat_triggers:        BoolProperty(default=False, name="Triggers",
                                      description="Show Trigger volumes in the picker list")
    cat_flow:            BoolProperty(default=False, name="Level Flow",
                                      description="Show Player Spawn and Checkpoint in the picker list")
    cat_cameras:         BoolProperty(default=False, name="Cameras",
                                      description="Show Camera anchors in the picker list")
    cat_custom:          BoolProperty(default=False, name="Custom Types",
                                      description="Show Custom GOAL types in the picker list")
    cat_favorites:       BoolProperty(default=False, name="Favorites",
                                      description="Show only favorited items in the picker list")

    show_bake_selection: BoolProperty(name="Selected meshes", default=False,
                                      description="List the meshes the bake will use (light icon: gets the emit pass)")
    show_other_links: BoolProperty(name="Other links", default=False,
                                   description="Generic links every actor has (alt-actor, prev / next, nav-mesh-actor): "
                                               "only read by actors that use them, or by another actor that looks them up")
    show_all_fact_options: BoolProperty(name="All options", default=False,
        description="Show every fact-option, also the ones this actor's code isn't known to read")
    spawn_sort_mode: EnumProperty(
        name="Sort",
        description="How to order the spawnable objects list",
        items=[
            ("ALPHA",      "Alphabetical", "Sort by label A-Z"),
            ("TPAGEGROUP", "Tpage Group",  "Group by Jak texture-page world (Beach, Jungle, etc.)"),
        ],
        default="ALPHA",
    )

    # UIList backing — populated once at addon register from SPAWN_INDEX.
    spawn_list_items:    CollectionProperty(type=OGSpawnListRow)
    spawn_list_index:    IntProperty(default=-1, name="Spawn List",
                                     description="Highlighted row in the spawn picker. Hover an item's name for its "
                                                 "actor type, code / art group files and variants")

    # Per-file favorites — survives scene save/load.
    spawn_favorites:     CollectionProperty(type=OGSpawnFavorite)

    # Import panel — live filter for the GLB search box
    glb_search_filter: StringProperty(
        name="Search GLBs",
        default="",
        description="Case-insensitive substring match against GLB filenames",
    )
    glb_results_show: BoolProperty(
        name="Show Results",
        default=True,
        description="Collapse or expand the search result list",
    )
    platform_type:  EnumProperty(name="Platform Type",  items=_platform_enum_cb)
    crate_type:  EnumProperty(name="Crate Type",  items=CRATE_ITEMS)
    spawn_variant:  EnumProperty(name="Variant",  items=_spawn_variant_cb)
    spawn_variant_sub: EnumProperty(name="Option", items=_spawn_variant_sub_cb)
    # Per-category entity pickers — each Spawn sub-panel uses its own prop
    # so the dropdown only shows types relevant to that sub-panel.
    # items= uses a dynamic callback so the Limit Search tpage filter is respected.
    enemy_type:     EnumProperty(name="Enemy Type",   items=_enemy_enum_cb,
                                 description="Select an enemy or boss to place")
    prop_type:      EnumProperty(name="Interactive",  items=_interactive_enum_cb,
                                 description="Select an interactive object to place")
    npc_type:       EnumProperty(name="NPC Type",     items=_npc_enum_cb,
                                 description="Select an NPC to place")
    pickup_type:    EnumProperty(name="Pickup Type",  items=_pickup_enum_cb,
                                 description="Select a pickup to place")
    obstacle_type:  EnumProperty(name="Obstacle",     items=_obstacle_enum_cb,
                                 description="Select an obstacle to place")
    button_door_type: EnumProperty(name="Button/Door", items=_buttondoor_enum_cb,
                                   description="Select a button or door to place")
    visuals_type:   EnumProperty(name="Visual",       items=_visuals_enum_cb,
                                 description="Select a decorative / visual element to place")
    waypoint_spawn_at_actor: BoolProperty(
        name="Spawn at Position",
        default=False,
        description="Spawn waypoint at the actor current position instead of the 3D cursor",
    )
    link_scan_dist: FloatProperty(
        name="Distance", default=5.0, min=0.0, soft_max=50.0, unit="LENGTH",
        description="Find Actors On It (NavMesh / Path > Link Actors): how far from the mesh / curve to look",
    )
    # Custom GOAL type spawn
    custom_type_name: StringProperty(
        name="Type Name",
        description=(
            "Name of your custom GOAL deftype (e.g. 'spin-prop', 'prox-music-zone'). "
            "Must be lowercase with hyphens, matching the deftype name in your GOAL code block. "
            "Cannot be a name that already exists in the addon's entity list."
        ),
        default="",
    )
    base_id:     IntProperty(name="Base Actor ID", default=10000, min=1000, max=1000000,   # (actor_ids.BASE_ID_MIN / MAX)
                             get=_get_base_id_live, set=_set_base_id_live,
                             description="Starting actor ID for this level (its actors: + 1, + 2 ...). Must be unique "
                                         "across all custom levels and above the game's own actors' ids (326-24579): "
                                         "the game's saved state of an actor with the same id overrides yours")
    level_index: IntProperty(name="Level Index", default=100, min=1, max=10000,
                             get=_get_level_index_live, set=_set_level_index_live,
                             description="Unique level-load-info :index value. Must not collide with vanilla levels or other custom levels. Safe range: 100+.")
    lightbake_samples: IntProperty(name="Sample Count", default=128, min=1, max=4096,
                                   description="Number of Cycles render samples used when baking lighting to vertex colors")
    # Audio
    # live on the active level collection (the export reads it from there)
    sound_bank_1:           EnumProperty(name="Bank 1", items=LEVEL_BANKS,
                                         get=_bank_live("og_sound_bank_1")[0], set=_bank_live("og_sound_bank_1")[1],
                                         description="First level sound bank (max 2 total)")
    sound_bank_2:           EnumProperty(name="Bank 2", items=LEVEL_BANKS,
                                         get=_bank_live("og_sound_bank_2")[0], set=_bank_live("og_sound_bank_2")[1],
                                         description="Second level sound bank (max 2 total)")
    music_bank:             EnumProperty(name="Music Bank", items=LEVEL_BANKS,
                                         get=_bank_live("og_music_bank")[0], set=_bank_live("og_music_bank")[1],
                                         description="Music bank to load for this level")
    # Lighting (mood + sky)
    mood:                   EnumProperty(name="Mood", items=MOOD_LEVELS, default="village1",
                                         update=_on_mood_changed,
                                         description="Stock jak-project mood-context to load. Selects fog, light, and sun tables; the matching update-mood-* callback runs every frame. 'beach' uses the village1 callback")
    actor_name_nick:        BoolProperty(name="Level nick in actor names",
                                         description=("Exported actor names start with the level's vis nickname "
                                                      "(<nick>-babak-0) so they can't clash with vanilla actors or other "
                                                      "levels loaded at the same time"),
                                         get=_get_actor_name_nick_live, set=_set_actor_name_nick_live)
    texture_source:         EnumProperty(name="Texture Remap", items=TEXTURE_SOURCE_ITEMS,
                                         get=_get_texture_source_live, set=_set_texture_source_live,
                                         description="Vanilla level whose texture remap table (and texture pages) the level uses: "
                                                     "needed for things drawn with generic textures, e.g. Flut Flut eyes, water, "
                                                     "dark eco pools, dying enemies. 'None' for a level streamed alongside another "
                                                     "custom level (two co-resident levels sharing one crash on load)")
    sky_source:             EnumProperty(name="Sky", items=SKY_SOURCE_ITEMS,
                                         get=_get_sky_source_live, set=_set_sky_source_live,
                                         description="Vanilla level whose sky is drawn. 'None' = no sky (caves, interiors)")
    # Fog Override (removed: custom moods replace it). Kept so older files' values can
    # be turned into a custom mood (Level > Visuals > Convert to a Custom Mood).
    fog_override_enabled:   BoolProperty(name="Override Mood Fog", default=False,
                                         update=_on_fog_override_changed,
                                         description="When on, custom fog values below take precedence over the mood's fog table. Adds a fog-control actor to the level. Turn off to revert to mood-driven fog with no leftovers")
    fog_color:              FloatVectorProperty(name="Fog Color", subtype="COLOR", size=3,
                                                 default=(0.376, 0.502, 0.627), min=0.0, max=1.0,
                                                 update=_on_fog_override_changed,
                                                 description="RGB tint applied to fog and the *fog-color* global")
    fog_start:              FloatProperty(name="Fog Start (m)", default=25.0, min=0.0, max=2000.0,
                                          update=_on_fog_override_changed,
                                          description="Distance (meters) from camera where fog begins")
    fog_end:                FloatProperty(name="Fog End (m)", default=200.0, min=0.0, max=4000.0,
                                          update=_on_fog_override_changed,
                                          description="Distance (meters) from camera where fog reaches maximum density")
    fog_max:                FloatProperty(name="Fog Max", default=0.95, min=0.0, max=1.0,
                                          update=_on_fog_override_changed,
                                          description="Maximum fog density at fog-end and beyond (0.0 = no fog, 1.0 = fully fogged)")
    fog_min:                FloatProperty(name="Fog Min", default=0.10, min=0.0, max=1.0,
                                          update=_on_fog_override_changed,
                                          description="Minimum fog density at far distances (clamps fog from going to zero)")
    sfx_sound:              EnumProperty(name="Sound", items=ALL_SFX_ITEMS, default="waterfall",
                                         description="Currently selected sound for emitter placement")
    ambient_default_radius: FloatProperty(name="Default Emitter Radius (m)", default=15.0, min=1.0, max=200.0,
                                          description="Bsphere radius for new sound emitter empties")
    # Music zone emitter props
    og_music_amb_bank:     EnumProperty(name="Music Bank", items=LEVEL_BANKS, default="village1",
                                        description="Music bank this zone will activate when the player enters",
                                        update=lambda self, ctx: setattr(self, "og_music_amb_flava", "default"))
    og_music_amb_flava:    EnumProperty(name="Flava", items=_music_flava_items_cb,
                                        description="Music variant/sub-track for this zone (filtered by selected bank)")
    og_music_amb_priority: FloatProperty(name="Priority", default=10.0, min=0.0, max=100.0,
                                         description="Zone priority — higher value wins when zones overlap. Vanilla uses 10.0 normal, 40.0 boss/race")
    og_music_amb_radius:   FloatProperty(name="Zone Radius (m)", default=40.0, min=1.0, max=500.0,
                                         description="Bsphere radius of this music zone")
    # Level flow spawn type picker
    spawn_flow_type: EnumProperty(
        name="Type",
        items=[
            ("SPAWN",      "Player Spawn",  "Place a player spawn / continue point", "EMPTY_ARROWS",        0),
            ("CHECKPOINT", "Checkpoint",    "Place a mid-level checkpoint trigger",  "EMPTY_SINGLE_ARROW",  1),
        ],
        default="SPAWN",
        description="Select the type of level flow object to place",
    )
    # Level flow
    bottom_height:     FloatProperty(name="Death Plane (m)", default=-20.0, unit="LENGTH",
                                     get=_get_death_plane, set=_set_death_plane,
                                     description="Height (Blender Z) below which the player gets an endless-fall death. "
                                                 "Any value: a level high up in the sky can have it high up too")
    vis_nick_override: StringProperty(name="Vis Nickname", default="",
                                      get=_get_vis_nick_live, set=_set_vis_nick_live,
                                      description="3-letter DGO/vis nickname. Empty = auto-derive from name. Must be unique across levels.")
    include_enabled: BoolProperty(name="Always Include",
        get=_get_include_enabled_live, set=_set_include_enabled_live,
        description="Add the contents of an include text (Text Editor) to this level on every export: "
                    "extra .gd files, art groups, textures, game.gp goal-src lines, actors and ambients "
                    "that no actor in the .blend brings")
    include_text: StringProperty(name="Include Text",
        get=_get_include_text_live, set=_set_include_text_live,
        description="Text datablock (JSONC) with the always-included content. "
                    "Keys: gd, json_ag, json_texture, goal_src, actors, ambients")
    # UI collapse state
    show_camera_list:       BoolProperty(name="Show Camera List",       default=True)
    show_volume_list:       BoolProperty(name="Show Volume List",       default=True)
    show_spawn_list:        BoolProperty(name="Show Spawn List",        default=True)
    show_checkpoint_list:   BoolProperty(name="Show Checkpoint List",   default=True)
    show_platform_list:     BoolProperty(name="Show Platform List",     default=True)
    # Collection Properties panel
    selected_collection:    StringProperty(name="Selected Collection", default="")

    # ── Texture browser ──────────────────────────────────────────────────────
    tex_group:    EnumProperty(
        name="Texture Group",
        description="Filter textures by level/category",
        items=[
            ("ALL",         "All",          ""),
            ("COMMON",      "Common",       ""),
            ("EFFECTS",     "Effects",      ""),
            ("CHARACTERS",  "Characters",   ""),
            ("BEACH",       "Beach",        ""),
            ("JUNGLE",      "Jungle",       ""),
            ("SWAMP",       "Swamp",        ""),
            ("MISTY",       "Misty",        ""),
            ("SNOW",        "Snow",         ""),
            ("FIRE_CANYON", "Fire Canyon",  ""),
            ("LAVA_TUBE",   "Lava Tube",    ""),
            ("OGRE",        "Ogre",         ""),
            ("SUNKEN",      "Sunken",       ""),
            ("ROLLING",     "Rolling",      ""),
            ("CAVE",        "Cave",         ""),
            ("VILLAGE",     "Village",      ""),
            ("TRAINING",    "Training",     ""),
            ("CITADEL",     "Citadel",      ""),
            ("FINAL_BOSS",  "Final Boss",   ""),
            ("HUD",         "HUD / UI",     ""),
        ],
        default="BEACH",
    )
    tex_page:     IntProperty(name="Texture Page", default=0, min=0)
    tex_search:   StringProperty(name="Search", default="",
                                 description="Filter textures by name")
    tex_selected: StringProperty(name="Selected Texture", default="")


# --- OGCommandRow ---
class OGCommandRow(bpy.types.PropertyGroup):
    """One command of a load-commands list, e.g. special "med-res-level-1" #t
    (the list is exported as '((cmd) (cmd) ...))."""
    cmd: StringProperty(name="Command", default="",
                        description='One load command without its parentheses, e.g. special "med-res-level-1" #t')


def command_list_value(rows) -> str:
    """GOAL quoted list of a command list: '() when empty, else
    '((cmd 1)
      (cmd 2))"""
    cmds = []
    for r in rows:
        c = r.cmd.strip()
        if not c:
            continue
        cmds.append(c if c.startswith("(") and c.endswith(")") else f"({c})")
    if not cmds:
        return "'()"
    return "'(" + "\n               ".join(cmds) + ")"


_CMD_OWNERS = [("OBJECT", "Object", "The active object"), ("LEVEL", "Level", "The active level's settings")]


def _cmd_owner(ctx, owner):
    if owner == "LEVEL":
        from .collections import _active_level_col
        col = _active_level_col(ctx.scene)
        return col.og_level if col is not None else None
    return ctx.active_object


class OG_OT_CommandAdd(bpy.types.Operator):
    """Add a command to the list"""
    bl_idname = "og.command_add"
    bl_label = "Add Command"
    bl_options = {"UNDO"}
    prop: StringProperty()
    owner: EnumProperty(items=_CMD_OWNERS, default="OBJECT")

    def execute(self, ctx):
        ob = _cmd_owner(ctx, self.owner)
        if ob is None or not hasattr(ob, self.prop):
            return {"CANCELLED"}
        getattr(ob, self.prop).add()
        return {"FINISHED"}


class OG_OT_CommandRemove(bpy.types.Operator):
    """Remove this command"""
    bl_idname = "og.command_remove"
    bl_label = "Remove Command"
    bl_options = {"UNDO"}
    prop: StringProperty()
    index: IntProperty()
    owner: EnumProperty(items=_CMD_OWNERS, default="OBJECT")

    def execute(self, ctx):
        ob = _cmd_owner(ctx, self.owner)
        if ob is None or not hasattr(ob, self.prop):
            return {"CANCELLED"}
        rows = getattr(ob, self.prop)
        if 0 <= self.index < len(rows):
            rows.remove(self.index)
        return {"FINISHED"}


def draw_command_list(layout, ob, prop, label, owner="OBJECT"):
    """A list of command rows with + / - buttons (owner: the active object,
    or LEVEL = the active level's settings)."""
    rows = getattr(ob, prop)
    head = layout.row(align=True)
    head.label(text=f"{label} ({len(rows)})" if rows else label)
    op = head.operator("og.command_add", text="", icon="ADD")
    op.prop = prop; op.owner = owner
    col = layout.column(align=True)
    for i, r in enumerate(rows):
        row = col.row(align=True)
        row.prop(r, "cmd", text="")
        op = row.operator("og.command_remove", text="", icon="REMOVE")
        op.prop = prop; op.index = i; op.owner = owner


# --- OGLumpRow ---
class OGLumpRow(bpy.types.PropertyGroup):
    """One custom lump entry on an ACTOR_ empty.
    Stored as a CollectionProperty on the Object (og_lump_rows).
    Rendered as a scrollable list in OG_PT_SelectedLumps.
    """
    key:   StringProperty(
        name="Key",
        description="Lump key name (e.g. notice-dist, mode, num-lurkers)",
        default="",
    )
    ltype: EnumProperty(
        name="Type",
        items=LUMP_TYPE_ITEMS,
        default="meters",
        description="JSONC lump value type",
    )
    value: StringProperty(
        name="Value",
        description="Value(s) — space-separated for multi-value types",
        default="",
    )


# --- OGWaypointSource ---
def _waypoint_source_poll(self, obj):
    """Restrict the og.waypoint_source.obj pointer to EMPTY or CURVE objects.
    Used by the UI picker dropdown so the user can only link valid sources."""
    return obj is not None and obj.type in ("EMPTY", "CURVE")


BC_PICKUP_ITEMS = [   # pickup-type enum (fact-h.gc), value = enum index
    ("none", "None", "", 0), ("eco-yellow", "Yellow Eco", "", 1), ("eco-red", "Red Eco", "", 2),
    ("eco-blue", "Blue Eco", "", 3), ("eco-green", "Green Eco", "", 4), ("money", "Orb", "", 5),
    ("fuel-cell", "Power Cell", "", 6), ("eco-pill", "Green Eco Pill", "", 7), ("buzzer", "Scout Fly", "", 8),
    ("eco-pill-random", "Green Eco Pill (random)", "", 9),
]


class OGBattleLurker(bpy.types.PropertyGroup):
    """One lurker type of a battlecontroller (slot i of lurker-type /
    percent / pickup-percent / pickup-type / max-pickup-count)."""
    etype: StringProperty(name="Lurker")
    percent: FloatProperty(name="Spawn chance", default=1.0, min=0.0, max=1.0,
                           description="How likely this lurker is to spawn (all lurkers add up to 1.0)")
    pickup_percent: FloatProperty(name="Special eco chance", default=0.0, min=0.0, max=1.0,
                                  description="How likely this lurker drops its special eco instead of the normal drop")
    pickup_type: EnumProperty(name="Special eco", items=BC_PICKUP_ITEMS, default="eco-blue")
    max_pickup_count: IntProperty(name="Max special eco", default=0, min=0, max=127,
                                  description="How many special eco this lurker can drop in total")


class OGWaypointSource(bpy.types.PropertyGroup):
    """One entry in an actor's reorderable waypoint list.

    Each entry points to either an EMPTY (single waypoint) or a CURVE (each spline point becomes a waypoint at
    export). The collection's order is the export order — a curve in
    the middle expands its points in place.

    Stored as og_waypoint_sources CollectionProperty on the actor empty.
    """
    obj: PointerProperty(
        name="Source",
        description="Empty (single waypoint) or Curve (each control point is a waypoint)",
        type=bpy.types.Object,
        poll=_waypoint_source_poll,
    )



class OGKnot(bpy.types.PropertyGroup):
    """One value of a manually edited knot list (path-k)."""
    value: FloatProperty(name="Knot", default=0.0)


def _extra_path_mode_items():
    from .export.path_modes import MODE_ITEMS
    return MODE_ITEMS


class OGExtraPath(bpy.types.PropertyGroup):
    """An additional path lump on an actor (e.g. swamp-bat 'pathb',
    battlecontroller 'patha'..'pathh'). Same sources + modes as the main path;
    exported as <name> (+ <name>-k for curve modes).
    Stored as og_extra_paths CollectionProperty on the object."""
    name: StringProperty(name="Lump", default="pathb",
                         description="Lump name this path exports to (knots go to <name>-k)")
    mode: EnumProperty(name="Path Mode", items=_extra_path_mode_items(), default="AUTO")
    keyframe: StringProperty(name="Keyframe", default="",
                             description="Lump keyframe (e.g. 1). Blank = default; exported as vector4m@<keyframe>")
    sources: CollectionProperty(type=OGWaypointSource)
    sources_index: IntProperty(default=0)
    expanded: BoolProperty(default=True)
    knots_manual: BoolProperty(name="Manual Knots", default=False,
                               description="Export the knot list below instead of the automatic one")
    knots: CollectionProperty(type=OGKnot)
    knots_index: IntProperty(default=0)
    knots_open: BoolProperty(default=False)


# --- OG_OT_AddLumpRow + OG_OT_RemoveLumpRow ---
class OG_OT_AddLumpRow(bpy.types.Operator):
    bl_idname  = "og.add_lump_row"
    bl_label   = "Add Lump Row"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        obj = ctx.active_object
        if obj is None:
            self.report({"ERROR"}, "No active object"); return {"CANCELLED"}
        obj.og_lump_rows.add()
        obj.og_lump_rows_index = len(obj.og_lump_rows) - 1
        return {"FINISHED"}


class OG_OT_RemoveLumpRow(bpy.types.Operator):
    bl_idname  = "og.remove_lump_row"
    bl_label   = "Remove Lump Row"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, ctx):
        obj = ctx.active_object
        if obj is None:
            self.report({"ERROR"}, "No active object"); return {"CANCELLED"}
        rows = obj.og_lump_rows
        idx  = obj.og_lump_rows_index
        if not rows or idx < 0 or idx >= len(rows):
            self.report({"ERROR"}, "Nothing to remove"); return {"CANCELLED"}
        rows.remove(idx)
        obj.og_lump_rows_index = max(0, min(idx, len(rows) - 1))
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# Lump UIList
# ---------------------------------------------------------------------------


# --- OG_UL_LumpRows ---
class OG_UL_LumpRows(bpy.types.UIList):
    """Scrollable list of custom lump rows for an ACTOR_ empty."""

    def draw_item(self, ctx, layout, data, item, icon, active_data,
                  active_propname, index):
        row = layout.row(align=True)
        # Key field — reasonably wide
        row.prop(item, "key",   text="", emboss=True, placeholder="key")
        # Type dropdown — compact
        sub = row.row(align=True)
        sub.scale_x = 0.9
        sub.prop(item, "ltype", text="")
        # Value field
        row.prop(item, "value", text="", emboss=True, placeholder="value(s)")
        # Live parse indicator — red dot on bad rows
        _, err = _parse_lump_row(item.key, item.ltype, item.value)
        if err:
            row.label(text="", icon="ERROR")

    def filter_items(self, ctx, data, propname):
        # No filtering — just return defaults
        return [], []


# ===========================================================================
# VOLUME LINK SYSTEM
# ---------------------------------------------------------------------------
# A trigger volume (VOL_ mesh) holds a CollectionProperty of OGVolLink entries.
# Each entry links the volume to one target (camera / checkpoint / nav-enemy).
# Multiple entries per volume = one volume drives multiple things on enter.
#
# Behaviour field is per-link, only meaningful for nav-enemy targets:
#   cue-chase        — wake up + chase player (default)
#   cue-patrol       — return to patrol
#   go-wait-for-cue  — freeze until next cue
# Translated to integer enum at build time and emitted as a uint32 lump.
# Camera and checkpoint links ignore this field.
# ===========================================================================


# --- OGActorLink + OGVolLink ---
class OGActorLink(bpy.types.PropertyGroup):
    """One entity link slot on an ACTOR_ empty.

    Stored as og_actor_links CollectionProperty on the Object.
    Each entry maps (lump_key, slot_index) → target_name.
    At export these are serialised as  lump_key: ["string", name0, name1, ...]
    """
    lump_key:     bpy.props.StringProperty(
        name="Lump Key",
        description="The res-lump key this link writes to (e.g. alt-actor, water-actor)",
    )
    slot_index:   bpy.props.IntProperty(
        name="Slot Index",
        description="Index within the lump array (0 = first element)",
        default=0,
        min=0,
    )
    target_name:  bpy.props.StringProperty(
        name="Target",
        description="Name of the linked ACTOR_ empty",
    )


class OGCustomLinkSlot(bpy.types.PropertyGroup):
    """A link slot the user added on one actor (Entity Links > Other links >
    Add custom link): exported like the database's slots, lump_key:
    ["string", name0, ...] (its links are og_actor_links entries)."""
    lump_key: bpy.props.StringProperty(
        name="Lump Name", description="The res-lump key the link is written to")
    multiple: bpy.props.BoolProperty(
        name="Multiple", default=False,
        description="Several actors can be linked (a list), not just one")


class OGVolLink(PropertyGroup):
    """One link between a trigger volume and a target object.
    Stored in a CollectionProperty on the volume mesh as og_vol_links.
    """
    target_name: StringProperty(
        name="Target",
        description="Name of the linked target object (camera, checkpoint, or enemy)",
    )
    behaviour:   EnumProperty(
        name="Behaviour",
        items=AGGRO_EVENT_ENUM_ITEMS,
        default="cue-chase",
        description="Event sent to the enemy on volume enter (nav-enemies only — ignored for cameras/checkpoints)",
    )
    role:        EnumProperty(
        name="Volume role",
        items=[
            ("vol",       "Volume",    "Camera is used while Jak is inside"),
            ("pvol",      "Preferred", "Preferred volume: wins when several camera volumes overlap"),
            ("cutoutvol", "Cut-out",   "Camera is NOT used while Jak is inside (cuts a hole in its volume)"),
        ],
        default="vol",
        description="How the linked target uses this volume (volume panel \"roles\"; cameras: built-in only)",
    )


class OGGoalCodeRef(bpy.types.PropertyGroup):
    """Reference to a Blender text block containing custom GOAL code.

    Stored as og_goal_code_ref PointerProperty on ACTOR_ empties.
    On export, the referenced text block is appended verbatim to *-obs.gc
    after the addon's generated types.  Multiple actors can share one block —
    it will only be emitted once (deduplication by text block name).
    """
    text_block: bpy.props.PointerProperty(
        name="GOAL Code",
        description="Blender text block whose contents will be injected into the level's obs.gc on export",
        type=bpy.types.Text,
    )
    enabled: bpy.props.BoolProperty(
        name="Inject on Export",
        description="When enabled this code block will be included in obs.gc. Disable to temporarily exclude it without deleting the block",
        default=True,
    )


class OGAuditResult(PropertyGroup):
    """One issue produced by the Level Audit.
    Stored as og_audit_results CollectionProperty on the Scene.
    """
    severity: EnumProperty(
        name="Severity",
        items=[
            ("ERROR",   "Error",   "Will break export or crash in-game"),
            ("WARNING", "Warning", "Probably wrong, worth checking"),
            ("INFO",    "Info",    "Informational"),
        ],
        default="INFO",
    )
    message:  StringProperty(name="Message",  default="")
    obj_name: StringProperty(name="Object",   default="")
