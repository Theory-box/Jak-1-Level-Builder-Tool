# OpenGOAL Level Tools — spawn profiler (paste into Blender's Text Editor in your big .blend and press Run Script).
# It spawns one actor of the type picked in Spawn Objects at the 3D cursor, profiles it, then measures the undo
# step and the next redraw. The report goes to a Text named "og_spawn_profile" (open it in the Text Editor).
# Ctrl+Z afterwards removes the test actor.
import bpy, cProfile, pstats, io, time

REPORT = "og_spawn_profile"
out = []


def log(s):
    out.append(s)


def write_report():
    t = bpy.data.texts.get(REPORT) or bpy.data.texts.new(REPORT)
    t.clear()
    t.write("\n".join(out))


et = bpy.context.scene.og_props.entity_type
log(f"actor type: {et}   objects in file: {len(bpy.data.objects)}   meshes: {len(bpy.data.meshes)}")

# 1. the spawn operator itself (everything Python does: the add-on, the importer, bpy.ops calls)
pr = cProfile.Profile()
t0 = time.perf_counter()
pr.enable()
bpy.ops.og.spawn_entity("EXEC_DEFAULT")
pr.disable()
t1 = time.perf_counter()
log(f"\n1. spawn operator: {(t1 - t0) * 1000:.0f} ms")
s = io.StringIO()
pstats.Stats(pr, stream=s).sort_stats("cumulative").print_stats(35)
log(s.getvalue())

# 2. the scene update Blender does for it (dependency graph)
t0 = time.perf_counter()
bpy.context.view_layer.update()
log(f"2. scene update after it: {(time.perf_counter() - t0) * 1000:.0f} ms")

# 3. an undo step like the one Blender pushes after an operator
t0 = time.perf_counter()
bpy.ops.ed.undo_push(message="profile")
log(f"3. undo step: {(time.perf_counter() - t0) * 1000:.0f} ms")

# 4. the next redraw of the window (the panels, the viewport, the preview load timer if any)
_t = {"start": time.perf_counter(), "n": 0}


def _after():
    _t["n"] += 1
    log(f"4. until the first redraw finished: {(time.perf_counter() - _t['start']) * 1000:.0f} ms"
        if _t["n"] == 1 else f"   timer tick {_t['n']}: {(time.perf_counter() - _t['start']) * 1000:.0f} ms")
    if _t["n"] < 3:
        return 0.0
    write_report()
    print(f"[og] spawn profile written to the Text '{REPORT}'")
    return None


bpy.app.timers.register(_after, first_interval=0.0)
write_report()
