# export/includes.py — OpenGOAL Level Tools
# "Always include" content for a level: one JSONC text datablock (Blender
# Text Editor) picked in Level > Settings. Everything in it is ADDED to what
# the .blend's own actors produce, for edge cases the database doesn't cover.
#
# Keys (all optional):
#   gd            files added to the level .gd / DGO   ("my-code.o", "thing-ag.go")
#   json_ag       art groups added to the .jsonc "art_groups"  ("thing-ag")
#   json_texture  entries added to the .jsonc "textures"       ("tpage-name" or ["tpage", "tex", ...])
#   goal_src      game.gp (goal-src ...) lines for the level's own code
#                 ("levels/my-level/my-code.gc" or ["file.gc", "dep"])
#   actors        actor objects copied as-is into the .jsonc "actors". One whose lump "name" is the name of an
#                 actor the export writes OVERRIDES that actor instead (merge_actors): its top-level keys
#                 (etype, trans, quat, bsphere, vis_id, game_task) replace the export's, its "lump" keys are
#                 merged one by one (a null value deletes that lump), everything else (and the actor id) stays
#                 the export's. Only then can trans / etype be left out.
#   ambients      ambient objects copied as-is into the .jsonc "ambients"
#   cameras       built-in camera objects copied as-is into the .jsonc "cameras"
#                 (OpenGOAL v0.3.4+)
#   custom_models custom art groups (custom_assets/jak1/models/custom_levels/<name>.glb)
#                 added to the .jsonc "custom_models" and as <name>-ag.go to the .gd
#                 (names). Their (build-actor ...) line in game.gp is the user's.
#
# Ignore categories: "ignore_<category>" REMOVES entries from what the export writes for that category, even when
# the actors / the add-on want them (applied where the final list is written):
#   ignore_gd            file names left out of the level .gd (code .o, -ag.go, tpage-N.go ...)
#   ignore_json_ag       art groups left out of the .jsonc "art_groups" (no .go)
#   ignore_json_texture  .jsonc "textures" entries: a tpage name (every entry of that tpage) or [tpage, texture, ...]
#   ignore_goal_src      game.gp (goal-src ...) lines of the level's code (actor code, the include's goal_src):
#                        a path ("levels/x/a.gc") or a file name / stem ("a.gc", "a.o", "a")
#   ignore_custom_models custom models left out of the .jsonc "custom_models" (and their <name>-ag.go in the .gd)
# (actors / ambients / cameras: nothing to ignore, the .blend places them.)
#
# level-info.gc and game.gp entries of OTHER levels are never touched by an
# export (each level only replaces its own block), so there are no keys for
# those files.

import json
import re

import bpy

KEYS = ("gd", "json_ag", "json_texture", "goal_src", "actors", "ambients", "cameras", "custom_models")
IGNORE_KEYS = ("gd", "json_ag", "json_texture", "goal_src", "custom_models")     # ignore_<key>

