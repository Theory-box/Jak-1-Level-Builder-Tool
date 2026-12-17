"""OpenGOAL Particles: the .blend's part files, part groups and particles (scene data, the GOAL text they write, the
data operators; the tab is particles_ui.py).

A part file (og_part_files) is written as lt-part-<name>.gc, loaded with the levels that use one of its groups or
always (GAME.CGO). A part group (og_part_groups: the game's defpartgroup) is in a part file or in none (its code is
then copied into each level using it); its items (sp-item) launch particles. Export: export/particles_export.py. A particle (og_particles: the game's defpart, a
launcher) is its specs, one per field. Links are by name (items, bindings, next-launcher): ids are only given when
written (id 0 = automatic). Particles copied from the game are named by their vanilla id ("2292").

Numbers are kept as the user sees them (meters 0.3, degrees 90, seconds 0.5) with the literal they were read from
(*_lit / lit0-2): written back unchanged while the value is the same, so a vanilla group writes its vanilla text.
"""
from __future__ import annotations

import itertools
import re
import struct

import bpy
from bpy.props import (BoolProperty, BoolVectorProperty, CollectionProperty, EnumProperty, FloatProperty,
                       FloatVectorProperty, IntProperty, StringProperty)

from . import particles_lib as L
from .custom_actors import _GEN, _SGEN

LOADING = [("LEVEL", "With its levels", "Loaded with each level that uses one of its groups"),
           ("ALWAYS", "Always loaded", "In GAME.CGO: every level can use its groups (a change means a full build)")]
BOUNDS = [("AUTO", "Auto", "Measured from the particles"),
          ("MANUAL", "Manual", "This sphere (x y z, radius r; meters): the group isn't drawn while it is off "
                               "screen. Radius 0: always drawn")]
MODES = [("FIXED", "Fixed", "One value"), ("RANDOM", "Random", "a + random * b (a b c: a + c * random * b)"),
         ("STEPPED", "Stepped", "a + c * one of 0 .. b (b + 1 steps)"), ("COPY", "Copy", "The value of another field"),
         ("TEXTURE", "Texture", "A texture of the game (name, tpage)"), ("SYMBOL", "Command", "A command (func)"),
         ("FLAGS", "Flags", "sp-cpuinfo flags"), ("LAUNCHER", "Launcher", "Another particle"),
         ("SOUND", "Sound", "A sound spec (GOAL text)"), ("RAW", "GOAL text", "Written as it is")]
NUMERIC = ("FIXED", "RANDOM", "STEPPED")
UNITS = [("NONE", "None", "The game's own value"), ("METERS", "Meters", "x 4096 in the game"),
         ("DEGREES", "Degrees", "x 65536 / 360 in the game"), ("SECONDS", "Seconds", "x 300 ticks (an int) in the game")]
_UNIT_GOAL = {"METERS": "meters", "DEGREES": "degrees", "SECONDS": "seconds"}
_GOAL_UNIT = {v: k for k, v in _UNIT_GOAL.items()}
FIELD_ITEMS = [(f[1], f[1], f"{f[2]} block, {f[3]}", f[0]) for f in L.FIELDS]    # (numbers: sp-field-id, stable)
SP_FLAG_ITEMS = [(n, n, d, 1 << i) for i, (n, d) in enumerate(L.SP_FLAGS)]
# (GOAL name, property), in the order the game's code writes them
GROUP_FLAGS = (("use-local-clock", "flag_local_clock"), ("always-draw", "flag_always_draw"),
               ("unknown-bit-01", "flag_bit01"), ("screen-space", "flag_screen_space"))
ITEM_FLAGS = (("is-3d", "is_3d"), ("bit1", "bit1"), ("start-dead", "start_dead"), ("launch-asap", "launch_asap"),
              ("bit6", "bit6"))
PART_MAX, GROUP_MAX = 3583, 1023              # the game's tables: 3584 launchers, 1024 groups (see id_tops)
ID_MAX = 1 << 20                               # (the id properties' limit: an engine's tables can be enlarged)


def id_tops():
    """(last particle id, last group id): the project's table sizes - 1 (project_file.table_sizes)."""
    try:
        from .project_file import table_sizes
        p, g = table_sizes()
        return p - 1, g - 1
    except Exception:
        return PART_MAX, GROUP_MAX


# ── edits (scene property changes don't send a depsgraph update) ─────────────

EDIT_HOOKS: list = []                         # (called after any edit of the data: the preview checks again)


def edited(self=None, ctx=None):
    """The particle data changed (a property's update, a data operator): the draw caches (custom_actors._GEN) are
    dropped and the hooks run."""
    _GEN[0] += 1
    _SGEN[0] += 1
    for h in EDIT_HOOKS:
        h()


# ── names ────────────────────────────────────────────────────────────────────

def clean(s, lower=False):
    """A GOAL-safe name (letters, digits, - and _; vanilla group names keep their case)."""
    s = re.sub(r"[^A-Za-z0-9_-]+", "-", (s or "").strip()).strip("-")
    return s.lower() if lower else s


def unique(coll, base, me=None):
    names = {x.name for x in coll if me is None or x.as_pointer() != me.as_pointer()}
    return base if base not in names else next(f"{base}-{k}" for k in itertools.count(2) if f"{base}-{k}" not in names)


def _set_name(row, name):
    """A name set by code (no callback: bulk imports)."""
    row["name"] = name
    row["prev"] = name


def _follow_file(sc, old, new):
    for g in sc.og_part_groups:
        if g.file == old:
            g.file = new


def _follow_particle(sc, old, new):
    for g in sc.og_part_groups:
        for it in g.items:
            if it.particle == old:
                it.particle = new
            if it.binding == old:
                it.binding = new
    for p in sc.og_particles:
        for s in p.specs:
            if s.mode == "LAUNCHER" and s.launcher == old:
                s.launcher = new


BLEND_GROUP_KEY = "og_part_blend_group"     # (part-spawner, "This .blend's particles": the group's name)


EL_PART_KEY = "og_water_el_part"            # (custom_water.EL_PART_KEY: a placed electric water's own sparks)


def _follow_group(sc, old, new):
    """Part-spawners naming the group (This .blend's particles), custom actors' idle / dying / button particles,
    electric waters' sparks (the template's and the placed ones' own) follow its rename."""
    for o in sc.objects:
        if o.get(BLEND_GROUP_KEY) == old and o.name.startswith("ACTOR_"):
            o[BLEND_GROUP_KEY] = new
        if o.get(EL_PART_KEY) == old and o.name.startswith("ACTOR_"):
            o[EL_PART_KEY] = new
    for a in getattr(sc, "og_custom_actors", ()):
        for prop in ("idle_part", "die_part", "col_idle_part", "col_collect_part", "button_press_part",
                     "button_down_part"):
            if getattr(a, prop, None) == old:
                setattr(a, prop, new)
        w = getattr(a, "water", None)
        if w is not None and getattr(w, "el_part", None) == old:
            w.el_part = new


