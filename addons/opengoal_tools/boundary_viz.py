# ---------------------------------------------------------------------------
# boundary_viz.py — OpenGOAL Level Tools
# Viewport-only visualization for LOADBND_ load-boundary objects.
#
# Two plain modifiers turn a boundary's flat polyline into a 3D wall so the
# crossing surface is easy to see and edit in the viewport:
#
#     "OG Boundary Viz"         SCREW    angle 0, offset top - bot along local Z
#                                        (extrudes the edges into a wall)
#     "OG Boundary Viz Offset"  DISPLACE local Z by bot (no texture: moves
#                                        every vertex by the strength)
#
# A closed area (og_lb_closed, drawn as a face) is shown as the face itself
# (both modifiers off); Flip = the Screw's normal flip; Wireframe = the object's
# wire display. The modifier values are written from og_lb_* by the update
# callbacks (lb_setting_update).
#
# Plain modifiers replaced the old Geometry Nodes group ("OG_LoadBoundaryViz"):
# its nodes changed between Blender 4.4 and 5.x (Fill Curve mode, Curve to Mesh
# inputs...), building it failed half way and the boundaries showed nothing.
# COMPAT: upgrade_boundaries() swaps the old node modifier for the new ones when
# a file is opened (load_post) or the add-on is enabled.
#
# The modifiers are stripped from all boundaries during geometry export and
# restored afterwards (see strip_viz_modifiers / restore_viz_modifiers).
#
# Side materials (like the game's debug draw, load-boundary.gc render-boundary:
# one colour per side, cmd-fwd's on one side and cmd-bwd's on the other, set by
# boundary-set-color): each side of the wall shows the command that fires when
# you cross FROM that side: a checkerboard of the command's colour and see-through
# squares. Grey = no command, White = load, Yellow = display (dim: display off),
# Red = vis (dark: force-vis), Blue = checkpt. The forward side has the bigger,
# stronger squares, the backward side small faint ones.
#   game: fwd fires when the player ends up LEFT of the point order (top view,
#   check-open-boundary), for areas when going DOWN through the top plane
#   (check-closed-boundary). The wall's normal is kept pointing along a forward
#   crossing (Screw normal calculation + a flip checked on the evaluated mesh,
#   og_lb_flip turns it round), so the forward colour is on the back face.
# One material per (fwd colour, bwd colour, side) in use ("OG_LB ..."), made when
# first needed and set when a command / Flip / Closed changes or the mesh is edited.
# ---------------------------------------------------------------------------

import bpy
from bpy.app.handlers import persistent

NODE_GROUP_NAME = "OG_LoadBoundaryViz"        # the old Geometry Nodes setup (upgraded on load)
MODIFIER_NAME   = "OG Boundary Viz"           # SCREW: the wall
OFFSET_NAME     = "OG Boundary Viz Offset"    # DISPLACE: wall bottom at `bot`

# uniform mesh attributes the old node group read (removed on upgrade)
_OLD_ATTRS = ("top", "bot", "closed", "flip", "wireframe")

_BND_PREFIX = "LOADBND_"

# Defaults: a tall wall, 400 m up / 400 m down from the footprint.
DEFAULT_TOP =  400.0
DEFAULT_BOT = -400.0


def _is_boundary(obj):
    return obj is not None and obj.type == 'MESH' and obj.name.startswith(_BND_PREFIX)


# ---------------------------------------------------------------------------
# Modifier values (the addon writes og_lb_* into the modifiers)
# ---------------------------------------------------------------------------

def _viz_mods(obj):
    """(screw, displace) viz modifiers of obj (None when missing)."""
    screw = disp = None
    for m in obj.modifiers:
        if m.type == 'SCREW' and m.name.startswith(MODIFIER_NAME) and screw is None:
            screw = m
        elif m.type == 'DISPLACE' and m.name.startswith(OFFSET_NAME) and disp is None:
            disp = m
    return screw, disp


