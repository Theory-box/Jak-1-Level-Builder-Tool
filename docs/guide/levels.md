[↑ OpenGOAL Level Tools — User Guide](README.md)

# Levels

A level is a Blender collection marked as a level. One .blend can hold several levels, and each one becomes its own
level in the game. The **Level** tab (② in the [sidebar](images/sidebar.png)) is where you make levels, pick the one
you are working on, and set it up.

![Level tab](images/level.png)

## Make a level

1. Open **OpenGOAL › Level**. In a new file it says *No levels in this file*.
2. Click **Add Level** (② in the Level screenshot). A dialog opens:
   - **Level Name**: lowercase with dashes, 10 characters at most (`my-level`).
   - **Base Actor ID**, **Level Index**, **Vis Nickname**: filled in for you with free values (free in the whole
     [project](#the-project-file), not only this .blend). You can leave them as they are.
   - **Texture Remap / Sky**: the vanilla level whose texture remap and sky your level borrows. You can change both later.
3. Click **OK**. The add-on makes the collection, a **Geometry** collection inside it, and makes it the active level.

Already have a collection with your level in it? Click **Assign Existing** instead and pick it in the **Collection**
field. The dialog has the same fields as Add Level. The collection is moved to the top of the scene (out of the
collections it was in, so its objects aren't in two places).

The dialog refuses a name that is empty, longer than 10 characters, not made of letters, digits and dashes (starting
with a letter), one of the game's levels (or `lt`, or one of the game's own `goal_src/jak1/levels/` folders such as
`common`, `test-zone` or `village_common`), or already used by another level of the file or of another .blend of the
project; a **Level Index** another level uses, and
a **Vis Nickname** longer than 3 letters or already used.

## Several levels in one .blend

- The drop-down at the top of the **Level** tab (① in the Level screenshot) picks the **active level**. Almost
  everything in the sidebar works on the active level: new objects go into its collections, the settings below are
  its settings, **Export & Compile** builds it. Switching also makes it Blender's active collection. With
  **Switch level on selection** on ([Developer Tools › Addon Settings › Levels](developer-tools.md#levels), off by
  default), selecting an object of another level makes that level the active one.
- With **Build & Play › All levels** on, **Export & Compile** exports every level of the file and compiles once, and
  **Only Export** exports them all (see [Build & Play](build-and-play.md)).
- A level of another .blend of the [project](#the-project-file) is never exported from this one (the export stops),
  and an export that would overwrite or remove another .blend's files asks first (see
  [Build & Play](build-and-play.md#files-of-other-blends)).
- Each level needs its own name, **Level Index** and vis nickname. The add-on picks free ones for new levels and
  shows a red warning in **Settings** if two levels clash.
- Each level has its own checkpoints (named `CHECKPOINT_<nick>_start` so two levels can both have a "start").
  Changing the nickname renames them (see [Level flow](level-flow.md#checkpoints-continue-points)).
- Levels next to each other can load each other with load boundaries: see
  [Level flow](level-flow.md#load-boundaries).

### Renaming a level

Change **Level › Settings › Name**. The collection and its sub-collections are renamed with it, and custom tasks that
belong to the level follow.

The game files written under the old name are still on disk. A box under the name says
*Old files of '...' are removed on the next export*: the next export deletes the old name's .jsonc, .glb, .gd and
-obs.gc files and its game.gp / level-info.gc / load boundary entries, and changes this .blend's references to the
old name (load commands, custom level fields, checkpoint names) to the new one. **Clean Now** does it right away.
This is the **Clean renamed levels** option in **Developer Tools › Addon Settings › Build Settings** (on by
default). With it off, the old files stay and the box turns red. Only the add-on's own files are deleted from the old
`goal_src/jak1/levels/<old name>/` folder: other files there are kept and listed.

If the new name already has level files that this .blend didn't write (another .blend's level?), a red line warns
that exporting overwrites them.

In a copy of a .blend (**Save As**), the old name can still be the original .blend's level: then the box says
*Old files of '...' stay: '...' uses that level* and the files are kept (the [project file](#the-project-file) records
which .blend owns which level).

### Removing a level

Delete the collection in the Outliner. Its game files stay on disk and in the game's build files. To remove them,
open **Developer Tools › Addon Settings › Build Settings › Leftover levels**: it lists the levels in game.gp that no
level of this .blend has, each with an **X** button (it asks first). Levels of your other .blend files show there too, so only
remove the ones you are sure about. Removing a level only deletes the add-on's own files in its
`goal_src/jak1/levels/<level>/` folder: other files there (your own code) are kept and listed.

**Developer Tools › Clean Files** deletes the active level's generated files (it lists them and asks first) so the
next build writes them fresh. See [Developer Tools](developer-tools.md).

## Settings

**Level › Settings** (③ in the Level screenshot) holds everything about the active level. It is split into closed
sections: **Sound & Music**, **Visuals**, **Gameplay**, **Project Settings** and **Others**. All of it is saved on
the level collection.

At the top:

| Field | What it does |
|---|---|
| **Name** | The level's name in the game files. Lowercase, dashes for spaces, 10 characters at most (longer names are cut, with a red warning). |
| **Menu Name** | The level's name in the game's menus, used for its custom tasks. Blank: the level name. The search button picks an existing game text. See [Tasks](tasks.md). |
| **Vis Nickname** | The 3-letter nickname used for the level's DGO / vis files. Blank: the first 3 letters of the name (without dashes). Must be different for every level. Changing it renames the level's `CHECKPOINT_<nick>_…` objects. |
| **Level Index** | The level's number in the game's level list. Must not clash with vanilla levels or other custom levels: use 100 or more. |

The grey line under them shows the **ISO** name (the DGO file name: the name without dashes, in capitals, 8
letters) and the **Effective Nick**.

### Sound & Music

**Music Bank**, **Sound Bank 1** and **Sound Bank 2**. See [Audio](audio.md).

### Visuals

| Field | What it does |
|---|---|
| **Mood** | The vanilla mood the level uses: its fog, light and sun tables. **Custom** lets you type one; the button next to it picks one of this .blend's moods (see [Moods](moods.md)). Some moods use a fixed time of day; the Light Baking tab warns about them (see [Lighting](lighting.md)). |
| **Mood Function** | The update-mood function run every frame. **Same as mood** (default), a vanilla one, or **Custom**; the button next to it picks one of this .blend's mood functions. Warnings under it: a slot used both by the mood's time of day and an effect, or a Light switch / Cave Crystal slot the function doesn't drive. |
| **Ocean** | The ocean drawn with the level: **None** (default; a neighbour level's ocean still shows), **Village 1**, **Village 2**, **Sunken**, **Custom** (the button next to it picks one of this file's ocean maps) or **Hidden** (no ocean in this level, not even a neighbour's). Warnings under it: no water volume, level past the ocean grid, map missing. See [Oceans](oceans.md). |
| **Sun Fade** | How much of the sun is drawn (0 to 1). |
| **Sky** | The vanilla level whose sky is drawn. **None (no sky)** for caves and interiors. **Custom**: type a level name, or pick one from the field's list of known levels (this .blend's, the project's, the installed and the game's, as for [Respawn Loads](level-flow.md#respawn-loads)). |
| **Texture Remap** | The vanilla level whose texture remap table and texture pages the level uses. Things drawn with the game's generic textures need it: Flut Flut eyes, water, dark eco pools, dying enemies. Use **None** for a level loaded at the same time as another custom level (two loaded levels sharing one crash). See [Geometry](geometry.md#textures). |
| **Edit Mood** / **Make a Custom Mood** | Your own fog and actor light: **Edit Mood** opens the level's custom mood in the Moods panel; **Make a Custom Mood** copies the level's current mood (same look) and uses it. See [Moods](moods.md). A file that used the old **Override Mood Fog** shows **Convert to a Custom Mood** (same look). |

### Gameplay

④ in the Level screenshot.

| Field | What it does |
|---|---|
| **Death Plane (m)** | Below this height Jak dies from an endless fall. Default -20 m. Any height works: a level high up in the sky can have its death plane up there too. |
| **Orb Count** | The orbs shown on the level's progress page. Blank: counted from the actors (orbs, crates, orb caches, enemy drops, the pipe game, the plant boss ...). The button next to it counts them now and shows **Auto: N**. Type a whole number to use it instead. |
| **Automatic Wall Angle** | Faces steeper than this are walls Jak can't stand on. Default 45°, -1 turns it off. |
| **Double Sided Collision** | Collide with both sides of every face. Doubles the collision mesh. |
| **Checkpoints (N)** | The level's checkpoints; click one to select it, **+** adds one. A red line warns when there is no "start" checkpoint. See [Level flow](level-flow.md). |
| **Tasks (N)** | The game tasks of this level. Custom tasks set to this level are listed in grey; **+** adds a vanilla or custom task. See [Tasks](tasks.md). |

### Others

| Field | What it does |
|---|---|
| **Object File Name** | The name of the GOAL file the add-on writes for the level, in `goal_src/jak1/levels/<level>/` (see [-obs.gc](glossary.md)). Blank (default): `<level>-obs`. The name is used everywhere the file is: the level's `.gd`, `game.gp`, **Clean Files**, the clean-up after a rename and **Quick Open**. Set it when you have your own `<level>-obs.gc`, so the add-on never writes over it; add your file to the build with **Always Include** (below). A name that is another file of the level (`<level>`, `<level>-part`, `<level>-nav`, the **Part File Name**) isn't used (a red line says so). See [Your own object file](#your-own-object-file). |
| **Part File Name** | The name of the level part file the add-on writes for the level's own particles, in the same folder and listed in the level's `.gd` and `game.gp` (see [Particles](particles.md)). Blank (default): `<level>-part`. Set it when you have your own `<level>-part.gc`, so the add-on never writes over it or deletes it. A name that is another file of the level (`<level>`, `<level>-obs`, `<level>-nav`, the **Object File Name**) or one of the game's files isn't used (a red line says so). When the file the add-on would write exists and it didn't write it, a red line says *wasn't written by the addon: the level's particles overwrite it*. |
| **Bounding Sphere** | An empty (sphere) whose position and size are the level's bounding sphere. The game uses it to find the level you are nearest to, which blends the mood and sky between levels. Empty: computed from the checkpoints. |
| **First particle id** / **First particle group id** | Where the level's own particle ids start (race rings, edited actors, this .blend's groups in no part file and the copies of the game's groups, see [Particles](particles.md#ids-and-the-project-file)). **0** (default): a free block above the game's (ids 2969-3583, groups 709-1023, or up to the project's table sizes), the same as at the last export while it stays free. The ranges are kept in the [project file](#the-project-file), so levels of this and other .blends get different ones. A set id that overlaps another level's or is out of range stops the export. |
| **Base Actor ID** | The level's actors get the ids Base Actor ID + 1, + 2 ... Each level needs its own range, above the game's own actors' ids (326-24579): see [Actor ids](#actor-ids). New levels get the next free range of the [project](#the-project-file), 25000 or more. |
| **Level nick in actor names** | Exported actor names start with the vis nickname (`<nick>-babak-0`) so they can't clash with vanilla actors or other loaded levels. On by default. |
| **Commands** | **Load Commands** and **Alt Load Commands**: commands run when the level loads, one per row without the brackets (`special "med-res-level-1" #t`). **Priority**: which of two loaded levels is the main one (lower wins; vanilla 100). **Wait For Load**: show the level only when it is fully loaded. |
| **Always Include** | Adds the content of a text (Text Editor) to the level on every export, for things no actor in the .blend brings. See below. |

#### Always Include

Tick **Always Include**, then pick a text or make one with **+**. The other buttons open it in the Text Editor and
fill it with the template (**Insert Template**; it asks before replacing). The template is JSONC (comments allowed)
with these keys, all optional:

| Key | Added to |
|---|---|
| `gd` | the level's .gd / DGO (`"my-code.o"`, `"thing-ag.go"`) |
| `json_ag` | the .jsonc art groups |
| `json_texture` | the .jsonc textures (a texture page, or `[page, texture, ...]`) |
| `goal_src` | game.gp lines for your own code (`["levels/my-level/my-code.gc", "process-drawable"]`) |
| `actors`, `ambients`, `cameras` | copied as they are into the .jsonc (game coordinates); an actor named like one the export writes changes that actor instead (see below) |
| `custom_models` | your own models by name (`"my-model"`, from `custom_assets/jak1/models/custom_levels/my-model.glb`): added to the .jsonc `custom_models` and as `my-model-ag.go` to the .gd |

For a `custom_models` entry, add its `(build-actor "my-model")` line to `game.gp` yourself: the add-on doesn't
write one (a line an older version wrote is removed at the next export). The level build reads the model's `.glb`,
so a missing file stops the export.

An `actors` entry whose lump `"name"` is the name of an actor the export writes (for example `"money-3"` for
`ACTOR_money_3`) **changes that actor** instead of adding a second one:

- the keys it gives replace the export's (`etype`, `trans`, `quat`, `bsphere`, `vis_id`, `game_task`); the actor
  keeps its place, so its actor id and the links to it stay;
- its `lump` keys are merged one by one: a new key is added, a key the export writes is replaced, and `null`
  deletes that lump (`"movie-pos": null`);
- everything it doesn't give comes from the export: without `trans`, moving the actor in Blender still moves it.
  With `trans` but no `bsphere`, the bsphere moves with it (same radius);
- such an entry only needs the `lump` with its `"name"`: `trans` and `etype` are only required for new actors;
- a ring chain or a distributed copy (`<name>-1`, `<name>-2` ...) is changed one by one by its own name;
- a new `etype` doesn't bring its art group or code: add them with `gd` / `json_ag`.

```jsonc
"actors": [
  {"lump": {"name": "money-3", "movie-pos": null, "vis-dist": ["meters", 200.0]}}
]
```

The actor's **Custom Lumps** panel says what is changed (*Overridden by Always Include: lump movie-pos (deleted),
lump vis-dist*), the export log has a line per changed actor, and the **Level Audit** lists them, with a warning for
two entries of one name, ignored keys, an `etype` change, or a name matching no actor that has no `trans` / `etype`
(skipped).

Under the picker the panel shows a summary of what the text adds, or its errors. For your own GOAL code see
[Edited actors & GOAL code](edited-actors-and-goal-code.md).

#### Your own object file

The add-on writes `<level>-obs.gc` at every export, so a file of that name you wrote yourself would be lost. If the
file the export would write exists and wasn't written by the add-on (it has no *auto-generated by OpenGOAL Level
Tools* line at the top), **Others** shows a red warning: *<file>.gc wasn't written by the addon: exporting
overwrites it. Give the addon's file another name*. An export that overwrites it also says so in the system
console. To keep
your file:

1. Type another name in **Object File Name** (for example `my-level-gen`). The add-on writes that file instead.
2. Add your own file to the build with **Always Include**: its `.o` in `gd` (`"my-level-obs.o"`) and its
   `game.gp` line in `goal_src` (`["levels/my-level/my-level-obs.gc", "process-drawable"]`).

#### Actor ids

The game keeps each actor's saved state (a task done, a crate opened, a collectable picked up) by its actor id, and
gives it back to any actor with the same id when a level loads. The game's own actors use the ids **326-24579**, and
village1 / beach load at boot: a custom actor with one of those ids gets that vanilla actor's state (race rings that
never appear, crates already open, collectables gone ...).

New levels get a Base Actor ID of **25000** or more: the next free range of this .blend and the
[project file](#the-project-file). Levels made before (the old default was 10000; a level without one counts as
10000) keep their ids, since save files made with them use them. For such a level:

- the Level Audit, the grey ⚠ count next to **Export & Compile** and **Others** (under **Base Actor ID**) say
  *Actor ids N..M overlap the game's own actors' ids (326-24579): the game's saved state of those actors (tasks,
  crates, collectables) can override yours — Move to a free range*;
- **Move to a free range** (under the warning, and in the ⚠ popup) sets the Base Actor ID to the next free range
  above 24579 (this .blend's other levels and the project file's are kept clear). It asks first: the actors' ids
  change, so save files made with the old ids won't match them. Export the level again after.

A level's range counts its actors, cameras, trigger volumes' links, task triggers and the actors / cameras of
**Always Include**. Two levels of the same .blend whose ranges overlap get a warning under **Base Actor ID** with the
**Move to a free range** button (the export still runs).

The warning can be turned off in [Developer Tools › Warning Settings](developer-tools.md#warning-settings)
(**Actor ids overlap the game's own actors' ids**). Base Actor ID goes up to 1000000.

## Project Settings

**Level › Settings › Project Settings** (⑤ in the Level screenshot) is for the whole .blend, not the active level.
The export writes these values into the game's own files. A blank field leaves the game as it is (and puts back the
vanilla value if you had set one before).

| Field | What it does | Blank (vanilla) |
|---|---|---|
| **Retail Boot Checkpoint** | Where a retail (non-debug) boot starts | `title-start` the title screen |
| **New Game Checkpoint** | Where **New Game** starts | `intro-start` the intro, then Geyser Rock |
| **Quit To Menu Checkpoint** | Where **Quit** in the pause menu goes | `title-start` the title screen |
| **Discord RPC Status** | The text Discord shows while playing your mod | "Playing Jak and Daxter: The Precursor Legacy™" |

The checkpoint fields suggest this .blend's checkpoints (`<level>-<name>`), the other .blends' of the project (as they
were last exported: the project file keeps them), the installed custom levels' and the game's. The boot modes of Build &
Play are explained in [Build & Play](build-and-play.md).

### The project file

Several .blend files can build levels into the same OpenGOAL install (the **project**). The add-on keeps track of
them in `og-project.jsonc`, in the install's data folder: one section per .blend with its levels (index, vis
nickname, actor ids, checkpoints, load boundaries, nav-mesh actors, particle ids), part files (their id blocks), part
group names, custom actors, moods, mood
functions, oceans and tasks. Each export updates its own .blend's section and never changes the others. A `"user"`
section is yours (levels or custom actors made without the add-on, notes): the add-on reads it and never writes it.

The box at the bottom of **Project Settings**:

| Item | What it does |
|---|---|
| **Name in project** | This .blend's name in the project file, and in the files named after it (`lt-moods-<name>` ...). Blank: the .blend's file name. |
| Grey lines | The file in use, and the other .blends of the project with their levels. |
| **Particle id tables: N particles, M groups** | The sizes of the game's particle id tables (3584 / 1024). The settings button changes them for every .blend of the project (saved in the project file's `"user"` section). Only make them bigger if your engine's tables are: change `*part-id-table*` / `*part-group-id-table*` in `engine/gfx/sprite/sparticle/sparticle-launcher.gc` to match. See [Particles](particles.md#ids-and-the-project-file). |
| **Scan Project** | Writes this .blend's section now, and lists in `"found"` the custom levels and custom actors on the install that no section claims (a red line then says so). Move them to `"user"` or remove them. |
| **Open Project File** | Opens `og-project.jsonc` in your text editor. |

With it, the rest of the project is kept safe:

- A level whose name, **Level Index**, vis nickname or actor ids clash with another .blend's level stops its export
  (*Clashes with the project: ...*). Moods, mood functions, oceans and custom actors named like another .blend's are
  refused too.
- Shared files (`entity.gc`, `game.gp`, `level-info.gc` ...) keep the other .blends' entries: an export only
  replaces its own.
- A renamed .blend (or a **Save As** copy with the same levels) takes over its old section at its next export: the
  files named after the old name are removed. A copy meant to live next to the original needs its own level names
  (rename them before its first export). If an export stops on a clash with an older copy of this .blend, set
  **Name in project** to that copy's name.

## Collections

**Level › Collections** has one button, **Sort & Clean**: it moves every object of the level into the sub-collection
it belongs in (meshes to Geometry, `VOL_` meshes to Triggers, actors to Spawnables by category, checkpoints
to Spawns, waypoints to Waypoints, sound emitters to Sound Emitters, cameras to Cameras, path curves to Paths,
nav-meshes to NavMeshes, preview models to Preview Meshes). Then it removes orphan previews, empty collections and
unused data. Objects it can't place stay where they are and are listed in a warning. It only takes objects out of
the level's own collections (an object also in another level or in a collection of yours stays there too), and only
removes the add-on's empty sub-collections, not yours. The collections are described in
[The interface](interface.md).

The gear button right of **Sort & Clean** opens its settings (saved in the .blend):

| Setting | What it does |
|---|---|
| **Geometry**, **Spawns**, **Triggers**, **Spawnables**, **Preview Meshes**, **Waypoints**, **Cameras**, **Paths**, **NavMeshes**, **Sound Emitters** (all on) | Which kinds of objects are sorted. One turned off is left where it is (**Preview Meshes** off: orphan previews aren't removed either). |
| **Empty collections**, **Unused data** (on) | The clean-up after the sort. |
| **Don't sort from disabled collections** (on) | Objects inside a collection with **Disable Export** on (or inside one in such a collection) are left alone, and so are orphan previews and empty collections there. |
| **Don't sort into disabled collections** (off) | On: an object whose collection has **Disable Export** on (e.g. you disabled **Spawnables**) stays where it is instead of going in. |
| **Objects outside of levels** (off) | Also sorts this scene's objects that aren't in any level, into the active level. A red warning shows while it's on: everything outside your levels that the add-on recognises (meshes become level geometry!) is moved. Objects it doesn't recognise stay where they are, without a warning. |

The **Preview Meshes** collection no longer has **Disable Export** on: preview models are never exported anyway (the
level's model is the Geometry collection only). Files made before get it turned off once when opened; tick it again
in **Disable Export** if you want Sort & Clean to leave the previews alone.

Meshes go into the level's **Geometry** collection itself; a mesh already anywhere inside **Geometry** (in **Solid**
or a folder of your own) stays where it is. Only plain level geometry goes there: ocean map grids, custom actors'
meshes, preview meshes and the other meshes the add-on uses for something else stay where they are (the list is in
[Geometry](geometry.md#what-isnt-moved-into-geometry)). `VOL_` meshes and nav-meshes still go to Triggers and
NavMeshes.

### Disable Export

**Level › Collections › Disable Export** lists the level's sub-collections as a tree. Tick one to leave it (and
everything in it) out of the export. It sets the collection's `skip_export` custom property, which you can also
change in **Properties › Collection › Custom Properties**. Handy for test objects and work in progress.

## Level Audit

**Level › Level Audit** (⑥ in the Level screenshot): click **Run Audit** to check the active level. Each result has
a severity (error, warning, info), a message and, when it is about one object, a button that selects and frames it.
The header shows the counts. It checks things like a missing "start" checkpoint, broken links and volumes without
links, trigger volumes that are open, inside out or concave, missing nav-meshes or paths, sound banks, texture
remaps, meshes outside Geometry and load boundaries, and ends with a summary of the scene. The ⚠ counts under **Export & Compile** and on the actor panels are updated on
their own; see [Troubleshooting](troubleshooting.md) for what each warning means.

## Export Filter

**Developer Tools › Addon Settings › Build Settings › Export Filter** leaves parts of the export out, for testing
or special setups. Tick **Filter exports**, then untick the parts to skip: the level folder files (**Geometry
(GLB)**, **Entities (.jsonc)**, **Load (.gd)**, **Actor code (-obs.gc)**), **game.gp definition**, **Nav-mesh
(entity.gc)**, **Task & Menu**, level-info (**Level settings**, **Checkpoints**), **Load Boundaries** and **Project
settings** (unticked: the game files of Project Settings aren't touched at all). Skipping parts can break the compile
or crash the game.

---
[← Previous](build-and-play.md) · [Guide index](README.md) · [Next →](geometry.md)
