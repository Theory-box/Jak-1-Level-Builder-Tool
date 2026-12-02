# Guide changes pending: Button additions (custom actors)

For docs/guide/custom-actors.md at the next release (the guide on main describes the last release).

## Replaces the "### Button" section

### Button

A button (a child of the game's `basebutton`). Pressed, it plays its pressing animation, then notifies.

**Pressed by** (any of them presses it; another actor's `'trigger` always does):

| Setting | What presses it |
|---|---|
| **Touch** | Jak walking onto it. |
| **Flop** | Jak's ground pound (on by default, like the game's buttons). |
| **Flut Flut** | Jak on the Flut Flut walking onto it. |
| **Punch** | Jak's punch: a button on a wall. |
| **Uppercut** | Jak's uppercut: a button on a ceiling. |
| **Yellow eco** | A yellow eco shot: a button pressed from a distance. |
| **Nav enemy** | A nav enemy walking onto it: one within **Nav enemy distance** of its position (sideways, up to 2 m above or below). |
| **Red eco** + **Flop / Punch / Uppercut / Spin** | The picked attacks press it only while Jak has red eco. Red eco + Flop: only a flop with red eco presses it (turn the plain **Flop** off, else any flop does). |

Then three boxes, each with an animation, particles and a sound (the same pickers as the other templates):

| Box | Animation | Particles | Sound |
|---|---|---|---|
| **Idle (up)** | Looped while it is up (empty: it stays at the pressing animation's first frame). | Spawned while it is up. | Looping while it is up. |
| **Pressing** | The press animation: up at its first frame, down at its last (empty: the first exported one). Played back to go up again. **Press speed**: the speed it plays at (the game's buttons: 2). | Once, when it is pressed. | Played when it goes down or back up (the game's buttons: `silo-button`; none: silent). |
| **Pressed (down)** | Looped while it is down (empty: it stays at the pressing animation's last frame). | Spawned while it is down. | Looping while it is down. |

It needs collision (what Jak stands on / hits) and a pressing animation. Placed, it has the button settings: its
timeout (it goes back up after it), the actor it notifies and its chain.

> With **Nav enemy**, set **Nav sphere** to **None** (Collision panel): a button placed with a nav mesh link
> otherwise makes the nav enemies walk around it, never onto it.

## "### Idle & Death"

- "For Basic actor, Platform, Button, Crate, Door, Collectable and Rigid body." becomes "For Basic actor, Platform,
  Crate, Door, Collectable and Rigid body (a Button's idle, pressing and pressed: its Button panel)."
- Drop ", a button's its press one (Button panel)" from the **Idle** line.

## Checks (grey, it exports) rows to add

| Check | Meaning |
|---|---|
| **Red eco: pick the attacks that press it with red eco** | Red eco is on without an attack: tick Flop / Punch / Uppercut / Spin next to it. |
| **… also on without red eco** | That attack is also ticked in **Pressed by**: it presses it without red eco too. Untick it there for red eco only. |
| **Nav enemy: … set Nav sphere None** | Nav enemies walk around its nav sphere: set **Nav sphere** None. |
| **Idle / Pressed animation '…' isn't exported** | Button: tick it in Animations, or pick another (it stays at the pressing animation's frame). |

The red check **a button needs collision** now reads "what Jak stands on / hits to press it".
