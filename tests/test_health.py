"""Tests for Ravo health checks and CLI."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import patch

from ravo.cli import main
from ravo.core.config import RavoConfig
from ravo.core.health import check_ollama_service, run_health_check
from ravo.core.interfaces import CheckStatus


def test_run_health_check_skip_ollama() -> None:
    report = run_health_check(RavoConfig(), check_ollama=False)
    assert report.ok is True
    by_name = {c.name: c for c in report.checks}
    assert by_name["python"].status == CheckStatus.OK
    assert by_name["config"].status == CheckStatus.OK
    assert by_name["ollama"].status == CheckStatus.SKIP


def test_check_ollama_service_reports_ready_models() -> None:
    fake_models = SimpleNamespace(
        models=[
            SimpleNamespace(model="qwen3:4b"),
            SimpleNamespace(model="qwen3:1.7b"),
        ]
    )
    with patch("ravo.core.health.ollama.Client") as mock_client_cls:
        mock_client_cls.return_value.list.return_value = fake_models
        result = check_ollama_service(RavoConfig())

    assert result.status == CheckStatus.OK
    assert "qwen3:4b" in result.detail
    assert "qwen3:1.7b" in result.detail


def test_check_ollama_service_warns_when_unreachable() -> None:
    with patch("ravo.core.health.ollama.Client") as mock_client_cls:
        mock_client_cls.return_value.list.side_effect = ConnectionError("refused")
        result = check_ollama_service(RavoConfig())

    assert result.status == CheckStatus.WARN
    assert "Unreachable" in result.detail


def test_cli_health_json_no_ollama(capsys) -> None:
    exit_code = main(["health", "--no-ollama", "--json"])
    assert exit_code == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["ok"] is True
    assert any(c["name"] == "ollama" and c["status"] == "skip" for c in payload["checks"])
