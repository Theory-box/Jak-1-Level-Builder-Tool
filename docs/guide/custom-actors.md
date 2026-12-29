[↑ OpenGOAL Level Tools — User Guide](README.md)

# Custom actors

A **custom actor** is an actor you make yourself in Blender: your own model, skeleton and animations (its **art
group**), and, if you want, generated GOAL code that makes it a platform, an enemy, a button, a crate, a door, a
collectable, a floating raft, a rope bridge, a body of water with waves (water, mud, tar, lava, dark eco, electric
water), a camera shot, or a power cell's flight out of the actor that gives it (see
[Cell animations](#cell-animations)). You make them on the **OpenGOAL Actors** tab of the 3D
viewport's sidebar (next to the **OpenGOAL** tab), then place them in your levels like any other actor.

Custom actors belong to the .blend, not to a level: one custom actor can be placed in several levels.

## How it works

- Each custom actor is a collection under **Custom Actors** in the Outliner (not part of any level, never exported
  as level geometry): `<name>` with `<name>.Model` (its meshes and armature), `<name>.Collision` (collision meshes
  and spheres) and, for a camera, `<name>.Camera`. A new `<name>.Collision` collection is off in renders (still
  shown in the viewport).
- **Export** writes the model as `custom_assets/jak1/models/custom_levels/<name>.glb` in your OpenGOAL data folder
  and adds a `(build-actor "<name>")` line to `game.gp`. GOALC then builds the art group `<name>-ag.go` from it.
- A level that places one (an `ACTOR_<name>_…` empty) loads its model and `<name>-ag.go`, and its code (see
  [Code](#code)). The level build doesn't export custom actors itself: export them on the tab first.
- In game the actor's type (etype) is its name: `ACTOR_my-plat_0` is a `my-plat`.

Without code (the **Art group** template) the game still shows the model, playing its first animation.

## What the model needs

| Need | Details |
|---|---|
| **Meshes** | In the `<name>.Model` collection. 1 Blender unit = 1 m. |
| **An armature** (optional) | Pick it in **Settings › Armature**. Without one, the model is one fixed joint. About **100 bones** at most. |
| **Skinning** | Every mesh of the Model collection has an **Armature** modifier using that armature, every vertex is weighted to a bone, and at most **3 bones per vertex** (the game keeps 3). |
| **Animations** | Each **NLA track** of the armature is one animation (see [Animations](#animations)). Only bones may be animated: an animated armature object or mesh object crashes the build. |
| **Colours** | A texture, or a colour attribute (the active one is exported; [Light Baking](#light-baking) can bake one). Plain material colours are ignored: the model comes out white. |
| **Modifiers** | **Build Settings › Apply modifiers** (on by default): the models export with their modifiers applied (Smooth by Angle's sharp edges, Mirror, Bevel …); the Armature modifier stays the skinning. Off: only the Armature modifier is used. |
| **Collision meshes** | Simple, closed meshes, 255 vertices each at most, faces pointing outward (collision is one-sided). |

> **The bone index fix.** OpenGOAL 0.3.6 up to 0.4.0 binds each vertex to the bone before its own (an upstream bug:
> every part ends up on the wrong bone; fixed upstream in release 0.4.0, jak-project commit `ef0f1af`). The export
> counters it on the exported file. **Build Settings › Bone index fix**: **Auto** (on only for an OpenGOAL with the
> bug: releases 0.3.6 to 0.3.x, or a jak-project / mod-base dev folder without the upstream fix: checked with git
> when it can, else in its source, `common/util/gltf_util.cpp`), **Always**, **Never**. The panel shows your OpenGOAL
> version and whether the fix is on. With the fix on, a model with **several skinned meshes** gets a grey warning:
> those OpenGOAL versions place only one of them right, so join them into one mesh (collision meshes are separate
> and don't count).

## The OpenGOAL Actors tab

The panels, top to bottom: **Custom Actors**, **Settings**, the template's panel, **Collision**, **Animations**,
**Idle & Death**, **Exploder Joints**, **Light Baking**, **Build Settings**. The template panel, **Collision**,
**Idle & Death** and **Exploder Joints** only show for the templates that use them; **Animations** shows once an
armature is picked.

### Custom Actors

The list of this .blend's custom actors. Each row has the template's icon, **X variants** for an actor with
[variants](#variants), and a refresh icon when it changed since its last export. The list's search matches the
actor's name or its template's name (`water` shows every Water actor; `*` and `?` work as in Blender's own lists).

![Custom Actors list](images/ca-list.png)

What changed since the last export is remembered in the .blend: after **File › Open** the refresh icons are still
right. Changing the [render bucket](#render-bucket) marks the actor for export too.

| Button | What it does |
|---|---|
| **+** | **Add Custom Actor**: asks for a **Name** and a **Template** (default Basic actor) and makes its collections. The name is saved cleaned: lowercase letters, digits and hyphens ("Saved as '…'"). |
| **−** | Removes the active custom actor from the list. Its collections and objects stay. Placed ones left in a level won't build until you delete them (or add the actor back). |
| Bin | **Delete Custom Actor** (asks first): the list entry, its collections and every object in them. Placed ones in levels stay: delete those yourself. |
| Copy | **Duplicate Custom Actor**: a copy named `<name>-copy` with all its settings (animations, variants, template settings) and copies of its collections' objects (models, armatures, collision, helpers such as a water's wave center). The copy's meshes and armatures are its own; the animations' actions are shared with the original. Drivers (a camera rig's FOV, shape keys) point at the copy's objects. Variant collections kept outside the actor's collection are copied too (a note says so). The copy isn't exported yet. |
| Arrow | **Select Actor's Objects**: selects everything in the actor's collections (models, armatures, collision, helpers like the water's wave center empty, every variant's); the armature (else the first model) becomes active. Hidden or unselectable objects are listed in the status bar. |
| **Export This** | Writes the active actor's model file and its build line (and its own code file, see [Code](#code)). |
| **GLB Only** | Only the model file: the collision data stays as it was, no code file. A new actor still gets its build line. |
| **Export All** | **Export This** for every custom actor. |

Under the buttons, **Not exported yet: …** says why the active actor needs an export: **never exported**, **model,
collision or animations changed**, or **code changed**. An export stops at the first red check (see
[Checks and troubleshooting](#checks-and-troubleshooting)). After exporting, build the level to compile it.

When you export, custom actors this .blend no longer has (renamed or removed) lose their build lines too, unless
another .blend of the project has one of that name.

### Settings

![Custom actor Settings](images/ca-settings.png)

| Setting | What it does |
|---|---|
| **Place in Level** | At the top. Places it in the active level at the 3D cursor (the same as Spawn Objects, see [Placing them](#placing-them-in-a-level)). With variants it places the active variant (its name in the button). |
| **Name** | The art group is `<name>-ag`; placed actors are etype `<name>`. Renaming renames its collections and its placed `ACTOR_<name>_…` empties. |
| **Template** | What it is in game (see [Templates](#templates)). Can be changed later. |
| **Collection** | Its collection (made by **Add**). |
| **Armature** | The skeleton (none: one fixed joint). With variants, each variant has its own (see [Variants](#variants)). |
| **Use variants** | Templates with code (not Water): several models for one actor (see [Variants](#variants)). |
| **Export origin** | The point of the model that is the actor's position in game: **Model's position** (the origin of the Model collection's first mesh, by name), **Armature's position**, **Collection's center of mass** (the middle of all the model's vertices), **Blender origin** (0, 0, 0). |

The checks follow: red lines must be fixed before it exports, grey ones are advice.

**Advanced settings** (a fold at the bottom, closed by default):

| Setting | What it does |
|---|---|
| **Code** | Templates with code: where its code goes (see [Code](#code)). |
| **Auto bounds** / **Bounds** | The radius of the sphere around the actor: too small and it disappears early. **Auto** (default) measures the model, its collision and how far its bones move in its animations (measured at export); the line under it shows the result. |
| **Auto render bucket** / bucket | When the game draws the actor (see [Render bucket](#render-bucket)). On by default; off: pick one in the drop-down. |

#### Render bucket

The level bucket the game draws the actor in, which sets the draw order (written as `:texture-bucket` in its build
line):

| Bucket | What it does |
|---|---|
| **Background (0)** | Drawn with the level's background meshes, before Jak, the other actors and the shadows: shadows fall on it. The default for solid models (platforms, crates, doors, rocks). |
| **Actors (1)** | Where the game draws its own actors (Jak, enemies, most objects), after the shadows: no shadow falls on it. |
| **Water / see-through (2)** | Drawn after every actor and Jak, blended and without depth writes, so what is behind it (Jak half under it) shows through. For alpha blended materials (water, glass, ghosts). Opaque parts stay opaque but can draw over each other in the wrong order. |

**Auto** picks **Water / see-through** for the Water template's see-through liquids (water, electric water) and
for models with an alpha blended material (a Principled BSDF whose Alpha is linked or between 0 and 1), else
**Background**. An alpha clip setup (the Alpha fed by a Math **Round**, **Greater Than** or **Less Than** node, or
1 − (x **Less Than** cutoff)) is exported clipped, not blended, so it doesn't count. The line under it says which and why. Changing the bucket marks the actor for export.

### Animations

Each NLA track of the armature is one animation. The list follows the tracks (new tracks are added at the end;
**NLA tracks changed: Refresh** shows when they don't match).

| Part | What it does |
|---|---|
| Tick | Export this animation or not. |
| Name | The track's name (renaming it renames the track). In game the animation is `<name>-<track>-ja`. |
| **idle** | Marks the first exported animation: the one a placed actor plays unless another is picked. |
| Length | In seconds, at the scene's frame rate (Output Properties › Format › Frame Rate). The model file stores the keys in seconds, so the game plays the animation as long as Blender does. |
| Number | **Blend (s)**: seconds blending from the previous animation into this one when the actor switches to it (0: at once). |
| ⏮ / ▶ / pencil | **To First Frame**, **Play Animation** (this track alone; again to pause), **Edit Animation** (tweak mode on its strip, the scene's frame range set to it; again, or **Stop Editing**, to stop). |
| **+** | **Add Animation**: a new NLA track holding one of the actions that animate this armature's bones. |
| **−** | Deletes the selected track (its action stays). |
| Arrows | Move it up / down: the list order is the export order. |
| Duplicate | Copies the track (same strips, same actions). |
| Refresh | Re-reads the tracks. |

### Collision

For every template but Art group, Water, Camera animation and Cell animation. Collision comes from the `<name>.Collision` collection
(with [variants](#variants): the active variant's, named at the top of the panel):

- **Collision meshes**: tick it and the Collision collection's meshes are collision (invisible in game; the model's
  own meshes never collide). 255 vertices each at most.
- **Spheres (N)** and **+**: adds a sphere empty at the actor's origin. Move and scale it in the viewport: its
  radius is display size × scale. **X** deletes it.

Each mesh / sphere has a box with:

| Setting | Templates | What it does |
|---|---|---|
| **Follows** | all | The bone it moves with. Empty: the whole actor. Picking a bone parents it to that bone (it stays where it is); you can also parent it to a bone yourself. |
| **Acts as** | Basic, Platform, Collectable, Rigid body | **Solid** (Jak stands on it, it blocks him), **Solid, carries Jak** (he moves with it as it moves or animates), **Not solid** (Jak goes through: for touch reactions). On a Platform and a Rigid body, Solid always carries Jak. |
| **Touched** | Basic, Rigid body, Nav enemy | **Nothing**, **Hurts Jak**, **Deadly**, **Plays 'trigger anim** (Basic). On a Nav enemy, **Hurts Jak** is its bite. |
| **Attacked** | Basic, Rigid body | **Nothing**, **Plays 'trigger anim** (Basic), **Breaks the actor** (removes it for good: saved with the game). |

Buttons, crates, doors and bridges have no reactions: the template decides what their collision does.

**Main sphere**: the game first checks Jak is inside this sphere before it tests the other collision, so it must
hold all of it. **Auto, with animations** (default: the model, its collision and how far its bones move), **Auto,
without animations** (at rest), or **Manual** (**Add the Main Sphere**: a sphere empty you place and scale). It can
follow a bone (**Follows**). The panel shows its radius.

**Nav sphere**: keeps nav enemies on the same nav mesh out of the actor. **Auto** (3/4 of the main sphere's radius,
the game's default), **Manual** (**Add the Nav Sphere**: only its radius counts, the game centres it on the main
sphere), **None** (nav enemies walk through it). A placed one needs a nav mesh for this: its **NavMesh** settings or a
`nav-mesh-actor` link (see [Enemies & nav-meshes](enemies-and-navmesh.md)). A Nav enemy has no nav sphere settings:
the panel shows its **Nav radius** (Nav Enemy panel), which is its nav sphere.

> After changing the collision, export again: the Settings checks say **collision changed since the last export**.

### Idle & Death

For Basic actor, Platform, Crate, Door, Collectable and Rigid body (a Button's idle, pressing and pressed: its
[Button](#button) panel).

**Idle**:
- **Idle**: the animation it loops (empty: the first exported one). Basic, Platform, Crate, Collectable, Rigid body.
  A door's animation is its open one (Door panel).
- **Particles**: a particle group: this .blend's (OpenGOAL Particles tab, listed first, see [Particles](particles.md)),
  the game's eco ones, or a level particle file's (that file is then loaded with the level, or the group copied into
  the level, see [Particles › Where the code goes](particles.md#where-the-code-goes)). On a Platform they replace its
  **Eco particles**.
- **Follow actor rotation** (with idle particles): the idle particles turn with the actor (its placed rotation, and
  when its code turns it): their start offsets, velocities and accelerations, not the global ones. Dying / collect
  particles are launched unturned.
- **Sound**: a game sound looping while it is there.
- **Sync** (Basic, Crate, Collectable): placed ones get a **Sync** setting: the idle animation's speed (1: as made)
  and phase (0-1: where it starts, to play copies in or out of step).

**Dying** (**Collected** for a collectable): an **Animation** played once, **Particles** and a **Sound**. Basic actor:
when a collision **Breaks the actor** (or on `'explode`); Crate: when it breaks (before the game's break
particles / sound); Collectable: when collected (then hidden); Rigid body: like the Basic actor.
Dying particles are a one-shot effect: a group of this .blend uses its **Duration** and **Linger** (see
[Particles](particles.md#part-group)).

### Exploder Joints

Not for a Rope bridge or Water (their code has no explode). Tick the panel's header to use it. Bones with `_explode` in their name (`arm_explode`, `lid_explode.001` …) fly
apart when the actor explodes, using the game's joint-exploder. **N bone(s) found** is a fold (closed by default)
listing them all, each with a select button: the actor's armature (the active variant's) becomes the active object, in
Edit Mode, with only that bone selected. The fold works with the header unticked too.

![Exploder Joints](images/ca-exploder.png)

| Setting | What it does |
|---|---|
| **Pieces last (s)** | How long the pieces fly before disappearing (default 2). |
| **Explode on death** | Basic, Crate, Collectable, Rigid body: it explodes when destroyed / collected. |

The actor's code gets `(<name>-explode)` to call from your own code (see [Hooks](#hooks-for-your-own-code)). A
Basic actor or a Rigid body also explodes and disappears on the `'explode` event. A Nav enemy doesn't explode on
death (it plays its die animation). Export again after adding `_explode` bones.

### Code

Every template but Art group, Camera animation and Cell animation has code. **Settings › Advanced settings › Code** picks where it
goes:

| Code | What it does |
|---|---|
| **In the level's -obs** (default) | Written into the [-obs.gc](glossary.md) of each level that places it, at the level's build. |
| **Own file, in the levels that place it** | Its own file `lt-ca-<name>.gc`, loaded with each level that places it (like the game's enemies): one definition, only in those levels. |
| **Own file, always loaded** | Its own file `lt-ca-<name>.gc` in GAME.CGO, written when you export it: one definition however many levels place it. Export it again after changing its settings. |

A custom actor placed in more than one level should use **Own file, always loaded**: with the code in each level,
when one level unloads next to the other its actors can crash (a grey check says so).

The box at the bottom of the template panel:
- **Code: generated at each level build**: the add-on writes the code from the panels' settings.
- **Edit Code (make it my own)**: makes a text `<name>.gc` from the generated code and opens it in a Text Editor (if
  one is open). From then on the level uses that text, so your edits stay, and the settings no longer change its
  code.
- The folder button (**Link a Code File**): uses a `.gc` file on disk as its code (opened as a text linked to the
  file; reload it in the Text Editor after editing the file elsewhere). **Or a text** picks any text of the .blend.
- With its own code: **Code** (the text), its file (or **In this .blend (no file)**), **Open**, **Link a File**, and
  **Use Generated Code** (asks first; the text stays in the .blend, unused).

### Build Settings

**Bone index fix** (see [What the model needs](#what-the-model-needs)) and **Apply modifiers** (on by default: the
models export with their modifiers applied; the Armature modifier stays the skinning). They apply to every custom
actor of the .blend.

### Light Baking

Bakes light into the custom actors' models: the bake becomes the model's colour, exported with it (export the actor
again after baking). It works like the level's [Light Baking](lighting.md#light-baking), with its own settings
(shared by every custom actor of the .blend).

| Control | What it does |
|---|---|
| **Use scene lights / world** | Off (default): only ambient occlusion. In game the mood lights the actor; the bake adds the shading of its corners and creases. On: bakes the scene's lights and world (and emissive materials), like the level's bake. |
| **Select Actor's Models** / **All Actors' Models** | Selects the model meshes of the active custom actor / of every custom actor (hidden and unselectable ones are skipped). |
| **Bake N Model Mesh(es)** | Bakes the selected meshes that are custom actors' models (other selected objects are left out). |
| **Bake options** | The level's [Bake options](lighting.md#bake-options), with their own values and their own light curve: no Color Depth and no time of day (one `BakedLight` layer). **Sample Count** is the same setting as the level's. |

**Apply effects** here runs the models' [Effects After Bake](lighting.md#effects-after-bake): a custom actor's mesh
uses this one, not the level's (its Effects After Bake panel says **OpenGOAL Actors > Light Baking > Apply effects is
off** when it is off).

## Templates

The template is the game type a custom actor's code is a child of, and what a placed one's settings in **Object
Settings** are. Each template's panel ends with the code box.

| Template | Game parent | Placed, it gets |
|---|---|---|
| **Art group** | none (no code) | the custom actors' common settings (game task, path, nav-mesh, volume) |
| **Basic actor** | process-drawable | the same, and **Sync** when ticked |
| **Platform** | `plat` (`plat-eco` with blue eco) | the Floating Platform's **Path**, **Sync**, **Options** (Eco Platform settings with blue eco) |
| **Nav enemy** | `nav-enemy` (`junglefish` when swimming) | NavMesh, Nav Behaviour, Drop, Path (and **Water height** when swimming) |
| **Button** | `basebutton` | the button settings (timeout, notify actor, chain) |
| **Crate** | `crate` | the **Crate** settings |
| **Door** | `eco-door` | the **Eco Door** settings (one-way, auto-close, lock by a button, starts open) |
| **Collectable** | its own | the common settings, **Sync** when ticked |
| **Rigid body** | `rigid-body-platform` | the common settings, a `water-actor` link when it floats on water |
| **Rope bridge** | `ropebridge` | the common settings |
| **Water** | `water-vol` | **Water Settings** (its own depths, floor and electric options), a volume link |
| **Camera animation** | — | not placed: played by cameras (below) |
| **Cell animation** | — | not placed: played by the actors that give a cell, or a **Cell animation** actor (see [Cell animations](#cell-animations)) |

### Art group

Only the art group: model, skeleton, animations, no code. Placed in a level, the game shows it playing its first
exported animation. Use it for scenery that moves, or as the art of your own GOAL type.

1. **+**, a name, **Art group**.
2. Put the meshes and armature in `<name>.Model`, pick the **Armature**, add the animations as NLA tracks.
3. **Export This**, then place it (Spawn Objects › Custom Types) and build the level.

### Basic actor

An actor with code: it loops its idle animation, has the Collision panel's collision with its reactions, and can
play one animation when triggered.

| Setting | What it does |
|---|---|
| **On 'trigger** | An animation played once when another actor sends it `'trigger` (a button's notify list …), then back to the idle (empty: none). Touch / attack collisions set to **Plays 'trigger anim** play it too. |

Things it can do: a solid prop, a moving block that carries Jak (**Solid, carries Jak** on a collision following an
animated bone), a hazard (**Hurts Jak** / **Deadly**), something to break (**Breaks the actor**, with a Dying
animation, particles, sound or an explosion).

1. Model it, rig it, add an idle animation (and one to play on `'trigger`).
2. **Collision**: add a sphere or tick **Collision meshes**, set **Acts as** / **Touched** / **Attacked**.
3. **Export This**, place it, link a button's notify list to it if it should react to one, build.

### Platform

A floating platform (a child of the game's `plat`) with your model and collision. Jak rides all its collision, and
it bobs when landed on. Placed, it has the Floating Platform's **Path**, **Sync** and **Options** (see
[Paths & platforms](paths-and-platforms.md)); without a path it stays put. It plays its idle animation.

| Setting | What it does |
|---|---|
| **Eco particles** | The Floating Platform's blue eco particles under it (Idle particles replace them). |
| **Activated by blue eco** | Still until Jak touches it with blue eco (or comes within its notice distance with it), then it follows its path (a child of `plat-eco`). Placed: the Eco Platform settings (notice distance, linked platforms). |

1. Model the platform, add collision (a mesh or spheres): it needs some.
2. **Export This**, place it, give it a path (and sync), build.

### Nav enemy

An enemy (a child of the game's `nav-enemy`, like the babak): it walks its nav mesh, notices and chases Jak, bites
him, and dies when attacked. Its animations are picked by role.

| Setting | What it does |
|---|---|
| **Kind** | **Walking** (walks its nav mesh, like the babak), **Floating** (flies over its nav mesh, bobbing, and climbs / dives after Jak, like the puffer), **Swimming** (swims below the water surface over its nav mesh, like the jungle fish). |
| **Lowest (m)** / **Highest (m)** / **Bob (m)** | Floating: how far below / above its placed height it goes after Jak, and how far it bobs while not chasing. It stays within **Highest** + 2 m of its nav mesh. |
| **Depth (m)** | Swimming: how far below the water surface it swims. Placed: its **Water height** is the surface; the nav mesh must be within 10 m. |
| **Walk speed (m/s)** / **Run speed (m/s)** | 3 / 6. |
| **Notice distance (m)** | It notices Jak this close, in view (30). |
| **Proximity notice (m)** | It notices Jak this close, even behind it (20). |
| **Stop chase distance (m)** | 40. |
| **Nav radius (m)** | Its size on the nav mesh: how close it gets to walls and others (1.5). |
| **Head bone** | A bone that turns toward Jak: its Z axis (the bone's local Z in Blender) points at him, its Y axis stays up. Empty: none. |
| **Can jump** | Walking: it jumps over gaps / up ledges of its nav mesh (needs jump and jump-land animations). |

**Animations** (box): one row per role: **idle**, **walk**, **notice**, **run**, **die**, **turn**, **victory**,
**taunt**, and **jump** / **jump-land** with Can jump. Leave a role empty to use a track named like it (`walk`, or
`<anything>-walk`). A missing role plays another one instead (run → walk, notice → idle …), with a grey check.

**Sounds** (box): a game sound per role, played when that role's animation starts. **Copy from Existing** takes a
game enemy's sounds (it says which sound bank they need: a sound only plays if the level loads its bank, see
[Audio](audio.md)).

Collision: spheres or meshes are its body; Jak's attacks kill it. Ones set to **Hurts Jak** are its bite.

1. Model and rig it; add tracks named `idle`, `walk`, `notice`, `run`, `die` (and the others you want).
2. **Collision**: spheres on its body bones, one with **Hurts Jak** for its bite.
3. **Export This** and place it. A placed one needs a **nav mesh** and a **path** (its patrol points) like the
   game's nav enemies; without a path the game crashes. See [Enemies & nav-meshes](enemies-and-navmesh.md).

### Button

A button (a child of the game's `basebutton`). Pressed, it plays its pressing animation, then notifies.

**Pressed by** (any of them presses it; another actor's `'trigger` always does). Two rows of toggles, **Flop |
Punch | Uppercut | Spin** and **Touch | Yellow eco | Nav enemy**, then **Red eco** and **Flut Flut**, each a
checkbox with its own toggles:

![Button panel](images/ca-button.png)

| Setting | What presses it |
|---|---|
| **Flop** | Jak's ground pound (on by default, like the game's buttons). |
| **Punch** | Jak's punch: a button on a wall. |
| **Uppercut** | Jak's uppercut: a button on a ceiling. |
| **Spin** | Jak's spin kick, on the ground or in the air. |
| **Touch** | Jak walking onto it. |
| **Yellow eco** | A yellow eco shot: a button pressed from a distance. |
| **Nav enemy** | A nav enemy walking onto it: one within **Nav enemy distance** (default 1.5 m) of its position (sideways, up to 2 m above or below). |
| **Red eco** + **Flop / Punch / Uppercut / Spin** | The picked attacks press it only while Jak has red eco. Red eco + Flop: only a flop with red eco presses it (turn the plain **Flop** off, else any flop does). |
| **Flut Flut** + **Touch / Air attack / Running attack** | Jak on the Flut Flut, the ways picked: **Touch** (walking onto it; on by default, so buttons made before keep working the same), **Air attack** (the Flut Flut's dive and its landing), **Running attack**. |

Then three boxes, each with an animation, particles and a sound (the same pickers as the
[Idle & Death](#idle--death) panel's):

| Box | Animation | Particles | Sound |
|---|---|---|---|
| **Idle (up)** | Looped while it is up (empty: it stays at the pressing animation's first frame). | Spawned while it is up. | Looping while it is up. |
| **Pressing** | The press animation: up at its first frame, down at its last (empty: the first exported one). Played back to go up again. **Press speed**: the speed it plays at (the game's buttons: 2). | Once, when it is pressed (a one-shot effect: a group of this .blend uses its **Duration** and **Linger**). | Played when it goes down or back up (default: the game's `silo-button`; none: silent). |
| **Pressed (down)** | Looped while it is down (empty: it stays at the pressing animation's last frame). | Spawned while it is down. | Looping while it is down. |

It needs collision (what Jak stands on / hits) and a pressing animation. Placed, it has the button settings: its
timeout (it goes back up after it), the actor it notifies and its chain.

> With **Nav enemy**, set **Nav sphere** to **None** (Collision panel): a button placed with a nav mesh link
> otherwise makes the nav enemies walk around it, never onto it.

### Crate

A crate (a child of the game's `crate`) with your model and collision. Breaking, bouncing, pickups and the dark eco
explosion are the game's.

| Setting | What it does |
|---|---|
| **Type** | What breaks it: wood (any attack), iron (flop, uppercut …), steel (yellow eco / explosions), dark eco (explodes, hurts Jak). |
| **Contents** / **Amount** | Its pickups. |
| **Custom contents** | A **Collectable** custom actor it releases when broken, instead of its contents. Released ones are gone once collected; their game task is the crate's. Both need matching **Code** places (both in the level's -obs, or both in own files; an always-loaded crate needs an always-loaded collectable). |

These are the defaults of a placed one: then change them in its **Crate** settings (Actor Settings). Power cell and
scout fly crates aren't set up like the game's (a grey check): use a vanilla crate for those.

### Door

A door (a child of the game's `eco-door`). Its open animation goes from closed (first frame) to open (last frame).

| Setting | What it does |
|---|---|
| **Open** | The open animation (empty: the first exported one). |
| **Opens with** | **Blue eco** (on: Jak comes close with blue eco) and / or **Proximity** (Jak comes close). |
| **On 'trigger** | **Opens it** (`'trigger` opens, `'untrigger` closes, like the iris doors) or **Toggles the lock** (like the game's eco-door). |
| **Open distance (m)** / **Close distance (m)** | 8 / 12. Close distance: with the placed **auto-close**, it closes once Jak is this far. |
| **Close after (s)** | Closes this long after opening (0: it doesn't). |
| **Hide when open** | Hidden once fully open, like the game's doors (on). Off: it stays drawn open. |
| **Remember open** | Once opened, it opens again when Jak comes close (saved with the game). Not used with **Close after**. |
| **No collision** | No collision while open, like the game's doors (on). Off: it stays solid. |
| **Speed** | Speed of the open animation. |
| **Open** / **Close** / **Lock** / **Unlock** sounds | Game sounds (Lock / Unlock default to the game's door sounds). |

Nav enemies go through it while it's open. Placed, it has the Eco Door settings: one-way, auto-close, lock by a
button, starts open.

### Collectable

An item collected on touch or attack (or pulled in by blue eco), that gives a game pickup, triggers an actor or
counts itself.

| Setting | What it does |
|---|---|
| **Respawn** | **Entity reload** (back when Jak respawns / the level reloads), **Saved** (never again on this save file, like orbs; default), **Eco runs out** (back once Jak's eco of the kind it gives runs out), **Timer** (back after the seconds next to it; a placed one's `respawn-time` lump overrides it), **Stay** (never disappears, like an eco vent). |
| **Gives** / amount | Nothing, Precursor orbs, yellow / red / blue / green eco, a green eco pill, or a **Scout fly** / **Power cell** (spawned: the placed one's game task). |
| **Send 'trigger to its alt-actor** | Collecting it sends `'trigger` to the placed one's `alt-actor` link. |
| **Count it (new collectable)** | `*<name>-count*` counts the collected ones for your own code (saved with the game when it respawns **Saved**, else for the session). |
| **Collected by** | **Touch** (touching or attacking it) or **Attack** (only an attack). |
| **Pulled by blue eco** | With blue eco, Jak pulls it in from 8 m. |
| **Pickup radius (m)** | Without collision spheres / meshes: a sphere this size. |

Its collision can be solid (Jak stands on it, touching still collects it). Animations, particles and sounds are in
the **Idle & Death** panel (its **Collected** box).

### Rigid body

A physics platform (a child of the game's `rigid-body-platform`, like the pontoons): it floats on water or in
mid-air, tilts and sinks under Jak, and is pushed by flops and bonks. It doesn't rest on the ground (the game's rigid
bodies don't collide with it).

| Setting | What it does |
|---|---|
| **Floats** | **Its placed height** (on water placed at the surface, or in mid-air) or **Ocean / water actor** (the level's ocean, Y = 0 without one, or a linked Water Anim or [Water](#water) custom actor: the placed one's `water-actor` link). |
| **Surface offset (m)** | Raises the surface it floats on (1.5 rests it at its placed height). |
| **Wave (m)** | Its placed height: the surface waves up and down this much (the tar platforms). |
| **Stays in place** | A spring pulls it back to its placed position (it only tilts / bobs). Off: it drifts when pushed. |
| **Control points** / **Ring radius (m)** / **Ring height (m)** | Points in a ring around it where the surface holds it up. |
| **Push sound** | Played when Jak pushes it. |
| **Constants** | Every value of the game's rigid-body-platform-constants (drag, buoyancy, gravity, Jak's weight, damping, mass …). |

Collision works like a Basic actor's (stand on it, **Hurts Jak**, **Deadly**, **Breaks the actor**); there is no
`'trigger` animation.

### Rope bridge

A rope bridge (a child of the game's `ropebridge`): planks on bones that sag and swing under Jak. The game moves the
plank bones itself, so animations don't move them.

| Setting | What it does |
|---|---|
| **Planks** | Number of planks (2-35, the game's limit). |
| **Plank length (m)** | Each plank's length along the bridge (the game's: 2 m). The panel shows the bridge's length. |
| **Width (m)** | Width of the placeholder planks. |
| **Add holes** | One button per plank: unpress one to leave it out (no plank, no collision there), like the game's bridges. |
| **Make Bridge Rig** | Builds the rig (below). |
| **Sag (m)** | How far its middle hangs below its ends at rest. |
| **Tuning** | The game's ropebridge values (gravity, spring, friction, Jak's weight and reach, bonks). |

**Make Bridge Rig** makes, at the 3D cursor: an armature with a root bone, `bridge_a_start`, one `bridge_pNN` bone
per plank and `bridge_z_end` (the game uses the bones by their order); a placeholder mesh of planks, ropes and posts
skinned to it; and the plank collision mesh on `bridge_p01`, used by every plank. It sets **Export origin** to the
armature and ticks **Collision meshes**. If the actor already has a rig, it asks first: the old armature and meshes
stay in the file but leave the actor's collections.

1. Set **Planks**, **Plank length**, **Width** and any holes, then **Make Bridge Rig**.
2. Replace the placeholder with your own model: each plank weighted to its `bridge_pNN` bone; ropes weighted between
   two planks bend.
3. **Export This** and place it: the placed empty is the bridge's middle, and it runs along its -Y.

Changed the planks or their length? **Make Bridge Rig** again.

### Water

A body of liquid with moving waves (a child of the game's `water-vol`): water, mud, tar, lava, dark eco or electric
water. Its model is a plane skinned to a grid of bones that the generated code moves up and down every frame, like
the game's ripples. Jak wades and swims at the waves' height, and floaters linked to it (a Rigid body set to **Ocean
/ water actor**, the game's ogre steps …) bob with the same waves. It has no Collision, Idle & Death, Exploder
Joints or variants.

![Water panel](images/ca-water.png)

**Liquid** (picking one sets its waves, depths, fade and default material):

| Liquid | In game |
|---|---|
| **Water** | Wade and swim, splashes; drowning below the surface. See-through. |
| **Mud** | Wade only, slows Jak (Misty's mud): put ground within the wade depth under it. |
| **Tar** | Wade only, hurts Jak when he touches it (like Boggy Swamp's tar). |
| **Lava** | Instant death on touching it. |
| **Dark eco** | Instant death on touching it; its waves pulse (the game's dark eco pools). |
| **Electric water** | Water that shocks Jak while it is on (Lost Precursor City's): it changes colour, sparks and buzzes while on (see [Electric water](#electric-water)). See-through. |

**Plane** (a fold; it closes once the plane is made):

| Setting | What it does |
|---|---|
| **Size X (m)** / **Size Y (m)** | The plane's size (30 × 30). |
| **Mesh resolution (m)** | The plane's cell size (2: the game's water meshes). Finer is smoother, not more detailed: the bones move it. |
| **Wave resolution (m)** | The spacing of the wave bones (3). Wave details need about 2 spacings. Made coarser when the grid would pass the bone limit (about 100). |
| **Reflection** | Water, dark eco, electric water: how much it reflects (water 0.55, dark eco 0.6). In game it is also the surface's opacity (about half of it): lower water is clearer and less shiny; dark eco stays opaque. |
| **Generate Water Plane** | Makes the plane, its wave rig (a `root` bone and the bone grid) and the weights, adds the rig's `idle` track and sets **Export origin** to the armature. Your material stays. If you edited the plane, it asks: **Replace it** (a new grid) or **Keep my mesh** (only the rig and weights again, over your mesh's bounds). |

The panel shows the plane's vertices and wave bones. Delete faces you don't need in Edit Mode (the bones stay).
The material is the liquid's default; change it freely. Its textures are the game's (when the game was decompiled
with textures), else the add-on's `textures/water` files (see the README.txt there), else generated. The
reflecting liquids use a Metallic texture (its blue: how much it reflects) and a Specular Tint texture (an
environment map). Water and electric water have an alpha blended material and are drawn in the water bucket (see
[Render bucket](#render-bucket)); the others are opaque.

**Jak in it**:

| Setting | What it does |
|---|---|
| **Wade depth (m)** | Jak wades this deep (0: no wading). |
| **Swim depth (m)** | Jak swims this deep under the surface (0: no swimming). Default 1.5. |
| **Volume depth (m)** | The water volume reaches this far below the surface (its top is the surface): Jak is in the water while his feet are inside it. Default 10. A `VOL_` mesh linked to a placed one replaces it. |
| **Floor for diving** | On (default): a diving Jak stops on a flat floor **Floor depth** under the placed water's height (the waves don't move it). Off: no floor: he dives out through the volume's bottom and falls (put ground or a death plane under it). |
| **Floor depth (m)** | How deep that floor is. Unset, it is **Volume depth** - 0.5 m and follows it; once set, the arrow next to it sets it back to automatic. Keep it inside the volume (a warning says when it is deeper). |

Defaults per liquid: water and electric water wade 0.5 / swim 1.5; mud and tar wade 0.5, no swimming; lava and
dark eco swim 1.5.

**Wave settings** (a fold; the arrow, **Reset Waves**, puts back the liquid's waves, depths and fade):

| Setting | What it does |
|---|---|
| **Global scale (m)** | The waves' height: their sum (at most 127) × this / 128. |
| **Wave grid (m)** | The game's ripple grid: the waves' X / Z div and speed count in these cells (the game's water: 2 m). |
| **Waves** | How many waves (0-4). Each row: its **Height** (0-127), **X** / **Z** div (waves across 16 cells of the grid: direction and length), and with **Random** its speed. A grey line under each says its length, height and speed. |
| **Wave direction** | **Random** (the game's way: each wave its own direction), **Angle** (all one way: **Direction**, **Speed (m/s)**, **Spread**: each wave a little off the main direction so they cross), **Center in** / **Center out** (rings travelling toward / away from **Center**, an empty: **Add Center** makes one; **Speed (m/s)**, **Irregularity**: the rings less perfect). |
| **Pushes Jak** | Pushes Jak along the waves while he is in it (1: the waves' speed, 0: none). None until he wades, growing from Wade to Swim depth, full when swimming. |
| **Fade start (m)** / **Fade end (m)** | The waves fade from this camera distance to nothing at the end one (100 / 150 m), and stop being computed. |
| **Pulse** | The waves swell and calm (× 1 to 2, about 22 s), like the game's dark eco pools. On for dark eco. |

The fold ends with **Highest**: how high the waves get.

1. **+**, a name, **Water**; pick the **Liquid**.
2. Set the size and resolutions, **Generate Water Plane**.
3. **Export This**, place it at the height of the surface and build. For a floater, link the water to it (its
   `water-actor`).

**Placed** (Actor Settings › **Water Settings**): **Wade depth**, **Swim depth** and **Floor depth** are the
template's (greyed) until you click the pencil to give this one its own value; the arrow goes back to the
template's. Its volume is the plane's area, **Volume depth** deep, unless a `VOL_` mesh is linked to it (its
**Volume** panel). Liquid, waves and Volume depth are the template's. A scaled placed water gets a yellow warning:
the waves Jak and floaters feel and the automatic volume stay at the template's size, so make the plane the size you
want (or link a `VOL_` mesh).

#### Electric water

The **Electric water** fold (under Plane) for the liquid **Electric water**. It shocks Jak while on (the game's
drowning hit: it hurts; at the last hit point he drowns).

![Electric water](images/ca-electric.png)

| Setting | What it does |
|---|---|
| **Always on** / **On / off times** | How it turns on (default On / off times). |
| **On time (s)** / **Off time (s)** | How long it stays on, then off (5 / 5; Lost Precursor City: 2.5 / 2.5). Off time 0: always on. |
| **Offset (s)** | Its cycle starts this much later. Waters with the same times and offset switch together; give another an offset to alternate. |
| **On colour** / **Glow** | The colour it turns into while on, and how much of it is added as glow. |
| **Switch time (s)** | The colour fades in / out over this (1/8 s); it shocks once fully on, and stops at once when off. |
| **Sparks** / **Sparks a second** | A particle group launched over the surface while on (default: Lost Precursor City's sparks, copied into the level), and how many a second per 100 m² (12). |
| **Sounds**: **Turn on** / **While on** / **Turn off** | Played when it turns on (`water-on`), looped while on at the surface point nearest the camera (`water-loop`), played when it turns off (`water-off`); none: silent. |
| **Drive a light slot** | A palette slot it lights with its on / off (faded over its Switch time), for a mood's **Triggered slot** effect on that slot (see [Moods](moods.md)). |

A placed electric water (Water Settings › **Electric water**) can have its own value of each of these. Its **Mood
link** is one way or the other, not both: **Follow a mood slot** (the level mood's slot turns the water on: on while
the slot is stronger than **Mood threshold**, 0.5; light an area with the same effect, Flicker, Pulse …) or **Drive
a light slot** (the water lights the slot). To light an area in step with a timed one, give the level's mood
function a **Timed switch** effect with the same times and offset (see [Moods](moods.md#effects)).

Warnings (the panels, Level › Settings › Visuals, the export log): a driven slot with no Triggered slot effect in
the level's mood function (nothing lights up), and a slot driven differently by several electric waters, Light
switches or Cave Crystals (in game the one nearest the camera wins).

### Camera animation

A camera shot of your own: an art group with a bone named `camera`, whose animations are the shots. It is played by
a **Camera animation** actor or an actor's camera choice (see [Cameras](cameras.md#pov-cameras-animated-camera-shots)),
from that actor's position.

| Button | What it does |
|---|---|
| **Make Camera Rig** | An armature `<name>-rig` at the 3D cursor with a still `root` bone and a `camera` bone under it, and a Blender camera `<name>-view` (in `<name>.Camera`, not exported) that follows the bone, its FOV driven by the bone's X scale. **Repair Camera Rig** puts back what is missing. |
| **Look Through** | Makes the rig's camera the scene camera and looks through it. |
| **Set FOV** | Sets the shot's horizontal field of view at this frame (the camera bone's X scale, which the game reads as the FOV), with **Insert keyframe** (on). The panel shows the FOV at the current frame. |

1. **+**, a name, **Camera animation**, then **Make Camera Rig**.
2. Animate the `camera` bone (the view looks down the bone's -Z, as the rig camera shows); **Set FOV** for zooms.
   Each NLA track is a shot.
3. **Export This**. The shot plays relative to the armature's origin, placed at the playing actor.
4. In a **Camera animation** actor (or an actor's camera choice), pick `<name>` in the Camera list (shown as
   `<name> (custom actor)`) and the shot. A level that plays it loads it for you.

No mesh is needed. The `camera` bone needs a parent bone: the game reads no FOV on the first bone (a red check;
**Repair Camera Rig** adds the root).

### Cell animations

A power cell animation of your own (the **Cell animation** template): the cell flying out of the actor that gives
it, like the game's race ring or happy plant cells. Only the cell and, if you want, the camera move: Jak and other
actors don't, and it has no meshes of its own (the game draws its own power cell). The cell's shell has one value to
key, **Open / close**. The animation plays from the giving actor's position and rotation, or at a placed **Cell
animation** actor; at the end the cell stays where it landed (collectable) or is given to Jak. It has no Collision,
Idle & Death, Exploder Joints, code or variants.

**Cell Animation** panel:

| Button | What it does |
|---|---|
| **Make Cell Rig** | The actor's one rig (its armature, `<name>-rig` at the 3D cursor when it has none): a still `root` bone and the power cell's own skeleton at the game's rest pose (`prejoint`, `main`, `piece1`-`piece4`, `orbit`, `orbitEND`, `cell-camera`), the **Open / close** value with its drivers, and a rough cell `<name>-cell-proxy` in `<name>.Cell` to see it move (Blender only, not exported). Other bones are removed (neither art group would have them). **Repair Cell Rig** once made: puts the bones back at their rest pose. |
| **Add Camera (Make Camera Rig)** | Adds the shot: a `camera` bone under `root` and a Blender camera `<name>-view` following it, as in the [Camera animation](#camera-animation) rig (its FOV is the bone's X scale). Without it the game's camera stays. **Repair Camera Rig** once added. |
| **Open / close** + key | The shell: 0 closed, 1 open (the 4 shell pieces slide away from the centre; type more than 1, up to 10, to open it further). The key button (**Key Open / Close**) sets it and keys it at this frame, in the rig's active action or the track you are editing. |

**The rig's bones**: animate `main` (the cell: move and turn it), the **Open / close** value and the `camera` bone,
in Pose Mode. Leave `root`, `prejoint`, the pieces, `orbit` and `cell-camera` as they are. Each NLA track of the rig
is one animation (the [Animations](#animations) panel), 2 frames long at least.

1. **+**, a name, **Cell animation**, then **Make Cell Rig** (and **Add Camera** for a shot).
2. Animate `main` from the cell's start (the rig's origin is the giving actor) to where it should land; key **Open /
   close** to open the shell on the way and close it again before the end. Push each action to an NLA track.
3. **Export This**.
4. In an actor's **Cell animation** choice (below), pick `<name>: <track>`, build the level.

**Export**: the one rig becomes two art groups, both built by GOALC:
- `<name>.glb` (`<name>-ag.go`): `root` and the `camera` bone only, the animations `<name>-<name>-<track>`.
- `<name>-cell.glb` (`<name>-cell-ag.go`, built with `:master-art-group "fuel-cell"`): the power cell's bones, the
  animations `fuel-cell-<name>-<track>` with the **Open / close** baked into the pieces. In game they are linked into
  the power cell's art group while one plays.

The export also measures where each animation leaves the cell (`main` at its last frame): an earned cell that wasn't
collected comes back there when the level reloads. The level build writes the skeleton groups of the cell animations
the project's levels play into `lt-cell-groups.gc` (GAME.CGO), and a level that plays one loads its two art groups.

**How actors play it**:
- **Actors that give a cell** have a **Cell animation** field: the **Race Ring** (**Cell animation (last ring)**:
  the purple / blue rings animations, None, **Custom cell animation (a Cell animation custom actor)** or **Cell
  animation actor (linked: plays with this task's cell)**), the **Seagull Avalanche Rock**, the **Flut Flut Egg**
  (with Spill cell) and the **Race Start (custom course)** (Direct cell reward): **Default** (the actor's own way),
  **Custom cell animation (a Cell animation custom actor)** or **Cell animation actor (linked: plays with this task's
  cell)**.
- **Custom**: a **Custom cell animation** box: **Animation:** **Pick…** lists every `<actor>: <animation>` of this
  scene's Cell animation actors, then **Give it to Jak** (off: the cell stays where it lands). It plays from the
  actor (its position and rotation). On a race ring, **Turn with the last ring** (on) points the animation's front
  (Blender -Y) the way Jak goes through the last ring, plus **Cell animation rotation (deg)** (an extra turn around
  the up axis; off: that turn only).
- **Purple / blue rings animations** (race ring): they play from the last ring. **Cell animation rotation (deg)** turns
  the whole animation (the cell's flight and the camera) around the up axis. **Turn with the last ring** (off by
  default here) also turns it with the way Jak goes through the last ring, measured from the game's Precursor Basin
  rings: a last ring reached the same way as there plays it as in the game. Off and 0: as in the game.
- **Cell animation actor**: the actor's **Cell animation actor** link: that placed actor plays its own animation where
  it is, with the giving actor's cell (for example at the finish of a race).
- The **Cell animation** actor (Spawn Objects, **Pickups**) is placed in a level. Its settings: **Cell animation**
  (the same box), **Starts** (**Jak enters its volume**: a linked volume, its Volume panel; **Jak comes within a
  distance**: **Distance (m)**, 10; **Only when another actor triggers it**: `'trigger`, or a giving actor's link),
  **Delay (s)** (between being started and the animation), and its **game task** (the cell it gives when it starts
  by itself). Its rotation turns the animation.

While it plays, Jak is held and the rig's `camera` is the view (a Cell animation actor first waits for talking and
loading to end, and for Jak not being hit). Errors in
the box: **No Cell animation actor '…' in this scene**, **'…' has no exported animation '…'**; **Export the custom
actor: the cell's end place (reloads) isn't known** when it wasn't exported since. The box says which art groups the
level loads.

Limits: only the cell and the camera move (no Jak, no other meshes: the `<name>.Cell` meshes are only for Blender);
the shell only opens / closes (all 4 pieces together, no free posing). A track that ends with the shell open gets a
grey check (the cell closes at once when it lands); one that doesn't key `main` leaves the cell at the actor. A Cell
animation actor already playing doesn't take a second cell: the other actor gives its cell its own way. The game
plays at most 16 cell animations at once.

## Variants

One custom actor with several models: the same code, settings and etype, but each variant its own model, collision
and armature (its own art group, `<name>-<variant>-ag`). For every template with code but Water (Art group,
Camera animation and Cell animation have none).

1. Tick **Settings › Use variants**, then **Add Variant**: it asks for a name (`v1`, `v2` … by default) and makes
   the variant's own Model / Collision collections under the actor's. The first variant takes the meshes already in
   the actor's Model / Collision collections and its armature.
2. Each variant is a fold with its **Name**, **Model**, **Collision** and **Armature**. The dot picks the active
   variant: the one the Collision panel, the bounds and **Place in Level** show. **X** removes it from the list (its
   collections stay; placed ones using it fall back to the first variant). The first is the **default**.
3. **Export This** exports every variant (a model file and build line each).

![Variants](images/ca-variants.png)

Rules and warnings:
- A variant's name must start with a letter (a name of digits, or starting with a digit, is a red check: it breaks
  the generated code), and be unique. `<name>-<variant>` must not be a game name or another custom actor's.
- **Animations**: the list is the first variant's armature's tracks; the other variants need the same animation
  names in the same order. The code knows each animation by its number, so a variant whose animations differ gets a
  grey warning saying which of its animations plays in place of which (or is never played).
- Variants with different collision mesh counts or different skeletons (with Exploder joints or a head bone) get
  grey warnings; objects of the Model / Collision collections in no variant's collection aren't exported.

**Placed**: a placed one has a **Variant** setting (Actor Settings; also in Spawn Objects before spawning), written
as its `'variant` lump. None or an unknown name: the first variant. Changing it resizes the placed empty to the new
variant's model (unless you set the empty's size by hand) and, with preview models on, shows its model. A level only loads the art groups of the
variants it places. In your own code, `(<name>-variant proc)` returns a placed one's variant (a symbol).

## Placing them in a level

The .blend's named custom actors (not camera or cell animations) are in **Spawn Objects › Custom Types**, after **Custom
type**, by name, with their template's icon. Pick one and **Spawn** (or **Settings › Place in Level**): it is placed
in the active level at the 3D cursor as `ACTOR_<name>_<n>`. An actor with variants shows a **Variant** list to pick
from first. Export it before building the level.

- It shows a preview: the Model collection's meshes, at the export origin, updated as you edit the model.
- Its **Object Settings** are those of its template's game parent (see [Templates](#templates)): a platform's path
  and sync, a nav enemy's nav mesh, a crate's contents (copied from the template when placed) …
- Build the level as usual. A level placing a custom actor that was never exported stops with **Custom actor(s) …
  not exported yet: OpenGOAL Actors tab > Export**. One exported before but changed since builds with the old
  export: export it again.

## Hooks for your own code

The generated code has names you can use from your own GOAL code (a code block, see
[Edited actors & GOAL code](edited-actors-and-goal-code.md#goal-code-blocks), or the actor's own code):

| Name | What it is |
|---|---|
| `<name>` | The actor's type. |
| `*<name>-sg*` | Its skeleton group (the art group's model and skeleton). |
| `(<name>-explode)` | With Exploder Joints: makes it explode (its `_explode` bones fly apart, the actor is hidden). A behavior: call it from the actor's own process. |
| `*<name>-count*` | Collectable with **Count it**: how many have been collected. |
| `(<name>-init-by-other pos task)` | Collectable: starts one with no entity at `pos` (what a crate's **Custom contents** uses). |
| `(<name>-variant proc)` | With [variants](#variants): the placed actor's variant (a symbol; none / unknown: the first). |

Events the generated code answers: `'trigger` (Basic actor: plays its **On 'trigger** animation; Button: presses it;
Door: opens it or toggles the lock), `'untrigger` (Door: closes it), `'explode` (Basic actor, Rigid body: explodes
and disappears, with Exploder Joints).

## Checks and troubleshooting

The checks show in **Settings**. Red ones stop the export.

| Check | Fix |
|---|---|
| **needs a name** / **the name can't start with a digit** | Give it a name starting with a letter. |
| **the game already has '…'** / **'…' makes names the game already uses** | The name clashes with a game art group, actor type or function: pick another name. |
| **another custom actor is also named '…'** / **another .blend of the project has a custom actor '…'** | Two custom actors would write the same files: rename one. |
| **no mesh in its Model collection** | Put the model's meshes in `<name>.Model`. |
| **N bones: the game allows about 100** | Use fewer bones. |
| **N mesh(es) not skinned to the armature** | Add an Armature modifier using the actor's armature to each mesh. |
| **N vertex(es) without a bone weight** | Weight every vertex to a bone (Weight Paint, or Ctrl+P › With Automatic Weights). |
| **'…' itself is animated: only bones may be** | Remove the object's own keys (location / rotation / scale of the armature or mesh object). |
| **Main sphere is Manual but there is no main sphere** | **Collision › Add the Main Sphere**, or set it back to Auto. |
| **Collision meshes: its Collision collection has no mesh** | Add a mesh to `<name>.Collision`, or untick **Collision meshes**. |
| **collision '…' follows bone '…', which the armature doesn't have** | Pick another bone in its **Follows**. |
| **collision '…' may have more than 255 vertices** | Simplify the collision mesh. |
| **a … needs collision** (platform, nav enemy, button, crate, door, rigid body) | Add a sphere or a collision mesh. A button's: what Jak stands on / hits to press it. |
| **a button needs a press animation** / **a door needs an open animation** | Add one (an NLA track). |
| **a nav enemy needs an armature** | Rig it. |
| **head bone '…' isn't in the armature** | Pick an existing bone. |
| **'Eco runs out' needs it to give eco** | Collectable: pick an eco in **Gives**, or another **Respawn**. |
| **Custom contents '…' isn't a Collectable custom actor** / **needs a Code placement matching the crate's** | Pick a Collectable; set both actors' **Code** to match. |
| **a bridge needs its rig** / **the bridge armature has N bones** | **Make Bridge Rig** (again, after changing the planks). |
| **a bridge needs a plank collision mesh** / **should follow a plank bone** | Keep the rig's plank collision mesh on a `bridge_pNN` bone. |
| **needs an armature with a bone named 'camera'** / **the 'camera' bone needs a parent bone** | **Make Camera Rig** / **Repair Camera Rig**. |
| **no animation: each exported NLA track is a camera shot** | Animate the camera bone in at least one exported track. |
| **needs its rig: Make Cell Rig** / **the rig '…' isn't root + the fuel cell's bones at the game's rest pose** | Cell animation: **Make Cell Rig** / **Repair Cell Rig** (extra bones are named: neither art group has them). |
| **the 'camera' bone (the shot) needs 'root' as its parent** | Cell animation: **Repair Camera Rig**. |
| **no animation: key the rig's 'main' bone (the cell) …** / **'…' is N frame: an animation needs 2 frames or more** | Cell animation: key `main` in a track of 2 frames or more. |
| **the game already has '…-cell'** | Cell animation: pick another name. |
| **Exploder joints need an animation** | Add at least one exported animation. |
| **no water plane / wave rig yet: Generate Water Plane** / **the wave bones must be children of the 'root' bone** / **no animation exported: the rig's 'idle' track …** / **too many wave bones for build-actor** | Water: **Generate Water Plane** (again). |
| **Use variants: no variant yet** | **Add Variant**, or untick **Use variants**. |
| **the name '…' must start with a letter** / **another variant is also named '…'** | Rename the variant. |
| **no Model collection** / **no Collision collection (pick one)** | Pick the variant's collections. |
| **no armature, the first variant has one** / **an armature, the first variant has none** | Give every variant an armature, or none. |

Grey checks (it exports, but):

| Check | Meaning |
|---|---|
| **N skinned meshes: OpenGOAL 0.3.6 to 0.3.x places only one of them right** | Join the model's meshes into one, or update OpenGOAL to 0.4.0+ (see the bone index fix above). |
| **N vertex(es) with more than 3 bone weights** | The game keeps 3: limit them (Weights › Limit Total). |
| **no animation (NLA track): it gets a still idle** | Fine for a still model. |
| **no colour attribute or texture** | The model comes out white: add a colour attribute or a texture. |
| **no '…' animation …: it plays '…' instead** | Nav enemy: a role has no track; another plays. |
| **… only work on a Basic actor** / **a nav enemy only uses 'Hurts Jak'** / **a rigid body has no 'trigger animation** | That collision reaction is ignored by this template. |
| **a collision plays the 'trigger animation, but none is picked** | Pick **On 'trigger** in the Basic Actor panel. |
| **Idle / Dying / Open animation '…' isn't exported** | Tick it in Animations, or pick another. |
| **Dying: nothing destroys it** | Basic actor: add a collision that **Breaks the actor**, or Exploder Joints. |
| **no way to press it** / **nothing opens it here** | Button / Door: only another actor's `'trigger` (or the placed settings) will. |
| **Red eco: pick the attacks that press it with red eco** | Button: Red eco is on without an attack: tick Flop / Punch / Uppercut / Spin next to it. |
| **… also on without red eco** | Button: that attack is also ticked in **Pressed by**, so it presses it without red eco too. Untick it there for red eco only. |
| **Nav enemy: … set Nav sphere None** | Button: nav enemies walk around its nav sphere, never onto it: set **Nav sphere** to None (Collision panel). |
| **Idle / Pressed animation '…' isn't exported** | Button: tick it in Animations, or pick another (it stays at the pressing animation's frame). |
| **Exploder joints: no bone with '_explode'** / **export it again** / **N bones fly apart** | Name the bones, export again, or use fewer (the game's use about 10-20). |
| **placed in N levels …: Code: Own file, always loaded** | See [Code](#code). |
| **Nav sphere is Manual without its sphere** | **Add the Nav Sphere**. |
| **export it first** / **collision changed since the last export** | **Export This**. |
| **collision '…': most faces point inward** | Jak goes through: Edit Mode › Mesh › Normals › Recalculate Outside. |
| **a bridge only uses its collision mesh** | Spheres are left out on a bridge. |
| **power cell / fly crates …** | Use a vanilla crate for those. |
| **Export origin should be the armature's position** | Water: set it back (Generate Water Plane sets it). |
| **'…' doesn't move the cell (no keys on 'main'): it stays at the actor** / **'…' ends with the shell open …** | Cell animation: key `main`; close the shell (**Open / close** 0) by the last frame. |
| **Apply rotation / scale (Ctrl+A) to the water plane and rig: the waves are placed wrong** | Water: the plane or its armature is rotated or scaled. Select both, **Ctrl+A › Rotation & Scale**. |
| **wave(s) … shorter than 2 bone spacings** | Water: those waves show coarser: a finer Wave resolution, a smaller plane or longer waves. |
| **waves up to … m, Swim depth … m: swimming on a crest Jak leaves the volume** | Water: lower Global scale, a deeper Swim depth, or link a `VOL_` mesh. |
| **Floor depth … m: deeper than the Volume depth** / **below the linked VOL_ mesh's bottom** | Water: a diving Jak leaves the volume and falls: a shallower Floor depth (or a deeper volume). |
| **… is drawn opaque … but the plane's material is alpha blended** | Mud / tar / lava / dark eco: make the material opaque. |
| **Off time 0: always on** / **light slot N is driven differently by …** | Electric water: see [Electric water](#electric-water). |
| **variant '…': animations differ from '…''s** | Give every variant the same animation names in the same order (see [Variants](#variants)). |
| **variants have different collision mesh counts** / **variants' skeletons differ** | Check that's what you want. |

An export can also stop with:
- **No OpenGOAL data folder at …: set the install in the add-on's preferences**: the data folder isn't set or is
  wrong (no `goal_src/jak1` in it). Set it (see [Install](install.md#point-the-add-on-at-opengoal)), then export
  again.
- **'…' is in a collection excluded from the view layer**: include the collection.
- **animation(s) … not exported (a muted or empty NLA track, or keys only on non-bones)**: fix or untick them.

More: [Troubleshooting](troubleshooting.md#custom-actors).
