"""Keeping your data private on this Mac: keys in the macOS Keychain, the trader/ folder readable only by
you, a log of every change made through the app, and a daily backup copy of your journal and settings.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import subprocess
import sys
import tarfile
from pathlib import Path
from typing import Optional

from tracker.skills import ROOT, TRADER, append_jsonl

SERVICE = "trader-tracker"
SECURITY = "/usr/bin/security"
NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,30}$")
CONFIG_DIR = Path.home() / ".config" / "trader-tracker"
BACKUP_DIR = Path.home() / "Library" / "Application Support" / "trader-tracker" / "backups"
BACKUPS_KEPT = 14
BACKUP_SKIP = ("cache", "flow")             # re-downloadable; keeps each backup small
AUDIT = TRADER / "audit.jsonl"
AUDIT_VALUE_MAX = 60
PRIVATE_DIRS = (TRADER, ROOT / "practice", CONFIG_DIR)


# ---------------------------------------------------------------- keychain
def _keychain_allowed() -> bool:
    """Never touch the real Keychain from the test suite (a test once replaced a real key with a dummy)."""
    return "unittest" not in sys.modules and "pytest" not in sys.modules and not os.environ.get("TRADER_NO_KEYCHAIN")


def keychain_get(name: str) -> Optional[str]:
    """A key saved under service 'trader-tracker', or None (not saved, not on a Mac, or under tests)."""
    if not NAME_RE.fullmatch(name) or not Path(SECURITY).exists() or not _keychain_allowed():
        return None
    try:
        p = subprocess.run([SECURITY, "find-generic-password", "-s", SERVICE, "-a", name, "-w"],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout.strip() or None if p.returncode == 0 else None


def keychain_set(name: str, value: str) -> bool:
    """Save (or replace) a key. The value goes in on standard input, never on the command line,
    so other programs can't see it in the process list."""
    if not NAME_RE.fullmatch(name) or not value or any(c in value for c in '"\\\n\r'):
        raise ValueError("key names are lowercase words; values can't contain quotes, backslashes or new lines")
    if not _keychain_allowed():
        return False
    line = 'add-generic-password -U -s %s -a %s -w "%s"\n' % (SERVICE, name, value)
    try:
        p = subprocess.run([SECURITY, "-i"], input=line, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return p.returncode == 0


def secret(name: str, file: Optional[Path] = None, env: Optional[str] = None) -> Optional[str]:
    """A key from, in order: the environment variable, the Keychain, then the old file."""
    if env and os.environ.get(env):
        return os.environ[env].strip()
    got = keychain_get(name)
    if got:
        return got
    if file and file.exists():
        return file.read_text().strip() or None
    return None


# ---------------------------------------------------------------- permissions
def lock_down(dirs=PRIVATE_DIRS) -> list[str]:
    """Folders 700 and files 600 (only your Mac user can read them). Returns what was changed."""
    changed = []
    for d in dirs:
        if not d.exists():
            continue
        for p in [d, *d.rglob("*")]:
            if p.is_symlink():
                continue
            want = 0o700 if p.is_dir() else 0o600
            if p.stat().st_mode & 0o777 != want:
                os.chmod(p, want)
                changed.append(str(p))
    return changed


def open_to_others(dirs=PRIVATE_DIRS) -> list[str]:
    """Anything in your private folders that other Mac users could read."""
    return [str(p) for d in dirs if d.exists() for p in [d, *d.rglob("*")]
            if not p.is_symlink() and p.stat().st_mode & 0o077]


def filevault_on() -> Optional[bool]:
    """Is the Mac's disk encrypted? None if it can't be told."""
    try:
        p = subprocess.run(["/usr/bin/fdesetup", "status"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return "FileVault is On" in p.stdout if p.returncode == 0 else None


# ---------------------------------------------------------------- change log
def _clean(v: object) -> object:
    if isinstance(v, (int, float, bool)) or v is None:
        return v
    return re.sub(r"\s+", " ", str(v))[:AUDIT_VALUE_MAX]


def audit(action: str, detail: Optional[dict] = None, path=None, now: Optional[dt.datetime] = None) -> dict:
    """One line per change made through the app: when, what, and the (shortened) inputs."""
    rec = {"at": (now or dt.datetime.now()).isoformat(timespec="seconds"), "action": _clean(action),
           "detail": {str(k)[:30]: _clean(v) for k, v in list((detail or {}).items())[:12]}}
    append_jsonl(path or AUDIT, rec)
    return rec


# ---------------------------------------------------------------- backups
def backup(src: Path = TRADER, dest: Path = BACKUP_DIR, today: Optional[str] = None, keep: int = BACKUPS_KEPT) -> Optional[Path]:
    """Once a day: a .tar.gz copy of trader/ (minus downloaded caches) outside the code folder.
    Keeps the newest `keep`. Returns the new file, or None if today's already exists."""
    today = today or dt.date.today().isoformat()
    if not src.exists():
        return None
    dest.mkdir(parents=True, exist_ok=True)
    os.chmod(dest, 0o700)
    out = dest / ("trader-%s.tar.gz" % today)
    if out.exists():
        return None
    tmp = out.with_suffix(".part")

    def keep_it(info: tarfile.TarInfo) -> Optional[tarfile.TarInfo]:
        parts = Path(info.name).parts
        return None if len(parts) > 1 and parts[1] in BACKUP_SKIP else info

    with tarfile.open(tmp, "w:gz") as tar:
        tar.add(src, arcname="trader", filter=keep_it)
    os.chmod(tmp, 0o600)
    tmp.rename(out)
    for old in sorted(dest.glob("trader-*.tar.gz"))[:-keep]:
        old.unlink()
    return out


def last_backup(dest: Path = BACKUP_DIR) -> Optional[str]:
    files = sorted(dest.glob("trader-*.tar.gz")) if dest.exists() else []
    return files[-1].name[7:17] if files else None
