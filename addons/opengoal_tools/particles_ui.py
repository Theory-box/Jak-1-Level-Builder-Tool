"""The OpenGOAL Particles tab: part files / part groups lists, the selected file's info, the selected group's settings
and parts, the particles list and the particle editor (its specs in folds, Add Spec, the next-launcher chain under
it), the pickers (game groups / files, particles, commands, fields, textures) and the checks.

Nothing here reads the game's source while drawing: the library (particles_lib) is read by the pickers (first use)
and kept; draws use it only once it is there (texture / command checks). What a draw computes from the scene is
cached until the next depsgraph update (custom_actors._GEN), like the custom actors' checks.
"""
from __future__ import annotations

import collections
from pathlib import Path

import bpy
import bpy.utils.previews
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, IntProperty, PointerProperty, StringProperty

from . import custom_actors as CA
from . import particles as P
from . import particles_lib as L

# ── what fields / flags / commands do (tooltips; research: GOAL source + the PC renderer) ───────────────────────

FIELD_DESC = {
    "texture": "The texture it draws (a game texture page: effects and common are always loaded, others only with "
               "their level). No texture + the Distortion flag: a heat wave",
    "anim": "Texture animation frame (rarely used)",
    "anim-speed": "Unused by the game",
    "birth-func": "A command run once for each particle as it is launched",
    "joint/refpoint": "Launch from this joint / point of the actor (rare)",
    "num": "Particles launched per frame (60 fps; fractions add up: 0.1 = one every 10 frames)",
    "sound": "A sound played when it launches (static-sound-spec, GOAL text)",
    "x": "Start position offset, meters (from where the group launches)",
    "y": "Start position offset, meters (from where the group launches)",
    "z": "Start position offset, meters (from where the group launches)",
    "scale-x": "Width, meters",
    "scale-y": "Height, meters (:copy scale-x for a square)",
    "rot-x": "3D: tilt around X. 2D: a number the renderer reads (distortion slices / anchor)",
    "rot-y": "3D: turn around Y (2D sprites: overwritten)",
    "rot-z": "Roll, degrees (2D sprites spin around the view axis)",
    "r": "Red (128 = full colour, up to 255 brighter). Distortion: outer radius",
    "g": "Green (128 = full colour). Distortion: inner radius",
    "b": "Blue (128 = full colour). Distortion: sample radius",
    "a": "Alpha (128 = opaque; 0 or no :a = invisible)",
    "omega": "Orbit angle (with the Orbit flag)",
    "vel-x": "Velocity per tick, meters (300 ticks a second: (meters 0.1) = 30 m/s)",
    "vel-y": "Velocity per tick, meters (300 ticks a second: (meters 0.1) = 30 m/s)",
    "vel-z": "Velocity per tick, meters (300 ticks a second: (meters 0.1) = 30 m/s)",
    "scalevel-x": "Width growth per tick, meters",
    "scalevel-y": "Height growth per tick, meters",
    "rotvel-x": "Spin per tick, degrees (3D)",
    "rotvel-y": "Spin per tick, degrees (3D)",
    "rotvel-z": "Spin per tick, degrees",
    "fade-r": "Red change per tick (stops at 0)",
    "fade-g": "Green change per tick (stops at 0)",
    "fade-b": "Blue change per tick (stops at 0)",
    "fade-a": "Alpha change per tick (stops at 0; with the 'Die: alpha 0' flag it then dies)",
    "accel-x": "Acceleration per frame, meters (turned by rotate-y unless Global accel)",
    "accel-y": "Acceleration per frame, meters (gravity: a negative accel-y)",
    "accel-z": "Acceleration per frame, meters (turned by rotate-y unless Global accel)",
    "dummy": "Unused", "quat-x": "Unused", "quat-y": "Unused", "quat-z": "Unused", "quad-w": "Unused",
    "friction": "Velocity kept each frame (1.0 or none: no slow down; 0.9: slows down quickly)",
    "timer": "Life time (seconds; no :timer = it dies before it is drawn; -1 = forever)",
    "flags": "Behaviour flags: blend mode, when it dies, distortion, orbit ...",
    "userdata": "A value for its commands (water height, joint, random range ...)",
    "func": "A command run every frame for each particle",
    "next-time": "Time until it takes its next-launcher's settings",
    "next-launcher": "After next-time the particle takes this particle's settings (only the fields that one sets; "
                     "texture, num and launch fields aren't applied)",
    "launchrot-x": "Turns the start velocity, degrees", "launchrot-y": "Turns the start velocity, degrees",
    "launchrot-z": "Turns the start velocity, degrees", "launchrot-w": "Launch rotation w (rare)",
    "conerot-x": "Cone: turns the velocity and start offset, degrees (random: a spray)",
    "conerot-y": "Cone: turns the velocity and start offset, degrees (random: a spray)",
    "conerot-z": "Cone: turns the velocity and start offset, degrees (random: a spray)",
    "conerot-w": "Cone rotation w (rare)",
    "conerot-radius": "Starts this far out along the cone, meters (a ring / sphere)",
    "rotate-y": "Turns the start offset, velocity and accel around Y, degrees",
}

FLAG_LABELS = {"bit0": "Die: size < 0", "bit1": "Die: black", "bit2": "Die: alpha 0", "bit3": "Additive",
               "bit4": "Subtractive", "bit7": "Orbit", "aux-list": "Distortion", "bit9": "Write depth",
               "bit12": "Time-of-day tint", "bit13": "Runs paused", "bit14": "Matrix 1",
               "use-global-acc": "Global accel", "launch-along-z": "Cone along Z", "left-multiply-quat": "3D: turn (L)",
               "right-multiply-quat": "3D: turn (R)", "set-conerot": "3D: faces cone"}

FOLDS = (("LOOK", "Look", "IMAGE_DATA"), ("MOTION", "Motion", "ORIENTATION_GLOBAL"), ("LIFE", "Life", "TIME"),
         ("COMMANDS", "Commands", "SCRIPT"), ("ADVANCED", "Advanced", "PREFERENCES"))
_FOLD_FIELDS = {
    "LOOK": ("texture", "anim", "anim-speed", "scale-x", "scale-y", "rot-x", "rot-y", "rot-z", "r", "g", "b", "a"),
    "MOTION": ("x", "y", "z", "omega", "vel-x", "vel-y", "vel-z", "scalevel-x", "scalevel-y", "rotvel-x", "rotvel-y",
               "rotvel-z", "accel-x", "accel-y", "accel-z", "friction", "launchrot-x", "launchrot-y", "launchrot-z",
               "launchrot-w", "conerot-x", "conerot-y", "conerot-z", "conerot-w", "conerot-radius", "rotate-y"),
    "LIFE": ("num", "timer", "fade-r", "fade-g", "fade-b", "fade-a", "next-time", "next-launcher"),
    "COMMANDS": ("func", "birth-func", "userdata"),
}
FIELD_FOLD = {f: k for k, fs in _FOLD_FIELDS.items() for f in fs}     # (anything else: ADVANCED)

# Add Spec: several fields at once
SPEC_SETS = (
    ("SET_XYZ", "Position: x y z", ("x", "y", "z")),
    ("SET_SCALE", "Size: scale-x scale-y", ("scale-x", "scale-y")),
    ("SET_ROT", "Rotation: rot-x y z", ("rot-x", "rot-y", "rot-z")),
    ("SET_RGBA", "Colour: r g b a", ("r", "g", "b", "a")),
    ("SET_RGB", "Colour: r g b", ("r", "g", "b")),
    ("SET_VEL", "Velocity: vel-x y z", ("vel-x", "vel-y", "vel-z")),
    ("SET_SCALEVEL", "Growth: scalevel-x y", ("scalevel-x", "scalevel-y")),
    ("SET_ROTVEL", "Spin: rotvel-x y z", ("rotvel-x", "rotvel-y", "rotvel-z")),
    ("SET_FADE", "Fade: fade-r g b a", ("fade-r", "fade-g", "fade-b", "fade-a")),
    ("SET_ACCEL", "Accel: accel-x y z", ("accel-x", "accel-y", "accel-z")),
    ("SET_LAUNCHROT", "Launch rotation: launchrot-x y z", ("launchrot-x", "launchrot-y", "launchrot-z")),
    ("SET_CONEROT", "Cone: conerot-x y z", ("conerot-x", "conerot-y", "conerot-z")),
    ("SET_NEXT", "Next: next-time + next-launcher", ("next-time", "next-launcher")),
)

