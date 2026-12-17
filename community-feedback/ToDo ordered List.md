# Ordered Priority features and fixes
Features and fixes to work on, have been ordered and can be checked out when they've been dealt with and tested.
Once a feature is part of a release, it'll get removed from here.

---

## Proximity to base level load-boundary check
Level audit that warns when custom levels are crossing/near base game load boundaries.
Can use both the level's boundary sphere and proximity to checkpoints. If either of those are within 50 meters of an existing base game level load boundary, the audit should give a warning. The warning would tell you which checkpoint is closest to a load boundary or if a load boundary is simply touching of the b-sphere.
Also put that warning in the warning filter in the settings with the other ones so that users can hide that warning in case they know they're close to existing levels on purpose.

---

## level and vis-nick picker
Whenever you have to select a vis or level name. It should list every existing vis and level from the base game plus the ones existing in the blend file as well as using the main project file to also include ones that exists in other blend file or have been manually added. But also always still have the option to manually enter a custom string.
Displayed vis names in the list should have full level name in parenthesis next to it as some might not be obvious.

---

## Custom Cell animations
Lot of actors have cell animations that come out at the end. Being able to create custom one of those would be pretty nice. I'm guessing they work in a similar way to pov-camera animations. It could be added in a similar way to those as a custom actor template. There should also be ways to open/close the cell as a lot of those animation do so. I'm unaware of how they works specifically so there'll need to be a bit of research. 
Once these are made, they should become available for actors that have a choice of cell animations. Such as race-rings and others, the same way custom pov-camera animations are.

---

## repl mirror in blender
(this section is under construction)

---

## Visual overlay for 1 to 1 rendering
(this section is under construction)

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