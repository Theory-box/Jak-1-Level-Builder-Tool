# Ordered Priority features and fixes
Features and fixes to work on, have been ordered and can be checked out when they've been dealt with and tested.
Once a feature is part of a release, it'll get removed from here.

---

# Custom Tools and actors

## Creating custom Particles tool
(this section is under construction)
While the game already has a lot of particles to choose from, making your own allows for a lot more diversity, however, making you your own means writting particle code that's very unintuitive. The goal would be to make a particle builder directly within blender which is more intuitive and allow you to visualise how each particle would look like before even starting the game.
### Research
Once again, I'll write what I know about particles and you can do your own research as well. The rest of this will be based from my own understanding so it might need some editing if I've miss understood something.

When creating a particle, the main thing is the particle group made with `defpartgroup` and it's name, it has a unique `id` in the whole game. Also has `bounds` which is a static sphere generated for the size of the particle effect (I think for rendering but not 100% sure).

It can also have a few other general settings for the whole particle group such as: `flags`, `duration`, `linger-duration`

And most importantly `parts`, this is where the group will spawn its particles. Each part has an id, `sp-item` which point to a specific particle. One group can spawn multiple versions of the same particle. Each have a bunch of its own settings and flags to determine how it'll spawn, if it'll be on a period, how fat away from it fades, etc.

Each particle itself is defined with `defpart` plus a number for its ID (same number used in the parts when called from the partgroup).
The rest of the part is its `init-specs` which determine all of the parameter for that particle. Not all parameters need to be set.
Here's a list of some of those parameter (I might have missed some)
- `texture`: if the particle is visible as a texture, it'll be set here
- `birth-func`: function it uses as it spawns
- `num`: The number of particles it'll spawn per frames
- `x`, `y`, `z`: For the position the particle will spawn
- `rot-x`, `rot-y`, `rot-z`: Initial rotation
- `scale-x`, `scale-y`, `scale-z`: Change in scale of the particles over time
- `r`, `g`, `b`: The color of the particle
- `a`: The transparency of the particle 
- `omega`: To move the center of rotaton of the particle (not sure)
- `vel-x`, `vel-y`, `vel-z`: Velocity of the particle to move it
- `rotvel-x`, `rotvel-y`, `rotvel-z`: Velocity of the rotation
- `accel-x`, `accel-y`, `accel-z`: Change in the acceleration over time
- `fade-r`, `fade-g`, `fade-b`: Change in color over time
- `fade-a`: Change in the opacity over time
- `friction`: Slow down of particles over time
- `timer`: How long the particle stays alive
- `flags`: Flags to change the particle's behaviour
- `func`: Function the particle run through on every frame
- `next-time`: Time before it switchs a particle's specs to another one
- `next-launcher`: Which particle's specs get used after `next-time`. When a particle goes to its next-launcher, its specs are changed from the ones that are in that new part. But only the ones that are written down so it keeps all other the same. A same particle can go through many different parts with next-launcher to keep changing it over time

All of these specs need to be written down in one specific order (not exactly the one written here)

