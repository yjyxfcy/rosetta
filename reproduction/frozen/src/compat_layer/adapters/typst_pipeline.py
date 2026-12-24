"""Typst translation pipeline with multi-engine fallback.

Pipeline:
  1. Preprocess (clean agent-generated LaTeX)
  2. Tylax (Rust AST — best quality when it works)
  3. PandocTypst (AST-based — handles nesting correctly)
  4. TypstAdapter (regex — comprehensive rule coverage)

For each document, returns the first output that compiles with `typst compile`.
Includes content-based caching to avoid re-translating.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Optional

from ..interface import ToolAdapter, TranslationResult

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
import os, shutil
TYLAX_BIN = Path(os.environ.get("ROSETTA_TYLAX", "") or shutil.which("t2l") or "t2l")
PANDOC_BIN = Path(os.environ.get("ROSETTA_PANDOC", "") or shutil.which("pandoc") or "pandoc")


# ============================================================================
# pass-through ("原样保留"): a Typst-only construct the agent cannot express in
# LaTeX (e.g. `#show`) is written verbatim as LaTeX comments between two
# markers; the layer preserves it as raw Typst rather than translating (or
# refusing) it.
#
#   \documentclass{article}
#   % @TYPST-PASSTHROUGH
#   % #show heading: set text(fill: blue)
#   % @END-TYPST-PASSTHROUGH
#   \begin{document} ...
#
# Each block line is `% <typst>`; the `% ` prefix is stripped to recover the
# Typst. The block is replaced by a plain alphanumeric sentinel word
# (`TYPSTPASSTHROUGH<i>MARK`) that survives every engine (Tylax / Pandoc /
# regex) and the 21 post-process fixes untouched, then spliced back.
# ============================================================================

_PT_START = re.compile(r"^\s*%\s*@TYPST-PASSTHROUGH\s*$")
_PT_END = re.compile(r"^\s*%\s*@END-TYPST-PASSTHROUGH\s*$")
_PT_LINE = re.compile(r"^\s*%\s?")
_SENTINEL = re.compile(r"^\s*TYPSTPASSTHROUGH(\d+)MARK\s*$")
_ANY_SENTINEL = re.compile(r"TYPSTPASSTHROUGH(\d+)MARK")
_BULLET = re.compile(r"^\s*(?:[-+*]|\d+\.)\s+$")
_SENTINEL_TEXT = "TYPSTPASSTHROUGH"


class ConversionError(ValueError):
    """A pass-through block cannot be delivered without losing or misplacing it.

    Raised (rather than returned as a failed TranslationResult) so a caller that
    only reads ``result.content`` cannot write out a document whose preserved
    new-tool code was silently dropped, duplicated or moved.
    """


def _extract_passthrough(latex: str) -> tuple[str, list[str]]:
    """Split `% @TYPST-PASSTHROUGH` blocks out of a LaTeX source.

    Returns ``(latex_with_sentinels, typst_blocks)``. Each block is replaced by a
    ``TYPSTPASSTHROUGH<i>MARK`` line that all translation engines carry through
    verbatim, and which we splice back into after the surrounding LaTeX is
    translated. The recovered Typst is stripped of trailing whitespace but
    otherwise verbatim.

    Two ways this could lose code silently, both refused rather than delivered:

    * **unterminated block** -- a missing ``@END`` marker made the reader
      swallow the rest of the document into the block.  The swallowed LaTeX is
      then delivered as raw Typst text; because Typst renders unrecognized text
      literally and ``typst compile`` still succeeds, the run looks like a
      normal success.
    * **sentinel collision** -- the sentinel is an ordinary word, so a document
      that already contained ``TYPSTPASSTHROUGH0MARK`` would have that line
      replaced by a duplicate of block 0.  The marker namespace is reserved:
      any occurrence outside a block is an error rather than a duplicated block.
    """
    lines = latex.splitlines()
    out: list[str] = []
    blocks: list[str] = []
    i = 0
    n = len(lines)
    while i < n:
        if _PT_START.match(lines[i]):
            typ_lines: list[str] = []
            i += 1
            while i < n and not _PT_END.match(lines[i]):
                typ_lines.append(_PT_LINE.sub("", lines[i]))
                i += 1
            if i >= n:
                raise ConversionError(
                    "unterminated `% @TYPST-PASSTHROUGH` block: the `% "
                    "@END-TYPST-PASSTHROUGH` marker is missing, so the rest of "
                    "the document would have been delivered as raw Typst text")
            out.append(f"TYPSTPASSTHROUGH{len(blocks)}MARK")
            blocks.append("\n".join(typ_lines).strip())
            i += 1  # consume the END marker
            continue
        if _SENTINEL_TEXT in lines[i]:
            raise ConversionError(
                f"reserved marker text {_SENTINEL_TEXT!r} appears outside a "
                f"pass-through block (line {i + 1}); it was not written by the "
                f"layer and would collide with a preserved block")
        out.append(lines[i])
        i += 1
    return "\n".join(out), blocks


def _splice_absorbed(line: str, blocks: list[str], found: set[int],
                     tail: list[str] | None = None) -> list[str]:
    """Put an absorbed sentinel's block back where the author wrote it.

    A sentinel is a bare word on its own LaTeX line, so a translator may
    legitimately merge it into what follows.  The common real case is a block
    written *inside a list item* -- which is where a per-item construct
    belongs::

        \\begin{itemize}
          \\item
          % @TYPST-PASSTHROUGH
          % #mark()
          % @END-TYPST-PASSTHROUGH
          Schema version bumped to 14.

    Refusing there would refuse a correctly written document, so the block goes
    back at the sentinel's own column: the first line continues the prefix
    (keeping whatever the engine put there -- a list bullet, usually), the
    remaining lines are re-indented to that column, and the trailing text is
    appended to the block's LAST line rather than emitted as a new one.

    ``tail`` is the remaining source, used for the second shape this has to
    handle: when the engine split the item into ``-  MARK`` and the item text
    as the *next* paragraph (tylax does this), a bullet-prefixed sentinel pulls
    that text back onto its own line, which is what a list item has to look
    like.  Without it the item holds only the marker and its text is silently
    dropped outside the list.
    """
    out: list[str] = []
    while True:
        m = _ANY_SENTINEL.search(line)
        if not m:
            break
        idx = int(m.group(1))
        if idx >= len(blocks):
            raise ConversionError(
                f"translated output carries sentinel {idx}, but the layer "
                f"only issued {len(blocks)} pass-through block(s)")
        if idx in found:
            raise ConversionError(
                f"pass-through sentinel {idx} appears more than once in the "
                f"translated output; splicing it would duplicate block {idx}")
        found.add(idx)
        prefix, suffix = line[:m.start()], line[m.end():]
        pad = " " * len(prefix)
        block_lines = blocks[idx].split("\n")
        out.append(prefix + block_lines[0])
        for bl in block_lines[1:]:
            out.append(pad + bl if bl.strip() else "")
        # The trailing text goes back on the block's LAST line, not on a new
        # one: a one-line block written inside a list item would otherwise emit
        # `-  #mark()` and the item text as two lines, and the text lands
        # outside the item -- the list is silently emptied even though the
        # document still compiles.
        if suffix.strip():
            out[-1] = out[-1] + suffix
        # Bullet-prefixed with no trailing text: the item's text is the next
        # non-blank line (tylax splits them).  Pull it back onto this line.
        elif tail and _BULLET.match(prefix):
            j = 0
            while j < len(tail) and not tail[j].strip():
                j += 1
            if j < len(tail):
                out[-1] = out[-1] + " " + tail[j].strip()
                del tail[:j + 1]
        line = ""
    if line:
        out.append(line)
    return out


def _splice_passthrough(typst: str, blocks: list[str]) -> str:
    """Replace each ``TYPSTPASSTHROUGH<i>MARK`` line with the raw Typst block.

    A sentinel the engine dropped has no anchor left in the output (Tylax
    discards bare lines in the LaTeX *preamble*, where agents naturally put
    global rules), so its block is prepended at the top of the document
    instead: the preamble is where document-global setup lives, and the top of
    a Typst file is where ``#set``/``#show`` rules apply document-wide.

    That fallback is only safe while "no anchor" really means "the engine
    dropped the line".  A sentinel the engine *absorbed into a paragraph* is
    still present in the output, just no longer alone on its line -- see
    :func:`_splice_absorbed`, which now restores it in place instead of
    refusing (refusing a correctly written document is worse than splicing it).
    Marker text that is present but NOT a sentinel shape is still an error, as
    is an index the engine produced twice (which would splice one block in two
    places).
    """
    found: set[int] = set()
    out: list[str] = []
    lines = typst.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        m = _SENTINEL.match(line)
        if m:
            idx = int(m.group(1))
            if idx >= len(blocks):
                raise ConversionError(
                    f"translated output carries sentinel {idx}, but the layer "
                    f"only issued {len(blocks)} pass-through block(s)")
            if idx in found:
                raise ConversionError(
                    f"pass-through sentinel {idx} appears more than once in the "
                    f"translated output; splicing it would duplicate block {idx}")
            found.add(idx)
            out.append(blocks[idx])
            i += 1
            continue
        if _ANY_SENTINEL.search(line):
            # ``tail`` is a view of what has not been emitted yet, so an
            # absorbed sentinel can pull the item text the engine moved onto
            # the next paragraph back into its own list item.
            tail = lines[i + 1:]
            out.extend(_splice_absorbed(line, blocks, found, tail))
            i = len(lines) - len(tail)
            continue
        if _SENTINEL_TEXT in line:
            raise ConversionError(
                "reserved marker text appears in the translated output in a "
                f"shape the layer did not issue ({line.strip()[:80]!r}); its "
                f"block cannot be placed where the author wrote it")
        out.append(line)
        i += 1
    missing = [b for i, b in enumerate(blocks) if i not in found]
    if missing:
        return "\n\n".join(missing) + "\n\n" + "\n".join(out)
    return "\n".join(out)


# The reverse direction (Typst → LaTeX) uses the same mechanism, mirrored: a
# Typst-only construct is marked with Typst line comments and preserved verbatim
# as a LaTeX comment block. This makes the round-trip symmetric — ``old_to_new``
# consumes the same block ``new_to_old`` emits.

_PT_START_TYP = re.compile(r"^\s*//\s*@TYPST-PASSTHROUGH\s*$")
_PT_END_TYP = re.compile(r"^\s*//\s*@END-TYPST-PASSTHROUGH\s*$")


def _extract_passthrough_typst(typst: str) -> tuple[str, list[str]]:
    """Split ``// @TYPST-PASSTHROUGH`` blocks out of a Typst source.

    Returns ``(typst_with_sentinels, typst_blocks)``. The block lines are raw
    Typst (not comments); only the start/end markers are comments.

    An unterminated block is refused for the same reason as in the forward
    direction: the swallow would deliver the rest of the Typst document as a
    comment block in the LaTeX result, i.e. silently delete it.
    """
    lines = typst.splitlines()
    out: list[str] = []
    blocks: list[str] = []
    i = 0
    n = len(lines)
    while i < n:
        if _PT_START_TYP.match(lines[i]):
            typ_lines: list[str] = []
            i += 1
            while i < n and not _PT_END_TYP.match(lines[i]):
                typ_lines.append(lines[i])
                i += 1
            if i >= n:
                raise ConversionError(
                    "unterminated `// @TYPST-PASSTHROUGH` block: the `// "
                    "@END-TYPST-PASSTHROUGH` marker is missing, so the rest of "
                    "the document would have been delivered as a LaTeX comment")
            out.append(f"TYPSTPASSTHROUGH{len(blocks)}MARK")
            blocks.append("\n".join(typ_lines).strip())
            i += 1  # consume the END marker
            continue
        out.append(lines[i])
        i += 1
    return "\n".join(out), blocks


def _splice_passthrough_to_latex(latex: str, blocks: list[str]) -> str:
    """Replace each ``TYPSTPASSTHROUGH<i>MARK`` line with a LaTeX comment block.

    Unlike the forward direction there is no positional fallback to fall back
    on: a sentinel this direction fails to find means the preserved construct is
    simply gone from the delivered LaTeX, with nothing in the output to show it
    was ever written.  That is refused rather than delivered.
    """
    found: set[int] = set()
    out: list[str] = []
    for line in latex.splitlines():
        m = _SENTINEL.match(line)
        if m:
            idx = int(m.group(1))
            if idx >= len(blocks):
                raise ConversionError(
                    f"translated output carries sentinel {idx}, but the layer "
                    f"only issued {len(blocks)} pass-through block(s)")
            if idx in found:
                raise ConversionError(
                    f"pass-through sentinel {idx} appears more than once; "
                    f"splicing it would duplicate block {idx}")
            found.add(idx)
            out.append("% @TYPST-PASSTHROUGH")
            for tl in blocks[idx].splitlines():
                out.append("% " + tl)
            out.append("% @END-TYPST-PASSTHROUGH")
            continue
        out.append(line)
    lost = [i for i in range(len(blocks)) if i not in found]
    if lost:
        raise ConversionError(
            f"pass-through block(s) {lost} had no sentinel left in the "
            f"translated output, so their preserved Typst would have been "
            f"silently dropped from the delivered LaTeX")
    return "\n".join(out)


# ============================================================================
# Cache
# ============================================================================


class _Cache:
    """Content-hash → (typst_output, engine_name) cache."""

    def __init__(self, max_size: int = 512):
        self._data: dict[str, tuple[str, str]] = {}
        self._max = max_size

    @staticmethod
    def _hash(content: str) -> str:
        return hashlib.sha256(content.encode("utf-8")).hexdigest()[:32]

    def get(self, content: str) -> tuple[str, str] | None:
        return self._data.get(self._hash(content))

    def put(self, content: str, typst: str, engine: str):
        key = self._hash(content)
        if key not in self._data and len(self._data) >= self._max:
            # Evict oldest
            oldest = next(iter(self._data))
            del self._data[oldest]
        self._data[key] = (typst, engine)

    def stats(self) -> dict:
        return {"size": len(self._data), "max": self._max}


# ============================================================================
# Compilation check
# ============================================================================


def _typst_compiles(typst: str, timeout: float = 15.0) -> bool:
    """Check if Typst code compiles successfully."""
    if not typst or not typst.strip():
        return False
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tf = Path(tmp) / "test.typ"
            tf.write_text(typst, encoding="utf-8")
            r = subprocess.run(
                ["typst", "compile", str(tf)],
                capture_output=True,
                timeout=timeout,
                encoding="utf-8",
                errors="replace",
            )
            return r.returncode == 0
    except Exception:
        return False


# ============================================================================
# Engine 1: Tylax (Rust AST)
# ============================================================================


_HEADING_LINE = re.compile(r"^(=+)(?=\s|$)")
_FENCE_LINE = re.compile(r"^\s*```")


def _fence_mask(text: str) -> list[bool]:
    """Per-line flags marking the lines that sit inside a ``` fenced block.

    The heading-ladder promotion must not touch fenced blocks: a line
    starting with ``=`` inside a code listing is literal content.
    """
    mask: list[bool] = []
    inside = False
    for line in text.splitlines():
        if _FENCE_LINE.match(line):
            mask.append(True)
            inside = not inside
        else:
            mask.append(inside)
    return mask


def _promote_headings(typst: str) -> str:
    """Lift Tylax's heading ladder so its shallowest heading is top level.

    Tylax numbers headings one level too deep when the document has no
    ``\\chapter``: ``\\section`` arrives as ``==``, so every title renders as
    ``0.1.`` rather than ``1.``.  Promote by exactly the amount that puts the
    shallowest heading at ``=`` -- a book-class document, where ``\\chapter``
    already maps to ``=``, is therefore left untouched.
    """
    lines = typst.splitlines()
    fenced = _fence_mask(typst)
    heads: list[tuple[int, int]] = []
    for i, line in enumerate(lines):
        if fenced[i]:
            continue
        m = _HEADING_LINE.match(line)
        if m:
            heads.append((i, len(m.group(1))))
    if not heads:
        return typst

    shift = min(level for _, level in heads) - 1
    if shift <= 0:
        return typst

    # shift < min level, so every promoted line keeps at least one "=".
    for i, level in heads:
        lines[i] = "=" * (level - shift) + lines[i][level:]
    return "\n".join(lines)


def _translate_tylax(latex: str, timeout: float = 30.0) -> str:
    """Translate via Tylax CLI. Returns Typst string or empty on failure."""
    if not TYLAX_BIN.exists():
        return ""
    try:
        args = [str(TYLAX_BIN), "--direction", "l2t"]
        if len(latex) > 200 or "\\documentclass" in latex:
            args.insert(1, "--full-document")
        r = subprocess.run(
            args,
            input=latex,
            capture_output=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
        if r.returncode != 0:
            return ""
        output = r.stdout.strip()
        if not output:
            return ""

        # Fixes for known Tylax bugs
        output = re.sub(r"(={2,4}) \*$", r"\1 ", output, flags=re.MULTILINE)
        output = re.sub(r"^/ ", "- ", output, flags=re.MULTILINE)
        output = re.sub(r"\n// Conversion warnings:.*$", "", output, flags=re.DOTALL)
        output = _promote_headings(output)
        output = re.sub(r"\n{3,}", "\n\n", output)

        return output.strip()
    except Exception:
        return ""


# ============================================================================
# Engine 2: PandocTypst (AST-based)
# ============================================================================


def _translate_pandoc_ast(latex: str, timeout: float = 30.0) -> str:
    """Translate via Pandoc AST (pandoc -f latex -t json → PandocTypst).

    Uses the pandoc_typst.py AST walker which handles nesting correctly.
    """
    if not PANDOC_BIN.exists():
        return ""

    try:
        from .pandoc_typst import pandoc_latex_to_typst
        result = pandoc_latex_to_typst(latex)
        if result and len(result.strip()) > 10:
            return result.strip()
    except Exception:
        pass

    return ""


def _translate_pandoc_direct(latex: str, timeout: float = 30.0) -> str:
    """Translate via Pandoc direct mode (pandoc -f latex -t typst).

    Fallback if AST mode doesn't work.
    """
    if not PANDOC_BIN.exists():
        return ""
    try:
        r = subprocess.run(
            [str(PANDOC_BIN), "-f", "latex", "-t", "typst", "--standalone"],
            input=latex,
            capture_output=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
        if r.returncode != 0:
            return ""
        output = r.stdout.strip()
        if output:
            # Apply light post-processing
            from .typst import TypstAdapter
            adapter = TypstAdapter()
            output = adapter._cleanup(output)
        return output if len(output) > 10 else ""
    except Exception:
        return ""


# ============================================================================
# Typst post-processing — fix common translation artifacts
# ============================================================================

_ACCENTS = {
    "`a": "à", "`e": "è", "`i": "ì", "`o": "ò", "`u": "ù",
    "'a": "á", "'e": "é", "'i": "í", "'o": "ó", "'u": "ú",
    '"a': "ä", '"e': "ë", '"i': "ï", '"o': "ö", '"u': "ü",
    "~a": "ã", "~n": "ñ", "~o": "õ",
    "=a": "ā", "=e": "ē", "=i": "ī", "=o": "ō", "=u": "ū",
    ".z": "ż",
}