TEMPLATE = """// Always-included content for this level (OpenGOAL Level Tools).
// Everything here is ADDED to what the actors in the .blend already need.
// JSONC: // comments and trailing commas are fine. Delete what you don't use.
// Ignore categories: "ignore_<category>" REMOVES entries from what the export writes, even when actors or the
// add-on add them, e.g. "ignore_gd": ["cavecrystal-light.o"] (that .o is never written in the level .gd).
// Categories: ignore_gd, ignore_json_ag, ignore_json_texture (tpage name or [tpage, texture]),
// ignore_goal_src (game.gp line: path or file name), ignore_custom_models.
{
  // Files added to the level's .gd (DGO): code .o files and art groups (-ag.go)
  "gd": [
    // "my-code.o",
    // "some-art-ag.go",
  ],
  // Art groups added to the level .jsonc "art_groups" (no .go)
  "json_ag": [
    // "some-art-ag",
  ],
  // Textures added to the level .jsonc "textures": a tpage name, or [tpage, texture, ...]
  "json_texture": [
    // "some-texture-name",
  ],
  // game.gp (goal-src ...) lines for this level's own code: path, or [path, dependency]
  "goal_src": [
    // ["levels/my-level/my-code.gc", "process-drawable"],
  ],
  // Actors copied as-is into the level .jsonc (game coordinates, metres)
  // Override: an actor whose lump "name" is one the export writes (e.g. "money-3" for ACTOR_money_3) CHANGES
  // that actor instead of adding one: the keys given replace the export's (etype, trans, quat, bsphere, vis_id,
  // game_task), "lump" keys are merged one by one ("key": null deletes that lump), the rest stays as exported
  // (moving it in Blender still moves it when no "trans" is given; "trans" without "bsphere": the bsphere moves
  // with it). Ring chain / distribute copies (<name>-1, -2 ...) are overridden one by one. A new etype's art group
  // / code is not added: list it in "gd" / "json_ag".
  "actors": [
    // {
    //   "trans": [0.0, 2.0, 0.0], "etype": "eco-blue", "game_task": "(game-task none)",
    //   "quat": [0.0, 0.0, 0.0, 1.0], "vis_id": 0, "bsphere": [0.0, 2.0, 0.0, 10.0],
    //   "lump": {"name": "included-eco-blue-0"}
    // },
    // {"lump": {"name": "money-3", "movie-pos": null, "vis-dist": ["meters", 200.0]}},
  ],
  // Ambients copied as-is into the level .jsonc
  "ambients": [
    // {
    //   "trans": [0.0, 2.0, 0.0, 10.0], "bsphere": [0.0, 2.0, 0.0, 15.0],
    //   "lump": {"name": "included-ambient-0", "type": "'hint", "text-id": ["enum-uint32", "(text-id fuel-cell)"], "play-mode": "'notice"}
    // },
  ],
  // Custom models (your own art groups: custom_assets/jak1/models/custom_levels/<name>.glb),
  // by name: added to the level .jsonc "custom_models" and as <name>-ag.go to its .gd.
  // Build the art group yourself with a (build-actor "<name>") line in game.gp.
  // The level build reads the .glb: a missing file stops the export.
  "custom_models": [
    // "my-model",
  ],
  // Built-in cameras copied as-is into the level .jsonc (OpenGOAL v0.3.4+)
  "cameras": [
    // {
    //   "trans": [17.26, 9.0, 13.2], "quat": [0, 1, 0, 0],
    //   "lump": {
    //     "name": "included-cam-0",
    //     "flags": ["enum-uint32", "(cam-slave-options SAME_SIDE)"],
    //     "pivot": ["vector3m", [15.0761, 2.6482, 25.548]],
    //     "interpTime": ["float", 1.0],
    //     // volume planes [nx, ny, nz, d] — Jak inside all of them = camera active
    //     "vol": ["vector-vol@0", [-0.09, 0.03, 0.996, 32.5], [-0.996, 0.007, -0.09, -8.7]]
    //   }
    // },
  ]
}
"""

def _empty():
    d = {k: [] for k in KEYS}
    d["ignore"] = {k: [] for k in IGNORE_KEYS}
    return d


def _model_name(v):
    """A custom model name (no .glb / -ag.go / -ag), "" when not one."""
    nm = v.strip() if isinstance(v, str) else ""
    for suf in (".glb", "-ag.go", "-ag"):
        if nm.endswith(suf):
            nm = nm[:-len(suf)]
    return nm if nm and re.fullmatch(r"[A-Za-z0-9_.-]+", nm) else ""


def strip_jsonc(text: str) -> str:
    """Remove // and /* */ comments outside strings, then trailing commas."""
    out, i, n, in_str = [], 0, len(text), False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1]); i += 2; continue
            if c == '"':
                in_str = False
            i += 1; continue
        if c == '"':
            in_str = True; out.append(c); i += 1; continue
        if text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            # keep line count so error line numbers stay right
            out.append("\n" * text.count("\n", i, n if j < 0 else j))
            i = n if j < 0 else j + 2
            continue
        out.append(c); i += 1
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


