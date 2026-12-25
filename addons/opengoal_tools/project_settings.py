# ---------------------------------------------------------------------------
# project_settings.py — OpenGOAL Level Tools
# Settings of the whole project (scene.og_project), Level > Project Settings:
#   - Retail Boot Checkpoint: where a retail (non-debug) boot starts
#     (engine/game/game-info.gc, vanilla "title-start")
#   - New Game Checkpoint: where New Game starts (engine/ui/progress/progress.gc
#     "intro-start", and a new-game save's game-save.gc "game-start")
#   - Quit To Menu Checkpoint: where Quit goes (progress.gc / pc/progress-pc.gc
#     "title-start")
#   - Discord RPC Status (pc/pckernel.gc, vanilla "Playing Jak and Daxter: ...")
# Blank = the game file is left as vanilla (a value set before is put back).
# The patched lines carry ";; og-level-tools project" and the vanilla value,
# so they can always be restored. Written on export, only when changed.
# ---------------------------------------------------------------------------
from __future__ import annotations

from .export.fileio import atomic_write, write_text_keep, rewrite

import re
import bpy
from bpy.props import StringProperty, PointerProperty

_TAG = ";; og-level-tools project"


_KEEP: list = []     # (the last list: Blender reads the strings after the call)


def _checkpoint_names(self, ctx, edit_text):
    """Search list: this .blend's checkpoints, the other .blends' (og-project.jsonc), the installed custom
    levels', the game's (level-info.gc). Typed text filters (name or description); the whole list when the
    text is one of the names (the dropdown just opened on a set field)."""
    from .level_pick import checkpoint_rows
    out = checkpoint_rows(ctx.scene)
    t = (edit_text or "").strip().lower()
    if t and not any(n.lower() == t for n, _d in out):
        out = [(n, d) for n, d in out if t in n.lower() or t in d.lower()]
    _KEEP[:] = out
    return out


def vanilla_checkpoints():
    """Continue-point names of the game's levels (level-info.gc before the custom levels; cached by mtime)."""
    from .level_pick import _sources
    return _sources()["game_cps"]


class OGProjectSettings(bpy.types.PropertyGroup):
    project_name: StringProperty(
        name="Name in project", default="",
        description="This .blend's name in the project file (og-project.jsonc) and in the files named after "
                    "it (lt-moods-<name> ...). Blank: the .blend's file name (keep it the same after a Save As "
                    "or a rename, so the files stay this .blend's)")
    retail_checkpoint: StringProperty(
        name="Retail Boot Checkpoint", default="", search=_checkpoint_names, search_options={"SUGGESTION"},
        description="Checkpoint a retail (non-debug) boot starts at. Blank: unchanged (the title screen)")
    new_game_checkpoint: StringProperty(
        name="New Game Checkpoint", default="", search=_checkpoint_names, search_options={"SUGGESTION"},
        description="Checkpoint New Game starts at. Blank: unchanged (the intro, then game-start)")
    quit_checkpoint: StringProperty(
        name="Quit To Menu Checkpoint", default="", search=_checkpoint_names, search_options={"SUGGESTION"},
        description="Checkpoint Quit (pause menu) goes to. Blank: unchanged (the title screen)")
    discord_status: StringProperty(
        name="Discord RPC Status", default="",
        description="Status Discord shows while playing this mod (pc/pckernel.gc). Blank: unchanged")


def _additions_get(self):
    try:
        from .project_file import db_additions_setting
        return db_additions_setting()
    except Exception:
        return ""


def _additions_set(self, v):
    from .export.paths import log
    try:
        from .project_file import set_db_additions
        set_db_additions(v)
    except Exception as e:
        log(f"[database] additions not set: {e}")
        return
    # (merged at the reload: after the setter returns)
    from .panels.tools import sync_blend_db
    sync_blend_db()


