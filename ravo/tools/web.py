"""SSRF-protected web search and bounded webpage retrieval for Ravo."""

from __future__ import annotations

import ipaddress
import re
import socket
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
import trafilatura
from pydantic import Field

from ravo.tools.registry import RiskLevel, StrictToolArgs, ToolDefinition, ToolRegistry

_MAX_BYTES_DEFAULT = 512 * 1024  # 512 KB
_MAX_CHARS_DEFAULT = 4000
_MAX_REDIRECTS = 3
_HTML_TAG_RE = re.compile(r"<[^>]+>")


class WebResearchError(RuntimeError):
    """Raised when web search or page retrieval fails or is blocked."""


def _is_disallowed_ip(ip_str: str) -> bool:
    ip = ipaddress.ip_address(ip_str)
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


def validate_public_http_url(raw_url: str, *, resolve_dns: bool = True) -> str:
    """Validate HTTP/HTTPS URL and block private, loopback, or local destinations."""
    url = raw_url.strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or not parsed.hostname:
        raise WebResearchError("Only http:// and https:// URLs with a valid host are allowed.")

    host = parsed.hostname.lower()
    if host in ("localhost", "localhost.localdomain") or host.endswith((".local", ".internal")):
        raise WebResearchError(f"Blocked local/private destination: {host}")

    # Direct IP literal check
    try:
        if _is_disallowed_ip(host):
            raise WebResearchError(f"Blocked private/local IP address: {host}")
        return url
    except ValueError:
        pass

    if resolve_dns:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise WebResearchError(f"DNS resolution failed for {host}: {exc}") from exc

        if not infos:
            raise WebResearchError(f"No DNS records found for {host}")

        for info in infos:
            addr = info[4][0]
            # Strip IPv6 zone ID if present (e.g. fe80::1%eth0)
            addr_clean = addr.split("%", 1)[0]
            if _is_disallowed_ip(addr_clean):
                raise WebResearchError(
                    f"Blocked {host}: resolves to private/local address {addr_clean}"
                )

    return url


def fetch_bounded_webpage(
    url: str,
    *,
    max_bytes: int = _MAX_BYTES_DEFAULT,
    timeout_s: float = 10.0,
    max_chars: int = _MAX_CHARS_DEFAULT,
    max_redirects: int = _MAX_REDIRECTS,
    client: httpx.Client | None = None,
    resolve_dns: bool = True,
) -> dict[str, Any]:
    """Fetch a public webpage with redirect validation, byte cap, and text extraction."""
    current_url = validate_public_http_url(url, resolve_dns=resolve_dns)
    own_client = client is None
    http = client or httpx.Client(timeout=timeout_s, follow_redirects=False)

    try:
        for _ in range(max_redirects + 1):
            try:
                with http.stream(
                    "GET",
                    current_url,
                    headers={"User-Agent": "RavoAssistant/0.1 (local-research)"},
                ) as resp:
                    if resp.status_code in (301, 302, 303, 307, 308):
                        loc = resp.headers.get("location")
                        if not loc:
                            raise WebResearchError("Redirect response missing Location header.")
                        next_url = urljoin(current_url, loc)
                        current_url = validate_public_http_url(next_url, resolve_dns=resolve_dns)
                        continue

                    if resp.status_code == 429:
                        raise WebResearchError("Rate-limited (HTTP 429) by target site.")
                    if resp.status_code >= 400:
                        raise WebResearchError(f"HTTP {resp.status_code} fetching {current_url}")

                    buf = bytearray()
                    for chunk in resp.iter_bytes(chunk_size=16384):
                        remaining = max_bytes - len(buf)
                        if remaining <= 0:
                            break
                        buf.extend(chunk[:remaining])

                    raw_html = bytes(buf).decode(resp.encoding or "utf-8", errors="replace")
                    extracted = trafilatura.extract(
                        raw_html,
                        url=current_url,
                        include_comments=False,
                    )
                    if not extracted:
                        extracted = re.sub(r"\s+", " ", _HTML_TAG_RE.sub(" ", raw_html)).strip()

                    truncated = len(extracted) > max_chars
                    text = extracted[:max_chars]
                    return {
                        "url": current_url,
                        "bytes_read": len(buf),
                        "truncated": truncated,
                        "untrusted_external_content": True,
                        "content": text,
                    }
            except httpx.TimeoutException as exc:
                raise WebResearchError(f"Timed out fetching {current_url}: {exc}") from exc
            except httpx.RequestError as exc:
                raise WebResearchError(
                    f"Network/offline error fetching {current_url}: {exc}"
                ) from exc

        raise WebResearchError(f"Exceeded maximum redirects ({max_redirects}).")
    finally:
        if own_client:
            http.close()


def search_web(query: str, *, max_results: int = 5) -> list[dict[str, str]]:
    """Search the public web via DuckDuckGo (`ddgs`) and return source URLs + snippets."""
    cleaned = query.strip()
    if not cleaned:
        raise ValueError("Search query cannot be empty.")
    try:
        from ddgs import DDGS

        raw_results = DDGS().text(cleaned, max_results=max_results)
    except Exception as exc:
        msg = str(exc)
        if "ratelimit" in msg.lower() or "429" in msg:
            raise WebResearchError(f"Search rate-limited: {msg}") from exc
        raise WebResearchError(f"Web search failed (offline or endpoint error): {msg}") from exc

    results: list[dict[str, str]] = []
    for item in raw_results or []:
        href = str(item.get("href") or item.get("url") or "").strip()
        if not href:
            continue
        results.append(
            {
                "title": str(item.get("title") or "").strip(),
                "url": href,
                "snippet": str(item.get("body") or item.get("snippet") or "").strip()[:400],
            }
        )
    return results


class WebSearchArgs(StrictToolArgs):
    query: str = Field(min_length=1, max_length=250)
    max_results: int = Field(default=5, ge=1, le=8)


class FetchWebpageArgs(StrictToolArgs):
    url: str = Field(min_length=8, max_length=500)


def register_web_tools(registry: ToolRegistry) -> None:
    """Register `web_search` and `fetch_webpage` tools."""

    def web_search_tool(args: WebSearchArgs) -> dict[str, Any]:
        results = search_web(args.query, max_results=args.max_results)
        return {
            "query": args.query,
            "count": len(results),
            "untrusted_external_content": True,
            "results": results,
        }

    def fetch_webpage_tool(args: FetchWebpageArgs) -> dict[str, Any]:
        return fetch_bounded_webpage(args.url)

    for tool in (
        ToolDefinition(
            name="web_search",
            description="Search the public web and return source URLs and snippets.",
            args_schema=WebSearchArgs,
            handler=web_search_tool,
            timeout_seconds=12.0,
            risk_level=RiskLevel.LOW,
        ),
        ToolDefinition(
            name="fetch_webpage",
            description="Fetch and extract bounded text from a public HTTP/HTTPS webpage.",
            args_schema=FetchWebpageArgs,
            handler=fetch_webpage_tool,
            timeout_seconds=12.0,
            risk_level=RiskLevel.LOW,
        ),
    ):
        registry.register(tool)