def _extract_bibitems(latex: str) -> dict[str, str]:
    """Map citation key → raw LaTeX entry text from \\bibitem blocks."""
    bib: dict[str, str] = {}
    if "\\bibitem" not in latex and "thebibliography" not in latex:
        return bib
    for m in re.finditer(
        r"\\bibitem(?:\[[^\]]*\])?\s*\{([^}]*)\}\s*(.*?)(?=\\bibitem|\\end\{thebibliography\}|$)",
        latex,
        flags=re.DOTALL,
    ):
        key = m.group(1).strip()
        entry = m.group(2).strip()
        if key and entry:
            bib[key] = entry
    return bib


def _clean_bib_entry(entry: str) -> str:
    """Convert a raw LaTeX \\bibitem entry into readable Typst text."""
    text = re.sub(r"\s+", " ", entry).strip()
    text = text.replace("~", " ")
    # \c{c} → ç (before the generic accent rule)
    text = re.sub(r"\\c\{([a-zA-Z])\}", lambda m: {"c": "ç", "C": "Ç"}.get(m.group(1), m.group(1)), text)
    # \emph{...}/\textit{...} → _..._ ; \textbf{...} → *...* ; \texttt{...} → `...`
    text = re.sub(r"\\(?:emph|textit)\{([^{}]*)\}", r"_\1_", text)
    text = re.sub(r"\\textbf\{([^{}]*)\}", r"*\1*", text)
    text = re.sub(r"\\texttt\{([^{}]*)\}", r"`\1`", text)
    # accents: \`{e}, \'e, \"o, \~n, \=a, \.z
    text = re.sub(r"\\([`'\"~=.])\s*\{?([a-zA-Z])\}?",
                  lambda m: _ACCENTS.get(m.group(1) + m.group(2).lower(), m.group(2)), text)
    # strip any remaining LaTeX commands and stray braces
    text = re.sub(r"\\[a-zA-Z]+\*?", "", text)
    text = text.replace("{", "").replace("}", "")
    return re.sub(r"\s+", " ", text).strip()


