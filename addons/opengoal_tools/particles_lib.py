"""The game's particles, read from the install's GOAL source (OpenGOAL Particles tab: "From game" templates and
per-level copies of vanilla groups).

defpartgroup (a group: :id, :bounds, :flags, :duration, :linger-duration, :parts = sp-items) and defpart (a launcher:
:init-specs, one spec per field) are kept as read (nested lists of atoms, GOAL_reader's), so writing one back gives
the same code; value() / spec_mode() read what a spec means.

Field order (FIELDS) is the game's sp-field-id: a launcher's specs must come in that order (the launcher reads them
in one pass: a spec out of order and every one after it in its block are lost). Units: 300 ticks a second (5 a
frame at 60 fps); (meters x) = x * 4096, (degrees x) = x * 65536 / 360, (seconds x) = int(x * 300).
"""
from __future__ import annotations

import re
from pathlib import Path

# (sp-field-id, name, block, kind) — sparticle-launcher-h.gc. Blocks: misc (once per launch), sprite / cpu (per
# particle), launch (where / which way it starts). Kinds: float, int, texture, symbol, launcher, sound, flags.
FIELDS = (
    (1, "texture", "misc", "texture"), (2, "anim", "misc", "int"), (3, "anim-speed", "misc", "float"),
    (4, "birth-func", "misc", "symbol"), (5, "joint/refpoint", "misc", "int"), (6, "num", "misc", "float"),
    (7, "sound", "misc", "sound"),
    (10, "x", "sprite", "float"), (11, "y", "sprite", "float"), (12, "z", "sprite", "float"),
    (13, "scale-x", "sprite", "float"), (14, "rot-x", "sprite", "float"), (15, "rot-y", "sprite", "float"),
    (16, "rot-z", "sprite", "float"), (17, "scale-y", "sprite", "float"),
    (18, "r", "sprite", "float"), (19, "g", "sprite", "float"), (20, "b", "sprite", "float"), (21, "a", "sprite", "float"),
    (24, "omega", "cpu", "float"), (25, "vel-x", "cpu", "float"), (26, "vel-y", "cpu", "float"), (27, "vel-z", "cpu", "float"),
    (28, "scalevel-x", "cpu", "float"), (29, "rotvel-x", "cpu", "float"), (30, "rotvel-y", "cpu", "float"),
    (31, "rotvel-z", "cpu", "float"), (32, "scalevel-y", "cpu", "float"),
    (33, "fade-r", "cpu", "float"), (34, "fade-g", "cpu", "float"), (35, "fade-b", "cpu", "float"), (36, "fade-a", "cpu", "float"),
    (37, "accel-x", "cpu", "float"), (38, "accel-y", "cpu", "float"), (39, "accel-z", "cpu", "float"),
    (40, "dummy", "cpu", "float"), (41, "quat-x", "cpu", "float"), (42, "quat-y", "cpu", "float"),
    (43, "quat-z", "cpu", "float"), (44, "quad-w", "cpu", "float"),
    (45, "friction", "cpu", "float"), (46, "timer", "cpu", "int"), (47, "flags", "cpu", "flags"),
    (48, "userdata", "cpu", "float"), (49, "func", "cpu", "symbol"), (50, "next-time", "cpu", "int"),
    (51, "next-launcher", "cpu", "launcher"),
    (54, "launchrot-x", "launch", "float"), (55, "launchrot-y", "launch", "float"), (56, "launchrot-z", "launch", "float"),
    (57, "launchrot-w", "launch", "float"),
    (58, "conerot-x", "launch", "float"), (59, "conerot-y", "launch", "float"), (60, "conerot-z", "launch", "float"),
    (61, "conerot-w", "launch", "float"), (62, "conerot-radius", "launch", "float"), (63, "rotate-y", "launch", "float"),
)
FIELD = {f[1]: f for f in FIELDS}
ORDER = {f[1]: i for i, f in enumerate(FIELDS)}

