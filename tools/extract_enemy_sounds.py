"""Extract per-animation sound effect tags for vanilla Jak 1 nav-enemies.

Reads (read-only):
  - GOAL source (deftype / defskelgroup / *-nav-enemy-info* / init methods)
  - decompiler_out raw_obj/<art-group>-ag.go (binary v4 objects; res-lump 'effect-name tags)
  - the add-on database (BankSFX + labels)
Writes nav_enemy_sounds.json next to this script.

Run:  python -I extract.py [--install DIR] [--db FILE] [--out FILE]
Standard library only.
"""
import argparse
import json
import os
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEF_INSTALL = r"C:\Users\John\Documents\JakAndDaxter\test-v0.3.5\data"
DEF_DB = (r"C:\Users\John\Documents\JakAndDaxter\Jak-1-Level-Builder-Tool"
          r"\addons\opengoal_tools\jak1_game_database.jsonc")

ROLES = ["idle", "walk", "notice", "run", "die", "turn", "victory", "taunt",
         "jump", "jump-land"]
SKIP_EXACT = {"death-default", "camera-shake"}


# --------------------------------------------------------------------------
# v4 object (.go) decoding
# --------------------------------------------------------------------------
class GoObject:
    """Data segment + symbol/type links of a v4 data object."""

    def __init__(self, path):
        d = open(path, "rb").read()
        _tt, _ln, ver, code_size = struct.unpack_from("<IIII", d, 0)
        if ver != 4:
            raise ValueError("%s: link version %d, expected 4" % (path, ver))
        co = 16
        self.code = d[co:co + code_size]
        lp = co + code_size + 12  # skip v2 header
        # section 1: pointer table (skip it; pointers are already code offsets)
        if d[lp] == 0:
            lp += 1
        else:
            fixing = False
            while True:
                while True:
                    c = d[lp]
                    lp += 1
                    if c != 0xFF:
                        break
                    if d[lp] == 0:
                        lp += 1
                        fixing = not fixing
                fixing = not fixing
                if d[lp] == 0:
                    break
            lp += 1
        # section 2: symbol / type links -> {code offset: name}
        self.syms = {}
        while d[lp]:
            r = d[lp]
            lp += 1
            if r & 0x80 == 0:
                lp -= 1
            e = d.index(b"\0", lp)
            name = d[lp:e].decode("latin1")
            lp = e + 1
            cp = co
            while True:
                tv = d[lp]
                seek = tv
                nx = lp + 1
                if seek & 3:
                    seek = (d[lp + 1] << 8) | tv
                    nx = lp + 2
                    if seek & 2:
                        seek = (d[lp + 2] << 16) | seek
                        nx = lp + 3
                        if seek & 1:
                            seek = (d[lp + 3] << 24) | seek
                            nx = lp + 4
                lp = nx
                cp += seek & 0xFFFFFFFC
                self.syms[cp - co] = name
                if d[lp] == 0:
                    break
            lp += 1

    def u32(self, o):
        return struct.unpack_from("<I", self.code, o)[0]

    def i32(self, o):
        return struct.unpack_from("<i", self.code, o)[0]

    def f32(self, o):
        return struct.unpack_from("<f", self.code, o)[0]

    def string(self, p):
        n = self.u32(p)
        return self.code[p + 4:p + 4 + n].decode("latin1")

    def type_of(self, basic):
        return self.syms.get(basic - 4)

    def read_res(self, rl):
        """res-lump basic -> list of (key, keyframe, elt-type, values)."""
        cnt = self.i32(rl)
        db = self.u32(rl + 8)
        tg = self.u32(rl + 24)
        out = []
        for i in range(cnt):
            t = tg + 16 * i
            key = self.syms.get(t, "?")
            kf = self.f32(t + 4)
            et = self.syms.get(t + 8, "?")
            do = struct.unpack_from("<H", self.code, t + 12)[0]
            ec = struct.unpack_from("<H", self.code, t + 14)[0] & 0x7FFF
            base = db + do
            if et == "symbol":
                vals = [self.syms.get(base + 4 * k, "?") for k in range(ec)]
            elif et == "float":
                vals = [self.f32(base + 4 * k) for k in range(ec)]
            elif et in ("int32", "uint32", "int16", "uint8", "int8"):
                vals = [self.i32(base + 4 * k) for k in range(ec)] if et in ("int32", "uint32") else None
            else:
                vals = None
            out.append((key, kf, et, vals))
        return out


