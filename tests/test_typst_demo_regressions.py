"""Narrow demo regressions; run against release/src, without installing a wheel."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from compat_layer.adapters import typst_pipeline as tp
from compat_layer.adapters.typst_lists import (
    extract_latex_lists,
    extract_typst_lists,
    translate_fragments,
)


class TypstExecutableTests(unittest.TestCase):
    def test_configured_typst_is_used_when_path_has_no_typst(self):
        executable = os.environ.get('ROSETTA_TYPST') or shutil.which('typst')
        if not executable:
            self.skipTest('needs a configured Typst executable')
        with patch.dict(os.environ, {'ROSETTA_TYPST': executable, 'PATH': ''}):
            self.assertTrue(tp._typst_compiles('= Configured executable\n'))


class TylaxNumberRepairTests(unittest.TestCase):
    """Tylax spaces the digits of one literal apart; that changes the value.

    ``\\sqrt{33}`` came back as ``sqrt(3 3)``, which Typst reads as 3 x 3.  These
    cases pin the repair and, just as importantly, pin that genuinely separate
    numbers are never fused.
    """

    def test_multi_digit_literals_are_rejoined(self):
        cases = (
            (r'$\sqrt{33}$', 'sqrt(3 3)', 'sqrt(33)'),
            (r'$\frac{33}{2}$', '3 3', '33'),
            (r'$\sqrt{123}$', '1 2 3', '123'),
            (r'$x = 5.5$', '5 . 5', '5.5'),
        )
        for latex, broken, expected in cases:
            with self.subTest(latex=latex):
                repaired = tp._rejoin_tylax_split_numbers(latex, broken)
                self.assertIn(expected, repaired)
                self.assertFalse(tp._tylax_split_numbers(latex, repaired))

    def test_separate_numbers_are_not_fused(self):
        # A matrix row of two entries must stay two entries.
        latex = r'$\begin{pmatrix} 1 & 2 \end{pmatrix}$'
        output = 'mat(delim: "(", 1, 2)'
        self.assertEqual(tp._rejoin_tylax_split_numbers(latex, output), output)
        self.assertFalse(tp._tylax_split_numbers(latex, output))

    def test_unrepairable_split_is_reported(self):
        # The digits are apart but not in a shape the repair can join: the
        # backend's answer must not be delivered.
        self.assertTrue(tp._tylax_split_numbers(r'$\sqrt{33}$', 'sqrt(3  3)'))


class TylaxSymbolRepairTests(unittest.TestCase):
    """Accent commands Tylax forwards are not Typst symbols; respell them."""

    def test_forwarded_accents_become_typst_functions(self):
        cases = (
            ('overrightarrow(v)', 'arrow(v)'),
            ('overleftarrow(w)', 'arrow.l(w)'),
            ('overleftrightarrow(u)', 'arrow.l.r(u)'),
        )
        for broken, expected in cases:
            with self.subTest(broken=broken):
                self.assertEqual(tp._fix_tylax_passthrough_symbols(broken), expected)

    def test_ordinary_text_is_untouched(self):
        text = '= arrow(v) and overrightarrowx\n'
        self.assertEqual(tp._fix_tylax_passthrough_symbols(text), text)


class HeadingLadderTests(unittest.TestCase):
    """The promoted ladder must land on the author's own levels."""

    def test_section_shifts_one_level(self):
        article = r'\documentclass{article}\begin{document}\section{A}\end{document}'
        self.assertEqual(tp._promote_headings('== A', article), '= A')

    def test_subsection_keeps_its_second_level(self):
        # `==` in the familiar view projects to `\subsection`, which Tylax
        # writes back as `===`; one level comes off so it returns to `==`.
        article = r'\documentclass{article}\begin{document}\subsection{A}\end{document}'
        self.assertEqual(tp._promote_headings('=== A\n=== B', article), '== A\n== B')

    def test_mixed_ladder_keeps_relative_depth(self):
        article = r'\documentclass{article}\begin{document}\section{A}\subsection{B}\end{document}'
        self.assertEqual(tp._promote_headings('== A\n=== B', article), '= A\n== B')

    def test_book_document_is_left_alone(self):
        book = r'\documentclass{book}\begin{document}\chapter{C}\end{document}'
        self.assertEqual(tp._promote_headings('= C\n== S', book), '= C\n== S')

    def test_promotion_never_goes_above_top_level(self):
        article = r'\documentclass{article}\begin{document}\section{A}\end{document}'
        self.assertEqual(tp._promote_headings('= A', article), '= A')


class PreprocessorIntegrityTests(unittest.TestCase):
    """The preprocessor must not change math it does not understand.

    Every fixer runs on every delivery, so a fixer that mangles a construct, or
    one that raises, silently degrades the whole pipeline.
    """

    def setUp(self):
        from compat_layer.adapters import latex_preprocessor as lp
        self.lp = lp

    def test_every_fixer_runs_without_raising(self):
        probe = (r"$\{1, 2, 3\}$ and \textbf{bold} \\ "
                 r"run \verb|ls -l| now $x^2$")
        for fix_name, fix_fn in self.lp.FIX_FUNCTIONS:
            with self.subTest(fixer=fix_name):
                fix_fn(probe)

    def test_escaped_set_braces_survive(self):
        # `\{` / `\}` are literal set braces.  Stripping the backslash turns one
        # into a grouping brace, and the converter then emits `LaTeX Error`
        # text into the delivered artifact.
        cases = (
            r"$\{1, 2, 3\}$",
            r"$x \in \{1, 2, 3\}$",
            r"$\{a\}$",
        )
        for source in cases:
            with self.subTest(source=source):
                result = self.lp.preprocess(source, verbose=False).content
                self.assertIn(r"\{", result)
                self.assertIn(r"\}", result)
                self.assertNotIn("LaTeX Error", result)

    def test_thin_math_space_does_not_turn_into_a_comma(self):
        result = self.lp.preprocess(
            r"$\frac{1}{\sqrt{2\pi}\,\sigma}$", verbose=False
        ).content
        self.assertIn(r"\sqrt{2\pi} \sigma", result)
        self.assertNotIn(r"\pi},\sigma", result)
        self.assertNotIn(r"\,", result)

    def test_thin_space_inside_verb_is_preserved_as_data(self):
        result = self.lp.preprocess(r"run \verb|\,| now", verbose=False).content
        self.assertIn(r"\texttt{\,}", result)

    def test_roman_math_operator_keeps_function_application(self):
        result = self.lp.preprocess(r"$\mathrm{Var}(X)$", verbose=False).content
        self.assertIn(r"\operatorname{Var}(X)", result)
        self.assertNotIn(r"\mathrm{Var}", result)

    def test_verb_becomes_texttt(self):
        result = self.lp.preprocess(r"run \verb|ls -l| now", verbose=False).content
        self.assertIn(r"\texttt{ls -l}", result)
        self.assertNotIn(r"\verb", result)

    def test_table_row_break_before_letter_is_preserved(self):
        source = r"\begin{tabular}{lc}Trace&4\\Determinant&3\end{tabular}"
        result, _ = self.lp._fix_double_escaping(source)
        self.assertEqual(result, source)

    def test_line_break_survives_but_over_escaped_command_is_fixed(self):
        keep = r"\textbf{a} \\ \textit{b}"
        self.assertEqual(self.lp.preprocess(keep, verbose=False).content, keep)
        fixed = self.lp.preprocess("\\\\section{x}", verbose=False).content
        self.assertEqual(fixed, r"\section{x}")


    def test_user_macro_definition_does_not_delete_same_line_body(self):
        source = r'\newcommand{\R}{\mathbb{R}}For $x\in\R$, define $f(x)=x^2$.'
        cleaned = self.lp.preprocess(source, verbose=False).content
        self.assertNotIn(r'\newcommand', cleaned)
        self.assertNotIn(r'\R', cleaned)
        self.assertIn(r'For $x\in\mathbb{R}$', cleaned)
        self.assertIn('define', cleaned)

    def test_one_argument_user_macro_is_expanded(self):
        source = r'\newcommand{\sq}[1]{#1^2}For $x\in\mathbb{R}$, $\sq{x}=x^2$.'
        cleaned = self.lp.preprocess(source, verbose=False).content
        self.assertNotIn(r'\newcommand', cleaned)
        self.assertIn(r'$x^2=x^2$', cleaned)


