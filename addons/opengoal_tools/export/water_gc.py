"""The Water template's GOAL (custom_water.py) and its placed actors' lumps.

Code: <name> is a child of the game's water-vol (so floaters' water-actor links, Jak's water and the liquids work as
with the game's water actors), drawn with its art group. Each frame:
  - <name>-tick: the waves' phases (each one an accumulator, + its turn a tick x the ticks since the last frame,
    wrapped every frame: smooth at any game time / frame rate), their fade by the camera's distance to the
    plane (Fade start / end), the dark eco pulse, hidden when the camera is 2 m under the surface (like water-anim);
  - the skeleton's prebind function moves each wave bone (the root's children) up / down by <name>-wave at its world
    x / z (the game's ripple formula: the waves' sum limited to 127 (softly: CW.knee), x global scale / 128; the
    phases relative to the plane's origin / ring centers) and turns it to the
    surface's slope there (<name>-wave-slope: the formula's derivative), so the skinned normals (the env map's
    reflection) follow the waves;
  - get-ripple-height (floaters: rigid bodies, ogre-steps ... linked to it) = the water height + <name>-wave;
  - update! (water-vol's, every frame): while Jak is in its volume his water's base height is the wave height under
    him (use-ripple-offset stays off: that one needs the game's ripple data), Floor for diving: his water's
    bottom-height so the diving floor stays flat, Floor depth under the placed height, and Pushes Jak moves him along the waves
    while he touches it (like the whirlpool), faded by his depth under the surface: 0 above the wade depth, wade ->
    swim depth 0 -> full, full deeper / swimming (the goggles' view follows the push). The goggles (first person
    view) end with the game's 'no-look-around event when he's in them at the swim depth / swimming, and once when he
    leaves the volume (wv-in: in it last frame).
Its process heap: an entity's process gets its type's entity-info heap size, cached in method-table 13 and copied from
water-vol's (3 KB: the skeleton's nodes / bones didn't fit, process-drawable-art-error "memory"), so the code points
that slot at its own entity-info sized for its bones (in game: 100 bones -> 17 KB).
Lumps (water_lumps, export/actors.py): water-height = the placed height, the placed one's wade / swim depths (Water
Settings panel; unset: the template's), its liquid's flags, the diving floor (Floor for diving: the placed one's Floor depth, else the template's (default Volume depth - 0.5 m), off: none); attack-event (lava / dark eco / tar); vol = a box over the plane from its surface (the water-height) down
Volume depth, unless a VOL_ mesh is linked (the game tests Jak's position, his feet, against it).
Electric water (see "electric water" below): + 'sync / 'percent (on / off times) or 'follow-slot / 'follow-threshold
(a mood effect: only set on placed ones); + 'elec-color (vector) / 'elec-glow / 'elec-switch / 'elec-rate (floats) /
'elec-snd-on / 'elec-snd-loop / 'elec-snd-off (a sound's name, "none") / 'elec-part (the group's name, "none") /
'drive-slot (uint32: 1 + the light slot it drives, 0 none) only when the placed one set its own (different from the
template's, compiled into the code as their defaults).
"""
from __future__ import annotations

import math

M = 4096.0
ABOVE = 0.0                 # the volume's top above the surface (m): the surface itself (the water-height lump)
NO_FLOOR = 10000.0          # bottom-height (m) with Floor for diving off: far below any volume (no floor)


def _f(x):
    s = f"{float(x):.6f}".rstrip("0")
    return s + "0" if s.endswith(".") else s


