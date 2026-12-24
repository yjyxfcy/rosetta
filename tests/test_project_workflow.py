from pathlib import Path
import json
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

from compat_layer.interface import TranslationResult
from rosetta_studio.project_workflow import (
    ProjectSession, ProjectWorkflowError, _REPLACE_RETRY_DELAYS,
    _is_sensitive_project_path, _write_map,
)


class FakePipeline:
    @staticmethod
    def old_to_new(text, filepath=""):
        return TranslationResult.ok(text.replace(r"\section", "="))

    @staticmethod
    def new_to_old(text, filepath=""):
        if text.startswith("= "):
            title, _, rest = text[2:].partition("\n")
            text = r"\section{" + title + "}" + ("\n" + rest if rest else "")
        return TranslationResult.ok(text)

    @staticmethod
    def _project_compiles(files, entrypoint):
        return entrypoint in files, "fake project compile"


class FakeFilePair:
    def __init__(self, name, target_extension, view_extension):
        self.name = name
        self.target_extension = target_extension
        self.view_extension = view_extension

    def project(self, content):
        return TranslationResult.ok(content.replace("TARGET", "VIEW"))

    def deliver(self, content):
        return TranslationResult.ok(content.replace("VIEW", "TARGET"))


class ProjectWorkflowTests(unittest.TestCase):
    def setUp(self):
        # These workflow tests use FakePipeline and deliberately tiny placeholder
        # assets. Keep them independent of whichever LaTeX compiler happens to
        # be on the developer's PATH; real compiler behaviour is covered by the
        # separately gated integration tests below.
        self.latex_compile = patch(
            "compat_layer.latex_project._compile_latex_project",
            return_value=(None, "LaTeX compiler intentionally disabled for FakePipeline tests"),
        )
        self.latex_compile.start()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "chapters").mkdir()
        (self.root / "main.tex").write_text(
            r"\begin{document}\section{Main}\input{chapters/intro}\includegraphics{plot.png}\end{document}",
            encoding="utf-8",
        )
        (self.root / "chapters" / "intro.tex").write_text(
            r"\section{Before edit}", encoding="utf-8"
        )
        (self.root / "plot.png").write_bytes(b"\x89PNG\r\n\x1a\nasset")

    def tearDown(self):
        self.tmp.cleanup()
        self.latex_compile.stop()

    def open(self):
        session, _ = ProjectSession.open(self.root / "main.tex", pipeline=FakePipeline())
        return session

    def test_sensitive_path_filter_covers_common_local_credentials(self):
        sensitive = (
            ".envrc",
            ".config/gcloud/application_default_credentials.json",
            ".config/gcloud/credentials.db",
            ".config/gcloud/configurations/config_default",
            "service_account_prod.json",
            "infra/terraform.tfstate.backup.2026",
        )
        for path in sensitive:
            with self.subTest(path=path):
                self.assertTrue(_is_sensitive_project_path(path))

        safe = (
            ".env.example",
            "docs/credentials-format.md",
            "src/application_default_credentials.py",
            "assets/server.key.svg",
        )
        for path in safe:
            with self.subTest(path=path):
                self.assertFalse(_is_sensitive_project_path(path))

    def test_resuming_legacy_project_session_removes_sensitive_staged_copies(self):
        from rosetta_studio import core

        folder = self.root / "legacy-session-project"
        folder.mkdir()
        entry = folder / "main.nu"
        entry.write_text("let value = 'TARGET'", encoding="utf-8")
        secret = folder / ".env"
        secret.write_text("API_TOKEN=original-target", encoding="utf-8")
        pair = FakeFilePair("Bash / Nushell (experimental)", ".nu", ".sh")
        with patch.object(core, "available_pairs", return_value={}), \
             patch.object(core, "experimental_pairs", return_value={pair.name: pair}):
            session, _ = ProjectSession.open(entry)
            # Model a session created before filtering existed: credential data
            # is present in both the familiar view and an unreviewed preview.
            session.view_root.joinpath(".env").write_text(
                "API_TOKEN=staged-copy", encoding="utf-8"
            )
            session.preview_root.mkdir()
            session.preview_root.joinpath(".env").write_text(
                "API_TOKEN=preview-copy", encoding="utf-8"
            )
            session.meta["baseline"][".env"] = "old-hash"
            session.meta["baselineViewFiles"][".env"] = "old-hash"
            session.meta["status"] = "previewed"
            session.meta["previewDigest"] = "old-preview"
            session.meta["previewFiles"] = [".env"]
            session.meta["previewSummary"] = [{"path": ".env", "change": "modified"}]
            session._save()

            resumed = ProjectSession.load(session.directory.parent, session.meta["session"])
            summary = resumed.summary()

        self.assertEqual(secret.read_text(encoding="utf-8"), "API_TOKEN=original-target")
        self.assertFalse(resumed.view_root.joinpath(".env").exists())
        self.assertFalse(resumed.preview_root.exists())
        self.assertIn(".env", summary["excludedSensitiveFiles"])
        self.assertFalse(summary["previewCandidate"])
        with self.assertRaisesRegex(ProjectWorkflowError, "not found"):
            resumed.read_file(".env")

    def test_project_open_edit_preview_and_commit_updates_multiple_files(self):
        session = self.open()
        manifest = session.summary()["files"]
        self.assertEqual({item["path"] for item in manifest},
                         {"main.typ", "chapters/intro.typ", "plot.png"})
        self.assertTrue(next(item for item in manifest if item["path"] == "plot.png")["kind"] == "binary")
        session.write_file("chapters/intro.typ", "= After edit")
        preview = session.preview()
        self.assertEqual(preview["status"], "previewed")
        self.assertEqual({item["path"] for item in preview["files"]},
                         {"main.tex", "chapters/intro.tex", "plot.png"})
        result = session.commit(preview["viewDigest"])
        self.assertTrue(result["delivered"])
        backup_dir = Path(result["backupDirectory"])
        backup_manifest = json.loads(
            (backup_dir / "manifest.json").read_text(encoding="utf-8")
        )
        self.assertEqual({item["path"] for item in backup_manifest},
                         {"chapters/intro.tex"})
        self.assertEqual((backup_dir / backup_manifest[0]["file"]).read_text(encoding="utf-8"),
                         r"\section{Before edit}")
        self.assertEqual(session.meta["status"], "delivered")
        self.assertIn("After edit", (self.root / "chapters" / "intro.tex").read_text(encoding="utf-8"))
        self.assertEqual((self.root / "plot.png").read_bytes(), b"\x89PNG\r\n\x1a\nasset")

    def test_failed_project_map_replacement_preserves_previous_preview(self):
        target = self.root / ".rosetta" / "preview"
        target.mkdir(parents=True)
        (target / "old.txt").write_text("previous complete preview", encoding="utf-8")
        original_write_text = Path.write_text

        def fail_on_second_file(path, *args, **kwargs):
            if path.name == "second.txt":
                raise OSError("simulated disk failure")
            return original_write_text(path, *args, **kwargs)

        with patch.object(Path, "write_text", new=fail_on_second_file):
            with self.assertRaisesRegex(OSError, "simulated disk failure"):
                _write_map(target, {"first.txt": "partial", "second.txt": "failure"}, replace=True)

        self.assertEqual((target / "old.txt").read_text(encoding="utf-8"),
                         "previous complete preview")
        self.assertFalse((target / "first.txt").exists())
        self.assertFalse(list(target.parent.glob(".preview.stage-*")))

    def test_project_map_publish_retries_transient_windows_access_denied(self):
        target = self.root / ".rosetta" / "preview"
        target.mkdir(parents=True)
        (target / "old.txt").write_text("previous complete preview", encoding="utf-8")
        real_replace = os.replace
        stage_attempts = 0

        def fail_twice_for_stage(source, destination):
            nonlocal stage_attempts
            if Path(source).name.startswith(".preview.stage-"):
                stage_attempts += 1
                if stage_attempts <= 2:
                    raise PermissionError("simulated transient Windows directory lock")
            return real_replace(source, destination)

        with patch("rosetta_studio.project_workflow.os.replace", side_effect=fail_twice_for_stage), \
             patch("rosetta_studio.project_workflow.time.sleep"):
            _write_map(target, {"preview.txt": "complete preview"}, replace=True)

        self.assertEqual(stage_attempts, 3)
        self.assertEqual((target / "preview.txt").read_text(encoding="utf-8"), "complete preview")
        self.assertFalse((target / "old.txt").exists())
        self.assertFalse(list(target.parent.glob(".preview.stage-*")))
        self.assertFalse(list(target.parent.glob(".preview.backup-*")))

    def test_project_map_publish_still_fails_closed_after_persistent_access_denied(self):
        target = self.root / ".rosetta" / "preview"
        target.mkdir(parents=True)
        (target / "old.txt").write_text("previous complete preview", encoding="utf-8")
        real_replace = os.replace

        def keep_backup_restorable(source, destination):
            if Path(source).name.startswith(".preview.stage-"):
                raise PermissionError("persistent lock")
            return real_replace(source, destination)

        with patch("rosetta_studio.project_workflow.os.replace", side_effect=keep_backup_restorable), \
             patch("rosetta_studio.project_workflow.time.sleep") as sleep:
            with self.assertRaisesRegex(PermissionError, "persistent lock"):
                _write_map(target, {"preview.txt": "must not be partial"}, replace=True)

        self.assertEqual(sleep.call_count, len(_REPLACE_RETRY_DELAYS))
        self.assertEqual((target / "old.txt").read_text(encoding="utf-8"), "previous complete preview")
        self.assertFalse((target / "preview.txt").exists())
        self.assertFalse(list(target.parent.glob(".preview.stage-*")))
        self.assertFalse(list(target.parent.glob(".preview.backup-*")))

    def test_commit_refuses_target_drift_without_partial_write(self):
        session = self.open()
        session.write_file("chapters/intro.typ", "= After edit")
        preview = session.preview()
        (self.root / "chapters" / "intro.tex").write_text("external edit", encoding="utf-8")
        with self.assertRaisesRegex(ProjectWorkflowError, "target changed"):
            session.commit(preview["viewDigest"])
        self.assertEqual((self.root / "main.tex").read_text(encoding="utf-8"),
                         r"\begin{document}\section{Main}\input{chapters/intro}\includegraphics{plot.png}\end{document}")

    def test_view_edit_invalidates_preview(self):
        session = self.open()
        session.write_file("chapters/intro.typ", "= First edit")
        preview = session.preview()
        session.write_file("chapters/intro.typ", "= Second edit")
        with self.assertRaisesRegex(ProjectWorkflowError, "current preview"):
            session.commit(preview["viewDigest"])

    def test_session_load_and_file_write_reject_escaping_paths(self):
        session = self.open()
        restored = ProjectSession.load(session.directory.parent, session.meta["session"], pipeline=FakePipeline())
        self.assertEqual(restored.meta["session"], session.meta["session"])
        absolute_outside = str(self.root.parent / "outside.typ")
        for unsafe in ("../escape.typ", absolute_outside, "nested/../../escape.typ"):
            with self.subTest(path=unsafe), self.assertRaises(ProjectWorkflowError):
                session.write_file(unsafe, "= unsafe")

    def test_only_familiar_source_files_can_be_written(self):
        session = self.open()
        with self.assertRaisesRegex(ProjectWorkflowError, "carried-through"):
            session.write_file("plot.png", "not an image")

    def test_adding_a_familiar_file_obeys_project_file_limit_before_writing(self):
        session = self.open()
        current_files = session.summary()["files"]
        with self.subTest(limit="files"), patch(
                "rosetta_studio.project_workflow.MAX_PROJECT_FILES", len(current_files)):
            with self.assertRaisesRegex(ProjectWorkflowError, "current limit"):
                session.write_file("chapters/extra.typ", "= Extra")
        current_bytes = sum(item["bytes"] for item in current_files)
        with self.subTest(limit="bytes"), patch(
                "rosetta_studio.project_workflow.MAX_PROJECT_BYTES", current_bytes):
            with self.assertRaisesRegex(ProjectWorkflowError, "64 MiB"):
                session.write_file("chapters/extra.typ", "= Extra")
        self.assertFalse((session.view_root / "chapters" / "extra.typ").exists())

    def test_failed_agent_write_preserves_the_previous_view_file(self):
        session = self.open()
        view_file = session.view_root / "chapters" / "intro.typ"
        original = view_file.read_bytes()
        with patch("rosetta_studio.project_workflow.os.fsync", side_effect=OSError("simulated disk failure")):
            with self.assertRaisesRegex(OSError, "simulated disk failure"):
                session.write_file("chapters/intro.typ", "= New content")
        self.assertEqual(view_file.read_bytes(), original)
        self.assertEqual(session.meta["status"], "open")

    def test_gui_can_resume_a_harness_managed_session_from_metadata(self):
        state_root = self.root / ".rosetta" / "project-sessions"
        session, _ = ProjectSession.open(
            self.root / "main.tex", state_root=state_root, pipeline=FakePipeline()
        )
        resumed, summary = ProjectSession.resume_from_metadata(
            session.meta_path, pipeline=FakePipeline()
        )
        self.assertEqual(resumed.meta["session"], session.meta["session"])
        self.assertEqual(summary["viewRoot"], str(session.view_root))

    def test_project_preview_review_contains_bounded_before_and_after_text(self):
        session = self.open()
        session.write_file("chapters/intro.typ", "= Reviewed edit")
        session.preview()
        review = session.review_preview()
        chapter = next(item for item in review if item["path"] == "chapters/intro.tex")
        self.assertIn("Before edit", chapter["targetContent"])
        self.assertIn("Reviewed edit", chapter["candidateContent"])
        with self.assertRaisesRegex(ProjectWorkflowError, "UI limit"):
            session.review_preview(max_bytes=1)

    def test_preview_preserves_uniform_target_line_endings_and_eof_terminator(self):
        from rosetta_studio import core

        folder = self.root / "sv-newline-probe"
        folder.mkdir()
        entry = folder / "main.sv"
        entry.write_bytes(b"module top;\r\n  child u_child();\r\nendmodule\r\n")
        child = folder / "child.sv"
        child.write_bytes(b"module TARGET_CHILD;\r\nendmodule")
        pair = FakeFilePair("Verilog / SystemVerilog", ".sv", ".v")
        with patch("rosetta_studio.project_workflow._pair_for_target_suffix", return_value=pair), \
             patch.object(core, "available_pairs", return_value={pair.name: pair}), \
             patch.object(core, "experimental_pairs", return_value={}):
            session, _ = ProjectSession.open(entry)
            session.write_file("child.v", "module VIEW_CHILD;\nendmodule\n")
            preview = session.preview()
            self.assertEqual(preview["status"], "previewed")
            candidate = (session.preview_root / "child.sv").read_bytes()
        self.assertEqual(candidate, b"module TARGET_CHILD;\r\nendmodule")

    def test_multi_file_code_pairs_translate_sources_and_carry_resources_safely(self):
        from rosetta_studio import core
        cases = [
            ("Verilog / SystemVerilog", ".sv", ".v", "module TARGET_TOP; endmodule"),
            ("PRQL / SQL", ".prql", ".sql", "from TARGET_TABLE"),
            ("Bash / Nushell (experimental)", ".nu", ".sh", "TARGET_COMMAND"),
        ]
        for pair_name, target_suffix, view_suffix, source in cases:
            with self.subTest(pair=pair_name):
                folder = self.root / ("code-" + target_suffix[1:])
                folder.mkdir()
                entry = folder / ("main" + target_suffix)
                entry.write_text(source, encoding="utf-8")
                sibling = folder / ("helper" + target_suffix)
                sibling.write_text(source.replace("TARGET", "TARGET_HELPER"), encoding="utf-8")
                resource = folder / "data.csv"
                resource.write_bytes(b"id,value\n1,2\n")
                fake_pair = FakeFilePair(pair_name, target_suffix, view_suffix)
                with patch("rosetta_studio.project_workflow._pair_for_target_suffix", return_value=fake_pair), \
                     patch.object(core, "available_pairs", return_value={pair_name: fake_pair}), \
                     patch.object(core, "experimental_pairs", return_value={}):
                    session, summary = ProjectSession.open(entry)
                    self.assertEqual(summary["pair"], pair_name)
                    familiar_name = "main" + view_suffix
                    self.assertIn("VIEW", session.read_file(familiar_name)["content"])
                    carried = session.read_file("data.csv")
                    self.assertFalse(carried["editable"])
                    with self.assertRaisesRegex(ProjectWorkflowError, "carried-through"):
                        session.write_file("data.csv", "corrupt")
                    session.write_file(familiar_name, source.replace("TARGET", "VIEW_EDIT"))
                    preview = session.preview()
                    self.assertEqual(preview["status"], "previewed")
                    sibling_summary = next(item for item in preview["files"]
                                            if item["path"] == sibling.name)
                    self.assertEqual(sibling_summary["change"], "unchanged")
                    delivered = session.commit(preview["viewDigest"])
                    self.assertTrue(delivered["delivered"])
                self.assertIn("TARGET_EDIT", entry.read_text(encoding="utf-8"))
                self.assertIn("TARGET_HELPER", sibling.read_text(encoding="utf-8"))
                self.assertEqual(resource.read_bytes(), b"id,value\n1,2\n")

    def test_fileset_projects_exclude_secrets_but_preserve_them_on_delivery(self):
        from rosetta_studio import core

        folder = self.root / "secret-aware-project"
        folder.mkdir()
        entry = folder / "main.nu"
        entry.write_text("let value = 'TARGET'", encoding="utf-8")
        secret = folder / ".env"
        secret.write_text("API_TOKEN=do-not-show-agent", encoding="utf-8")
        nested_secret = folder / ".ssh" / "id_ed25519"
        nested_secret.parent.mkdir()
        nested_secret.write_text("PRIVATE KEY MATERIAL", encoding="utf-8")
        example = folder / ".env.example"
        example.write_text("API_TOKEN=replace-me", encoding="utf-8")
        data = folder / "data.csv"
        data.write_text("id,value\n1,2\n", encoding="utf-8")
        ignored_git_file = folder / ".git" / "objects" / "sample.nu"
        ignored_git_file.parent.mkdir(parents=True)
        ignored_git_file.write_text("TARGET", encoding="utf-8")
        ignored_dependency = folder / "node_modules" / "sample.nu"
        ignored_dependency.parent.mkdir(parents=True)
        ignored_dependency.write_text("TARGET", encoding="utf-8")
        pair = FakeFilePair("Bash / Nushell (experimental)", ".nu", ".sh")
        real_scandir = os.scandir
        scanned_directories = set()

        def track_scandir(path):
            if isinstance(path, (str, bytes, os.PathLike)):
                scanned_directories.add(Path(path).resolve())
            return real_scandir(path)

        with patch("rosetta_studio.project_workflow._pair_for_target_suffix", return_value=pair), \
             patch.object(core, "available_pairs", return_value={}), \
             patch.object(core, "experimental_pairs", return_value={pair.name: pair}), \
             patch("rosetta_studio.project_workflow.os.scandir", side_effect=track_scandir):
            session, summary = ProjectSession.open(entry)
            visible = {item["path"] for item in summary["files"]}
            self.assertEqual(
                summary["excludedSensitiveFiles"], [".env", ".ssh"]
            )
            self.assertNotIn(".env", visible)
            self.assertNotIn(".ssh/id_ed25519", visible)
            self.assertIn(".env.example", visible)
            self.assertIn("data.csv", visible)
            self.assertNotIn(".git/objects/sample.nu", visible)
            self.assertNotIn("node_modules/sample.nu", visible)
            self.assertNotIn((folder / ".git").resolve(), scanned_directories)
            self.assertNotIn((folder / "node_modules").resolve(), scanned_directories)
            self.assertNotIn((folder / ".ssh").resolve(), scanned_directories)
            with self.assertRaisesRegex(ProjectWorkflowError, "not found"):
                session.read_file(".env")
            session.write_file("main.sh", "let value = 'VIEW_EDIT'")
            preview = session.preview()
            self.assertTrue(session.commit(preview["viewDigest"])["delivered"])

        self.assertEqual(secret.read_text(encoding="utf-8"), "API_TOKEN=do-not-show-agent")
        self.assertEqual(nested_secret.read_text(encoding="utf-8"), "PRIVATE KEY MATERIAL")

    def test_latex_project_refuses_to_expose_a_sensitive_included_file(self):
        entry = self.root / "sensitive-input.tex"
        entry.write_text(
            r"\begin{document}\input{.env}\end{document}", encoding="utf-8"
        )
        secret = self.root / ".env"
        secret.write_text("API_TOKEN=do-not-show-agent", encoding="utf-8")

        with self.assertRaisesRegex(ProjectWorkflowError, "sensitive files"):
            ProjectSession.open(entry, pipeline=FakePipeline())

        self.assertEqual(secret.read_text(encoding="utf-8"), "API_TOKEN=do-not-show-agent")