def _group_name_fix(n):
    """A group name of digits only would be a number in GOAL (defpartgroup 12): g<digits>."""
    return f"g{n}" if n.isdigit() else n


def _renamer(coll_attr, default, lower, follow=None, fix=None):
    def update(self, ctx):
        sc = self.id_data
        base = clean(self.name, lower) or default
        if fix is not None:
            base = fix(base)
        n = unique(getattr(sc, coll_attr), base, self)
        if n != self.name:
            self["name"] = n                          # (cleaned / made unique; no second callback)
        old = self.prev
        if follow is not None and old and old != n:
            follow(sc, old, n)                        # (links are by name: they follow the rename)
        self["prev"] = n
        edited()
    return update


# ── literals ─────────────────────────────────────────────────────────────────

def _f32(x):
    try:
        return struct.unpack("f", struct.pack("f", float(x)))[0]
    except (OverflowError, ValueError):
        return float(x)


def float_lit(x):
    """The shortest float literal of a single-precision value, always with a '.' (GOAL reads 128 as an int: in a
    float field that is ~0)."""
    x = _f32(x)
    if x != x or x in (float("inf"), float("-inf")):
        return "0.0"
    s = repr(x)
    for n in range(1, 10):
        t = f"{x:.{n}g}"
        if _f32(float(t)) == x:
            s = t
            break
    if "e" in s or "E" in s:
        from decimal import Decimal
        s = format(Decimal(s), "f")
    return s if "." in s else s + ".0"


def _num_lit(lit, v, is_int):
    """The literal kept from the source while it still says v, else v written fresh."""
    n = L.atom_number(lit) if lit else None
    if n is not None and L.is_int_atom(lit) == bool(is_int) and _f32(n) == _f32(v):
        return lit
    return str(int(round(v))) if is_int else float_lit(v)


def _keep(lit, v):
    return _num_lit(lit, v, L.is_int_atom(lit)) if lit else float_lit(v)


def _ticks_atom(lit, ticks, sec):
    """Ticks as (seconds x) or an int (sec: the source's form)."""
    n = L.atom_number(lit) if lit else None
    if sec:
        if n is not None and int(n * 300) == ticks:
            return ["seconds", lit]
        for s in (float_lit(ticks / 300), repr(ticks / 300)):
            if int(float(s) * 300) == ticks:
                return ["seconds", s if "." in s else s + ".0"]
        return str(ticks)                             # (no exact seconds: the ticks)
    return lit if n is not None and L.is_int_atom(lit) and n == ticks else str(ticks)


def _seconds_in(v):
    """(seconds, literal, as seconds) of a ticks value: (seconds x) or an int."""
    if isinstance(v, list) and len(v) == 2 and v[0] == "seconds" and L.atom_number(v[1]) is not None:
        return float(L.atom_number(v[1])), v[1], True
    n = L.atom_number(v)
    return (n / 300.0, v, False) if isinstance(n, int) else (0.0, "", True)


def _ticks_in(v):
    """(ticks, literal, as seconds)."""
    if isinstance(v, list) and len(v) == 2 and v[0] == "seconds" and L.atom_number(v[1]) is not None:
        return int(L.atom_number(v[1]) * 300), v[1], True
    n = L.atom_number(v)
    return (n, v, False) if isinstance(n, int) else (0, "", False)


def _meters_in(v):
    if isinstance(v, list) and len(v) == 2 and v[0] == "meters" and L.atom_number(v[1]) is not None:
        return float(L.atom_number(v[1])), v[1]
    n = L.atom_number(v)
    return (n / 4096.0, "") if n is not None else (0.0, "")


# ── data ─────────────────────────────────────────────────────────────────────

class OGPartFile(bpy.types.PropertyGroup):
    """A <name>-part.gc."""
    name: StringProperty(name="Name", update=_renamer("og_part_files", "my-part", True, _follow_file),
                         description="Written as lt-part-<name>.gc (its groups name it in their File); "
                                     "unique in the project")
    prev: StringProperty(options={"HIDDEN"})
    loading: EnumProperty(name="Loaded", items=LOADING, default="LEVEL", update=edited)


def _seconds_prop(attr):
    """A friendly seconds view of a ticks property."""
    return FloatProperty(name="Seconds", get=lambda s: getattr(s, attr) / 300.0,
                         set=lambda s, v: setattr(s, attr, int(round(v * 300))), precision=3, step=10)


# (every data property: update=edited — an edit restarts the preview of the group it belongs to)
class OGPartItem(bpy.types.PropertyGroup):
    """One sp-item of a group: a particle it launches."""
    particle: StringProperty(name="Particle", description="The particle (its name) this item launches",
                             update=edited)
    is_3d: BoolProperty(name="3D", description=L.ITEM_FLAGS[0][1], update=edited)
    start_dead: BoolProperty(name="Start dead", description=L.ITEM_FLAGS[1][1], update=edited)
    launch_asap: BoolProperty(name="Launch ASAP", description=L.ITEM_FLAGS[2][1], update=edited)
    bit1: BoolProperty(name="bit1", description=L.ITEM_FLAGS[3][1], update=edited)
    bit6: BoolProperty(name="bit6", description=L.ITEM_FLAGS[4][1], update=edited)
    binding: StringProperty(name="Binding", description="Each new particle launches this one's particles from "
                                                        "itself (a start-dead item of the group)", update=edited)
    use_fade_after: BoolProperty(name="Fade after", update=edited)
    fade_after: FloatProperty(name="Fade after (m)", description="Camera distance it starts thinning out (off on PC "
                                                                 "by default)", update=edited)
    fade_after_lit: StringProperty(options={"HIDDEN"})
    use_falloff_to: BoolProperty(name="Falloff to", update=edited)
    falloff_to: FloatProperty(name="Falloff to (m)", description="Camera distance it is gone (off on PC by default)",
                              update=edited)
    falloff_to_lit: StringProperty(options={"HIDDEN"})
    use_period: BoolProperty(name="Period", update=edited)
    period: IntProperty(name="Period (ticks)", min=0, description="Repeats every period (300 ticks a second)",
                        update=edited)
    period_sec: BoolProperty(name="Written in seconds", default=True, update=edited)
    period_lit: StringProperty(options={"HIDDEN"})
    period_s: _seconds_prop("period")
    use_length: BoolProperty(name="Length", update=edited)
    length: IntProperty(name="Length (ticks)", min=0, description="Launches during the first length of each period",
                        update=edited)
    length_sec: BoolProperty(name="Written in seconds", default=True, update=edited)
    length_lit: StringProperty(options={"HIDDEN"})
    length_s: _seconds_prop("length")
    use_offset: BoolProperty(name="Offset", update=edited)
    offset: IntProperty(name="Offset (ticks)", description="Shifts the period", update=edited)
    offset_sec: BoolProperty(name="Written in seconds", default=False, update=edited)
    offset_lit: StringProperty(options={"HIDDEN"})
    offset_s: _seconds_prop("offset")
    use_hour_mask: BoolProperty(name="Hour mask", update=edited)
    hour_mask: BoolVectorProperty(name="Off at hour", size=24, description="Not launched at these hours of the day",
                                  update=edited)
    hour_mask_lit: StringProperty(options={"HIDDEN"})