# the game's commands (func: every frame, birth-func: once at launch)
COMMANDS = {
    "sparticle-track-root": ("func", "Follows its actor (the actor's position) every frame"),
    "sparticle-track-root-prim": ("func", "Follows its actor's collision centre (actors with collision)"),
    "sparticle-track-root-money": ("func", "Follows the orb, 0.5 m above it"),
    "part-tracker-track-root": ("func", "Follows the part-tracker (one-shot effect) that launched it"),
    "part-tracker-track-target-joint": ("func", "Launches from one of Jak's joints (userdata = the joint)"),
    "eco-fadeout": ("func", "Holds it until its actor fades out its particles, then its next-launcher takes over"),
    "eco-track-root-prim-fadeout": ("func", "Follows the actor's collision centre + eco-fadeout"),
    "check-water-level-drop": ("func", "Dies when falling below the water height (userdata), with a drop sound "
                                       "and a splash"),
    "check-water-level-drop-and-die": ("func", "Dies when falling below the water height (userdata)"),
    "check-water-level-above-and-die": ("func", "Dies above the water height (userdata)"),
    "sparticle-track-sun": ("func", "Sun / moon flare: on the sky's sun (userdata = which one), its colour"),
    "bird-bob-func": ("func", "Bobs up and down around its actor (birds)"),
    "snow-bird-bob-func": ("func", "Bobs up and down around its actor (birds)"),
    "tra-bird-bob-func": ("func", "Bobs up and down around its actor (birds)"),
    "sparticle-seagull-moon": ("func", "Birds flying across the moon"),
    "sparticle-snow-birds-moon": ("func", "Birds flying across the moon"),
    "tra-sparticle-seagull-moon": ("func", "Birds flying across the moon"),
    "birth-func-copy-rot-color": ("birth-func", "3D: takes its rotation and colour from the launch (rings, waves)"),
    "birth-func-copy2-rot-color": ("birth-func", "3D: takes its rotation and colour from the launch (variant)"),
    "birth-func-copy-omega-to-z": ("birth-func", "Copies omega into its roll and next-time (orbiting birds)"),
    "birth-func-random-next-time": ("birth-func", "A random next-time between 0 and userdata (ticks)"),
    "birth-func-set-quat": ("birth-func", "3D: turned by its actor's particle rotation"),
    "birth-func-target-orient": ("birth-func", "3D: lies on the ground under Jak (his surface normal)"),
    "birth-func-copy-target-y-rot": ("birth-func", "Velocity and accel turned to Jak's facing"),
    "birth-func-vector-orient": ("birth-func", "3D: faces a direction (userdata)"),
    "birth-func-ocean-height": ("birth-func", "Starts at the ocean's height + userdata"),
    "birth-func-y->userdata": ("birth-func", "Adds its start height to userdata (for the water level checks)"),
    "birth-func-random-rot": ("birth-func", "A random turn around a point (citadel)"),
}
from .export.level_tools import ADDON_COMMANDS as _ADDON_COMMANDS   # (the add-on's own: lt-birth-rotate-to-...)
COMMANDS.update(_ADDON_COMMANDS)
_PREFIX_DESC = (("check-drop-level-", "Dies below a height (userdata) with its level's splash / drops"),
                ("clmf-", "Camera layout debug menu only"), ("*clm", "Camera layout debug menu only"),
                ("part-progress-", "HUD (progress menu) only"), ("part-hud-", "HUD only"),
                ("part-first-person-hud-", "HUD only"), ("fuel-cell-", "HUD (progress menu) only"))
_ALWAYS_TPAGES = ("effects", "common")         # (GAME.CGO; other pages come with their level)


def command_desc(name):
    if name in COMMANDS:
        return COMMANDS[name][1]
    return next((d for pre, d in _PREFIX_DESC if name.startswith(pre)), "")


def command_where(name, lib):
    """(text, state) of a command's code: state 'always' / 'copied' / 'missing' / '' (library not read yet)."""
    if lib is None:
        return "", ""
    from .export.particles_export import command_info
    i = command_info(lib, name)
    if i["state"] == "missing":
        return "its code wasn't found in the game's source", "missing"
    if i["state"] == "always":
        return f"always loaded ({i['file']})", "always"
    if i["state"] == "broken":
        return f"can't be used: {i['why']}", "missing"
    return f"copied with the particle code (from {i['file']})", "copied"


# ── the library (read by the pickers, kept) ───────────────────────────────────

def lib_cached():
    """The game's particles library if already read (never reads it: for draws)."""
    hit = L._CACHE.get("lib")
    return hit[1] if hit else None


def get_lib(op=None):
    """The library (read on first use); None and a report if the game's source can't be read."""
    lib = lib_cached()
    if lib is not None:
        return lib
    try:
        return L.library()
    except Exception as e:
        if op is not None:
            op.report({"ERROR"}, f"Can't read the game's particles (check the add-on's data path): {e}")
        return None


_TEXSETS: dict = {}


def particle_textures(lib):
    """(name, tpage) of the effects page plus every texture a vanilla particle uses."""
    hit = _TEXSETS.get(("p", id(lib)))
    if hit is None:
        used = set()
        for p in lib.parts.values():
            for s in p["specs"]:
                if s[0] == "texture" and len(s) == 2 and isinstance(s[1], list) and len(s[1]) == 2 \
                        and all(isinstance(x, str) for x in s[1]) and s[1][0] != "new":
                    used.add((s[1][0], s[1][1]))
        hit = _TEXSETS[("p", id(lib))] = sorted(used | {k for k in lib.textures if k[1] == "effects"},
                                                key=lambda k: (k[1] != "effects", k[1], k[0]))
    return hit


def all_textures(lib):
    hit = _TEXSETS.get(("a", id(lib)))
    if hit is None:
        hit = _TEXSETS[("a", id(lib))] = sorted(set(lib.textures) | set(particle_textures(lib)),
                                                key=lambda k: (k[1] != "effects", k[1], k[0]))
    return hit


# ── texture previews (PNGs of the decompiler's texture output, when extracted) ───────────────────────────────

_PREVIEWS = [None]
_TEX_ICONS: dict = {}
_TEX_ROOT = [None, False]          # (folder, looked)


def _tex_root():
    if not _TEX_ROOT[1]:
        _TEX_ROOT[1] = True
        try:
            from .textures import _tex_root as tr
            r = tr()
            _TEX_ROOT[0] = r if r.is_dir() else None
        except Exception:
            _TEX_ROOT[0] = None
    return _TEX_ROOT[0]


def tex_icon(tpage, name, load=True):
    """The preview icon of a game texture (0: no PNG). load=False: only one already loaded (panel draws)."""
    k = (tpage, name)
    if k in _TEX_ICONS or not load:
        return _TEX_ICONS.get(k, 0)
    icon = 0
    root = _tex_root()
    if root is not None:
        p = root / tpage / f"{name}.png"
        if p.is_file():
            if _PREVIEWS[0] is None:
                _PREVIEWS[0] = bpy.utils.previews.new()
            key = f"{tpage}/{name}"
            try:
                if key not in _PREVIEWS[0]:
                    _PREVIEWS[0].load(key, str(p), "IMAGE")
                icon = _PREVIEWS[0][key].icon_id
            except Exception:
                icon = 0
    _TEX_ICONS[k] = icon
    return icon


# ── what draws use, cached until the scene changes ────────────────────────────

_IDX: dict = {}


def _gen():
    return CA._SGEN[0]          # (particle data / names: not followed by clicks, moves, plain mesh edits)


def touch():
    """Something changed (operators): drop the draw caches (the preview checks again)."""
    P.edited()


def scene_index(sc):
    """Names / ids / links of the scene's particles (one pass), with per-group / per-file chains and checks
    filled on demand."""
    key = (sc.as_pointer(), _gen(), len(sc.og_particles), len(sc.og_part_groups), len(sc.og_part_files))
    hit = _IDX.get("idx")
    if hit is not None and hit[0] == key:
        return hit[1]
    st = {"names": {p.name for p in sc.og_particles},
          "part_ids": collections.Counter(p.id for p in sc.og_particles if p.id),
          "group_ids": collections.Counter(g.id for g in sc.og_part_groups if g.id),
          "launched": {n for g in sc.og_part_groups for it in g.items for n in (it.particle, it.binding) if n},
          "chain": {}, "file_parts": {}, "pchecks": {}, "gchecks": {}, "flt": {}}
    _IDX["idx"] = (key, st)
    return st


def chain_of(sc, g, st=None):
    st = st or scene_index(sc)
    c = st["chain"].get(g.name)
    if c is None:
        c = st["chain"][g.name] = P.group_chain(sc, g)
    return c


def file_parts(sc, fname, st=None):
    """The particles of a part file's groups (a set of names)."""
    st = st or scene_index(sc)
    c = st["file_parts"].get(fname)
    if c is None:
        c = set()
        for g in sc.og_part_groups:
            if g.file == fname:
                c.update(chain_of(sc, g, st))
        st["file_parts"][fname] = c
    return c


def active_file(sc):
    i = sc.og_part_file_index
    return sc.og_part_files[i] if 0 <= i < len(sc.og_part_files) else None


def active_group(sc):
    i = sc.og_part_group_index
    return sc.og_part_groups[i] if 0 <= i < len(sc.og_part_groups) else None


def active_particle(sc):
    i = sc.og_particle_index
    return sc.og_particles[i] if 0 <= i < len(sc.og_particles) else None


def _ranges():
    """(first free particle id, particle table size, first free group id, group table size): the project's sizes
    (Level > Project Settings), read at most every 2 s (draws)."""
    import time
    from .project_file import PART_FLOOR, GROUP_FLOOR, table_sizes
    hit = _IDX.get("tables")
    if hit is None or time.monotonic() - hit[0] > 2.0:
        hit = _IDX["tables"] = (time.monotonic(), table_sizes())
    return PART_FLOOR, hit[1][0], GROUP_FLOOR, hit[1][1]


def _link_check(out, what, name, names):
    if not name:
        out.append((f"{what}: no particle picked (left out)", True))
    elif name not in names:
        if name.isdigit():
            out.append((f"{what}: '{name}' isn't in this .blend: written as the game's launcher {name}", False))
        else:
            out.append((f"{what}: no particle '{name}'", True))