Anything that has a numerical value can be set a single value, so it's always the same. 
Or can be set randomly with two values 1st being the starting value and then 2nd one the range. For example (meters -0.4) (meters 0.8) would means they can start at -0.4 then go 0.8 higher than that, which means up to 0.4.
There can even be 3 values to set the step size the random values can pick from. 
For example (meters -0.3) (meters 0.6) (meters 0.1) will only spit these values: -0.3, -0.1. 0.1, 0.3. (might be miss remembering and it's the 2nd value and not the 3rd that determine the step)

Some notable things with those, for example, for the heat wave effects some particles have, those are done by not setting any texture in the specs and setting the rgb values to much higher values than when setting them up for colors
### Particles database or parser of -part files
Before making the actual implementation of the particle builder. We should build a database of the existing particles. This could be done in a different file than the main database as it would increase its size by a lot otherwise. It'd use the existing particle group we've already taken out.

The goal is to be able to directly use any of those existing particles as a template for the tool so it would fit all of the fields directly and then makes it easier to edit them out instead of creating only from scratch.

A second use for this, would be to able to set it so your level doesn't need to include all of the -part files in case you just use one particle group from many files. Then it'd be able to just create your own -part files for your level which would include every particles used in the level and not having to include multiple other level part files. 
This would need to be able to automatically assign part and partgroup ids.

If possible, instead of creating a database for this, we could maybe include parser for the -part files directly in the addon so it's able to read them directly for those two features above. Then we'd only need to point toward each of those part files in the database (could maybe even add other files with particles in this since it wouldn't make the database that much bigger) instead of writting them all down.
### Implementation
Same as for the the custom actors, this should be its own complete new side panel menu called "OpenGOAL Particles". 
#### Menu
Top menu Will have two lists "Part files" and "Part groups". Then depending on which one you select, you'll get different options.
#### Particle Files
This would just be ways to group a lot of particles together, to create a <name>-part.gc file the same way base games have a bunch of -part files. Selecting one would highlight all the part group that are part of it, but not hide the other ones. Because some part group might not always be part of a part file.
As well as highlighting part groups part of this file, selecting a part file would have another panel under showing info about that file such as "This part file contain X particle groups and Y particles". Option to rename it, options to make it so it's either always loaded or only loaded when one of its groups is added in a level.
#### Particle Groups
In this list, you'd have the actual part groups. Button to add a new one, delete. If a group is part of a file, that name would also be there on right of it. When searching through group, you should be able to put the name of the files they're part of too to filter them. Since you could be creating a lot of part groups.

The button to add a new one would give an option to start from a template (selecting any existing particle in the game which then would generate all the particle group info as well as all the used particle)

When selecting a part group it's options will show up:
- Name
- File it's part of (list of the existing particle files made above)
  - Also would have an option to select "none" if you want a particle to be used in a custom actor for example, then the particle code would be copied over in that actor file.
- Option to export the text definition for that particle group. With selection for the part group id and the start particle id

Then the options for the particle groupd directly:
- id (leave blank for automatic)
- flags (collapsible with checkboxes for all the existing flags)
- bounds (automatic or manual, manual give you the 3 position and size values to note down)
- duration (leave blank to not include)
- linger-duration (leave blank to not include)
- any other options I might have missed

Then the parts list that this part group spawn:
- buttons to add/remove parts here, adding one would be from the list of particles under. With an option to "create a new particle"
- Selecting particle in this list would give options under for:
  - flags
  - binding
  - fade-after
  - falloff-to
  - any other options I might have missed
It would also automatically select that starting particle in the next menu
#### Particle
Top of this menu would have all existing particle inside the file, button to add/remove some. As well as a button to import all particles in that list from a file or from all files (from the list in the database, using the parser)

When selecting a particle here, or from the particle group parts.
All of its init-specs would appear under it, as well as its id (left blank for automatic) and a name, the name isn't used in the export but would be used to be able to link particles together with the "next-launcher" option. 

For particles imported from the base game, we can put their imported ID as the name while leaving their id blank so it's still automatic. That way they all link up correctly but you can export them with their own id so they don't conflict with existing ones, expectially if you edi them/

As there's a lot of init-specs particles can use, they should only display the ones that it's actually using and in a collapsible menu. Then each have their value + a button to delete it. Then a button at the top to add specs. It'd give you a searchable menu of all the specs. For each value that have multiple (such as rgba, all things with xyz, etc) there should also be an option that add all 3/4 of those values at once.

The texture selection should spawn a popup menu similar to the texture import. With a checkbox "limit to particle textures" on by default.

If a particle has a "next-launcher" set. This particle definition should also be visible right under, with all the same options and such
#### Commands
Commands will need to be looked through all particle codes to find all existing ones to make them available. Some are commands for the group, some for the particle birth or that works on the particle as all time. A small description of what each ones do should also be added.

We might also think of non existing ones that could be useful to add.

When a command is added, it should be included in the particle file or the other actor using it. Unless it's a command that's already in an always loaded file. So those should be marked as such.
#### Preview Particle
This will probably be the hardest part of implementing this. Since editing particles is very complexe and a lot of dials to edit. We need to have a preview visualisation of what they'll look like directly within blender. So the whole particle spawner and behaviour needs to be rebuilt to work in blender. Including all of the flags and commands.

This panel would have a couple of buttons:
- Preview current particle group
  - Play button
  - Pause button
  - Stop preview
Then different ways to select what particle to preview:
- If you've last clicked on a particle group in the particle edit, it'd preview that one
- If you've selected a particle actor in the 3D scene, it'd preview that one
- And a double drop down to select any already existing particle file and particles to preview those instead of
With an info text on which particle group/actor is being selected to get previewed.
The preview would then center around the 3d cursor, unless it's of a placed particle group, then it would display where it's placed. So users can visualise how that exact particle will display.
Each particle actor should get a new "preview particle" in its settings as well so you can directly preview them without having to switch to the particle panel.

---

# Others
## Custom Actor additions
### Buttons
- More ways to select what activate the button:
  - Punch (for a button on a wall)
  - Uppercut (for a button on a ceilling)
  - Yellow eco shot (for activating a button through a distance)
  - Red eco (This + specific attacks determine which attack with red eco works. For ex: Red eco + flop means only a flop while having red eco activate the button)
  - Nav enemy (walking on the button)
- Particles/sounds/animations for "idle", "pressing" and "pressed"
  - if no animation for "pressed" is selected it just stays at the last frame of the "pressing" animation

---

## Navmesh utilities to link actors
In the object setting when selecting an navmesh
- Add all selected to active navmesh button
  - Show a list of all the actors that can connect (both nav actors as well as any actor that can have a navmesh actor to be avoided)
  - Allow you to remove actors in that list or move an actor to the top slot (top slot will get the direct link to the navmesh while other get linked to that actor, unless one already is linked)
  - If already has one linked, all other actors gets connected via navmesh actor link. If not, one get normally linked and other get link to that actor
- Find all actors on the navmesh
  - Scan close by actors from the navmesh itself to see any actor that could interact with it (both navenemies but also other actors that need )
  - Has a value to select how far away from the navmesh the scan will search through for actors. Default to 5 meters

---

## Exported object file name
Being able to change the <level-name>-obs.gc file name in settings. In case users have made their own -obs file and don't want it to be overwritten by the addon. Leave it blank for the auto name. Put the setting in level > settings > others.
And also a warning under that if the addon detect an -obs file it'll overwrite that it didn't write itself.

---

## Path utilities to link actors
Same as the navmesh utility described above. Shows when any curve is selected, even if it's not a path yet. In the object settings in a "path" submenu. The same way navmesh show on any mesh even if they haven't been converted yet.
Then have all the same settings as the navmesh utilities described above but for path and linked path-actors.

---

## Scale mod-base options
Let's have multiple settings for exporting scale, can be in the developer tools > addon settings. Mod-base has a built in feature already for scaling process-drawables in `entity.gc` to scale any actors with a `scale-override` res-lump.
So let's have these settings:
- Scale export:
  - Only on supported actors 
    - actors that do use the scale in their own code would be the only one that get their scale exported
    - default if using a main release or jak-project dev
  - Export as scale-override 
    - Still use scale for the supported actors 
    - any other actor with scaling get it exported as a scale-override
    - default if using mod-base
  - Export as scale on all
    - current way it works

---

## Nav-sphere button to add all selected at once
Under the New and add empty button, also show a button "add all selected" and under a list of which sphere will be added. This should list both the nav-sphere already made with the addon as well as other empties that aren't set to being an actor or another addon use.

---

## Geometry auto-sort
Geometry that's already in a geometry collection shouldn't be moved to inside the "solid" collection, people that have their own setup in geometry will have it mess up by that.
The collection it moves meshes should simply be changed to the main "geometry" collection so it should solves the issue without having to create a special case.

---

## Level auto switching
Setting in developer tools > addon settings. Make the current level auto switch when selecting an actor/checkpoint/load-boundary/geometry/etc that's part of a different level. Make the setting off by default.

---

## Visual overlay for 1 to 1 rendering
(this section is under construction)

---

## Modifiers on actors (mirror/array/scatter/etc)
(this section is under construction)
  - Ability to either directly use the modifier of blender on the actor empties or have our own menu for it in object controls
  - When some modifier are present, the addon would export copies of the actors as well depending on the 


## Better Linux support
(this section is under construction)
I need to re-test latest versions of the addon on linux to make sure these points are correct.
Some features don't work directly within linux (opening terminal on its own, doing the (mi), starting the game)

---

## -