class RealProjectWorkflowIntegrationTests(unittest.TestCase):
    def test_real_multifile_latex_project_open_edit_preview_review_and_deliver(self):
        from compat_layer.adapters.typst_pipeline import PANDOC_BIN, TYLAX_BIN
        typst = os.environ.get("ROSETTA_TYPST") or shutil.which("typst")
        if not typst or not TYLAX_BIN.exists() or not PANDOC_BIN.exists():
            self.skipTest("requires Tylax, Pandoc, and Typst executables")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entry = root / "main.tex"
            entry.write_text(
                r"\documentclass{article}\usepackage{graphicx}"
                r"\usepackage[backend=biber]{biblatex}\addbibresource{refs.bib}\begin{document}"
                r"\section{Project report}\input{chapters/intro}"
                r"\includegraphics[width=0.5\textwidth]{figs/pixel.png}"
                r"\printbibliography\end{document}",
                encoding="utf-8",
            )
            chapter = root / "chapters" / "intro.tex"
            chapter.parent.mkdir()
            chapter.write_text(
                r"\section{Background}Before edit.\cite{sample}",
                encoding="utf-8",
            )
            bib = root / "refs.bib"
            bib.write_text(
                "@book{sample, title={Sample Book}, author={A. Author}, year={2024}}",
                encoding="utf-8",
            )
            image = root / "figs" / "pixel.png"
            image.parent.mkdir()
            image_bytes = bytes.fromhex(
                "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
                "0000000d49444154789c63f8cfc0f01f00050001ff89993d1d0000000049454e44ae426082"
            )
            image.write_bytes(image_bytes)
            original_entry = entry.read_bytes()
            original_chapter = chapter.read_bytes()

            session, summary = ProjectSession.open(entry)
            self.assertEqual(
                {item["path"] for item in summary["files"]},
                {"main.typ", "chapters/intro.typ", "refs.bib", "figs/pixel.png"},
            )
            familiar = session.read_file("chapters/intro.typ")["content"]
            session.write_file(
                "chapters/intro.typ", familiar.replace("Before edit.", "After edit.")
            )
            preview = session.preview()
            review = session.review_preview()
            self.assertEqual(preview["status"], "previewed")
            self.assertEqual(entry.read_bytes(), original_entry)
            self.assertEqual(chapter.read_bytes(), original_chapter)
            chapter_review = next(
                item for item in review if item["path"] == "chapters/intro.tex"
            )
            self.assertIn("Before edit.", chapter_review["targetContent"])
            self.assertIn("After edit.", chapter_review["candidateContent"])

            delivered = session.commit(preview["viewDigest"])
            self.assertTrue(delivered["delivered"])
            self.assertIn("After edit.", chapter.read_text(encoding="utf-8"))
            self.assertIn(r"\input{chapters/intro}", entry.read_text(encoding="utf-8"))
            self.assertIn("@book{sample", bib.read_text(encoding="utf-8"))
            self.assertEqual(image.read_bytes(), image_bytes)
            self.assertTrue(Path(delivered["backupDirectory"]).is_dir())


if __name__ == "__main__":
    unittest.main()
