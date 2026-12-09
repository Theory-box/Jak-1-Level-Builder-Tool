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
        screw.use_normal_flip = bool(getattr(obj, "og_lb_flip", False))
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
# Property update callback (bound to og_lb_* in __init__.py)
# ---------------------------------------------------------------------------

def lb_setting_update(self, context):
    """Update callback for og_lb_top/bot/closed/flip/wireframe."""
    try:
        if _is_boundary(self):
            add_modifier(self)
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


def register_handler():
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)
    # the add-on enabled with a file already open
    bpy.app.timers.register(_upgrade_timer, first_interval=0.5)


def unregister_handler():
    while _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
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
