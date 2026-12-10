# OpenGOAL Level Tools — compare with Blender alone (paste into Blender's Text Editor in your big .blend, Run Script).
# Adds a plain Empty with Blender's own Add > Empty (no add-on code), measures the same steps as profile_spawn.py,
# and counts what is in the file. The report goes to a Text named "og_blender_add_profile". Ctrl+Z removes the Empty.
import bpy, time

REPORT = "og_blender_add_profile"
out = []


def write_report():
    t = bpy.data.texts.get(REPORT) or bpy.data.texts.new(REPORT)
    t.clear()
    t.write("\n".join(out))


obs = bpy.data.objects
prev = sum(1 for o in obs if o.get("og_preview_mesh") or o.get("og_waypoint_preview_mesh"))
out.append(f"objects: {len(obs)}   of them add-on previews: {prev}   empties: {sum(o.type == 'EMPTY' for o in obs)}"
           f"   meshes objects: {sum(o.type == 'MESH' for o in obs)}")
out.append(f"objects with modifiers: {sum(1 for o in obs if len(o.modifiers))}   constraints: "
           f"{sum(1 for o in obs if len(o.constraints))}   drivers: "
           f"{sum(len(o.animation_data.drivers) for o in obs if o.animation_data)}")

t0 = time.perf_counter()
bpy.ops.object.empty_add("EXEC_DEFAULT", location=bpy.context.scene.cursor.location)
out.append(f"\n1. Blender's Add > Empty: {(time.perf_counter() - t0) * 1000:.0f} ms")
t0 = time.perf_counter()
bpy.context.view_layer.update()
out.append(f"2. scene update after it: {(time.perf_counter() - t0) * 1000:.0f} ms")
t0 = time.perf_counter()
bpy.ops.ed.undo_push(message="profile")
out.append(f"3. undo step: {(time.perf_counter() - t0) * 1000:.0f} ms")
_t = {"start": time.perf_counter()}


def _after():
    out.append(f"4. until the first redraw finished: {(time.perf_counter() - _t['start']) * 1000:.0f} ms")
    write_report()
    print(f"[og] written to the Text '{REPORT}'")
    return None


bpy.app.timers.register(_after, first_interval=0.0)
write_report()