class DailyCorpusCriticalRegressionTests(unittest.TestCase):
    def test_project_imports_are_refused_instead_of_silently_dropped(self):
        for command in (r"\input{chapter}", r"\include{chapter}",
                        r"\import{chapters/}{mainmatter}"):
            with self.subTest(command=command):
                source = r"\documentclass{article}\begin{document}Body " + command + r"\end{document}"
                with self.assertRaises(tp.ConversionError) as caught:
                    tp.TypstPipeline(verbose=False).old_to_new(source)
                self.assertIn("imports other LaTeX files", str(caught.exception))

    def setUp(self):
        if not tp.TYLAX_BIN.exists() or not tp._typst_compiles('= ready\n'):
            self.skipTest('needs configured Tylax and Typst')

    def _deliver(self, source):
        result = tp.TypstPipeline(verbose=False).old_to_new(source)
        self.assertTrue(result.success, result.errors)
        self.assertTrue(result.content.strip(), 'successful translation returned empty content')
        self.assertTrue(tp._typst_compiles(result.content), result.content)
        return result

    def test_zero_argument_macro_content_survives(self):
        source = (r'\documentclass{article}\begin{document}'
                  r'\newcommand{\R}{\mathbb{R}}For $x\in\R$, define $f(x)=x^2$.'
                  r'\end{document}')
        result = self._deliver(source)
        self.assertIn('For', result.content)
        self.assertIn('define', result.content)

    def test_one_argument_macro_content_survives(self):
        source = (r'\documentclass{article}\begin{document}'
                  r'\newcommand{\sq}[1]{#1^2}For $x\in\mathbb{R}$, $\sq{x}=x^2$.'
                  r'\end{document}')
        result = self._deliver(source)
        self.assertIn('For', result.content)
        self.assertIn('x^(2)', result.content)

    def test_title_and_abstract_are_not_dropped(self):
        source = (r'\documentclass{article}\title{A Short Report}'
                  r'\author{Ada Example}\date{2026}\begin{document}'
                  r'\maketitle\begin{abstract}A concise summary.'
                  r'\end{abstract}\section{Body}Text.\end{document}')
        result = self._deliver(source)
        for phrase in ('A Short Report', 'Ada Example', '2026',
                       'Abstract', 'A concise summary', 'Body'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, result.content)

    def test_numbered_equation_reference_compiles(self):
        source = (r'\documentclass{article}\begin{document}'
                  r'\begin{equation}\label{eq:energy}E=mc^2\end{equation}'
                  r'Equation~\ref{eq:energy} is widely known.\end{document}')
        result = self._deliver(source)
        self.assertIn('#set math.equation(numbering:', result.content)
        self.assertIn('<eq-energy>', result.content)
        self.assertIn('@eq-energy', result.content)

    def test_table_float_caption_label_and_cross_reference_survive(self):
        source = (
            r'\documentclass{article}\begin{document}'
            r'See Table~\ref{tab:summary}.'
            r'\begin{table}[ht]\centering\caption{A summary table}\label{tab:summary}'
            r'\begin{tabular}{lc}\hline Item & Count \\\hline A & 3 \\\hline\end{tabular}'
            r'\end{table}\end{document}'
        )
        result = self._deliver(source)
        self.assertIn('caption: [A summary table]', result.content)
        self.assertIn('<tab-summary>', result.content)
        self.assertIn('@tab-summary', result.content)
        self.assertNotIn('See Table @tab-summary', result.content)

    def test_matrix_and_table_survive_after_a_letter_starting_table_row(self):
        source = (r'\documentclass{article}\begin{document}'
                  r'\section{Results}Let $A=\begin{pmatrix}2&1\\1&2\end{pmatrix}$.'
                  r'\begin{tabular}{lc}Quantity&Value\\Trace&4\\Determinant&3\end{tabular}'
                  r'\end{document}')
        result = self._deliver(source)
        self.assertIn('mat(', result.content)
        self.assertIn('#table(', result.content)
        self.assertIn('[Determinant]', result.content)
        self.assertNotIn(r'\Determinant', result.content)

    def test_custom_enumeration_labels_remain_visible(self):
        source = (r'\documentclass{article}\begin{document}'
                  r'\begin{enumerate}\item[(a)] First condition'
                  r'\item[(b)] Second condition\end{enumerate}'
                  r'\end{document}')
        result = self._deliver(source)
        self.assertIn('(a)', result.content)
        self.assertIn('(b)', result.content)
        self.assertIn('First condition', result.content)
        self.assertIn('Second condition', result.content)


    def test_align_environment_becomes_a_display_equation(self):
        source = (r'\documentclass{article}\begin{document}'
                  r'The expansion is \begin{align} f(x) &= (x+1)^2 '
                  r'\\ &= x^2+2x+1. \end{align}\end{document}')
        result = self._deliver(source)
        self.assertIn('#math.equation(block: true)', result.content)
        self.assertNotIn('$ f(x) &', result.content)

    def test_inline_bibliography_citation_is_numbered(self):
        source = (r'\documentclass{article}\begin{document}'
                  r'Prior work supports this result \cite{sample}.'
                  r'\begin{thebibliography}{9}'
                  r'\bibitem{sample}A. Author. A useful paper. 2024.'
                  r'\end{thebibliography}\end{document}')
        result = self._deliver(source)
        self.assertIn('[1]', result.content)
        self.assertIn('1. A. Author. A useful paper. 2024.', result.content)
        self.assertNotIn('[sample]', result.content)

    def test_pandoc_native_writer_returns_a_valid_fragment(self):
        if not tp.PANDOC_BIN.exists():
            self.skipTest('needs configured Pandoc')
        output = tp._translate_pandoc_direct(
            r'\documentclass{article}\begin{document}'
            r'\begin{tabular}{lc}A&B\\C&D\end{tabular}'
            r'\end{document}'
        )
        self.assertTrue(output)
        self.assertIn('#table(', output)
        self.assertTrue(tp._typst_compiles(output), output)

    def test_rule_inside_figure_is_refused_instead_of_delivered_empty(self):
        source = (r'\documentclass{article}\begin{document}'
                  r'\begin{figure}\centering\rule{2cm}{1cm}'
                  r'\caption{A placeholder diagram}\end{figure}'
                  r'\end{document}')
        with self.assertRaises(tp.ConversionError) as caught:
            tp.TypstPipeline(verbose=False).old_to_new(source)
        self.assertIn('not preserved', str(caught.exception))


