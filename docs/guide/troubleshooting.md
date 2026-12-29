[↑ OpenGOAL Level Tools — User Guide](README.md)

# Troubleshooting

This page explains every warning the add-on shows, what the Level Audit checks, the usual reasons the game crashes,
build errors, and common questions. For words you don't know, see the [Glossary](glossary.md).

---

## Warning counts: red and grey ⚠

The add-on checks every actor of the active level and shows the result as counts:

- under **Export & Compile** (⑤ in the [Build & Play screenshot](images/build-play.png)), for the whole level,
- in the header of the actor's panels in **Object Settings** (② in the [actor screenshot](images/actor.png)), for the
  selected actor, per panel (links, path, nav-mesh ...).

There are two kinds:

| Count | Means | Build |
|---|---|---|
| **Red N⚠** (required) | Something the actor needs is missing. In game it may not work, or crash. | Still builds, but fix these first. |
| **Grey N⚠** (soft) | It works, but this setup makes it do less than it could (it idles, stays silent ...). | Fine, if that's what you want. |

Hover a count to see the list. Click it to open a popup: for a red count on an actor the popup has the missing
fields themselves, so you can fill them in right there. The level count lists the actors; click a name to select it.

The counts update after every edit (moving objects doesn't count as an edit). To stop counting a whole type of
warning in this .blend, tick it in [Developer Tools › Warning Settings](developer-tools.md#warning-settings).

![Build & Play](images/build-play.png)

### Red: required

| Warning text | Meaning | Fix |
|---|---|---|
| *a field's name*, e.g. a task or an object field | A field the database marks as required is empty: a **task** field with no task, or an **object** field (an empty or a `CAMERA_` the actor uses) with nothing picked or a deleted object. | Pick a task / object in the popup or in the actor's panel. |
| *&lt;lump key&gt;* or *&lt;lump key&gt; (&lt;label&gt;)*, e.g. `alt-actor (...)` | A required **link** slot is empty, or points to an object that no longer exists. | Link the right actor (popup, or **Entity Links**, see [Actors](actors.md)). |
| *&lt;path name&gt;: &lt;help&gt;* or *&lt;path name&gt; (path)* | The actor needs a path (`path`, `pathb` ...) and has none. Not shown when the actor reads its paths from another actor (`path-actor` link). | Add a path: popup or **Path** panel (see [Paths & platforms](paths-and-platforms.md)). |
| **nav-mesh: no triangles** | The linked nav-mesh has no faces. | Give the mesh faces, or link another one. |
| **nav-mesh: N triangle(s) with no area or standing up (skipped)** | Some nav-mesh faces are flat lines or vertical; they're left out. | Delete or fix those faces. |
| **nav-mesh: N triangles: the game allows 255 at most** | Too many faces for one nav-mesh. | Simplify it (decimate / Reduce) or split it into several meshes. |
| **nav-mesh: N vertices: the game allows 255 at most** | Too many vertices. | Same as above. |
| **nav-mesh: only jump (gap) triangles: needs walkable ones** | Every face has the jump material. | Give the walkable faces the normal nav material. |
| **nav-mesh: N edge(s) shared by 3+ triangles (only 2 are joined)** | An edge with three or more faces on it; enemies only cross between two of them. | Fix the mesh so each edge has at most two faces. |
| **sound bank &lt;bank&gt; (for &lt;sound&gt;)** | A sound emitter or particle spawner plays a sound from a bank the level doesn't load (only `common` and the level's two sound banks are loaded). | Set that bank in **Level › Settings › Sound & Music**, or pick another sound. See [Audio](audio.md). |

Nav-mesh fixes are on the [Enemies & nav-meshes](enemies-and-navmesh.md) page.

### Grey: soft

| Warning text | Meaning | Fix |
|---|---|---|
| **nothing sends it 'trigger: it stays put (link it from a button's notify list)** | This actor only starts moving when something sends it `trigger`, and nothing does. | Link it from a button (or another sender) — or leave it if it should never move. |
| **sound bank &lt;bank&gt; not loaded: no &lt;sounds&gt;** | The actor's own sounds are in a bank the level doesn't load, so they're silent. | Load that bank (**Level › Settings › Sound & Music**). |
| **no nav-mesh: it idles / notices Jak but can't pathfind** | A nav-enemy with no nav-mesh. It doesn't crash, but it can't chase or patrol. | Link a nav-mesh (see [Enemies & nav-meshes](enemies-and-navmesh.md)). |
| **nav-mesh: N separate parts: enemies can't path from one to another** | The nav-mesh is in pieces that don't share edges. | Join the parts, or use one mesh per area on purpose. |
| **nav-mesh: N jump area(s) not joining two walkable areas: enemies stop at them** | A jump area should link two walkable areas; this one doesn't. | Connect both sides of the jump area to walkable faces. |
| **Actor ids N..M overlap the game's own actors' ids (326-24579): …** (the level's line, not an actor's) | The level's **Base Actor ID** gives its actors ids the game's own actors use; the game's saved state of those actors (tasks, crates, collectables) is put on yours. Levels made before 25000 became the default have it. | **Move to a free range** (in the popup or under **Base Actor ID**), then export again ([Levels › Actor ids](levels.md#actor-ids)). Save files made with the old ids won't match the actors. |
| **CHECKPOINT_… is N m from a base-game load boundary at Blender X …, Y …. Crossing it in game runs its commands: …** / **A base-game load boundary at Blender X …, Y … crosses the level's bounding sphere (radius N m). …** / **… is N m from the level's bounding sphere (radius N m). …** (the level's lines) | A checkpoint is within 50 m (sideways, and between the boundary's bottom - 50 m and top + 50 m) of one of the game's own load boundaries, or one comes within 50 m of the level's bounding sphere. Jak crossing it runs its commands (listed at the end, e.g. `fwd load beach village1`), which can swap your level out and crash. The boundaries are read from the install's load-boundary-data.gc (yours left out). | Move the level away from the vanilla level (the message gives the boundary's nearest point in Blender X / Y). The checkpoint's line has an arrow button to select it, and the checkpoint's Object Settings shows the warning too. If you're close on purpose, hide it in [Developer Tools › Warning Settings](developer-tools.md#warning-settings) (**Near a base-game load boundary**). |
| **Level … 's .gd lists part file …, which level … also loads (…'s own part file): when both are loaded, its particles are defined twice and freed with the first to unload (crash in sp-relaunch-particle-3d). …** (the level's line) | The level's .gd lists a particle part file (`.o`) that another level of your project loads too: that level's own `<level>-part.o`, a part file of the Particles tab, or a `-part.o` its .gd lists (for example through **Always Include** or a particle spawner's code file). Each level's DGO then loads its own copy; when this level unloads while the other stays loaded, the particle ids point at freed memory. Checked at export, by the Level Audit and once after opening the file; the other .blends' levels are read from their .gd files on disk. | If the other level is always loaded with this one, click **Add … to ignore_gd** in the popup: the file goes in this level's [Always Include](levels.md) `ignore_gd` (the include text is made and turned on if needed). Export again. Otherwise put the particles in a part file set to **Always loaded** (GAME.CGO). Hide it in [Warning Settings](developer-tools.md#warning-settings) (**Part file another level loads too**). |
| Actor-specific texts | Some actors have their own soft warnings, written in the database. Examples: **no Flut Flut egg linked: she only appears at her task's need-reward-speech (vanilla)**, **no Bird Lady (Beach) links this egg and Spill cell is off: its cell never comes**. | Do what the text says, or leave it. |