def _file_items(self, ctx):
    sc = self.id_data
    items = [("__none", "None", "In no part file: its code is copied into the part file of each level using it (<level>-part.gc)", "BLANK1", 0)]
    items += [(f"F{i}", f.name, f"{f.name}.gc", "FILE_SCRIPT", i + 1) for i, f in enumerate(sc.og_part_files)]
    _FILE_ENUM[:] = items                             # (Blender keeps no copy of dynamic enum strings)
    return _FILE_ENUM


_FILE_ENUM: list = []


def _get_file_pick(self):
    i = self.id_data.og_part_files.find(self.file) if self.file else -1
    return i + 1 if i >= 0 else 0


def _set_file_pick(self, v):
    files = self.id_data.og_part_files
    self.file = files[v - 1].name if 0 < v <= len(files) else ""


def _item_picked(self, ctx):
    """Selecting a group's item selects its particle (Particle panel)."""
    sc = self.id_data
    if 0 <= self.item_index < len(self.items):
        i = sc.og_particles.find(self.items[self.item_index].particle)
        if i >= 0 and sc.og_particle_index != i:
            sc.og_particle_index = i


class OGPartGroup(bpy.types.PropertyGroup):
    """A defpartgroup."""
    name: StringProperty(name="Name", update=_renamer("og_part_groups", "group-new", False, _follow_group, _group_name_fix),
                         description="The group's GOAL name (the part-spawner's art-name)")
    prev: StringProperty(options={"HIDDEN"})
    file: StringProperty(name="Part file", description="Its part file (empty: its code is copied into each level using it)",
                         update=edited)
    file_pick: EnumProperty(name="File", items=_file_items, get=_get_file_pick, set=_set_file_pick,
                            description="Its part file (None: its code is copied into each level using it)")
    id: IntProperty(name="Id", min=0, max=ID_MAX, description="Its group id (0: automatic)", update=edited)
    source: StringProperty(options={"HIDDEN"}, description="The game file it was copied from")
    flag_local_clock: BoolProperty(name="Own clock", description=L.GROUP_FLAGS[0][1], update=edited)
    flag_always_draw: BoolProperty(name="Always draw", description=L.GROUP_FLAGS[1][1], update=edited)
    flag_screen_space: BoolProperty(name="Screen space", description=L.GROUP_FLAGS[2][1], update=edited)
    flag_bit01: BoolProperty(name="unknown-bit-01", description="No effect on PC (kept from the game's group)",
                             update=edited)
    bounds_mode: EnumProperty(name="Bounds", items=BOUNDS, default="AUTO", update=edited)
    bounds: FloatVectorProperty(name="Centre (m)", size=3, update=edited)
    bounds_r: FloatProperty(name="Radius (m)", min=0.0, update=edited)
    bounds_lit: StringProperty(options={"HIDDEN"})
    use_duration: BoolProperty(name="Duration", update=edited)
    duration: FloatProperty(name="Duration (s)", default=10.0, description="part-tracker only: how long it launches",
                            update=edited)
    duration_lit: StringProperty(options={"HIDDEN"})
    use_linger: BoolProperty(name="Linger duration", update=edited)
    linger: FloatProperty(name="Linger (s)", default=5.0, update=edited,
                          description="part-tracker only: how long it stays after (its particles finishing)")
    linger_lit: StringProperty(options={"HIDDEN"})
    items: CollectionProperty(type=OGPartItem)
    item_index: IntProperty(update=_item_picked)


NUM_MODES = [("FIXED", "Fixed", "One value"),
             ("RANDOM", "Random", "a + random x b (3 values: a + c x random x b)"),
             ("STEPPED", "Stepped", "a + c x one of 0 .. b (b + 1 steps)"),
             ("COPY", "Copy", "The value another field of its block got (same particle)")]


def copy_default(field):
    """The field a new :copy of field reads (scale-y -> scale-x, g -> r ...)."""
    for a, b in (("-y", "-x"), ("-z", "-x"), ("-w", "-x")):
        if field.endswith(a) and field[:-2] + b in L.FIELD:
            return field[:-2] + b
    if field in ("g", "b", "a"):
        return "r"
    if field in ("fade-g", "fade-b", "fade-a"):
        return "fade-r"
    if field in ("y", "z"):
        return "x"
    blk = L.FIELD.get(field, (0, field, "", ""))[2]
    prev = [f[1] for f in L.FIELDS[:L.ORDER.get(field, 0)] if f[2] == blk]
    return prev[-1] if prev else "scale-x"


def _get_num_mode(self):
    return {"FIXED": 0, "RANDOM": 1, "STEPPED": 2, "COPY": 3}.get(self.mode, 0)


def _set_num_mode(self, v):
    """Switch a number spec's form, keeping its first value and unit."""
    new, old = NUM_MODES[v][0], self.mode
    if new == old:
        return
    if new == "COPY":
        self.copy_from = copy_default(self.field)
        self.mode = "COPY"
        return
    vals, ints = list(self.vals), list(self.is_int)
    u0 = self.unit0
    if old not in NUMERIC:
        self.count = 1
    if new == "FIXED":
        self.count = 1
    elif new == "RANDOM":
        vals[1] = 0.0
        self.unit1, ints[1], self.lit1 = u0, ints[0], ""
        self.count = 2
    else:
        vals[1], vals[2] = 1.0, vals[2] or 1.0
        self.unit1, ints[1], self.lit1 = "NONE", True, ""
        self.unit2, ints[2], self.lit2 = u0, ints[0], ""
        self.count = 3
    self.vals, self.is_int = vals, ints
    self.mode = new


class OGParticleSpec(bpy.types.PropertyGroup):
    """One :init-specs entry."""
    field: EnumProperty(name="Field", items=FIELD_ITEMS, default="num", update=edited)
    mode: EnumProperty(name="Mode", items=MODES, default="FIXED", update=edited)
    num_mode: EnumProperty(name="Form", items=NUM_MODES, get=_get_num_mode, set=_set_num_mode,
                           description="How the value is picked for each particle")
    count: IntProperty(name="Values", min=1, max=3, default=1, update=edited)
    vals: FloatVectorProperty(name="Values", size=3, precision=4, update=edited)
    unit0: EnumProperty(name="Unit", items=UNITS, default="NONE", update=edited)
    unit1: EnumProperty(name="Unit", items=UNITS, default="NONE", update=edited)
    unit2: EnumProperty(name="Unit", items=UNITS, default="NONE", update=edited)
    is_int: BoolVectorProperty(name="Int", size=3, update=edited,
                               description="Written as an int (in a float field that is the raw bits: ~0)")
    lit0: StringProperty(options={"HIDDEN"})
    lit1: StringProperty(options={"HIDDEN"})
    lit2: StringProperty(options={"HIDDEN"})
    copy_from: EnumProperty(name="Copy of", items=FIELD_ITEMS, default="scale-x", update=edited)
    texture: StringProperty(name="Texture", update=edited)
    tpage: StringProperty(name="Texture page", default="effects", update=edited)
    symbol: StringProperty(name="Command", update=edited)
    flags: EnumProperty(name="Flags", items=SP_FLAG_ITEMS, options={"ENUM_FLAG"}, update=edited)
    launcher: StringProperty(name="Particle", description="The particle (its name)", update=edited)
    raw: StringProperty(name="GOAL", description="Written as it is after the field", update=edited)


