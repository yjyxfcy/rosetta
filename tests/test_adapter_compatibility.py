"""Compatibility regressions independent of paper fixtures."""
import unittest

from compat_layer.adapters.eda import _protect_property_checks, _extract_passthrough
from compat_layer.adapters.typst_pipeline import (
    _post_process_citations, _boxed_rule_figures, _restore_generated_references,
)


class ProjectionTests(unittest.TestCase):
    def test_local_citation_in_footnote(self):
        tex = r"\cite{a}\begin{thebibliography}{1}\bibitem{a}First.\end{thebibliography}"
        out = _post_process_citations("#outline()\n#footnote[See @a.]", tex)
        self.assertIn("#footnote[See #[#show ref.where", out)
        self.assertIn("@bib-a]", out)
        self.assertIn("1. First. <bib-a>", out)

    def test_boxed_rule_dimensions(self):
        blocks = []
        _boxed_rule_figures(r"\begin{figure}\fbox{\rule{6cm}{12mm}}\caption{Chart}\label{plot}\end{figure}", blocks)
        self.assertEqual(len(blocks), 1)
        self.assertIn("width: 6cm, height: 12mm, fill: black", blocks[0])
        self.assertEqual(_restore_generated_references("Figure [plot]", r"\ref{plot}", blocks), "@plot")

    def test_preserve_named_check(self):
        original = "property valid;\n @(posedge clk) ok;\nendproperty\ncheck_ok: assert property (valid);"
        lowered = original.replace("ok;", "ok")
        view, n = _protect_property_checks(original, lowered)
        self.assertEqual(n, 1)
        self.assertEqual(_extract_passthrough(view)[1], [original])
        self.assertEqual(_protect_property_checks(original, lowered.replace("posedge", "negedge"))[1], 0)

    def test_parenthesized_bitwise_or_is_not_a_task_call(self):
        from compat_layer.adapters.eda import _lift_unknown_call
        self.assertIsNone(_lift_unknown_call("out = (a >> b) | (a << c);"))
        self.assertEqual(_lift_unknown_call("if (en) update(out);"), "update")
