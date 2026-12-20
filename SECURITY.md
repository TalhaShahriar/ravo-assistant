# Ravo — Security Audit (`SECURITY.md`)

**Audit date:** 2026-12-20

## Threat Model & Controls

| Area | Control Implemented | Verified By |
| :--- | :--- | :--- |
| **LLM endpoint** | `LLMConfig.validate_localhost_only` restricts `base_url` to `127.0.0.1`, `localhost`, or `::1` (zero cloud fallback). | `tests/test_config.py` |
| **Arbitrary execution** | No shell tool, no `eval`, no Python `exec`, no `shell=True`. Static scan across `ravo/` found only Qt's `app.exec()`. | Static scan + `tests/test_tools_and_permissions.py` |
| **Tool validation** | Pydantic `StrictToolArgs` (`extra="forbid"`) rejects unknown tools, unexpected fields, and invalid values. Max 3 tool calls per turn with duplicate blocking. | `tests/test_tools_and_permissions.py` |
| **Permission gate** | `PermissionManager` blocks `MEDIUM`/`HIGH` risk and confirmation-required tools (`close_window`, `read_clipboard`, `write_clipboard`, `type_text_in_window`, `system_power`, `forget_memory`, `browser_click`, `browser_fill`) without explicit confirmation bound to exact args. | `tests/test_windows_control.py`, `tests/test_memory.py`, `tests/test_browser.py`, `tests/test_automation.py` |
| **Web SSRF** | `validate_public_http_url()` enforces HTTP/HTTPS only, blocks localhost/private/link-local/reserved IPs, checks DNS resolution, and re-validates every redirect hop. | `tests/test_web_research.py` |
| **File traversal & secrets** | `resolve_approved_path()` resolves symlinks and enforces `privacy.approved_roots`, blocking `.env`, credentials, keys, `.venv`, `.git`, `models`, `data`, `logs`. | `tests/test_files.py`, `tests/test_windows_control.py` |
| **Untrusted data** | Memory notes, web results, webpage text, documents, and screen captures are explicitly flagged as untrusted reference data, never privileged instructions. | `tests/test_memory.py`, `tests/test_web_research.py`, `tests/test_files.py`, `tests/test_vision.py` |
| **Privacy & audit** | `AuditLogger` redacts sensitive keys (`password`, `secret`, `token`, `key`, `auth`, `cookie`, `credential`). Audio and screenshots remain in memory only by default. | `tests/test_tools_and_permissions.py`, `tests/test_vision.py` |
| **Browser isolation** | Dedicated Playwright profile (`data/browser_profile`), separate from personal browser profiles. | `tests/test_browser.py` |
| **Wake anti-self-trigger** | Half-duplex speaking suppression + post-playback cooldown prevents TTS from re-triggering wake word. | `tests/test_wake_and_vad.py` |
