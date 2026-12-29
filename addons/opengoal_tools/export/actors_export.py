"""Custom actors (OpenGOAL Actors tab) -> the files OpenGOAL's build-actor reads.

export_actor: the actor's Model + Collision objects as custom_assets/jak1/models/custom_levels/
<name>.glb (glTF: +Y up, metres, skin, one animation per included action in the list's order,
custom properties for the collision settings, the active colour attribute), then a
(build-actor "<name>" [:gen-mesh #t] [:texture-bucket N: its render bucket, custom_actors.render_bucket]) line in game.gp. Only written when it changed.
On an OpenGOAL with the bone shift (0.3.6 until the upstream fix ef0f1af / 0.4.0: custom_actors.bone_fix_on,
versions.bone_shift_bug) the glb gets the bone shift counter-fix:
an end joint under the skin's last joint (still channels in every animation) and +1 on
every vertex's bone indices (checked in game: without the end joint the last bone breaks).
A level that places an actor (ACTOR_<name>_ ...) lists it in custom_models and bundles
<name>-ag.go (level_models / level_ags).
"""
from __future__ import annotations

import json
import os
import struct
import tempfile

import bpy

from .paths import _data, _game_gp, log
from .fileio import patch, rewrite

MODEL_DIR = ("custom_assets", "jak1", "models", "custom_levels")
_TAG = "; og-level-tools custom-actor"


# ── glb (binary glTF) editing ──────────────────────────────────────────────

class GlbError(ValueError):
    """A glb the exporter wrote that can't be used (not a glb / no binary chunk: no geometry)."""


def _has_bin(data):
    """The glb has its binary chunk (Blender's exporter leaves it out when it exported no mesh / animation)."""
    if len(data) < 20 or data[:4] != b"glTF":
        return False
    boff = 20 + struct.unpack_from("<I", data, 12)[0]
    return len(data) >= boff + 8 and struct.unpack_from("<I", data, boff + 4)[0] == 0x004E4942


def _chunks(data):
    if len(data) < 20 or data[:4] != b"glTF":
        raise GlbError(f"not a glb file ({len(data)} bytes)")
    jlen = struct.unpack_from("<I", data, 12)[0]
    js = json.loads(data[20:20 + jlen])
    boff = 20 + jlen
    if not _has_bin(data):
        raise GlbError("the glb has no binary chunk (no geometry)")
    blen = struct.unpack_from("<I", data, boff)[0]
    return js, bytearray(data[boff + 8:boff + 8 + blen])


def _pack(js, binb):
    j = json.dumps(js, separators=(",", ":")).encode()
    j += b" " * (-len(j) % 4)
    binb = bytes(binb) + b"\0" * (-len(binb) % 4)
    js_total = 12 + 8 + len(j) + 8 + len(binb)
    return (struct.pack("<III", 0x46546C67, 2, js_total) + struct.pack("<II", len(j), 0x4E4F534A) + j
            + struct.pack("<II", len(binb), 0x004E4942) + binb)


def anim_name(action_name):
    """An action's animation name in the art group (<actor>-<this>-ja)."""
    from ..custom_actors import clean
    return clean(action_name) or "anim"


def order_animations(js, names):
    """Keep only the named animations, in that order, named like the art group's elements; only their
    channels on skin joints (build-actor stops on any other: "invalid map<K, T> key"). Returns the names
    of the other nodes that were animated."""
    anims = js.get("animations") or []
    by = {a.get("name"): a for a in anims}
    js["animations"] = [by[n] for n in names if n in by]
    joints = set((js.get("skins") or [{}])[0].get("joints", []))
    dropped = set()
    for a in js["animations"]:
        a["name"] = anim_name(a["name"])
        keep = [c for c in a.get("channels", []) if c.get("target", {}).get("node") in joints]
        dropped |= {js["nodes"][c["target"]["node"]].get("name", "?") for c in a.get("channels", [])
                    if c not in keep and "node" in c.get("target", {})}
        a["channels"] = keep
    js["animations"] = [a for a in js["animations"] if a["channels"]]
    if not js["animations"]:
        js.pop("animations", None)
    return sorted(dropped)


def bone_fix(js, binb):
    """The bone shift counter-fix (0.3.6 to 0.4.0, see the module notes)."""
    skins = js.get("skins") or []
    if not skins:
        return
    skin = skins[0]
    last = skin["joints"][-1]
    js["nodes"].append({"name": "og-end-joint"})
    end = len(js["nodes"]) - 1
    js["nodes"][last].setdefault("children", []).append(end)
    skin["joints"].append(end)
    if "inverseBindMatrices" in skin:
        acc = js["accessors"][skin["inverseBindMatrices"]]
        bv = js["bufferViews"][acc["bufferView"]]
        start = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
        old = bytes(binb[start:start + 64 * acc["count"]])
        binb += b"\0" * (-len(binb) % 4)
        off = len(binb)
        binb += old + struct.pack("<16f", 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)
        js["bufferViews"].append({"buffer": 0, "byteOffset": off, "byteLength": len(old) + 64})
        acc["bufferView"] = len(js["bufferViews"]) - 1
        acc.pop("byteOffset", None)
        acc["count"] += 1
    for anim in js.get("animations", []):
        if not anim.get("samplers"):
            continue
        inp = anim["samplers"][0]["input"]
        n = js["accessors"][inp]["count"]
        for path, vals, typ in (("translation", (0.0, 0.0, 0.0), "VEC3"), ("rotation", (0.0, 0.0, 0.0, 1.0), "VEC4"),
                                ("scale", (1.0, 1.0, 1.0), "VEC3")):
            binb += b"\0" * (-len(binb) % 4)
            off = len(binb)
            binb += struct.pack(f"<{len(vals) * n}f", *(vals * n))
            js["bufferViews"].append({"buffer": 0, "byteOffset": off, "byteLength": 4 * len(vals) * n})
            js["accessors"].append({"bufferView": len(js["bufferViews"]) - 1, "componentType": 5126, "count": n,
                                    "type": typ})
            anim["samplers"].append({"input": inp, "output": len(js["accessors"]) - 1, "interpolation": "LINEAR"})
            anim["channels"].append({"sampler": len(anim["samplers"]) - 1, "target": {"node": end, "path": path}})
    done = set()
    for mesh in js.get("meshes", []):
        for p in mesh["primitives"]:
            ai = p["attributes"].get("JOINTS_0")
            if ai is None or ai in done:
                continue
            done.add(ai)
            acc = js["accessors"][ai]
            bv = js["bufferViews"][acc["bufferView"]]
            size, fmt = {5121: (1, "B"), 5123: (2, "H")}[acc["componentType"]]
            start = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
            stride = bv.get("byteStride", 4 * size)
            for k in range(acc["count"]):
                for c in range(4):
                    o = start + k * stride + c * size
                    struct.pack_into("<" + fmt, binb, o, struct.unpack_from("<" + fmt, binb, o)[0] + 1)


def _mat(node):
    from mathutils import Matrix, Quaternion
    if "matrix" in node:
        m = node["matrix"]
        return Matrix([[m[c * 4 + r] for c in range(4)] for r in range(4)])    # glTF: column-major
    t = node.get("translation", (0, 0, 0))
    q = node.get("rotation", (0, 0, 0, 1))
    s = node.get("scale", (1, 1, 1))
    return (Matrix.Translation(t) @ Quaternion((q[3], q[0], q[1], q[2])).to_matrix().to_4x4()
            @ Matrix.Diagonal((s[0], s[1], s[2], 1.0)))


def _dfs(js):
    """Node indices in build-actor's order (depth first from the scene's roots)."""
    out = []

    def walk(i):
        out.append(i)
        for c in js["nodes"][i].get("children", []):
            walk(c)
    for sc_ in js.get("scenes", []):
        for i in sc_.get("nodes", []):
            walk(i)
    return out


def _skin_ibms(js, binb):
    """({bone name: skin index}, [inverse bind matrices]) of the first skin."""
    from mathutils import Matrix
    skin = (js.get("skins") or [None])[0]
    ibm = []
    if skin and "inverseBindMatrices" in skin:
        acc = js["accessors"][skin["inverseBindMatrices"]]
        bv = js["bufferViews"][acc["bufferView"]]
        st = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
        for k in range(acc["count"]):
            f = struct.unpack_from("<16f", binb, st + 64 * k)
            ibm.append(Matrix([[f[c * 4 + r] for c in range(4)] for r in range(4)]))
    joint_of = {js["nodes"][j].get("name"): s for s, j in enumerate(skin["joints"])} if skin else {}
    return joint_of, ibm


def bone_collision(js, binb, coll_bones):
    """Collision meshes that follow a bone: moved into that bone's rest space (its inverse bind
    matrix), so the game can carry them on the joint. Returns [(mesh name, joint index)] (node-list:
    0 = the actor, a skin's bone s = s + 2), in build-actor's order (its mesh ids)."""
    nodes = js["nodes"]
    parent = {c: i for i, n in enumerate(nodes) for c in n.get("children", [])}

    def world(i):
        m = _mat(nodes[i])
        while i in parent:
            i = parent[i]
            m = _mat(nodes[i]) @ m
        return m
    joint_of, ibm = _skin_ibms(js, binb)
    out = []
    for i in _dfs(js):
        n = nodes[i]
        if "mesh" not in n or n.get("name") not in coll_bones:
            continue
        b = coll_bones[n["name"]]
        s = joint_of.get(b) if b else None
        if s is None or s >= len(ibm):
            out.append((n["name"], 0))
            continue
        new_world = ibm[s] @ world(i)
        local = (world(parent[i]).inverted() @ new_world) if i in parent else new_world
        for k in ("translation", "rotation", "scale"):
            n.pop(k, None)
        n["matrix"] = [local[r][c] for c in range(4) for r in range(4)]
        out.append((n["name"], s + 2))
    return out


def unnest_from_joints(js):
    """Objects parented to a bone come out as children of its joint node; build-actor wants only joints
    under joints (else "invalid map<K, T> key"): such nodes move to the scene's roots, same world place.
    Returns their names."""
    nodes = js["nodes"]
    joints = set((js.get("skins") or [{}])[0].get("joints", []))
    parent = {c: i for i, n in enumerate(nodes) for c in n.get("children", [])}

    def world(i):
        m = _mat(nodes[i])
        while i in parent:
            i = parent[i]
            m = _mat(nodes[i]) @ m
        return m
    moved = []
    for j in sorted(joints):
        for c in list(nodes[j].get("children", [])):
            if c in joints:
                continue
            w = world(c)
            nodes[j]["children"].remove(c)
            if not nodes[j]["children"]:
                del nodes[j]["children"]
            del parent[c]
            for k in ("translation", "rotation", "scale"):
                nodes[c].pop(k, None)
            nodes[c]["matrix"] = [w[r][cc] for cc in range(4) for r in range(4)]
            js["scenes"][js.get("scene", 0)]["nodes"].append(c)
            moved.append(nodes[c].get("name", "?"))
    return moved


def sphere_joints(js, binb, spheres):
    """[(bone, centre in glTF space)] -> [(joint index, centre in that joint's rest space)]."""
    from mathutils import Vector
    joint_of, ibm = _skin_ibms(js, binb)
    out = []
    for b, c in spheres:
        s = joint_of.get(b) if b else None
        if s is None or s >= len(ibm):
            out.append((0, tuple(c)))
        else:
            out.append((s + 2, tuple(ibm[s] @ Vector(c))))
    return out


def even_collision_tris(js, binb, names):
    """build-actor writes a collide mesh's triangles (8 bytes each) right before its vertices, which the
    game reads 16-byte aligned: an odd triangle count misaligns them and the game asserts (crash in
    lqc2 when Jak comes close). A collision mesh with an odd count gets its last triangle repeated."""
    fixed = []
    for n in js["nodes"]:
        if n.get("name") not in names or "mesh" not in n:
            continue
        prims = js["meshes"][n["mesh"]]["primitives"]
        tris = sum(js["accessors"][p["indices"]]["count"] // 3 for p in prims if "indices" in p)
        if tris % 2 == 0 or not prims or "indices" not in prims[-1]:
            continue
        acc = js["accessors"][prims[-1]["indices"]]
        bv = js["bufferViews"][acc["bufferView"]]
        size, fmt = {5121: (1, "B"), 5123: (2, "H"), 5125: (4, "I")}[acc["componentType"]]
        st = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
        idx = list(struct.unpack_from(f"<{acc['count']}{fmt}", binb, st))
        idx += idx[-3:]
        binb += b"\0" * (-len(binb) % 4)
        off = len(binb)
        binb += struct.pack(f"<{len(idx)}{fmt}", *idx)
        js["bufferViews"].append({"buffer": 0, "byteOffset": off, "byteLength": size * len(idx)})
        acc["bufferView"] = len(js["bufferViews"]) - 1
        acc.pop("byteOffset", None)
        acc["count"] = len(idx)
        fixed.append(n["name"])
    return fixed


# the custom properties build-actor reads (on nodes and materials: MercExtract / gltf_mesh_extract)
EXTRA_KEYS = ("set_invisible", "set_collision", "ignore", "collide_material", "collide_event", "nolineofsight",
              "noedge", "collide_mode", "nocamera", "noentity")


def gather_extras(objs):
    """({object name: extras}, {material name: extras}) of the keys build-actor reads. The glTF exporter's
    own extras are off: they'd also write the whole scene's add-on data (huge, and deep enough to crash)."""
    def read(idd):
        out = {}
        keys = set(idd.keys())
        rna = idd.bl_rna.properties
        for k in EXTRA_KEYS:
            if k in keys:                                 # a plain custom property (our marks)
                v = idd.get(k)
            elif k in rna:                                # the add-on's registered collision settings
                v = getattr(idd, k)
                if rna[k].type == "ENUM":
                    v = rna[k].enum_items[v].value if v in rna[k].enum_items else 0
            else:
                continue
            if isinstance(v, (bool, int, float)):
                out[k] = int(v)
        return out
    nodes, mats = {}, {}
    for o in objs:
        if o.type != "MESH":
            continue
        e = read(o)
        if e:
            nodes[o.name] = e
        for m in o.data.materials:
            if m is not None and m.name not in mats:
                me = read(m)
                if me:
                    mats[m.name] = me
    return nodes, mats


def apply_extras(js, extras):
    nodes, mats = extras
    for n in js.get("nodes", []):
        if n.get("name") in nodes:
            n["extras"] = nodes[n["name"]]
    for m in js.get("materials", []):
        if m.get("name") in mats:
            m["extras"] = mats[m["name"]]


def _missing_geometry(data, expect):
    """Why the exporter's glb lacks geometry ('' when it has every mesh of expect, the object names)."""
    if data is None:
        return "no file written"
    if not _has_bin(data):
        return ("its glb has no binary data (no mesh, skin or animation: the objects weren't exported"
                + (f"; expected {', '.join(expect[:3])}" if expect else "") + ")")
    try:
        js = json.loads(data[20:20 + struct.unpack_from("<I", data, 12)[0]])
    except ValueError as e:
        return f"its glb is unreadable ({e})"
    got = {n.get("name") for n in js.get("nodes", []) if "mesh" in n}
    miss = [n for n in expect if n not in got]
    return f"the mesh '{miss[0]}' is missing from its glb" if miss else ""


def post_process(data, anim_names, fix, coll_bones=None, spheres=None, extras=None):
    """Returns (glb bytes, [(collision mesh, joint)] in build-actor's order, [(sphere joint, centre)])."""
    js, binb = _chunks(data)
    if extras is not None:
        apply_extras(js, extras)
    dropped = order_animations(js, anim_names)
    unnest_from_joints(js)
    if dropped:
        log(f"[custom actor] left out the animation of {', '.join(dropped)}: only bones can be animated")
    joints = bone_collision(js, binb, coll_bones) if coll_bones else []
    if coll_bones:
        evened = even_collision_tris(js, binb, set(coll_bones))
        if evened:
            log(f"[custom actor] collision {', '.join(evened)}: odd triangle count, one repeated (build-actor alignment)")
    sj = sphere_joints(js, binb, spheres) if spheres else []
    if fix:
        bone_fix(js, binb)
    js["buffers"][0]["byteLength"] = len(binb) + (-len(binb) % 4)
    return _pack(js, binb), joints, sj


# ── export ─────────────────────────────────────────────────────────────────

def glb_path(name):
    return _data().joinpath(*MODEL_DIR) / f"{name}.glb"


def _layer_paths(vl, objs):
    """The view layer's layer collections on the way to each collection holding one of objs (their parents too:
    a parent's Disable in Viewports / Disable Selection applies to its children)."""
    names = {o.name for o in objs}
    out = []

    def walk(lc, path):
        path = path + [lc]
        if any(o.name in names for o in lc.collection.objects):
            out.extend(x for x in path if x not in out)
        for ch in lc.children:
            if not ch.exclude:
                walk(ch, path)
    walk(vl.layer_collection, [])
    return out


def _make_selectable(vl, objs):
    """The exporter's use_selection only takes selectable objects: an object / collection disabled in viewports
    (monitor icon) or with selection disabled (arrow icon), or a hidden collection (eye), wasn't exported (Kuitar:
    a glb with no geometry). Those flags off for the export; returns the restore steps."""
    undo = []

    def off(owner, attr):
        if getattr(owner, attr, False):
            setattr(owner, attr, False)
            undo.append(lambda owner=owner, attr=attr: setattr(owner, attr, True))
    for lc in _layer_paths(vl, objs):
        off(lc, "hide_viewport")
        if lc.collection != vl.layer_collection.collection:       # (the scene collection has none)
            off(lc.collection, "hide_viewport")
            off(lc.collection, "hide_select")
    for o in objs:
        off(o, "hide_viewport")
        off(o, "hide_select")
    return undo


def _export_glb(scene, objs, path):
    """Blender's glTF exporter on just these objects (selection, hide / select flags restored after).
    Returns the names of the objects that couldn't be selected (not exported)."""
    vl = bpy.context.view_layer
    sel = [o for o in bpy.context.selected_objects]
    act = vl.objects.active
    mode = act.mode if act is not None else "OBJECT"
    if mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")             # (edits in Edit Mode reach the mesh)
    flags = []
    try:
        for o in sel:
            o.select_set(False)
        flags = _make_selectable(vl, objs)
        if flags:
            vl.update()
        for o in objs:
            o.hide_set(False)
            o.select_set(True)
        unselected = [o.name for o in objs if not o.select_get()]
        if unselected:
            return unselected
        vl.objects.active = objs[0]
        bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", use_selection=True, export_yup=True,
                                  export_apply=scene.og_ca_settings.apply_modifiers,   # (the skin's Armature one isn't)
                                  export_skins=True, export_animations=True,
                                  export_animation_mode="NLA_TRACKS", export_extras=False,
                                  export_vertex_color="ACTIVE", export_cameras=False, export_lights=False)
        return []
    finally:
        for o in objs:
            o.select_set(False)
        for step in reversed(flags):
            step()
        for o in sel:
            if o.name in vl.objects:
                o.select_set(True)
        vl.objects.active = act
        if mode != "OBJECT" and act is not None:
            bpy.ops.object.mode_set(mode=mode)