class OGParticle(bpy.types.PropertyGroup):
    """A defpart (a launcher)."""
    name: StringProperty(name="Name", update=_renamer("og_particles", "particle", False, _follow_particle),
                         description="Its name (groups and other particles link to it by name)")
    prev: StringProperty(options={"HIDDEN"})
    id: IntProperty(name="Id", min=0, max=ID_MAX, description="Its launcher id (0: automatic)", update=edited)
    source: StringProperty(options={"HIDDEN"}, description="The game file it was copied from")
    specs: CollectionProperty(type=OGParticleSpec)
    spec_index: IntProperty()


# ── GOAL in ──────────────────────────────────────────────────────────────────

def spec_from_goal(row, spec):
    """Fill a spec row from a spec as read ([field, values...]); anything it can't show goes in raw."""
    field, vals = spec[0], spec[1:]
    row.field = field
    for i in range(3):
        setattr(row, f"lit{i}", "")
        setattr(row, f"unit{i}", "NONE")
    m = L.spec_mode(spec)

    def raw(mode="RAW"):
        row.mode = mode
        row.raw = " ".join(L.to_text(v) for v in vals)

    if m in ("fixed", "random", "stepped"):
        if len(vals) > 3:
            return raw()
        nums, ints = [0.0, 0.0, 0.0], [False, False, False]
        for i, v in enumerate(vals):
            if isinstance(v, list) and len(v) == 2 and v[0] in _GOAL_UNIT and L.atom_number(v[1]) is not None:
                u, lit = _GOAL_UNIT[v[0]], v[1]
            elif isinstance(v, str) and L.atom_number(v) is not None:
                u, lit = "NONE", v
            else:
                return raw()
            setattr(row, f"unit{i}", u)
            setattr(row, f"lit{i}", lit)
            nums[i], ints[i] = float(L.atom_number(lit)), L.is_int_atom(lit)
        row.mode, row.count, row.vals, row.is_int = m.upper(), len(vals), nums, ints
    elif m == "copy":
        if len(vals) == 2 and vals[1] in L.FIELD:
            row.mode, row.copy_from = "COPY", vals[1]
        else:
            raw()
    elif m == "texture":
        t = vals[0] if len(vals) == 1 else None
        if isinstance(t, list) and len(t) == 2 and all(isinstance(x, str) for x in t) and t[0] != "new":
            row.mode, row.texture, row.tpage = "TEXTURE", t[0], t[1]
        else:
            raw()                                     # ((new 'static 'texture-id ...): kept as written)
    elif m == "symbol":
        q = vals[0] if len(vals) == 1 else None
        if isinstance(q, list) and len(q) == 2 and q[0] == "quote" and isinstance(q[1], str):
            row.mode, row.symbol = "SYMBOL", q[1]
        else:
            raw()
    elif m == "flags":
        fl = vals[0] if len(vals) == 1 else None
        order = [n for n, _d in L.SP_FLAGS]
        if (isinstance(fl, list) and all(isinstance(x, str) and x in order for x in fl)
                and [order.index(x) for x in fl] == sorted({order.index(x) for x in fl})):
            row.mode, row.flags = "FLAGS", set(fl)   # (known names in the game's order: written back the same)
        else:
            raw()
    elif m == "launcher":
        if len(vals) == 1 and L.is_int_atom(vals[0]):
            row.mode, row.launcher = "LAUNCHER", str(L.atom_number(vals[0]))
        else:
            raw()
    elif m == "sound":
        raw("SOUND")
    else:
        raw()


def _resolve(name, ids, problems, where):
    """A particle name -> its id (None: left out)."""
    if ids and name in ids:
        return ids[name]
    if problems is None:
        problems = []
    if not name:
        problems.append(f"{where}: no particle picked (left out)")
        return None
    if name.isdigit():
        problems.append(f"{where}: particle '{name}' isn't here: written as the game's launcher {name}")
        return int(name)
    problems.append(f"{where}: particle '{name}' doesn't exist (left out)")
    return None


def spec_atoms(row, ids_by_name=None, problems=None, where=""):
    """A spec row as read atoms ([field, values...]); None when it can't be written."""
    f, m = row.field, row.mode
    if m in NUMERIC:
        out = [f]
        for i in range(row.count):
            u = getattr(row, f"unit{i}")
            v, ii = row.vals[i], row.is_int[i]
            if ii and v != int(v):                    # (an int literal can't say 0.5: (meters 1) edited to 0.5)
                ii = u == "NONE" and L.FIELD.get(f, (0, f, "", "float"))[3] == "int"
            lit = _num_lit(getattr(row, f"lit{i}"), v, ii)
            out.append(lit if u == "NONE" else [_UNIT_GOAL[u], lit])
        return out
    if m == "COPY":
        return [f, ":copy", row.copy_from]
    if m == "TEXTURE":
        return [f, [row.texture, row.tpage]]
    if m == "SYMBOL":
        if not row.symbol:
            if problems is not None:
                problems.append(f"{where} :{f}: no command picked (left out)")
            return None
        return [f, ["quote", row.symbol]]
    if m == "FLAGS":
        return [f, [n for n, _d in L.SP_FLAGS if n in row.flags]]
    if m == "LAUNCHER":
        pid = _resolve(row.launcher, ids_by_name, problems, f"{where} :{f}")
        return None if pid is None else [f, str(pid)]
    from .goal_import import read_sexprs
    return [f] + read_sexprs(row.raw)


def spec_to_goal(row, ids_by_name=None, problems=None):
    """'(:field values...)' ("" when it can't be written)."""
    a = spec_atoms(row, ids_by_name, problems)
    return "" if a is None else "(:" + a[0] + "".join(" " + L.to_text(v) for v in a[1:]) + ")"


def sorted_specs(p):
    """The specs in the game's field order (out of order the game loses the rest of the block)."""
    return sorted(p.specs, key=lambda r: L.ORDER.get(r.field, len(L.ORDER)))


