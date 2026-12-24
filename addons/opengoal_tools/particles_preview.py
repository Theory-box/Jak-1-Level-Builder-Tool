"""Particle preview (OpenGOAL Particles tab): the game's particle launch + per-frame update rebuilt in numpy, drawn in
the 3D view by a GPU handler, played on its own 60 fps clock (Play / Pause / Stop; the scene frame doesn't move).

What it shows: the part group last picked in the editor, a selected particle actor's group (part-spawner, at its
place), a game group picked in two drop-downs (file > group; at the 3D cursor), or all in level: every particle actor
of the active level, each at its place (see Multi: shared simulations, culled like the game's is-visible?). Particle
actors are also the actors with DB "particles" (the game groups their own code launches: vents, eco), shown at the
actor + the DB offset (a Multi, even for the selected one: an actor can have several groups).

The simulation follows the game's code (sparticle-launcher.gc / sparticle.gc and their mips2c routines):
- a group's items (sp-item) launch every frame: num particles a frame (fractions add up in the item's accum), the
  period / length / offset duty cycle (prorated at its edges, bit1: restart a missed period), launch-asap (one burst;
  with bit6: a burst every frame), start-dead items switched on by a particle of a :binding item (launched from that
  particle, switched off when it dies);
- each launch reads the launcher's specs block by block exactly like sp-init-fields! (field order: a spec out of order
  and the rest of its block are lost; missing fields are 0); values fixed / random a + c * rand * b / stepped
  a + c * int(rand * (b + 1)) / int random / :copy; an int literal in a float field is its raw bits (~0) and back;
- launch: launchrot then conerot turn the velocity, the cone radius offsets the start, rotate-y turns the offset, the
  velocity and the acceleration (not with use-global-acc), launch-along-z, set-conerot; 3D: euler (z x y) to a
  quaternion, rotvel x 5 as a per-frame quaternion; a particle bound to a 3D parent turns with it; rgb clamped to 255;
- every frame: timer (-1 forever, 0 = gone), the func (track root, water / drop levels, eco-fadeout), next-time ->
  relaunch from the next launcher (only the fields it lists; 3D: its rotation, left / right-multiply-quat), accel,
  friction, velocity, scale / rotation / colour speeds (colour clamped >= 0), orbit (bit7), death flags bit0 / 1 / 2.
Units: game units (4096 a meter, 65536 a turn), 5 ticks a 60 fps frame. Deterministic (seeded); any frame can be
reached from a checkpoint (one every 60 frames) by stepping.

Not simulated (noted in the panel): sounds, the distance fade (off on PC), the time of day (hour 12, colours untinted),
splashes launched by drop / water funcs, other funcs and birth-funcs; tiny far sprites aren't thinned out.
"""
from __future__ import annotations

import math
import struct
import time

import numpy as np

from . import particles_lib as L

TICKS = 5                                  # 300 Hz ticks per 60 fps frame
CAP = 20000                                # particles kept at once (the game: 23040 2D, 3072 3D on PC)
CHECKPOINT = 60                            # a saved state every this many frames (scrubbing)
MAX_CHECKPOINTS = 240
UNIT = 2.0 * math.pi / 65536.0             # radians per game rotation unit
HOUR = 12                                  # the hour of day the preview uses (sp-item :hour-mask)

FID = {f[1]: f[0] for f in L.FIELDS}
END = 67                                   # spt-end
INT_FIELDS = {2, 5, 46, 47, 50}            # read as ints by the game (anim, joint, timer, flags, next-time)
INT_LIKE = INT_FIELDS | {1, 4, 7, 49, 51}  # (+ texture, birth-func, sound, func, next-launcher: kept as codes)
FLAG_BITS = {"bit0": 0, "bit1": 1, "bit2": 2, "bit3": 3, "bit4": 4, "bit7": 7, "aux-list": 8, "bit9": 9,
             "bit12": 12, "bit13": 13, "bit14": 14, "use-global-acc": 16, "launch-along-z": 17,
             "left-multiply-quat": 18, "right-multiply-quat": 19, "set-conerot": 20}
B0, B1, B2, ADD, SUB, ORBIT, AUX = 1, 2, 4, 8, 16, 128, 256
READY = 64
GLOBAL_ACC, ALONG_Z, LEFT_Q, RIGHT_Q, SET_CONEROT = 1 << 16, 1 << 17, 1 << 18, 1 << 19, 1 << 20

# ── state columns (one float64 row per field, one column per particle) ─────────
# sprite fields 10..21 -> 0..11 (x y z scale-x rot-x rot-y rot-z scale-y r g b a), cpu fields 24..51 -> 12..39
X, Y, Z, SX, ROTX, ROTY, ROTZ, SY, R, G, B, A = range(12)
OMEGA, VX, VY, VZ, SVX, RVX, RVY, RVZ, SVY, FR, FG, FB, FA, AX, AY, AZ = range(12, 28)
FRICTION, TIMER, FLAGS, USER, FUNC, NEXTT, NEXTL = range(33, 40)
QX, QY, QZ, QW = range(40, 44)            # 3D orientation (quaternion)
RV0 = 44                                   # rotvel3d quaternion (44..47)
RADIUS, CACHEA, UID, TEX, IS3D, BIND, PARENT, LAUNCHER = range(48, 56)
NF = 56


def col(fid):
    if 10 <= fid <= 21:
        return fid - 10
    if 24 <= fid <= 51:
        return fid - 12
    return None


# ── bits (an int spec in a float field is read as its raw bits, and back) ──────

def f2i(x):
    return np.asarray(x, np.float64).astype(np.float32).view(np.int32).astype(np.float64)


def i2f(x):
    v = np.asarray(np.trunc(np.asarray(x, np.float64)), np.int64) & 0xFFFFFFFF
    return v.astype(np.uint32).view(np.float32).astype(np.float64)


def _i2f1(v):
    return struct.unpack("<f", struct.pack("<I", int(v) & 0xFFFFFFFF))[0]


# ── specs -> ops ─────────────────────────────────────────────────────────────
# an op: (kind, a, b, c, enc): kind const / rand (a + c * rand * b) / step (a + c * int(rand * (b + 1))) /
# irand (a + c * int(rand * b), ints) / copy (a = the field id) / zero; enc "f" or "i" (how the spec encodes it)
ZERO = ("zero", 0, 0, 0, "f")
MISSING = ("zero", 0, 0, 0, "f")            # (a field the launcher doesn't set: 0 at launch)


def _sym(v):
    if isinstance(v, list) and len(v) == 2 and v[0] == "quote" and isinstance(v[1], str):
        return v[1]
    return None


class Ctx:
    """Names / textures / launcher ids a compile turns into numbers."""

    def __init__(self, ids):
        self.index = {pid: k for k, pid in enumerate(ids)}
        self.symbols = [""]                    # code 0 = none
        self.textures = [None]                 # index 0 = none
        self.notes = set()

    def sym(self, name):
        if name not in self.symbols:
            self.symbols.append(name)
        return self.symbols.index(name)

    def tex(self, key):
        if key not in self.textures:
            self.textures.append(key)
        return self.textures.index(key)


def parse_spec(spec, ctx):
    """(field id, op) of one spec as read; (END, None) where the game's macro writes spt-end (a form it doesn't
    know: the rest of the launcher is lost); None for a spec the preview leaves out."""
    field, vals = spec[0], spec[1:]
    fid = FID.get(field)
    if fid is None:
        ctx.notes.add(f"unknown field :{field} left out")
        return None
    if field == "flags":
        names = vals[0] if vals and isinstance(vals[0], list) else []
        return fid, ("const", float(sum(1 << FLAG_BITS[n] for n in names if n in FLAG_BITS)), 0, 1, "i")
    if field == "texture":
        t = vals[0] if vals else None
        if isinstance(t, list) and len(t) == 2 and all(isinstance(x, str) for x in t) and t[0] != "new":
            return fid, ("const", float(ctx.tex((t[0], t[1]))), 0, 1, "i")
        return fid, ("const", float(ctx.tex(("?", "?"))), 0, 1, "i")
    if field == "next-launcher":
        n = L.atom_number(vals[0]) if vals else None
        k = ctx.index.get(n) if isinstance(n, int) else None
        if k is None:
            ctx.notes.add(f"next-launcher {vals[0] if vals else '?'} isn't defined: no relaunch")
        return fid, ("const", float(k + 1 if k is not None else 0), 0, 1, "i")
    if field == "sound":
        return fid, ZERO
    if len(vals) == 2 and vals[0] == ":copy":
        o = FID.get(vals[1])
        return (fid, ("copy", o, 0, 0, "f")) if o is not None else (END, None)
    if len(vals) == 1 and _sym(vals[0]) is not None:
        return fid, ("const", float(ctx.sym(_sym(vals[0]))), 0, 1, "i")
    nums = [L.value(v) for v in vals if v != ":store"]
    if not nums or any(n is None for n in nums):
        return END, None
    ints = [n[2] for n in nums]
    v = [float(n[0]) for n in nums]
    if len(nums) == 1:
        return fid, ("const", v[0], 0, 1, "i" if ints[0] else "f")
    if len(nums) == 2:
        if not any(ints):
            return fid, ("rand", v[0], v[1], 1.0, "f")
        if all(ints):
            return fid, ("irand", v[0], v[1], 1.0, "i")
        return END, None
    if len(nums) == 3:
        if ints == [False, False, False]:
            return fid, ("rand", v[0], v[1], v[2], "f")
        if ints == [False, True, False]:
            return fid, ("step", v[0], v[1], v[2], "f")
        if ints == [True, True, True]:
            return fid, ("irand", v[0], v[1], v[2], "i")
    return END, None


def init_fields(entries, cursor, start, end, write_missing):
    """sp-init-fields!: the ops a block gets, walking the specs from cursor -> (cursor after, [(fid, op)])."""
    ops = []
    f = start + 1
    while entries[cursor][0] < f:
        cursor += 1
    if f >= end:
        return cursor, ops
    while f != end:
        fid, op = entries[cursor]
        if fid != f:
            if write_missing:
                ops.append((f, MISSING))
        else:
            ops.append((f, op))
            cursor += 1
        f += 1
    return cursor, ops


class Launcher:
    """A launcher's specs turned into the ops each block applies (launch: missing fields 0; relaunch: only its own)."""

    def __init__(self, pid, specs, ctx):
        self.id = pid
        entries = [e for e in (parse_spec(s, ctx) for s in specs) if e is not None] + [(END, None)]
        c, self.misc = init_fields(entries, 0, 0, 8, True)
        c, self.sprite = init_fields(entries, c, 9, 22, True)
        c, self.cpu = init_fields(entries, c, 23, 52, True)
        self.has_launch = entries[c][0] < 64
        _c, self.launch = init_fields(entries, c, 53, 64, True)
        c, self.re_sprite = init_fields(entries, 0, 9, 22, False)
        _c, self.re_cpu = init_fields(entries, c, 23, 52, False)
        used = sum(1 for ops in (self.misc, self.sprite, self.cpu, self.launch) for _f, op in ops if op is not MISSING)
        self.lost = sum(1 for fid, _op in entries[:-1] if fid != END) - used     # (out of order / after an error)
        ints = INT_LIKE.__contains__
        self.b_misc = Block(self.misc, 0, 9, lambda f: f, ints)
        self.b_sprite = (Block(self.sprite, 10, 22, col, lambda f: f == 14),         # 2D (rot-x: an int)
                         Block(self.sprite, 10, 22, col, lambda f: False))           # 3D (rot-x: an angle)
        self.b_cpu = Block(self.cpu, 24, 52, col, ints)
        self.b_launch = Block(self.launch, 54, 64, lambda f: f - 54, lambda f: False)
        self.b_re_sprite = (Block(self.re_sprite, 10, 22, col, lambda f: f == 14),
                            Block(self.re_sprite, 10, 22, col, lambda f: False))
        self.b_re_cpu = Block(self.re_cpu, 24, 52, col, ints)
        self.misc_const = self.b_misc.const_only()
        self.misc_values = None


class Block:
    """A block's ops compiled to a few numpy operations: the fixed values in one assignment, every random one from
    one rng.random((k, n)) call, then the copies (in field order: a copy reads a field before it)."""

    def __init__(self, ops, lo, hi, slot, dest_int):
        cc, cv, rows, self.copies = [], [], [], []
        for fid, op in ops:
            kind, a, b, c, enc = op
            di = dest_int(fid)
            s = slot(fid)
            if kind == "zero":
                cc.append(s)
                cv.append(0.0)
            elif kind == "copy":
                self.copies.append((s, slot(a) if lo <= a < hi and slot(a) is not None else None))
            elif kind == "const" or b == 0:
                v = float(a)
                if enc == "i" and not di:
                    v = _i2f1(v)
                elif enc == "f" and di:
                    v = float(f2i(v))
                cc.append(s)
                cv.append(v)
            else:
                rows.append((s, a, b, c, {"rand": 0, "step": 1, "irand": 2}[kind],
                             1 if enc == "i" and not di else (2 if enc == "f" and di else 0)))
        self.cc, self.cv = np.array(cc, np.int64), np.array(cv, np.float64)[:, None]
        self.nr = len(rows)
        if rows:
            r = np.array([x[1:] for x in rows], np.float64)
            self.rc = np.array([x[0] for x in rows], np.int64)
            self.ra, self.rb, self.rm = r[:, 0:1], r[:, 1:2], r[:, 2:3]
            k = r[:, 3:4]
            self.mul = np.where(k == 1, self.rb + 1, self.rb)                    # rand * b, or * (b + 1) stepped
            self.trunc = (k > 0)                                                 # (stepped / int: the int part)
            self.any_trunc = bool(self.trunc.any())
            conv = r[:, 4].astype(np.int64)
            self.to_f, self.to_i = np.nonzero(conv == 1)[0], np.nonzero(conv == 2)[0]

    def const_only(self):
        return not self.nr and not self.copies

    def apply(self, D, n, rng):
        """Write the block's fields into D (rows = slots, n columns)."""
        if len(self.cc):
            D[self.cc] = self.cv
        if self.nr:
            v = rng.random((self.nr, n)) * self.mul
            if self.any_trunc:
                v = np.where(self.trunc, np.trunc(v), v)
            v = self.ra + self.rm * v
            if len(self.to_f):
                v[self.to_f] = i2f(v[self.to_f])
            if len(self.to_i):
                v[self.to_i] = f2i(v[self.to_i])
            D[self.rc] = v
        for d, s in self.copies:
            D[d] = D[s] if s is not None else 0.0


