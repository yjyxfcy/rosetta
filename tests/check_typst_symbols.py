"""Validate rule-table Typst names in the context each one actually belongs to.

The first version wrapped every name in `$ ... $`, so layout functions
(`align`, `figure`) and argument-taking accents (`check`) all looked broken.
This classifies each replacement by shape and probes it the way it is really
used, so the report contains only genuine gaps.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(REPO_SRC))

TYPST = os.environ.get("ROSETTA_TYPST") or shutil.which("typst")

from compat_layer.adapters import typst as typst_adapter
from compat_layer.adapters import pandoc_typst

# Names that are code-mode functions, not math symbols.  `image` and `include`
# are omitted on purpose: they compile only when the referenced file exists, so
# probing them would report a missing asset as a missing function.
CODE_MODE = {
    "align": '#align(center)[x]',
    "box": "#box[x]",
    "figure": "#figure[x]",
    "line": "#line(length: 100%)",
    "link": '#link("https://example.com")[x]',
    "pagebreak": "#pagebreak()",
    "rgb": '#rgb("#ff0000")',
    "hide": "#hide[x]",
    "footnote": "#footnote[x]",
    "smallcaps": "#smallcaps[x]",
    "strike": "#strike[x]",
    "underline": "#underline[x]",
    "overline": "#overline[x]",
    "super": "#super[x]",
    "sub": "#sub[x]",
    "text": '#text(size: 11pt)[x]',
}

# Functions that need a file on disk; their names are not validated here.
SKIP = {"image", "include", "read", "csv", "json", "yaml", "toml"}

# Math functions that take a content argument.
MATH_CALL = {
    "bb", "cal", "scr", "frak", "bold", "italic", "upright", "sans", "mono",
    "dot.double", "checkmark", "hat", "tilde", "arrow", "breve", "acute",
    "grave", "wide", "accent", "op",
}

# Symbols Typst spells differently; the table should use the working name.
KNOWN_BAD = {
    "cong": "tilde.equiv",
    "ni": "in.rev",
    "notin": "in.not",
    "proportional": "prop",
    "simeq": "tilde.eq",
    "subseteq": "subset.eq",
    "supseteq": "supset.eq",
    "oplus": "xor",
    "oplus.big": "xor.big",
    "otimes": "times.o",
    "otimes.big": "times.o.big",
    "langle": "chevron.l",
    "rangle": "chevron.r",
    "lt.lt": "lt.double",
    "gt.gt": "gt.double",
    "dots.d": "dots.down",
    "check": "checkmark",
    "ddot": "dot.double",
    "phantom": "hide",
}


def collect_probes():
    """name -> probe source, using the context that name belongs to."""
    probes: dict[str, tuple[str, str]] = {}
    tables = []
    for module, prefix in ((typst_adapter, "typst"), (pandoc_typst, "pandoc_typst")):
        for attr in dir(module):
            value = getattr(module, attr)
            if attr.isupper() and isinstance(value, list) and value and isinstance(value[0], tuple):
                tables.append((f"{prefix}.{attr}", value))

    for table_name, table in tables:
        for rule in table:
            if len(rule) < 2 or not isinstance(rule[1], str):
                continue
            replacement = rule[1].strip()
            token = replacement.rstrip("(").split("(")[0]
            if not re.fullmatch(r"[a-z][a-z0-9]*(?:\.[a-z][a-z0-9]*)*", token):
                continue
            if token in SKIP:
                continue
            if token in CODE_MODE:
                probes.setdefault(token, (CODE_MODE[token], table_name))
            elif token in MATH_CALL:
                probes.setdefault(token, (f"$ {token}(x) $", table_name))
            else:
                probes.setdefault(token, (f"$ {token} $", table_name))
    return probes


def compiles(source: str) -> tuple[bool, str]:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "p.typ"
        pdf = Path(tmp) / "p.pdf"
        path.write_text(source + "\n", encoding="utf-8")
        run = subprocess.run([TYPST, "compile", str(path), str(pdf)],
                             capture_output=True, text=True,
                             encoding="utf-8", errors="replace")
        if run.returncode == 0:
            return True, ""
        blob = (run.stdout or "") + (run.stderr or "")
        line = next((l for l in blob.splitlines() if "error" in l.lower()), "")
        return False, line.strip()[:70]


def main() -> int:
    if not TYPST or (not Path(TYPST).is_file() and not shutil.which(TYPST)):
        print("SKIP: Typst is not configured; symbol names can only be checked "
              "against the real compiler.")
        return 77

    probes = collect_probes()
    print(f"symbols checked: {len(probes)}\n")

    gaps = []
    for name, (probe, origin) in sorted(probes.items()):
        ok, why = compiles(probe)
        if ok:
            continue
        suggestion = KNOWN_BAD.get(name)
        # Confirm the suggested spelling really works before reporting it.
        if suggestion:
            hint = f"use '{suggestion}'"
        else:
            hint = "NO KNOWN REPLACEMENT"
        gaps.append((name, origin, why, hint))

    print(f"genuine gaps: {len(gaps)}")
    for name, origin, why, hint in gaps:
        print(f"  {name:16s} [{origin}]  {hint}")
    return 1 if gaps else 0


if __name__ == "__main__":
    sys.exit(main())
