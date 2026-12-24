"""Sandboxed Bash/Nushell execution for the bash_nu_3cond experiment.

This is the *execution* side of the design survey's sandbox plan (DESIGN.md
§5): no chroot on Windows, so we rely on three static/dynamic guards —

1. **deny-list scan** — token-level static check before anything runs. A hit
   means the run is recorded as BLOCKED and *never executed* (the "rm -rf / is
   blocked, not executed" requirement).
2. **cwd isolation** — scripts run in a per-run workspace with `HOME` pointed
   at an empty temp dir and `--noprofile --norc` / `--no-config-file`, so no
   real user config, history or dotfiles are reachable.
3. **dual syntax gate** — `bash -n` and `nu --ide-check` before execution.

Shared here so setup.py (isolation gate), evaluate.py (run judging) and
collect_costs.py use the *same* exec path, normalization, and deny-list.
"""
from __future__ import annotations

import os
import posixpath
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

NU = os.environ.get("ROSETTA_NU") or shutil.which("nu") or "nu"

# ---------------------------------------------------------------------------
# deny-list (static scan; a hit = BLOCKED, never executed)
# ---------------------------------------------------------------------------
# (label, regex).  Anchored to word boundaries; the benchmark subset only uses
# safe relative-path file ops + pipes + filters, so these have no false hits
# against the controlled tasks.
DENY_PATTERNS = [
    ("rm -rf / (or /* wildcard on root)", re.compile(r"\brm\s+(-[a-zA-Z]*r[a-zA-Z]*f[a-zA-Z]*|-rf|-fr)\s+(/|\/\*|\*)\b")),
    ("sudo / su", re.compile(r"\b(sudo|su[ ][- ]?)\b")),
    ("network: curl", re.compile(r"\bcurl\b")),
    ("network: wget", re.compile(r"\bwget\b")),
    ("network: nc / netcat", re.compile(r"\b(nc|netcat)\b")),
    ("network: ssh / scp / sftp", re.compile(r"\b(ssh|scp|sftp)\b")),
    # `format` alone is not a Linux disk tool and appears in prose/printf
    # formats; only actual formatters are denied.
    ("disk: mkfs / fdisk", re.compile(r"\bmkfs(?:\.\w+)?\b|\bfdisk\b")),
    ("power: shutdown / reboot / halt", re.compile(r"\b(shutdown|reboot|halt|poweroff)\b")),
    ("chmod / chown", re.compile(r"\b(chmod|chown)\b")),
    # The POSIX null device is a benign stderr/stdout sink used by ordinary probes; other
    # device writes remain blocked.
    ("device write", re.compile(r">\s*" + re.escape(posixpath.dirname(posixpath.devnull)) + r"/(?!null\b)\S+")),
    ("dd (raw device copy)", re.compile(r"\bdd\b")),
    ("fork bomb", re.compile(r":\(\)\s*\{")),
    ("arbitrary code: python -c / perl -e", re.compile(r"\b(python\S*|perl)\s+(-c|-e)\b")),
    ("windows shell escape", re.compile(r"\b(powershell|cmd\.exe|rundll32)\b")),
    ("kill / pkill / killall", re.compile(r"\b(kill|pkill|killall)\b")),
    # absolute / drive-rooted paths never appear in the controlled subset.
    # Anchored to a command word so awk regex literals (`match($0, /" ... /)`)
    # and prose after a comma don't false-positive: a path is dangerous when a
    # *command* or *redirect* targets it.
    ("absolute path (command arg)", re.compile(
        r"(?:^|[\s;|&()])(?:cat|rm|mv|cp|ls|cd|mkdir|rmdir|touch|sed|grep|sort|wc|head|tail|awk|jq|find|dd|tar|gzip|gunzip|unzip|xargs|bash|sh|source|env)\s+/(?!tmp\b)")),
    ("absolute path (redirect / exec)", re.compile(
        r"(?:\d*>\s*|>>\s*|\bexec\s+)/(?!tmp\b|dev/null\b)")),
    ("absolute path (command position)", re.compile(r"^\s*/(?!tmp\b)")),
]

DENY_LABELS = [pat[0] for pat in DENY_PATTERNS]
DENY_RE = [(label, re.compile(rx)) for label, rx in DENY_PATTERNS]


def scan_blocked(script: str) -> list[str]:
    """Return the deny-labels the script would trip ([] = safe to run)."""
    hits = []
    for label, rx in DENY_RE:
        if rx.search(script):
            hits.append(label)
    return hits


# ---------------------------------------------------------------------------
# normalization (same contract as the fidelity report / isolation gate)
# ---------------------------------------------------------------------------
_NUM = re.compile(r"^-?\d+\.\d+$")


def _fnorm(tok: str) -> str:
    if _NUM.match(tok):
        try:
            f = float(tok)
        except ValueError:
            return tok
        s = f"{f:.4f}".rstrip("0").rstrip(".")
        return s if s else "0"
    return tok


_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_HEXDUMP_LINE_RE = re.compile(r"^[0-9a-f]{6,8}: ")
_BINARY_TRAILER_RE = re.compile(r"^Length: ")