# ── quaternions (rows x y z w; Hamilton; angles in game units) ─────────────────

def qmul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return np.array([aw * bx + ax * bw + ay * bz - az * by,
                     aw * by - ax * bz + ay * bw + az * bx,
                     aw * bz + ax * by - ay * bx + az * bw,
                     aw * bw - ax * bx - ay * by - az * bz])


def qaxis(axis, ang):
    h = ang * 0.5 * UNIT
    s = np.sin(h)
    return np.array([axis[0] * s, axis[1] * s, axis[2] * s, np.cos(h)])


def quat_zxy(ex, ey, ez):
    """quaternion-zxy!: rotations about z, then x, then y (qy * qx * qz)."""
    n = np.shape(ex)
    if not (np.any(ex) or np.any(ey) or np.any(ez)):
        q = np.zeros((4,) + n)
        q[3] = 1.0
        return q
    h = 0.5 * UNIT
    sx, cx, sy, cy, sz, cz = np.sin(ex * h), np.cos(ex * h), np.sin(ey * h), np.cos(ey * h), np.sin(ez * h), np.cos(ez * h)
    tx, ty, tz, tw = sx * cz, -sx * sz, cx * sz, cx * cz
    return np.array([cy * tx + sy * tz, cy * ty + sy * tw, cy * tz - sy * tx, cy * tw - sy * ty])


def qrot(q, v):
    """v (3 x n) turned by q (4 x n)."""
    x, y, z, w = q
    vx, vy, vz = v
    tx = 2 * (y * vz - z * vy)
    ty = 2 * (z * vx - x * vz)
    tz = 2 * (x * vy - y * vx)
    return np.array([vx + w * tx + y * tz - z * ty, vy + w * ty + z * tx - x * tz, vz + w * tz + x * ty - y * tx])


def rot_x(a, v):
    c, s = np.cos(a * UNIT), np.sin(a * UNIT)
    return np.array([v[0], v[1] * c - v[2] * s, v[1] * s + v[2] * c])


def rot_y(a, v):
    c, s = np.cos(a * UNIT), np.sin(a * UNIT)
    return np.array([v[0] * c + v[2] * s, v[1], -v[0] * s + v[2] * c])


def rot_z(a, v):
    c, s = np.cos(a * UNIT), np.sin(a * UNIT)
    return np.array([v[0] * c - v[1] * s, v[0] * s + v[1] * c, v[2]])


def rot_xyz(ang, v):
    """matrix-rotate-xyz! applied to row vectors: x first, then y, then z (angles of 0 skipped)."""
    if ang[0].any():
        v = rot_x(ang[0], v)
    if ang[1].any():
        v = rot_y(ang[1], v)
    if ang[2].any():
        v = rot_z(ang[2], v)
    return v


def wrap16(v):
    """A rotation kept as the game's 16-bit int (sign-extended)."""
    t = np.trunc(v).astype(np.int64)
    return (((t + 32768) & 0xFFFF) - 32768).astype(np.float64)


# ── group records (one form for the .blend's groups and the game's) ───────────

def record_from_lib(lib, name):
    """A game group as a preview record: {"name", "flags", "items": [{"part", "rest"}], "parts": {id: specs}}."""
    g = lib.groups[name]
    fl = g["keys"].get("flags")
    return {"name": name, "flags": [x for x in fl if isinstance(x, str)] if isinstance(fl, list) else [],
            "items": [{"part": it["part"], "rest": it["rest"]} for it in g["items"]],
            "parts": {pid: lib.parts[pid]["specs"] for pid in lib.chain(name)},
            "keys": {"bounds": g["keys"].get("bounds")}}


def bounds_of(rec):
    """The group's :bounds sphere (static-bspherem x y z r: game meters, offset from its origin); r 0 when it has
    none or it can't be read (the game: radius 0 = always visible)."""
    b = (rec.get("keys") or {}).get("bounds")
    if not isinstance(b, list) or len(b) != 5:
        return 0.0, 0.0, 0.0, 0.0
    v = [L.atom_number(x) for x in b[1:]]
    return tuple(float(x) for x in v) if all(isinstance(x, (int, float)) for x in v) else (0.0, 0.0, 0.0, 0.0)


HEIGHT_FUNCS = ("check-drop-level-", "check-water-level-")


def height_dependent(text):
    """A group's particles depend on the height of its origin (a func comparing y with an absolute height): two
    actors at different heights don't run the same (the rest only moves along with the origin)."""
    return any(h in text for h in HEIGHT_FUNCS)


def record_from_scene(sc, g, lib=None):
    """A .blend group as a preview record (its particles get ids past the game's; a name that is a game launcher id
    and isn't in the .blend is the game's launcher, from the library when it has been read)."""
    from . import particles as P
    chain = P.group_chain(sc, g)
    ids = {n: 100000 + k for k, n in enumerate(chain)}
    probs = []
    rec = P.group_record(g, 0, ids, probs)
    parts = {}
    for n in chain:
        p = sc.og_particles[n]
        parts[ids[n]] = [a for a in (P.spec_atoms(r, ids, probs) for r in P.sorted_specs(p)) if a is not None]
    todo = [it["part"] for it in rec["items"] if it["part"] not in parts]
    todo += [L.atom_number(L._kw(it["rest"], 0).get("binding")) for it in rec["items"]]
    todo += [L.atom_number(s[1]) for sp in list(parts.values()) for s in sp if s[0] == "next-launcher" and len(s) > 1]
    while todo:
        pid = todo.pop()
        if not isinstance(pid, int) or pid in parts or lib is None or pid not in lib.parts:
            continue
        parts[pid] = lib.parts[pid]["specs"]
        todo += [L.atom_number(s[1]) for s in parts[pid] if s[0] == "next-launcher" and len(s) > 1]
    flags = [n for n, prop in P.GROUP_FLAGS if getattr(g, prop)]
    # (keys / meta: not simulated, in the signature: an edit of any group setting restarts the preview too)
    return {"name": g.name, "flags": flags, "items": rec["items"], "parts": parts, "keys": rec["keys"],
            "meta": (g.id, g.file)}


def signature(rec):
    return hash(repr(rec))


# ── the simulation ─────────────────────────────────────────────────────────────

class Item:
    """An sp-item (what the group launches) and its launch state."""
    __slots__ = ("pid", "launcher", "is3d", "bit1", "start_dead", "asap", "bit6", "period", "length", "offset0",
                 "binding", "hour_mask", "active", "pactive", "accum", "spawn_time", "offset", "origin",
                 "parent3d")

    def __init__(self, pid, k, rest):
        kw = L._kw(rest, 0)
        fl = kw.get("flags")
        fl = set(x for x in fl if isinstance(x, str)) if isinstance(fl, list) else set()
        self.pid, self.launcher = pid, k
        self.is3d, self.bit1, self.start_dead = "is-3d" in fl, "bit1" in fl, "start-dead" in fl
        self.asap, self.bit6 = "launch-asap" in fl, "bit6" in fl

        def ticks(key):
            v = L.value(kw[key]) if key in kw else None
            return int(v[0]) & 0xFFFF if v is not None else 0
        self.period, self.length, self.offset0 = ticks("period"), ticks("length"), ticks("offset")
        b = L.atom_number(kw.get("binding")) if "binding" in kw else 0
        self.binding = b if isinstance(b, int) else 0
        h = L.atom_number(kw.get("hour-mask")) if "hour-mask" in kw else 0
        self.hour_mask = h if isinstance(h, int) else 0
        self.reset()

    def reset(self):
        self.active = not self.start_dead
        self.pactive = False
        self.accum = 0.0
        self.spawn_time = -30000
        self.offset = self.offset0
        self.origin = -1                       # -1: the group's centre, else the uid of the particle it follows
        self.parent3d = False

    def state(self):
        return (self.active, self.pactive, self.accum, self.spawn_time, self.offset, self.origin, self.parent3d)

    def set_state(self, s):
        (self.active, self.pactive, self.accum, self.spawn_time, self.offset, self.origin, self.parent3d) = s


# funcs (per frame) and birth-funcs the preview runs; others are noted
TRACK = ("sparticle-track-root", "sparticle-track-root-prim", "part-tracker-track-root", "eco-track-root-prim-fadeout")
FADEOUT = ("eco-fadeout", "eco-track-root-prim-fadeout")
WATER_DROP = ("check-water-level-drop", "check-water-level-drop-and-die")
WATER_ABOVE = "check-water-level-above-and-die"
AUX_FUNC = "add-to-sprite-aux-list"
BIRTH_OK = ("birth-func-random-next-time", "birth-func-copy-rot-color", "birth-func-copy2-rot-color")
# the add-on's birth-funcs (lt-part-rotate.gc): turned by the launching actor's rotation (the joint one: no joints in
# the preview, the actor's rotation)
TURN_ACTOR, TURN_JOINT = "lt-birth-rotate-to-actor", "lt-birth-rotate-to-joint"
TURN_BIRTH = (TURN_ACTOR, TURN_JOINT)


def func_known(name):
    return (name in TRACK or name in FADEOUT or name in WATER_DROP or name == WATER_ABOVE or name == AUX_FUNC
            or name.startswith("check-drop-level-") or name in BIRTH_OK or name in TURN_BIRTH)


def turns_by_actor(text):
    """A record (its repr) uses the add-on's turn birth-funcs: its simulation depends on the actor's rotation."""
    return any(n in text for n in TURN_BIRTH)


def own_quat(q):
    """The actor's rotation as the turn birth-funcs use it (4 x 1, normalised; the root quaternion as is)."""
    a = np.array([[float(v)] for v in q])
    n = float(np.sqrt((a * a).sum()))
    return a / n if n > 1e-12 else np.array([[0.0], [0.0], [0.0], [1.0]])


def launch_quat(q):
    """The quaternion sp-rotate-system turns launches by (4 x 1), from a game (x, y, z, w): w made positive
    (lt-part-spawn-rotated negates the copy, keeps x y z under length 1), then recomputed from x, y, z like the game
    (it doesn't keep w)."""
    x, y, z, w = (float(v) for v in q)
    if w < 0.0:
        x, y, z = -x, -y, -z
    s = x * x + y * y + z * z
    if s > 0.999998:
        k = math.sqrt(0.999998 / s)
        x, y, z = k * x, k * y, k * z
    return np.array([[x], [y], [z], [math.sqrt(max(0.0, 1.0 - x * x - y * y - z * z))]])