def read_art_group(path):
    """Return list of (index, element name, type, effect tags) for an -ag.go."""
    g = GoObject(path)
    ag = None
    for off, n in g.syms.items():
        if n == "art-group" and off == 0:
            ag = 4
    if ag is None:
        raise ValueError("no art-group at start of " + path)
    length = g.i32(ag + 8)
    elts = []
    for i in range(length):
        slot = ag + 28 + 4 * i
        if slot in g.syms:  # #f
            elts.append((i, None, None, []))
            continue
        b = g.u32(slot)
        typ = g.type_of(b)
        name = g.string(g.u32(b + 4))
        tags = []
        if typ == "art-joint-anim" and (b + 12) not in g.syms:
            res = g.read_res(g.u32(b + 12))
            # joint / param are looked up by exact key-frame
            joints = {kf: v for k, kf, et, v in res if k == "effect-joint" and v}
            for k, kf, et, v in res:
                if k != "effect-name" or not v:
                    continue
                ent = {"frame": int(round(kf)), "sound": v[0]}
                if kf in joints:
                    ent["joint"] = joints[kf][0]
                tags.append(ent)
        elts.append((i, name, typ, tags))
    return elts


# --------------------------------------------------------------------------
# GOAL source scanning
# --------------------------------------------------------------------------
RE_DEFTYPE = re.compile(r"^\(deftype\s+([\w\-!?*<>]+)\s+\(([\w\-!?*<>]+)", re.M)
RE_SKEL = re.compile(r"^\(defskelgroup\s+(\*[\w\-]+\*)\s+([\w\-]+)", re.M)
RE_INFO = re.compile(r"^\(define\s+(\*[\w\-]+\*)\s*\n?\s*\(new\s+'static\s*\n?\s*'nav-enemy-info(.*?)(?=^\S)",
                     re.M | re.S)
RE_BLOCK = re.compile(r"^\((?:defmethod\s+[\w\-!?*<>]+\s+\(\((?:this|obj)\s+([\w\-]+)\)"
                      r"|defbehavior\s+[\w\-!?*<>]+\s+([\w\-]+)\s)", re.M)
RE_INITSK = re.compile(r"\(initialize-skeleton\s+(?:this|self|obj)\s+(\*[\w\-]+\*)")
RE_INITDF = re.compile(r"\(init-defaults!\s+(?:this|self|obj)\s+(\*[\w\-]+\*)")


def scan_source(src_root):
    parents, skel, infos, inits = {}, {}, {}, {}
    for dp, _dn, fns in os.walk(src_root):
        for fn in fns:
            if not fn.endswith(".gc"):
                continue
            txt = open(os.path.join(dp, fn), encoding="utf-8", errors="replace").read()
            for m in RE_DEFTYPE.finditer(txt):
                parents.setdefault(m.group(1), m.group(2))
            for m in RE_SKEL.finditer(txt):
                skel[m.group(1)] = m.group(2)
            for m in RE_INFO.finditer(txt):
                fields = dict((k, int(v)) for k, v in
                              re.findall(r":([\w\-]+)-anim\s+(-?\d+)", m.group(2)))
                infos[m.group(1)] = fields
            heads = list(RE_BLOCK.finditer(txt))
            for i, m in enumerate(heads):
                typ = m.group(1) or m.group(2)
                end = heads[i + 1].start() if i + 1 < len(heads) else len(txt)
                body = txt[m.end():end]
                nxt = re.search(r"^\(def", body, re.M)
                if nxt:
                    body = body[:nxt.start()]
                sk = RE_INITSK.findall(body)
                df = RE_INITDF.findall(body)
                if sk or df:
                    e = inits.setdefault(typ, {"sg": [], "info": []})
                    e["sg"] += [s for s in sk if s not in e["sg"]]
                    e["info"] += [s for s in df if s not in e["info"]]
    return parents, skel, infos, inits


def is_nav_enemy(t, parents):
    seen = set()
    while t in parents and t not in seen:
        seen.add(t)
        t = parents[t]
        if t == "nav-enemy":
            return True
    return False


def resolve(t, parents, inits, key):
    seen = set()
    while t and t not in seen:
        seen.add(t)
        if t in inits and inits[t][key]:
            return inits[t][key]
        t = parents.get(t)
    return []


# --------------------------------------------------------------------------
# database (jsonc)
# --------------------------------------------------------------------------
def load_jsonc(path):
    s = open(path, encoding="utf-8").read()
    out, i, n, in_str = [], 0, len(s), False
    while i < n:
        c = s[i]
        if in_str:
            out.append(c)
            if c == "\\":
                out.append(s[i + 1])
                i += 1
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
            out.append(c)
        elif s.startswith("//", i):
            while i < n and s[i] != "\n":
                i += 1
            continue
        elif s.startswith("/*", i):
            i = s.index("*/", i) + 2
            continue
        else:
            out.append(c)
        i += 1
    txt = re.sub(r",(\s*[}\]])", r"\1", "".join(out))
    return json.loads(txt)