def parse(text: str) -> tuple[dict, list[str]]:
    """Parse + normalise an include text. Returns (data, errors); data always
    has every key (lists), errors are human-readable."""
    data = _empty()
    errors = []
    if not text.strip():
        return data, errors
    try:
        raw = json.loads(strip_jsonc(text))
    except json.JSONDecodeError as e:
        return data, [f"JSON error line {e.lineno}: {e.msg}"]
    if not isinstance(raw, dict):
        return data, ["Top level must be { ... }"]
    for k in raw:
        if k.startswith("ignore_"):
            if k[len("ignore_"):] not in IGNORE_KEYS:
                errors.append(f"Unknown ignore category '{k}' (ignored): "
                              + ", ".join(f"ignore_{c}" for c in IGNORE_KEYS))
        elif k not in KEYS:
            errors.append(f"Unknown key '{k}' (ignored)")

    def _items(key):
        """The key's list; a single value (a string written without [ ]): a list of it, with a note (iterated as it
        was, a string gave one entry per character)."""
        v = raw.get(key)
        if v is None:
            return []
        if isinstance(v, list):
            return v
        if isinstance(v, (str, dict)):
            errors.append(f"'{key}': a list is expected ([...]): {v!r} read as [{v!r}]")
            return [v]
        errors.append(f"'{key}': {v!r} is not a list (ignored)")
        return []

    def _strs(key):
        out = []
        for v in _items(key):
            if isinstance(v, str) and v.strip():
                out.append(v.strip())
            else:
                errors.append(f"'{key}': {v!r} is not a file name")
        return out

    data["gd"] = _strs("gd")
    data["json_ag"] = [s[:-3] if s.endswith(".go") else s for s in _strs("json_ag")]
    for v in _items("json_texture"):
        if isinstance(v, str) and v.strip():
            data["json_texture"].append([v.strip()])
        elif isinstance(v, list) and v and all(isinstance(x, str) for x in v):
            data["json_texture"].append(list(v))
        else:
            errors.append(f"'json_texture': {v!r} must be a name or [tpage, texture, ...]")
    for v in _items("goal_src"):
        if isinstance(v, str) and v.strip():
            data["goal_src"].append((v.strip(), "process-drawable"))
        elif isinstance(v, list) and len(v) == 2 and all(isinstance(x, str) for x in v):
            data["goal_src"].append((v[0].strip(), v[1].strip()))
        else:
            errors.append(f"'goal_src': {v!r} must be a path or [path, dependency]")
    for v in _items("custom_models"):
        nm = _model_name(v)
        if not nm:
            errors.append(f"'custom_models': {v!r} must be a model name")
        elif nm not in data["custom_models"]:
            data["custom_models"].append(nm)
    for key in ("actors", "ambients", "cameras"):
        for i, v in enumerate(_items(key)):
            if not isinstance(v, dict):
                errors.append(f"'{key}' #{i}: must be an object {{...}}"); continue
            missing = [f for f in (("trans", "etype") if key == "actors" else ("trans",)) if f not in v]
            if missing and not (key == "actors" and actor_name(v)):
                # (a named actor may override an exported one: merge_actors checks trans / etype then)
                errors.append(f"'{key}' #{i}: missing {', '.join(missing)}"); continue
            data[key].append(v)
    # ignore categories (ignore_<key>): entries left out of what the export writes
    ig = data["ignore"]
    ig["gd"] = _strs("ignore_gd")
    ig["json_ag"] = [s[:-3] if s.endswith(".go") else s for s in _strs("ignore_json_ag")]
    ig["goal_src"] = _strs("ignore_goal_src")
    for v in _items("ignore_json_texture"):
        if isinstance(v, str) and v.strip():
            ig["json_texture"].append(v.strip())
        elif isinstance(v, list) and v and all(isinstance(x, str) for x in v):
            ig["json_texture"].append(list(v))
        else:
            errors.append(f"'ignore_json_texture': {v!r} must be a tpage name or [tpage, texture, ...]")
    for v in _items("ignore_custom_models"):
        nm = _model_name(v)
        if not nm:
            errors.append(f"'ignore_custom_models': {v!r} must be a model name")
        elif nm not in ig["custom_models"]:
            ig["custom_models"].append(nm)
    return data, errors


