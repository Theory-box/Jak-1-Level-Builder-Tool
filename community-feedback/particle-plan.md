# Particle builder — plan (branch claude/particle-builder)

Kuitar's spec: `ToDo ordered List.md` › "Creating custom Particles tool". Research notes (GOAL side): kept locally.

Decisions (Kuitar, 2026-12-01): its own tab "OpenGOAL Particles"; level copies of only the vanilla groups a level uses
(step 6), switchable in Developer Tools; no custom textures (the game's tpages, mostly effects); always-loaded particle
files through the project file (og-project.jsonc keeps anything shared between levels / .blends); steps 1-4 in a row,
one commit each.

## How particles work (short)
- `defpartgroup` (id, bounds = culling sphere, flags, duration / linger-duration for part-trackers, parts = `sp-item`s:
  launcher id, fade-after / falloff-to (off on PC by default), period / length / offset, hour-mask, binding, flags
  is-3d / start-dead / launch-asap) and `defpart` (a launcher: `:init-specs`, one spec per field).
- Specs must be in the game's field order (out of order: the rest of the block is lost). Missing = 0 (no `:a` = invisible,
  no `:timer` = never drawn). Floats must be written as floats (`128.0`; `128` in a float field is ~0).
- Values: fixed `a`; random `a b` = a + rand·b; `a b c` = a + c·rand·b; stepped `a int c` = a + c·floor(rand·(int+1));
  `:copy field`; units meters ×4096, degrees ×65536/360, seconds ×300 (ticks).
- 300 ticks / s, 5 per frame. `num` = particles per frame (fractions add up). vel / fade / rotvel per tick, accel per
  frame, friction per frame. next-time / next-launcher: re-init from another launcher's specified fields.
- Heat wave = distortion flag (`aux-list`), no texture, r / g / b = radii.

## Steps
1. Parser / library (`particles_lib.py`): every vanilla group and launcher of the install, kept as written (round trip
   exact), texture names. ✅
2. Data in the .blend: **part files** (name, always loaded / with the levels using its groups), **part groups** (name,
   file or none, id blank = auto, flags, bounds auto / manual, duration, linger-duration, parts = items with flags,
   binding, fade-after, falloff-to, period, length, offset, hour-mask) and **particles** (name, id blank = auto, specs).
   Links by name (next-launcher, binding, items); imported vanilla particles named by their vanilla id. Templates: a
   group from the game with its particles; import all particles of a file / all files.
3. The tab: lists Part files / Part groups (file name shown, search by file too; selecting a file highlights its
   groups + info "X groups, Y particles", rename, loading), group settings, parts list (add from the particles / a new
   one), particle editor (only the specs it uses, folds, delete per spec, Add Spec search menu, add x/y/z (+w) at once,
   friendly units, the next-launcher particle shown under it), texture popup with "limit to particle textures",
   commands (funcs / birth-funcs) with descriptions, marked always loaded or included with the code. Checks.
   "Export text" of a group with chosen group id / first particle id.
4. Preview: the game's launch + per-frame math in numpy, drawn by a GPU handler (custom shader: colour × texture,
   alpha / additive / subtractive, sprites facing the camera / 3D quads), on the timeline at 60 fps (Play / Pause /
   Stop), deterministic. What it shows: the last group edited, a selected particle actor, or a file + group picked in
   two drop-downs (info text says which); at the 3D cursor, or where the actor is placed. A "Preview particle" button
   on particle actors (part-spawner).
5. Export: files with their levels (level code) or always loaded (GAME.CGO, project-wide id block in og-project.jsonc);
   ids from the level / project ranges; part-spawner choice for the .blend's groups; custom actors' pickers;
   "none" file = copied into the custom actor's code; commands that aren't always loaded included.
6. Level copies of the vanilla groups a level uses (renumbered into its range) instead of whole -part files;
   Developer Tools switch.
7. In-game tests, guide (on claude/guide-next).
