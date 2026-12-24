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
| Level and vis-nick picker: checkpoint / load boundary level fields and Level Settings › Sky Custom are text fields listing the known levels (this .blend, other .blends, user, installed, game), nickname fields list nicknames with their level, checkpoint fields also list other .blends' checkpoints; grey note for an unknown name (branch `claude/level-picker`) | level-flow.md (Checkpoint settings: Vis Nickname, Respawn Loads; Load boundaries: commands table, level fields), levels.md (Sky, Project Settings checkpoint fields) | none retaken yet (the checkpoint / load boundary panels no longer show the Custom… dropdowns) | yes (not committed yet) |
| Actor id range: new levels' Base Actor ID 25000+ (above the game's own actor ids 326-24579, next free range of the project), max 1000000; levels in the game's range get a warning (Level Audit, level soft ⚠, Level Settings › Others) and **Move to a free range** (branch `claude/actor-id-range`) | levels.md (Others: Base Actor ID row; new Actor ids section), glossary.md (Actor id), troubleshooting.md (soft table, audit messages, Others panel warning, FAQ), developer-tools.md (Warning Settings row) | none retaken yet (Level Settings › Others shows the warning only for an old level) | yes (not committed yet) |
| Line endings: Developer Tools › Build Settings › Line endings (Auto / LF / CRLF; Auto = the install's game.gp's; og-project.jsonc user section) for the files the add-on writes; patched game files keep theirs (branch `claude/line-endings`) | developer-tools.md (Build Settings: Line endings row), troubleshooting.md (Build errors: git's LF / CRLF warning row) | none retaken yet (Build Settings box has a new row + Auto line) | yes (not committed yet) |
| Near a base-game load boundary: checkpoints within 50 m of the game's own load boundaries (height range ± 50 m) and boundaries touching / within 50 m of the level's bounding sphere warn (Level Audit, level soft ⚠ with a select arrow, the checkpoint's Object Settings, Warning Settings type **Near a base-game load boundary**); vanilla boundaries read from the install's load-boundary-data.gc; the level's soft / required ⚠ popup shows each warning on two lines (branch `claude/vanilla-lb-check`) | troubleshooting.md (soft table row, audit messages row, FAQ), developer-tools.md (Warning Settings row) | none | yes (not committed yet) |
