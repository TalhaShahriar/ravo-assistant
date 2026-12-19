"""System and Ollama health checks for Ravo."""

from __future__ import annotations

import sys

import ollama
import psutil

from ravo.core.config import RavoConfig
from ravo.core.interfaces import CheckStatus, HealthCheckItem, HealthReport


def check_python_version() -> HealthCheckItem:
    """Verify Python 3.11+ is active."""
    ver = sys.version_info
    version_str = f"{ver.major}.{ver.minor}.{ver.micro}"
    if (ver.major, ver.minor) >= (3, 11):
        return HealthCheckItem(
            name="python",
            status=CheckStatus.OK,
            detail=f"Python {version_str}",
        )
    return HealthCheckItem(
        name="python",
        status=CheckStatus.FAIL,
        detail=f"Python {version_str} found; 3.11+ required",
    )


def check_memory(threshold_mb: int) -> HealthCheckItem:
    """Check available system memory against the configured threshold."""
    mem = psutil.virtual_memory()
    avail_mb = mem.available // (1024 * 1024)
    total_gb = mem.total / (1024**3)
    if avail_mb >= threshold_mb:
        return HealthCheckItem(
            name="memory",
            status=CheckStatus.OK,
            detail=f"{avail_mb} MB available / {total_gb:.1f} GB total",
        )
    return HealthCheckItem(
        name="memory",
        status=CheckStatus.WARN,
        detail=(
            f"{avail_mb} MB available / {total_gb:.1f} GB total "
            f"(below {threshold_mb} MB threshold)"
        ),
    )


def check_ollama_service(config: RavoConfig) -> HealthCheckItem:
    """Verify local Ollama reachability and configured baseline models."""
    try:
        client = ollama.Client(host=config.llm.base_url, timeout=3.0)
        response = client.list()
    except Exception as exc:
        return HealthCheckItem(
            name="ollama",
            status=CheckStatus.WARN,
            detail=f"Unreachable at {config.llm.base_url} ({exc})",
        )

    models = getattr(response, "models", None)
    if models is None and isinstance(response, dict):
        models = response.get("models", [])
    available_names = {
        getattr(m, "model", None) or (m.get("model") if isinstance(m, dict) else None)
        for m in (models or [])
    }
    available_names.discard(None)

    missing = [
        m for m in (config.llm.model, config.llm.fallback_model) if m not in available_names
    ]
    if missing:
        return HealthCheckItem(
            name="ollama",
            status=CheckStatus.WARN,
            detail=f"Connected at {config.llm.base_url}; missing model(s): {', '.join(missing)}",
        )

    return HealthCheckItem(
        name="ollama",
        status=CheckStatus.OK,
        detail=(
            f"Connected at {config.llm.base_url}; "
            f"models ready: {config.llm.model}, {config.llm.fallback_model}"
        ),
    )


def run_health_check(config: RavoConfig, *, check_ollama: bool = True) -> HealthReport:
    """Run Phase 01 environment and service health checks."""
    checks = [
        check_python_version(),
        check_memory(config.performance.low_memory_threshold_mb),
        HealthCheckItem(
            name="config",
            status=CheckStatus.OK,
            detail=(
                f"assistant={config.assistant.name}, "
                f"primary={config.llm.model}, fallback={config.llm.fallback_model}"
            ),
        ),
    ]

    if check_ollama:
        checks.append(check_ollama_service(config))
    else:
        checks.append(
            HealthCheckItem(
                name="ollama",
                status=CheckStatus.SKIP,
                detail="Skipped (--no-ollama)",
            )
        )

    overall_ok = all(item.status != CheckStatus.FAIL for item in checks)
    return HealthReport(ok=overall_ok, checks=checks)