def group_checks(sc, g):
    """[(text, red)] for a group (cached until the scene changes)."""
    st = scene_index(sc)
    c = st["gchecks"].get(g.name)
    if c is not None:
        return c
    out, names = [], st["names"]
    if not g.items:
        out.append(("no parts: it launches nothing", True))
    for k, it in enumerate(g.items):
        _link_check(out, f"part {k + 1}", it.particle, names)
        if it.binding:
            _link_check(out, f"part {k + 1} binding", it.binding, names)
            if not any(x.particle == it.binding and x.start_dead for x in g.items):
                out.append((f"part {k + 1} binds '{it.binding}': the group needs a start-dead part launching it",
                            False))
    if g.file and g.file not in sc.og_part_files:
        out.append((f"part file '{g.file}' doesn't exist", True))
    _pf, _pm, gf, gm = _ranges()
    if g.id:
        if g.id < gf:
            out.append((f"id {g.id} is one of the game's groups (free: {gf}-{gm - 1})", True))
        elif g.id >= gm:
            out.append((f"id {g.id} is past the group table ({gm}: Level > Project Settings)", True))
        if st["group_ids"][g.id] > 1:
            out.append((f"id {g.id} is also set on another group", True))
    from .export import particles_export as PE
    out += [(t, True) for t in PE.name_problems(sc, g, lib_cached())]
    st["gchecks"][g.name] = out
    return out


def _next_targets(sc, st):
    """Names some next-launcher leads to (only read when a check needs it)."""
    t = st.get("targets")
    if t is None:
        t = st["targets"] = {n for q in sc.og_particles for n in P.launchers_of(q)}
    return t


def _is_int_trap(s):
    """An int literal in a float field without a unit (raw bits: ~0)."""
    if s.mode not in P.NUMERIC or L.FIELD.get(s.field, (0, "", "", ""))[3] != "float" or s.field in ("rot-x",):
        return False
    return any(s.is_int[k] and getattr(s, f"unit{k}") == "NONE" and not (s.mode == "STEPPED" and k == 1)
               for k in range(s.count))


def particle_checks(sc, p):
    """[(text, red)] for a particle (cached until the scene changes)."""
    st = scene_index(sc)
    c = st["pchecks"].get(p.name)
    if c is not None:
        return c
    out, names = [], st["names"]
    fields = {s.field for s in p.specs}
    if p.name in st["launched"] or p.name not in _next_targets(sc, st):
        if "a" not in fields:
            out.append(("no :a (alpha): it is invisible", True))
        if "timer" not in fields:
            out.append(("no :timer: it dies before it is drawn", True))
    else:
        out.append(("only reached by next-launcher: it keeps the fields it doesn't set", False))
    lib = lib_cached()
    for s in p.specs:
        if s.mode == "LAUNCHER":
            _link_check(out, f":{s.field}", s.launcher, names)
        elif s.mode == "SYMBOL":
            if not s.symbol:
                out.append((f":{s.field}: no command picked (left out)", True))
            elif command_where(s.symbol, lib)[1] == "missing":
                out.append((f":{s.field} '{s.symbol}': {command_where(s.symbol, lib)[0]}", True))
        elif s.mode == "TEXTURE":
            if lib is not None and lib.textures and (s.texture, s.tpage) not in lib.textures:
                out.append((f"texture '{s.texture}' ({s.tpage}) isn't one of the game's", True))
            elif s.tpage not in _ALWAYS_TPAGES:
                out.append((f"texture page '{s.tpage}' is only loaded with its level", False))
        elif s.mode == "COPY":
            b1, b2 = L.FIELD[s.field][2], L.FIELD.get(s.copy_from, (0, "", "", ""))[2]
            if b1 != b2:
                out.append((f":{s.field} copies {s.copy_from} ({b2} block): the game copies only within its "
                            f"block ({b1})", True))
        elif _is_int_trap(s):
            out.append((f":{s.field}: an int in a float field is ~0 (write it as {int(s.vals[0])}.0)", False))
    if "next-launcher" in fields and "next-time" not in fields:
        out.append(("next-launcher without :next-time: it switches at once", False))
    pf, pm, _gf, _gm = _ranges()
    if p.id:
        if p.id < pf:
            out.append((f"id {p.id} is one of the game's particles (free: {pf}-{pm - 1})", True))
        elif p.id >= pm:
            out.append((f"id {p.id} is past the particle table ({pm}: Level > Project Settings)", True))
        if st["part_ids"][p.id] > 1:
            out.append((f"id {p.id} is also set on another particle", True))
    st["pchecks"][p.name] = out
    return out


def draw_checks(l, checks):
    for text, red in checks:
        r = l.row()
        if red:
            r.alert = True
        else:
            r.enabled = False
        r.label(text=text, icon="ERROR" if red else "INFO")


def shared_warnings(sc, fname):
    """The warnings of a "with its levels" part file used by two levels loaded together (particles_export.
    shared_file_warnings: cached until the scene changes, the boundaries / project file aren't read on every draw)."""
    st = scene_index(sc)
    w = st.get("shared")
    if w is None:
        from .export import particles_export as PE
        try:
            w = PE.shared_file_warnings(sc)
        except Exception:
            w = []
        st["shared"] = w
    return [t for f, _a, _b, t in w if f == fname]


def _warn(l, text, width=60):
    """A warning (not red: the build goes on), wrapped over a few lines."""
    import textwrap
    c = l.column(align=True)
    for k, line in enumerate(textwrap.wrap(text, width)):
        c.label(text=line, icon="ERROR" if k == 0 else "BLANK1")


def item_summary(it):
    bits = [n for n, prop in (("3D", "is_3d"), ("dead", "start_dead"), ("burst", "launch_asap"),
                              ("bit1", "bit1"), ("bit6", "bit6")) if getattr(it, prop)]
    if it.binding:
        bits.append(f"> {it.binding}")
    if it.use_period:
        bits.append(f"every {it.period / 300:.3g}s")
    if it.use_hour_mask:
        bits.append("hours")
    return " ".join(bits)


# ── UI state ─────────────────────────────────────────────────────────────────

FILTERS = [("ALL", "All", "Every particle of the .blend"),
           ("GROUP", "Group", "The selected group's particles (its parts, bindings and next-launchers)"),
           ("FILE", "File", "The particles of the selected part file's groups")]


class OGPartUI(bpy.types.PropertyGroup):
    particle_filter: EnumProperty(name="Show", items=FILTERS, default="ALL")
    show_group_flags: BoolProperty(name="Flags", default=False)
    show_item_flags: BoolProperty(name="Flags", default=True)
    show_item_more: BoolProperty(name="Timing", default=False)
    fold_look: BoolProperty(name="Look", default=True)
    fold_motion: BoolProperty(name="Motion", default=True)
    fold_life: BoolProperty(name="Life", default=True)
    fold_commands: BoolProperty(name="Commands", default=True)
    fold_advanced: BoolProperty(name="Advanced", default=False)
    show_next: BoolProperty(name="Show the next particle", default=True,
                            description="Draw the next-launcher's particle under it")


def _options_changed(self, ctx):
    from .particles_preview import options_changed
    options_changed()


class OGPartOptions(bpy.types.PropertyGroup):
    """The tab's options (Options panel)."""
    show_distortion: BoolProperty(name="Show distortion", default=False, update=_options_changed,
                                  description="Draw distortion (heat wave) particles in the preview as a ring "
                                              "(their outer radius). Off: they aren't drawn")


class OGPartTexRow(bpy.types.PropertyGroup):
    tpage: StringProperty()


class OGPartPickRow(bpy.types.PropertyGroup):
    """A row of the wide picker (name: the label shown and searched)."""
    ident: StringProperty()
    icon: StringProperty()


def _tex_limit_changed(self, ctx):
    lib = lib_cached()
    if lib is not None:
        fill_textures(self, lib)


def fill_textures(wm, lib, keep=None):
    """The texture popup's rows (particle textures or all); keep = (name, tpage) to select."""
    if keep is None and 0 <= wm.og_part_tex_index < len(wm.og_part_tex):
        r = wm.og_part_tex[wm.og_part_tex_index]
        keep = (r.name, r.tpage)
    rows = particle_textures(lib) if wm.og_part_tex_limit else all_textures(lib)
    wm.og_part_tex.clear()
    sel = 0
    for i, (n, tp) in enumerate(rows):
        r = wm.og_part_tex.add()
        r.name, r.tpage = n, tp
        if keep == (n, tp):
            sel = i
    wm.og_part_tex_index = sel


# ── lists ────────────────────────────────────────────────────────────────────

def _match(pat, *texts):
    return any(pat in t.lower() for t in texts)


class OG_UL_PartFiles(bpy.types.UIList):
    def draw_item(self, ctx, layout, data, item, icon, active_data, active_propname, index=0, flt_flag=0):
        r = layout.row(align=True)
        r.prop(item, "name", text="", emboss=False, icon="FILE_SCRIPT")
        if item.loading == "ALWAYS":
            r.label(text="", icon="WORLD")


class OG_UL_PartGroups(bpy.types.UIList):
    """Part groups; the selected part file's are marked; the filter matches names and file names."""

    def draw_item(self, ctx, layout, data, item, icon, active_data, active_propname, index=0, flt_flag=0):
        sc = data
        f = active_file(sc) if sc.og_part_focus == "FILE" else None
        mark = f is not None and item.file == f.name
        r = layout.row(align=True)
        r.prop(item, "name", text="", emboss=False, icon="LAYER_ACTIVE" if mark else "PARTICLES")
        if item.file:
            s = r.row()
            s.alignment = "RIGHT"
            s.active = mark or f is None
            s.label(text=item.file)

    def filter_items(self, ctx, data, propname):
        items = getattr(data, propname)
        pat = self.filter_name.lower().strip("*")
        flt = []
        if pat:
            inv = self.use_filter_invert
            flt = [self.bitflag_filter_item if _match(pat, g.name, g.file) != inv else 0 for g in items]
        order = bpy.types.UI_UL_list.sort_items_by_name(items, "name") if self.use_filter_sort_alpha else []
        return flt, order


