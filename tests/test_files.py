"""Unit tests for Phase 11 approved-root file search and document intelligence."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from docx import Document
from openpyxl import Workbook

from ravo.tools.executor import ToolExecutor
from ravo.tools.files import register_file_tools
from ravo.tools.registry import ToolRegistry


def test_file_search_and_traversal_blocking(tmp_path: Path) -> None:
    approved = tmp_path / "docs"
    approved.mkdir()
    outside = tmp_path / "private"
    outside.mkdir()
    (outside / "secret.txt").write_text("do not read", encoding="utf-8")

    # Sensitive & excluded files inside approved root must be skipped
    (approved / ".env").write_text("API_KEY=12345", encoding="utf-8")
    (approved / "credentials.json").write_text("{}", encoding="utf-8")
    venv_dir = approved / ".venv"
    venv_dir.mkdir()
    (venv_dir / "notes.txt").write_text("venv file", encoding="utf-8")

    # Valid notes file
    note = approved / "project_notes.md"
    note.write_text("# Ravo Roadmap\nOffline CPU-first assistant.", encoding="utf-8")

    registry = ToolRegistry()
    register_file_tools(registry, approved_roots=[str(approved)])
    executor = ToolExecutor(registry)

    # Search by filename
    res_name = executor.execute("search_files", {"query": "project_notes"})
    assert res_name.ok is True
    assert res_name.data["count"] == 1
    assert res_name.data["results"][0]["name"] == "project_notes.md"

    # Search by content
    res_content = executor.execute("search_files", {"query": "CPU-first"})
    assert res_content.ok is True
    assert res_content.data["count"] == 1

    # Sensitive files are never returned
    res_env = executor.execute("search_files", {"query": "API_KEY"})
    assert res_env.ok is True
    assert res_env.data["count"] == 0

    # Traversal outside approved_roots is blocked
    res_trav = executor.execute(
        "read_document", {"path": str(approved / ".." / "private" / "secret.txt")}
    )
    assert res_trav.ok is False
    assert "outside privacy.approved_roots" in (res_trav.error or "")

    # Direct read of .env inside approved_roots is blocked
    res_secret = executor.execute("read_document", {"path": str(approved / ".env")})
    assert res_secret.ok is False
    assert "sensitive file" in (res_secret.error or "").lower()


def test_read_document_supports_docx_xlsx_and_pdf(tmp_path: Path) -> None:
    approved = tmp_path / "files"
    approved.mkdir()

    # Real DOCX
    docx_path = approved / "brief.docx"
    doc = Document()
    doc.add_paragraph("Ravo Phase 11 Document Summary")
    doc.save(str(docx_path))

    # Real XLSX
    xlsx_path = approved / "budget.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "Items"
    ws.append(["Component", "Cost"])
    ws.append(["Ollama", 0])
    wb.save(str(xlsx_path))
    wb.close()

    # Fake PDF file on disk with mocked PdfReader
    pdf_path = approved / "manual.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\n")

    registry = ToolRegistry()
    register_file_tools(registry, approved_roots=[str(approved)])
    executor = ToolExecutor(registry)

    res_docx = executor.execute("read_document", {"path": str(docx_path)})
    assert res_docx.ok is True
    assert res_docx.data["untrusted_document_content"] is True
    assert "Ravo Phase 11 Document Summary" in res_docx.data["content"]

    res_xlsx = executor.execute("read_document", {"path": str(xlsx_path)})
    assert res_xlsx.ok is True
    assert "Items" in res_xlsx.data["content"]
    assert "Ollama | 0" in res_xlsx.data["content"]

    fake_reader = SimpleNamespace(pages=[SimpleNamespace(extract_text=lambda: "PDF page 1 text")])
    with patch("pypdf.PdfReader", return_value=fake_reader):
        res_pdf = executor.execute("read_document", {"path": str(pdf_path)})
    assert res_pdf.ok is True
    assert "PDF page 1 text" in res_pdf.data["content"]
