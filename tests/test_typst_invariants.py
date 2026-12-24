"""Deliver a generated corpus and assert the pipeline invariants on each result.

This is the broad net the narrow regressions cannot be: it does not know which
construct will break next, so instead of one test per construct it states the
properties every delivery must satisfy and runs a combinatorial corpus:

    every math atom  x  every document position

A failure names the atom, the position and the broken invariant, so a new defect
is classified the moment it appears instead of after someone notices a wrong
answer.

These cases run the real converters, so they are skipped when Tylax or Typst is
not configured -- a skip is honest, a silent pass through the regex fallback is
not.
"""

from __future__ import annotations

import itertools
import os
import re
import shutil
import sys
import unittest

from compat_layer.adapters.typst_pipeline import TYLAX_BIN, _typst_compiles
from rosetta_studio.core import available_pairs

# `tests/` is not a package; import the sibling module by path so the suite also
# runs from the repository root without installation.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from invariants import violations  # noqa: E402  (path set above)


def _converters_ready() -> bool:
    if os.environ.get("ROSETTA_TYPST") or shutil.which("typst"):
        if not _typst_compiles("= ready\n"):
            return False
    else:
        return False
    return TYLAX_BIN.exists() or bool(shutil.which("t2l"))


MATH_ATOMS = [
    r"x", r"x^2", r"x_{n+1}", r"\alpha", r"\pi",
    r"33", r"5.5", r"0.5", r"128",
    r"|x|", r"\frac{1}{2}", r"\frac{33}{2}", r"\sqrt{33}", r"\sqrt{x}",
    r"\overrightarrow{v}", r"\mathbf{u} \cdot \mathbf{v}",
    r"A \cap B", r"A \cup B", r"A \subseteq B",
    r"\sum_{i=1}^{n} i", r"\int_0^1 x\,dx", r"\lim_{x\to0} x",
    r"\mathbb{R}^n", r"f'(x)", r"\det(A - \lambda I)", r"\{1, 2, 3\}",
    r"\begin{pmatrix} 1 & 2 \\ 3 & 4 \end{pmatrix}",
    r"\begin{cases} 1 & x>0 \\ 0 & x\le 0 \end{cases}",
    r"a+b=c", r"E[X^2] - (E[X])^2",
    # Symbol families whose Typst names were wrong (\. section: "Repair the
    # rule tables"): each one made the artifact fail to compile.
    r"A \cap B", r"A \cup B", r"A \oplus B", r"A \otimes B",
    r"\bigcap_{i} A_i", r"\bigcup_{i} A_i",
    r"\langle x, y \rangle", r"a \ll b \gg c",
    r"A \cong B", r"A \simeq B", r"y \propto x",
    r"A \subseteq B", r"x \notin A", r"a \ge b", r"a \le b",
    # A sum or product glued to the preceding fraction (`1/nsum`).
    r"\frac{1}{n}\sum_{i=1}^{n} X_i",
    r"\frac{1}{n}\prod_{i=1}^{n} X_i",
    r"\frac{1}{\sqrt{2\pi}\,\sigma}",
    r"\mathrm{Var}(X)",
]

# Each position embeds the atom in maths, which is the contract the agent works
# under when editing the familiar view.
POSITIONS = [
    ("inline", lambda atom: f"${atom}$"),
    ("prose", lambda atom: f"设 ${atom}$，求值。"),
    ("display", lambda atom: f"\\[\n{atom}\n\\]"),
    ("section", lambda atom: f"\\section{{题}}\n\n${atom}$"),
    ("itemize", lambda atom: f"\\begin{{itemize}}\n\\item ${atom}$\n\\end{{itemize}}"),
    ("enumerate", lambda atom: f"\\begin{{enumerate}}\n\\item ${atom}$\n\\end{{enumerate}}"),
    ("doubled", lambda atom: f"${atom} + {atom}$"),
    ("sentence", lambda atom: f"由 ${atom}$ 可得结论。"),
]