class Sim:
    """A part group running: Sim(record, seed, origin (game units), quat).step() advances one 60 fps frame.
    quat: the actor's rotation (game x, y, z, w) when its particles follow it (Follow actor rotation), else None.
    own: the launching actor's rotation (game x, y, z, w) for the add-on's turn birth-funcs, None: no actor."""

    def __init__(self, rec, seed=1, origin=(0.0, 0.0, 0.0), cap=CAP, quat=None, own=None):
        self.name = rec.get("name", "")
        self.seed, self.cap = int(seed), int(cap)
        self.max_ckpt = MAX_CHECKPOINTS          # (All in level: fewer each, many sims at once)
        self.origin = np.array(origin, np.float64)
        self.quat = launch_quat(quat) if quat is not None else None
        self.own = own_quat(own) if own is not None else None
        parts = rec.get("parts") or {}
        ids = sorted(parts)
        ctx = Ctx(ids)
        self.launchers = [Launcher(pid, parts[pid], ctx) for pid in ids]
        self.index = ctx.index
        self.items = []
        for it in rec.get("items") or []:
            k = self.index.get(it["part"])
            if k is None:                        # (the game's table has no launcher there: the item is left out)
                ctx.notes.add(f"launcher {it['part']} isn't defined: its item is left out")
                continue
            self.items.append(Item(it["part"], k, it["rest"]))
        self.local_clock = "use-local-clock" in (rec.get("flags") or [])
        if "screen-space" in (rec.get("flags") or []):
            ctx.notes.add("screen-space group (drawn on the HUD in the game): shown in the 3D view")
        if any(it.hour_mask >> HOUR & 1 for it in self.items):
            ctx.notes.add(f"some parts are off at hour {HOUR} (the preview's time of day)")
        self.aux_code = float(ctx.sym(AUX_FUNC))
        self.symbols, self.textures = ctx.symbols, ctx.textures
        self.notes = set(ctx.notes)
        for la in self.launchers:
            if la.lost > 0:
                self.notes.add(f"launcher {la.id}: {la.lost} spec(s) lost (out of the game's field order, or after a "
                               f"value the game can't read)")
        for s in self.symbols[1:]:
            if not func_known(s):
                self.notes.add(f"{s}: not simulated by the preview")
            elif s.startswith("check-drop-level-") or s == "check-water-level-drop":
                self.notes.add(f"{s}: dies below its userdata height (its splash isn't shown)")
            elif s in TURN_BIRTH and self.own is None:
                self.notes.add(f"{s}: turned by the actor that launches it (no actor here: shown unturned)")
            elif s == TURN_JOINT:
                self.notes.add(f"{s}: turned by the actor's rotation (the preview has no joints: in the game, "
                               f"its joint's turn and position)")
        self.reset()

    # ── state ──
    def reset(self):
        self.rng = np.random.Generator(np.random.PCG64(self.seed))
        self.S = np.zeros((NF, 0))
        self._pending, self._npend = [], 0      # (launched this frame: joined once, before the update)
        self.frame = 0
        self.timer = 0
        self.local = 0
        self.uid = 0
        self.capped = False
        for it in self.items:
            it.reset()
        self.ckpt = {0: self._snapshot()}

    def _flush(self):
        if self._pending:
            self.S = np.concatenate([self.S] + self._pending, axis=1) if self.S.shape[1] else (
                self._pending[0] if len(self._pending) == 1 else np.concatenate(self._pending, axis=1))
            self._pending, self._npend = [], 0

    def _snapshot(self):
        return (self.S.copy(), [it.state() for it in self.items], self.rng.bit_generator.state, self.timer,
                self.local, self.uid, self.frame, self.capped)

    def _restore(self, snap):
        S, items, rs, self.timer, self.local, self.uid, self.frame, self.capped = snap
        self.S = S.copy()
        for it, st in zip(self.items, items):
            it.set_state(st)
        self.rng.bit_generator.state = rs

    @property
    def count(self):
        return self.S.shape[1]

    def seek(self, n):
        """Go to frame n (from the last checkpoint at or before it, then steps)."""
        n = max(0, int(n))
        if n == self.frame:
            return
        best = max((k for k in self.ckpt if k <= n), default=0)
        if n < self.frame or best > self.frame:
            self._restore(self.ckpt[best])
        while self.frame < n:
            self.step()

    def continuous(self):
        """It launches all the time (an item launching every frame / period): it is never over."""
        return any(not it.start_dead and (not it.asap or it.bit6) for it in self.items)

    def idle(self):
        """Nothing alive and nothing left to launch (a one-shot group is over)."""
        if self.count:
            return False
        return all(not it.active or (it.asap and it.pactive and not it.bit6) for it in self.items)

    def _parent(self, uid):
        """The state column of particle uid (alive, or launched this frame); None if it's gone."""
        u = self.S[UID]
        k = int(u.searchsorted(uid))
        if k < len(u) and u[k] == uid:
            return self.S[:, k]
        for P in self._pending:
            k = int(uid - P[UID, 0])
            if 0 <= k < P.shape[1]:
                return P[:, k]
        return None

    def _find(self, uids):
        """Columns of these particle uids (-1: gone). uids stay sorted (new ones are appended)."""
        u = self.S[UID]
        uids = np.atleast_1d(np.asarray(uids, np.float64))
        if not len(u):
            return np.full(len(uids), -1)
        k = np.clip(np.searchsorted(u, uids), 0, len(u) - 1)
        return np.where(u[k] == uids, k, -1)

    # ── one frame ──
    def step(self):
        self.frame += 1
        s5 = self.timer
        self.timer += TICKS
        s4 = self.timer
        if self.local_clock:
            s5 = self.local
            self.local += TICKS
            s4 = self.local
        for k in range(len(self.items) - 1, -1, -1):
            self._spawn(k, s4, s5)
        self._flush()
        self._update()
        if self.frame % CHECKPOINT == 0 and self.frame not in self.ckpt and len(self.ckpt) < self.max_ckpt:
            self.ckpt[self.frame] = self._snapshot()

    def _spawn(self, k, s4, s5):
        """sparticle-launch-control spawn, for one item."""
        it = self.items[k]
        if not it.active:
            return
        if it.asap or it.bit6:
            if not it.pactive or it.bit6:
                it.spawn_time = s4
                it.pactive = True
                self._launch(k, 1.0)
            return
        if it.hour_mask >> HOUR & 1:
            return
        if it.period == 0:
            rate = 0.2 * (s4 - s5)
        else:
            per, ln = it.period, it.length
            a2 = (s5 + it.offset) % per
            a0 = (s4 + it.offset) % per
            if a2 < ln and a0 < ln:
                rate = 0.2 * (s4 - s5)
            elif a2 < ln:
                rate = 0.2 * (ln - a2)
            elif a0 < ln:
                rate = 0.2 * a0
            else:
                if not it.bit1 or s4 - it.spawn_time < per:
                    return
                it.offset = per - a0
                rate = 0.2 * (s4 - s5)
        it.spawn_time = s4
        it.pactive = True
        if rate > 0.0:
            self._launch(k, rate)

    def _launch(self, k, rate):
        """sp-launch-particles-var: num * rate more particles of item k's launcher."""
        it = self.items[k]
        la = self.launchers[it.launcher]
        rng = self.rng
        if la.misc_const:
            misc = la.misc_values
            if misc is None:
                misc = la.misc_values = np.zeros((9, 1))
                la.b_misc.apply(misc, 1, rng)
        else:
            misc = np.zeros((9, 1))
            la.b_misc.apply(misc, 1, rng)
        it.accum += float(misc[6, 0]) * rate
        n = int(it.accum)
        if n <= 0:
            if n < 0:
                it.accum = 0.0                 # (a negative num: the game would launch until it runs out)
            return
        m = min(n, self.cap - self.count - self._npend)
        if m < n:
            self.capped = True
        if m <= 0:
            return
        it.accum -= m
        is3d = it.is3d
        C = np.zeros((NF, m))
        la.b_sprite[is3d].apply(C, m, rng)
        la.b_cpu.apply(C, m, rng)
        flags = C[FLAGS].astype(np.int64)
        if not is3d:
            C[ROTZ] = wrap16(C[ROTZ])
        aux = (flags & AUX) != 0
        if aux.any():
            C[R:B + 1] = np.where(aux, C[R:B + 1], np.minimum(C[R:B + 1], 255.0))
        else:
            np.minimum(C[R:B + 1], 255.0, out=C[R:B + 1])
        parent = it.origin
        orb = (flags & ORBIT) != 0
        if orb.any():                           # (x: the orbit axis' angle, y: the orbit's tilt, z: its radius)
            x = C[X, orb] * UNIT
            C[RV0:RV0 + 4, orb] = qaxis((np.cos(x), np.zeros_like(x), -np.sin(x)), C[Y, orb])
            C[RADIUS, orb] = C[Z, orb]
        uids = self.uid + np.arange(m)
        self.uid += m
        C[UID] = uids
        C[PARENT] = parent
        C[BIND] = -1
        if it.binding:                         # each particle switches on a free start-dead item of its binding
            for i in range(m):
                j = next((j for j, o in enumerate(self.items) if o.pid == it.binding and not o.active), None)
                if j is None:
                    break
                o = self.items[j]
                o.active, o.origin, o.parent3d = True, int(uids[i]), is3d
                C[BIND, i] = j
        if la.has_launch:                      # sp-adjust-launch (slots: field - 54)
            T = np.zeros((10, m))
            la.b_launch.apply(T, m, rng)
            lr, cr = T[0:3], T[4:7]
            vel = rot_xyz(cr, rot_xyz(lr, C[VX:VZ + 1]))
            pos = C[X:Z + 1]
            if T[8].any():
                z0 = np.zeros(m)
                along = (flags & ALONG_Z) != 0
                cone = np.where(along, np.array([z0, z0, T[8]]), np.array([z0, T[8], z0]))
                pos = pos + rot_xyz(cr, cone)
            acc = C[AX:AZ + 1]
            ry = T[9]
            nz = ry != 0
            if nz.any():
                pos = np.where(nz, rot_y(ry, pos), pos)
                vel = np.where(nz, rot_y(ry, vel), vel)
                acc = np.where(nz & ((flags & GLOBAL_ACC) == 0), rot_y(ry, acc), acc)
                sc = nz & ((flags & SET_CONEROT) != 0)
                C[ROTY] = np.where(sc, 16384.0 + ry, C[ROTY])
            C[X:Z + 1], C[VX:VZ + 1], C[AX:AZ + 1] = pos, vel, acc
        if is3d:                               # sp-euler-convert
            C[QX:QW + 1] = quat_zxy(C[ROTX], C[ROTY], C[ROTZ])
            C[RVX:RVZ + 1] *= 5.0
            C[RV0:RV0 + 4] = quat_zxy(C[RVX], C[RVY], C[RVZ])
        else:
            C[QW] = 1.0
        par = self._parent(parent) if parent >= 0 else None
        q = None
        if par is not None and it.parent3d:    # sp-rotate-system: bound to a 3D particle, turned with it
            q = par[QX:QW + 1, None]
        elif self.quat is not None and not it.start_dead:
            q = self.quat                      # (Follow actor rotation: the group's own launch states)
        if q is not None:
            C[X:Z + 1] = qrot(q, C[X:Z + 1])
            C[VX:VZ + 1] = qrot(q, C[VX:VZ + 1])
            ga = (flags & GLOBAL_ACC) == 0
            C[AX:AZ + 1] = np.where(ga, qrot(q, C[AX:AZ + 1]), C[AX:AZ + 1])
        org = par[X:Z + 1] if par is not None else self.origin
        C[X:Z + 1] += org[:, None]
        bf = int(misc[4, 0])
        name = self.symbols[bf] if 0 < bf < len(self.symbols) else ""
        if name == "birth-func-random-next-time":
            C[NEXTT] = np.trunc(rng.random(m) * C[USER])
        elif name in ("birth-func-copy-rot-color", "birth-func-copy2-rot-color") and par is not None:
            C[R:B + 1] = par[R:B + 1, None]
            if is3d and name == "birth-func-copy-rot-color":
                y = np.full(m, par[ROTZ])
                C[QX:QW + 1] = qmul(qaxis((np.zeros(m), np.ones(m), np.zeros(m)), y), C[QX:QW + 1])
        elif name in TURN_BIRTH and q is None and self.own is not None:
            # lt-birth-rotate-to-actor / -joint: around where it launches from (not when the game already turns the
            # launch state: Follow actor rotation, bound to a 3D particle)
            qo = self.own
            o = org[:, None]
            C[X:Z + 1] = qrot(qo, C[X:Z + 1] - o) + o
            C[VX:VZ + 1] = qrot(qo, C[VX:VZ + 1])
            ga = (flags & GLOBAL_ACC) == 0
            C[AX:AZ + 1] = np.where(ga, qrot(qo, C[AX:AZ + 1]), C[AX:AZ + 1])
            if is3d:
                pq = qmul(qo, C[QX:QW + 1])
                C[QX:QW + 1] = np.where(pq[3] < 0.0, -pq, pq)
        if aux.any():                          # distortion (heat wave): drawn by the aux list
            C[FUNC, aux] = self.aux_code
            flags[aux] &= ~B2
            C[A, aux] = 0.0
            C[FA, aux] = 0.0
            C[ROTX, aux] = np.clip(np.trunc(C[ROTX, aux]), 3, 11)
        C[FLAGS] = flags | READY
        C[CACHEA] = C[A]
        C[A] = 0.0                             # (drawn from its first update on)
        C[TEX] = misc[1, 0]
        C[IS3D] = 1.0 if is3d else 0.0
        C[LAUNCHER] = it.launcher
        self._pending.append(C)
        self._npend += m

    def _relaunch(self, idx, j):
        """sp-relaunch-particle-2d / -3d: the next launcher's own sprite + cpu fields (nothing else)."""
        la = self.launchers[j]
        S = self.S
        S[NEXTL, idx] = 0.0
        is3 = S[IS3D, idx] > 0
        for sub, three in ((idx[~is3], False), (idx[is3], True)):
            m = len(sub)
            if not m:
                continue
            D = S[:, sub]                      # (a copy: written back below)
            if three:
                qold = D[QX:QW + 1].copy()
                D[ROTX:ROTZ + 1] = 0.0
            la.b_re_sprite[three].apply(D, m, self.rng)
            la.b_re_cpu.apply(D, m, self.rng)
            S[:, sub] = D
            fl = S[FLAGS, sub].astype(np.int64)
            if not three:
                S[ROTZ, sub] = wrap16(S[ROTZ, sub])
                ax = (fl & AUX) != 0
                if ax.any():
                    s2 = sub[ax]
                    S[FUNC, s2] = self.aux_code
                    S[A, s2] = 0.0
                    S[FA, s2] = 0.0
                    S[FLAGS, s2] = fl[ax] & ~B2
            else:
                qn = quat_zxy(S[ROTX, sub], S[ROTY, sub], S[ROTZ, sub])
                left = (fl & LEFT_Q) != 0
                right = ((fl & RIGHT_Q) != 0) & ~left
                S[QX:QW + 1, sub] = np.where(left, qmul(qold, qn), np.where(right, qmul(qn, qold), qn))
                S[RVX:RVZ + 1, sub] *= 5.0
                S[RV0:RV0 + 4, sub] = quat_zxy(S[RVX, sub], S[RVY, sub], S[RVZ, sub])

    def _update(self):
        """sp-process-block-2d / -3d for every particle."""
        S = self.S
        if not S.shape[1]:
            return
        T = S[TIMER]
        dead = T == 0
        live = ~dead
        S[TIMER] = np.where((T == -1) | dead, T, np.maximum(T - TICKS, 0.0))
        fl = S[FLAGS].astype(np.int64)
        rd = (fl & READY) != 0
        if rd.any():
            S[A] = np.where(rd, S[CACHEA], S[A])
            S[FLAGS] = fl & ~READY
        fc = S[FUNC]
        if (fc > 0).any():
            for code in np.unique(fc[(fc > 0) & live]):
                name = self.symbols[int(code)] if 0 < int(code) < len(self.symbols) else ""
                sel = (fc == code) & live
                if name in TRACK:
                    S[X:Z + 1, sel] = self.origin[:, None]
                if name in FADEOUT:
                    S[NEXTT, sel] = 2 * TICKS
                if name in WATER_DROP:
                    S[TIMER, sel & (S[Y] < S[USER]) & (S[VY] < 0)] = 0.0
                elif name == WATER_ABOVE:
                    S[TIMER, sel & (S[Y] >= S[USER])] = 0.0
                elif name.startswith("check-drop-level-"):
                    S[TIMER, sel & (S[Y] < S[USER])] = 0.0
        nl = (S[NEXTL] > 0) & live
        if nl.any():
            S[NEXTT] = np.where(nl, S[NEXTT] - TICKS, S[NEXTT])
            re = nl & (S[NEXTT] <= 0)
            if re.any():
                which = S[NEXTL].copy()
                for j in np.unique(which[re]):
                    self._relaunch(np.nonzero(re & (which == j))[0], int(j) - 1)
        S[VX:VZ + 1] += S[AX:AZ + 1] * (0.2 * TICKS)
        fr = S[FRICTION]
        if (fr != 0).any():
            S[VX:VZ + 1] *= np.where(fr != 0, 1.0 - (1.0 - fr) * (0.2 * TICKS), 1.0)
        S[X:Z + 1] += S[VX:VZ + 1] * TICKS
        S[SX] += S[SVX] * TICKS
        S[SY] += S[SVY] * TICKS
        is3 = S[IS3D] > 0
        two = ~is3
        S[ROTZ] = np.where(two, wrap16(S[ROTZ] + S[RVZ] * TICKS), S[ROTZ])
        S[R:A + 1] = np.maximum(S[R:A + 1] + S[FR:FA + 1] * TICKS, 0.0)
        if is3.any():
            S[QX:QW + 1, is3] = qmul(S[QX:QW + 1, is3], S[RV0:RV0 + 4, is3])
        fl = S[FLAGS].astype(np.int64)
        orb = ((fl & ORBIT) != 0) & two & live & (S[PARENT] >= 0)
        if orb.any():                          # sp-orbiter: around the particle it was launched from
            oi = np.nonzero(orb)[0]
            pidx = self._find(S[PARENT, oi])
            ok = pidx >= 0
            oi, pidx = oi[ok], pidx[ok]
            if len(oi):
                om = S[OMEGA, oi] + S[VX, oi] * TICKS
                r = S[RADIUS, oi] + S[VZ, oi] * TICKS
                S[OMEGA, oi], S[RADIUS, oi] = om, r
                s, c = np.sin(om * UNIT), np.cos(om * UNIT)
                h = 0.5 * S[VY, oi] * UNIT
                hs = np.sin(h)
                q = qmul(np.array([hs * c, np.zeros_like(hs), hs * s, np.cos(h)]), S[RV0:RV0 + 4, oi])
                q /= np.maximum(np.sqrt((q * q).sum(axis=0)), 1e-12)
                S[RV0:RV0 + 4, oi] = q
                S[X:Z + 1, oi] = qrot(q, np.array([s * r, np.zeros_like(r), c * r])) + S[X:Z + 1, pidx]
        die = dead
        die = die | (((fl & B1) != 0) & (S[R] == 0) & (S[G] == 0) & (S[B] == 0))
        die = die | (((fl & B2) != 0) & (S[A] <= 0))
        die = die | (((fl & B0) != 0) & ((S[SX] < 0) | (S[SY] < 0)))
        if die.any():
            b = S[BIND, die]
            for j in b[b >= 0]:                # (its bound items stop)
                self.items[int(j)].active = False
                self.items[int(j)].pactive = False
            self.S = S[:, ~die]


