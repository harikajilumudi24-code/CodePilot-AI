from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from app.core.config import Settings

_PROJECT_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
_IGNORED_DIRS = frozenset({"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".codepilot_deps"})
_LANGUAGE_BY_EXT: dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".html": "html",
    ".htm": "html",
    ".css": "css",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".svg": "xml",
    ".txt": "text",
    ".md": "markdown",
    ".json": "json",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".ini": "ini",
    ".cfg": "ini",
    ".csv": "csv",
    ".sh": "shell",
}


class WorkspaceError(Exception):
    """Base exception for workspace and file management failures."""


class InvalidWorkspacePathError(WorkspaceError):
    """Raised when a project ID or relative file path fails security validation."""


class WorkspaceFileNotFoundError(WorkspaceError):
    """Raised when a requested workspace file does not exist."""


class WorkspaceFileExistsError(WorkspaceError):
    """Raised when creating a file that already exists without overwrite=True."""


class WorkspaceFileTooLargeError(WorkspaceError):
    """Raised when file content exceeds the configured maximum size."""


@dataclass(frozen=True)
class WorkspaceFileMeta:
    path: str
    size_bytes: int
    sha256: str
    language: str
    is_test: bool
    updated_at: datetime


@dataclass(frozen=True)
class WorkspaceFileData(WorkspaceFileMeta):
    content: str


@dataclass(frozen=True)
class _StagedEntry:
    target: Path
    normalized_path: str
    content: str
    raw_bytes: bytes
    staged_path: Path
    previous_bytes: bytes | None


@dataclass
class StagedFileBatch:
    """Transactional filesystem staging batch supporting atomic apply and rollback."""

    manager: "WorkspaceManager"
    project_id: str
    project_dir: Path
    staging_dir: Path
    entries: list[_StagedEntry]
    applied_entries: list[_StagedEntry] = field(default_factory=list)
    applied: bool = False
    rolled_back: bool = False

    def apply(self) -> list[WorkspaceFileData]:
        """Move staged files into their workspace targets, rolling back on any failure."""
        if self.applied:
            raise WorkspaceError("Staged file batch has already been applied.")
        if self.rolled_back:
            raise WorkspaceError("Staged file batch has already been rolled back.")

        results: list[WorkspaceFileData] = []
        try:
            for entry in self.entries:
                entry.target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(entry.staged_path, entry.target)
                self.applied_entries.append(entry)
                meta = self.manager._build_meta(entry.target, entry.normalized_path, entry.raw_bytes)
                results.append(
                    WorkspaceFileData(
                        path=meta.path,
                        size_bytes=meta.size_bytes,
                        sha256=meta.sha256,
                        language=meta.language,
                        is_test=meta.is_test,
                        updated_at=meta.updated_at,
                        content=entry.content,
                    )
                )
            self.applied = True
            return results
        except Exception:
            self.rollback()
            raise
        finally:
            self.cleanup_staging()

    def rollback(self) -> None:
        """Restore any targets modified by this batch to their exact pre-batch state."""
        if self.rolled_back:
            return
        self.rolled_back = True
        try:
            for entry in reversed(self.applied_entries):
                if entry.previous_bytes is not None:
                    self.manager._write_atomic(entry.target, entry.previous_bytes)
                else:
                    entry.target.unlink(missing_ok=True)
                    self.manager._prune_empty_parents(entry.target.parent, self.project_dir)
        finally:
            self.cleanup_staging()

    def cleanup_staging(self) -> None:
        if self.staging_dir.exists():
            shutil.rmtree(self.staging_dir, ignore_errors=True)


def infer_language(relative_path: str) -> str:
    ext = PurePosixPath(relative_path).suffix.lower()
    return _LANGUAGE_BY_EXT.get(ext, "text")


def is_test_file(relative_path: str) -> bool:
    posix = PurePosixPath(relative_path)
    name = posix.name.lower()
    if name.startswith("test_") or name.endswith("_test.py"):
        return True
    return "tests" in {part.lower() for part in posix.parts[:-1]}


class WorkspaceManager:
    """Manages isolated per-project directories and secure workspace file operations."""

    def __init__(self, workspace_root: str | Path, *, max_file_bytes: int = 1_048_576) -> None:
        self._root = Path(workspace_root).resolve()
        self._max_file_bytes = max_file_bytes
        self._root.mkdir(parents=True, exist_ok=True)

    @classmethod
    def from_settings(cls, settings: Settings) -> WorkspaceManager:
        return cls(
            workspace_root=settings.workspace_root,
            max_file_bytes=settings.workspace_max_file_bytes,
        )

    @property
    def root(self) -> Path:
        return self._root

    def _validate_project_id(self, project_id: str) -> str:
        if not project_id or not _PROJECT_ID_PATTERN.match(project_id):
            raise InvalidWorkspacePathError(f"Invalid project identifier '{project_id}'.")
        return project_id

    def get_project_workspace(self, project_id: str) -> Path:
        safe_id = self._validate_project_id(project_id)
        if self._root.is_symlink():
            raise InvalidWorkspacePathError("Workspace root cannot be a symbolic link.")
        project_dir = (self._root / safe_id).resolve(strict=False)
        if not project_dir.is_relative_to(self._root) or project_dir == self._root:
            raise InvalidWorkspacePathError("Project workspace resolves outside workspace root.")
        if project_dir.exists() and project_dir.is_symlink():
            raise InvalidWorkspacePathError("Project workspace cannot be a symbolic link.")
        return project_dir

    def ensure_project_workspace(self, project_id: str) -> Path:
        project_dir = self.get_project_workspace(project_id)
        project_dir.mkdir(parents=True, exist_ok=True)
        return project_dir

    def delete_project_workspace(self, project_id: str) -> None:
        project_dir = self.get_project_workspace(project_id)
        if project_dir.exists():
            shutil.rmtree(project_dir)

    def normalize_relative_path(self, raw_path: str) -> str:
        if not isinstance(raw_path, str) or not raw_path:
            raise InvalidWorkspacePathError("File path cannot be empty.")
        if "\x00" in raw_path or "\\" in raw_path:
            raise InvalidWorkspacePathError("File path contains forbidden characters.")
        if any(ord(ch) < 32 for ch in raw_path):
            raise InvalidWorkspacePathError("File path contains control characters.")
        if raw_path.startswith("/") or (len(raw_path) >= 2 and raw_path[1] == ":"):
            raise InvalidWorkspacePathError("Absolute or drive-qualified paths are not allowed.")

        parts = raw_path.split("/")
        for part in parts:
            if not part or part in {".", "..", ".git", ".codepilot_deps"}:
                raise InvalidWorkspacePathError(f"Unsafe path segment in '{raw_path}'.")

        normalized = "/".join(parts)
        if len(normalized) > 512:
            raise InvalidWorkspacePathError("File path exceeds maximum length of 512 characters.")
        return normalized

    def resolve_file_path(self, project_id: str, raw_path: str) -> tuple[Path, str]:
        project_dir = self.ensure_project_workspace(project_id)
        normalized = self.normalize_relative_path(raw_path)

        current = project_dir
        for part in normalized.split("/"):
            current = current / part
            if current.exists() and current.is_symlink():
                raise InvalidWorkspacePathError("Symbolic links are not permitted in workspaces.")

        resolved = current.resolve(strict=False)
        if not resolved.is_relative_to(project_dir) or resolved == project_dir:
            raise InvalidWorkspacePathError("Resolved path escapes project workspace.")
        return resolved, normalized

    def _validate_content_bytes(self, content: str) -> bytes:
        try:
            encoded = content.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise InvalidWorkspacePathError("File content must be valid UTF-8.") from exc
        if len(encoded) > self._max_file_bytes:
            raise WorkspaceFileTooLargeError(
                f"File size ({len(encoded)} bytes) exceeds limit ({self._max_file_bytes} bytes)."
            )
        return encoded

    def _build_meta(self, target: Path, normalized_path: str, raw_bytes: bytes) -> WorkspaceFileMeta:
        stat = target.stat()
        return WorkspaceFileMeta(
            path=normalized_path,
            size_bytes=len(raw_bytes),
            sha256=hashlib.sha256(raw_bytes).hexdigest(),
            language=infer_language(normalized_path),
            is_test=is_test_file(normalized_path),
            updated_at=datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc),
        )

    def _write_atomic(self, target: Path, raw_bytes: bytes) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=".cp_tmp_", dir=str(target.parent))
        temp_path = Path(temp_name)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(raw_bytes)
            os.replace(temp_path, target)
        except Exception:
            if temp_path.exists():
                temp_path.unlink(missing_ok=True)
            raise

    def list_files(self, project_id: str) -> list[WorkspaceFileMeta]:
        project_dir = self.ensure_project_workspace(project_id)
        items: list[WorkspaceFileMeta] = []

        for current_root, dir_names, file_names in os.walk(project_dir, followlinks=False):
            dir_path = Path(current_root)
            dir_names[:] = sorted(
                name
                for name in dir_names
                if name not in _IGNORED_DIRS
                and name != ".git"
                and not name.startswith(".cp_stage_")
                and not (dir_path / name).is_symlink()
            )
            for file_name in sorted(file_names):
                if file_name.startswith(".cp_tmp_"):
                    continue
                file_path = dir_path / file_name
                if file_path.is_symlink() or not file_path.is_file():
                    continue
                rel_posix = file_path.relative_to(project_dir).as_posix()
                raw_bytes = file_path.read_bytes()
                items.append(self._build_meta(file_path, rel_posix, raw_bytes))

        items.sort(key=lambda item: item.path)
        return items

    def read_file(self, project_id: str, raw_path: str) -> WorkspaceFileData:
        target, normalized = self.resolve_file_path(project_id, raw_path)
        if not target.exists() or not target.is_file():
            raise WorkspaceFileNotFoundError(f"File '{normalized}' not found in workspace.")

        size = target.stat().st_size
        if size > self._max_file_bytes:
            raise WorkspaceFileTooLargeError(
                f"File '{normalized}' ({size} bytes) exceeds readable limit ({self._max_file_bytes} bytes)."
            )

        raw_bytes = target.read_bytes()
        try:
            content = raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise InvalidWorkspacePathError(f"File '{normalized}' is not valid UTF-8 text.") from exc

        meta = self._build_meta(target, normalized, raw_bytes)
        return WorkspaceFileData(
            path=meta.path,
            size_bytes=meta.size_bytes,
            sha256=meta.sha256,
            language=meta.language,
            is_test=meta.is_test,
            updated_at=meta.updated_at,
            content=content,
        )

    def create_file(
        self,
        project_id: str,
        raw_path: str,
        content: str,
        *,
        overwrite: bool = False,
    ) -> WorkspaceFileData:
        target, normalized = self.resolve_file_path(project_id, raw_path)
        if target.exists():
            if target.is_dir():
                raise InvalidWorkspacePathError(f"Path '{normalized}' is a directory.")
            if not overwrite:
                raise WorkspaceFileExistsError(f"File '{normalized}' already exists.")

        raw_bytes = self._validate_content_bytes(content)
        self._write_atomic(target, raw_bytes)
        meta = self._build_meta(target, normalized, raw_bytes)
        return WorkspaceFileData(
            path=meta.path,
            size_bytes=meta.size_bytes,
            sha256=meta.sha256,
            language=meta.language,
            is_test=meta.is_test,
            updated_at=meta.updated_at,
            content=content,
        )

    def update_file(self, project_id: str, raw_path: str, content: str) -> WorkspaceFileData:
        target, normalized = self.resolve_file_path(project_id, raw_path)
        if not target.exists() or not target.is_file():
            raise WorkspaceFileNotFoundError(f"File '{normalized}' not found in workspace.")

        raw_bytes = self._validate_content_bytes(content)
        self._write_atomic(target, raw_bytes)
        meta = self._build_meta(target, normalized, raw_bytes)
        return WorkspaceFileData(
            path=meta.path,
            size_bytes=meta.size_bytes,
            sha256=meta.sha256,
            language=meta.language,
            is_test=meta.is_test,
            updated_at=meta.updated_at,
            content=content,
        )

    def upsert_file(self, project_id: str, raw_path: str, content: str) -> tuple[WorkspaceFileData, bool]:
        target, normalized = self.resolve_file_path(project_id, raw_path)
        if target.exists() and target.is_dir():
            raise InvalidWorkspacePathError(f"Path '{normalized}' is a directory.")
        existed = target.exists()
        data = self.create_file(project_id, normalized, content, overwrite=True)
        return data, not existed

    def delete_file(self, project_id: str, raw_path: str) -> None:
        project_dir = self.ensure_project_workspace(project_id)
        target, normalized = self.resolve_file_path(project_id, raw_path)
        if not target.exists() or not target.is_file():
            raise WorkspaceFileNotFoundError(f"File '{normalized}' not found in workspace.")
        target.unlink()
        self._prune_empty_parents(target.parent, project_dir)

    def _prune_empty_parents(self, parent: Path, project_dir: Path) -> None:
        current = parent
        while current != project_dir and current.is_relative_to(project_dir):
            try:
                current.rmdir()
            except OSError:
                break
            current = current.parent

    def stage_batch(self, project_id: str, files: Sequence[tuple[str, str]]) -> StagedFileBatch:
        """Validate and stage a multi-file batch before applying or rolling back."""
        if not files:
            raise InvalidWorkspacePathError("File batch cannot be empty.")

        project_dir = self.ensure_project_workspace(project_id)
        seen_paths: set[str] = set()
        validated: list[tuple[Path, str, str, bytes]] = []

        for raw_path, content in files:
            target, normalized = self.resolve_file_path(project_id, raw_path)
            if normalized in seen_paths:
                raise InvalidWorkspacePathError(f"Duplicate file path '{normalized}' in batch.")
            if target.exists() and target.is_dir():
                raise InvalidWorkspacePathError(f"Path '{normalized}' is a directory.")
            raw_bytes = self._validate_content_bytes(content)
            seen_paths.add(normalized)
            validated.append((target, normalized, content, raw_bytes))

        # Prevent path/directory collisions inside the same batch (e.g. 'app' and 'app/main.py')
        for normalized in seen_paths:
            prefix = f"{normalized}/"
            if any(other.startswith(prefix) for other in seen_paths if other != normalized):
                raise InvalidWorkspacePathError(
                    f"Conflicting file and directory path '{normalized}' in batch."
                )

        staging_dir = Path(tempfile.mkdtemp(prefix=".cp_stage_", dir=str(project_dir)))
        entries: list[_StagedEntry] = []
        try:
            for idx, (target, normalized, content, raw_bytes) in enumerate(validated):
                staged_path = staging_dir / f"item_{idx}.tmp"
                staged_path.write_bytes(raw_bytes)
                previous_bytes = target.read_bytes() if target.exists() and target.is_file() else None
                entries.append(
                    _StagedEntry(
                        target=target,
                        normalized_path=normalized,
                        content=content,
                        raw_bytes=raw_bytes,
                        staged_path=staged_path,
                        previous_bytes=previous_bytes,
                    )
                )
        except Exception:
            if staging_dir.exists():
                shutil.rmtree(staging_dir, ignore_errors=True)
            raise

        return StagedFileBatch(
            manager=self,
            project_id=project_id,
            project_dir=project_dir,
            staging_dir=staging_dir,
            entries=entries,
        )

    def reconcile_files(
        self,
        project_id: str,
        *,
        committed_contents: dict[str, str],
        paths_to_reconcile: set[str],
    ) -> None:
        """Reconcile workspace files on disk against known committed DB snapshots."""
        project_dir = self.ensure_project_workspace(project_id)
        for rel_path in sorted(paths_to_reconcile):
            target, normalized = self.resolve_file_path(project_id, rel_path)
            if normalized in committed_contents:
                raw_bytes = self._validate_content_bytes(committed_contents[normalized])
                self._write_atomic(target, raw_bytes)
            elif target.exists() and target.is_file():
                target.unlink()
                self._prune_empty_parents(target.parent, project_dir)
