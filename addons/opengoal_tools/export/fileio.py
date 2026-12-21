# ───────────────────────────────────────────────────────────────────────
# export/fileio.py — OpenGOAL Level Tools
# Writing the game's text files: only when the content changed (an
# unchanged file keeps its date, so (mi) doesn't recompile it), keeping a
# file's own line ends (the game's files can be CRLF on Windows); new files
# and the add-on's own get the project's (Build Settings > Line endings).
# Text is UTF-8; bytes that aren't (a file saved in another encoding) are
# kept as they are (surrogateescape): a stray byte in a .gd / game.gp
# doesn't stop every export, and is written back unchanged.
# Read-change-write of a shared file (rewrite / patch) holds <file>.oglock:
# two Blenders exporting at once don't lose each other's lines.
# ───────────────────────────────────────────────────────────────────────
from __future__ import annotations

import os
import time

from .paths import log

ENC = "utf-8"
ERRORS = "surrogateescape"
_WARNED: set = set()


def decode(raw: bytes, p=None) -> str:
    """UTF-8 text of a file's bytes; bytes that aren't UTF-8 kept (surrogateescape: written back the same),
    logged once per file."""
    try:
        return raw.decode(ENC)
    except UnicodeDecodeError:
        key = str(p) if p is not None else "?"
        if key not in _WARNED:
            _WARNED.add(key)
            log(f"WARNING: {getattr(p, 'name', key)} isn't UTF-8 text: its other bytes are kept as they are")
        return raw.decode(ENC, ERRORS)


def encode(text: str) -> bytes:
    return text.encode(ENC, ERRORS)


def read_text(p) -> str:
    """A text file's content (decode), LF inside like Path.read_text (universal newlines: a CRLF file's text
    matches what we write; write_text_keep puts its CRLF back)."""
    return decode(p.read_bytes(), p).replace("\r\n", "\n").replace("\r", "\n")


class FileLock:
    """<file>.oglock next to a shared file while it is read, changed and written (another Blender waits up to 5 s; a
    lock older than 10 s is stale: taken; still held after 5 s: goes on without it, logged). Re-entrant in this
    process (the same file locked again inside: no wait)."""
    _held: dict = {}

    def __init__(self, p):
        self.p = p
        self.lock = p.with_name(p.name + ".oglock")
        self.fd = None
        self.key = os.path.normcase(os.path.abspath(str(p)))

    def __enter__(self):
        if FileLock._held.get(self.key):
            FileLock._held[self.key] += 1
            return self
        t0 = time.time()
        while True:
            try:
                self.lock.parent.mkdir(parents=True, exist_ok=True)
                self.fd = os.open(str(self.lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                break
            except FileExistsError:
                try:
                    if time.time() - self.lock.stat().st_mtime > 10:
                        self.lock.unlink()
                        continue
                except OSError:
                    pass
                if time.time() - t0 > 5:
                    log(f"WARNING: {self.lock.name} is held (another export?): {self.p.name} written without it")
                    break
                time.sleep(0.05)
            except OSError as e:                  # (a read-only folder ...: no lock, as before)
                log(f"{self.lock.name}: no lock ({e})")
                break
        FileLock._held[self.key] = 1
        return self

    def __exit__(self, *a):
        n = FileLock._held.get(self.key, 1) - 1
        if n > 0:
            FileLock._held[self.key] = n
            return
        FileLock._held.pop(self.key, None)
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            try:
                self.lock.unlink()
            except OSError:
                pass
            self.fd = None


def atomic_write(p, data: bytes):
    """Write a file in one step: a temp file next to it, then replaced (a crash / error mid-write leaves the
    old file whole: the game's shared files are every level's)."""
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".og-tmp")
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, p)


# ── line endings (Developer Tools > Build Settings > Line endings) ─────────────
# jak-project's .gitattributes is `* text=auto`: with git's core.autocrlf=true (Windows) its checkout is CRLF, and git
# (GitHub Desktop) warns about every LF file in it ("... will be converted to CRLF"). The files the add-on writes whole
# (a level's -obs.gc / .gd / .jsonc, the lt-*.gc files, og-project.jsonc ...) follow the setting: Auto = the install's
# own game.gp's line ends; the game's files it only patches (game.gp, game.gd, level-info.gc, entity.gc ...) keep
# their own. The setting is the project's (og-project.jsonc "user" section "line_endings": the install's checkout).

EOL_KEY = "line_endings"
EOL_MODES = ("AUTO", "LF", "CRLF")
_EOL: dict = {}


def eol_setting() -> str:
    """The project's setting: "AUTO" (default), "LF" or "CRLF" (cached by the project file's mtime)."""
    try:
        from .. import project_file as PF
        p = PF.path()
        key = (str(p), p.stat().st_mtime_ns) if p is not None and p.exists() else (str(p), None)
    except Exception:
        return "AUTO"
    if _EOL.get("set_key") != key:
        try:
            v = str((PF.load(p).get("user") or {}).get(EOL_KEY, "AUTO")).upper() if p is not None else "AUTO"
        except Exception:
            v = "AUTO"
        _EOL.update(set_key=key, set=v if v in EOL_MODES else "AUTO")
    return _EOL["set"]


