# ───────────────────────────────────────────────────────────────────────
# panels/selected.py — OpenGOAL Level Tools
#
# OG_PT_SelectedObject root panel + shared _draw_selected_* helpers + sub-tab panels for selected lumps and sub-categorized tabs.
#
# Auto-generated from the original panels.py by the refactor split.
# Edit freely — this is no longer a generated file.
# ───────────────────────────────────────────────────────────────────────

from __future__ import annotations

from ..collections import is_actor
import bpy
from bpy.types import Panel, Operator
from pathlib import Path
from .. import db as _db
from ..data import (
    ENTITY_DEFS, ENTITY_WIKI, CRATE_PICKUP_ITEMS, _lump_ref_for_etype, _actor_link_slots, _actor_get_link,
    _parse_lump_row, _LUMP_HARDCODED_KEYS, GLOBAL_TPAGE_GROUPS,
)
from ..collections import _level_objects
from ..export import (
    _actor_uses_waypoints, _actor_uses_navmesh, _actor_supports_aggro_trigger, _vol_links, _vols_linking_to,
    _classify_target, _vol_get_link_to, _vol_has_link_to,
)
from ..utils import _is_linkable, _draw_platform_settings, _prop_row
from .. import model_preview as _mp


_SCANS: dict = {}


def _scan_cached(key, fn):
    """fn() (a scan of the scene's objects' names, links, properties) worked out again only after an edit
    (custom_actors._SGEN: not a click, a move or a plain mesh's geometry), not on every panel redraw. A scan
    that also follows positions / geometry puts custom_actors._GEN in its key."""
    from ..custom_actors import _SGEN
    if _SCANS.get("__gen__") != _SGEN[0] or len(_SCANS) > 512:
        _SCANS.clear()
        _SCANS["__gen__"] = _SGEN[0]
    if key not in _SCANS:
        _SCANS[key] = fn()
    return _SCANS[key]


def _entity_passes_filter(etype, props):
    """Return True if this entity should be visible given the current tpage filter.

    Always-visible cases:
      • Filter disabled
      • Entity has no tpage_group field (no heap cost — pickups, most platforms, etc.)
      • Entity's group is in GLOBAL_TPAGE_GROUPS (Village1/2/3, Training — always resident)
      • Both filter dropdowns are NONE (filter on but nothing selected → no restriction)
    """
    if not props.tpage_limit_enabled:
        return True
    info  = ENTITY_DEFS.get(etype, {})
    grp   = info.get("tpage_group")   # None = no tpage concern
    if grp is None:
        return True
    if grp in GLOBAL_TPAGE_GROUPS:
        return True
    g1 = props.tpage_filter_1
    g2 = props.tpage_filter_2
    allowed = {g for g in (g1, g2) if g != "NONE"}
    if not allowed:
        return True                   # filter on, nothing selected → show all
    return grp in allowed



def _og_managed_object(obj):
    """Return True if obj is any OpenGOAL-managed object or any mesh (for collision/bake)."""
    if obj is None:
        return False
    n = obj.name
    if any(n.startswith(p) for p in ("ACTOR_", "CHECKPOINT_",
                                      "AMBIENT_", "VOL_", "CAMERA_",
                                      "NAVMESH_", "LOADBND_")):
        return True
    if n.endswith("_CAM"):
        return True
    # Any mesh object gets collision/lightbake controls, any curve the Path sub-panel
    if obj.type in ("MESH", "CURVE"):
        return True
    return False



def _draw_selected_actor(layout, sel, scene):
    """Draw settings for a selected ACTOR_ object."""
    parts = sel.name.split("_", 2)
    if len(parts) < 3:
        layout.label(text=sel.name, icon="OBJECT_DATA")
        return
    etype = parts[1]
    einfo = ENTITY_DEFS.get(etype, {})
    label = einfo.get("label", etype)
    cat   = einfo.get("cat", "")

    # Header
    row = layout.row()
    row.label(text=label, icon="OBJECT_DATA")
    sub = row.row()
    sub.enabled = False
    sub.label(text=f"[{cat}]")

    # ── Enemy: Activation distance (idle-distance lump) ──────────────────
    # Per-instance override of the engine's 80m default. Below this distance
    # the enemy wakes up and starts noticing the player. Lower = stays asleep
    # longer. Reads og_idle_distance, emitted as 'idle-distance lump at build.
    if _db.has_panel(etype, "activation"):
        box = layout.box()
        box.label(text="Activation", icon="RADIOBUT_ON")
        from .actor_fields import _draw_field
        for f in _db.panel_fields(etype, "activation", visible_only=True):
            _draw_field(box, sel, f, {"etype": etype})

    # ── Nav-enemy: Trigger Behaviour (aggro / patrol / wait-for-cue) ─────
    # Lists every volume that links to this enemy. Each link has its own
    # behaviour dropdown. Only nav-enemies (those that respond to 'cue-chase)
    # get this UI; process-drawable enemies don't have the engine handler.
    if _actor_supports_aggro_trigger(etype):
        box = layout.box()
        box.label(text="Trigger Behaviour", icon="FORCE_FORCE")
        linked_vols = _vols_linking_to(scene, sel.name)
        if linked_vols:
            for v in linked_vols:
                # Find the link entry pointing to this enemy
                entry = _vol_get_link_to(v, sel.name)
                if not entry:
                    continue
                row = box.row(align=True)
                row.label(text=f"✓ {v.name}", icon="MESH_CUBE")
                row.prop(entry, "behaviour", text="")
                op = row.operator("og.select_and_frame", text="", icon="VIEWZOOM")
                op.obj_name = v.name
                op = row.operator("og.remove_vol_link", text="", icon="X")
                op.vol_name    = v.name
                op.target_name = sel.name
        else:
            sub = box.row()
            sub.enabled = False
            sub.label(text="No trigger volumes linked", icon="INFO")
        op = box.operator("og.spawn_aggro_trigger", text="Add Aggro Trigger", icon="ADD")
        op.target_name = sel.name
        _draw_vol_link_add(box, sel)

    # ── Nav-enemy: navmesh management ────────────────────────────────────
    if _actor_uses_navmesh(etype):
        box = layout.box()
        box.label(text="NavMesh", icon="MOD_MESHDEFORM")

        nm_name = sel.get("og_navmesh_link", "")
        nm_obj  = bpy.data.objects.get(nm_name) if nm_name else None

        if nm_obj:
            row = box.row(align=True)
            row.label(text=f"✓ {nm_obj.name}", icon="CHECKMARK")
            row.operator("og.unlink_navmesh", text="", icon="X").actor_name = sel.name
            from ..operators.links import bin_button
            bin_button(row, [nm_obj], "og.unlink_navmesh", "nav-mesh", actor_name=sel.name)
            try:
                tc = sum(len(p.vertices) - 2 for p in nm_obj.data.polygons)   # (no triangulating per redraw)
                box.label(text=f"{tc} triangles", icon="MESH_DATA")
            except Exception:
                pass
        else:
            box.label(text="No mesh linked", icon="ERROR")
            # Only show Link button when a mesh is also selected
            sel_meshes = [o for o in bpy.context.selected_objects if o.type == "MESH"]
            if sel_meshes:
                box.label(text=f"Will link to: {sel_meshes[0].name}", icon="INFO")
                box.operator("og.link_navmesh", text="Link NavMesh", icon="LINKED")
            else:
                box.label(text="Shift-select a mesh to link", icon="INFO")

    # ── Sync (DB "sync" panel) ───────────────────────────────────────────
    elif _db.has_panel(etype, "sync"):
        _draw_platform_settings(layout, sel, scene)

    # ── Prop ─────────────────────────────────────────────────────────────
    elif einfo.get("is_prop"):
        box = layout.box()
        box.label(text="Prop — idle animation only", icon="INFO")
        box.label(text="No AI or combat")

    # ── Path requirements ────────────────────────────────────────────────
    else:
        if einfo.get("needs_pathb"):
            box = layout.box()
            box.label(text="Needs 2 paths: path + pathb", icon="INFO")
            box.label(text="Path panel > Add Path (pathb)")
        elif einfo.get("needs_path"):
            box = layout.box()
            box.label(text="Needs waypoints to patrol", icon="INFO")

    # ── Crate type ───────────────────────────────────────────────────────
    if etype == "crate":
        ct     = sel.get("og_crate_type",          "steel")
        pickup = sel.get("og_crate_pickup",         "money")
        amount = int(sel.get("og_crate_pickup_amount", 1))
        box = layout.box()
        # Build readable summary
        _PICKUP_LABELS = {uid: lbl for (uid, lbl, _, _, _) in CRATE_PICKUP_ITEMS}
        pickup_label = _PICKUP_LABELS.get(pickup, pickup)
        if pickup == "none":
            summary = f"{ct.capitalize()}  —  Empty"
        elif pickup == "buzzer":
            summary = f"{ct.capitalize()}  —  Scout Fly"
        else:
            summary = f"{ct.capitalize()}  —  {pickup_label} ×{amount}"
        box.label(text=summary, icon="PACKAGE")

    # ── Waypoints (full list + add/delete) ───────────────────────────────
    if _actor_uses_waypoints(etype):
        layout.separator(factor=0.3)
        prefix = sel.name + "_wp_"
        wps = sorted(
            [o for o in _level_objects(scene) if o.name.startswith(prefix) and o.type == "EMPTY"],
            key=lambda o: o.name
        )
        box = layout.box()
        box.label(text=f"Path  ({len(wps)} point{'s' if len(wps) != 1 else ''})", icon="ANIM")
        if wps:
            col = box.column(align=True)
            for wp in wps:
                row = col.row(align=True)
                row.label(text=wp.name, icon="EMPTY_AXIS")
                op = row.operator("og.select_and_frame", text="", icon="VIEWZOOM")
                op.obj_name = wp.name
                op = row.operator("og.delete_waypoint", text="", icon="X")
                op.wp_name = wp.name

        row = box.row(align=True)
        row.operator("og.add_waypoint", text="Spawn Waypoint", icon="PLUS").enemy_name = sel.name
        row.prop(scene.og_props, "waypoint_spawn_at_actor", text="Spawn at Position", toggle=False)

        if einfo.get("needs_path") and len(wps) < 1:
            box.label(text="⚠ Needs ≥ 1 waypoint or will crash", icon="ERROR")

        if einfo.get("needs_pathb") and not any(p.name == "pathb" for p in sel.og_extra_paths):
            box.label(text="⚠ Also needs a 'pathb' path (Path panel > Add Path)", icon="ERROR")