class OG_UL_PartItems(bpy.types.UIList):
    def draw_item(self, ctx, layout, data, item, icon, active_data, active_propname, index=0, flt_flag=0):
        st = scene_index(ctx.scene)
        r = layout.row(align=True)
        name = r.row(align=True)
        if item.particle not in st["names"] and not item.particle.isdigit():
            name.alert = True
        name.label(text=item.particle or "(no particle)", icon="PARTICLE_DATA")
        s = r.row()
        s.alignment = "RIGHT"
        s.active = False
        s.label(text=item_summary(item))


class OG_UL_Particles(bpy.types.UIList):
    """Particles: all, the selected group's or the selected file's (the panel's Show switch)."""

    def draw_item(self, ctx, layout, data, item, icon, active_data, active_propname, index=0, flt_flag=0):
        r = layout.row(align=True)
        r.prop(item, "name", text="", emboss=False, icon="PARTICLE_DATA")
        s = r.row()
        s.alignment = "RIGHT"
        s.active = False
        s.label(text=(f"id {item.id}" if item.id else "auto") + f"  {len(item.specs)}")

    def filter_items(self, ctx, data, propname):
        items = getattr(data, propname)
        sc = ctx.scene
        mode = sc.og_part_ui.particle_filter
        pat = self.filter_name.lower().strip("*")
        st = scene_index(sc)
        keep = None
        if mode == "GROUP":
            g = active_group(sc)
            keep = set(chain_of(sc, g, st)) if g is not None else set()
        elif mode == "FILE":
            f = active_file(sc)
            keep = file_parts(sc, f.name, st) if f is not None else set()
        key = (mode, pat, self.use_filter_invert, sc.og_part_group_index, sc.og_part_file_index)
        flt = st["flt"].get(key)
        if flt is None:
            flt = []
            if keep is not None or pat:
                inv, bit = self.use_filter_invert, self.bitflag_filter_item
                flt = [bit if (keep is None or p.name in keep) and (not pat or (pat in p.name.lower()) != inv)
                       else 0 for p in items]
            st["flt"][key] = flt
        order = bpy.types.UI_UL_list.sort_items_by_name(items, "name") if self.use_filter_sort_alpha else []
        return flt, order


class OG_UL_PartTextures(bpy.types.UIList):
    def draw_item(self, ctx, layout, data, item, icon, active_data, active_propname, index=0, flt_flag=0):
        r = layout.row(align=True)
        ic = tex_icon(item.tpage, item.name)
        if ic:
            r.label(text=item.name, icon_value=ic)
        else:
            r.label(text=item.name, icon="TEXTURE")
        s = r.row()
        s.alignment = "RIGHT"
        s.active = False
        s.label(text=item.tpage)

    def filter_items(self, ctx, data, propname):
        items = getattr(data, propname)
        pat = (ctx.window_manager.og_part_tex_search or self.filter_name).lower().strip("*")
        if not pat:
            return [], []
        bit = self.bitflag_filter_item
        return [bit if _match(pat, t.name, t.tpage) else 0 for t in items], []


# ── the wide picker (invoke_search_popup can't be widened: long group / particle names) ─────────────────────

PICK_WIDTH = 720


def short_group(name):
    """A group's name as shown / searched: without the "group-" every group starts with."""
    return name[6:] if name.startswith("group-") else name


def _pick_terms(pat):
    return [t for t in pat.lower().replace("*", " ").split() if t]


def pick_matches(wm):
    """Indices of the picker's rows matching its search (every word, in any order)."""
    terms = _pick_terms(wm.og_part_pick_search)
    return [i for i, r in enumerate(wm.og_part_pick) if all(t in r.name.lower() for t in terms)]


class OG_UL_PartPick(bpy.types.UIList):
    def draw_item(self, ctx, layout, data, item, icon, active_data, active_propname, index=0, flt_flag=0):
        layout.label(text=item.name, icon=item.icon or "NONE")

    def filter_items(self, ctx, data, propname):
        items = getattr(data, propname)
        terms = _pick_terms(ctx.window_manager.og_part_pick_search)
        if not terms:
            return [], []
        bit = self.bitflag_filter_item
        return [bit if all(t in r.name.lower() for t in terms) else 0 for r in items], []


class _WidePick:
    """A search popup as a wide dialog (search field + list; OK / Enter takes the selected row, or the first match
    of the search). The operator's enum (pick_prop) keeps working for scripts; _rows -> [(ident, label, icon)].
    The operators declare picked: BoolProperty(options={"HIDDEN", "SKIP_SAVE"}) (opened as a dialog)."""
    pick_prop = ""

    def _rows(self, ctx):
        return []

    def _pick_open(self, ctx):
        wm = ctx.window_manager
        wm.og_part_pick.clear()
        wm.og_part_pick_search = ""
        for ident, label, icon in self._rows(ctx):
            r = wm.og_part_pick.add()
            r.name, r.ident, r.icon = label, ident, icon
        wm.og_part_pick_index = 0
        self.picked = True
        return wm.invoke_props_dialog(self, width=PICK_WIDTH)

    def draw(self, ctx):
        wm = ctx.window_manager
        l = self.layout
        l.prop(wm, "og_part_pick_search", text="", icon="VIEWZOOM")
        l.template_list("OG_UL_PartPick", "og_part_pick", wm, "og_part_pick", wm, "og_part_pick_index", rows=16)
        n = len(pick_matches(wm))
        _grey(l, f"{n} of {len(wm.og_part_pick)}: pick one and OK (Enter: the selected one, or the first match)",
              "BLANK1")

    def _take_pick(self, ctx):
        """The picked row into the enum (False: nothing to take)."""
        if not self.picked:
            return True
        wm = ctx.window_manager
        hits = pick_matches(wm)
        i = wm.og_part_pick_index
        if i not in hits:
            if not hits:
                return False
            i = hits[0]
        try:
            setattr(self, self.pick_prop, wm.og_part_pick[i].ident)
        except TypeError:
            return False
        return True


# ── operators ────────────────────────────────────────────────────────────────

def _spec(sc, particle, index):
    p = sc.og_particles.get(particle)
    return p.specs[index] if p is not None and 0 <= index < len(p.specs) else None


_ENUMS: dict = {}       # (Blender keeps no copy of dynamic enum strings)


def _keep(key, items):
    _ENUMS[key] = items
    return items


def _game_group_items(self, ctx):
    lib = lib_cached()
    if lib is None:
        return _keep("gg", [("__none", "(the game's particles aren't read)", "")])
    return _keep("gg", [(n, f"{short_group(n)}  ({Path(lib.groups[n]['file']).stem})", lib.groups[n]["file"])
                        for n in sorted(lib.groups) if len(n) < 64])


class OG_OT_PartGroupPickGame(_WidePick, bpy.types.Operator):
    """Add a copy of one of the game's part groups, with all its particles (a template to edit)"""
    bl_idname = "og.part_group_pick_game"
    bl_label = "Group From Game"
    bl_options = {"REGISTER", "UNDO"}
    bl_property = "group"
    pick_prop = "group"
    group: EnumProperty(name="Game group", items=_game_group_items)
    picked: BoolProperty(options={"HIDDEN", "SKIP_SAVE"})

    def _rows(self, ctx):
        lib = lib_cached()
        return [(n, f"{short_group(n)}    ({Path(lib.groups[n]['file']).stem}, {len(lib.groups[n]['items'])} parts)",
                 "PARTICLES") for n in sorted(lib.groups, key=short_group) if len(n) < 64]

    def invoke(self, ctx, event):
        if get_lib(self) is None:
            return {"CANCELLED"}
        return self._pick_open(ctx)

    def execute(self, ctx):
        lib = get_lib(self)
        if lib is None or not self._take_pick(ctx) or self.group not in lib.groups:
            return {"CANCELLED"}
        sc = ctx.scene
        g, added, missing = P.group_from_game(sc, lib, self.group)
        f = active_file(sc)
        if sc.og_part_focus == "FILE" and f is not None:
            g.file = f.name
        sc.og_part_group_index = len(sc.og_part_groups) - 1
        if g.items:
            g.item_index = 0
        touch()
        msg = f"{g.name}: {len(g.items)} part(s), {added} particle(s) added"
        if missing:
            self.report({"WARNING"}, msg + f"; the game never defines launcher(s) {', '.join(map(str, missing))}")
        else:
            self.report({"INFO"}, msg)
        return {"FINISHED"}


def _game_file_items(self, ctx):
    lib = lib_cached()
    if lib is None:
        return _keep("gf", [("__all", "(the game's particles aren't read)", "")])
    files = sorted(lib.files)
    _ENUMS["gf_files"] = files
    return _keep("gf", [("__all", f"All files  ({len(lib.parts)} particles)", "Every particle of the game")]
                 + [(f"F{i}", f"{Path(f).stem}  ({len(lib.files[f]['parts'])})", f)
                    for i, f in enumerate(files) if lib.files[f]["parts"]])


