[↑ OpenGOAL Level Tools — User Guide](README.md)

# Particles

Particles are the game's small effects: torch flames, steam, sparks, bubbles, waterfall spray, eco glows, heat waves.
The **OpenGOAL Particles** tab of the 3D viewport's sidebar (next to **OpenGOAL** and **OpenGOAL Actors**) lets you make
your own: start from one of the game's effects and change it, or build one from nothing, watch it play in the viewport,
then place it in your levels with a **Particle Spawner** or give it to a custom actor.

Particles belong to the .blend, not to a level: one group can be placed in several levels.

## How the game's particles work

A few words you will see everywhere on the tab:

| Word | The game's name | What it is |
|---|---|---|
| **Part group** | `defpartgroup` | One effect, the thing an actor plays ("a torch"). It has a name, an id, a few settings, and a list of **parts**. |
| **Part** | `sp-item` | One line of a group: which particle it launches, and when (all the time, in bursts, at some hours ...). |
| **Particle** | `defpart` (a *launcher*) | The recipe of one kind of particle: its texture, size, colour, speed, life ... as a list of **specs**. Several groups can use the same particle. |
| **Spec** | `:init-specs` entry | One field a particle sets (`:scale-x`, `:vel-y`, `:timer` ...). Fields it doesn't set are **0**. |
| **Part file** | a `-part.gc` file | Groups written together in one code file, loaded with the levels that use them, or always. |

How a group plays, each frame (60 a second):
- Each part launches its particle's `num` particles a frame (fractions add up: 0.25 is one every 4 frames), unless its
  timing says otherwise (a period, a burst, hours).
- Each new particle takes its specs' values once, at launch: a value can be fixed, or random (each particle gets its
  own). Then, every frame, it moves by its velocity, grows by its growth, fades by its fade ... until its **timer**
  runs out (or a flag kills it earlier).
- A particle can change into another one after a while (**next-time** / **next-launcher**): it then takes the specs
  that the other particle sets, and keeps all the others. Chains can go on, or loop back.
- A part can be **bound**: each particle of one part launches the particles of a "start dead" part from itself (a
  trail behind each spark, for example), until it dies.

Time and units in the game:
- The game counts **300 ticks a second** (5 per frame). Speeds, growth, spin and fades are **per tick**; acceleration
  is added to the velocity **once a frame**; `num` is **per frame**.
