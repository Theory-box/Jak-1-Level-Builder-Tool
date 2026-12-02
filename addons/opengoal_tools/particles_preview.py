"""Particle preview (OpenGOAL Particles tab): the game's particle launch + per-frame update rebuilt in numpy, drawn in
the 3D view by a GPU handler, played on its own 60 fps clock (Play / Pause / Stop; the scene frame doesn't move).

What it shows: the part group last picked in the editor, a selected particle actor's group (part-spawner, at its
place), or a game group picked in two drop-downs (file > group); at the 3D cursor unless it is a placed actor.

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
            "parts": {pid: lib.parts[pid]["specs"] for pid in lib.chain(name)}}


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


def func_known(name):
    return (name in TRACK or name in FADEOUT or name in WATER_DROP or name == WATER_ABOVE or name == AUX_FUNC
            or name.startswith("check-drop-level-") or name in BIRTH_OK)


class Sim:
    """A part group running: Sim(record, seed, origin (game units)).step() advances one 60 fps frame."""

    def __init__(self, rec, seed=1, origin=(0.0, 0.0, 0.0), cap=CAP):
        self.name = rec.get("name", "")
        self.seed, self.cap = int(seed), int(cap)
        self.origin = np.array(origin, np.float64)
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
        if self.frame % CHECKPOINT == 0 and self.frame not in self.ckpt and len(self.ckpt) < MAX_CHECKPOINTS:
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
        if par is not None and it.parent3d:    # sp-rotate-system: bound to a 3D particle, turned with it
            q = par[QX:QW + 1, None]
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
        if key[1] == ALPHA and forward is not None and len(idx) > 1:
            d = forward[0] * center[0, idx] + forward[1] * center[1, idx] + forward[2] * center[2, idx]
            idx = idx[np.argsort(-d, kind="stable")]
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
        V = _CORNER
        uv = np.tile(_UV[V], (n, 1))
        data = {"pos": pos[:, V, :].reshape(-1, 3).astype(np.float32),
                "ofs": ofs[:, V, :].reshape(-1, 2).astype(np.float32),
                "col": np.repeat(col, 6, axis=0).astype(np.float32),
                "uv": uv.astype(np.float32)}
        tk = sim.textures[key[0]] if 0 < key[0] < len(sim.textures) else ("ring" if key[0] == -1 else None)
        out.append((tk, int(key[1]), data))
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


def read_png(path):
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
       "bkey": None, "batches": [], "timer": False, "handle": None}
_GPU = {"shader": None, "tex": {}, "failed": False}

SOURCES = [("EDITOR", "Editor group", "The part group last picked in the editor (Part Files & Groups)"),
           ("ACTOR", "Particle actor", "The selected particle actor's group (part-spawner), where it is placed (no "
                                       "particle actor selected: the one previewed last)"),
           ("GAME", "Game group", "A group of one of the game's particle files")]
SRC_TEXT = {"EDITOR": "editor group", "ACTOR": "particle actor", "GAME": "game group"}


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


def actor_source(o):
    """(group, kind) an actor launches: its art-name — part-spawner's group of the picked file ("game"), the
    custom group name ("custom") or the group of this .blend ("blend"); None if it has none. Read from the
    object's current values (follows every change)."""
    from .collections import actor_etype
    et = actor_etype(o) if o is not None else None
    if not et:
        return None
    from . import db as _db
    arts, defaults = _art_fields(et)
    if not arts:
        return None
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


def is_particle_actor(o):
    """An actor with an art-name group field (part-spawner), whether one is picked or not."""
    from .collections import actor_etype
    et = actor_etype(o) if o is not None else None
    return bool(et and _art_fields(et)[0])