def water_gc(scene, a):
    from .. import custom_actors as CA
    from .. import custom_water as CW
    from .actors_export import _art, _def_actor
    n, anims, art = _art(a)
    w = a.water
    b = CA.bounds(a)
    terms = CW.wave_terms(w)
    radial = w.direction in ("CENTER_IN", "CENTER_OUT")
    rings = CW.ring_offsets(w)
    sign = 1.0 if w.direction == "CENTER_OUT" else -1.0
    x0, x1, y0, y1 = CW.plane_bounds(a)
    hx, hz = (x1 - x0) / 2 * M, (y1 - y0) / 2 * M
    cx, cz = (x0 + x1) / 2 * M, -(y0 + y1) / 2 * M
    fs, fe = w.fade_start * M, max(w.fade_end, w.fade_start + 0.01) * M
    amp = w.global_scale * M / 128.0
    code_flag = CW.LIQUID_CODE_FLAG.get(w.liquid)
    attack = CW.LIQUID_ATTACK.get(w.liquid)
    push = w.push if terms else 0.0
    arm = a.armature
    nodes = (len(arm.data.bones) if arm is not None and arm.type == "ARMATURE" else CA.MAX_BONES) + 4
    el = w.liquid == "ELECTRIC"
    # (+ 3 nodes: the game's, + 1: the GLB's end joint; the type's own fields come out of the heap too: electric
    # water + 1 KB for its fields, its sparks' launch control and its ambient sound)
    heap = -(-(4096 + 128 * nodes + (1024 if el else 0)) // 1024) * 1024
    out = ["", f";; ---- custom actor {n} (OpenGOAL Actors tab: Water, {CW.label(w.liquid).lower()}) ----",
           f";; {len(terms)} wave(s), {w.direction.lower().replace('_', ' ')} direction"
           + (f" (spread {math.degrees(w.spread):.0f} deg)" if w.direction == "ANGLE" else "")
           + (f" (irregularity {w.irregular:.2f}: ring centers off by "
              + ", ".join(f"{math.hypot(*o):.1f}" for o in rings) + " m)" if radial else "")
           + f"; height = the water height + (sum scale cos(phase), limited to 127) x {_f(w.global_scale)} m / 128"
           + (" x the pulse" if w.pulse else ""),
           f"(deftype {n} (water-vol)",
           "  ((wv-offs   float 4)            ; each wave's phase now (rotation units)",
           "   (wv-xmul   float 4)            ; its phase per game unit along world x (Center: along the radius)",
           "   (wv-zmul   float 4)            ; ... along world z",
           "   (wv-cx     float 4)            ; Center in / out: each wave's ring center (world x ...",
           "   (wv-cz     float 4)            ; ... z)",
           "   (wv-center vector :inline)     ; Center in / out: the center (world; the push)",
           "   (wv-push   vector :inline)     ; Pushes Jak: his push (units / s, world)",
           "   (wv-amp    float)              ; game units per wave scale unit now (fade, pulse)",
           "   (wv-fade   float)",
           "   (wv-last   float)              ; last frame's wv-amp (one more ja-post once the waves stop)",
           "   (wv-in     symbol)             ; Jak in its volume last frame (the goggles end when he leaves)"]
    if el:
        out += ["   (el-mult    vector :inline)    ; electric: its colour off (draw color-mult / color-emissive) ...",
                "   (el-emis    vector :inline)",
                "   (el-mult-on vector :inline)    ; ... and on",
                "   (el-emis-on vector :inline)",
                "   (el-snd     vector :inline)    ; its sounds' place: the plane's point nearest the camera",
                "   (el-sync    sync-info :inline) ; on / off times (the 'sync lump: period, phase)",
                "   (el-mode    int32)             ; 0 always on, 1 on / off times, 2 following a mood slot",
                "   (el-slot    int32)             ; 1 + the palette slot it follows ('follow-slot)",
                "   (el-pct     float)             ; the on part of the period ('percent)",
                "   (el-thresh  float)             ; on while the slot is stronger ('follow-threshold)",
                "   (el-fade    float)             ; 0 off .. 1 on (the colour; deadly at 1)",
                "   (el-acc     float)             ; sparks to launch",
                "   (el-cam     float)             ; the camera's distance to the plane",
                "   (el-swr     float)             ; the colour's switch: el-fade a second (1 / Switch time: 'elec-switch)",
                "   (el-rate    float)             ; spark groups a second over the plane ('elec-rate a second per 100 m2)",
                "   (el-son     string)            ; its Turn on / Turn off sounds (#f: none; 'elec-snd-on / -off)",
                "   (el-soff    string)",
                "   (el-drive   int32)             ; 1 + the light slot it drives (its palette fade control; 'drive-slot)",
                "   (el-on      symbol)            ; on now"]
    out += ["   (wv-frame  time-frame)))       ; the frame counter at the last phase update",
           _def_actor(a, n, b, art, anims),
           # its process heap: an entity's heap comes from its type's entity-info (cached in method-table 13,
           # copied from water-vol's: #xc00 bytes, too small for a skeleton: its nodes need 128 bytes each)
           f";; process heap: {heap} bytes (its skeleton: {nodes} nodes x 128 + 4 KB)",
           f"(set! (-> {n} method-table 13)",
           f"      (the-as function (new 'static 'entity-info :package \"game\" :art-group '() :pool '*16k-dead-pool* :heap-size {heap})))"]
    # ---- the wave height at a world x / z
    # (the phases relative to the plane's origin (linear) / the ring centers (Center): small numbers, so float32 keeps
    # them exact wherever the level is; the sum softly limited to 127 (CW.knee) when the heights can pass KNEE)
    knee = sum(s for s, *_ in terms) > CW.KNEE
    K, C = CW.KNEE, 127.0 - CW.KNEE
    sum_terms = []
    for i, (s, L, d, v) in enumerate(terms):
        # (Center: the distance to the wave's ring center, rotation units)
        arg = (f"(* (sqrtf (+ (square (- x (-> this wv-cx {i}))) (square (- z (-> this wv-cz {i}))))) (-> this wv-xmul {i}))"
               if radial else f"(* lx (-> this wv-xmul {i})) (* lz (-> this wv-zmul {i}))")
        sum_terms.append(f"(* {_f(s)} (cos (+ (-> this wv-offs {i}) {arg})))")
    if knee:
        out += [f"(defun {n}-knee ((h float))",
                f"  \"The waves' sum softly limited to 127: above {_f(K)} it is {_f(K)} + {_f(C)} u / (u + {_f(C)}) (u: the part over "
                f"{_f(K)}), so the surface and its slope stay smooth (a hard clip flattens the crests with a kink: the tilted "
                "bones jumped there).\"",
                f"  (let ((u (- (fabs h) {_f(K)})))",
                "    (if (<= u 0.0)",
                "      h",
                f"      (let ((s (+ {_f(K)} (/ (* {_f(C)} u) (+ u {_f(C)})))))",
                "        (if (< h 0.0) (- s) s)))))"]
    out += [f"(defun {n}-wave ((this {n}) (x float) (z float))",
            "  \"The waves' height (game units) at world x z.\""]
    if not sum_terms:
        out += ["  0.0)"]
    else:
        body = (f"(+ {' '.join(sum_terms)})" if len(sum_terms) > 1 else sum_terms[0])
        if knee:
            body = f"({n}-knee {body})"
        if not radial:
            body = f"(let ((lx (- x (-> this root trans x))) (lz (- z (-> this root trans z)))) {body})"
        out += ["  (if (= (-> this wv-amp) 0.0)",
                "    0.0",
                f"    (* {body} (-> this wv-amp))))"]
    # ---- the same + its slope (the bones' tilt): d/dx of s cos(p) = -s sin(p) dp/dx (rotation units: x 2 pi / 65536)
    # (x the knee's slope: C^2 / (u + C)^2 above K)
    out += [f"(defun {n}-wave-slope ((this {n}) (x float) (z float) (g vector))",
            "  \"The waves' height (game units) at world x z, and in g x / z its slope (dh/dx, dh/dz).\"",
            "  (set! (-> g x) 0.0)",
            "  (set! (-> g z) 0.0)"]
    if not terms:
        out += ["  0.0)"]
    else:
        binds = [] if radial else ["(lx (- x (-> this root trans x)))", "(lz (- z (-> this root trans z)))"]
        for i, (s, L, d, v) in enumerate(terms):
            if radial:
                binds += [f"(dx{i} (- x (-> this wv-cx {i})))", f"(dz{i} (- z (-> this wv-cz {i})))",
                          f"(r{i} (sqrtf (+ (* dx{i} dx{i}) (* dz{i} dz{i}))))",
                          f"(p{i} (+ (-> this wv-offs {i}) (* r{i} (-> this wv-xmul {i}))))"]
            else:
                binds += [f"(p{i} (+ (-> this wv-offs {i}) (* lx (-> this wv-xmul {i})) (* lz (-> this wv-zmul {i}))))"]
        hsum = " ".join(f"(* {_f(s)} (cos p{i}))" for i, (s, L, d, v) in enumerate(terms))
        binds.append(f"(h (+ {hsum} 0.0))")
        if radial:      # (dp/dx = xmul dx / r: the sine terms over r, x dx / dz)
            qs = [f"(q{i} (/ (* {_f(s)} (sin p{i}) (-> this wv-xmul {i})) (fmax r{i} 4.0)))"
                  for i, (s, L, d, v) in enumerate(terms)]
            gx = " ".join(f"(* q{i} dx{i})" for i in range(len(terms)))
            gz = " ".join(f"(* q{i} dz{i})" for i in range(len(terms)))
        else:
            qs = [f"(q{i} (* {_f(s)} (sin p{i})))" for i, (s, L, d, v) in enumerate(terms)]
            gx = " ".join(f"(* q{i} (-> this wv-xmul {i}))" for i in range(len(terms)))
            gz = " ".join(f"(* q{i} (-> this wv-zmul {i}))" for i in range(len(terms)))
        kd = (f"(* -0.0000958738 (-> this wv-amp) (/ {_f(C * C)} (square (+ (fmax 0.0 (- (fabs h) {_f(K)})) {_f(C)}))))"
              if knee else "(* -0.0000958738 (-> this wv-amp))")
        out += ["  (if (= (-> this wv-amp) 0.0)",
                "    0.0",
                "    (let* (" + "\n           ".join(binds) + ")",
                f"      (let* (" + "\n             ".join(qs + [f"(k {kd})"]) + ")",
                f"        (set! (-> g x) (* k (+ {gx} 0.0)))",
                f"        (set! (-> g z) (* k (+ {gz} 0.0))))",
                f"      (* {f'({n}-knee h)' if knee else 'h'} (-> this wv-amp)))))"]
    # ---- each frame: phases, fade, pulse, hidden under the surface
    # (phases: per-wave accumulators like the game's ripples (ripple-update-waveform-offs): + the frames since the
    # last update x ticks a frame (time-factor: 5 at 60 fps, 300 / fps at custom rates) x the wave's turn a tick,
    # wrapped to one turn every frame. Was a fraction of the clock masked to 24 bits: every 2^24 ticks (15.5 h of
    # the save's game time) all bones jumped)
    out += [f"(defbehavior {n}-tick {n} ()"]
    moving = [(i, -65536.0 * v / (300.0 * L)) for i, (s, L, d, v) in enumerate(terms) if abs(v) > 1e-6]
    if moving:          # (rotation units a tick; negative: travels forward)
        out += ["  (let ((df (- (-> *display* integral-frame-counter) (-> self wv-frame))))",
                "    (set! (-> self wv-frame) (-> *display* integral-frame-counter))",
                "    (when (> df 0)",
                "      (let ((tk (* (the float df) (-> *display* time-factor))))"]
        for i, dt in moving:
            out += [f"        (let ((o (+ (-> self wv-offs {i}) (* tk {_f(dt)}))))",
                    f"          (set! (-> self wv-offs {i}) (- o (* 65536.0 (the float (the int (* o 0.0000152587890625)))))))"]
        out[-1] += ")))"
    out += ["  (let ((p (vector-! (new 'stack-no-clear 'vector) (math-camera-pos) (-> self root trans)))",
            "        (q (quaternion-conjugate! (new 'stack-no-clear 'quaternion) (-> self root quat))))",
            "    (vector-orient-by-quat! p p q)                    ; (the camera in the plane's space)",
            f"    (let* ((dx (fmax 0.0 (- (fabs (- (-> p x) {_f(cx)})) {_f(hx)})))",
            f"           (dz (fmax 0.0 (- (fabs (- (-> p z) {_f(cz)})) {_f(hz)})))",
            "           (d (sqrtf (+ (* dx dx) (* dz dz) (* (-> p y) (-> p y))))))",
            f"      (set! (-> self wv-fade) (cond ((>= {_f(fs)} d) 1.0) ((>= d {_f(fe)}) 0.0) (else (/ (- {_f(fe)} d) {_f(fe - fs)}))))"]
    if el:
        out += ["      (set! (-> self el-cam) d)"]
        # (its sounds at the plane's point nearest the camera: a big plane is heard everywhere)
        out += [f"      (set-vector! (-> self el-snd) (fmax {_f(cx - hx)} (fmin {_f(cx + hx)} (-> p x))) 0.0 "
                f"(fmax {_f(cz - hz)} (fmin {_f(cz + hz)} (-> p z))) 1.0)",
                "      (vector-orient-by-quat! (-> self el-snd) (-> self el-snd) (-> self root quat))",
                "      (vector+! (-> self el-snd) (-> self el-snd) (-> self root trans))"]
    out[-1] += "))"
    pulse = " (+ 1.0 (square (cos (* 5.0 (the float (logand (current-time) #xffff))))))" if w.pulse else ""
    out += [f"  (set! (-> self wv-amp) (* {_f(amp)} (-> self wv-fade){pulse}))",
            "  (if (< (-> (math-camera-pos) y) (+ -8192.0 (-> self root trans y)))",
            "    (logior! (-> self draw status) (draw-status hidden))",
            "    (logclear! (-> self draw status) (draw-status hidden)))",
            "  (none))"]
    # ---- the bones: each child of the root joint up / down by the wave at its place
    # (+ tilted to the surface: the bone's up turned to the normal (-dh/dx, 1, -dh/dz), in the plane's frame; the
    # skinning turns the vertex normals with it, so the reflection moves with the waves. Turned about the bone
    # itself: its height stays the wave's)
    out += [f"(defun {n}-prebind ((arg0 pointer) (arg1 int) (arg2 process-drawable))",
            "  \"Skeleton prebind: the wave bones' local y + the wave height, turned to its slope (frame: arg0 + 128 + 48 j).\"",
            f"  (let ((this (the-as {n} arg2)))",
            "    (when (!= (-> this wv-amp) 0.0)",
            "      (let ((root-cs (-> this node-list data 2))",
            "            (p (new 'stack-no-clear 'vector))",
            "            (g (new 'stack-no-clear 'vector))",
            "            (qi (quaternion-conjugate! (new 'stack-no-clear 'quaternion) (-> this root quat))))",
            "        (dotimes (j (-> this draw mgeo num-joints))",
            "          (when (= (-> this node-list data (+ j 3) parent) root-cs)",
            "            (let ((tq (the-as transformq (&+ arg0 (+ 128 (* 48 j))))))",
            "              (set-vector! p (-> tq trans x) 0.0 (-> tq trans z) 1.0)",
            "              (vector-orient-by-quat! p p (-> this root quat))",
            f"              (+! (-> tq trans y) ({n}-wave-slope this (+ (-> p x) (-> this root trans x)) (+ (-> p z) (-> this root trans z)) g))",
            "              (set! (-> g y) 0.0)",
            "              (vector-orient-by-quat! g g qi)",
            "              ;; unit normal n = (-gx, 1, -gz) / l; the turn from up to n: quat (n.z, 0, -n.x, 1 + n.y) normalized",
            "              (let* ((il (/ 1.0 (sqrtf (+ 1.0 (* (-> g x) (-> g x)) (* (-> g z) (-> g z))))))",
            "                     (qx (- (* (-> g z) il)))",
            "                     (qz (* (-> g x) il))",
            "                     (qw (+ 1.0 il))",
            "                     (iq (/ 1.0 (sqrtf (+ (* qx qx) (* qz qz) (* qw qw))))))",
            "                (set! (-> tq quat x) (* qx iq))",
            "                (set! (-> tq quat y) 0.0)",
            "                (set! (-> tq quat z) (* qz iq))",
            "                (set! (-> tq quat w) (* qw iq)))))))))",
            "  0",
            "  (none))"]
    out += [f"(defmethod get-ripple-height ((this {n}) (arg0 vector))",
            f"  (+ (-> this water-height) ({n}-wave this (-> arg0 x) (-> arg0 z))))"]
    if el:
        out += _electric_lines(n, (cx, cz, hx, hz))
    # ---- Jak in it: his water follows the waves (+ the push)
    # (the goggles (target-look-around) end like the game's 'no-look-around event does it (target-handler.gc 156:
    # a short no-goggles wait + 'end-mode if he's in them): once at the frame he leaves the volume (wv-in: in it last
    # frame; nothing while he's elsewhere), and while he's in them at the swim depth (his depth under the wave
    # surface >= the swim depth, or swimming: the game's own 'swim only comes once it marks him swimming). Wading:
    # left alone, their view follows the push)
    out += [f"(defmethod update! ((this {n}))",
            "  (call-parent-method this)",
            "  (let ((in (if (and *target* (= (handle->process (-> this target)) *target*)) #t #f)))",
            "    (if (and (-> this wv-in) (not in) *target*)",
            "      (send-event *target* 'no-look-around (seconds 0.1)))",
            "    (set! (-> this wv-in) in))",
            "  (when (-> this wv-in)",
            "    (set! (-> *target* water base-height) (get-ripple-height this (-> *target* control trans)))"]
    if w.dive_floor:
        # (a flat diving floor: collide-cache puts it at base-height - bottom-height, and base-height follows the
        # waves here; so bottom-height = the wave height - (placed height - Floor depth) every frame: the floor
        # stays Floor depth (the volume's bottom-height: its lump) under the placed height, crests or troughs)
        out += ["    (set! (-> *target* water bottom-height)",
                "          (- (-> *target* water base-height) (- (-> this water-height) (-> this bottom-height))))"]
    out += ["    (if (and (= (-> *target* next-state name) 'target-look-around)",
            "             (or (logtest? (-> *target* water flag) (water-flag swimming))",
            "                 (and (< 0.0 (-> this swim-height))",
            "                      (>= (- (-> *target* water base-height) (-> *target* control trans y)) (-> this swim-height)))))",
            "      (send-event *target* 'no-look-around (seconds 0.1)))"]
    if push > 0:
        # (k: the push's share by his depth under the surface here (his water base height - his feet): 0 above the
        # wade depth, wade -> swim depth 0 -> 1, 1 deeper / swimming)
        out += ["    (when (logtest? (-> *target* water flag) (water-flag touch-water))",
                "      (let* ((v (new 'stack-no-clear 'vector))",
                "             (cs (-> *target* control))",
                "             (dp (- (-> *target* water base-height) (-> cs trans y)))",
                "             (k (cond ((logtest? (-> *target* water flag) (water-flag swimming)) 1.0)",
                "                      ((< dp (-> this wade-height)) 0.0)",
                "                      ((>= dp (-> this swim-height)) 1.0)",
                "                      (else (/ (- dp (-> this wade-height)) (- (-> this swim-height) (-> this wade-height)))))))"]
        if radial:
            # along the radius (outward: Center out, inward: Center in), not right at the center
            ps = sign * push * w.speed * M
            out += ["        (vector-! v (-> cs trans) (-> this wv-center))",
                    "        (set! (-> v y) 0.0)",
                    "        (when (and (< 0.0 k) (< 409.6 (vector-length v)))",
                    f"          (vector-normalize! v (* k {_f(ps)}))"]
        else:
            out += ["        (when (< 0.0 k)",
                    "          (vector-float*! v (-> this wv-push) k)"]
        out += ["          (fill-cache-for-shape! cs 8192.0 (-> cs root-prim collide-with))",
                "          (let ((st (-> cs status))) (integrate-and-collide! cs v) (set! (-> cs status) st)))))"]
    out[-1] += ")"
    out += ["  0", "  (none))"]
    # ---- set up: the default stack (it draws), its skeleton, the liquid, the waves for this placed one
    out += [f"(defmethod set-stack-size! ((this {n}))",
            "  (none))",
            f"(defmethod water-vol-method-22 ((this {n}))",
            f"  (initialize-skeleton this *{n}-sg* '())",
            "  (ja-channel-set! 1)",
            "  (let ((ch (-> this skel root-channel 0)))",
            # (its first animation: art group element 2; the <name>-<anim>-ja constants need a behavior's self)
            "    (joint-control-channel-group-eval! ch (the-as art-joint-anim (-> this draw art-group data 2)) num-func-identity)",
            "    (set! (-> ch frame-num) 0.0))",
            f"  (set! (-> this skel prebind-function) {n}-prebind)"]
    if code_flag:
        out += ["  (logclear! (-> this flag) (water-flag part-water))",
                f"  (logior! (-> this flag) (water-flag {code_flag}))"]
    if attack:
        out += [f"  (set! (-> this attack-event) '{attack})"]
    if el:
        out += _electric_init(scene, a, n, (x1 - x0) * (y1 - y0))
    out += ["  (let ((v (new 'stack-no-clear 'vector)))"]
    for i, (s, L, d, v) in enumerate(terms):
        kk = 65536.0 / (L * M)                        # rotation units per game unit
        if radial:
            out += [f"    (set! (-> this wv-xmul {i}) {_f(sign * kk)})"]
        else:
            out += [f"    (set-vector! v {_f(d[0] * kk)} 0.0 {_f(d[1] * kk)} 1.0)",
                    "    (vector-orient-by-quat! v v (-> this root quat))",
                    f"    (set! (-> this wv-xmul {i}) (-> v x))",
                    f"    (set! (-> this wv-zmul {i}) (-> v z))"]
    if radial:
        ox, oz = CW.center_offset(a)
        out += [f"    (set-vector! v {_f(ox * M)} 0.0 {_f(oz * M)} 1.0)",
                "    (vector-orient-by-quat! v v (-> this root quat))",
                "    (vector+! (-> this wv-center) (-> this root trans) v)"]
        for i, (rx, rz) in enumerate(rings):            # (each wave's ring center: the center + its offset)
            out += [f"    (set-vector! v {_f((ox + rx) * M)} 0.0 {_f((oz + rz) * M)} 1.0)",
                    "    (vector-orient-by-quat! v v (-> this root quat))",
                    f"    (set! (-> this wv-cx {i}) (+ (-> this root trans x) (-> v x)))",
                    f"    (set! (-> this wv-cz {i}) (+ (-> this root trans z) (-> v z)))"]
    elif push > 0:
        if w.direction == "ANGLE":
            dx, dz = CW.main_direction(w)                 # (the main direction: the waves spread round it)
            px, pz = dx * w.speed, dz * w.speed
        else:
            px, pz = CW.drift(w)
        out += [f"    (set-vector! v {_f(px * push * M)} 0.0 {_f(pz * push * M)} 1.0)",
                "    (vector-orient-by-quat! (-> this wv-push) v (-> this root quat))"]
    out += ["    0)",
            "  (dotimes (i 4) (set! (-> this wv-offs i) 0.0))",
            "  (set! (-> this wv-frame) (-> *display* integral-frame-counter))",
            "  (set! (-> this wv-last) 1.0)",
            "  (set! (-> this wv-in) #f)",
            "  (ja-post)",
            "  (none))"]
    out += [f"(defstate water-vol-idle ({n})",
            "  :virtual #t"]
    if el:                      # (sunken-water: get-shocked when its attack hit Jak: water-vol update!'s 'notify)
        out += ["  :event",
                "    (behavior ((proc process) (argc int) (message symbol) (block event-message-block))",
                "      (case message",
                "        (('notify) (if (= (-> block param 0) 'attack) (sound-play \"get-shocked\" :position (the-as symbol (-> self el-snd)))))",
                "        (else ((-> (method-of-type water-vol water-vol-idle) event) proc argc message block))))"]
    out += ["  :trans",
            "    (behavior ()",
            f"      ({n}-tick)"]
    if el:
        out += [f"      ({n}-electric)"]
    out += ["      (let ((t9-0 (-> (method-of-type water-vol water-vol-idle) trans))) (if t9-0 (t9-0))))",
            "  :code",
            "    (behavior ()",
            "      (loop",
            "        (when (or (!= (-> self wv-amp) 0.0) (!= (-> self wv-last) 0.0))",
            "          (ja-post))",
            "        (set! (-> self wv-last) (-> self wv-amp))",
            "        (suspend))))"]
    return out


# ── electric water ─────────────────────────────────────────────────────────
# Like sunken-water.gc (Lost Precursor City): while on the volume's deadly flag makes water-vol update! hit Jak (the
# attack-event: the default 'drown), the colour fades to the on one (draw color-mult / color-emissive, as the light
# crystals tint their model), sparks launch over the surface and its While on sound loops (water-loop); Turn on /
# Turn off sounds (water-on / water-off) when it switches, get-shocked when it hits. When it is on: always ('percent /
# 'sync absent), the game's sync timer ('sync: period s, phase; on while the phase < 'percent), or a palette slot of
# the level's mood ('follow-slot: 1 + the slot, like the actor light's Follow effect; on while its strength >
# 'follow-threshold). Drive a light slot (the other direction): its palette fade control = its colour's fade, every
# frame (sunken-water.gc does it for slot 3), for a mood Triggered slot effect.

def el_part_expr(scene, a):
    """(GOAL for the sparks' group or '', note): this .blend's group, the level's copy of a game group (Game
    particles: Copy), an always loaded / level particle file's game group; else none."""
    from .. import custom_actors as CA
    from .actors_export import part_ref
    g = (a.water.el_part or "").strip()
    if not g:
        return "", "no sparks"
    ref = part_ref(a, g)
    if not ref:
        return "", f"{g}: not a particle group"
    if ref != g or g in CA.GAME_PARTS or CA.part_file(g):
        return ref, g
    try:                                   # (a game group not copied: only if the game always loads it)
        from .. import particles_lib as L
        from .particles_export import _always
        lib = L.library()
        rec = lib.groups.get(g)
        if rec is not None and _always(lib, rec.get("file")):
            return ref, g
    except Exception:
        pass
    return "", f"{g}: a game level's group not copied into the level (Game particles: Copy): no sparks"


def el_part_name(scene, a, g):
    """(name a placed electric water's own sparks group is looked up by (lookup-part-group-by-name) or '', note):
    this .blend's group, the level's copy of a game group (Game particles: Copy: GameCopies.names), a game group
    loaded with the level (always loaded / its level particle file in the .gd)."""
    from .. import custom_actors as CA
    g = (g or "").strip()
    if not g:
        return "", "no sparks"
    if g in (getattr(scene, "og_part_groups", None) or {}):
        from .particles_export import level_group_name        # (one in no part file: the level's name of it)
        return level_group_name(scene, g), g
    if not g.startswith("group-"):
        return "", f"{g}: not a particle group"
    try:
        from .particles_export import game_copies, ca_copies_ok
        if ca_copies_ok(a):
            gc = game_copies(scene)
            if gc is not None and g in gc.names:
                return gc.names[g], g
    except Exception:
        pass
    if g in CA.GAME_PARTS or CA.part_file(g):
        return g, g
    try:
        from .. import particles_lib as L
        from .particles_export import _always
        lib = L.library()
        rec = lib.groups.get(g)
        if rec is not None and _always(lib, rec.get("file")):
            return g, g
    except Exception:
        pass
    return "", f"{g}: a game level's group not copied into the level (Game particles: Copy): no sparks"


def _electric_lines(n, plane):
    """<name>-el-want / -el-look / -electric (each frame, after <name>-tick). Its look, sparks and sounds from the
    fields method-22 set (the placed one's lumps, else the template's)."""
    cx, cz, hx, hz = plane
    sw = "(seek! (-> self el-fade) {} (* (-> self el-swr) (seconds-per-frame)))"
    out = [f"(defun {n}-el-sound ((this {n}) (key symbol) (dflt string))",
           "  \"A sound's name: the placed one's lump key (the string none: no sound), else dflt (the template's; #f: none).\"",
           "  (let ((s (res-lump-struct (-> this entity) key string)))",
           "    (cond ((not s) dflt) ((string= s \"none\") (the-as string #f)) (else s))))",
           f"(defun {n}-el-want ((this {n}))",
           "  \"Electric water: should it be on now (always / the sync timer's on part / the mood slot over its threshold)?\"",
           "  (case (-> this el-mode)",
           "    ((1) (< (get-current-phase (-> this el-sync)) (-> this el-pct)))",
           "    ((2) (let ((lv (-> this entity extra level)))",
           "           (if (and lv (< (-> this el-thresh) (-> lv mood times (+ (-> this el-slot) -1) w))) #t #f)))",
           "    (else #t)))",
           f"(defun {n}-el-look ((this {n}))",
           "  \"Its colour between off and on by el-fade (the light crystals' way: draw color-mult / color-emissive).\"",
           "  (vector-lerp! (-> this draw color-mult) (-> this el-mult) (-> this el-mult-on) (-> this el-fade))",
           "  (vector-lerp! (-> this draw color-emissive) (-> this el-emis) (-> this el-emis-on) (-> this el-fade))",
           "  0)",
           f"(defbehavior {n}-electric {n} ()",
           "  \"Each frame: on / off (its sounds), the colour fading, deadly once fully on (off at once), sparks while on.\"",
           f"  (let ((want ({n}-el-want self)))",
           "    (when (!= want (-> self el-on))",
           "      (set! (-> self el-on) want)",
           "      (cond",
           "        (want",
           "          (if (-> self el-son)",
           "            (sound-play-by-name (string->sound-name (-> self el-son)) (new-sound-id) 1024 0 0 (sound-group sfx) (the-as symbol (-> self el-snd)))))",
           "        (else",
           "          (if (nonzero? (-> self sound)) (stop! (-> self sound)))",
           "          (if (-> self el-soff)",
           "            (sound-play-by-name (string->sound-name (-> self el-soff)) (new-sound-id) 1024 0 0 (sound-group sfx) (the-as symbol (-> self el-snd)))))))",
           "    (cond",
           "      (want",
           "        (when (!= (-> self el-fade) 1.0)",
           "          " + sw.format("1.0"),
           f"          ({n}-el-look self))",
           "        (if (= (-> self el-fade) 1.0) (logior! (-> self flag) (water-flag deadly)))",
           # (random points of the plane's box at the wave height, within 60 m of the camera (the game's group fades
           # at 50 m); at most 8 a frame; no group / rate 0: none)
           "        (when (and (nonzero? (-> self part)) (< 0.0 (-> self el-rate)) (< (-> self el-cam) 245760.0))",
           "          (set! (-> self el-acc) (fmin 8.0 (+ (-> self el-acc) (* (-> self el-rate) (seconds-per-frame)))))",
           "          (while (<= 1.0 (-> self el-acc))",
           "            (+! (-> self el-acc) -1.0)",
           "            (let ((v (new 'stack-no-clear 'vector)))",
           f"              (set-vector! v (rand-vu-float-range {_f(cx - hx)} {_f(cx + hx)}) 0.0 "
           f"(rand-vu-float-range {_f(cz - hz)} {_f(cz + hz)}) 1.0)",
           "              (vector-orient-by-quat! v v (-> self root quat))",
           "              (vector+! v v (-> self root trans))",
           "              (set! (-> v y) (get-ripple-height self v))",
           "              (spawn (-> self part) v))))",
           "        (when (nonzero? (-> self sound))",
           "          (update-trans! (-> self sound) (-> self el-snd))",
           "          (update! (-> self sound))))"]
    out += ["      (else",
            "        (logclear! (-> self flag) (water-flag deadly))",
            "        (when (!= (-> self el-fade) 0.0)",
            "          " + sw.format("0.0"),
            f"          ({n}-el-look self))))",
            # (Drive a light slot: its palette fade control = its on / off, faded like its colour (sunken-water.gc
            # does it for slot 3); every frame (the controls are reset each frame), the nearest writer wins)
            "    (if (< 0 (-> self el-drive))",
            "      (set-fade! *palette-fade-controls* (+ (-> self el-drive) -1) (-> self el-fade) (-> self el-cam) (-> self root trans))))",
            "  0)"]
    return out


def _electric_init(scene, a, n, area):
    """water-vol-method-22's electric part: its colours, switch, sparks rate, sounds, driven light slot (the placed
    one's lumps 'elec-color / 'elec-glow / 'elec-switch / 'elec-rate / 'elec-snd-on / -loop / -off / 'elec-part /
    'drive-slot when it set them, else the template's compiled in), how it turns on (lumps), its state now, sparks,
    sound."""
    w = a.water
    r, g, b = (max(0.0, float(c)) for c in w.el_color)
    part, note = el_part_expr(scene, a)
    snd = {attr: el_sound_expr(getattr(w, attr)) for attr in ("el_snd_on", "el_snd_loop", "el_snd_off")}
    out = ["  ;; electric water: off = its colours now, on = the On colour (multiplier) + Glow x it (emissive)",
           "  (set! (-> this el-mult quad) (-> this draw color-mult quad))",
           "  (set! (-> this el-emis quad) (-> this draw color-emissive quad))",
           "  (let ((c (res-lump-struct (-> this entity) 'elec-color vector))",
           f"        (k (res-lump-float (-> this entity) 'elec-glow :default {_f(w.el_glow)})))",
           "    (if c",
           "      (set-vector! (-> this el-mult-on) (-> c x) (-> c y) (-> c z) (-> this draw color-mult w))",
           f"      (set-vector! (-> this el-mult-on) {_f(r)} {_f(g)} {_f(b)} (-> this draw color-mult w)))",
           "    (set-vector! (-> this el-emis-on) (* k (-> this el-mult-on x)) (* k (-> this el-mult-on y)) "
           "(* k (-> this el-mult-on z)) (-> this draw color-emissive w)))",
           f"  (let ((s (res-lump-float (-> this entity) 'elec-switch :default {_f(w.el_switch)})))",
           "    (set! (-> this el-swr) (if (< 0.0 s) (/ 1.0 s) 10000.0)))",
           f"  (set! (-> this el-rate) (* {_f(max(0.0, area) / 100.0)} (res-lump-float (-> this entity) 'elec-rate "
           f":default {_f(w.el_rate)})))",
           f"  (set! (-> this el-son) ({n}-el-sound this 'elec-snd-on {snd['el_snd_on']}))",
           f"  (set! (-> this el-soff) ({n}-el-sound this 'elec-snd-off {snd['el_snd_off']}))",
           "  (set! (-> this el-slot) (min 8 (the int (res-lump-value (-> this entity) 'follow-slot uint32))))",
           # (Drive a light slot: the placed one's 'drive-slot (1 + slot, 0 none), else the template's; none while it
           # follows a mood slot: the opposite direction)
           "  (set! (-> this el-drive) (if (< 0 (-> this el-slot)) 0 (min 8 (the int (res-lump-value (-> this entity) "
           f"'drive-slot uint32 :default (the-as uint128 {max(0, min(8, int(w.el_drive)))}))))))",
           "  (set! (-> this el-thresh) (res-lump-float (-> this entity) 'follow-threshold :default 0.5))",
           "  (set! (-> this el-pct) (res-lump-float (-> this entity) 'percent :default 0.5))",
           "  (set! (-> this el-mode)",
           "        (cond ((< 0 (-> this el-slot)) 2)",
           "              ((load-params! (-> this el-sync) this (the-as uint 1500) 0.0 0.15 0.15) 1)",
           "              (else 0)))",
           f"  (set! (-> this el-on) ({n}-el-want this))",
           "  (set! (-> this el-fade) (if (-> this el-on) 1.0 0.0))",
           "  (if (-> this el-on) (logior! (-> this flag) (water-flag deadly)) (logclear! (-> this flag) (water-flag deadly)))",
           f"  ({n}-el-look this)",
           "  (set! (-> this el-acc) 0.0)",
           "  (set! (-> this el-cam) 0.0)",
           "  (set! (-> this el-snd quad) (-> this root trans quad))"]
    # (sparks: a placed one's own group by name ('elec-part: "none" = no sparks; a group not loaded: none), else the
    # template's)
    if not part:
        out += [f"  ;; sparks (template): {note}"]
    out += ["  (let* ((pn (res-lump-struct (-> this entity) 'elec-part string))",
            f"         (g (the-as sparticle-launch-group (if pn (lookup-part-group-by-name pn) {part or '#f'}))))",
            "    (if g (set! (-> this part) (create-launch-control g this))))",
            # (While on: its loop as an ambient sound (sunken's water-loop spec: falloff 15 - 30 m), its name from the
            # lump / template at run time: a sound-spec of its own on the process heap)
            f"  (let ((s ({n}-el-sound this 'elec-snd-loop {snd['el_snd_loop']})))",
            "    (when s",
            "      (let ((sp (new 'process 'sound-spec)))",
            "        (set! (-> sp mask) (sound-mask fo-min fo-max))",
            "        (set! (-> sp num) 1.0)",
            "        (set! (-> sp group) (sound-group sfx))",
            "        (set! (-> sp sound-name) (string->sound-name s))",
            "        (set! (-> sp volume) 1024)",
            "        (set! (-> sp fo-min) 15)",
            "        (set! (-> sp fo-max) 30)",
            "        (set! (-> this sound) (new 'process 'ambient-sound sp (-> this root trans))))))"]
    return out


def el_sound_expr(name):
    """GOAL for a template sound (a string literal; '' / a name unsafe in code: (the-as string #f), none)."""
    from .actors_export import sound_ok
    name = (name or "").strip()
    return f'"{name}"' if sound_ok(name) else "(the-as string #f)"


def electric_lumps(o, a, scene=None):
    """A placed electric water's lumps (CW.electric): following a mood slot, the sync timer, or none (always on);
    + its own look / sparks / sounds (CW.el_own: only those it set, different from the template's)."""
    from .. import custom_water as CW
    w = a.water
    e = CW.electric(o, w)
    out = {}
    if e["mode"] == "MOOD":
        out = {"follow-slot": ["uint32", e["slot"] + 1], "follow-threshold": ["float", round(e["threshold"], 4)]}
    elif e["mode"] == "TIMED":
        out = {"sync": ["float", round(e["period"], 4), round(e["phase"], 6)], "percent": ["float", round(e["percent"], 6)]}
    own = CW.el_own(o, w)
    if "el_color" in own:
        out["elec-color"] = ["vector", [round(float(c), 4) for c in own["el_color"]] + [1.0]]
    for attr, lump in (("el_glow", "elec-glow"), ("el_switch", "elec-switch"), ("el_rate", "elec-rate")):
        if attr in own:
            out[lump] = ["float", round(float(own[attr]), 4)]
    for attr, lump in CW.EL_SOUND_LUMPS.items():      # (its own sounds: a name, "none" for none)
        if attr in own:
            from .actors_export import sound_ok
            out[lump] = ["string", own[attr] if sound_ok(own[attr]) else "none"]
    # Drive a light slot: its own (1 + slot, 0 none) when different from the template's; none while it follows
    key = CW.EL_DRIVE[0]
    if e["mode"] != "MOOD" and o is not None and key in o:
        d = CW.el_value(o, w, key, "el_drive")
        if d != max(0, min(8, int(w.el_drive))):
            out["drive-slot"] = ["uint32", d]
    if "el_part" in own:
        import bpy
        name, _note = el_part_name(scene or bpy.context.scene, a, own["el_part"])
        out["elec-part"] = ["string", name or "none"]
    return out


# ── lumps ──────────────────────────────────────────────────────────────────

def water_lumps(o, etype, has_vol=False):
    """({lump: value}, bsphere radius (m) or 0) of a placed Water custom actor (o: its ACTOR_ empty); ({}, 0) for
    anything else. has_vol: a VOL_ mesh linked to it (or a custom lump) already gave its vol: then the plane's box
    isn't used at all (no vol from it, the bsphere only holds the plane)."""
    from .. import custom_actors as CA
    from .. import custom_water as CW
    a = CA._custom(etype)
    if a is None or a.template != "water":
        return {}, 0.0
    from mathutils import Matrix, Vector
    w = a.water
    loc = o.matrix_world.translation
    flags = " ".join(CW.LIQUID_FLAGS.get(w.liquid, ("wt02", "wt03")))
    # (6th value: bottom-height, the water's floor under the surface for a diving Jak (collide-cache: base-height -
    # bottom-height; water-vol init!'s default when absent: 8 m): Floor for diving on: the Floor depth (placed: its
    # own, else the template's; default Volume depth - 0.5 m): the code's update! keeps that floor flat (Floor depth
    # under the placed height) while the base height follows the waves; this is its value as Jak enters. Off:
    # NO_FLOOR deep (absent would be the 8 m floor, 0 / negative keep the previous water's: water-vol update! only
    # copies a positive one), so he dives out of the volume and falls)
    wade, swim = CW.placed_depths(o, w)              # (its own Wade / Swim depth, else the template's)
    bottom = CW.placed_floor(o, w) if w.dive_floor else NO_FLOOR
    out = {"water-height": ["water-height", round(loc.z, 4), round(wade, 4), round(swim, 4),
                            f"(water-flags {flags})", round(bottom, 4)]}
    att = CW.LIQUID_ATTACK.get(w.liquid)
    if att:
        out["attack-event"] = "'" + att
    if w.liquid == "ELECTRIC":
        out.update(electric_lumps(o, a))
    x0, x1, y0, y1 = CW.plane_bounds(a)
    z0, z1 = -w.depth, ABOVE
    rot = o.matrix_world.to_quaternion().to_matrix()
    mw = Matrix.Translation(loc) @ rot.to_4x4()
    # (the bsphere: the plane's box; with a linked VOL_ mesh only the plane itself (drawn): the caller's radius
    # holds the mesh, the box isn't its volume then)
    zs = (z1,) if has_vol else (z0, z1)
    r = max((mw @ Vector((x, y, z)) - loc).length for x in (x0, x1) for y in (y0, y1) for z in zs)
    if not has_vol:
        planes = []
        for nrm, pt in (((1, 0, 0), (x1, 0, 0)), ((-1, 0, 0), (x0, 0, 0)), ((0, 1, 0), (0, y1, 0)),
                        ((0, -1, 0), (0, y0, 0)), ((0, 0, 1), (0, 0, z1)), ((0, 0, -1), (0, 0, z0))):
            nw = (rot @ Vector(nrm)).normalized()
            d = (mw @ Vector(pt)).dot(nw)
            planes.append([round(nw.x, 5), round(nw.z, 5), round(-nw.y, 5), round(d, 4)])
        out["vol"] = ["vector-vol"] + planes
    return out, round(r + 5.0, 2)
