from pathlib import Path
import os
import shutil
import subprocess
import struct
import tempfile
import unittest
import zlib
from unittest.mock import patch

from compat_layer.interface import TranslationResult
from compat_layer.latex_project import (ProjectResult, convert_latex_project,
                                        convert_typst_project, write_project,
                                        _normalise_tylax_figure_widths)
from compat_layer.adapters.typst_pipeline import TYLAX_BIN, TypstPipeline


def _png_1x1() -> bytes:
    def chunk(kind: bytes, payload: bytes) -> bytes:
        body = kind + payload
        return struct.pack(">I", len(payload)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00\xff"))
            + chunk(b"IEND", b""))


class FakePipeline:
    @staticmethod
    def old_to_new(text, filepath=""):
        return TranslationResult.ok(text.replace(r"\section", "="), method="test")

    @staticmethod
    def _project_compiles(files, entrypoint):
        return entrypoint in files and all(bool(value) for value in files.values()), "fake compile"

    @staticmethod
    def new_to_old(text, filepath=""):
        if text.startswith("= "):
            title, _, rest = text[2:].partition("\n")
            text = r"\section{" + title + "}" + ("\n" + rest if rest else "")
        return TranslationResult.ok(text)


class LatexProjectTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def put(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text, encoding="utf-8")
        return path

    def test_tectonic_missing_bundle_is_reported_as_unavailable(self):
        completed = subprocess.CompletedProcess(
            args=["tectonic"], returncode=1, stdout="",
            stderr="This bundle isn't cached, and we couldn't get it from the internet.",
        )
        with patch("compat_layer.latex_project.shutil.which",
                   side_effect=lambda name: "tectonic.exe" if name == "tectonic" else None), \
             patch("compat_layer.latex_project.subprocess.run", return_value=completed):
            from compat_layer.latex_project import _compile_latex_project
            result, diagnostic = _compile_latex_project({"main.tex": r"\documentclass{article}"}, "main.tex")
        self.assertIsNone(result)
        self.assertIn("compilation was unavailable", diagnostic)

    def test_tectonic_cache_permission_error_is_reported_as_unavailable(self):
        completed = subprocess.CompletedProcess(
            args=["tectonic"], returncode=1, stdout="",
            stderr=("warning: couldn't open font cache file for writing; "
                    "caused by: 拒绝访问 (os error 5)"),
        )
        with patch("compat_layer.latex_project.shutil.which",
                   side_effect=lambda name: "tectonic.exe" if name == "tectonic" else None), \
             patch("compat_layer.latex_project.subprocess.run", return_value=completed):
            from compat_layer.latex_project import _compile_latex_project
            result, diagnostic = _compile_latex_project(
                {"main.tex": r"\documentclass{article}"}, "main.tex"
            )
        self.assertIsNone(result)
        self.assertIn("cache", diagnostic)
        self.assertIn("compilation was unavailable", diagnostic)

    def test_tectonic_latex_syntax_error_remains_a_compile_failure(self):
        completed = subprocess.CompletedProcess(
            args=["tectonic"], returncode=1, stdout="",
            stderr="! Undefined control sequence.",
        )
        with patch("compat_layer.latex_project.shutil.which",
                   side_effect=lambda name: "tectonic.exe" if name == "tectonic" else None), \
             patch("compat_layer.latex_project.subprocess.run", return_value=completed):
            from compat_layer.latex_project import _compile_latex_project
            result, diagnostic = _compile_latex_project({"main.tex": r"\documentclass{article}"}, "main.tex")
        self.assertIs(result, False)
        self.assertIn("Undefined control sequence", diagnostic)

    def test_nested_input_and_import_graph_becomes_relative_typst_includes(self):
        entry = self.put("paper.tex", r"\begin{document}\input{chapters/intro}\import{chapters/}{methods}\end{document}")
        self.put("chapters/intro.tex", r"\section{Intro}Text")
        self.put("chapters/methods.tex", r"\input{parts/details}\section{Methods}")
        self.put("chapters/parts/details.tex", "Details")
        result = convert_latex_project(entry, pipeline=FakePipeline())
        self.assertTrue(result.success, result.errors)
        self.assertEqual(set(result.files), {
            "paper.typ", "chapters/intro.typ", "chapters/methods.typ", "chapters/parts/details.typ"
        })
        self.assertIn('#include "chapters/intro.typ"', result.files["paper.typ"])
        self.assertIn('#include "chapters/methods.typ"', result.files["paper.typ"])
        self.assertIn('#include "parts/details.typ"', result.files["chapters/methods.typ"])

    def test_subimport_resolves_relative_to_importing_file(self):
        entry = self.put("paper.tex", r"\import{chapters/}{main}")
        self.put("chapters/main.tex", r"\subimport{parts/}{detail}")
        self.put("chapters/parts/detail.tex", r"\input{shared}\includegraphics{plot}")
        self.put("chapters/shared.tex", "Previous import directory")
        self.put("shared.tex", "Project root fallback")
        self.put("chapters/plot.png", "PREVIOUS IMPORT IMAGE")
        self.put("plot.png", "PROJECT ROOT IMAGE")
        result = convert_latex_project(entry, pipeline=FakePipeline())
        self.assertTrue(result.success, result.errors)
        self.assertIn('#include "parts/detail.typ"', result.files["chapters/main.typ"])
        self.assertIn('#include "../shared.typ"', result.files["chapters/parts/detail.typ"])
        self.assertIn('#image("../plot.png")', result.files["chapters/parts/detail.typ"])
        self.assertEqual(result.files["chapters/plot.png"], b"PREVIOUS IMPORT IMAGE")
        self.assertNotIn("plot.png", result.files)

    def test_plain_input_uses_project_search_path_for_nested_sources_and_graphics(self):
        entry = self.put("paper.tex", r"\input{chapters/main}")
        self.put("chapters/main.tex", r"\input{shared}\includegraphics{plot}")
        self.put("shared.tex", "Project-level child")
        self.put("chapters/shared.tex", "Shadow child")
        self.put("plot.png", "PROJECT IMAGE")
        self.put("chapters/plot.png", "SHADOW IMAGE")

        result = convert_latex_project(entry, pipeline=FakePipeline())

        self.assertTrue(result.success, result.errors)
        self.assertIn('#include "../shared.typ"', result.files["chapters/main.typ"])
        self.assertIn('#image("../plot.png")', result.files["chapters/main.typ"])
        self.assertEqual(result.files["plot.png"], b"PROJECT IMAGE")
        self.assertNotIn("chapters/plot.png", result.files)

    def test_imported_file_prefers_its_directory_for_nested_sources_and_graphics(self):
        entry = self.put("paper.tex", r"\import{chapters/}{main}")
        self.put("chapters/main.tex", r"\input{shared}\includegraphics{plot}")
        self.put("shared.tex", "Project-level child")
        self.put("chapters/shared.tex", "Imported child")
        self.put("plot.png", "PROJECT IMAGE")
        self.put("chapters/plot.png", "IMPORTED IMAGE")

        result = convert_latex_project(entry, pipeline=FakePipeline())

        self.assertTrue(result.success, result.errors)
        self.assertIn('#include "shared.typ"', result.files["chapters/main.typ"])
        self.assertIn('#image("plot.png")', result.files["chapters/main.typ"])
        self.assertEqual(result.files["chapters/plot.png"], b"IMPORTED IMAGE")
        self.assertNotIn("plot.png", result.files)

    def test_plain_input_resolves_bibliography_from_project_root(self):
        entry = self.put("paper.tex", r"\input{chapters/results}")
        self.put("chapters/results.tex",
                 r"\addbibresource{refs.bib}\cite{rootref}\printbibliography")
        root_bib = "@book{rootref, title={Project reference}}"
        shadow_bib = "@book{chapterref, title={Chapter reference}}"
        self.put("refs.bib", root_bib)
        self.put("chapters/refs.bib", shadow_bib)

        result = convert_latex_project(entry, pipeline=FakePipeline())

        self.assertTrue(result.success, result.errors)
        self.assertEqual(result.files["refs.bib"], root_bib.encode())
        self.assertNotIn("chapters/refs.bib", result.files)
        self.assertIn('#bibliography("../refs.bib")', result.files["chapters/results.typ"])

    def test_import_context_resolves_bibliography_before_project_root(self):
        entry = self.put("paper.tex", r"\import{chapters/}{results}")
        self.put("chapters/results.tex",
                 r"\addbibresource{refs.bib}\cite{chapterref}\printbibliography")
        root_bib = "@book{rootref, title={Project reference}}"
        imported_bib = "@book{chapterref, title={Chapter reference}}"
        self.put("refs.bib", root_bib)
        self.put("chapters/refs.bib", imported_bib)

        result = convert_latex_project(entry, pipeline=FakePipeline())

        self.assertTrue(result.success, result.errors)
        self.assertEqual(result.files["chapters/refs.bib"], imported_bib.encode())
        self.assertNotIn("refs.bib", result.files)
        self.assertIn('#bibliography("refs.bib")', result.files["chapters/results.typ"])

    def test_include_preserves_page_boundary(self):
        entry = self.put("paper.tex", r"\include{chapter}")
        self.put("chapter.tex", "Body")
        result = convert_latex_project(entry, pipeline=FakePipeline())
        self.assertTrue(result.success, result.errors)
        self.assertIn('#pagebreak()\n#include "chapter.typ"\n#pagebreak()', result.files["paper.typ"])

    def test_includeonly_is_refused_instead_of_compiling_extra_chapters(self):
        entry = self.put("paper.tex", r"\includeonly{chapter-a}\include{chapter-a}\include{chapter-b}")
        self.put("chapter-a.tex", "Selected")
        self.put("chapter-b.tex", "Not selected")
        result = convert_latex_project(entry, pipeline=FakePipeline())
        self.assertFalse(result.success)
        self.assertFalse(result.files)
        self.assertIn(r"\includeonly changes which chapters", result.errors[0])

    def test_includeonly_in_comment_or_verbatim_is_ignored(self):
        entry = self.put(
            "paper.tex",
            "% \\includeonly{chapter-a}\n"
            "\\begin{verbatim}\n\\includeonly{chapter-b}\n\\end{verbatim}\n"
            "\\begin{document}\\end{document}",
        )
        result = convert_latex_project(entry, pipeline=FakePipeline())
        self.assertTrue(result.success, result.errors)

    def test_missing_dependency_fails_whole_plan(self):
        entry = self.put("paper.tex", r"\input{missing}")
        result = convert_latex_project(entry, pipeline=FakePipeline())
        self.assertFalse(result.success)
        self.assertFalse(result.files)
        self.assertIn("included file not found", result.errors[0])

    def test_graphics_and_bibliography_files_are_included_in_project_map(self):
        entry = self.put("paper.tex", r"\includegraphics{figs/plot}\addbibresource{refs.bib}")
        self.put("figs/plot.png", "fake-image-bytes")
        self.put("refs.bib", "@book{sample, title={Sample}}")
        result = convert_latex_project(entry, pipeline=FakePipeline())
        self.assertTrue(result.success, result.errors)
        self.assertEqual(result.files["figs/plot.png"], b"fake-image-bytes")
        self.assertIn(b"@book", result.files["refs.bib"])
        self.assertIn('#image("figs/plot.png")', result.files["paper.typ"])

    def test_entrypoint_graphicspath_is_inherited_by_included_chapters(self):
        entry = self.put(
            "paper.tex",
            r"\graphicspath{{figures/}}\input{chapters/results}",
        )
        self.put("chapters/results.tex", r"\includegraphics{plot}")
        self.put("figures/plot.png", "figure-bytes")
        result = convert_latex_project(entry, pipeline=FakePipeline())
        self.assertTrue(result.success, result.errors)
        self.assertEqual(set(result.files), {
            "paper.typ", "chapters/results.typ", "figures/plot.png"
        })
        self.assertIn('#image("../figures/plot.png")', result.files["chapters/results.typ"])
        self.assertEqual(result.files["figures/plot.png"], b"figure-bytes")

    def test_common_graphic_dimensions_round_trip_and_unknown_options_refuse(self):
        tex = self.put("paper.tex", r"\includegraphics[width=0.5\textwidth,height=3cm,keepaspectratio]{plot.png}")
        self.put("plot.png", _png_1x1())
        forward = convert_latex_project(tex, pipeline=FakePipeline())
        self.assertTrue(forward.success, forward.errors)
        self.assertIn('#image("plot.png", width: 50%, height: 3cm)', forward.files["paper.typ"])

        typ = self.put("paper.typ", '#image("plot.png", width: 50%, height: 3cm)')
        backward = convert_typst_project(typ, pipeline=FakePipeline())
        self.assertTrue(backward.success, backward.errors)
        self.assertIn(r"\includegraphics[width=0.5\linewidth,height=3cm]{plot.png}",
                      backward.files["paper.tex"])

        tex.write_text(r"\includegraphics[clip,trim=1cm 0 0 0]{plot.png}", encoding="utf-8")
        unsupported_tex = convert_latex_project(tex, pipeline=FakePipeline())
        self.assertFalse(unsupported_tex.success)
        self.assertIn("unsupported includegraphics option", unsupported_tex.errors[0])
        typ.write_text('#image("plot.png", fit: "cover")', encoding="utf-8")
        unsupported_typ = convert_typst_project(typ, pipeline=FakePipeline())
        self.assertFalse(unsupported_typ.success)
        self.assertIn("unsupported or duplicate Typst image option", unsupported_typ.errors[0])

    def test_malformed_tylax_nested_percent_width_is_repaired_only_in_generated_shape(self):
        source = (
            r"\includegraphics[width=[80%]]{runtime.png} "
            r"\includegraphics[width=80%]{other.png}"
        )
        self.assertEqual(
            _normalise_tylax_figure_widths(source),
            r"\includegraphics[width=0.80\textwidth]{runtime.png} "
            r"\includegraphics[width=80%]{other.png}",
        )

    def test_graphicspath_directories_are_searched_and_copied(self):
        entry = self.put("paper.tex", r"\graphicspath{{images/}}\includegraphics{plot}")
        self.put("images/plot.pdf", "%PDF-1.4")
        result = convert_latex_project(entry, pipeline=FakePipeline())
        self.assertTrue(result.success, result.errors)
        self.assertEqual(result.files["images/plot.pdf"], b"%PDF-1.4")
        self.assertIn('#image("images/plot.pdf")', result.files["paper.typ"])

    def test_imported_graphicspath_can_walk_up_within_the_project_root(self):
        entry = self.put("paper.tex", r"\import{chapters/}{results}")
        self.put("chapters/results.tex",
                 r"\graphicspath{{../figures/}}\includegraphics{plot}")
        self.put("figures/plot.png", "shared project figure")

        result = convert_latex_project(entry, pipeline=FakePipeline())

        self.assertTrue(result.success, result.errors)
        self.assertEqual(result.files["figures/plot.png"], b"shared project figure")
        self.assertIn('#image("../figures/plot.png")', result.files["chapters/results.typ"])

    def test_imported_graphicspath_cannot_escape_the_project_root(self):
        entry = self.put("paper.tex", r"\import{chapters/}{results}")
        self.put("chapters/results.tex",
                 r"\graphicspath{{../../outside/}}\includegraphics{plot}")

        result = convert_latex_project(entry, pipeline=FakePipeline())

        self.assertFalse(result.success)
        self.assertFalse(result.files)
        self.assertIn("graphicspath directory escapes the project root", result.errors[0])

    def test_common_biblatex_citation_commands_map_to_typst(self):
        entry = self.put("paper.tex", r"\addbibresource{refs.bib}\begin{document}A \cite{sample}. B \textcite{sample}.\printbibliography\end{document}")
        self.put("refs.bib", "@book{sample, title={Sample}}")
        result = convert_latex_project(entry, pipeline=FakePipeline())
        self.assertTrue(result.success, result.errors)
        output = result.files["paper.typ"]
        self.assertIn("#cite(<sample>)", output)
        self.assertIn('#cite(<sample>, form: "prose")', output)
        self.assertIn('#bibliography("refs.bib")', output)

    def test_natbib_citations_preserve_prenotes_postnotes_and_forms(self):
        entry = self.put(
            "paper.tex",
            r"\addbibresource{refs.bib}\begin{document}"
            r"\citep[see][p.~10]{sample} and \citet[pp.~11--12]{sample}."
            r"\end{document}",
        )
        self.put("refs.bib", "@book{sample, title={Sample}}")

        result = convert_latex_project(entry, pipeline=FakePipeline())

        self.assertTrue(result.success, result.errors)
        output = result.files["paper.typ"]
        self.assertIn("see #cite(<sample>, supplement: [p.\u00a010])", output)
        self.assertIn(
            '#cite(<sample>, supplement: [pp.\u00a011--12], form: "prose")',
            output,
        )

    def test_unsupported_citation_commands_are_refused_instead_of_rendering_keys(self):
        entry = self.put(
            "paper.tex",
            r"\addbibresource{refs.bib}\begin{document}A \footcite{sample}.\end{document}",
        )
        self.put("refs.bib", "@book{sample, title={Sample}}")

        result = convert_latex_project(entry, pipeline=FakePipeline())

        self.assertFalse(result.success)
        self.assertFalse(result.files)
        self.assertIn("\\footcite", result.errors[0])

    def test_missing_citation_key_fails_before_project_is_accepted(self):
        entry = self.put("paper.tex", r"\cite{absent}")
        self.put("refs.bib", "@book{present, title={Present}}")
        self.put("paper-extra.tex", "")
        # Register the local database so the key check can distinguish a missing
        # entry from a project that simply omitted its bibliography declaration.
        entry.write_text(r"\addbibresource{refs.bib}\citep{absent}", encoding="utf-8")
        result = convert_latex_project(entry, pipeline=FakePipeline())
        self.assertFalse(result.success)
        self.assertFalse(result.files)
        self.assertIn("absent", result.errors[0])

    def test_missing_graphics_resource_fails_the_project(self):
        entry = self.put("paper.tex", r"\includegraphics{missing-image}")
        result = convert_latex_project(entry, pipeline=FakePipeline())
        self.assertFalse(result.success)
        self.assertFalse(result.files)
        self.assertIn("graphics resource not found", result.errors[0])

    @unittest.skipUnless(
        TYLAX_BIN.exists()
        and Path(os.environ.get("ROSETTA_TYPST") or shutil.which("typst") or "typst").exists(),
        "needs configured Tylax and Typst",
    )
    def test_real_project_conversion_stages_and_compiles_local_graphics(self):
        entry = self.put(
            "paper.tex",
            r"\documentclass{article}\usepackage{graphicx}\begin{document}"
            r"Figure: \includegraphics[width=1cm]{figure.png}.\end{document}",
        )
        image = _png_1x1()
        (self.root / "figure.png").write_bytes(image)

        result = convert_latex_project(entry, pipeline=TypstPipeline(verbose=False))

        self.assertTrue(result.success, result.errors)
        self.assertEqual(result.entrypoint, "paper.typ")
        self.assertIn('#image("figure.png", width: 1cm)', result.files["paper.typ"])
        self.assertEqual(result.files["figure.png"], image)

    def test_materialize_is_atomic_and_refuses_to_overwrite(self):
        destination = self.root / "out"
        result = ProjectResult(True, files={"main.typ": "= Main", "asset.bin": b"bytes"},
                               entrypoint="main.typ")
        written = write_project(result, destination)
        self.assertEqual((written / "asset.bin").read_bytes(), b"bytes")
        self.assertEqual((written / "main.typ").read_text(encoding="utf-8"), "= Main")
        with self.assertRaises(FileExistsError):
            write_project(result, destination)
        self.assertEqual((written / "asset.bin").read_bytes(), b"bytes")

    def test_materialize_rejects_windows_absolute_and_traversal_paths(self):
        absolute_outside = str(self.root.parent / "outside.txt")
        for unsafe in (absolute_outside, "../outside.txt", "nested/../../outside.txt"):
            with self.subTest(path=unsafe):
                destination = self.root / ("out-" + str(len(list(self.root.iterdir()))))
                result = ProjectResult(True, files={unsafe: "no"}, entrypoint="main.typ")
                with self.assertRaises(ValueError):
                    write_project(result, destination)
                self.assertFalse(destination.exists())

    def test_traversal_and_dynamic_paths_are_rejected(self):
        entry = self.put("paper.tex", r"\input{../outside}")
        self.assertFalse(convert_latex_project(entry, pipeline=FakePipeline()).success)
        entry.write_text(r"\input{chapter\name}", encoding="utf-8")
        result = convert_latex_project(entry, pipeline=FakePipeline())
        self.assertFalse(result.success)
        self.assertFalse(result.files)

    def test_cycles_are_rejected(self):
        entry = self.put("paper.tex", r"\input{chapter}")
        self.put("chapter.tex", r"\input{paper}")
        result = convert_latex_project(entry, pipeline=FakePipeline())
        self.assertFalse(result.success)
        self.assertIn("cyclic include", result.errors[0])

    def test_comment_and_verbatim_examples_are_not_dependencies(self):
        entry = self.put(
            "paper.tex",
            "% \\input{commented}\n"
            "\\begin{verbatim}\\input{literal}\\end{verbatim}\n"
            "\\begin{Verbatim}\n\\includegraphics{another-missing}\n\\end{Verbatim}\n"
            "\\begin{lstlisting*}\n\\input{starred-listing}\n\\end{lstlisting*}\n"
            "\\begin{minted*}{tex}\n\\input{starred-minted}\n\\end{minted*}",
        )
        result = convert_latex_project(entry, pipeline=FakePipeline())
        self.assertTrue(result.success, result.errors)
        self.assertEqual(list(result.files), ["paper.typ"])

    def test_inline_latex_code_examples_are_not_dependencies(self):
        entry = self.put(
            "paper.tex",
            r"\verb|\input{missing-verb}| "
            r"\verb|\cite{missing-citation}| "
            r"\lstinline[language=TeX]!\includegraphics{missing.png}! "
            r"\mintinline{tex}|\input{missing-mintinline}| "
            r"\mint{tex}+\input{missing-mint}+",
        )
        result = convert_latex_project(entry, pipeline=FakePipeline())
        self.assertTrue(result.success, result.errors)
        self.assertEqual(list(result.files), ["paper.typ"])

    def test_percent_inside_inline_code_does_not_hide_a_real_input(self):
        entry = self.put("paper.tex", r"\verb|% is code| \input{chapter}")
        self.put("chapter.tex", "Included chapter")
        result = convert_latex_project(entry, pipeline=FakePipeline())
        self.assertTrue(result.success, result.errors)
        self.assertEqual(set(result.files), {"paper.typ", "chapter.typ"})

    def test_failure_returns_no_partial_artifacts(self):
        entry = self.put("main.tex", r"\input{child}")
        self.put("child.tex", r"\unsupportedmacro{content}")

        class RejectChild(FakePipeline):
            @staticmethod
            def old_to_new(text, filepath=""):
                if filepath.endswith("child.tex"):
                    return TranslationResult.fail(["synthetic unsupported syntax"])
                return TranslationResult.ok(text)

        result = convert_latex_project(entry, pipeline=RejectChild())
        self.assertFalse(result.success)
        self.assertFalse(result.files)
        self.assertIn("synthetic unsupported syntax", result.errors[0])

    def test_typst_include_graph_maps_back_to_latex_files(self):
        entry = self.put("main.typ", '= Main\n#include "chapters/intro.typ"\n')
        self.put("chapters/intro.typ", "= Introduction\nText")
        result = convert_typst_project(entry, pipeline=FakePipeline())
        self.assertTrue(result.success, result.errors)
        self.assertEqual(set(result.files), {"main.tex", "chapters/intro.tex"})
        self.assertIn(r"\input{chapters/intro}", result.files["main.tex"])

    def test_typst_include_examples_in_strings_comments_and_raw_text_are_ignored(self):
        source = "\n".join([
            '#let example = "#include \\\"missing-string.typ\\\""',
            '`#include "missing-inline.typ"`',
            "```typ",
            '#include "missing-raw.typ"',
            "```",
            '// #include "missing-line-comment.typ"',
            '/* outer /* nested #include "missing-nested.typ" */ still comment */',
            '``',
            'A "quoted phrase" before #include "chapters/real.typ"',
            "",
        ])
        entry = self.put("main.typ", source)
        self.put("chapters/real.typ", "Real child")
        result = convert_typst_project(entry, pipeline=FakePipeline())
        self.assertTrue(result.success, result.errors)
        self.assertEqual(set(result.files), {"main.tex", "chapters/real.tex"})
        self.assertIn(r"\input{chapters/real}", result.files["main.tex"])

    def test_typst_inline_raw_with_three_backticks_is_not_an_include(self):
        entry = self.put("main.typ", '```typ #include "missing.typ"```\n= Real\n')
        result = convert_typst_project(entry, pipeline=FakePipeline())
        self.assertTrue(result.success, result.errors)
        self.assertEqual(set(result.files), {"main.tex"})

    def test_typst_project_missing_child_and_cycle_are_rejected(self):
        entry = self.put("main.typ", '#include "missing.typ"')
        self.assertFalse(convert_typst_project(entry, pipeline=FakePipeline()).success)
        self.put("child.typ", '#include "main.typ"')
        entry.write_text('#include "child.typ"', encoding="utf-8")
        result = convert_typst_project(entry, pipeline=FakePipeline())
        self.assertFalse(result.success)
        self.assertIn("cyclic Typst include", result.errors[0])

    def test_typst_module_import_is_rejected_instead_of_dropped(self):
        entry = self.put("main.typ", '#import "module.typ": value')
        self.put("module.typ", "#let value = 1")
        result = convert_typst_project(entry, pipeline=FakePipeline())
        self.assertFalse(result.success)
        self.assertIn("local and package Typst #import modules are not supported",
                      result.errors[0])

    def test_builtin_math_import_is_preserved_in_project_conversion(self):
        entry = self.put("main.typ", "#import math: bb, cal\n= Sets\n$bb(N)$\n")

        result = convert_typst_project(entry, pipeline=FakePipeline())

        self.assertTrue(result.success, result.errors)
        self.assertIn("#import math: bb, cal", result.files["main.tex"])


