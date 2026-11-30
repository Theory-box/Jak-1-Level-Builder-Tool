# Guide changes waiting for the next release

The user guide on `main` (`docs/guide/`, the README) always describes the **last release**, because the add-on's
**?** buttons and the release's PDF point at it. Features merged into `main` since then get their guide text on the
branch **`claude/guide-next`**, which is merged into `main` just before the release is made.

When a feature branch is merged: add its guide edits to `claude/guide-next` (screenshots retaken there too) and list
them below. When the release is made: merge `claude/guide-next`, check this list, then empty it.

## Since 2026.11.26

| Feature | Guide pages | Screenshots | On guide-next |
|---|---|---|---|
| Custom actors (OpenGOAL Actors tab): custom art groups and actors from Blender. Templates Art group, Basic actor, Platform (+ activated by blue eco), Nav enemy (walking / floating / swimming), Button, Crate (+ custom contents), Door, Collectable, Rigid body, Rope bridge (Make Bridge Rig, holes), Camera animation (Make Camera Rig, FOV). Animations from NLA tracks (blend times), Collision panel (meshes / spheres following bones, Acts as / Touched / Attacked, main sphere, nav sphere Auto / Manual / None), Idle & Death (idle / dying animation, particles, sounds, Sync), Exploder Joints (`_explode` bones), Code (generated / your text or a linked .gc; in the level / own file in its levels / always loaded), Build Settings (bone index fix), the bin button; placed ones in Spawn Objects > Custom Types with their placed settings and a preview | custom-actors (new: a walkthrough per template, the rigs, the `<name>-explode` / `*<name>-count*` hooks), README, interface (the OpenGOAL Actors tab), actors (Custom Types tile), cameras (custom camera animations in the Camera list), troubleshooting (the tab's red / grey checks; release builds need "all actors" for custom level actors), glossary (art group, joint, nav sphere) | the OpenGOAL Actors tab, a template panel each could be added | no: written before the release (plan and test notes: `community-feedback/custom-actor-plan.md`) |