class OG_OT_PartImportPick(_WidePick, bpy.types.Operator):
    """Copy the game's particles of one file (or of every file) into the list, named by their game ids (ones
    already here are kept)"""
    bl_idname = "og.part_import_pick"
    bl_label = "Import Game Particles"
    bl_options = {"REGISTER", "UNDO"}
    bl_property = "file"
    pick_prop = "file"
    file: EnumProperty(name="Game file", items=_game_file_items)
    picked: BoolProperty(options={"HIDDEN", "SKIP_SAVE"})

    def _rows(self, ctx):
        lib = lib_cached()
        files = _ENUMS.get("gf_files") or sorted(lib.files)
        _ENUMS["gf_files"] = files
        rows = [("__all", f"All files  ({len(lib.parts)} particles)", "WORLD")]
        rows += sorted(((f"F{i}", f"{Path(f).stem}    ({len(lib.files[f]['parts'])} particles, "
                                  f"{len(lib.files[f]['groups'])} groups; {f})", "FILE_SCRIPT")
                        for i, f in enumerate(files) if lib.files[f]["parts"]), key=lambda r: r[1])
        return rows

    def invoke(self, ctx, event):
        if get_lib(self) is None:
            return {"CANCELLED"}
        return self._pick_open(ctx)

    def execute(self, ctx):
        lib = get_lib(self)
        if lib is None or not self._take_pick(ctx):
            return {"CANCELLED"}
        if self.file == "__all":
            pids = sorted(lib.parts)
        else:
            files = _ENUMS.get("gf_files") or sorted(lib.files)
            pids = lib.files[files[int(self.file[1:])]]["parts"]
        sc = ctx.scene
        added = sum(P.particle_from_game(sc, lib, pid)[1] for pid in pids)
        touch()
        self.report({"INFO"}, f"{added} particle(s) added, {len(pids) - added} already here")
        return {"FINISHED"}


TARGETS = [("ITEM", "Part's particle", ""), ("BINDING", "Part's binding", ""),
           ("LAUNCHER", "Next launcher", ""), ("ADD_ITEM", "New part", "")]


def _particle_items(self, ctx):
    sc = ctx.scene
    head = [("__new", "(New particle)", "A new particle (a small visible puff to start from)")] \
        if self.target == "ADD_ITEM" else [("__none", "(none)", "No particle")]
    return _keep("pp", head + [(f"P{i}", p.name + (f"  ({Path(p.source).stem})" if p.source else ""),
                                f"{len(p.specs)} spec(s)") for i, p in enumerate(sc.og_particles)])


def _new_particle(sc, base):
    p = sc.og_particles.add()
    p.name = base                                     # (cleaned, made unique)
    for s in P.STARTER:
        P.spec_from_goal(p.specs.add(), s)
    return p


class OG_OT_PartPickParticle(_WidePick, bpy.types.Operator):
    """Pick a particle (searchable)"""
    bl_idname = "og.part_pick_particle"
    bl_label = "Pick Particle"
    bl_options = {"REGISTER", "UNDO"}
    bl_property = "choice"
    pick_prop = "choice"
    target: EnumProperty(items=TARGETS, options={"HIDDEN", "SKIP_SAVE"})
    group: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    particle: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    index: IntProperty(default=-1, options={"HIDDEN", "SKIP_SAVE"})
    choice: EnumProperty(name="Particle", items=_particle_items)
    picked: BoolProperty(options={"HIDDEN", "SKIP_SAVE"})

    def _rows(self, ctx):
        sc = ctx.scene
        head = [("__new", "(New particle: a small visible puff to start from)", "FILE_NEW")] \
            if self.target == "ADD_ITEM" else [("__none", "(none)", "X")]
        return head + [(f"P{i}", p.name + (f"    ({Path(p.source).stem}, {len(p.specs)} specs)" if p.source
                                           else f"    ({len(p.specs)} specs)"), "PARTICLE_DATA")
                       for i, p in enumerate(sc.og_particles)]

    def invoke(self, ctx, event):
        return self._pick_open(ctx)

    def execute(self, ctx):
        sc = ctx.scene
        if not self._take_pick(ctx):
            return {"CANCELLED"}
        c = self.choice
        if c.startswith("P"):
            i = int(c[1:])
            if not 0 <= i < len(sc.og_particles):
                return {"CANCELLED"}
            name = sc.og_particles[i].name
        else:
            name = ""
        if self.target in ("ITEM", "BINDING", "ADD_ITEM"):
            g = sc.og_part_groups.get(self.group) or active_group(sc)
            if g is None:
                return {"CANCELLED"}
            if self.target == "ADD_ITEM":
                if c == "__new":
                    name = _new_particle(sc, f"{g.name}-part").name
                it = g.items.add()
                it.particle = name
                g.item_index = len(g.items) - 1
            else:
                i = self.index if 0 <= self.index < len(g.items) else g.item_index
                if not 0 <= i < len(g.items):
                    return {"CANCELLED"}
                setattr(g.items[i], "particle" if self.target == "ITEM" else "binding", name)
                if self.target == "ITEM":
                    g.item_index = i
        else:
            s = _spec(sc, self.particle, self.index)
            if s is None:
                return {"CANCELLED"}
            s.mode, s.launcher = "LAUNCHER", name
        touch()
        return {"FINISHED"}


class OG_OT_PartItemNew(bpy.types.Operator):
    """Add a new particle (a small visible puff to start from) and a part of this group launching it"""
    bl_idname = "og.part_item_new"
    bl_label = "New Particle Part"
    bl_options = {"REGISTER", "UNDO"}
    group: StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    def execute(self, ctx):
        sc = ctx.scene
        g = sc.og_part_groups.get(self.group) or active_group(sc)
        if g is None:
            return {"CANCELLED"}
        p = _new_particle(sc, f"{g.name}-part")
        it = g.items.add()
        it.particle = p.name
        g.item_index = len(g.items) - 1               # (selects the new particle too)
        touch()
        return {"FINISHED"}


def _command_items(self, ctx):
    s = _spec(ctx.scene, self.particle, self.index)
    kind = s.field if s is not None and s.field in ("func", "birth-func") else "func"
    lib = lib_cached()
    names = set(COMMANDS) if lib is None else set(lib.funcs)
    out = [("__none", "(none)", "No command")]
    for n in sorted(names):
        k = lib.funcs[n]["kind"] if lib is not None else COMMANDS[n][0]
        if k != kind or len(n) > 63:
            continue
        d = command_desc(n)
        where = command_where(n, lib)[0]
        out.append((n, f"{n}  - {d}" if d else n, "; ".join(x for x in (d, where) if x)))
    return _keep("cmd", out)


class OG_OT_PartPickCommand(_WidePick, bpy.types.Operator):
    """Pick a command the game's particles use (func: every frame; birth-func: once at launch)"""
    bl_idname = "og.part_pick_command"
    bl_label = "Pick Command"
    bl_options = {"REGISTER", "UNDO"}
    bl_property = "command"
    pick_prop = "command"
    particle: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    index: IntProperty(default=-1, options={"HIDDEN", "SKIP_SAVE"})
    command: EnumProperty(name="Command", items=_command_items)
    picked: BoolProperty(options={"HIDDEN", "SKIP_SAVE"})

    def _rows(self, ctx):
        lib = lib_cached()
        rows = []
        for n, lab, _d in _command_items(self, ctx):
            if n == "__none":
                rows.append((n, lab, "X"))
                continue
            st = command_where(n, lib)[1]
            rows.append((n, lab + ("  [always loaded]" if st == "always" else ""),
                         "CHECKMARK" if st == "always" else ("ERROR" if st == "missing" else "SCRIPT")))
        return rows

    def invoke(self, ctx, event):
        get_lib()                                     # (the game's list when it can be read; else the known ones)
        return self._pick_open(ctx)

    def execute(self, ctx):
        s = _spec(ctx.scene, self.particle, self.index)
        if s is None or not self._take_pick(ctx):
            return {"CANCELLED"}
        s.mode, s.symbol = "SYMBOL", "" if self.command == "__none" else self.command
        touch()
        return {"FINISHED"}


def _field_items(self, ctx):
    p = ctx.scene.og_particles.get(self.particle) or active_particle(ctx.scene)
    have = {s.field for s in p.specs} if p is not None else set()
    out = [(k, lab, "Adds " + ", ".join(f for f in fs if f not in have), "PLUS", i)
           for i, (k, lab, fs) in enumerate(SPEC_SETS) if sum(f not in have for f in fs) > 1]
    out += [(f[1], f[1], FIELD_DESC.get(f[1], ""), "BLANK1", 100 + f[0]) for f in L.FIELDS if f[1] not in have]
    return _keep("fields", out or [("__none", "(every field is set)", "", "BLANK1", 0)])


class OG_OT_PartPickField(bpy.types.Operator):
    """Add a spec (a field the particle sets; searchable; the sets add x / y / z ... at once)"""
    bl_idname = "og.part_pick_field"
    bl_label = "Add Spec"
    bl_options = {"REGISTER", "UNDO"}
    bl_property = "field"
    particle: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    field: EnumProperty(name="Field", items=_field_items)

    def invoke(self, ctx, event):
        ctx.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

    def execute(self, ctx):
        p = ctx.scene.og_particles.get(self.particle) or active_particle(ctx.scene)
        if p is None or self.field == "__none":
            return {"CANCELLED"}
        fields = next((fs for k, _l, fs in SPEC_SETS if k == self.field), (self.field,))
        added = [f for f in fields if P.add_spec(p, f) is not None]
        if not added:
            return {"CANCELLED"}
        p.spec_index = next(i for i, s in enumerate(p.specs) if s.field == added[0])
        touch()
        return {"FINISHED"}