# ── what to draw (numpy; no GPU) ───────────────────────────────────────────────
# 2D sprites face the camera (the shader turns the quad's offsets with the view), rolled by rot-z, size
# scale-x x scale-y (rot-x 4: anchored at one end); 3D ones are quads in their local XZ plane. Colour and alpha
# x 2 / 255 (128 = full). Blends: normal alpha, additive (bit3), subtractive (bit4); distortion: a faint ring.

ALPHA, ADDITIVE, SUBTRACT, DISTORT = 0, 1, 2, 3
_CORNER = np.array([0, 1, 2, 0, 2, 3])
_CU = np.array([-0.5, 0.5, 0.5, -0.5])
_CV = np.array([-0.5, -0.5, 0.5, 0.5])
_UV = np.array([[0.0, 1.0], [1.0, 1.0], [1.0, 0.0], [0.0, 0.0]])


def to_blender(g):
    """Game units (3 x n) -> Blender meters (3 x n)."""
    return np.array([g[0], -g[2], g[1]]) / 4096.0


def blend_of(flags, aux):
    return np.where(aux, DISTORT, np.where(flags & ADD, ADDITIVE, np.where(flags & SUB, SUBTRACT, ALPHA)))


def quads(sim, forward=None, distortion=True):
    """The particles as quads, one entry per (texture, blend): [(texture key, blend, {"pos", "ofs", "col", "uv"})]
    (6 vertices a quad; positions in Blender meters; ofs = the camera-facing offset the shader adds along the
    view's right / up). forward: the view direction (alpha-blended ones drawn back to front). distortion: draw
    distortion particles (a ring) or leave them out (Options > Show distortion)."""
    return [(tk, b, expand(d, b, forward)) for tk, b, d in quad_parts(sim, distortion)]


def expand(d, blend, forward=None):
    """quad_parts' quads -> vertex arrays (alpha-blended ones sorted back to front along forward)."""
    pos, ofs, col = d["pos"], d["ofs"], d["col"]
    if blend == ALPHA and forward is not None and len(pos) > 1:
        c = d["center"]
        o = np.argsort(-(c[:, 0] * forward[0] + c[:, 1] * forward[1] + c[:, 2] * forward[2]), kind="stable")
        pos, ofs, col = pos[o], ofs[o], col[o]
    V = _CORNER
    return {"pos": pos[:, V, :].reshape(-1, 3).astype(np.float32),
            "ofs": ofs[:, V, :].reshape(-1, 2).astype(np.float32),
            "col": np.repeat(col, 6, axis=0).astype(np.float32),
            "uv": np.tile(_UV[V], (len(pos), 1)).astype(np.float32)}


def quad_parts(sim, distortion=True):
    """The particles as quads, unsorted, 4 corners each: [(texture key, blend, {"pos" (n, 4, 3), "ofs" (n, 4, 2),
    "col" (n, 4), "center" (n, 3)})] (Blender meters, where the sim runs)."""
    S = sim.S
    if not S.shape[1]:
        return []
    fl = S[FLAGS].astype(np.int64)
    aux = (fl & AUX) != 0
    vis = (aux if distortion else False) | (~aux & (S[A] > 0))
    if not vis.all():
        S, fl, aux = S[:, vis], fl[vis], aux[vis]
    if not S.shape[1]:
        return []
    blend = blend_of(fl, aux)
    tex = np.where(aux, -1, S[TEX].astype(np.int64))
    is3 = S[IS3D] > 0
    center = to_blender(S[X:Z + 1])
    out = []
    for key in sorted(set(zip(tex.tolist(), blend.tolist()))):
        sel = (tex == key[0]) & (blend == key[1])
        idx = np.nonzero(sel)[0]
        n = len(idx)
        Ss = S[:, idx]
        pos = np.repeat(center[:, idx].T[:, None, :], 4, axis=1)          # (n, 4, 3)
        ofs = np.zeros((n, 4, 2))
        three = is3[idx]
        if key[1] == DISTORT:                  # (r: the outer radius in game units)
            rad = np.abs(Ss[R]) / 4096.0
            ofs[:, :, 0] = _CU[None, :] * 2 * rad[:, None]
            ofs[:, :, 1] = _CV[None, :] * 2 * rad[:, None]
            col = np.tile([1.0, 1.0, 1.0, 0.3], (n, 1))
        else:
            two = ~three
            if two.any():
                t = np.nonzero(two)[0]
                sx, sy = Ss[SX, t] / 4096.0, Ss[SY, t] / 4096.0
                th = Ss[ROTZ, t] * UNIT
                c, s = np.cos(th), np.sin(th)
                anchor = (np.trunc(Ss[ROTX, t]).astype(np.int64) & 15) >= 4
                u = np.where(anchor[:, None], _CU[None, :] + 0.5, _CU[None, :]) * sx[:, None]
                v = _CV[None, :] * sy[:, None]
                ofs[t, :, 0] = u * c[:, None] + v * s[:, None]       # (the game's screen y points down: v -0.5
                ofs[t, :, 1] = u * s[:, None] - v * c[:, None]       # is the texture's top row, up on screen)
            if three.any():
                t = np.nonzero(three)[0]
                q = Ss[QX:QW + 1, t]
                for k in range(4):
                    loc = np.array([_CU[k] * Ss[SX, t], np.zeros(len(t)), _CV[k] * Ss[SY, t]])
                    pos[t, k, :] = to_blender(Ss[X:Z + 1, t] + qrot(q, loc)).T
            col = (Ss[R:A + 1] * (2.0 / 255.0)).T
        tk = sim.textures[key[0]] if 0 < key[0] < len(sim.textures) else ("ring" if key[0] == -1 else None)
        out.append((tk, int(key[1]), {"pos": pos, "ofs": ofs, "col": col, "center": center[:, idx].T}))
    return out


# ── All in level: every particle actor of the level at once ────────────────────
# One simulation per (group record, seed): actors launching the same group share it, each drawn moved by (its place -
# the simulation's origin). Exact: the simulation only uses its origin as a translation (launch positions, track-root)
# except the funcs comparing y with an absolute height (check-drop-level-* / check-water-level-*): those groups are
# shared only by actors at the same height. (Same seed: the copies of a group play in step; in the game each copy
# draws its own random numbers.)
PC_BOUNDS = 8.0            # the PC port's is-visible?: the group's bounds sphere x 8 (ps2-parts? off, its default)
TOTAL_CAP = 60000          # particles kept by all the simulations together (each its share, at least SIM_MIN_CAP)
SIM_MIN_CAP = 1500
LEVEL_CKPT = 240           # scrubbing checkpoints shared by all the simulations (each at least 4)
STEP_BUDGET_S = 0.010      # simulation time a tick: past it the other groups wait (next ticks: the most behind first)
MAX_CATCHUP = 3            # frames a waiting group steps at once (more: dropped, like the clock's)
SEEN_S = 0.5               # a group out of every view (and range) for this long isn't simulated (frozen)
LOD = ((100.0, 4), (50.0, 2))   # beyond (m from the view): its vertices rebuilt every k frames (its sim: every one)


class Shared:
    """A simulation and what it needs to be drawn at its actors."""
    __slots__ = ("sim", "origin", "bc", "br", "always", "label", "lag", "seen", "dist", "qparts", "qframe", "qdist")

    def __init__(self, sim, origin, bounds, always, label=""):
        self.sim, self.label = sim, label
        self.origin = np.array(origin, np.float64)            # (Blender meters: where it runs)
        bx, by, bz, r = bounds
        self.bc = np.array((bx, -bz, by), np.float64)        # (bounds centre from the actor, Blender meters)
        self.br = r * PC_BOUNDS
        self.always = bool(always or r <= 0.0)               # (radius 0 / always-draw / screen-space: never culled)
        self.lag, self.seen, self.dist = 0, None, 0.0
        self.qparts, self.qframe, self.qdist = None, -1, None


_UV6 = [np.zeros((0, 2), np.float32)]


