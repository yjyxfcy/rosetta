import unittest

from compat_layer.adapters.typst_pipeline import (
    _collapse_latex_heading_argument_leading_space,
)


class TypstWhitespaceTests(unittest.TestCase):
    def test_tylax_heading_brace_space_is_removed_without_touching_title_spacing(self):
        source = (
            "\\subsection{ Review-ready}\n"
            "\\section*{  A title with internal spacing}\n"
            "\\textbf{ Keep this spacing}\n"
        )
        expected = (
            "\\subsection{Review-ready}\n"
            "\\section*{A title with internal spacing}\n"
            "\\textbf{ Keep this spacing}\n"
        )
        self.assertEqual(
            _collapse_latex_heading_argument_leading_space(source), expected
        )


if __name__ == "__main__":
    unittest.main()