class LatexTableSafetyTests(unittest.TestCase):
    def test_unmapped_table_layout_and_style_constructs_are_refused(self):
        cases = (
            (r"\begin{tabular}{ll}A&B\\\cline{1-1}C&D\end{tabular}",
             r"partial table rules from \\cline/\\cmidrule"),
            (r"\begin{tabular}{ll}\rowcolor{yellow}A&B\end{tabular}",
             r"table colors from \\rowcolor/\\rowcolors/\\cellcolor/\\columncolor"),
            (r"\begin{tabular}{ll}\rowcolor[HTML]{FFFF00}A&B\end{tabular}",
             r"table colors from \\rowcolor/\\rowcolors/\\cellcolor/\\columncolor"),
            (r"\begin{tabular}{ll}\cellcolor{yellow}A&B\end{tabular}",
             r"table colors from \\rowcolor/\\rowcolors/\\cellcolor/\\columncolor"),
            (r"\begin{tabular}{ll}\rowcolors{1}{gray!10}{white}A&B\end{tabular}",
             r"table colors from \\rowcolor/\\rowcolors/\\cellcolor/\\columncolor"),
            (r"\begin{tabular}{ll}\rowcolors*{1}{gray!10}{white}A&B\end{tabular}",
             r"table colors from \\rowcolor/\\rowcolors/\\cellcolor/\\columncolor"),
            (r"\begin{tabular}{>{\columncolor{gray}}l}A\end{tabular}",
             r"table colors from \\rowcolor/\\rowcolors/\\cellcolor/\\columncolor"),
            (r"\begin{tabular}{ll}\cmidrule(lr){1-2}A&B\end{tabular}",
             r"partial table rules from \\cline/\\cmidrule"),
        )
        for source, message in cases:
            with self.subTest(source=source), self.assertRaisesRegex(tp.ConversionError, message):
                tp._check_demo_subset(source, latex=True)

    def test_plain_longtable_spans_pages_and_preserves_rows(self):
        rows = " ".join(
            rf"Item {index} & A practical note that can wrap across the fixed-width column. \\"
            for index in range(1, 91)
        )
        source = (
            r"\documentclass{article}\begin{document}"
            r"\begin{longtable}{lp{5cm}}Name & Notes \\ "
            + rows
            + r"\end{longtable}\end{document}"
        )
        result = tp.TypstPipeline(verbose=False).old_to_new(source)
        self.assertTrue(result.success, result.errors)
        self.assertIn("columns: (auto, 5cm)", result.content)
        self.assertIn("Item 1", result.content)
        self.assertIn("Item 90", result.content)
        self.assertTrue(tp._typst_compiles(result.content), result.content)

    def test_longtable_repeats_an_identical_single_row_header(self):
        source = (
            r"\documentclass{article}\begin{document}"
            r"\begin{longtable}{ll}\hline Name & Value \\ "
            r"\endfirsthead \hline Name & Value \\ \endhead "
            r"\hline Alpha & 1 \\ Beta & 2 \end{longtable}"
            r"\end{document}"
        )
        pipeline = tp.TypstPipeline(verbose=False)
        first = pipeline.old_to_new(source)
        second = pipeline.old_to_new(source)
        self.assertTrue(first.success, first.errors)
        self.assertEqual(first.content, second.content)
        self.assertIn("table.header(", first.content)
        self.assertIn("table.hline()", first.content)
        for text in ("Name", "Value", "Alpha", "Beta"):
            self.assertIn(text, first.content)
        self.assertNotIn(r"\endfirsthead", first.content)
        self.assertNotIn(r"\endhead", first.content)
        self.assertTrue(tp._typst_compiles(first.content), first.content)

    def test_longtable_repeated_header_compiles_across_pages(self):
        rows = " ".join(
            rf"Row {index} & A detail that wraps across the fixed-width column. \\"
            for index in range(1, 91)
        )
        source = (
            r"\documentclass{article}\begin{document}"
            r"\begin{longtable}{lp{5cm}}\hline Column & Value \\ "
            r"\endfirsthead \hline Column & Value \\ \endhead \hline "
            + rows
            + r"\end{longtable}\end{document}"
        )
        result = tp.TypstPipeline(verbose=False).old_to_new(source)
        self.assertTrue(result.success, result.errors)
        self.assertIn("table.header(", result.content)
        self.assertIn("Row 1", result.content)
        self.assertIn("Row 90", result.content)
        self.assertTrue(tp._typst_compiles(result.content), result.content)

    def test_longtable_repeated_header_preserves_multicolumn_span(self):
        source = (
            r"\documentclass{article}\begin{document}"
            r"\begin{longtable}{lcc}\hline"
            r"\multicolumn{3}{c}{Group summary} \\ "
            r"\endfirsthead \hline"
            r"\multicolumn{3}{c}{Group summary} \\ \endhead \hline"
            r"Item & A & B \\ Alpha & 1 & 2 \\\hline"
            r"\end{longtable}\end{document}"
        )
        result = tp.TypstPipeline(verbose=False).old_to_new(source)
        self.assertTrue(result.success, result.errors)
        self.assertIn("table.header(", result.content)
        self.assertIn("table.cell(colspan: 3)[Group summary]", result.content)
        self.assertIn("[Alpha]", result.content)
        self.assertTrue(tp._typst_compiles(result.content), result.content)

    def test_captioned_longtable_remains_breakable_and_referenceable(self):
        rows = " ".join(
            rf"Row {index} & Detail {index} \\\\"
            for index in range(1, 91)
        )
        source = (
            r"\documentclass{article}\begin{document}"
            r"See Table~\ref{tab:long}. "
            r"\begin{longtable}{ll}\caption{Long results}\label{tab:long}\\ "
            r"\hline Column & Value \\ \endfirsthead "
            r"\hline Column & Value \\ \endhead \hline "
            + rows
            + r"\end{longtable}\end{document}"
        )
        result = tp.TypstPipeline(verbose=False).old_to_new(source)
        self.assertTrue(result.success, result.errors)
        self.assertIn("caption: [Long results]", result.content)
        self.assertIn("<tab-long>", result.content)
        self.assertIn("@tab-long", result.content)
        self.assertNotIn("See Table @tab-long", result.content)
        self.assertIn("table.header(", result.content)
        self.assertIn("Row 90", result.content)
        self.assertTrue(tp._typst_compiles(result.content), result.content)

    def test_multiple_captioned_longtables_coexist_with_floats_and_references(self):
        rows = " ".join(
            rf"Row {index} & Detail {index} \\\\"
            for index in range(1, 46)
        )
        source = (
            r"\documentclass{article}\begin{document}"
            r"See Table~\ref{tab:first} and Table~\ref{tab:second}."
            r"\begin{longtable}{ll}\caption{First results}\label{tab:first}\\ "
            r"\hline Column & Value \\ \endfirsthead "
            r"\hline Column & Value \\ \endhead \hline "
            + rows
            + r"\end{longtable}"
            r"\begin{table}\caption{Ordinary table}\label{tab:ordinary}"
            r"\begin{tabular}{ll}A & B\\\end{tabular}\end{table}"
            r"\begin{figure}\caption{Ordinary figure}\label{fig:ordinary}\end{figure}"
            r"\begin{longtable}{ll}\caption{Second results}\label{tab:second}\\ "
            r"\hline Column & Value \\ \endfirsthead "
            r"\hline Column & Value \\ \endhead \hline "
            + rows
            + r"\end{longtable}\end{document}"
        )
        result = tp.TypstPipeline(verbose=False).old_to_new(source)
        self.assertTrue(result.success, result.errors)
        for text in (
            "See @tab-first and @tab-second.",
            "caption: [First results]", "caption: [Second results]",
            "caption: [Ordinary table]", "caption: [Ordinary figure]",
            "<tab-first>", "<tab-second>", "<tab-ordinary>", "<fig-ordinary>",
        ):
            self.assertIn(text, result.content)
        self.assertTrue(tp._typst_compiles(result.content), result.content)

    def test_longtable_unsupported_caption_footer_and_nonidentical_headers_are_refused(self):
        cases = (
            r"\begin{longtable}{ll}A&B\\\endfoot C&D\\\endlastfoot\end{longtable}",
            r"\begin{longtable}{ll}\caption*{Summary}\\ A&B\end{longtable}",
            r"\begin{longtable}{ll}\caption[Short]{Long}\\ A&B\end{longtable}",
            r"\begin{longtable}{ll}A & B \\\\ \caption{Late caption}\\\\\end{longtable}",
            r"\begin{longtable}{ll}\caption{Missing row break} A & B\end{longtable}",
            r"\begin{longtable}{ll}Name & Value \\ \endfirsthead Other & Value \\ \endhead A & 1\end{longtable}",
            r"\begin{longtable}{ll}Name & Value \\ Extra & Header \\ \endfirsthead Name & Value \\ Extra & Header \\ \endhead A & 1\end{longtable}",
            r"\begin{longtable}{ll}\multirow{2}{*}{Name} & Value \\ \endfirsthead \multirow{2}{*}{Name} & Value \\ \endhead A & 1\end{longtable}",
            r"\begin{longtable}{ll}\verb|alpha  beta| & Value \\ \endfirsthead \verb|alpha beta| & Value \\ \endhead A & 1\end{longtable}",
        )
        for source in cases:
            with self.subTest(pipeline_source=source), self.assertRaisesRegex(
                tp.ConversionError,
                "only a leading numbered longtable caption is mapped|"
                "optional short captions on longtable are not mapped|"
                "a mapped longtable caption must end with a row break|"
                "longtable continuation footer controls are not mapped|"
                "only one-row longtable headers repeated identically on later pages are supported|"
                "longtable repeated headers with multirow cells are not mapped",
            ):
                tp.TypstPipeline(verbose=False).old_to_new(source)


    def test_explicit_latex_figure_word_is_not_duplicated_by_typst_reference(self):
        source = (
            r"\begin{figure}\caption{Sample diagram}"
            r"\label{fig:sample}\end{figure}"
        )
        converted = (
            "#figure(\n  rect(width: 1cm, height: 1cm),\n"
            "  caption: [Sample diagram],\n)[\n"
            "] <fig-sample>\nSee Figure @fig-sample."
        )
        result = tp._post_process_typst(converted, source)
        self.assertIn("See @fig-sample.", result)
        self.assertNotIn("See Figure @fig-sample.", result)


    def test_simple_tabularx_uses_fractional_tracks_and_compiles(self):
        source = (
            r"\documentclass{article}\begin{document}"
            r"\begin{tabularx}{\textwidth}{lX}"
            r"Name & Description \\ A & A long description that wraps in the flexible column."
            r"\end{tabularx}\end{document}"
        )
        result = tp.TypstPipeline(verbose=False).old_to_new(source)
        self.assertTrue(result.success, result.errors)
        self.assertIn("#block(width: 100%)[", result.content)
        self.assertIn("#show table.cell.where(x: 1)", result.content)
        self.assertIn("set par(justify: true)", result.content)
        self.assertIn("columns: (auto, 1fr)", result.content)
        self.assertIn("A long description that wraps in the flexible column.", result.content)
        self.assertTrue(tp._typst_compiles(result.content), result.content)

    def test_tabularx_width_and_multiple_x_columns_are_retained(self):
        normalized, descriptors = tp._normalize_table_environments(
            r"\begin{tabularx}{0.75\linewidth}{ X c X }A&B&C\end{tabularx}"
        )
        self.assertIn(r"\begin{tabular}{lcl}", normalized)
        self.assertEqual(descriptors, [tp._TableProjection(
            tracks=('1fr', 'auto', '1fr'), paragraph_columns=(0, 2), width='75%'
        )])

    def test_tabularx_layout_survives_mixed_tables_and_cache_hits(self):
        source = (
            r"\documentclass{article}\begin{document}"
            r"\begin{tabular}{ll}Plain & Table\\A&B\end{tabular}"
            r"\begin{tabularx}{\textwidth}{lX}Full & Description\\A & Full width text.\end{tabularx}"
            r"\begin{tabularx}{0.75\linewidth}{XX}Half & Half\\A & Narrow text.\end{tabularx}"
            r"\end{document}"
        )
        pipeline = tp.TypstPipeline(verbose=False)
        first = pipeline.old_to_new(source)
        second = pipeline.old_to_new(source)
        self.assertTrue(first.success, first.errors)
        self.assertTrue(second.success, second.errors)
        self.assertEqual(first.content, second.content)
        self.assertIn("columns: (auto, auto)", first.content)
        self.assertIn("#block(width: 100%)[", first.content)
        self.assertIn("#show table.cell.where(x: 1)", first.content)
        self.assertIn("columns: (auto, 1fr)", first.content)
        self.assertIn("#block(width: 75%)[", first.content)
        self.assertIn("#show table.cell.where(x: 0)", first.content)
        self.assertIn("#show table.cell.where(x: 1)", first.content)
        self.assertIn("columns: (1fr, 1fr)", first.content)
        self.assertTrue(tp._typst_compiles(first.content), first.content)

    def test_tabularx_rejects_dynamic_widths_and_complex_column_specs(self):
        for source in (
            r"\begin{tabularx}{\dimexpr\textwidth-1em}{lX}A&B\end{tabularx}",
            r"\begin{tabularx}{\textwidth}{>{\bfseries}lX}A&B\end{tabularx}",
            r"\begin{tabularx}{\textwidth}{||l|X|}A&B\end{tabularx}",
        ):
            with self.subTest(source=source), self.assertRaises(tp.ConversionError):
                tp._normalize_table_environments(source)

    def test_vertical_table_rules_are_translated_instead_of_dropped(self):
        sources = (
            (
                r"\documentclass{article}\begin{document}"
                r"\begin{tabular}{|l|r|}\hline Item & Count \\\hline A & 3 \\\hline\end{tabular}"
                r"\end{document}"
            ),
            (
                r"\documentclass{article}\begin{document}"
                r"\begin{tabularx}{\textwidth}{ | l | X | }"
                r"\hline Item & Description \\\hline A & A long description. \\\hline"
                r"\end{tabularx}\end{document}"
            ),
        )
        for source in sources:
            result = tp.TypstPipeline(verbose=False).old_to_new(source)
            self.assertTrue(result.success, result.errors)
            self.assertIn("table.vline(x: 0", result.content)
            self.assertIn("table.vline(x: 1", result.content)
            self.assertIn("position: end", result.content)
            self.assertTrue(tp._typst_compiles(result.content), result.content)

    def test_fixed_width_paragraph_columns_keep_width_and_justification(self):
        cases = (
            (
                r"\documentclass{article}\begin{document}"
                r"\begin{tabular}{lp{2cm}}Name & A long description that should wrap in a fixed-width paragraph column. \\ A & Another long description.\end{tabular}"
                r"\end{document}",
                "columns: (auto, 2cm)",
            ),
            (
                r"\documentclass{article}\begin{document}"
                r"\begin{tabularx}{\textwidth}{p{2cm}X}Name & A long description that should wrap in a fixed-width paragraph column. \\ A & Another long description.\end{tabularx}"
                r"\end{document}",
                "columns: (2cm, 1fr)",
            ),
        )
        for source, column_layout in cases:
            result = tp.TypstPipeline(verbose=False).old_to_new(source)
            self.assertTrue(result.success, result.errors)
            self.assertIn(column_layout, result.content)
            self.assertIn("set par(justify: true)", result.content)
            self.assertTrue(tp._typst_compiles(result.content), result.content)

    def test_complex_regular_column_preamble_is_refused(self):
        source = (
            r"\begin{tabular}{>{\raggedright\arraybackslash}p{3cm}|l}"
            r"A & B\end{tabular}"
        )
        with self.assertRaisesRegex(tp.ConversionError, "complex tabular column specifications"):
            tp._normalize_table_environments(source)

    def test_explicit_newline_in_table_cell_survives_and_cache_restores_it(self):
        source = (
            r"\documentclass{article}\begin{document}"
            r"\begin{tabular}{lp{3cm}}A & first line\newline second line \\"
            r"B & ordinary text\end{tabular}\end{document}"
        )
        pipeline = tp.TypstPipeline(verbose=False)
        first = pipeline.old_to_new(source)
        second = pipeline.old_to_new(source)
        self.assertTrue(first.success, first.errors)
        self.assertTrue(second.success, second.errors)
        self.assertEqual(first.content, second.content)
        self.assertIn("first line#linebreak() second line", first.content)
        self.assertTrue(tp._typst_compiles(first.content), first.content)

    def test_optional_newline_spacing_in_table_cell_is_refused(self):
        source = r"\begin{tabular}{p{3cm}}first\newline[2pt]second\end{tabular}"
        with self.assertRaisesRegex(tp.ConversionError, "optional spacing on"):
            tp._protect_table_newlines(source)

    def test_newline_examples_in_comments_and_verbatim_are_not_protected(self):
        source = (
            r"% \begin{tabular}{p{3cm}}example\newline text\end{tabular}" + "\n"
            + r"\begin{verbatim}\begin{tabular}{p{3cm}}\newline\end{tabular}\end{verbatim}"
        )
        protected, markers = tp._protect_table_newlines(source)
        self.assertEqual(protected, source)
        self.assertEqual(markers, {})

    def test_row_spacing_forms_that_would_be_lost_are_refused(self):
        bs = r"\\"
        cases = (
            r"\begin{tabular}{ll}A&B " + bs + r"[1em] C&D\end{tabular}",
            r"\begin{tabular}{ll}A&B " + bs + r"* C&D\end{tabular}",
            r"\begin{tabular}{ll}A&B " + bs + r" \noalign{\vskip 1em} C&D\end{tabular}",
            r"\begin{tabular}{ll}A&B " + bs + r"\addlinespace C&D\end{tabular}",
        )
        for source in cases:
            with self.subTest(source=source), self.assertRaises(tp.ConversionError):
                tp._validate_table_row_spacing(source)

    def test_row_break_spacing_inside_math_arrays_is_not_misclassified(self):
        source = (
            r"\begin{tabular}{c}$\begin{array}{c}a"
            + r"\\[1ex]b\end{array}$\end{tabular}"
        )
        tp._validate_table_row_spacing(source)

    def test_table_constructs_inside_comments_and_verbatim_are_ignored(self):
        source = (
            "% \\begin{tabularx}{\\textwidth}{lX}fake&example\\\\\\end{tabularx}\n"
            "\\begin{verbatim}\n\\cline{1-1} \\rowcolor{red}\n\\end{verbatim}\n"
            "Regular text."
        )
        tp._check_demo_subset(source, latex=True)


