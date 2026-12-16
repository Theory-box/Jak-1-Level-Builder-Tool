# Guide changes waiting for the next release

The user guide on `main` (`docs/guide/`, the README) always describes the **last release**, because the add-on's
**?** buttons and the release's PDF point at it. Features merged into `main` since then get their guide text on the
branch **`claude/guide-next`**, which is merged into `main` just before the release is made.

When a feature branch is merged: add its guide edits to `claude/guide-next` (screenshots retaken there too) and list
them below. When the release is made: merge `claude/guide-next`, check this list, then empty it.

## Since 2026.12.05

| Feature | Guide pages | Screenshots | On guide-next |
|---|---|---|---|
| Load boundary visual: modifiers, colours by command and side, Flip, Face Orientation, new direction labels | level-flow.md | Load boundary in the viewport (sides' colours) not retaken | yes |
| Part File Name (Level › Settings › Others) and its warnings | levels.md, particles.md, troubleshooting.md | Level Others not retaken | yes |
| Custom entity links (Other links › Add custom link) | actors.md | Entity Links not retaken | yes |
| custom-nav: entity.gc hook kept on every export; TFL's file only counts when listed in game.gp and game.gd | enemies-and-navmesh.md, developer-tools.md | none | yes |
| No GLB for every export (right of GLB Export Settings) | build-and-play.md | Build & Play not retaken | yes |
| Direct value for a Custom game task that is a number | tasks.md | none | yes |
| `custom_models` in Always Include | levels.md, troubleshooting.md | none | yes |
| Object Settings mesh panels by mesh type | geometry.md | none | yes |
| More Spawnables sub-collections (one per Spawn Objects category, Crates / Money / Eco / Particles, Custom Types) | interface.md | Outliner not retaken | yes |
| Water Anim with No look: crash entering the water fixed | troubleshooting.md | none | yes |
| Moods: Pulse's Swing (±), Flicker / Pulse "Slot goes a → b" | moods.md | none | yes |
| Performance: snapping option renamed "Skip own preview with Ctrl snapping too" (always skips the own preview; off = only with the snapping toggle on); previews load after spawning and are cached per install | actors.md, install.md | none | yes |
| Custom actors: Water template (liquids, Plane / Generate Water Plane, Reflection, Jak in it: depths, Volume depth, Floor for diving / Floor depth, Wave settings, placed Water Settings, VOL_ link, scaled-water warning) and its checks | custom-actors.md, troubleshooting.md, README.md | Water panel, Water Settings not taken | yes |
| Custom actors: Electric water (fold, times, offset, colour, glow, switch time, sparks, Turn on / While on / Turn off sounds, Follow a mood slot / Drive a light slot, placed overrides, drive warnings) | custom-actors.md, moods.md, troubleshooting.md | Electric water fold not taken | yes |
| Moods: Timed switch mood function effect (in step with an electric water); Triggered slot follows electric waters | moods.md | none | yes |
| Custom actors: Variants (Use variants, Add Variant, per-variant model / collision / armature, placed Variant / 'variant lump, name must start with a letter, animation warnings, `<name>-variant`) | custom-actors.md | Variants in Settings not taken | yes |
| Custom actors: Button Pressed by rows (Spin, Flut Flut with Touch / Air attack / Running attack) | custom-actors.md | Button panel not taken | yes |
| Custom actors: Duplicate and Select buttons (water center included), list search by template name, "X variants" | custom-actors.md | Custom Actors list not taken | yes |
| Custom actors: Settings layout (Place in Level at the top, Advanced settings fold: Code, Auto bounds, Auto render bucket / Background / Actors / Water), render bucket | custom-actors.md | Settings not retaken | yes |
| Custom actors: Exploder Joints bone fold with per-bone select; Water has no Collision / Exploder panels | custom-actors.md | Exploder Joints not retaken | yes |
| Custom actors: changed-since-export kept after File > Open; a render bucket change marks the actor for export | custom-actors.md, troubleshooting.md | none | yes |