def particle_to_goal(p, pid, ids_by_name, problems=None):
    """defpart <pid> of a particle (links resolved by ids_by_name; what can't be is added to problems)."""
    where = f"particle {p.name}"
    specs = [a for a in (spec_atoms(r, ids_by_name, problems, where) for r in sorted_specs(p)) if a is not None]
    return L.part_text(pid, specs)


def group_record(g, gid, ids_by_name, problems=None, auto_bounds=None):
    """A group as particles_lib's record ({"id", "keys", "items"})."""
    keys = {}
    if g.use_duration:
        keys["duration"] = ["seconds", _keep(g.duration_lit, g.duration)]
    if g.use_linger:
        keys["linger-duration"] = ["seconds", _keep(g.linger_lit, g.linger)]
    fl = [n for n, prop in GROUP_FLAGS if getattr(g, prop)]
    if fl:
        keys["flags"] = fl
    if g.bounds_mode == "MANUAL":
        lits = (g.bounds_lit.split() + ["", "", "", ""])[:4]
        keys["bounds"] = ["static-bspherem"] + [_keep(lit, v) for lit, v in zip(lits, (*g.bounds, g.bounds_r))]
    else:
        keys["bounds"] = ["static-bspherem"] + [float_lit(v) for v in (auto_bounds or (0, 0, 0, 0))]
    items = []
    for k, it in enumerate(g.items):
        where = f"group {g.name} item {k + 1}"
        pid = _resolve(it.particle, ids_by_name, problems, where)
        if pid is None:
            continue
        rest = []
        if it.use_fade_after:
            rest += [":fade-after", ["meters", _keep(it.fade_after_lit, it.fade_after)]]
        if it.use_falloff_to:
            rest += [":falloff-to", ["meters", _keep(it.falloff_to_lit, it.falloff_to)]]
        fl = [n for n, prop in ITEM_FLAGS if getattr(it, prop)]
        if fl:
            rest += [":flags", fl]
        for t in ("period", "length", "offset"):
            if getattr(it, "use_" + t):
                rest += [":" + t, _ticks_atom(getattr(it, t + "_lit"), getattr(it, t), getattr(it, t + "_sec"))]
        if it.use_hour_mask:
            mask = sum(1 << h for h, b in enumerate(it.hour_mask) if b)
            lit = it.hour_mask_lit
            rest += [":hour-mask", lit if lit and L.atom_number(lit) == mask else "#b" + format(mask, "024b")]
        if it.binding:
            b = _resolve(it.binding, ids_by_name, problems, where + " binding")
            if b is not None:
                rest += [":binding", str(b)]
        items.append({"part": pid, "rest": rest})
    return {"id": gid, "keys": keys, "items": items}


def group_to_goal(g, gid, ids_by_name, problems=None, auto_bounds=None, name=None):
    """defpartgroup of a group (particles' ids from ids_by_name; Auto bounds: auto_bounds or radius 0). name: the
    name it is written under (a group in no part file: the level's, particles_export.level_group_name)."""
    return L.group_text(name or g.name, group_record(g, gid, ids_by_name, problems, auto_bounds))


def auto_ids(rows, first, last, taken=()):
    """{name: id}: set ids kept, 0 = the next free one from first (None past last)."""
    used = set(taken) | {r.id for r in rows if r.id}
    out, nxt = {}, first
    for r in rows:
        if r.id:
            out[r.name] = r.id
            continue
        while nxt in used:
            nxt += 1
        out[r.name] = nxt if nxt <= last else None
        used.add(nxt)
    return out


def launchers_of(p):
    """The particle names a particle's next-launcher specs name."""
    return [s.launcher for s in p.specs if s.mode == "LAUNCHER" and s.launcher]


def group_chain(sc, g):
    """A group's particles (names here) in chain order: its items', their bindings', then the next-launchers they
    lead to (each once, loops included once)."""
    todo = [it.particle for it in g.items] + [it.binding for it in g.items if it.binding]
    out, seen, k = [], set(), 0
    while k < len(todo):
        n = todo[k]
        k += 1
        if n in seen:
            continue
        seen.add(n)
        p = sc.og_particles.get(n)
        if p is None:
            continue
        out.append(n)
        todo += launchers_of(p)
    return out


def group_code(sc, g, gid, first_pid, problems=None):
    """The GOAL text of a group and its particles: its id gid, its particles' (in chain order) set ids kept, the
    automatic ones from first_pid."""
    parts = [sc.og_particles[n] for n in group_chain(sc, g)]
    mine = {q.name for q in parts}
    taken = {p.id for p in sc.og_particles if p.id and p.name not in mine}     # (ids set by hand elsewhere)
    top = id_tops()[0]
    ids = auto_ids(parts, first_pid, top, taken)
    if problems is None:
        problems = []
    for p in parts:
        if ids[p.name] is None:
            problems.append(f"particle {p.name}: no free id left below {top + 1}")
    ids = {k: v for k, v in ids.items() if v is not None}
    text = [particle_to_goal(p, ids[p.name], ids, problems) for p in parts if p.name in ids]
    return "\n\n".join(text + [group_to_goal(g, gid, ids, problems)])


# ── from the game ────────────────────────────────────────────────────────────

def _lib(root=""):
    return L.library(root or None)


def particle_from_game(scene, lib, pid):
    """The vanilla launcher pid as a particle named by its id (the one already here if there is one).
    -> (particle, added)"""
    name = str(pid)
    p = scene.og_particles.get(name)
    if p is not None:
        return p, False
    rec = lib.parts[pid]
    p = scene.og_particles.add()
    _set_name(p, name)
    p.source = rec["file"]
    for s in rec["specs"]:
        spec_from_goal(p.specs.add(), s)
    return p, True