class MathBarTests(unittest.TestCase):
    """A pipe inside maths is absolute value or a norm, never a stray stem."""

    def test_bars_inside_math_are_preserved(self):
        cases = (
            ("$| x | = 5$", "$|x| = 5$"),
            ("$| A union B | = | A | + | B |$", "$|A \\cup B| = |A| + |B|$"),
        )
        for typst, _latex in cases:
            with self.subTest(typst=typst):
                result = tp._strip_stray_pipes_outside_math(typst)
                self.assertEqual(result.count("|"), typst.count("|"))

    def test_pipe_outside_math_is_removed(self):
        self.assertEqual(
            tp._strip_stray_pipes_outside_math("text | more\n"),
            "text more\n",
        )

    def test_math_spans_ignore_escaped_dollar(self):
        spans = tp._math_spans(r"cost \$5 and $x$ here")
        self.assertEqual(len(spans), 1)
        start, end = spans[0]
        self.assertIn("$x$", r"cost \$5 and $x$ here"[start:end])


class TylaxSymbolNameTests(unittest.TestCase):
    """Tylax invents symbol names Typst does not define."""

    def test_cap_becomes_inter(self):
        self.assertEqual(tp._fix_tylax_passthrough_symbols("$A sect B$"), "$A inter B$")
        self.assertEqual(
            tp._fix_tylax_passthrough_symbols("$union.big sect.big$"),
            "$union.big inter.big$",
        )



    def setUp(self):
        self.pipeline = tp.TypstPipeline(verbose=False)

    def test_multiline_strings_comments_and_brackets(self):
        directive = '''#show heading: it => {
  /* } ] /* nested ) */ */
  let label = "escaped \\\" } ]"
  // } ignored
  text(fill: red, [#it.body])
}'''
        source = "= Before\n" + directive + "\n== After\nBody."
        marked, blocks = self.pipeline.mark_unrepresentable(source)
        self.assertEqual(blocks, [directive])
        self.assertIn(tp._TYPST_MARK_START + "\n" + directive + "\n" + tp._TYPST_MARK_END, marked)
        self.assertEqual(self.pipeline.mark_unrepresentable(marked), (marked, []))

    def test_multiline_set(self):
        directive = '#set text(\n  size: 11pt,\n  font: "Arial",\n)'
        marked, blocks = self.pipeline.mark_unrepresentable(directive + "\n= Daily")
        self.assertEqual(blocks, [directive])
        self.assertTrue(marked.endswith("= Daily"))

    def test_refuses_unclosed_mismatched_raw_or_oversized_directives(self):
        for source in ['#show heading: it => {\nBody', '#set text(]',
                       '#show heading: [`literal`]', '#set text(\n' + '\n' * 256]:
            with self.subTest(source=source[:40]), self.assertRaises(tp.ConversionError):
                self.pipeline.mark_unrepresentable(source)

    def test_raw_directive_text_is_not_marked(self):
        source = '```sh\n#show heading: it => {\n```'
        self.assertEqual(self.pipeline.mark_unrepresentable(source), (source, []))

    def test_ambiguous_continuation_refuses(self):
        with self.assertRaises(tp.ConversionError):
            self.pipeline.mark_unrepresentable('#set text\n(size: 11pt)')

    def test_existing_inline_e_placement_is_unchanged(self):
        result = tp._deliver_passthrough('- TYPSTPASSTHROUGH0MARK item body', ['#text(fill: red)[E]'])
        self.assertEqual(result, '- #text(fill: red)[E] item body')

    def test_template_defaults_do_not_duplicate_identical_author_directives(self):
        directive = '#set heading(numbering: "1.")'
        template = '#set page(paper: "a4")\n' + directive + '\n#set math.equation(numbering: "(1)")'
        result = tp._deliver_passthrough(template + '\n= Before\nTYPSTPASSTHROUGH0MARK\n== After', [directive])
        self.assertEqual(result.count(directive), 1)
        self.assertNotIn('#set page', result)
        self.assertNotIn('#set math.equation', result)
        self.assertLess(result.index('= Before'), result.index(directive))
        self.assertLess(result.index(directive), result.index('== After'))