def _extract_cite_keys(latex: str) -> set[str]:
    """Citation keys referenced by \\cite / \\citep / \\citet etc."""
    keys: set[str] = set()
    for m in re.finditer(r"\\cite[a-z]*\*?\{([^}]*)\}", latex):
        for k in m.group(1).split(","):
            k = k.strip()
            if k:
                keys.add(k)
    return keys


def _post_process_citations(typst: str, original_latex: str) -> str:
    """Recover citations that Tylax drops.

    Tylax preserves the preprocessor's ``@key`` in the body, but the
    bibliography environment is stripped, leaving orphan ``@key`` references.
    Typst cannot reference a plain-text label, so instead we escape ``@key`` to
    literal text (``\\@key``) and re-append a References section, preserving the
    citation content without relying on Typst's bibliography machinery.
    """
    if not original_latex or not typst:
        return typst
    cite_keys = _extract_cite_keys(original_latex)
    bib = _extract_bibitems(original_latex)
    if not cite_keys and not bib:
        return typst

    # Escape orphan @key references to literal text so they compile (longest
    # keys first to avoid partial-overlap replacement).
    for key in sorted(cite_keys, key=len, reverse=True):
        typst = re.sub(r"(?<!\\)@" + re.escape(key), r"\\@" + key, typst)

    # Re-append a References section if the document cites something.
    if bib and not re.search(r"(?im)^=+\s*references?", typst):
        lines = ["", "= References", ""]
        for key, entry in bib.items():
            lines.append(_clean_bib_entry(entry))
        typst = typst.rstrip() + "\n" + "\n".join(lines) + "\n"

    return typst


