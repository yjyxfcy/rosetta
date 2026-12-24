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
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from ..interface import ToolAdapter, TranslationResult
from ..typst_syntax import mask_typst_noncode, typst_let_names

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


def _boxed_rule_figures(text: str, blocks: list[str]) -> str:
    """Only translate standalone framed, solid rules with literal dimensions."""
    dim = r"\{(\d+(?:\.\d+)?(?:cm|mm|in))\}"
    pattern = (r"(?m)^[ \t]*\\begin\{figure\}(?:\[[htbp!]+\])?\s*"
               r"(?:\\centering\s*)?\\fbox\{\\rule" + dim + dim +
               r"\}\s*\\caption\{([\w .,!?-]+)\}\s*"
               r"(?:\\label\{([\w:-]+)\}\s*)?\\end\{figure\}[ \t]*$")
    mask = _mask_latex_comments_and_code(text)
    def replace(m):
        if any(mask[m.start():m.end()]):
            return m[0]
        w, h, caption, label = m.groups()
        result = (f"#figure(box(inset: 3pt, stroke: 0.4pt, "
                  f"rect(width: {w}, height: {h}, fill: black)), caption: [{caption}])")
        if label:
            result += f" <{label}>"
        blocks.append(result)
        return f"TYPSTPASSTHROUGH{len(blocks)-1}MARK"
    return re.sub(pattern, replace, text)


def _restore_generated_references(typst: str, latex: str, figures: list[str]) -> str:
    """Resolve references before splicing in opaque user content."""
    for figure in figures:
        label = re.search(r"<([\w:-]+)>$", figure)
        if label and "\\ref{" + label[1] + "}" in latex:
            typst = typst.replace(f"Figure [{label[1]}]", f"@{label[1]}")
    # Pandoc can leave a newline from a removed trailing label. Restore
    # only when there is exactly one display and one labeled equation.
    equations = re.findall(r"\\begin\{equation\}(.*?)\\end\{equation\}", latex, re.S)
    display = re.compile(r"(?m)^\$[ \t]+([^\n$]+?)\s+\$[ \t]*$")
    if (len(equations) == 1 and len(display.findall(typst)) == 1
            and not re.search(r"\\\[|\$\$|\\begin\{(?:align|gather|displaymath)", latex)):
        labels = re.findall(r"\\label\{([\w:-]+)\}", equations[0])
        if len(labels) == 1 and f"<{labels[0]}>" not in typst and "```" not in typst:
            key = labels[0]
            typst = display.sub(lambda m: f"$ {m[1].strip()} $ <{key}>", typst)
            typst = typst.replace(f"Equation [{key}]", f"@{key}")
    return typst


def _leading_passthrough_indices(latex: str) -> set[int]:
    """Identify blocks that precede all document body content."""
    lines = latex.splitlines()
    begin = re.compile(r"^\s*\\begin\s*\{document\}")
    has_document = any(begin.match(line) for line in lines)
    in_body = not has_document
    body_started = False
    indices: set[int] = set()
    index = 0
    block_index = 0
    while index < len(lines):
        line = lines[index]
        if _PT_START.match(line):
            if not body_started:
                indices.add(block_index)
            block_index += 1
            index += 1
            while index < len(lines) and not _PT_END.match(lines[index]):
                index += 1
            index += 1
            continue
        if not in_body:
            match = begin.match(line)
            if match:
                in_body = True
                if line[match.end():].split('%', 1)[0].strip():
                    body_started = True
        elif line.strip() and not line.lstrip().startswith('%'):
            body_started = True
        index += 1
    return indices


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


def _drop_engine_template_preamble(typst: str) -> str:
    """Remove the document template the external engine injects on delivery.

    ``t2l`` prepends its own defaults to everything it converts::

        #set page(paper: "a4")
        #set heading(numbering: "1.")
        #set math.equation(numbering: "(1)")

    None of those are in the author's document, and they are not cosmetic: they
    force A4, number every heading and number every equation for a file that asked
    for none of it. When the author *did* set one of these, the projection moved
    that line into a ``// @TYPST-PASSTHROUGH`` block, so it arrives later in the
    file and still wins - but the injected line remains as noise, and it is what
    stopped the first two project/deliver rounds from being byte-stable.

    ``#set`` has no LaTeX counterpart, so on this path an author's own directive
    is always carried by a preserved block. Bare leading template directives
    are therefore the engine's, even when a block carries identical text.
    Dropping stops at the first non-template line, including a block marker;
    the author's directives inside those blocks retain their text and position.
    """
    lines = typst.splitlines()
    out: list[str] = []
    index = 0
    dropped = 0
    while index < len(lines):
        stripped = lines[index].strip()
        if not stripped:
            # Blank lines inside the leading run belong to the preamble only if
            # something after them is still dropped; they are appended and the
            # run is trimmed again below.
            out.append(lines[index])
            index += 1
            continue
        if _ENGINE_TEMPLATE_SET.match(stripped):
            dropped += 1
            index += 1
            continue
        break
    if dropped == 0:
        return typst
    # Drop the blank separator the engine left between its template and the body.
    while out and not out[-1].strip():
        out.pop()
    return "\n".join(out + lines[index:]).lstrip("\n")


def _deliver_passthrough(typst: str, blocks: list[str],
                         leading_blocks: set[int] | None = None) -> str:
    """Splice preserved blocks back into a delivery, without duplicating them.

    ``t2l`` unconditionally prepends its own default template preamble
    (``#set page(paper: "a4")`` and friends) to everything it converts. When the
    author's own ``#set`` directives are carried back verbatim as pass-through
    blocks, that preamble repeats them, so the artifact gained a duplicate copy
    of every preserved directive on each project/deliver round and grew without
    bound.

    A leading directive line whose text already appears inside a preserved block
    is therefore dropped: whatever the author wrote is still present in its
    block, so nothing is lost, and the round trip becomes idempotent. Directives
    the blocks do not carry are then handled by
    :func:`_drop_engine_template_preamble`, which removes the engine's own
    template shapes.
    """
    spliced = _splice_passthrough(typst, blocks, leading_blocks)

    preserved = {
        line.strip()
        for block in blocks
        for line in block.splitlines()
        if line.strip()
    }

    # 1. A leading directive duplicated by a block is dropped.
    if preserved:
        lines = spliced.splitlines()
        index = 0
        dropped = 0
        while index < len(lines):
            stripped = lines[index].strip()
            if not stripped:
                index += 1
                continue
            if stripped.startswith("#") and stripped in preserved:
                dropped += 1
                index += 1
                continue
            break
        if dropped:
            # Everything skipped was a duplicated directive, so the blank
            # separator the engine wrote between its preamble and the body goes
            # with it.
            spliced = "\n".join(lines[index:])

    # 2. Whatever template shapes remain at the top are the engine's own.
    return _drop_engine_template_preamble(spliced)