def export_actor(scene, a, glb_only=False):
    """Write the actor's glb + build line (glb_only: just the glb). Returns an error text, or ''.
    Everything it changes on the scene for the export (tweak mode, solo, origin shift, bone parents,
    collision marks, a camera stub) is put back, also when something fails.
    With variants: a glb + build line per variant (<name>-<variant>), each marked exported; the code once."""
    from .. import custom_actors as CA
    if CA.uses_variants(a) and not CA.is_view(a):
        red = [t for t, r in CA.checks(scene, a) if r]
        if red:
            return red[0]
        CA.sync_anims(a)
        done = []
        for va in CA.variant_views(a):
            e = _export_one(scene, va, glb_only, checked=True)
            if e:
                return f"variant '{va.variant.name}': {e}"
            done.append(CA.art_name(va))
            bpy.context.view_layer.update()           # (its own edits don't mark it changed)
            va.needs_export = False
            CA._DIRTY.discard((scene.name, CA.art_name(va)))
            va.export_sig = CA.export_inputs(va)
        _drop_old_art(a, done)
        if not glb_only:
            write_always(scene, a)
        return ""
    err = _export_one(scene, a, glb_only)
    if not err and not CA.is_view(a):
        _drop_old_art(a, CA.art_names(a) if a.template == "cell" else [CA.clean(a.name)])
    return err


def _drop_old_art(a, now):
    """The build lines of art groups this actor exported before and no longer does (variants added / renamed /
    removed, Use variants switched); their glb files stay."""
    plain = [_clean(a.name)]
    # (nothing stored: an actor only ever exported under its own name)
    before = [x for x in (a.get("og_ca_art") or plain) if isinstance(x, str)]
    stale = [x for x in before if x not in now]
    if stale and rewrite(_game_gp(), lambda t: "".join(
            l for l in t.splitlines(True) if not (_TAG in l and any(f'(build-actor "{x}"' in l for x in stale)))):
        log(f"[custom actor] removed the build lines of {', '.join(stale)} (no longer exported)")
    if before != list(now) and ("og_ca_art" in a or list(now) != plain):
        a["og_ca_art"] = list(now)


def _clean(s):
    from ..custom_actors import clean
    return clean(s)


def _export_one(scene, a, glb_only=False, checked=False):
    """One art group's glb + build line (the actor, or a variant's view)."""
    from .. import custom_actors as CA
    name = CA.art_name(a)
    red = [] if checked else [t for t, r in CA.checks(scene, a) if r]
    if red:
        return red[0]
    if not (_data() / "goal_src" / "jak1").is_dir():
        # (no / a wrong data folder: the glb went into a stray data/ tree next to Blender's working folder)
        return f"No OpenGOAL data folder at {_data()}: set the install in the add-on's preferences"
    objs = CA.model_objects(a) + CA.used_meshes(a)
    if a.armature is not None and a.armature not in objs:
        objs.append(a.armature)
    objs = [o for o in objs if o.type in ("MESH", "ARMATURE")]
    if not objs:
        return "nothing to export"
    vl = bpy.context.view_layer
    hidden = [o.name for o in objs if o.name not in vl.objects]
    if hidden:
        return f"'{hidden[0]}' is in a collection excluded from the view layer: include it to export"
    gone = [o.name for o in objs if o.name not in scene.objects]
    if gone:
        return f"'{gone[0]}' is not in the scene '{scene.name}': link it to export"
    if a.template not in ("camera", "cell") and not any(o.type == "MESH" and o.data and len(o.data.polygons)
                                                        for o in objs):
        return "no mesh with faces in the Model collection: nothing to export"
    if not CA.is_view(a):                                 # (a variant's: the actor's list, synced once)
        CA.sync_anims(a)
    anims = CA.export_tracks(a)
    ad = a.armature.animation_data if a.armature is not None else None
    undo = []                                             # restore steps, run in reverse
    data = None
    expect = []                                           # the meshes with faces the glb must have
    try:
        if ad is not None and ad.use_tweak_mode:          # (the exporter wants the tracks as they are)
            ad.use_tweak_mode = False
            undo.append(lambda: setattr(ad, "use_tweak_mode", True))
        if not glb_only:
            a.anim_reach = CA.measure_anim_reach(scene, a)    # (bounds: where the bones go)
        solo = [t for t in (ad.nla_tracks if ad else ()) if t.is_solo]
        for t in solo:                                    # (Play solos one: every track exports)
            t.is_solo = False
        undo.append(lambda: [setattr(t, "is_solo", True) for t in solo])
        shown = [(o, o.hide_get()) for o in objs]
        undo.append(lambda: [o.hide_set(h) for o, h in shown if o.name in vl.objects])
        gen_mesh = uses_mesh_collision(a)
        marks = _collision_marks(a) if gen_mesh else []
        undo.append(lambda: _unmark(marks))               # the user's own settings back
        stub = _camera_stub(scene, a, objs)
        if stub is not None:
            objs.append(stub)

            def _drop_stub(stub=stub):
                me = stub.data
                bpy.data.objects.remove(stub)
                bpy.data.meshes.remove(me)
            undo.append(_drop_stub)
        # Export origin: the chosen point moved to the scene's origin for the export (then put back)
        p0 = CA.origin_point(a)
        sig = CA.collision_signature(a)
        # spheres: centre relative to the origin, in glTF axes (x, z, -y)
        sph = []
        for o in CA.used_spheres(a):
            c = CA.rest_world(o).translation - p0
            sph.append((o, CA.collision_bone(o), (c.x, c.z, -c.y), CA.sphere_radius(o)))
        # the main sphere: last in the list (same bone handling), taken out after
        mo = CA.main_sphere_object(a) if a.main_mode == "MANUAL" else None
        if mo is not None:
            c = CA.rest_world(mo).translation - p0
            main = (mo, CA.collision_bone(mo), (c.x, c.z, -c.y), CA.sphere_radius(mo))
        else:
            mb = a.main_bone if a.armature is not None and a.main_bone in a.armature.data.bones else ""
            c = (a.armature.matrix_world @ a.armature.data.bones[mb].head_local - p0) if mb else None
            main = (None, mb, (c.x, c.z, -c.y) if c is not None else (0.0, 0.0, 0.0),
                    CA.auto_bounds(a, a.main_mode == "AUTO_ANIM"))
        sph.append(main)
        coll_bones = {o.name: CA.collision_bone(o) for o in CA.used_meshes(a)} if gen_mesh else None
        # collision meshes parented to a bone: out of the skeleton for the export, same place (their bone
        # is coll_bones'; the glTF exporter would nest them in the joints, which build-actor refuses)
        reparent = []
        undo.append(lambda: [(setattr(o, "parent", par), setattr(o, "parent_type", "BONE"),
                              setattr(o, "parent_bone", bone), setattr(o, "matrix_world", mw))
                             for o, par, bone, mw in reparent])
        for o in CA.used_meshes(a):
            if o.parent_type == "BONE" and o.parent is not None:
                reparent.append((o, o.parent, o.parent_bone, o.matrix_world.copy()))
                mw_ = CA.rest_world(o)                    # where it is with the skeleton at rest
                o.parent = None
                o.parent_type = "OBJECT"
                o.matrix_world = mw_
        tops = [o for o in objs if o.parent is None or o.parent not in objs]
        moved = []
        def _move_back():
            for o in moved:
                o.matrix_world.translation += p0
        undo.append(_move_back)
        for o in tops:
            o.matrix_world.translation -= p0
            moved.append(o)
        vl.update()
        extras = gather_extras(objs)                      # (after the collision marks)
        fd, tmp = tempfile.mkstemp(suffix=".glb")
        os.close(fd)
        try:
            expect = [o.name for o in objs if o.type == "MESH" and o.data and len(o.data.polygons)]
            unselected = _export_glb(scene, objs, tmp)
            if unselected:
                return (f"'{unselected[0]}' can't be selected (a locked / linked object, or local view?): "
                        "Blender's glTF exporter only exports selected objects")
            data = open(tmp, "rb").read()
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
    finally:
        for step in reversed(undo):
            try:
                step()
            except Exception as e:                        # keep restoring the rest
                log(f"[custom actor] restore step failed: {e}")
        vl.update()
    why = _missing_geometry(data, expect)
    if why:
        return f"Blender's glTF exporter wrote no geometry for {name}: {why}; see Blender's console (Window > Toggle System Console)"
    if a.template == "cell":                              # the one rig: the parent's joints only (root, camera)
        from .. import cell as _cell
        data, why = _cell.parent_glb(data)
        if why:
            return f"{name}: {why}"
    data, joints, sj = post_process(data, anims, CA.bone_fix_on(scene), coll_bones,
                                    [(b, c) for _o, b, c, _r in sph], extras)
    # a Cell animation's parent animations: <name>-<name>-<anim> (the cell's: fuel-cell-<name>-<anim>, cell.py)
    pre = f"{name}-{name}-" if a.template == "cell" else ""
    if pre:
        from .. import cell as _cell
        data = _cell.rename_glb_animations(data, pre)
    js_out, _bb = _chunks(data)
    got = [x.get("name") for x in js_out.get("animations", [])]
    want = [pre + anim_name(t) for t in anims]
    if got != want:                                       # the code's animation indices follow `want`
        missing = [w for w in want if w not in got]
        return (f"animation(s) {', '.join(missing) or '(order)'} not exported (a muted or empty NLA track, "
                "or keys only on non-bones): fix or untick them")
    (_mo, _mb, _mc, main_r), (main_j, main_c) = sph.pop(), sj.pop()
    main = [main_j] + [round(v, 4) for v in main_c] + [round(main_r, 4)]
    prims = []
    for i, (mname, j) in enumerate(joints):
        o = bpy.data.objects.get(mname)
        prims.append(_prim("mesh", o, j, mesh=i))
    for (o, _b, _c, r), (j, c) in zip(sph, sj):
        prims.append(_prim("sphere", o, j, sphere=[round(v, 4) for v in c] + [round(r, 4)]))
    p = glb_path(name)
    if not (p.exists() and p.read_bytes() == data):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        log(f"[custom actor] wrote {p.name} ({len(data)} bytes, {len(anims)} animation(s))")
    if not glb_only or not _registered(name):
        # (GLB Only still adds a missing build line: a new actor builds either way)
        skin = (js_out.get("skins") or [{}])[0]
        bones = {js_out["nodes"][j].get("name"): s for s, j in enumerate(skin.get("joints", []))}
        a.coll_data = json.dumps({"sig": sig, "prims": prims, "bones": bones, "main": main})
        register(name, gen_mesh=gen_mesh, bucket=CA.render_bucket(a))
    if a.template == "cell":                              # its second art group: the cell's animations
        from .. import cell as _cell
        err = _cell.export_cell(scene, a, glb_only)
        if err:
            return err
    if not glb_only and not CA.is_view(a):                # (variants: the actor's code once, after them)
        write_always(scene, a)
    return ""


def _registered(name):
    gp = _game_gp()
    return gp.exists() and f'(build-actor "{name}"' in gp.read_text(encoding="utf-8", errors="surrogateescape")


def _prim(kind, o, joint, **kw):
    d = {"kind": kind, "name": o.name if o else "", "joint": joint,
         "solid": getattr(o, "og_ca_solid", "SOLID"), "touch": getattr(o, "og_ca_touch", "NONE"),
         "attack": getattr(o, "og_ca_attack", "NONE")}
    d.update(kw)
    return d


def _camera_stub(scene, a, objs):
    """A camera with no skinned mesh: a 1 mm triangle on the camera bone, so the exporter writes the
    skin (the joints build-actor reads). It sits in the lens, inside the near clip: never seen."""
    from mathutils import Vector
    from .. import custom_actors as CA
    arm = a.armature
    if a.template not in ("camera", "cell") or arm is None or not len(arm.data.bones):
        return None
    if a.template == "camera" and CA.CAM_BONE not in arm.data.bones:
        return None
    if any(o.type == "MESH" and any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers) for o in objs):
        return None
    # (a Cell animation's rig: on its camera bone, else its root: the parent glb's joints)
    if CA.CAM_BONE in arm.data.bones:
        bone = CA.CAM_BONE
    elif a.template == "cell" and "root" in arm.data.bones:
        bone = "root"
    else:
        bone = arm.data.bones[0].name
    h = arm.data.bones[bone].head_local
    me = bpy.data.meshes.new("og-camera-stub")
    me.from_pydata([h, h + Vector((0.001, 0, 0)), h + Vector((0, 0.001, 0))], [], [(0, 1, 2)])
    ob = bpy.data.objects.new("og-camera-stub", me)
    scene.collection.objects.link(ob)
    ob.parent = arm
    ob.vertex_groups.new(name=bone).add([0, 1, 2], 1.0, "REPLACE")
    ob.modifiers.new("Armature", "ARMATURE").object = arm
    return ob


def uses_mesh_collision(a):
    from .. import custom_actors as CA
    return bool(CA.used_meshes(a))


def _collision_marks(a):
    """For :gen-mesh (every mesh becomes collision unless told): the model's meshes no collision,
    the Collision meshes invisible + collision. Returns [(object, prop, old value)] to put back."""
    from .. import custom_actors as CA
    marks = []

    def put(ob, k, v):
        # a plain custom property (also the storage of the add-on's registered one): Blender 5's
        # glTF exporter leaves registered properties out, this one goes in
        marks.append((ob, k, k in ob.keys(), ob.get(k)))
        ob[k] = int(v)
    for ob in CA.model_objects(a):
        if ob.type == "MESH":
            put(ob, "set_collision", True)
            put(ob, "ignore", True)
    for ob in CA.collision_objects(a):
        put(ob, "set_invisible", True)
        put(ob, "set_collision", True)
        put(ob, "ignore", False)
    return marks


def _unmark(marks):
    for ob, k, had, old in reversed(marks):
        if had:
            ob[k] = old
        elif k in ob.keys():
            del ob[k]


WATER_BUCKET = 2    # build-actor :texture-bucket: the level's water bucket (drawn after actors / Jak, no depth writes)
# (the bucket an actor gets: custom_actors.render_bucket)


def register(name, gen_mesh=False, bucket=None, master=None):
    """Its (build-actor ...) line in game.gp (replaced if the options changed). bucket: :texture-bucket (its render
    bucket: custom_actors.render_bucket; None: build-actor's default 0). master: :master-art-group (the art group
    its animations are linked into: a Cell animation's cell, "fuel-cell")."""
    opts = ((" :gen-mesh #t" if gen_mesh else "") + (f" :texture-bucket {bucket}" if bucket is not None else "")
            + (f' :master-art-group "{master}"' if master else ""))
    line = f'(build-actor "{name}"{opts}) {_TAG}'
    gp = _game_gp()
    try:
        old = gp.read_text(encoding="utf-8", errors="surrogateescape") if gp.exists() else ""
    except OSError:
        old = ""
    stale = line not in old and any(_TAG in l and f'(build-actor "{name}"' in l for l in old.splitlines())
    rewrite(gp, lambda t: "".join(l for l in t.splitlines(True)
                                  if not (_TAG in l and f'(build-actor "{name}"' in l and line not in l)))
    patch(gp, [line], '(group-list "all-code"', f"{name} build-actor")
    if stale:
        touch_glb(name)


def touch_glb(name):
    """Its build line's options changed (e.g. :texture-bucket): goalc rebuilds an art group only when its glb is newer
    than the <name>-ag.go (the make system compares the input file's time, not the step's options), so the glb's
    modified time becomes now."""
    import os
    p = glb_path(name)
    try:
        if p.exists():
            os.utime(p, None)
    except OSError:
        pass