_MATH_SPAN = re.compile(r"(?<!\\)\$((?:[^$\\]|\\.)*)\$", re.DOTALL)


def _fix_in_math(text: str, pairs: list[tuple[str, str]]) -> str:
    """Apply command-fragment repairs inside ``$...$`` spans only.

    These repairs exist because a regex translation can drop the backslash and
    one letter of a math command, leaving ``an`` where ``\\tan`` was.  Spread
    over the whole document the same rules rewrite ordinary prose -- ``an`` is
    one of the commonest words in English, and repairing it turns every ``an``
    in the body into ``tan``.  Confining them to math keeps the repair and
    drops the collateral damage.
    """
    def repair(span: str) -> str:
        for wrong, correct in pairs:
            span = re.sub(rf"\b{re.escape(wrong)}\b", correct, span)
        return span

    return _MATH_SPAN.sub(lambda m: "$" + repair(m.group(1)) + "$", text)


def _protect_mask(text: str) -> list[bool]:
    """Characters the quote repair must leave alone.

    Raw blocks and math give `` `` `` and ``''`` a meaning of their own: a lone
    backtick delimits a raw block, and in math ``x''`` is a double prime.  A
    blanket rewrite there would damage real content instead of fixing a
    quotation, so both are masked out before the repair runs.
    """
    n = len(text)
    mask = [False] * n
    for m in _MATH_SPAN.finditer(text):
        for i in range(m.start(), m.end()):
            mask[i] = True

    pos = 0
    fenced = False
    for line in text.split("\n"):
        end = pos + len(line)
        if _FENCE_LINE.match(line):
            for i in range(pos, end):
                mask[i] = True
            fenced = not fenced
        elif fenced:
            for i in range(pos, end):
                mask[i] = True
        else:
            # Inline raw opens at a backtick that touches no other backtick and
            # runs to the next such backtick.  LaTeX's `` and '' arrive as
            # backtick pairs, which this test deliberately refuses to pair up.
            i = pos
            while i < end:
                if (text[i] == "`" and not mask[i]
                        and (i == 0 or text[i - 1] != "`")
                        and (i + 1 >= n or text[i + 1] != "`")):
                    j = i + 1
                    while j < end and text[j] != "`":
                        j += 1
                    if j < end:
                        for k in range(i, j + 1):
                            mask[k] = True
                        i = j + 1
                        continue
                i += 1
        pos = end + 1
    return mask