def _actor(ctx, pv):
    """The previewed actor: the active object when it is a particle actor (even with no group: its own
    message), else the one previewed last."""
    o = getattr(ctx, "active_object", None)
    if o is not None and is_particle_actor(o):
        return o
    return bpy.data.objects.get(pv.actor) if pv.actor else None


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
            return {"error": f"{o.name}: no particle group picked"}
        grp, kind = s
        g = sc.og_part_groups.get(grp) if kind != "game" else None     # (a vanilla file's group: the game's)
        if g is not None:
            return {"label": grp, "src": f"{SRC_TEXT['ACTOR']} {o.name}", "where": o.name,
                    "rec": lambda: record_from_scene(sc, g, lib)}
        if kind == "blend":
            return {"error": f"{o.name}: no part group '{grp}' in this .blend"}
        if lib is None:
            return {"error": f"{o.name} launches the game's {grp}: Play reads the game's particles", "need_lib": True}
        if grp not in lib.groups:
            return {"error": f"{o.name}: no group '{grp}' in the game or in the .blend"}
        return {"label": grp, "src": f"{SRC_TEXT['ACTOR']} {o.name}", "where": o.name,
                "rec": lambda: record_from_lib(lib, grp)}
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
    who = ""
    if pv.source == "ACTOR":                    # (the actor and its group as they are now: follows every change)
        o = _actor(ctx, pv)
        who = (o.name, actor_source(o)) if o is not None else ""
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
    sig = (signature(rec), pv.seed)
    _PV["label"], _PV["src"] = r["label"], r["src"]
    _PV["where"] = r["where"]                  # (same group elsewhere: kept, drawn moved there)
    if sig == _PV["sig"] and _PV["sim"] is not None:
        return
    old = _PV["sim"]
    t = time.perf_counter()
    org = _origin_now(ctx, r["where"])
    sim = Sim(rec, seed=pv.seed, origin=_game_units(org))
    _PV["build_ms"] = (time.perf_counter() - t) * 1000.0
    _PV["sim"], _PV["sig"], _PV["origin"] = sim, sig, org
    _PV["gen"] += 1
    _PV["bkey"] = None
    if _PV["playing"]:
        _PV["f0"], _PV["t0"] = 0, time.perf_counter()
    elif old is not None and old.frame and old.name == sim.name:
        # paused on an edit: back to the same moment if that's quick (else frame 0)
        if old.frame * max(_PV["step_ms"], 0.05) < 120.0:
            sim.seek(old.frame)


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
        vm = rv3d.view_matrix
        right, up, fwd = vm[0][:3], vm[1][:3], (-vm[2][0], -vm[2][1], -vm[2][2])
        batches = _batches(sim, fwd, show_distortion(ctx))
        off = _origin_now(ctx, _PV["where"]) - _PV["origin"]
        blend0 = gpu.state.blend_get()
        depth0 = gpu.state.depth_test_get()
        gpu.state.depth_test_set("LESS_EQUAL")
        gpu.state.depth_mask_set(False)
        sh.bind()
        from mathutils import Matrix
        sh.uniform_float("viewProjectionMatrix", rv3d.perspective_matrix @ Matrix.Translation(off))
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
    l.row(align=True).prop(pv, "source", expand=True)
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
        _grey(b, f"At {w}, where it is placed" if w else "At the 3D cursor", "PIVOT_CURSOR" if not w else "EMPTY_AXIS")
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
            _grey(b, f"At {r['where']}, where it is placed" if r["where"] else "At the 3D cursor", "BLANK1")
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
    """'Preview particle' in a particle actor's settings."""
    s = actor_source(o)                        # (its current group, read now: follows every change)
    if not s:
        return
    grp, kind = s
    b = layout.box()
    b.label(text=f"Preview particle: {grp}", icon="PARTICLES")
    if kind == "blend" and grp not in ctx.scene.og_part_groups:
        r = b.row()
        r.alert = True
        r.label(text=f"No part group '{grp}' in this .blend", icon="ERROR")
        return
    draw_controls(b, o.name)
    sim = _PV["sim"]
    if sim is not None and _PV["where"] == o.name:
        _grey(b, f"Frame {sim.frame} ({sim.frame / 60.0:.1f} s), {sim.count} particles", "TIME")


class OG_PT_PartPreview(bpy.types.Panel):
    bl_label = "Preview"
    bl_idname = "OG_PT_part_preview"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "OpenGOAL Particles"
    bl_order = -1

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
    from . import particles as P
    if _on_edit in P.EDIT_HOOKS:
        P.EDIT_HOOKS.remove(_on_edit)