from ..properties import draw_command_list


def _draw_continue_settings(layout, sel, scene):
    """Continue-point level/display settings of a CHECKPOINT_.

    On respawn (a teleport) the engine uses only these values to rebuild the
    resident-level set; load boundaries handle streaming while walking, not on
    death. lev0/lev1 = up to two resident levels; disp0/disp1 = displayed or
    load-only.
    """
    from ..level_pick import draw_note, PLACEHOLDER
    box = layout.box()
    box.label(text="Respawn Loads", icon="FILE_REFRESH")
    # level text fields: a list of the known levels, any text works (level_pick.py)
    row = box.row(align=True)
    row.prop(sel, "og_cp_level0", text="", placeholder=PLACEHOLDER["cp0"])
    row.prop(sel, "og_cp_disp0", text="")
    draw_note(box, scene, sel, "og_cp_level0")
    row = box.row(align=True)
    row.prop(sel, "og_cp_level1", text="", placeholder=PLACEHOLDER["cp1"])
    row.prop(sel, "og_cp_disp1", text="")
    draw_note(box, scene, sel, "og_cp_level1")
    box.prop(sel, "og_cp_vis_nick", placeholder="this level's nickname")
    draw_note(box, scene, sel, "og_cp_vis_nick", nick=True)

    # Advanced — collapsible subpanel (layout.panel is Blender 4.1+).
    if hasattr(layout, "panel"):
        header, body = layout.panel("og_continue_advanced", default_closed=True)
        header.label(text="Advanced")
        if body is not None:
            _draw_cp_flags(body, sel)
            draw_command_list(body, sel, "og_cp_load_cmds", "Load Commands")
    else:
        col = box.column(align=True)
        col.label(text="Advanced:", icon="TOOL_SETTINGS")
        _draw_cp_flags(col, sel)
        draw_command_list(col, sel, "og_cp_load_cmds", "Load Commands")


def _draw_cp_flags(layout, sel):
    """continue-flags: a collapsed list of toggles (tooltips say what each does)."""
    on = sel.og_cp_flags
    header, body = layout.panel("og_cp_flags", default_closed=True)
    header.label(text=f"Continue Flags ({len(on)} on)" if on else "Continue Flags")
    if body is not None:
        from .. import db
        col = body.column(align=True)
        for f in db.continue_flags():
            col.operator("og.toggle_continue_flag", text=f["label"], depress=f["id"] in on,
                         icon="CHECKBOX_HLT" if f["id"] in on else "CHECKBOX_DEHLT").flag = f["id"]


def _draw_selected_checkpoint(layout, sel, scene):
    """Draw settings for a CHECKPOINT_ object."""
    layout.label(text=sel.name, icon="EMPTY_SINGLE_ARROW")
    layout.prop(sel, "og_cp_name")

    # Camera
    cam_obj = scene.objects.get(sel.name + "_CAM")
    if cam_obj:
        row = layout.row()
        row.label(text=f"✓ {cam_obj.name}", icon="CAMERA_DATA")
        sub = row.row(align=True)
        op = sub.operator("og.select_and_frame", text="", icon="VIEWZOOM")
        op.obj_name = cam_obj.name
        op = sub.operator("og.delete_object", text="", icon="TRASH")
        op.obj_name = cam_obj.name
    else:
        layout.label(text="⚠ No camera anchor", icon="ERROR")
        layout.operator("og.spawn_cam_anchor", text="Add Camera", icon="CAMERA_DATA")

    # Trigger: radius / linked volume
    layout.separator(factor=0.3)
    vol_list = _vols_linking_to(scene, sel.name)
    layout.prop(sel, "og_cp_trigger")
    if not (sel.og_cp_trigger or vol_list):
        hint = layout.row(); hint.enabled = False
        hint.label(text="Plain continue point (no trigger)", icon="INFO")
    elif vol_list:
        vol_linked = vol_list[0]
        row = layout.row(align=True)
        row.label(text=f"✓ {vol_linked.name}", icon="MESH_CUBE")
        op = row.operator("og.remove_vol_link", text="", icon="X")
        op.vol_name = vol_linked.name
        op.target_name = sel.name
    else:
        r = float(sel.get("og_checkpoint_radius", 3.0))
        layout.label(text=f"⚠ No trigger volume (fallback r={r:.1f}m)", icon="ERROR")
        op = layout.operator("og.spawn_volume_autolink", text="Add Trigger Volume", icon="MESH_CUBE")
        op.target_name = sel.name
        _draw_vol_link_add(layout, sel)

    _draw_continue_settings(layout, sel, scene)



