"""The public repo ships no one's personal details or keys: every user connects their own services.
Reads the repo's own text files only (never trader/ or practice/); no network, no Keychain."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", "trader", "practice", "__pycache__", ".playwright-mcp"}
TEXT_SUFFIXES = {".py", ".js", ".html", ".css", ".md", ".json", ".yml", ".yaml", ".txt", ".sh", ""}
EMAIL_RE = re.compile(r"(?<![:\w.%+-])[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+\.)+[A-Za-z]{2,}")   # not https://user:pw@host
ALLOWED_EMAIL_DOMAINS = ("example.com", "example.org")
HOME_PATH_RE = re.compile(r"/(Users|home)/[a-z][a-z0-9_-]+/")
REMOVED = ("schw" + "ab",)


def repo_text_files():
    for p in ROOT.rglob("*"):
        rel = p.relative_to(ROOT)
        if p.is_dir() or SKIP_DIRS.intersection(rel.parts) or p.suffix not in TEXT_SUFFIXES:
            continue
        if p.suffix == "" and p.parent.name != ".githooks" and p.name not in ("LICENSE", "NOTICE"):
            continue
        yield rel, p.read_text(encoding="utf-8", errors="replace")


class NoOwnerInfoTests(unittest.TestCase):
    def test_no_real_email_addresses(self):
        found = [(str(rel), m.group(0)) for rel, text in repo_text_files() for m in EMAIL_RE.finditer(text)
                 if not m.group(0).lower().endswith(ALLOWED_EMAIL_DOMAINS)]
        self.assertEqual(found, [])

    def test_no_home_folder_paths(self):
        found = [(str(rel), m.group(0)) for rel, text in repo_text_files() for m in HOME_PATH_RE.finditer(text)]
        self.assertEqual(found, [])

    def test_removed_broker_is_gone(self):
        found = [str(rel) for rel, text in repo_text_files() if any(w in text.lower() for w in REMOVED)]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