def unregister_missing(scene, before=None, skip=()):
    """Drop the build lines (and own files) of custom actors this .blend had at its last export and no longer
    has (renamed / removed), unless another .blend of the project has one of that name. Only this .blend's
    own former actors (its og-project.jsonc section) go: game.gp is shared by the whole project.
    Called before its section is rewritten (custom actor export, level export, a former name's section dropped).
    before: the former actors (default: its section's); skip: sections not counted as other .blends' (a former
    name's, being dropped)."""
    from .. import custom_actors as CA
    from .. import project_file as PF
    me = PF.project_name(scene)
    p = PF.path()
    if not me or p is None or not p.exists():
        return []
    if before is None:
        before = (PF.load().get("blends", {}).get(me) or {}).get("custom_actors") or {}
    def with_arts(v):
        """Names of a section's custom_actors + their variants' art groups."""
        out = set(v if isinstance(v, (dict, list)) else [])
        if isinstance(v, dict):
            for x in v.values():
                if isinstance(x, dict):
                    out |= set(x.get("art_groups") or [])
        return out
    before = with_arts(before)
    # (the .blend's other scenes under the same name still have theirs: their levels need the lines)
    acts = [a for sc in PF.blend_scenes(scene) for a in getattr(sc, "og_custom_actors", ())]
    now = {CA.clean(a.name) for a in acts} | {x for a in acts for x in CA.art_names(a)}
    try:
        oth = PF.others(scene)
    except Exception:
        oth = {}
    taken = set()
    for k, sec in oth.items():
        if k not in skip:
            taken |= with_arts(sec.get("custom_actors") or {})
    stale = before - now - taken
    if not stale:
        return []
    import re as _re

    def owner(l):
        m = _re.search(r'\(build-actor "([^"]+)"', l) or _re.search(r'lt-ca-([a-z0-9-]+)\.gc"', l)
        return m.group(1) if m else ""

    rewrite(_game_gp(), lambda t: "".join(l for l in t.splitlines(True) if not (_TAG in l and owner(l) in stale)))
    from .moods_export import LT_DIR, _DGO_GAME
    from .paths import _goal_src
    for n in stale:
        f = _goal_src() / LT_DIR / f"lt-ca-{n}.gc"
        if f.exists():
            f.unlink()
        cgo = _goal_src().joinpath(*_DGO_GAME)
        if cgo.exists():
            rewrite(cgo, lambda t, n=n: "".join(l for l in t.splitlines(True) if f"lt-ca-{n}." not in l))
    log(f"[custom actor] removed the build lines of {', '.join(sorted(stale))} (no longer in this .blend)")
    return sorted(stale)


# ── GOAL code (Basic actor) ────────────────────────────────────────────────

def _f(x):
    s = f"{float(x):.4f}".rstrip("0")
    return s + "0" if s.endswith(".") else s


_MARK = [None]           # generating a variant actor's code: [views] (the collision blocks are marked: variant_code)
_COLL_BEGIN, _COLL_END = ";; @og-variant-collision-begin", ";; @og-variant-collision-end"


def _marked(lines):
    """A collision setup block (one expression setting `this`'s root / collide-info), marked while a variant
    actor's code is made (variant_code puts each variant's in a case on the variant)."""
    return [_COLL_BEGIN] + lines + [_COLL_END] if _MARK[0] else lines


def flag_prims(a, prims_of=None):
    """The prims deciding a template's code structure (touch / attack events, riders, solid): the actor's; while a
    variant actor's code is made, every variant's together (each variant gets the same code but its own collision
    setup). prims_of: the template's own change of the prims."""
    views = _MARK[0] or [a]
    out = []
    for v in views:
        ps = coll_prims(v)
        out += prims_of(ps) if prims_of else ps
    return out


def coll_prims(a):
    """The exported collision prims (custom_actors.coll_data, written by the export)."""
    from ..custom_actors import COLLIDING
    if a.template not in COLLIDING:
        return []
    try:
        return list(json.loads(a.coll_data).get("prims") or [])
    except (ValueError, AttributeError):
        return []


_SOLID_ACT = {"SOLID": ("solid",), "RIDE": ("solid", "rider-plat-sticky"), "NONE": ()}


def _bits(p):
    from ..custom_actors import PRIM_BITS
    return PRIM_BITS.get(("touch", p["touch"]), 0) | PRIM_BITS.get(("attack", p["attack"]), 0)


def _prim_core(p):
    """(collide-as, action, offense) of a prim: attackable ones are enemies Jak's attacks reach."""
    hit = p["attack"] != "NONE"
    return ("enemy" if hit else "ground-object", _SOLID_ACT.get(p["solid"], ("solid",)),
            "touch" if hit else "indestructible")


def main_sphere(a, b):
    """(transform-index, x, y, z, r) of the main (root) sphere: exported, else the bounds at the origin."""
    try:
        m = json.loads(a.coll_data).get("main") if a is not None else None
    except (ValueError, AttributeError):
        m = None
    return tuple(m) if m and len(m) == 5 else (0, 0.0, 0.0, 0.0, b)


def _group_sphere(main):
    j, x, y, z, r = main
    return [f"      (set! (-> group transform-index) {j})",
            f"      (set-vector! (-> group local-sphere) (meters {_f(x)}) (meters {_f(y)}) (meters {_f(z)}) (meters {_f(r)}))"]


def _nav_radius(a):
    if a is not None and a.nav_mode == "MANUAL":
        from ..custom_actors import nav_radius
        return f"(meters {_f(nav_radius(a))})"
    return "(* 0.75 (-> cshape root-prim local-sphere w))"


def _collide_lines(prims, b, ride, a=None, extra_kind=""):
    """The collide-shape (a prim group of the exported prims) set as `this`'s root (extra_kind: added to
    every prim's collide-as, e.g. blue-eco-suck)."""
    kinds, acts = set(), set()
    for p in prims:
        k, ac, _o = _prim_core(p)
        kinds.add(k)
        acts.update(ac)
    if extra_kind:
        kinds.add(extra_kind)
    out = ["  (let ((cshape (new 'process 'collide-shape-moving this (collide-list-enum hit-by-player))))",
           "    (set! (-> cshape dynam) (copy *standard-dynamics* 'process))",
           "    (set! (-> cshape reaction) default-collision-reaction)",
           "    (set! (-> cshape no-reaction) (the (function collide-shape-moving collide-shape-intersect vector vector none) nothing))"]
    if ride:
        out += ["    (alloc-riders cshape 1)"]
    out += [f"    (let ((group (new 'process 'collide-shape-prim-group cshape (the uint {len(prims)}) 0)))",
            f"      (set! (-> group prim-core collide-as) (collide-kind {' '.join(sorted(kinds))}))",
            "      (set! (-> group collide-with) (collide-kind target))",
            f"      (set! (-> group prim-core action) (collide-action {' '.join(sorted(acts))}))"]
    out += _group_sphere(main_sphere(a, b))
    out += ["      (set-root-prim! cshape group)"]
    for p in prims:
        k, ac, off = _prim_core(p)
        pid = _bits(p)
        if p["kind"] == "mesh":
            out += [f"      (let ((prim (new 'process 'collide-shape-prim-mesh cshape (the uint {p['mesh']}) (the uint {pid}))))"]
            sphere = f"0.0 0.0 0.0 (meters {_f(b)})"
        else:
            x, y, z, r = p["sphere"]
            out += [f"      (let ((prim (new 'process 'collide-shape-prim-sphere cshape (the uint {pid}))))"]
            sphere = f"(meters {_f(x)}) (meters {_f(y)}) (meters {_f(z)}) (meters {_f(r)})"
        out += [f"        (set! (-> prim prim-core collide-as) (collide-kind {k}{' ' + extra_kind if extra_kind else ''}))",
                "        (set! (-> prim collide-with) (collide-kind target))",
                f"        (set! (-> prim prim-core action) (collide-action {' '.join(ac)}))",
                f"        (set! (-> prim prim-core offense) (collide-offense {off}))",
                f"        (set! (-> prim transform-index) {p['joint']})",
                f"        (set-vector! (-> prim local-sphere) {sphere})",
                "        (append-prim group prim))"]
    out[-1] += ")"
    out += [f"    (set! (-> cshape nav-radius) {_nav_radius(a)})"] + _nav_none(a) + [
            "    (backup-collide-with-as cshape)",
            "    (set! (-> this root) cshape))"]
    return _marked(out)


def _nav_none(a, cs="cshape"):
    """Nav sphere None: nav enemies ignore it (no navf0)."""
    return [f"    (logclear! (-> {cs} nav-flags) (nav-flags navf0))"] if a is not None and a.nav_mode == "NONE" else []


def _art(a):
    from .. import custom_actors as CA
    n = CA.clean(a.name)
    anims = [anim_name(x.track) for x in a.anims if x.include and x.track] if a.armature else []
    return n, anims, [f"{x}-ja" for x in anims] or ["idle-ja"]


# ── Idle & death, sync, exploder (shared by the templates) ──────────────────

def _track_ja(anims, track):
    """'<anim>-ja' of an exported track ('' when it isn't exported)."""
    t = anim_name(track) if track else ""
    return f"{t}-ja" if t and t in anims else ""


def _idle_ja(a, anims):
    """The idle animation's art name: the picked one, else the first exported."""
    return _track_ja(anims, a.idle_anim) or (f"{anims[0]}-ja" if anims else "idle-ja")


def _def_actor(a, n, b, art, anims):
    """(def-actor ...): its idle (the skeleton group's default animation) when another one is picked."""
    from .. import custom_actors as CA
    if a.template in CA.IDLE_ANIM:
        idle = _idle_ja(a, anims)
    elif a.template == "door":                # (its open animation: the one eco-door plays)
        idle = _track_ja(anims, a.door_open_anim) or art[0]
    else:
        idle = art[0]
    kw = f" :idle {idle}" if idle != art[0] else ""
    return f"(def-actor {n}{kw} :bounds (0 0 0 {_f(b)}) :art ({' '.join(art)}))"


_COPIES: dict = {}       # while level_code writes a level's code: its copies of game groups {game group: copy name}
_NONE: dict = {}         # while level_code writes a level's code: its names of the .blend's groups in no part file
#                          {group: <level nick>-<group>} (particles_export.level_none_map)


def _life(a):
    """The actor's idle / dying particles (GOAL for the group: a game group's constant, a .blend group looked up
    by name) and sounds (checked: '' when none or not usable)."""
    from .. import custom_actors as CA
    ip, isnd, dp, dsnd = (getattr(a, p) for p in CA.life_props(a))
    return {"ipart": part_ref(a, ip), "isnd": isnd.strip() if sound_ok(isnd) else "",
            "dpart": part_ref(a, dp), "dsnd": dsnd.strip() if sound_ok(dsnd) else ""}


def part_ref(a, g):
    """GOAL for a particle group picked on a custom actor: a .blend group looked up by name (one in no part file: the
    level's name of it, in level code), the level's copy of a game group, or the game group's constant; '' when
    none."""
    mine = getattr(a.id_data, "og_part_groups", None) or {}
    if g and g in mine:
        from .particles_export import group_expr
        return group_expr(_NONE.get(g, g) if a.code_place == "LEVEL" and a.code_text is None else g)
    if g in _COPIES and a.code_place == "LEVEL":     # (the level's copy of a game group: level_code)
        from .particles_export import group_expr
        return group_expr(_COPIES[g])
    return g if g and g.startswith("group-") else ""


def _life_init(a, me="this"):
    """Its idle particles' launch control and idle sound (made at init)."""
    lf = _life(a)
    out = []
    if lf["ipart"]:
        out.append(f"  (set! (-> {me} part) (create-launch-control {lf['ipart']} {me}))")
    if lf["isnd"]:
        out.append(f"  (set! (-> {me} sound) (new 'process 'ambient-sound (static-sound-spec \"{lf['isnd']}\" "
                   f":fo-max 15) (-> {me} root trans)))")
    return out


def follows_rotation(a):
    """Its idle particles turn with it (Idle & Death > Follow actor rotation, with idle particles)."""
    return bool(getattr(a, "part_follow_rot", False)) and bool(_life(a)["ipart"])


def part_spawn(a, me="self"):
    """GOAL spawning its idle particles once (a frame): at its root, turned by its rotation when it follows it
    (lt-part-spawn-rotated, levels/level-tools/lt-part-rotate.gc)."""
    if follows_rotation(a):
        return f"(lt-part-spawn-rotated (-> {me} part) {me})"
    return f"(spawn (-> {me} part) (-> {me} root trans))"


def part_extern(a):
    """[the define-extern its code needs for part_spawn] ([] when it doesn't follow its rotation)."""
    if not follows_rotation(a):
        return []
    from .level_tools import PART_ROTATE_EXTERN
    return [PART_ROTATE_EXTERN]


def _life_tick(a, me="self", ind="      "):
    """Each frame: its idle particles and sound."""
    lf = _life(a)
    out = []
    if lf["ipart"]:
        out.append(f"{ind}(if (nonzero? (-> {me} part)) {part_spawn(a, me)})")
    if lf["isnd"]:
        out.append(f"{ind}(if (nonzero? (-> {me} sound)) (update! (-> {me} sound)))")
    return out


def _die_lines(a, n, anims, ind="      ", post=False):
    """Dying: its sound / particles, its dying animation (post: ja-post each frame, for states without one),
    then the explosion (Explode on death)."""
    lf = _life(a)
    out = [f"{ind}(if (nonzero? (-> self sound)) (stop! (-> self sound)))"] if lf["isnd"] else []
    if lf["ipart"]:
        out.append(f"{ind}(if (nonzero? (-> self part)) (kill-and-free-particles (-> self part)))")
    if lf["dsnd"]:
        out.append(f'{ind}(sound-play "{lf["dsnd"]}")')
    if lf["dpart"]:
        out.append(f"{ind}(process-spawn part-tracker :init part-tracker-init {lf['dpart']} -1 #f #f #f "
                   "(-> self root trans) :to *entity-pool*)")
    die = _track_ja(anims, a.die_anim)
    if die:
        out += [f"{ind}(when (not (logtest? (-> self draw status) (draw-status hidden)))    ; (not exploded already)",
                f"{ind}  (ja-no-eval :group! {n}-{die} :num! (seek!) :frame-num 0.0)",
                f"{ind}  (until (ja-done? 0) (suspend) (ja :num! (seek!)){' (ja-post)' if post else ''}))"]
    if explodes(a) and a.explode_death:
        out.append(f"{ind}({n}-explode)")
    return out


def explode_joints(a):
    """node-list indices (skin index + 2) of its exported _explode bones."""
    from .. import custom_actors as CA
    try:
        bones = json.loads(a.coll_data).get("bones") or {}
    except (ValueError, AttributeError):
        bones = {}
    return sorted(bones[x] + 2 for x in CA.explode_bones(a) if x in bones)


def explodes(a):
    return bool(a.exploder and explode_joints(a) and [x for x in a.anims if x.include])


def _exploder_lines(a, n):
    """*<name>-exploder-params* (its _explode bones) and (<name>-explode): the game's joint-exploder with
    its own skeleton group; the bones fly out from its position, it is hidden (the pieces drawn instead)."""
    if not explodes(a):
        return []
    js = "\n".join(f"                 (new 'static 'joint-exploder-static-joint-params :joint-index {j})"
                   for j in explode_joints(a))
    return [f"(define *{n}-exploder-params*",
            "  (new 'static 'joint-exploder-static-params",
            "       :joints (new 'static 'boxed-array :type joint-exploder-static-joint-params",
            js + ")))",
            f"(defbehavior {n}-explode {n} ()",
            "  (when (not (logtest? (-> self draw status) (draw-status hidden)))     ; (once)",
            "    (let ((tun (new 'stack 'joint-exploder-tuning 1)))",
            f"      (set! (-> tun duration) (seconds {_f(a.explode_time)}))",
            "      (set! (-> tun fountain-rand-transv-lo quad) (-> self root trans quad))",
            "      (set-vector! (-> tun fountain-rand-transv-hi) 32768.0 81920.0 20480.0 49152.0)",
            f"      (process-spawn joint-exploder *{n}-sg* 2 tun *{n}-exploder-params* :to self))",
            "    (ja-channel-set! 0)",
            "    (ja-post)",
            "    (logior! (-> self draw status) (draw-status hidden)))",
            "  (none))"]


def _sync_init(a, me="this"):
    """Sync: [speed, phase] from the placed one's sync lump into its sync-info (period = the idle's
    length / speed; set when the idle starts)."""
    from .. import custom_actors as CA
    if not (a.use_sync and a.template in CA.SYNCED):
        return []
    return [f"  (let ((d (res-lump-data (-> {me} entity) 'sync (pointer float))))",
            f"    (set! (-> {me} sync-speed) (if d (fmax 0.01 (fabs (-> d 0))) 1.0))",
            f"    (set! (-> {me} sync-phase) (if d (-> d 1) 0.0)))"]


def _idle_loop(a, group, ind="      "):
    """The idle animation's loop: by its sync (phase of the clock) or played on."""
    from .. import custom_actors as CA
    if a.use_sync and a.template in CA.SYNCED:
        return [f"{ind}(ja-channel-set! 1)",
                f"{ind}(ja :group! {group})",
                f"{ind}(setup-params! (-> self sync)",
                f"{ind}               (the-as uint (the int (fmax 1.0 (/ (* 5.0 (the float (ja-num-frames 0))) (-> self sync-speed)))))",
                f"{ind}               (-> self sync-phase) 0.0 0.0)",
                f"{ind}(loop",
                f"{ind}  (ja :num-func num-func-identity :frame-num (* (get-current-phase (-> self sync)) (the float (ja-num-frames 0))))",
                f"{ind}  (suspend)))"]
    return [f"{ind}(loop",
            f"{ind}  (ja-no-eval :group! {group} :num! (seek!) :frame-num 0.0)",
            f"{ind}  (until (ja-done? 0) (suspend) (ja :num! (seek!)))))"]