def _fix_quotes(typst: str) -> str:
    """Render LaTeX's double-quote ligatures as the characters they stand for.

    LaTeX writes an opening double quote as ```` `` ```` and a closing one as
    ``''``.  Left untouched they reach Typst as backticks, and a backtick there
    opens a raw block -- so the page shows a stray backtick and an apostrophe
    where the quotation should be.

    Only the doubled forms are rewritten.  A single backtick is left alone on
    purpose: in the Typst output it is just as likely to be the remains of an
    accent -- LaTeX's ``Nicol\\`o`` arrives as a bare backtick before the ``o``
    -- and rewriting that would put a quote mark inside a name.
    """
    mask = _protect_mask(typst)
    out: list[str] = []
    i, n = 0, len(typst)
    while i < n:
        if not mask[i]:
            if typst.startswith("``", i):
                out.append("“")
                i += 2
                continue
            if typst.startswith("''", i):
                out.append("”")
                i += 2
                continue
        out.append(typst[i])
        i += 1
    return "".join(out)


def _post_process_typst(typst: str, original_latex: str = "") -> str:
    """Fix common artifacts in translated Typst that prevent compilation.

    These bugs come from regex-based translation where LaTeX commands
    are partially stripped, leaving orphaned fragments.
    """
    if not typst:
        return ""

    # 0. Recover citations before rule 21 strips orphan @refs.
    typst = _post_process_citations(typst, original_latex)

    # 0b. LaTeX quote ligatures, before anything else can look like a backtick.
    typst = _fix_quotes(typst)

    # 1. Collapse excessive blank lines
    typst = re.sub(r'\n{3,}', '\n\n', typst)

    # 2. Fix orphaned Greek letter fragments
    # Use \b (word boundary) for safe matching
    greek_fixes = [
        ('heta', 'theta'), ('igma', 'sigma'), ('psilon', 'epsilon'),
        ('ambda', 'lambda'), ('lpha', 'alpha'), ('amma', 'gamma'),
        ('elta', 'delta'), ('mega', 'omega'),
    ]
    typst = _fix_in_math(typst, greek_fixes)

    # 3. Fix orphaned math fragments
    # (\frac → rac when \f prefix is stripped)
    # Use \b (word boundary) for safer matching — avoids matching inside words
    math_fixes = [
        ('rac', 'frac'), ('qrt', 'sqrt'),
    ]
    typst = _fix_in_math(typst, math_fixes)

    # 3b. More math fragments
    short_fixes = [('um', 'sum'), ('im', 'lim'), ('og', 'log'),
                   ('xp', 'exp'), ('os', 'cos'), ('an', 'tan')]
    typst = _fix_in_math(typst, short_fixes)

    # 4. Fix \label → kind: in non-figure contexts
    # "kind:" should only appear inside #figure()
    # If it appears as a standalone line, it's a mis-translated \label
    typst = re.sub(r'^\s*kind:\s*"([^"]*)"\s*$', r'<\1>', typst, flags=re.MULTILINE)

    # 5. Fix unclosed lr() delimiters
    # Count lr( and ) to find unclosed ones
    # lr( without matching ) → add )
    lines = typst.split('\n')
    for i, line in enumerate(lines):
        lr_count = line.count('lr(')
        # Simple check: if lr( exists without closing ), remove the lr(
        # This is conservative but safe
        if lr_count > 0:
            depth = 0
            fixed = []
            j = 0
            while j < len(line):
                if line[j:j+3] == 'lr(':
                    fixed.append('(')  # Replace lr( with (
                    j += 3
                    continue
                elif line[j:j+3] == 'lr(':  # Won't match but safe
                    fixed.append(line[j])
                else:
                    fixed.append(line[j])
                j += 1
            lines[i] = ''.join(fixed)
    typst = '\n'.join(lines)

    # 6. Auto-add math import if math font commands are used
    math_fonts = ['math.bb(', 'math.cal(', 'math.scr(', 'math.frak(', 'math.bold(',
                  'math.italic(', 'math.upright(', 'math.sans(', 'math.mono(']
    if any(f in typst for f in math_fonts):
        if '#import math:' not in typst:
            needed = []
            if 'math.bb(' in typst: needed.append('bb')
            if 'math.cal(' in typst: needed.append('cal')
            if 'math.scr(' in typst: needed.append('scr')
            if 'math.frak(' in typst: needed.append('frak')
            if 'math.bold(' in typst: needed.append('bold')
            if 'math.italic(' in typst: needed.append('italic')
            if 'math.upright(' in typst: needed.append('upright')
            if 'math.sans(' in typst: needed.append('sans')
            if 'math.mono(' in typst: needed.append('mono')
            if needed:
                funcs = ", ".join(needed)
                import_line = f'#import math: {funcs}\n'
                typst = import_line + typst

    # 7. Fix nested #figure() — collapse double nesting
    typst = re.sub(
        r'#figure\(\s*\n\s*caption:\s*(\[[^\]]+\]),\s*\n\s*#figure\(',
        r'#figure(\n  caption: \1,\n  ',
        typst,
    )

    # 8. Fix unclosed brackets in lr() patterns
    # Replace remaining lr(X with just X (Typst auto-sizes anyway)
    typst = re.sub(r'lr\(([^)]*)$', r'\1', typst, flags=re.MULTILINE)

    # 9. Strip stray backslash-command fragments
    typst = re.sub(r'\\(small|tiny|footnotesize|large|Large|LARGE|huge|Huge)\b', '', typst)
    typst = re.sub(r'\\(centering|raggedright|raggedleft|noindent|indent|newpage|pagebreak|clearpage|linebreak)\b', '', typst)
    typst = re.sub(r'\\[a-z]+\s*\{\s*\}', '', typst)  # empty commands

    # 10. Fix concatenated words from stripped commands
    for pair in ['xdx', 'ydy', 'zdz', 'udu', 'vdv', 'df', 'dt', 'dx', 'dy', 'dz', 'du', 'dv', 'dw', 'dr']:
        typst = re.sub(rf'\b{pair}\b', f'{pair[0]} {pair[1:]}', typst)

    # 11. Fix exp(lr( → exp(  (lr is redundant inside exp)
    typst = re.sub(r'exp\(lr\(([^)]*)\)\)', r'exp(\1)', typst)
    typst = re.sub(r'exp\(lr\(([^)]*)\)([^)])', r'exp(\1))\2', typst)

    # 12. Fix leftover LaTeX environment tags
    typst = re.sub(r'\\begin\{[a-zA-Z]+\*?\}\s*', '', typst)
    typst = re.sub(r'\\end\{[a-zA-Z]+\*?\}\s*', '', typst)

    # 13. Fix escaped # that should remain
    typst = re.sub(r'(?<!\\)\\#', '#', typst)

    # 14. Fix Tylax label issues — only strip URL/domain labels
    # Tylax creates <label> for URLs and citation keys which Typst can't resolve
    # Be CONSERVATIVE: only fix URL-like labels, keep everything else
    typst = re.sub(r'<(https?://[^>]+)>', r'\1', typst)
    typst = re.sub(r'<(www\.[^>]+)>', r'\1', typst)
    typst = re.sub(r'<(ftp://[^>]+)>', r'\1', typst)
    typst = re.sub(r'<(mailto:[^>]+)>', r'\1', typst)
    # Domain-looking labels: example.org, example.com, etc.
    # Only strip if it looks like a domain (contains dot with TLD)
    typst = re.sub(r'<([a-zA-Z0-9][a-zA-Z0-9.-]*\.[a-zA-Z]{2,})>', r'\1', typst)
    # Citation keys that Tylax converts to labels: <authorYear>
    # Convert to Typst citation @authorYear
    typst = re.sub(r'<([a-zA-Z][a-zA-Z0-9]{2,30}[0-9]{4}[a-z]?)>', r'@\1', typst)

    # 15. Fix Tylax citation bug: #cite(@key) → @key  (@ is invalid in code mode)
    typst = re.sub(r'#cite\(((?:@[a-zA-Z0-9:_-]+,?\s*)+)\)',
                   lambda m: ' '.join(k.strip() for k in m.group(1).split(',')), typst)
    # Fix bibliography entries: "]\n@key" → "]\n<key>" (Tylax emits citation key
    # as a reference, but it should be a label definition)
    typst = re.sub(r'\]\s+@([a-zA-Z0-9:_-]+)', r'] <\1>', typst)

    # 16a. Fix @ in #link text: Typst misparses @domain in [text] as reference
    def _escape_link_text(m):
        url = m.group(1)
        text = m.group(2).replace('@', '\\@')
        return f'#link("{url}")[{text}]'
    typst = re.sub(r'#link\("([^"]+)"\)\[([^\]]*)\]', _escape_link_text, typst)

    # 15. Fix standalone \nonumber remnants that Tylax leaves
    typst = re.sub(r'\bnonumber\b', '', typst)

    # 16. Remove stray | on lines (Tylax leaves pipe from \verb|...|)
    # Only on otherwise empty lines to avoid breaking math mode |
    typst = re.sub(r'^\s*\|\s*$', '', typst, flags=re.MULTILINE)
    # Also strip | that appears as a standalone character between words
    typst = re.sub(r'\|\s+\|', ' ', typst)
    typst = re.sub(r'(?<=\s)\|(?=\s)', ' ', typst)

    # 17. Fix stray ^ and _ outside math mode
    # Tylax sometimes leaves these from \^{} or \_{}
    # Remove isolated ^ that's followed by whitespace/punctuation (artifacts)
    typst = re.sub(r'\^(?=\s|$|[.,;:!?)\]}"])', ' ', typst)

    # 18. Fix `\*` in text mode (Tylax leaves starred section markers like === \*)
    typst = re.sub(r'(={2,4}) \*$', r'\1 ', typst, flags=re.MULTILINE)

    # 19. Fix \label{} translated as kind: outside #figure
    typst = re.sub(r'^\s*kind:\s*"([^"]*)"\s*$', r'<\1>', typst, flags=re.MULTILINE)

    # 20. Fix bibliography remnants — strip \bibliography{}, \bibliographystyle{}, \bibitem
    typst = re.sub(r'\\bibliography\s*\{[^}]*\}', '', typst)
    typst = re.sub(r'\\bibliographystyle\s*\{[^}]*\}', '', typst)

    # 21. Fix orphan references: @key with no <key> label → plain text
    # Tylax sometimes emits @ref to a label it never defined (e.g. figure
    # sub-captions). Strip the @ so it compiles instead of erroring.
    # Do NOT strip an already-escaped \@ (literal text, added by citation recovery).
    # Do NOT strip an @ that follows a word character: that one is an email
    # address (info@example.com), not a reference.  A reference is only a
    # reference where Typst would parse one, and Typst requires the @ to start
    # at a word boundary, so this also matches Typst's own reading.
    defined_labels = set(re.findall(r'<([a-zA-Z0-9:_-]+)>', typst))
    def _fix_orphan_ref(m):
        key = m.group(1)
        if key not in defined_labels:
            return key  # strip @ for orphan refs
        return m.group(0)
    typst = re.sub(r'(?<![\w\\])@([a-zA-Z0-9:_-]+)', _fix_orphan_ref, typst)

    return typst.strip()


