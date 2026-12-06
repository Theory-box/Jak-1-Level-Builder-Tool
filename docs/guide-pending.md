# Guide changes waiting for the next release

The user guide on `main` (`docs/guide/`, the README) always describes the **last release**, because the add-on's
**?** buttons and the release's PDF point at it. Features merged into `main` since then get their guide text on the
branch **`claude/guide-next`**, which is merged into `main` just before the release is made.

When a feature branch is merged: add its guide edits to `claude/guide-next` (screenshots retaken there too) and list
them below. When the release is made: merge `claude/guide-next`, check this list, then empty it.

## Since 2026.12.01

| Feature | Guide pages | Screenshots | On guide-next |
|---|---|---|---|
| Custom actors: Build Settings › Apply modifiers | custom-actors.md (What the model needs, Build Settings) | none | yes |
| Custom actors: Light Baking panel (scene lights / AO only, select models, bake, own Apply effects) | custom-actors.md (Light Baking), lighting.md (Light Baking, Effects After Bake) | none | yes |
| Custom actors, Button: Punch / Uppercut / Yellow eco / Nav enemy / Red eco, Idle / Pressing / Pressed, new checks | custom-actors.md (Button, Idle & Death, Checks) | none | yes |
| Custom actors: Nav enemy's nav sphere = Nav radius; no Exploder Joints on a Rope bridge; animation lengths at the scene's frame rate; new Collision collection off in renders | custom-actors.md (How it works, Animations, Collision, Exploder Joints) | none | yes |
| Custom actors: export stops with no data folder | custom-actors.md (Checks and troubleshooting), troubleshooting.md (Custom actors) | none | yes |
| Light baking: Copy colour from | lighting.md (Bake options) | none | yes |
| Checkpoints follow the level's nickname | level-flow.md (Checkpoints), levels.md | none | yes |
| Particle builder (OpenGOAL Particles tab) | particles.md (new), README.md (index), interface.md, actors.md (Particle Spawner), custom-actors.md (Idle & Death, Button), developer-tools.md (Build Settings › Game particles), levels.md (Others, Project Settings, The project file), troubleshooting.md (Audit messages, Other warnings, Particles, Build errors), glossary.md; ? buttons on the OpenGOAL Particles panels (guide_links.py) | none | yes |