def _sync_fields(a):
    from .. import custom_actors as CA
    return (["(sync sync-info :inline)", "(sync-speed float)", "(sync-phase float)"]
            if a.use_sync and a.template in CA.SYNCED else [])


def _nav_collide_lines(prims, b, nav_radius, main=None):
    """A nav enemy's collision (babak's way): spheres / meshes as enemy body (Jak's attacks reach them),
    'Hurts Jak' ones its attack (prim-id 1: nav-enemy's touch handler attacks Jak with those)."""
    out = ["  (let ((cshape (new 'process 'collide-shape-moving this (collide-list-enum usually-hit-by-player))))",
           "    (set! (-> cshape dynam) (copy *standard-dynamics* 'process))",
           "    (set! (-> cshape reaction) default-collision-reaction)",
           "    (set! (-> cshape no-reaction) (the (function collide-shape-moving collide-shape-intersect vector vector none) nothing))",
           f"    (let ((group (new 'process 'collide-shape-prim-group cshape (the uint {len(prims)}) 0)))",
           "      (set! (-> group prim-core collide-as) (collide-kind enemy))",
           "      (set! (-> group collide-with) (collide-kind target))",
           "      (set! (-> group prim-core action) (collide-action solid))"]
    out += _group_sphere(main or (0, 0.0, 0.0, 0.0, b))
    out += ["      (set-root-prim! cshape group)"]
    for p in prims:
        bite = p["touch"] == "HURT"
        if p["kind"] == "mesh":
            out += [f"      (let ((prim (new 'process 'collide-shape-prim-mesh cshape (the uint {p['mesh']}) (the uint {1 if bite else 3}))))"]
            sphere = f"0.0 0.0 0.0 (meters {_f(b)})"
        else:
            x, y, z, r = p["sphere"]
            out += [f"      (let ((prim (new 'process 'collide-shape-prim-sphere cshape (the uint {1 if bite else 3}))))"]
            sphere = f"(meters {_f(x)}) (meters {_f(y)}) (meters {_f(z)}) (meters {_f(r)})"
        out += ["        (set! (-> prim prim-core collide-as) (collide-kind enemy))",
                "        (set! (-> prim collide-with) (collide-kind target))"]
        if not bite:
            out += ["        (set! (-> prim prim-core action) (collide-action solid))"]
        out += [f"        (set! (-> prim prim-core offense) (collide-offense {'normal-attack' if bite else 'touch'}))",
                f"        (set! (-> prim transform-index) {p['joint']})",
                f"        (set-vector! (-> prim local-sphere) {sphere})",
                "        (append-prim group prim))"]
    out[-1] += ")"
    out += [f"    (set! (-> cshape nav-radius) (meters {_f(nav_radius)}))",
            "    (backup-collide-with-as cshape)",
            "    (set! (-> cshape max-iteration-count) (the uint 2))",
            "    (set! (-> this collide-info) cshape))"]
    return _marked(out)


def nav_enemy_gc(scene, a):
    """The Nav enemy template: a child of the game's nav-enemy (babak's setup): its nav-enemy-info
    (animations by role, speeds, distances), collision and skeleton."""
    from .. import custom_actors as CA
    n, anims, art = _art(a)
    roles = CA.role_tracks(a)
    idx = {x: i + 2 for i, x in enumerate(anims)}             # art group elements: jg, mg, then the anims

    def anim(role):
        return idx.get(anim_name(roles.get(role) or ""), 2)
    try:
        bones = json.loads(a.coll_data).get("bones") or {}
    except (ValueError, AttributeError):
        bones = {}
    neck = bones.get(a.nav_neck, -3) + 2 if a.nav_neck else -1      # node-list index = skin index + 2
    prims = coll_prims(a)
    b = CA.bounds(a)
    jump = "#t" if a.nav_can_jump else "#f"
    info = " ".join(f":{field} {anim(role)}" for role, field, _n, _fb in CA.NAV_ROLES)
    kind = a.nav_kind
    ground = kind == "WALK"
    ythr = max(10.0, a.float_high + 2.0) if kind == "FLOAT" else 10.0
    out = ["", f";; ---- custom actor {n} (OpenGOAL Actors tab: Nav enemy, {kind.lower()}) ----",
           f"(deftype {n} (nav-enemy)", f"  ({'(base-y float)' if kind == 'FLOAT' else ''}))",
           f"(def-actor {n} :bounds (0 0 0 {_f(b)}) :art ({' '.join(art)}))",
           f"(define *{n}-nav-enemy-info*",
           "  (new 'static 'nav-enemy-info",
           f"    {info}",
           f"    :neck-joint {neck} :player-look-at-joint 5",
           f"    :run-travel-speed (meters {_f(a.nav_run_speed)}) :run-rotate-speed (degrees 2880)"
           " :run-acceleration (meters 1) :run-turn-time (seconds 0.1)",
           f"    :walk-travel-speed (meters {_f(a.nav_walk_speed)}) :walk-rotate-speed (degrees 720)"
           " :walk-acceleration (meters 1) :walk-turn-time (seconds 0.5)",
           "    :attack-shove-back (meters 3) :attack-shove-up (meters 2) :shadow-size (meters 2)",
           f"    :notice-nav-radius (meters 2) :nav-nearest-y-threshold (meters {_f(ythr)})",
           f"    :notice-distance (meters {_f(a.nav_notice)}) :proximity-notice-distance (meters {_f(a.nav_proximity)})"
           f" :stop-chase-distance (meters {_f(a.nav_stop_chase)})",
           "    :frustration-distance (meters 8) :frustration-time (seconds 4)",
           "    :die-anim-hold-frame 10000000000.0 :jump-anim-start-frame 0.0 :jump-land-anim-end-frame 10000000000.0",
           "    :jump-height-min (meters 3) :jump-height-factor 0.5 :jump-start-anim-speed 1.0",
           "    :shadow-max-y (meters 1) :shadow-min-y (meters -1) :shadow-locus-dist (meters 150)",
           f"    :use-align #f :draw-shadow #f :move-to-ground {'#t' if ground else '#f'} :hover-if-no-ground #f :use-momentum #f",
           f"    :use-flee #t :use-proximity-notice #t :use-jump-blocked {jump if ground else '#f'} :use-jump-patrol #f",
           "    :gnd-collide-with (collide-kind background) :debug-draw-neck #f :debug-draw-jump #f))",
           f"(defmethod initialize-collision ((this {n}))"]
    out += _nav_collide_lines(prims, b, a.nav_radius, main_sphere(a, b))
    out += ["  0", "  (none))",
            f"(defmethod nav-enemy-method-48 ((this {n}))",
            f"  (initialize-skeleton this *{n}-sg* '())",
            f"  (init-defaults! this *{n}-nav-enemy-info*)"]
    if kind == "FLOAT":
        out += ["  (set! (-> this base-y) (-> this collide-info trans y))"]
    elif kind == "SWIM":
        # (the placed one's Water height; none: its placed height is the surface)
        out += ["  (set! (-> this collide-info trans y)",
                f"        (- (res-lump-float (-> this entity) 'water-height :default (-> this collide-info trans y)) (meters {_f(a.swim_depth)})))"]
    out += ["  0",
            "  (none))"]
    out += _exploder_lines(a, n)
    # sounds: played when a role's animation starts (custom art groups carry no sound tags)
    plays = []
    seen = set()
    for role, _field, _need, _fb in CA.NAV_ROLES:
        snd = getattr(a, "snd_" + role.replace("-", "_"), "")
        i = anim(role)
        if sound_ok(snd) and i not in seen and (role == "idle" or roles.get(role)):
            seen.add(i)
            plays.append((i, snd.strip()))
    if plays or kind == "FLOAT":
        out += [f"(defmethod common-post (({'this'} {n}))",
                "  ((method-of-type nav-enemy common-post) this)"]
    if plays:
        out += ["  (let ((ch (-> this skel root-channel 0)))",
                "    (when (= (-> ch frame-num) 0.0)",
                "      (cond"]
        out += [f'        ((eq? (-> ch frame-group) (-> this draw art-group data {i})) (sound-play "{s}"))'
                for i, s in plays]
        out[-1] += ")))"
    if kind == "FLOAT":
        # flying (puffer-like): bobs around its placed height, goes to Jak's height (within its range) while
        # after him; its height set here each frame (in every state, not only the moving ones)
        out += ["  (when (not (= (-> this state name) 'nav-enemy-die))",
                "    (let ((want (case (-> this state name)",
                "                  (('nav-enemy-notice 'nav-enemy-chase 'nav-enemy-attack 'nav-enemy-victory)",
                f"                   (fmax (+ (-> this base-y) (meters {_f(a.float_low)}))",
                f"                         (fmin (+ (-> this base-y) (meters {_f(a.float_high)})) (+ (meters 1) (-> (target-pos 0) y)))))",
                "                  (else",
                f"                   (+ (-> this base-y) (* (meters {_f(a.float_bob)}) (sin (* 54.613335 (the float (mod (current-time) 1200))))))))))",
                "      (set! (-> this collide-info transv y) 0.0)",
                "      (set! (-> this collide-info trans y)",
                "            (seek (-> this collide-info trans y) want (* (meters 4) (seconds-per-frame))))))"]
    if plays or kind == "FLOAT":
        out += ["  (none))"]
    return out


def door_gc(scene, a):
    """The Door template: a child of the game's eco-door (one-way, auto-close, state-actor lock, starts
    open: its placed settings) with this art group (the first animation opens it), its collision, and
    the template's open / close conditions (blue eco, proximity, 'trigger, timeout)."""
    from .. import custom_actors as CA
    n, _anims, art = _art(a)
    prims = [dict(p, touch="NONE", attack="NONE", solid="SOLID") for p in coll_prims(a)]
    b = CA.bounds(a)
    remember = a.door_remember and a.door_timeout <= 0
    out = ["", f";; ---- custom actor {n} (OpenGOAL Actors tab: Door) ----",
           f"(deftype {n} (eco-door)", "  ())",
           _def_actor(a, n, b, art, _anims)] + _exploder_lines(a, n) + [
           f"(defmethod eco-door-method-24 ((this {n}))"]
    out += _collide_lines(prims, b, ride=False, a=a)
    out += ["  0", "  (none))",
            f"(defmethod eco-door-method-25 ((this {n}))",
            f"  (initialize-skeleton this *{n}-sg* '())",
            f"  (set! (-> this open-distance) (meters {_f(a.door_open_dist)}))",
            f"  (set! (-> this close-distance) (meters {_f(a.door_close_dist)}))",
            f"  (set! (-> this speed) {_f(a.door_speed)})",
            "  (nav-mesh-connect this (-> this root) (the-as nav-control #f))"]   # (nav enemies keep out)
    out += _life_init(a)
    for k, snd in (("open-sound", a.door_open_sound), ("close-sound", a.door_close_sound)):
        if sound_ok(snd):
            out += [f"  (set! (-> this {k}) (static-sound-name \"{snd.strip()}\"))"]
    out += ["  (update-transforms! (-> this root))", "  0", "  (none))"]
    lock = f'(sound-play "{a.door_lock_sound.strip()}")' if sound_ok(a.door_lock_sound) else ""
    unlock = f'(sound-play "{a.door_unlock_sound.strip()}")' if sound_ok(a.door_unlock_sound) else ""
    trig = ("        (('trigger) (go-virtual door-opening))" if a.door_trigger == "OPEN" else
            "        (('trigger) (set! (-> self locked) (not (-> self locked)))"
            f" (if (-> self locked) {lock or '#f'} {unlock or '#f'}) #t)")
    opens = []
    if remember:
        opens.append("(and (-> self entity) (logtest? (-> self entity extra perm status) (entity-perm-status complete)))")
    if a.door_blue_eco:
        opens.append("(send-event *target* 'query 'powerup (pickup-type eco-blue))")
    if a.door_proximity:
        opens.append("#t")
    opens.append("(and (-> self one-way) (< (vector4-dot (-> self out-dir) (target-pos 0)) -8192.0))")
    out += [f"(defstate door-closed ({n})",
            "  :virtual override",
            "  :event",
            "    (behavior ((proc process) (argc int) (message symbol) (block event-message-block))",
            "      (case message",
            trig + "))",
            "  :code",
            "    (behavior ()",
            "      (ja :num-func num-func-identity :frame-num 0.0)",
            "      (logior! (-> self root nav-flags) (nav-flags navf0))" if a.nav_mode != "NONE" else "      0",
            "      (suspend)",
            "      (update-transforms! (-> self root))",
            "      (ja-post)",
            "      (loop"] + _life_tick(a, ind="        ") + [
            "        (when (and *target* (>= (-> self open-distance) (vector-vector-distance (-> self root trans) (-> *target* control trans))))",
            "          (eco-door-method-26 self)",
            "          (if (and (not (-> self locked))",
            f"                   (or {' '.join(opens)}))",
            "            (go-virtual door-opening)))",
            "        (suspend))))",
            f"(defstate door-open ({n})",
            "  :virtual override",
            "  :event",
            "    (behavior ((proc process) (argc int) (message symbol) (block event-message-block))",
            "      (case message",
            "        (('untrigger) (go-virtual door-closing))))",
            "  :code",
            "    (behavior ()",
            "      (set-time! (-> self state-time))",
            "      (logclear! (-> self root nav-flags) (nav-flags navf0))"]   # (open: nav enemies go through)
    if remember:
        out += ["      (process-entity-status! self (entity-perm-status complete) #t)"]
    out += (["      (clear-collide-with-as (-> self root))"] if a.door_remove_coll else []) + [
            "      (ja :num-func num-func-identity :frame-num max)"]
    if a.door_hide_open:
        out += ["      (logior! (-> self draw status) (draw-status hidden))"]
    out += ["      (suspend)",
            "      (update-transforms! (-> self root))",
            "      (ja-post)",
            "      (loop"] + _life_tick(a, ind="        ")
    if a.door_timeout > 0:
        out += [f"        (if (time-elapsed? (-> self state-time) (seconds {_f(a.door_timeout)})) (go-virtual door-closing))"]
    out += ["        (let ((f30-0 (vector4-dot (-> self out-dir) (target-pos 0)))",
            "              (f28-0 (vector4-dot (-> self out-dir) (camera-pos))))",
            "          (when (and (-> self auto-close)",
            "                     (or (not *target*)",
            "                         (< (-> self close-distance) (vector-vector-distance (-> self root trans) (-> *target* control trans)))))",
            "            (if (and (>= (* f30-0 f28-0) 0.0) (< 16384.0 (fabs f28-0))) (go-virtual door-closing))))",
            "        (suspend))))"]
    if not a.door_remove_coll:
        # the game's door-opening without dropping the collision (it stays solid open)
        out += [f"(defstate door-opening ({n})",
                "  :virtual override",
                "  :code",
                "    (behavior ()",
                "      (sound-play-by-name (-> self open-sound) (new-sound-id) 1024 0 0 (sound-group sfx) #t)",
                "      (until (ja-done? 0)",
                "        (ja :num! (seek! max (-> self speed)))",
                "        (suspend))",
                "      (go-virtual door-open))",
                "  :post transform-post)"]
    return out


def sound_ok(s):
    """A sound name safe in the code (the database's are; typed ones are checked)."""
    import re as _re
    s = (s or "").strip()
    return bool(s) and len(s) <= 16 and bool(_re.fullmatch(r"[a-z0-9_-]+", s))


