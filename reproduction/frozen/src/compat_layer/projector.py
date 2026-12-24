"""File projection engine — maintains bidirectional sync between
real (new-format) and shadow (old-format) directories.

This is the core mechanism that makes the compatibility layer work:

    REAL DIRECTORY (human)          SHADOW DIRECTORY (agent)
    ┌─────────────────────┐         ┌──────────────────────────┐
    │ paper.typ           │ ←new2old │ paper.tex               │
    │ query.prql          │ ───────→ │ query.sql               │
    │ script.nu           │ ←old2new │ script.sh               │
    │ figures/            │         │ figures/  (mirrored)     │
    │ refs.bib            │         │ refs.bib  (mirrored)     │
    └─────────────────────┘         └──────────────────────────┘

The agent works entirely within the shadow directory. It never sees the
new-format files and never needs to know the new tool exists.

The human works entirely within the real directory. They never see the
old-format shadow files (which are in a hidden .shadow/ subdirectory).
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Optional, Callable

from .interface import ToolAdapter, TranslationResult


# ---------------------------------------------------------------------------
# FileProjector
# ---------------------------------------------------------------------------


class FileProjector:
    """Maintains a shadow directory that projects old-format files
    onto new-format real files.

    The shadow directory is always a subdirectory of the real directory
    (default: `<real_dir>/.shadow/`). This keeps the relative path structure
    identical, so the agent sees the same directory tree as the human —
    just with different file extensions and translated content.

    Usage::

        adapter = PRQLAdapter()
        projector = FileProjector(
            adapter=adapter,
            real_dir=Path("./workspace"),
        )

        # Step 1: Set up the shadow directory
        projector.setup()
        # Now ./workspace/.shadow/ contains .sql versions

        # Step 2: Agent works in the shadow directory
        agent.run(projector.shadow_dir)
        # Agent reads query.sql, writes query.sql, validates with sqlite3

        # Step 3: Sync agent's changes back to real files
        results = projector.sync_all_to_real()
        # Now query.prql in the real directory contains the translated PRQL
    """

    # Name of the shadow subdirectory
    SHADOW_DIR_NAME = ".shadow"

    def __init__(
        self,
        adapter: ToolAdapter,
        real_dir: str | Path,
        shadow_dir: str | Path | None = None,
        *,
        on_before_translate: Callable[[str, str], None] | None = None,
        on_after_translate: Callable[[str, TranslationResult], None] | None = None,
    ):
        """Initialize a file projector.

        Args:
            adapter: The tool adapter that translates between formats.
            real_dir: Root directory containing real (new-format) files.
            shadow_dir: Where to create the shadow directory. Defaults to
                        `<real_dir>/.shadow/`.
            on_before_translate: Optional callback(path, direction) called
                before each translation. Useful for logging/profiling.
            on_after_translate: Optional callback(path, result) called
                after each translation.
        """
        self.adapter = adapter
        self.real_dir = Path(real_dir).resolve()
        self.shadow_dir = Path(shadow_dir or self.real_dir / self.SHADOW_DIR_NAME).resolve()

        # shadow_path (str) → real_path (str)
        self._file_map: dict[str, str] = {}

        # Hooks
        self._on_before_translate = on_before_translate
        self._on_after_translate = on_after_translate

        # Statistics
        self.stats = ProjectorStats()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def setup(self, *, force: bool = False) -> list[str]:
        """Initialize the shadow directory.

        Scans the real directory recursively:
        - Files matching `adapter.file_filter()` are translated (new→old)
          and written to the shadow directory with the old extension.
        - All other files are mirrored (copied) as-is.
        - Directory structure is preserved.

        Args:
            force: If True, re-translate all files even if shadow copies
                   already exist.

        Returns:
            List of shadow file paths that were created or updated.
        """
        created: list[str] = []

        if force and self.shadow_dir.exists():
            shutil.rmtree(self.shadow_dir)

        self.shadow_dir.mkdir(parents=True, exist_ok=True)

        for root, dirs, files in os.walk(self.real_dir):
            # Never recurse into the shadow directory itself
            if self.SHADOW_DIR_NAME in dirs:
                dirs.remove(self.SHADOW_DIR_NAME)

            # Skip common VCS / cache directories
            for skip_dir in (".git", "__pycache__", ".venv", "node_modules", ".claude"):
                if skip_dir in dirs:
                    dirs.remove(skip_dir)

            for filename in files:
                real_path = Path(root) / filename
                rel_path = real_path.relative_to(self.real_dir)

                if self.adapter.file_filter(filename):
                    # ---- Translatable file (new format) ----
                    shadow_path = self._make_shadow_path(rel_path)

                    if not force and shadow_path.exists():
                        created.append(str(shadow_path))
                        self._file_map[str(shadow_path)] = str(real_path)
                        continue

                    result = self._translate_file(
                        real_path, shadow_path, direction="new_to_old"
                    )
                    if result.success:
                        created.append(str(shadow_path))
                    else:
                        # Translation failed → mirror original as fallback
                        _warn(
                            f"new_to_old failed for {real_path}: {result.errors}; "
                            f"mirroring original as fallback"
                        )
                        self._mirror_file(real_path, rel_path, shadow_path)
                        created.append(str(shadow_path))
                else:
                    # ---- Non-translatable file (images, data, etc.) ----
                    shadow_path = self.shadow_dir / rel_path
                    if not shadow_path.exists() or force:
                        self._mirror_file(real_path, rel_path, shadow_path)
                    created.append(str(shadow_path))
                    self._file_map[str(shadow_path)] = str(real_path)

        return created

    def sync_to_real(self, shadow_path: str | Path) -> TranslationResult:
        """Sync a single shadow file's changes back to its real counterpart.

        Reads the shadow file (old format), translates it to new format,
        and writes the result to the real file.

        Args:
            shadow_path: Path to the shadow file (absolute or relative to cwd).

        Returns:
            TranslationResult indicating success/failure.
        """
        sp = Path(shadow_path)
        if not sp.exists():
            return TranslationResult.fail([f"Shadow file not found: {shadow_path}"])

        real_path_str = self._file_map.get(str(sp))
        if real_path_str is None:
            real_path_str = self._infer_real_path(sp)
        rp = Path(real_path_str)

        old_content = sp.read_text(encoding="utf-8")

        # Notify hooks
        if self._on_before_translate:
            self._on_before_translate(str(sp), "old_to_new")

        result = self.adapter.old_to_new(old_content, str(sp))

        if self._on_after_translate:
            self._on_after_translate(str(sp), result)

        if result.success:
            rp.parent.mkdir(parents=True, exist_ok=True)
            rp.write_text(result.content, encoding="utf-8")
            self.stats.synced_to_real += 1
            self.stats.bytes_translated += len(old_content)
        else:
            self.stats.failed_syncs += 1

        return result

    def sync_all_to_real(self) -> list[TranslationResult]:
        """Sync ALL shadow files back to real files.

        Walks the entire shadow directory and calls sync_to_real() on
        every file that has a registered mapping.

        Returns:
            List of TranslationResult, one per file.
        """
        results: list[TranslationResult] = []
        for root, _dirs, files in os.walk(self.shadow_dir):
            for filename in files:
                sp = Path(root) / filename
                if str(sp) in self._file_map or filename.endswith(
                    self.adapter.old_extension
                ):
                    results.append(self.sync_to_real(str(sp)))
        return results

    def sync_to_shadow(self, real_path: str | Path) -> TranslationResult:
        """Sync a real file's changes back to its shadow counterpart.

        Use this when the human modifies a real file and the agent
        needs to see the latest version.

        Args:
            real_path: Path to the real file.

        Returns:
            TranslationResult indicating success/failure.
        """
        rp = Path(real_path).resolve()
        if not rp.exists():
            return TranslationResult.fail([f"Real file not found: {real_path}"])

        # Find or infer the shadow path
        shadow_path_str: str | None = None
        for s, r in self._file_map.items():
            if r == str(rp):
                shadow_path_str = s
                break

        if shadow_path_str is None:
            # Try to infer from extension
            rel = rp.relative_to(self.real_dir)
            shadow_path = self._make_shadow_path(rel)
        else:
            shadow_path = Path(shadow_path_str)

        result = self._translate_file(rp, shadow_path, direction="new_to_old")
        if result.success:
            self._file_map[str(shadow_path)] = str(rp)
        return result

    def get_real_path(self, shadow_path: str | Path) -> str:
        """Look up the real path corresponding to a shadow path."""
        sp = str(shadow_path)
        if sp in self._file_map:
            return self._file_map[sp]
        return self._infer_real_path(Path(sp))

    def list_mappings(self) -> dict[str, str]:
        """Return a copy of the shadow→real file mapping."""
        return dict(self._file_map)

    def diff(self) -> list[str]:
        """List shadow files that differ from their real counterparts.

        Returns paths (relative to shadow_dir) of files that need syncing.
        """
        changed: list[str] = []
        for shadow_str, real_str in self._file_map.items():
            sp = Path(shadow_str)
            rp = Path(real_str)
            if not sp.exists() or not rp.exists():
                changed.append(str(sp.relative_to(self.shadow_dir)))
                continue

            # For translatable files, compare old content vs re-translated
            if sp.suffix.lower() == self.adapter.old_extension.lower():
                old_content = sp.read_text(encoding="utf-8")
                real_content = rp.read_text(encoding="utf-8")
                # Translate real→old and compare with shadow
                re_translated = self.adapter.new_to_old(real_content, str(rp))
                if re_translated.success and re_translated.content != old_content:
                    changed.append(str(sp.relative_to(self.shadow_dir)))
            else:
                # For mirrored files, compare directly
                if sp.read_bytes() != rp.read_bytes():
                    changed.append(str(sp.relative_to(self.shadow_dir)))
        return changed

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _make_shadow_path(self, rel_path: Path) -> Path:
        """Convert a relative real path to its shadow equivalent."""
        old_name = self.adapter.get_old_path(rel_path.name)
        return self.shadow_dir / rel_path.parent / Path(old_name).name

    def _translate_file(
        self,
        real_path: Path,
        shadow_path: Path,
        direction: str,
    ) -> TranslationResult:
        """Translate content between a real file and its shadow counterpart."""
        content = real_path.read_text(encoding="utf-8")

        if self._on_before_translate:
            self._on_before_translate(str(real_path), direction)

        if direction == "new_to_old":
            result = self.adapter.new_to_old(content, str(real_path))
        else:
            result = self.adapter.old_to_new(content, str(real_path))

        if self._on_after_translate:
            self._on_after_translate(str(real_path), result)

        if result.success:
            shadow_path.parent.mkdir(parents=True, exist_ok=True)
            shadow_path.write_text(result.content, encoding="utf-8")
            self._file_map[str(shadow_path)] = str(real_path)
            self.stats.files_translated += 1
            self.stats.bytes_translated += len(content)
        else:
            self.stats.failed_translations += 1

        return result

    def _mirror_file(self, real_path: Path, rel_path: Path, shadow_path: Path):
        """Copy a non-translatable file as-is to the shadow directory."""
        shadow_path.parent.mkdir(parents=True, exist_ok=True)
        # For large files, use copy2 to preserve metadata
        if not shadow_path.exists() or (
            real_path.stat().st_mtime > shadow_path.stat().st_mtime
        ):
            shutil.copy2(real_path, shadow_path)
        self._file_map[str(shadow_path)] = str(real_path)
        self.stats.files_mirrored += 1

    def _infer_real_path(self, shadow_path: Path) -> str:
        """Infer the real path from a shadow path when no mapping exists."""
        try:
            rel = shadow_path.relative_to(self.shadow_dir)
        except ValueError:
            # Shadow path is not under shadow_dir; try extension swap
            return self.adapter.get_new_path(shadow_path)

        new_name = self.adapter.get_new_path(rel.name)
        return str(self.real_dir / rel.parent / Path(new_name).name)


# ---------------------------------------------------------------------------
# ProjectorStats
# ---------------------------------------------------------------------------


class ProjectorStats:
    """Accumulated statistics for a FileProjector instance."""

    def __init__(self):
        self.files_translated: int = 0
        self.files_mirrored: int = 0
        self.failed_translations: int = 0
        self.synced_to_real: int = 0
        self.failed_syncs: int = 0
        self.bytes_translated: int = 0

    @property
    def total_files(self) -> int:
        return self.files_translated + self.files_mirrored

    def reset(self):
        for attr in self.__dict__:
            setattr(self, attr, 0)

    def __repr__(self) -> str:
        return (
            f"ProjectorStats(translated={self.files_translated}, "
            f"mirrored={self.files_mirrored}, "
            f"failed_trans={self.failed_translations}, "
            f"synced={self.synced_to_real}, "
            f"failed_sync={self.failed_syncs}, "
            f"bytes={self.bytes_translated})"
        )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _warn(msg: str):
    """Emit a warning without pulling in the warnings module."""
    import warnings
    warnings.warn(msg, stacklevel=3)
