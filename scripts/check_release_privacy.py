from __future__ import annotations

import re
import sys
from getpass import getuser
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TEXT_SUFFIXES = {
    ".bash", ".bib", ".cjs", ".conf", ".csv", ".css", ".diff", ".html",
    ".ini", ".js", ".json", ".md", ".mjs", ".nu", ".patch", ".ps1",
    ".py", ".sh", ".sql", ".sv", ".svh", ".tex", ".toml", ".ts", ".tsv",
    ".txt", ".typ", ".v", ".vh", ".xml", ".yml", ".yaml", ".svg", ".lock",
}
USER_SEGMENT = "/" + "Users" + "/"
HOME_SEGMENT = "/" + "home" + "/"
CURRENT_USERNAME = getuser()
PATTERNS = {
    "Windows absolute path": re.compile(
        r"(?i)\b[A-Z]:" + r"[\\/][^\s'\"<>]+"
    ),
    "home-directory absolute path": re.compile(
        r"(?:" + re.escape(HOME_SEGMENT) + r"[^/\s]+/|"
        + re.escape(USER_SEGMENT) + r"[^/\s]+/)"
    ),
    "current account name": re.compile(re.escape(CURRENT_USERNAME), re.IGNORECASE),
    "personal workspace marker": re.compile(r"(?i)desktop[\\/]try"),
    "embedded API credential": re.compile(
        r"(?i)(?:api[_-]?key|secret[_-]?key)\s*[:=]\s*['\"][^'\"]{16,}['\"]"
    ),
}
SKIP_PARTS = {".replay",".git", ".verify", ".venv", "__pycache__", "dist", "build"}


def main() -> int:
    failures: list[str] = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or any(part in SKIP_PARTS for part in path.parts):
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        relative = path.relative_to(ROOT).as_posix()
        for label, pattern in PATTERNS.items():
            if pattern.search(content):
                failures.append(f"{relative}: {label}")
    if failures:
        print("Release privacy scan failed:")
        print("\n".join(f"- {item}" for item in failures))
        return 1
    print("Release privacy scan passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