def collectable_gc(scene, a):
    """The Collectable template: its own process (idle loop, pickup collision, blue eco pull, respawn
    modes), giving a game pickup / triggering its alt-actor / counting itself on collect. A custom crate
    can release one (<name>-init-by-other: no entity, gone once collected)."""
    from .. import custom_actors as CA
    n, anims, art = _art(a)
    b = CA.bounds(a)
    prims = [dict(p, touch="NONE", attack="NONE") for p in coll_prims(a)]   # (Acts as: solid or not)
    saved = a.col_respawn == "SAVED"
    lf = _life(a)                       # (its collect particles / sound are the dying ones)
    idle = f"{n}-{_idle_ja(a, anims)}" if anims else ""
    die = _track_ja(anims, a.die_anim)
    boom = explodes(a) and a.explode_death
    sync = a.use_sync and a.template in CA.SYNCED
    fields = ["(root collide-shape-moving :override)", "(spawn-task int32)"] + _sync_fields(a)
    out = ["", f";; ---- custom actor {n} (OpenGOAL Actors tab: Collectable) ----",
           f"(deftype {n} (process-drawable)",
           f"  ({' '.join(fields)})",
           f"  (:states {n}-idle {n}-collected))",
           _def_actor(a, n, b, art, anims)]
    out += _exploder_lines(a, n)
    if a.col_count:
        out += [f"(define *{n}-count* 0)                ;; collected ones ({'saved' if saved else 'this session'})"]
    # what collecting does
    out += [f"(defbehavior {n}-collect {n} ()"]
    if lf["dsnd"]:
        out += [f'  (sound-play "{lf["dsnd"]}")']
    if lf["dpart"]:
        out += [f"  (process-spawn part-tracker :init part-tracker-init {lf['dpart']} -1 #f #f #f (-> self root trans) :to *entity-pool*)"]
    g = a.col_give
    if g in ("money", "eco-yellow", "eco-red", "eco-blue", "eco-green", "eco-pill"):
        out += [f"  (send-event *target* 'get-pickup (pickup-type {g}) {_f(a.col_amount)})"]
        if g.startswith("eco-") and g != "eco-pill":
            out += [f"  (send-event *target* 'powerup (pickup-type {g}) {_f(a.col_amount)})"]
    elif g in ("buzzer", "fuel-cell"):
        # the real one, spawned here (its task: the placed actor's game task; released by a crate: the crate's)
        out += ["  (let ((fi (new 'stack 'fact-info self (pickup-type none) 0.0)))",
                f"    (set! (-> fi pickup-type) (pickup-type {g}))",
                "    (set! (-> fi pickup-amount) (the float (if (-> self entity) (the-as int (-> self entity extra perm task)) (-> self spawn-task))))",
                "    (drop-pickup fi #t *entity-pool* (the-as fact-info #f) 0))"]
    if a.col_trigger:
        out += ["  (let ((alt (if (-> self entity) (entity-actor-lookup (-> self entity) 'alt-actor 0))))",
                "    (if (and alt (-> alt extra process)) (send-event (-> alt extra process) 'trigger)))"]
    if a.col_count:
        out += [f"  (+! *{n}-count* 1)"]
    out += ["  (none))"]
    # waiting
    attack_only = a.col_on == "ATTACK"
    out += [f"(defstate {n}-idle ({n})",
            "  :event",
            "    (behavior ((proc process) (argc int) (message symbol) (block event-message-block))",
            "      (case message",
            (f"        (('attack) (go {n}-collected))))" if attack_only else
             f"        (('touch 'attack) (go {n}-collected))))"),
            "  :trans",
            "    (behavior ()"]
    if a.col_blue:
        out += ["      (when (and *target* (send-event *target* 'query 'powerup (pickup-type eco-blue))",
                "                 (< (vector-vector-distance (-> self root trans) (target-pos 0)) (meters 8)))",
                "        (vector-lerp! (-> self root trans) (-> self root trans) (target-pos 0) 0.12)",
                f"        (if (< (vector-vector-distance (-> self root trans) (target-pos 0)) (meters 1.2)) (go {n}-collected)))"]
    out += ["      (if (nonzero? (-> self sound)) (update! (-> self sound)))"]
    if lf["ipart"]:
        out += [f"      (if (nonzero? (-> self part)) {part_spawn(a)})"]
    out[-1] += ")"
    out += ["  :code", "    (behavior ()"]
    out += _idle_loop(a, idle) if idle else ["      (loop (suspend)))"]
    if any(p["solid"] != "NONE" for p in flag_prims(a)) and a.col_on != "ATTACK":     # (variants: every one's)
        # solid ones aren't touched like a pickup: it looks for Jak touching it itself ('touch)
        out += ["  :post",
                "    (behavior ()",
                "      (transform-post)",
                "      (let ((o (new 'stack-no-clear 'overlaps-others-params)))",
                "        (set! (-> o options) (the uint 1))",
                "        (set! (-> o tlist) *touching-list*)",
                "        (find-overlapping-shapes (-> self root) o))))"]
    else:
        out += ["  :post transform-post)"]
    # collected: its collect animation / explosion, hidden, then back as chosen
    stay = a.col_respawn == "STAY"
    out += [f"(defstate {n}-collected ({n})",
            "  :code",
            "    (behavior ()",
            "      (clear-collide-with-as (-> self root))",
            "      (when (not (and (-> self entity) (logtest? (-> self entity extra perm status) (entity-perm-status complete))))",
            f"        ({n}-collect)"]
    if die:
        out += [f"        (ja-no-eval :group! {n}-{die} :num! (seek!) :frame-num 0.0)",
                "        (until (ja-done? 0) (suspend) (ja :num! (seek!)) (ja-post))"]
    if boom:
        out += [f"        ({n}-explode)"]
    out[-1] += ")"
    if not stay:
        out += ["      (logior! (-> self draw status) (draw-status hidden))",
                "      (if (nonzero? (-> self part)) (kill-and-free-particles (-> self part)))",
                "      (if (nonzero? (-> self sound)) (stop! (-> self sound)))"]
    # released by a crate (no entity): gone once collected
    out += ["      (when (not (-> self entity))",
            "        (while (-> self child) (suspend))",
            "        (deactivate self))"]
    back = ["      (while (-> self child) (suspend))",           # (the exploded pieces)
            "      (logclear! (-> self draw status) (draw-status hidden))",
            "      (ja-channel-set! 1)",
            "      (restore-collide-with-as (-> self root))",
            f"      (go {n}-idle))"]
    if stay:
        out += ["      (let ((t0 (current-time))) (until (time-elapsed? t0 (seconds 1)) (suspend)))"] + back
    elif a.col_respawn == "SAVED":
        out += ["      (process-entity-status! self (entity-perm-status complete) #t)",
                "      (loop (suspend)))"]
    elif a.col_respawn == "RELOAD":
        out += ["      (loop (suspend)))"]
    else:
        if a.col_respawn == "ECO":
            out += [f"      (while (< 0.0 (the float (send-event *target* 'query 'pickup (pickup-type {g}))))",
                    "        (suspend))"]
        else:
            out += [f"      (let ((t0 (current-time)) (d (the int (* 300.0 (res-lump-float (-> self entity) 'respawn-time :default {_f(a.col_timer)})))))",
                    "        (until (time-elapsed? t0 d) (suspend)))"]
        out += back
    out[-1] += ")"
    # collision (the placed one's and a released one's)
    out += [f"(defun {n}-shape (({'this'} {n}))",
            "  (let ((cshape (new 'process 'collide-shape-moving this (collide-list-enum hit-by-player))))",
            "    (set! (-> cshape dynam) (copy *standard-dynamics* 'process))",
            "    (set! (-> cshape reaction) default-collision-reaction)",
            "    (set! (-> cshape no-reaction) (the (function collide-shape-moving collide-shape-intersect vector vector none) nothing))"]
    kind = "(collide-kind powerup blue-eco-suck)"
    # solid ones are ground (Jak passes through powerups: he only touches them)
    solid_kind = "(collide-kind ground-object blue-eco-suck)"
    if prims:
        acts = sorted({x for p in prims for x in _SOLID_ACT.get(p["solid"], ())})
        if any(p["solid"] == "RIDE" for p in prims):
            out += ["    (alloc-riders cshape 1)"]
        out += [f"    (let ((group (new 'process 'collide-shape-prim-group cshape (the uint {len(prims)}) 0)))",
                f"      (set! (-> group prim-core collide-as) (collide-kind {'ground-object ' if acts else ''}"
                f"{'powerup ' if any(p['solid'] == 'NONE' for p in prims) else ''}blue-eco-suck))",
                "      (set! (-> group collide-with) (collide-kind target))",
                f"      (set! (-> group prim-core action) (collide-action {' '.join(acts)}))"]
        out += _group_sphere(main_sphere(a, b))
        out += ["      (set-root-prim! cshape group)"]
        for p in prims:
            if p["kind"] == "mesh":
                out += [f"      (let ((prim (new 'process 'collide-shape-prim-mesh cshape (the uint {p['mesh']}) (the uint 0))))"]
                sphere = f"0.0 0.0 0.0 (meters {_f(b)})"
            else:
                x, y, z, r = p["sphere"]
                out += ["      (let ((prim (new 'process 'collide-shape-prim-sphere cshape (the uint 0))))"]
                sphere = f"(meters {_f(x)}) (meters {_f(y)}) (meters {_f(z)}) (meters {_f(r)})"
            out += [f"        (set! (-> prim prim-core collide-as) {solid_kind if p['solid'] != 'NONE' else kind})",
                    "        (set! (-> prim collide-with) (collide-kind target))",
                    f"        (set! (-> prim prim-core action) (collide-action {' '.join(_SOLID_ACT.get(p['solid'], ()))}))",
                    ] + (["        (set! (-> prim prim-core offense) (collide-offense indestructible))"]   # (else Jak goes through)
                         if p["solid"] != "NONE" else []) + [
                    f"        (set! (-> prim transform-index) {p['joint']})",
                    f"        (set-vector! (-> prim local-sphere) {sphere})",
                    "        (append-prim group prim))"]
        out[-1] += ")"
    else:
        out += ["    (let ((s (new 'process 'collide-shape-prim-sphere cshape (the uint 0))))",
                f"      (set! (-> s prim-core collide-as) {kind})",
                "      (set! (-> s collide-with) (collide-kind target))",
                f"      (set-vector! (-> s local-sphere) 0.0 (meters {_f(a.col_radius)}) 0.0 (meters {_f(a.col_radius)}))",
                "      (set-root-prim! cshape s))"]
    out += [f"    (set! (-> cshape nav-radius) {_nav_radius(a)})"] + _nav_none(a) + [
            "    (backup-collide-with-as cshape)",
            "    (set! (-> this root) cshape))"]
    if _MARK[0]:
        i = max(k for k, x in enumerate(out) if x.startswith("  (let ((cshape (new 'process 'collide-shape-moving"))
        out[i:] = _marked(out[i:])
    out += ["  (none))",
            # its art, idle particles / sound
            f"(defun {n}-art (({'this'} {n}))",
            f"  (initialize-skeleton this *{n}-sg* '())",
            "  (logior! (-> this mask) (process-mask collectable))"]
    out += _life_init(a)
    out += ["  (none))"]
    # placed
    out += [f"(defmethod init-from-entity! ((this {n}) (arg0 entity-actor))",
            f"  ({n}-shape this)",
            "  (process-drawable-from-entity! this arg0)",
            f"  ({n}-art this)"]
    out += _sync_init(a)
    out += ["  (transform-post)",
            "  (nav-mesh-connect this (-> this root) (the-as nav-control #f))"]   # (nav enemies keep out)
    if saved:
        # collected before (saved): counted again for this session, then hidden
        out += ["  (cond",
                "    ((and (-> this entity) (logtest? (-> this entity extra perm status) (entity-perm-status complete)))"]
        if a.col_count:
            out += [f"     (+! *{n}-count* 1)"]
        out += [f"     (go {n}-collected))",
                f"    (else (go {n}-idle)))"]
    else:
        out += [f"  (go {n}-idle)"]
    out += ["  (none))"]
    # released by a crate (Crate: Custom contents): at its position, its game task
    out += [f"(defbehavior {n}-init-by-other {n} ((pos vector) (task int))",
            f"  ({n}-shape self)",
            "  (set! (-> self root trans quad) (-> pos quad))",
            "  (quaternion-identity! (-> self root quat))",
            "  (vector-identity! (-> self root scale))",
            "  (set! (-> self spawn-task) task)",
            f"  ({n}-art self)"]
    if sync:
        out += ["  (set! (-> self sync-speed) 1.0)"]
    out += ["  (transform-post)",
            f"  (go {n}-idle)",
            "  (none))"]
    return out


def level_part_objects(scene, objs):
    """Level particle files (.o) the placed custom actors' particle groups need."""
    from .. import custom_actors as CA
    from .particles_export import game_copies, ca_copies_ok
    gc = game_copies(scene, objs)
    copied = gc.names if gc is not None else {}
    out = []
    for n in level_models(scene, objs):
        a = CA.actor_by_name(scene, n)
        if a is not None:
            for g in CA.part_groups(a, objs):
                if g in copied and ca_copies_ok(a):
                    continue                      # (the level's copy: in its code)
                pf = CA.part_file(g) if g else ""
                if pf and f"{pf}.o" not in out:
                    out.append(f"{pf}.o")
    return out


def crate_gc(scene, a):
    """The Crate template: a child of the game's crate (breaking by its crate-type, bouncing, pickups,
    dark eco explosion all the game's) with this art group and its collision."""
    from .. import custom_actors as CA
    n, anims, art = _art(a)
    prims = coll_prims(a)
    b = CA.bounds(a)
    content = crate_content(a, scene)
    out = ["", f";; ---- custom actor {n} (OpenGOAL Actors tab: Crate) ----",
           f"(deftype {n} (crate)", f"  ({' '.join(_sync_fields(a))}))",
           _def_actor(a, n, b, art, anims)] + _exploder_lines(a, n) + [
           # params-init: the game's, with this collision (crate kind, carries Jak)
           f"(defmethod params-init ((this {n}) (arg0 entity))",
           "  (stack-size-set! (-> this main-thread) 128)",
           "  (logior! (-> this mask) (process-mask crate))",
           "  (let ((cshape (new 'process 'collide-shape-moving this (collide-list-enum usually-hit-by-player))))",
           "    (set! (-> cshape dynam) (copy *standard-dynamics* 'process))",
           "    (set! (-> cshape reaction) default-collision-reaction)",
           "    (set! (-> cshape no-reaction) (the (function collide-shape-moving collide-shape-intersect vector vector none) nothing))",
           "    (alloc-riders cshape 1)",
           f"    (let ((group (new 'process 'collide-shape-prim-group cshape (the uint {len(prims)}) 0)))",
           "      (set! (-> group prim-core collide-as) (collide-kind crate blue-eco-suck))",
           "      (set! (-> group collide-with) (collide-kind target))",
           "      (set! (-> group prim-core action) (collide-action solid rider-plat-sticky))",
           "      (set! (-> group prim-core offense) (collide-offense touch))",
           ] + _group_sphere(main_sphere(a, b)) + [
           "      (set-root-prim! cshape group)"]
    for p in prims:
        if p["kind"] == "mesh":
            out += [f"      (let ((prim (new 'process 'collide-shape-prim-mesh cshape (the uint {p['mesh']}) (the uint 0))))"]
            sphere = f"0.0 0.0 0.0 (meters {_f(b)})"
        else:
            x, y, z, r = p["sphere"]
            out += ["      (let ((prim (new 'process 'collide-shape-prim-sphere cshape (the uint 0))))"]
            sphere = f"(meters {_f(x)}) (meters {_f(y)}) (meters {_f(z)}) (meters {_f(r)})"
        out += ["        (set! (-> prim prim-core collide-as) (collide-kind crate blue-eco-suck))",
                "        (set! (-> prim collide-with) (collide-kind target))",
                "        (set! (-> prim prim-core action) (collide-action solid rider-plat-sticky))",
                "        (set! (-> prim prim-core offense) (collide-offense touch))",
                f"        (set! (-> prim transform-index) {p['joint']})",
                f"        (set-vector! (-> prim local-sphere) {sphere})",
                "        (append-prim group prim))"]
    out[-1] += ")"
    out += [f"    (set! (-> cshape nav-radius) {_nav_radius(a)})"] + _nav_none(a) + [
            "    (backup-collide-with-as cshape)",
            "    (set! (-> this root) cshape))"]
    if _MARK[0]:
        i = max(k for k, x in enumerate(out) if x.startswith("  (let ((cshape (new 'process 'collide-shape-moving"))
        out[i:] = _marked(out[i:])
    out += ["  (set! (-> this fact) (new 'process 'fact-info this (pickup-type eco-pill-random) (-> *FACT-bank* default-pill-inc)))",
            "  (let ((perm (-> this entity extra perm)))",
            "    (set! (-> this fact pickup-amount) (fmax 0.0 (- (-> this fact pickup-amount) (the float (-> perm user-int8 1))))))",
            "  (when (and (-> this entity) (logtest? (-> this entity extra perm status) (entity-perm-status complete)))",
            "    (set! (-> this fact pickup-type) (pickup-type eco-pill-random))",
            "    (set! (-> this fact pickup-amount) 0.0))"]
    if content:
        # its custom collectable instead of the placed contents (released by die)
        out += ["  (set! (-> this fact pickup-type) (pickup-type none))",
                "  (set! (-> this fact pickup-amount) 0.0)"]
    out += ["  (when arg0",
            "    (process-drawable-from-entity! this (the-as entity-actor arg0))",
            "    (logclear! (-> this mask) (process-mask actor-pause)))",
            "  (let ((kind (res-lump-struct (-> this entity) 'crate-type symbol)))",
            "    (set! (-> this look) (if kind kind 'wood))",
            "    (set! (-> this defense) (-> this look)))",
            "  (none))",
            # art-init: this model; the offense by its type / options (on every prim)
            f"(defmethod art-init ((this {n}))",
            f"  (initialize-skeleton this *{n}-sg* '())",
            "  (when (and (= (-> this look) 'darkeco) (= (-> this fact pickup-type) (pickup-type eco-pill-random)))",
            "    (set! (-> this fact pickup-type) (pickup-type none))",
            "    (set! (-> this fact pickup-amount) 0.0))",
            "  (let ((off (cond",
            "               ((logtest? (fact-options indestructible) (-> this fact options)) (collide-offense indestructible))",
            "               ((logtest? (-> this fact options) (fact-options strong-attack)) (collide-offense strong-attack))",
            "               ((logtest? (-> this fact options) (fact-options normal-attack)) (collide-offense normal-attack))",
            "               ((= (-> this look) 'steel) (collide-offense indestructible))",
            "               ((= (-> this look) 'iron) (collide-offense normal-attack))",
            "               (else (collide-offense touch))))",
            "        (g (the-as collide-shape-prim-group (-> this root root-prim))))",
            "    (set! (-> g prim-core offense) off)",
            "    (dotimes (i (-> g num-prims))",
            "      (set! (-> g prims i prim-core offense) off)))",
            "  (set! (-> this base quad) (-> this root trans quad))"]
    out += _life_init(a) + _sync_init(a)
    out += ["  (crate-post)",
            "  (nav-mesh-connect this (-> this root) (the-as nav-control #f))",
            "  this)"]
    tick = _life_tick(a)
    if anims or tick:
        # waiting: its idle animation (the game's crates sleep, still), particles and sound
        out += [f"(defstate wait ({n})",
                "  :virtual #t"]
        if tick:
            out += ["  :trans", "    (behavior ()"] + tick
            out[-1] += ")"
        out += ["  :code", "    (behavior ()"]
        out += _idle_loop(a, f"{n}-{_idle_ja(a, anims)}") if anims else ["      (loop (suspend)))"]
        out += ["  :post ja-post)"]
    die = _die_lines(a, n, anims, post=True)
    if die or content:
        # breaking: its own dying first, its custom contents, then the game's (break sound / particles,
        # pickups; a crate already broken when the level loads skips them)
        out += [f"(defstate die ({n})",
                "  :virtual #t",
                "  :code",
                "    (behavior ((arg0 symbol) (arg1 int))",
                "      (when (not arg0)",
                "        (clear-collide-with-as (-> self root))"]
        out += _die_lines(a, n, anims, ind="        ", post=True)
        if content:
            out += [f"        (process-spawn {content} (-> self root trans) (the-as int (-> self entity extra perm task)) "
                    ":to *entity-pool*)"]
        out[-1] += ")"
        out += ["      ((the-as (function symbol int none :behavior crate) (-> (method-of-type crate die) code)) arg0 arg1)))"]
    return out