class TylaxFormattingTests(unittest.TestCase):
    def test_tylax_paragraph_prefix_is_removed_without_trimming_content(self):
        cases = (
            ('= Heading\n\n Plain paragraph', '= Heading\n\nPlain paragraph'),
            ('= Heading\n\n  Intentionally indented paragraph',
             '= Heading\n\n  Intentionally indented paragraph'),
            ('= Heading\n\nPlain paragraph', '= Heading\n\nPlain paragraph'),
            ('= Heading\n\n```typ\n code line\n```',
             '= Heading\n\n```typ\n code line\n```'),
            ('= Heading\n\n - nested item', '= Heading\n\n - nested item'),
            ('= Heading\n\n #let value = 1', '= Heading\n\n #let value = 1'),
        )
        with tempfile.TemporaryDirectory() as directory:
            fake_tylax = Path(directory) / 't2l.exe'
            fake_tylax.touch()
            for output, expected in cases:
                with self.subTest(output=output):
                    completed = SimpleNamespace(returncode=0, stdout=output)
                    with patch.object(tp, 'TYLAX_BIN', fake_tylax), \
                            patch.object(tp.subprocess, 'run', return_value=completed):
                        first = tp._translate_tylax('\\section{Heading}\nParagraph')
                        second = tp._translate_tylax('\\section{Heading}\nParagraph')
                    self.assertEqual(first, expected)
                    self.assertEqual(second, first)

    @unittest.skipUnless(tp.TYLAX_BIN.exists() and shutil.which('typst'),
                         'needs configured Tylax and Typst')
    def test_real_tylax_round_trip_does_not_add_paragraph_leading_space(self):
        pipeline = tp.TypstPipeline(verbose=False)
        source = '#set page(paper: "a4")\n= Heading\n\nPlain paragraph.\n'
        marked, _ = pipeline.mark_unrepresentable(source)
        view = pipeline.new_to_old(marked)
        self.assertTrue(view.success, view.errors)
        delivered = pipeline.old_to_new(view.content)
        self.assertTrue(delivered.success, delivered.errors)
        self.assertTrue(delivered.metadata['compiles'])
        self.assertIn('\n\nPlain paragraph.', delivered.content)
        self.assertNotIn('\n\n Plain paragraph.', delivered.content)

    @unittest.skipUnless(tp.TYLAX_BIN.exists() and shutil.which('typst'),
                         'needs configured Tylax and Typst')
    def test_tylax_repeated_round_trip_does_not_accumulate_paragraph_indent(self):
        pipeline = tp.TypstPipeline(verbose=False)
        source = (
            '#set page(paper: "a4", margin: 2.4cm)\n'
            '#show heading.where(level: 1): set text(fill: blue)\n'
            '= UI smoke baseline\n\n'
            'This is a synthetic Rosetta interface acceptance fixture.\n'
        )
        indentation_by_round = []
        for round_index in range(4):
            marked, _ = pipeline.mark_unrepresentable(source)
            view = pipeline.new_to_old(marked)
            self.assertTrue(view.success, view.errors)
            edited = view.content
            if round_index == 0:
                edited = edited.replace(
                    r'\section{UI smoke baseline}', r'\section{UI smoke verified}')
            delivered = pipeline.old_to_new(edited)
            self.assertTrue(delivered.success, delivered.errors)
            self.assertTrue(delivered.metadata['compiles'])
            self.assertIn('= UI smoke verified', delivered.content)
            paragraph = next(
                line for line in delivered.content.splitlines()
                if 'This is a synthetic Rosetta interface acceptance fixture.' in line
            )
            indentation_by_round.append(len(paragraph) - len(paragraph.lstrip(' ')))
            source = delivered.content
        self.assertEqual(
            indentation_by_round[1:], indentation_by_round[:-1],
            f'paragraph indentation grew across Tylax round trips: {indentation_by_round}',
        )