def _splice_passthrough(typst: str, blocks: list[str],
                        leading_blocks: set[int] | None = None) -> str:
    """Replace each ``TYPSTPASSTHROUGH<i>MARK`` line with the raw Typst block.

    Tylax can discard sentinels in the LaTeX preamble. A missing prefix of
    blocks known to precede body content can be restored at the top; a missing
    block elsewhere has no reliable anchor and is rejected.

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
            out.append(_TYPST_MARK_START)
            out.extend(blocks[idx].splitlines())
            out.append(_TYPST_MARK_END)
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
    missing = [i for i in range(len(blocks)) if i not in found]
    if missing:
        allowed = leading_blocks or set()
        # A missing prefix can be placed at the document start without moving
        # it across any earlier native block. Other missing locations are not
        # reconstructible and must not be silently relocated or discarded.
        if any(i not in allowed for i in missing) or missing != list(range(len(missing))):
            raise ConversionError(
                "a target-native block lost its position during translation; "
                "refusing to relocate or discard it"
            )
        body = _drop_engine_template_preamble("\n".join(out))
        prefix = ["\n".join((_TYPST_MARK_START, blocks[i], _TYPST_MARK_END))
                  for i in missing]
        return "\n\n".join(prefix + [body])
    return "\n".join(out)


# The reverse direction (Typst → LaTeX) uses the same mechanism, mirrored: a
# Typst-only construct is marked with Typst line comments and preserved verbatim
# as a LaTeX comment block. This makes the round-trip symmetric — ``old_to_new``
# consumes the same block ``new_to_old`` emits.

_PT_START_TYP = re.compile(r"^\s*//\s*@TYPST-PASSTHROUGH\s*$")
_PT_END_TYP = re.compile(r"^\s*//\s*@END-TYPST-PASSTHROUGH\s*$")

_TYPST_MARK_START = "// @TYPST-PASSTHROUGH"
_TYPST_MARK_END = "// @END-TYPST-PASSTHROUGH"

# The document-template directives the external engine prepends to a delivery.
# Matched by shape and only in the bare leading preamble, never inside an
# author's pass-through block; see
# :func:`_drop_engine_template_preamble`.
_ENGINE_TEMPLATE_SET = re.compile(
    r"^#set\s+(?:"
    r"page\s*\(\s*paper\s*:"
    r"|heading\s*\(\s*numbering\s*:"
    r"|math\.equation\s*\(\s*numbering\s*:"
    r")"
)

# Typst-only code that has no LaTeX counterpart and that the LaTeX engines
# silently omit. Matched only at the start of a line, so a directive mentioned
# inside prose is never mistaken for one.
_TYPST_ONLY_DIRECTIVE = re.compile(
    r"^\s*#(?:set|show|let|import|include|context|bibliography|cite|figure|image)\b"
)


def _directive_end(lines: list[str], start: int) -> int:
    """Bounded delimiter scan; ambiguous/raw directive syntax is refused."""
    stack: list[str] = []
    quoted = False
    escaped = False
    comments = 0
    size = 0
    for index in range(start, min(len(lines), start + 256)):
        line = lines[index]
        size += len(line)
        if size > 65536:
            break
        code = ""
        j = 0
        while j < len(line):
            char = line[j]
            pair = line[j:j + 2]
            if comments:
                if pair == "/*":
                    comments += 1
                    j += 2
                elif pair == "*/":
                    comments -= 1
                    j += 2
                else:
                    j += 1
                continue
            if quoted:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    quoted = False
                j += 1
                continue
            if pair == "//":
                break
            if pair == "/*":
                comments = 1
                j += 2
                continue
            code += char
            if char == '"':
                quoted = True
            elif char == "`":
                raise ConversionError("raw syntax inside a directive is unsupported")
            elif char in "([{":
                stack.append(char)
            elif char in ")]}":
                if not stack or stack.pop() != {")": "(", "]": "[", "}": "{"}[char]:
                    raise ConversionError("mismatched delimiter in Typst directive")
            j += 1
        if not stack and not quoted and not comments:
            if re.search(r"(?:=>|[:=,])\s*$", code):
                continue
            if index == start and re.fullmatch(r"\s*#(?:set|show|let|context)\s*", code):
                continue
            if index + 1 < len(lines) and re.match(r"\s*(?:[([]|=>|:|\.)", lines[index + 1]):
                raise ConversionError("ambiguous directive continuation is unsupported")
            return index + 1
    raise ConversionError("unterminated or oversized Typst directive (limit: 256 lines/64 KiB)")


_RAW_WORD = "ROSETTARAWBLOCK"
_RAW_MARKER = re.compile(re.escape(_RAW_WORD) + r"(\d+)MARK")


def _extract_raw(text: str, *, latex: bool) -> tuple[str, list[str]]:
    """Protect standalone raw blocks from engines and typography rewrites."""
    lines = text.splitlines()
    out: list[str] = []
    blocks: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        fence = re.fullmatch(r"(`{3,})([\w-]*)\s*", line)
        latex_env = None
        language = ""
        if latex:
            begin = re.fullmatch(
                r"[ \t]*\\begin\{(verbatim\*?|Verbatim|lstlisting\*?|minted\*?)\}(.*?)[ \t]*",
                line,
            )
            if begin:
                latex_env = begin.group(1)
                tail = begin.group(2).strip()
                if latex_env.startswith("minted"):
                    if tail.startswith("["):
                        option_end = tail.find("]")
                        if option_end < 0:
                            raise ConversionError("unterminated minted environment options")
                        if tail[1:option_end].strip():
                            raise ConversionError("minted formatting options are not mapped; remove them or convert the listing to a plain code block")
                        tail = tail[option_end + 1:].strip()
                    lang_match = re.fullmatch(r"\{([^{}]+)\}", tail)
                    if not lang_match:
                        raise ConversionError("minted environments require a static language name")
                    language = lang_match.group(1).strip()
                elif latex_env.startswith("lstlisting"):
                    if tail:
                        option_match = re.fullmatch(r"\[\s*language\s*=\s*([A-Za-z0-9_+-]+)\s*\]", tail)
                        if not option_match:
                            raise ConversionError("only the lstlisting language option is mapped; remove other listing options or convert it to a plain code block")
                        language = option_match.group(1)
                elif tail:
                    raise ConversionError(f"options on the {latex_env} environment are not mapped")

        is_latex_raw = latex_env is not None
        if is_latex_raw or fence:
            if line != line.lstrip():
                raise ConversionError("indented raw blocks are unsupported")
            close = rf"\end{{{latex_env}}}" if is_latex_raw else fence[1]
            j = i + 1
            while j < len(lines) and (lines[j].strip() != close if is_latex_raw else lines[j] != close):
                j += 1
            if j == len(lines):
                raise ConversionError("unterminated raw block")
            body = "\n".join(lines[i + 1:j])
            if latex:
                width = max([3] + [len(m[0]) + 1 for m in re.finditer(r"`+", body)])
                delimiter = "`" * width
                language_tag = language if re.fullmatch(r"[A-Za-z0-9_-]+", language) else ""
                block = delimiter + language_tag + "\n" + body + "\n" + delimiter
            else:
                if r"\end{verbatim}" in body:
                    raise ConversionError("raw block contains a LaTeX verbatim terminator")
                block = "\\begin{verbatim}\n" + body + "\n\\end{verbatim}"
            if out and out[-1].strip():
                # Separate the sentinel from the line above it too: `Text`
                # followed by `ROSETTARAWBLOCK0MARK` on the next line is one
                # merged paragraph for Pandoc, and the refusal is then hit
                # from the other side.  Only when something actually precedes
                # the block, so documents with no raw block keep byte-identical
                # extraction (including their leading/trailing blank lines).
                out.append("")
            out.append(f"{_RAW_WORD}{len(blocks)}MARK")
            blocks.append(block)
            # Keep the sentinel in a paragraph of its own.  A translator
            # merges adjacent prose lines, so a bare `ROSETTARAWBLOCK0MARK`
            # followed by body text on the next line comes back inside the
            # *same* paragraph -- and `_restore_raw` then rightly refuses,
            # because a preserved block has to go back on its own line, not in
            # the middle of a sentence.  Before the leak gate rejected Tylax's
            # heading output, that refusal made the loop fall through to the
            # regex engine, whose heading handling mis-nests a bold that spans
            # the paragraph break (`= A *B\nC*`).  Separating the paragraph
            # keeps the clean engine -- which renders `= A *B* C` correctly --
            # eligible for delivery.  The blank is written only where content
            # follows the block, so a document whose whole body *is* the raw
            # block round-trips byte for byte.
            if any(rest.strip() for rest in lines[j + 1:]):
                out.append("")
            i = j + 1
            continue
        if _RAW_WORD in line:
            raise ConversionError("reserved raw-block marker appears in source")
        if "```" in line or (latex and re.search(
                r"\\(?:begin|end)\{(?:verbatim\*?|Verbatim|lstlisting\*?|minted\*?)\}", line)):
            raise ConversionError("only standalone raw blocks are supported")
        out.append(line)
        i += 1
    return "\n".join(out), blocks


def _restore_raw(text: str, blocks: list[str]) -> str:
    output: list[str] = []
    cursor = 0
    found: set[int] = set()
    for match in _RAW_MARKER.finditer(text):
        index = int(match.group(1))
        if index >= len(blocks) or index in found:
            raise ConversionError("raw block was lost, duplicated or moved into another construct")
        line_start = max(text.rfind("\n", 0, match.start()),
                         text.rfind("\r", 0, match.start())) + 1
        newline_positions = [position for position in (
            text.find("\n", match.end()), text.find("\r", match.end())
        ) if position >= 0]
        line_end = min(newline_positions) if newline_positions else len(text)
        if text[line_start:match.start()].strip(" \t") or text[match.end():line_end].strip(" \t"):
            raise ConversionError("raw block was lost, duplicated or moved into another construct")
        found.add(index)
        output.extend((text[cursor:line_start], blocks[index]))
        cursor = line_end
    if len(found) != len(blocks):
        raise ConversionError("raw block was lost, duplicated or moved into another construct")
    output.append(text[cursor:])
    restored = "".join(output)
    if _RAW_WORD in restored:
        raise ConversionError("unrecognized raw-block marker in translated output")
    return restored


def _mask_latex_comments_and_code(text: str) -> list[bool]:
    """Mask TeX comments and common literal-code forms for safety checks."""
    masked = [False] * len(text)

    def read_group(pos: int) -> int:
        while pos < len(text) and text[pos].isspace() and text[pos] not in "\r\n":
            pos += 1
        if pos >= len(text) or text[pos] != "{":
            raise ValueError("expected a braced argument")
        depth = 1
        pos += 1
        while pos < len(text) and depth:
            if text[pos] == "\\":
                pos += 2
            elif text[pos] == "{":
                depth += 1
                pos += 1
            elif text[pos] == "}":
                depth -= 1
                pos += 1
            else:
                pos += 1
        if depth:
            raise ValueError("unterminated braced argument")
        return pos

    def mark(start: int, end: int) -> None:
        masked[start:end] = [True] * (end - start)

    # Protect inline code before looking for comments: percent signs inside a
    # verbatim delimiter are data, not TeX comment starts.
    for match in re.finditer(r"\\verb\*?(?![A-Za-z])", text):
        pos = match.end()
        if masked[match.start()] or pos >= len(text) or text[pos] in "\r\n":
            continue
        end = text.find(text[pos], pos + 1)
        if end >= 0 and "\n" not in text[pos:end] and "\r" not in text[pos:end]:
            mark(match.start(), end + 1)

    for match in re.finditer(r"\\lstinline\*?(?![A-Za-z])", text):
        pos = match.end()
        if masked[match.start()]:
            continue
        if pos < len(text) and text[pos] == "[":
            option_end = text.find("]", pos + 1)
            if option_end < 0:
                continue
            pos = option_end + 1
        while pos < len(text) and text[pos].isspace() and text[pos] not in "\r\n":
            pos += 1
        if pos >= len(text) or text[pos] in "\r\n":
            continue
        end = text.find(text[pos], pos + 1)
        if end >= 0 and "\n" not in text[pos:end] and "\r" not in text[pos:end]:
            mark(match.start(), end + 1)

    for match in re.finditer(r"\\(mintinline|mint)\*?(?![A-Za-z])", text):
        if masked[match.start()]:
            continue
        pos = match.end()
        if pos < len(text) and text[pos] == "[":
            option_end = text.find("]", pos + 1)
            if option_end < 0:
                continue
            pos = option_end + 1
        try:
            pos = read_group(pos)
        except ValueError:
            continue
        if pos >= len(text) or text[pos] in "\r\n":
            continue
        end = text.find(text[pos], pos + 1)
        if end >= 0 and "\n" not in text[pos:end] and "\r" not in text[pos:end]:
            mark(match.start(), end + 1)

    i = 0
    while i < len(text):
        if masked[i]:
            i += 1
        elif text[i] == "\\":
            i += 2
        elif text[i] == "%":
            end = text.find("\n", i)
            end = len(text) if end < 0 else end
            mark(i, end)
            i = end
        else:
            i += 1

    # The pipeline extracts the plain verbatim environment earlier. These
    # additional common listing environments are still opaque to this guard.
    env_names = r"verbatim\*?|Verbatim|BVerbatim|LVerbatim|SaveVerbatim|lstlisting\*?|minted\*?|tcblisting"
    env_token = re.compile(r"\\(begin|end)\{(" + env_names + r")\}")
    for match in env_token.finditer(text):
        if masked[match.start()] or match.group(1) != "begin":
            continue
        closing_re = re.compile(r"\\end\{" + re.escape(match.group(2)) + r"\}")
        closing = next((item for item in closing_re.finditer(text, match.end())
                        if not masked[item.start()]), None)
        if closing:
            mark(match.start(), closing.end())
    return masked


def _mask_ranges(text: str, mask: list[bool]) -> str:
    return "".join(" " if mask[index] else char for index, char in enumerate(text))


def _check_demo_subset(text: str, *, latex: bool) -> None:
    if latex:
        active = _mask_ranges(text, _mask_latex_comments_and_code(text))
        # This adapter receives one source document, not a project filesystem.
        # LaTeX's project-composition commands otherwise disappear in some
        # converter paths while the entrypoint still compiles as an empty shell.
        if re.search(r"\\(?:input|include|import|subimport)\s*(?:\{|\s)", active):
            raise ConversionError(
                "this document imports other LaTeX files; project-level input/include/import "
                "is not resolved by the current adapter, so convert a self-contained document "
                "or provide a single-file source before delivery"
            )
        # These table constructs currently produce compilable Typst with
        # changed layout or missing content. Refuse them before trying an
        # engine so compilation cannot disguise the loss.
        if re.search(r"\\begin\{(?:tabularx|tabular\*)\*?\}", active):
            raise ConversionError(
                "this tabularx or tabular* form is not faithfully translated by the current "
                "adapter; use a supported tabular environment or convert the table to a "
                "Typst-native table in a pass-through block"
            )
        if re.search(r"\\begin\{longtable\}", active) and re.search(
            r"\\(?:caption\*?(?=\s*[\[{])|endfoot|endlastfoot|kill|LT\w*)",
            active,
        ):
            raise ConversionError(
                "longtable captions and continuation footer controls are not mapped; "
                "use a plain longtable or a Typst-native table in a pass-through block"
            )
        if re.search(r"\\(?:cline|cmidrule)\s*(?:\([^)]*\)\s*)?\{", active):
            raise ConversionError(
                "partial table rules from \\cline/\\cmidrule are not preserved; "
                "use full-width rules or a Typst-native table in a pass-through block"
            )
        if re.search(
            r"\\(?:rowcolor|rowcolors\*?|cellcolor|columncolor|arrayrulecolor)"
            r"\s*(?:\[[^\]]*\]\s*)?\{",
            active,
        ):
            raise ConversionError(
                "table colors from \\rowcolor/\\rowcolors/\\cellcolor/\\columncolor/"
                "\\arrayrulecolor are not preserved; "
                "use a Typst-native table in a pass-through block"
            )
        # Tylax currently drops \rule graphics inside figure environments while
        # still emitting a compilable empty figure. Refuse that known-loss shape
        # until it can be translated to a visible Typst drawing primitive.
        if re.search(
            r"\\begin\{figure\*?\}.*?\\rule\s*\{[^}]*\}\s*\{[^}]*\}.*?\\end\{figure\*?\}",
            active, flags=re.DOTALL,
        ):
            raise ConversionError(
                "a LaTeX rule inside a figure is not preserved by the current converter; "
                "use an image or a supported Typst pass-through block so the figure is not delivered empty"
            )
        if re.search(r"\\begin\{tikzpicture\*?\}", active):
            raise ConversionError(
                "TikZ diagrams are not translated by the current LaTeX/Typst adapter; "
                "export the drawing as a local PDF or SVG and include it as an image"
            )
        # `--` means three different things and only one of them is safe here.
        #
        #   Bolzano--Weierstrass, 1--2, word---word   ordinary typography
        #   a--b inside maths                        read as one minus sign
        #   curl --fail                              a command-line flag
        #
        # Typography joins two words or numbers with no spaces around the dash,
        # so that shape is allowed.  A dash surrounded by spaces, or one inside
        # maths, is refused: the first is a flag or a stray operator, the second
        # changes the value of the formula.
        for start, end in _math_spans(active):
            if "--" in active[start:end]:
                raise ConversionError(
                    "a `--` inside maths is read as a single minus sign; "
                    "write the terms separately or move the dash out of the formula")

        for match in re.finditer(r"--", active):
            before = active[match.start() - 1] if match.start() else " "
            after = active[match.end()] if match.end() < len(active) else " "
            if before.isspace() or after.isspace():
                raise ConversionError(
                    "a `--` surrounded by spaces is a command-line flag or a stray "
                    "operator, not typography; move it into a standalone verbatim block")
    elif re.search(r"#(?:enum|list)\s*\(", text):
        raise ConversionError("function-form #enum/#list was not isolated as a complete list block")
    elif re.search(r"(?m)^[ \t]*(?:[+-]|\d+\.)[ \t]+\S", text):
        raise ConversionError("a Typst list remained outside a supported list fragment")


def _refuse_unresolved_single_file_graphics(latex: str) -> None:
    """Prevent a single-file conversion from silently dropping local images."""
    mask = _mask_latex_comments_and_code(latex)
    active = _mask_ranges(latex, mask)
    if re.search(r"\\includegraphics\*?\s*(?:\[[^\]]*\]\s*)?\{", active):
        raise ConversionError(
            r"\includegraphics needs its local image files, which a single-file "
            "conversion cannot stage safely; open the source as a multi-file project "
            "or preserve the image in an explicit Typst pass-through block"
        )


@dataclass(frozen=True)
class _TableProjection:
    tracks: tuple[str, ...] | None = None
    paragraph_columns: tuple[int, ...] = ()
    width: str | None = None
    vertical_boundaries: tuple[int, ...] = ()
    header_cells: int = 0
    breakable_figure: bool = False


def _read_tex_group(text: str, start: int) -> tuple[str, int] | None:
    """Read one balanced, unescaped brace group from a masked TeX string."""
    while start < len(text) and text[start].isspace():
        start += 1
    if start >= len(text) or text[start] != "{":
        return None
    depth = 0
    for index in range(start, len(text)):
        char = text[index]
        backslashes = 0
        before = index - 1
        while before >= 0 and text[before] == "\\":
            backslashes += 1
            before -= 1
        if char in "{}" and backslashes % 2 == 0:
            if char == "{":
                depth += 1
            else:
                depth -= 1
                if depth == 0:
                    return text[start + 1:index], index + 1
    return None


def _parse_simple_table_spec(spec: str) -> tuple[tuple[str, ...], tuple[int, ...]] | None:
    """Parse l/c/r/X, fixed-width p columns, and single vertical rules."""
    compact = re.sub(r"\s+", "", spec)
    columns: list[str] = []
    boundaries: list[int] = []
    pending_rule = False
    index = 0
    while index < len(compact):
        char = compact[index]
        if char == "|":
            if pending_rule:
                raise ConversionError("double vertical table rules are not mapped")
            pending_rule = True
        elif char in "lcrX":
            if pending_rule:
                boundaries.append(len(columns))
                pending_rule = False
            columns.append(char)
        elif char == "p":
            group = _read_tex_group(compact, index + 1)
            if group is None:
                return None
            width = group[0]
            if not re.fullmatch(
                r"(?:\d+(?:\.\d*)?|\.\d+)(?:pt|cm|mm|in|em)", width
            ):
                return None
            if pending_rule:
                boundaries.append(len(columns))
                pending_rule = False
            columns.append(f"p{{{width}}}")
            index = group[1] - 1
        else:
            return None
        index += 1
    if pending_rule:
        boundaries.append(len(columns))
    if not columns:
        return None
    return tuple(columns), tuple(boundaries)


def _top_level_tex_row_breaks(text: str) -> list[int]:
    active = _mask_table_math(text)
    positions: list[int] = []
    depth = 0
    index = 0
    while index < len(active):
        char = active[index]
        if char == "\\":
            if index + 1 < len(active) and active[index + 1] == "\\":
                if depth == 0:
                    positions.append(index)
                index += 2
                continue
            index += 2
            continue
        if char == "{":
            depth += 1
        elif char == "}" and depth:
            depth -= 1
        index += 1
    return positions


def _split_top_level_tex_cells(row: str) -> list[str]:
    active = _mask_table_math(row)
    cells: list[str] = []
    start = 0
    depth = 0
    index = 0
    while index < len(active):
        char = active[index]
        if char == "\\":
            index += 2
            continue
        if char == "{":
            depth += 1
        elif char == "}" and depth:
            depth -= 1
        elif char == "&" and depth == 0:
            cells.append(row[start:index])
            start = index + 1
        index += 1
    cells.append(row[start:])
    return cells


def _protect_table_newlines(latex: str) -> tuple[str, dict[str, str]]:
    r"""Protect explicit ``\newline`` commands inside supported table bodies.

    Tylax currently emits these as spaces, which keeps the text but loses the
    author's deliberate line break. A numeric sentinel survives its LaTeX to
    Typst path and is restored as Typst's explicit linebreak function.
    """
    mask = _mask_latex_comments_and_code(latex)
    active = _mask_ranges(latex, mask)
    environments = re.compile(r"\\begin\{(tabularx|tabular|longtable)\}")
    changes: list[tuple[int, int, str]] = []
    restore: dict[str, str] = {}
    serial = 0

    for begin in environments.finditer(active):
        if mask[begin.start()]:
            continue
        end_token = re.compile(r"\\end\{" + re.escape(begin.group(1)) + r"\}")
        end = next((match for match in end_token.finditer(active, begin.end())
                    if not mask[match.start()]), None)
        if end is None:
            continue
        for match in re.finditer(r"\\newline\b", active[begin.end():end.start()]):
            start = begin.end() + match.start()
            stop = begin.end() + match.end()
            lookahead = stop
            while lookahead < end.start() and active[lookahead].isspace():
                lookahead += 1
            if lookahead < end.start() and active[lookahead] == "[":
                raise ConversionError(
                    r"optional spacing on \newline inside a table is not mapped"
                )
            marker = f"987654321098765432109876543210987654321012340000{serial:08d}"
            serial += 1
            while marker in latex:
                marker += "7"
            changes.append((start, stop, marker))
            restore[marker] = "#linebreak()"

    protected = latex
    for start, end, marker in reversed(changes):
        protected = protected[:start] + marker + protected[end:]
    return protected, restore


def _restore_table_newlines(typst: str, markers: dict[str, str]) -> str:
    for marker, replacement in markers.items():
        if marker not in typst:
            raise ConversionError(
                "the converter dropped a protected table line break; delivery was refused"
            )
        typst = typst.replace(marker, replacement)
    return typst


def _mask_table_math(text: str) -> str:
    """Blank common math spans so table row-break checks ignore array rows."""
    mask = [False] * len(text)
    patterns = (
        re.compile(r"\\\[(.*?)\\\]", re.DOTALL),
        re.compile(r"\\\((.*?)\\\)", re.DOTALL),
        re.compile(
            r"\\begin\{(?P<env>math|displaymath|equation\*?|align\*?|aligned|"
            r"gather\*?|gathered|multline\*?|split|array|matrix|pmatrix|bmatrix|"
            r"Bmatrix|vmatrix|Vmatrix|cases|smallmatrix)\}.*?"
            r"\\end\{(?P=env)\}",
            re.DOTALL,
        ),
    )
    for pattern in patterns:
        for match in pattern.finditer(text):
            mask[match.start():match.end()] = [True] * (match.end() - match.start())
    for match in _MATH_SPAN.finditer(text):
        mask[match.start():match.end()] = [True] * (match.end() - match.start())
    return "".join(
        " " if mask[index] and char not in "\r\n" else char
        for index, char in enumerate(text)
    )


def _validate_table_row_spacing(latex: str) -> None:
    """Refuse table spacing commands that the engines flatten or expose as text."""
    mask = _mask_latex_comments_and_code(latex)
    active = _mask_ranges(latex, mask)
    environments = re.compile(r"\\begin\{(tabularx|tabular|longtable)\}")
    for begin in environments.finditer(active):
        if mask[begin.start()]:
            continue
        end_token = re.compile(r"\\end\{" + re.escape(begin.group(1)) + r"\}")
        end = next((match for match in end_token.finditer(active, begin.end())
                    if not mask[match.start()]), None)
        if end is None:
            continue
        body = _mask_table_math(active[begin.end():end.start()])
        if re.search(r"\\\\\s*(?:\[[^\]]*\]|\*)", body):
            raise ConversionError(
                r"optional spacing or a starred row break after \\ inside a table "
                "is not mapped; remove it or express the spacing in a Typst pass-through table"
            )
        if re.search(r"\\(?:noalign|addlinespace)\b", body):
            raise ConversionError(
                r"\noalign and \addlinespace table spacing are not mapped; "
                "use explicit Typst table styling in a pass-through block"
            )


def _normalize_table_environments(
    latex: str,
) -> tuple[str, list[_TableProjection | None]]:
    """Record table layout features and normalize conservative table subsets.

    Tylax parses ``tabular`` but treats ``tabularx``'s width and X-column
    arguments as cell text, and misreads ``longtable``'s column specification.
    For simple static widths and ``l/c/r/X`` column specifications, rewrite
    only the environment shell to ``tabular`` and remember the corresponding
    Typst fractional columns. A plain longtable or one with a single identical
    repeated header row is normalized the same way. A leading, numbered
    caption can be mapped through a breakable Typst figure; unsupported caption
    forms, footers, and mismatched or multi-row repeated headers are refused.
    Other shapes are refused rather than passed to a compiling lossy backend.
    """
    mask = _mask_latex_comments_and_code(latex)
    active = _mask_ranges(latex, mask)

    env_pattern = re.compile(r"\\begin\{(tabularx|tabular|longtable)\}")
    replacements: list[tuple[int, int, str]] = []
    descriptors: list[_TableProjection | None] = []
    matches = [match for match in env_pattern.finditer(active) if not mask[match.start()]]

    for match in matches:
        env = match.group(1)
        first_arg = second_arg = None
        if env == "tabularx":
            first_arg = _read_tex_group(active, match.end())
            second_arg = _read_tex_group(active, first_arg[1]) if first_arg else None
            if first_arg is None or second_arg is None:
                raise ConversionError(
                    "tabularx requires a static width and a simple column specification"
                )
        else:
            first_arg = _read_tex_group(active, match.end())

        end_pattern = re.compile(r"\\end\{" + re.escape(env) + r"\}")
        end_match = next((item for item in end_pattern.finditer(active, match.end())
                          if not mask[item.start()]), None)
        if not end_match:
            raise ConversionError(f"unterminated {env} environment")

        longtable_header_cells = 0
        longtable_head_replacement: tuple[int, int, str] | None = None
        longtable_caption_replacement: tuple[int, int, str] | None = None
        longtable_caption_source = ""
        if env == "longtable":
            if first_arg is None:
                raise ConversionError("longtable requires a simple column specification")
            table_body = active[match.end():end_match.start()]
            body_start = first_arg[1] - match.end()
            caption_matches = list(re.finditer(r"\\caption\*?(?![A-Za-z])", table_body))
            if caption_matches:
                caption_match = caption_matches[0]
                caption_start = caption_match.start()
                if (len(caption_matches) != 1 or caption_match.group(0) != r"\caption"
                        or caption_start < body_start
                        or active[match.end() + body_start:match.end() + caption_start].strip()):
                    raise ConversionError(
                        "only a leading numbered longtable caption is mapped; "
                        "move other caption forms to a Typst-native pass-through block"
                    )
                caption_abs_start = match.end() + caption_start
                cursor = match.end() + caption_match.end()
                while cursor < end_match.start() and active[cursor].isspace():
                    cursor += 1
                if cursor < end_match.start() and active[cursor] == "[":
                    raise ConversionError(
                        "optional short captions on longtable are not mapped"
                    )
                caption_group = _read_tex_group(active, cursor)
                if caption_group is None:
                    raise ConversionError("longtable caption requires a braced title")
                cursor = caption_group[1]
                while cursor < end_match.start() and active[cursor].isspace():
                    cursor += 1
                label_match = re.match(r"\\label\b", active[cursor:end_match.start()])
                if label_match:
                    cursor += label_match.end()
                    label_group = _read_tex_group(active, cursor)
                    if label_group is None:
                        raise ConversionError("longtable caption label requires a braced key")
                    cursor = label_group[1]
                    while cursor < end_match.start() and active[cursor].isspace():
                        cursor += 1
                    caption_label_end = cursor
                else:
                    caption_label_end = caption_group[1]
                if active[cursor:cursor + 2] != "\\\\":
                    raise ConversionError(
                        "a mapped longtable caption must end with a row break before the table"
                    )
                cursor += 2
                longtable_caption_source = latex[caption_abs_start:caption_label_end].strip()
                longtable_caption_replacement = (caption_abs_start, cursor, "")
                table_body = (
                    table_body[:caption_start]
                    + (" " * (cursor - match.end() - caption_start))
                    + table_body[cursor - match.end():]
                )
            if re.search(r"\\(?:endfoot|endlastfoot|kill|LT\w*)", table_body):
                raise ConversionError(
                    "longtable continuation footer controls are not mapped; "
                    "use a plain longtable or a Typst-native table in a pass-through block"
                )
            first_heads = list(re.finditer(r"\\endfirsthead\b", table_body))
            repeat_heads = list(re.finditer(r"\\endhead\b", table_body))
            if first_heads or repeat_heads:
                if len(first_heads) != 1 or len(repeat_heads) != 1:
                    raise ConversionError(
                        "longtable repetition needs one matching \\endfirsthead and \\endhead"
                    )
                first_head, repeat_head = first_heads[0], repeat_heads[0]
                if first_head.start() > repeat_head.start():
                    raise ConversionError("longtable header controls are out of order")
                header_start = (
                    longtable_caption_replacement[1]
                    if longtable_caption_replacement is not None else first_arg[1]
                )
                first_header = active[header_start:match.end() + first_head.start()]
                repeated_header = active[
                    match.end() + first_head.end():match.end() + repeat_head.start()
                ]
                first_header_source = latex[
                    header_start:match.end() + first_head.start()
                ]
                repeated_header_source = latex[
                    match.end() + first_head.end():match.end() + repeat_head.start()
                ]
                first_breaks = _top_level_tex_row_breaks(first_header)
                repeated_breaks = _top_level_tex_row_breaks(repeated_header)
                literal_code = re.compile(
                    r"\\(?:verb|lstinline|mintinline)\*?(?![A-Za-z])|"
                    r"\\begin\{(?:verbatim\*?|Verbatim|BVerbatim|LVerbatim|"
                    r"SaveVerbatim|lstlisting\*?|minted\*?|tcblisting)\}"
                )
                has_literal_code = bool(
                    literal_code.search(first_header_source)
                    or literal_code.search(repeated_header_source)
                )
                if has_literal_code:
                    same_header = (
                        first_header_source.replace("\r\n", "\n").replace("\r", "\n")
                        == repeated_header_source.replace("\r\n", "\n").replace("\r", "\n")
                    )
                else:
                    same_header = (
                        re.sub(r"\s+", " ", first_header).strip()
                        == re.sub(r"\s+", " ", repeated_header).strip()
                    )
                if (len(first_breaks) != 1 or len(repeated_breaks) != 1
                        or not same_header):
                    raise ConversionError(
                        "only one-row longtable headers repeated identically on later pages are supported"
                    )
                if re.search(r"\\multirow\b", first_header):
                    raise ConversionError(
                        "longtable repeated headers with multirow cells are not mapped"
                    )
                longtable_header_cells = len(
                    _split_top_level_tex_cells(first_header[:first_breaks[0]])
                )
                longtable_head_replacement = (
                    match.end() + first_head.start(),
                    match.end() + repeat_head.end(),
                    "",
                )

        nested = next((item for item in env_pattern.finditer(active, match.end(), end_match.start())
                       if not mask[item.start()]), None)
        if nested:
            raise ConversionError("nested tabular/tabularx environments are not supported")

        if env in ("tabular", "longtable"):
            if first_arg is None:
                descriptors.append(None)
                continue
            parsed = _parse_simple_table_spec(first_arg[0])
            if parsed is None:
                raise ConversionError(
                    "complex tabular column specifications are not mapped; use l/c/r, "
                    "fixed-width p{...}, and single | rules"
                )
            columns, boundaries = parsed
            if longtable_header_cells and longtable_header_cells > len(columns):
                raise ConversionError(
                    "the repeated longtable header contains more cells than the table columns"
                )
            has_paragraph = any(column.startswith("p{") for column in columns)
            tracks = tuple(
                column[2:-1] if column.startswith("p{") else "auto"
                for column in columns
            )
            paragraph_columns = tuple(
                index for index, column in enumerate(columns) if column.startswith("p{")
            )
            if boundaries or has_paragraph or longtable_header_cells or longtable_caption_source:
                descriptors.append(_TableProjection(
                    tracks=tracks if has_paragraph else None,
                    paragraph_columns=paragraph_columns,
                    vertical_boundaries=boundaries,
                    header_cells=longtable_header_cells,
                    breakable_figure=bool(longtable_caption_source),
                ))
            else:
                descriptors.append(None)
            if env == "longtable":
                if longtable_caption_replacement is not None:
                    replacements.append(longtable_caption_replacement)
                if longtable_head_replacement is not None:
                    replacements.append(longtable_head_replacement)
                replacements.append((
                    match.start(), first_arg[1],
                    (r"\begin{table}" + longtable_caption_source
                     + rf"\begin{{tabular}}{{{first_arg[0]}}}")
                    if longtable_caption_source else
                    rf"\begin{{tabular}}{{{first_arg[0]}}}",
                ))
                replacements.append((
                    end_match.start(), end_match.end(),
                    r"\end{tabular}\end{table}"
                    if longtable_caption_source else r"\end{tabular}",
                ))
            continue

        assert first_arg is not None and second_arg is not None
        width_source = first_arg[0].strip()
        column_source = second_arg[0].strip()
        width_match = re.fullmatch(
            r"(?:(\d+(?:\.\d*)?|\.\d+)\s*)?\\(?:textwidth|linewidth)",
            width_source,
        )
        if not width_match:
            raise ConversionError(
                "tabularx width must be \\textwidth, \\linewidth, or a numeric fraction "
                "of one of them"
            )
        parsed = _parse_simple_table_spec(column_source)
        if parsed is None or "X" not in parsed[0]:
            raise ConversionError(
                "tabularx currently supports only simple l/c/r/X columns with at least one X"
            )

        scale = float(width_match.group(1) or "1")
        if scale <= 0:
            raise ConversionError("tabularx width must be greater than zero")
        width_percent = f"{scale * 100:g}%"
        columns, boundaries = parsed
        tracks = tuple(
            "1fr" if column == "X" else
            column[2:-1] if column.startswith("p{") else "auto"
            for column in columns
        )
        paragraph_columns = tuple(
            index for index, column in enumerate(columns)
            if column == "X" or column.startswith("p{")
        )
        normalized_columns = "".join(
            "l" if column == "X" or column.startswith("p{") else column
            for column in columns
        )
        replacements.append((
            match.start(), second_arg[1],
            rf"\begin{{tabular}}{{{normalized_columns}}}",
        ))
        replacements.append((
            end_match.start(), end_match.end(), r"\end{tabular}",
        ))
        descriptors.append(_TableProjection(
            tracks=tracks,
            paragraph_columns=paragraph_columns,
            width=width_percent,
            vertical_boundaries=boundaries,
        ))

    normalized = latex
    for start, end, replacement in sorted(
        replacements, key=lambda item: (item[0], item[1]), reverse=True
    ):
        normalized = normalized[:start] + replacement + normalized[end:]
    return normalized, descriptors


def _typst_top_level_call_arguments(
    active: str,
    mask: list[bool],
    opening: int,
    closing: int,
) -> list[tuple[int, int, str]]:
    """Return comma-separated top-level argument spans for one Typst call."""
    spans: list[tuple[int, int, str]] = []
    stack: list[str] = []
    pairs = {")": "(", "]": "[", "}": "{"}
    start = opening + 1
    for index in range(opening + 1, closing - 1):
        if mask[index]:
            continue
        char = active[index]
        if char in "([{":
            stack.append(char)
        elif char in ")]}" and stack and stack[-1] == pairs[char]:
            stack.pop()
        elif char == "," and not stack:
            spans.append((start, index, active[start:index]))
            start = index + 1
    if start < closing - 1:
        spans.append((start, closing - 1, active[start:closing - 1]))
    return spans


def _typst_matching_delimiter(
    active: str,
    mask: list[bool],
    opening: int,
    open_char: str,
    close_char: str,
) -> int | None:
    depth = 0
    for index in range(opening, len(active)):
        if mask[index]:
            continue
        if active[index] == open_char:
            depth += 1
        elif active[index] == close_char:
            depth -= 1
            if depth == 0:
                return index + 1
    return None


def _patch_table_layout(
    typst: str,
    descriptors: list[_TableProjection | None],
) -> str:
    """Apply X-column fractions to the matching generated Typst tables."""
    if not descriptors or not any(item is not None for item in descriptors):
        return typst

    mask = mask_typst_noncode(typst)
    active = _mask_ranges(typst, mask)
    spans: list[tuple[int, int]] = []
    figure_spans: list[tuple[int, int, int]] = []
    for match in re.finditer(r"#figure\s*\(", active):
        opening = active.find("(", match.start(), match.end())
        after_call = _typst_matching_delimiter(active, mask, opening, "(", ")")
        if after_call is None:
            raise ConversionError("could not identify the end of a generated Typst figure")
        body_start = after_call
        while body_start < len(active) and active[body_start].isspace():
            body_start += 1
        figure_end = after_call
        if body_start < len(active) and active[body_start] == "[":
            matched_body = _typst_matching_delimiter(
                active, mask, body_start, "[", "]"
            )
            if matched_body is None:
                raise ConversionError("could not identify the body of a generated Typst figure")
            figure_end = matched_body
        figure_spans.append((match.start(), figure_end, match.start() + len("#figure")))

    for match in re.finditer(r"#table\s*\(", active):
        opening = active.find("(", match.start(), match.end())
        depth = 0
        closing = None
        for index in range(opening, len(active)):
            if mask[index]:
                continue
            if active[index] == "(":
                depth += 1
            elif active[index] == ")":
                depth -= 1
                if depth == 0:
                    closing = index + 1
                    break
        if closing is None:
            raise ConversionError("could not identify the end of a generated Typst table")
        spans.append((match.start(), closing))

    if len(spans) != len(descriptors):
        raise ConversionError(
            "the converter changed the number of generated tables during layout mapping; "
            "delivery was refused"
        )

    changes: list[tuple[int, int, str]] = []
    for (start, end), descriptor in zip(spans, descriptors):
        if descriptor is None:
            continue
        if descriptor.breakable_figure:
            enclosing = [
                item for item in figure_spans
                if item[0] < start and item[1] >= end
            ]
            if len(enclosing) != 1:
                raise ConversionError(
                    "the converter did not preserve the captioned longtable as one figure"
                )
            figure_start, figure_end, figure_head_end = enclosing[0]
            label_after = re.match(
                r"\s*(?:<[\w:.-]+>|#label\([^)]*\))",
                active[figure_end:],
            )
            scope_end = (
                figure_end + label_after.end() if label_after else figure_end
            )
            changes.append((
                figure_start,
                figure_head_end,
                "#{\n"
                "  show figure.where(kind: table): set block(breakable: true)\n"
                "  show figure.where(kind: table): set figure.caption(position: top)\n"
                "  [\n  #figure",
            ))
            changes.append((scope_end, scope_end, "\n  ]\n}"))
        table_active = active[start:end]
        prefix = ""
        if descriptor.header_cells:
            opening = active.find("(", start, end)
            closing = end
            arguments = _typst_top_level_call_arguments(active, mask, opening, closing)
            cell_arguments = [
                index for index, (_arg_start, _arg_end, value) in enumerate(arguments)
                if re.match(r"\s*(?:\[|table\.cell\s*\()", value)
            ]
            if len(cell_arguments) < descriptor.header_cells:
                raise ConversionError(
                    "the converter did not preserve every cell in the repeated longtable header"
                )
            first_arg = cell_arguments[0]
            last_arg = cell_arguments[descriptor.header_cells - 1]
            while first_arg > 0 and re.fullmatch(
                r"\s*table\.hline\s*\(\s*\)\s*", arguments[first_arg - 1][2]
            ):
                first_arg -= 1
            while last_arg + 1 < len(arguments) and re.fullmatch(
                r"\s*table\.hline\s*\(\s*\)\s*", arguments[last_arg + 1][2]
            ):
                last_arg += 1
            header_start = arguments[first_arg][0]
            header_end = arguments[last_arg][1]
            changes.append((
                header_start,
                header_end,
                "table.header(" + typst[header_start:header_end] + ")",
            ))
        if descriptor.tracks is not None:
            columns = re.search(
                r"(?P<field>\bcolumns\s*:\s*(?:\([^()]*\)|\d+))(?P<comma>\s*,?)",
                table_active,
            )
            if not columns:
                raise ConversionError("the converter did not expose a patchable table column list")
            replacement = (
                "columns: (" + ", ".join(descriptor.tracks) + ")"
                + ("," if "," in columns.group("comma") else "")
            )
            changes.append((start + columns.start(), start + columns.end(), replacement))

        # In LaTeX, X is a paragraph column (p{...}) and is justified by
        # default. Keep that behavior in Typst instead of treating it like l.
        prefix += "".join(
            f"#show table.cell.where(x: {column}): it => {{\n"
            "  set par(justify: true)\n"
            "  it\n"
            "}\n"
            for column in descriptor.paragraph_columns
        )
        if descriptor.width is not None:
            # Typst's table() has no width argument. A fixed-width block
            # supplies available width to the fractional tracks.
            prefix = f"#block(width: {descriptor.width})[\n" + prefix
            changes.append((end, end, "\n]"))
        if prefix:
            changes.append((start, start, prefix))

        if descriptor.vertical_boundaries:
            table_open = active.find("(", start, end)
            column_count = len(descriptor.tracks) if descriptor.tracks else None
            if descriptor.tracks is None:
                # The original l/c/r spec was intentionally left to Tylax;
                # infer its number of columns from the emitted table fields.
                column_field = re.search(r"\bcolumns\s*:\s*\(([^()]*)\)", table_active)
                if not column_field:
                    raise ConversionError("the converter did not expose columns for vertical rules")
                column_count = len([part for part in column_field.group(1).split(",") if part.strip()])
            assert column_count is not None and column_count > 0
            vlines = []
            for boundary in descriptor.vertical_boundaries:
                if boundary == column_count:
                    vlines.append(
                        f"    table.vline(x: {column_count - 1}, position: end, stroke: 0.4pt),\n"
                    )
                else:
                    vlines.append(
                        f"    table.vline(x: {boundary}, stroke: 0.4pt),\n"
                    )
            changes.append((table_open + 1, table_open + 1, "\n" + "".join(vlines)))

    for start, end, replacement in sorted(
        changes, key=lambda item: (item[0], item[1]), reverse=True
    ):
        typst = typst[:start] + replacement + typst[end:]
    return typst


def _table_projection_cache_suffix(
    descriptors: list[_TableProjection | None],
) -> str:
    if not descriptors or not any(item is not None for item in descriptors):
        return ""
    encoded = repr(descriptors).encode("utf-8")
    return "\nROSETTA-TABULARX-CACHE:" + hashlib.sha256(encoded).hexdigest()


def _list_cache_suffix(fragments) -> str:
    if not fragments:
        return ""
    digest = hashlib.sha256()
    for fragment in sorted(fragments, key=lambda item: item.marker):
        digest.update(fragment.marker.encode("utf-8"))
        digest.update(b"\0")
        digest.update(b"tight\0" if fragment.tight else b"loose\0")
        digest.update(fragment.content.encode("utf-8"))
        digest.update(b"\0")
    return "\nROSETTA-LIST-CACHE:" + digest.hexdigest()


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
            # Tylax merges adjacent prose lines; keep opaque regions in separate paragraphs.
            out.extend(("", f"TYPSTPASSTHROUGH{len(blocks)}MARK", ""))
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


# A LaTeX control sequence surviving into a Typst artifact means the construct
# was never translated.  `tests/invariants.py` flags exactly this shape as the
# `latex-leak:` violation; the selection loop below uses the same test as the
# acceptance layer so both agree on what "this engine did not deliver the
# construct" means.  Mirrored here rather than imported because `tests/` is not
# an importable package (and src must not depend on tests).
_LATEX_LEAK = re.compile(r"\\[a-zA-Z]{2,}")


def latex_leaks(typst: str) -> list[str]:
    """The LaTeX commands an engine left untranslated in its Typst output.

    Empty means every control sequence in the source reached Typst markup.  A
    non-empty list is silent corruption in the class task-5 fixes: the artifact
    still compiles, because Typst renders an unknown name literally, but the
    student's bold heading now reads "\\textbfB".  Deliberately the same test
    the delivery-invariants acceptance layer runs (``invariants.violations``'s
    ``latex-leak`` code), so the gate and the acceptance layer can never
    disagree about which engines are eligible.
    """
    if not typst:
        return []
    return sorted({m.group(0) for m in _LATEX_LEAK.finditer(typst)})


# Formatting that both Tylax and the Pandoc AST writer *silently discard*
# (measured: _typst_fmt_step1.txt / probeE).  Nothing leaks and nothing fails
# to compile -- the text survives at default size/font -- so the leak gate is
# blind to it and the invariant layer never sees a violation.  The only honest
# treatment left is a named warning at delivery; refusing such a document over
# one `\small` would drop a student's whole paper for one lost size.
#
# Each entry maps a LaTeX style command to the fragments an artifact would
# contain if some engine had actually rendered it.  A construct whose evidence
# is present is not reported: the Pandoc AST writer does genuinely render
# `{\small ...}` as `#set text(10pt)` inside a heading, and a warning there
# would be a false alarm.
_STYLE_COMMANDS = {
    "tiny": ("#text(size", "#set text(size"),
    "scriptsize": ("#text(size", "#set text(size"),
    "footnotesize": ("#text(size", "#set text(size"),
    "small": ("#text(size", "#set text(size"),
    "large": ("#text(size", "#set text(size"),
    "Large": ("#text(size", "#set text(size"),
    "LARGE": ("#text(size", "#set text(size"),
    "huge": ("#text(size", "#set text(size"),
    "Huge": ("#text(size", "#set text(size"),
    "fontsize": ("#text(size", "#set text(size"),
    "textsf": ('font: "sans-serif"',),
    "sffamily": ('font: "sans-serif"',),
    # `centering` and a `{\small ...}` group that Pandoc's own writer rendered
    # with a bare `#set text(10pt)` inside a heading: the size directive there
    # scopes to a broken `{...}` block, so it is NOT evidence of a faithful
    # render -- the artifact still has to warn.  `#align(center)` is.
    "centering": ("#align(center",),
}
_STYLE_SEEN = re.compile(r"\\(" + "|".join(_STYLE_COMMANDS) + r")(?![a-zA-Z])")

# The property each command loses and the Typst construct that expresses it.
# A dropped `\centering` is not a lost size or font: advice that told that
# student to write `#text(size: ..)` would send them to the wrong fix, so the
# warning names the right construct per family.
_STYLE_ADVICE = {
    "tiny": ("size", "`#text(size: ..)[..]`"),
    "scriptsize": ("size", "`#text(size: ..)[..]`"),
    "footnotesize": ("size", "`#text(size: ..)[..]`"),
    "small": ("size", "`#text(size: ..)[..]`"),
    "large": ("size", "`#text(size: ..)[..]`"),
    "Large": ("size", "`#text(size: ..)[..]`"),
    "LARGE": ("size", "`#text(size: ..)[..]`"),
    "huge": ("size", "`#text(size: ..)[..]`"),
    "Huge": ("size", "`#text(size: ..)[..]`"),
    "fontsize": ("size", "`#text(size: ..)[..]`"),
    "textsf": ("font", '`#text(font: "sans-serif")[..]`'),
    "sffamily": ("font", '`#text(font: "sans-serif")[..]`'),
    "centering": ("alignment", "`#align(center)[..]`"),
}

# `\centering` on its own is float/figure boilerplate -- a `\begin{figure}`
# writes it and Typst's figure default already centers the content, so warning
# there would cry wolf at documents that lost nothing.  Only the *grouped*
# `{\centering ...}` form, where the switch visibly scopes to text of the
# author's, is a dropped style worth announcing.
_CENTERING_GROUP = re.compile(r"\{\s*\\centering\b")


def styles_dropped(source: str, artifact: str) -> list[str]:
    """Style commands the source used that the artifact did not render.

    Returns sorted command names without their backslash.  Two shapes are
    exempt as evidence that the construct survived rather than was dropped:
    an artifact fragment that only an engine's rendering of that style could
    produce (`#set text(10pt)`, `#text(size: ..)`, `align(center`), and the
    command name itself -- a surviving `\\small` is either a verbatim block the
    author wrote (preserved data) or a leak, and the leak gate reports that
    one, so warning here would double-report.
    """
    if not source or not artifact:
        return []
    wanted = {m.group(1) for m in _STYLE_SEEN.finditer(source)}
    if "centering" in wanted and not _CENTERING_GROUP.search(source):
        wanted.discard("centering")
    if not wanted:
        return []
    return sorted(name for name in wanted
                  if not any(ev in artifact for ev in _STYLE_COMMANDS[name])
                  and f"\\{name}" not in artifact)


def _style_warning(names: list[str]) -> str:
    """Name each dropped style and the Typst construct that would keep it.

    The lost property differs by family -- a `\\small` loses a *size*, a
    `\\sffamily` a *font*, a `{\\centering ...}` an *alignment* -- and the
    student's fix differs with it, so the sentence is assembled from
    ``_STYLE_ADVICE`` rather than one fixed clause that would send a
    centering problem to a `#text(size: ..)` correction.
    """
    named = ", ".join("\\" + n for n in names)
    properties = sorted({_STYLE_ADVICE[n][0] for n in names})
    fixes = []
    for name in names:
        construct = _STYLE_ADVICE[name][1]
        if construct not in fixes:
            fixes.append(construct)
    return (f"Formatting dropped: {named} reached the artifact at the default "
            + "/".join(properties)
            + ". Typst can express this (" + ", ".join(fixes)
            + "), but this layer cannot carry it back: the reverse "
            "translation deletes the call's content, and an engine escapes one "
            "written inside a list item. The text itself is preserved -- only "
            + "/".join(properties) + " is lost")



def _typst_compiles(typst: str, timeout: float = 15.0) -> bool:
    """Check if Typst code compiles successfully."""
    if not typst or not typst.strip():
        return False
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tf = Path(tmp) / "test.typ"
            tf.write_text(typst, encoding="utf-8")
            r = subprocess.run(
                [os.environ.get("ROSETTA_TYPST") or shutil.which("typst") or "typst", "compile", str(tf)],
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


def _join_empty_starred_headings(typst: str, latex: str) -> str:
    """Repair Tylax's split output for simple unnumbered LaTeX headings.

    For ``\\section*{Title}``, Tylax writes ``=`` and ``Title`` on separate
    lines. That compiles as an empty heading followed by body text. Join them
    only when the next line exactly matches a plain-text starred title; titles
    needing markup are left for another engine or an explicit refusal.
    """
    titles = [re.sub(r"\s+", " ", match.group(1)).strip()
              for match in re.finditer(
                  r"\\(?:chapter|section|subsection|subsubsection|paragraph|subparagraph)\*\s*\{([^{}]*)\}",
                  latex,
              )]
    if not titles:
        return typst
    lines = typst.splitlines()
    title_index = 0
    for index, line in enumerate(lines[:-1]):
        if not re.fullmatch(r"=+\s*", line):
            continue
        if title_index >= len(titles):
            break
        expected = titles[title_index]
        actual = re.sub(r"\s+", " ", lines[index + 1]).strip()
        if actual == expected:
            lines[index] = line.rstrip() + " " + actual
            lines[index + 1] = ""
            title_index += 1
    return "\n".join(lines)


def _restore_numbered_equation_blocks(typst: str, latex: str) -> str:
    """Keep a labeled LaTeX equation block display-level and numbered.

    Tylax can flatten ``equation`` into a math expression followed by a label.
    If that expression remains in a prose paragraph, Typst treats it as inline
    and the label has no equation number. Reconstruct the block boundary from
    the unambiguous source environment and restore the source's numbering
    convention after the engine template preamble is removed.
    """
    if not re.search(r"\\begin\{equation\}(?!\*)", latex):
        return typst
    lines = typst.splitlines()
    changed = False
    for index, line in enumerate(lines):
        if "$" not in line or not re.search(r"<[^>\s]+>\s*$", line):
            continue
        if index > 0 and lines[index - 1].strip():
            lines.insert(index, "")
            index += 1
        if index + 1 < len(lines) and lines[index + 1].strip():
            lines.insert(index + 1, "")
        changed = True
    if not changed:
        return typst
    output = "\n".join(lines)
    if not re.search(r"(?m)^\s*#set\s+math\.equation\s*\(", output):
        output = '#set math.equation(numbering: "(1)")\n\n' + output
    return output


def _restore_aligned_equation_blocks(typst: str, latex: str) -> str:
    """Render LaTeX align rows as a standalone Typst display equation.

    Tylax emits alignment rows as inline ``$...$`` (or nests that inline math
    inside ``#math.equation``). It compiles in a prose paragraph but loses the
    display/alignment behavior. Rewrap only math spans containing both an
    alignment point and a row separator when the source has an align-family
    environment.
    """
    environments = re.findall(r"\\begin\{(align\*?|aligned|gather\*?|gathered|split)\}", latex)
    if not environments:
        return typst
    has_numbered_display = bool(re.search(
        r"\\begin\{(?:align|equation|gather)(?!\*)\}", latex
    ))
    starred = bool(re.search(
        r"\\begin\{(?:align|equation|gather)\*\}", latex
    )) and not has_numbered_display

    # First unwrap Tylax's explicit equation wrapper; the math content belongs
    # directly inside Typst's equation content block, without nested $ delimiters.
    wrapper = re.compile(
        r"#math\.equation\(block:\s*true(?:,\s*numbering:\s*none)?\)\[\s*\$(.*?)\$\s*\]",
        re.DOTALL,
    )

    def wrap_body(body: str) -> str:
        body = body.strip()
        numbering = ", numbering: none" if starred else ""
        return ("\n\n#math.equation(block: true" + numbering + ")[\n"
                + body + "\n]\n\n")

    output, wrapped = wrapper.subn(
        lambda match: wrap_body(match.group(1)), typst, count=len(environments)
    )

    if wrapped < len(environments):
        math_matches = list(_MATH_SPAN.finditer(output))
        for match in reversed(math_matches):
            body = match.group(1)
            if "&" not in body or "\\" not in body:
                continue
            replacement = wrap_body(body)
            output = output[:match.start()] + replacement + output[match.end():]
            wrapped += 1
            if wrapped >= len(environments):
                break

    if wrapped and not starred and not re.search(
        r"(?m)^\s*#set\s+math\.equation\s*\(", output
    ):
        output = '#set math.equation(numbering: "(1)")\n\n' + output
    return output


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


def _promote_headings(typst: str, latex: str = "") -> str:
    """Lift Tylax's heading ladder back onto the author's own levels.

    Tylax always renders sectioning commands one level deeper than the familiar
    LaTeX view would: ``\\section`` arrives as ``==`` and ``\\subsection`` as
    ``===``.  Left alone, every title renders as ``0.1.`` rather than ``1.``.

    The correction is one level, applied to the whole ladder so relative depth
    survives.  A book-class document is already correct -- Tylax maps
    ``\\chapter`` to ``=`` -- and is left untouched.
    """
    if re.search(r"\\chapter\b", latex):
        return typst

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

    # Never promote a title above `=`; a ladder that already starts there is
    # already in the familiar shape.
    for i, level in heads:
        if level > 1:
            lines[i] = "=" * (level - 1) + lines[i][level:]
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
        output = _promote_headings(output, latex)
        output = _remove_tylax_paragraph_prefix(output)
        output = re.sub(r"\n{3,}", "\n\n", output)

        # Tylax leaves LaTeX sub/superscript braces behind when a `\sum`,
        # `\prod` or `\int` follows a `\frac` with no space between them:
        # `\frac{1}{n}\sum_{i=1}^{n}` becomes `frac(1, n)sum_{i=1}^{n}`, and
        # `sum_{...}` is not Typst.  Convert the leftover braces to the Typst
        # form so the construct means what the author wrote.
        output = _fix_latex_scripts(output)

        # Tylax passes a few accent commands straight through as if they were
        # Typst functions, and invents symbol names Typst does not define.
        # `\overrightarrow{v}` arrives as `overrightarrow(v)` and `\cap` as
        # `sect`, both of which fail to compile.  Spell what does exist.
        output = _fix_tylax_passthrough_symbols(output)

        # Tylax splits multi-digit numbers inside `\sqrt{...}`, `\frac{...}{...}`
        # and decimal literals: `\sqrt{33}` becomes `sqrt(3 3)`, which Typst
        # reads as 3 x 3 rather than 33.  That is a semantic change, not a
        # formatting one.  Repair it here rather than discarding the backend,
        # because every other engine loses Tylax's document structure.
        output = _rejoin_tylax_split_numbers(latex, output)

        if _tylax_split_numbers(latex, output):
            return ""

        # Letter-spaced `\mathrm`/`\text` words: declined so the other engine's
        # upright string wins -- see _tylax_split_words.
        if _tylax_split_words(latex, output):
            return ""

        return output.strip()
    except Exception:
        return ""


# A digit run that Tylax rendered with an interior space, e.g. `3 3` for `33`.
_SPLIT_DIGITS = re.compile(r"(?<![\w.])\d(?: \d)+(?![\w.])")

# Typst symbol names Tylax invents or forwards that Typst does not define, and
# the name Typst actually knows.  Ordered longest-first so `sect.big` is fixed
# before the bare `sect` rule would eat its prefix.
#
# The last four entries come from Pandoc's own Typst writer, which spells the
# angle brackets `angle.l`/`angle.r` (Typst uses `chevron`) and writes the
# circled operators as `times.circle`/`plus.circle` (Typst uses `times.o`/`xor`).
# A symbol inside a list item goes through that writer, so the same respelling
# has to happen on the list path.
_TYLAX_SYMBOL_FIXES = (
    ("overleftrightarrow", "arrow.l.r"),
    ("overrightarrow", "arrow"),
    ("overleftarrow", "arrow.l"),
    ("sect.big", "inter.big"),
    ("sect", "inter"),
    ("angle.l", "chevron.l"),
    ("angle.r", "chevron.r"),
    ("times.circle.big", "times.o.big"),
    ("times.circle", "times.o"),
    ("plus.circle.big", "xor.big"),
    ("plus.circle", "xor"),
)


def _fix_latex_scripts(output: str) -> str:
    """Convert LaTeX ``_{...}`` / ``^{...}`` left inside maths to Typst form.

    Tylax writes the operator that follows a ``\\frac`` with no space between
    them without translating its scripts: ``\\frac{1}{n}\\sum_{i=1}^{n}`` comes
    back as ``frac(1, n)sum_{i=1}^{n}``.  Typst has no ``_{}`` form, so the
    construct either fails to compile or renders the braces literally.

    Only the brace form is rewritten; ``_x`` and ``^2`` already work in Typst.
    """
    def replace(match: re.Match) -> str:
        mark, body = match.group(1), match.group(2)
        return f"{mark}({body})"

    # `_{...}` / `^{...}`, allowing one level of nested braces.
    return re.sub(r"([\^_])\{((?:[^{}]|\{[^{}]*\})*)\}", replace, output)


def _separate_adjacent_terms(output: str) -> str:
    """Split a compact fraction that Tylax glued to the next math term.

    Tylax abbreviates ``\\frac{1}{n}`` to ``1/n`` and then concatenates the
    following term, so ``\\frac{1}{n}\\sum_{i=1}^{n}`` becomes
    ``1/nsum_(i = 1)^(n)``.  Typst reads ``nsum`` as one identifier and refuses
    with "unknown variable: nsum".

    The denominator is what got glued, so the split goes before the known
    keyword: ``1/n`` + ``sum`` becomes ``1/n sum``.
    """
    keywords = (
        "integral.double", "integral.triple", "integral.cont", "integral",
        "product", "sum", "mat", "cases", "frac", "sqrt", "limit", "lim",
        "overline", "underline", "times", "union", "inter", "dot",
    )
    pattern = (
        r"(?<=[0-9A-Za-z)\]])(?=(?:"
        + "|".join(re.escape(word) for word in keywords)
        + r")\s*(?:\(|_|\^))"
    )
    return re.sub(pattern, " ", output)


def _separate_call_from_following_paren(output: str) -> str:
    """Put a space between a maths function name and a parenthesis it does not own.

    Typst reads ``name(`` as a CALL, so the parenthesis is consumed as the
    argument delimiter and never drawn. Tylax emits the multiplication
    operator in that position: ``1\\cdot(1\\cdot 0 - 4\\cdot 6)`` becomes
    ``1 dot(1 dot 0 - 4 dot 6)``, and Typst renders ``1·1·0 − 4·6`` with the
    grouping silently gone -- the printed determinant then evaluates to a
    different number than the source. ``det(A)`` is a real call and must keep
    its parenthesis, so only a name that Typst defines as an OPERATOR is
    separated; the argument-taking functions are left alone.
    """
    # Names Typst treats as values/operators, never as callable functions.
    operators = ("dot", "times", "times.o", "times.circle", "plus", "minus",
                 "div", "union", "inter", "sect", "equiv", "tilde", "arrow",
                 "in", "in.not", "in.rev", "subset", "supset", "approx")
    pattern = (r"(?<![\w.])((?:" + "|".join(re.escape(n) for n in operators)
               + r"))\(")
    return re.sub(pattern, r"\1 (", output)


def _fix_tylax_passthrough_symbols(output: str) -> str:
    """Respell symbols Tylax writes that Typst has no definition for.

    Two shapes arrive here: accent commands Tylax forwards verbatim
    (``\\overrightarrow{v}`` -> ``overrightarrow(v)``) and symbol names it
    invents (``\\cap`` -> ``sect``, where Typst spells the intersection
    ``inter``).  Both make the artifact fail to compile, so they are corrected
    before the compile check runs.
    """
    for wrong, right in _TYLAX_SYMBOL_FIXES:
        output = re.sub(rf"\b{re.escape(wrong)}\b", right, output)
    return output


def _rejoin_tylax_split_numbers(latex: str, output: str) -> str:
    """Undo Tylax's habit of spacing the digits of one literal apart.

    Two shapes are repaired, and only for literals the *source* wrote as one
    token, so a matrix row of separate entries (`1 & 2`) is never fused:

    * a multi-digit integer rendered with interior spaces (`33` -> `3 3`);
    * a decimal rendered around its point (`5.5` -> `5 . 5`).
    """
    # Decimals first: `5 . 5` must not be mistaken for two separate integers.
    for number in re.findall(r"\d+\.\d+", latex):
        if number in output:
            continue
        dotted = number.replace(".", " . ")
        if dotted in output:
            output = output.replace(dotted, number)

    for number in re.findall(r"\d{2,}", latex):
        if number in output:
            continue
        spaced = " ".join(number)
        if spaced in output:
            output = output.replace(spaced, number)
    return output


def _tylax_split_numbers(latex: str, output: str) -> bool:
    """True when a literal from the source is still split in the output.

    Used as the post-repair gate: after ``_rejoin_tylax_split_numbers`` this
    should be false, and a true result means the repair could not reach the
    text safely, so the backend's answer must not be delivered.  Widened runs
    (``3  3``) count as split: the repair only joins the exact single-space
    shape, so anything else still misreads the value.
    """
    for number in re.findall(r"\d+\.\d+", latex):
        if number in output:
            continue
        if re.search(r"\s\.\s", output):
            return True
    for number in re.findall(r"\d{2,}", latex):
        if number in output:
            continue
        if re.search(r"(?<![\w.])\d\s+\d(?![\w.])", output):
            return True
    return False


def _heading_environment_refusal(latex: str) -> str | None:
    """A `\\begin{...}` inside a sectioning argument, or None.

    No engine delivers an environment written inside a heading, and none of
    the three ways it can come out is acceptable:

    * Tylax keeps the *word* "center": `\\section{A \\begin{center}X\\end{center}
      C}` becomes `= A centerXcenter C` -- a heading that renders as
      "A centerXcenter C", the same class of silent corruption as the
      `\\textbfB` leak but with no backslash to flag it;
    * the Pandoc AST writer breaks the argument across lines
      (`= A \\begin{center | X | ] | C}`) and the artifact does not compile;
    * lifting the environment out of the heading would MOVE the author's
      content into a new block -- a title is not a paragraph, and guessing
      where the block belongs is the corruption this layer refuses elsewhere.

    The construct therefore gets a specific refusal naming the sectioning
    command and the environment, the same mechanism the pass-through and raw
    blocks use to refuse silently-lossy input.  A heading whose argument holds
    only inline commands (`\\textbf`, `\\emph`, math) is unaffected: engine
    selection renders those.
    """
    for m in re.finditer(
            r"\\(section|subsection|subsubsection|chapter|part|paragraph|bullet"
            r"|caption)\*?\s*\{",
            latex):
        # The argument is a brace group, and a group may be written across
        # lines: `\section{A\n\begin{center}...` is the same construct as the
        # one-line form and Tylax mangles it the same way. Scan to the MATCHING
        # brace, stopping at a blank line -- a heading argument never spans a
        # paragraph, and that bound keeps an unclosed brace from letting a
        # `\begin{...}` in the body refuse a document that does not have one.
        paragraph_end = re.search(r"\n[ \t]*\n", latex[m.end():])
        limit = (m.end() + paragraph_end.start() if paragraph_end
                 else len(latex))
        depth = 1
        index = m.end()
        while index < limit and depth:
            if latex.startswith("\\begin{", index):
                env = re.match(r"\\begin\{([a-zA-Z*]+)\}", latex[index:])
                where = ("caption" if m.group(1) == "caption" else "heading")
                return (
                    f"a `\\begin{{{env.group(1)}}}` environment inside "
                    f"`\\{m.group(1)}{{...}}`: no engine renders an environment "
                    f"inside a {where} argument (Tylax turns `\\begin{{center}}` into "
                    "the literal word 'center', Pandoc breaks the line and the "
                    f"artifact does not compile). Put the text in the {where} "
                    "without the environment, or move the block out of it")
            char = latex[index]
            if char == "\\":
                # A control word (e.g. `\textbf`) or an escaped brace: its name
                # letters can be skipped, they are never delimiters.
                index += 2
                continue
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
            index += 1
    return None


def _tylax_split_words(latex: str, output: str) -> bool:
    """True when Tylax spaced the letters of a multi-letter upright/text word.

    The number-splitting defect repaired by ``_rejoin_tylax_split_numbers`` has
    an exact letter twin: ``$\\mathrm{rank}(A)$`` arrives as
    ``$upright(r a n k)(A)$`` and ``$\\text{word}$`` as ``$upright(w o r d)$``.
    Typst renders those interior spaces, so a function name or a word set
    upright prints letter-spaced -- silent visual corruption that still
    compiles.

    Unlike the digits this cannot be repaired in place: joining the letters
    gives ``upright(rank)``, which Typst rejects (``rank`` becomes an unknown
    variable), and the upright form that does compile and stay byte-stable --
    pandoc's ``$"rank"(A)$`` (a math *string*, which Typst sets upright roman)
    -- is produced by the other engine, not reachable by rewriting Tylax's.
    So the correct action is to decline this output and let engine selection
    take pandoc's, exactly as the split-number gate does.

    Only the upright/text family is declined, because that family is the only
    one whose alternative compiles.  ``\\mathit``/``\\mathbf``/``\\mathsf``/
    ``\\mathtt`` are deliberately excluded: pandoc's ``italic(word)`` for a
    multi-letter argument does *not* compile (unknown identifier), so rejecting
    Tylax there would trade a compiling-but-spaced artifact for a
    non-compiling one -- a regression worse than the spacing it leaves.  Those
    stay on Tylax and are documented as a residual limitation.

    The check keys on the *source*: only an argument a document wrote as one
    unbroken run of two or more letters inside an upright/text command counts,
    so legitimate spaced-variable maths (``$x = a b c$``) and single-letter
    fonts never trip it, and a multi-word ``\\text{hello world}`` (whose first
    word survives intact) is left alone rather than half-repaired.
    """
    for word in re.findall(
            r"\\(?:mathrm|text|textrm|operatorname)\s*\{([a-zA-Z]{2,})\}",
            latex):
        if word in output:
            continue
        if " ".join(word) in output:
            return True
    return False


def _remove_tylax_paragraph_prefix(output: str) -> str:
    """Remove Tylax's single formatting space at prose paragraph starts.

    Tylax emits a leading space on the first prose line after a blank line.
    That space is not present in the LaTeX input and is ignored by Typst, but
    it becomes an unwanted textual change in every delivered artifact. Limit
    the repair to a single space at a paragraph boundary; preserve additional
    indentation and all lines inside fenced code blocks.
    """
    lines = output.splitlines()
    in_fence = False
    previous_blank = True
    for index, line in enumerate(lines):
        stripped = line.lstrip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            previous_blank = False
            continue
        if (
            not in_fence
            and previous_blank
            and line.startswith(" ")
            and not line.startswith("  ")
            and stripped
            and (stripped[0].isalnum() or stripped.startswith(("\"", "'", "“", "‘", "(", "[", "—", "–")))
            and not stripped.startswith(("- ", "+ ", "* "))
        ):
            lines[index] = line[1:]
        previous_blank = not line.strip()
    return "\n".join(lines)


def _collapse_heading_leading_space(output: str) -> str:
    """Normalize the whitespace between a heading marker and its title.

    Tylax's reverse (`t2l`) projects `= A \\textbf{B} C` back to
    `\\section{ A \\textbf{B} C}` -- with a leading space inside the braces that
    the author never wrote.  On the next delivery that space survives, so the
    heading becomes `=  A ...` (two spaces): every re-delivery of a formatted
    heading drifts by one space and the round trip is never byte-stable.  Typst
    puts exactly one space after the `=` markers, so collapsing the run to one
    space restores the canonical form and makes deliver -> project -> deliver
    stable for the whole heading family.

    Only a line-initial heading marker is touched, and never inside a fenced
    code block (a `= ...` line there is the author's code, not a title).
    """
    lines = output.splitlines()
    fenced = _fence_mask(output)
    for index, line in enumerate(lines):
        if fenced[index]:
            continue
        match = re.match(r"^(={1,5})[ ]{2,}(.*)$", line)
        if match:
            lines[index] = f"{match.group(1)} {match.group(2)}"
    return "\n".join(lines)


def _collapse_latex_heading_argument_leading_space(output: str) -> str:
    """Remove layout whitespace that Tylax adds inside section arguments.

    The reverse converter can emit ``\\subsection{ Title}`` for the Typst
    heading ``== Title``. Leading whitespace after a LaTeX heading's opening
    brace is formatting noise here, and carrying it into the target creates a
    visible source diff on every delivery. Restrict the rewrite to line-initial
    sectioning commands; fenced/raw Typst fragments are restored afterwards.
    """
    return re.sub(
        r"(?m)^([ \t]*\\(?:part|chapter|section|subsection|subsubsection|paragraph|subparagraph)\*?\{)[ \t]+",
        r"\1",
        output,
    )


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
        # A short output is not a bad output.  The former `len(...) > 10` floor
        # discarded the AST writer's *correct* rendering of a one-line document
        # -- `\section{A \textbf{B} C}` becomes `= A *B* C`, nine characters --
        # which made the engine loop fall back to the engine that leaked the
        # command name into the heading.  Whether this engine's answer may be
        # delivered is decided by the compile gate and the LaTeX-leak gate in
        # `TypstPipeline.old_to_new`, both of which run on exactly this string;
        # a length heuristic cannot improve on them, it can only hide a good
        # answer.  Only an empty one is rejected here.
        if result and result.strip():
            return result.strip()
    except Exception:
        pass

    return ""


def _translate_pandoc_direct(latex: str, timeout: float = 30.0) -> str:
    """Translate Pandoc's native LaTeX writer as a Typst body fragment.

    Pandoc 3.6's standalone Typst template is malformed against current Typst
    (it starts with a truncated ``horizontalrule`` definition), so ask Pandoc
    for the content fragment and let Rosetta validate it instead.
    """
    if not PANDOC_BIN.exists():
        return ""
    try:
        r = subprocess.run(
            [str(PANDOC_BIN), "-f", "latex", "-t", "typst"],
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
    """Render inline bibliography citations as numbered visible references.

    The compact adapter does not build a BibTeX database, but it can preserve
    the relationship between an in-document ``\\cite{key}`` and a matching
    ``\\bibitem{key}``: citation markers become ``[n]`` and entries become a
    numbered References list.  External .bib files without entries in the
    source retain their visible citation keys.
    """
    if not original_latex or not typst:
        return typst
    cite_keys = _extract_cite_keys(original_latex)
    bib = _extract_bibitems(original_latex)
    if not cite_keys and not bib:
        return typst

    numbers = {key: index for index, key in enumerate(bib, start=1)}
    append_refs = bib and not re.search(r"(?im)^=+\s*references?", typst)
    anchors = {}
    markers = {}
    for key in cite_keys:
        if key not in numbers:
            continue
        number = numbers[key]
        markers[key] = f"[{number}]"
        if append_refs and re.fullmatch(r"[a-zA-Z0-9:_-]+", key):
            label = "bib-" + key
            if f"<{label}>" in typst:
                raise ConversionError("duplicate bibliography label: " + label)
            anchors[key] = f" <{label}>"
            # A document-level show rule may not be in scope for footnotes
            # emitted after an outline. Keep the link rule local to each cite.
            markers[key] = (f"#[#show ref.where(target: <{label}>): "
                            f"it => link(it.target)[[{number}]]; @{label}]")
    if cite_keys:
        keys = "|".join(map(re.escape, sorted(cite_keys, key=len, reverse=True)))
        pattern = rf"(?<!\\)(?:\[\s*({keys})\s*\]|(?<!\w)@({keys})(?![\w:-]))"

        def citation(m):
            key = m[1] or m[2]
            if key not in markers:
                return m[0] if m[1] else "\\" + m[0]
            space = " " if m.start() and typst[m.start()-1].isalnum() else ""
            return space + markers[key]

        typst = re.sub(pattern, citation, typst)
    if append_refs:
        lines = ["", "= References", ""]
        for index, (key, entry) in enumerate(bib.items(), start=1):
            lines.append(f"{index}. {_clean_bib_entry(entry)}" + anchors.get(key, ""))
        typst = "\n".join([typst.rstrip()] + lines) + "\n"

    return typst


_MATH_SPAN = re.compile(r"(?<!\\)\$((?:[^$\\]|\\.)*)\$", re.DOTALL)


def _protect_latex_mathbb(latex: str) -> tuple[str, dict[str, str]]:
    """Replace supported ``\\mathbb{...}`` atoms with converter-safe numbers.

    Tylax currently expands some blackboard-bold letters into duplicated
    ordinary letters (for example, ``\\mathbb{N}`` becomes ``NN``). That
    output still compiles, so the normal compiler gate cannot detect the
    semantic change. Decimal sentinels survive the converter unchanged and
    are restored as Typst's ``bb("...")`` math function before validation.

    Only simple alphanumeric arguments are supported. Refuse more complex
    active forms instead of letting a converter silently reinterpret them.
    Comments and literal-code regions are not modified.
    """
    if r"\mathbb" not in latex:
        return latex, {}

    masked = _mask_latex_comments_and_code(latex)
    command = re.compile(r"(?<!\\)\\mathbb(?![A-Za-z])")
    replacements: list[tuple[int, int, str, str]] = []
    serial = 0
    for match in command.finditer(latex):
        if masked[match.start()]:
            continue

        pos = match.end()
        while pos < len(latex) and latex[pos].isspace():
            pos += 1
        if pos >= len(latex) or latex[pos] != "{":
            raise ConversionError(
                r"Unsupported active \mathbb form: expected a simple braced argument."
            )

        depth = 1
        end = pos + 1
        while end < len(latex) and depth:
            char = latex[end]
            if char == "\\":
                end += 2
                continue
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
            end += 1
        if depth:
            raise ConversionError(r"Unsupported active \mathbb form: unterminated argument.")

        argument = latex[pos + 1:end - 1].strip()
        # Tylax's reverse projection uses ``\\mathbb{\\text{N}}`` for the
        # Typst form ``bb("N")``. Accept that exact simple wrapper so the
        # familiar view can be re-projected on the next editing round.
        text_argument = re.fullmatch(r"\\text\s*\{([A-Za-z0-9]+)\}", argument)
        if text_argument:
            argument = text_argument.group(1)
        if not re.fullmatch(r"[A-Za-z0-9]+", argument):
            raise ConversionError(
                r"Unsupported active \mathbb argument; use a simple letter or digit "
                r"(optionally wrapped in \text{...}) "
                "or preserve the construct in a Typst pass-through block."
            )

        while True:
            # A long integer is intentionally used: both Tylax and Pandoc keep
            # it as one token, unlike alphabetic placeholders that Tylax splits.
            marker = f"98765432101234567890123456789012345678901234567890{serial:08d}"
            serial += 1
            if marker not in latex:
                break
        replacements.append((match.start(), end, marker, argument))

    if not replacements:
        return latex, {}

    protected = latex
    restore: dict[str, str] = {}
    for start, end, marker, argument in reversed(replacements):
        protected = protected[:start] + marker + protected[end:]
        restore[marker] = argument
    return protected, restore


def _restore_latex_mathbb(typst: str, restore: dict[str, str]) -> str:
    """Restore protected blackboard-bold atoms in or outside Typst math."""
    if not restore:
        return typst
    spans = [(match.start(), match.end()) for match in _MATH_SPAN.finditer(typst)]
    for marker in restore:
        if marker not in typst:
            raise ConversionError(
                r"The converter dropped a protected \mathbb symbol; delivery was refused."
            )

    markers = sorted(restore, key=len, reverse=True)
    marker_pattern = re.compile("|".join(re.escape(marker) for marker in markers))

    def replace(match: re.Match[str]) -> str:
        marker = match.group(0)
        argument = restore[marker]
        inside_math = any(start <= match.start() and match.end() <= end
                          for start, end in spans)
        return f'bb("{argument}")' if inside_math else f'$bb("{argument}")$'

    return marker_pattern.sub(replace, typst)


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


def _math_spans(text: str) -> list[tuple[int, int]]:
    """Half-open ``[start, end)`` ranges of ``$...$`` math in ``text``.

    Typst maths opens and closes with a single ``$``, and an escaped ``\\$`` is
    literal text rather than a delimiter.  Unbalanced input yields the spans
    found so far, which keeps the caller conservative: a construct left outside
    a span is only cleaned when it is unambiguously outside maths.
    """
    spans: list[tuple[int, int]] = []
    start = None
    i = 0
    while i < len(text):
        char = text[i]
        if char == "\\":
            i += 2
            continue
        if char == "$":
            if start is None:
                start = i
            else:
                spans.append((start, i + 1))
                start = None
        i += 1
    return spans


def _restore_displaystyle(typst: str, original_latex: str) -> str:
    """Represent LaTeX ``\\displaystyle`` with Typst's math display style.

    Tylax can emit the command name as a bare ``display`` identifier. Typst
    accepts that identifier, so compile validation alone misses the corruption.
    Its ``display(...)`` math function expresses the requested size explicitly.
    """
    if r"\displaystyle" not in original_latex:
        return typst
    parts: list[str] = []
    pos = 0
    for match in _MATH_SPAN.finditer(typst):
        body = match.group(1)
        leaked = re.search(r"\bdisplay\b(?!\s*\()", body)
        if not leaked:
            continue
        before = body[:leaked.start()].rstrip()
        after = body[leaked.end():].lstrip()
        body = before + (" " if before and after else "") + after
        parts.append(typst[pos:match.start(1)])
        parts.append("display(" + body.strip() + ")")
        pos = match.end(1)
    if not parts:
        return typst
    parts.append(typst[pos:])
    return "".join(parts)


def _restore_tilde_relations(typst_source: str, latex_output: str) -> str:
    """Keep Typst's relation ``tilde`` as LaTeX ``\\sim``, not an accent.

    Tylax writes an unbraced ``\\tilde N`` for the relation. In LaTeX that
    accents N, changing the formula. An actual Typst accent is a ``tilde(...)``
    call, so only bare relation tokens are counted and restored.
    """
    relation_count = 0
    for start, end in _math_spans(typst_source):
        body = typst_source[start + 1:end - 1]
        relation_count += len(re.findall(r"(?<![\w.])tilde\b(?!\s*\()", body))
    if not relation_count:
        return latex_output
    return re.sub(
        r"\\tilde(\s+)(?=[A-Za-z])",
        lambda match: r"\sim" + match.group(1),
        latex_output,
        count=relation_count,
    )


def _restore_pmod_notation(typst_source: str, latex_output: str) -> str:
    """Project Typst's ``(mod n)`` relation back as LaTeX ``\\pmod{n}``.

    Tylax writes ``\\left(mod n\\right)`` for the target notation. Feeding
    that back through LaTeX → Typst letter-spaces ``mod`` and changes its
    rendered spacing. ``\\pmod`` is the source-level operator that round-trips
    to Typst's compact modulo notation.
    """
    modulo_count = 0
    for start, end in _math_spans(typst_source):
        body = typst_source[start + 1:end - 1]
        modulo_count += len(re.findall(r"\(\s*mod\s+[^()]*\)", body))
    if not modulo_count:
        return latex_output
    return re.sub(
        r"\\left\(\s*mod\s+([^()]*)\\right\)",
        lambda match: rf"\pmod{{{match.group(1).strip()}}}",
        latex_output,
        count=modulo_count,
    )


def _strip_stray_pipes_outside_math(typst: str) -> str:
    """Drop Tylax's leftover ``|`` from ``\\verb|...|``, leaving maths alone.

    A pipe inside ``$...$`` is the absolute-value / norm delimiter, so removing
    it changes what the expression means: ``$|x| = 5$`` would become ``$x = 5$``.
    Only a pipe outside every math span is a candidate, and only when it stands
    alone (optionally surrounded by spaces), which is the shape ``\\verb`` leaves.
    """
    spans = _math_spans(typst)

    def in_math(index: int) -> bool:
        return any(start <= index < end for start, end in spans)

    lines = typst.splitlines(keepends=True)
    out: list[str] = []
    offset = 0
    for line in lines:
        body = line.rstrip("\r\n")
        ending = line[len(body):]
        # Find the pipes that sit outside maths and stand alone.
        removable = [
            m.start()
            for m in re.finditer(r"\|", body)
            if not in_math(offset + m.start())
            and (m.start() == 0 or body[m.start() - 1].isspace())
            and (m.end() == len(body) or body[m.end()].isspace())
        ]
        if removable:
            chars = list(body)
            for position in removable:
                chars[position] = ""
            body = re.sub(r"[ \t]{2,}", " ", "".join(chars)).rstrip()
        out.append(body + ending)
        offset += len(line)
    return "".join(out)


def _post_process_typst(typst: str, original_latex: str = "") -> str:
    """Fix common artifacts in translated Typst that prevent compilation.

    These bugs come from regex-based translation where LaTeX commands
    are partially stripped, leaving orphaned fragments.
    """
    if not typst:
        return ""

    typst = _restore_displaystyle(typst, original_latex)

    # 0a. LaTeX sub/superscript braces left by any engine.  Pandoc's AST
    # writer emits `sum_{i=1}^{n}` for a `\sum` that follows a `\frac`, and
    # Typst has no `_{}` form, so the artifact either fails to compile or shows
    # literal braces.  This runs here, not in the Tylax-only path, because more
    # than one engine can leave the construct behind.
    typst = _fix_latex_scripts(typst)
    # ...and the compact `1/nsum` shape Tylax produces, which Typst reads as a
    # single identifier and refuses to compile.
    typst = _separate_adjacent_terms(typst)
    # A maths operator glued to a parenthesis typesets as a CALL, so the
    # grouping disappears from the printed formula while the artifact still
    # compiles.  This must run before the compile check, because the damaged
    # form compiles perfectly.
    typst = _separate_call_from_following_paren(typst)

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
    # Rewrite Tylax's #cite(<key>) into a form that compiles without a
    # bibliography.  This must run before the label rewrite below: that rule
    # matches `<author2024>` and would rewrite the argument of #cite(...) into
    # @key, leaving `#cite(@key)`, which is not valid Typst -- the reason a
    # cited paper came back as `/* \par@key */2024`.
    def _rewrite_cite(match: re.Match) -> str:
        keys = re.findall(r"[A-Za-z0-9:_-]+", match.group(1))
        return "[" + ", ".join(keys) + "]"

    typst = re.sub(r"#cite\(\s*<([^>]*)>\s*\)", _rewrite_cite, typst)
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

    # 16. Remove stray | that Tylax leaves from \verb|...|.
    #
    # A pipe is also the absolute-value and norm delimiter, so this cleanup must
    # never touch math: `$|x| = 5$` and `$\|A\|$` are ordinary notation, and
    # stripping their bars silently changes `|x|` into `x`.  Only text outside
    # `$...$` is considered.
    typst = _strip_stray_pipes_outside_math(typst)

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
    # address, not a reference. A reference is only a
    # reference where Typst would parse one, and Typst requires the @ to start
    # at a word boundary, so this also matches Typst's own reading.
    defined_labels = set(re.findall(r'<([a-zA-Z0-9:_-]+)>', typst))

    # LaTeX writes the reference kind explicitly, while Typst derives the kind
    # from the referenced figure. Keeping both creates duplicates like
    # "Table Table 1". Remove the explicit word only for labels defined by a
    # captioned object of that kind.
    captioned_labels: dict[str, set[str]] = {"table": set(), "figure": set()}
    for env, kind in (("table", "table"), ("longtable", "table"), ("figure", "figure")):
        for block in re.finditer(
            rf"\\begin\{{{env}\}}(.*?)\\end\{{{env}\}}",
            original_latex,
            flags=re.DOTALL,
        ):
            body = block.group(1)
            if not re.search(r"\\caption\*?(?=\s*[\[{])", body):
                continue
            for label in re.finditer(r"\\label\s*\{([^{}]+)\}", body):
                source_key = label.group(1).strip()
                target_key = source_key.replace(":", "-")
                if target_key in defined_labels:
                    captioned_labels[kind].add(target_key)
    for kind, word in (("table", "Table"), ("figure", "Figure")):
        for key in captioned_labels[kind]:
            typst = re.sub(
                rf"\b{word}\s+@{re.escape(key)}\b",
                f"@{key}",
                typst,
                flags=re.IGNORECASE,
            )

    defined_labels.update(_extract_cite_keys(original_latex))
    def _fix_orphan_ref(m):
        key = m.group(1)
        if key not in defined_labels:
            return key  # strip @ for orphan refs
        return m.group(0)
    typst = re.sub(r'(?<![\w\\])@([a-zA-Z0-9:_-]+)', _fix_orphan_ref, typst)

    # 22. Canonicalize a heading's leading whitespace so re-delivery is stable.
    # Any engine can carry the projection's `\section{ A ...}` brace space
    # through as `=  A ...` (two spaces); Typst would render one, so this is
    # purely the byte-stability of deliver -> project -> deliver.
    typst = _collapse_heading_leading_space(typst)

    # Tylax's ``#cite(<key>)`` spelling is normalized to ``[key]`` above, so
    # perform the bibliography-key-to-number mapping after that normalization.
    typst = _post_process_citations(typst, original_latex)
    title = re.search(r"\\title\{([\w .,!?-]+)\}", original_latex)
    if title and "\\maketitle" in original_latex and "#set document(" not in typst:
        author = re.search(r"\\author\{([\w .,!?-]+)\}", original_latex)
        byline = f', author: "{author[1]}"' if author else ""
        typst = f'#set document(title: "{title[1]}"{byline})\n' + _drop_engine_template_preamble(typst)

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


def _restore_default_matrix_delimiters(typst: str, latex: str) -> str:
    """Tylax renders Typst's default parenthesized mat as bare LaTeX matrix.

    Restore the delimiter only when matrix expressions and translated matrix
    environments have a one-to-one correspondence. Explicit Typst delimiters
    are already represented by Tylax and are left alone.
    """
    matrices = []
    for math in _MATH_SPAN.finditer(typst):
        matrices.extend(re.finditer(r'(?<![\w])mat\s*\(\s*(?P<explicit>delim\s*:)?', math.group(1)))
    if not matrices or all(m.group('explicit') for m in matrices):
        return latex
    env = re.compile(r'\\begin\{(matrix|pmatrix|bmatrix|Bmatrix|vmatrix|Vmatrix)\}(.*?)\\end\{\1\}', re.S)
    found = list(env.finditer(latex))
    if len(found) != len(matrices):
        raise ConversionError('Cannot reliably match Typst matrices to their translated LaTeX environments.')
    parts = []
    pos = 0
    for matrix, converted in zip(matrices, found):
        parts.append(latex[pos:converted.start()])
        if not matrix.group('explicit') and converted.group(1) == 'matrix':
            parts.append('\\begin{pmatrix}' + converted.group(2) + '\\end{pmatrix}')
        else:
            parts.append(converted.group(0))
        pos = converted.end()
    return ''.join(parts) + latex[pos:]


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

    def old_to_new(
        self,
        content: str,
        filepath: str = "",
        *,
        compile_candidate: Callable[[str], bool] | None = None,
    ) -> TranslationResult:
        """LaTeX → Typst with preprocessing + multi-engine fallback."""
        self.stats["total"] += 1
        check_candidate = compile_candidate or _typst_compiles

        # Extract `% @TYPST-PASSTHROUGH` blocks before caching/translation; they
        # carry raw Typst that no engine should touch. The sentinel survives the
        # whole pipeline and is spliced back on every return path below.
        # The untouched source is kept for the drop detector: list fragments
        # and raw blocks are removed from `content` as it is translated, and a
        # `{\small ...}` written inside a list item must warn just like one in
        # prose.
        source_text = content
        _refuse_unresolved_single_file_graphics(source_text)
        leading_blocks = _leading_passthrough_indices(content)
        content, blocks = _extract_passthrough(content)
        user_blocks = len(blocks)
        content = _boxed_rule_figures(content, blocks)
        figures = blocks[user_blocks:]
        content, table_newline_restore = _protect_table_newlines(content)
        _validate_table_row_spacing(content)
        content, mathbb_restore = _protect_latex_mathbb(content)
        content, table_descriptors = _normalize_table_environments(content)
        from .typst_lists import extract_latex_lists, translate_fragments
        content, list_fragments = extract_latex_lists(content)
        # Lists are isolated before standalone raw blocks so code fences or
        # verbatim environments nested in a list are translated as part of
        # that list by Pandoc instead of being rejected as non-standalone.
        content, raw_blocks = _extract_raw(content, latex=True)
        _check_demo_subset(content, latex=True)
        # A block environment inside a heading argument has no faithful
        # delivery: refuse before the engines can pick a mangled one.
        refusal = _heading_environment_refusal(content)
        if refusal:
            raise ConversionError(refusal)
        cache_key = ("l2t:" + content + _list_cache_suffix(list_fragments)
                     + _table_projection_cache_suffix(table_descriptors))

        # Check cache
        cached = self._cache.get(cache_key)
        if cached is not None:
            self.stats["cache_hits"] += 1
            typst, engine = cached
            typst = translate_fragments(typst, list_fragments, PANDOC_BIN, "latex", "typst")
            typst = _patch_table_layout(typst, table_descriptors)
            # Always run the delivery post-pass: even when nothing was
            # preserved, the engine's own template preamble still has to go.
            typst = _restore_generated_references(typst, content, figures)
            typst = _deliver_passthrough(typst, blocks, leading_blocks)
            typst = _restore_raw(typst, raw_blocks)
            typst = _restore_numbered_equation_blocks(typst, content)
            typst = _restore_aligned_equation_blocks(typst, content)
            typst = _restore_latex_mathbb(typst, mathbb_restore)
            typst = _restore_table_newlines(typst, table_newline_restore)
            if not typst.strip():
                return TranslationResult.fail(["Translation produced no document content"])
            compiles = check_candidate(typst)
            self.stats["compile_success" if compiles else "compile_failure"] += 1
            dropped = styles_dropped(source_text, typst) if compiles else []
            warnings = (["Output does not compile with typst"] if not compiles
                        else [_style_warning(dropped)] if dropped else [])
            return TranslationResult.ok(
                typst,
                method=f"pipeline:{engine}",
                warnings=warnings,
                engine=engine, cached=True, compiles=compiles, passthrough=len(blocks),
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
        # First engine that compiles but leaks LaTeX commands, kept separate so
        # a later engine whose output is *clean* wins over it: a leaking output
        # compiles precisely because Typst renders `\textbfB` as literal text,
        # which is the silent corruption class task-5 refuses to ship.  When no
        # engine is clean the leaking one still delivers -- all the author's
        # content is present and the leak is visible -- instead of refusing a
        # whole paper over one heading; the warning and the `latex-leak`
        # invariant keep that from being silent.
        best_leaky: tuple[str, str, str, list[str]] | None = None
        anchor_errors: list[str] = []

        for engine_name, engine_fn in engines:
            try:
                typst_output = engine_fn()
            except Exception:
                typst_output = ""

            if not typst_output:
                continue

            # Apply post-processing to fix common translation artifacts
            typst_output = _post_process_typst(typst_output, content)
            typst_output = _join_empty_starred_headings(typst_output, content)
            if r"\begin{itemize}" in content:
                typst_output = re.sub(r"(?m)^[ \t]*-[ \t]+", "- ", typst_output)

            # Tylax emits an empty Typst heading for starred LaTeX headings
            # (``= \nTitle``). It compiles, but moves the title into body text.
            # Give the next engine a chance to preserve the heading structure.
            lines = typst_output.splitlines()
            fenced = _fence_mask(typst_output)
            if any(not fenced[i] and re.fullmatch(r"=+\s*", line)
                   for i, line in enumerate(lines)):
                continue

            # Validate exactly what will be delivered, including preserved code.
            translated_lists = translate_fragments(
                typst_output, list_fragments, PANDOC_BIN, "latex", "typst"
            )
            try:
                translated_lists = _patch_table_layout(
                    translated_lists, table_descriptors
                )
                translated_lists = _restore_generated_references(translated_lists, content, figures)
                spliced = _deliver_passthrough(translated_lists, blocks, leading_blocks)
                delivered = _restore_raw(spliced, raw_blocks)
                delivered = _restore_numbered_equation_blocks(delivered, content)
                delivered = _restore_aligned_equation_blocks(delivered, content)
                delivered = _restore_latex_mathbb(delivered, mathbb_restore)
                delivered = _restore_table_newlines(delivered, table_newline_restore)
            except ConversionError as exc:
                anchor_errors.append(f"{engine_name}: {exc}")
                continue
            if not delivered.strip():
                anchor_errors.append(f"{engine_name}: translation produced no document content")
                continue
            if check_candidate(delivered):
                # Judge leaks on what the *engines* produced, before verbatim
                # raw blocks are restored: a LaTeX snippet inside a verbatim
                # block is the author's data, not an untranslated command, and
                # flagging it would demote every engine of such a document.
                leaks = latex_leaks(spliced)
                if not leaks:
                    if self.verbose:
                        print(f"  [pipeline] {filepath or 'input'}: {engine_name} COMPILES")
                    self._cache.put(cache_key, typst_output, engine_name)
                    self.stats[f"{engine_name}_wins"] += 1
                    self.stats["compile_success"] += 1
                    dropped = styles_dropped(source_text, delivered)
                    return TranslationResult.ok(
                        delivered,
                        warnings=[_style_warning(dropped)] if dropped else [],
                        method=f"pipeline:{engine_name}",
                        engine=engine_name,
                        preprocess_fixes=pre_result.fix_count,
                        compiles=True,
                        passthrough=len(blocks),
                        list_fragments=len(list_fragments),
                    )
                if best_leaky is None:
                    # Do not cache yet: a clean engine later in the order would
                    # overwrite it anyway, and caching the leak first would let
                    # a cache hit skip that better engine on the next delivery.
                    best_leaky = (delivered, typst_output, engine_name, leaks)
                continue
            if best_result is None:
                best_result = typst_output
                best_engine = engine_name

        # No engine produced clean compilable output.  Prefer a compiling
        # artifact that leaks over a non-compiling one: the leak is visible
        # text in the student's file, while a non-compiling artifact is
        # refused by the harness outright.
        if best_leaky is not None:
            _, _, _, leaks = best_leaky
            self.stats["all_failed"] += 1
            return TranslationResult.fail([
                "No converter produced a safe Typst artifact. Untranslated LaTeX "
                "commands remain (even though the candidate compiles): "
                + ", ".join(leaks)
                + ". Add an explicit pass-through block for target-native syntax "
                "or simplify the unsupported LaTeX construct, then preview again."
            ])

        if best_result is not None:
            self.stats["compile_failure"] += 1
            if self.verbose:
                print(f"  [pipeline] {filepath or 'input'}: {best_engine} (no compile)")
            self.stats["all_failed"] += 1
            return TranslationResult.fail([
                f"No converter produced compilable Typst output (best candidate: {best_engine}). "
                "Nothing was delivered. Simplify the unsupported construct or add it through "
                "an explicit Typst pass-through block, then preview again."
            ])

        # Never report untranslated LaTeX as a successful Typst delivery.
        self.stats["all_failed"] += 1
        return TranslationResult.fail(anchor_errors or ["All translation engines failed"])

    def new_to_old(self, content: str, filepath: str = "") -> TranslationResult:
        """Typst → LaTeX. Use Tylax reverse direction.

        Symmetric with ``old_to_new``: a Typst-only construct (e.g. ``#show``)
        written between ``// @TYPST-PASSTHROUGH`` markers is extracted before
        translation and re-inserted as a LaTeX comment block after, so the layer
        preserves it verbatim instead of silently dropping it.
        """
        content, blocks = _extract_passthrough_typst(content)
        from .typst_lists import extract_typst_lists, translate_fragments
        content, list_fragments = extract_typst_lists(content)
        # A fenced code block nested in a list belongs to the Pandoc list
        # fragment; only raw blocks outside lists use Rosetta's verbatim path.
        content, raw_blocks = _extract_raw(content, latex=False)
        _check_demo_subset(content, latex=False)
        cache_key = "t2l:" + content + _list_cache_suffix(list_fragments)

        # Cache check (keyed on the extracted content)
        cached = self._cache.get(cache_key)
        if cached is not None:
            latex, engine = cached
            latex = _collapse_latex_heading_argument_leading_space(latex)
            latex = translate_fragments(latex, list_fragments, PANDOC_BIN, "typst", "latex")
            if blocks:
                latex = _splice_passthrough_to_latex(latex, blocks)
            latex = _restore_raw(latex, raw_blocks)
            return TranslationResult.ok(latex, method="pipeline:cached",
                                        engine=engine, cached=True, passthrough=len(blocks))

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
                    output = _collapse_latex_heading_argument_leading_space(output)
                    output = _restore_tilde_relations(content, output)
                    output = _restore_pmod_notation(content, output)
                    output = _restore_default_matrix_delimiters(content, output)
                    self._cache.put(cache_key, output, "tylax_reverse")
                    output = translate_fragments(output, list_fragments, PANDOC_BIN, "typst", "latex")
                    if blocks:
                        output = _splice_passthrough_to_latex(output, blocks)
                    output = _restore_raw(output, raw_blocks)
                    return TranslationResult.ok(output, method="pipeline:tylax_reverse",
                                                engine="tylax_reverse", passthrough=len(blocks),
                                                list_fragments=len(list_fragments))
            except ConversionError:
                raise
            except Exception:
                pass

        # Fallback: TypstAdapter reverse
        try:
            from .typst import TypstAdapter
            adapter = TypstAdapter()
            result = adapter.new_to_old(content)
            if result.success:
                output = _ensure_latex_skeleton(result.content)
                output = _collapse_latex_heading_argument_leading_space(output)
                self._cache.put(cache_key, output, "regex_reverse")
                output = translate_fragments(output, list_fragments, PANDOC_BIN, "typst", "latex")
                if blocks:
                    output = _splice_passthrough_to_latex(output, blocks)
                output = _restore_raw(output, raw_blocks)
                return TranslationResult.ok(output, method="regex_reverse",
                                                engine="regex_reverse", passthrough=len(blocks),
                                                list_fragments=len(list_fragments))
        except ConversionError:
            raise
        except Exception:
            pass

        return TranslationResult.fail(["Reverse translation failed"])

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def mark_unrepresentable(
        self,
        content: str,
        *,
        directive_names: set[str] | None = None,
    ) -> tuple[str, list[str]]:
        """Mark Typst-only directives so the projection cannot drop them.

        ``#set``, ``#show``, ``#let``, ``#import`` and friends are Typst code
        with no LaTeX counterpart. The LaTeX engines silently omit them, so an
        unguarded projection edits the author's document: the directive is
        simply gone from the delivered Typst, and nothing in either view says
        so.

        Wrapping each complete directive in ``// @TYPST-PASSTHROUGH`` makes the loss
        mode impossible. ``new_to_old`` turns the block into
        ``% @TYPST-PASSTHROUGH`` comments, and ``old_to_new`` recognizes that
        same form and restores the original Typst verbatim, so the directive
        survives a project/deliver round trip unchanged.

        Only a *line-initial* directive is marked. Typst code embedded in prose
        (``The value is #calc``) is left alone, because marking it would need
        the engines' own tokenizer to find the end of the expression, and a
        wrong guess would move the author's text into a comment.

        An already-marked block is left untouched, so this is idempotent.
        """
        lines = content.splitlines()
        mask = mask_typst_noncode(content)
        active = "".join(
            char if char in "\r\n" or not mask[index] else " "
            for index, char in enumerate(content)
        )
        active_lines = active.splitlines()
        custom_names = sorted(typst_let_names(content))
        custom_call = None
        custom_call_at_start = None
        if custom_names:
            names = "|".join(map(re.escape, custom_names))
            custom_call = re.compile(
                r"(?<![A-Za-z0-9_-])#(?P<name>" + names
                + r")\b(?=\s*(?:\[|\())"
            )
            custom_call_at_start = re.compile(
                r"^[ \t]*#(?P<name>" + names + r")\b(?=\s*(?:\[|\())"
            )
        directive_matcher = _TYPST_ONLY_DIRECTIVE
        if directive_names is not None:
            names = "|".join(map(re.escape, sorted(directive_names)))
            directive_matcher = re.compile(r"^\s*#(?:" + names + r")\b")
        out: list[str] = []
        preserved: list[str] = []
        i = 0
        n = len(lines)
        while i < n:
            line = lines[i]
            fence = re.fullmatch(r"(`{3,})([\w-]*)\s*", line)
            if fence:
                end = i + 1
                while end < n and lines[end] != fence[1]:
                    end += 1
                if end == n:
                    raise ConversionError("unterminated raw block")
                out.extend(lines[i:end + 1])
                i = end + 1
                continue
            if _PT_START_TYP.match(line):
                # Copy an existing marked block through unchanged.
                out.append(line)
                i += 1
                while i < n:
                    out.append(lines[i])
                    if _PT_END_TYP.match(lines[i]):
                        i += 1
                        break
                    i += 1
                continue
            if re.fullmatch(r"[ \t]*#block\[[ \t]*", line):
                next_nonblank = i + 1
                while next_nonblank < n and not lines[next_nonblank].strip():
                    next_nonblank += 1
                if next_nonblank < n and re.match(r"[ \t]*#set\s+enum\s*\(", lines[next_nonblank]):
                    from .typst_lists import _generated_enum_block
                    end = _directive_end(lines, i)
                    if _generated_enum_block(lines, i, end):
                        # This set rule scopes the generated ordered list; keep
                        # it with the list fragment so Pandoc can translate the
                        # numbering into the familiar LaTeX list.
                        out.extend(lines[i:end])
                        i = end
                        continue
            active_line = active_lines[i] if i < len(active_lines) else line
            if custom_call_at_start and custom_call_at_start.match(active_line):
                end = _directive_end(lines, i)
                block = "\n".join(lines[i:end])
                preserved.append(block)
                out.append(_TYPST_MARK_START)
                out.extend(lines[i:end])
                out.append(_TYPST_MARK_END)
                i = end
                continue
            if directive_matcher.match(line):
                end = _directive_end(lines, i)
                preserved.append("\n".join(lines[i:end]))
                out.append(_TYPST_MARK_START)
                out.extend(lines[i:end])
                out.append(_TYPST_MARK_END)
                i = end
                continue
            if custom_call:
                call = custom_call.search(active_line)
                if call:
                    raise ConversionError(
                        f"inline call to document-defined Typst function "
                        f"{call.group('name')!r} cannot be projected safely; put "
                        "the call on its own line or wrap it in an explicit "
                        "Typst pass-through block"
                    )
            out.append(line)
            i += 1
        if not preserved:
            return content, []
        return "\n".join(out), preserved

    def validate_new(self, content: str) -> bool:
        return _typst_compiles(content)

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
