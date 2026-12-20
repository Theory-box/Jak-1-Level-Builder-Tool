# Ordered Priority features and fixes
Features and fixes to work on, have been ordered and can be checked out when they've been dealt with and tested.
Once a feature is part of a release, it'll get removed from here.

---

## Actor rename and links (in main)
### Actor rename breaks link
At the moment, renaming an actor break links as other actors will keep the link with the old name. Renaming an actor should rename it in all its links too.
### Where this actor is linked
Inside of an actors "entity links", at the bottom, under "other links", there should be another collaspible menu when an actor is being referenced elsewhere "Actor linked on X entities". Opening up it would show the list of the actors or other entities that use this actor in its links, with a button to select them. Same way you can see what is connected to a path, volume or nav-mesh. 
### Rename tools
In "Object controls" a new sub menu for renaming many actors at once.
- `Select All actors` Button that select all actors in the level
- `Auto Rename` This would rename all selected actors automatically by removing any extra things in their name other than `ACTOR_<etype>_` and add the numbers the same way they'd get added if you were adding an actor of that type (counting up from existing ones.)
- `Find and replace` a Find and replace feature for every selected actors, not counting `ACTOR_<etype>_`, only what's after. With a toggle for regular expressions.
- `Rename single actor` Option to rename a single actor, the active one if multiple are selected, ignoring `ACTOR_<etype>_` like other renaming options.

---

## Exporting a single level re-order in files (in main)
When exporting a single level in a project with multiple levels, it put moves that level's info from `load-boundary-data` and `level-info` on top of other levels and re-order things, which is not ideal as it keeps reordering stuff and showing changes in git when no "real" change was made.
Doing an export all levels put stuff back in their intended spot. It'd be ideal if exporting a single level wasn't moving it as such. 

---

## Proximity to base level load-boundary check
Level audit that warns when custom levels are crossing/near base game load boundaries.
Can use both the level's boundary sphere and proximity to checkpoints. If either of those are within 50 meters of an existing base game level load boundary, the audit should give a warning. The warning would tell you which checkpoint is closest to a load boundary or if a load boundary is simply touching of the b-sphere.
Also put that warning in the warning filter in the settings with the other ones so that users can hide that warning in case they know they're close to existing levels on purpose.

---

## level and vis-nick picker (in progress)
Whenever you have to select a vis or level name. It should list every existing vis and level from the base game plus the ones existing in the blend file as well as using the main project file to also include ones that exists in other blend file or have been manually added. But also always still have the option to manually enter a custom string.
Displayed vis names in the list should have full level name in parenthesis next to it as some might not be obvious.

---

## LF/CRLF line endings
In github desktop on my main project I have a warning on some, but not all, files that says `This file uses 'LF' line endings, but Git is configured to convert them to 'CRLF' the next time the file is checked out.`
What is that issue exactly about and should it be resolved within the addon? Maybe a setting to choose between the modes which default to the ones that jak-project/mod-base uses would be helpful to avoid this issue.

---

## Sort & Clean collection options
Right of the ´Sort & Clean´ button in `Level/collection` Have another button to change settings for the Sort & clean:
- `Geometry` Checkbox, on by default. If off, ignores geometry while sorting & cleaning.
- `Spawns` Same for checkpoints 
- `Triggers` Same for triggers 
- `Spawnable` Same for spawnable
- `Preview mesh` Same for Preview mesh
- `Waypoints` Same for waypoints/curves
- `Cameras` Same for cameras 
- `Paths` Same for paths 
- `NavMeshes` Same for NavMesh 
- And any other category I might be forgetting
- `Don't sort from disabled collections` Checkbox, on by default. If on, the sort & clean doesn't touch objects that are inside of disabled for export collections
- `Don't sort into disabled collections` Checkbox, off by default. If on, the sort & clean doesn't place objects that  inside of disabled for export collections
  - `preview mesh` collection is set to being disabled for export by default at the moment, which is a relic from before the level geometry had its own export. This isn't needed anymore and with those settings, would mean preview mesh might not get sorted and cleaned. So preview mesh can be removed from the "disable export" by default unless that has some other impact I'm not aware?
- `Objects outside of levels` off by default, if on, the sort & clean will also take objects that are not part of any level in the blend file. This should have a warning when turned on because people might have a lot of things outside of their levels they don't want to be sorted inside of the level.

---

## Custom Cell animations
Lot of actors have cell animations that come out at the end. Being able to create custom one of those would be pretty nice. I'm guessing they work in a similar way to pov-camera animations. It could be added in a similar way to those as a custom actor template. There should also be ways to open/close the cell as a lot of those animation do so. I'm unaware of how they works specifically so there'll need to be a bit of research. 
Once these are made, they should become available for actors that have a choice of cell animations. Such as race-rings and others, the same way custom pov-camera animations are.
An extra setting for race-ring's animation would also be useful as the last ring's quat can't be edited right now from the addon so you don't have control of the rotation of the animation.

---

## repl mirror in blender
(this section is under construction)

---

## Visual overlay for 1 to 1 rendering
(this section is under construction)

---

## Custom cutscenes
(this section is under construction)
Custom cutscenes are different than custom animation. While you could technically have a custom actor with joint animations, play those as well as some pov-camera. You'll quickly be limited by those for cutscenes. The cutscenes in the game use a different format that's read from the disc when you play it so they can be much bigger, compared to actor's joint animation which are loaded in memory with the level.
It is very possible there need to be changes in the main project itself to even be able to import cutscene data into the game so this feature might be on hold until that's made possible.
This would need quite a bit of research but here's some features that I'd like to see:
- Ability to use existing NPC/actors as well as custom ones. Cutscenes shouldn't need to export their model, just the animation data.
- Ability to use existing shapekeys from existing NPCs as well as them on custom actors.
- Multiple npcs/actors within the same cutscene
- Camera animated directly within the cutscene itself too
- Effects/event at specific times in the cutscene. Such as playing a particle or playing an ingame sound
- Different conditions to be able to play the cutscene
  - Auto play by distance
  - Cells requirement
  - Task requirement
  - Triggered by another actor
    - Also having like a custom "NPC" actor that you can link the cutscene to for a "press 0 to talk" with ability to have different cutscene based on task completions and such
    - basic "cutscene trigger" so you can place the area where it'll trigger with the above settings
- Audio integration, pointing to an mp3 file (might need mod-base for this to work seamlessly)
### Implementation ideas
This would be another tab same as for the particle and actor builder.
At the top you'd have the cutscene list, similar to the custom actor builder. With a button to export the cutscene. Then when one cutscene is selected, different menus:
- Settings; general settings for the cutscene. Such as the main audio file
- Actors; List of the actors that are part of the cutscene. With options to import base/custom ones. When importing one, the model would get imported with its armature to be animated.
- Camera; Menu to create the camera rig and select it
- Effect; List to add different effect with specific setting for each type and a setting for the time and position
Cutscenes could use the action system of blender, as opposed to the NLA tracks for actor. As you'd only need to have one action per cutscene and all objects that are part of the cutscene could have the same action.

---

## Modifiers on actors (mirror/array/scatter/etc)
(this section is under construction)
  - Ability to either directly use the modifier of blender on the actor empties or have our own menu for it in object controls
  - When some modifier are present, the addon would export copies of the actors as well depending on the 

---

## Better Linux support
(this section is under construction)
I need to re-test latest versions of the addon on linux to make sure these points are correct.
Some features don't work directly within linux (opening terminal on its own, doing the (mi), starting the game)

---

## 
(this section is under construction)

---