def _uv6(n):
    """The uvs of n quads (6 vertices each; one array grown as needed, sliced)."""
    if len(_UV6[0]) < 6 * n:
        _UV6[0] = np.tile(_UV[_CORNER], (max(n, 2 * len(_UV6[0]) // 6), 1)).astype(np.float32)
    return _UV6[0][:6 * n]


def lod_every(dist):
    return next((k for d, k in LOD if dist > d), 1)


class Multi:
    """All in level: the shared simulations (sims: key -> Shared) and the actors drawing them (users: [(actor,
    key)]). Plays like a Sim (frame / count / step / seek / reset): frame is the preview's clock; a group out of
    view waits (frozen) and goes on from there."""
    name = "(all in level)"

    def __init__(self, seed=1):
        self.seed = int(seed)
        self.frame = 0
        self.tick = 0                          # (bumped by every change of what is drawn)
        self.sims, self.users, self.problems, self.who = {}, [], [], None
        self.offs = None                       # (None, or each user's offset from its actor: (n, 3) Blender meters)
        self.waited = 0
        self.stats = {"shown": 0, "frustum": 0, "range": 0}

    def set_limits(self):
        n = max(1, len(self.sims))
        for e in self.sims.values():
            e.sim.cap = min(CAP, max(SIM_MIN_CAP, TOTAL_CAP // n))
            e.sim.max_ckpt = max(4, LEVEL_CKPT // n)

    @property
    def notes(self):
        out = set(self.problems)
        for e in self.sims.values():
            out |= {f"{e.label}: {n}" for n in e.sim.notes}
        return out

    @property
    def count(self):
        return sum(self.sims[k].sim.count for _a, k in self.users)

    @property
    def capped(self):
        return any(e.sim.capped for e in self.sims.values())

    def continuous(self):
        return any(e.sim.continuous() for e in self.sims.values())

    def idle(self):
        return all(e.sim.idle() for e in self.sims.values())

    def reset(self):
        for e in self.sims.values():
            e.sim.reset()
            e.lag, e.qframe = 0, -1
        self.frame = 0
        self.tick += 1

    def seek(self, n):
        n = max(0, int(n))
        for e in self.sims.values():
            e.sim.seek(n)
            e.lag, e.qframe = 0, -1
        self.frame = n
        self.tick += 1

    def step(self):
        self.advance(1)

    def advance(self, n, budget=None, now=None):
        """n frames on: every group seen lately (or never culled yet) steps, nearest first; past budget (s) the
        rest wait (lag), stepped first next time (up to MAX_CATCHUP frames made up; more: dropped)."""
        if n <= 0:
            return
        self.frame += n
        self.tick += 1
        now = time.perf_counter() if now is None else now
        act = [e for e in self.sims.values() if e.seen is None or now - e.seen < SEEN_S]
        act.sort(key=lambda e: e.dist / (1.0 + e.lag))
        t0 = time.perf_counter()
        self.waited = 0
        for i, e in enumerate(act):
            if budget is not None and i and time.perf_counter() - t0 > budget:     # (the first always steps)
                e.lag += n
                self.waited += 1
                continue
            for _ in range(n + min(e.lag, MAX_CATCHUP)):
                e.sim.step()
            e.lag = 0

    def cull(self, pos, pm, eye=None, rng=0.0, now=None):
        """The actors drawn in a view: the game's is-visible? on each group's bounds sphere at its actor (the
        view's 4 side planes, no near / far; radius x PC_BOUNDS) and, a preview-only cut, within rng meters of
        the eye (perspective views; 0: no limit). pos: {actor: Blender location}; pm: the view's 4x4 perspective
        matrix. Marks their groups seen. -> [(Shared, offsets (k, 3): actor (+ its DB offset) - origin)]"""
        now = time.perf_counter() if now is None else now
        idx = [i for i, (a, _k) in enumerate(self.users) if a in pos]
        us = [self.users[i] for i in idx]
        if not us:
            self.stats = {"shown": 0, "frustum": 0, "range": 0}
            return []
        E = [self.sims[k] for _a, k in us]
        P = np.array([pos[a] for a, _k in us], np.float64).reshape(-1, 3)
        if self.offs is not None and len(self.offs) == len(self.users):
            P = P + self.offs[idx]             # (a DB group's offset from its actor)
        C = P + np.array([e.bc for e in E])
        rad = np.array([e.br for e in E])
        always = np.array([e.always for e in E])
        for e in E:
            if e.seen is None:                 # (tested once: from now on simulated only while seen)
                e.seen = -1e9
        m = np.asarray(pm, np.float64)
        pl = np.array([m[3] + m[0], m[3] - m[0], m[3] + m[1], m[3] - m[1]])
        pl /= np.maximum(np.linalg.norm(pl[:, :3], axis=1), 1e-12)[:, None]
        inview = always | ((C @ pl[:, :3].T + pl[:, 3]) >= -rad[:, None]).all(axis=1)
        if eye is not None:
            dist = np.maximum(np.linalg.norm(C - np.asarray(eye, np.float64), axis=1) - rad, 0.0)
        else:
            dist = np.zeros(len(us))
        near = dist <= rng if rng > 0.0 and eye is not None else np.ones(len(us), bool)
        show = inview & near
        self.stats = {"shown": int(show.sum()), "frustum": int((~inview).sum()), "range": int((inview & ~near).sum())}
        out = {}
        for i in np.nonzero(show)[0]:
            e = E[i]
            hit = out.get(id(e))
            if hit is None:
                e.seen, e.dist = now, float(dist[i])
                hit = out[id(e)] = (e, [])
            else:
                e.dist = min(e.dist, float(dist[i]))
            hit[1].append(P[i] - e.origin)
        return [(e, np.array(o)) for e, o in out.values()]

    def vertices(self, shown, forward=None, distortion=False):
        """The vertex arrays of the shown actors, one per (texture, blend) for them all: [(texture key, blend,
        data)] (alpha ones sorted back to front together). A far group's quads are rebuilt every LOD frames."""
        acc = {}
        for e, offs in shown:
            f = e.sim.frame
            if (e.qparts is None or e.qdist != distortion or f < e.qframe
                    or f - e.qframe >= lod_every(e.dist)):
                e.qparts = [(tk, b, {k: v.astype(np.float32) for k, v in d.items()})
                            for tk, b, d in quad_parts(e.sim, distortion)]
                e.qframe, e.qdist = f, distortion
            for tk, b, d in e.qparts:
                acc.setdefault((tk, b), []).append((d, offs))
        out = []
        V = _CORNER
        sort = forward is not None
        for (tk, b), lst in acc.items():
            if b != ALPHA or not sort:
                # order-free blends: each copy = its group's vertices (expanded once a frame) + its offset
                pos, ofs, col = [], [], []
                for d, offs in lst:
                    if "pos6" not in d:
                        d["pos6"] = d["pos"][:, V, :].reshape(-1, 3)
                        d["ofs6"] = d["ofs"][:, V, :].reshape(-1, 2)
                        d["col6"] = np.repeat(d["col"], 6, axis=0)
                    k = len(offs)
                    pos.append((d["pos6"][None] + offs.astype(np.float32)[:, None, :]).reshape(-1, 3))
                    ofs.append(np.tile(d["ofs6"], (k, 1)) if k > 1 else d["ofs6"])
                    col.append(np.tile(d["col6"], (k, 1)) if k > 1 else d["col6"])
                cat = (lambda a: np.concatenate(a) if len(a) > 1 else a[0])
                pos, ofs, col = cat(pos), cat(ofs), cat(col)
                out.append((tk, b, {"pos": pos, "ofs": ofs, "col": col, "uv": _uv6(len(pos) // 6)}))
                continue
            # alpha: every copy's quads as (base quad, offset), sorted back to front together, one gather each
            base, qs, offs_q, start = [], [], [], 0
            for d, offs in lst:
                n = len(d["pos"])
                base.append(d)
                qs.append(np.tile(np.arange(start, start + n), len(offs)))
                offs_q.append(np.repeat(offs.astype(np.float32), n, axis=0))
                start += n
            bd = {k: np.concatenate([d[k] for d in base]) if len(base) > 1 else base[0][k]
                  for k in ("pos", "ofs", "col", "center")}
            q = np.concatenate(qs) if len(qs) > 1 else qs[0]
            off = np.concatenate(offs_q) if len(offs_q) > 1 else offs_q[0]
            if len(q) > 1:
                fw = np.asarray(forward, np.float32)
                o = np.argsort(-(np.take(bd["center"] @ fw, q) + off @ fw), kind="stable")
                q, off = q[o], off[o]
            n = len(q)
            g = (q[:, None] * 4 + V[None, :]).ravel()          # (the base corner of each vertex)
            pos = np.take(bd["pos"].reshape(-1, 3), g, axis=0)
            pos.reshape(n, 6, 3)[...] += off[:, None, :]
            out.append((tk, b, {"pos": pos, "ofs": np.take(bd["ofs"].reshape(-1, 2), g, axis=0),
                                "col": np.repeat(np.take(bd["col"], q, axis=0), 6, axis=0), "uv": _uv6(n)}))
        out.sort(key=lambda x: (_ORDER[x[1]], str(x[0])))
        return out


# ── textures (the game's PNG when the decompiler wrote them, else a soft dot) ──

def soft_dot(n=64):
    """A white dot with a soft edge (RGBA float32, n x n)."""
    t = (np.arange(n) + 0.5) / n * 2.0 - 1.0
    r = np.sqrt(t[None, :] ** 2 + t[:, None] ** 2)
    a = np.clip(1.0 - r, 0.0, 1.0) ** 1.5
    img = np.ones((n, n, 4), np.float32)
    img[..., 3] = a
    return img


def ring(n=64):
    t = (np.arange(n) + 0.5) / n * 2.0 - 1.0
    r = np.sqrt(t[None, :] ** 2 + t[:, None] ** 2)
    img = np.ones((n, n, 4), np.float32)
    img[..., 3] = np.exp(-((r - 0.85) / 0.08) ** 2) + 0.15 * np.clip(1.0 - r, 0.0, 1.0)
    return img


_PNG: dict = {}


def read_png(path):
    """read_png_file, cached by (path, mtime): the decode runs per byte for filtered rows (a draw asks again)."""
    import os
    try:
        key = (str(path), os.stat(path).st_mtime_ns)
    except OSError:
        return None
    if key in _PNG:
        return _PNG[key]
    if len(_PNG) > 64:
        _PNG.clear()
    img = _PNG[key] = read_png_file(path)
    return img


def read_png_file(path):
    """An 8-bit RGB / RGBA / grey(+alpha) / palette PNG (not interlaced) -> RGBA float32 (rows top first); None if
    it can't be read. (No bpy: safe from a draw callback.)"""
    import zlib
    try:
        data = open(path, "rb").read()
    except OSError:
        return None
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    pos, idat, plte, trns = 8, [], None, None
    w = h = depth = ctype = inter = None
    while pos + 8 <= len(data):
        ln, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if kind == b"IHDR":
            w, h, depth, ctype, _c, _f, inter = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"PLTE":
            plte = np.frombuffer(body, np.uint8).reshape(-1, 3)
        elif kind == b"tRNS":
            trns = np.frombuffer(body, np.uint8)
        elif kind == b"IEND":
            break
    ch = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(ctype)
    if not w or depth != 8 or inter or ch is None:
        return None
    raw = np.frombuffer(zlib.decompress(b"".join(idat)), np.uint8)
    stride = w * ch
    rows = raw.reshape(h, stride + 1)
    out = np.zeros((h, stride), np.int32)
    prev = np.zeros(stride, np.int32)
    for y in range(h):
        f, line = rows[y, 0], rows[y, 1:].astype(np.int32)
        if f == 0:
            cur = line
        elif f == 2:
            cur = (line + prev) & 255
        else:
            cur = line.copy()
            for x in range(stride):
                a = cur[x - ch] if x >= ch else 0
                b = prev[x]
                if f == 1:
                    p = a
                elif f == 3:
                    p = (a + b) >> 1
                else:
                    c = prev[x - ch] if x >= ch else 0
                    pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                    p = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                cur[x] = (cur[x] + p) & 255
        out[y] = cur
        prev = cur
    px = out.reshape(h, w, ch).astype(np.float32) / 255.0
    if ctype == 3:
        idx = out.reshape(h, w)
        rgb = plte[np.clip(idx, 0, len(plte) - 1)].astype(np.float32) / 255.0
        al = np.ones((h, w), np.float32)
        if trns is not None:
            t = np.full(256, 255, np.uint8)
            t[:len(trns)] = trns
            al = t[idx].astype(np.float32) / 255.0
        return np.dstack([rgb, al])
    if ch == 1:
        return np.dstack([px, px, px, np.ones((h, w, 1), np.float32)])
    if ch == 2:
        return np.dstack([px[..., :1]] * 3 + [px[..., 1:]])
    if ch == 3:
        return np.dstack([px, np.ones((h, w, 1), np.float32)])
    return px


def texture_pixels(key):
    """RGBA float32 pixels for a texture key ((name, tpage), "ring" or None): the PNG, else a soft dot."""
    if key == "ring":
        return ring(), "ring"
    if isinstance(key, tuple) and key[0] != "?":
        try:
            from .particles_ui import _tex_root
            root = _tex_root()
        except Exception:
            root = None
        if root is not None:
            img = read_png(root / key[1] / f"{key[0]}.png")
            if img is not None:
                return img[::-1].copy(), "png"   # (GPU textures start at the bottom row)
    return soft_dot(), "dot"


# ══ Blender side ═════════════════════════════════════════════════════════════

import bpy                                          # noqa: E402  (the simulation above doesn't need it)
from bpy.props import (BoolProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty,   # noqa: E402
                       StringProperty)

from . import custom_actors as CA                   # noqa: E402

_PV = {"sim": None, "playing": False, "sig": None, "key": None, "label": "", "src": "", "where": None,
       "error": "", "origin": None, "t0": 0.0, "f0": 0, "step_ms": 0.0, "build_ms": 0.0, "draw_ms": 0.0, "gen": 0,
       "bkey": None, "batches": [], "timer": False, "handle": None, "scan_t": 0.0}
_GPU = {"shader": None, "tex": {}, "failed": False}

SOURCES = [("EDITOR", "Editor group", "The part group last picked in the editor (Part Files & Groups)"),
           ("ACTOR", "Selected actor", "The selected particle actor's group (part-spawner, or the game's own "
                                       "particles of a vent, eco ...), where it is placed (no particle actor "
                                       "selected: the one previewed last)"),
           ("GAME", "Game group", "A group of one of the game's particle files"),
           ("LEVEL", "All in level", "Every particle actor of the active level (part-spawners and other actors with a "
                                     "particle group: vents, eco ...), each at its place")]
SRC_TEXT = {"EDITOR": "editor group", "ACTOR": "particle actor", "GAME": "game group", "LEVEL": "all in level"}
SOURCE_ROWS = (("EDITOR", "GAME"), ("ACTOR", "LEVEL"))      # (the panel: 2 a row)
RESCAN_S = 0.5                                  # All in level: the level's actors read again this often (and on
                                                # every scene change; a group picked by a custom prop sends none)


def _lib():
    from .particles_ui import lib_cached
    return lib_cached()


# ── which group: the editor's, an actor's, a game file's ───────────────────────

_ACT: dict = {}
# art-name fields naming a group by text (not a vanilla file's group-... list): where the group comes from
TEXT_GROUP_FIELDS = {"og_part_custom_group": "custom", "og_part_blend_group": "blend"}


def _art_fields(et):
    """[(key, default, visible_if, kind)] of an etype's art-name fields (kind "game" / "custom" / "blend"), and the
    defaults of the fields they depend on; cached per etype / database (the values are read every time: an
    actor's group is never a stale copy)."""
    from . import db as _db
    key = (et, id(_db.DB))
    hit = _ACT.get(key)
    if hit is None:
        try:
            fields = _db.inherited_fields(et)
        except Exception:
            fields = []
        defaults = {f.get("key"): f.get("default") for f in fields}
        arts = [(f.get("key"), f.get("default", ""), f.get("visible_if") or {},
                 TEXT_GROUP_FIELDS.get(f.get("key"), "game"))
                for f in fields if (f.get("lump") or {}).get("key") == "art-name" and f.get("key")]
        hit = _ACT[key] = (arts, defaults)
    return hit


def _custom_actor(et):
    """The custom actor (OpenGOAL Actors tab) of a placed etype with idle particles, or None."""
    sc = bpy.context.scene
    if not et or sc is None or not len(getattr(sc, "og_custom_actors", ())):
        return None
    a = CA.actor_by_name(sc, et)
    if a is None or a.template not in CA.LIFE:
        return None
    return a


def custom_source(et):
    """(group, kind) of a placed custom actor's idle particles (its code spawns them at its root), or None."""
    a = _custom_actor(et)
    g = str(getattr(a, CA.life_props(a)[0], "") or "").strip() if a is not None else ""
    if not g or g == "NONE":
        return None
    if g in bpy.context.scene.og_part_groups:
        return g, "blend"
    return (g, "game") if g.startswith("group-") else None


def follows_rotation(o):
    """Its particles turn with it in the game (Follow actor rotation: a part-spawner's option -> its edited code
    lt-part-spawner-rot, used unless its GOAL Code picks another; a custom actor's Idle & Death option)."""
    from .collections import actor_etype
    et = actor_etype(o) if o is not None else None
    if not et:
        return False
    if _art_fields(et)[0]:
        from .export import edited as _ed
        oid = _ed.option_id(o, et)
        if not oid:
            return False
        r = _ed.resolve(o, et)
        return r is not None and r["id"] == oid
    a = _custom_actor(et)
    return a is not None and a.part_follow_rot and custom_source(et) is not None


def game_quat(o):
    """The object's rotation as the game's quaternion (x, y, z, w), as the export writes it (export/actors.py)."""
    from .coords import R
    q = (R @ o.matrix_world.to_3x3() @ R.transposed()).to_quaternion()
    return (round(q.x, 6), round(q.y, 6), round(q.z, 6), round(q.w, 6))


def actor_rot(o):
    """The rotation an actor's particles turn by (game quaternion), or None (they don't follow it)."""
    return game_quat(o) if o is not None and follows_rotation(o) else None


def actor_source(o):
    """(group, kind) an actor launches: its art-name — part-spawner's group of the picked file ("game"), the
    custom group name ("custom") or the group of this .blend ("blend"); a custom actor's idle particles; None if
    it has none. Read from the object's current values (follows every change)."""
    from .collections import actor_etype
    et = actor_etype(o) if o is not None else None
    if not et:
        return None
    from . import db as _db
    arts, defaults = _art_fields(et)
    if not arts:
        return custom_source(et)
    get = _db.prop_getter(o)
    for k, d, vis, kind in arts:
        if any(not isinstance(v, str) or str(get(vk, defaults.get(vk))) != v for vk, v in vis.items()):
            continue
        v = str(get(k, d) or "").strip()
        if v.startswith("group-") or (v and v != "NONE" and kind != "game"):    # (NONE: the empty list's entry)
            return v, kind
    return None


def actor_group(o):
    """The particle group an actor launches (see actor_source); None if it has none."""
    s = actor_source(o)
    return s[0] if s else None


NO_OFFSET = (0.0, 0.0, 0.0)


def db_sources(o):
    """[(group, "game", offset)] of an actor's DB "particles" (the game groups its own code launches: vents, eco;
    offset: Blender meters from the actor); [] for other actors and for actors with an art-name group field
    (part-spawner) or a custom actor's particles (actor_source)."""
    from .collections import actor_etype
    et = actor_etype(o) if o is not None else None
    if not et or _art_fields(et)[0] or custom_source(et):
        return []
    from . import db as _db
    out = []
    for g, off, field, default in _db.actor_particles(et):
        if isinstance(g, dict):                 # (picked by a field: the ecovent's eco type)
            g = g.get(str(o.get(field, default)))
            if not g:
                continue
        out.append((g, "game", off))
    return out


def actor_sources(o):
    """[(group, kind, offset)] an actor launches: its actor_source group (at its place), else its DB "particles"."""
    s = actor_source(o)
    return [(s[0], s[1], NO_OFFSET)] if s else db_sources(o)


def is_particle_actor(o):
    """An actor with an art-name group field (part-spawner), whether one is picked or not; a custom actor with
    idle particles; an actor with DB "particles"."""
    from .collections import actor_etype
    et = actor_etype(o) if o is not None else None
    if not et:
        return False
    if _art_fields(et)[0] or custom_source(et):
        return True
    from . import db as _db
    return bool(_db.actor_particles(et))


def _actor(ctx, pv):
    """The previewed actor: the active object when it is a particle actor (even with no group: its own
    message), else the one previewed last."""
    o = getattr(ctx, "active_object", None)
    if o is not None and is_particle_actor(o):
        return o
    return bpy.data.objects.get(pv.actor) if pv.actor else None


NEED_LIB = ": Play reads the game's particles"
NO_LEVEL_ACTORS = "No particle actors (part-spawner ...) in the active level"
DB_SRC = "its game particles"


def db_label(d):
    """The label of an actor's DB groups (see db_sources)."""
    return ", ".join(dict.fromkeys(g for g, *_r in d))


def _group_source(sc, lib, who, grp, kind):
    """An actor's group -> (function giving its record, "") or (None, what's wrong). A vanilla file's group is the
    game's (even with a .blend copy of the same name)."""
    g = sc.og_part_groups.get(grp) if kind != "game" else None
    if g is not None:
        return (lambda: record_from_scene(sc, g, lib)), ""
    if kind == "blend":
        return None, f"{who}: no part group '{grp}' in this .blend"
    if lib is None or grp not in lib.groups:
        ex = _db_lib(lib)                       # (the database's "part_files": custom part files' groups)
        if ex is not None and grp in ex.groups:
            return (lambda: record_from_lib(ex, grp)), ""
    if lib is None:
        return None, f"{who} launches the game's {grp}{NEED_LIB}"
    if grp not in lib.groups:
        return None, f"{who}: no group '{grp}' in the game or in the .blend"
    return (lambda: record_from_lib(lib, grp)), ""


def _db_lib(lib):
    """The database "part_files" groups (particles_lib.db_library), or None (none listed / unreadable)."""
    try:
        return L.db_library(lib)
    except Exception as e:
        print(f"[OpenGOAL] database part_files: {type(e).__name__}: {e}")
        return None


def _rec_lib(lib, grp):
    """The library a game-kind group's record comes from (its cache key): the install's, else the database's
    part files'."""
    if lib is not None and grp in lib.groups:
        return lib
    ex = _db_lib(lib)
    return ex if ex is not None and grp in ex.groups else lib


def level_actors(sc):
    """[(actor name, group, kind, offset)] of the active level's particle actors with a group (see actor_sources:
    an actor with several DB groups comes once per group)."""
    from .collections import _level_objects
    out = []
    for o in _level_objects(sc):
        for g, k, off in actor_sources(o):
            out.append((o.name, g, k, off))
    return out


def resolve(ctx, lib=None):
    """What the preview shows: {"label", "src", "where" (actor name or None: the 3D cursor), "rec" (a function
    giving the record)} or {"error"}."""
    sc = ctx.scene
    pv = ctx.window_manager.og_part_preview
    if pv.source == "EDITOR":
        from .particles_ui import active_group
        g = active_group(sc)
        if g is None:
            return {"error": "Pick a part group in the editor (Part Files & Groups)"}
        return {"label": g.name, "src": SRC_TEXT["EDITOR"], "where": None,
                "rec": lambda: record_from_scene(sc, g, lib)}
    if pv.source == "ACTOR":
        o = _actor(ctx, pv)
        if o is None:
            return {"error": "Select a particle actor (part-spawner) in the 3D view"}
        s = actor_source(o)
        if not s:
            d = db_sources(o)
            if d:                               # (its DB groups: a Multi of this actor, see _sync_level)
                return {"label": db_label(d), "src": f"{SRC_TEXT['ACTOR']} {o.name}, {DB_SRC}", "where": o.name,
                        "rec": None, "multi": True}
            return {"error": f"{o.name}: no particle group picked"}
        fn, err = _group_source(sc, lib, o.name, *s)
        if fn is None:
            return {"error": err, "need_lib": True} if lib is None and err.endswith(NEED_LIB) else {"error": err}
        return {"label": s[0], "src": f"{SRC_TEXT['ACTOR']} {o.name}", "where": o.name, "rec": fn}
    if pv.source == "LEVEL":
        n = len({a for a, *_r in level_actors(sc)})
        if not n:
            return {"error": NO_LEVEL_ACTORS}
        return {"label": "All in level", "src": f"{n} particle actor{'s' * (n != 1)}", "where": None, "rec": None}
    if lib is None:
        return {"error": "Read the game's particles to pick one of its groups", "need_lib": True}
    grp = pv.game_group
    if grp not in lib.groups:
        return {"error": "Pick a game particle file and group"}
    return {"label": grp, "src": f"{SRC_TEXT['GAME']} ({lib.groups[grp]['file']})", "where": None,
            "rec": lambda: record_from_lib(lib, grp)}


def _origin_now(ctx, where):
    o = bpy.data.objects.get(where) if where else None
    if o is not None:
        return o.matrix_world.translation.copy()
    return ctx.scene.cursor.location.copy()


def _game_units(v):
    return (v[0] * 4096.0, v[2] * 4096.0, -v[1] * 4096.0)


def sync(ctx, allow_lib=False, force=False):
    """Follow the source: rebuild the simulation only when what it previews changed (its record's signature),
    checked once per scene change (custom_actors._GEN) or source / pick change."""
    pv = ctx.window_manager.og_part_preview
    lib = _lib()
    if lib is None and allow_lib:
        from .particles_ui import get_lib
        lib = get_lib()
    if pv.source == "LEVEL":
        return _sync_level(ctx, pv, lib, force)
    who = ""
    if pv.source == "ACTOR":                    # (the actor, its group and rotation as they are now: follows every change)
        o = _actor(ctx, pv)
        if o is not None and not actor_source(o) and db_sources(o):
            return _sync_level(ctx, pv, lib, force, actor=o)      # (its DB groups, each at its offset)
        # (+ its rotation: the add-on's turn birth-funcs use it, followed or not)
        who = (o.name, actor_source(o), actor_rot(o), game_quat(o)) if o is not None else ""
    key = (CA._GEN[0], pv.source, pv.game_group, pv.actor, pv.seed, id(lib), who,
           ctx.scene.og_part_group_index if pv.source == "EDITOR" else -1)
    if key == _PV["key"] and not force:
        return
    _PV["key"] = key
    r = resolve(ctx, lib)
    if "error" in r:
        _PV.update(error=r["error"], sim=None, sig=None, bkey=None, batches=[])
        return
    _PV["error"] = ""
    try:
        rec = r["rec"]()
    except Exception as e:
        _PV["error"] = f"Can't read {r['label']}: {e}"
        return
    wo = bpy.data.objects.get(r["where"]) if r["where"] else None
    rot = actor_rot(wo) if wo is not None else None
    own = game_quat(wo) if wo is not None and turns_by_actor(repr(rec)) else None
    sig = (signature(rec), pv.seed, rot, own)
    _PV["label"], _PV["src"] = r["label"], r["src"]
    _PV["where"] = r["where"]                  # (same group elsewhere: kept, drawn moved there)
    if sig == _PV["sig"] and _PV["sim"] is not None:
        return
    old, old_sig = _PV["sim"], _PV["sig"]
    t = time.perf_counter()
    org = _origin_now(ctx, r["where"])
    sim = Sim(rec, seed=pv.seed, origin=_game_units(org), quat=rot, own=own)
    _PV["build_ms"] = (time.perf_counter() - t) * 1000.0
    _PV["sim"], _PV["sig"], _PV["origin"] = sim, sig, org
    _PV["gen"] += 1
    _PV["bkey"] = None
    turned = (old is not None and old_sig is not None and old_sig[:2] == sig[:2] and old.name == sim.name
              and not isinstance(old, Multi))
    if turned and old.frame and old.frame * max(_PV["step_ms"], 0.05) < 120.0:
        # only the actor's rotation changed (Follow actor rotation): the same moment, turned (playing: goes on)
        sim.seek(old.frame)
    elif _PV["playing"]:
        _PV["f0"], _PV["t0"] = 0, time.perf_counter()
    elif old is not None and old.frame and old.name == sim.name:
        # paused on an edit: back to the same moment if that's quick (else frame 0)
        if old.frame * max(_PV["step_ms"], 0.05) < 120.0:
            sim.seek(old.frame)


_RECS: dict = {}                                # (id(lib), group) -> (record, signature, height-dependent, turns)


def _rec_entry(rec):
    t = repr(rec)
    return rec, hash(t), height_dependent(t), turns_by_actor(t)


def _sync_level(ctx, pv, lib, force=False, actor=None):
    """All in level: the level's particle actors read again on a scene change / every RESCAN_S; a simulation kept
    while its group's record, the seed (its height when it matters, its rotation when its particles follow it or use
    the add-on's turn birth-funcs) are the same, else built again. actor: Selected actor with DB "particles" (its
    groups, the same way: a Multi of that actor alone)."""
    m = _PV["sim"] if isinstance(_PV["sim"], Multi) else None
    now = time.perf_counter()
    # (+ the database part files' library: a change in one of them builds the simulations again)
    key = ("LEVEL" if actor is None else ("ACTOR", actor.name), CA._GEN[0], pv.seed, id(lib), id(_db_lib(lib)))
    if not force and m is not None and key == _PV["key"] and now - _PV["scan_t"] < RESCAN_S:
        return
    sc = ctx.scene
    ents = level_actors(sc) if actor is None else [(actor.name, g, k, off) for g, k, off in db_sources(actor)]
    # (+ the rotation of the actors whose particles follow it: a turned one runs its own simulation; + every actor's
    # rotation, for the add-on's turn birth-funcs: only the groups using them get their own simulation)
    found = tuple((n, g, k, off, actor_rot(ob), game_quat(ob))
                  for n, g, k, off in ents for ob in (bpy.data.objects.get(n),))
    _PV["scan_t"] = now
    if not force and m is not None and key == _PV["key"] and found == m.who:
        return                                   # (same actors, same groups; their places: read when drawn)
    _PV["key"] = key
    if not found:
        _PV.update(error=NO_LEVEL_ACTORS if actor is None else f"{actor.name}: no particle group", sim=None, sig=None,
                   bkey=None, batches=[])
        return
    t = time.perf_counter()
    recs, sims, users, offs, problems = {}, {}, [], [], []
    for name, grp, kind, off, rot, oq in found:
        r = recs.get((grp, kind))
        if r is None:
            fn, err = _group_source(sc, lib, name, grp, kind)
            if fn is None:                       # (not kept: each actor its own message)
                problems.append(err)
                continue
            try:
                if kind != "game" and grp in sc.og_part_groups:
                    r = _rec_entry(fn())         # (the .blend's: read again, edits restart it)
                else:
                    ck = (id(_rec_lib(lib, grp)), grp)       # (a database part file's group: read again when it changes)
                    r = _RECS.get(ck)
                    if r is None:
                        if len(_RECS) > 1000:
                            _RECS.clear()
                        r = _RECS[ck] = _rec_entry(fn())
            except Exception as e:
                problems.append(f"{name}: can't read {grp}: {e}")
                continue
            recs[(grp, kind)] = r
        rec, sig, hdep, turns = r
        own = oq if turns else None
        o = bpy.data.objects.get(name)
        loc = np.array(o.matrix_world.translation, np.float64) + off     # (+ a DB group's offset)
        k = (sig, pv.seed, round(float(loc[2]), 4) if hdep else None, rot, own)
        e = sims.get(k) or (m.sims.get(k) if m is not None else None)
        if e is None:
            fl = rec.get("flags") or []
            try:
                sim = Sim(rec, seed=pv.seed, origin=_game_units(loc), quat=rot, own=own)
            except Exception as ex:
                problems.append(f"{name}: can't run {grp}: {ex}")
                continue
            e = Shared(sim, loc, bounds_of(rec), "always-draw" in fl or "screen-space" in fl, rec.get("name", grp))
        sims[k] = e
        users.append((name, k))
        offs.append(off)
    if not users:
        _PV.update(error=problems[0] if problems else NO_LEVEL_ACTORS, sim=None, sig=None, bkey=None, batches=[])
        return
    fresh = m is None or m.seed != pv.seed
    if m is None:
        m = Multi(pv.seed)
    m.sims, m.users, m.problems, m.who, m.seed = sims, users, problems, found, pv.seed
    m.offs = np.array(offs, np.float64).reshape(-1, 3) if any(any(f) for f in offs) else None
    m.set_limits()
    m.tick += 1
    if fresh:
        m.frame = 0
        _PV["gen"] += 1
        if _PV["playing"]:
            _PV["f0"], _PV["t0"] = 0, time.perf_counter()
    if actor is None:
        label, src = "All in level", f"{len(users)} actors, {len(sims)} simulations"
    else:
        label, src = db_label([f[1:] for f in found]), f"{SRC_TEXT['ACTOR']} {actor.name}, {DB_SRC}"
    _PV.update(sim=m, error="", label=label, src=src, where=None if actor is None else actor.name, origin=None,
               sig=None, bkey=None)
    _PV["build_ms"] = (time.perf_counter() - t) * 1000.0


def stop():
    _PV.update(sim=None, playing=False, sig=None, key=None, bkey=None, batches=[], error="")


def play(ctx, actor=""):
    """Start (or go on with) the preview -> "" or what's missing."""
    pv = ctx.window_manager.og_part_preview
    if actor:
        pv.actor = actor
        if pv.source != "ACTOR":
            pv.source = "ACTOR"
    sync(ctx, allow_lib=True, force=True)
    sim = _PV["sim"]
    if sim is None or _PV["error"]:
        if _PV["error"]:
            _PV["sim"] = None
        return _PV["error"] or "Nothing to preview"
    if sim.idle() and sim.frame:
        sim.reset()
    _PV["playing"] = True
    _PV["f0"], _PV["t0"] = sim.frame, time.perf_counter()
    if not _PV["timer"] and not bpy.app.background:
        _PV["timer"] = True
        bpy.app.timers.register(_tick, first_interval=0.0)
    _redraw(ui=True)
    return ""


def advance(n):
    """Step the running preview n frames (timing kept)."""
    sim = _PV["sim"]
    if sim is None or n <= 0:
        return
    t = time.perf_counter()
    if isinstance(sim, Multi):
        sim.advance(n, None if bpy.app.background else STEP_BUDGET_S)
    else:
        for _ in range(n):
            sim.step()
    ms = (time.perf_counter() - t) * 1000.0 / n
    _PV["step_ms"] = ms if not _PV["step_ms"] else 0.8 * _PV["step_ms"] + 0.2 * ms


AUTO_LOOP_S = 10.0                              # (Random on, Every 0, a continuous group: its loop)


def loop_frames(pv, sim):
    """Frames of a loop (0: when a one-shot group is over). Every (s) set: that long, for any group. A continuous
    group is never over: with Random on (and Every 0) it loops every AUTO_LOOP_S seconds."""
    if pv.loop_s > 0.0:
        return max(2, int(round(pv.loop_s * 60.0)))
    if pv.seed_random and sim.continuous():
        return int(AUTO_LOOP_S * 60)
    return 0


def restart(pv, sim, now=None):
    """The preview loops: from frame 0 again; Random: with a new seed (the sim is rebuilt by the next sync)."""
    if pv.seed_random:
        import random
        s = pv.seed
        while s == pv.seed:
            s = random.randrange(1, 100000)
        pv.seed = s                              # (-> _changed: sync rebuilds it, playing: from frame 0)
        sync(bpy.context)
        return
    sim.reset()
    _PV["f0"], _PV["t0"] = 0, time.perf_counter() if now is None else now


def _tick():
    if not _PV["playing"]:
        _PV["timer"] = False
        return None
    try:
        ctx = bpy.context
        sync(ctx)
        sim = _PV["sim"]
        if sim is None:
            _PV["playing"] = _PV["timer"] = False
            _redraw(ui=True)
            return None
        now = time.perf_counter()
        n = _PV["f0"] + int((now - _PV["t0"]) * 60.0) - sim.frame
        if n < 0 or n > 3:                     # (behind: drop frames instead of piling up; restarted: rebase)
            n = min(max(n, 0), 3)
            _PV["f0"], _PV["t0"] = sim.frame + n, now
        advance(n)
        pv = ctx.window_manager.og_part_preview
        if pv.loop and sim.frame > 1:
            k = loop_frames(pv, sim)
            if (sim.frame >= k) if k else sim.idle():
                restart(pv, sim, now)
        _redraw(ui=sim.frame % 12 == 0)
    except Exception:
        import traceback
        traceback.print_exc()
        _PV["playing"] = _PV["timer"] = False
        return None
    return 1.0 / 60.0


def _redraw(ui=False):
    """Redraw the 3D views (their sidebars too when ui)."""
    try:
        for w in bpy.context.window_manager.windows:
            for a in w.screen.areas:
                if a.type != "VIEW_3D":
                    continue
                for r in a.regions:
                    if r.type == "WINDOW" or (ui and r.type == "UI"):
                        r.tag_redraw()
    except Exception:
        pass


@bpy.app.handlers.persistent
def _on_load(*_a):
    stop()


def _on_edit():
    """particles.edited (any edit of the particle data): a paused preview's view is drawn again (its draw syncs:
    restarted only if the previewed group's data changed); a playing one syncs on its next frame. One redraw per
    batch of edits (an import sets thousands of properties: each calls this)."""
    if _PV["sim"] is None or _PV["playing"] or _PV.get("edit_due") or bpy.app.background:
        return
    _PV["edit_due"] = True

    def later():
        _PV["edit_due"] = False
        _redraw()
    bpy.app.timers.register(later, first_interval=0.0)


@bpy.app.handlers.persistent
def _on_undo(*_a):
    _PV["key"] = None                            # (checked again; restarts only if the previewed data changed)
    _ACT.clear()


# ── drawing ────────────────────────────────────────────────────────────────────

_VERT = """
void main()
{
  vec3 p = pos + camRight * ofs.x + camUp * ofs.y;
  gl_Position = viewProjectionMatrix * vec4(p, 1.0);
  vcol = col;
  vuv = uv;
}
"""
_FRAG = """
void main()
{
  vec4 c = vcol * texture(image, vuv);
  if (c.a < 0.003) {
    discard;
  }
  if (mode == 0) {
    c.a = min(c.a, 1.0);
  }
  else if (mode == 2) {
    c.rgb *= min(c.a, 1.0);
    c.a = 1.0;
  }
  FragColor = c;
}
"""


def _shader():
    if _GPU["shader"] is None and not _GPU["failed"] and not bpy.app.background:
        import gpu
        try:
            info = gpu.types.GPUShaderCreateInfo()
            info.push_constant("MAT4", "viewProjectionMatrix")
            info.push_constant("VEC3", "camRight")
            info.push_constant("VEC3", "camUp")
            info.push_constant("INT", "mode")
            info.sampler(0, "FLOAT_2D", "image")
            info.vertex_in(0, "VEC3", "pos")
            info.vertex_in(1, "VEC2", "ofs")
            info.vertex_in(2, "VEC4", "col")
            info.vertex_in(3, "VEC2", "uv")
            iface = gpu.types.GPUStageInterfaceInfo("og_particle_iface")
            iface.smooth("VEC4", "vcol")
            iface.smooth("VEC2", "vuv")
            info.vertex_out(iface)
            info.fragment_out(0, "VEC4", "FragColor")
            info.vertex_source(_VERT)
            info.fragment_source(_FRAG)
            _GPU["shader"] = gpu.shader.create_from_info(info)
        except Exception:
            import traceback
            traceback.print_exc()
            _GPU["failed"] = True
    return _GPU["shader"]


def _texture(key):
    t = _GPU["tex"].get(key)
    if t is None:
        import gpu
        px, _how = texture_pixels(key)
        h, w = px.shape[:2]
        buf = gpu.types.Buffer("FLOAT", w * h * 4, px.ravel().tolist())
        t = _GPU["tex"][key] = gpu.types.GPUTexture((w, h), format="RGBA16F", data=buf)
    return t


_ORDER = {ALPHA: 0, SUBTRACT: 1, ADDITIVE: 2, DISTORT: 3}
_BLEND = {ALPHA: "ALPHA", SUBTRACT: "SUBTRACT", ADDITIVE: "ADDITIVE", DISTORT: "ALPHA"}
_MODE = {ALPHA: 0, SUBTRACT: 2, ADDITIVE: 1, DISTORT: 0}


def show_distortion(ctx=None):
    o = getattr((ctx or bpy.context).scene, "og_part_options", None)
    return bool(o is not None and o.show_distortion)


def options_changed():
    """Options panel: the batches are built again."""
    _PV["bkey"] = None
    _redraw()


def _batches(sim, forward, distortion=False):
    """The GPU batches of the current frame (rebuilt only when the frame / the sim / the view direction (alpha
    sorting) / the options changed)."""
    key = (_PV["gen"], sim.frame, sim.count, tuple(round(f, 1) for f in forward), distortion)
    if _PV["bkey"] == key:
        return _PV["batches"]
    from gpu_extras.batch import batch_for_shader
    t = time.perf_counter()
    sh = _shader()
    out = []
    for tk, blend, d in sorted(quads(sim, forward, distortion), key=lambda e: _ORDER[e[1]]):
        out.append((tk, blend, batch_for_shader(sh, "TRIS", d)))
    _PV["batches"], _PV["bkey"] = out, key
    _PV["draw_ms"] = (time.perf_counter() - t) * 1000.0
    return out


def actor_places(m):
    """{actor: its Blender location now} of an All in level preview's actors (follows moves; gone ones left out)."""
    out = {}
    for a, _k in m.users:
        o = bpy.data.objects.get(a)
        if o is not None:
            out[a] = np.array(o.matrix_world.translation, np.float64)
    return out


def view_eye(rv3d):
    """A perspective view's eye (Blender meters); None for an orthographic view (no range)."""
    return np.array(rv3d.view_matrix.inverted().translation, np.float64) if rv3d.is_perspective else None


def _multi_batches(ctx, rv3d, m, forward, distortion=False):
    """All in level: the shown actors (culled for this view), one batch per (texture, blend) for them all."""
    pv = ctx.window_manager.og_part_preview
    shown = m.cull(actor_places(m), rv3d.perspective_matrix, view_eye(rv3d), pv.level_range)
    key = (_PV["gen"], m.tick, tuple(round(f, 1) for f in forward), distortion,
           tuple((id(e), o.tobytes()) for e, o in shown))
    if _PV["bkey"] == key:
        return _PV["batches"]
    from gpu_extras.batch import batch_for_shader
    t = time.perf_counter()
    sh = _shader()
    out = [(tk, b, batch_for_shader(sh, "TRIS", d)) for tk, b, d in m.vertices(shown, forward, distortion)]
    _PV["batches"], _PV["bkey"] = out, key
    _PV["draw_ms"] = (time.perf_counter() - t) * 1000.0
    return out


def scene_depth_ok(space):
    """Whether the view's depth buffer holds the scene when the draw callbacks run. Material Preview / Rendered with
    the overlays off: EEVEE's film writes the viewport depth only with its depth pass, which it keeps for the
    overlays; without them the depth it leaves is stale / empty (and redone each sample while the view moves), so a
    depth-tested draw vanishes while navigating and comes back when the sampling settles. There the particles are
    drawn without the depth test (in front of the meshes, but steady)."""
    try:
        if space.overlay.show_overlays:
            return True
        return space.shading.type not in {"MATERIAL", "RENDERED"}
    except AttributeError:
        return True


def _draw():
    if _PV["sim"] is None:
        return
    ctx = bpy.context
    rv3d = getattr(ctx, "region_data", None)
    if rv3d is None:
        return
    try:
        if not _PV["playing"]:
            sync(ctx)                          # (an edit / another actor while paused; cheap when nothing changed)
        sim = _PV["sim"]
        if sim is None or not sim.count:
            return
        sh = _shader()
        if sh is None:
            return
        import gpu
        from mathutils import Matrix
        vm = rv3d.view_matrix
        right, up, fwd = vm[0][:3], vm[1][:3], (-vm[2][0], -vm[2][1], -vm[2][2])
        if isinstance(sim, Multi):
            batches = _multi_batches(ctx, rv3d, sim, fwd, show_distortion(ctx))
            mat = rv3d.perspective_matrix          # (each actor's offset: in the vertices)
        else:
            batches = _batches(sim, fwd, show_distortion(ctx))
            mat = rv3d.perspective_matrix @ Matrix.Translation(_origin_now(ctx, _PV["where"]) - _PV["origin"])
        if not batches:
            return
        blend0 = gpu.state.blend_get()
        depth0 = gpu.state.depth_test_get()
        gpu.state.depth_test_set("LESS_EQUAL" if scene_depth_ok(ctx.space_data) else "NONE")
        gpu.state.depth_mask_set(False)
        sh.bind()
        sh.uniform_float("viewProjectionMatrix", mat)
        sh.uniform_float("camRight", right)
        sh.uniform_float("camUp", up)
        for tk, blend, b in batches:
            gpu.state.blend_set(_BLEND[blend])
            sh.uniform_int("mode", _MODE[blend])
            sh.uniform_sampler("image", _texture(tk))
            b.draw(sh)
        gpu.state.depth_mask_set(True)
        gpu.state.blend_set(blend0)
        gpu.state.depth_test_set(depth0)
    except Exception:
        import traceback
        traceback.print_exc()
        _PV["sim"] = None
        _PV["playing"] = False


# ── properties / operators / panels ───────────────────────────────────────────

_ENUMS: dict = {}


def _file_items(self, ctx):
    lib = _lib()
    key = ("files", id(lib))
    if key not in _ENUMS:
        if lib is None:
            items = [("__none", "(read the game's particles)", "")]
        else:
            items = [(f, f"{f.rsplit('/', 1)[-1][:-3]}  ({len(v['groups'])})", f)
                     for f, v in sorted(lib.files.items(), key=lambda kv: kv[0].rsplit("/", 1)[-1]) if v["groups"]]
            items = items or [("__none", "(no groups)", "")]
        _ENUMS[key] = items
    return _ENUMS[key]


def _group_items(self, ctx):
    lib = _lib()
    f = self.get("game_file_id", "")
    key = ("groups", id(lib), f)
    if key not in _ENUMS:
        names = lib.files.get(f, {}).get("groups", []) if lib is not None else []
        items = [(g, g[6:] if g.startswith("group-") else g, f"{g} (group id {lib.groups[g]['id']})")
                 for g in names] or [("__none", "(pick a file)", "")]
        if len(_ENUMS) > 200:
            _ENUMS.clear()
        _ENUMS[key] = items
    return _ENUMS[key]


def _get_file(self):
    items = _file_items(self, None)
    f = self.get("game_file_id", "")
    return next((i for i, it in enumerate(items) if it[0] == f), 0)


def _set_file(self, v):
    items = _file_items(self, None)
    if 0 <= v < len(items):
        self["game_file_id"] = items[v][0]
        g = _group_items(self, None)
        self["game_group_id"] = g[0][0]
    _changed(self, None)


def _get_group(self):
    items = _group_items(self, None)
    g = self.get("game_group_id", "")
    return next((i for i, it in enumerate(items) if it[0] == g), 0)


def _set_group(self, v):
    items = _group_items(self, None)
    if 0 <= v < len(items):
        self["game_group_id"] = items[v][0]
    _changed(self, None)


def _changed(self, ctx):
    _PV["key"] = None
    _redraw(ui=True)


def _get_frame(self):
    sim = _PV["sim"]
    return sim.frame if sim is not None else 0


def _set_frame(self, v):
    sim = _PV["sim"]
    if sim is None:
        return
    sim.seek(v)
    _PV["f0"], _PV["t0"] = sim.frame, time.perf_counter()
    _redraw(ui=True)


class OGPartPreview(bpy.types.PropertyGroup):
    """The particle preview's choices (window manager: not saved in the .blend)."""
    source: EnumProperty(name="Preview", items=SOURCES, default="EDITOR", update=_changed,
                         description="Which group the preview shows")
    game_file: EnumProperty(name="File", items=_file_items, get=_get_file, set=_set_file,
                            description="One of the game's particle files")
    game_group: EnumProperty(name="Group", items=_group_items, get=_get_group, set=_set_group,
                             description="A group of that file")
    actor: StringProperty(name="Actor", description="The particle actor previewed last")
    frame: IntProperty(name="Frame", get=_get_frame, set=_set_frame, min=0, soft_max=1800,
                       description="The preview's frame (60 a second; drag to scrub)")
    loop: BoolProperty(name="Loop", default=True, description="Start again when a one-shot group is over (or "
                                                              "every Loop length)")
    loop_s: FloatProperty(name="Loop length (s)", default=0.0, min=0.0, soft_max=60.0, precision=1, step=100,
                          description="Start again every this many seconds, any group. 0: when a one-shot group is "
                                      f"over (a continuous group with Random: every {AUTO_LOOP_S:g} s)")
    seed: IntProperty(name="Seed", default=1, min=0, update=_changed,
                      description="The preview's random numbers (the same seed plays the same way)")
    seed_random: BoolProperty(name="Random", default=False,
                              description="A new random seed each time the preview loops")
    level_range: FloatProperty(name="Range (m)", default=200.0, min=0.0, soft_max=1000.0, precision=0, step=1000,
                               update=lambda self, ctx: _redraw(),
                               description="All in level: groups farther than this from the view aren't simulated or "
                                           "drawn (a preview-only cut; the game only skips groups out of the view). "
                                           "0: no limit")


class OG_OT_PartPreviewPlay(bpy.types.Operator):
    """Play the particle preview (its own clock: the timeline doesn't move)"""
    bl_idname = "og.part_preview_play"
    bl_label = "Play Particle Preview"
    actor: StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    def execute(self, ctx):
        msg = play(ctx, self.actor)
        if msg:
            self.report({"WARNING"}, msg)
            return {"CANCELLED"}
        return {"FINISHED"}


class OG_OT_PartPreviewPause(bpy.types.Operator):
    """Pause the particle preview (Play goes on from here; drag Frame to scrub)"""
    bl_idname = "og.part_preview_pause"
    bl_label = "Pause Particle Preview"

    def execute(self, ctx):
        _PV["playing"] = False
        _redraw(ui=True)
        return {"FINISHED"}


class OG_OT_PartPreviewStop(bpy.types.Operator):
    """Stop the particle preview and clear it"""
    bl_idname = "og.part_preview_stop"
    bl_label = "Stop Particle Preview"

    def execute(self, ctx):
        stop()
        _redraw(ui=True)
        return {"FINISHED"}


STOP_ICON = "SNAP_FACE"


def draw_controls(l, actor=""):
    r = l.row(align=True)
    mine = not actor or _PV["where"] == actor
    op = r.operator("og.part_preview_play", text="Play", icon="PLAY", depress=bool(_PV["playing"] and mine))
    op.actor = actor
    r.operator("og.part_preview_pause", text="Pause", icon="PAUSE")
    r.operator("og.part_preview_stop", text="Stop", icon=STOP_ICON)


def _grey(l, text, icon="INFO"):
    from .particles_ui import _grey as g
    g(l, text, icon)


def draw_preview(l, ctx):
    pv = ctx.window_manager.og_part_preview
    draw_controls(l)
    c = l.column(align=True)
    for row in SOURCE_ROWS:
        r = c.row(align=True)
        for s in row:
            r.prop_enum(pv, "source", s)
    if pv.source == "LEVEL":
        l.prop(pv, "level_range")
    lib = _lib()
    if pv.source == "GAME":
        if lib is None:
            l.operator("og.part_load_library", icon="FILE_REFRESH")
        else:
            c = l.column(align=True)
            c.prop(pv, "game_file")
            c.prop(pv, "game_group")
    sim = _PV["sim"]
    b = l.box()
    if sim is not None:
        b.label(text=f"Previewing: {_PV['label']} ({_PV['src']})", icon="PARTICLES")
        w = _PV["where"]
        if isinstance(sim, Multi) and not w:   # (All in level; a Selected actor's DB groups: "At <actor>")
            st = sim.stats
            _grey(b, "Each at its actor's place", "EMPTY_AXIS")
            _grey(b, f"Shown {st['shown']} of {len(sim.users)} (out of view {st['frustum']}, beyond range "
                     f"{st['range']})" + (f", {sim.waited} waiting" if sim.waited else ""), "HIDE_OFF")
        else:
            _grey(b, f"At {w}, where it is placed" if w else "At the 3D cursor",
                  "PIVOT_CURSOR" if not w else "EMPTY_AXIS")
        r = b.row(align=True)
        r.prop(pv, "frame")
        r.label(text=f"{sim.frame / 60.0:.2f} s")
        b.label(text=f"{sim.count} particle{'s' * (sim.count != 1)}" + ("  (preview limit reached)" if sim.capped
                                                                         else ""))
        _grey(b, f"Step {_PV['step_ms']:.2f} ms, draw {_PV['draw_ms']:.1f} ms (a frame is 16.7 ms)", "TIME")
        if _PV["error"]:
            b.label(text=_PV["error"], icon="ERROR")
    else:
        r = resolve(ctx, lib)
        if "error" in r:
            _grey(b, r["error"])
        else:
            b.label(text=f"Will preview: {r['label']} ({r['src']})", icon="PARTICLES")
            _grey(b, f"At {r['where']}, where it is placed" if r["where"] else (
                "Each at its actor's place" if pv.source == "LEVEL" else "At the 3D cursor"), "BLANK1")
    r = l.row(align=True)
    r.prop(pv, "loop")
    s = r.row(align=True)
    s.scale_x = 0.8
    s.prop(pv, "seed")
    r.prop(pv, "seed_random", toggle=True, icon="FILE_REFRESH")
    if pv.loop:
        r = l.row(align=True)
        r.prop(pv, "loop_s")
        if pv.loop_s <= 0.0:
            cont = sim.continuous() if sim is not None else None
            _grey(l, (f"Continuous group: loops every {AUTO_LOOP_S:g} s with Random" if pv.seed_random
                      else "Continuous group: never over (set a loop length to loop it)") if cont
                  else "0: loops when the group is over", "BLANK1")
    elif pv.seed_random:
        _grey(l, "Random: a new seed each time it loops (Loop on)", "BLANK1")
    if sim is not None and sim.notes:
        c = l.column(align=True)
        for n in sorted(sim.notes)[:8]:
            _grey(c, n)


def draw_actor(layout, ctx, o):
    """'Preview particle' in a particle actor's settings (a part-spawner's group, a custom actor's, an actor's DB
    "particles")."""
    s = actor_source(o)                        # (its current group, read now: follows every change)
    d = db_sources(o) if not s else []
    if not s and not d:
        return
    grp, kind = s if s else (db_label(d), "game")
    b = layout.box()
    b.label(text=f"Preview particle: {grp}", icon="PARTICLES")
    if d:
        _grey(b, "The game's own particles of this actor", "BLANK1")
    if kind == "blend" and grp not in ctx.scene.og_part_groups:
        r = b.row()
        r.alert = True
        r.label(text=f"No part group '{grp}' in this .blend", icon="ERROR")
        return
    draw_controls(b, o.name)
    sim = _PV["sim"]
    if sim is not None and _PV["where"] == o.name:
        _grey(b, f"Frame {sim.frame} ({sim.frame / 60.0:.1f} s), {sim.count} particles", "TIME")
    elif isinstance(sim, Multi) and any(a == o.name for a, _k in sim.users):
        _grey(b, "In the All in level preview (Play here: this one alone)", "TIME")


class OG_PT_PartPreview(bpy.types.Panel):
    bl_label = "Preview"
    bl_idname = "OG_PT_part_preview"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "OpenGOAL Particles"
    bl_order = 19           # (the tab's first: particles_ui.TAB_ORDER - 1; above the Actors tab's panels' orders)

    def draw(self, ctx):
        draw_preview(self.layout, ctx)


CLASSES = (OGPartPreview, OG_OT_PartPreviewPlay, OG_OT_PartPreviewPause, OG_OT_PartPreviewStop, OG_PT_PartPreview)


def register_props():
    bpy.types.WindowManager.og_part_preview = PointerProperty(type=OGPartPreview)
    from . import particles as P
    if _on_edit not in P.EDIT_HOOKS:
        P.EDIT_HOOKS.append(_on_edit)
    if _on_load not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load)
    for h in (bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        if _on_undo not in h:
            h.append(_on_undo)
    if _PV["handle"] is None and not bpy.app.background:
        _PV["handle"] = bpy.types.SpaceView3D.draw_handler_add(_draw, (), "WINDOW", "POST_VIEW")


def unregister_props():
    stop()
    if _PV["handle"] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_PV["handle"], "WINDOW")
        _PV["handle"] = None
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)
    _PV["timer"] = False
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
    for h in (bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        if _on_undo in h:
            h.remove(_on_undo)
    if hasattr(bpy.types.WindowManager, "og_part_preview"):
        del bpy.types.WindowManager.og_part_preview
    _GPU.update(shader=None, tex={}, failed=False)
    _ENUMS.clear()
    _ACT.clear()
    _RECS.clear()
    from . import particles as P
    if _on_edit in P.EDIT_HOOKS:
        P.EDIT_HOOKS.remove(_on_edit)
