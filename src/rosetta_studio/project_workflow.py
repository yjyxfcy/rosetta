"""Safe, file-backed LaTeX/Typst project sessions for GUI and host integrations.

The converters remain in :mod:`compat_layer.latex_project`. This module owns
only project-session state, familiar-view edits, preview snapshots, and the
user-confirmed multi-file publication boundary.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import shutil
import tempfile
import time
import uuid
from typing import Callable

from compat_layer.latex_project import ProjectResult, convert_latex_project, convert_typst_project

MAX_PROJECT_FILES = 512
MAX_PROJECT_BYTES = 64 * 1024 * 1024
MAX_PROJECT_TEXT_BYTES = 2 * 1024 * 1024
PROJECT_SKIP_DIRS = {
    ".git", ".hg", ".svn", ".rosetta", ".venv", "venv", "node_modules",
    "__pycache__", ".terraform",
}
PROJECT_SENSITIVE_DIRS = {".ssh", ".aws", ".azure", ".kube", ".gnupg", "secrets", "credentials"}
PROJECT_SENSITIVE_DIR_PATHS = {(".config", "gcloud")}
PROJECT_SAFE_ENV_EXAMPLES = {".env.example", ".env.sample", ".env.template", ".env.dist"}
PROJECT_SENSITIVE_NAMES = {
    ".npmrc", ".pypirc", ".netrc", ".git-credentials", "credentials.json",
    "service-account.json", "service_account.json", "application_default_credentials.json",
    "credentials.db", "access_tokens.db", ".envrc", "id_rsa", "id_dsa", "id_ecdsa",
    "id_ed25519", "id_ed25519_sk", "terraform.tfstate", "terraform.tfstate.backup",
}
PROJECT_SENSITIVE_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".ppk", ".jks", ".keystore"}
PROJECT_TEXT_SUFFIXES = {".typ", ".tex", ".sv", ".v", ".prql", ".sql", ".nu", ".sh"}

# Windows scanners and indexers can briefly hold a newly staged directory open.
# Keep the atomic publish fail-closed, but retry short-lived sharing/ACL races.
_REPLACE_RETRY_DELAYS = (0.05, 0.1, 0.2, 0.4)


class ProjectWorkflowError(RuntimeError):
    """A project operation refused before making an unsafe or partial change."""


def _replace_with_retry(source: Path, destination: Path) -> None:
    for attempt, delay in enumerate((*_REPLACE_RETRY_DELAYS, None)):
        try:
            os.replace(source, destination)
            return
        except PermissionError:
            if delay is None:
                raise
            time.sleep(delay)


def _safe_relative(value: str) -> PurePosixPath:
    rel = PurePosixPath(value)
    win = PureWindowsPath(value)
    if (not value or "\x00" in value or "\\" in value or ":" in value
            or rel.is_absolute() or win.is_absolute() or win.drive
            or ".." in rel.parts or "." in rel.parts or rel.as_posix() != value):
        raise ProjectWorkflowError(f"unsafe project-relative path: {value!r}")
    return rel


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _match_target_line_endings(content: str, original: bytes) -> tuple[str, str | None]:
    """Keep a changed text file's uniform newline convention and EOF newline.

    Translation engines commonly emit LF regardless of the source file. Match
    a uniform target convention for review-friendly delivery. Mixed conventions
    are left untouched and surfaced as a warning instead of guessed at.
    """
    endings = re.findall(rb"\r\n|\r|\n", original)
    styles = set(endings)
    if len(styles) > 1:
        return content, "Original file has mixed line endings; converted line endings were retained."

    normalized = re.sub(r"\r\n|\r|\n", "\n", content)
    had_final_newline = original.endswith((b"\r", b"\n"))
    if had_final_newline and normalized and not normalized.endswith("\n"):
        normalized += "\n"
    elif not had_final_newline and normalized.endswith("\n"):
        normalized = normalized[:-1]

    style = next(iter(styles), b"\n").decode("ascii")
    return normalized.replace("\n", style), None


def _map_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        rel = path.relative_to(root).as_posix()
        _safe_relative(rel)
        body = path.read_bytes()
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(body).digest())
    return digest.hexdigest()


def _check_map(files: dict[str, str | bytes]) -> None:
    if not files or len(files) > MAX_PROJECT_FILES:
        raise ProjectWorkflowError(
            f"project contains {len(files)} files; the current limit is {MAX_PROJECT_FILES}"
        )
    total = 0
    for name, content in files.items():
        _safe_relative(name)
        raw = content if isinstance(content, bytes) else content.encode("utf-8")
        total += len(raw)
        if len(raw) > MAX_PROJECT_TEXT_BYTES and not isinstance(content, bytes):
            raise ProjectWorkflowError(f"project text file exceeds the 2 MiB limit: {name}")
    if total > MAX_PROJECT_BYTES:
        raise ProjectWorkflowError("project exceeds the 64 MiB session limit")


def _write_map(root: Path, files: dict[str, str | bytes], *, replace: bool = False) -> None:
    _check_map(files)
    root = Path(root)
    if root.exists() or root.is_symlink():
        if not replace:
            raise FileExistsError(root)
        if (root.is_symlink() or not root.is_dir()
                or root.resolve().parent != root.parent.resolve()):
            raise ProjectWorkflowError("refusing to replace an unsafe or non-directory project path")

    root.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=f".{root.name}.stage-", dir=root.parent))
    backup = None
    try:
        for name, content in files.items():
            rel = _safe_relative(name)
            target = stage.joinpath(*rel.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                target.write_bytes(content)
            else:
                target.write_text(content, encoding="utf-8", newline="")

        if root.exists():
            backup = root.with_name(f".{root.name}.backup-{uuid.uuid4().hex}")
            _replace_with_retry(root, backup)
        try:
            _replace_with_retry(stage, root)
        except Exception:
            if backup is not None:
                _replace_with_retry(backup, root)
                backup = None
            raise
        if backup is not None:
            shutil.rmtree(backup, ignore_errors=True)
            backup = None
    finally:
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)
        if backup is not None and backup.exists() and not root.exists():
            _replace_with_retry(backup, root)


def _read_map(root: Path) -> dict[str, str | bytes]:
    files: dict[str, str | bytes] = {}
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ProjectWorkflowError(f"symbolic links are not supported in project sessions: {path}")
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        _safe_relative(rel)
        raw = path.read_bytes()
        # Only the editable source files are decoded as text. Treat every
        # resource as bytes, even if it happens to be valid UTF-8 (for example
        # a BibTeX file with a BOM), so projection and delivery preserve it.
        if path.suffix.lower() not in PROJECT_TEXT_SUFFIXES:
            files[rel] = raw
            continue
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            files[rel] = raw
        else:
            if len(raw) > MAX_PROJECT_TEXT_BYTES:
                raise ProjectWorkflowError(f"project text file exceeds the 2 MiB limit: {rel}")
            files[rel] = text
    _check_map(files)
    return files


def _target_name_for_view(name: str, view_suffix: str, target_suffix: str) -> str:
    path = PurePosixPath(name)
    if path.suffix.lower() == view_suffix:
        return path.with_suffix(target_suffix).as_posix()
    return name


def _pair_for_target_suffix(suffix: str):
    from .core import available_pairs, experimental_pairs
    for pair in {**available_pairs(), **experimental_pairs()}.values():
        if pair.target_extension.lower() == suffix:
            return pair
    return None


def _is_sensitive_project_path(relative: str) -> bool:
    """Keep common local credentials out of every agent-readable project view."""
    parts = PurePosixPath(relative).parts
    if not parts:
        return False
    lowered = tuple(part.lower() for part in parts)
    if any(part in PROJECT_SENSITIVE_DIRS for part in lowered[:-1]):
        return True
    if any(
        lowered[index:index + len(sensitive)] == sensitive
        for sensitive in PROJECT_SENSITIVE_DIR_PATHS
        for index in range(len(lowered) - len(sensitive) + 1)
    ):
        return True
    name = lowered[-1]
    if name in PROJECT_SAFE_ENV_EXAMPLES:
        return False
    if name == ".env" or name.startswith(".env."):
        return True
    if name in PROJECT_SENSITIVE_NAMES or PurePosixPath(name).suffix in PROJECT_SENSITIVE_SUFFIXES:
        return True
    if ((name.startswith("service-account-") or name.startswith("service_account_"))
            and name.endswith(".json")):
        return True
    if ".tfstate" in name:
        return True
    if lowered[-2:] == (".docker", "config.json"):
        return True
    if lowered[-3:] == (".config", "gh", "hosts.yml"):
        return True
    if lowered[-3:] in {
        (".config", "gcloud", "application_default_credentials.json"),
        (".config", "gcloud", "credentials.db"),
        (".config", "gcloud", "access_tokens.db"),
    }:
        return True
    return False


def _remove_sensitive_session_copies(root: Path) -> list[str]:
    """Remove credential-like copies from an older project session tree."""
    if not root.exists() or root.is_symlink():
        return []
    removed: list[str] = []
    for path in sorted(root.rglob("*"), key=lambda item: len(item.parts), reverse=True):
        if not _is_sensitive_project_path(path.relative_to(root).as_posix()):
            continue
        if path.is_symlink() or path.is_file():
            path.unlink(missing_ok=True)
            removed.append(path.relative_to(root).as_posix())
    for path in sorted(root.rglob("*"), key=lambda item: len(item.parts), reverse=True):
        if path.is_dir() and not path.is_symlink():
            try:
                path.rmdir()
            except OSError:
                pass
    return removed


def _raise_walk_error(error: OSError) -> None:
    raise error


class ProjectSession:
    """A recoverable project edit staged beside the target project."""

    def __init__(self, directory: Path, *, pipeline=None):
        self.directory = directory.resolve()
        self.pipeline = pipeline
        self.meta_path = self.directory / "session.json"
        try:
            self.meta = json.loads(self.meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ProjectWorkflowError(f"project session metadata is unavailable: {exc}") from exc
        if self.meta.get("session") != self.directory.name:
            raise ProjectWorkflowError("project session identifier does not match its directory")
        self.view_root = self.directory / "view"
        self.preview_root = self.directory / "preview"

    @classmethod
    def open(cls, entrypoint: str | Path, *, pipeline=None,
             state_root: str | Path | None = None) -> tuple["ProjectSession", dict]:
        entry = Path(entrypoint)
        if entry.is_symlink():
            raise ProjectWorkflowError("symbolic-link project entrypoints are not supported")
        entry = entry.resolve(strict=True)
        if entry.suffix.lower() == ".tex":
            result = convert_latex_project(entry, pipeline=pipeline)
            target_suffix, view_suffix, pair = ".tex", ".typ", "LaTeX / Typst"
        elif entry.suffix.lower() == ".typ":
            result = convert_typst_project(entry, pipeline=pipeline)
            target_suffix, view_suffix, pair = ".typ", ".tex", "LaTeX / Typst"
        else:
            pair = _pair_for_target_suffix(entry.suffix.lower())
            if pair is None:
                raise ProjectWorkflowError(
                    "project entrypoint must be .tex, .typ, .sv, .prql, or .nu"
                )
            return cls._open_translated_fileset(entry, pair, state_root=state_root)
        if not result.success:
            raise ProjectWorkflowError("; ".join(result.errors) or "project projection failed")
        sensitive = sorted(name for name in result.files if _is_sensitive_project_path(name))
        if sensitive:
            raise ProjectWorkflowError(
                "project references sensitive files that Rosetta will not expose to the agent: "
                + ", ".join(sensitive)
            )
        _check_map(result.files)

        root = entry.parent
        if state_root is None:
            if (root / ".rosetta").is_symlink():
                raise ProjectWorkflowError("project-local .rosetta state cannot be a symbolic link")
            state_root_path = root / ".rosetta" / "project-sessions"
        else:
            state_root_path = Path(state_root).resolve()
            if state_root_path.parent.name != ".rosetta" or state_root_path.parent.is_symlink():
                raise ProjectWorkflowError("project sessions must be stored in a workspace .rosetta directory")
        state_root_path.mkdir(parents=True, exist_ok=True)
        if state_root_path.is_symlink():
            raise ProjectWorkflowError("project session state directory cannot be a symbolic link")
        session_id = uuid.uuid4().hex
        directory = state_root_path / session_id
        directory.mkdir()
        view_root = directory / "view"
        _write_map(view_root, result.files)

        baseline: dict[str, str | None] = {}
        for rel in result.files:
            target_rel = _target_name_for_view(rel, view_suffix, target_suffix)
            target = root.joinpath(*_safe_relative(target_rel).parts)
            if target.is_symlink():
                raise ProjectWorkflowError(f"symbolic-link project file is not supported: {target_rel}")
            baseline[target_rel] = _digest(target.read_bytes()) if target.is_file() else None

        meta = {
            "session": session_id,
            "pair": pair,
            "targetSuffix": target_suffix,
            "viewSuffix": view_suffix,
            "targetRoot": str(root),
            "sessionRoot": str(state_root_path.resolve()),
            "targetEntrypoint": entry.relative_to(root).as_posix(),
            "viewEntrypoint": result.entrypoint,
            "baseline": baseline,
            "baselineViewDigest": _map_digest(view_root),
            "editableViewFiles": sorted(
                name for name in result.files
                if PurePosixPath(name).suffix.lower() == view_suffix
            ),
            "baselineViewFiles": {
                name: _digest(view_root.joinpath(*_safe_relative(name).parts).read_bytes())
                for name in result.files
                if PurePosixPath(name).suffix.lower() == view_suffix
            },
            "ownerSessionId": None,
            "createdAt": time.time(),
            "updatedAt": time.time(),
            "status": "open",
            "previewDigest": None,
            "previewFiles": [],
        }
        session = cls.__new__(cls)
        session.directory = directory.resolve()
        session.pipeline = pipeline
        session.meta_path = directory / "session.json"
        session.view_root = view_root
        session.preview_root = directory / "preview"
        session.meta = meta
        session._save()
        return session, session.summary()

    @classmethod
    def _open_translated_fileset(cls, entry: Path, pair, *, state_root=None):
        """Open a bounded directory of independent source files for non-L/T pairs.

        This mode translates each matching source file separately and carries
        every other project file through unchanged. It intentionally does not
        claim dependency-aware flattening for SV packages/includes or dynamic
        shell imports; adapters fail closed when a source shape needs that.
        """
        root = entry.parent
        target_suffix = pair.target_extension.lower()
        view_suffix = pair.view_extension.lower()
        files: dict[str, str | bytes] = {}
        editable_sources: list[str] = []
        excluded_sensitive: list[str] = []
        baseline: dict[str, str | None] = {}
        source_count = 0
        scanned_bytes = 0
        if (root.name.lower() in PROJECT_SENSITIVE_DIRS
                or (root.name.lower() == "gcloud" and root.parent.name.lower() == ".config")):
            raise ProjectWorkflowError("refusing to open a project rooted in a credential directory")
        for current, directories, filenames in os.walk(
                root, topdown=True, onerror=_raise_walk_error, followlinks=False):
            current_path = Path(current)
            kept_directories = []
            for dirname in sorted(directories):
                directory = current_path / dirname
                relative_dir = directory.relative_to(root).as_posix()
                parts = tuple(part.lower() for part in Path(relative_dir).parts)
                if dirname.lower() in PROJECT_SKIP_DIRS:
                    continue
                if directory.is_symlink():
                    raise ProjectWorkflowError(
                        f"symbolic links are not supported in project folders: {directory}"
                    )
                if (dirname.lower() in PROJECT_SENSITIVE_DIRS
                        or any(parts[-len(sensitive):] == sensitive
                               for sensitive in PROJECT_SENSITIVE_DIR_PATHS)):
                    excluded_sensitive.append(relative_dir)
                    continue
                kept_directories.append(dirname)
            directories[:] = kept_directories

            for filename in sorted(filenames):
                path = current_path / filename
                relative = path.relative_to(root).as_posix()
                if _is_sensitive_project_path(relative):
                    excluded_sensitive.append(relative)
                    continue
                if path.is_symlink():
                    raise ProjectWorkflowError(
                        f"symbolic links are not supported in project folders: {path}"
                    )
                if len(files) >= MAX_PROJECT_FILES:
                    raise ProjectWorkflowError(
                        f"project folder exceeds the {MAX_PROJECT_FILES}-file session limit"
                    )
                _safe_relative(relative)
                scanned_bytes += path.stat().st_size
                if scanned_bytes > MAX_PROJECT_BYTES:
                    raise ProjectWorkflowError("project folder exceeds the 64 MiB session limit")
                raw = path.read_bytes()
                if path.suffix.lower() == target_suffix:
                    try:
                        text = raw.decode("utf-8-sig")
                    except UnicodeDecodeError as exc:
                        raise ProjectWorkflowError(f"target source is not UTF-8 text: {relative}") from exc
                    converted = pair.project(text)
                    if not converted.success:
                        raise ProjectWorkflowError(
                            f"cannot project {relative}: " + "; ".join(converted.errors)
                        )
                    view_name = _target_name_for_view(relative, target_suffix, view_suffix)
                    if view_name in files or (root / view_name).exists():
                        raise ProjectWorkflowError(
                            f"project already contains a familiar-format file at {view_name}; "
                            "resolve the name collision before opening the project"
                        )
                    files[view_name] = converted.content
                    editable_sources.append(view_name)
                    baseline[relative] = _digest(raw)
                    source_count += 1
                else:
                    files[relative] = raw
                    baseline[relative] = _digest(raw)
        if not source_count:
            raise ProjectWorkflowError(f"no {target_suffix} source files were found in the selected folder")
        _check_map(files)
        if state_root is None:
            if (root / ".rosetta").is_symlink():
                raise ProjectWorkflowError("project-local .rosetta state cannot be a symbolic link")
            state_root_path = root / ".rosetta" / "project-sessions"
        else:
            state_root_path = Path(state_root).resolve()
            if state_root_path.parent.name != ".rosetta" or state_root_path.parent.is_symlink():
                raise ProjectWorkflowError("project sessions must be stored in a workspace .rosetta directory")
        state_root_path.mkdir(parents=True, exist_ok=True)
        if state_root_path.is_symlink():
            raise ProjectWorkflowError("project session state directory cannot be a symbolic link")
        directory = state_root_path / uuid.uuid4().hex
        directory.mkdir()
        view_root = directory / "view"
        _write_map(view_root, files)
        target_entry = entry.relative_to(root).as_posix()
        view_entry = _target_name_for_view(target_entry, target_suffix, view_suffix)
        meta = {
            "session": directory.name,
            "pair": pair.name,
            "projectMode": "translated-fileset",
            "targetSuffix": target_suffix,
            "viewSuffix": view_suffix,
            "targetRoot": str(root),
            "sessionRoot": str(state_root_path.resolve()),
            "targetEntrypoint": target_entry,
            "viewEntrypoint": view_entry,
            "baseline": baseline,
            "baselineViewDigest": _map_digest(view_root),
            "editableViewFiles": sorted(editable_sources),
            "baselineViewFiles": {
                name: _digest(view_root.joinpath(*_safe_relative(name).parts).read_bytes())
                for name in editable_sources
            },
            "excludedSensitiveFiles": sorted(excluded_sensitive),
            "ownerSessionId": None,
            "createdAt": time.time(),
            "updatedAt": time.time(),
            "status": "open",
            "previewDigest": None,
            "previewFiles": [],
        }
        session = cls.__new__(cls)
        session.directory = directory.resolve()
        session.pipeline = None
        session.meta_path = directory / "session.json"
        session.view_root = view_root
        session.preview_root = directory / "preview"
        session.meta = meta
        session._save()
        return session, session.summary()

    @classmethod
    def load(cls, state_root: str | Path, session_id: str, *, pipeline=None) -> "ProjectSession":
        if not isinstance(session_id, str) or not (len(session_id) == 32 and all(c in "0123456789abcdef" for c in session_id)):
            raise ProjectWorkflowError("invalid project session id")
        base = Path(state_root).resolve()
        directory = base / session_id
        if directory.is_symlink() or not directory.is_dir() or directory.resolve().parent != base:
            raise ProjectWorkflowError("unknown project session")
        session = cls(directory, pipeline=pipeline)
        if session.meta.get("status") not in {"open", "previewed"}:
            raise ProjectWorkflowError("project session is no longer active")
        session._exclude_legacy_sensitive_copies()
        return session

    @classmethod
    def resume_from_metadata(cls, metadata_path: str | Path, *, pipeline=None) -> tuple["ProjectSession", dict]:
        path = Path(metadata_path)
        if path.name != "session.json" or path.is_symlink():
            raise ProjectWorkflowError("choose a Rosetta project session.json file")
        if path.parent.is_symlink() or path.parent.parent.is_symlink():
            raise ProjectWorkflowError("symbolic-link project session paths are not supported")
        directory = path.resolve(strict=True).parent
        if directory.parent.name != "project-sessions" or directory.parent.parent.name != ".rosetta":
            raise ProjectWorkflowError("project session is not inside a workspace .rosetta/project-sessions directory")
        try:
            meta = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ProjectWorkflowError(f"project session metadata is unavailable: {exc}") from exc
        session = cls.load(directory.parent, str(meta.get("session", "")), pipeline=pipeline)
        return session, session.summary()

    @staticmethod
    def state_root_for(entrypoint: str | Path) -> Path:
        return Path(entrypoint).resolve().parent / ".rosetta" / "project-sessions"

    def _save(self) -> None:
        self.meta["updatedAt"] = time.time()
        temp = self.meta_path.with_suffix(".json.tmp")
        temp.write_text(json.dumps(self.meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, self.meta_path)

    def _exclude_legacy_sensitive_copies(self) -> None:
        """Migrate resumable sessions created before sensitive-path filtering."""
        removed_view = _remove_sensitive_session_copies(self.view_root)
        removed_preview = _remove_sensitive_session_copies(self.preview_root)
        removed = sorted(set(removed_view + removed_preview))
        if not removed:
            return

        excluded = set(self.meta.get("excludedSensitiveFiles", []))
        excluded.update(removed)
        self.meta["excludedSensitiveFiles"] = sorted(excluded)
        self.meta["editableViewFiles"] = [
            name for name in self.meta.get("editableViewFiles", [])
            if not _is_sensitive_project_path(name)
        ]
        self.meta["baselineViewFiles"] = {
            name: digest for name, digest in self.meta.get("baselineViewFiles", {}).items()
            if not _is_sensitive_project_path(name)
        }
        self.meta["baseline"] = {
            name: digest for name, digest in self.meta.get("baseline", {}).items()
            if not _is_sensitive_project_path(name)
        }
        # A preview may contain any sensitive file that was copied in an older
        # session, so invalidate and remove the complete staged delivery.
        if self.preview_root.exists() and not self.preview_root.is_symlink():
            shutil.rmtree(self.preview_root)
        self.meta["status"] = "open"
        self.meta["previewDigest"] = None
        self.meta["previewFiles"] = []
        self.meta.pop("previewSummary", None)
        self.meta.pop("previewEntrypoint", None)
        self.meta["baselineViewDigest"] = _map_digest(self.view_root)
        self._save()

    def _entrypoint(self, root: Path) -> Path:
        rel = _safe_relative(self.meta["viewEntrypoint"])
        path = root.joinpath(*rel.parts)
        if not path.is_file() or path.is_symlink():
            raise ProjectWorkflowError(f"project entrypoint is missing or unsafe: {rel.as_posix()}")
        return path

    def summary(self) -> dict:
        files = _read_map(self.view_root)
        view_digest = _map_digest(self.view_root)
        target_root = Path(self.meta["targetRoot"])
        drifted = []
        for relative, expected in self.meta["baseline"].items():
            path = target_root.joinpath(*_safe_relative(relative).parts)
            if path.is_symlink():
                drifted.append(relative)
                continue
            if not path.is_file():
                current = None
            else:
                current = _digest(path.read_bytes())
            if current != expected:
                drifted.append(relative)
        dirty = view_digest != self.meta.get("baselineViewDigest")
        active = self.meta["status"] in {"open", "previewed"} and (
            dirty or time.time() - float(self.meta.get("updatedAt", 0)) < 30 * 60
        )
        return {
            "session": self.meta["session"],
            "pair": self.meta["pair"],
            "ownerSessionId": self.meta.get("ownerSessionId"),
            "targetRoot": self.meta["targetRoot"],
            "sessionRoot": str(self.directory.parent),
            "targetEntrypoint": self.meta["targetEntrypoint"],
            "viewEntrypoint": self.meta["viewEntrypoint"],
            "viewRoot": str(self.view_root),
            "excludedSensitiveFiles": sorted(self.meta.get("excludedSensitiveFiles", [])),
            "files": [
                {"path": name, "kind": "binary" if isinstance(content, bytes) else "text",
                 "bytes": len(content if isinstance(content, bytes) else content.encode("utf-8"))}
                for name, content in sorted(files.items())
            ],
            "targetPaths": [
                str(target_root.joinpath(*_safe_relative(
                    _target_name_for_view(name, self.meta["viewSuffix"], self.meta["targetSuffix"])
                ).parts))
                for name in sorted(self.meta.get("editableViewFiles", []))
            ],
            "dirty": dirty,
            "targetDrift": {"drifted": bool(drifted), "paths": drifted},
            "previewCandidate": self.meta["status"] == "previewed",
            "previewDigest": self.meta.get("previewDigest"),
            "previewFiles": self.meta.get("previewSummary", []),
            "viewDigest": view_digest,
            "active": active,
            "status": self.meta["status"],
            "updatedAt": self.meta["updatedAt"],
        }

    def read_file(self, relative: str) -> dict:
        rel = _safe_relative(relative)
        path = self.view_root.joinpath(*rel.parts)
        if path.is_symlink() or not path.is_file():
            raise ProjectWorkflowError(f"familiar-view file not found: {relative}")
        raw = path.read_bytes()
        if len(raw) > MAX_PROJECT_TEXT_BYTES:
            raise ProjectWorkflowError("file exceeds the 2 MiB read limit")
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ProjectWorkflowError("binary resources are preserved but cannot be read as text") from exc
        return {"path": rel.as_posix(), "content": text,
                "editable": rel.as_posix() in self.meta.get("editableViewFiles", [])}

    def write_file(self, relative: str, content: str) -> dict:
        if self.meta["status"] not in {"open", "previewed"}:
            raise ProjectWorkflowError("project session is not editable")
        rel = _safe_relative(relative)
        rel_name = rel.as_posix()
        editable = self.meta.setdefault("editableViewFiles", [])
        if rel_name not in editable and (self.view_root / Path(*rel.parts)).is_file():
            raise ProjectWorkflowError(
                f"{rel_name} is a carried-through project file, not an agent-view source"
            )
        if rel.suffix.lower() != self.meta["viewSuffix"]:
            raise ProjectWorkflowError(f"only {self.meta['viewSuffix']} familiar-view files can be edited or added")
        if rel_name not in editable:
            mapped_target = _target_name_for_view(rel_name, self.meta["viewSuffix"], self.meta["targetSuffix"])
            target_collision = Path(self.meta["targetRoot"]) / rel_name
            mapped_collision = Path(self.meta["targetRoot"]) / mapped_target
            if target_collision.exists() or mapped_collision.exists():
                raise ProjectWorkflowError(
                    f"{rel_name} is a carried-through project file, not an agent-view source; "
                    "choose a new familiar-view filename"
                )
        if not isinstance(content, str) or len(content.encode("utf-8")) > MAX_PROJECT_TEXT_BYTES:
            raise ProjectWorkflowError("project text must be a string no larger than 2 MiB")
        candidate_files = _read_map(self.view_root)
        candidate_files[rel_name] = content
        _check_map(candidate_files)
        path = self.view_root.joinpath(*rel.parts)
        current = self.view_root
        for part in rel.parts[:-1]:
            current = current / part
            if current.is_symlink():
                raise ProjectWorkflowError("symbolic-link paths are not supported in a project view")
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_symlink():
            raise ProjectWorkflowError("symbolic-link files are not supported in a project view")
        fd, temporary_name = tempfile.mkstemp(prefix=".rosetta-edit-", dir=path.parent)
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(content.encode("utf-8"))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary_path, path)
        finally:
            temporary_path.unlink(missing_ok=True)
        if rel_name not in editable:
            editable.append(rel_name)
            editable.sort()
        self.meta["status"] = "open"
        self.meta["previewDigest"] = None
        self.meta["previewFiles"] = []
        self.meta.pop("previewSummary", None)
        self._save()
        return {"path": rel.as_posix(), "bytes": len(content.encode("utf-8")), "stored": True}

    def preview(self) -> dict:
        view_digest = _map_digest(self.view_root)
        pair = self.meta["pair"]
        if self.meta.get("projectMode") == "translated-fileset":
            from .core import available_pairs, experimental_pairs
            pairs = {**available_pairs(), **experimental_pairs()}
            pair_obj = pairs[pair]
            output: dict[str, str | bytes] = {}
            warnings: list[str] = []
            for relative, content in _read_map(self.view_root).items():
                if (isinstance(content, str)
                        and relative in self.meta.get("editableViewFiles", [])):
                    translated = pair_obj.deliver(content)
                    if not translated.success:
                        raise ProjectWorkflowError(
                            f"cannot deliver {relative}: " + "; ".join(translated.errors)
                        )
                    target_name = _target_name_for_view(relative, self.meta["viewSuffix"], self.meta["targetSuffix"])
                    output[target_name] = translated.content
                    warnings.extend(translated.warnings)
                else:
                    output[relative] = content
            result = ProjectResult(True, output, warnings=warnings,
                                   entrypoint=self.meta["targetEntrypoint"])
        else:
            entry = self._entrypoint(self.view_root)
            result = (convert_typst_project(entry, pipeline=self.pipeline)
                      if pair == "LaTeX / Typst" and self.meta["viewSuffix"] == ".typ"
                      else convert_latex_project(entry, pipeline=self.pipeline))
        if not result.success:
            self.meta["status"] = "open"
            self.meta["previewDigest"] = None
            self.meta["previewFiles"] = []
            if self.preview_root.exists():
                if self.preview_root.resolve().parent != self.directory.resolve() or self.preview_root.is_symlink():
                    raise ProjectWorkflowError("refusing to remove preview data outside the project session")
                shutil.rmtree(self.preview_root)
            self._save()
            raise ProjectWorkflowError("; ".join(result.errors) or "project preview failed")
        # Conversion may reformat untouched source files. Preserve their exact
        # original bytes when their familiar view is unchanged and the target
        # has not drifted since open; only edited/new views go through delivery.
        target_root = Path(self.meta["targetRoot"])
        for view_name, baseline_view_hash in self.meta.get("baselineViewFiles", {}).items():
            view_path = self.view_root.joinpath(*_safe_relative(view_name).parts)
            if not view_path.is_file() or view_path.is_symlink():
                continue
            if _digest(view_path.read_bytes()) != baseline_view_hash:
                continue
            target_name = _target_name_for_view(
                view_name, self.meta["viewSuffix"], self.meta["targetSuffix"]
            )
            target_path = target_root.joinpath(*_safe_relative(target_name).parts)
            expected_target_hash = self.meta["baseline"].get(target_name)
            if (target_path.is_file() and not target_path.is_symlink()
                    and _digest(target_path.read_bytes()) == expected_target_hash):
                result.files[target_name] = target_path.read_bytes()
        for target_name, content in list(result.files.items()):
            if not isinstance(content, str):
                continue
            target_path = target_root.joinpath(*_safe_relative(target_name).parts)
            if not target_path.is_file() or target_path.is_symlink():
                continue
            matched, warning = _match_target_line_endings(content, target_path.read_bytes())
            result.files[target_name] = matched
            if warning:
                result.warnings.append(f"{target_name}: {warning}")
        _write_map(self.preview_root, result.files, replace=self.preview_root.exists())
        self.meta["status"] = "previewed"
        self.meta["previewDigest"] = view_digest
        self.meta["previewFiles"] = sorted(result.files)
        self.meta["previewSummary"] = self._diff_preview(result.files)
        self.meta["previewEntrypoint"] = result.entrypoint
        self._save()
        return {
            "session": self.meta["session"],
            "pair": pair,
            "targetRoot": self.meta["targetRoot"],
            "targetEntrypoint": result.entrypoint,
            "files": self._diff_preview(result.files),
            "warnings": result.warnings,
            "viewDigest": view_digest,
            "status": "previewed",
        }

    def _diff_preview(self, files: dict[str, str | bytes]) -> list[dict]:
        root = Path(self.meta["targetRoot"])
        out = []
        for rel_name, content in sorted(files.items()):
            rel = _safe_relative(rel_name)
            path = root.joinpath(*rel.parts)
            if path.is_symlink():
                raise ProjectWorkflowError(f"target became a symbolic link: {rel_name}")
            exists = path.is_file()
            expected = self.meta["baseline"].get(rel_name)
            raw = content if isinstance(content, bytes) else content.encode("utf-8")
            current = _digest(path.read_bytes()) if exists else None
            out.append({
                "path": rel_name,
                "kind": "binary" if isinstance(content, bytes) else "text",
                "bytes": len(raw),
                "change": "unchanged" if exists and current == _digest(raw) else ("modified" if exists else "added"),
                "targetDrift": current != expected,
            })
        return out

    def preview_content(self, relative: str) -> dict:
        if (self.meta.get("status") != "previewed"
                or not self.meta.get("previewDigest")
                or _map_digest(self.view_root) != self.meta.get("previewDigest")):
            raise ProjectWorkflowError("there is no preview for the current familiar-view project")
        rel = _safe_relative(relative)
        path = self.preview_root.joinpath(*rel.parts)
        if path.is_symlink() or not path.is_file():
            raise ProjectWorkflowError(f"preview file not found: {relative}")
        raw = path.read_bytes()
        try:
            content = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            content = None
        return {"path": rel.as_posix(), "content": content,
                "bytes": len(raw), "binary": content is None}

    def review_preview(self, max_bytes: int = 2_000_000) -> list[dict]:
        """Return bounded before/after text for a user-confirmed project preview."""
        if (self.meta.get("status") != "previewed"
                or not self.meta.get("previewDigest")
                or _map_digest(self.view_root) != self.meta.get("previewDigest")):
            raise ProjectWorkflowError("there is no preview for the current familiar-view project")
        root = Path(self.meta["targetRoot"])
        review: list[dict] = []
        total = 0
        for item in self.meta.get("previewSummary", []):
            if item.get("change") == "unchanged":
                continue
            rel = _safe_relative(item["path"])
            candidate_path = self.preview_root.joinpath(*rel.parts)
            target_path = root.joinpath(*rel.parts)
            if candidate_path.is_symlink() or target_path.is_symlink():
                raise ProjectWorkflowError("symbolic-link paths cannot be included in project review")
            try:
                target_path.parent.resolve().relative_to(root.resolve())
                candidate_path.parent.resolve().relative_to(self.preview_root.resolve())
            except ValueError as exc:
                raise ProjectWorkflowError("project review path escapes its managed directory") from exc
            candidate_size = candidate_path.stat().st_size
            target_size = target_path.stat().st_size if target_path.is_file() else 0
            total += candidate_size + target_size
            if total > max_bytes:
                raise ProjectWorkflowError("project review exceeds the UI limit; inspect changed files with ros_project_read")
            candidate_raw = candidate_path.read_bytes()
            target_raw = target_path.read_bytes() if target_path.is_file() else b""
            try:
                candidate = candidate_raw.decode("utf-8-sig")
                target = target_raw.decode("utf-8-sig") if target_path.exists() else ""
                binary = False
            except UnicodeDecodeError:
                candidate = target = None
                binary = True
            review.append({
                "path": rel.as_posix(),
                "change": item.get("change"),
                "binary": binary,
                "targetContent": target,
                "candidateContent": candidate,
            })
        return review

    def commit(self, expected_view_digest: str) -> dict:
        if self.meta["status"] != "previewed" or not self.meta.get("previewDigest"):
            raise ProjectWorkflowError("project must have a successful current preview before delivery")
        if _map_digest(self.view_root) != expected_view_digest or expected_view_digest != self.meta["previewDigest"]:
            raise ProjectWorkflowError("familiar-view files changed after preview; preview again")
        output = _read_map(self.preview_root)
        _check_map(output)
        root = Path(self.meta["targetRoot"]).resolve()
        changes: list[tuple[Path, bytes, bytes | None]] = []
        for rel_name, content in sorted(output.items()):
            rel = _safe_relative(rel_name)
            target = root.joinpath(*rel.parts)
            resolved_parent = target.parent.resolve()
            try:
                resolved_parent.relative_to(root)
            except ValueError as exc:
                raise ProjectWorkflowError(f"delivery path escapes project root: {rel_name}") from exc
            if target.is_symlink():
                raise ProjectWorkflowError(f"delivery refuses a symbolic-link target: {rel_name}")
            current = target.read_bytes() if target.is_file() else None
            expected = self.meta["baseline"].get(rel_name)
            current_digest = _digest(current) if current is not None else None
            if current_digest != expected:
                raise ProjectWorkflowError(f"target changed since project opened: {rel_name}; reopen and review")
            raw = content if isinstance(content, bytes) else content.encode("utf-8")
            if current != raw:
                changes.append((target, raw, current))

        history = self.directory / "h" / str(int(time.time() * 1000))
        backup_manifest: list[dict[str, str]] = []
        staged: list[tuple[Path, Path, Path | None]] = []
        applied: list[tuple[Path, Path | None, bytes | None]] = []
        try:
            for target, raw, previous in changes:
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.parent.resolve() != root and not target.parent.resolve().is_relative_to(root):
                    raise ProjectWorkflowError("delivery parent escapes project root")
                fd, temp_name = tempfile.mkstemp(prefix=".rosetta-project-", dir=target.parent)
                temp_path = Path(temp_name)
                with os.fdopen(fd, "wb") as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                backup = None
                if previous is not None:
                    backup = history / f"{len(backup_manifest):04x}.bak"
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    backup.write_bytes(previous)
                    backup_manifest.append({
                        "path": target.relative_to(root).as_posix(),
                        "file": backup.name,
                    })
                staged.append((target, temp_path, backup))
            if backup_manifest:
                (history / "manifest.json").write_text(
                    json.dumps(backup_manifest, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
            # Recheck every path immediately before the first publication.
            for target, _, _ in staged:
                rel = target.relative_to(root).as_posix()
                current = target.read_bytes() if target.is_file() else None
                expected = self.meta["baseline"].get(rel)
                if (_digest(current) if current is not None else None) != expected:
                    raise ProjectWorkflowError(f"target changed during delivery preparation: {rel}")
            for target, temp_path, backup in staged:
                rel = target.relative_to(root).as_posix()
                previous = target.read_bytes() if target.is_file() else None
                expected = self.meta["baseline"].get(rel)
                if (_digest(previous) if previous is not None else None) != expected:
                    raise ProjectWorkflowError(f"target changed immediately before delivery: {rel}")
                os.replace(temp_path, target)
                applied.append((target, backup, previous))
        except Exception:
            for target, backup, previous in reversed(applied):
                try:
                    if previous is None:
                        target.unlink(missing_ok=True)
                    else:
                        fd, temp_name = tempfile.mkstemp(prefix=".rosetta-rollback-", dir=target.parent)
                        with os.fdopen(fd, "wb") as stream:
                            stream.write(previous)
                            stream.flush()
                            os.fsync(stream.fileno())
                        os.replace(temp_name, target)
                except OSError:
                    pass
            for _, temp_path, _ in staged:
                temp_path.unlink(missing_ok=True)
            raise

        delivered = [target.relative_to(root).as_posix() for target, _, _ in changes]
        self.meta["status"] = "delivered"
        self.meta["deliveredFiles"] = delivered
        self.meta["deliveredAt"] = time.time()
        self.meta["previewDigest"] = None
        self.meta["previewSummary"] = []
        self._save()
        return {
            "session": self.meta["session"],
            "delivered": True,
            "filesWritten": delivered,
            "backupDirectory": str(history) if history.exists() else None,
        }

    def close(self) -> dict:
        discarded = self.meta["status"] in {"open", "previewed"} and (
            _map_digest(self.view_root) != self.meta.get("baselineViewDigest")
        )
        self.meta["status"] = "closed"
        self.meta["previewDigest"] = None
        self.meta["previewSummary"] = []
        self._save()
        return {"session": self.meta["session"], "closed": True,
                "discardedPendingEdits": discarded}


def open_project(entrypoint: str | Path, *, pipeline=None) -> tuple[ProjectSession, dict]:
    return ProjectSession.open(entrypoint, pipeline=pipeline)