def sync_modifiers(obj):
    """Write og_lb_top/bot/closed/flip/wireframe into the viz modifiers."""
    screw, disp = _viz_mods(obj)
    top  = float(getattr(obj, "og_lb_top",  DEFAULT_TOP))
    bot  = float(getattr(obj, "og_lb_bot",  DEFAULT_BOT))
    clsd = bool(getattr(obj, "og_lb_closed", False))
    if screw is not None:
        screw.angle = 0.0
        screw.axis = 'Z'
        screw.steps = 1
        screw.render_steps = 1
        screw.use_merge_vertices = False
        screw.screw_offset = top - bot
        # one facing for the whole polyline (else each face follows its edge's
        # stored direction); which way it points is checked in orient_wall
        screw.use_normal_calculate = True
        screw.show_viewport = not clsd
        screw.show_render = False
    if disp is not None:
        disp.texture = None
        disp.direction = 'Z'
        disp.space = 'LOCAL'
        disp.mid_level = 0.0
        disp.strength = bot
        disp.show_viewport = not clsd
        disp.show_render = False
    want = 'WIRE' if getattr(obj, "og_lb_wireframe", False) else 'SOLID'
    if obj.display_type in ('WIRE', 'SOLID', 'TEXTURED') and obj.display_type != want:
        obj.display_type = want


# ---------------------------------------------------------------------------
# Wall facing: the normal points along a forward crossing (unless Flip)
# ---------------------------------------------------------------------------

def _seg_dist2(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    ll = dx * dx + dy * dy
    t = 0.0 if ll == 0.0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / ll))
    qx, qy = ax + t * dx - px, ay + t * dy - py
    return qx * qx + qy * qy


def _wall_normal_left(obj, depsgraph):
    """True when the evaluated wall's normals point LEFT of the exported point
    order (top view, local space), False when right, None when unknown."""
    from .export.scene import _lb_edge_chain
    me = obj.data
    chain = _lb_edge_chain(me)
    if len(chain) < 2:
        return None
    co = [me.vertices[i].co for i in chain]
    ev = obj.evaluated_get(depsgraph)
    try:
        em = ev.to_mesh()
    except Exception:
        return None
    try:
        votes = 0
        for p in em.polygons[:64]:
            c, n = p.center, p.normal
            best = None
            for a, b in zip(co, co[1:]):
                d = _seg_dist2(c.x, c.y, a.x, a.y, b.x, b.y)
                if best is None or d < best[0]:
                    best = (d, a, b)
            _, a, b = best
            # left of a -> b (top view) = (-dy, dx)
            s = n.x * -(b.y - a.y) + n.y * (b.x - a.x)
            votes += 1 if s > 0 else -1 if s < 0 else 0
    finally:
        ev.to_mesh_clear()
    return None if votes == 0 else votes > 0


def orient_wall(obj, depsgraph=None):
    """Turn the Screw's normals so they point along a forward crossing (left of
    the point order), or the other way with og_lb_flip. True when changed."""
    screw, _disp = _viz_mods(obj)
    if screw is None or getattr(obj, "og_lb_closed", False):
        return False
    try:
        dg = depsgraph or bpy.context.evaluated_depsgraph_get()
        left = _wall_normal_left(obj, dg)
    except Exception:
        return False
    if left is None:
        return False
    want_left = not bool(getattr(obj, "og_lb_flip", False))
    if left != want_left:
        screw.use_normal_flip = not screw.use_normal_flip
        return True
    return False


# ---------------------------------------------------------------------------
# Side materials (game colours per command, a checkerboard per side)
# ---------------------------------------------------------------------------

MAT_PREFIX = "OG_LB "
_MAT_VER = 1