---

## Level Audit

**Level › Level Audit** (⑥ in the [Level screenshot](images/level.png)) checks the whole active level at once, with more
checks than the warning counts. Click **Run Audit**. The header then shows **NE NW** (errors and warnings), and each
result is a box with its severity, the message and a select button that selects and frames the object.

Run it before you share a level, and when the game crashes and you don't know why.

| Severity | Meaning |
|---|---|
| **ERROR** | Will most likely break: a crash, a missing object, something that can't work. |
| **WARNING** | May not work as you expect. |
| **INFO** | For your information (the last one is always a summary of the level). |

### Audit messages

**Nav-meshes and enemies**

| Message | Fix |
|---|---|
| ERROR **Nav-enemy '…' (…) navmesh link '…' does not exist in the scene.** | The linked nav-mesh was deleted or renamed: link it again. |
| ERROR **'…' (…) uses the nav-mesh of '…', which has no navmesh link.** | The actor copies the nav-mesh of another actor (`nav-mesh-actor`) that has none: give that one a nav-mesh. |
| WARNING *every grey soft warning above*, as **'actor' (etype): text** | See the soft table. |

**Paths and links**

| Message | Fix |
|---|---|
| ERROR **'…' (…) requires a … path but has none.** | Add the path. |
| WARNING **'…' (…): required link slot '…' is unset.** | Link the actor it needs. |
| ERROR **'…' (…): link '…' points to '…' which does not exist.** | The target was deleted or renamed: link again or remove the link. |
| WARNING **'…' (…): link '…' → '…' (…) is not an expected type (…). It may not work in game.** | The linked actor is a type this slot doesn't expect. Check it's the right one. |

