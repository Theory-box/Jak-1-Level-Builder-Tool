Water template (OpenGOAL Actors tab): default textures of its liquids
=====================================================================

A water plane's default material ("OG Water - <liquid>") takes each texture from, in order:

  1. the game's own texture, when the decompiler extracted the textures (the add-on's texture folder:
     decompiler_out/jak1/textures/<tpage>/<name>.png):
       water     v1-bch-water (common), else cv-water (training-vis-water ...),
                                                           reflects environment-ocean (environment-generic)
       dark eco  cv-darkecowater (maincave-vis-pris ...),  reflects environment-darkeco (maincave-vis-pris ...)
       lava      lava-thicklava (lavatube-vis-tfrag), else lava-floor
       tar       swp-tar (swamp-vis-tfrag)
       mud       mis-quicksand-temp (misty-vis-tfrag)
       electric  sun-water (sunken-vis-water), else cv-water,  reflects environment-darkwater (sunken-vis-water ...)
  2. a file in this folder (PNG, any size; RGBA for transparency):
       water.png, mud.png, tar.png, lava.png, dark_eco.png,   the liquid's colour texture
       electric.png
       water_env.png, dark_eco_env.png, electric_env.png      what water / dark eco / electric water reflect (an
                                                              environment map: a sphere map like the game's
                                                              environment-* textures)
       water_metal.png, dark_eco_metal.png,                   how much they reflect: the BLUE channel (glTF
       electric_metal.png
                                                              metallic). In game this also replaces the colour
                                                              texture's alpha (about blue / 2: blue 255 = half
                                                              transparent) and the reflection is added x that
                                                              alpha. Scaled by the actor's Reflection setting
                                                              (a scaled copy is used). Water is alpha blended (that
                                                              see-through), dark eco opaque (only its reflection)
  3. a generated texture (the env maps: their colours divided by build-actor's warm env tint, so they show as made).

The material is made again (the same material, its nodes replaced) when you pick the liquid or press Generate Water
Plane and the files found changed. Your own material on the plane is never replaced.