# colour per command kind (linear RGB). game boundary-set-color: load 128 128 128,
# display 128 128 0 (64 64 0 when its 2nd arg is #f), vis 128 0 0, checkpt 0 128 128,
# anything else 64 64 64. Checkpoint is blue here (Kuitar), force-vis dark red.
KIND_COLORS = {
    "none":        (0.18, 0.18, 0.18),
    "load":        (1.0, 1.0, 1.0),
    "display":     (1.0, 0.8, 0.0),
    "display-off": (0.3, 0.24, 0.0),
    "vis":         (1.0, 0.02, 0.02),
    "force-vis":   (0.3, 0.0, 0.0),
    "checkpt":     (0.02, 0.2, 1.0),
}
# forward side / backward side look: (checker scale: squares of 1/scale m, opacity)
_FWD_LOOK = (0.5, 0.75)
_BWD_LOOK = (1.5, 0.4)


def side_kind(obj, d):
    """Colour kind of a side's command (d = "fwd" / "bwd")."""
    cmd = str(getattr(obj, f"og_lb_{d}_cmd", "none") or "none")
    if cmd == "display" and getattr(obj, f"og_lb_{d}_disp", "display") == "off":
        return "display-off"
    return cmd if cmd in KIND_COLORS else "none"


def fwd_on_front(obj):
    """Is the forward colour on the front (normal) side of the shown surface?
    Walls: normal points along a forward crossing, so only with Flip. Areas: the
    face itself; forward = going down through it, so when its normal points up."""
    if getattr(obj, "og_lb_closed", False):
        me = obj.data
        if me is None or len(me.polygons) == 0:
            return True
        n = obj.matrix_world.to_3x3() @ me.polygons[0].normal
        return n.z >= 0.0
    return bool(getattr(obj, "og_lb_flip", False))


def _solid_color(fk, bk):
    k = fk if fk != "none" else bk
    return (*KIND_COLORS[k], 0.5)


def _sock(coll, ident):
    return next(s for s in coll if s.identifier == ident)


def _build_nodes(mat, fk, bk, front_fwd):
    """Front / back look picked by Geometry > Backfacing, coloured checker squares
    over a Transparent BSDF (object coordinates: the squares keep their size)."""
    if not mat.use_nodes:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    N = nt.nodes.new
    out = N("ShaderNodeOutputMaterial"); out.location = (900, 0)
    geo = N("ShaderNodeNewGeometry"); geo.location = (-700, 300)
    tc = N("ShaderNodeTexCoord"); tc.location = (-700, -100)
    looks = [(fk, _FWD_LOOK), (bk, _BWD_LOOK)]
    if not front_fwd:
        looks.reverse()                       # [front, back]
    alphas = []
    for i, (_k, (scale, alpha)) in enumerate(looks):
        ch = N("ShaderNodeTexChecker"); ch.location = (-400, 100 - i * 300)
        ch.inputs[3].default_value = scale
        ch.inputs[1].default_value = (1.0, 1.0, 1.0, 1.0)
        ch.inputs[2].default_value = (0.0, 0.0, 0.0, 1.0)
        nt.links.new(tc.outputs["Object"], ch.inputs[0])
        mu = N("ShaderNodeMath"); mu.location = (-150, 100 - i * 300)
        mu.operation = 'MULTIPLY'
        mu.inputs[1].default_value = alpha
        nt.links.new(ch.outputs[1], mu.inputs[0])
        alphas.append(mu)
    am = N("ShaderNodeMix"); am.location = (100, 100); am.data_type = 'FLOAT'
    nt.links.new(geo.outputs["Backfacing"], _sock(am.inputs, "Factor_Float"))
    nt.links.new(alphas[0].outputs[0], _sock(am.inputs, "A_Float"))
    nt.links.new(alphas[1].outputs[0], _sock(am.inputs, "B_Float"))
    cm = N("ShaderNodeMix"); cm.location = (100, -200); cm.data_type = 'RGBA'
    nt.links.new(geo.outputs["Backfacing"], _sock(cm.inputs, "Factor_Float"))
    _sock(cm.inputs, "A_Color").default_value = (*KIND_COLORS[looks[0][0]], 1.0)
    _sock(cm.inputs, "B_Color").default_value = (*KIND_COLORS[looks[1][0]], 1.0)
    em = N("ShaderNodeEmission"); em.location = (350, -200)
    nt.links.new(_sock(cm.outputs, "Result_Color"), em.inputs[0])
    tr = N("ShaderNodeBsdfTransparent"); tr.location = (350, 50)
    ms = N("ShaderNodeMixShader"); ms.location = (650, 0)
    nt.links.new(_sock(am.outputs, "Result_Float"), ms.inputs[0])
    nt.links.new(tr.outputs[0], ms.inputs[1])
    nt.links.new(em.outputs[0], ms.inputs[2])
    nt.links.new(ms.outputs[0], out.inputs["Surface"])