# (not in the .blend: og-project.jsonc's user section, every .blend of the project uses it; added as an object, not
# an annotation string: `from __future__ import annotations` would evaluate the get / set out of this module)
OGProjectSettings.__annotations__["db_additions"] = StringProperty(
        name="Database additions", subtype="FILE_PATH",
        get=_additions_get, set=_additions_set,
        description=(
            "A .jsonc merged on top of the game database (bundled or override) for the whole project: saved in "
            "og-project.jsonc (every .blend of this install uses it), relative to the data folder or absolute. "
            "Sections named like the database's: a list of records (\"Actors\", \"Parents\" by etype, \"Levels\" by "
            "name, others by id) gets new records, replaces the one with the same key, or removes it with "
            "\"_remove\": true; a list of names gets the new names; an object (\"Defaults\" ...) gets its keys set "
            "(lists merged). E.g. {\"Actors\": [{\"etype\": \"my-plat\", \"label\": \"My Platform\", \"category\": "
            "\"Platforms\", \"parent\": \"plat\", \"art_group\": \"my-plat-ag.go\", \"code\": \"my-plat.o\"}], "
            "\"Defaults\": {\"game_gd_files\": [\"my-mod.o\"]}}. Loaded again when it changes (file load, Reload "
            "Database). Problems are listed here and in the console: the rest is still merged"))


# key -> [(file parts, line pattern with the vanilla value, vanilla value)];
# every match in the file is set (New Game has 5 in progress.gc).
_INIT = r"(\(initialize! \*game-info\* 'game \(the-as game-save #f\) "
_PATCHES = {
    "retail_checkpoint": [(("engine", "game", "game-info.gc"), r'(\(else ")title-start("\)\)\))', "title-start")],
    "new_game_checkpoint": [(("engine", "ui", "progress", "progress.gc"), _INIT + r'")intro-start("\))', "intro-start"),
                            (("engine", "game", "game-save.gc"), r'(\(set-continue! this ")game-start("\))', "game-start")],
    "quit_checkpoint": [(("engine", "ui", "progress", "progress.gc"), _INIT + r'")title-start("\))', "title-start"),
                        (("pc", "progress-pc.gc"), _INIT + r'")title-start("\))', "title-start")],
    "discord_status": [(("pc", "pckernel.gc"), r'(\(set! \(-> info status\) ")Playing Jak and Daxter: The Precursor Legacy™("\))',
                        "Playing Jak and Daxter: The Precursor Legacy™")],
}


_VALUE_RX = r'(?:[^"\n\\]|\\.)*'          # a GOAL string's contents (escapes allowed)


def _gc_string(v):
    return v.replace("\\", "\\\\").replace('"', '\\"')


def apply(scene):
    """Write the project settings into the game files (or put vanilla back).
    Returns the files changed."""
    from .export import _goal_src, log
    from .export_filter import allowed
    if not allowed("project", scene):
        return []                                 # filtered out: the game files stay as they are
    s = scene.og_project
    root = _goal_src()
    changed = []
    for key, patches in _PATCHES.items():
        value = getattr(s, key).strip()
        for parts, pattern, vanilla in patches:
            p = root.joinpath(*parts)
            if not p.exists():
                continue
            # The line with any value, the rest of the line, and our tag at its end
            # (the tag goes after the whole line: closing parens may follow).
            # Changed only when it holds the vanilla value or carries our tag;
            # each key has its own tag so two settings on the same kind of line
            # stay apart (a line with another key's tag is that key's, even when
            # its value is this key's vanilla one).
            tag = f"{_TAG} {key}"
            tag_rx = re.escape(_TAG) + rf" {re.escape(key)}:"
            head, tail = pattern.split(vanilla, 1)
            rx = re.compile(head + f"({_VALUE_RX})" + tail + r"([^\n]*?)" + rf"([ \t]*{tag_rx}[^\n]*)?$",
                            re.M)

            def repl(m, value=value, vanilla=vanilla, tag=tag):
                g1, cur, g2, rest, old_tag = m.groups()
                if old_tag is None and (cur != vanilla or _TAG in rest):
                    return m.group(0)                   # someone else's line
                if value:
                    return f'{g1}{_gc_string(value)}{g2}{rest} {tag}: was "{vanilla}"'
                return f"{g1}{vanilla}{g2}{rest}"
            found = [0]

            def fn(txt, rx=rx, repl=repl, found=found):
                new, found[0] = rx.subn(repl, txt)
                return new
            # (fileio.rewrite: under the file's lock, a non-UTF-8 byte kept, the file's own line ends)
            if rewrite(p, fn):
                changed.append(p.name)
            elif not found[0]:
                log(f"WARNING: {p.name}: the {key} line wasn't found (game version?)")
    if changed:
        log(f"Project settings written: {', '.join(changed)}")
    return changed


CLASSES = (OGProjectSettings,)


def register_props():
    bpy.types.Scene.og_project = PointerProperty(type=OGProjectSettings)


def unregister_props():
    if hasattr(bpy.types.Scene, "og_project"):
        del bpy.types.Scene.og_project
