# Guide changes waiting for the next release

The user guide on `main` (`docs/guide/`, the README) always describes the **last release**, because the add-on's
**?** buttons and the release's PDF point at it. Features merged into `main` since then get their guide text on the
branch **`claude/guide-next`**, which is merged into `main` just before the release is made.

When a feature branch is merged: add its guide edits to `claude/guide-next` (screenshots retaken there too) and list
them below. When the release is made: merge `claude/guide-next`, check this list, then empty it.

## Since 2026.12.17

| Feature | Guide pages | Screenshots | On guide-next |
|---|---|---|---|
| Actor rename and links: links follow renames, "Actor linked on N entities", Object Controls › Rename Actors (branch `claude/actor-rename-links`) | actors.md (Entity Links: Actor linked on N entities, Renaming a linked actor; Object Controls tools), object-controls.md (Rename Actors) | none retaken yet (object-controls.png doesn't show the Rename Actors sub-panel) | yes (not committed yet) |