**Volumes and cameras**

| Message | Fix |
|---|---|
| WARNING **Trigger volume '…' has no links. It will export as dead weight.** | Link it to something, or delete it. |
| WARNING **Volume '…' has a link with an empty target name.** | Remove the empty link. |
| ERROR **Volume '…' links to '…' which does not exist.** | Re-link or remove it. |
| WARNING **Volume '…' links to '…' which is named like a camera but is not a Camera object.** | Use a real camera (spawned from **Spawn Objects**). |
| WARNING **'…' is not closed (the game tests it as convex).** | The `VOL_` mesh has holes or loose faces: close it (every edge on two faces). |
| WARNING **'…': faces point inward (Recalculate Outside).** | Edit Mode, select all, **Mesh › Normals › Recalculate Outside**. |
| WARNING **'…' is concave: the game tests it as convex.** | The game fills in the dents, so it triggers in the wrong places: make it convex, or use several volumes. |

**Checkpoints and doors**

| Message | Fix |
|---|---|
| ERROR **No checkpoint named "start". The level has no player start position (Build & Play spawns at &lt;level&gt;-start).** | Add a checkpoint named `start` (see [Level flow](level-flow.md)). |
| WARNING **'…' (launcherdoor) has no continue-name set. …** | Set the checkpoint the door activates. |
| ERROR **'…' (launcherdoor) continue-name '…' does not exist in the scene.** | Pick an existing checkpoint. |
| INFO **'…' (…): state-actor target '…' is a '…', not a basebutton. …** | Usually fine; a basebutton is the normal controller for eco doors. |
| WARNING **'…' (basebutton) has no notify actor or chain and no door uses it as state-actor. The button will animate but trigger nothing.** | Link what the button should open / trigger. |

**Names**

| Message | Fix |
|---|---|
| ERROR **N actors export as '…' (…). The engine resolves actors by name — duplicates cause wrong-entity lookups.** | Rename one of them. |
| WARNING **'…' has a Blender copy name: rename it (or duplicate with Shift+D / the addon's Duplicate).** | A `.001` name: rename it. |

**Actor setup**

| Message | Fix |
|---|---|
| ERROR **'…' needs at least one spawn path (patha .. pathh) — Path panel > Add Path.** | A battlecontroller needs a path to spawn its lurkers on. |
| WARNING **'…': Spawn chances add up to X, not 1.0.** | Make the battlecontroller's lurker chances add up to 1. |
| WARNING **'…': Only the first N lurkers are used.** | Remove extra lurker types. |
| ERROR **'…': the custom camera needs a camera art group and an animation.** | Fill in both, or use another camera variant. |
| ERROR **'…': the citadel camera needs a camera position (…) — the game crashes without it.** | Add the camera position empty. |
| WARNING **N citadel-camera battlecontrollers: they all use the one '…' position (the first one exported).** | Expected; only one position exists. |
| WARNING **…: its local X/Y/Z axis (game) points straight up/down, so it won't work. Rotate it …** | Rotate the actor (a swingpole's pole must lie flat). |
| ERROR **…: sync period X s crashes the game (divide by zero). Use at least 0.01 s (negative turns the other way).** | Raise the sync period. |
| WARNING **…: … only show with the texture source … (Level settings; this level uses …). They stay blank otherwise.** | Set **Level › Settings › Visuals › Texture source** to one of the listed levels (see [Levels](levels.md)). |
| WARNING **Custom audit check for '…' raised: …** | An add-on check failed: please report it. |

**Sound, files, geometry, load boundaries**