DOCUMENTS = {
    "exam": (
        "\\section{第一题}\n"
        r"设 $A = \begin{pmatrix} 1 & 2 \\ 3 & 4 \end{pmatrix}$，求 $\det(A - \lambda I)$。"
        "\n\\[\n\\lambda_{1,2} = \\frac{5 \\pm \\sqrt{33}}{2}.\n\\]\n"
        "\\section{第二题}\n"
        r"证明 $|x| \le 1 \implies -1 \le x \le 1$。"
        r"集合 $S = \{1, 2, 3\}$，故 $|S| = 3$。" "\n"
        "\\begin{itemize}\n"
        "\\item 第一点 $x_{n+1} = x_n$\n"
        "\\item 第二点 $\\sqrt{123} \\approx 11.09$\n"
        "\\end{itemize}\n"
    ),
    "statistics": (
        "设 $X \\sim \\mathcal{N}(\\mu, \\sigma^2)$，密度为\n"
        "\\[\nf(x) = \\frac{1}{\\sqrt{2\\pi\\sigma^2}} "
        "e^{-\\frac{(x-\\mu)^2}{2\\sigma^2}}.\n\\]\n"
        "样本量 $n = 128$，均值 $\\mu$，方差 $\\sigma^2$。\n"
    ),
    "list_math": (
        "\\begin{itemize}\n"
        "\\item $A \\cap B$\n"
        "\\item $|A \\cup B| = |A| + |B| - |A \\cap B|$\n"
        "\\item $\\sqrt{33}$ 与 $\\frac{33}{2}$\n"
        "\\end{itemize}\n"
    ),
    "academic_paper": (
        "\\section{Introduction}\n"
        + "Traces show 17--46\\% of reasoning characters go to syntax restatement"
        + "\\cite{smith2024}. We address this in software, following"
        + " Bolzano--Weierstrass style arguments.\n"
        + "\n"
        + "The estimator is $\\bar{X} = \\frac{1}{n}\\sum_{i=1}^{n} X_i$, and we"
        + " require $|\\bar{X} - \\mu| \\le \\varepsilon$.\n"
        + "\n"
        + "\\begin{itemize}\n"
        + "\\item $A \\cap B$ and $|A \\cup B|$\n"
        + "\\item $\\sqrt{33}$, $\\frac{33}{2}$, $\\alpha \\cong \\beta$\n"
        + "\\end{itemize}\n"
    ),
    "chinese_heavy": (
        "\\section{线性代数作业}\n"
        "姓名：张三　　学号：2026001\n\n"
        "已知矩阵 $A$，其特征多项式为 $\\det(A-\\lambda I)=0$。\n"
        "由特征方程解得 $\\lambda_1 = \\frac{5+\\sqrt{33}}{2}$。\n"
    ),
}


def _document(body: str) -> str:
    return ("\\documentclass{article}\n\\begin{document}\n"
            + body + "\n\\end{document}\n")


# Formatting is the other half of a homework document, and its defects were all
# silent in the same way the maths ones were: the artifact compiled, so nothing
# complained, while a heading printed the literal word "textbf" or a size switch
# vanished.  The invariant here is deliberately weaker than "the style is
# rendered", because some styles have no faithful target: a delivery must either
# be clean, or SAY what it lost, or refuse.  Silence is the only failure.
FORMAT_ATOMS = [
    r"\textbf{B}",
    r"\emph{E}",
    r"\texttt{code}",
    r"\underline{u}",
    r"\uline{u}",
    r"\textsc{Sc}",
    r"\textsf{Sf}",
    r"{\bfseries B}",
    r"{\itshape I}",
    r"{\sffamily S}",
    r"{\ttfamily M}",
    r"{\small S}",
    r"{\Large L}",
    r"{\centering C}",
    r"{\fontsize{12}{14}\selectfont F}",
    # The group closed with `\par` INSIDE the braces, which is how a document
    # actually writes a size/face switch.  A group closed outside the braces
    # takes a different path through the engines, and that difference is where
    # a leaked `\par` hid.
    r"{\sffamily S\par}",
    r"{\ttfamily M\par}",
    r"{\bfseries B\par}",
    r"{\small S\par}",
    r"{\centering C\par}",
]

