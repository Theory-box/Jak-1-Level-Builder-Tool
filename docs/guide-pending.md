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