| Message | Fix |
|---|---|
| WARNING **…: sound '…' is in the … sound bank, which this level doesn't load (…). Set it as one of the level's sound banks or it won't play.** | Load the bank (**Level › Settings › Sound & Music**). |
| INFO **Particle file … is also used by vanilla …: if both levels are loaded at the same time, unloading one can break the other's particles.** | Only matters if your level is loaded next to that vanilla level. |
| ERROR **…: This .blend's particles, but no group picked: the level doesn't build with it.** / **…: no part group '…' in this .blend: the level doesn't build with it.** | Pick the Particle Spawner's **Particle group** (see [Particles](particles.md)). |
| WARNING **Part file '…' is used by levels … and …, which can be loaded together: when one unloads, the other's particles break. Give each level its own part file (recommended), or set the file to Always loaded.** | See [Particles › Part File](particles.md#part-file). The build goes on. |
| WARNING **Level …'s .gd lists part file …, which level … also loads …** | Another level of the project loads that part file too: see the [soft warnings table](#grey-soft) (**Add to ignore_gd**). Also in the export log as **WARNING: [part files] …**. The build goes on. |
| WARNING **Actor ids N..M overlap the game's own actors' ids (326-24579): … (Level > Settings > Others)** | **Move to a free range** under **Base Actor ID** ([Levels › Actor ids](levels.md#actor-ids)). |
| WARNING **CHECKPOINT_… is N m from a base-game load boundary at Blender X …, Y …. Crossing it in game runs its commands: …** / **A base-game load boundary at Blender X …, Y … crosses the level's bounding sphere …** / **… is N m from the level's bounding sphere …** | Your level is within 50 m of one of the game's own load boundaries: crossing it loads / displays vanilla levels. Move the level away, or hide the warning in **Warning Settings** if it's on purpose (see the [soft warnings table](#grey-soft)). |
| WARNING **N mesh(es) outside the Geometry collection aren't exported (…). Build & Play > Move to Geometry.** | Click **Move to Geometry** in Build & Play, or move them yourself (see [Geometry](geometry.md)). |
| ERROR **'…': Top (X m) must be above Bottom (Y m). The boundary wall has zero or inverted height.** | Fix the load boundary's Top / Bottom (see [Volumes & triggers](volumes-and-triggers.md)). Open boundaries only: a Closed one (flat) is never checked. |
| WARNING **Audit check '…' raised an unexpected error: …** | An add-on bug: please report it with the message. |
| INFO **Scene: N actor(s) (…), N volume(s), N camera(s), N checkpoint(s), N spawn(s).** | A summary. |

### Other warnings in the panels

| Where | Text | Meaning |
|---|---|---|
| Level › Settings | **Name too long (N/10 chars)** | Level names can have 10 characters at most; the build refuses longer ones. |
| Level › Settings | **Level index N collides with another level** | Two levels (of this .blend or of another .blend of the [project](levels.md#the-project-file)) have the same **Level Index**. Give each a unique one (100 and up). |
| Level › Settings | **Nickname '…' collides with another level** | Two levels (also of another .blend of the project) have the same 3-letter vis nickname. Set a unique **Vis Nickname**. |
| Level › Settings | **'…' already has level files (another .blend?): exporting overwrites them** | Another level with this name was exported before. Rename yours unless you mean to replace it. |
| Level › Settings › Others | **Actor ids N..M overlap the game's own actors' ids (326-24579)** (red, under **Base Actor ID**) | The game's saved state of its vanilla actors can override yours. **Move to a free range** (asks first: save files made with the old ids won't match) ([Levels › Actor ids](levels.md#actor-ids)). |
| Level › Settings › Others | **….gc wasn't written by the addon: exporting overwrites it** | The level's object file exists and is yours (or another tool's). Give the add-on's file another **Object File Name** and add yours with Always Include (see [Your own object file](levels.md#your-own-object-file)). |
| Level › Settings › Others | **….gc is another file of the level: …-obs.gc is used** | **Object File Name** can't be `<level>`, `<level>-part`, `<level>-nav` or the **Part File Name**: pick another name. |
| Level › Settings › Others | **….gc wasn't written by the addon: the level's particles overwrite it** | The level's part file exists and is yours (or another tool's). Give the add-on's part file another **Part File Name** (see [Levels › Others](levels.md#others)). Without particles of its own the level leaves it alone. |
| Level › Settings › Others | **….gc is another file of the level or the game's: …-part.gc is used** | **Part File Name** can't be `<level>`, `<level>-obs`, `<level>-nav`, the **Object File Name** or one of the game's files: pick another name. |
| Level › Settings › Sound & Music | **Bank 1 and Bank 2 are the same** | Pick two different banks (or none). |
| OpenGOAL Particles | Red and grey lines under **Part File**, **Part Group** and **Particle Settings** | See [Particles › Troubleshooting](particles.md#troubleshooting). |
| Build & Play | **N mesh(es) outside Geometry aren't exported** | Click **Move to Geometry**. |
| Build & Play | **N file(s) of other .blends would be overwritten (export asks first)** | Exporting the active level would overwrite or remove files of another .blend of the project; the export asks first ([Build & Play](build-and-play.md#files-of-other-blends)). |
| Level › Settings › Visuals | **Slot N: the mood's time of day and an effect both use it** | The level's mood uses that slot in its timeline and its mood function has an effect on it: they fight. Turn the slot off in the timeline, or move the effect (see [Moods](moods.md)). |
| Level › Settings › Visuals | **Slot N (Light switch / Cave Crystal / Electric water) won't light** | Those actors set the slot, but the level's mood function doesn't copy it: add a **Triggered slot** effect on it (a vanilla function never does). |
| Level › Settings › Visuals | **Slot N: driven differently by … (the nearest one wins)** | Several electric waters (Drive a light slot), Light switches or Cave Crystals write the slot with different timings: in game the light jumps to the one nearest the camera. Give them the same times / offset / Switch time, or another slot ([Custom actors › Electric water](custom-actors.md#electric-water)). |
| Level › Settings › Visuals | **The ocean is only a picture: add a Water Volume for swimming** | The level has an ocean but no water volume, so Jak can't swim in it. Add water volumes ([Oceans](oceans.md)). |
| Level › Settings › Visuals | **'…' reaches past the ocean grid** | Part of the level is outside the ocean map's 4608 m square: only far ocean is drawn there. Move the grid mesh. |
| Level › Settings › Visuals | **No ocean map of this file has that name** / **… isn't exported** | The level's Custom ocean names a missing map, or its Export box is off. |
| Oceans | **the grid mesh is scaled or rotated (also by its parent)**, **needs 2304 faces**, **no grid mesh** | The build stops: remake the grid (Make Grid Mesh) or undo the change. |
| Oceans | **used by N levels (…): … set Loaded to Always loaded** | A **With its levels** map used by several levels: the build stops. Set **Loaded** to **Always loaded**. |
| Oceans | **name '…' is also an ocean of '…' (another .blend of the project): rename one** | The build stops: rename one of them. |
| Moods | **name '…' is already used**, **needs a name**, **the timeline has no slot on** | The build stops: fix the mood / function shown (vanilla names can't be used). |
| Moods | **two slots at H:00 (slots …): give each its own hour** | Two timeline slots at the same hour: the build stops. Change one **Hour**. |
| Moods | **its fog / lights / sun table comes from mood '…', which no longer exists** / **which isn't exported** / **goes round in a circle** | A table borrowed from another mood (**From**): the build stops. Pick another source, or tick that mood's **Export**. |
| Moods | **name '…' is also a mood (function) of '…' (another .blend of the project): rename one** | The build stops: rename one of them. |
| Moods › a mood function | **effect …: its slots go past slot 7** | The build stops: use a lower first slot or fewer slots. |
| Moods › a mood function | **Slot N: Effect + Effect** | Two effects of the function write the same slot; the last one wins. |
| Build & Play | **Missing paths — open Developer Tools** | `gk`, `goalc` or `game.gp` wasn't found: check the paths ([Developer Tools](developer-tools.md)). |

---

## Custom actors

The **OpenGOAL Actors** tab checks each custom actor in its **Settings** panel: red lines stop its export, grey ones
are advice. Every check and its fix: [Custom actors › Checks and troubleshooting](custom-actors.md#checks-and-troubleshooting).

- **Custom actor(s) … not exported yet: OpenGOAL Actors tab > Export** (the level build stops): the level places a
  custom actor that was never exported. Select it on the OpenGOAL Actors tab and click **Export This**.
- **…: No OpenGOAL data folder at …: set the install in the add-on's preferences** (Export This / Export All
  stops): the data folder isn't set or is wrong. Set the install ([Install](install.md#point-the-add-on-at-opengoal)),
  then export again.
- A custom actor looks old in game: it changed since its last export (its list row shows a refresh icon, kept after
  File › Open; a render bucket change counts too). Export it again, then build.
- Water custom actor: Jak drops out of the bottom when diving: the **Floor depth** is deeper than the volume (a
  yellow warning says so). A scaled placed water: Jak and floaters feel the template's size: resize the plane instead
  ([Custom actors › Water](custom-actors.md#water)).
- A custom actor placed in several levels crashes when one level unloads: set its **Code** to **Own file, always
  loaded**.
- On an official OpenGOAL release, custom actors placed in a custom level only showed in testing with the game's
  "all actors" option on.

---

## Particles

The **OpenGOAL Particles** tab checks each group and particle in its panels. Every check and its fix:
[Particles › Troubleshooting](particles.md#troubleshooting).

- A particle doesn't show: it needs `a` (alpha) and `timer`; the Particle Spawner needs **This .blend's particles**
  and a group.
- Particles break when a neighbour level unloads: a **With its levels** part file is used by both levels. Give each
  level its own part file, or set it to **Always loaded**.
- A level's .gd lists another level's part file (for example `<other level>-part.o` through Always Include): the
  grey ⚠ **… 's .gd lists part file …** warns. **Add … to ignore_gd** when the other level is always loaded with it.

---

## The game crashes

The most common reasons, roughly from most to least likely:

**A required link or field is missing.** Many actors read another actor, a path or a camera when they start; with
nothing there they crash. Fix every red ⚠ and every audit ERROR.

**A broken nav-mesh setup.** A nav-enemy with *no* nav-mesh doesn't crash (it just idles), but a nav-mesh link to a deleted mesh, or an actor copying the nav-mesh of an actor that has none, does.
Run the Level Audit.

**Out of memory while loading (`kmalloc: !alloc mem data-segment` in the game's log).** Every actor brings the
textures (tpages) of the vanilla level it comes from, and the game has limited memory for a level while it loads. If
you see this error, too many textures is a likely cause: try removing actors from some of the vanilla areas (and
check how many textures your own geometry uses). The Spawn Objects list shows each actor's texture group in
parentheses after its name, so you can see where it comes from (see [Actors](actors.md)).

**Level index or nickname clash.** Each level needs its own **Level Index** and **Vis Nickname**, different from
every other custom level and from the vanilla levels. A clash makes the game load or look up the wrong level. Fix
the red warnings in **Level › Settings**. Levels of your other .blend files are checked through the
[project file](levels.md#the-project-file): a clash with one stops the export.

**The level sits on top of a vanilla level's load boundaries.** The game boots into Sandover Village (village1)
and the vanilla load boundaries stay active. A level built around the origin can overlap them, so walking through
your level fires their commands (loading or unloading vanilla levels), which can unload your level or run out of
memory. Move your level well away from the origin. To see where the vanilla boundaries are, import the game's
`load-boundary-data.gc` with **Import › From GOAL Files** (see [Importing](importing.md)). A few kilometres is plenty: the add-on's own tests place levels about 3000 m away on X.

**Actor-specific settings.** A sync period of 0 (divide by zero), a battlecontroller citadel camera without its
position... The audit catches the known ones.

**Entering a Water Anim with No look (levels built before this version).** A "surface follows the ripples" flag,
left from a look picked before or from an import, made the game crash when Jak entered the water. A **No look**
Water Anim now clears that flag when it starts: export and compile again.

**Still crashing?** Start the game with **Build & Play › Boot › Debug Mode (attached debugger)**: a crash while
booting stops in GOALC's debugger and its console shows where. The game's log is in **Developer Tools › Quick Open ›
Game logs**. Try removing recently added actors to find the culprit.

---

## Build errors

The build runs in the background; its messages show in Blender's status bar.

| Message | Cause | Fix |
|---|---|---|
| **Enter a level name first** / **No level in this file** | No active level, or it has no name. | Create or pick a level ([Levels](levels.md)). |
| **Level name '…' is N chars — max 10** | The name is too long. | Shorten it in **Level › Settings**. |
| **GLB export failed: …** / **Export failed: …** | Blender couldn't export the geometry or write a file. | Read the message; the system console has the details (see [Developer Tools](developer-tools.md)). |
| **GOALC failed to start: goalc not found at …** | The EXE path is wrong. | Fix the paths (**Developer Tools › Paths**). |
| **GOALC failed to start: GOALC started but nREPL not available** | GOALC opened but the add-on couldn't talk to it. | Close every GOALC window and build again. A firewall may block local connections. |
| **Compile failed — see the GOALC console** | GOALC found an error in the generated code (or your own GOAL code). | Scroll up in the GOALC window to the first red error. Often the file and line point at your level's `-obs.gc` or an edited actor's code. **Clean Files** and a rebuild fix errors from old files. |
| **Compile didn't finish (GOALC closed, timed out or no output for 10 minutes) — check the GOALC console** | GOALC was closed, crashed or got stuck during the compile. | Look at the GOALC window, then build again (a new GOALC starts). |
| **Compile wait cancelled (GOALC keeps compiling: see its console)** | You pressed **Esc** during the compile. | The result is in the GOALC window. |
| **A build is already running: wait for it to finish** | A second build was started while one runs. | Wait for the first one (or press **Esc** to stop waiting). |
| **The running GOALC was launched for another OpenGOAL install: close it …** | The open GOALC belongs to another install, so it would build that install's files. | Close that GOALC window and build again. |
| **Export failed: No OpenGOAL data folder at …: set the install in the add-on's preferences** | The data folder isn't set or is wrong (no `goal_src/jak1` in it). | Set the install in the preferences or **Developer Tools › Paths** ([Install](install.md#point-the-add-on-at-opengoal)). |
| **Export failed: Clashes with the project: level name '…' is also a level of '…'** (or **level index N is also level '…'s**, **vis nickname '…' is also level '…'s**, **actor ids … overlap level '…'s (…): change Base Actor ID**) | Another .blend of the project (or the `"user"` section of `og-project.jsonc`) has a level with that name, index, nickname or those actor ids. | Change yours in **Level › Settings**. If the other one is an older copy of this .blend, set **Name in project** to its name ([The project file](levels.md#the-project-file)). |
| **Export failed: level …: its parts ids A-B overlap level …'s (Level Settings > Others)** / **… must be 2969-3583 …** (groups: **709-1023**) | The level's **First particle id** / **First particle group id** overlaps another level's range, or is out of the free range. | Set it to **0** (a free block is picked) or to a free value ([Levels › Others](levels.md#others)). |
| **Export failed: level …: no N free particle … ids left in the project** | Every free particle id is taken by the project's levels. | Remove the levels you no longer use from `og-project.jsonc` (**Level › Settings › Project Settings › Open Project File**). |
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
| **Export failed: Particles: level '…': its part file …-part.gc would be named like the game's: Level > Settings > Others: Part File Name, or rename the level (or …)** | Levels named `target`, `collectables`, `weather`, `progress`, `flut`, `racer`, `robotboss`, `sage-finalboss` can't have a level part file named after them. | Set a **Part File Name** ([Levels › Others](levels.md#others)), rename the level, or follow the message. |
| **Export failed: File name clash: level …: its file ….gc is named like … (game.gp builds it): two files would make ….o (Level > Settings > Others: …)** / **… is named like one of the game's GAME.CGO files (….o)** | The level's object file (**Object File Name**, or `<level>-obs`) or part file (**Part File Name**, or `<level>-part`) has the name of a file the game, another level or the add-on already builds. | Set another **Object File Name** / **Part File Name** ([Levels › Others](levels.md#others)), or rename the level. |
| **Level '…' is a level of '…' (another .blend of the project): not exported** | The level belongs to another .blend of the [project](levels.md#the-project-file); exporting it here would overwrite its files. | Rename the level. If this .blend is a copy of that one, see the message (**Name in project**). |
| **Files of other .blends** dialog | The export would overwrite or remove files of another .blend of the project. | **Export anyway** if that's what you want; close it to cancel ([Build & Play](build-and-play.md#files-of-other-blends)). |
| **Export failed: Always Include: custom model(s) …: no custom_assets/jak1/models/custom_levels/<name>.glb** | A `custom_models` name in the level's Always Include text has no model file (the level build reads it). | Put the model's `.glb` there, or fix the name ([Always Include](levels.md#always-include)). |
| **Export failed: Database custom_model: … (…): no custom_assets/jak1/models/custom_levels/<name>.glb** | A placed actor's database record (or its variant choice) names a `custom_model` with no model file (the level build reads it). The actor's type is in brackets. | Put the model's `.glb` there, or fix the record ([Fields for your own actors](developer-tools.md#fields-for-your-own-actors)). |
| **Export failed: Level mood: its mood … isn't defined …** / **its mood function … isn't defined …** | The level's Custom mood / mood function isn't an exported mood of this .blend or of another .blend of the project (the game would crash loading the level). | Pick an existing one in **Level › Settings › Visuals**, or tick **Export** on that mood ([Moods](moods.md)). |
| **Export failed: level-info.gc entry of '…' not written: …** / **load-boundary-data.gc block of '…' not written: …** | Text you typed (load commands, checkpoint commands / flags, mood / ocean names, load boundary commands) has an unclosed `(` or `"`, or a `)` too many. These files are shared by every level, so the export stops. | Fix the text the message names. |
| **GOALC isn't running. Run Export & Compile first …** | **Launch Game** needs a running GOALC. | Click **Export & Compile** first. |
| **GK launch failed: …** | The game couldn't start. | Check the EXE path; close any stuck game window. |
| **Tasks: …** | A custom task has a problem. | See [Tasks](tasks.md). |
| **Custom actor(s) … not exported yet: OpenGOAL Actors tab > Export** | The level places a custom actor with no exported model. | **Export This** on the OpenGOAL Actors tab ([Custom actors](custom-actors.md)). |
| **Git / GitHub Desktop: "This file uses 'LF' line endings, but Git is configured to convert them to 'CRLF' the next time the file is checked out"** on files the add-on wrote | jak-project's `.gitattributes` is `text=auto`: on Windows (`core.autocrlf=true`) its checkout is CRLF, and files the add-on wrote with LF stand out. | **Developer Tools › Addon Settings › Build Settings › Line endings** on **Auto** (the default: the install's `game.gp`'s line endings) or **CRLF**, then export: the add-on's files are rewritten with them ([Developer Tools](developer-tools.md#build-settings)). A file you wrote with LF yourself: convert it in your editor. |

Notes:
- The first build after GOALC starts compiles all the game code and takes much longer. Later builds only compile what
  changed (the status line says how many targets were rebuilt).
- When your level's code changes a type, the add-on restarts GOALC itself (**Level types changed — restarting
  GOALC...**), because a running GOALC would fail with "Inconsistent type definition".
- After updating the add-on, restart GOALC once.

---

## FAQ

**Q: I don't spawn in my level / I end up in the village.**  
A: The level needs a checkpoint named `start`; **Build & Play** spawns there. With **Launch Game**, pick a checkpoint in
the **Spawn** drop-down (**(None — bare launch)** only starts the game). In **Retail Mode** there's no spawn: set
**Level › Project Settings › Retail Boot Checkpoint**. See [Build & Play](build-and-play.md).

**Q: My changes don't show up in game.**  
A: **Only Export** doesn't compile: use **Export & Compile**. With **No GLB** on (red), geometry changes aren't
exported: turn it off. If files seem stale, use **Developer Tools › Clean Files** and build again.

**Q: A mesh is missing in game.**  
A: Only meshes in the level's **Geometry** collection are exported. Use **Move to Geometry** in Build & Play.

**Q: A sound doesn't play.**  
A: Its sound bank isn't loaded: see the sound bank warnings above and [Audio](audio.md).

**Q: Some textures are blank (Flut Flut's eyes, water).**  
A: They need a matching **Texture source** in **Level › Settings › Visuals** (the audit tells you which).

**Q: Enemies stand around and don't chase me.**  
A: They need a nav-mesh (grey ⚠ **no nav-mesh**), or their nav-mesh is in separate parts. See
[Enemies & nav-meshes](enemies-and-navmesh.md).

**Q: Race rings never appear, crates are already open, collectables are gone (in a fresh game too).**  
A: The level's actor ids are in the game's own range (326-24579), so vanilla actors' saved state is put on yours.
Click **Move to a free range** under **Level › Settings › Others › Base Actor ID** and export again
([Levels › Actor ids](levels.md#actor-ids)).

**Q: Walking somewhere in my level switches to Sandover / the beach (or another vanilla level), or the game crashes there.**  
A: Your level is over or next to one of the game's own load boundaries. The Level Audit and the level's grey ⚠ warn
about checkpoints within 50 m of one and boundaries touching the level's bounding sphere: move the level away.

**Q: The game crashes in sp-relaunch-particle-3d / sp-init-fields! after a level unloads.**  
A: Two levels that are loaded together both load the same particle part file, so its particles are defined in both
levels' memory and freed with the first one to unload. Look for the grey ⚠ / audit warning **… 's .gd lists part file
…, which level … also loads**: if that other level is always loaded with this one, click **Add … to ignore_gd** and
export again; otherwise set the part file to **Always loaded**. A **With its levels** part file used by two such levels
has its own warning ([Particles › Part File](particles.md#part-file)).

**Q: Launch Game hangs at "Waiting for version...".**  
A: Raise **Developer Tools › Addon Settings › GK Boot Wait (s)**.

**Q: A feature is greyed out and says it needs another OpenGOAL.**  
A: See **Developer Tools › Addon Settings › Versions**. If the detection is wrong, use **Re-check Versions** or
**Overwrite** ([Developer Tools](developer-tools.md)).

**Q: I renamed my level and the old one is still in the game.**  
A: With **Clean renamed levels** on (default) the next export removes the old name's files. Levels left over from other
.blend files are under **Developer Tools › Addon Settings › Leftover levels**.

**Q: Where do I ask for help?**  
A: On the [OpenGOAL Discord](https://discord.gg/VZbXMHXzTv). Include the Level Audit results and the first error from the
GOALC console or the game log.

---

[← Previous](developer-tools.md) · [Guide index](README.md) · [Next →](glossary.md)