# sp-cpuinfo-flag (sparticle-h.gc): what each does (the game's names; bits 3 / 4 = additive / subtractive blend)
SP_FLAGS = (
    ("bit0", "Dies when its size goes below 0"), ("bit1", "Dies when its colour reaches black"),
    ("bit2", "Dies when its alpha reaches 0"), ("bit3", "Additive blend"), ("bit4", "Subtractive blend"),
    ("bit7", "Orbits its parent (omega = angle)"), ("aux-list", "Distortion (heat wave): no texture, r / g / b = radii"),
    ("bit9", "Writes depth"), ("bit12", "Tinted by the time of day"), ("bit13", "Moves while the game is paused"),
    ("bit14", "Matrix 1"), ("use-global-acc", "Acceleration not turned by rotate-y"),
    ("launch-along-z", "Cone along Z (not Y)"), ("left-multiply-quat", "3D: next launcher turns it (left)"),
    ("right-multiply-quat", "3D: next launcher turns it (right)"), ("set-conerot", "3D: faces rotate-y + 90°"),
)
ITEM_FLAGS = (("is-3d", "3D (a quad, not a sprite facing the camera)"), ("start-dead", "Off until a particle binds it"),
              ("launch-asap", "One burst"), ("bit1", "Restart a missed period"), ("bit6", "Burst on every spawn"))
GROUP_FLAGS = (("use-local-clock", "Own clock (runs only while spawning)"), ("always-draw", "Never culled"),
               ("screen-space", "On the screen (HUD)"))

UNITS = {"meters": 4096.0, "degrees": 65536.0 / 360.0, "seconds": 300.0}

# the game's own ids end here (the add-on gives levels the ones above: project_file.PART_FLOOR / GROUP_FLOOR)
VANILLA_PART_MAX, VANILLA_GROUP_MAX = 2968, 708


# ── values ───────────────────────────────────────────────────────────────────

def is_int_atom(a):
    return isinstance(a, str) and re.fullmatch(r"-?(\d+|#x[0-9a-fA-F]+|#b[01]+)", a) is not None


def atom_number(a):
    """A number atom's value (int or float), None if it isn't one."""
    if not isinstance(a, str):
        return None
    try:
        if a.startswith("#x") or a.startswith("-#x"):
            return int(a.replace("#x", "0x"), 16)
        if a.startswith("#b"):
            return int(a[2:], 2)
        return int(a) if is_int_atom(a) else float(a)
    except ValueError:
        return None


def value(v):
    """(game value, unit, is int) of one spec value: 1.5, (meters 2), (degrees 90), (seconds 0.5) ...; None if it
    isn't a number."""
    if isinstance(v, list) and len(v) == 2 and v[0] in UNITS:
        n = atom_number(v[1])
        if n is None:
            return None
        if v[0] == "seconds":
            return int(n * UNITS["seconds"]), "seconds", True
        return float(n) * UNITS[v[0]], v[0], False
    n = atom_number(v)
    if n is None:
        return None
    return n, "", isinstance(n, int)


def spec_mode(spec):
    """How a spec ([field, values...]) sets its field: fixed / random / stepped / copy / symbol / texture / flags /
    launcher / sound / other."""
    field, vals = spec[0], spec[1:]
    kind = FIELD.get(field, (0, field, "", ""))[3]
    if vals and vals[0] == ":copy":
        return "copy"
    if kind in ("texture", "flags", "sound", "launcher", "symbol"):
        return kind
    nums = [value(x) for x in vals]
    if not nums or any(n is None for n in nums):
        return "other"
    if len(nums) == 1:
        return "fixed"
    if len(nums) == 3 and nums[1][2] and not nums[0][2]:
        return "stepped"          # a + c * floor(rand * (b + 1))
    return "random"


# ── GOAL text ────────────────────────────────────────────────────────────────

def to_text(x):
    if isinstance(x, list):
        if len(x) == 2 and x[0] == "quote":
            return "'" + to_text(x[1])
        return "(" + " ".join(to_text(y) for y in x) + ")"
    return x


def _kw(form, start):
    """:key value pairs of a form from index start -> dict (order kept)."""
    out = {}
    i = start
    while i < len(form) - 1:
        k = form[i]
        if isinstance(k, str) and k.startswith(":"):
            out[k[1:]] = form[i + 1]
            i += 2
        else:
            i += 1
    return out