def group_from_game(scene, lib, name):
    """A vanilla group with its whole particle chain (the group gets id 0 and its vanilla name + "-copied").
    -> (group, particles added, launcher ids no source defines)"""
    rec = lib.groups[name]
    pids = list(lib.chain(name))
    # (+ the game particles its commands launch when their code is copied with it: (-> *part-id-table* N))
    try:
        from .export.particles_export import command_info
        todo = [i for c in lib.commands(name) for i in command_info(lib, c).get("ids", ())]
        while todo:
            i = todo.pop()
            if i in lib.parts and i not in pids:
                pids.append(i)
                for s in lib.parts[i]["specs"]:
                    if s[0] == "next-launcher" and len(s) > 1 and L.is_int_atom(s[1]):
                        todo.append(int(s[1]))
                    elif s[0] in ("func", "birth-func") and len(s) > 1:
                        v = s[1][1] if isinstance(s[1], list) and s[1][:1] == ["quote"] else s[1]
                        if isinstance(v, str):
                            todo += command_info(lib, v).get("ids", ())
    except Exception:
        pass
    added = sum(particle_from_game(scene, lib, pid)[1] for pid in pids)
    g = scene.og_part_groups.add()
    # (Kuitar: <name>-copied, then -copied1, -copied2 ...: the game's own name would clash with its group)
    names = {x.name for x in scene.og_part_groups if x.as_pointer() != g.as_pointer()}
    base = (clean(name) or "group-new") + "-copied"
    _set_name(g, base if base not in names else
              next(f"{base}{k}" for k in itertools.count(1) if f"{base}{k}" not in names))
    g.source = rec["file"]
    keys = rec["keys"]
    for n in keys.get("flags") or []:
        prop = dict(GROUP_FLAGS).get(n)
        if prop:
            setattr(g, prop, True)
    b = keys.get("bounds")
    if isinstance(b, list) and len(b) == 5 and b[0] == "static-bspherem":
        g.bounds_mode = "MANUAL"
        nums = [L.atom_number(x) or 0.0 for x in b[1:]]
        g.bounds, g.bounds_r, g.bounds_lit = nums[:3], nums[3], " ".join(b[1:])
    for key, use, prop in (("duration", "use_duration", "duration"), ("linger-duration", "use_linger", "linger")):
        if key in keys:
            sec, lit, _s = _seconds_in(keys[key])
            setattr(g, use, True)
            setattr(g, prop, sec)
            setattr(g, prop + "_lit", lit if _s else "")
    for it in rec["items"]:
        x = g.items.add()
        x.particle = str(it["part"])
        kw = L._kw(it["rest"], 0)
        for key, prop in (("fade-after", "fade_after"), ("falloff-to", "falloff_to")):
            if key in kw:
                v, lit = _meters_in(kw[key])
                setattr(x, "use_" + prop, True)
                setattr(x, prop, v)
                setattr(x, prop + "_lit", lit)
        for n in kw.get("flags") or []:
            prop = dict(ITEM_FLAGS).get(n)
            if prop:
                setattr(x, prop, True)
        for t in ("period", "length", "offset"):
            if t in kw:
                ticks, lit, sec = _ticks_in(kw[t])
                setattr(x, "use_" + t, True)
                setattr(x, t, ticks)
                setattr(x, t + "_lit", lit)
                setattr(x, t + "_sec", sec)
        if "hour-mask" in kw:
            m = L.atom_number(kw["hour-mask"]) or 0
            x.use_hour_mask = True
            x.hour_mask = [bool(m >> h & 1) for h in range(24)]
            x.hour_mask_lit = kw["hour-mask"]
        if L.is_int_atom(kw.get("binding")):
            x.binding = str(L.atom_number(kw["binding"]))
    return g, added, lib.missing(name)


# ── operators ────────────────────────────────────────────────────────────────

def _particle(sc, name):
    if name:
        return sc.og_particles.get(name)
    i = sc.og_particle_index
    return sc.og_particles[i] if 0 <= i < len(sc.og_particles) else None


def _group(sc, name):
    if name:
        return sc.og_part_groups.get(name)
    i = sc.og_part_group_index
    return sc.og_part_groups[i] if 0 <= i < len(sc.og_part_groups) else None


def _index(i, n, active):
    """The row an operator works on (-1: the active one); None out of range."""
    i = active if i < 0 else i
    return i if 0 <= i < n else None


class OG_OT_PartFileAdd(bpy.types.Operator):
    """Add a part file"""
    bl_idname = "og.part_file_add"
    bl_label = "Add Part File"
    bl_options = {"REGISTER", "UNDO"}
    name: StringProperty(name="Name", default="my-part")

    def execute(self, ctx):
        sc = ctx.scene
        f = sc.og_part_files.add()
        f.name = self.name                        # (cleaned, made unique)
        sc.og_part_file_index = len(sc.og_part_files) - 1
        return {"FINISHED"}


class OG_OT_PartFileRemove(bpy.types.Operator):
    """Remove a part file (its groups stay, in no file)"""
    bl_idname = "og.part_file_remove"
    bl_label = "Remove Part File"
    bl_options = {"REGISTER", "UNDO"}
    index: IntProperty(default=-1, options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, ctx):
        return len(ctx.scene.og_part_files) > 0

    def execute(self, ctx):
        sc = ctx.scene
        i = _index(self.index, len(sc.og_part_files), sc.og_part_file_index)
        if i is None:
            return {"CANCELLED"}
        n = sc.og_part_files[i].name
        moved = [g for g in sc.og_part_groups if g.file == n]
        for g in moved:
            g.file = ""
        sc.og_part_files.remove(i)
        sc.og_part_file_index = max(0, min(i, len(sc.og_part_files) - 1))
        edited()
        if moved:
            self.report({"INFO"}, f"{len(moved)} group(s) now in no part file")
        return {"FINISHED"}


class OG_OT_PartGroupAdd(bpy.types.Operator):
    """Add a part group"""
    bl_idname = "og.part_group_add"
    bl_label = "Add Part Group"
    bl_options = {"REGISTER", "UNDO"}
    name: StringProperty(name="Name", default="group-new")
    file: StringProperty(name="Part file", default="")

    def execute(self, ctx):
        sc = ctx.scene
        g = sc.og_part_groups.add()
        g.name = self.name
        g.file = self.file if self.file in sc.og_part_files else ""
        sc.og_part_group_index = len(sc.og_part_groups) - 1
        return {"FINISHED"}


class OG_OT_PartGroupRemove(bpy.types.Operator):
    """Remove a part group (its particles stay)"""
    bl_idname = "og.part_group_remove"
    bl_label = "Remove Part Group"
    bl_options = {"REGISTER", "UNDO"}
    index: IntProperty(default=-1, options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, ctx):
        return len(ctx.scene.og_part_groups) > 0

    def execute(self, ctx):
        sc = ctx.scene
        i = _index(self.index, len(sc.og_part_groups), sc.og_part_group_index)
        if i is None:
            return {"CANCELLED"}
        sc.og_part_groups.remove(i)
        sc.og_part_group_index = max(0, min(i, len(sc.og_part_groups) - 1))
        edited()
        return {"FINISHED"}


# a new particle's specs: something visible (no :a = invisible, no :timer = never drawn)
STARTER = (["texture", ["hotdot", "effects"]], ["num", "1.0"], ["scale-x", ["meters", "0.25"]],
           ["scale-y", ":copy", "scale-x"], ["r", "128.0"], ["g", "128.0"], ["b", "128.0"], ["a", "64.0"],
           ["vel-y", ["meters", "0.01"]], ["timer", ["seconds", "1"]], ["flags", ["bit2"]])


class OG_OT_ParticleAdd(bpy.types.Operator):
    """Add a particle"""
    bl_idname = "og.particle_add"
    bl_label = "Add Particle"
    bl_options = {"REGISTER", "UNDO"}
    name: StringProperty(name="Name", default="particle")
    starter: BoolProperty(name="Starter specs", default=True, description="A small visible puff to start from")

    def execute(self, ctx):
        sc = ctx.scene
        p = sc.og_particles.add()
        p.name = self.name
        if self.starter:
            for s in STARTER:
                spec_from_goal(p.specs.add(), s)
        sc.og_particle_index = len(sc.og_particles) - 1
        return {"FINISHED"}