# A formatting atom is only interesting where a student actually puts it: in a
# title, in running text, in a list item, in a table cell.  `\par` closes a group
# the way a document really writes one, and it is what exposed the sffamily leak.
FORMAT_POSITIONS = [
    ("prose", lambda atom: f"前 {atom} 后。"),
    ("prose_par", lambda atom: f"{atom}\\par\n下一段。"),
    ("heading", lambda atom: f"\\section{{题 {atom} 尾}}\n\n正文。"),
    ("cjk_heading", lambda atom: f"\\section{{标题 {atom} 结束}}\n\n正文。"),
    ("itemize", lambda atom: f"\\begin{{itemize}}\n\\item 项 {atom} 尾\n\\end{{itemize}}"),
    ("cell", lambda atom: "\\begin{tabular}{ll}\na & " + atom + " \\\\\n\\end{tabular}"),
]


def _render_signature(typst_text: str) -> list[str] | None:
    """Glyph ids typst draws for `typst_text`, in document order.

    Glyph COUNT is not enough: a drawn "display" word and a drawn "\\int" are
    both a handful of draws. The ids say WHICH glyphs, so a formula that lost
    its parentheses cannot pass by drawing the same number of other things.
    """
    import subprocess
    import tempfile
    from pathlib import Path

    body = "\n".join(line for line in typst_text.splitlines()
                     if not line.startswith("#set"))
    if not body.strip():
        return None
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "s.typ"
        src.write_text(body, encoding="utf-8")
        out = Path(tmp) / "s.svg"
        proc = subprocess.run([os.environ["ROSETTA_TYPST"], "compile",
                               str(src), str(out)],
                              capture_output=True, encoding="utf-8",
                              errors="replace", timeout=120)
        if proc.returncode != 0:
            return None
        return re.findall(r'<use[^>]*href="#([^"]+)"',
                          out.read_text(encoding="utf-8"))


