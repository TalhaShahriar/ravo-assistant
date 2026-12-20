"""Mocked unit tests for Phase 09 SSRF-protected web research tools."""

from __future__ import annotations

import socket
from unittest.mock import patch

import httpx
import pytest

from ravo.core.router import IntentRouter
from ravo.tools.executor import ToolExecutor
from ravo.tools.registry import ToolRegistry
from ravo.tools.web import (
    WebResearchError,
    fetch_bounded_webpage,
    register_web_tools,
    validate_public_http_url,
)


def test_validate_public_http_url_blocks_private_local_and_dns_rebinding() -> None:
    for bad in (
        "file:///C:/Windows/win.ini",
        "ftp://example.com/file",
        "http://localhost:11434/api/tags",
        "http://127.0.0.1:8000",
        "http://192.168.1.10/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://mybox.local/status",
    ):
        with pytest.raises(WebResearchError):
            validate_public_http_url(bad, resolve_dns=False)

    # DNS resolution returning a private IP must be blocked
    fake_addr = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", 443))]
    with patch("ravo.tools.web.socket.getaddrinfo", return_value=fake_addr):
        with pytest.raises(WebResearchError, match="private/local"):
            validate_public_http_url("https://rebind.example.com", resolve_dns=True)


def test_fetch_bounded_webpage_extracts_caps_and_blocks_private_redirect() -> None:
    html = (
        b"<html><body><article><h1>Ravo Docs</h1><p>"
        + (b"Hello world. " * 500)
        + b"</p></article></body></html>"
    )

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "redirect.example.com":
            return httpx.Response(302, headers={"location": "http://127.0.0.1:11434/secret"})
        if request.url.host == "ratelimit.example.com":
            return httpx.Response(429)
        if request.url.host == "offline.example.com":
            raise httpx.ConnectError("offline", request=request)
        return httpx.Response(200, content=html, headers={"content-type": "text/html"})

    client = httpx.Client(transport=httpx.MockTransport(_handler), follow_redirects=False)
    try:
        res = fetch_bounded_webpage(
            "https://docs.example.com/guide",
            max_bytes=4096,
            max_chars=200,
            client=client,
            resolve_dns=False,
        )
        assert res["url"] == "https://docs.example.com/guide"
        assert res["untrusted_external_content"] is True
        assert res["bytes_read"] <= 4096
        assert len(res["content"]) <= 200
        assert res["truncated"] is True

        with pytest.raises(WebResearchError, match="Blocked"):
            fetch_bounded_webpage(
                "https://redirect.example.com/go",
                client=client,
                resolve_dns=False,
            )

        with pytest.raises(WebResearchError, match="429"):
            fetch_bounded_webpage(
                "https://ratelimit.example.com/",
                client=client,
                resolve_dns=False,
            )

        with pytest.raises(WebResearchError, match="offline"):
            fetch_bounded_webpage(
                "https://offline.example.com/",
                client=client,
                resolve_dns=False,
            )
    finally:
        client.close()


def test_web_search_tool_and_router_return_source_urls_and_handle_errors() -> None:
    registry = ToolRegistry()
    register_web_tools(registry)
    executor = ToolExecutor(registry)
    router = IntentRouter(executor)

    fake_ddgs = [
        {
            "title": "Python 3.11 Docs",
            "href": "https://docs.python.org/3.11/",
            "body": "Official docs.",
        }
    ]
    with patch("ddgs.DDGS") as mock_ddgs_cls:
        mock_ddgs_cls.return_value.text.return_value = fake_ddgs
        match = router.try_handle("Search the web for Python 3.11 docs")

    assert match.matched is True
    assert match.tool_name == "web_search"
    assert "https://docs.python.org/3.11/" in match.response

    with patch("ddgs.DDGS") as mock_ddgs_cls:
        mock_ddgs_cls.return_value.text.side_effect = RuntimeError("ratelimit 429")
        res_err = executor.execute("web_search", {"query": "python"})

    assert res_err.ok is False
    assert "rate-limited" in (res_err.error or "").lower()