def _stem(s):
    s = s.rsplit("/", 1)[-1]
    for suf in (".gc", ".o"):
        if s.endswith(suf):
            return s[:-len(suf)]
    return s


def ignores(data, cat, v):
    """True if the include's ignore_<cat> leaves v out. v: a file / art group / model name; json_texture: an entry
    ([tpage, texture, ...]); goal_src: a game.gp path."""
    ig = ((data or {}).get("ignore") or {}).get(cat) or ()
    if not ig:
        return False
    if cat == "json_texture":
        v = [v] if isinstance(v, str) else list(v or [])
        return any((isinstance(i, str) and v and v[0] == i) or (isinstance(i, list) and v == i) for i in ig)
    if cat == "goal_src":
        return any((i == v) if "/" in i else (_stem(i) == _stem(v)) for i in ig)
    return v in ig


def drop_ignored(data, cat, items, key=None):
    """(kept, dropped) of items for ignore_<cat> (key: item -> the value compared)."""
    kept, dropped = [], []
    for it in items:
        (dropped if ignores(data, cat, key(it) if key else it) else kept).append(it)
    return kept, dropped


# ── Actor overrides (an include actor named like an exported one) ───────────

ACTOR_OVERRIDE_KEYS = ("etype", "trans", "quat", "bsphere", "vis_id", "game_task", "lump")


def actor_name(a):
    """The lump "name" of an actor dict ("" when none)."""
    lump = a.get("lump") if isinstance(a, dict) else None
    n = lump.get("name") if isinstance(lump, dict) else None
    if isinstance(n, list) and len(n) == 2 and n[0] == "string":
        n = n[1]
    return n.strip() if isinstance(n, str) else ""


def _missing(entry):
    return [f for f in ("trans", "etype") if f not in entry]


def addable_actors(data):
    """The include actors that can be added as new entities (trans + etype given)."""
    return [e for e in (data or {}).get("actors") or () if not _missing(e)]


def override_keys(entry):
    """What an include actor overrides (labels): its top-level keys, then "lump <key>" ("(deleted)" for null)."""
    out = [k for k in entry if k != "lump" and k in ACTOR_OVERRIDE_KEYS]
    lump = entry.get("lump")
    if isinstance(lump, dict):
        out += [f"lump {k}" + (" (deleted)" if v is None else "") for k, v in lump.items() if k != "name"]
    return out


def _num3(v):
    return (isinstance(v, (list, tuple)) and len(v) >= 3
            and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v[:3]))


def _apply_override(a, e, name, warns):
    """a (an exported actor dict) with the include entry e applied (a new dict; a's lump is not changed)."""
    r = dict(a)
    for k, v in e.items():
        if k == "lump":
            continue
        if k == "aid":
            warns.append(f"'{name}': \"aid\" ignored (an override keeps the exported actor's id)")
        elif k not in ACTOR_OVERRIDE_KEYS:
            warns.append(f"'{name}': unknown key \"{k}\" ignored ({', '.join(ACTOR_OVERRIDE_KEYS)})")
        else:
            r[k] = v
    if "trans" in e and "bsphere" not in e and _num3(e["trans"]) and _num3(a.get("trans")) \
            and _num3(a.get("bsphere")) and len(a["bsphere"]) >= 4:
        # the bsphere moves with the actor (same offset from trans), radius kept
        bs, t0, t1 = a["bsphere"], a["trans"], e["trans"]
        r["bsphere"] = [round(bs[c] + (t1[c] - t0[c]), 6) for c in range(3)] + list(bs[3:])
    if "etype" in e and e["etype"] != a.get("etype"):
        warns.append(f"'{name}': etype {a.get('etype')} -> {e['etype']}: its art group / code / textures are not "
                     f"added by the export (list them in the include's gd / json_ag / json_texture)")
    lump = e.get("lump")
    if isinstance(lump, dict):
        L = dict(a.get("lump") or {})
        for k, v in lump.items():
            if k == "name":
                continue
            if v is None:
                L.pop(k, None)
            else:
                L[k] = v
        r["lump"] = L
    return r