def _draw_selected_load_boundary(layout, sel, scene):
    """Settings for a LOADBND_ load-boundary plane (Task 2)."""
    layout.label(text=sel.name, icon="MOD_EDGESPLIT")
    box = layout.box()
    row = box.row(align=True)
    row.prop(sel, "og_lb_closed", toggle=True)
    row.prop(sel, "og_lb_player", toggle=True)
    hrow = box.row(align=True)
    hrow.prop(sel, "og_lb_top")
    hrow.prop(sel, "og_lb_bot")
    vrow = box.row(align=True)
    vrow.prop(sel, "og_lb_flip", toggle=True)
    vrow.prop(sel, "og_lb_wireframe", toggle=True)
    hint = box.row(); hint.enabled = False
    hint.label(text="Edge/polyline = wall · flat face + Closed = area", icon="INFO")

    from ..level_pick import draw_note, PLACEHOLDER

    def _dir(title, prefix):
        b = layout.box()
        b.label(text=title)
        b.prop(sel, prefix + "_cmd", text="")
        cmd = getattr(sel, prefix + "_cmd", "none")
        # level text fields: a list of the known levels, any text works (level_pick.py)
        if cmd in ("load", "display", "force-vis"):
            b.prop(sel, prefix + "_level0", text="Level 0", placeholder=PLACEHOLDER["lb"])
            draw_note(b, scene, sel, prefix + "_level0")
        if cmd == "load":
            b.prop(sel, prefix + "_level1", text="Level 1", placeholder=PLACEHOLDER["lb"])
            draw_note(b, scene, sel, prefix + "_level1")
        if cmd == "display":
            b.prop(sel, prefix + "_disp", text="Mode")
        if cmd == "vis":
            b.prop(sel, prefix + "_name", text="Nick", placeholder="this level's nickname")
            draw_note(b, scene, sel, prefix + "_name", nick=True)
        elif cmd == "checkpt":
            b.prop(sel, prefix + "_name", text="Continue")
    _dir("Forward (wall: cross +normal · area: going down)", "og_lb_fwd")
    _dir("Backward (wall: cross -normal · area: going up)",  "og_lb_bwd")
    hint = layout.column(align=True); hint.enabled = False
    hint.label(text="Each side shows the command crossing from it fires:", icon="INFO")
    hint.label(text="grey none · white load · yellow display · red vis · blue checkpoint")
    hint.label(text="big squares = forward side, small faint squares = backward side")

    col = layout.column(align=True)
    col.label(text="Advanced:", icon="TOOL_SETTINGS")
    col.prop(sel, "og_lb_custom_flags")



def _draw_selected_emitter(layout, sel):
    """Draw editable settings for an AMBIENT_snd* sound emitter."""
    layout.label(text=sel.name, icon="SPEAKER")
    box = layout.box()
    snd = sel.get("og_sound_name", "?")
    row = box.row(align=True)
    row.label(text="Sound:", icon="PLAY")
    op = row.operator("og.pick_sound", text=str(snd), icon="VIEWZOOM")
    op.target_name = sel.name
    _prop_row(box, sel, "og_sound_radius", "Radius (m):", 15.0)



def _draw_selected_music_zone(layout, sel):
    """Draw editable settings for an AMBIENT_mus* music zone."""
    from ..data import MUSIC_FLAVA_TABLE
    layout.label(text=sel.name, icon="SOUND")

    box = layout.box()
    bank  = sel.get("og_music_bank",  "village1")
    flava = sel.get("og_music_flava", "default")
    flava_list = MUSIC_FLAVA_TABLE.get(bank, ["default"])

    # Bank picker
    row = box.row(align=True)
    row.label(text="Bank:")
    op = row.operator("og.set_music_zone_bank", text=bank, icon="SOUND")

    # Flava picker — button label shows current value
    row2 = box.row(align=True)
    row2.label(text="Flava:")
    flava_display = flava if flava in flava_list else f"{flava} ⚠"
    op2 = row2.operator("og.set_music_zone_flava", text=flava_display, icon="ALIGN_JUSTIFY")
    if flava not in flava_list:
        box.label(text=f"⚠ '{flava}' not in {bank} — exports as default", icon="ERROR")

    box.separator(factor=0.3)
    _prop_row(box, sel, "og_music_priority", "Priority:",  10.0)
    _prop_row(box, sel, "og_music_radius",   "Radius (m):", 40.0)



def _draw_selected_volume(layout, sel, scene):
    """Draw settings for a VOL_ trigger volume.
    Lists every link entry; per-link UI varies by target type:
      camera/checkpoint links → just name + unlink button
      nav-enemy links → name + behaviour dropdown + unlink button
    """
    layout.label(text=sel.name, icon="MESH_CUBE")

    links = _vol_links(sel)
    n = len(links)

    box = layout.box()
    box.label(text=f"Links ({n})", icon="LINKED")

    if n == 0:
        box.label(text="Not linked" + (" (task actions only)" if len(sel.og_vol_task_actions) else ""), icon="INFO")
    else:
        col = box.column(align=True)
        for entry in links:
            tname = entry.target_name
            target = scene.objects.get(tname)
            kind = _classify_target(tname)
            row = col.row(align=True)
            if not target:
                row.alert = True
                row.label(text=f"⚠ missing: {tname}", icon="ERROR")
            else:
                # Icon by target type
                icon = "MESH_CUBE"
                if kind == "camera":
                    icon = "CAMERA_DATA"
                elif kind == "checkpoint":
                    icon = "EMPTY_SINGLE_ARROW"
                elif kind == "enemy":
                    icon = "OUTLINER_OB_ARMATURE"
                row.label(text=tname, icon=icon)
                # Behaviour dropdown — only for nav-enemy targets
                if kind == "enemy":
                    row.prop(entry, "behaviour", text="")
                # Jump-to button
                op = row.operator("og.select_and_frame", text="", icon="VIEWZOOM")
                op.obj_name = tname
            # Per-link unlink button
            op = row.operator("og.remove_vol_link", text="", icon="X")
            op.vol_name = sel.name
            op.target_name = tname

    # Same pattern as the other links: shift-selected targets, then search.
    for t in [o for o in bpy.context.selected_objects
              if _is_linkable(o) and o != sel and not _vol_has_link_to(sel, o.name)][:6]:
        op = box.row().operator("og.add_link_from_selection", text=f"Link → {t.name}", icon="LINKED")
        op.vol_name = sel.name
        op.target_name = t.name
    _draw_link_search(box, "Search target…", "og.vol_link_search", vol_name=sel.name, search_for="target")

    if n > 0:
        layout.operator("og.unlink_volume", text="Clear All Links", icon="X").vol_name = sel.name

    from ..tasks import draw_vol_task_actions
    draw_vol_task_actions(layout, sel)



