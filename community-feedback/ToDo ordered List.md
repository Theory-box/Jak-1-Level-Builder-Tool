# Ordered Priority features and fixes
Features and fixes to work on, have been ordered and can be checked out when they've been dealt with and tested.
Once a feature is part of a release, it'll get removed from here.

---

## load-boundary blender visual fix (on main)
Not sure if this because something that was left in another branch but the visual for load-boundary isn't working and all my load boundary are completely invisible. It's possible it might have to do with Blender version changes with geometry nodes as well. The geometry node should be setup to work on all supported blender version. Maybe it would be possible, instead of geometry node, to use a modifier setup which wouldn't break between blender versions.

---

## Part file rename (on main)
Same as the -obs option to be renamed, an option to rename the built part file of the level so it doesn't delete/overwrite an user made one

---

## Add custom entity link directly on actors (on main)
Option at the bottom of entity link in the "other links" for "Add custom link". When pressing it, it give you an option for the name of the custom link, and an option for multiple or not.

---

## lt-nav-mesh setup breaking (on main)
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

## Export without GLB (on main)
Option to export without exporting the GLB for quick code/json-only changes when you have a very large level to save some time on testing. "No GLB" option, right of "Quick level export"

---

## Import from goal code non-enum (on main)
Importing actors without an enum, specifically for game-task put the number back as if it was an enum so it'll write:
`"game_task": "(game-task 127)"`
instead of
`"game_task": 127`
Failing the build. 
When importing these direct values, the values in the settings should either be exported the same way. Or there should be a checkbox next to the value to export it as a direct value. (and auto check it if it's detected when imported)
Only have that option if it's a custom number.
---

## Custom model in "always include" (on main)
Add a section for custom_models for custom art groups in the "always include" file and template

---

## Mesh menu based on the type only (on main)
A mesh that's a load boundary still show collision and navmesh menu. If a mesh has been set to a specific type (ocean, preview, load boundary, etc) only the menus relevant to that type should be visible.

---

## Water template for custom actors
As existing water aren't as easily useable for custom levels because of missing textures and you're also limited the existing shapes. Having a way to easily create custom water shapes would be ideal.
This would either use the existing ripple system from the base game or rebuild a new one that has more feature and would match so that when you link other actors to it, they'd behave as expected (like floating rigid-body would follow the waves)
It'd have options for:
- The liquid types:
  - Water
  - Lava
  - Dark eco
  - Tar
  - Mud 
That would automatically add a base material for that type of liquid but then people should be able to edit/change the material however they want by simply changing it on the object like you'd do any normal actor.

- Size and resolution + Generate water plane
  - This would generate the base water plane which would be a grid of the size and resolution above, with a default size for 30x30m and resolution equivalent to what the median resolution of existing water art groups are in the base game.
  - In edit mode, the user would be able to just delete the extra face they don't need

- Wave settings
  - All the ripple settings from the base game. Have defaults based on which liquid type was selected
  - If it's a custom one, we can have more settings here. Such as:
    - "wave direction", drop down with a few options:
       - Random: current way it works with no specific direction the waves go toward
       - Angle: when selected, you'll have an angle (direction) and a float (m per second) which could let you make the waves go in a specific direction
       - Center in: Makes waves go toward that center (Using an empty to place the center) + a speed option
       - Center out: Makes waves go away from that center (Using an empty to place the center) + a speed option
    - "Pushes Jak" a float value that'd push Jak in the direction of the waves. (0.0 by default, 1.0 would be at the same speed as the waves, but can be higher or in-between)

Custom waves shouldn't move the vertexes away. It'd just "fake" waves by moving up and down, the same way the base game is already doing it.

---

## Variants in custom actors
Option to create variants in the same actor. In the base custom actor settings have a "Use variant" checkbox. When that checkbox is on, this open a collapsible menu under with options for each variants:
- Name (name of the variant used in the lumps to select the correct variant as they'd use the same etype)
- Model collection (selection of the collection that has the models for that variant)
- Collision collection (selection of the collection that has the collisions for that variant)
- Armature (armature selection for that variant)
Then a button at the bottom to add a variant, when pressing it, it would give a prompt for the name then create the collections for each of the variant as sub collection of the existing model and collision collections and automatically select those in the two collections. Don't have any variant by default even if the variant checkbox is selected, let the user create their own first one so they can name it with the button.
All variant of the same actor should have the same code and everything, they'd just generate different art groups which can be then added in the level depending on which one it needs. The same way base game variants do it.
If a variants have different amount of collision meshes, there should be a warning.

---

## Visual overlay for 1 to 1 rendering
(this section is under construction)

---

## Auto sort spawnable in more categories (on main)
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
