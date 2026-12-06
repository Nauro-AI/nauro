"""Directory creation must not open directories for fsync on Windows."""

import os

from nauro.store import submission_records as records


def test_ensure_directory_skips_directory_open_on_windows(tmp_path, monkeypatch):
    real_open = os.open

    def refuse_directories(path, flags, *args, **kwargs):
        if os.path.isdir(path):
            raise PermissionError(13, "Permission denied", os.fspath(path))
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(records, "WINDOWS", True, raising=False)
    monkeypatch.setattr(os, "open", refuse_directories)

    target = tmp_path / "submissions" / "project"
    records._ensure_directory(target)

    assert target.is_dir()