class LatexProjectRealIntegrationTests(unittest.TestCase):
    def test_typst_project_include_before_image_figure_round_trips(self):
        from compat_layer.adapters.typst_pipeline import PANDOC_BIN, TYLAX_BIN
        typst = os.environ.get("ROSETTA_TYPST") or shutil.which("typst")
        if not typst or not TYLAX_BIN.exists() or not PANDOC_BIN.exists():
            self.skipTest("requires Tylax, Pandoc, and Typst executables")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entry = root / "main.typ"
            entry.write_text(
                '= Algorithm report\n'
                '#include "sections/methods.typ"\n'
                '#figure(\n'
                '  image("figures/runtime.png", width: 80%),\n'
                '  caption: [Runtime by algorithm],\n'
                ') <runtime>\n',
                encoding="utf-8",
            )
            (root / "sections").mkdir()
            (root / "sections" / "methods.typ").write_text(
                "== Methods\nEach algorithm runs 12 times.\n", encoding="utf-8"
            )
            image_bytes = _png_1x1()
            (root / "figures").mkdir()
            (root / "figures" / "runtime.png").write_bytes(image_bytes)

            result = convert_typst_project(entry)

        self.assertTrue(result.success, result.errors)
        self.assertIn(r"\input{sections/methods}", result.files["main.tex"])
        self.assertNotIn("ROSETTAPROJECTINCLUDE", result.files["main.tex"])
        self.assertIn(
            r"\includegraphics[width=0.80\textwidth]{figures/runtime.png}",
            result.files["main.tex"],
        )
        self.assertEqual(result.files["figures/runtime.png"], image_bytes)
        self.assertIn("Each algorithm runs 12 times.", result.files["sections/methods.tex"])

    def test_real_project_preserves_mathbb_set_symbols(self):
        from compat_layer.adapters.typst_pipeline import PANDOC_BIN, TYLAX_BIN
        typst = os.environ.get("ROSETTA_TYPST") or shutil.which("typst")
        if not typst or not TYLAX_BIN.exists() or not PANDOC_BIN.exists():
            self.skipTest("requires Tylax, Pandoc, and Typst executables")
        with tempfile.TemporaryDirectory() as tmp:
            entry = Path(tmp) / "main.tex"
            entry.write_text(
                r"\documentclass{article}\usepackage{amssymb}\begin{document}"
                r"The natural numbers are $\mathbb{N}$, and the reals are $\mathbb{R}^n$."
                r"\end{document}",
                encoding="utf-8",
            )

            result = convert_latex_project(entry)

        self.assertTrue(result.success, result.errors)
        self.assertIn('bb("N")', result.files["main.typ"])
        self.assertIn('bb("R")', result.files["main.typ"])
        self.assertNotIn("$NN$", result.files["main.typ"])

    def test_typst_math_import_survives_real_project_conversion_and_round_trip(self):
        from compat_layer.adapters.typst_pipeline import PANDOC_BIN, TYLAX_BIN
        typst = os.environ.get("ROSETTA_TYPST") or shutil.which("typst")
        if not typst or not TYLAX_BIN.exists() or not PANDOC_BIN.exists():
            self.skipTest("requires Tylax, Pandoc, and Typst executables")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entry = root / "main.typ"
            entry.write_text(
                "#import math: bb\n= Sets\nThe natural numbers are $bb(N)$.\n",
                encoding="utf-8",
            )
            projected = convert_typst_project(entry)
            self.assertTrue(projected.success, projected.errors)
            self.assertIn("#import math: bb", projected.files["main.tex"])

            tex_root = root / "latex-view"
            tex_root.mkdir()
            for relative, content in projected.files.items():
                destination = tex_root / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(content) if isinstance(content, bytes) else destination.write_text(
                    content, encoding="utf-8")
            delivered = convert_latex_project(tex_root / "main.tex")

        self.assertTrue(delivered.success, delivered.errors)
        self.assertIn("#import math: bb", delivered.files["main.typ"])

    def test_two_file_project_converts_and_typst_compiles_with_real_engines(self):
        from compat_layer.adapters.typst_pipeline import PANDOC_BIN, TYLAX_BIN
        typst = os.environ.get("ROSETTA_TYPST") or shutil.which("typst")
        if not typst or not TYLAX_BIN.exists() or not PANDOC_BIN.exists():
            self.skipTest("requires Tylax, Pandoc, and Typst executables")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entry = root / "main.tex"
            entry.write_text(
                r"\documentclass{article}\begin{document}\section{Main}"
                r"\input{chapters/intro}\end{document}", encoding="utf-8")
            child = root / "chapters" / "intro.tex"
            child.parent.mkdir()
            child.write_text(r"\section{Introduction}Rosetta project test.", encoding="utf-8")
            result = convert_latex_project(entry)
        self.assertTrue(result.success, result.errors)
        self.assertEqual(set(result.files), {"main.typ", "chapters/intro.typ"})
        self.assertIn('#include "chapters/intro.typ"', result.files["main.typ"])

    def test_real_bibtex_project_copies_database_and_compiles_citations(self):
        from compat_layer.adapters.typst_pipeline import PANDOC_BIN, TYLAX_BIN
        typst = os.environ.get("ROSETTA_TYPST") or shutil.which("typst")
        if not typst or not TYLAX_BIN.exists() or not PANDOC_BIN.exists():
            self.skipTest("requires Tylax, Pandoc, and Typst executables")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entry = root / "main.tex"
            entry.write_text(
                r"\documentclass{article}\usepackage{graphicx}\usepackage[backend=biber]{biblatex}"
                r"\addbibresource{refs.bib}\begin{document}"
                r"A citation \cite{sample}.\includegraphics{figs/pixel.png}"
                r"\printbibliography\end{document}", encoding="utf-8")
            (root / "refs.bib").write_text(
                "@book{sample, title={Sample Book}, author={A. Author}, year={2024}}",
                encoding="utf-8")
            image = root / "figs" / "pixel.png"
            image.parent.mkdir()
            image_bytes = _png_1x1()
            image.write_bytes(image_bytes)
            result = convert_latex_project(entry)
        self.assertTrue(result.success, result.errors)
        self.assertIn(b"@book{sample", result.files["refs.bib"])
        self.assertEqual(result.files["figs/pixel.png"], image_bytes)
        self.assertIn("#cite(<sample>)", result.files["main.typ"])
        self.assertIn('#bibliography("refs.bib")', result.files["main.typ"])

    @unittest.skipUnless(
        TYLAX_BIN.exists()
        and Path(os.environ.get("ROSETTA_TYPST") or shutil.which("typst") or "typst").exists(),
        "needs configured Tylax and Typst",
    )
    def test_real_natbib_citations_preserve_notes_and_compile(self):
        from compat_layer.adapters.typst_pipeline import PANDOC_BIN
        if not PANDOC_BIN.exists():
            self.skipTest("needs configured Pandoc")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entry = root / "paper.tex"
            entry.write_text(
                r"\documentclass{article}\usepackage[backend=biber,natbib=true]{biblatex}\begin{document}"
                r"\addbibresource{refs.bib}"
                r"A \citep[see][p.~10]{sample} and \citet[pp.~11--12]{sample}."
                r"\printbibliography\end{document}",
                encoding="utf-8",
            )
            (root / "refs.bib").write_text(
                "@book{sample, title={Sample Book}, author={A. Author}, year={2024}}",
                encoding="utf-8",
            )

            result = convert_latex_project(entry)

        self.assertTrue(result.success, result.errors)
        output = result.files["paper.typ"]
        self.assertIn("see #cite(<sample>, supplement: [p.\u00a010])", output)
        self.assertIn(
            '#cite(<sample>, supplement: [pp.\u00a011--12], form: "prose")',
            output,
        )
        self.assertNotIn("[sample]", output)
        self.assertIn('#bibliography("refs.bib")', output)

    @unittest.skipUnless(
        TYLAX_BIN.exists()
        and Path(os.environ.get("ROSETTA_TYPST") or shutil.which("typst") or "typst").exists(),
        "needs configured Tylax and Typst",
    )
    def test_natbib_citation_notes_survive_full_project_round_trip(self):
        from compat_layer.adapters.typst_pipeline import PANDOC_BIN
        if not PANDOC_BIN.exists():
            self.skipTest("needs configured Pandoc")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entry = root / "main.tex"
            entry.write_text(
                r"\documentclass{article}\usepackage[backend=biber,natbib=true]{biblatex}\begin{document}"
                r"\addbibresource{refs.bib}"
                r"A \citep[see][p.~10]{sample} and \citet[pp.~11--12]{sample}."
                r"\printbibliography\end{document}",
                encoding="utf-8",
            )
            bib = b"@book{sample, title={Sample Book}, author={A. Author}, year={2024}}"
            (root / "refs.bib").write_bytes(bib)

            projected = convert_latex_project(entry)
            self.assertTrue(projected.success, projected.errors)
            workspace = write_project(projected, root / "typst")
            delivered = convert_typst_project(workspace / "main.typ")

        self.assertTrue(delivered.success, delivered.errors)
        latex = delivered.files["main.tex"]
        self.assertIn(r"\cite[p.", latex)
        self.assertIn("10]{sample}", latex)
        self.assertIn(r"\citet[pp.", latex)
        self.assertIn("11", latex)
        self.assertEqual(delivered.files["refs.bib"], bib)

    def test_real_project_inherits_entrypoint_graphicspath_into_chapters(self):
        from compat_layer.adapters.typst_pipeline import PANDOC_BIN, TYLAX_BIN
        typst = os.environ.get("ROSETTA_TYPST") or shutil.which("typst")
        if not typst or not TYLAX_BIN.exists() or not PANDOC_BIN.exists():
            self.skipTest("requires Tylax, Pandoc, and Typst executables")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entry = root / "main.tex"
            entry.write_text(
                r"\documentclass{article}\begin{document}\graphicspath{{figures/}}"
                r"\input{chapters/results}\end{document}",
                encoding="utf-8",
            )
            chapter = root / "chapters" / "results.tex"
            chapter.parent.mkdir()
            chapter.write_text(
                r"\section{Results}\includegraphics[width=0.5\textwidth]{plot}",
                encoding="utf-8",
            )
            image = root / "figures" / "plot.png"
            image.parent.mkdir()
            image_bytes = _png_1x1()
            image.write_bytes(image_bytes)
            result = convert_latex_project(entry)
        self.assertTrue(result.success, result.errors)
        self.assertEqual(result.files["figures/plot.png"], image_bytes)
        self.assertIn('#include "chapters/results.typ"', result.files["main.typ"])
        self.assertIn('#image("../figures/plot.png", width: 50%)',
                      result.files["chapters/results.typ"])

    def test_real_imported_chapter_resolves_parent_graphicspath_and_compiles(self):
        from compat_layer.adapters.typst_pipeline import PANDOC_BIN, TYLAX_BIN
        typst = os.environ.get("ROSETTA_TYPST") or shutil.which("typst")
        if not typst or not TYLAX_BIN.exists() or not PANDOC_BIN.exists():
            self.skipTest("requires Tylax, Pandoc, and Typst executables")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entry = root / "main.tex"
            entry.write_text(
                r"\documentclass{article}\usepackage{import}\begin{document}"
                r"\import{chapters/}{results}\end{document}",
                encoding="utf-8",
            )
            chapter = root / "chapters" / "results.tex"
            chapter.parent.mkdir()
            chapter.write_text(
                r"\graphicspath{{../figures/}}\section{Results}"
                r"\includegraphics[width=0.5\textwidth]{plot}",
                encoding="utf-8",
            )
            image = root / "figures" / "plot.png"
            image.parent.mkdir()
            image_bytes = _png_1x1()
            image.write_bytes(image_bytes)

            result = convert_latex_project(entry)

        self.assertTrue(result.success, result.errors)
        self.assertEqual(result.files["figures/plot.png"], image_bytes)
        self.assertIn('#image("../figures/plot.png", width: 50%)',
                      result.files["chapters/results.typ"])

    def test_real_project_survives_child_edit_and_reverse_projection(self):
        from compat_layer.adapters.typst_pipeline import PANDOC_BIN, TYLAX_BIN
        typst = os.environ.get("ROSETTA_TYPST") or shutil.which("typst")
        if not typst or not TYLAX_BIN.exists() or not PANDOC_BIN.exists():
            self.skipTest("requires Tylax, Pandoc, and Typst executables")
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source"
            source.mkdir()
            entry = source / "main.tex"
            entry.write_text(
                r"\documentclass{article}\addbibresource{refs.bib}\begin{document}\section{Main}"
                r"\input{chapters/intro}\includegraphics[width=0.5\textwidth]{figs/pixel.png}"
                r"\printbibliography\end{document}", encoding="utf-8")
            child = source / "chapters" / "intro.tex"
            child.parent.mkdir()
            child.write_text(r"\section{Introduction}Before edit.\cite{sample}", encoding="utf-8")
            (source / "refs.bib").write_text(
                "@book{sample, title={Sample Book}, author={A. Author}, year={2024}}",
                encoding="utf-8")
            image = source / "figs" / "pixel.png"
            image.parent.mkdir()
            image_bytes = _png_1x1()
            image.write_bytes(image_bytes)
            projected = convert_latex_project(entry)
            self.assertTrue(projected.success, projected.errors)
            self.assertIn('#image("figs/pixel.png", width: 50%)', projected.files["main.typ"])
            target = Path(tmp) / "typst-project"
            write_project(projected, target)
            child_typ = target / "chapters" / "intro.typ"
            child_typ.write_text(child_typ.read_text(encoding="utf-8").replace(
                "Before edit.", "After edit."), encoding="utf-8")
            delivered = convert_typst_project(target / "main.typ")
        self.assertTrue(delivered.success, delivered.errors)
        self.assertIn(r"\input{chapters/intro}", delivered.files["main.tex"])
        self.assertIn("After edit.", delivered.files["chapters/intro.tex"])
        self.assertIn(b"@book{sample", delivered.files["refs.bib"])
        self.assertEqual(delivered.files["figs/pixel.png"], image_bytes)
        self.assertIn(r"\includegraphics[width=0.5\linewidth]{figs/pixel.png}", delivered.files["main.tex"])

    def test_typst_project_preserves_custom_macro_and_include_line_boundaries(self):
        from compat_layer.adapters.typst_pipeline import PANDOC_BIN, TYLAX_BIN
        typst = os.environ.get("ROSETTA_TYPST") or shutil.which("typst")
        if not typst or not TYLAX_BIN.exists() or not PANDOC_BIN.exists():
            self.skipTest("requires Tylax, Pandoc, and Typst executables")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "notes.typ").write_text(
                "== Deployment notes\nKeep the service available during rollout.\n",
                encoding="utf-8",
            )
            entry = root / "main.typ"
            entry.write_text(
                "#let warning(body) = block(fill: luma(245), inset: 8pt, body)\n"
                '#include "notes.typ"\n#set page(margin: 2cm)\n'
                "= Runbook\n\n"
                "#warning[Restart service after deploy.]\n\n"
                "Status: ready.\n",
                encoding="utf-8",
            )
            result = convert_typst_project(entry)
        self.assertTrue(result.success, result.errors)
        self.assertIn(r"\input{notes}", result.files["main.tex"])
        self.assertNotIn(r"\input{notes}=", result.files["main.tex"])
        self.assertIn("#let warning(body)", result.files["main.tex"])
        self.assertIn("#warning[Restart service after deploy.]", result.files["main.tex"])
        self.assertIn("#set page(margin: 2cm)", result.files["main.tex"])
        self.assertIn("Keep the service available during rollout.", result.files["notes.tex"])


if __name__ == "__main__":
    unittest.main()
