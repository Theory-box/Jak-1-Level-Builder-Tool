# Ordered Priority features and fixes
Features and fixes to work on, have been ordered and can be checked out when they've been dealt with and tested.
Once a feature is part of a release, it'll get removed from here.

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