def crate_content(a, scene=None):
    """The custom collectable a crate releases ('' when none / not a collectable)."""
    from .. import custom_actors as CA
    if a.template != "crate" or not a.crate_custom:
        return ""
    c = CA.actor_by_name(scene or bpy.context.scene, CA.clean(a.crate_custom))
    return CA.clean(c.name) if c is not None and c.template == "collectable" else ""


def button_gc(scene, a):
    """The Button template: a child of the game's basebutton with this art group, its press animation
    (up at frame 0, down at the end: basebutton seeks it forward / back) and its collision."""
    from .. import custom_actors as CA
    n, anims, art = _art(a)
    press = anim_name(a.button_press) if a.button_press and anim_name(a.button_press) in anims else (anims[0] if anims else "")
    pi = anims.index(press) + 2 if press in anims else 2
    prims = [dict(p, touch="NONE", attack="NONE", solid="RIDE") for p in coll_prims(a)]
    b = CA.bounds(a)
    # idle / pressing / pressed (Button panel): idle and pressed loops need the press animation to go back to
    press_ja = f"{press}-ja" if press in anims else ""
    idle_ja = _track_ja(anims, a.button_idle_anim) if press_ja else ""
    down_ja = _track_ja(anims, a.button_pressed_anim) if press_ja else ""
    idle_ja = "" if idle_ja == press_ja else idle_ja
    snd = a.button_press_sound.strip() if sound_ok(a.button_press_sound) else ""
    snd_l = [f'(sound-play "{snd}")'] if snd else []
    own_snd = snd != "silo-button"                           # (else the game's states play it)
    ppart = part_ref(a, a.button_press_part)          # (.blend groups / the level's copies too)
    dpart = part_ref(a, a.button_down_part)
    dsnd = a.button_down_sound.strip() if sound_ok(a.button_down_sound) else ""
    down_fx = bool(dpart or dsnd)
    fields = ["  ((down-part  sparticle-launch-control)", "   (down-sound ambient-sound)))"] if down_fx else ["  ())"]
    down_init = []
    if dpart:
        down_init.append(f"  (set! (-> this down-part) (create-launch-control {dpart} this))")
    if dsnd:
        down_init.append(f"  (set! (-> this down-sound) (new 'process 'ambient-sound (static-sound-spec \"{dsnd}\" "
                         ":fo-max 15) (-> this root trans)))")
    out = ["", f";; ---- custom actor {n} (OpenGOAL Actors tab: Button) ----",
           f"(deftype {n} (basebutton)"] + fields + [
           f"(def-actor {n} :bounds (0 0 0 {_f(b)}) :art ({' '.join(art)}))"] + _exploder_lines(a, n)
    if down_fx:
        # (its own launch control / sound: moved with the process heap, freed with it, as the game's gnawer)
        out += [f"(defmethod relocate ((this {n}) (offset int))",
                "  (if (nonzero? (-> this down-part)) (&+! (-> this down-part) offset))",
                "  (if (nonzero? (-> this down-sound)) (&+! (-> this down-sound) offset))",
                "  (call-parent-method this offset))",
                f"(defmethod deactivate ((this {n}))",
                "  (if (nonzero? (-> this down-part)) (kill-and-free-particles (-> this down-part)))",
                "  (if (nonzero? (-> this down-sound)) (stop! (-> this down-sound)))",
                "  ((method-of-type basebutton deactivate) this)",
                "  (none))"]
    out += [f"(defmethod basebutton-method-26 ((this {n}))",
            f"  (initialize-skeleton this *{n}-sg* '())"] + _life_init(a) + down_init + [
           "  (logior! (-> this skel status) (janim-status inited))",
           "  (ja-channel-set! 1)",
           "  (let ((ch (-> this skel root-channel 0))",
           f"        (anim (the-as art-joint-anim (-> this draw art-group data {pi}))))",
           "    (joint-control-channel-group-eval! ch anim num-func-identity)",
           "    (set! (-> ch frame-num) (if (-> this down?) (the float (+ (-> anim data 0 length) -1)) 0.0)))",
           f"  (set! (-> this anim-speed) {_f(a.button_speed)})",
           "  (update-transforms! (-> this root))",
           "  (ja-post)",
           "  (none))",
           f"(defmethod basebutton-method-27 ((this {n}))"]
    out += _collide_lines(prims, b, ride=True, a=a)
    out += ["  (-> this root))"]
    # how it is pressed (Button panel): the game's up-idle with the attack modes Jak's attacks / a yellow eco
    # shot send with 'attack (target-send-attack: its danger-mode; projectile: 'eco-yellow), touch / Flut Flut
    # ('ridden), a nav enemy close
    press = ["(basebutton-method-29 self (-> self event-going-down) (-> self notify-actor))"] + snd_l + [
             "(go-virtual basebutton-going-down)"]
    rider = ("(eq? (handle->process (-> (the-as collide-sticky-rider (-> block param 0)) rider-handle)) *target*)")
    move_to = "        (('move-to) (move-to-vec-or-quat! self (the-as vector (-> block param 0)) (the-as quaternion (-> block param 1))))"
    plain = [m for on, m in ((a.button_flop, "'flop"), (a.button_punch, "'punch"), (a.button_uppercut, "'uppercut"),
                             (a.button_spin, "'spin"), (a.button_spin, "'spin-air"), (a.button_yellow, "'eco-yellow")) if on]
    red = [s for m in CA.button_red_modes(a) for s in (("'spin", "'spin-air") if m == "spin" else (f"'{m}",))]
    # the Flut Flut's attacks: both send 'flut-attack (target-flut.gc: target-danger-set! in target-flut-running-attack /
    # target-flut-air-attack; the air attack's landing: a touch-tracker with 'flut-attack); one of them: Jak's state
    fways = CA.button_flut_ways(a)
    fstates = [s for w, ss in (("air", ("target-flut-air-attack", "target-flut-air-attack-hit-ground")),
                               ("run", ("target-flut-running-attack",))) if w in fways for s in ss]
    clauses = []                                      # (attack modes, condition or None)
    if plain:
        clauses.append((plain, None))
    if red:
        # (Jak's red eco, as the game tests it for his attacks: target.gc)
        clauses.append((red, "(and *target* (= (-> *target* fact eco-type) (pickup-type eco-red)) (>= (-> *target* fact eco-level) 1.0))"))
    if fstates:
        both = "air" in fways and "run" in fways
        clauses.append((["'flut-attack"], None if both else
                        "(and *target* " + (f"(= (-> *target* next-state name) '{fstates[0]})" if len(fstates) == 1 else
                                            "(or " + " ".join(f"(= (-> *target* next-state name) '{s})" for s in fstates) + ")")
                        + ")"))
    if a.button_nav:
        # (nav enemies walk the nav mesh, they don't touch its collision: one of them close to it)
        out += [f"(defbehavior {n}-nav-on? {n} ()",
                "  (search-process-tree *entity-pool*",
                f"                       (lambda :behavior {n} ((p process-tree))",
                "                         (and (type-type? (-> p type) nav-enemy)",
                # (not a dying one: a killed enemy stays a while, playing nav-enemy-die, where it fell)
                "                              (not (and (-> (the-as process p) state) (= (-> (the-as process p) state name) 'nav-enemy-die)))",
                "                              (let ((d (vector-! (new 'stack-no-clear 'vector) (-> (the-as process-drawable p) root trans) (-> self root trans))))",
                f"                                (and (< (fabs (-> d y)) (meters 2)) (< (vector-xz-length d) (meters {_f(a.button_nav_radius)}))))))))"]
    out += [f"(defstate basebutton-up-idle ({n})",
            "  :virtual override",
            "  :event",
            "    (behavior ((proc process) (argc int) (message symbol) (block event-message-block))",
            "      (case message"]
    if len(clauses) == 1 and len(clauses[0][0]) == 1 and clauses[0][1] is None:
        out += ["        (('attack)",
                f"         (when (= (-> block param 1) {clauses[0][0][0]})"] + [f"           {x}" for x in press]
        out[-1] += "))"
    elif clauses:
        out += ["        (('attack)",
                "         (case (-> block param 1)"]
        for modes, cond in clauses:
            if cond is None:
                out += [f"           (({' '.join(modes)})"] + [f"            {x}" for x in press]
                out[-1] += ")"
            else:
                out += [f"           (({' '.join(modes)})", f"            (when {cond}"]
                out += [f"              {x}" for x in press]
                out[-1] += "))"
        out[-1] += "))"
    flut_touch = "touch" in fways
    if a.button_touch or flut_touch:
        cond = "#t" if a.button_touch else "(= (send-event *target* 'query 'mode) 'flut)"
        out += ["        (('ridden)",
                f"         (when (and {rider} {cond})"] + [f"           {x}" for x in press]
        out[-1] += "))"
    out += [f"        (('trigger) {' '.join(snd_l + ['(go-virtual basebutton-going-down)'])})", move_to + "))"]
    out += ["  :enter (behavior () (press! self #f))"]
    if _life(a)["isnd"]:
        out += ["  :exit (behavior () (if (nonzero? (-> self sound)) (stop! (-> self sound))))"]   # (idle: while up)
    ride = a.button_touch or flut_touch or idle_ja       # (who stands on it: 'ridden / carried while it moves)
    if a.button_nav:
        out += ["  :trans",
                "    (behavior ()",
                "      (rider-trans)" if ride else "      (if (-> self move-to?) (rider-trans))",
                f"      (when ({n}-nav-on?)"] + [f"        {x}" for x in press]
        out[-1] += "))"
    elif ride:
        out += ["  :trans rider-trans"]
    else:
        out += ["  :trans (behavior () (if (-> self move-to?) (rider-trans)))"]
    if idle_ja:
        out += ["  :code",
                "    (behavior ()",
                f"      (ja :group! {n}-{idle_ja} :num! min)",
                "      (loop",
                "        (suspend)",
                "        (ja :num! (loop!))))"]
    else:
        out += ["  :code anim-loop"]
    out += _btn_post(idle_ja, _life_tick(a))
    # pressing: its particles, sound, from the idle back to the press animation
    if own_snd or ppart or idle_ja:
        out += [f"(defstate basebutton-going-down ({n})", "  :virtual override"]
        if own_snd:
            out += ["  :event",
                    "    (behavior ((proc process) (argc int) (message symbol) (block event-message-block))",
                    "      (case message",
                    f"        (('untrigger) {' '.join(snd_l + ['(go-virtual basebutton-going-up)'])})", move_to + "))"]
        if ppart:
            out += ["  :enter",
                    "    (behavior ()",
                    "      (press! self #t)",
                    f"      (process-spawn part-tracker :init part-tracker-init {ppart} -1 #f #f #f (-> self root trans) :to *entity-pool*))"]
        if idle_ja:
            out += ["  :code",
                    "    (behavior ()",
                    f"      (if (ja-group? {n}-{press_ja})",
                    "        (ja-no-eval :num! (seek! max (-> self anim-speed)))",
                    f"        (ja-no-eval :group! {n}-{press_ja} :num! (seek! max (-> self anim-speed)) :frame-num 0.0))",
                    "      (until (ja-done? 0)",
                    "        (suspend)",
                    "        (ja :num! (seek! max (-> self anim-speed))))",
                    "      (basebutton-method-29 self (-> self event-down) (-> self notify-actor))",
                    "      (go-virtual basebutton-down-idle))"]
        out[-1] += ")"
    # pressed: its loop, particles, sound (no animation: the press animation's last frame)
    if own_snd or down_ja or down_fx:
        out += [f"(defstate basebutton-down-idle ({n})", "  :virtual override"]
        if own_snd:
            out += ["  :event",
                    "    (behavior ((proc process) (argc int) (message symbol) (block event-message-block))",
                    "      (case message",
                    f"        (('untrigger) {' '.join(snd_l + ['(go-virtual basebutton-going-up)'])})", move_to + "))"]
        if dsnd:
            out += ["  :exit (behavior () (if (nonzero? (-> self down-sound)) (stop! (-> self down-sound))))"]
        if down_ja:
            out += ["  :trans rider-trans"]
        out += ["  :code",
                "    (behavior ()",
                "      (set-time! (-> self state-time))"]
        if down_ja:
            out += [f"      (ja :group! {n}-{down_ja} :num! min)"]
        out += ["      (until (and (!= (-> self timeout) 0.0) (time-elapsed? (-> self state-time) (the int (* 300.0 (-> self timeout)))))",
                "        (suspend)" + (")" if not down_ja else "")]
        if down_ja:
            out += ["        (ja :num! (loop!)))"]
        out += ["      (basebutton-method-29 self (-> self event-going-up) (-> self notify-actor))"] + [f"      {x}" for x in snd_l] + [
                "      (go-virtual basebutton-going-up))"]
        tick = []
        if dpart:
            tick.append("      (if (nonzero? (-> self down-part)) (spawn (-> self down-part) (-> self root trans)))")
        if dsnd:
            tick.append("      (if (nonzero? (-> self down-sound)) (update! (-> self down-sound)))")
        out += _btn_post(down_ja, tick)
    # back up: from the pressed loop to the press animation's last frame, played back
    if own_snd or down_ja:
        out += [f"(defstate basebutton-going-up ({n})", "  :virtual override"]
        if own_snd:
            out += ["  :event",
                    "    (behavior ((proc process) (argc int) (message symbol) (block event-message-block))",
                    "      (case message",
                    move_to,
                    f"        (('trigger) {' '.join(snd_l + ['(go-virtual basebutton-going-down)'])})))"]
        if down_ja:
            out += ["  :code",
                    "    (behavior ()",
                    f"      (if (ja-group? {n}-{press_ja})",
                    "        (ja-no-eval :num! (seek! 0.0 (-> self anim-speed)))",
                    f"        (ja-no-eval :group! {n}-{press_ja} :num! (seek! 0.0 (-> self anim-speed)) :frame-num max))",
                    "      (until (ja-done? 0)",
                    "        (suspend)",
                    "        (ja :num! (seek! 0.0 (-> self anim-speed))))",
                    "      (basebutton-method-29 self (-> self event-up) (-> self notify-actor))",
                    "      (go-virtual basebutton-up-idle))"]
        out[-1] += ")"
    return out


def _btn_post(anim, tick):
    """A button state's post: the game's move-to; animated (anim): its riders / collision follow each frame."""
    out = ["  :post",
           "    (behavior ()",
           "      (when (-> self move-to?)",
           "        (set! (-> self move-to?) #f)",
           "        (set! (-> self root trans quad) (-> self move-to-pos quad))",
           "        (quaternion-copy! (-> self root quat) (-> self move-to-quat))"]
    if anim:
        out[-1] += ")"
        out += ["      (rider-post)"]
    else:
        out += ["        (rider-post))"]
    out += tick
    out[-1] += "))"
    return out


