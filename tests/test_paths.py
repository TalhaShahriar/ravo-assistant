"""Unit tests for runtime path resolution in dev and frozen modes."""

from __future__ import annotations

import sys
from pathlib import Path

from ravo.core import paths


def test_dev_mode_uses_cwd_relative_paths(monkeypatch) -> None:
    monkeypatch.delenv("RAVO_DATA_DIR", raising=False)
    monkeypatch.setattr(sys, "frozen", False, raising=False)

    assert paths.get_app_home() == Path.cwd()
    assert paths.get_data_dir() == Path.cwd() / "data"
    assert paths.get_logs_dir() == Path.cwd() / "logs"
    assert paths.resolve_runtime_path("data/browser_profile") == Path("data/browser_profile")


def test_env_override_redirects_runtime_paths(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("RAVO_DATA_DIR", str(tmp_path))
    assert paths.get_app_home() == tmp_path
    assert paths.get_db_path() == tmp_path / "data" / "ravo.db"
    assert paths.get_audit_log_path() == tmp_path / "logs" / "audit.jsonl"
    assert paths.resolve_runtime_path("data/browser_profile") == (
        tmp_path / "data" / "browser_profile"
    )


def test_frozen_mode_uses_local_app_data(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("RAVO_DATA_DIR", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(sys, "frozen", True, raising=False)

    expected = tmp_path / "Ravo"
    assert paths.is_frozen() is True
    assert paths.get_app_home() == expected
    assert paths.get_db_path() == expected / "data" / "ravo.db"
    assert paths.get_audit_log_path() == expected / "logs" / "audit.jsonl"
    assert paths.resolve_runtime_path("data/browser_profile") == (
        expected / "data" / "browser_profile"
    )