class OG_OT_ParticleRemove(bpy.types.Operator):
    """Remove a particle (groups and particles linking to it keep its name)"""
    bl_idname = "og.particle_remove"
    bl_label = "Remove Particle"
    bl_options = {"REGISTER", "UNDO"}
    index: IntProperty(default=-1, options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, ctx):
        return len(ctx.scene.og_particles) > 0

    def execute(self, ctx):
        sc = ctx.scene
        i = _index(self.index, len(sc.og_particles), sc.og_particle_index)
        if i is None:
            return {"CANCELLED"}
        n = sc.og_particles[i].name
        sc.og_particles.remove(i)
        sc.og_particle_index = max(0, min(i, len(sc.og_particles) - 1))
        edited()
        refs = sum(it.particle == n or it.binding == n for g in sc.og_part_groups for it in g.items)
        refs += sum(s.mode == "LAUNCHER" and s.launcher == n for p in sc.og_particles for s in p.specs)
        if refs:
            self.report({"WARNING"}, f"{refs} link(s) still name '{n}'")
        return {"FINISHED"}


class OG_OT_PartItemAdd(bpy.types.Operator):
    """Add an item (a particle it launches) to a group"""
    bl_idname = "og.part_item_add"
    bl_label = "Add Group Item"
    bl_options = {"REGISTER", "UNDO"}
    group: StringProperty(default="", options={"SKIP_SAVE"})
    particle: StringProperty(name="Particle", default="")

    @classmethod
    def poll(cls, ctx):
        return len(ctx.scene.og_part_groups) > 0

    def execute(self, ctx):
        g = _group(ctx.scene, self.group)
        if g is None:
            return {"CANCELLED"}
        it = g.items.add()
        it.particle = self.particle
        g.item_index = len(g.items) - 1
        return {"FINISHED"}


class OG_OT_PartItemRemove(bpy.types.Operator):
    """Remove a group's item (the particle stays)"""
    bl_idname = "og.part_item_remove"
    bl_label = "Remove Group Item"
    bl_options = {"REGISTER", "UNDO"}
    group: StringProperty(default="", options={"SKIP_SAVE"})
    index: IntProperty(default=-1, options={"SKIP_SAVE"})

    def execute(self, ctx):
        g = _group(ctx.scene, self.group)
        i = None if g is None else _index(self.index, len(g.items), g.item_index)
        if i is None:
            return {"CANCELLED"}
        g.items.remove(i)
        g.item_index = max(0, min(i, len(g.items) - 1))
        edited()
        return {"FINISHED"}


class OG_OT_PartSpecAdd(bpy.types.Operator):
    """Add a spec to a particle (in the game's field order)"""
    bl_idname = "og.part_spec_add"
    bl_label = "Add Spec"
    bl_options = {"REGISTER", "UNDO"}
    particle: StringProperty(default="", options={"SKIP_SAVE"})
    field: EnumProperty(name="Field", items=FIELD_ITEMS)

    @classmethod
    def poll(cls, ctx):
        return len(ctx.scene.og_particles) > 0

    def execute(self, ctx):
        p = _particle(ctx.scene, self.particle)
        if p is None:
            return {"CANCELLED"}
        if add_spec(p, self.field) is None:
            self.report({"WARNING"}, f"'{p.name}' already has :{self.field}")
            return {"CANCELLED"}
        return {"FINISHED"}


def add_spec(p, field):
    """A new spec (its default value) at its place in field order; None if p already has the field."""
    if any(s.field == field for s in p.specs):
        return None
    r = p.specs.add()
    default_spec(r, field)
    k = L.ORDER[field]
    at = sum(L.ORDER.get(s.field, len(L.ORDER)) <= k for s in p.specs) - 1   # (its place in field order)
    p.specs.move(len(p.specs) - 1, at)
    p.spec_index = at
    edited()
    return p.specs[at]


def default_spec(row, field):
    """A new spec's starting value (by kind; the units the game's files mostly use)."""
    kind = L.FIELD[field][3]
    if kind == "texture":
        return spec_from_goal(row, [field, ["hotdot", "effects"]])
    if kind == "flags":
        return spec_from_goal(row, [field, []])
    if kind == "symbol":
        spec_from_goal(row, [field, ["quote", "x"]])
        row.symbol = ""
        return
    if kind == "launcher":
        spec_from_goal(row, [field, "0"])
        row.launcher = ""
        return
    if kind == "sound":
        return spec_from_goal(row, [field, ["static-sound-spec", '"spark"', ":num", "0.1"]])
    if kind == "int":
        return spec_from_goal(row, [field, ["seconds", "1"]] if field in ("timer", "next-time") else [field, "0"])
    if field in ("r", "g", "b", "a"):
        return spec_from_goal(row, [field, "128.0"])
    if field == "num":
        return spec_from_goal(row, [field, "1.0"])
    if re.match(r"(x|y|z|scale|vel|accel|conerot-radius)", field):
        return spec_from_goal(row, [field, ["meters", "0.0"]])
    if re.match(r"(rot|launchrot|conerot|rotate)", field):
        return spec_from_goal(row, [field, ["degrees", "0.0"]])
    return spec_from_goal(row, [field, "0.0"])


class OG_OT_PartSpecRemove(bpy.types.Operator):
    """Remove a particle's spec"""
    bl_idname = "og.part_spec_remove"
    bl_label = "Remove Spec"
    bl_options = {"REGISTER", "UNDO"}
    particle: StringProperty(default="", options={"SKIP_SAVE"})
    index: IntProperty(default=-1, options={"SKIP_SAVE"})

    def execute(self, ctx):
        p = _particle(ctx.scene, self.particle)
        i = None if p is None else _index(self.index, len(p.specs), p.spec_index)
        if i is None:
            return {"CANCELLED"}
        p.specs.remove(i)
        p.spec_index = max(0, min(i, len(p.specs) - 1))
        edited()
        return {"FINISHED"}


_LISTS = [("FILES", "Part files", ""), ("GROUPS", "Part groups", ""), ("PARTICLES", "Particles", ""),
          ("ITEMS", "Group items", "The active group's"), ("SPECS", "Specs", "The active particle's")]


class OG_OT_PartMove(bpy.types.Operator):
    """Move the active row up / down"""
    bl_idname = "og.part_move"
    bl_label = "Move"
    bl_options = {"REGISTER", "UNDO"}
    what: EnumProperty(items=_LISTS)
    direction: EnumProperty(items=[("UP", "Up", ""), ("DOWN", "Down", "")])

    def _target(self, sc):
        """(collection, owner of the index, index property)"""
        if self.what == "FILES":
            return sc.og_part_files, sc, "og_part_file_index"
        if self.what == "GROUPS":
            return sc.og_part_groups, sc, "og_part_group_index"
        if self.what == "PARTICLES":
            return sc.og_particles, sc, "og_particle_index"
        o = _group(sc, "") if self.what == "ITEMS" else _particle(sc, "")
        if o is None:
            return None
        return (o.items, o, "item_index") if self.what == "ITEMS" else (o.specs, o, "spec_index")

    def execute(self, ctx):
        t = self._target(ctx.scene)
        if t is None:
            return {"CANCELLED"}
        coll, owner, prop = t
        i = getattr(owner, prop)
        j = i + (-1 if self.direction == "UP" else 1)
        if not (0 <= i < len(coll) and 0 <= j < len(coll)):
            return {"CANCELLED"}
        coll.move(i, j)
        setattr(owner, prop, j)
        edited()                                      # (item order: the game's launch order)
        return {"FINISHED"}