def part_text(pid, specs):
    """defpart from its specs ([field, values...] lists, in field order)."""
    lines = [f"(defpart {pid}", "  :init-specs"]
    body = ["(:" + s[0] + "".join(" " + to_text(v) for v in s[1:]) + ")" for s in specs]
    if not body:
        return "\n".join(lines) + "\n  ())"
    body[0] = "  (" + body[0]
    for i in range(1, len(body)):
        body[i] = "   " + body[i]
    body[-1] += "))"
    return "\n".join(lines + body)


def group_text(name, g):
    """defpartgroup from a group record (see parse_text)."""
    out = [f"(defpartgroup {name}", f"  :id {g['id']}"]
    for k in ("duration", "linger-duration", "flags", "bounds"):
        if k in g["keys"]:
            out.append(f"  :{k} {to_text(g['keys'][k])}")
    out.append("  :parts")
    items = [to_text(["sp-item", str(it["part"])] + it["rest"]) for it in g["items"]]
    if not items:
        out.append("  ())")
        return "\n".join(out)
    items[0] = "  (" + items[0]
    for i in range(1, len(items)):
        items[i] = "   " + items[i]
    items[-1] += "))"
    return "\n".join(out + items)


def _walk(forms):
    for f in forms:
        if isinstance(f, list):
            yield f
            yield from _walk(f)


def parse_text(text, source=""):
    """(parts {id: {"specs", "file"}}, groups {name: {"id", "keys", "items", "file"}}) defined in GOAL text."""
    from .goal_import import read_sexprs
    parts, groups = {}, {}
    for f in _walk(read_sexprs(text)):
        if not f or not isinstance(f[0], str):
            continue
        if f[0] == "defpart" and len(f) >= 2 and is_int_atom(f[1]):
            kw = _kw(f, 2)
            specs = kw.get("init-specs")
            if not isinstance(specs, list):
                continue
            ok = [s for s in specs if isinstance(s, list) and s and isinstance(s[0], str) and s[0].startswith(":")]
            parts[int(f[1])] = {"specs": [[s[0][1:]] + s[1:] for s in ok], "file": source}
        elif f[0] == "defpartgroup" and len(f) >= 2 and isinstance(f[1], str):
            kw = _kw(f, 2)
            gid = atom_number(kw.get("id"))
            if gid is None:
                continue
            items = []
            for it in kw.get("parts") or []:
                if isinstance(it, list) and len(it) >= 2 and it[0] == "sp-item" and is_int_atom(it[1]):
                    items.append({"part": int(it[1]), "rest": it[2:]})
            groups[f[1]] = {"id": int(gid), "items": items, "file": source,
                            "keys": {k: v for k, v in kw.items() if k not in ("id", "parts")}}
    return parts, groups


# ── the install's library ────────────────────────────────────────────────────