def merge_actors(exported, incl_actors, fuzzy=None):
    """The .jsonc actor list: exported (dicts, in their order) with the include actors applied. An include actor
    whose lump name is an exported actor's overrides it in place (same position = same actor id, links kept);
    the others are appended (they need trans + etype, else skipped). fuzzy: name -> index or None, tried when no
    exported name matches (the Level Audit: ring chain / distribute copies). Returns (actors, overrides
    [(name, labels)], warnings [str]). O(n): a dict by name."""
    out = list(exported)
    idx, dup_exp = {}, set()
    for i, a in enumerate(out):
        n = actor_name(a)
        if n:
            if n in idx:
                dup_exp.add(n)
            else:
                idx[n] = i
    overrides, warns, appended = [], [], []
    count, matched = {}, set()
    for j, e in enumerate(incl_actors or ()):
        if not isinstance(e, dict):
            continue
        n = actor_name(e)
        if n:
            count[n] = count.get(n, 0) + 1
        i = idx.get(n) if n else None
        if i is None and n and fuzzy is not None:
            i = fuzzy(n)
        if i is None:
            miss = _missing(e)
            if miss:
                warns.append(f"actors #{j}" + (f" '{n}'" if n else "") + " matches no exported actor and misses "
                             f"{', '.join(miss)} (skipped)")
            else:
                appended.append(e)
            continue
        if n in dup_exp and n not in matched:
            warns.append(f"'{n}': the export writes more than one actor with this name (only the first overridden)")
        matched.add(n)
        out[i] = _apply_override(out[i], e, n, warns)
        overrides.append((n, override_keys(e)))
    for n, c in count.items():
        if c > 1:
            warns.append(f"'{n}': {c} include actors with this name" + (
                " (applied in order)" if n in matched else " (all added: the game finds only the first by name)"))
    return out + appended, overrides, warns


_COL: dict = {}


def col_data(col):
    """The parsed include of a level collection (its own text, enabled or not: {} lists), cached by the text."""
    if col is None or not col.get("og_include_enabled", False):
        return _empty()
    t = bpy.data.texts.get(str(col.get("og_include_text", "") or ""))
    if t is None:
        return _empty()
    s = t.as_string()
    key = (t.name, hash(s))
    if _COL.get(col.name, (None,))[0] != key:
        _COL[col.name] = (key, parse(s)[0])
    return _COL[col.name][1]


_OVR: dict = {}


def actor_overrides(col):
    """{lump name: [override labels]} of a level's include actors (named ones), cached with col_data."""
    if col is None:
        return {}
    data = col_data(col)
    c = _OVR.get(col.name)
    if c is None or c[0] is not data:
        ix = {}
        for e in data["actors"]:
            n = actor_name(e)
            if n:
                labels = ix.setdefault(n, [])
                labels += [x for x in override_keys(e) if x not in labels]
        c = _OVR[col.name] = (data, ix)
    return c[1]


def overrides_for(col, lump_name):
    """[(include name, labels)] overriding the actor exported as lump_name: the name itself and its ring chain /
    distribute copies (<name>-<n>)."""
    ix = actor_overrides(col)
    if not ix or not lump_name:
        return []
    out = [(lump_name, ix[lump_name])] if lump_name in ix else []
    pre = lump_name + "-"
    out += sorted(((n, v) for n, v in ix.items() if n.startswith(pre) and n[len(pre):].isdigit()),
                  key=lambda t: int(t[0][len(pre):]))
    return out