def set_eol_setting(mode):
    """Write the setting (project file, user section; Auto: the default, not written)."""
    from .. import project_file as PF
    mode = str(mode).upper()
    if mode not in EOL_MODES:
        raise ValueError(f"line endings: {mode}?")
    if PF.set_user({EOL_KEY: (mode, "AUTO")}) is None:
        raise RuntimeError("the project file (og-project.jsonc) couldn't be written: no data folder?")
    _EOL.clear()


def auto_eol() -> str:
    """Auto: the line ends of the install's goal_src/jak1/game.gp ("\\r\\n" if it has any CRLF, else "\\n"; no game.gp:
    "\\n"). Cached by its path + mtime."""
    try:
        from .paths import _game_gp
        gp = _game_gp()
        key = (str(gp), gp.stat().st_mtime_ns)
    except Exception:
        return "\n"
    if _EOL.get("gp_key") != key:
        try:
            crlf = b"\r\n" in gp.read_bytes()
        except OSError:
            crlf = False
        _EOL.update(gp_key=key, gp="\r\n" if crlf else "\n")
    return _EOL["gp"]


def install_eol() -> str:
    """The line end new files / the add-on's own files get: the setting, Auto = auto_eol()."""
    s = eol_setting()
    return "\r\n" if s == "CRLF" else "\n" if s == "LF" else auto_eol()


def eol_for(p, ours=False) -> str:
    """"\\r\\n" or "\\n" for a file about to be written: an existing file keeps its own (CRLF if it has any), unless
    `ours` (a file the add-on writes whole: it follows the setting, so changing it converts them at the next export);
    a new file follows the setting."""
    if not ours:
        try:
            return "\r\n" if b"\r\n" in p.read_bytes() else "\n"
        except OSError:
            pass                                  # (no file yet)
    return install_eol()


def to_eol(text, eol) -> str:
    """text (any line ends) with eol line ends."""
    t = text.replace("\r\n", "\n")
    return t.replace("\n", "\r\n") if eol == "\r\n" else t


def eol_bytes(p, text, ours=False) -> bytes:
    """The bytes a text write of p gives (eol_for's line ends)."""
    return encode(to_eol(text, eol_for(p, ours)))


def same_on_disk(p, text, ours=False) -> bool:
    """p already holds text: ours = byte for byte with the setting's line ends (a file with the other line ends is
    written again); else the text (LF inside) with whatever line ends it has."""
    try:
        raw = p.read_bytes()
    except OSError:
        return False
    if ours:
        return raw == encode(to_eol(text, install_eol()))
    return decode(raw, p).replace("\r\n", "\n").replace("\r", "\n") == text.replace("\r\n", "\n")


def write_text_keep(p, text, ours=False):
    """Write text (LF inside), atomically, with eol_for's line ends: an existing file keeps its own (CRLF if it had
    them); a new one (or `ours`: a file the add-on writes whole) the project's (Build Settings > Line endings)."""
    atomic_write(p, eol_bytes(p, text, ours))


def write_if_changed(p, text, wrote=None, skipped="", ours=False) -> bool:
    """Write a UTF-8 text file only when its content differs (same_on_disk; ours: a file the add-on writes whole,
    its line ends follow the setting). Logs `wrote` (default "Wrote <path>") / `skipped` ("" = nothing). True if
    written."""
    if same_on_disk(p, text, ours):
        if skipped:
            log(skipped)
        return False
    write_text_keep(p, text, ours)
    log(f"Wrote {p}" if wrote is None else wrote)
    return True


def rewrite(path, fn, wrote=None) -> bool:
    """Apply fn(text) to a text file (LF inside, its own line ends kept) and
    write it back if that changed it; logs `wrote` when given. False when
    the file doesn't exist. Under the file's lock (FileLock)."""
    if not path.exists():
        return False
    with FileLock(path):
        if not path.exists():
            return False
        raw = path.read_bytes()
        crlf = b"\r\n" in raw
        new = fn(decode(raw, path).replace("\r\n", "\n"))
        if crlf:
            new = new.replace("\n", "\r\n")
        out = encode(new)
        if out == raw:
            return False
        atomic_write(path, out)
    if wrote:
        log(wrote)
    return True


def patch(p, add_lines, before, label) -> bool:
    """Add our tagged lines to a game file (once), before the last `before`."""
    def fn(txt):
        missing = [l for l in add_lines if l not in txt]
        if not missing:
            return txt
        i = txt.rfind(before)
        if i < 0:
            log(f"WARNING: {p.name}: no '{before.strip()}' to add {label} before")
            return txt
        return txt[:i] + "".join(l + "\n" for l in missing) + txt[i:]
    return rewrite(p, fn, f"Patched {p.name}: {label}")