def _draw_selected_camera(layout, sel, scene):
    """Draw full settings for a CAMERA_ object."""
    layout.label(text=sel.name, icon="CAMERA_DATA")

    mode   = sel.get("og_cam_mode",   "fixed")
    from .. import db as _db
    from ..export.scene import camera_system, builtin_cameras_supported
    from .actor_fields import _draw_field
    cam_db  = _db.cameras()
    builtin = camera_system(scene) == "builtin"

    # ── Camera system ────────────────────────────────────────────────────
    srow = layout.row()
    if builtin:
        srow.label(text="Built-in camera entity", icon="CHECKMARK")
    else:
        why = ("" if builtin_cameras_supported()
               else f" — needs OpenGOAL {cam_db.get('min_opengoal', 'v0.3.4')}+ for built-in")
        srow.label(text=f"Legacy camera actors{why}", icon="INFO")

    # ── Mode selector (DB Cameras.modes) ─────────────────────────────────
    box = layout.box()
    box.label(text="Mode", icon="OUTLINER_DATA_CAMERA")
    mrow = box.row(align=True)
    modes = cam_db.get("modes", [])
    for m in modes:
        sub = mrow.row(align=True)
        sub.enabled = builtin or m["id"] != "spline"   # path cameras: built-in only
        op = sub.operator("og.set_cam_prop", text=m.get("label", m["id"]), depress=(mode == m["id"]))
        op.cam_name = sel.name; op.prop_name = "og_cam_mode"; op.str_val = m["id"]
    desc = next((m.get("description", "") for m in modes if m["id"] == mode), "")
    if desc:
        d = box.row(); d.enabled = False
        d.label(text=desc, icon="INFO")

    # ── Fields (DB Cameras.fields, filtered by mode via visible_if) ─────
    builtin_only = {"og_cam_tilt", "og_cam_max_angle", "og_cam_focal_pull", "og_cam_spline_follow_dist"}
    for f in cam_db.get("fields", []):
        if not builtin and f["key"] in builtin_only:
            continue
        _draw_field(box, sel, f)
    if not builtin:
        n = box.row(); n.enabled = False
        n.label(text="Tilt, orbit angles, flags, Path mode and volume roles need built-in cameras")

    # ── Mode-specific helpers ────────────────────────────────────────────
    if mode == "standoff":
        align_name = sel.name + "_ALIGN"
        has_align = bool(scene.objects.get(align_name))
        arow = box.row()
        if has_align:
            arow.label(text=f"Anchor: {align_name}", icon="CHECKMARK")
            op = arow.operator("og.select_and_frame", text="", icon="VIEWZOOM")
            op.obj_name = align_name
        else:
            arow.label(text="No anchor", icon="ERROR")
            arow.operator("og.spawn_cam_align", text="Add Anchor")

    elif mode == "orbit":
        pivot_name = sel.name + "_PIVOT"
        has_pivot = bool(scene.objects.get(pivot_name))
        prow = box.row()
        if has_pivot:
            prow.label(text=f"Pivot: {pivot_name}", icon="CHECKMARK")
            op = prow.operator("og.select_and_frame", text="", icon="VIEWZOOM")
            op.obj_name = pivot_name
        else:
            prow.label(text="No pivot", icon="ERROR")
            prow.operator("og.spawn_cam_pivot", text="Add Pivot")

    elif mode == "spline":
        # Path camera (cam-spline): the standard Path panel (DB Cameras.panels.path)
        from .actor import draw_path_panel
        pbox = box.box()
        pbox.label(text="Path", icon="ANIM")
        draw_path_panel(pbox, bpy.context, sel, None, cam_db.get("panels", {}).get("path"))

    # ── Flags (DB Cameras.flags, built-in only) ─────────────────────────
    if builtin:
        props = scene.og_props
        flags = cam_db.get("flags", [])
        n_on = sum(1 for f in flags if sel.get("og_cam_flag_" + f["id"], False))
        fbox = layout.box()
        fbox.prop(props, "og_cam_show_flags", text=f"Flags ({n_on} on)",
                  icon="TRIA_DOWN" if props.og_cam_show_flags else "TRIA_RIGHT", emboss=False)
        if props.og_cam_show_flags:
            mine  = [f for f in flags if mode in f.get("modes", [])]
            other = [f for f in flags if mode not in f.get("modes", [])]
            for group, title in ((mine, "For this mode"), (other, "Other")):
                if not group:
                    continue
                col = fbox.column(align=True)
                col.label(text=title + ":")
                for f in group:
                    key = "og_cam_flag_" + f["id"]
                    on = bool(sel.get(key, False))
                    r = col.row(align=True)
                    op = r.operator("og.toggle_actor_bool_field", text=f.get("label", f["id"]),
                                    icon="CHECKBOX_HLT" if on else "CHECKBOX_DEHLT")
                    op.prop_key = key
                    i = r.row(); i.enabled = False
                    i.label(text=f.get("description", ""))

    # ── Look-at target ───────────────────────────────────────────────────
    look_at_name = sel.get("og_cam_look_at", "").strip()
    look_obj = scene.objects.get(look_at_name) if look_at_name else None

    lbox = layout.box()
    lbox.label(text="Look-At", icon="PIVOT_CURSOR")
    if look_obj:
        lrow = lbox.row(align=True)
        lrow.label(text=f"Target: {look_at_name}", icon="CHECKMARK")
        op = lrow.operator("og.select_and_frame", text="", icon="VIEWZOOM")
        op.obj_name = look_at_name
        op = lbox.operator("og.set_cam_prop", text="Clear Look-At", icon="X")
        op.cam_name = sel.name; op.prop_name = "og_cam_look_at"; op.str_val = ""
        lbox.label(text="Camera ignores rotation — aims at target", icon="INFO")
    else:
        lbox.label(text="None (uses camera rotation)", icon="DOT")
        lbox.operator("og.spawn_cam_look_at", text="Add Look-At Target", icon="PIVOT_CURSOR")

    # ── Rotation info ────────────────────────────────────────────────────
    try:
        q = sel.matrix_world.to_quaternion()
        rbox = layout.box()
        rbox.label(text=f"Rot (wxyz): {q.w:.2f} {q.x:.2f} {q.y:.2f} {q.z:.2f}", icon="ORIENTATION_GIMBAL")
        if abs(q.w) > 0.99 and not look_obj:
            rbox.label(text="⚠ Camera has no rotation!", icon="ERROR")
            rbox.label(text="Rotate it to aim, then export.")
    except Exception:
        pass

    # ── Volumes: the standard Volume panel (DB Cameras.panels.volume) ────
    from .actor import draw_volume_panel
    vbox = layout.box()
    vbox.label(text="Volumes", icon="MESH_CUBE")
    vopts = dict(cam_db.get("panels", {}).get("volume") or {})
    if not builtin:
        vopts.pop("roles", None)     # roles need built-in cameras
    vopts["empty_text"] = "No volume — the camera never activates"
    draw_volume_panel(vbox, bpy.context, sel, vopts)



def _draw_selected_cam_anchor(layout, sel, scene):
    """Draw settings for a camera anchor (*_CAM)."""
    layout.label(text=sel.name, icon="CAMERA_DATA")
    # Find parent
    parent_name = sel.name[:-4]  # strip _CAM
    parent = scene.objects.get(parent_name)
    if parent:
        row = layout.row(align=True)
        row.label(text=f"Anchored to: {parent_name}", icon="LINKED")
        op = row.operator("og.select_and_frame", text="", icon="VIEWZOOM")
        op.obj_name = parent_name
    else:
        layout.label(text=f"⚠ Parent '{parent_name}' not found", icon="ERROR")