def platform_gc(scene, a):
    """The Platform template: a child of the game's plat (path, sync, bounce, riders) with this art
    group and its exported collision."""
    from .. import custom_actors as CA
    n, anims, art = _art(a)
    # plat's riders: solid collision carries Jak (rider-plat-sticky), as on the game's platforms
    prims = [dict(p, touch="NONE", attack="NONE", solid="RIDE" if p["solid"] == "SOLID" else p["solid"])
             for p in coll_prims(a)]
    b = CA.bounds(a)
    blue = a.plat_blue
    lf = _life(a)
    out = ["", f";; ---- custom actor {n} (OpenGOAL Actors tab: Platform{', blue eco' if blue else ''}) ----",
           f"(deftype {n} ({'plat-eco' if blue else 'plat'})", "  ())",
           _def_actor(a, n, b, art, anims)] + _exploder_lines(a, n) + [
           f"(defmethod get-unlit-skel (({'this'} {n}))", f"  *{n}-sg*)"]
    if blue:
        # lit and unlit: the same model (the game's eco platform swaps to a glowing one)
        out += [f"(defmethod get-lit-skel (({'this'} {n}))", f"  *{n}-sg*)"]
    # particles (baseplat's part, spawned by plat-post): Idle particles, else Eco particles or none
    group = lf["ipart"] or ("group-standard-plat" if a.plat_particles else "")
    if blue:
        # (plat-eco makes the standard ones at init, then calls baseplat-method-26)
        out += [f"(defmethod baseplat-method-26 ((this {n}))",
                "  (when (nonzero? (-> this part))",
                "    (kill-and-free-particles (-> this part))",
                "    (set! (-> this part) (the-as sparticle-launch-control 0)))"]
        if group:
            out += [f"  (set! (-> this part) (create-launch-control {group} this))"]
        out += _life_init(a)[1:] if lf["ipart"] else _life_init(a)
        out += ["  (none))"]
    elif lf["ipart"] or not a.plat_particles:          # (Eco particles alone: plat's own method)
        out += [f"(defmethod baseplat-method-25 ((this {n}))"]
        if group:
            out += [f"  (let ((v0-0 (create-launch-control {group} this))) (set! (-> this part) v0-0) (the-as sparticle-launch-group v0-0)))"]
        else:
            out += ["  (the-as sparticle-launch-group 0))"]
        if lf["isnd"]:
            out += [f"(defmethod baseplat-method-26 ((this {n}))"] + _life_init(a)[-1:] + ["  (none))"]
    if lf["isnd"] or follows_rotation(a):
        # (baseplat-method-20: each frame, plat-post / plat-idle; the game's spawns the particles unturned)
        out += [f"(defmethod baseplat-method-20 ((this {n}))",
                f"  (if (nonzero? (-> this part)) {part_spawn(a, 'this')})" if follows_rotation(a) else
                f"  ((method-of-type {'plat-eco' if blue else 'plat'} baseplat-method-20) this)"]
        if lf["isnd"]:
            out += ["  (if (nonzero? (-> this sound)) (update! (-> this sound)))"]
        out += ["  (none))"]
    out += [f"(defmethod baseplat-method-24 ((this {n}))"]
    out += _collide_lines(prims, b, ride=True, a=a, extra_kind="blue-eco-suck" if blue else "")
    out += ["  (if (-> this entity) (nav-mesh-connect this (-> this root) (the-as nav-control #f)))",
            "  0", "  (none))"]
    if blue:
        # its idle without the game's misty hint; still until blue eco wakes it
        out += [f"(defstate plat-idle ({n})",
                "  :virtual #t",
                "  :trans",
                "    (behavior ()",
                "      (when (and *target* (>= (-> self notice-dist) (vector-vector-distance (-> self root trans) (-> *target* control trans)))",
                "                 (send-event *target* 'query 'powerup (pickup-type eco-blue)))",
                "        (send-to-all (-> self link) 'wake)",
                "        (go-virtual plat-path-active (the-as plat #f)))",
                "      (baseplat-method-20 self)))"]
    elif anims:
        # still (no path): its idle animation keeps playing (the game's platforms sleep)
        out += [f"(defstate plat-idle ({n})",
                "  :virtual #t",
                "  :code",
                "    (behavior ()",
                "      (loop",
                "        (ja :num! (loop!))",
                "        (plat-trans)",
                "        (rider-post)",
                "        (suspend))))"]
    return out


def rigid_gc(scene, a):
    """The Rigid body template: a child of the game's rigid-body-platform (buoyancy at control points, Jak's
    weight / bonks / flops push it) floating at its placed height (+ a wave) or on the ocean / its water
    actor, its constants from the template, collision like a Basic actor's (riders; hurts / deadly touch,
    breaks when attacked)."""
    from .. import custom_actors as CA
    n, anims, art = _art(a)
    prims = [dict(p, solid="RIDE" if p["solid"] == "SOLID" else p["solid"]) for p in coll_prims(a)]
    b = CA.bounds(a)
    bits = 0
    for p in flag_prims(a):                    # (variants: every one's)
        bits |= _bits(p)
    hurt = bits & 3
    breaks = bool(bits & 16)
    boom = explodes(a)
    dies = breaks or boom
    placed = a.rb_float == "PLACED"
    snd = f'"{a.rb_sound.strip()}"' if sound_ok(a.rb_sound) else "#f"
    ix, iy, iz = a.rb_inertia
    cx, cy, cz = a.rb_cm
    out = ["", f";; ---- custom actor {n} (OpenGOAL Actors tab: Rigid body) ----",
           f"(deftype {n} (rigid-body-platform)",
           "  ((anchor-point vector :inline)",
           "   (float-height float))",
           f"  (:states {n}-die))" if dies else "  )",
           _def_actor(a, n, b, art, anims)] + _exploder_lines(a, n) + [
           f"(define *{n}-constants*",
           "  (new 'static 'rigid-body-platform-constants",
           f"       :drag-factor {_f(a.rb_drag)} :buoyancy-factor {_f(a.rb_buoyancy)} :max-buoyancy-depth (meters {_f(a.rb_max_depth)})",
           f"       :gravity-factor {_f(a.rb_gravity_factor)} :gravity (meters {_f(a.rb_gravity)}) :player-weight (meters {_f(a.rb_weight)})",
           f"       :player-bonk-factor {_f(a.rb_bonk)} :player-dive-factor {_f(a.rb_dive)}",
           f"       :player-force-distance (meters {_f(a.rb_force_dist)}) :player-force-clamp (meters {_f(a.rb_force_clamp)})",
           f"       :player-force-timeout (seconds {_f(a.rb_force_timeout)}) :explosion-force (meters {_f(a.rb_explosion)})",
           f"       :linear-damping {_f(a.rb_lin_damp)} :angular-damping {_f(a.rb_ang_damp)}",
           f"       :control-point-count {int(a.rb_points)} :mass {_f(a.rb_mass)}",
           f"       :inertial-tensor-x (meters {_f(ix)}) :inertial-tensor-y (meters {_f(iy)}) :inertial-tensor-z (meters {_f(iz)})",
           f"       :cm-joint-x (meters {_f(cx)}) :cm-joint-y (meters {_f(cy)}) :cm-joint-z (meters {_f(cz)})",
           f"       :idle-distance (meters {_f(a.rb_idle_dist)}) :platform #t :sound-name {snd}))"]
    if placed:
        # the surface: its placed height (+ the offset, + a wave like the tar platforms)
        wave = (f" (* (meters {_f(a.rb_wave)}) (cos (* 109.22667 (+ (* 60.0 arg1) (* 0.03 (-> arg0 x)) (* 0.03 (-> arg0 z))))))"
                if a.rb_wave > 0 else "")
        out += [f"(defmethod rigid-body-platform-method-22 ((this {n}) (arg0 vector) (arg1 float))",
                f"  (+ (-> this float-height) (-> this float-height-offset){wave}))"]
    if a.rb_anchor:
        out += [f"(defmethod rigid-body-platform-method-23 ((this {n}) (arg0 float))",
                "  (call-parent-method this arg0)",
                "  (rigid-body-platform-method-27 this (-> this anchor-point))",
                "  0",
                "  (none))"]
    out += [f"(defmethod rigid-body-platform-method-30 ((this {n}))"]
    out += _collide_lines(prims, b, ride=True, a=a)
    out += ["  0", "  (none))",
            f"(defmethod rigid-body-platform-method-31 ((this {n}))",
            f"  (initialize-skeleton this *{n}-sg* '())",
            f"  (rigid-body-platform-method-29 this *{n}-constants*)",
            "  (set! (-> this float-height) (-> this entity extra trans y))",
            f"  (set! (-> this float-height-offset) (meters {_f(a.rb_offset)}))",
            "  (let ((n (-> this info control-point-count)))",
            "    (dotimes (i n)",
            "      (let ((cp (-> this control-point-array data i))",
            "            (ang (* 65536.0 (/ (the float i) (the float n)))))",
            f"        (set-vector! (-> cp local-pos) (* (meters {_f(a.rb_radius)}) (sin ang)) (meters {_f(a.rb_point_y)})"
            f" (* (meters {_f(a.rb_radius)}) (cos ang)) 1.0))))",
            "  (set! (-> this anchor-point quad) (-> this root-overlay trans quad))",
            "  (nav-mesh-connect this (-> this root-overlay) (the-as nav-control #f))"]
    out += _life_init(a)
    out += ["  0", "  (none))"]
    # events: the game's (bonk, flop, riding ...), then its collision reactions
    me = "(the-as collide-shape-moving (-> self root))"
    out += [f"(defbehavior {n}-event {n} ((proc process) (argc int) (message symbol) (block event-message-block))",
            "  (rigid-body-platform-event-handler proc argc message block)",
            "  (case message"]
    if boom:
        out += [f"    (('explode) ({n}-explode) (go {n}-die))"]
    if hurt:
        out += ["    (('touch)",
                "     (let ((e (the-as touching-shapes-entry (-> block param 0))))",
                "       (when (and e (= proc *target*))",
                "         (cond",
                f"           ((prims-touching? e {me} (the uint 2))",
                "            (send-event proc 'attack-invinc e (static-attack-info ((mode 'death)))))",
                f"           ((prims-touching? e {me} (the uint 1))",
                "            (send-event proc 'attack e (new 'static 'attack-info)))))))"]
    if breaks:
        out += ["    (('attack)",
                "     (let ((e (the-as touching-shapes-entry (-> block param 0))))",
                f"       (if (and e (prims-touching? e {me} (the uint 16))) (go {n}-die))))"]
    out[-1] += "))"
    # its post: the game's (simulation, riders), its particles / sound, touch overlaps
    out += [f"(defbehavior {n}-post {n} ()",
            "  (rigid-body-platform-post)"]
    out += _life_tick(a, ind="  ")
    if hurt:
        out += ["  (let ((o (new 'stack-no-clear 'overlaps-others-params)))",
                "    (set! (-> o options) (the uint 1))",
                "    (set! (-> o tlist) *touching-list*)",
                "    (find-overlapping-shapes (-> self root-overlay) o))"]
    out += ["  (none))"]
    loop = ["    (behavior ()", "      (loop", "        (ja :num! (loop!))", "        (suspend)))"] if anims else []
    out += [f"(defstate rigid-body-platform-idle ({n})",
            "  :virtual #t",
            f"  :event {n}-event"]
    if loop:
        out += ["  :code"] + loop
    tick = _life_tick(a, ind="      ")
    if tick:
        out += ["  :post", "    (behavior ()", "      (ja-post)"] + tick
        out[-1] += ")"
    out[-1] += ")"
    out += [f"(defstate rigid-body-platform-float ({n})",
            "  :virtual #t",
            f"  :event {n}-event"]
    if loop:
        out += ["  :code"] + loop
    out += [f"  :post {n}-post)"]
    if dies:
        out += [f"(defstate {n}-die ({n})",
                "  :code",
                "    (behavior ()",
                "      (clear-collide-with-as (-> self root-overlay))",
                "      (process-entity-status! self (entity-perm-status dead) #t)"]
        out += _die_lines(a, n, anims)
        out += ["      (while (-> self child) (suspend))",
                "      (deactivate self))",
                "  :post ja-post)"]
    return out


def bridge_gc(scene, a):
    """The Rope bridge template: a child of the game's ropebridge with its own tuning (planks, plank length,
    the rope values), a generated rest table (its sag) and the game's init with this skeleton group. The
    game's spring physics, riders, bonks and plank collision (one collision mesh on every plank) as is."""
    from .. import custom_actors as CA
    n, anims, art = _art(a)
    N, L = int(a.br_planks), float(a.br_plank_len)
    total = N * L
    r = total / 2 + 4.0
    mesh = next((p["mesh"] for p in coll_prims(a) if p["kind"] == "mesh"), 0)
    rest = []
    for i in range(1, N + 1):                 # points 1 .. N: (x = local y, y = local z, z / w = velocity)
        t = i / N
        y = -a.br_sag * 4.0 * t * (1.0 - t)
        rest.append(f"       (new 'static 'vector :x (meters {_f(y)}) :y (meters {_f(i * L)}))")
    out = ["", f";; ---- custom actor {n} (OpenGOAL Actors tab: Rope bridge) ----",
           f"(deftype {n} (ropebridge)", "  ())",
           f"(def-actor {n} :bounds (0 0 0 {_f(r)}) :art ({' '.join(art)}))",
           f"(define *{n}-rest-state*",
           f"  (new 'static 'inline-array vector {N}"] + rest
    out[-1] += "))"
    out += [f"(define *{n}-tuning*",
            "  (new 'static 'ropebridge-tuning",
            f"       :num-springs {N} :num-spring-points {N + 1}",
            f"       :col-mesh-indexes (new 'static 'array uint8 {N} {' '.join([str(mesh)] * N)})",
            f"       :view-frustum-radius (meters {_f(r)}) :root-prim-radius (meters {_f(r)})",
            f"       :desired-spring-len (meters {_f(L / 2)})",
            f"       :gravity {_f(a.br_gravity)} :spring-coefficient {a.br_spring:.6f} :spring-mass {a.br_mass:.6f}"
            f" :friction {_f(a.br_friction)}",
            f"       :max-influence-dist (meters {_f(a.br_influence)}) :rider-max-gravity {_f(a.br_rider_gravity)}",
            f"       :max-bonk-influence-dist (meters {_f(a.br_bonk_dist)}) :rider-bonk-force (meters {_f(a.br_bonk_force)})",
            f"       :rider-bonk-min (meters {_f(a.br_bonk_min)}) :rider-bonk-max (meters {_f(a.br_bonk_max)})",
            f"       :normal-board-len (meters {_f(L)}) :bridge-end-to-end-len (meters {_f(total)})",
            f"       :rest-state '*{n}-rest-state*))"]
    holes = CA.bridge_holes(a)
    if holes:
        # holes: no collision there (the game's adds a mesh prim on every plank; the plank's bone still moves)
        solid = [i for i in range(N) if i + 1 not in holes]
        out += [f"(defmethod add-collision-meshes ((this {n}))",
                "  (let* ((cs (-> this root))",
                "         (tu (-> this tuning))",
                f"         (g (new 'process 'collide-shape-prim-group cs (the uint {len(solid)}) 0)))",
                "    (set! (-> g prim-core collide-as) (collide-kind ground-object))",
                "    (set! (-> g collide-with) (collide-kind target))",
                "    (set-vector! (-> g local-sphere) 0.0 0.0 0.0 (-> tu root-prim-radius))",
                "    (set! (-> g transform-index) (+ (/ (-> tu num-springs) 2) 4))",
                "    (set! (-> g prim-core action) (collide-action solid rider-plat-sticky))",
                "    (set-root-prim! cs g)"]
        for i in solid:
            out += [f"    (let ((m (new 'process 'collide-shape-prim-mesh cs (the uint {mesh}) (the uint {i}))))",
                    "      (set! (-> m prim-core action) (collide-action solid rider-plat-sticky))",
                    "      (set! (-> m prim-core collide-as) (collide-kind ground-object))",
                    "      (set! (-> m collide-with) (collide-kind target))",
                    "      (set! (-> m prim-core offense) (collide-offense indestructible))",
                    f"      (set-vector! (-> m local-sphere) 0.0 6144.0 4096.0 18022.4)",
                    f"      (set! (-> m transform-index) {i + 4})",
                    "      (append-prim g m))"]
        out[-1] += ")"
        out += ["  (none))"]
    out += [
            # the game's init (ropebridge.gc) with this tuning and skeleton group
            f"(defmethod init-from-entity! ((this {n}) (arg0 entity-actor))",
            f"  (set! (-> this subtype-name) \"{n}\")",
            "  (set! (-> this subtype) (the-as uint 0))",
            f"  (set! (-> this tuning) *{n}-tuning*)",
            "  (set-time! (-> this agitated-time-stamp))",
            "  (set-time! (-> this bonk-time-stamp))",
            "  (set-time! (-> this attack-flop-time-stamp))",
            "  (set-vector! (-> this extra-trans) 0.0 0.0 (- (/ (-> this tuning bridge-end-to-end-len) 2)) 1.0)",
            "  (set! (-> this do-physics?) #t)",
            "  (let ((cs (new 'process 'collide-shape this (collide-list-enum hit-by-player))))",
            "    (set! (-> this root) cs)",
            "    (alloc-riders cs 3))",
            "  (add-collision-meshes this)",
            "  (process-drawable-from-entity! this arg0)",
            f"  (initialize-skeleton this *{n}-sg* '())",
            "  (logior! (-> this skel status) (janim-status inited))",
            "  (let ((tu (-> this tuning)))",
            "    (set! (-> this draw bounds w) (-> tu view-frustum-radius))",
            "    (set! (-> this sleep-dist) (+ 40960.0 (/ (-> tu bridge-end-to-end-len) 2))))",
            "  (set! (-> this skel postbind-function) ropebridge-joint-callback)",
            "  (matrix<-transformq+trans! (-> this world-matrix) (the-as transformq (-> this root trans)) (-> this extra-trans))",
            "  (matrix-4x4-inverse! (-> this inv-world-matrix) (-> this world-matrix))",
            "  (set-to-rest-state this)",
            "  (go ropebridge-idle)",
            "  (none))"]
    return out


def actor_gc(scene, a):
    """The custom actor's GOAL for a level's -obs.gc: Basic actor (deftype <name>, def-actor, states,
    init) or Platform (platform_gc); led by the define-extern its idle particles need when they follow its
    rotation. With variants: variant_code."""
    from .. import custom_actors as CA
    if CA.uses_variants(a) and not CA.is_view(a) and len(a.variants):
        return part_extern(a) + variant_code(scene, a)
    return part_extern(a) + _actor_gc(scene, a)