def boundary_material(fk, bk, front_fwd):
    """The shared material for a (fwd kind, bwd kind, side) combination."""
    name = f"{MAT_PREFIX}{fk} | {bk}" + (" (front fwd)" if front_fwd else "")
    # (this file's own one: a linked material of the same name is skipped, not made again on every call)
    mat = bpy.data.materials.get((name, None))
    if mat is not None and mat.get("og_lb_mat") == _MAT_VER:
        return mat
    if mat is None:
        mat = bpy.data.materials.new(name)
    _build_nodes(mat, fk, bk, front_fwd)
    # Blender 4.2+ EEVEE: blend_method is legacy (still there), surface_render_method new
    for attr, val in (("blend_method", 'BLEND'), ("surface_render_method", 'BLENDED'),
                      ("use_transparency_overlap", True), ("use_backface_culling", False)):
        if hasattr(mat, attr):
            try:
                setattr(mat, attr, val)
            except Exception:
                pass
    mat.diffuse_color = _solid_color(fk, bk)    # Solid mode
    mat["og_lb_mat"] = _MAT_VER
    return mat


def sync_material(obj):
    """Give the boundary its side material (object-linked slot 0) and Solid
    colour. True when something changed."""
    me = obj.data
    if me is None or me.library is not None:
        return False
    fk, bk = side_kind(obj, "fwd"), side_kind(obj, "bwd")
    mat = boundary_material(fk, bk, fwd_on_front(obj))
    changed = False
    if len(me.materials) == 0:
        me.materials.append(None)
        changed = True
    slot = obj.material_slots[0]
    if slot.link != 'OBJECT':
        slot.link = 'OBJECT'
        changed = True
    if slot.material != mat:
        slot.material = mat
        changed = True
    col = _solid_color(fk, bk)
    if tuple(round(c, 4) for c in obj.color) != tuple(round(c, 4) for c in col):
        obj.color = col
        changed = True
    return changed


# ---------------------------------------------------------------------------
# Property update callback (bound to og_lb_* in __init__.py)
# ---------------------------------------------------------------------------

def lb_setting_update(self, context):
    """Update callback for og_lb_top/bot/closed/flip/wireframe."""
    try:
        if _is_boundary(self):
            add_modifier(self)
    except Exception:
        pass


def lb_command_update(self, context):
    """Update callback for og_lb_fwd/bwd_cmd and _disp: the side colours."""
    try:
        if _is_boundary(self):
            sync_material(self)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Modifier management
# ---------------------------------------------------------------------------

def _find_viz_modifier(obj):
    return _viz_mods(obj)[0]


def add_modifier(obj):
    """Add the boundary-viz modifiers (idempotent) and write the current
    settings into them. Returns the Screw (wall) modifier."""
    if obj is None or obj.type != 'MESH':
        return None
    screw, disp = _viz_mods(obj)
    if screw is None:
        screw = obj.modifiers.new(name=MODIFIER_NAME, type='SCREW')
    if disp is None:
        disp = obj.modifiers.new(name=OFFSET_NAME, type='DISPLACE')
    sync_modifiers(obj)
    orient_wall(obj)
    if _is_boundary(obj):
        sync_material(obj)
    return screw


def remove_modifier(obj):
    for m in list(obj.modifiers):
        if (m.type == 'SCREW' and m.name.startswith(MODIFIER_NAME)) or \
                (m.type == 'DISPLACE' and m.name.startswith(OFFSET_NAME)) or _is_old_viz(m):
            obj.modifiers.remove(m)


