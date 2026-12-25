[↑ OpenGOAL Level Tools — User Guide](README.md)

# Actors

An **actor** is anything in the game that does something: enemies, platforms, doors, NPCs, power cells, orbs, crates, particle effects. In Blender every actor is an **empty** named `ACTOR_<etype>_<n>` (for example `ACTOR_babak_0`). Its settings live on the empty and are written to the level's `.jsonc` file when you export.

This page covers placing actors and the settings every actor shares. Paths and moving platforms are on [Paths & platforms](paths-and-platforms.md), enemies and nav-meshes on [Enemies & nav-meshes](enemies-and-navmesh.md). There is a list of all 262 spawnable actors on the [Actor list](actor-list.md) page.

## Spawning an actor

![Spawn Objects](images/spawn.png)

1. Put the **3D cursor** where the actor should go (Shift + right-click in the viewport).
2. Open **OpenGOAL › Spawn Objects**.
3. Find the actor: type in the search field (① in the Spawn Objects screenshot), or click a category tile (②).
4. Click it in the list (③). A box opens under the list with its name and, next to it in grey, its etype (the actor type written to the level, e.g. `(babak)`), the **Spawn** button (⑤), a **Description**, and any choices to make before spawning, such as a **Variant**.
5. Click **Spawn**. The new empty is placed at the 3D cursor and selected.

The message bar says what the actor still needs. For example: "needs a path", "link it to a nav-mesh", or "prop — idle animation only, no AI/combat".

### Search, tiles and favourites

- **Search** looks at the actor's name, its texture group (typing `beach` finds every Sentinel Beach actor) and its etype (`babak` finds "Babak (Lurker)", and so does `ram boss` for `ram-boss`).
- **Category tiles**: click a tile to show only that category. Click it again to show everything. **Shift+click** adds or removes a tile, so you can show several categories at once. While a filter is on, a line under the tiles says "Showing N of M".
- **Favorites**: click the star at the start of any row to mark it. The **Favorites** tile then shows only your starred items. Favourites are saved in the .blend.
- **Sort** (the drop-down above the tiles): **Alphabetical**, or **Tpage Group** to group the actors by the game world their textures come from (Beach, Jungle, ...).

Each row shows the actor's name, its texture group in brackets, and its category on the right. Hover the name for the actor's info: its etype on top, the code files (`.o`, "GAME.CGO" when the game always loads it) and art groups (`-ag.go`) it adds to the level, and how many variants it has (and whether some load their own code / art groups).