class ListScaleTests(unittest.TestCase):
    @unittest.skipUnless(tp.PANDOC_BIN.exists(), 'needs configured Pandoc')
    def test_thousands_of_list_fragments_round_trip_without_marker_loss(self):
        count = 2000
        source = ''.join(
            f'= Section {index}\n\n- item {index}\n\n'
            for index in range(count)
        )

        familiar, typst_fragments = extract_typst_lists(source)
        self.assertEqual(len(typst_fragments), count)
        latex = translate_fragments(
            familiar, typst_fragments, tp.PANDOC_BIN, 'typst', 'latex')

        masked_latex, latex_fragments = extract_latex_lists(latex)
        self.assertEqual(len(latex_fragments), count)
        restored = translate_fragments(
            masked_latex, latex_fragments, tp.PANDOC_BIN, 'latex', 'typst')
        self.assertEqual(restored.count('- item '), count)
        for index in (0, 1, count // 2, count - 1):
            self.assertIn(f'- item {index}', restored)
            self.assertIn(f'= Section {index}', restored)

    def test_thousands_of_raw_blocks_restore_in_one_pass(self):
        count = 2000
        source = '\n\n'.join(
            f'```sh\nprintf "block-{index}"\n```'
            for index in range(count)
        )
        masked, blocks = tp._extract_raw(source, latex=False)
        restored = tp._restore_raw(masked, blocks)
        self.assertEqual(len(blocks), count)
        self.assertEqual(restored.count('\\begin{verbatim}'), count)
        self.assertEqual(restored.count('\\end{verbatim}'), count)
        for index in (0, 1, count // 2, count - 1):
            self.assertIn(f'printf "block-{index}"', restored)


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.pipeline = tp.TypstPipeline(verbose=False)
        self.stack = []
        for name in ['_translate_tylax', '_translate_pandoc_ast',
                     '_translate_pandoc_direct', '_translate_regex']:
            mocker = patch.object(tp, name, return_value='Body\nTYPSTPASSTHROUGH0MARK')
            self.stack.append(mocker)
            mocker.start()
            self.addCleanup(mocker.stop)

    def tex(self, directive):
        return '\\begin{document}\n% @TYPST-PASSTHROUGH\n% ' + directive + '\n% @END-TYPST-PASSTHROUGH\nBody\n\\end{document}'

    def test_final_full_content_checked_and_cache_rechecked(self):
        checked = []
        def compiles(content):
            checked.append(content)
            return '#set text(size: 11pt)' in content
        with patch.object(tp, '_typst_compiles', side_effect=compiles):
            good = self.pipeline.old_to_new(self.tex('#set text(size: 11pt)'))
            bad = self.pipeline.old_to_new(self.tex('#show heading: it => {'))
        self.assertTrue(good.metadata['compiles'])
        self.assertFalse(bad.metadata['compiles'])
        self.assertTrue(bad.metadata['cached'])
        self.assertNotIn('metadata', bad.metadata)
        self.assertTrue(all('TYPSTPASSTHROUGH' not in c.replace(tp._TYPST_MARK_START, '').replace(tp._TYPST_MARK_END, '') for c in checked))
        self.assertIn('#show heading: it => {', checked[-1])

    def test_fresh_failure_and_cached_failure_are_explicit(self):
        with patch.object(tp, '_typst_compiles', return_value=False):
            first = self.pipeline.old_to_new(self.tex('#set text(size: 0pt)'))
            second = self.pipeline.old_to_new(self.tex('#set text(size: 0pt)'))
        self.assertFalse(first.success)
        self.assertFalse(second.success)
        self.assertTrue(first.errors)
        self.assertTrue(second.errors)

    def test_complete_engine_failure_is_failure(self):
        for mocker in self.stack:
            mocker.stop()
        with patch.object(tp, '_translate_tylax', return_value=''), \
             patch.object(tp, '_translate_pandoc_ast', return_value=''), \
             patch.object(tp, '_translate_pandoc_direct', return_value=''), \
             patch.object(tp, '_translate_regex', return_value=''):
            result = self.pipeline.old_to_new('\\section{Daily}')
        self.assertFalse(result.success)

    def test_compiling_candidate_with_untranslated_latex_is_refused(self):
        for mocker in self.stack:
            mocker.stop()
        with patch.object(tp, '_translate_tylax', return_value=r'Body \untranslated'), \
             patch.object(tp, '_translate_pandoc_ast', return_value=r'Body \untranslated'), \
             patch.object(tp, '_translate_pandoc_direct', return_value=r'Body \untranslated'), \
             patch.object(tp, '_translate_regex', return_value=r'Body \untranslated'), \
             patch.object(tp, '_typst_compiles', return_value=True):
            result = self.pipeline.old_to_new(r'\begin{document}Body\end{document}')
        self.assertFalse(result.success)
        self.assertTrue(any('even though the candidate compiles' in error
                            for error in result.errors))

    def test_lost_body_block_tries_next_engine_at_original_position(self):
        source = ('\\begin{document}\n\\section{Intro}\nBefore.\n'
                  '% @TYPST-PASSTHROUGH\n% #set text(fill: red)\n'
                  '% @END-TYPST-PASSTHROUGH\n\\section{Later}\nAfter.\n'
                  '\\end{document}')
        with patch.object(tp, '_translate_tylax', return_value='= Intro\nBefore.\n= Later\nAfter.'), \
             patch.object(tp, '_translate_pandoc_ast', return_value='= Intro\nBefore.\nTYPSTPASSTHROUGH0MARK\n= Later\nAfter.'), \
             patch.object(tp, '_typst_compiles', return_value=True):
            result = self.pipeline.old_to_new(source)
        self.assertTrue(result.success, result.errors)
        self.assertEqual(result.metadata['engine'], 'pandoc_ast')
        self.assertLess(result.content.index('Before.'), result.content.index('#set text(fill: red)'))
        self.assertLess(result.content.index('#set text(fill: red)'), result.content.index('= Later'))

    def test_lost_body_block_is_not_silently_relocated(self):
        source = ('\\begin{document}\n\\section{Intro}\nBefore.\n'
                  '% @TYPST-PASSTHROUGH\n% #set text(fill: red)\n'
                  '% @END-TYPST-PASSTHROUGH\nAfter.\n\\end{document}')
        with patch.object(tp, '_translate_tylax', return_value='= Intro\nBefore.\nAfter.'), \
             patch.object(tp, '_translate_pandoc_ast', return_value='= Intro\nBefore.\nAfter.'), \
             patch.object(tp, '_translate_pandoc_direct', return_value='= Intro\nBefore.\nAfter.'), \
             patch.object(tp, '_translate_regex', return_value='= Intro\nBefore.\nAfter.'):
            result = self.pipeline.old_to_new(source)
        self.assertFalse(result.success)
        self.assertTrue(any('lost its position' in error for error in result.errors))

    def test_missing_later_leading_block_is_not_reordered(self):
        with self.assertRaises(tp.ConversionError):
            tp._deliver_passthrough('TYPSTPASSTHROUGH0MARK\n= Body',
                                    ['#set text(fill: red)', '#set text(fill: blue)'], {0, 1})

    def test_unsupported_lists_and_unprotected_flags_refuse(self):
        for source in ['curl --fail https://example.org']:
            with self.subTest(source=source), self.assertRaises(tp.ConversionError):
                self.pipeline.old_to_new(source)

    def test_latex_dash_guard_ignores_comments_and_inline_code(self):
        for source in (
            "% Example command: curl --fail\nOrdinary text.",
            r"\verb|curl --fail|",
            r"\lstinline[language=sh]!curl --fail!",
            r"\mintinline{sh}|curl --fail|",
            r"\mint{sh}+curl --fail+",
        ):
            with self.subTest(source=source):
                tp._check_demo_subset(source, latex=True)

    def test_tikz_line_operator_gets_a_specific_unsupported_feature_error(self):
        source = r"\begin{tikzpicture}\draw (0,0) -- (1,1);\end{tikzpicture}"
        with self.assertRaisesRegex(tp.ConversionError, "TikZ diagrams are not translated"):
            tp._check_demo_subset(source, latex=True)

    def test_low_level_typst_adapter_also_refuses_tikz(self):
        # The product pipeline refuses TikZ before any engine. The low-level
        # regex adapter must not silently pass (and mangle) the drawing when
        # called directly.
        from compat_layer.adapters.typst import TypstAdapter
        source = r"\begin{tikzpicture}\draw (0,0) -- (1,1);\end{tikzpicture}"
        result = TypstAdapter().old_to_new(source)
        self.assertFalse(result.success)
        self.assertTrue(any("TikZ diagrams are not translated" in e for e in result.errors))
        self.assertEqual(result.content, "")


class TypstDefinedFunctionTests(unittest.TestCase):
    def setUp(self):
        self.pipeline = tp.TypstPipeline(verbose=False)

    def test_document_defined_block_function_and_call_survive_edit_cycle(self):
        definition = "#let warning(body) = block(fill: luma(245), inset: 8pt, body)"
        invocation = "#warning[Restart after applying the update.]"
        source = (
            definition + "\n" + invocation
            + "\n= Maintenance Plan\n\nService status: ready.\n"
        )
        marked, regions = self.pipeline.mark_unrepresentable(source)
        self.assertEqual(regions, [definition, invocation])
        self.assertEqual(self.pipeline.mark_unrepresentable(marked)[0], marked)

        view = self.pipeline.new_to_old(marked)
        self.assertTrue(view.success, view.errors)
        self.assertIn("Service status: ready.", view.content)
        delivered = self.pipeline.old_to_new(
            view.content.replace("Service status: ready.", "Service status: verified.")
        )
        self.assertTrue(delivered.success, delivered.errors)
        self.assertTrue(delivered.metadata["compiles"])
        self.assertIn(definition, delivered.content)
        self.assertIn(invocation, delivered.content)
        self.assertIn("Service status: verified.", delivered.content)

    def test_inline_custom_function_call_is_refused_instead_of_flattened(self):
        source = (
            "#let warning(body) = block(fill: luma(245), body)\n"
            "Status: #warning[restart required].\n"
        )
        with self.assertRaisesRegex(tp.ConversionError, "inline call.*warning"):
            self.pipeline.mark_unrepresentable(source)

    def test_examples_in_comments_and_raw_text_are_not_mistaken_for_calls(self):
        source = (
            "#let note(body) = block(body)\n"
            "// #note[comment example]\n"
            "`#note[raw example]`\n"
            "#note[actual block]\n"
        )
        marked, regions = self.pipeline.mark_unrepresentable(source)
        self.assertEqual(regions, ["#let note(body) = block(body)", "#note[actual block]"])


class RawTests(unittest.TestCase):
    def test_single_file_graphics_refuse_instead_of_turning_into_placeholder(self):
        source = (
            r"\documentclass{article}\usepackage{graphicx}\begin{document}"
            r"Figure: \includegraphics[width=1cm]{figure.svg}.\end{document}"
        )
        with self.assertRaisesRegex(tp.ConversionError, "multi-file project"):
            tp.TypstPipeline(verbose=False).old_to_new(source, filepath="paper.tex")

    def test_graphics_examples_in_comments_and_verbatim_are_ignored_by_guard(self):
        source = (
            r"% \includegraphics{commented.png}" + "\n"
            + r"\begin{verbatim}\includegraphics{literal.png}\end{verbatim}" + "\n"
            + r"\verb|\includegraphics{inline.png}|"
        )
        tp._refuse_unresolved_single_file_graphics(source)

    def test_common_latex_listing_environments_project_as_raw_code(self):
        source = (
            "\\begin{minted}{sh}\n"
            "curl --fail\n"
            "\\end{minted}\n"
            "\\begin{lstlisting}[language=python]\n"
            "print('hello')\n"
            "\\end{lstlisting}"
        )
        extracted, blocks = tp._extract_raw(source, latex=True)
        self.assertEqual(len(blocks), 2)
        self.assertIn("```sh\ncurl --fail\n```", blocks[0])
        self.assertIn("```python\nprint('hello')\n```", blocks[1])
        self.assertNotIn("\\begin{minted}", extracted)
        self.assertNotIn("\\begin{lstlisting}", extracted)

    def test_unmapped_listing_options_are_refused_explicitly(self):
        source = "\\begin{minted}[linenos]{python}\nprint(1)\n\\end{minted}"
        with self.assertRaisesRegex(tp.ConversionError, "formatting options are not mapped"):
            tp._extract_raw(source, latex=True)

    def test_projection_is_real_verbatim_and_preserves_bytes(self):
        commands = 'curl --fail https://example.org/health\n\n  kubectl logs pod --tail=80 | sort'
        extracted, blocks = tp._extract_raw('```sh\n' + commands + '\n```', latex=False)
        projected = tp._restore_raw(extracted, blocks)
        self.assertEqual(projected, '\\begin{verbatim}\n' + commands + '\n\\end{verbatim}')
        extracted, blocks = tp._extract_raw(projected, latex=True)
        delivered = tp._restore_raw(extracted, blocks)
        self.assertEqual(delivered, '```\n' + commands + '\n```')

    def test_raw_placement_loss_and_duplicate_refuse(self):
        for translated in ['Body', '- ROSETTARAWBLOCK0MARK',
                           'ROSETTARAWBLOCK0MARK\nROSETTARAWBLOCK0MARK']:
            with self.subTest(translated=translated), self.assertRaises(tp.ConversionError):
                tp._restore_raw(translated, ['```\ncurl --fail\n```'])

    def test_raw_delimiters_and_unsafe_verbatim_refuse(self):
        for source in ['```sh\ncurl --fail', '  ```sh\ncurl --fail\n```',
                       '```\n\\end{verbatim}\n```']:
            with self.subTest(source=source), self.assertRaises(tp.ConversionError):
                tp._extract_raw(source, latex=False)


class MathbbProtectionTests(unittest.TestCase):
    def test_protects_only_active_simple_mathbb_atoms(self):
        source = (
            r"$\mathbb{N}$" + "\n"
            + r"% \mathbb{COMMENT}" + "\n"
            + r"\verb|\mathbb{VERBATIM}|"
        )
        protected, restore = tp._protect_latex_mathbb(source)
        self.assertEqual(len(restore), 1)
        self.assertIn(next(iter(restore)), protected)
        self.assertEqual(next(iter(restore.values())), "N")
        self.assertIn(r"% \mathbb{COMMENT}", protected)
        self.assertIn(r"\verb|\mathbb{VERBATIM}|", protected)

    def test_restores_inside_and_outside_math(self):
        marker = "9876543210123456789012345678901234567890123456789000000000"
        second = "9876543210123456789012345678901234567890123456789000000001"
        restored = tp._restore_latex_mathbb(
            f"${marker} + {second}^(n)$ and {marker}",
            {marker: "R", second: "N"},
        )
        self.assertEqual(restored,
                         '$bb("R") + bb("N")^(n)$ and $bb("R")$')

    def test_refuses_complex_or_malformed_active_arguments(self):
        for source in (r"$\mathbb{\mathbf{R}}$", r"$\mathbb R$"):
            with self.subTest(source=source), self.assertRaises(tp.ConversionError):
                tp._protect_latex_mathbb(source)


@unittest.skipUnless(tp.TYLAX_BIN.exists() and shutil.which('typst'), 'needs configured Tylax and Typst')
class RuntimeDemoTests(unittest.TestCase):
    def test_multirow_keeps_the_cell_span_and_all_table_contents(self):
        source = (r"\begin{tabular}{ll}\hline"
                  r"\multirow{2}{*}{Group A}&First\\&Second\\"
                  r"\hline Group B&Third\\\hline\end{tabular}")
        result = tp.TypstPipeline(verbose=False).old_to_new(source)
        self.assertTrue(result.success, result.errors)
        self.assertTrue(result.metadata["compiles"])
        self.assertIn("table.cell(rowspan: 2)[Group A]", result.content)
        for cell in ("First", "Second", "Group B", "Third"):
            with self.subTest(cell=cell):
                self.assertIn(f"[{cell}]", result.content)

    def test_mathbb_symbols_keep_their_meaning_and_compile_on_cache_hits(self):
        source = (
            r"\documentclass{article}\usepackage{amssymb}\begin{document}"
            r"The natural numbers are $\mathbb{N}$ and the reals are $\mathbb{R}^n$."
            r"\end{document}"
        )
        pipeline = tp.TypstPipeline(verbose=False)
        first = pipeline.old_to_new(source)
        self.assertTrue(first.success, first.errors)
        self.assertTrue(first.metadata["compiles"])
        self.assertIn('bb("N")', first.content)
        self.assertIn('bb("R")', first.content)
        self.assertNotIn("$NN$", first.content)
        self.assertNotIn("987654321012345", first.content)

        second = pipeline.old_to_new(source)
        self.assertTrue(second.success, second.errors)
        self.assertTrue(second.metadata["compiles"])
        self.assertTrue(second.metadata.get("cached"))
        self.assertEqual(second.content, first.content)

        familiar = pipeline.new_to_old(first.content)
        self.assertTrue(familiar.success, familiar.errors)
        self.assertIn(r"\mathbb{\text{N}}", familiar.content)
        edited = familiar.content.replace("natural numbers", "nonnegative integers")
        delivered = pipeline.old_to_new(edited)
        self.assertTrue(delivered.success, delivered.errors)
        self.assertTrue(delivered.metadata["compiles"])
        self.assertIn("nonnegative integers", delivered.content)
        self.assertIn('bb("N")', delivered.content)
        self.assertIn('bb("R")', delivered.content)
        self.assertNotIn("$NN$", delivered.content)
        self.assertNotIn("987654321012345", delivered.content)

    def test_inline_latex_verbatim_keeps_command_flags_as_literal_code(self):
        result = tp.TypstPipeline(verbose=False).old_to_new(r"\verb|curl --fail|")
        self.assertTrue(result.success, result.errors)
        self.assertIn("`curl --fail`", result.content)

    def test_minted_shell_listing_projects_and_compiles_as_a_typst_code_block(self):
        source = "\\begin{minted}{sh}\ncurl --fail https://example.org\n\\end{minted}"
        result = tp.TypstPipeline(verbose=False).old_to_new(source)
        self.assertTrue(result.success, result.errors)
        self.assertTrue(result.metadata["compiles"])
        self.assertIn("```sh\ncurl --fail https://example.org\n```", result.content)

    def test_tylax_dropped_preamble_block_is_preserved(self):
        source = ('\\documentclass{article}\n'
                  '% @TYPST-PASSTHROUGH\n% #set text(fill: red)\n'
                  '% @END-TYPST-PASSTHROUGH\n\\begin{document}\n'
                  '\\section{Intro}\nBody.\n\\end{document}\n')
        pipeline = tp.TypstPipeline(verbose=False)
        result = pipeline.old_to_new(source)
        self.assertTrue(result.success, result.errors)
        self.assertTrue(result.metadata['compiles'])
        self.assertEqual(result.content.count('#set text(fill: red)'), 1)
        self.assertLess(result.content.index('#set text(fill: red)'), result.content.index('= Intro'))
        self.assertNotIn('#set page(paper: "a4")', result.content)
        view = pipeline.new_to_old(result.content)
        self.assertTrue(view.success, view.errors)
        delivered = pipeline.old_to_new(view.content)
        self.assertTrue(delivered.success, delivered.errors)
        self.assertEqual(delivered.content.count('#set text(fill: red)'), 1)
    def test_nested_and_ordered_lists_use_pandoc_fragments_across_three_edits(self):
        source = ('#set page(margin: 2cm)\n= Runbook\n\n'
                  '+ Install\n+ Verify\n  - Compile\n  - Run tests\n\n'
                  '== Recovery\n\n- Restore the backup\n- Retry\n')
        expected = source.replace('Run tests', 'Run the full test suite')
        pipeline = tp.TypstPipeline(verbose=False)
        view = pipeline.new_to_old(source)
        self.assertTrue(view.success, view.errors)
        self.assertIn(r'\begin{enumerate}', view.content)
        self.assertIn(r'\begin{itemize}', view.content)
        self.assertIn('% ROSETTA-LIST-START 0 tight', view.content)
        self.assertIn('% ROSETTA-LIST-START 1 tight', view.content)
        self.assertEqual(view.metadata['list_fragments'], 2)

        current_source = source
        for before, after in [('Run tests', 'Run the full test suite'),
                              ('Install', 'Install dependencies'),
                              ('Retry', 'Retry after cleanup')]:
            current_view = pipeline.new_to_old(current_source)
            self.assertTrue(current_view.success, current_view.errors)
            self.assertIn('% ROSETTA-LIST-START 0 tight', current_view.content)
            edited_view = current_view.content.replace(before, after, 1)
            self.assertNotEqual(edited_view, current_view.content)
            expected = current_source.replace(before, after, 1)
            delivered = pipeline.old_to_new(edited_view)
            self.assertTrue(delivered.success, delivered.errors)
            self.assertTrue(delivered.metadata['compiles'])
            self.assertNotIn('ROSETTA-LIST-', delivered.content)
            self.assertEqual(self.query(delivered.content, 'enum'), self.query(expected, 'enum'))
            self.assertEqual(self.query(delivered.content, 'list'), self.query(expected, 'list'))
            current_source = delivered.content
        self.assertIn('Run the full test suite', current_source)
        self.assertIn('Install dependencies', current_source)
        self.assertIn('Retry after cleanup', current_source)

    def test_new_latex_nested_list_is_converted_by_pandoc(self):
        latex = (r'\section{Runbook}' + '\n' +
                 r'\begin{enumerate}' + '\n' + r'\item First' + '\n' +
                 r'\item Second' + '\n' + r'\begin{itemize}' + '\n' +
                 r'\item Nested' + '\n' + r'\end{itemize}' + '\n' +
                 r'\end{enumerate}' + '\n')
        result = tp.TypstPipeline(verbose=False).old_to_new(latex)
        self.assertTrue(result.success, result.errors)
        self.assertTrue(result.metadata['compiles'])
        self.assertIn('+ First', result.content)
        self.assertIn('+ Second', result.content)
        self.assertIn('- Nested', result.content)

    def test_code_fence_nested_in_list_survives_three_edits(self):
        source = ('= Service runbook\n\n'
                  '+ Inspect service\n\n'
                  '  ```sh\n'
                  '  systemctl status api\n'
                  '  journalctl -u api -n 50\n'
                  '  ```\n\n'
                  '+ Restart service\n')
        pipeline = tp.TypstPipeline(verbose=False)
        for old, new in [('50', '100'), ('Inspect', 'Check'),
                         ('Restart', 'Verify restart')]:
            view = pipeline.new_to_old(source)
            self.assertTrue(view.success, view.errors)
            self.assertIn(r'\begin{verbatim}', view.content)
            edited = view.content.replace(old, new, 1)
            self.assertNotEqual(edited, view.content)
            delivered = pipeline.old_to_new(edited)
            self.assertTrue(delivered.success, delivered.errors)
            self.assertTrue(delivered.metadata['compiles'])
            self.assertIn('```', delivered.content)
            self.assertIn(new, delivered.content)
            self.assertIn('journalctl -u api -n 100', delivered.content)
            source = delivered.content

    def test_function_form_ordered_and_bullet_lists_use_pandoc(self):
        source = ('= API\n\n#enum(start: 3, [First], [Second])\n\n'
                  '#list([alpha], [beta])\n')
        pipeline = tp.TypstPipeline(verbose=False)
        view = pipeline.new_to_old(source)
        self.assertTrue(view.success, view.errors)
        self.assertIn(r'\begin{enumerate}', view.content)
        self.assertIn(r'\setcounter{enumi}{2}', view.content)
        self.assertIn(r'\begin{itemize}', view.content)
        delivered = pipeline.old_to_new(view.content)
        self.assertTrue(delivered.success, delivered.errors)
        self.assertTrue(delivered.metadata['compiles'])
        def without_auto_item_number(value):
            if isinstance(value, list):
                return [without_auto_item_number(item) for item in value]
            if isinstance(value, dict):
                return {key: without_auto_item_number(item) for key, item in value.items()
                        if not (key == 'number' and item == 'auto')}
            return value
        self.assertEqual(without_auto_item_number(self.query(delivered.content, 'enum')),
                         without_auto_item_number(self.query(source, 'enum')))
        self.assertIn('- alpha', delivered.content)
        self.assertIn('- beta', delivered.content)

        current = delivered.content
        for before, after in [('First', 'First revised'), ('beta', 'beta revised')]:
            projected = pipeline.new_to_old(current)
            self.assertTrue(projected.success, projected.errors)
            self.assertIn('% ROSETTA-LIST-START 0 tight', projected.content)
            edited = projected.content.replace(before, after, 1)
            self.assertNotEqual(edited, projected.content)
            current = pipeline.old_to_new(edited).content
            self.assertTrue(tp._typst_compiles(current))
            if before == 'First':
                self.assertIn('First revised', current)
            else:
                self.assertIn('beta revised', current)

    def test_math_delimiters_and_following_prose_survive_three_rounds(self):
        from compat_layer.adapters.latex_preprocessor import preprocess
        def without_math_spaces(value):
            if isinstance(value, list):
                return [without_math_spaces(v) for v in value if v != {'func': 'space'}]
            if isinstance(value, dict):
                result = {k: without_math_spaces(v) for k, v in value.items()}
                if result.get('func') == 'mat' and 'delim' not in result:
                    result['delim'] = ['(', ')']
                return result
            return value
        latex = 'Before \\[x^2 + y^2 = z^2\\] after. And \\(x + y\\) end.'
        cleaned = preprocess(latex).content
        self.assertIn('\\]', cleaned)
        self.assertIn('$x + y$', cleaned)
        for formula in ('$x^2 + y^2 = z^2$', '$ sum_(i=1)^n i = (n (n+1)) / 2 $',
                        '$ mat(1, 2; 3, 4) $', '$ mat(delim: "[", 1, 2; 3, 4) $',
                        '$ mat(delim: #none, 1, 2; 3, 4) $'):
            with self.subTest(formula=formula):
                original = '= Report\n\nBefore ' + formula + ' after.\n\nReview marker alpha.\n'
                equations = without_math_spaces(self.query(original, 'math.equation'))
                source = original
                for before, after in [('alpha', 'bravo'), ('bravo', 'charlie'), ('charlie', 'delta')]:
                    pipeline = tp.TypstPipeline(verbose=False)
                    marked, _ = pipeline.mark_unrepresentable(source)
                    view = pipeline.new_to_old(marked)
                    self.assertTrue(view.success, view.errors)
                    self.assertIn('Review marker ' + before, view.content)
                    result = pipeline.old_to_new(view.content.replace('Review marker ' + before, 'Review marker ' + after))
                    self.assertTrue(result.success, result.errors)
                    self.assertTrue(result.metadata['compiles'])
                    self.assertIn('after.', result.content)
                    self.assertEqual(without_math_spaces(self.query(result.content, 'math.equation')), equations)
                    source = result.content

    def test_math_in_native_block_is_carried_through(self):
        pipeline = tp.TypstPipeline(verbose=False)
        source = ('= Report\n// @TYPST-PASSTHROUGH\n'
                  '$ x^2 + y^2 = z^2 $\n// @END-TYPST-PASSTHROUGH\n\nNotes.')
        view = pipeline.new_to_old(source)
        self.assertTrue(view.success, view.errors)
        result = pipeline.old_to_new(view.content)
        self.assertTrue(result.success, result.errors)
        self.assertIn('$ x^2 + y^2 = z^2 $', result.content)

    def test_multiple_matrices_keep_default_and_explicit_delimiters(self):
        source = '= Report\n\n$ mat(1, 2; 3, 4) + mat(delim: "[", 5, 6; 7, 8) $\n'
        pipeline = tp.TypstPipeline(verbose=False)
        view = pipeline.new_to_old(source)
        self.assertTrue(view.success, view.errors)
        self.assertIn('\\begin{pmatrix}', view.content)
        self.assertIn('\\begin{bmatrix}', view.content)
        target = pipeline.old_to_new(view.content)
        self.assertTrue(target.success, target.errors)
        self.assertTrue(target.metadata['compiles'])
        math = self.query(target.content, 'math.equation')
        children = math[0]['body'].get('children', [])
        matrices = [child for child in children if child.get('func') == 'mat']
        self.assertEqual([matrix.get('delim', ['(', ')']) for matrix in matrices], [['(', ')'], ['[', ']']])

    def test_matrix_mapping_mismatch_is_refused(self):
        with self.assertRaisesRegex(tp.ConversionError, 'Cannot reliably match'):
            tp._restore_default_matrix_delimiters('$mat(1,2;3,4)$', 'no matrix environment')

    def test_figure_is_preserved_as_native_source(self):
        pipeline = tp.TypstPipeline(verbose=False)
        # Keep the native figure self-contained: the pipeline's compile check
        # runs in an isolated temporary directory, so a relative image fixture
        # would be missing there and correctly cause delivery to be rejected.
        figure = '#figure(\n  rect(width: 2cm, height: 1cm),\n  caption: [A chart],\n)'
        marked, regions = pipeline.mark_unrepresentable('= Report\n\n' + figure + '\n\nText.')
        self.assertEqual(regions, [figure])
        projected = pipeline.new_to_old(marked)
        self.assertTrue(projected.success, projected.errors)
        delivered = pipeline.old_to_new(projected.content)
        self.assertTrue(delivered.success, delivered.errors)
        self.assertIn(figure, delivered.content)

    def test_real_identical_template_defaults_are_stable_over_six_rounds(self):
        directives = ['#set page(paper: "a4", margin: 2.4cm)',
                      '#set heading(numbering: "1.")',
                      '#set math.equation(numbering: "(1)")']
        for include_equation in (False, True):
            with self.subTest(include_equation=include_equation):
                authored = directives if include_equation else directives[:2]
                source = '\n'.join(authored) + '\n= Daily\nBody.\n== Recovery\nCheck.'
                for index in range(6):
                    pipeline = tp.TypstPipeline(verbose=False)
                    marked, _ = pipeline.mark_unrepresentable(source)
                    projected = pipeline.new_to_old(marked)
                    self.assertTrue(projected.success, projected.errors)
                    result = pipeline.old_to_new(projected.content)
                    self.assertTrue(result.success, result.errors)
                    self.assertTrue(result.metadata['compiles'])
                    self.assertEqual(result.content.count(tp._TYPST_MARK_START), len(authored))
                    for directive in authored:
                        self.assertEqual(result.content.count(directive), 1)
                    if not include_equation:
                        self.assertNotIn(directives[2], result.content)
                    if index:
                        self.assertEqual(result.content, source)
                    source = result.content

    def test_adjacent_native_directives_remain_separate(self):
        pipeline = tp.TypstPipeline(verbose=False)
        first = '#set page(paper: "a4")'
        second = '#show heading: it => {\n  text(fill: blue, it.body)\n}'
        source = first + '\n' + second + '\n= Daily\nBody.'
        marked, _ = pipeline.mark_unrepresentable(source)
        projected = pipeline.new_to_old(marked)
        self.assertTrue(projected.success, projected.errors)
        self.assertEqual(projected.content.count('% @TYPST-PASSTHROUGH'), 2)
        result = pipeline.old_to_new(projected.content)
        self.assertTrue(result.metadata['compiles'])
        self.assertEqual(result.content.count(first), 1)
        self.assertEqual(result.content.count(second), 1)

    def query(self, source, selector):
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / 'demo.typ'
            path.write_text(source, encoding='utf-8')
            result = subprocess.run(['typst', 'query', str(path), selector],
                                    capture_output=True, encoding='utf-8', timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

    def test_daily_document_edit_and_repeated_delivery(self):
        pipeline = tp.TypstPipeline(verbose=False)
        directive = '#show heading: it => {\n  text(fill: red, it.body)\n}'
        source = ('= Daily runbook\n' + directive + '\n== Recovery\n'
                  '- Check health\n- Record result\n\n'
                  '#table(columns: 2, [Service], [Status], [Gateway], [Ready])\n\n'
                  '```sh\ncurl --fail https://example.org/health\n'
                  'kubectl logs pod --tail=80\n```\n')
        self.assertTrue(tp._typst_compiles(source))
        for round_number in range(3):
            marked, _ = pipeline.mark_unrepresentable(source)
            view = pipeline.new_to_old(marked)
            self.assertTrue(view.success, view.errors)
            self.assertIn('\\begin{verbatim}', view.content)
            self.assertNotIn('```', view.content)
            edited = view.content.replace('--tail=80', '--tail=120')
            delivered = pipeline.old_to_new(edited)
            self.assertTrue(delivered.success, delivered.errors)
            self.assertTrue(delivered.metadata['compiles'])
            self.assertTrue(tp._typst_compiles(delivered.content))
            self.assertEqual(delivered.content.count(directive), 1)
            self.assertLess(delivered.content.index('= Daily'), delivered.content.index(directive))
            self.assertLess(delivered.content.index(directive), delivered.content.index('== Recovery'))
            self.assertIn('curl --fail https://example.org/health', delivered.content)
            self.assertIn('kubectl logs pod --tail=120', delivered.content)
            self.assertIn('#table(', delivered.content)
            self.assertIn('- Check health', delivered.content)
            cached = pipeline.old_to_new(edited)
            self.assertTrue(cached.metadata['compiles'])
            self.assertEqual(cached.content, delivered.content)
            if round_number > 0:
                self.assertEqual(delivered.content, source)
            source = delivered.content
        raw = self.query(source, 'raw')
        self.assertEqual(len(raw), 1)
        self.assertTrue(raw[0]['block'])
        self.assertEqual(raw[0]['text'], 'curl --fail https://example.org/health\nkubectl logs pod --tail=120')
        self.assertEqual([h['level'] for h in self.query(source, 'heading')], [1, 2])
        self.assertEqual(len(self.query(source, 'list')), 1)
        self.assertEqual(len(self.query(source, 'table')), 1)

    def test_real_multiline_set_remains_single_and_idempotent(self):
        pipeline = tp.TypstPipeline(verbose=False)
        directive = '#set text(\n  size: 11pt,\n  fill: black,\n)'
        source = directive + '\n= Daily\nBody.'
        for index in range(2):
            marked, _ = pipeline.mark_unrepresentable(source)
            view = pipeline.new_to_old(marked)
            result = pipeline.old_to_new(view.content)
            self.assertTrue(result.metadata['compiles'])
            self.assertEqual(result.content.count(directive), 1)
            self.assertLess(result.content.index(directive), result.content.index('= Daily'))
            if index:
                self.assertEqual(source, result.content)
            source = result.content

    def test_real_invalid_preserved_code_is_never_claimed_compilable(self):
        pipeline = tp.TypstPipeline(verbose=False)
        source = '\\section{Daily}\n% @TYPST-PASSTHROUGH\n% #show heading: it => {\n% @END-TYPST-PASSTHROUGH\nBody'
        for _ in range(2):
            result = pipeline.old_to_new(source)
            self.assertFalse(result.success)
            self.assertNotIn('compiles', result.metadata)
            self.assertTrue(any('Nothing was delivered' in error for error in result.errors))


if __name__ == '__main__':
    unittest.main()
