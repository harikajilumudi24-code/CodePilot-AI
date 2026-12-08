from pathlib import Path

import pytest

from app.services.workspace_manager import (
    InvalidWorkspacePathError,
    WorkspaceFileExistsError,
    WorkspaceFileNotFoundError,
    WorkspaceFileTooLargeError,
    WorkspaceManager,
)


def test_workspace_isolation_and_crud(tmp_path: Path) -> None:
    manager = WorkspaceManager(tmp_path / "workspaces", max_file_bytes=4096)

    ws_a = manager.ensure_project_workspace("proj-a")
    ws_b = manager.ensure_project_workspace("proj-b")
    assert ws_a.is_dir()
    assert ws_b.is_dir()
    assert ws_a != ws_b

    created = manager.create_file("proj-a", "src/main.py", "print('hello')\n")
    assert created.path == "src/main.py"
    assert created.language == "python"
    assert created.is_test is False
    assert created.size_bytes == len(b"print('hello')\n")

    test_file = manager.create_file("proj-a", "tests/test_main.py", "def test_ok():\n    assert True\n")
    assert test_file.is_test is True

    # Project B remains isolated
    assert manager.list_files("proj-b") == []

    # Duplicate create fails without overwrite=True
    with pytest.raises(WorkspaceFileExistsError):
        manager.create_file("proj-a", "src/main.py", "print('new')\n")

    # Overwrite succeeds
    overwritten = manager.create_file("proj-a", "src/main.py", "print('v2')\n", overwrite=True)
    assert overwritten.content == "print('v2')\n"

    # Update existing
    updated = manager.update_file("proj-a", "src/main.py", "print('v3')\n")
    assert updated.content == "print('v3')\n"

    # Upsert creates new and updates existing
    upserted_new, was_created = manager.upsert_file("proj-a", "README.md", "# Demo\n")
    assert was_created is True
    assert upserted_new.language == "markdown"

    upserted_old, was_created_2 = manager.upsert_file("proj-a", "README.md", "# Demo v2\n")
    assert was_created_2 is False
    assert upserted_old.content == "# Demo v2\n"

    # Read & list
    read_back = manager.read_file("proj-a", "src/main.py")
    assert read_back.content == "print('v3')\n"

    listed = manager.list_files("proj-a")
    assert [item.path for item in listed] == ["README.md", "src/main.py", "tests/test_main.py"]

    # Delete file and prune empty parent directory
    manager.delete_file("proj-a", "src/main.py")
    assert not (ws_a / "src").exists()
    with pytest.raises(WorkspaceFileNotFoundError):
        manager.read_file("proj-a", "src/main.py")

    # Delete whole project workspace
    manager.delete_project_workspace("proj-a")
    assert not ws_a.exists()
    assert ws_b.exists()


@pytest.mark.parametrize(
    "bad_path",
    [
        "",
        "../outside.py",
        "src/../../outside.py",
        "/etc/passwd",
        "C:/Windows/win.ini",
        "src\\main.py",
        "..\\secret.py",
        "src//main.py",
        "./main.py",
        ".git/config",
        "bad\x00file.py",
        "bad\nfile.py",
    ],
)
def test_workspace_rejects_unsafe_paths(tmp_path: Path, bad_path: str) -> None:
    manager = WorkspaceManager(tmp_path / "workspaces")
    with pytest.raises(InvalidWorkspacePathError):
        manager.create_file("proj-sec", bad_path, "x = 1\n")


@pytest.mark.parametrize("bad_project_id", ["", "../other", "a/b", "a\\b", ".hidden", "proj space"])
def test_workspace_rejects_unsafe_project_ids(tmp_path: Path, bad_project_id: str) -> None:
    manager = WorkspaceManager(tmp_path / "workspaces")
    with pytest.raises(InvalidWorkspacePathError):
        manager.ensure_project_workspace(bad_project_id)


def test_workspace_enforces_size_and_utf8_limits(tmp_path: Path) -> None:
    manager = WorkspaceManager(tmp_path / "workspaces", max_file_bytes=32)

    with pytest.raises(WorkspaceFileTooLargeError):
        manager.create_file("proj-size", "big.txt", "a" * 64)

    ws = manager.ensure_project_workspace("proj-size")
    (ws / "binary.bin").write_bytes(b"\xff\xfe\x00\x01")
    with pytest.raises(InvalidWorkspacePathError):
        manager.read_file("proj-size", "binary.bin")


def test_workspace_rejects_symlinks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manager = WorkspaceManager(tmp_path / "workspaces")
    ws = manager.ensure_project_workspace("proj-sym")
    manager.create_file("proj-sym", "normal.txt", "safe\n")
    link_path = ws / "leak.txt"
    link_path.write_text("simulated symlink target", encoding="utf-8")

    real_is_symlink = Path.is_symlink

    def fake_is_symlink(self: Path) -> bool:
        if self == link_path:
            return True
        return real_is_symlink(self)

    monkeypatch.setattr(Path, "is_symlink", fake_is_symlink)

    # list_files ignores symlinks and read_file rejects them explicitly
    assert [f.path for f in manager.list_files("proj-sym")] == ["normal.txt"]
    with pytest.raises(InvalidWorkspacePathError):
        manager.read_file("proj-sym", "leak.txt")
    with pytest.raises(InvalidWorkspacePathError):
        manager.create_file("proj-sym", "leak.txt", "overwrite", overwrite=True)