The tiles are: Enemies, Platforms, Interactive Objects, Obstacles, Buttons and Doors, Visuals, NPCs, Pickups, Effects, Volumes, Triggers, Level Flow, Cameras, Custom Types, Favorites. Volumes, triggers, checkpoints and cameras are not actors. They have their own pages: [Volumes & triggers](volumes-and-triggers.md) and [Level flow](level-flow.md) and [Cameras](cameras.md). The Cameras tile also has one actor, **Camera animation**, which plays a camera shot ([Cameras](cameras.md#camera-animation-actor)). The **Custom Types** tile has **Custom type** (your own GOAL type, below) and, after it, this .blend's custom actors from the **OpenGOAL Actors** tab, by name ([Custom actors](custom-actors.md#placing-them-in-a-level)).

### Choices before spawning

Some items show extra fields in the box under the list:

| Field | For | What it does |
|---|---|---|
| **Variant** | Actors with several looks or kinds (crates, bridges, particle files, ...) | Which one to spawn. Some variants add a second **Option** list (for example a particle file's groups). You can change it later in Actor Settings. |
| **Crate type** | Crates | The crate's look and strength. |
| Sound picker | Sound emitters | The sound to play (see [Audio](audio.md)). |
| **Deftype name** | Custom type | The name of your own GOAL type (see [Edited actors & GOAL code](edited-actors-and-goal-code.md#your-own-types)). |
| Info lines | Some actors | "Needs 2 paths (path + pathb)", "Needs waypoints to patrol", "Prop — idle animation only", "Nav-enemy, needs navmesh and path". |

### From the Add menu

In the 3D viewport, press **Shift+A** and pick **OpenGOAL Object** at the bottom of the menu. A search opens with every actor. Actors with variants are listed once per variant, as "Actor — Variant". Pick one and it is added at the 3D cursor.

### Connecting to the selection

The add-on preference **Connect spawned actors to the selection** is on by default. When you spawn an actor, it gets linked to what was selected before you clicked Spawn:

- selected **curves** become its path (if it uses a path),
- a selected **nav-mesh** becomes its nav-mesh. If you selected an actor that already has a nav-mesh, the new actor links to that actor through **nav-mesh-actor** instead,
- a selected `VOL_` **volume** becomes its volume (if it uses one).

The message bar lists what was connected. Turn the preference off in **Edit › Preferences › Add-ons › OpenGOAL Level Tools** if you don't want this.

## The actor empty

Each actor is drawn as an empty with a shape and colour from the add-on's database (cube for platforms, sphere for most others, and so on). The colour shows the category. Custom types are small and yellow-green. A placed custom actor (OpenGOAL Actors tab) shows its own model as its preview, and its settings are those of its template ([Custom actors](custom-actors.md#templates)). Some actors whose rotation matters also show their axes. Some actors can only be turned around certain axes, and Blender locks the others for you.

You can move, rotate and scale the empty like any object. When it isn't 1, the empty's scale is exported for the actors whose code reads it, and on mod-base for any actor (as `scale-override`). **Developer Tools › Addon Settings › Build Settings › Scale export** changes this ([Developer Tools](developer-tools.md#build-settings)).

### Preview models

With the add-on preference **Preview Models** on (the default), a spawned actor gets a copy of its game model as a child, so you can see its size and look in the viewport. Waypoints of an actor get a see-through "ghost" of its model too. The models come from the game files the add-on extracted. If there is no model, the message bar says "No GLB for <etype>".

Other preferences for previews:

- **Select actors by their preview model** (on by default): clicking the model selects the actor. Turn it off to select the preview meshes themselves.
- Snapping never snaps a moved actor onto its own model. Other actors' models can still be snapped to. **Skip own preview with Ctrl snapping too** (on by default) also covers snapping with Ctrl while the snapping toggle is off; turn it off in very big files if clicking actors feels slow (each click then costs Blender a full scene rebuild only while the snapping toggle is on).
- A new actor appears at once and can be moved right away; a model it hasn't used yet loads a moment later (or when you let go of a drag). Each game model is imported once per install, then loaded from a small cache.

**OpenGOAL › Object Settings › Mesh Preview Settings** (with the actor or its preview selected):

| Option | What it does |
|---|---|
| **Refresh Model** | Rebuilds the preview from the actor's current variant and resets the offset. |
| **Preview Offset** | Moves the preview away from the actor's centre (only in Blender, not in game). |
| **Override Mesh** | Shows this mesh instead of the actor's model. Leave it empty for the automatic one. |

Some actors have a bigger special preview, such as the platform grid, race rings or extra models. These panels end with a **Show preview** checkbox. Turn it off and that preview is not built or updated, which helps in large scenes.

## Actor settings

![Actor settings](images/actor.png)

Select an actor and open **OpenGOAL › Object Settings**. The top shows the actor's name and category. A collapsed **Description** says what the actor is and how it behaves. The settings sit in sub-panels:

- **Actor Settings** (① in the Actor screenshot): the actor's own fields, with more sub-panels inside it (see below).
- **Custom Lumps**: extra raw data for the actor and the **Export as** field.
- **GOAL Code**: edited code and your own code blocks ([Edited actors & GOAL code](edited-actors-and-goal-code.md)).
- **Mesh Preview Settings**: see above.

### Where the fields come from

The add-on has no hand-made panel for every actor. It reads the game database (`jak1_game_database.jsonc`) to decide which fields and sub-panels an actor shows. An actor gets the panels listed on its own record and on its **parents** (the GOAL types it inherits from). For example, every floating platform gets **Sync** from `plat`. Each field has a label, a default value, and often a grey note under it that explains what it does and what the game does with it.

How the fields work:

- Choice fields show radio buttons, or a searchable drop-down when the list is long.
- On/off fields are toggle buttons.
- **Alt+click** a choice or toggle to set it on every selected actor that has the same field, the way Alt works on normal Blender properties.
- **Right-click › Copy to Selected (OpenGOAL, N)** on any field (text fields such as a Particle Spawner's Code file, Etype and Particle group; numbers; drop-downs; choices; toggles; game tasks with their custom text) copies the active actor's value to the N other selected actors that have that field. Blender's own **Copy to Selected** is greyed on most of these fields: they are the actor's custom properties, often not yet on the other actors (a field is written to an actor when its panel is first shown), or buttons. The entry also works on the add-on's other object settings (Export as, Path Mode ...). Ctrl+Z undoes it.
- Game task fields open a search with every game task and your own tasks, plus **Custom…** to type a name ([Tasks](tasks.md)).
- Object fields (an empty or a camera the actor uses) have **Pick** / **Change**, a clear button (X), and for empties a bin (clear and delete the empty, it asks first) and **Add Empty at Cursor**.
- Colour fields show **Set colour** until you set one.
- Height fields can have **Set to this actor's height**.
- Some fields are grouped in a collapsed sub-menu with a title.

### ⚠ counts

A panel header shows a **red count** (for example `2⚠`, ② in the Actor screenshot) when the actor is missing something it needs: a required field, a link, or a path. A **grey count** is a soft warning: it works, but does less than you probably want. Hover the count to see the list, or click it to open a popup where you can fill in what's missing. A missing required field also shows a red "Required: ..." line in the panel. See [The interface](interface.md#warnings-the--counts-and-level-audit) for how warnings work everywhere.

### Sub-panels of Actor Settings

Which sub-panels you see depends on the actor. The ones about this actor alone come first (Crate, Launcher Settings, Eco Door Settings, Platforms, Battle Controller, ...). The general ones follow in this order:

| Sub-panel | What it's for | Covered on |
|---|---|---|
| **Sync** | Timing of a moving platform along its path | [Paths & platforms](paths-and-platforms.md#sync) |
| **Path** | Waypoints and curves | [Paths & platforms](paths-and-platforms.md) |
| **Volume** | A trigger volume the actor uses | [Volumes & triggers](volumes-and-triggers.md) |
| **NavMesh**, **Nav Behaviour** | Enemy pathfinding, activation, aggro triggers | [Enemies & nav-meshes](enemies-and-navmesh.md) |
| **Game Task** | The task the actor belongs to (cells, flies, NPCs) | [Tasks](tasks.md) |
| **Movie Position** | Where a power cell plays its pickup animation | below |
| **Options** | The actor's option flags | below |
| **Entity Links** | Links to other actors | below |
| **Visibility** | Draw distance | below |

### Particle Spawner

A Particle Spawner (`part-spawner`) plays a particle group at its place. Its **Particle file** is one of the game's
level particle files (then pick its **Particle group**), **Custom** (your own file and group), or **This .blend's
particles (OpenGOAL Particles tab)**: a part group of this .blend (see [Particles](particles.md)).

- **Follow actor rotation**: the particles turn with the actor (their start offsets, velocities and accelerations,
  not the ones using the global acceleration like gravity). It exports as the edited part-spawner
  `subtypes/part-spawner-rot.gc`; not with Custom particles of another etype, or GOAL Code: Vanilla.
- **Preview particle** (a box at the bottom of Actor Settings): **Play** / **Pause** / **Stop** preview its group at
  its place in the viewport (see [Particles › Previewing](particles.md#previewing)). Actors that launch the game's
  particles from their own code (eco vents, eco blobs) get it too.

## Entity Links

Many actors work together with other actors: a button opens a door, eco platforms wake each other up, an orbit platform needs a partner. These connections are **entity links**. In the `.jsonc` they are lumps such as `alt-actor`, `next-actor`, `prev-actor` or `water-actor`.

**Object Settings › Actor Settings › Entity Links** (③ in the Actor screenshot) shows one fold per link name. Its
one-line header says what is linked: `alt-actor → ACTOR_door_0` (one object), `alt-actor  (3 linked)` or
`alt-actor  (not set)`; it is red while a required slot is empty. Click the header to open or close the fold (open by
default; Blender remembers it per link name). Inside, one row per **slot**:

- `[0] Partner orbit-plat *`: the slot number, then what the slot is for. `*` means **required**: without it the panel shows "Required — not set" in red and a red ⚠ count.
- `[0+] ...`: the `+` means the slot **allows multiple** actors (a list).

To link an actor:

1. Select the actor to link, then **Shift+click** the actor you're editing so it is the active one. (Or skip this and use the search.)
2. In the slot, click **Link → ACTOR_...**. You get one button per shift-selected actor (up to 6).
3. Or click **Search actor…** and pick any actor by name.

A linked slot shows the target with a check mark, a magnifier to select and frame it, and **X** to clear it. A type the slot doesn't expect still links, but is marked "(unexpected type)" and a line says what is expected. The **?** button next to the search lists every actor type that works in that slot.

For slots that allow multiple actors:

- **Add → ACTOR_...** adds one actor to the list.
- **Add all N selected (name order)** adds every shift-selected actor at once.
- **Edit order** opens a dialog: drag the grips, or select a row and use the arrows.

For `prev-actor` / `next-actor` chains, **Chain N selected by name (prev / next)** links the whole selection in outliner order: each actor gets the one before it and the one after it. **Edit order** lets you change the order first.

A few slots (for example the dark plant's neighbours) have **Connect all**. Select several of these actors, set **Max distance** and **Max links**, and each one is linked to its closest selected neighbours. The active actor's game task is copied to all of them.

**Other links** (collapsed at the bottom) holds the general slots every actor has, such as `alt-actor`, `prev-actor`, `next-actor` and `nav-mesh-actor`, when this actor isn't known to use them. They are there for code that reads them in less obvious ways.

**Add custom link** (inside **Other links**; every actor has the Entity Links panel for it) adds a link of your own,
for example for your own GOAL code: type its **Lump Name** (one word, e.g. `my-target-actor`) and tick **Multiple**
if it takes a list of actors. **Auto link selected (N actors)** (off by default; greyed out when no other actor is
selected) links the actors that were shift-selected when you clicked the button: with **Multiple** on every one of
them, with it off only the first (in name order; the dialog says *Multiple off: only the first is linked* and the
message bar warns that the others weren't linked). The link gets a fold like the other links, its header marked
**(custom)** with an **X** that removes it and its links. It is exported like the other links:
`"my-target-actor": ["string", "<actor name>", ...]`. A name the actor already has as a link is refused; a custom
lump row with the same name replaces it at export.

**Actor linked on N entities** (collapsed, at the very bottom; only shown when something links to this actor) lists
the actors and volumes whose links point at it: one row per link, with the link's name (`alt-actor`, `volume` ...)
and a magnifier that selects and frames that object. The arrow button in its header selects all of them at once.
It works like the "Used by" lists of a path curve or a nav-mesh.

### Renaming a linked actor

Links store the actor's name, and they **follow a rename**: rename an actor with F2, in the Outliner, or with the
[Rename Actors](object-controls.md#rename-actors) tools, and every entity link, volume link and field that pointed
at the old name points at the new one. The same goes for cameras (their `_ALIGN`, `_PIVOT`, `_LOOKAT` helpers),
checkpoints (their `_CAM`), nav-meshes and helper empties such as a launcher's `DEST_` or a camera's look-at
target.

What is named after the actor is renamed with it: its waypoints (`<actor>_wp_00` ...), its preview, its path curves
(`PATH_<actor>_path`) and its movie positions (`MOVIEPOS_<actor>_00`). [Custom Lumps](#custom-lumps) rows that
contain the actor's old game name (`<nick>-babak-1`, as a whole word) get the new one. GOAL code in Blender text
blocks is **not** changed: the message bar says which text mentions the old name, so you can edit it yourself.

Renaming `ACTOR_babak_1` to `ACTOR_hopper_1` doesn't turn it into a hopper, and a name without `ACTOR_<type>_` is
no longer exported as an actor: the links still follow, but you get a warning (also shown in red at the top of its
Entity Links panel).

## Options

**Actor Settings › Options** holds the actor's option flags (the `options` lump, from the game's `fact-h.gc`): for example **Has power cell** (drops a cell when killed), **Wrap phase** (for platforms) or **Vent blocked**.

- **For this actor**: the options this actor's code is known to read.
- **Other options**: more options this actor shows.
- **All options (N more)**: every other flag, collapsed. Actors can use options in less obvious ways (for example through the pickups they spawn).

## Visibility

**Actor Settings › Visibility** › **Vis distance (m)**: beyond this distance the actor stops being drawn. `-1` (the default) means the engine default.

## Movie Position

Power cells, and actors that give a power cell, have **Movie Position**: where the cell plays its pickup animation. It is an arrow (cone) empty. Its rotation is the direction Jak faces.

| Button | What it does |
|---|---|
| **Add Position** | Adds a cone empty at the 3D cursor (or at the actor with **At Actor Position** on). |
| **Link → <empty>** | Uses a shift-selected empty. |
| **Search empty…** | Picks any empty by name. |
| X | Removes the position from the list (the empty stays). |
| Bin | Removes it from the list **and deletes** the empty (it asks first). |
| **Victory animations not to use (movie-mask)** | 8 toggles. Turn on the animations the cell must not pick (for example one that clips through a wall). |

With no position set, the game uses its default spot. Some actors use several positions by number, so the list order matters.

## Game Task

The **Game Task** sub-panel sets which task the actor belongs to (for example which power cell it gives). See [Tasks](tasks.md).

## Custom Lumps

A **lump** is one named value in an actor's `.jsonc` entry (`"vis-dist"`, `"alt-actor"`, `"options"` ...). The panels write the lumps they know about. **Object Settings › Custom Lumps** (⑤ in the Actor screenshot) lets you add any other lump by hand.

1. Click **Add**.
2. Type the **Key** (the lump name), pick the **Type**, and type the **Value**. Separate several values with spaces.
3. A row with a problem shows a red dot, and a line under the list says what's wrong ("empty value", "not valid JSON ..."). If your key is one the add-on writes itself, a note says that your row overrides the add-on's value.

**Remove** deletes the selected row.

To add, edit or delete a lump on many actors at once, or turn one into the actor's own setting (a field, a path, entity links), use [Object Controls › Custom Lump Tools](object-controls.md#custom-lump-tools).

| Type | Value |
|---|---|
| `float` | Plain numbers, e.g. `4.0 0.0 0.15 0.15` |
| `meters` | One distance in metres |
| `degrees` | One angle in degrees |
| `int32` / `uint32` | Whole numbers (signed / unsigned) |
| `enum-int32` / `enum-uint32` | A GOAL enum, e.g. `(game-task village1-yakow)` or `(fact-options has-power-cell)` |
| `vector4m` | `x y z w`, each in metres |
| `vector3m` | `x y z` in metres (w = 1) |
| `vector-vol` | `x y z radius_m` |
| `vector` | `x y z w` with no unit scaling |
| `movie-pos` | `x y z rot_deg` |
| `water-height` | `water wade swim flags [bottom]` |
| `eco-info`, `cell-info`, `buzzer-info` | Pickup data, e.g. `(game-task none)` or `(game-task none) index` for a scout fly |
| `symbol` | A GOAL symbol, e.g. `thunder` |
| `string` | Text, several separated by spaces |
| `type` | A GOAL type, e.g. `process-drawable` |
| `plain-text` | Written to the `.jsonc` exactly as typed (must be valid JSON) |

### Lump Reference

**Custom Lumps › Lump Reference** lists the lumps the add-on knows for this actor. They are grouped as "(this actor)" and "From parent: ..." with their type and a description. Click **+** on one to add it as a Custom Lumps row.

### Export as

The **Export as** field at the top of Custom Lumps exports the actor as another etype, for example your own child type of it. Everything else (its settings, art group, code and textures) stays the spawned actor's. Leave it blank to use its own etype. This is mainly for [your own GOAL types](edited-actors-and-goal-code.md#export-as).

## Export As: a mesh full of actors

Select a plain mesh (not an actor, volume or nav-mesh) and open **Object Settings › Export As**. Search for an entity type and click it. At export, **every vertex** of the mesh becomes one actor of that type, using the mesh after its modifiers. Add an Array, Subdivision or Curve modifier to change how many there are and where they go, without touching the mesh. The panel shows how many actors you'll get. The mesh moves to the level's **Export As** collection. The X button clears it.

Only pickups (orbs, scout flies, ...) and props (actors that only play an idle animation) are offered here.

## Object Controls tools

**OpenGOAL › Object Controls** works on the whole selection, actors or not. All its tools are explained on the [Object Controls](object-controls.md) page. The ones you'll use most with actors:

- **Duplicating and deleting.** Shift+D / X or **Duplicate** / **Delete** give copies proper names (`ACTOR_babak_3`) and their own preview, and deleting cleans up previews, helpers and volume links. See [Frame, Duplicate and Delete](object-controls.md#frame-duplicate-and-delete).
- **Convert Entities** turns the selected actors (or empties, or any objects) into another actor type in place, keeping what still applies. See [Convert Entities](object-controls.md#convert-entities).
- **Set to Floor** drops the selected objects onto the ground below them. See [Set to Floor](object-controls.md#set-to-floor).
- **Rename Actors** selects every actor of the level, renumbers the selected ones like new spawns, finds and replaces
  in their names, or renames one; links follow. See [Rename Actors](object-controls.md#rename-actors).
- **Distribute Along Curve** places the selected objects along a curve. See [Distribute Along Curve](object-controls.md#distribute-along-curve).
- **Custom Lump Tools** adds, edits or deletes a custom lump on every selected actor, or converts one into a field,
  a path or entity links. See [Custom Lump Tools](object-controls.md#custom-lump-tools).
- **Export Selected Definitions** writes the selected actors, cameras, checkpoints and load boundaries as the level files would, to paste elsewhere. See [Export Selected Definitions](object-controls.md#export-selected-definitions).

---
[← Previous](geometry.md) · [Guide index](README.md) · [Next →](paths-and-platforms.md)
