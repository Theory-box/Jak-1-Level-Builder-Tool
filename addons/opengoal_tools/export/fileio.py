# ───────────────────────────────────────────────────────────────────────
# export/fileio.py — OpenGOAL Level Tools
# Writing the game's text files: only when the content changed (an
# unchanged file keeps its date, so (mi) doesn't recompile it), keeping a
# file's own line ends (the game's files can be CRLF on Windows).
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


def write_text_keep(p, text):
    """Write text (LF inside), keeping the file's own line ends (CRLF if it had them), atomically."""
    crlf = p.exists() and b"\r\n" in p.read_bytes()
    atomic_write(p, encode(text.replace("\r\n", "\n").replace("\n", "\r\n") if crlf else text))


def write_if_changed(p, text, wrote=None, skipped="") -> bool:
    """Write a UTF-8 text file only when its content differs. Logs `wrote`
    (default "Wrote <path>") / `skipped` ("" = nothing). True if written."""
    if p.exists() and read_text(p) == text:
        if skipped:
            log(skipped)
        return False
    write_text_keep(p, text)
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