# ---------------------------------------------------------------------------
# COMPAT: old Geometry Nodes visual -> modifiers (files made before 2026-12)
# ---------------------------------------------------------------------------

def _is_old_viz(m):
    if m.type != 'NODES':
        return False
    ng = m.node_group
    return (ng is not None and ng.name.startswith(NODE_GROUP_NAME)) or \
        (ng is None and m.name.startswith(MODIFIER_NAME))


def upgrade_boundary(obj):
    """Swap a boundary's old node modifier (or a missing visual) for the
    modifiers. True when something changed."""
    if not _is_boundary(obj) or obj.library is not None:
        return False
    changed = False
    for m in list(obj.modifiers):
        if _is_old_viz(m):
            obj.modifiers.remove(m)
            changed = True
    screw, disp = _viz_mods(obj)
    if screw is None or disp is None:
        add_modifier(obj)
        changed = True
    elif not screw.use_normal_calculate:
        # COMPAT: walls from before the side materials (7a3caa7): one facing
        add_modifier(obj)
        changed = True
    else:
        changed = orient_wall(obj) or changed
    changed = sync_material(obj) or changed     # COMPAT: side materials
    if changed:
        me = obj.data
        if me is not None and me.library is None:
            for nm in _OLD_ATTRS:
                a = me.attributes.get(nm)
                if a is not None:
                    me.attributes.remove(a)
    return changed


def upgrade_boundaries():
    """Upgrade every boundary of the open file; drop the unused old node group."""
    n = 0
    for o in bpy.data.objects:
        if o.name.startswith(_BND_PREFIX):
            try:
                n += upgrade_boundary(o)
            except Exception:
                pass
    for ng in list(bpy.data.node_groups):
        if ng.name.startswith(NODE_GROUP_NAME) and ng.users == 0 and ng.library is None:
            bpy.data.node_groups.remove(ng)
    return n


@persistent
def _on_load_post(*_args):
    upgrade_boundaries()


def _upgrade_timer():
    try:
        upgrade_boundaries()
    except Exception:
        pass
    return None  # one-shot


@persistent
def _on_depsgraph(scene, depsgraph):
    """A boundary's mesh edited (object mode, e.g. leaving Edit Mode): the point
    order may have changed -> wall facing; an area's face may be turned round ->
    side material. Only the updated boundaries are looked at."""
    for u in depsgraph.updates:
        if not u.is_updated_geometry:
            continue
        idd = u.id
        if not isinstance(idd, bpy.types.Object) or not idd.name.startswith(_BND_PREFIX):
            continue
        o = idd.original
        if o.type != 'MESH' or o.mode != 'OBJECT' or o.library is not None:
            continue
        try:
            if getattr(o, "og_lb_closed", False):
                sync_material(o)
            else:
                orient_wall(o, depsgraph)
        except Exception:
            pass


def register_handler():
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)
    if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)
    # the add-on enabled with a file already open
    bpy.app.timers.register(_upgrade_timer, first_interval=0.5)


def unregister_handler():
    while _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
    while _on_depsgraph in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph)
    if bpy.app.timers.is_registered(_upgrade_timer):
        bpy.app.timers.unregister(_upgrade_timer)


# ---------------------------------------------------------------------------
# Export strip / restore (call on the MAIN thread, around geometry export)
# ---------------------------------------------------------------------------

def strip_viz_modifiers(scene):
    """Remove the viz modifiers from every LOADBND_ object. Returns the list of
    objects that had them, so they can be restored afterwards."""
    had = []
    for o in scene.objects:
        if _is_boundary(o) and any(
                (m.type in ('SCREW', 'DISPLACE') and m.name.startswith(MODIFIER_NAME)) or _is_old_viz(m)
                for m in o.modifiers):
            remove_modifier(o)
            had.append(o)
    return had


def restore_viz_modifiers(objs):
    for o in objs:
        try:
            add_modifier(o)
        except Exception:
            pass
