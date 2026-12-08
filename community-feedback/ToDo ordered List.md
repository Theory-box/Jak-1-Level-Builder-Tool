# Ordered Priority features and fixes
Features and fixes to work on, have been ordered and can be checked out when they've been dealt with and tested.
Once a feature is part of a release, it'll get removed from here.

---

# Custom Tools and actors

---

# Others

---

## load-boundary blender visual fix
Not sure if this because something that was left in another branch but the visual for load-boundary isn't working and all my load boundary are completely invisible. It's possible it might have to do with Blender version changes with geometry nodes as well. The geometry node should be setup to work on all supported blender version. Maybe it would be possible, instead of geometry node, to use a modifier setup which wouldn't break between blender versions.

---

## Part file rename
Same as the -obs option to be renamed, an option to rename the built part file of the level so it doesn't delete/overwrite an user made one

---

## Add custom entity link directly on actors
Option at the bottom of entity link in the "other links" for "Add custom link". When pressing it, it give you an option for the name of the custom link, and an option for multiple or not.

---

## lt-nav-mesh setup breaking
I'm currently in the process of moving all my TFL setup into the addon. I've exported once with the nav-mesh system to current (entity.gc) by mistake. Then wanted to switch to the custom-nav (TFL). Doing so didn't create and build the main file as well as set up the line in entity.gc:
- `game.gp` Missing the line `(goal-src "levels/level-tools/lt-nav-mesh.gc" "process-drawable") ; og-level-tools`
- `game.gd` Missing the line `"lt-nav-mesh.o" ;; og-level-tools` 
- `entity.gc` Missing:
```lisp
;; [OpenGOAL Tools] BEGIN custom-nav-mesh
;; custom-nav system: the setup is in levels/level-tools/lt-nav-mesh.gc
(define-extern lt-custom-nav-setup (function entity-actor none))
;; [OpenGOAL Tools] END custom-nav-mesh
``` 
  - and: `(lt-custom-nav-setup this)` in the birth! method
- `lt-nav-mesh.gc` Missing the whole file 
I manually added all of those, which got it working. But then, rebuilding removed all of it. Even tho my setting is set to the custom-nav in developer tools.

---

## Export without GLB
Option to export without exporting the GLB for quick code/json-only changes when you have a very large level to save some time on testing. "No GLB" option, right of "Quick level export"

---

## Import from goal code non-enum
Importing actors without an enum, specifically for game-task put the number back as if it was an enum so it'll write:
`"game_task": "(game-task 127)"`
instead of
`"game_task": 127`
Failing the build. 
When importing these direct values, the values in the settings should either be exported the same way. Or there should be a checkbox next to the value to export it as a direct value. (and auto check it if it's detected when imported)
Only have that option if it's a custom number.
---

## Custom model in "always include"
Add a section for custom_models for custom art groups in the "always include" file and template

---

## Mesh menu based on the type only
A mesh that's a load boundary still show collision and navmesh menu. If a mesh has been set to a specific type (ocean, preview, load boundary, etc) only the menus relevant to that type should be visible.

---

## Visual overlay for 1 to 1 rendering
(this section is under construction)

---

## Auto sort spawnable in more categories
The addon should create more categores, at least once per category that exists in the "spawn object" panel. Then a few more for a few types that have a lot of actors such as crate and money for pickups. Particles for effects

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

## -
