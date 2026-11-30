# Ordered Priority features and fixes
Features and fixes to work on, have been ordered and can be checked out when they've been dealt with and tested.
Once a feature is part of a release, it'll get removed from here.

---

# Custom Tools and actors

## Custom art group/actor/camera implementation
(this section is under construction)
It is possible to create your own actor fully from scratch for opengoal even with custom art group and animation. The process can be a bit cumbersome both on the blender side and opengoal side.
Let's first starth with researching the topic to see what's needed from the blender side as well as the opengoal code side of things.
### Ideas for implementation
#### Templates
Since advanced actors will need some coding on the user's part. I'm thinking of having a few basic templates that could be used. Such as:
- Art-group (would only export the art-group to be generated in game.gp as well as the skeleton description)
- Basic Process-drawable (would create a child of process-drawable with the basic code and one idle state)
- Platform (would be a child of plat with the custom model, maybe a few extra could be added too for more controllable platforms)
- Camera animation (This would just create the art-group for a camera animation to be used by pov-camera)
- Nav enemy (a child of nav-enemy with all its settings available in blender directly)
- Collectable (Basic collectable item, can be collected but doesn't directly have something that's setup to do when it's collected. But the template is there for those events)
- Crate (child of crate, settings for what can destroy it)
- Button (child of base-button)
- Door (with all the different doors feature available)
#### Collection and menu setup
These actors wouldn't be directly part of levels so a fully new side panel could be added for this under the "OpenGOAL" one called "Custom Actors". So all the tools related to this would be separated.

This menu would be setup in a similar way to the "opengoal" panel, with a menu at the top to create and switch between different custom actors, a menu to export current/all custom actors, a setting menu for that specific actor where you choose the template type and all its other settings and other setting as needed, art-group for each art-group that'll be part of that new actor and its specific settings.

When a new actor is created it'd create a new main collection for all custom actors and then a sub collection for that specific actor. As well as needed other collections inside.

---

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

If possible, instead of creating a database for this, we could maybe include parser for the -part files directly in the addon so it's able to read them directly for those two features above. Then we'd only need to point toward each of those part files in the database instead of writting them all down.
### Implementation
#### Menu
#### Particle Group
#### Particle
#### Commands and flags

---

# Others
## Audit
Audit has already ran for most categories so we can continue from there. Leftover categories to still check are: import tools, versions / update system, texture source, sky, vertex export, light baking and the remaining panels.
### Generated main project file
A lot of issues can come from working with different blend files on the same project, because each of them is unaware of what was done by the others. One way to fix this would be to have one single text file that all of the blend files read from and write into.
The file would be a list of everything that each blend files need to keep track of. Such as, which levels they made, what's the id of the levels, the base aid for each levels, which load boundaries it has made, which nav-mesh, etc. So that one blend file wouldn't overwrite those part of the files that were generated by another blend file.
It can also help to fill in custom actors/mood/ocean/particles group and id/etc made from one blend file onto another blend file of the same project.

Each blend file would have their own separated part in that file so when they generate or modify it, they don't change anything from other levels in there.

If it's well organised and easy to read for human too, it'd allow for users to note down custom information too. For example, levels that weren't made with the addon too so the new levels can work around them without the addon telling you there's levels it doesn't know about in the project folder. Also could let you add your custom actors not made on the addon. (not as important since those can be added via a custom database but would still be a nice bonus).

Maybe we can even have a function somewhere that generate all of that data from existing level and files in the addon somewhere to generate it once.

In the blender's addon "Level > Settings > Project Settings" we can add a new setting that indicate what name does this blend file uses in that main project file so it's editable in case users change the name of the blend file. This name could also be used for other files that are generated and using the blender name. If left out blank, it just use the file name as before for both.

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
