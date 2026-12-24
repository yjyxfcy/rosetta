"""task-5 formatting round-trip regression tests (LaTeX / Typst pair).

Every case runs the real converters (Tylax, Pandoc, typst), so the whole module
skips when they are not configured.  A skip is honest; a pass through the regex
fallback, which renders none of this, is not.  `main()` returns 77 -- the
autotools SKIP code the acceptance runner treats as "nothing to check here" --
when the binaries are missing, mirroring tests/test_typst_invariants.py.

For each construct the test pins the four properties task-5 defines as
correctness, per spelling and per document position:

  (a) delivery renders the intended Typst markup, not the LaTeX command name;
  (b) the delivered artifact compiles with the real typst binary;
  (c) projecting it back shows the formatting as LaTeX (never as bare text);
  (d) deliver -> project -> deliver is byte-stable for the corrected artifact.

`violations()` from tests/invariants.py additionally guards the `latex-leak`
class: `= A \\textbfB C` used to compile and pass every gate while printing
"textbf" in the student's heading, so the invariant is asserted directly, and a
few cases cross-check the *rendered* glyphs against the intended markup (the
binary evidence that no literal command name survived).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from invariants import violations  # noqa: E402  (path set above)

from compat_layer.adapters.typst_pipeline import (  # noqa: E402
    TYLAX_BIN,
    TypstPipeline,
    _typst_compiles,
)

if os.environ.get("ROSETTA_TYPST"):
    TYPST_BIN = Path(os.environ["ROSETTA_TYPST"])
else:
    TYPST_BIN = Path(shutil.which("typst") or "typst")


def _converters_ready() -> bool:
    """The real typst, Tylax and Pandoc must all be present.

    Formatting is delivered by *engine preference*: the fix depends on Pandoc
    producing a clean heading where Tylax leaks, so a machine without Pandoc
    would test the fallback path rather than the behaviour under test.
    """
    from compat_layer.adapters.typst_pipeline import PANDOC_BIN

    if not (TYPST_BIN.exists() or shutil.which("typst")):
        return False
    if not _typst_compiles("= ready\n"):
        return False
    if not (TYLAX_BIN.exists() or shutil.which("t2l")):
        return False
    return bool(PANDOC_BIN.exists() or shutil.which("pandoc"))


def _document(body: str) -> str:
    return ("\\documentclass{article}\n\\begin{document}\n"
            + body + "\n\\end{document}\n")


def _glyph_count(typst: str) -> int | None:
    """Visible-glyph draws in the SVG `typst compile` produces for `typst`.

    A construct that leaks its LaTeX name -- `= A \\textbfB C` instead of
    `= A *B* C` -- still compiles, but it *prints* the extra word, and the
    glyph count is what shows that.  None when the file does not compile.
    """
    if not typst or not typst.strip():
        return None
    try:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "t.typ"
            src.write_text(typst, encoding="utf-8")
            out = Path(tmp) / "t.svg"
            r = subprocess.run(
                [str(TYPST_BIN), "compile", str(src), str(out)],
                capture_output=True, encoding="utf-8", errors="replace", timeout=60)
            if r.returncode != 0:
                return None
            return len(re.findall(r"<use\b", out.read_text(encoding="utf-8")))
    except Exception:
        return None


# name -> (latex body, intended Typst markup in the artifact, regex the
# projected LaTeX must match to prove the formatting is visible in the view)
CONSTRUCTS = {
    # --- prose -------------------------------------------------------------
    "textbf@prose": (r"A \textbf{B} C.", "*B*", r"\\textbf\{B\}"),
    "emph@prose": (r"an \emph{E} word.", "_E_", r"\\(?:emph|textit)\{E\}"),
    "textit@prose": (r"an \textit{i} word.", "_i_", r"\\(?:emph|textit)\{i\}"),
    "texttt@prose": (r"use \texttt{myfile.py} now.", "`myfile.py`", r"\\texttt\{myfile\.py\}"),
    "underline@prose": (r"an \underline{u} word.", "#underline[u]", r"\\underline\{u\}"),
    "uline@prose": (r"an \uline{u} word.", "#underline[u]", r"\\(?:underline|ul)\{u\}"),
    "textsc@prose": (r"a \textsc{Smallcaps} word.", "#smallcaps[Smallcaps]",
                     r"\\textsc\{Smallcaps\}"),
    "nested@prose": (r"\textbf{outer \emph{inner}} tail", "*outer _inner_*",
                     r"\\textbf\{outer \\\\?(?:emph|textit)\{inner\}\}"),
    "bf-brace-group@prose": (r"{\bfseries all bold now} rest", "*all bold now*",
                             r"\\textbf\{all bold now\}"),
    "it-shape-group@prose": (r"{\itshape italic words} rest", "_italic words_",
                             r"\\(?:emph|textit)\{italic words\}"),
    # The group closed with `\par` INSIDE the braces, how a document really
    # writes a scoped switch.  Before the alias recognised it, the in-brace
    # `\par` defeated the switch->command rewrite: `{\bfseries B\par}` in a
    # heading leaked `\par` AND `\textbfB`, and `{\sffamily S\par}` leaked
    # `\par`.  These pin that the `\par` is now dropped so the switch behaves
    # exactly like its brace-free spelling, in prose and in a heading alike.
    "bfseries-par@prose": (r"{\bfseries all bold\par} rest", "*all bold*",
                           r"\\textbf\{all bold\}"),
    "bfseries-par@section": (r"\section{A {\bfseries B\par} C}", "*B*",
                             r"\\section\{[^}]*\\textbf\{B\}"),
    "ttfamily-par@prose": (r"{\ttfamily typed\par} rest", "`typed`",
                           r"\\texttt\{typed\}"),
    # --- sectioning: the highest-value class (a template puts bold here) ----
    "textbf@section": (r"\section{A \textbf{B} C}", "*B*", r"\\section\{[^}]*\\textbf\{B\}"),
    "emph@section": (r"\section{A \emph{B} C}", "_B_", r"\\section\{[^}]*\\(?:emph|textit)\{B\}"),
    "texttt@section": (r"\section{A \texttt{code} C}", "`code`", r"\\section\{[^}]*\\texttt\{code\}"),
    "underline@section": (r"\section{A \underline{u} C}", "#underline[u]",
                          r"\\section\{[^}]*\\underline\{u\}"),
    "uline@section": (r"\section{A \uline{u} C}", "#underline[u]",
                      r"\\section\{[^}]*\\(?:underline|ul)\{u\}"),
    "textsc@section": (r"\section{A \textsc{Sc} C}", "#smallcaps[Sc]",
                       r"\\section\{[^}]*\\textsc\{Sc\}"),
    "subsection@textbf": (r"\subsection{Q: \textbf{why}}", "*why*",
                          r"\\subsection\{[^}]*\\textbf\{why\}"),
    "two-marks@section": (r"\section{A \textbf{B} C \textit{D} E}", "*B*",
                          r"\\section\{[^}]*\\textbf\{B\}[^}]*\\(?:emph|textit)\{D\}"),
    "cjk@section-bold": ("\\section{第一章 \\textbf{重点} 内容}", "*重点*",
                         r"\\section\{[^}]*\\textbf\{重点\}"),
    "cjk@prose-underline": ("中文 \\uline{下划线} 结尾。", "#underline[下划线]",
                            r"\\(?:underline|ul)\{下划线\}"),
    "textbf@section-with-math": (r"\section{A \textbf{B} C} and $\frac{33}{2}$",
                                 "*B*", r"\\textbf\{B\}"),
    # --- list items --------------------------------------------------------
    "textbf@item": ("\\begin{itemize}\n\\item a \\textbf{bold} b\n\\end{itemize}",
                    "bold", r"\\textbf\{bold\}"),
    "emph@item": ("\\begin{itemize}\n\\item an \\emph{it} b\n\\end{itemize}",
                  "it", r"\\(?:emph|textit)\{it\}"),
    "uline@item": ("\\begin{itemize}\n\\item a \\uline{rule} b\n\\end{itemize}",
                   "rule", r"\\(?:underline|ul)\{rule\}"),
    # --- table cells -------------------------------------------------------
    "textbf@cell": ("\\begin{tabular}{cc}\n\\textbf{Important} & b \\\\\n\\end{tabular}",
                    "*Important*", r"\\textbf\{Important\}"),
    "uline@cell": ("\\begin{tabular}{cc}\n\\uline{u} & b \\\\\n\\end{tabular}",
                   "#underline[u]", r"\\(?:underline|ul)\{u\}"),
    # --- upright operator names inside maths -------------------------------
    "mathrm@prose": ("a $\\mathrm{rank}(A)$ b", '"rank"',
                     r"\\(?:mathrm|text|operatorname)\{rank\}"),
}

# Idempotence is pinned per construct: the table-cell rows reorder their
# `table.hline()` on a second delivery (a pre-existing Pandoc-table-writer
# drift, unrelated to formatting), so those assert (a)-(c) and the survival of
# the formatting rather than byte equality.
NON_IDEMPOTENT = {"textbf@cell", "uline@cell"}

# Constructs whose ONLY faithful Typst form (a `#text(size: ..)` /
# `#text(font: ..)` / `#align(center)` call) the layer cannot carry back through
# every context: Tylax escapes the call inside a list item and the reverse
# translation deletes its content.  Delivery preserves the text and warns by
# name -- what these tests pin is the *warning*, never a silently dropped style.
# The `{\sffamily S\par}` and `{\centering C\par}` rows are the two that were
# silently dropping before the alias learned the in-brace `\par`; they must stay
# loud, and `{\sffamily S}` without `\par` is pinned alongside so a future change
# to the font-family branch cannot re-silent either spelling.
WARN_ONLY = {
    "small": ("{\\small Small text\\par}", "small"),
    "Large": ("{\\Large Big text\\par}", "Large"),
    "fontsize": ("{\\fontsize{12}{14}\\selectfont Sized text\\par}", "fontsize"),
    "textsf": ("a \\textsf{sans} word", "textsf"),
    "sffamily": ("{\\sffamily Sans text}", "sffamily"),
    "sffamily-par": ("{\\sffamily Sans text\\par}", "sffamily"),
    # Centering in a LIST ITEM is the one position that still warns: the list
    # path re-emits the item body through Pandoc, which turns the centered block
    # into a plain `#block[..]` and loses the alignment on projection. In prose
    # centering is supported (see CenteringTests), so it is not listed here.
    "centering-item": ("\\begin{itemize}\n\\item {\\centering Mid}\n\\end{itemize}",
                       "centering"),
}


@unittest.skipUnless(_converters_ready(), "needs configured Typst, Tylax and Pandoc")
class FormattingDeliveryTests(unittest.TestCase):
    """(a)+(b)+(c): the delivered artifact means what the LaTeX said."""

    @classmethod
    def setUpClass(cls):
        cls.pair = TypstPipeline(verbose=False)

    def test_formatting_survives_delivery(self):
        for name, (body, markup, view_pattern) in CONSTRUCTS.items():
            with self.subTest(construct=name):
                latex = _document(body)
                result = self.pair.old_to_new(latex)
                self.assertTrue(result.success, " ".join(result.errors))
                artifact = result.content
                # (b) the real compiler accepts what we ship
                self.assertTrue(_typst_compiles(artifact),
                                "delivered artifact does not compile:\n" + artifact)
                self.assertFalse(
                    result.metadata.get("compiles") is False,
                    "harness says the artifact does not compile:\n" + artifact)
                # (a) the formatting is Typst markup, not the command name
                self.assertIn(markup, artifact)
                # ...and no LaTeX command leaked into the heading
                self.assertEqual(
                    violations(body, artifact), [],
                    f"{name} leaked into the artifact:\n{artifact}")
                # (c) the view still shows the formatting as LaTeX
                projected = self.pair.new_to_old(artifact)
                self.assertTrue(projected.success, " ".join(projected.errors))
                self.assertRegex(
                    projected.content, view_pattern,
                    f"{name}: projection lost the formatting:\n{projected.content}")

    def test_rendered_text_has_no_leaked_command_name(self):
        # The oracle "compiles" cannot give: `= A \textbfB C` compiles and
        # prints the word "textbf".  Rendering the artifact and the intended
        # markup to SVG and comparing visible-glyph draws proves the leak is
        # gone -- styling changes a glyph's shape, never its count.
        cases = {
            "textbf@section": (r"\section{A \textbf{B} C}", "= A *B* C"),
            "emph@section": (r"\section{A \emph{B} C}", "= A _B_ C"),
            "texttt@section": (r"\section{A \texttt{code} C}", "= A `code` C"),
            "textsc@section": (r"\section{A \textsc{Sc} C}", "= A #smallcaps[Sc] C"),
            "cjk@section-bold": ("\\section{第一章 \\textbf{重点} 内容}", "= 第一章 *重点* 内容"),
            "textbf@prose": (r"A \textbf{B} C.", "A *B* C."),
            # The in-brace `\par` spelling, in the position where it used to
            # leak both the paragraph break and the command name.
            "bfseries-par@section": (r"\section{A {\bfseries B\par} C}",
                                     "= A *B* C"),
            "sffamily-par@section": (r"\section{A {\sffamily S\par} C}",
                                     "= A S C"),
        }
        for name, (body, intended) in cases.items():
            with self.subTest(construct=name):
                artifact = self.pair.old_to_new(_document(body)).content
                shipped = _glyph_count(artifact)
                wanted = _glyph_count(intended)
                self.assertIsNotNone(shipped, f"{name} does not render:\n{artifact}")
                self.assertEqual(
                    shipped, wanted,
                    f"{name} renders a different number of glyphs than the "
                    f"intended markup (a leaked command name prints extra "
                    f"text):\nartifact={artifact!r}\nintended={intended!r}")


@unittest.skipUnless(_converters_ready(), "needs configured Typst, Tylax and Pandoc")
class FormattingRoundTripTests(unittest.TestCase):
    """(d): an unchanged round trip is byte-stable, in both directions."""

    @classmethod
    def setUpClass(cls):
        cls.pair = TypstPipeline(verbose=False)

    def test_deliver_project_deliver_is_stable(self):
        for name, (body, _markup, _pattern) in CONSTRUCTS.items():
            if name in NON_IDEMPOTENT:
                continue
            with self.subTest(construct=name):
                first = self.pair.old_to_new(_document(body))
                self.assertTrue(first.success, " ".join(first.errors))
                view = self.pair.new_to_old(first.content).content
                second = self.pair.old_to_new(view)
                self.assertTrue(second.success, " ".join(second.errors))
                self.assertEqual(
                    second.content, first.content,
                    f"{name}: second delivery drifted\nfirst ={first.content!r}"
                    f"\nsecond={second.content!r}")

    def test_correct_artifact_projects_and_redelivers_unchanged(self):
        # The reverse direction first: a Typst artifact a student would have
        # after the fix must project to LaTeX that shows the formatting, and
        # that LaTeX must deliver back to the very same artifact.
        correct = {
            "star heading": "= A *B* C\n\nBody text.\n",
            "underscore heading": "= A _B_ C\n\nBody text.\n",
            "code heading": "= A `code` C\n\nBody text.\n",
            "smallcaps heading": "= A #smallcaps[Sc] C\n\nBody text.\n",
            "bold prose": "A *B* C.\n",
        }
        for name, typst in correct.items():
            with self.subTest(artifact=name):
                view = self.pair.new_to_old(typst)
                self.assertTrue(view.success, " ".join(view.errors))
                again = self.pair.old_to_new(view.content)
                self.assertTrue(again.success, " ".join(again.errors))
                self.assertEqual(
                    again.content.strip(), typst.strip(),
                    f"{name}: re-delivery did not reproduce the artifact")


@unittest.skipUnless(_converters_ready(), "needs configured Typst, Tylax and Pandoc")
class RefusedConstructTests(unittest.TestCase):
    """What the layer cannot deliver faithfully is loud, never silent."""

    @classmethod
    def setUpClass(cls):
        cls.pair = TypstPipeline(verbose=False)

    def test_environment_in_heading_is_refused(self):
        # No engine renders an environment inside a heading argument: Tylax
        # turns `\begin{center}` into the literal words "centerXcenter" and
        # the Pandoc AST writer breaks the line.  Refuse, naming the reason.
        from compat_layer.adapters.typst_pipeline import ConversionError

        for heading in ("section", "subsection", "chapter"):
            with self.subTest(command=heading):
                latex = _document(
                    f"\\{heading}{{A \\begin{{center}}X\\end{{center}} C}}")
                with self.assertRaises(ConversionError) as caught:
                    self.pair.old_to_new(latex)
                message = str(caught.exception)
                self.assertIn("center", message)
                self.assertIn(heading, message)

    def test_unrenderable_style_drops_warn_by_name(self):
        # `{\small X}`, `\fontsize`, `\textsf`, `{\sffamily X}`,
        # `{\centering X}`: the text survives at the default style because no
        # engine renders these and no Typst form round-trips through every
        # context.  Delivery must say which style was lost, and name the
        # property it lost, rather than let it pass as a clean success.
        for name, (body, command) in WARN_ONLY.items():
            with self.subTest(construct=name):
                result = self.pair.old_to_new(_document(body))
                self.assertTrue(result.success, " ".join(result.errors))
                self.assertTrue(_typst_compiles(result.content),
                                f"{name} does not compile:\n{result.content}")
                self.assertTrue(
                    result.warnings,
                    f"{name} silently dropped its formatting: {result.content!r}")
                warning = " ".join(result.warnings)
                self.assertIn("Formatting dropped", warning)
                self.assertIn(command, warning)
                # The advice must point at the construct that actually fixes
                # THIS family, not a generic one: a dropped `\centering` is an
                # alignment, and telling the student to write `#text(size: ..)`
                # sends them to the wrong correction.
                expected_fix = {"size": "#text(size", "font": 'font: "sans-serif"',
                                "alignment": "#align(center"}
                family = {"small": "size", "Large": "size", "fontsize": "size",
                          "textsf": "font", "sffamily": "font",
                          "sffamily-par": "font",
                          "centering-item": "alignment"}[name]
                self.assertIn(expected_fix[family], warning)

    def test_clean_delivery_carries_no_style_warning(self):
        # The warning has to stay credible: an ordinary document, and a figure
        # whose `\centering` is boilerplate, must not cry wolf.
        for name, body in (
                ("plain", "Some text with no styling at all."),
                ("figure", "\\begin{figure}\n\\centering\n\\caption{Cap}\n\\end{figure}"),
                ("bold", r"A \textbf{bold} word."),
        ):
            with self.subTest(document=name):
                result = self.pair.old_to_new(_document(body))
                self.assertTrue(result.success, " ".join(result.errors))
                self.assertEqual(
                    [w for w in result.warnings if "dropped" in w], [],
                    f"{name} warned about formatting it did deliver: "
                    f"{result.warnings}")


@unittest.skipUnless(_converters_ready(), "needs configured Typst, Tylax and Pandoc")
class RawBlockInteractionTests(unittest.TestCase):
    """A preserved raw block must not push a heading into a worse engine."""

    @classmethod
    def setUpClass(cls):
        cls.pair = TypstPipeline(verbose=False)

    def test_heading_formatting_plus_verbatim_is_not_mis_nested(self):
        # Regression (found by the lead).  A heading carrying formatting,
        # followed by a `\begin{verbatim}` block, used to fall through the
        # engine loop to the regex backend: the preserved-block sentinel is
        # isolated by `_extract_raw`, and when Pandoc's clean output is
        # discarded the loop reaches the regex engine, whose heading handling
        # mis-nests the bold across the paragraph break and ships
        # `= A *B\nC*`.  That compiles and leaves no backslash, so neither the
        # leak gate nor the compile check sees it -- it renders an extra
        # visible glyph and bolds the wrong range.  The clean engine renders
        # `= A *B* C`; pin that it wins and that the mis-nested form never
        # reaches the artifact.
        body = ("\\section{A \\textbf{B} C}\n"
                "\\begin{verbatim}\ncode line\n\\end{verbatim}\nBody")
        result = self.pair.old_to_new(_document(body))
        self.assertTrue(result.success, " ".join(result.errors))
        artifact = result.content
        self.assertTrue(_typst_compiles(artifact), "does not compile:\n" + artifact)
        # The regex engine that mis-nests must not be what got delivered.
        self.assertNotEqual(result.metadata.get("engine"), "regex",
                            "fell through to the mis-nesting regex engine:\n"
                            + artifact)
        # The heading is intact on one line, emphasis balanced...
        self.assertIn("= A *B* C", artifact)
        self.assertNotIn("*B\ncode line", artifact)
        # The mis-nested shape was `= A *B<newline>C*`: the closing marker
        # landing after the next word.  Written as a regex so it catches both
        # a real newline and the two-character escape, whichever form the
        # artifact happens to take.
        self.assertNotRegex(artifact, r"\*B(\\n|\n)[^*]*\*")
        # ...and the verbatim block is still delivered whole.
        self.assertIn("code line", artifact)
        # Render equality at the heading itself: it must show exactly the
        # glyphs of the intended title, not the extra character the mis-nested
        # form prints.
        heading_line = next(line for line in artifact.splitlines()
                            if line.startswith("="))
        self.assertEqual(_glyph_count(heading_line), _glyph_count("= A *B* C"),
                         f"heading renders wrong:\n{artifact}")


@unittest.skipUnless(_converters_ready(), "needs configured Typst, Tylax and Pandoc")
class CenteringTests(unittest.TestCase):
    """`{\\centering X}` must CENTER the text, not merely carry a markup token.

    The switch used to be dropped with a warning. It is now re-expressed as the
    `center` environment, which both engines translate to `#align(center)[..]`
    and which projects back to `center`. Asserting the token is present would
    pass even if the alignment did nothing, so the decisive check compares the
    rendered position against a left-aligned rendering of the same words.
    """

    @classmethod
    def setUpClass(cls):
        cls.pair = TypstPipeline(verbose=False)

    @staticmethod
    def _first_glyph_x(typst: str) -> float | None:
        """Absolute x of the leftmost drawn glyph.

        Typst positions runs with ancestor `<g transform="translate(...)">`, so
        the `x` on `<use>` is LOCAL; the ancestor offsets have to be accumulated
        or every run looks like it starts at the same place.
        """
        import re
        from xml.etree import ElementTree as ET

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "c.typ"
            src.write_text(typst, encoding="utf-8")
            out = Path(tmp) / "c.svg"
            proc = subprocess.run([str(TYPST_BIN), "compile", str(src), str(out)],
                                  capture_output=True, encoding="utf-8",
                                  errors="replace", timeout=60)
            if proc.returncode != 0:
                return None
            root = ET.parse(out).getroot()
        xs: list[float] = []

        def walk(node, offset):
            shift = offset
            transform = node.get("transform") or ""
            for match in re.finditer(r"translate\(\s*([-0-9.]+)", transform):
                shift += float(match.group(1))
            for match in re.finditer(r"matrix\(([^)]+)\)", transform):
                values = [float(v) for v in re.split(r"[ ,]+", match.group(1).strip())]
                if len(values) == 6:
                    shift += values[4]
            if node.tag.split("}")[-1] == "use":
                xs.append(shift + float(node.get("x", 0) or 0))
            for child in node:
                walk(child, shift)

        walk(root, 0.0)
        return min(xs) if xs else None

    def test_centering_group_actually_centers_and_round_trips(self):
        for label, body in (
            ("plain", "{\\centering Centered text}"),
            ("par", "{\\centering Centered text\\par}"),
            ("surrounded", "Before.\n\n{\\centering Centered text}\n\nAfter."),
            ("cjk", "{\\centering 居中文字}"),
        ):
            with self.subTest(form=label):
                result = self.pair.old_to_new(_document(body))
                self.assertTrue(result.success, " ".join(result.errors))
                artifact = result.content
                self.assertIn("#align(center)", artifact)
                self.assertTrue(_typst_compiles(artifact), artifact)
                # No style warning: the alignment is carried, not dropped.
                self.assertFalse(
                    any("Formatting dropped" in str(w) for w in result.warnings),
                    f"centering still warns: {result.warnings}")
                # The alignment must move the text, not just appear in the source.
                # Measure the centered BLOCK alone: the surrounding paragraphs are
                # correctly flush left, and including them would mask the shift.
                words = "居中文字" if label == "cjk" else "Centered text"
                start = artifact.index("#align(center)[") + len("#align(center)")
                depth, end = 0, start
                for index in range(start, len(artifact)):
                    if artifact[index] == "[":
                        depth += 1
                    elif artifact[index] == "]":
                        depth -= 1
                        if depth == 0:
                            end = index + 1
                            break
                centered_block = artifact[artifact.index("#align(center)"):end]
                centered_x = self._first_glyph_x(centered_block)
                left_x = self._first_glyph_x(words)
                self.assertIsNotNone(centered_x, artifact)
                self.assertIsNotNone(left_x)
                self.assertGreater(centered_x, left_x + 20,
                                   f"text is not centered (x={centered_x} vs "
                                   f"left={left_x}):\n{artifact}")
                # And the round trip must reach a fixed point.
                view = self.pair.new_to_old(artifact)
                self.assertTrue(view.success, " ".join(view.errors))
                again = self.pair.old_to_new(view.content)
                self.assertTrue(again.success, " ".join(again.errors))
                self.assertEqual(again.content.strip(), artifact.strip(),
                                 "centering drifts on re-delivery")

    def test_center_environment_keeps_working(self):
        result = self.pair.old_to_new(_document("\\begin{center}\nMid\n\\end{center}"))
        self.assertTrue(result.success, " ".join(result.errors))
        self.assertIn("#align(center)", result.content)
        self.assertTrue(_typst_compiles(result.content))

    def test_other_alignment_switches_are_not_silently_rewritten(self):
        # raggedright/raggedleft have no faithful target either; they must not be
        # turned into a centering they do not mean.
        for switch in ("raggedright", "raggedleft"):
            with self.subTest(switch=switch):
                result = self.pair.old_to_new(_document("{\\" + switch + " Text}"))
                self.assertTrue(result.success, " ".join(result.errors))
                self.assertNotIn("#align(center)", result.content)

    def test_environment_in_a_one_line_argument_is_refused_in_every_spelling(self):
        r"""The refusal must not depend on how the argument is laid out.

        `\section{A \begin{center}X\end{center} C}` was refused, but the same
        construct written across lines slipped past the line-bounded scan and
        delivered `= A\par center\par X\par center\par C` -- 27 rendered glyphs
        where the heading should draw 3. `\caption{...}` was not scanned at all
        and delivered `caption: [A centerXcenter]`. Both are the silent
        corruption the refusal exists to prevent.
        """
        cases = {
            "section one line": "\\section{A \\begin{center}X\\end{center} C}",
            "section multi line": "\\section{A\n\\begin{center}\nX\n\\end{center}\nC}",
            "subsection multi line": "\\subsection{Q\n\\begin{center}X\\end{center}}",
            "caption": "\\begin{figure}\n\\caption{A \\begin{center}X\\end{center}}\n\\end{figure}",
        }
        for label, body in cases.items():
            with self.subTest(form=label):
                with self.assertRaises(ValueError) as caught:
                    self.pair.old_to_new(_document(body))
                self.assertIn("environment", str(caught.exception))

    def test_environment_outside_a_one_line_argument_still_delivers(self):
        # The widened scan must not refuse a document that merely HAS a center
        # environment, or an inline command that can carry one.
        for label, body in (
            ("standalone", "\\begin{center}\nMid\n\\end{center}"),
            ("after heading", "\\section{Title}\n\n\\begin{center}\nMid\n\\end{center}"),
            ("inside textbf", "\\textbf{A \\begin{center}X\\end{center} B}"),
        ):
            with self.subTest(form=label):
                result = self.pair.old_to_new(_document(body))
                self.assertTrue(result.success, " ".join(result.errors))
                self.assertIn("#align(center)", result.content)
                self.assertTrue(_typst_compiles(result.content), result.content)


def main(argv: list[str] | None = None) -> int:
    """Run the matrix, reporting "nothing to check" as 77.

    `unittest` alone cannot express that: a run where every test was skipped
    exits 0, which would report a clean formatting suite for a machine with no
    converters and therefore no evidence at all.
    """
    if not _converters_ready():
        print("SKIP: Typst/Tylax/Pandoc are not configured; these tests need "
              "the real backends and must not pass on the fallback path.")
        return 77
    program = unittest.main(module=__name__, argv=["test_typst_formatting"],
                            exit=False, verbosity=2)
    return 0 if program.result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