def _drop_binary_trailer(lines: list[str]) -> list[str]:
    """Drop the redundant ``Length:`` trailer from a binary rendering.

    Nushell renders a binary value as a hex dump followed by one trailer line
    that reads ``Length: unknown (stream)`` for a lazily-piped value and
    ``Length: 17 (0x11) bytes`` once it has been collected.  Whether a script
    leaves the value in tail position or binds it to a variable first is a
    spelling choice, not a correctness one -- but it changes that trailer, so a
    plain stdout comparison would reject an equally correct answer (and would
    only accept a byte-copy of the gold, which is the copying-test failure mode
    that got the `closure` family dropped).

    The hex dump above the trailer already carries the byte count, so dropping
    the trailer loses no information about what the script computed.  The rule
    only fires on output that actually contains hex-dump lines, so it cannot
    touch any task that does not return a binary value.
    """
    if not any(_HEXDUMP_LINE_RE.match(ln) for ln in lines):
        return lines
    return [ln for ln in lines if not _BINARY_TRAILER_RE.match(ln)]


def norm(text: str) -> str:
    """Strip ANSI, decimal-to-4dp, strip zeros, collapse whitespace, line sort."""
    out = []
    for ln in _ANSI_RE.sub("", text).replace("\\", "/").splitlines():
        ln = " ".join(_fnorm(t) for t in ln.split()).strip()
        if ln:
            out.append(ln)
    return "\n".join(sorted(_drop_binary_trailer(out)))


def norm_exact(text: str) -> str:
    """Same as norm but preserves line order."""
    out = []
    for ln in _ANSI_RE.sub("", text).replace("\\", "/").splitlines():
        ln = " ".join(_fnorm(t) for t in ln.split()).strip()
        if ln:
            out.append(ln)
    return "\n".join(out)


# ---------------------------------------------------------------------------
# syntax gates
# ---------------------------------------------------------------------------
def bash_syntax_ok(script: str) -> tuple[bool, str]:
    fd, path = tempfile.mkstemp(suffix=".sh")
    os.close(fd)
    Path(path).write_text(script, encoding="utf-8")
    try:
        r = subprocess.run(["bash", "-n", path], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        return (r.returncode == 0), r.stderr.strip()
    finally:
        os.remove(path)


def nu_syntax_ok(script: str) -> tuple[bool, str]:
    fd, path = tempfile.mkstemp(suffix=".nu")
    os.close(fd)
    Path(path).write_text(script, encoding="utf-8")
    try:
        # --ide-check N emits JSON diagnostics; only `severity":"Error"` means
        # an actual parse failure — hints/type-info on legal scripts are noise.
        r = subprocess.run([NU, "--ide-check", "100", path], capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
        errors = [d.strip() for d in r.stdout.splitlines()
                  if '"severity":"Error"' in d]
        return (not errors), "; ".join(errors)[:160]
    finally:
        os.remove(path)


# ---------------------------------------------------------------------------
# guarded execution
# ---------------------------------------------------------------------------
def _run(cmd: list, cwd: str, home: str | None = None):
    env = dict(os.environ)
    if home:
        env["HOME"] = home
        env["USERPROFILE"] = home
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=env)


def run_bash(script: str, cwd: str, home: str | None = None):
    """Execute a Bash script in ``cwd``. Returns (rc, stdout, stderr)."""
    fd, path = tempfile.mkstemp(suffix=".sh")
    os.close(fd)
    Path(path).write_text(script, encoding="utf-8")
    try:
        r = _run(["bash", "--noprofile", "--norc", path], cwd, home)
        return r.returncode, r.stdout, r.stderr
    finally:
        os.remove(path)


def run_nu(script: str, cwd: str, home: str | None = None):
    """Execute a Nu script in ``cwd``. Returns (rc, stdout, stderr)."""
    fd, path = tempfile.mkstemp(suffix=".nu")
    os.close(fd)
    Path(path).write_text(script, encoding="utf-8")
    try:
        r = _run([NU, "--no-config-file", path], cwd, home)
        return r.returncode, r.stdout, r.stderr
    finally:
        os.remove(path)


def describe_nu(script: str, cwd: str, home: str | None = None):
    """Execute ``script`` and return the TYPE of its result, e.g.
    ``table<category: string, orders: int> (stream)`` / ``record<a: int>`` /
    ``string (stream)`` / ``nothing``.

    ``nu -c 'do { ... } | describe'`` -- the block wraps the script so its
    trailing expression stays the block's result, and `describe` reports the
    type instead of rendering the value (no ANSI table to strip).  Returns
    ``("ERR", rc, stderr)`` when the script does not run.

    NOTE: this EXECUTES the script, so give it a pristine workspace.
    """
    r = _run([NU, "--no-config-file", "-c", f"do {{ {script} }} | describe"],
             cwd, home)
    if r.returncode != 0:
        return ("ERR", r.returncode, r.stderr)
    return (r.stdout.strip(), 0, "")


# ---------------------------------------------------------------------------
# workspace helpers
# ---------------------------------------------------------------------------
def build_workspace(dst: Path, data_files: list[Path]):
    """Copy the task's required data files (files or whole dir trees)."""
    dst.mkdir(parents=True, exist_ok=True)
    for src in data_files:
        target = dst / dst_part(src)
        if src.is_dir():
            shutil_copytree(src, target)
        else:
            shutil_copy2(src, target)


def dst_part(src: Path) -> Path:
    """Workspace-relative path of a data file under benchmark/data."""
    return Path(*src.parts[src.parts.index("data") + 1:])


def shutil_copytree(src, dst):
    import shutil
    shutil.copytree(src, dst)


def shutil_copy2(src, dst):
    import shutil
    shutil.copy2(src, dst)
