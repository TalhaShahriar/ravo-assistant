"""Mocked unit tests for Phase 06 Windows desktop and application control."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from ravo.core.config import DesktopConfig
from ravo.core.router import IntentRouter
from ravo.security.permissions import PermissionManager
from ravo.tools.applications import AppAliasRegistry, register_application_tools
from ravo.tools.executor import ToolExecutor
from ravo.tools.registry import ToolRegistry
from ravo.tools.system import register_system_tools, register_windows_control_tools


def _build_full_executor(
    *,
    approved_roots: list[str] | None = None,
    confirm_fn=None,
) -> tuple[ToolExecutor, IntentRouter]:
    registry = ToolRegistry()
    register_system_tools(registry, timezone="Asia/Dhaka")
    register_application_tools(registry, DesktopConfig())
    register_windows_control_tools(registry, approved_roots=approved_roots)
    executor = ToolExecutor(registry, permissions=PermissionManager(confirm_fn=confirm_fn))
    return executor, IntentRouter(executor)


def test_app_alias_registry_blocks_unlisted_and_unsafe_paths() -> None:
    reg = AppAliasRegistry({"bad_app": "notepad.exe & whoami"})
    assert "notepad" in DEFAULT_KEYS(reg)

    try:
        reg.resolve("arbitrary_exe")
        raise AssertionError("Expected ValueError for unlisted app")
    except ValueError as exc:
        assert "not in the allowlist" in str(exc)

    try:
        reg.resolve("bad_app")
        raise AssertionError("Expected ValueError for shell metacharacters")
    except ValueError as exc:
        assert "Unsafe characters" in str(exc)


def DEFAULT_KEYS(reg: AppAliasRegistry) -> dict[str, str]:
    return reg._aliases


def test_ten_plus_windows_commands_execute_with_mocks(tmp_path: Path) -> None:
    approved_dir = tmp_path / "workspace"
    approved_dir.mkdir()
    executor, router = _build_full_executor(
        approved_roots=[str(approved_dir)],
        confirm_fn=lambda _t, _a: True,
    )

    fake_win = MagicMock()
    fake_win.window_text.return_value = "Notepad"
    fake_speakers = SimpleNamespace(EndpointVolume=MagicMock())

    with (
        patch("ravo.tools.applications.AppAliasRegistry.resolve", return_value="C:\\notepad.exe"),
        patch("ravo.tools.applications.subprocess.Popen", return_value=SimpleNamespace(pid=4242)),
        patch("ravo.tools.applications.webbrowser.open", return_value=True),
        patch(
            "ravo.tools.applications.validate_public_http_url",
            side_effect=lambda url, resolve_dns=True: url,
        ),
        patch("pywinauto.Desktop") as mock_desktop,
        patch("comtypes.CoInitialize"),
        patch("comtypes.CoUninitialize"),
        patch("pycaw.pycaw.AudioUtilities.GetSpeakers", return_value=fake_speakers),
        patch("pyautogui.press") as mock_press,
        patch("pyautogui.write") as mock_write,
        patch("pygetwindow.getActiveWindow", return_value=SimpleNamespace(title="Notepad")),
        patch("pyperclip.paste", return_value="hello clipboard"),
        patch("pyperclip.copy") as mock_copy,
        patch("ravo.tools.system.os.startfile") as mock_startfile,
    ):
        mock_desktop.return_value.windows.return_value = [fake_win]

        # 1. open_application (via deterministic router)
        r1 = router.try_handle("open notepad")
        assert r1.matched and r1.tool_result and r1.tool_result.ok
        # 2. open_website
        r2 = executor.execute("open_website", {"target": "github"})
        assert r2.ok and r2.data["url"] == "https://github.com"
        # 3. list_windows (via deterministic router)
        r3 = router.try_handle("list windows")
        assert r3.matched and r3.tool_result and r3.tool_result.ok
        assert "Notepad" in r3.tool_result.data["windows"]
        # 4. focus_window
        assert executor.execute("focus_window", {"title_query": "notepad"}).ok
        # 5. minimize_window
        assert executor.execute("minimize_window", {"title_query": "notepad"}).ok
        # 6. maximize_window
        assert executor.execute("maximize_window", {"title_query": "notepad"}).ok
        # 7. set_volume (via deterministic router)
        r7 = router.try_handle("set volume to 40 percent")
        assert r7.matched and r7.tool_result and r7.tool_result.ok
        fake_speakers.EndpointVolume.SetMasterVolumeLevelScalar.assert_called_with(0.4, None)
        # 8. mute_audio (via deterministic router)
        r8 = router.try_handle("mute audio")
        assert r8.matched and r8.tool_result and r8.tool_result.ok
        # 9. media_control (via deterministic router)
        r9 = router.try_handle("pause music")
        assert r9.matched and r9.tool_result and r9.tool_result.ok
        mock_press.assert_any_call("playpause")
        # 10. get_disk_usage (via deterministic router)
        r10 = router.try_handle("disk usage")
        assert r10.matched and r10.tool_result and r10.tool_result.ok
        # 11. get_battery_status
        assert executor.execute("get_battery_status", {}).ok
        # 12. open_approved_folder
        assert executor.execute("open_approved_folder", {"path": str(approved_dir)}).ok
        mock_startfile.assert_called_once()
        # 13. read_clipboard (confirmed)
        r13 = executor.execute("read_clipboard", {})
        assert r13.ok and r13.data["text"] == "hello clipboard"
        # 14. write_clipboard (confirmed)
        assert executor.execute("write_clipboard", {"text": "copied"}).ok
        mock_copy.assert_called_once_with("copied")
        # 15. type_text_in_window (confirmed + verified active window)
        r15 = executor.execute(
            "type_text_in_window",
            {"expected_window_title": "Notepad", "text": "hi", "press_enter": True},
        )
        assert r15.ok
        mock_write.assert_called_once()


def test_sensitive_actions_cannot_bypass_permission_manager(tmp_path: Path) -> None:
    executor, router = _build_full_executor(approved_roots=[str(tmp_path)], confirm_fn=None)

    # Shutdown via router must be blocked without confirmation
    r_shut = router.try_handle("shutdown computer")
    assert r_shut.matched is True
    assert r_shut.tool_result is not None
    assert r_shut.tool_result.ok is False
    assert "confirmation" in (r_shut.tool_result.error or "").lower()

    # Close window, clipboard, typing, and power must all be blocked without confirmation
    for tool_name, args in (
        ("close_window", {"title_query": "Notepad"}),
        ("read_clipboard", {}),
        ("write_clipboard", {"text": "test"}),
        ("type_text_in_window", {"expected_window_title": "Notepad", "text": "hi"}),
        ("system_power", {"action": "lock"}),
    ):
        res = executor.execute(tool_name, args)
        assert res.ok is False
        assert "confirmation" in (res.error or "").lower()


def test_open_approved_folder_blocks_traversal_and_bad_urls(tmp_path: Path) -> None:
    approved = tmp_path / "safe"
    approved.mkdir()
    outside = tmp_path / "secret"
    outside.mkdir()
    executor, _ = _build_full_executor(approved_roots=[str(approved)])

    res_traversal = executor.execute(
        "open_approved_folder", {"path": str(approved / ".." / "secret")}
    )
    assert res_traversal.ok is False
    assert "outside privacy.approved_roots" in (res_traversal.error or "")

    res_local_url = executor.execute("open_website", {"target": "http://127.0.0.1:8080"})
    assert res_local_url.ok is False

    res_file_url = executor.execute("open_website", {"target": "file:///C:/Windows/win.ini"})
    assert res_file_url.ok is False