def _draw_selected_navmesh(layout, sel):
    """Draw info for a mesh that is linked as navmesh."""
    layout.label(text=sel.name, icon="MOD_MESHDEFORM")

    # Find which actors reference this mesh
    linked_actors = _scan_cached(("nav_users", sel.name), lambda: [
        o.name for o in bpy.data.objects if o.get("og_navmesh_link") == sel.name])

    if linked_actors:
        box = layout.box()
        box.label(text=f"Used by {len(linked_actors)} actor(s):", icon="LINKED")
        for name in linked_actors[:6]:
            row = box.row(align=True)
            row.label(text=f"  {name}")
            op = row.operator("og.select_and_frame", text="", icon="VIEWZOOM")
            op.obj_name = name
        if len(linked_actors) > 6:
            box.label(text=f"  … and {len(linked_actors) - 6} more")
    else:
        layout.label(text="Not linked to any actor", icon="INFO")

    try:
        tc = sum(len(p.vertices) - 2 for p in sel.data.polygons)          # (no triangulating per redraw)
        r = layout.row(); r.alert = tc > 255
        r.label(text=f"{tc} triangles" + (" (the game allows 255)" if tc > 255 else ""), icon="MESH_DATA")
    except Exception:
        pass
    from ..export.navmesh import nav_issues, nav_soft_issues
    from ..custom_actors import _GEN                 # (its triangles in world space: follows moves too)
    hard, soft = _scan_cached(("nav_issues", sel.name, _GEN[0]), lambda: (nav_issues(sel), nav_soft_issues(sel)))
    for issue in hard:
        w = layout.row(); w.alert = True
        w.label(text=issue, icon="ERROR")
    for issue in soft:        # soft: works, enemies can't use all of it
        layout.label(text=issue, icon="INFO")
    from ..nav_ui import draw_nav_extras
    draw_nav_extras(layout, sel)



def _draw_selected_mesh_collision(layout, obj):
    """Draw collision properties for any mesh object."""
    box = layout.box()
    box.label(text="Collision", icon="MOD_PHYSICS")

    box.prop(obj, "set_collision")
    if obj.set_collision:
        col = box.column(align=True)
        col.prop(obj, "ignore")
        col.prop(obj, "collide_mode")
        col.prop(obj, "collide_material")
        col.prop(obj, "collide_event")
        r = col.row(align=True)
        r.prop(obj, "noedge");  r.prop(obj, "noentity")
        r2 = col.row(align=True)
        r2.prop(obj, "nolineofsight"); r2.prop(obj, "nocamera")



def _draw_selected_mesh_visibility(layout, obj):
    """Draw visibility and weight properties for any mesh object."""
    box = layout.box()
    box.label(text="Visibility & Weights", icon="HIDE_OFF")
    box.prop(obj, "set_invisible")
    box.prop(obj, "enable_custom_weights")
    box.prop(obj, "copy_eye_draws")
    box.prop(obj, "copy_mod_draws")



def _draw_selected_mesh_navtag(layout, obj):
    """Draw navmesh mark/unmark controls for mesh objects."""
    is_tagged = obj.get("og_navmesh", False)
    box = layout.box()
    box.label(text="NavMesh Tag", icon="MOD_MESHDEFORM")
    if is_tagged:
        box.label(text="✓ Tagged as navmesh geometry", icon="CHECKMARK")
        box.operator("og.unmark_navmesh", text="Unmark as NavMesh", icon="X")
    else:
        box.label(text="Not tagged as navmesh", icon="DOT")
        box.operator("og.mark_navmesh", text="Mark as NavMesh", icon="CHECKMARK")
        from ..nav_ui import draw_nav_generate
        draw_nav_generate(layout, obj)



class OG_PT_SelectedObject(Panel):
    bl_label       = "🔍  Object Settings"
    bl_idname      = "OG_PT_selected_object"
    bl_order = 4
    bl_space_type  = "VIEW_3D"
    bl_region_type = "UI"
    bl_category    = "OpenGOAL"

    @classmethod
    def poll(cls, ctx):
        return True  # Always visible — draw handles empty/unmanaged selection

    def draw(self, ctx):
        layout = self.layout
        sel    = ctx.active_object

        if sel is None:
            layout.label(text="Select an object to inspect", icon="INFO")
            return

        # Frame / Duplicate / Delete for the selection: Object Controls panel
        if not _og_managed_object(sel):
            layout.label(text=sel.name, icon="OBJECT_DATA")
            layout.label(text="Not an OpenGOAL-managed object", icon="INFO")
            return

        # ── Active object name + type — sub-panels carry the detail ─────────
        name = sel.name
        if is_actor(name):
            parts = name.split("_", 2)
            etype = parts[1] if len(parts) >= 3 else ""
            einfo = ENTITY_DEFS.get(etype, {})
            label = einfo.get("label", etype)
            cat   = einfo.get("cat", "")
            row = layout.row()
            row.label(text=label, icon="OBJECT_DATA")
            sub = row.row(); sub.enabled = False
            sub.label(text=f"[{cat}]")
            desc = ENTITY_WIKI.get(etype, {}).get("desc", "")
            if desc:
                hd, body = layout.panel("og_sel_desc", default_closed=True)
                hd.label(text="Description", icon="INFO")
                if body is not None:
                    from .spawn import _wrap_text
                    col = body.column(align=True); col.scale_y = 0.85
                    for line in _wrap_text(desc, width=40):
                        col.label(text=line if line else " ")
        elif name.startswith("CHECKPOINT_") and not name.endswith("_CAM"):
            layout.label(text=name, icon="EMPTY_SINGLE_ARROW")
            from ..required import draw_object_notes      # (near a base-game load boundary: cached)
            draw_object_notes(layout, ctx.scene, sel)
        elif name.startswith("AMBIENT_"):
            layout.label(text=name, icon="SPEAKER")
        elif name.startswith("CAMERA_") and sel.type == "CAMERA":
            layout.label(text=name, icon="CAMERA_DATA")
        elif name.startswith("VOL_"):
            layout.label(text=name, icon="MESH_CUBE")
        elif name.startswith("LOADBND_"):
            layout.label(text=name, icon="MOD_EDGESPLIT")
        elif name.endswith("_CAM"):
            layout.label(text=name, icon="CAMERA_DATA")
        elif sel.type == "MESH":
            layout.label(text=name, icon="MOD_MESHDEFORM" if (sel.get("og_navmesh") or name.startswith("NAVMESH_")) else "MESH_DATA")
        elif sel.type == "CURVE":
            layout.label(text=name, icon="CURVE_DATA")
        else:
            layout.label(text=name, icon="OBJECT_DATA")



class OG_PT_SelectedCollision(Panel):
    bl_label       = "Collision"
    bl_idname      = "OG_PT_selected_collision"
    bl_space_type  = "VIEW_3D"
    bl_region_type = "UI"
    bl_category    = "OpenGOAL"
    bl_parent_id   = "OG_PT_selected_object"
    bl_options     = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, ctx):
        sel = ctx.active_object
        from ..collections import mesh_panels
        return sel is not None and sel.type == "MESH" and "COLLISION" in mesh_panels(sel)

    def draw(self, ctx):
        _draw_selected_mesh_collision(self.layout, ctx.active_object)
        self.layout.separator(factor=0.2)
        _draw_selected_mesh_visibility(self.layout, ctx.active_object)



class OG_PT_SelectedNavMeshTag(Panel):
    bl_label       = "NavMesh"
    bl_idname      = "OG_PT_selected_navmesh_tag"
    bl_space_type  = "VIEW_3D"
    bl_region_type = "UI"
    bl_category    = "OpenGOAL"
    bl_parent_id   = "OG_PT_selected_object"
    bl_options     = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, ctx):
        sel = ctx.active_object
        from ..collections import mesh_panels
        return sel is not None and sel.type == "MESH" and "NAVMESH" in mesh_panels(sel)

    def draw(self, ctx):
        sel = ctx.active_object
        _draw_selected_mesh_navtag(self.layout, sel)
        if not sel.name.startswith(("VOL_", "CPVOL_")):
            from ..link_utils import draw_link_utils
            draw_link_utils(self.layout, ctx, "NAV", sel)