# ============================================================================
# Engine 3: TypstAdapter (regex-based v2 rules)
# ============================================================================


def _translate_regex(latex: str) -> str:
    """Translate via TypstAdapter (comprehensive regex rules)."""
    try:
        from .typst import TypstAdapter
        adapter = TypstAdapter()
        result = adapter.old_to_new(latex)
        if result.success and len(result.content.strip()) > 10:
            return _post_process_typst(result.content.strip())
    except Exception:
        pass
    return ""


# ============================================================================
# Pipeline
# ============================================================================


def _ensure_latex_skeleton(tex: str) -> str:
    """Wrap a reverse-translated LaTeX fragment in a compilable document
    skeleton. Tylax `t2l` and the regex reverse adapter emit bare fragments
    without \\documentclass / \\begin{document}, which xelatex rejects."""
    if not tex or "\\documentclass" in tex:
        return tex
    return (
        "\\documentclass{article}\n"
        "\\begin{document}\n"
        f"{tex}\n"
        "\\end{document}\n"
    )


class TypstPipeline(ToolAdapter):
    """Multi-engine Typst translation with fallback.

    Engine order:
      1. Tylax (Rust AST, best quality)
      2. Pandoc AST (handles nesting/delimiters correctly)
      3. Pandoc direct (pandoc -t typst)
      4. Regex adapter (comprehensive rules, always succeeds)

    For each document, the first engine whose output compiles is used.
    All results are cached by content hash.
    """

    tool_name = "Typst"
    old_tool_name = "LaTeX"
    old_extension = ".tex"
    new_extension = ".typ"

    def __init__(self, cache_size: int = 512, verbose: bool = True):
        self._cache = _Cache(max_size=cache_size)
        self.verbose = verbose

        # Statistics
        self.stats = {
            "total": 0,
            "cache_hits": 0,
            "preprocess_fixes": 0,
            "tylax_wins": 0,
            "pandoc_ast_wins": 0,
            "pandoc_direct_wins": 0,
            "regex_wins": 0,
            "all_failed": 0,
            "compile_success": 0,
            "compile_failure": 0,
        }

    # ------------------------------------------------------------------
    # Core translation
    # ------------------------------------------------------------------

    def old_to_new(self, content: str, filepath: str = "") -> TranslationResult:
        """LaTeX → Typst with preprocessing + multi-engine fallback."""
        self.stats["total"] += 1

        # Extract `% @TYPST-PASSTHROUGH` blocks before caching/translation; they
        # carry raw Typst that no engine should touch. The sentinel survives the
        # whole pipeline and is spliced back on every return path below.
        original = content
        content, blocks = _extract_passthrough(content)

        # Check cache
        cached = self._cache.get(content)
        if cached is not None:
            self.stats["cache_hits"] += 1
            typst, engine = cached
            if blocks:
                typst = _splice_passthrough(typst, blocks)
            return TranslationResult.ok(
                typst,
                method=f"pipeline:{engine}",
                metadata={"engine": engine, "cached": True, "passthrough": len(blocks)},
            )

        # Preprocess
        from .latex_preprocessor import preprocess
        pre_result = preprocess(content, verbose=False)
        latex_clean = pre_result.content
        self.stats["preprocess_fixes"] += pre_result.fix_count

        if self.verbose and pre_result.fix_count > 0:
            print(f"  [pipeline] {filepath or 'input'}: {pre_result.fix_count} preprocess fixes")

        # Try engines in order
        engines = [
            ("tylax", lambda: _translate_tylax(latex_clean)),
            ("pandoc_ast", lambda: _translate_pandoc_ast(latex_clean)),
            ("pandoc_direct", lambda: _translate_pandoc_direct(latex_clean)),
            ("regex", lambda: _translate_regex(content)),  # Original content for regex
        ]

        best_result = None
        best_engine = "none"

        for engine_name, engine_fn in engines:
            try:
                typst_output = engine_fn()
            except Exception:
                typst_output = ""

            if not typst_output:
                continue

            # Apply post-processing to fix common translation artifacts
            typst_output = _post_process_typst(typst_output, content)

            # Store the first result regardless
            if best_result is None:
                best_result = typst_output
                best_engine = engine_name

            # Check if it compiles
            if _typst_compiles(typst_output):
                if self.verbose:
                    print(f"  [pipeline] {filepath or 'input'}: {engine_name} COMPILES")
                self._cache.put(content, typst_output, engine_name)
                self.stats[f"{engine_name}_wins"] += 1
                self.stats["compile_success"] += 1
                if blocks:
                    typst_output = _splice_passthrough(typst_output, blocks)
                return TranslationResult.ok(
                    typst_output,
                    method=f"pipeline:{engine_name}",
                    metadata={
                        "engine": engine_name,
                        "preprocess_fixes": pre_result.fix_count,
                        "compiles": True,
                        "passthrough": len(blocks),
                    },
                )

        # No engine produced compilable output — return best available
        if best_result is not None:
            self.stats["compile_failure"] += 1
            if self.verbose:
                print(f"  [pipeline] {filepath or 'input'}: {best_engine} (no compile)")
            self._cache.put(content, best_result, best_engine)
            if blocks:
                best_result = _splice_passthrough(best_result, blocks)
            return TranslationResult.ok(
                best_result,
                method=f"pipeline:{best_engine}",
                warnings=["Output does not compile with typst"],
                metadata={
                    "engine": best_engine,
                    "preprocess_fixes": pre_result.fix_count,
                    "compiles": False,
                    "passthrough": len(blocks),
                },
            )

        # Complete failure — passthrough (return the original, pass-through
        # blocks intact as comments)
        self.stats["all_failed"] += 1
        self._cache.put(content, content, "passthrough")
        return TranslationResult.ok(
            original,
            method="passthrough",
            warnings=["All translation engines failed"],
            metadata={"passthrough": len(blocks)},
        )

    def new_to_old(self, content: str, filepath: str = "") -> TranslationResult:
        """Typst → LaTeX. Use Tylax reverse direction.

        Symmetric with ``old_to_new``: a Typst-only construct (e.g. ``#show``)
        written between ``// @TYPST-PASSTHROUGH`` markers is extracted before
        translation and re-inserted as a LaTeX comment block after, so the layer
        preserves it verbatim instead of silently dropping it.
        """
        original = content
        content, blocks = _extract_passthrough_typst(content)

        # Cache check (keyed on the extracted content)
        cached = self._cache.get(content)
        if cached is not None:
            latex, engine = cached
            if blocks:
                latex = _splice_passthrough_to_latex(latex, blocks)
            return TranslationResult.ok(latex, method="pipeline:cached",
                                        metadata={"engine": engine, "passthrough": len(blocks)})

        # Try Tylax reverse
        if TYLAX_BIN.exists():
            try:
                r = subprocess.run(
                    [str(TYLAX_BIN), "--direction", "t2l"],
                    input=content,
                    capture_output=True,
                    timeout=30,
                    encoding="utf-8",
                    errors="replace",
                )
                if r.returncode == 0 and r.stdout.strip():
                    output = _ensure_latex_skeleton(re.sub(r"\n{3,}", "\n\n", r.stdout.strip()))
                    self._cache.put(content, output, "tylax_reverse")
                    if blocks:
                        output = _splice_passthrough_to_latex(output, blocks)
                    return TranslationResult.ok(output, method="pipeline:tylax_reverse",
                                                metadata={"passthrough": len(blocks)})
            except Exception:
                pass

        # Fallback: TypstAdapter reverse
        try:
            from .typst import TypstAdapter
            adapter = TypstAdapter()
            result = adapter.new_to_old(content)
            if result.success:
                output = _ensure_latex_skeleton(result.content)
                self._cache.put(content, output, "regex_reverse")
                if blocks:
                    output = _splice_passthrough_to_latex(output, blocks)
                return TranslationResult.ok(output, method="regex_reverse",
                                            metadata={"passthrough": len(blocks)})
        except Exception:
            pass

        return TranslationResult.ok(original, method="passthrough",
                                    warnings=["Reverse translation failed"],
                                    metadata={"passthrough": len(blocks)})

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def validate_new(self, content: str) -> bool:
        return content.count("{") == content.count("}")

    def validate_old(self, content: str) -> bool:
        return bool(re.search(r"\\[a-zA-Z]+", content))

    def stats_summary(self) -> dict:
        total = max(self.stats["total"], 1)
        return {
            **self.stats,
            "compile_rate": f"{self.stats['compile_success']}/{self.stats['total']} "
                            f"({100*self.stats['compile_success']/total:.1f}%)",
            "engine_breakdown": {
                "tylax": self.stats["tylax_wins"],
                "pandoc_ast": self.stats["pandoc_ast_wins"],
                "pandoc_direct": self.stats["pandoc_direct_wins"],
                "regex": self.stats["regex_wins"],
                "all_failed": self.stats["all_failed"],
            },
            "cache": self._cache.stats(),
        }

    @staticmethod
    def compile_check(typst: str) -> bool:
        """Public method: check if Typst compiles."""
        return _typst_compiles(typst)