def ignored_gd(col):
    """The .gd entries a level ignores (ignore_gd)."""
    return frozenset(col_data(col)["ignore"]["gd"])


def _mask_comments(text):
    """text with its // and /* */ comments (outside strings) blanked, same length (positions kept)."""
    out, i, n, in_str = list(text), 0, len(text), False
    while i < n:
        c = text[i]
        if in_str:
            if c == "\\":
                i += 2; continue
            if c == '"':
                in_str = False
            i += 1; continue
        if c == '"':
            in_str = True; i += 1; continue
        if text.startswith("//", i) or text.startswith("/*", i):
            j = (text.find("\n", i) if text[i + 1] == "/" else text.find("*/", i + 2))
            j = n if j < 0 else (j if text[i + 1] == "/" else j + 2)
            for k in range(i, j):
                if out[k] != "\n":
                    out[k] = " "
            i = j; continue
        i += 1
    return "".join(out)


def add_ignore(col, value, cat="gd"):
    """Add value to the level's Always Include ignore_<cat> (Level Audit: "Add to ignore"). Without an include text: one
    is made from the template; a disabled include is turned on (its other entries apply then). Returns a note (str)
    or raises RuntimeError (the text doesn't parse)."""
    key = f"ignore_{cat}"
    note = ""
    t = bpy.data.texts.get(str(col.get("og_include_text", "") or ""))
    if t is None:
        from ..collections import level_name
        t = bpy.data.texts.new(f"{level_name(col)}-include.jsonc")
        t.from_string(TEMPLATE)
        t.use_fake_user = True
        col["og_include_text"] = t.name
        note = f"made include text '{t.name}'"
    if not col.get("og_include_enabled", False):
        col["og_include_enabled"] = True
        note = (note + "; " if note else "") + "Always Include turned on"
    text = t.as_string()
    data, errs = parse(text)
    if errs and any(e.startswith("JSON error") or e.startswith("Top level") for e in errs):
        raise RuntimeError(f"{t.name}: {errs[0]} (fix the text first)")
    if value in data["ignore"].get(cat, ()):
        return note or f"{value} already in {key}"
    entry = json.dumps(value)
    masked = _mask_comments(text)
    m = re.search(r'"' + re.escape(key) + r'"\s*:\s*\[', masked)
    if m:
        new = text[:m.end()] + f"\n    {entry}," + text[m.end():]
    else:
        i = masked.find("{")
        if i < 0:
            new = "{\n  " + f'"{key}": [{entry}]' + "\n}\n" + text
        else:
            new = text[:i + 1] + f'\n  "{key}": [{entry}],' + text[i + 1:]
    d2, _e = parse(new)
    if value not in d2["ignore"].get(cat, ()):
        raise RuntimeError(f"{t.name}: couldn't add {value} to {key} (edit the text by hand)")
    t.from_string(new)
    _COL.pop(col.name, None)
    return note


# ── Scene access ────────────────────────────────────────────────────────────

def include_text(scene):
    """The level's include Text datablock, or None (feature off / not set)."""
    from ..collections import _get_level_prop
    if not bool(_get_level_prop(scene, "og_include_enabled", False)):
        return None
    name = str(_get_level_prop(scene, "og_include_text", "") or "")
    return bpy.data.texts.get(name) if name else None


def load(scene) -> tuple[dict, list[str]]:
    """Included content for the active level ({} lists when off/unset)."""
    if scene is None:
        return _empty(), []
    txt = include_text(scene)
    if txt is None:
        return _empty(), []
    return parse(txt.as_string())


def summary(data: dict) -> str:
    parts = [f"{len(data[k])} {k}" for k in KEYS if data.get(k)]
    n = sum(len(v) for v in (data.get("ignore") or {}).values())
    if n:
        parts.append(f"{n} ignored")
    return ", ".join(parts) if parts else "nothing to include yet"