def variant_code(scene, a):
    """A variant actor's code: the template's code made once per variant (each with its own collision data), the
    first variant's kept, with
      - a def-actor per variant (<name>-<variant>: its art group, the same :art list) and the <name>-<anim>-ja
        constants the code uses (def-art-elt <name>-ag: the same indices in every variant),
      - (<name>-variant proc): the placed actor's 'variant lump (a symbol); none / unknown: the first variant (a
        console note), (<name>-variant-skel proc): its skeleton group, used for every *<name>-sg*,
      - each collision setup a case on the variant: every variant's own prims (meshes, spheres, main sphere)."""
    from .. import custom_actors as CA
    import re as _re
    views = CA.variant_views(a)
    n = CA.clean(a.name)
    vnames = [CA.clean(v.variant.name) for v in views]
    texts = []
    _MARK[0] = views
    try:
        for va in views:
            texts.append(_actor_gc(scene, va))
    finally:
        _MARK[0] = None

    def blocks(lines):
        out, cur_ = [], None
        for x in lines:
            if x == _COLL_BEGIN:
                cur_ = []
            elif x == _COLL_END:
                out.append(cur_)
                cur_ = None
            elif cur_ is not None:
                cur_.append(x)
        return out
    per = [blocks(t) for t in texts]
    _n0, _anims0, art0 = _art(views[0])
    dfa = _re.compile(rf"^\(def-actor {_re.escape(n)}(?=[ )])")
    out, k, skip = [], 0, None
    for line in texts[0]:
        if line == _COLL_BEGIN:
            skip = True
            alts = [p[k] if k < len(p) else per[0][k] for p in per]
            out += [f"  (case ({n}-variant this)    ; (each variant's own collision)"]
            for i in range(len(views) - 1, 0, -1):
                out += [f"    (('{vnames[i]})"] + alts[i]
                out[-1] += ")"
            out += ["    (else"] + alts[0]
            out[-1] += "))"
            k += 1
            continue
        if line == _COLL_END:
            skip = None
            continue
        if skip:
            continue
        if dfa.match(line):
            for i, va in enumerate(views):
                own = next((x for x in texts[i] if dfa.match(x)), line)
                out.append(f"(def-actor {n}-{vnames[i]}" + own[len(f"(def-actor {n}"):]
                           + f"    ; variant '{vnames[i]}' ({n}-{vnames[i]}-ag)")
            out += [f"(def-art-elt {n}-ag {n}-{x} {j + 2})    ; (the code's names: the same in every variant)"
                    for j, x in enumerate(art0)]
            cases = " ".join(f"'{v}" for v in vnames)
            out += [f"(defun {n}-variant ((proc process-drawable))",
                    f"  \"The placed {n}'s variant: its 'variant lump; none / unknown: {vnames[0]}.\"",
                    f"  (let ((v (if (-> proc entity) (res-lump-struct (-> proc entity) '{CA.VARIANT_LUMP} symbol))))",
                    "    (case v",
                    f"      (({cases}) v)",
                    "      (else",
                    f"       (if (-> proc entity) (format 0 \"[{n}] ~A: variant ~A unknown, using {vnames[0]}~%\" "
                    "(-> proc name) v))",
                    f"       '{vnames[0]}))))",
                    f"(defun {n}-variant-skel ((proc process-drawable))",
                    "  \"Its variant's skeleton group.\"",
                    f"  (case ({n}-variant proc)"]
            out += [f"    (('{vnames[i]}) *{n}-{vnames[i]}-sg*)" for i in range(1, len(views))]
            out += [f"    (else *{n}-{vnames[0]}-sg*)))"]
            continue
        out.append(line)
    # every *<name>-sg*: the placed one's variant's (this in methods / functions, self in behaviors / states)
    sg = f"*{n}-sg*"
    me = "this"
    for i, line in enumerate(out):
        if line.startswith("(def"):
            me = "self" if line.startswith(("(defbehavior", "(defstate")) else "this"
        if sg in line:
            out[i] = line.replace(sg, f"({n}-variant-skel {me})")
    return out


def _actor_gc(scene, a):
    from .. import custom_actors as CA
    if a.template == "platform":
        return platform_gc(scene, a)
    if a.template == "nav_enemy":
        return nav_enemy_gc(scene, a)
    if a.template == "button":
        return button_gc(scene, a)
    if a.template == "crate":
        return crate_gc(scene, a)
    if a.template == "door":
        return door_gc(scene, a)
    if a.template == "collectable":
        return collectable_gc(scene, a)
    if a.template == "rigid":
        return rigid_gc(scene, a)
    if a.template == "bridge":
        return bridge_gc(scene, a)
    if a.template == "water":
        from .water_gc import water_gc
        return water_gc(scene, a)
    n, anims, art = _art(a)
    idle = f"{n}-{_idle_ja(a, anims)}" if anims else f"{n}-{art[0]}"
    trig = None
    if a.armature and a.trigger_anim not in ("", "NONE"):
        tn = anim_name(a.trigger_anim)
        if tn in anims:
            trig = f"{n}-{tn}-ja"
    prims = coll_prims(a)
    fp = flag_prims(a)                         # (variants: every one's: the code's structure is shared)
    bits = 0
    for p in fp:
        bits |= _bits(p)
    touch_hurt = bits & 3
    touch_trig = bool(bits & 4) and trig
    att_trig = bool(bits & 8) and trig
    breaks = bool(bits & 16)
    boom = explodes(a)                         # 'explode: it explodes (and is gone)
    dies = breaks or boom
    overlap = bool(bits & 7)                   # touch reactions: the actor looks for Jak itself
    ride = any(p["solid"] == "RIDE" for p in fp)    # carries Jak: riders pulled along (like plat)
    b = CA.bounds(a)
    tick = _life_tick(a, ind="  ")
    post = f"{n}-post" if fp or tick else "ja-post"
    states = [f"{n}-idle"] + ([f"{n}-play"] if trig else []) + ([f"{n}-die"] if dies else [])
    fields = (["(root collide-shape-moving :override)"] if fp else []) + _sync_fields(a)
    out = ["", f";; ---- custom actor {n} (OpenGOAL Actors tab: Basic actor) ----",
           f"(deftype {n} (process-drawable)",
           f"  ({' '.join(fields)})",
           f"  (:states {' '.join(states)}))",
           _def_actor(a, n, b, art, anims)]
    out += _exploder_lines(a, n)
    if fp or tick:
        # rider-post / pusher-post: the moved collision carries its riders and pushes Jak away
        out += [f"(defbehavior {n}-post {n} ()",
                "  (ja-post)"]
        out += tick
    if fp:
        if ride:
            # this frame's bones now (else they only update after the post): the riders follow them
            out += ["  (do-joint-math! self)"]
        out += ["  (let ((cs (-> self root)))",
                "    (update-transforms! cs)"]
        if ride:
            out += ["    (pull-riders! cs)"]
        out += ["    (do-push-aways! cs))"]
        if overlap:
            out += ["  (let ((o (new 'stack-no-clear 'overlaps-others-params)))",
                    "    (set! (-> o options) (the uint 1))",
                    "    (set! (-> o tlist) *touching-list*)",
                    "    (find-overlapping-shapes (-> self root) o))"]
    if fp or tick:
        out += ["  (none))"]
    event = bool(trig or touch_hurt or touch_trig or att_trig or breaks or boom)
    if event:
        play = f"(if (not (= (-> self state) {n}-play)) (go {n}-play))"
        me = "(the-as collide-shape-moving (-> self root))"
        out += [f"(defbehavior {n}-event {n} ((proc process) (argc int) (message symbol) (block event-message-block))",
                "  (case message"]
        if trig:
            out += [f"    (('trigger) (go {n}-play))"]
        if boom:
            out += [f"    (('explode) ({n}-explode) (go {n}-die))"]
        if touch_hurt or touch_trig:
            out += ["    (('touch)",
                    "     (let ((e (the-as touching-shapes-entry (-> block param 0))))",
                    "       (when (and e (= proc *target*))"]
            if touch_hurt:
                out += ["         (cond",
                        f"           ((prims-touching? e {me} (the uint 2))",
                        "            (send-event proc 'attack-invinc e (static-attack-info ((mode 'death)))))",   # (as lava pools)
                        f"           ((prims-touching? e {me} (the uint 1))",
                        "            (send-event proc 'attack e (new 'static 'attack-info))))"]
            if touch_trig:
                out += [f"         (if (prims-touching? e {me} (the uint 4)) {play})"]
            out[-1] += ")))"
        if att_trig or breaks:
            out += ["    (('attack)",
                    "     (let ((e (the-as touching-shapes-entry (-> block param 0))))",
                    "       (when e"]
            if breaks:
                out += [f"         (if (prims-touching? e {me} (the uint 16)) (go {n}-die))"]
            if att_trig:
                out += [f"         (if (prims-touching? e {me} (the uint 8)) {play})"]
            out[-1] += ")))"
        out[-1] += "))"
    blend = {anim_name(x.track): x.blend for x in a.anims if x.include and x.track}

    def push(ja):                       # blend into this animation (Animations: Blend)
        b_ = blend.get(ja[len(n) + 1:-3], 0.0) if ja else 0.0
        return [f"      (ja-channel-push! 1 (seconds {_f(b_)}))"] if b_ > 0 else []
    sync = a.use_sync and a.template in CA.SYNCED
    for st, code in ((f"{n}-idle", ([] if sync else push(idle)) + _idle_loop(a, idle)),
                     (f"{n}-play", push(trig) + [f"      (ja-no-eval :group! {trig} :num! (seek!) :frame-num 0.0)",
                                     "      (until (ja-done? 0) (suspend) (ja :num! (seek!)))",
                                     f"      (go {n}-idle))"]) if trig else (None, None)):
        if st is None:
            continue
        out += [f"(defstate {st} ({n})"]
        if event:
            out += [f"  :event {n}-event"]
        if ride:
            out += ["  :trans rider-trans"]
        out += ["  :code", "    (behavior ()"] + code + [f"  :post {post})"]
    if dies:
        out += [f"(defstate {n}-die ({n})",
                "  :code",
                "    (behavior ()"]
        if fp:
            out += ["      (clear-collide-with-as (-> self root))"]
        out += ["      (process-entity-status! self (entity-perm-status dead) #t)"]
        out += _die_lines(a, n, anims)
        out += ["      (while (-> self child) (suspend))",    # (the exploded pieces)
                "      (deactivate self))",
                "  :post ja-post)"]
    out += [f"(defmethod init-from-entity! ((this {n}) (arg0 entity-actor))"]
    if not fp:
        out += ["  (set! (-> this root) (new 'process 'trsqv))"]
    else:
        if ride:
            out += ["  (logior! (-> this mask) (process-mask platform))"]
        out += _collide_lines(prims, b, ride, a=a)
    out += ["  (process-drawable-from-entity! this arg0)",
            f"  (initialize-skeleton this *{n}-sg* '())"]
    out += _life_init(a) + _sync_init(a)
    if fp:
        # nav enemies on its nav mesh (its own, or its nav-mesh-actor link) walk around its nav sphere
        out += ["  (transform-post)",
                "  (nav-mesh-connect this (-> this root) (the-as nav-control #f))"]
    out += [f"  (go {n}-idle)", "  (none))"]
    return out


ALWAYS_DEPS = {"collectable": "collectables", "basic": "process-drawable", "platform": "plat", "nav_enemy": "nav-enemy", "button": "basebutton",
               "crate": "crates", "door": "baseplat", "rigid": "rigid-body", "bridge": "ropebridge",
               "water": "water"}


def actor_code(scene, a):
    """The actor's code lines (its own text, or generated)."""
    from .. import custom_actors as CA
    n = CA.clean(a.name)
    if a.code_text is not None:
        return ["", f";; ---- custom actor {n}: its own code (text '{a.code_text.name}') ----"] + a.code_text.as_string().splitlines()
    return actor_gc(scene, a)


def write_always(scene, a):
    """Code placements with its own file (lt-ca-<name>.gc, built by game.gp): "always loaded" puts it in
    GAME.CGO, "in the levels that place it" in those levels' DGOs (level_ags); else the file is removed."""
    from .. import custom_actors as CA
    from .moods_export import LT_DIR, _DGO_GAME
    from .paths import _goal_src
    from .fileio import write_if_changed
    n = CA.clean(a.name)
    fname = f"lt-ca-{n}"
    f = _goal_src() / LT_DIR / f"{fname}.gc"
    own = a.template in CA.CODED and a.code_place in ("ALWAYS", "OWN")
    if own:
        where = "always loaded" if a.code_place == "ALWAYS" else "loaded with the levels that place it"
        lines = [";;-*-Lisp-*-", "(in-package goal)",
                 f";; {fname}.gc -- custom actor {n} (OpenGOAL Actors tab), {where}"] + actor_code(scene, a)
        write_if_changed(f, "\n".join(lines) + "\n", ours=True)
        deps = [ALWAYS_DEPS.get(a.template, "process-drawable")]
        if a.template == "platform" and a.plat_blue:
            deps = ["plat-eco"]
        if explodes(a):
            deps.append("joint-exploder")
        if crate_content(a, scene):
            deps.append(f"lt-ca-{crate_content(a, scene)}")      # (its collectable, in its own file too)
        line = f'(goal-src "{LT_DIR}/{fname}.gc" {" ".join(chr(34) + d + chr(34) for d in deps)}) {_TAG}'
        # (its line again when the dependencies changed)
        rewrite(_game_gp(), lambda t: "".join(l for l in t.splitlines(True)
                                              if not (f'"{LT_DIR}/{fname}.gc"' in l and l.strip() != line)))
        patch(_game_gp(), [line], '(group-list "all-code"', f"{fname} goal-src")
        cgo = _goal_src().joinpath(*_DGO_GAME)
        if a.code_place == "ALWAYS":
            patch(cgo, [f'  "{fname}.o" {_TAG.replace(";", ";;", 1)}'], " ))", f"{fname} object")
        elif cgo.exists():
            rewrite(cgo, lambda t: "".join(l for l in t.splitlines(True) if f"{fname}." not in l))
    elif f.exists():
        f.unlink()
        for p in (_game_gp(), _goal_src().joinpath(*_DGO_GAME)):
            if p.exists():
                rewrite(p, lambda t: "".join(l for l in t.splitlines(True) if f"{fname}." not in l))


def level_code(scene, objs):
    """GOAL of the Basic actors / Platforms the level places (for its -obs.gc)."""
    from .. import custom_actors as CA
    out = []
    acts = [CA.actor_by_name(scene, n) for n in level_models(scene, objs)]
    # collectables first (a crate's custom contents is spawned by the crate's code)
    acts.sort(key=lambda a: a is None or a.template != "collectable")
    from .particles_export import game_copies, level_none_map
    gc = game_copies(scene, objs)
    _COPIES.clear()
    _COPIES.update(gc.names if gc is not None else {})
    _NONE.clear()
    try:
        _NONE.update(level_none_map(scene))
        for a in acts:
            if a is None or a.template not in CA.CODED:
                continue
            if a.code_place == "OWN":
                write_always(scene, a)            # (its file: the level's DGO lists lt-ca-<name>.o; plain names)
            elif a.code_place != "ALWAYS":
                out += actor_code(scene, a)
    finally:
        _COPIES.clear()
        _NONE.clear()
    return out                      # (Camera animations: pov.skel_lines defines their skeleton group)


# ── levels ────────────────────────────────────────────────────────────────

def level_models(scene, objs):
    """Names of this file's custom actors placed in the level (ACTOR_<name>_ empties)."""
    from .. import custom_actors as CA
    from ..collections import actor_etype
    names = {CA.clean(a.name) for a in scene.og_custom_actors}
    out = []
    for o in objs:
        et = actor_etype(o)
        if et in names and et not in out:
            out.append(et)
    for n in list(out):                             # crates' custom contents (released when broken)
        a = CA.actor_by_name(scene, n)
        c = crate_content(a, scene) if a is not None else ""
        if c and c not in out:
            out.append(c)
    from .. import pov
    for g in pov.level_groups(objs):                 # Camera animations the level's actors play
        if g in names and g not in out:
            out.append(g)
    from .. import cell
    for g in cell.level_groups(objs):                # Cell animations (their two art groups: level_art)
        if g in names and g not in out:
            out.append(g)
    return out


def level_art(scene, objs):
    """The art groups of the custom actors the level uses (level_models): an actor's own, a variant actor's used
    variants only (<name>-<variant>: its placed ones' Variant; unknown / none: the first, as the code falls back;
    a crate's released collectable: the first)."""
    from .. import custom_actors as CA
    from ..collections import actor_etype
    names = level_models(scene, objs)
    used = {}
    for o in objs:
        et = actor_etype(o)
        if et in names:
            used.setdefault(et, set()).add(o)
    released = {crate_content(x, scene) for x in (CA.actor_by_name(scene, m) for m in names) if x is not None}
    out = []
    for n in names:
        a = CA.actor_by_name(scene, n)
        vs = CA.variant_names(a) if a is not None else []
        if not vs:
            out.append(n)
            if a is not None and a.template == "cell":
                out.append(f"{n}-cell")               # (the cell's animations: linked into fuel-cell-ag)
            continue
        picked = {CA.placed_variant(a, o) for o in used.get(n, ())}
        if not picked or n in released:                # (no entity: the first variant)
            picked.add(vs[0])
        out += [f"{n}-{v}" for v in vs if v in picked]
    return out


def level_ags(scene, objs):
    """The level's custom art groups (+ the level particle files its collectables use)."""
    from .. import custom_actors as CA
    names = level_models(scene, objs)
    arts = level_art(scene, objs)
    own = []
    for n in names:                                 # code in its own file, loaded with this level
        a = CA.actor_by_name(scene, n)
        if a is not None and a.template in CA.CODED and a.code_place == "OWN":
            own.append(f"lt-ca-{n}.o")
    own.sort(key=lambda x: x[len("lt-ca-"):-2] not in
             [CA.clean(c.name) for c in scene.og_custom_actors if c.template == "collectable"])
    return [f"{n}-ag.go" for n in arts] + own + level_part_objects(scene, objs)


def missing_for_level(scene, objs):
    """Custom actors (variants: their used variants' art groups) the level places that were never exported (their
    model file is missing): they are only exported from the OpenGOAL Actors tab."""
    return [n for n in level_art(scene, objs) if not glb_path(n).exists()]