def collect_labels(db):
    labels = {}

    def walk(o):
        if isinstance(o, dict):
            if isinstance(o.get("etype"), str) and isinstance(o.get("label"), str):
                labels.setdefault(o["etype"], o["label"])
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(db)
    return labels


# --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--install", default=DEF_INSTALL)
    ap.add_argument("--db", default=DEF_DB)
    ap.add_argument("--out", default=os.path.join(HERE, "nav_enemy_sounds.json"))
    a = ap.parse_args()

    src = os.path.join(a.install, "goal_src", "jak1")
    raw = os.path.join(a.install, "decompiler_out", "jak1", "raw_obj")
    parents, skel, infos, inits = scan_source(src)
    db = load_jsonc(a.db)
    bank_sfx = db.get("BankSFX", {})
    sound_banks = {}
    for bank, names in bank_sfx.items():
        for nm in names:
            sound_banks.setdefault(nm, []).append(bank)
    labels = collect_labels(db)

    enemies = sorted(t for t in parents if is_nav_enemy(t, parents))
    result, skipped = {}, {}
    for t in enemies:
        sgs = resolve(t, parents, inits, "sg")
        nfo = resolve(t, parents, inits, "info")
        if not sgs or not nfo:
            skipped[t] = "no initialize-skeleton / init-defaults! found (abstract base?)"
            continue
        sg = sgs[0]
        # prefer *<type>-nav-enemy-info*, else first used
        info_name = next((i for i in nfo if i == "*%s-nav-enemy-info*" % t), nfo[0])
        if sg not in skel:
            skipped[t] = "skelgroup %s not found" % sg
            continue
        ag_name = skel[sg]
        ag_path = os.path.join(raw, ag_name + "-ag.go")
        if not os.path.exists(ag_path):
            skipped[t] = "art group file missing: " + ag_path
            continue
        if info_name not in infos:
            skipped[t] = "nav-enemy-info %s not parsed" % info_name
            continue
        elts = read_art_group(ag_path)
        by_idx = {i: (n, ty, tags) for i, n, ty, tags in elts}

        def split(tags):
            plain, material = [], []
            for e in tags:
                s = e["sound"]
                if s in SKIP_EXACT or s.startswith("group-"):
                    continue
                (material if s.startswith("effect-") else plain).append(e)
            return plain, material

        roles, role_anims, mat_roles = {}, {}, {}
        info = infos[info_name]
        for r in ROLES:
            idx = info.get(r)
            if idx is None or idx < 0 or idx not in by_idx or by_idx[idx][1] != "art-joint-anim":
                continue
            name, _ty, tags = by_idx[idx]
            plain, material = split(tags)
            roles[r] = plain
            role_anims[r] = name
            if material:
                mat_roles[r] = material
        anims = {}
        for i, n, ty, tags in elts:
            if ty == "art-joint-anim":
                plain, material = split(tags)
                if plain or material:
                    anims[n] = plain + material
        all_sounds = sorted({e["sound"] for v in anims.values() for e in v
                             if not e["sound"].startswith("effect-")})
        banks, missing, per_sound = set(), [], {}
        for s in all_sounds:
            b = sound_banks.get(s)
            if not b:
                missing.append(s)
                continue
            per_sound[s] = b
            banks.update(["common"] if "common" in b else b)
        entry = {
            "label": labels.get(t, t),
            "parent": parents.get(t),
            "art_group": ag_name,
            "nav_enemy_info": info_name,
            "role_anims": role_anims,
            "roles": roles,
        }
        if mat_roles:
            entry["material_effects"] = mat_roles
        entry["anims"] = anims
        entry["banks"] = sorted(banks, key=lambda x: (x != "common", x))
        entry["sound_banks"] = per_sound
        entry["sounds_not_in_any_bank"] = missing
        if len(nfo) > 1:
            entry["other_nav_enemy_infos"] = [i for i in nfo if i != info_name]
        result[t] = entry

    with open(a.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(result, f, indent=2)
        f.write("\n")
    print("wrote %d enemies -> %s" % (len(result), a.out))
    for t, why in skipped.items():
        print("skipped %s: %s" % (t, why))


if __name__ == "__main__":
    sys.exit(main())