class Library:
    """Every vanilla group / launcher of an install (ids up to the game's own; the add-on's levels are left out),
    the texture names (tpage, index) and the group-name constants."""

    def __init__(self, parts, groups, textures, files, funcs=None, root=None, defs=None, game=None):
        self.parts, self.groups, self.textures, self.files = parts, groups, textures, files
        self.funcs = funcs or {}
        self.group_by_id = {g["id"]: n for n, g in groups.items()}
        self.root = Path(root) if root else None
        self.defs = defs or {}                  # top-level name -> [(kind, goal_src file)] (defun, deftype ...)
        self.game = game or set()               # object names in GAME.CGO (always loaded)
        self.cmd_cache = {}                     # particles_export.command_info's results (this library's)

    def always(self, rel):
        """A goal_src file (levels/x/y.gc) is compiled into GAME.CGO."""
        return bool(rel) and Path(rel).stem in self.game

    def form_text(self, name, rel):
        """The exact text of the top-level (def... name ...) form in a goal_src file ('' when not found)."""
        if self.root is None or not rel:
            return ""
        try:
            text = (self.root / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        return top_form(text, name)

    def commands(self, name):
        """The func / birth-func commands a group's launchers use (names)."""
        out = []
        for p in self.chain(name):
            for s in self.parts[p]["specs"]:
                if s[0] in ("func", "birth-func") and len(s) > 1:
                    v = s[1][1] if isinstance(s[1], list) and s[1][:1] == ["quote"] else s[1]
                    if isinstance(v, str) and v not in out:
                        out.append(v)
        return out

    def chain(self, name):
        """A group's launchers: its items' parts, their next-launcher / binding ones (sorted ids)."""
        g = self.groups[name]
        todo = [it["part"] for it in g["items"]]
        for it in g["items"]:
            b = _kw(it["rest"], 0).get("binding")
            if is_int_atom(b):
                todo.append(int(b))
        seen = set()
        while todo:
            p = todo.pop()
            if p in seen or p not in self.parts:
                continue
            seen.add(p)
            for s in self.parts[p]["specs"]:
                if s[0] == "next-launcher" and len(s) > 1 and is_int_atom(s[1]):
                    todo.append(int(s[1]))
        return sorted(seen)

    def missing(self, name):
        """Launcher ids a group uses that no source defines."""
        g = self.groups[name]
        return sorted({it["part"] for it in g["items"]} - set(self.parts))

    def group_code(self, name):
        """The group and its launchers as GOAL text (vanilla ids)."""
        return "\n\n".join([part_text(p, self.parts[p]["specs"]) for p in self.chain(name)]
                           + [group_text(name, self.groups[name])])


_CACHE = {}
_DEF_RE = re.compile(r"^\(def(?:un|behavior)\s+([^\s()]+)", re.M)
# every top-level definition (what a command's code may need: its file's types, globals, other functions)
_TOP_RE = re.compile(r"^\((defun|defbehavior|deftype|define|define-perm|defstate|defmacro|defconstant|"
                     r"defglobalconstant|defenum|defpartgroup)\s+([^\s()]+)", re.M)


def top_form(text, name):
    """The exact text of the top-level form (def... name ...) of GOAL text ('' when there is none)."""
    from .goal_import import _TOKEN
    depth, start = 0, -1
    for m in _TOKEN.finditer(text):
        t = m.group(0)
        if t[0].isspace() or t[0] == ";" or t.startswith("#|") or t[0] == '"' or t.startswith("#\\"):
            continue
        if t == "(":
            if depth == 0:
                start = m.start()
            depth += 1
        elif t == ")" and depth:
            depth -= 1
            if depth == 0 and start >= 0:
                form = text[start:m.end()]
                head = re.match(r"\(\s*(def[a-z-]*)\s+([^\s()]+)", form)
                if head and head.group(2) == name:
                    return form
                start = -1
    return ""


def _sources(root):
    for p in sorted(root.rglob("*.gc")):
        rel = p.relative_to(root).as_posix()
        if "/old/" in rel or rel.startswith("levels/level-tools/"):
            continue
        yield p, rel


def _own_level_dirs(root):
    """Folder names of the custom levels (goal_src/jak1/levels/<name> with a custom_assets/jak1/levels/<name> folder:
    written by the level exports)."""
    try:
        d = Path(root).parent.parent / "custom_assets" / "jak1" / "levels"
        return frozenset(e.name for e in d.iterdir() if e.is_dir()) if d.is_dir() else frozenset()
    except OSError:
        return frozenset()


def _is_own(rel, own):
    parts = rel.split("/")
    return len(parts) > 2 and parts[0] == "levels" and parts[1] in own


def library(root=None):
    """The install's Library (goal_src/jak1), read once per session while its files don't change."""
    if root is None:
        from .export.paths import _goal_src
        root = _goal_src()
    root = Path(root)
    srcs = []
    own = _own_level_dirs(root)
    for p, rel in _sources(root):
        try:
            srcs.append((p, rel, p.stat().st_mtime_ns))
        except OSError:
            pass
    # (the custom levels' files: only their names in the key, every level export rewrites them; their particles are
    # past the game's ids, left out anyway)
    key = (str(root), hash(tuple((r, None if _is_own(r, own) else m) for _p, r, m in srcs)))
    hit = _CACHE.get("lib")
    if hit is not None and hit[0] == key:
        return hit[1]
    parts, groups, files = {}, {}, {}
    defs = {}                                   # defun / defbehavior name -> file (the commands' code)
    tops = {}                                   # any top-level definition: name -> [(kind, file)]
    for p, rel, _m in srcs:
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for m in _DEF_RE.finditer(text):
            defs.setdefault(m.group(1), rel)
        for m in _TOP_RE.finditer(text):
            tops.setdefault(m.group(2), []).append((m.group(1), rel))
        if "(defpart" not in text:
            continue
        ps, gs = parse_text(text, rel)
        ps = {k: v for k, v in ps.items() if k <= VANILLA_PART_MAX}
        gs = {k: v for k, v in gs.items() if v["id"] <= VANILLA_GROUP_MAX}
        if ps or gs:
            files[rel] = {"parts": sorted(ps), "groups": sorted(gs)}
        parts.update(ps)
        groups.update(gs)
    textures = {}
    tf = root / "engine" / "data" / "textures.gc"
    if tf.is_file():
        for m in re.finditer(r"^\(def-tex\s+(\S+)\s+(\S+)\s+(\d+)\)", tf.read_text(encoding="utf-8", errors="replace"), re.M):
            textures[(m.group(1), m.group(2))] = int(m.group(3))
    # the commands the launchers use: where their code is, and whether it's always loaded (in GAME.CGO)
    game = set()
    gd = root / "dgos" / "game.gd"
    if gd.is_file():
        game = set(re.findall(r'"([^"\s]+)\.o"', gd.read_text(encoding="utf-8", errors="replace")))
    funcs = {}
    for pr in parts.values():
        for s in pr["specs"]:
            if s[0] in ("func", "birth-func") and len(s) > 1:
                v = s[1][1] if isinstance(s[1], list) and s[1][:1] == ["quote"] else s[1]
                if isinstance(v, str) and v not in funcs:
                    f = defs.get(v)
                    funcs[v] = {"kind": s[0], "file": f, "always": bool(f) and Path(f).stem in game}
    # + the add-on's own commands (levels/level-tools/lt-part-rotate.gc, GAME.CGO: written by every export)
    from .export.level_tools import ADDON_COMMANDS, ADDON_COMMANDS_FILE
    for n, (kind, _d) in ADDON_COMMANDS.items():
        funcs[n] = {"kind": kind, "file": ADDON_COMMANDS_FILE, "always": True, "addon": True}
    lib = Library(parts, groups, textures, files, funcs, root=root, defs=tops, game=game)
    _CACHE["lib"] = (key, lib)
    return lib


def db_library(base=None, root=None):
    """The groups of the database's "part_files" (actor records: goal_src/jak1 paths of custom part files, any ids),
    for the particle preview of the actors whose "particles" name them: a Library of those groups (their launchers
    + the base library's, the files' own winning) or None when the database lists none. Read again when a file
    changes; problems (a missing file) in .problems. Kept apart from the install's library (its pickers and the
    export's copies of the game's groups don't see them)."""
    from . import db as _db
    rels = _db.part_files()
    if not rels:
        return None
    if root is None:
        root = base.root if base is not None and base.root is not None else None
    if root is None:
        from .export.paths import _goal_src
        root = _goal_src()
    root = Path(root)
    stamps = []
    for rel in rels:
        try:
            stamps.append((rel, (root / rel).stat().st_mtime_ns))
        except OSError:
            stamps.append((rel, None))
    key = (str(root), tuple(stamps), id(base))
    hit = _CACHE.get("db")
    if hit is not None and hit[0] == key:
        return hit[1]
    parts, groups, files, problems = {}, {}, {}, []
    for rel, m in stamps:
        if m is None:
            problems.append(f"database part_files: {rel} not found in {root}")
            continue
        try:
            ps, gs = parse_text((root / rel).read_text(encoding="utf-8", errors="replace"), rel)
        except Exception as e:
            problems.append(f"database part_files: {rel} unreadable ({type(e).__name__}: {e})")
            continue
        files[rel] = {"parts": sorted(ps), "groups": sorted(gs)}
        parts.update(ps)
        for n, g in gs.items():
            groups.setdefault(n, g)
    lib = Library(dict(base.parts) if base is not None else {}, groups, base.textures if base is not None else {},
                  files, base.funcs if base is not None else {}, root=root)
    lib.parts.update(parts)                     # (a file's own launchers win: loaded after the game's in game)
    lib.problems = problems
    for p in problems:
        print(f"[OpenGOAL] {p}")
    _CACHE["db"] = (key, lib)
    return lib