class OG_PT_SelectedPathCurve(Panel):
    bl_label       = "Path"
    bl_idname      = "OG_PT_selected_path_curve"
    bl_space_type  = "VIEW_3D"
    bl_region_type = "UI"
    bl_category    = "OpenGOAL"
    bl_parent_id   = "OG_PT_selected_object"
    bl_options     = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, ctx):
        sel = ctx.active_object
        return sel is not None and sel.type == "CURVE"

    def draw(self, ctx):
        layout = self.layout
        sel = ctx.active_object
        users = _scan_cached(("curve_users", ctx.scene.name, sel.name), lambda: sorted(
            o.name for o in ctx.scene.objects if is_actor(o) and any(
                s.obj is sel for lst in [o.og_waypoint_sources] + [x.sources for x in o.og_extra_paths] for s in lst)))
        if users:
            col = layout.column(align=True)
            col.label(text=f"Path of {len(users)} actor(s):", icon="LINKED")
            for n in users[:6]:
                r = col.row(align=True)
                r.label(text=f"  {n}")
                r.operator("og.select_and_frame", text="", icon="VIEWZOOM").obj_name = n
            if len(users) > 6:
                col.label(text=f"  … and {len(users) - 6} more")
        else:
            h = layout.row(); h.enabled = False
            h.label(text="Not the path of any actor yet", icon="INFO")
        from ..link_utils import draw_link_utils
        draw_link_utils(layout, ctx, "PATH", sel)


def _link_targets(obj, lkey):
    """The set links of one lump key, in slot order: [(slot_index, target_name)]."""
    return sorted((e.slot_index, e.target_name) for e in (getattr(obj, "og_actor_links", None) or ())
                  if e.lump_key == lkey and e.target_name)


def link_header_text(obj, lkey):
    """A link panel's one-line header: 'key → name' (one connected), 'key  (N linked)', 'key  (not set)'."""
    t = _link_targets(obj, lkey)
    if len(t) == 1:
        return f"{lkey} → {t[0][1]}"
    return f"{lkey}  ({len(t)} linked)" if t else f"{lkey}  (not set)"


def link_required_empty(obj, etype, lkey, key_slots):
    """True when a required slot of this key has nothing linked (the header turns red)."""
    from ..data import _object_link_slot
    t = _link_targets(obj, lkey)
    for (sidx, _lbl, _acc, req) in key_slots:
        if not req:
            continue
        multi = bool(_object_link_slot(obj, etype, lkey, sidx).get("allow-multiple"))
        if not any(i == sidx or (multi and i > sidx) for i, _n in t):
            return True
    return False


def _draw_actor_links(layout, obj, scene, etype):
    """Draw the Actor Links panel for an ACTOR_ empty.

    Shows each defined slot with:
    - Current linked target (name + jump-to button) or 'Not set'
    - A 'Link →' button when exactly one compatible ACTOR_ is shift-selected
    - An X (clear) button when a link is set
    """
    # slots with "show-in" are drawn by that actor's own panel (battlecontroller)
    from ..data import _object_link_slots, custom_link_slots
    from ..actor_rename import note_for
    note = note_for(obj.name)            # (an F2 rename that changed the type part / dropped ACTOR_)
    if note:
        r = layout.row(); r.alert = True
        r.label(text=note, icon="ERROR")
    slots = [s for s in _object_link_slots(obj, etype) if not _db.link_slot(etype, s[0], s[1]).get("show-in")]
    custom = {k for k, _m in custom_link_slots(obj)} - {s[0] for s in _actor_link_slots(etype)}
    if not slots:
        layout.label(text="No entity link slots for this actor type.", icon="INFO")
        op = layout.operator("og.add_custom_link", text="Add custom link", icon="ADD")
        op.source_name = obj.name
        _draw_used_by(layout, obj, scene)
        return

    # Gather the currently shift-selected ACTOR_ empties (excluding this one)
    sel_actors = [
        o for o in bpy.context.selected_objects
        if o != obj
        and o.type == "EMPTY"
        and o.name.startswith("ACTOR_")
        and "_wp_" not in o.name
        and "_wpb_" not in o.name
    ]

    # Group slots by lump_key for display
    seen_keys = []
    for (lkey, sidx, label, accepted, required) in slots:
        if lkey not in seen_keys:
            seen_keys.append(lkey)

    # Slots only defined by the root "process" entry (alt-actor, prev / next,
    # nav-mesh-actor for every actor) and not linked go under a collapsed
    # "Other links": they're there for code that reads them indirectly.
    _root = next((pp for pp in (_db.find_parent("process") or {}).get("panels", [])
                  if pp.get("panel") == "actor-link"), {})
    generic = {(s.get("lump_key"), s.get("slot", 0)): s.get("label") for s in _root.get("slots", [])}

    def _is_generic(lkey):
        ks = [(sidx, lbl) for (lk, sidx, lbl, _a, _r) in slots if lk == lkey]
        return (all(generic.get((lkey, sidx)) == lbl for sidx, lbl in ks)
                and not any(e.lump_key == lkey for e in (getattr(obj, "og_actor_links", None) or [])))

    own = [k for k in seen_keys if not _is_generic(k)]
    other = [k for k in seen_keys if _is_generic(k)]

    def _draw_key(layout, lkey):
        key_slots = [(sidx, lbl, acc, req) for (lk, sidx, lbl, acc, req) in slots if lk == lkey]

        # one collapsible panel per link (open / closed remembered per link name); its header is one
        # line: the link + how many are connected, or the one connected object's name
        hd, box = layout.panel(f"og_link_{lkey}", default_closed=False)
        hd.alert = link_required_empty(obj, etype, lkey, key_slots)
        hd.label(text=link_header_text(obj, lkey), icon="LINKED")
        if lkey in custom:
            sub = hd.row(align=True)
            sub.label(text="(custom)")
            op = sub.operator("og.remove_custom_link", text="", icon="X")
            op.source_name = obj.name; op.lump_key = lkey
        if box is None:
            return
        # prev/next: one click links the whole selection in outliner order
        if lkey in ("prev-actor", "next-actor") and len(sel_actors) >= 1:
            row = box.row()
            row.operator("og.link_chain_selected",
                         text=f"Chain {len(sel_actors) + 1} selected by name (prev / next)", icon="LINK_BLEND")
            row.operator("og.edit_link_order", text="Edit order", icon="SORTALPHA")

        for (sidx, label, accepted, required) in key_slots:
            _draw_link_slot(box, obj, scene, etype, lkey, sidx, label, accepted, required, sel_actors)

    for lkey in own:
        _draw_key(layout, lkey)
    if not own:
        layout.label(text="No links this actor is known to use", icon="INFO")
    props = scene.og_props
    box = layout.box()
    box.prop(props, "show_other_links", emboss=False,
             icon="TRIA_DOWN" if props.show_other_links else "TRIA_RIGHT",
             text=f"Other links ({', '.join(other)})" if other else "Other links")
    if props.show_other_links:
        for lkey in other:
            _draw_key(box, lkey)
        op = box.operator("og.add_custom_link", text="Add custom link", icon="ADD")
        op.source_name = obj.name
    _draw_used_by(layout, obj, scene)