@unittest.skipUnless(_converters_ready(), "needs configured Tylax and Typst")
class PipelineInvariantTests(unittest.TestCase):
    """Every delivery must satisfy the invariants, wherever the atom sits."""

    @classmethod
    def setUpClass(cls):
        cls.pair = available_pairs()["LaTeX / Typst"]

    def _deliver(self, latex: str):
        result = self.pair.deliver(latex)
        self.assertTrue(result.success, " ".join(result.errors))
        return result

    def test_atoms_in_every_position(self):
        for (position, wrap), atom in itertools.product(POSITIONS, MATH_ATOMS):
            with self.subTest(position=position, atom=atom):
                latex = _document(wrap(atom))
                result = self._deliver(latex)
                self.assertFalse(
                    result.metadata.get("compiles") is False,
                    "delivered artifact does not compile:\n" + result.content,
                )
                self.assertEqual(
                    violations(latex, result.content),
                    [],
                    f"{position} / {atom} broke an invariant:\n{result.content}",
                )

    def test_documents(self):
        for name, body in DOCUMENTS.items():
            with self.subTest(document=name):
                latex = _document(body)
                result = self._deliver(latex)
                self.assertFalse(
                    result.metadata.get("compiles") is False,
                    "delivered artifact does not compile:\n" + result.content,
                )
                self.assertEqual(
                    violations(latex, result.content),
                    [],
                    f"{name} broke an invariant:\n{result.content}",
                )

    def test_operator_before_a_parenthesis_keeps_the_grouping(self):
        r"""A maths operator must not swallow the parenthesis that follows it.

        Typst reads ``name(`` as a CALL, so ``1 dot(1 dot 0 - 4 dot 6)`` draws
        ``1·1·0 − 4·6`` -- the parentheses are consumed as argument delimiters
        and the printed determinant evaluates to something else. The artifact
        still compiles, so nothing else here would notice.
        """
        cases = {
            "cdot": (r"$1\cdot(1\cdot 0 - 4\cdot 6)$",
                     "$1 dot (1 dot 0 - 4 dot 6)$"),
            "det line": (r"$\det(A) = 1\cdot(1\cdot 0 - 4\cdot 6) - 2\cdot(0\cdot 0 - 4\cdot 5) = 1$",
                         "$det(A) = 1 dot (1 dot 0 - 4 dot 6) - 2 dot (0 dot 0 - 4 dot 5) = 1$"),
            "times": (r"$2\times(3 + 4)$", "$2 times (3 + 4)$"),
        }
        for label, (latex, intended) in cases.items():
            with self.subTest(case=label):
                result = self._deliver(_document(latex))
                operator = "times" if label == "times" else "dot"
                self.assertIn(f"{operator} (", result.content,
                              f"operator glued to its parenthesis:\n{result.content}")
                # The real test: it must draw the same glyphs as the intended form.
                self.assertEqual(_render_signature(result.content),
                                 _render_signature(intended),
                                 f"{label} renders differently:\n{result.content}")
                # A real function call must keep its parenthesis.
                call = self._deliver(_document(r"$\det(A)$"))
                self.assertIn("det(A)", call.content)

    def test_thin_space_in_a_denominator_preserves_the_math(self):
        result = self._deliver(_document(r"$\frac{1}{\sqrt{2\pi}\,\sigma}$"))
        self.assertNotIn("thin", result.content)
        self.assertNotIn(r"sqrt(2 pi),sigma", result.content)
        self.assertEqual(
            _render_signature(result.content),
            _render_signature("$frac(1, sqrt(2 pi) sigma)$"),
            "the spacing command changed the denominator's rendered symbols",
        )

    def test_displaystyle_remains_a_size_instruction(self):
        result = self._deliver(_document(r"$\displaystyle\int_0^1 x^2\,dx$"))
        self.assertIn("display(integral_", result.content)
        self.assertNotIn("display integral_", result.content)
        self.assertEqual(
            _render_signature(result.content),
            _render_signature("$display(integral_(0)^(1) x^(2) d x)$"),
        )
        view = self.pair.project(result.content).content
        self.assertIn(r"\displaystyle", view)
        embedded = self._deliver(
            _document(r"$x + \displaystyle\int_0^1 y^2\,dy$")
        )
        self.assertIn("display(x + integral_", embedded.content)
        self.assertNotIn("+ display integral_", embedded.content)

    def test_proof_heading_is_translated_and_stable(self):
        source = _document(r"\begin{proof}Text.\end{proof}")
        first = self._deliver(source)
        self.assertIn("*Proof.*", first.content)
        self.assertNotIn(r"\*Proof", first.content)
        projected = self.pair.project(first.content).content
        self.assertIn(r"\textbf{Proof.}", projected)
        second = self._deliver(projected)
        self.assertEqual(_render_signature(first.content),
                         _render_signature(second.content))

    def test_unnumbered_section_keeps_its_title_as_a_heading(self):
        result = self._deliver(_document("\\section*{Title}\n\nBody text."))
        self.assertRegex(result.content, r"(?m)^=\s+Title$")
        self.assertNotRegex(result.content, r"(?m)^=\s*$")
        projected = self.pair.project(result.content).content
        self.assertRegex(projected, r"\\section\*?\{\s*Title\s*\}")

    def test_sim_relation_round_trip_does_not_become_an_accent(self):
        source = _document(r"$X \sim N(\mu,\sigma^2)$")
        first = self._deliver(source)
        view = self.pair.project(first.content).content
        self.assertIn(r"\sim", view)
        self.assertNotIn(r"\tilde N", view)
        second = self._deliver(view)
        self.assertEqual(_render_signature(first.content),
                         _render_signature(second.content))

    def test_roman_operator_name_is_not_split_into_variables(self):
        result = self._deliver(_document(r"$\mathrm{Var}(X)$"))
        self.assertIn('op("Var")(X)', result.content)
        self.assertEqual(
            _render_signature(result.content),
            _render_signature('$op("Var")(X)$'),
        )

    def test_blackboard_bold_sets_keep_their_glyphs_across_edit_round_trip(self):
        source = _document(r"The sets are $\mathbb{N}$ and $\mathbb{R}^n$.")
        first = self._deliver(source)
        intended = "The sets are $bb(\"N\")$ and $bb(\"R\")^(n)$."
        self.assertEqual(_render_signature(first.content),
                         _render_signature(intended))

        familiar = self.pair.project(first.content)
        self.assertTrue(familiar.success, " ".join(familiar.errors))
        second = self._deliver(familiar.content)
        self.assertEqual(_render_signature(second.content),
                         _render_signature(intended))

    def test_pmod_notation_round_trip_keeps_mod_as_an_operator(self):
        first = self._deliver(_document(r"$a \equiv b \pmod 3$"))
        projected = self.pair.project(first.content).content
        self.assertIn(r"\pmod{3}", projected)
        second = self._deliver(projected)
        self.assertEqual(_render_signature(first.content),
                         _render_signature(second.content))

    def test_formatting_is_clean_or_says_what_it_lost(self):
        """No formatting construct may quietly add or drop something.

        Three outcomes are acceptable: the artifact is clean, the delivery warns
        naming what it could not carry, or it refuses. What must never happen is
        a compiling artifact that prints a LaTeX command name the student never
        wrote -- Typst renders `\\textbf` as the literal word "textbf", which the
        compile check cannot see.
        """
        for (position, wrap), atom in itertools.product(FORMAT_POSITIONS, FORMAT_ATOMS):
            with self.subTest(position=position, atom=atom):
                latex = _document(wrap(atom))
                try:
                    result = self.pair.deliver(latex)
                except ValueError:
                    continue          # an explicit refusal is an honest outcome
                if not result.success:
                    continue
                artifact = result.content
                self.assertFalse(
                    result.metadata.get("compiles") is False,
                    f"{position} / {atom} does not compile:\n{artifact}",
                )
                leaks = violations(latex, artifact)
                if leaks:
                    self.fail(f"{position} / {atom} leaked into the artifact "
                              f"({leaks}):\n{artifact}")
                # A dropped style must be announced. The switch families with no
                # faithful Typst target are allowed to lose the style, but not
                # to lose it silently.
                dropped = [name for name in ("small", "Large", "fontsize",
                                             "textsf", "sffamily", "centering")
                           if "\\" + name in latex
                           and not any("\\" + name in str(w) for w in result.warnings)]
                if dropped and not any("Formatting dropped" in str(w)
                                       for w in result.warnings):
                    # Only complain when the style really is absent: if the
                    # artifact carries the intended markup, nothing was dropped.
                    markup = {"small": "#text(size", "Large": "#text(size",
                              "fontsize": "#text(size", "textsf": 'font: "sans-serif"',
                              "sffamily": 'font: "sans-serif"',
                              "centering": "#align(center)"}
                    if any(markup[name] not in artifact for name in dropped):
                        self.fail(f"{position} / {atom} dropped {dropped} without "
                                  f"a warning:\n{artifact}")

    def test_round_trip_keeps_the_invariants(self):
        # A second edit must not accumulate damage on top of the first.
        latex = _document(DOCUMENTS["exam"])
        first = self._deliver(latex)
        view = self.pair.project(first.content).content
        second = self._deliver(view)
        self.assertFalse(
            second.metadata.get("compiles") is False,
            "second round does not compile:\n" + second.content,
        )
        self.assertEqual(violations(latex, second.content), [],
                         "second round broke an invariant:\n" + second.content)


def main(argv: list[str] | None = None) -> int:
    """Run the corpus, reporting "nothing to check" as 77.

    The acceptance runner treats 77 as SKIP and any other non-zero exit as a
    failure.  `unittest` alone cannot express that: a run where every test was
    skipped exits 0, which would report a clean corpus for a machine that has no
    converters and therefore never checked anything.
    """
    if not _converters_ready():
        print("SKIP: Typst/Tylax are not configured; the corpus needs the real "
              "backends and must not pass on the fallback path.")
        return 77
    program = unittest.main(module=__name__, argv=["test_typst_invariants"],
                            exit=False, verbosity=2)
    return 0 if program.result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