class OG_OT_PartPickTexture(bpy.types.Operator):
    """Pick a game texture for this particle"""
    bl_idname = "og.part_pick_texture"
    bl_label = "Pick Texture"
    bl_options = {"REGISTER", "UNDO"}
    particle: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    index: IntProperty(default=-1, options={"HIDDEN", "SKIP_SAVE"})

    def invoke(self, ctx, event):
        s = _spec(ctx.scene, self.particle, self.index)
        lib = get_lib(self)
        if s is None or lib is None:
            return {"CANCELLED"}
        wm = ctx.window_manager
        wm.og_part_tex_search = ""
        keep = (s.texture, s.tpage) if s.mode == "TEXTURE" else None
        if keep is not None and keep not in set(particle_textures(lib)) and wm.og_part_tex_limit:
            wm["og_part_tex_limit"] = False           # (its texture isn't a particle one: show all; no callback)
        fill_textures(wm, lib, keep)
        return wm.invoke_props_dialog(self, width=460)

    def draw(self, ctx):
        draw_texture_browser(self.layout, ctx)

    def execute(self, ctx):
        s = _spec(ctx.scene, self.particle, self.index)
        wm = ctx.window_manager
        if s is None or not 0 <= wm.og_part_tex_index < len(wm.og_part_tex):
            return {"CANCELLED"}
        r = wm.og_part_tex[wm.og_part_tex_index]
        s.mode, s.texture, s.tpage = "TEXTURE", r.name, r.tpage
        touch()
        return {"FINISHED"}


def draw_texture_browser(l, ctx):
    wm = ctx.window_manager
    r = l.row(align=True)
    r.prop(wm, "og_part_tex_limit")
    r.prop(wm, "og_part_tex_search", text="", icon="VIEWZOOM")
    l.template_list("OG_UL_PartTextures", "og_part_tex", wm, "og_part_tex", wm, "og_part_tex_index", rows=12)
    if 0 <= wm.og_part_tex_index < len(wm.og_part_tex):
        t = wm.og_part_tex[wm.og_part_tex_index]
        ic = tex_icon(t.tpage, t.name)
        b = l.box()
        if ic:
            b.template_icon(icon_value=ic, scale=6.0)
        b.label(text=f"{t.name}  ({t.tpage})", icon="TEXTURE")
        if t.tpage not in _ALWAYS_TPAGES:
            g = b.row(); g.enabled = False
            g.label(text=f"The {t.tpage} page is only loaded with its level", icon="INFO")
    if _tex_root() is None:
        g = l.row(); g.enabled = False; g.scale_y = 0.7
        g.label(text="No texture PNGs extracted (decompiler save_texture_pngs): names only", icon="INFO")


class OG_OT_PartSelect(bpy.types.Operator):
    """Select this particle in the Particles list"""
    bl_idname = "og.part_select"
    bl_label = "Select Particle"
    particle: StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    def execute(self, ctx):
        sc = ctx.scene
        i = sc.og_particles.find(self.particle)
        if i < 0:
            self.report({"WARNING"}, f"No particle '{self.particle}' here")
            return {"CANCELLED"}
        sc.og_particle_index = i
        return {"FINISHED"}


class OG_OT_PartLoadLibrary(bpy.types.Operator):
    """Read the game's particles (groups, particles, textures, commands) from the install's GOAL source: the
    pickers list them and the checks use them"""
    bl_idname = "og.part_load_library"
    bl_label = "Read the Game's Particles"

    def execute(self, ctx):
        try:
            lib = L.library()
        except Exception as e:
            self.report({"ERROR"}, f"Can't read the game's particles (check the add-on's data path): {e}")
            return {"CANCELLED"}
        touch()
        self.report({"INFO"}, f"{len(lib.groups)} groups, {len(lib.parts)} particles, {len(lib.textures)} "
                              f"textures, {len(lib.funcs)} commands")
        return {"FINISHED"}


class OG_OT_PartFieldInfo(bpy.types.Operator):
    """What this field does"""
    bl_idname = "og.part_field_info"
    bl_label = "Field"
    bl_options = {"INTERNAL"}
    field: StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def description(cls, ctx, props):
        f = L.FIELD.get(props.field)
        return FIELD_DESC.get(props.field, props.field) + (f"  ({f[2]} block)" if f else "")

    def execute(self, ctx):
        self.report({"INFO"}, f":{self.field}: {FIELD_DESC.get(self.field, '')}")
        return {"FINISHED"}


class OG_OT_PartPlace(bpy.types.Operator):
    """Place a part-spawner playing this group in the active level at the 3D cursor"""
    bl_idname = "og.part_place"
    bl_label = "Place in Level"
    bl_options = {"REGISTER", "UNDO"}
    group: StringProperty(options={"HIDDEN", "SKIP_SAVE"}, description="The group (empty: the active one)")

    def execute(self, ctx):
        sc = ctx.scene
        g = sc.og_part_groups.get(self.group) if self.group else active_group(sc)
        from .collections import _active_level_col, select_only
        if g is None or not g.name or _active_level_col(sc) is None:
            self.report({"ERROR"}, "Needs a part group and a level")
            return {"CANCELLED"}
        from .operators.spawn import make_actor
        o = make_actor(ctx, "part-spawner", sc.cursor.location, variant="blend", variant_sub=g.name)
        o[P.BLEND_GROUP_KEY] = g.name                  # (This .blend's particles: the group by name)
        o.pop("_og_no_preview", None)
        select_only(o, ctx)
        self.report({"INFO"}, f"Added {o.name} ({g.name})")
        return {"FINISHED"}


class OG_OT_PartExportText(bpy.types.Operator):
    """Write this group and its particles as GOAL text (the clipboard and / or a Text in the .blend)"""
    bl_idname = "og.part_export_text"
    bl_label = "Export Text"
    bl_options = {"REGISTER"}
    group: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    group_id: IntProperty(name="Group id", min=1, max=P.ID_MAX, description="The group's id (defpartgroup :id)")
    first_id: IntProperty(name="First particle id", min=1, max=P.ID_MAX,
                          description="The group's particles without an id of their own get ids from here, in "
                                      "chain order (parts, bindings, next-launchers)")
    clipboard: BoolProperty(name="Copy to the clipboard", default=True)
    text_block: BoolProperty(name="Into a Text (Text Editor)", default=True)

    def invoke(self, ctx, event):
        g = ctx.scene.og_part_groups.get(self.group) or active_group(ctx.scene)
        if g is None:
            return {"CANCELLED"}
        self.group = g.name
        pf, _pm, gf, _gm = _ranges()
        self.group_id = g.id or gf
        self.first_id = pf
        return ctx.window_manager.invoke_props_dialog(self, width=360)

    def draw(self, ctx):
        l = self.layout
        l.prop(self, "group_id")
        l.prop(self, "first_id")
        l.prop(self, "clipboard")
        l.prop(self, "text_block")
        g = l.row(); g.enabled = False; g.scale_y = 0.7
        g.label(text="Particles with their own id keep it", icon="INFO")

    def execute(self, ctx):
        sc = ctx.scene
        g = sc.og_part_groups.get(self.group) or active_group(sc)
        if g is None:
            return {"CANCELLED"}
        probs = []
        text = P.group_code(sc, g, self.group_id, self.first_id, probs)
        if self.clipboard:
            ctx.window_manager.clipboard = text
        if self.text_block:
            name = f"{g.name}.gc"
            t = bpy.data.texts.get(name) or bpy.data.texts.new(name)
            t.clear()
            t.write(text + "\n")
        where = " and ".join(w for w, on in (("the clipboard", self.clipboard),
                                             (f"Text '{g.name}.gc'", self.text_block)) if on) or "nowhere"
        if probs:
            self.report({"WARNING"}, f"{g.name} written to {where}; " + "; ".join(probs[:3])
                        + (f" (+{len(probs) - 3})" if len(probs) > 3 else ""))
        else:
            self.report({"INFO"}, f"{g.name} written to {where}")
        return {"FINISHED"}


# ── drawing ──────────────────────────────────────────────────────────────────

def _grey(l, text, icon="INFO"):
    g = l.row()
    g.enabled = False
    g.scale_y = 0.7
    g.label(text=text, icon=icon)


def _id_row(l, data):
    r = l.row(align=True)
    r.prop(data, "id")
    if not data.id:
        s = r.row()
        s.active = False
        s.label(text="auto")


def _fold(l, ui, prop, text, icon="NONE"):
    """A collapsible header; True when open."""
    on = getattr(ui, prop)
    r = l.row(align=True)
    r.prop(ui, prop, text=text, emboss=False, icon="TRIA_DOWN" if on else "TRIA_RIGHT")
    if icon != "NONE":
        r.label(text="", icon=icon)
    return on


def _opt_row(l, data, use, prop, text=None):
    r = l.row(align=True)
    r.prop(data, use, text="")
    s = r.row(align=True)
    s.active = getattr(data, use)
    if text is None:
        s.prop(data, prop)
    else:
        s.prop(data, prop, text=text)


_VAL_LABELS = {"FIXED": ("",), "RANDOM": ("from", "+ up to", "x"), "STEPPED": ("from", "steps 0..", "x")}


def value_hint(s):
    """A friendly reading of a value (per tick / per frame -> per second)."""
    if s.mode not in ("FIXED", "RANDOM") or s.count < 1:
        return ""
    v, u, f = s.vals[0], s.unit0, s.field
    if f.startswith("vel-") and u == "METERS":
        return f"= {v * 300:.3g} m/s"
    if f.startswith("scalevel-") and u == "METERS":
        return f"= {v * 300:.3g} m/s growth"
    if f.startswith("rotvel-") and u == "DEGREES":
        return f"= {v * 300:.3g} deg/s"
    if f.startswith("accel-") and u == "METERS":
        return f"= {v * 18000:.3g} m/s2"      # (added to the per-tick velocity once a frame: × 60 × 300)
    if f.startswith("fade-"):
        return f"= {v * 300:.3g} per second"
    if f == "num":
        return f"= {v * 60:.3g} per second"
    return ""


