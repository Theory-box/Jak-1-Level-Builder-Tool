# Guide changes waiting for the next release

The user guide on `main` (`docs/guide/`, the README) always describes the **last release**, because the add-on's
**?** buttons and the release's PDF point at it. Features merged into `main` since then get their guide text on the
branch **`claude/guide-next`**, which is merged into `main` just before the release is made.

When a feature branch is merged: add its guide edits to `claude/guide-next` (screenshots retaken there too) and list
them below. When the release is made: merge `claude/guide-next`, check this list, then empty it.

## Since 2026.12.24

| Feature | Guide pages | Screenshots | On guide-next |
|---|---|---|---|
| Part file another level loads too (Kuitar: energy-bay / crescent-t-part crash in sp-relaunch-particle-3d): a level's .gd listing a particle part file (.o) another level of the project loads (its own `<level>-part.o`, a Particles tab part file, a `-part.o` its .gd lists; other .blends' levels read from their .gd on disk) warns (export log `WARNING: [part files]`, Level Audit, level soft ⚠ with **Add … to ignore_gd**, Warning Settings type **Part file another level loads too**) (branch `claude/part-file-warning`) | troubleshooting.md (soft table row, audit messages row, Particles bullet, FAQ: crash in sp-relaunch-particle-3d / sp-init-fields!), developer-tools.md (Warning Settings row), particles.md (Part File: note after the "with its levels" note) | none | yes (not committed yet) |
| Bone index fix Auto knows the upstream fix (Kuitar): off on releases 0.4.0+ and on dev / mod-base folders with jak-project commit ef0f1af (git, else their `common/util/gltf_util.cpp`); on only for 0.3.6 to 0.3.x and unfixed clones (branch `claude/todo-batch-2`) | custom-actors.md (bone index fix note, skinned meshes table row) | none | yes (not committed yet) |
| Load boundary "Top must be above Bottom" not checked for Closed boundaries (flat; 0 / 0 fine) (Kuitar) (branch `claude/todo-batch-2`) | level-flow.md (Top / Bottom row), troubleshooting.md (audit messages row) | none | yes (not committed yet) |
| Path panel `"paths"` without `"path"`: the first name is the main path (Lump, Add Path, export, required check) (Kuitar) (branch `claude/todo-batch-2`) | developer-tools.md (Fields for your own actors: `"paths"` row) | none | yes (not committed yet) |
| Database additions `Defaults > "part_files"` read by the particle preview (Kuitar) (branch `claude/todo-batch-2`) | developer-tools.md (`"part_files"` row) | none | yes (not committed yet) |
| Race ring purple / blue cell animations: **Cell animation rotation (deg)** and **Turn with the last ring** (off by default for them, measured from Precursor Basin's last rings; Custom unchanged) turn the last ring's animation (Kuitar) (branch `claude/todo-batch-2`) | custom-actors.md (Cell animation: Purple / blue bullet), paths-and-platforms.md (Race rings list) | none | yes (not committed yet) |
| Always Include actor overrides (Kuitar): an `actors` entry whose lump name is an exported actor's changes it in place (given top-level keys replace, `lump` merged key by key, `null` deletes a lump, the rest from the export; `trans` without `bsphere` moves the bsphere; ring chain / distribute copies one by one); Custom Lumps note *Overridden by Always Include: …*, export log line, Level Audit info + warnings (branch `claude/todo-batch-2`) | levels.md (Always Include: table row + override paragraph) | none | yes (not committed yet) |