- Distances are game units: 4096 a metre. Angles: 65536 a full turn. In the editor you pick a **unit** for each value
  (**Meters**, **Degrees**, **Seconds**, or **None**: the game's own number) and the add-on writes `(meters 0.5)`,
  `(degrees 90)`, `(seconds 1)` for you.
- Colour **128** is full colour (up to 255 is brighter). Alpha **128** is opaque, 0 invisible.

Textures: particles can only use the game's own textures. The **effects** and **common** texture pages are always
loaded (most particle textures are on the effects page); a texture of another page only shows while its vanilla level
is loaded. Custom textures aren't possible.

On PC some settings do nothing by default: the camera distance fade of a part (**Fade after** / **Falloff to**) and the
group flag **unknown-bit-01**. A group's culling sphere (**Bounds**) is made 8 times bigger by the PC port.

## Quick start: change a game effect

1. Open the **OpenGOAL Particles** tab (press **N** in the viewport).
2. In **Part Files & Groups**, click the import icon next to the **Part groups** list (**Group From Game**). The
   first time, the add-on reads the game's particles from your OpenGOAL install (a few seconds). Type words of the
   name (`torch`, `steam` ...), pick a group and click **OK**. The group is added with all its particles; the
   particles are named by their game ids (`2292` ...).
3. **Rename the group** (double-click its name, or **Part Group › Name**). Code finds groups by name, so a group named
   like one of the game's can't be exported: a red line says so until you rename it.
4. Open the **Preview** panel (top of the tab), keep **Editor group**, click **Play**. The effect plays at the 3D
   cursor.
5. Change it: select a part in **Parts** (its particle is selected in **Particles** too) and edit its specs in
   **Particle Settings**: colour (`r` `g` `b`), size (`scale-x`), how many (`num`) ... The preview follows every edit.
6. **Part Group › Place in Level** places a Particle Spawner playing it in the active level, at the 3D cursor.
7. Build the level as usual (**Build & Play**).

> A particle is shared by every group that uses it. Group From Game reuses the particles already in the .blend (by
> their game id), so a group imported after you edited particle `2292` uses your edited one.

## Make one from scratch

1. **Part groups › +** (**Add Part Group**), and give it a name (letters, digits, `-` and `_`).
2. **Parts**: click the new-file icon (**New Particle Part**). It makes a particle `<group>-part` with starter specs
   (a small visible puff) and a part launching it. **Play** the preview: you should see white dots rising.
3. Change the specs, or start over: delete the specs you don't want (the **X** on each row) and add others with **Add
   Spec**.

A particle needs at least these specs to be seen:

| Spec | Why |
|---|---|
| `texture` | What it draws (`hotdot` from the effects page is a soft dot). |
| `num` | How many a frame (`1.0`; `0.1` = one every 10 frames). |
| `scale-x` (and `scale-y`) | Its size in metres. `scale-y` with the **Copy** form of `scale-x` makes it square. Without them it is 0 m wide. |
| `r` `g` `b` **and** `a` | Its colour. **No `a` = alpha 0 = invisible.** |
| `timer` | How long it lives. **No `timer` = it dies before it is drawn.** |

The Particle Settings panel shows a red line when `a` or `timer` is missing.

Then make it move and fade. For example, the starter particle (alpha 64, `texture` `hotdot`, `r` `g` `b` 128) as a
puff of smoke rising and fading out:

| Spec | Value | Gives |
|---|---|---|
| `num` | Fixed `0.5` | 30 a second |
| `scale-x` | Random `0.25` + up to `0.25`, Meters | 0.25 to 0.5 m wide |
| `scale-y` | Copy of `scale-x` | square |
| `vel-y` | Fixed `0.01`, Meters | rises at 3 m/s |
| `fade-a` | Fixed `-0.2` | alpha 64 → 0 in about 1 s |
| `timer` | Fixed `1.5`, Seconds | lives 1.5 s at most |
| `flags` | **Die: alpha 0** | dies once faded |

More ideas: `accel-y` negative for gravity, `conerot-x` / `conerot-y` random for a spray in a cone, the **Additive**
flag for glowing light, `fade-r` / `fade-g` / `fade-b` to change colour over its life, a next-launcher to switch to a
second look halfway.

## The OpenGOAL Particles tab

The panels, top to bottom: **Preview**, **Part Files & Groups**, then **Part File** (after clicking a part file) or
**Part Group** and **Parts** (after clicking a group), **Particles**, **Particle Settings** and **Options** (closed).

### Part Files & Groups

Two lists. Clicking a part file shows its **Part File** panel and marks its groups in the group list ("Marked: the
groups of … (new groups go in it)"); clicking a group shows its settings.

| Button | What it does |
|---|---|
| **+** (files) | **Add Part File** (`my-part`). |
| **−** (files) | Removes the part file. Its groups stay, in no part file. |
| **+** (groups) | **Add Part Group** (`group-new`), in the marked part file if one is marked. |
| Import icon | **Group From Game**: a copy of one of the game's groups with all its particles (also the game particles its commands launch). It goes in the marked part file if one is marked. A warning says when the game never defines one of its launchers. |
| **−** (groups) | Removes the group. Its particles stay. |
| Arrows | Move the row up / down. |

Each group row shows its part file on the right. The search filter of the group list matches group names and part
file names. Renaming a group renames it in the Particle Spawners and custom actors that use it; renaming a part file
renames it in its groups; renaming a particle renames it in every part and next-launcher that names it.

### Part File

| Setting | What it does |
|---|---|
| **Name** | Written as `goal_src/jak1/levels/level-tools/lt-part-<name>.gc`. Lowercase; it can't be a part file name of another .blend of the project. |
| **Loaded** | **With its levels** (default): loaded with each level that uses one of its groups (in their `.gd`), level-only builds; only written while a level of this .blend uses one of its groups. **Always loaded**: in GAME.CGO, every level can use its groups; a change means a full build (like moods). |

The box says "This part file contains N particle groups and M particles" (its groups and every particle they use).

Groups in **no part file** (File: **None**) are copied into the level part file of each level that uses them (see
[Where the code goes](#where-the-code-goes)). That is the simplest choice for a group used by one level.

> **A "with its levels" file in two levels that can be loaded together.** Each level's memory defines the file's groups
> again; when one level unloads, the other's particles break. The Part File panel, the Level Audit and the export log
> warn: *Part file '…' is used by levels … and …, which can be loaded together: when one unloads, the other's particles
> break. Give each level its own part file (recommended), or set the file to Always loaded.* "Loaded together" means a
> load boundary (load / display / force-vis) or a continue point names both levels, also in another .blend of the
> project (its `neighbours` / `load_pairs` in `og-project.jsonc`). The build goes on.

### Part Group

| Setting | What it does |
|---|---|
| **Name** | The group's GOAL name, the one a Particle Spawner plays. It can't be a game group's name or a group of another .blend of the project. |
| **File** | Its part file, or **None**: "copied into each level using it (`<level>-part.gc`, the level's ids)". |
| **Place in Level** | Places a Particle Spawner playing this group in the active level at the 3D cursor. |
| **Export Text** | Writes the group and its particles as GOAL text, to the clipboard and / or a Text `<group>.gc` in the .blend: pick the **Group id** and the **First particle id** (the group's particles without an id of their own get ids from there, in chain order; "Particles with their own id keep it"). For use in your own code files. |
| **Id** | Its group id. **0** (shown "auto"): given at export. Set one only if your own code needs a fixed id (see [Ids](#ids-and-the-project-file)). |
| **Flags** | Group flags (below). |
| **Bounds (culling sphere)** | **Auto**: measured at export (10 s of its particles simulated: a sphere around every particle). **Manual**: **Centre (m)** and **Radius (m)**; the group isn't drawn while this sphere is off screen; radius 0 = always drawn. A group from the game keeps the game's sphere (Manual): set it to **Auto** after making the effect bigger. |
| **Duration** / **Linger** (s) | Only for one-shot effects (part-trackers: a custom actor's dying particles): how long it launches, and how long it stays after. A Particle Spawner ignores them. |

A grey line "From the game: …" shows the file a copied group came from. The checks follow (see
[Troubleshooting](#troubleshooting)).

**Group flags**

| Flag | Game name | What it does |
|---|---|---|
| **Own clock** | `use-local-clock` | The group's clock only runs while it is spawning. |
| **Always draw** | `always-draw` | Never culled (drawn even when its Bounds are off screen). |
| **Screen space** | `screen-space` | Drawn on the screen (HUD effects). |
| **unknown-bit-01** | `unknown-bit-01` | No effect on PC (kept from the game's groups). |

### Parts

The group's parts. Each row shows its particle and a summary: **3D**, **dead** (start dead), **burst** (launch ASAP),
**bit1**, **bit6**, **> particle** (its binding), **every N s** (period), **hours**. A part whose particle isn't in the
.blend is red; a number that isn't in the .blend is written as the game's launcher of that id.

| Button | What it does |
|---|---|
| **+** | Adds a part: pick one of the .blend's particles, or **(New particle: a small visible puff to start from)**. |
| New-file icon | **New Particle Part**: a new starter particle and a part launching it. |
| **−** | Removes the part (the particle stays). |
| Arrows | Move it: the order is the game's launch order. |

The selected part:

| Setting | What it does |
|---|---|
| **Particle** | The particle it launches (searchable picker; the arrow icon selects it in the Particles list). |
| **Flags** | Part flags (below). |
| **Binding** | Each new particle of this part launches the **Binding** particle's part from itself: that part must be a **Start dead** part of the same group launching it (a grey line says so otherwise). The bound particles stop when their parent dies. |
| **Fade after** / **Falloff to** (m) | Camera distance where it starts thinning out / is gone. Off on PC by default. |
| **Period** / **Length** / **Offset** (s) | A duty cycle: it launches during the first **Length** of every **Period**, shifted by **Offset** (parts of one group out of step). |
| **Off at these hours** | 24 toggles: it isn't launched at the hours of the day that are on (night-only fireflies ...). |

**Part flags**

| Flag | Game name | What it does |
|---|---|---|
| **3D** | `is-3d` | A flat quad turned in 3D (its `rot-x` / `rot-y` / `rot-z`), not a sprite facing the camera: ripples, rings on the ground. |
| **Start dead** | `start-dead` | Off until a particle binds it (a part's **Binding**). |
| **Launch ASAP** | `launch-asap` | One burst (its `num` at once) instead of a stream. |
| **bit1** | `bit1` | Restarts a missed period. |
| **bit6** | `bit6` | With Launch ASAP: a burst on every spawn. |

### Particles

Every particle of the .blend. **Show**: **All**, **Group** (the selected group's: its parts, bindings and
next-launchers) or **File** (the particles of the selected part file's groups). Each row shows its id ("auto" when
none is set) and its number of specs.

| Button | What it does |
|---|---|
| **+** / **−** | **Add Particle** (with the starter specs) / **Remove Particle** (parts and next-launchers naming it keep the name: a warning counts them). |
| Import icon | **Import Game Particles**: copies the game's particles of one file (or **All files**) into the list, named by their game ids. Ones already here are kept. |
| Arrows | Move the row. |
| **Remove unused** | Removes every particle no group uses (not a part's particle or binding, nor reached through a next-launcher of one). Asks first. |
| **Read the Game's Particles** | Shown until the add-on has read the game's particles (the pickers do it on first use): groups, particles, textures and commands of your install, for the pickers and the checks. |

### Particle Settings

The selected particle: **Name** (parts link to it by name), **Id** (0 = "auto"), the game file it came from, **Add
Spec**, then its specs in five folds: **Look**, **Motion**, **Life**, **Commands** and **Advanced** (closed at first;
it holds the `flags`).

**Add Spec** opens a search of the fields the particle doesn't set yet. The first entries add several at once:
**Position: x y z**, **Size: scale-x scale-y**, **Rotation**, **Colour: r g b a**, **Colour: r g b**, **Velocity**,
**Growth**, **Spin**, **Fade**, **Accel**, **Launch rotation**, **Cone**, **Next: next-time + next-launcher**. A new
spec gets a usable value (colour 128, `num` 1, `timer` 1 s, distances in metres and angles in degrees at 0).

Each spec row:
- the field name (hover it: what it does and its block);
- its **form** (number fields): **Fixed**, **Random**, **Stepped** or **Copy**;
- **X**: removes it;
- its values, each with a unit (**None** / **Meters** / **Degrees** / **Seconds**), and for some fields a grey line
  reading it per second (`= 3 m/s`, `= 60 per second` ...).

Other fields have their own row: `texture` opens the texture picker, `func` / `birth-func` the command picker,
`flags` is a grid of toggles, `next-launcher` a particle picker. `sound` and anything the add-on can't show as values
are GOAL text, written as typed.

The add-on always writes the specs in the game's field order (the game loses the rest of a block when one is out of
order), whatever order you added them in.

**Value forms**

| Form | Values | Each particle gets |
|---|---|---|
| **Fixed** | a | a |
| **Random** | from a, **+ up to** b (and **x** c) | a + random × b, random between 0 and 1 (with c: a + c × random × b) |
| **Stepped** | from a, **steps 0..** b, **x** c | a + c × one of 0, 1 … b (b + 1 steps): `rot-z` 0, steps 3, x 90° gives 0 / 90 / 180 / 270° |
| **Copy** | **Copy of** another field | The value another field of the same particle got (`scale-y` copies `scale-x`: square). Only a field of the same block. |

The blocks (for **Copy**): **misc** (`texture` … `sound`), **sprite** (`x` … `a`), **cpu** (`omega` … `next-launcher`),
**launch** (`launchrot-x` … `rotate-y`).

**The next-launcher chain.** With `next-launcher` set, the particle it switches to is drawn under it ("Then: …") with
all the same options, down to 4 levels (the arrow next to the picker hides it). A chain that comes back shows "then
back to '…' (a loop: fine)". After `next-time`, the particle takes the specs the next particle sets (not its `texture`,
`num` or launch fields) and keeps all the others.

**Textures.** The picker lists the game's textures with their page. **Limit to particle textures** (on): the effects
page and every texture a game particle uses; off: every texture of the game. Search by texture or page name. With the
texture PNGs extracted by the decompiler (`save_texture_pngs`), it shows previews; otherwise names only ("No texture
PNGs extracted … names only") and the preview draws a soft dot instead. A page other than effects / common gets a grey
line: "The … page is only loaded with its level".

### Spec reference

The fields, grouped like the editor's folds. "Per tick": 300 ticks a second.

**Look**

| Field | What it does | Unit |
|---|---|---|
| `texture` | The texture it draws. No texture + the **Distortion** flag: a heat wave. | a game texture |
| `anim` | Texture animation frame (rarely used). | number |
| `anim-speed` | Unused by the game. | — |
| `scale-x` | Width. | m |
| `scale-y` | Height (**Copy** of `scale-x` for a square). | m |
| `rot-x` | 3D: tilt around X. 2D: a number the renderer reads (distortion slices; 4: the sprite anchored at one end). | deg / number |
| `rot-y` | 3D: turn around Y (2D sprites: overwritten). | deg |
| `rot-z` | Roll (2D sprites spin around the view axis). | deg |
| `r` / `g` / `b` | Colour, 128 = full, up to 255 brighter. Distortion: outer radius / inner radius / sample radius. | 0-255 |
| `a` | Alpha, 128 = opaque; 0 or no `a` = invisible. | number |

**Motion**

| Field | What it does | Unit |
|---|---|---|
| `x` / `y` / `z` | Start position offset from where the group launches. | m |
| `omega` | Orbit angle (with the **Orbit** flag). | number |
| `vel-x` / `vel-y` / `vel-z` | Velocity: `(meters 0.1)` = 30 m/s. | m per tick |
| `scalevel-x` / `scalevel-y` | Width / height growth. | m per tick |
| `rotvel-x` / `rotvel-y` / `rotvel-z` | Spin (x / y: 3D only). | deg per tick |
| `accel-x` / `accel-y` / `accel-z` | Acceleration, added to the velocity once a frame (gravity: a negative `accel-y`). Turned by `rotate-y` unless **Global accel**. | m per frame |
| `friction` | Velocity kept each frame (none or 1.0: no slowing down; 0.9: slows down quickly). | factor |
| `launchrot-x` / `-y` / `-z` (`-w`) | Turns the start velocity. | deg |
| `conerot-x` / `-y` / `-z` (`-w`) | Cone: turns the velocity and the start offset (random values: a spray). | deg |
| `conerot-radius` | Starts this far out along the cone (a ring / sphere of particles). | m |
| `rotate-y` | Turns the start offset, velocity and acceleration around Y. | deg |

**Life**

| Field | What it does | Unit |
|---|---|---|
| `num` | Particles launched per frame (fractions add up). | per frame |
| `timer` | Life time. No `timer` = it dies before it is drawn; `-1` (unit None) = forever. | s |
| `fade-r` / `fade-g` / `fade-b` / `fade-a` | Colour / alpha change (stops at 0; with **Die: alpha 0** it then dies). | per tick |
| `next-time` | Time until it takes its next-launcher's specs. | s |
| `next-launcher` | The particle it switches to. | a particle |

**Commands**

| Field | What it does | Unit |
|---|---|---|
| `func` | A command run every frame for each particle. | a command |
| `birth-func` | A command run once for each particle as it is launched. | a command |
| `userdata` | A value for its commands (water height, joint, random range ...). | number |

**Advanced**

| Field | What it does |
|---|---|
| `flags` | Particle flags (below). |
| `joint/refpoint` | Launch from this joint / point of the actor (rare). |
| `sound` | A sound played when it launches (GOAL text: `(static-sound-spec "…" …)`). |
| `dummy`, `quat-x` … `quad-w` | Unused. |

**Particle flags**

| Toggle | Game name | What it does |
|---|---|---|
| **Die: size < 0** | `bit0` | Dies when its size goes below 0. |
| **Die: black** | `bit1` | Dies when its colour reaches black. |
| **Die: alpha 0** | `bit2` | Dies when its alpha reaches 0. |
| **Additive** | `bit3` | Additive blend: adds its colour (glows, fire, light). |
| **Subtractive** | `bit4` | Subtractive blend: darkens what is behind. |
| **Orbit** | `bit7` | Orbits the particle it was launched from (a binding): `omega` is the angle, `vel-x` its speed, `vel-y` tilts it, `vel-z` changes the radius. |
| **Distortion** | `aux-list` | A heat wave: no texture; `r` / `g` / `b` are radii. |
| **Write depth** | `bit9` | Writes depth. |
| **Time-of-day tint** | `bit12` | Tinted by the time of day. |
| **Runs paused** | `bit13` | Moves while the game is paused. |
| **Matrix 1** | `bit14` | The game's second sprite matrix (rare). |
| **Global accel** | `use-global-acc` | Acceleration not turned by `rotate-y` (nor by Follow actor rotation). |
| **Cone along Z** | `launch-along-z` | The cone is along Z, not Y. |
| **3D: turn (L)** / **3D: turn (R)** | `left-multiply-quat` / `right-multiply-quat` | 3D: the next launcher turns it. |
| **3D: faces cone** | `set-conerot` | 3D: faces `rotate-y` + 90°. |

Without **Additive** or **Subtractive** a particle is drawn with normal alpha blending.

### Commands

`func` (every frame) and `birth-func` (once at launch) are the game's own GOAL functions. The picker lists the ones
the game's particles use, with what each does:

| Command | Kind | What it does |
|---|---|---|
| `sparticle-track-root` | func | Follows its actor (the actor's position) every frame. |
| `sparticle-track-root-prim` | func | Follows its actor's collision centre (actors with collision). |
| `sparticle-track-root-money` | func | Follows the orb, 0.5 m above it. |
| `part-tracker-track-root` | func | Follows the part-tracker (one-shot effect) that launched it. |
| `part-tracker-track-target-joint` | func | Launches from one of Jak's joints (`userdata` = the joint). |
| `eco-fadeout` | func | Holds it until its actor fades out its particles, then its next-launcher takes over. |
| `eco-track-root-prim-fadeout` | func | Follows the actor's collision centre + eco-fadeout. |
| `check-water-level-drop` | func | Dies when falling below the water height (`userdata`), with a drop sound and a splash. |
| `check-water-level-drop-and-die` | func | Dies when falling below the water height (`userdata`). |
| `check-water-level-above-and-die` | func | Dies above the water height (`userdata`). |
| `check-drop-level-…` | func | Dies below a height (`userdata`) with its level's splash / drops. |
| `sparticle-track-sun` | func | Sun / moon flare: on the sky's sun (`userdata` = which one), its colour. |
| `bird-bob-func` (and the snow / tra ones) | func | Bobs up and down around its actor (birds). |
| `sparticle-seagull-moon` (and the snow / tra ones) | func | Birds flying across the moon. |
| `birth-func-copy-rot-color` / `-copy2-rot-color` | birth-func | 3D: takes its rotation and colour from the launch (rings, waves). |
| `birth-func-copy-omega-to-z` | birth-func | Copies `omega` into its roll and next-time (orbiting birds). |
| `birth-func-random-next-time` | birth-func | A random next-time between 0 and `userdata` (ticks). |
| `birth-func-set-quat` | birth-func | 3D: turned by its actor's particle rotation. |
| `birth-func-target-orient` | birth-func | 3D: lies on the ground under Jak (his surface normal). |
| `birth-func-copy-target-y-rot` | birth-func | Velocity and acceleration turned to Jak's facing. |
| `birth-func-vector-orient` | birth-func | 3D: faces a direction (`userdata`). |
| `birth-func-ocean-height` | birth-func | Starts at the ocean's height + `userdata`. |
| `birth-func-y->userdata` | birth-func | Adds its start height to `userdata` (for the water level checks). |
| `lt-birth-rotate-to-actor` | birth-func | The add-on's (always loaded): its start offset, velocity, acceleration (not with Global accel) and 3D facing turned by the actor's rotation. Nothing more when the actor already has Follow actor rotation. |
| `lt-birth-rotate-to-joint` | birth-func | The add-on's (always loaded): launches from one of the actor's joints (`userdata` = the joint: 0 the actor, 1 align, 2 prejoint, 3 main …) and turns with it; no such joint: like `lt-birth-rotate-to-actor`. The preview has no joints: it uses the actor's rotation. |
| `birth-func-random-rot` | birth-func | A random turn around a point (citadel). |

Commands for the HUD (`part-hud-…`, `part-progress-…` …) or the camera debug menu (`clmf-…`) are listed with that note.

Where a command's code comes from (shown under it, and in the picker):
- **always loaded (`<file>`)** (check mark, "[always loaded]" in the picker): its code is in the game's engine or
  GAME.CGO. Nothing to copy.
- **copied with the particle code (from `<file>`)**: its code is in a level file of the game. The export copies it into
  the file the particle is written to, under its own name (`lt-part-<file>-<command>` in a part file,
  `<level>-part-<command>` for a level's groups in no part file, `<level>-game-<command>` for the level's copies of
  game groups), so it never clashes with the game's when that level is loaded. Game particles the command launches by
  id must be in the .blend too (Group From Game adds them).
- Red: **its code wasn't found in the game's source**, or **can't be used: its code uses … (…), which isn't loaded with
  it**. The export stops.

## Previewing

The **Preview** panel plays the game's particle code, rebuilt in the add-on, in the 3D viewport. It has its own clock
(60 frames a second): the timeline doesn't move.

| Setting | What it does |
|---|---|
| **Play** / **Pause** / **Stop** | Play (or go on), pause (Play goes on from there), stop and clear it. |
| **Editor group** | The part group last picked in the editor, at the 3D cursor. |
| **Game group** | One of the game's groups: pick a **File** and a **Group** (needs **Read the Game's Particles**), at the 3D cursor. |
| **Selected actor** | The selected particle actor's group (a Particle Spawner of any kind, a custom actor with idle particles), where it is placed. With no particle actor selected: the one previewed last. |
| **All in level** | Every particle actor of the active level, each at its place. **Range (m)** (default 200): groups farther than this from the view aren't simulated or drawn (a preview-only cut; 0: no limit). |
| **Frame** | The preview's frame: drag it to scrub (with its time in seconds). |
| **Loop** | Starts again when a one-shot group is over, or every **Loop length (s)** (any group). 0: when the group is over; a continuous group never is (set a loop length), except with Random on (every 10 s). |
| **Seed** / **Random** | The random numbers: the same seed plays the same way every time. **Random**: a new seed each time it loops. |

The box shows what it previews and where ("Previewing: … (…)", "At the 3D cursor" / "At …, where it is placed" /
"Each at its actor's place"), the frame, the particle count ("preview limit reached" past 20 000 particles), and
**Step … ms, draw … ms (a frame is 16.7 ms)**. All in level adds "Shown N of M (out of view …, beyond range …)" and
how many groups are waiting.

An edit of the previewed group restarts it (paused: at the same frame when that is quick). The preview's settings
aren't saved in the .blend, and opening a file stops it.

**Preview particle.** A particle actor's **Object Settings** get a **Preview particle: `<group>`** box with **Play** /
**Pause** / **Stop**: it previews that actor alone (the panel switches to **Selected actor**).

**Options › Show distortion** (off by default): distortion (heat wave) particles are drawn as a ring of their outer
radius. Off: they aren't drawn.

What the preview does like the game: the launch (parts, period / length / offset, bursts, bindings), the value forms
(an int in a float field is ~0 there too), the spec order (specs after an out-of-order one are lost), cones and
rotations, the next-launcher chains, every per-frame update, the death flags, the orbit, the blend modes, sprites
facing the camera and 3D quads, the culling of All in level (each group's Bounds × 8, like the PC port), and **Follow
actor rotation**.

What it doesn't (notes under the panel say which apply):
- Sounds, the distance fade (off on PC anyway), splashes launched by the drop / water commands.
- The time of day: it runs at 12:00 (parts off at that hour aren't launched), colours aren't tinted.
- Commands other than the follow / fade-out / water and drop-level ones, `birth-func-random-next-time` and the
  copy-rot-color ones: "…: not simulated by the preview".
- Screen-space groups are shown in the 3D view, not on the screen.
- Textures: the game's PNGs when the decompiler extracted them, else a soft dot.
- In Material Preview / Rendered with the overlays off, particles are drawn in front of the meshes.

## Using them in a level

### Particle Spawner

**Spawn Objects › Particle Spawner** with the **Particle file** **This .blend's particles (OpenGOAL Particles tab)**,
then pick the **Particle group** (or use **Part Group › Place in Level**). The export loads its group with the level:
its part file goes in the level's `.gd`, or (no part file) the group is copied into the level part file.

**Follow actor rotation** (any Particle Spawner): the particles turn with the actor. Their start offsets, velocities
and accelerations are turned by the actor's rotation (not the ones with **Global accel**, like gravity; not the parts
a binding starts). It exports as the edited part-spawner `subtypes/part-spawner-rot.gc` (see
[Edited actors & GOAL code](edited-actors-and-goal-code.md)), which spawns through `lt-part-spawn-rotated`
(`levels/level-tools/lt-part-rotate.gc`, in GAME.CGO). It does nothing with **Custom** particles of another etype, or
with **GOAL Code: Vanilla**. The preview turns them too.

### Custom actors

A custom actor's **Idle & Death › Particles** pickers list this .blend's groups first ("`<group>` (this .blend: `<file>`)"),
then the game's. Its **Follow actor rotation** (with idle particles) turns its idle particles with it, like the
spawner's; dying / collect particles are launched unturned. Dying particles are a one-shot effect: the group's
**Duration** and **Linger** count. See [Custom actors](custom-actors.md#idle--death).

### Where the code goes

| What | Written to | Loaded |
|---|---|---|
| A part file, **With its levels** | `goal_src/jak1/levels/level-tools/lt-part-<file>.gc` (a `game.gp` line) | In the `.gd` of every level of the .blend using one of its groups, before `<level>-obs.o`. Written only while a level uses it. |
| A part file, **Always loaded** | the same file | In GAME.CGO (`dgos/game.gd`). Written whenever it has groups. |
| Groups in **no part file** | `goal_src/jak1/levels/<level>/<level>-part.gc`, the **level part file** | With the level, before its `-obs.o`. Each level using the group gets its own copy, with the level's ids. |
| The game's groups the level uses (**Game particles: Copy**, below) | the level part file, as `<level>-<group without group->` | With the level. |

The level part file is written only when the level has particles of its own, and removed otherwise. A part file
that is no longer written (renamed, removed, unused) is removed at the next export, with its lines in `game.gp`, GAME.CGO
and the levels' `.gd`.

**Developer Tools › Build Settings › Game particles** decides how a level gets the game's groups its Particle
Spawners (on a game file) and custom actors use:
- **Copy only the used groups into the level** (default): the level part file gets copies of just those groups, with
  their particles and commands, named `<level>-<group>` and numbered in the level's id range. No game `-part.o` for
  them, and no clash with the vanilla level loaded next to it. Not copied (the game's file is loaded as before):
  groups that are always loaded, groups whose commands can't be copied or name a group, Custom particles spawners,
  and custom actors whose code is in its own file / always loaded, or their own code text. The export log says which.
- **Include the game's -part files**: the level's `.gd` lists the game's whole particle files, the old way.

### Ids and the project file

The game finds a group by its name, but every group and particle also needs a unique number: the game's tables hold
**3584 particles** and **1024 groups**, and the game uses up to 2968 and 708. The rest (2969-3583, 709-1023) is shared
by every custom level and part file of the [project](levels.md#the-project-file):
- Each part file gets its own block of ids, recorded in `og-project.jsonc` (this .blend's `"part_files"`: its loading
  and its `"parts"` / `"groups"` blocks), kept from one export to the next while it is free and big enough.
- A level's own ids (**Level › Settings › Others › First particle id** / **First particle group id**, 0 = a free block)
  hold its edited actors' particles, its groups in no part file and its copies of game groups.
- Ids you set by hand (a group's or particle's **Id**) must be free: not the game's, not past the table, not used by
  another group / particle, level or part file of the project. They are recorded too.

Running out of ids? **Level › Settings › Project Settings** shows "Particle id tables: 3584 particles, 1024 groups";
its settings button sets bigger sizes, saved in the project file's `"user"` section, for every .blend of the project.
Only do it when your engine's tables are bigger: change `*part-id-table*` / `*part-group-id-table*` in
`engine/gfx/sprite/sparticle/sparticle-launcher.gc` to match.

## Performance tips

In the preview:
- Watch **Step** and **draw** in the Preview box: together they should stay well under 16.7 ms.
- **All in level**: lower **Range (m)**. Groups out of every view are frozen, far groups are redrawn less often, and
  when the simulation takes too long some groups wait a frame ("N waiting").
- Pause or **Stop** the preview while modelling: a paused preview only redraws, a stopped one costs nothing.
- Leave **Show distortion** off unless you are working on a heat wave.

In the game:
- A part keeps about `num` × 60 × the `timer` in seconds particles alive (1.0 a frame for 3 s: 180). The PC port draws
  at most about 23 000 sprite particles and 3072 3D (or distortion) ones at once, for everything on screen; past that,
  new particles silently don't launch.
- Keep **Bounds** on Auto (or a sphere that fits) so the group isn't drawn while off screen; **Always draw** and
  radius 0 turn that off.
- `func` commands run for every particle every frame: use them only where needed.

## Troubleshooting

The checks show under **Part Group** and **Particle Settings**. Red: the export stops (names, ids, files, commands) or
that part / particle doesn't work as is; grey: advice.

| Check | Meaning / fix |
|---|---|
| **name '…' is a game group's: rename it (code finds groups by name)** | Rename the group (a Group From Game copy keeps the game's name). The export stops. |
| **name '…' is also a group of '…' (another .blend of the project)** | Rename one. The export stops. |
| **part file '…' is also one of '…' (another .blend of the project): rename it** | Part File panel. The export stops. |
| **id N is one of the game's groups / particles (free: …)** / **is past the … table (…: Level > Project Settings)** / **is also set on another …** | Set it to 0 (auto) or a free id. The export stops. |
| **no parts: it launches nothing** | Add a part. |
| **part N: no particle picked (left out)** / **no particle '…'** | Pick its particle (the part is left out). |
| **part N: '…' isn't in this .blend: written as the game's launcher N** (grey) | Fine when that launcher is always loaded; otherwise the export stops: import it (**Import Game Particles**). |
| **part N binds '…': the group needs a start-dead part launching it** (grey) | Add a **Start dead** part with that particle. |
| **part file '…' doesn't exist** | Pick another **File**. |
| **no :a (alpha): it is invisible** | Add `a` (**Add Spec › Colour: r g b a**). |
| **no :timer: it dies before it is drawn** | Add `timer`. |
| **only reached by next-launcher: it keeps the fields it doesn't set** (grey) | Fine: the checks above don't apply to it. |
| **:… copies … (… block): the game copies only within its block (…)** | Copy a field of the same block. |
| **:…: an int in a float field is ~0 (write it as N.0)** (grey) | The game reads it as ~0: pick a unit, or retype the value. |
| **texture '…' (…) isn't one of the game's** | Pick another texture. |
| **texture page '…' is only loaded with its level** (grey) | It only shows while that vanilla level is loaded: use an effects / common texture. |
| **:func / :birth-func: no command picked (left out)** | Pick one, or remove the spec. |
| **:… '…': its code wasn't found in the game's source** | That command can't be used. |
| **next-launcher without :next-time: it switches at once** (grey) | Add `next-time`. |

The export errors (**Export failed: Particles: …**) are listed in
[Troubleshooting › Build errors](troubleshooting.md#build-errors).

Nothing shows in game?
- The spawner's **Particle file** is **This .blend's particles** and its **Particle group** is set (the Level Audit
  says so otherwise).
- The particle has `a` and `timer`, a size, and a texture of the effects / common page.
- A part with **Off at these hours** may be off at that time of day.
- The group's **Bounds** (Manual) may be too small: it is culled while on screen. Try **Auto**.
- An **Always loaded** part file changed: that is a full build.
- A part file shared by two levels loaded together: see the warning in [Part File](#part-file).

---

## Other pages to update at merge

(Remove this section when this page becomes `docs/guide/particles.md`.)

**docs/guide/README.md** — in the Part 2 table, after the **Moods** row, add:

```
| [Particles](particles.md) | The OpenGOAL Particles tab: your own particle groups (from the game's or from scratch), part files, the preview, Particle Spawners and custom actors |
```

**interface.md** — after the paragraph on the **OpenGOAL Actors** tab ("A second sidebar tab …"), add:

```
A third tab, **OpenGOAL Particles**, is for your own particle effects: a **Preview** panel, the .blend's part files and
part groups, a group's **Parts**, the **Particles** list and the particle editor (**Particle Settings**). See
[Particles](particles.md).
```

**actors.md** — after the table of "### Sub-panels of Actor Settings" (before "## Entity Links"), add:

```
### Particle Spawner

A Particle Spawner (`part-spawner`) plays a particle group at its place. Its **Particle file** is one of the game's
level particle files (then pick its **Particle group**), **Custom** (your own file and group), or **This .blend's
particles (OpenGOAL Particles tab)**: a part group of this .blend (see [Particles](particles.md)).

- **Follow actor rotation**: the particles turn with the actor (their start offsets, velocities and accelerations,
  not the ones using the global acceleration like gravity). It exports as the edited part-spawner
  `subtypes/part-spawner-rot.gc`; not with Custom particles of another etype, or GOAL Code: Vanilla.
- **Preview particle** (a box at the bottom of Object Settings): **Play** / **Pause** / **Stop** preview its group at
  its place in the viewport (see [Particles › Previewing](particles.md#previewing)).
```

**custom-actors.md** — in "### Idle & Death", replace the **Particles** bullet with:

```
- **Particles**: a particle group: this .blend's (OpenGOAL Particles tab, listed first, see [Particles](particles.md)),
  the game's eco ones, or a level particle file's (that file is then loaded with the level, or the group copied into
  the level, see [Particles › Where the code goes](particles.md#where-the-code-goes)). On a Platform they replace its
  **Eco particles**.
- **Follow actor rotation** (with idle particles): the idle particles turn with the actor (its placed rotation, and
  when its code turns it): their start offsets, velocities and accelerations, not the global ones. Dying / collect
  particles are launched unturned.
```

and after the **Dying** paragraph add: "Dying particles are a one-shot effect: a group of this .blend uses its
**Duration** and **Linger** (see [Particles](particles.md#part-group))."

**developer-tools.md** — in "### Build Settings", after the **Camera system** row, add:

```
| **Game particles** | Copy only the used groups into the level | How a level gets the game's particle groups its Particle Spawners / custom actors use. **Copy only the used groups into the level**: the level's own part file (`<level>-part.gc`, loaded before its -obs) gets copies of just those groups, named `<level>-<group>`, with ids from the level's particle range: no game `-part.o` for them, no clash with the vanilla level loaded next to it. Custom actors with their code in their own file / always loaded, or their own code text, and Custom particles spawners keep the game's files. **Include the game's -part files**: the level's .gd lists the game's whole particle files (the old way). See [Particles](particles.md#where-the-code-goes). |
```

**levels.md**
- "### Others", the **First particle id** / **First particle group id** row: replace "(race rings and edited actors
  define their particles from them)" with "(race rings, edited actors, this .blend's groups in no part file and the
  copies of the game's groups, see [Particles](particles.md#ids-and-the-project-file))", and "(ids 2969-3583, groups
  709-1023)" with "(ids 2969-3583, groups 709-1023, or up to the project's table sizes)".
- "## Project Settings", after the checkpoint paragraph, add:

```
**Particle id tables: N particles, M groups** (the box at the bottom): the sizes of the game's particle id tables
(3584 / 1024). The settings button changes them for every .blend of the project (saved in the project file's
`"user"` section). Only make them bigger if your engine's tables are: change `*part-id-table*` /
`*part-group-id-table*` in `engine/gfx/sprite/sparticle/sparticle-launcher.gc` to match. See
[Particles](particles.md#ids-and-the-project-file).
```

- "### The project file", the list of what a section records: after "particle ids)" add "part files (their id
  blocks), part group names".

**troubleshooting.md**
- "### Audit messages", **Sound, files, geometry, load boundaries** table, after the "Particle file … is also used by
  vanilla …" row, add:

```
| ERROR **…: This .blend's particles, but no group picked: the level doesn't build with it.** / **…: no part group '…' in this .blend: the level doesn't build with it.** | Pick the Particle Spawner's **Particle group** (see [Particles](particles.md)). |
| WARNING **Part file '…' is used by levels … and …, which can be loaded together: when one unloads, the other's particles break. Give each level its own part file (recommended), or set the file to Always loaded.** | See [Particles › Part File](particles.md#part-file). The build goes on. |
```

- "### Other warnings in the panels", before the last row, add:

```
| OpenGOAL Particles | Red and grey lines under **Part File**, **Part Group** and **Particle Settings** | See [Particles › Troubleshooting](particles.md#troubleshooting). |
```

- A new section before "## The game crashes" (after "## Custom actors"):

```
## Particles

The **OpenGOAL Particles** tab checks each group and particle in its panels. Every check and its fix:
[Particles › Troubleshooting](particles.md#troubleshooting).

- A particle doesn't show: it needs `a` (alpha) and `timer`; the Particle Spawner needs **This .blend's particles**
  and a group.
- Particles break when a neighbour level unloads: a **With its levels** part file is used by both levels. Give each
  level its own part file, or set it to **Always loaded**.
```

- "## Build errors" table, after the "no N free particle … ids left in the project" row, add:

```
| **Export failed: Particles: …: This .blend's particles, but no group picked** / **…: no part group '…' in this .blend** | A Particle Spawner of the level has no group, or one that is gone. | Pick its **Particle group**. |
| **Export failed: Particles: the game's particles can't be read (…)** | The add-on reads the game's particles from the install's `goal_src`. | Check the paths (**Developer Tools › Paths**). |
| **Export failed: Particles: group …: name '…' is a game group's: rename it (code finds groups by name)** / **… is also a group of '…' (another .blend of the project)** | Groups are found by name. | Rename the group ([Particles](particles.md#part-group)). |
| **Export failed: Particles: part file '…' is also one of '…' (another .blend of the project): rename it** | Two .blends have a part file of that name. | Rename one. |
| **Export failed: Particles: particle …: id N is also set on particle …** (groups too) / **… id N is one of the game's (free: …)** / **… is past the table (…; Level > Project Settings)** / **… is also used by …** | An id set by hand clashes. | Set it to 0 (auto) or a free id. |
| **Export failed: Particles: particle …: its id (set by hand) would be defined in … and …: leave it automatic** | The particle is used by two part files (or a file and a level): one id can't be defined twice. | Set its **Id** to 0. |
| **Export failed: Particles: …: particle …: command …: its code isn't in the game's source** / **its code wasn't read from …** / **its code uses … (…), which isn't loaded with it** | That command can't be copied with the particle code. | Use another command, or remove it. |
| **Export failed: Particles: …: command … launches the game's particle N, which isn't loaded with this code: add it to the .blend (Particles > Import, or Group From Game copies it)** | The command's code launches a game particle by id. | Import that particle (**Import Game Particles**). |
| **Export failed: Particles: …: particle '…' isn't here: the game's launcher N isn't loaded with it** | A part or next-launcher names a game launcher (a number) that isn't in the .blend nor always loaded. | Import it, or pick a particle of the .blend. |
| **Export failed: Particles: part file …: no N free particle parts / groups ids left in the project (table size N: Level > Project Settings)** | The project's free ids are used up. | Remove unused levels / part files from `og-project.jsonc`, or (bigger engine tables only) raise the table sizes. |
| **Export failed: …. N particle / M group ids of them are the level's copies of the game's groups: Developer Tools > Build Settings > Game particles > "Include the game's -part files" needs none (or raise the id table sizes: Level > Project Settings)** | The level's range is too small with the copies of the game's groups. | Switch **Game particles** to **Include the game's -part files**, or free ids. |
| **Export failed: Particles: group …: its name is the level's copy of the game's …: rename it** / **level …: its copy of … would be named like the game's group …** | A copy `<level>-<group>` clashes with a group name. | Rename your group, or the level. |
| **Export failed: Particles: level '…': its part file …-part.gc would be named like the game's: rename the level (or …)** | Levels named `target`, `collectables`, `weather`, `progress`, `flut`, `racer`, `robotboss`, `sage-finalboss` can't have a level part file. | Rename the level (or follow the message). |
```

**glossary.md** — add, in alphabetical order (the first three before **PAT**, the last after **Sound bank**):

```
**Part file** — A file of particle groups the add-on writes from the OpenGOAL Particles tab,
`levels/level-tools/lt-part-<name>.gc`: loaded with the levels that use its groups, or always (GAME.CGO). The game's
own are its `-part.gc` files (`village1-part.gc` ...). A level's groups in no part file go in its own
`<level>-part.gc`. See [Particles](particles.md).

**Part group** — One particle effect (`defpartgroup`): a name, an id and a list of parts, each launching a particle.
A Particle Spawner plays one by name. See [Particles](particles.md).

**Particle / launcher** — The recipe of one kind of particle (`defpart`, called a *launcher* by the game): its specs.
Several groups can launch the same one. See [Particles](particles.md).

**Spec** — One field a particle sets (`:init-specs`): `:scale-x`, `:vel-y`, `:timer` ... A field it doesn't set is 0.
Values can be fixed, random, stepped or a copy of another field. See [Particles](particles.md#spec-reference).
```
