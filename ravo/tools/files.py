"""Approved-root file search and bounded document extraction for Ravo."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from pydantic import Field

from ravo.tools.registry import RiskLevel, StrictToolArgs, ToolDefinition, ToolRegistry

_EXCLUDED_DIRS = {
    ".git",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    "models",
    "data",
    "logs",
}

_SENSITIVE_FILENAMES = {
    ".env",
    "credentials.json",
    "secrets.yaml",
    "secrets.yml",
    "id_rsa",
    "id_ed25519",
}

_SENSITIVE_SUFFIXES = (".pem", ".key", ".pfx", ".p12")
_TEXT_EXTS = {
    ".txt",
    ".md",
    ".csv",
    ".json",
    ".yaml",
    ".yml",
    ".py",
    ".log",
    ".toml",
    ".ini",
    ".rst",
}


class FileIntelligenceError(RuntimeError):
    """Raised when file access is blocked or document extraction fails."""


def _is_sensitive_file(path: Path) -> bool:
    name = path.name.lower()
    if name in _SENSITIVE_FILENAMES or name.startswith(".env."):
        return True
    if any(part in name for part in ("secret", "credential", "password")):
        return True
    return name.endswith(_SENSITIVE_SUFFIXES)


def resolve_approved_path(raw_path: str, approved_roots: list[str]) -> Path:
    """Resolve `raw_path` (including symlinks) and enforce `privacy.approved_roots`."""
    if not approved_roots:
        raise FileIntelligenceError(
            "No privacy.approved_roots configured; file access is disabled."
        )

    resolved = Path(raw_path).expanduser().resolve(strict=False)
    for root in approved_roots:
        try:
            root_resolved = Path(root).expanduser().resolve(strict=False)
            if resolved == root_resolved or resolved.is_relative_to(root_resolved):
                if _is_sensitive_file(resolved):
                    raise FileIntelligenceError(
                        f"Access to sensitive file {resolved.name!r} is blocked."
                    )
                for part in resolved.parts:
                    if part.lower() in _EXCLUDED_DIRS:
                        raise FileIntelligenceError(
                            f"Access inside excluded directory {part!r} is blocked."
                        )
                return resolved
        except FileIntelligenceError:
            raise
        except Exception:
            continue

    raise FileIntelligenceError(
        f"Path {str(resolved)!r} is outside privacy.approved_roots."
    )


def search_approved_files(
    query: str,
    approved_roots: list[str],
    *,
    max_results: int = 20,
) -> list[dict[str, Any]]:
    """Search filenames (and small text files) inside `approved_roots`, skipping secrets."""
    if not approved_roots:
        raise FileIntelligenceError(
            "No privacy.approved_roots configured; file search is disabled."
        )
    cleaned = query.strip().lower()
    if not cleaned:
        raise ValueError("Search query cannot be empty.")

    matches: list[dict[str, Any]] = []
    seen: set[Path] = set()

    for root in approved_roots:
        root_path = Path(root).expanduser().resolve(strict=False)
        if not root_path.exists() or not root_path.is_dir():
            continue

        for dirpath, dirnames, filenames in os.walk(root_path, followlinks=False):
            dirnames[:] = [d for d in dirnames if d.lower() not in _EXCLUDED_DIRS]
            for fname in filenames:
                if len(matches) >= max_results:
                    return matches
                fpath = Path(dirpath) / fname
                try:
                    resolved = fpath.resolve(strict=True)
                except OSError:
                    continue
                # Ensure symlinks inside approved root cannot point outside.
                if not resolved.is_relative_to(root_path):
                    continue
                if resolved in seen or _is_sensitive_file(resolved):
                    continue

                if cleaned in fname.lower():
                    seen.add(resolved)
                    matches.append(
                        {
                            "path": str(resolved),
                            "name": resolved.name,
                            "size_bytes": resolved.stat().st_size,
                            "match_type": "filename",
                        }
                    )
                    continue

                if resolved.suffix.lower() in _TEXT_EXTS and resolved.stat().st_size <= 262_144:
                    try:
                        text = resolved.read_text(encoding="utf-8", errors="ignore")
                    except OSError:
                        continue
                    if cleaned in text.lower():
                        seen.add(resolved)
                        matches.append(
                            {
                                "path": str(resolved),
                                "name": resolved.name,
                                "size_bytes": resolved.stat().st_size,
                                "match_type": "content",
                            }
                        )

    return matches


def read_document_bounded(
    raw_path: str,
    approved_roots: list[str],
    *,
    max_chars: int = 4000,
    max_pages: int = 20,
) -> dict[str, Any]:
    """Extract bounded text from PDF, DOCX, XLSX, or plain-text files in approved roots."""
    resolved = resolve_approved_path(raw_path, approved_roots)
    if not resolved.exists() or not resolved.is_file():
        raise FileIntelligenceError(f"File not found: {resolved}")

    ext = resolved.suffix.lower()
    extracted = ""

    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(resolved))
        chunks: list[str] = []
        for page in reader.pages[:max_pages]:
            chunks.append(page.extract_text() or "")
            if sum(len(c) for c in chunks) >= max_chars:
                break
        extracted = "\n".join(chunks)
    elif ext == ".docx":
        from docx import Document

        doc = Document(str(resolved))
        parts = [p.text for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                if row_text:
                    parts.append(row_text)
        extracted = "\n".join(parts)
    elif ext in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook

        wb = load_workbook(str(resolved), read_only=True, data_only=True)
        try:
            lines: list[str] = []
            for sheet in wb.worksheets[:5]:
                lines.append(f"[Sheet: {sheet.title}]")
                for row_idx, row in enumerate(sheet.iter_rows(values_only=True)):
                    if row_idx >= 100:
                        break
                    vals = [str(v) for v in row if v is not None]
                    if vals:
                        lines.append(" | ".join(vals))
                    if sum(len(line) for line in lines) >= max_chars:
                        break
            extracted = "\n".join(lines)
        finally:
            wb.close()
    elif ext in _TEXT_EXTS or ext == "":
        with resolved.open("r", encoding="utf-8", errors="replace") as handle:
            extracted = handle.read(max_chars + 1)
    else:
        raise FileIntelligenceError(f"Unsupported document format: {ext}")

    extracted = extracted.strip()
    truncated = len(extracted) > max_chars
    return {
        "path": str(resolved),
        "name": resolved.name,
        "format": ext or "text",
        "truncated": truncated,
        "untrusted_document_content": True,
        "content": extracted[:max_chars],
    }


class SearchFilesArgs(StrictToolArgs):
    query: str = Field(min_length=1, max_length=200)
    max_results: int = Field(default=10, ge=1, le=30)


class ReadDocumentArgs(StrictToolArgs):
    path: str = Field(min_length=1, max_length=400)
    max_chars: int = Field(default=4000, ge=200, le=12000)


def register_file_tools(
    registry: ToolRegistry,
    *,
    approved_roots: list[str] | None = None,
) -> None:
    """Register approved-root `search_files` and `read_document` tools."""
    roots = list(approved_roots or [])

    def search_files_tool(args: SearchFilesArgs) -> dict[str, Any]:
        results = search_approved_files(args.query, roots, max_results=args.max_results)
        return {"query": args.query, "count": len(results), "results": results}

    def read_document_tool(args: ReadDocumentArgs) -> dict[str, Any]:
        return read_document_bounded(args.path, roots, max_chars=args.max_chars)

    for tool in (
        ToolDefinition(
            name="search_files",
            description="Search filenames and text inside configured privacy.approved_roots.",
            args_schema=SearchFilesArgs,
            handler=search_files_tool,
            timeout_seconds=8.0,
            risk_level=RiskLevel.LOW,
        ),
        ToolDefinition(
            name="read_document",
            description="Read bounded text from PDF, DOCX, XLSX, or text files in approved roots.",
            args_schema=ReadDocumentArgs,
            handler=read_document_tool,
            timeout_seconds=10.0,
            risk_level=RiskLevel.LOW,
        ),
    ):
        registry.register(tool)