MAX_NEXT_DEPTH = 4


def draw_spec(l, ctx, p, i, s, depth=0, chain=()):
    """One spec row: field (tooltip: what it does), its form, the values, delete; a next-launcher's particle under
    it."""
    col = l.column(align=True)
    r = col.row(align=True)
    sp = r.split(factor=0.4, align=True)
    a = sp.row(align=True)
    op = a.operator("og.part_field_info", text=s.field, emboss=False)
    op.field = s.field
    b = sp.row(align=True)
    kind = L.FIELD.get(s.field, (0, "", "", "float"))[3]
    m = s.mode
    if m in P.NUMERIC or (m == "COPY" and kind in ("float", "int")):
        b.prop(s, "num_mode", text="")
    else:
        b.label(text={"TEXTURE": "texture", "SYMBOL": "command", "FLAGS": "flags", "LAUNCHER": "particle",
                      "SOUND": "sound (GOAL)", "RAW": "GOAL text", "COPY": "copy"}.get(m, m.lower()))
    x = r.operator("og.part_spec_remove", text="", icon="X", emboss=False)
    x.particle, x.index = p.name, i
    if m in P.NUMERIC:
        labels = _VAL_LABELS[m]
        vr = col.row(align=True)
        for k in range(s.count):
            cell = vr.row(align=True)
            cell.prop(s, "vals", index=k, text=labels[k] if k < len(labels) else "")
            if not (m == "STEPPED" and k == 1):
                u = cell.row(align=True)
                u.scale_x = 0.75
                u.prop(s, f"unit{k}", text="")
        h = value_hint(s)
        if h:
            _grey(col, h, "BLANK1")
    elif m == "COPY":
        col.prop(s, "copy_from", text="Copy of")
    elif m == "TEXTURE":
        rr = col.row(align=True)
        ic = tex_icon(s.tpage, s.texture, load=False)
        if ic:
            op = rr.operator("og.part_pick_texture", text=s.texture or "(pick)", icon_value=ic)
        else:
            op = rr.operator("og.part_pick_texture", text=s.texture or "(pick)", icon="TEXTURE")
        op.particle, op.index = p.name, i
        t = rr.row()
        t.active = False
        t.label(text=s.tpage)
    elif m == "SYMBOL":
        op = col.operator("og.part_pick_command", text=s.symbol or "(pick a command)", icon="SCRIPT")
        op.particle, op.index = p.name, i
        if s.symbol:
            d = command_desc(s.symbol)
            if d:
                _grey(col, d, "BLANK1")
            where, state = command_where(s.symbol, lib_cached())
            if state == "missing":
                rr = col.row()
                rr.alert = True
                rr.label(text=where, icon="ERROR")
            elif state:
                _grey(col, where, "CHECKMARK" if state == "always" else "FILE_SCRIPT")
    elif m == "FLAGS":
        grid = col.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
        for n, _d in L.SP_FLAGS:
            grid.prop_enum(s, "flags", n, text=FLAG_LABELS.get(n, n))
    elif m == "LAUNCHER":
        rr = col.row(align=True)
        missing = bool(s.launcher) and s.launcher not in ctx.scene.og_particles
        if missing or not s.launcher:
            rr.alert = True
        op = rr.operator("og.part_pick_particle", text=s.launcher or "(pick a particle)", icon="PARTICLE_DATA")
        op.target, op.particle, op.index = "LAUNCHER", p.name, i
        if s.launcher and not missing:
            rr.operator("og.part_select", text="", icon="RESTRICT_SELECT_OFF").particle = s.launcher
        ui = ctx.scene.og_part_ui
        rr.prop(ui, "show_next", text="", icon="DOWNARROW_HLT" if ui.show_next else "RIGHTARROW")
        q = ctx.scene.og_particles.get(s.launcher) if s.launcher else None
        if q is not None and ui.show_next:
            if q.name in chain or q.name == p.name:
                _grey(col, f"then back to '{q.name}' (a loop: fine)", "LOOP_BACK")
            elif depth >= MAX_NEXT_DEPTH:
                _grey(col, f"then '{q.name}' ... (select it to see more)", "BLANK1")
            else:
                draw_next(col, ctx, q, depth + 1, tuple(chain) + (p.name,))
    else:
        col.prop(s, "raw", text="")


def draw_next(l, ctx, q, depth, chain):
    """The particle a next-launcher switches to, under it (same options)."""
    box = l.box()
    r = box.row(align=True)
    r.label(text=f"Then: {q.name}", icon="FORWARD")
    op = r.operator("og.part_pick_field", text="", icon="ADD")
    op.particle = q.name
    r.operator("og.part_select", text="", icon="RESTRICT_SELECT_OFF").particle = q.name
    if not q.specs:
        _grey(box, "no specs", "BLANK1")
    for j, t in enumerate(q.specs):
        draw_spec(box, ctx, q, j, t, depth, chain)


def draw_specs(l, ctx, p):
    ui = ctx.scene.og_part_ui
    by = {k: [] for k, _t, _i in FOLDS}
    for i, s in enumerate(p.specs):
        by[FIELD_FOLD.get(s.field, "ADVANCED")].append((i, s))
    for key, label, icon in FOLDS:
        rows = by[key]
        if not rows:
            continue
        if not _fold(l, ui, "fold_" + key.lower(), f"{label} ({len(rows)})", icon):
            continue
        box = l.box()
        for i, s in rows:
            draw_spec(box, ctx, p, i, s, 0, (p.name,))


# ── panels (the OpenGOAL Particles tab) ──────────────────────────────────────

class _Tab:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "OpenGOAL Particles"


# The sidebar's tab order: Blender sorts every panel of the region by bl_order (then registration order) and shows
# the tabs in the order of their first panel. The OpenGOAL tab starts at 0, the OpenGOAL Actors tab at 1
# (custom_actors.OG_PT_CaList): this tab's panels start above every Actors panel's (1-9), so it comes after both.
TAB_ORDER = 20          # (the Preview panel: TAB_ORDER - 1, its first)


def _move(c, what):
    c.operator("og.part_move", text="", icon="TRIA_UP").what = what
    op = c.operator("og.part_move", text="", icon="TRIA_DOWN")
    op.what, op.direction = what, "DOWN"


class OG_PT_PartLists(_Tab, bpy.types.Panel):
    bl_label = "Part Files & Groups"
    bl_idname = "OG_PT_part_lists"
    bl_order = TAB_ORDER

    def draw(self, ctx):
        sc = ctx.scene
        l = self.layout
        l.label(text="Part files", icon="FILE_SCRIPT")
        r = l.row()
        r.template_list("OG_UL_PartFiles", "", sc, "og_part_files", sc, "og_part_file_index", rows=3)
        c = r.column(align=True)
        c.operator("og.part_file_add", text="", icon="ADD")
        c.operator("og.part_file_remove", text="", icon="REMOVE")
        c.separator()
        _move(c, "FILES")
        l.label(text="Part groups", icon="PARTICLES")
        r = l.row()
        r.template_list("OG_UL_PartGroups", "", sc, "og_part_groups", sc, "og_part_group_index", rows=5)
        c = r.column(align=True)
        f = active_file(sc) if sc.og_part_focus == "FILE" else None
        c.operator("og.part_group_add", text="", icon="ADD").file = f.name if f is not None else ""
        c.operator("og.part_group_pick_game", text="", icon="IMPORT")
        c.operator("og.part_group_remove", text="", icon="REMOVE")
        c.separator()
        _move(c, "GROUPS")
        if f is not None:
            _grey(l, f"Marked: the groups of {f.name} (new groups go in it)", "LAYER_ACTIVE")


class OG_PT_PartFile(_Tab, bpy.types.Panel):
    bl_label = "Part File"
    bl_idname = "OG_PT_part_file"
    bl_order = TAB_ORDER + 1

    @classmethod
    def poll(cls, ctx):
        sc = ctx.scene
        return sc.og_part_focus == "FILE" and active_file(sc) is not None

    def draw(self, ctx):
        sc = ctx.scene
        f = active_file(sc)
        l = self.layout
        l.prop(f, "name")
        l.prop(f, "loading", expand=True)
        ng = sum(1 for g in sc.og_part_groups if g.file == f.name)
        nparts = len(file_parts(sc, f.name))
        b = l.box()
        b.label(text=f"This part file contains {ng} particle group{'s' * (ng != 1)} and {nparts} "
                     f"particle{'s' * (nparts != 1)}", icon="INFO")
        _grey(b, f"Written as levels/level-tools/lt-part-{f.name}.gc", "FILE_SCRIPT")
        _grey(b, dict((k, d) for k, _n, d in P.LOADING)[f.loading], "BLANK1")
        if f.loading == "LEVEL":
            _grey(b, "Only written while a level of this .blend uses one of its groups", "BLANK1")
        from .export import particles_export as PE
        draw_checks(l, [(t, True) for t in PE.file_problems(sc, f)])
        if f.loading == "LEVEL":
            for t in shared_warnings(sc, f.name):
                _warn(l, t)
        if not ng:
            _grey(l, "No groups yet: add one here, or set a group's File to this one")