def _draw_used_by(layout, obj, scene):
    """"Actor linked on N entities" (collapsed, only when something links to it): the actors / volumes /
    fields pointing at this actor, a button to select each, Select all in the header. A cached lookup
    (actor_rename.referrers: one scan per edit)."""
    from ..actor_rename import referrers
    from ..object_tools import _natural
    refs = referrers(scene).get(obj.name)
    if not refs:
        return
    srcs = sorted({r[0] for r in refs}, key=_natural)
    hd, body = layout.panel("og_link_used_by", default_closed=True)
    hd.label(text=f"Actor linked on {len(srcs)} entit{'y' if len(srcs) == 1 else 'ies'}", icon="LINKED")
    op = hd.operator("og.select_objects", text="", icon="RESTRICT_SELECT_OFF")
    op.names = "\n".join(srcs)
    if body is None:
        return
    col = body.column(align=True)
    for src, kind, detail in sorted(refs, key=lambda r: (_natural(r[0]), r[2])):
        r = col.row(align=True)
        r.label(text=f"{src}  ({detail or kind})",          # (the link / field name, or "volume")
                icon="MESH_CUBE" if kind == "volume" else "LINKED")
        r.operator("og.select_and_frame", text="", icon="VIEWZOOM").obj_name = src


def _link_target_etype(o):
    parts = o.name.split("_", 2)
    return parts[1] if len(parts) >= 3 else ""


def _draw_vol_link_add(layout, target):
    """Target side of volume links (cameras, checkpoints, aggro triggers):
    Link buttons for shift-selected VOL_ meshes, then a volume search."""
    for v in [o for o in bpy.context.selected_objects
              if o.type == "MESH" and o.name.startswith("VOL_") and not _vol_has_link_to(o, target.name)][:6]:
        op = layout.row().operator("og.add_link_from_selection", text=f"Link → {v.name}", icon="MESH_CUBE")
        op.vol_name = v.name; op.target_name = target.name
    _draw_link_search(layout, "Search volume…", "og.vol_link_search",
                      target_name=target.name, search_for="volume")


def _draw_link_search(box, text, op_id, accepted=None, **props):
    """The "Search…" button every link UI ends with (actor slots, path
    curves): opens a searchable list of every candidate in the scene. With a
    specific "accepts" list, a "?" button lists every actor type that fits."""
    row = box.row(align=True)
    op = row.operator(op_id, text=text, icon="VIEWZOOM")
    for k, v in props.items():
        setattr(op, k, v)
    if accepted and "any" not in accepted:
        h = row.operator("og.show_link_types", text="", icon="QUESTION")
        h.source_name = props.get("source_name", ""); h.lump_key = props.get("lump_key", "")
        h.slot_index = props.get("slot_index", 0)


def _draw_link_buttons(box, obj, lkey, sidx, accepted, sel_actors, append, skip=()):
    """One Link button per shift-selected actor, then a search button for
    picking any actor by name. Types outside "accepts" (or their parent
    types) still link, flagged with a warning."""
    cands = [o for o in sel_actors if o.name not in skip]
    search = dict(source_name=obj.name, lump_key=lkey, slot_index=sidx, append=append)
    if not cands:
        _draw_link_search(box, "Search actor…  (or shift-select one)", "og.link_actor_search", accepted, **search)
        return
    for tgt in cands[:6]:
        ok = _db.link_accepts(accepted, _link_target_etype(tgt))
        row = box.row()
        op = row.operator("og.set_actor_link",
                          text=(f"{'Add' if append else 'Link'} → {tgt.name}" + ("" if ok else "  (unexpected type)")),
                          icon="LINKED" if ok else "QUESTION")
        op.source_name = obj.name; op.lump_key = lkey; op.slot_index = sidx
        op.target_name = tgt.name; op.append = append
    if any(not _db.link_accepts(accepted, _link_target_etype(t)) for t in cands[:6]):
        hint = box.row(); hint.enabled = False
        hint.label(text=f"  Expected: {_db.accepts_text(accepted)} — others may not work", icon="INFO")
    if len(cands) > 6:
        box.label(text=f"... and {len(cands) - 6} more selected")
    _draw_link_search(box, "Search actor…", "og.link_actor_search", accepted, **search)


def _draw_link_slot(box, obj, scene, etype, lkey, sidx, label, accepted, required, sel_actors):
    from ..data import _actor_multi_links, _object_link_slot
    multi = bool(_object_link_slot(obj, etype, lkey, sidx).get("allow-multiple"))
    row = box.row(align=True)
    req_mark = " *" if required else ""
    row.label(text=f"[{sidx}{'+' if multi else ''}] {label}{req_mark}")

    if multi:
        ents = _actor_multi_links(obj, lkey, sidx)
        for e in ents:
            r2 = box.row(align=True)
            tgt = scene.objects.get(e.target_name)
            if tgt is None:
                r2.alert = True
                r2.label(text=f"⚠ missing: {e.target_name}", icon="ERROR")
            else:
                ok = _db.link_accepts(accepted, _link_target_etype(tgt))
                r2.label(text=e.target_name + ("" if ok else "  (unexpected type)"),
                         icon="CHECKMARK" if ok else "QUESTION")
                op = r2.operator("og.select_and_frame", text="", icon="VIEWZOOM"); op.obj_name = e.target_name
            op = r2.operator("og.clear_actor_link", text="", icon="X")
            op.source_name = obj.name; op.lump_key = lkey; op.slot_index = e.slot_index; op.first_slot = sidx
        if not ents:
            r2 = box.row()
            r2.alert = required             # red = a required field is missing
            r2.enabled = required
            r2.label(text=("Required — none linked" if required else "Optional — none linked"),
                     icon="ERROR" if required else "DOT")
        left = [o for o in sel_actors if o.name not in {e.target_name for e in ents}]
        if len(left) >= 2:
            op = box.operator("og.link_add_selected", text=f"Add all {len(left)} selected (name order)", icon="ADD")
            op.source_name = obj.name; op.lump_key = lkey; op.slot_index = sidx
        if len(ents) + len(left) >= 2:
            op = box.operator("og.edit_link_order", text="Edit order", icon="SORTALPHA")
            op.source_name = obj.name; op.lump_key = lkey; op.slot_index = sidx
        _draw_link_buttons(box, obj, lkey, sidx, accepted, sel_actors, append=True,
                           skip={e.target_name for e in ents})
        return

    entry = _actor_get_link(obj, lkey, sidx)
    current_name = entry.target_name if entry else ""
    current_obj  = scene.objects.get(current_name) if current_name else None
    if current_obj:
        row2 = box.row(align=True)
        ok = _db.link_accepts(accepted, _link_target_etype(current_obj))
        row2.label(text=current_name + ("" if ok else "  (unexpected type)"), icon="CHECKMARK" if ok else "QUESTION")
        op = row2.operator("og.select_and_frame", text="", icon="VIEWZOOM")
        op.obj_name = current_name
        op = row2.operator("og.clear_actor_link", text="", icon="X")
        op.source_name = obj.name; op.lump_key = lkey; op.slot_index = sidx
    elif current_name:
        row2 = box.row(align=True)
        row2.alert = True
        row2.label(text=f"⚠ missing: {current_name}", icon="ERROR")
        op = row2.operator("og.clear_actor_link", text="", icon="X")
        op.source_name = obj.name; op.lump_key = lkey; op.slot_index = sidx
    else:
        row2 = box.row(align=True)
        row2.alert = required               # red = a required field is missing
        row2.enabled = required
        req_text = "Required — not set" if required else "Optional — not set"
        row2.label(text=req_text, icon="ERROR" if required else "DOT")
    _draw_link_buttons(box, obj, lkey, sidx, accepted, sel_actors, append=False,
                       skip={current_name} if current_obj else ())


class OG_PT_LoadBoundarySettings(Panel):
    bl_label       = "Load Boundary"
    bl_idname      = "OG_PT_load_boundary_settings"
    bl_space_type  = "VIEW_3D"
    bl_region_type = "UI"
    bl_category    = "OpenGOAL"
    bl_parent_id   = "OG_PT_selected_object"
    bl_options     = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, ctx):
        sel = ctx.active_object
        return sel is not None and sel.name.startswith("LOADBND_")

    def draw(self, ctx):
        _draw_selected_load_boundary(self.layout, ctx.active_object, ctx.scene)