class OG_OT_PartGroupFromGame(bpy.types.Operator):
    """Copy one of the game's part groups and its particles (named by their game ids; ones already here are
    used, not copied again)"""
    bl_idname = "og.part_group_from_game"
    bl_label = "Group From Game"
    bl_options = {"REGISTER", "UNDO"}
    group: StringProperty(name="Group", description="The game's group name (group-...)")
    root: StringProperty(options={"HIDDEN", "SKIP_SAVE"})       # (goal_src/jak1; empty: the install's)

    def execute(self, ctx):
        try:
            lib = _lib(self.root)
        except Exception as e:
            self.report({"ERROR"}, f"Can't read the game's particles: {e}")
            return {"CANCELLED"}
        if self.group not in lib.groups:
            self.report({"ERROR"}, f"No game group '{self.group}'")
            return {"CANCELLED"}
        sc = ctx.scene
        g, added, missing = group_from_game(sc, lib, self.group)
        sc.og_part_group_index = len(sc.og_part_groups) - 1
        msg = f"{g.name}: {len(g.items)} item(s), {added} particle(s) added"
        if missing:
            self.report({"WARNING"}, msg + f"; the game never defines launcher(s) {', '.join(map(str, missing))}")
        else:
            self.report({"INFO"}, msg)
        return {"FINISHED"}


class OG_OT_PartImportParticles(bpy.types.Operator):
    """Copy the game's particles of one file (or of every file), named by their game ids"""
    bl_idname = "og.part_import_particles"
    bl_label = "Import Game Particles"
    bl_options = {"REGISTER", "UNDO"}
    file: StringProperty(name="File", description="goal_src path (levels/village1/village1-part.gc); empty: all")
    root: StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    def execute(self, ctx):
        try:
            lib = _lib(self.root)
        except Exception as e:
            self.report({"ERROR"}, f"Can't read the game's particles: {e}")
            return {"CANCELLED"}
        if self.file and self.file not in lib.files:
            self.report({"ERROR"}, f"No game particles in '{self.file}'")
            return {"CANCELLED"}
        pids = lib.files[self.file]["parts"] if self.file else sorted(lib.parts)
        added = sum(particle_from_game(ctx.scene, lib, pid)[1] for pid in pids)
        self.report({"INFO"}, f"{added} particle(s) added, {len(pids) - added} already here")
        return {"FINISHED"}


def blend_spawners(objs):
    """Names of the actors launching a group of this .blend (part-spawner > This .blend's particles)."""
    from .collections import actor_etype
    return [o.name for o in objs if o.get("og_part_file") == "blend" and actor_etype(o) == "part-spawner"]


def unused_particles(sc):
    """Names of the particles no group launches: not a part's particle or binding of any group, nor reached
    through a next-launcher of one that is (transitively)."""
    used = set()
    for g in sc.og_part_groups:
        used.update(group_chain(sc, g))
    return [p.name for p in sc.og_particles if p.name not in used]


class OG_OT_ParticleRemoveUnused(bpy.types.Operator):
    """Remove every particle no group uses (not a part's particle or binding, nor a next-launcher of a used one)"""
    bl_idname = "og.particle_remove_unused"
    bl_label = "Remove Unused Particles"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, ctx):
        return len(ctx.scene.og_particles) > 0

    def invoke(self, ctx, event):
        n = len(unused_particles(ctx.scene))
        if not n:
            self.report({"INFO"}, "Every particle is used by a group")
            return {"CANCELLED"}
        return ctx.window_manager.invoke_confirm(
            self, event, title="Remove Unused Particles",
            message=f"Remove {n} particle{'s' * (n != 1)} no group uses?", confirm_text=f"Remove {n}",
            icon="WARNING")

    def execute(self, ctx):
        sc = ctx.scene
        gone = set(unused_particles(sc))
        if not gone:
            return {"CANCELLED"}
        cur = sc.og_particles[sc.og_particle_index].name if 0 <= sc.og_particle_index < len(sc.og_particles) else ""
        for i in range(len(sc.og_particles) - 1, -1, -1):
            if sc.og_particles[i].name in gone:
                sc.og_particles.remove(i)
        i = sc.og_particles.find(cur)
        sc.og_particle_index = i if i >= 0 else max(0, min(sc.og_particle_index, len(sc.og_particles) - 1))
        edited()
        self.report({"INFO"}, f"{len(gone)} unused particle(s) removed")
        return {"FINISHED"}


CLASSES = (OGPartFile, OGPartItem, OGPartGroup, OGParticleSpec, OGParticle,
           OG_OT_PartFileAdd, OG_OT_PartFileRemove, OG_OT_PartGroupAdd, OG_OT_PartGroupRemove,
           OG_OT_ParticleAdd, OG_OT_ParticleRemove, OG_OT_PartItemAdd, OG_OT_PartItemRemove,
           OG_OT_PartSpecAdd, OG_OT_PartSpecRemove, OG_OT_PartMove, OG_OT_PartGroupFromGame,
           OG_OT_PartImportParticles, OG_OT_ParticleRemoveUnused)

_SCENE_PROPS = ("og_part_files", "og_part_file_index", "og_part_groups", "og_part_group_index",
                "og_particles", "og_particle_index", "og_part_focus")
FOCUS = [("GROUP", "Part group", "The selected part group's settings"),
         ("FILE", "Part file", "The selected part file's info (its groups are marked in the group list)")]


def _focus(what):
    def update(self, ctx):
        if self.og_part_focus != what:
            self.og_part_focus = what
    return update


def register_props():
    S = bpy.types.Scene
    S.og_part_files = CollectionProperty(type=OGPartFile)
    S.og_part_file_index = IntProperty(update=_focus("FILE"))
    S.og_part_groups = CollectionProperty(type=OGPartGroup)
    S.og_part_group_index = IntProperty(update=_focus("GROUP"))
    S.og_part_focus = EnumProperty(name="Showing", items=FOCUS, default="GROUP",
                                   description="Which list was picked last (the panels under it follow)")
    S.og_particles = CollectionProperty(type=OGParticle)
    S.og_particle_index = IntProperty()


def unregister_props():
    for p in _SCENE_PROPS:
        if hasattr(bpy.types.Scene, p):
            delattr(bpy.types.Scene, p)