class OG_PT_PartGroup(_Tab, bpy.types.Panel):
    bl_label = "Part Group"
    bl_idname = "OG_PT_part_group"
    bl_order = TAB_ORDER + 2

    @classmethod
    def poll(cls, ctx):
        sc = ctx.scene
        return sc.og_part_focus == "GROUP" and active_group(sc) is not None

    def draw(self, ctx):
        sc = ctx.scene
        g = active_group(sc)
        ui = sc.og_part_ui
        l = self.layout
        l.prop(g, "name")
        l.prop(g, "file_pick")
        if not g.file:
            _grey(l, "None: copied into each level using it (<level>-part.gc, the level's ids)")
        l.operator("og.part_place", icon="EMPTY_SINGLE_ARROW").group = g.name
        l.operator("og.part_export_text", icon="COPYDOWN").group = g.name
        if g.source:
            _grey(l, f"From the game: {g.source}", "IMPORT")
        l.separator()
        _id_row(l, g)
        if _fold(l, ui, "show_group_flags", "Flags (" + (", ".join(
                n for n, prop in P.GROUP_FLAGS if getattr(g, prop)) or "none") + ")"):
            c = l.box().column(align=True)
            for _n, prop in P.GROUP_FLAGS:
                c.prop(g, prop)
        l.separator()
        l.label(text="Bounds (culling sphere)", icon="MESH_UVSPHERE")
        r = l.row(align=True)
        r.prop(g, "bounds_mode", expand=True)
        if g.bounds_mode == "MANUAL":
            c = l.column(align=True)
            c.prop(g, "bounds")
            c.prop(g, "bounds_r")
        else:
            _grey(l, "Auto: measured at export (10 s of its particles simulated)")
        _opt_row(l, g, "use_duration", "duration")
        _opt_row(l, g, "use_linger", "linger")
        if g.use_duration or g.use_linger:
            _grey(l, "Durations: part-tracker only (one-shot effects); a part-spawner ignores them")
        draw_checks(l, group_checks(sc, g))


class OG_PT_PartItems(_Tab, bpy.types.Panel):
    bl_label = "Parts"
    bl_idname = "OG_PT_part_items"
    bl_order = TAB_ORDER + 3

    @classmethod
    def poll(cls, ctx):
        return OG_PT_PartGroup.poll(ctx)

    def draw(self, ctx):
        sc = ctx.scene
        g = active_group(sc)
        ui = sc.og_part_ui
        l = self.layout
        r = l.row()
        r.template_list("OG_UL_PartItems", "", g, "items", g, "item_index", rows=3)
        c = r.column(align=True)
        op = c.operator("og.part_pick_particle", text="", icon="ADD")
        op.target, op.group = "ADD_ITEM", g.name
        c.operator("og.part_item_new", text="", icon="FILE_NEW").group = g.name
        c.operator("og.part_item_remove", text="", icon="REMOVE").group = g.name
        c.separator()
        _move(c, "ITEMS")
        if not 0 <= g.item_index < len(g.items):
            _grey(l, "Add a part: an existing particle (+) or a new one")
            return
        it = g.items[g.item_index]
        k = g.item_index
        b = l.box()
        r = b.row(align=True)
        r.label(text="Particle")
        if it.particle not in sc.og_particles and not it.particle.isdigit():
            r.alert = True
        op = r.operator("og.part_pick_particle", text=it.particle or "(pick)", icon="PARTICLE_DATA")
        op.target, op.group, op.index = "ITEM", g.name, k
        if it.particle in sc.og_particles:
            r.operator("og.part_select", text="", icon="RESTRICT_SELECT_OFF").particle = it.particle
        if _fold(b, ui, "show_item_flags", "Flags"):
            grid = b.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
            for _n, prop in P.ITEM_FLAGS:
                grid.prop(it, prop)
        r = b.row(align=True)
        r.label(text="Binding")
        op = r.operator("og.part_pick_particle", text=it.binding or "(none)", icon="LINKED")
        op.target, op.group, op.index = "BINDING", g.name, k
        if _fold(b, ui, "show_item_more", "Distance, timing, hours"):
            c = b.column(align=True)
            _opt_row(c, it, "use_fade_after", "fade_after")
            _opt_row(c, it, "use_falloff_to", "falloff_to")
            _grey(b, "Fade after / falloff to: off on PC by default")
            c = b.column(align=True)
            _opt_row(c, it, "use_period", "period_s", "Period (s)")
            _opt_row(c, it, "use_length", "length_s", "Length (s)")
            _opt_row(c, it, "use_offset", "offset_s", "Offset (s)")
            r = b.row(align=True)
            r.prop(it, "use_hour_mask", text="Off at these hours")
            if it.use_hour_mask:
                grid = b.grid_flow(row_major=True, columns=12, even_columns=True, align=True)
                for h in range(24):
                    grid.prop(it, "hour_mask", index=h, text=str(h), toggle=True)


class OG_PT_PartParticles(_Tab, bpy.types.Panel):
    bl_label = "Particles"
    bl_idname = "OG_PT_part_particles"
    bl_order = TAB_ORDER + 4

    def draw(self, ctx):
        sc = ctx.scene
        ui = sc.og_part_ui
        l = self.layout
        l.row(align=True).prop(ui, "particle_filter", expand=True)
        r = l.row()
        r.template_list("OG_UL_Particles", "", sc, "og_particles", sc, "og_particle_index", rows=5)
        c = r.column(align=True)
        c.operator("og.particle_add", text="", icon="ADD")
        c.operator("og.particle_remove", text="", icon="REMOVE")
        c.separator()
        c.operator("og.part_import_pick", text="", icon="IMPORT")
        c.separator()
        _move(c, "PARTICLES")
        l.operator("og.particle_remove_unused", text="Remove unused", icon="TRASH")
        if lib_cached() is None:
            r = l.row()
            r.scale_y = 0.8
            r.operator("og.part_load_library", icon="FILE_REFRESH")


class OG_PT_PartParticle(_Tab, bpy.types.Panel):
    bl_label = "Particle Settings"
    bl_idname = "OG_PT_part_particle"
    bl_order = TAB_ORDER + 5

    @classmethod
    def poll(cls, ctx):
        return active_particle(ctx.scene) is not None

    def draw(self, ctx):
        sc = ctx.scene
        p = active_particle(sc)
        l = self.layout
        l.prop(p, "name")
        _id_row(l, p)
        if p.source:
            _grey(l, f"From the game: {p.source}" + (f" (launcher {p.name})" if p.name.isdigit() else ""),
                  "IMPORT")
        l.operator("og.part_pick_field", text="Add Spec", icon="ADD").particle = p.name
        if not p.specs:
            _grey(l, "No specs: add some (texture, num, scale, r g b a, timer ...)")
        draw_specs(l, ctx, p)
        draw_checks(l, particle_checks(sc, p))


class OG_PT_PartOptions(_Tab, bpy.types.Panel):
    bl_label = "Options"
    bl_idname = "OG_PT_part_options"
    bl_order = TAB_ORDER + 6
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, ctx):
        o = ctx.scene.og_part_options
        l = self.layout
        l.prop(o, "show_distortion")
        _grey(l, "Distortion (heat wave) particles: a ring in the preview" if o.show_distortion
              else "Distortion (heat wave) particles aren't drawn in the preview", "BLANK1")


CLASSES = (OGPartUI, OGPartOptions, OGPartTexRow, OGPartPickRow, OG_UL_PartFiles, OG_UL_PartGroups,
           OG_UL_PartItems, OG_UL_Particles, OG_UL_PartTextures, OG_UL_PartPick, OG_OT_PartGroupPickGame,
           OG_OT_PartImportPick, OG_OT_PartPickParticle, OG_OT_PartItemNew, OG_OT_PartPickCommand,
           OG_OT_PartPickField, OG_OT_PartPickTexture, OG_OT_PartSelect, OG_OT_PartLoadLibrary, OG_OT_PartFieldInfo,
           OG_OT_PartPlace, OG_OT_PartExportText, OG_PT_PartLists, OG_PT_PartFile, OG_PT_PartGroup, OG_PT_PartItems,
           OG_PT_PartParticles, OG_PT_PartParticle, OG_PT_PartOptions)


def register_props():
    bpy.types.Scene.og_part_ui = PointerProperty(type=OGPartUI)
    bpy.types.Scene.og_part_options = PointerProperty(type=OGPartOptions)
    W = bpy.types.WindowManager
    W.og_part_pick = CollectionProperty(type=OGPartPickRow)
    W.og_part_pick_index = IntProperty()
    W.og_part_pick_search = StringProperty(name="Search", options={"TEXTEDIT_UPDATE"},
                                           description="Words of the name (any order)")
    W.og_part_tex = CollectionProperty(type=OGPartTexRow)
    W.og_part_tex_index = IntProperty()
    W.og_part_tex_search = StringProperty(name="Search", description="Texture or page name", options={"TEXTEDIT_UPDATE"})
    W.og_part_tex_limit = BoolProperty(name="Limit to particle textures", default=True, update=_tex_limit_changed,
                                       description="The effects page and the textures the game's particles use")


def unregister_props():
    for p in ("og_part_ui", "og_part_options"):
        if hasattr(bpy.types.Scene, p):
            delattr(bpy.types.Scene, p)
    for p in ("og_part_tex", "og_part_tex_index", "og_part_tex_search", "og_part_tex_limit", "og_part_pick",
              "og_part_pick_index", "og_part_pick_search"):
        if hasattr(bpy.types.WindowManager, p):
            delattr(bpy.types.WindowManager, p)
    if _PREVIEWS[0] is not None:
        bpy.utils.previews.remove(_PREVIEWS[0])
        _PREVIEWS[0] = None
    _TEX_ICONS.clear()
    _TEX_ROOT[:] = [None, False]
    _IDX.clear()
    _ENUMS.clear()