def include_override_notes(obj, scene=None):
    """The Custom Lumps note lines for an actor overridden by its level's Always Include ("Overridden by Always
    Include: trans, lump movie-pos"; ring chain / distribute copies: one line per copy name). Cached by the
    include text (includes.col_data)."""
    try:
        from ..export import includes as _inc
        from ..collections import _active_level_col, actor_lump_name
        scene = scene or bpy.context.scene
        lname = actor_lump_name(obj.name, scene)
        found = _inc.overrides_for(_active_level_col(scene), lname)
    except Exception:
        return []
    return [f"Overridden by Always Include{'' if n == lname else f' ({n})'}: {', '.join(keys) or 'nothing'}"
            for n, keys in found]


def _draw_lump_panel(layout, obj):
    """Draw the Custom Lumps assisted-entry list for an ACTOR_ empty."""
    rows   = obj.og_lump_rows
    index  = obj.og_lump_rows_index

    # Export as: another etype for this actor (a custom child type ...)
    layout.prop(obj, "og_export_as", icon="EXPORT")
    if obj.og_export_as.strip():
        sub = layout.row()
        sub.enabled = False
        sub.label(text=f"Exported as {obj.og_export_as.strip()}, settings of {obj.name.split('_', 2)[1]}", icon="INFO")
    # Always Include actors named like this one override it (export/includes.py merge_actors)
    for _t in include_override_notes(obj):
        sub = layout.row()
        sub.enabled = False
        sub.label(text=_t, icon="TEXT")
    layout.separator(factor=0.5)

    # Column header labels
    hdr = layout.row(align=True)
    hdr.label(text="Key")
    hdr.label(text="Type")
    hdr.label(text="Value")

    # Scrollable UIList  — 5 rows visible, expandable
    layout.template_list(
        "OG_UL_LumpRows", "",
        obj, "og_lump_rows",
        obj, "og_lump_rows_index",
        rows=2,
        maxrows=6,
    )

    # Add / Remove buttons
    row = layout.row(align=True)
    row.operator("og.add_lump_row",    text="Add",    icon="ADD")
    row.operator("og.remove_lump_row", text="Remove", icon="REMOVE")

    # Inline error detail for the currently selected row
    if rows and 0 <= index < len(rows):
        item = rows[index]
        _, err = _parse_lump_row(item.key, item.ltype, item.value)
        if err:
            box = layout.box()
            box.label(text=f"⚠ Row {index+1}: {err}", icon="ERROR")
        elif item.key.strip() in _LUMP_HARDCODED_KEYS:
            box = layout.box()
            box.label(text=f"'{item.key}' overrides addon default", icon="INFO")

    if not rows:
        sub = layout.row()
        sub.enabled = False
        sub.label(text="No custom lumps — click Add to start", icon="INFO")



class OG_PT_SelectedLumps(Panel):
    bl_label       = "Custom Lumps"
    bl_idname      = "OG_PT_selected_lumps"
    bl_space_type  = "VIEW_3D"
    bl_region_type = "UI"
    bl_category    = "OpenGOAL"
    bl_parent_id   = "OG_PT_selected_object"
    bl_order       = 20
    bl_options     = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, ctx):
        sel = ctx.active_object
        return (sel is not None
                and sel.name.startswith("ACTOR_")
                and "_wp_" not in sel.name)

    def draw(self, ctx):
        _draw_lump_panel(self.layout, ctx.active_object)



def _draw_lump_ref_section(layout, title, entries, icon="DOT"):
    """Draw a read-only reference section (entries from db.lump_reference)."""
    if not entries:
        return
    box = layout.box()
    box.label(text=title, icon=icon)
    col = box.column(align=True)
    for e in entries:
        key, ltype, desc = e["key"], e["type"], e["desc"]
        row = col.row(align=True)
        row.label(text=key, icon="KEYFRAME")
        sub = row.row(align=True)
        sub.enabled = False
        sub.label(text=ltype)
        op = row.operator("og.use_lump_ref", text="", icon="ADD")
        op.lump_key   = key
        op.lump_ltype = e["row_type"]
        # Description as a greyed-out label on the next line
        desc_row = col.row()
        desc_row.enabled = False
        desc_row.label(text=f"  {desc}")
        col.separator(factor=0.3)



class OG_PT_SelectedLumpReference(Panel):
    bl_label       = "Lump Reference"
    bl_idname      = "OG_PT_selected_lump_reference"
    bl_space_type  = "VIEW_3D"
    bl_region_type = "UI"
    bl_category    = "OpenGOAL"
    bl_parent_id   = "OG_PT_selected_lumps"
    bl_options     = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, ctx):
        sel = ctx.active_object
        return (sel is not None
                and sel.name.startswith("ACTOR_")
                and "_wp_" not in sel.name)

    def draw(self, ctx):
        layout = self.layout
        sel    = ctx.active_object
        parts  = sel.name.split("_", 2)
        if len(parts) < 3:
            layout.label(text="Unknown actor type", icon="ERROR")
            return
        etype = parts[1]
        einfo = ENTITY_DEFS.get(etype, {})
        label = einfo.get("label", etype)

        entries = _lump_ref_for_etype(etype)

        layout.label(text=f"Available lumps for: {label}", icon="INFO")
        layout.label(text="Read from its panels and parents · + adds a Custom Lumps row")
        layout.separator(factor=0.4)

        # one section per record the lumps come from: this actor, then its
        # parents nearest-first
        order = [etype] + [p.get("etype") for p in _db.parent_chain(etype)]
        for src in order + sorted({e["source"] for e in entries} - set(order)):
            group = [e for e in entries if e["source"] == src]
            if src == etype:
                _draw_lump_ref_section(layout, f"{label} (this actor)", group, icon="OBJECT_DATA")
            else:
                _draw_lump_ref_section(layout, f"From parent: {src}", group, icon="OUTLINER_OB_EMPTY")
        if not entries:
            sub = layout.row(); sub.enabled = False
            sub.label(text=f"No lumps known for {label}", icon="INFO")




# ─── Classes to register ───────────────────────────────────────────────────
class OG_PT_MeshPreviewSettings(Panel):
    bl_label       = "Mesh Preview Settings"
    bl_idname      = "OG_PT_mesh_preview_settings"
    bl_space_type  = "VIEW_3D"
    bl_region_type = "UI"
    bl_category    = "OpenGOAL"
    bl_parent_id   = "OG_PT_selected_object"
    bl_order       = 40
    bl_options     = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, ctx):
        o = ctx.active_object
        if o is None:
            return False
        return (o.name.startswith("ACTOR_")
                or (o.parent is not None and o.parent.name.startswith("ACTOR_")))

    def draw(self, ctx):
        o     = ctx.active_object
        actor = o if o.name.startswith("ACTOR_") else o.parent
        col   = self.layout.column()
        col.operator("og.refresh_preview_model", icon="FILE_REFRESH")
        col.separator()
        col.prop(actor, "og_preview_offset")
        col.prop(actor, "og_preview_override")


CLASSES = (
    OG_PT_SelectedObject,
    OG_PT_SelectedCollision,
    OG_PT_SelectedNavMeshTag,
    OG_PT_SelectedPathCurve,
    OG_PT_MeshPreviewSettings,
    OG_PT_LoadBoundarySettings,
    OG_PT_SelectedLumps,
    OG_PT_SelectedLumpReference,
)
