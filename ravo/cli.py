"""Command-line interface for Ravo."""

from __future__ import annotations

import argparse
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from threading import Event, Thread

import numpy as np
from rich.console import Console
from rich.table import Table

from ravo import __version__
from ravo.automation.routines import RoutineManager, register_routine_tools
from ravo.automation.scheduler import ReminderMonitor, ReminderScheduler, register_scheduler_tools
from ravo.brain.conversation import ConversationHistory
from ravo.brain.ollama_client import LLMError, OllamaProvider
from ravo.brain.prompts import build_system_prompt
from ravo.core.assistant import AssistantOrchestrator
from ravo.core.config import RavoConfig, load_config
from ravo.core.health import run_health_check
from ravo.core.interfaces import (
    AssistantState,
    CheckStatus,
    GenerationMetrics,
    LLMProvider,
    STTProvider,
)
from ravo.core.router import IntentRouter
from ravo.core.state import StateMachine
from ravo.memory.database import MemoryDatabase
from ravo.memory.retrieval import MemoryManager, register_memory_tools
from ravo.memory.summaries import ConversationStore, PreferenceStore, ProjectStore
from ravo.security.audit import AuditLogger
from ravo.security.permissions import PermissionManager
from ravo.tools.applications import register_application_tools
from ravo.tools.browser import BrowserSession, register_browser_tools
from ravo.tools.executor import ToolExecutor
from ravo.tools.files import register_file_tools
from ravo.tools.registry import ToolDefinition, ToolRegistry
from ravo.tools.system import register_system_tools, register_windows_control_tools
from ravo.tools.web import register_web_tools
from ravo.vision.analyzer import ScreenAnalyzer, register_vision_tools
from ravo.voice.microphone import (
    AudioCaptureError,
    list_input_devices,
    record_push_to_talk,
    record_vad_utterance,
)
from ravo.voice.stt import FasterWhisperSTT, STTError, compute_rms
from ravo.voice.tts import SpeechSynthesizer
from ravo.voice.vad import SilenceDetector, SileroVAD
from ravo.voice.wake_word import WakeWordDetector, WakeWordError

_STATUS_STYLE = {
    CheckStatus.OK: "green",
    CheckStatus.WARN: "yellow",
    CheckStatus.FAIL: "red",
    CheckStatus.SKIP: "dim",
}

_CHAT_HELP = (
    "Commands: /model <name> | /primary | /fallback | /models | "
    "/tools | /stats | /clear | /help | /exit"
)


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level CLI parser."""
    parser = argparse.ArgumentParser(prog="ravo", description="Ravo local-first AI assistant")
    parser.add_argument("--version", action="version", version=f"ravo {__version__}")

    subparsers = parser.add_subparsers(dest="command")

    health_parser = subparsers.add_parser("health", help="Run environment and Ollama health checks")
    health_parser.add_argument("--config", type=Path, default=None, help="Path to YAML config file")
    health_parser.add_argument(
        "--no-ollama",
        action="store_true",
        help="Skip live Ollama server and model check",
    )
    health_parser.add_argument(
        "--json",
        action="store_true",
        help="Print health report as JSON",
    )

    chat_parser = subparsers.add_parser("chat", help="Start local multi-turn text chat")
    chat_parser.add_argument("--config", type=Path, default=None, help="Path to YAML config file")
    chat_parser.add_argument(
        "--model",
        type=str,
        default=None,
        help="Override starting Ollama model (e.g. qwen3:1.7b)",
    )
    chat_parser.add_argument(
        "--voice",
        action="store_true",
        help="Enable push-to-talk voice input (transcribe speech and send to Ollama)",
    )
    chat_parser.add_argument(
        "--device",
        type=int,
        default=None,
        help="Audio input device index when --voice is enabled",
    )
    chat_parser.add_argument(
        "--language",
        type=str,
        default=None,
        help="STT language code (e.g. en, bn) or 'auto' when --voice is enabled",
    )
    chat_parser.add_argument(
        "--speak",
        action="store_true",
        help="Speak assistant replies aloud using local TTS (Kokoro-ONNX / SAPI fallback)",
    )
    chat_parser.add_argument(
        "--tts-voice",
        type=str,
        default=None,
        help="Override TTS voice (e.g. bm_george, bm_lewis, am_michael)",
    )

    subparsers.add_parser("devices", help="List available audio input devices")

    mic_check_parser = subparsers.add_parser(
        "mic-check", help="Run standalone microphone diagnostic and Whisper STT benchmark"
    )
    mic_check_parser.add_argument(
        "--config", type=Path, default=None, help="Path to YAML config file"
    )
    mic_check_parser.add_argument(
        "--device",
        type=int,
        default=None,
        help="Override audio input device index (see `ravo devices`)",
    )
    mic_check_parser.add_argument(
        "--seconds",
        type=float,
        default=2.0,
        help="Diagnostic recording duration in seconds (default: 2.0)",
    )

    listen_parser = subparsers.add_parser(
        "listen", help="Push-to-talk microphone capture and local Whisper transcription"
    )
    listen_parser.add_argument("--config", type=Path, default=None, help="Path to YAML config file")
    listen_parser.add_argument(
        "--device",
        type=int,
        default=None,
        help="Override audio input device index (see `ravo devices`)",
    )
    listen_parser.add_argument(
        "--language",
        type=str,
        default=None,
        help="Language code (e.g. en, bn) or 'auto' for auto-detect",
    )

    speak_parser = subparsers.add_parser("speak", help="Synthesize and speak text locally")
    speak_parser.add_argument("text", type=str, help="Text to speak aloud")
    speak_parser.add_argument("--config", type=Path, default=None, help="Path to YAML config file")
    speak_parser.add_argument("--voice", type=str, default=None, help="Override TTS voice")
    speak_parser.add_argument("--speed", type=float, default=None, help="Speech speed (0.5-2.0)")
    speak_parser.add_argument("--volume", type=float, default=None, help="Speech volume (0.0-1.5)")

    wake_parser = subparsers.add_parser(
        "wake", help="Run opt-in wake-word + Silero VAD half-duplex voice loop"
    )
    wake_parser.add_argument("--config", type=Path, default=None, help="Path to YAML config file")
    wake_parser.add_argument("--device", type=int, default=None, help="Audio input device index")
    wake_parser.add_argument("--no-speak", action="store_true", help="Disable spoken TTS replies")

    gui_parser = subparsers.add_parser("gui", help="Launch the PySide6 dark HUD desktop window")
    gui_parser.add_argument("--config", type=Path, default=None, help="Path to YAML config file")

    mem_parser = subparsers.add_parser("memory", help="Inspect or export persistent local memories")
    mem_sub = mem_parser.add_subparsers(dest="memory_action")
    mem_sub.add_parser("list", help="List recent stored memories")
    mem_export = mem_sub.add_parser("export", help="Export all memories to JSON")
    mem_export.add_argument("dest", type=Path, help="Destination JSON file path")
    return parser


def _print_metrics(console: Console, metrics: GenerationMetrics) -> None:
    suffix = " (fallback)" if metrics.fallback_used else ""
    if metrics.cancelled:
        console.print(f"[yellow]\\[cancelled after {metrics.total_duration_s:.2f}s][/yellow]")
        return
    console.print(
        f"[dim]\\[{metrics.model}{suffix} | {metrics.total_duration_s:.2f}s | "
        f"{metrics.eval_count} tok | {metrics.tokens_per_second:.1f} tok/s][/dim]"
    )


def _capture_push_to_talk_once(
    config: RavoConfig,
    stt: STTProvider,
    *,
    device_index: int | None = None,
    out: Console,
    input_fn: Callable[[str], str],
    record_fn: Callable[..., object],
) -> str | None:
    """Record one push-to-talk utterance, monitor peak level, and transcribe it."""
    stop_event = Event()
    captured: dict[str, object] = {}
    peak_rms = 0.0

    def _on_level(rms: float) -> None:
        nonlocal peak_rms
        if rms > peak_rms:
            peak_rms = rms

    def _capture() -> None:
        try:
            captured["audio"] = record_fn(
                config.stt,
                stop_event,
                device_index=device_index,
                level_callback=_on_level,
            )
        except TypeError:
            # Support test doubles that don't accept level_callback.
            try:
                captured["audio"] = record_fn(
                    config.stt,
                    stop_event,
                    device_index=device_index,
                )
            except Exception as exc:
                captured["error"] = exc
        except Exception as exc:
            captured["error"] = exc

    worker = Thread(target=_capture, daemon=True)
    worker.start()
    out.print("[green]Listening...[/green] Press Enter to stop.")
    try:
        input_fn("")
    except (EOFError, KeyboardInterrupt):
        out.print("\n[yellow]\\[recording interrupted][/yellow]")
    finally:
        stop_event.set()
        worker.join(timeout=5.0)

    if "error" in captured:
        out.print(f"[red]Audio error:[/red] {captured['error']}")
        return None

    audio = captured.get("audio")
    if audio is None:
        out.print("[red]Audio error:[/red] No audio buffer returned.")
        return None

    try:
        result = stt.transcribe(audio, sample_rate=config.stt.sample_rate)
    except STTError as exc:
        out.print(f"[red]STT error:[/red] {exc}")
        return None

    if result.is_silence or not result.text:
        out.print(
            f"[yellow]\\[silence / no speech detected ({result.duration_s:.2f}s, "
            f"peak_rms={peak_rms:.4f})][/yellow]"
        )
        return ""

    out.print(f"[bold cyan]Transcript:[/bold cyan] {result.text}")
    out.print(
        f"[dim]\\[lang={result.language or 'auto'} | audio={result.duration_s:.2f}s | "
        f"stt={result.inference_s:.2f}s | peak_rms={peak_rms:.4f}][/dim]"
    )
    return result.text


def run_chat_loop(
    config: RavoConfig,
    provider: LLMProvider,
    *,
    initial_model: str | None = None,
    stt: STTProvider | None = None,
    tts: SpeechSynthesizer | None = None,
    executor: ToolExecutor | None = None,
    db: MemoryDatabase | None = None,
    device_index: int | None = None,
    console: Console | None = None,
    input_fn: Callable[[str], str] = input,
    record_fn: Callable[..., object] = record_push_to_talk,
) -> int:
    """Run an interactive multi-turn CLI text or push-to-talk voice chat session."""
    out = console or Console()
    active_model = initial_model or config.llm.model
    prefs = PreferenceStore(db).get_all() if db is not None else None
    project_ctx = ProjectStore(db).get_context(config.assistant.name) if db is not None else ""
    conv_store = ConversationStore(db) if db is not None else None
    history = ConversationHistory(
        build_system_prompt(config.assistant, preferences=prefs, project_context=project_ctx),
        max_turns=config.llm.max_history_turns,
    )
    router = IntentRouter(executor) if executor is not None else None
    orchestrator = (
        AssistantOrchestrator(
            config,
            provider,
            executor,
            router=router,
            preferences=prefs,
            project_context=project_ctx,
            conversation_store=conv_store,
        )
        if executor is not None and hasattr(provider, "chat_with_tools")
        else None
    )
    last_metrics: GenerationMetrics | None = None

    if stt is not None and tts is not None:
        mode_label = "voice+tts"
    elif stt is not None:
        mode_label = "voice+text"
    elif tts is not None:
        mode_label = "text+tts"
    else:
        mode_label = "text"
    out.print(
        f"[bold cyan]{config.assistant.name}[/bold cyan] v{__version__} "
        f"({mode_label}, model: [green]{active_model}[/green], "
        f"fallback: {config.llm.fallback_model})"
    )
    out.print(f"[dim]{_CHAT_HELP}. Press Ctrl+C during generation to cancel.[/dim]")

    while True:
        try:
            prompt_str = "\nPress Enter to speak (or type command/text)> " if stt else "\nYou> "
            raw_input = input_fn(prompt_str)
        except (EOFError, KeyboardInterrupt):
            out.print("\n[dim]Goodbye.[/dim]")
            return 0

        text = raw_input.strip()
        if not text:
            if stt is None:
                continue
            spoken = _capture_push_to_talk_once(
                config,
                stt,
                device_index=device_index,
                out=out,
                input_fn=input_fn,
                record_fn=record_fn,
            )
            if not spoken:
                continue
            text = spoken

        lower = text.lower()
        if lower in ("/exit", "/quit", "/bye"):
            out.print("[dim]Goodbye.[/dim]")
            return 0
        if lower == "/help":
            out.print(f"[dim]{_CHAT_HELP}[/dim]")
            continue
        if lower == "/clear":
            history.clear()
            if orchestrator is not None:
                orchestrator.history.clear()
            out.print("[dim]Conversation history cleared.[/dim]")
            continue
        if lower == "/tools":
            if executor is None:
                out.print("[dim]No tools registered in this session.[/dim]")
            else:
                names = [
                    f"{t.name} ({t.risk_level.value})"
                    for t in executor.registry.list_definitions()
                ]
                out.print("[cyan]Registered tools:[/cyan] " + (", ".join(names) or "none"))
            continue
        if lower == "/primary":
            active_model = config.llm.model
            out.print(f"[green]Switched model to {active_model}[/green]")
            continue
        if lower == "/fallback":
            active_model = config.llm.fallback_model
            out.print(f"[green]Switched model to {active_model}[/green]")
            continue
        if lower.startswith("/model"):
            parts = text.split(maxsplit=1)
            if len(parts) < 2 or not parts[1].strip():
                out.print(f"[cyan]Current model:[/cyan] {active_model}")
            else:
                active_model = parts[1].strip()
                out.print(f"[green]Switched model to {active_model}[/green]")
            continue
        if lower == "/models":
            try:
                models = provider.list_models()
                out.print("[cyan]Available local models:[/cyan] " + (", ".join(models) or "none"))
            except LLMError as exc:
                out.print(f"[red]{exc}[/red]")
            continue
        if lower == "/stats":
            if last_metrics is None:
                out.print("[dim]No completed generations yet.[/dim]")
            else:
                _print_metrics(out, last_metrics)
            continue

        cancel_event = Event()
        if orchestrator is not None:
            model_arg = None if active_model == config.llm.model else active_model
            try:
                resp = orchestrator.handle_turn(text, model=model_arg, cancel_event=cancel_event)
            except KeyboardInterrupt:
                cancel_event.set()
                out.print("\n[yellow]\\[generation cancelled][/yellow]")
                continue
            except LLMError as exc:
                out.print(f"\n[red]Error:[/red] {exc}")
                continue
            for tr in resp.tool_results:
                status = "ok" if tr.ok else f"error: {tr.error}"
                out.print(f"[dim]\\[tool: {tr.tool_name} -> {status}][/dim]")
            out.print(f"[bold cyan]{config.assistant.name}>[/bold cyan] {resp.text}")
            if resp.metrics is not None:
                last_metrics = resp.metrics
                _print_metrics(out, resp.metrics)
            if tts is not None and resp.text and not resp.cancelled:
                try:
                    tts.speak(resp.text, wait=True)
                except KeyboardInterrupt:
                    tts.stop()
                    out.print("[yellow]\\[speech stopped][/yellow]")
            continue

        if router is not None:
            route = router.try_handle(text, cancel_event=cancel_event)
            if route.matched:
                out.print(f"[dim]\\[tool: {route.tool_name}][/dim]")
                out.print(f"[bold cyan]{config.assistant.name}>[/bold cyan] {route.response}")
                history.add_user(text)
                history.add_assistant(route.response)
                if tts is not None and route.response:
                    try:
                        tts.speak(route.response, wait=True)
                    except KeyboardInterrupt:
                        tts.stop()
                        out.print("[yellow]\\[speech stopped][/yellow]")
                continue

        history.add_user(text)
        reply_parts: list[str] = []
        # Only use automatic fallback when using the configured primary model.
        model_arg = None if active_model == config.llm.model else active_model

        out.print(f"[bold cyan]{config.assistant.name}>[/bold cyan] ", end="")
        try:
            for chunk in provider.stream_chat(
                history.to_messages(),
                model=model_arg,
                cancel_event=cancel_event,
            ):
                if chunk.text:
                    reply_parts.append(chunk.text)
                    out.print(chunk.text, end="", markup=False, highlight=False)
                if chunk.done and chunk.metrics is not None:
                    last_metrics = chunk.metrics
        except KeyboardInterrupt:
            cancel_event.set()
            out.print("\n[yellow]\\[generation cancelled][/yellow]")
            continue
        except LLMError as exc:
            out.print(f"\n[red]Error:[/red] {exc}")
            continue

        out.print()
        reply = "".join(reply_parts).strip()
        completed = last_metrics is None or not last_metrics.cancelled
        if reply and completed:
            history.add_assistant(reply)
        if last_metrics is not None:
            _print_metrics(out, last_metrics)
        if tts is not None and reply and completed:
            try:
                tts.speak(reply, wait=True)
            except KeyboardInterrupt:
                tts.stop()
                out.print("[yellow]\\[speech stopped][/yellow]")


def run_devices_command(*, console: Console | None = None) -> int:
    """List available microphone input devices."""
    out = console or Console()
    try:
        devices = list_input_devices()
    except AudioCaptureError as exc:
        out.print(f"[red]Error:[/red] {exc}")
        return 1

    if not devices:
        out.print("[yellow]No audio input devices found.[/yellow]")
        return 1

    table = Table(title="Audio Input Devices")
    table.add_column("Index", style="cyan", justify="right")
    table.add_column("Name")
    table.add_column("Channels", justify="right")
    table.add_column("Default Rate", justify="right")
    table.add_column("Default")
    for dev in devices:
        table.add_row(
            str(dev.index),
            dev.name,
            str(dev.max_input_channels),
            f"{int(dev.default_samplerate)} Hz",
            "*" if dev.is_default else "",
        )
    out.print(table)
    return 0


def run_listen_command(
    config: RavoConfig,
    stt: STTProvider,
    *,
    device_index: int | None = None,
    console: Console | None = None,
    input_fn: Callable[[str], str] = input,
    record_fn: Callable[..., object] = record_push_to_talk,
) -> int:
    """Capture push-to-talk audio in memory and transcribe it locally."""
    out = console or Console()
    out.print(
        f"[cyan]Push-to-talk STT[/cyan] (model={config.stt.model}, "
        f"max={int(config.stt.max_recording_seconds)}s, rate={config.stt.sample_rate} Hz)"
    )
    try:
        input_fn("Press Enter to start recording (Ctrl+C to cancel)...")
    except (EOFError, KeyboardInterrupt):
        out.print("\n[dim]Cancelled.[/dim]")
        return 0

    stop_event = Event()
    captured: dict[str, object] = {}

    def _capture() -> None:
        try:
            captured["audio"] = record_fn(
                config.stt,
                stop_event,
                device_index=device_index,
            )
        except Exception as exc:
            captured["error"] = exc

    worker = Thread(target=_capture, daemon=True)
    worker.start()
    out.print("[green]Listening...[/green] Press Enter to stop.")
    try:
        input_fn("")
    except (EOFError, KeyboardInterrupt):
        pass
    finally:
        stop_event.set()
        worker.join(timeout=5.0)

    if "error" in captured:
        out.print(f"[red]Audio error:[/red] {captured['error']}")
        return 1

    audio = captured.get("audio")
    if audio is None:
        out.print("[red]Audio error:[/red] No audio buffer returned.")
        return 1

    try:
        result = stt.transcribe(audio, sample_rate=config.stt.sample_rate)
    except STTError as exc:
        out.print(f"[red]STT error:[/red] {exc}")
        return 1

    if result.is_silence or not result.text:
        out.print(f"[yellow]\\[silence / no speech detected ({result.duration_s:.2f}s)][/yellow]")
        return 0

    out.print(f"[bold cyan]Transcript:[/bold cyan] {result.text}")
    out.print(
        f"[dim]\\[lang={result.language or 'auto'} | "
        f"audio={result.duration_s:.2f}s | stt={result.inference_s:.2f}s][/dim]"
    )
    return 0


def run_mic_check_command(
    config: RavoConfig,
    stt: STTProvider,
    *,
    device_index: int | None = None,
    seconds: float = 2.0,
    console: Console | None = None,
    record_fn: Callable[..., object] = record_push_to_talk,
) -> int:
    """Run a standalone microphone diagnostic and Whisper STT benchmark."""
    out = console or Console()
    duration = max(0.5, min(seconds, config.stt.max_recording_seconds))
    diag_cfg = config.stt.model_copy(update={"max_recording_seconds": duration})

    out.print(
        f"[cyan]Microphone & STT Benchmark[/cyan] "
        f"(duration={duration:.1f}s, model={diag_cfg.model}, compute={diag_cfg.compute_type})"
    )

    peak_rms = 0.0

    def _on_level(rms: float) -> None:
        nonlocal peak_rms
        if rms > peak_rms:
            peak_rms = rms

    stop_event = Event()
    try:
        try:
            audio = record_fn(
                diag_cfg,
                stop_event,
                device_index=device_index,
                level_callback=_on_level,
            )
        except TypeError:
            audio = record_fn(diag_cfg, stop_event, device_index=device_index)
    except AudioCaptureError as exc:
        out.print(f"[red]Audio diagnostic failed:[/red] {exc}")
        return 1

    arr = np.asarray(audio, dtype=np.float32).reshape(-1)
    avg_rms = compute_rms(arr)
    if peak_rms == 0.0 and arr.size > 0:
        peak_rms = float(np.max(np.abs(arr)))

    load_start = time.perf_counter()
    warmup_fn = getattr(stt, "warmup", None)
    try:
        if callable(warmup_fn):
            warmup_fn()
        load_s = time.perf_counter() - load_start
        result = stt.transcribe(arr, sample_rate=diag_cfg.sample_rate)
    except STTError as exc:
        out.print(f"[red]STT benchmark failed:[/red] {exc}")
        return 1

    table = Table(title="Microphone & STT Diagnostic")
    table.add_column("Metric", style="cyan")
    table.add_column("Value")
    samples_info = f"{arr.size} ({result.duration_s:.2f}s @ {diag_cfg.sample_rate} Hz)"
    table.add_row("Samples captured", samples_info)
    table.add_row("RMS / Peak level", f"{avg_rms:.4f} / {peak_rms:.4f}")
    table.add_row("Model load time", f"{load_s:.2f}s")
    table.add_row("STT inference time", f"{result.inference_s:.2f}s")
    table.add_row("Transcript", result.text or "(silence / no speech)")
    out.print(table)
    return 0


def run_speak_command(
    config: RavoConfig,
    text: str,
    *,
    tts: SpeechSynthesizer | None = None,
    console: Console | None = None,
) -> int:
    """Synthesize and speak `text` locally using Kokoro-ONNX or SAPI fallback."""
    out = console or Console()
    synth = tts or SpeechSynthesizer(config.tts)
    try:
        sentences = synth.speak(text, wait=True)
        if not sentences:
            out.print("[yellow]Nothing speakable after text sanitization.[/yellow]")
        return 0
    except KeyboardInterrupt:
        synth.stop()
        out.print("\n[yellow]\\[speech stopped][/yellow]")
        return 0
    finally:
        if tts is None:
            synth.close()


def _cli_confirm_tool(tool: ToolDefinition, args: dict[str, object]) -> bool:
    """Prompt the user in the terminal before executing a medium/high-risk tool."""
    try:
        answer = input(
            f"\n[Confirm {tool.risk_level.value.upper()}] Allow {tool.name}({args})? [y/N]: "
        )
    except (EOFError, KeyboardInterrupt):
        return False
    return answer.strip().lower() in ("y", "yes")


def run_wake_loop(
    config: RavoConfig,
    orchestrator: AssistantOrchestrator,
    stt: STTProvider,
    *,
    detector: WakeWordDetector | None = None,
    vad: SileroVAD | None = None,
    tts: SpeechSynthesizer | None = None,
    device_index: int | None = None,
    console: Console | None = None,
    max_cycles: int | None = None,
    capture_utterance_fn: Callable[..., np.ndarray] = record_vad_utterance,
    listen_wake_fn: Callable[[WakeWordDetector, Event], bool] | None = None,
) -> int:
    """Run half-duplex wake-word -> Silero VAD -> STT -> Orchestrator -> TTS -> follow-up loop."""
    from collections import deque

    out = console or Console()
    sm = StateMachine(
        on_change=lambda _prev, nxt: out.print(
            f"[dim]\\[MIC: {nxt.value.upper()} | muted={wake_det.muted}][/dim]"
        )
    )
    wake_det = detector or WakeWordDetector(config.wake)
    vad_engine = vad or SileroVAD(threshold=config.wake.vad_threshold)
    silence_det = SilenceDetector(silence_ms=config.wake.silence_ms)
    stop_all = Event()
    pre_roll_chunks = max(1, config.wake.pre_roll_ms // 80)
    pre_roll_buf: deque[np.ndarray] = deque(maxlen=pre_roll_chunks)

    def _default_listen_wake(det: WakeWordDetector, stop_ev: Event) -> bool:
        import sounddevice as sd

        rate = config.stt.sample_rate
        frame_len = 1280  # 80 ms at 16 kHz for openWakeWord
        triggered = False
        pre_roll_buf.clear()
        with sd.InputStream(
            samplerate=rate,
            channels=1,
            dtype="float32",
            blocksize=frame_len,
            device=device_index if device_index is not None else config.stt.device_index,
        ) as stream:
            while not stop_ev.is_set() and not triggered:
                data, _overflow = stream.read(frame_len)
                mono = data[:, 0].copy()
                pre_roll_buf.append(mono)
                if det.process_frame(mono):
                    triggered = True
        return triggered

    wake_waiter = listen_wake_fn or _default_listen_wake
    out.print(
        f"[bold cyan]{config.assistant.name}[/bold cyan] wake mode "
        f"(phrase={config.wake.phrase!r}, silence={config.wake.silence_ms}ms, "
        f"follow_up={config.wake.follow_up_seconds}s). Press Ctrl+C to exit."
    )

    cycles = 0
    in_follow_up = False
    consecutive_errors = 0
    while not stop_all.is_set():
        if max_cycles is not None and cycles >= max_cycles:
            break
        cycles += 1
        try:
            if not in_follow_up:
                triggered = wake_waiter(wake_det, stop_all)
                if not triggered:
                    break
                sm.transition(AssistantState.LISTENING)
            else:
                sm.transition(AssistantState.LISTENING)

            utt_stop = Event()
            timeout_s = config.wake.follow_up_seconds if in_follow_up else None
            pre_roll_arr = (
                np.concatenate(list(pre_roll_buf)) if (not in_follow_up and pre_roll_buf) else None
            )
            audio = capture_utterance_fn(
                config.stt,
                vad_engine,
                silence_det,
                utt_stop,
                device_index=device_index,
                no_speech_timeout_s=timeout_s,
                pre_roll=pre_roll_arr,
            )
            if audio.size == 0:
                in_follow_up = False
                sm.transition(AssistantState.IDLE)
                continue

            sm.transition(AssistantState.TRANSCRIBING)
            stt_res = stt.transcribe(audio, sample_rate=config.stt.sample_rate)
            if stt_res.is_silence or not stt_res.text:
                in_follow_up = False
                sm.transition(AssistantState.IDLE)
                continue

            consecutive_errors = 0
            out.print(f"[bold cyan]You (voice)>[/bold cyan] {stt_res.text}")
            sm.transition(AssistantState.THINKING)
            resp = orchestrator.handle_turn(stt_res.text)
            out.print(f"[bold cyan]{config.assistant.name}>[/bold cyan] {resp.text}")

            if tts is not None and resp.text:
                sm.transition(AssistantState.SPEAKING)
                wake_det.set_speaking(True)
                try:
                    tts.speak(resp.text, wait=True)
                finally:
                    wake_det.set_speaking(False)

            if config.wake.follow_up_seconds > 0:
                sm.transition(AssistantState.FOLLOW_UP)
                in_follow_up = True
            else:
                sm.transition(AssistantState.IDLE)
                in_follow_up = False
        except KeyboardInterrupt:
            stop_all.set()
            if tts is not None:
                tts.stop()
            out.print("\n[dim]Wake loop stopped.[/dim]")
            return 0
        except WakeWordError as exc:
            sm.transition(AssistantState.ERROR)
            out.print(f"[red]Wake error (stopping):[/red] {exc}")
            sm.transition(AssistantState.IDLE)
            return 1
        except (AudioCaptureError, STTError) as exc:
            consecutive_errors += 1
            sm.transition(AssistantState.ERROR)
            out.print(f"[red]Wake/voice error ({consecutive_errors}/3):[/red] {exc}")
            sm.transition(AssistantState.IDLE)
            in_follow_up = False
            if consecutive_errors >= 3:
                out.print("[red]Too many consecutive voice errors; stopping wake loop.[/red]")
                return 1
            time.sleep(0.5)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run the Ravo CLI and return a process exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command is None:
        from ravo.core.paths import is_frozen

        if is_frozen():
            args.command = "gui"
            args.config = None
        else:
            parser.print_help()
            return 0

    if args.command == "health":
        config = load_config(args.config)
        report = run_health_check(config, check_ollama=not args.no_ollama)
        if args.json:
            print(report.model_dump_json(indent=2))
        else:
            console = Console()
            table = Table(title=f"Ravo Health Check (v{__version__})")
            table.add_column("Check", style="cyan")
            table.add_column("Status")
            table.add_column("Detail")
            for item in report.checks:
                style = _STATUS_STYLE[item.status]
                status_text = f"[{style}]{item.status.value.upper()}[/{style}]"
                table.add_row(item.name, status_text, item.detail)
            console.print(table)
        return 0 if report.ok else 1

    if args.command == "chat":
        config = load_config(args.config)
        provider = OllamaProvider(config.llm)
        db = MemoryDatabase()
        memory_mgr = MemoryManager(db)
        browser_session = BrowserSession(config.browser)
        registry = ToolRegistry()
        register_system_tools(registry, timezone=config.assistant.timezone)
        register_application_tools(registry, config.desktop)
        register_windows_control_tools(registry, approved_roots=config.privacy.approved_roots)
        register_memory_tools(registry, memory_mgr)
        register_web_tools(registry)
        register_browser_tools(registry, browser_session)
        register_file_tools(registry, approved_roots=config.privacy.approved_roots)
        register_vision_tools(
            registry,
            ScreenAnalyzer(
                config.vision,
                config.llm,
                indicator_fn=lambda msg: print(f"\n{msg}"),
            ),
        )
        scheduler = ReminderScheduler(db, default_timezone=config.assistant.timezone)
        register_scheduler_tools(registry, scheduler)
        executor = ToolExecutor(
            registry,
            permissions=PermissionManager(confirm_fn=_cli_confirm_tool),
            audit=AuditLogger(),
            history_recorder=db.record_tool_history,
        )
        register_routine_tools(registry, RoutineManager(db), executor)
        chat_console = Console()
        monitor = ReminderMonitor(
            scheduler,
            on_due=lambda due: [
                chat_console.print(
                    f"\n[bold yellow]\\[Reminder{' (missed)' if r.missed else ''}]:[/bold yellow] "
                    f"{r.message}"
                )
                for r in due
            ],
        )
        monitor.start()
        stt: STTProvider | None = None
        tts: SpeechSynthesizer | None = None
        if args.voice:
            if args.language is not None:
                config.stt.language = None if args.language.lower() == "auto" else args.language
            stt = FasterWhisperSTT(config.stt)
        if args.speak:
            if args.tts_voice is not None:
                config.tts.voice = args.tts_voice
            tts = SpeechSynthesizer(config.tts)
        try:
            return run_chat_loop(
                config,
                provider,
                initial_model=args.model,
                stt=stt,
                tts=tts,
                executor=executor,
                db=db,
                device_index=args.device,
                console=chat_console,
            )
        finally:
            monitor.stop()
            if tts is not None:
                tts.close()
            browser_session.close()
            executor.close()
            db.close()

    if args.command == "devices":
        return run_devices_command()

    if args.command == "mic-check":
        config = load_config(args.config)
        stt = FasterWhisperSTT(config.stt)
        return run_mic_check_command(
            config,
            stt,
            device_index=args.device,
            seconds=args.seconds,
        )

    if args.command == "listen":
        config = load_config(args.config)
        if args.language is not None:
            config.stt.language = None if args.language.lower() == "auto" else args.language
        stt = FasterWhisperSTT(config.stt)
        return run_listen_command(config, stt, device_index=args.device)

    if args.command == "speak":
        config = load_config(args.config)
        if args.voice is not None:
            config.tts.voice = args.voice
        if args.speed is not None:
            config.tts.speed = args.speed
        if args.volume is not None:
            config.tts.volume = args.volume
        return run_speak_command(config, args.text)

    if args.command == "wake":
        config = load_config(args.config)
        provider = OllamaProvider(config.llm)
        db = MemoryDatabase()
        memory_mgr = MemoryManager(db)
        browser_session = BrowserSession(config.browser)
        registry = ToolRegistry()
        register_system_tools(registry, timezone=config.assistant.timezone)
        register_application_tools(registry, config.desktop)
        register_windows_control_tools(registry, approved_roots=config.privacy.approved_roots)
        register_memory_tools(registry, memory_mgr)
        register_web_tools(registry)
        register_browser_tools(registry, browser_session)
        register_file_tools(registry, approved_roots=config.privacy.approved_roots)
        register_vision_tools(
            registry,
            ScreenAnalyzer(
                config.vision,
                config.llm,
                indicator_fn=lambda msg: print(f"\n{msg}"),
            ),
        )
        scheduler = ReminderScheduler(db, default_timezone=config.assistant.timezone)
        register_scheduler_tools(registry, scheduler)
        executor = ToolExecutor(
            registry,
            permissions=PermissionManager(confirm_fn=_cli_confirm_tool),
            audit=AuditLogger(),
            history_recorder=db.record_tool_history,
        )
        register_routine_tools(registry, RoutineManager(db), executor)
        wake_console = Console()
        monitor = ReminderMonitor(
            scheduler,
            on_due=lambda due: [
                wake_console.print(
                    f"\n[bold yellow]\\[Reminder{' (missed)' if r.missed else ''}]:[/bold yellow] "
                    f"{r.message}"
                )
                for r in due
            ],
        )
        monitor.start()
        orchestrator = AssistantOrchestrator(
            config,
            provider,
            executor,
            preferences=PreferenceStore(db).get_all(),
            project_context=ProjectStore(db).get_context(config.assistant.name),
            conversation_store=ConversationStore(db),
        )
        stt = FasterWhisperSTT(config.stt)
        tts = None if args.no_speak else SpeechSynthesizer(config.tts)
        try:
            return run_wake_loop(
                config,
                orchestrator,
                stt,
                tts=tts,
                device_index=args.device,
                console=wake_console,
            )
        finally:
            monitor.stop()
            if tts is not None:
                tts.close()
            browser_session.close()
            executor.close()
            db.close()

    if args.command == "memory":
        db = MemoryDatabase()
        mgr = MemoryManager(db)
        console = Console()
        try:
            if args.memory_action == "export":
                count = mgr.export_json(args.dest)
                console.print(f"[green]Exported {count} memories to {args.dest}[/green]")
                return 0
            entries = mgr.list_recent(limit=20)
            if not entries:
                console.print("[dim]No memories stored yet.[/dim]")
                return 0
            table = Table(title="Stored Memories")
            table.add_column("ID", style="cyan", justify="right")
            table.add_column("Category")
            table.add_column("Content")
            for e in entries:
                table.add_row(str(e.id), e.category, e.content)
            console.print(table)
            return 0
        finally:
            db.close()

    if args.command == "gui":
        from ravo.ui.window import launch_desktop_ui

        config = load_config(args.config)
        provider = OllamaProvider(config.llm)
        db = MemoryDatabase()
        memory_mgr = MemoryManager(db)
        browser_session = BrowserSession(config.browser)
        registry = ToolRegistry()
        register_system_tools(registry, timezone=config.assistant.timezone)
        register_application_tools(registry, config.desktop)
        register_windows_control_tools(registry, approved_roots=config.privacy.approved_roots)
        register_memory_tools(registry, memory_mgr)
        register_web_tools(registry)
        register_browser_tools(registry, browser_session)
        register_file_tools(registry, approved_roots=config.privacy.approved_roots)
        register_vision_tools(registry, ScreenAnalyzer(config.vision, config.llm))
        scheduler = ReminderScheduler(db, default_timezone=config.assistant.timezone)
        register_scheduler_tools(registry, scheduler)
        permissions = PermissionManager(confirm_fn=None)
        executor = ToolExecutor(
            registry,
            permissions=permissions,
            audit=AuditLogger(),
            history_recorder=db.record_tool_history,
        )
        register_routine_tools(registry, RoutineManager(db), executor)
        orchestrator = AssistantOrchestrator(
            config,
            provider,
            executor,
            preferences=PreferenceStore(db).get_all(),
            project_context=ProjectStore(db).get_context(config.assistant.name),
            conversation_store=ConversationStore(db),
        )
        muted_state = {"muted": False}
        monitor_holder: dict[str, ReminderMonitor | None] = {"monitor": None}
        voice_holders: dict[str, object] = {"stt": None, "tts": None}

        def _get_stt() -> FasterWhisperSTT:
            if voice_holders["stt"] is None:
                voice_holders["stt"] = FasterWhisperSTT(config.stt)
            return voice_holders["stt"]  # type: ignore[return-value]

        def _get_tts() -> SpeechSynthesizer:
            if voice_holders["tts"] is None:
                voice_holders["tts"] = SpeechSynthesizer(config.tts)
            return voice_holders["tts"]  # type: ignore[return-value]

        def _voice_capture(stop_ev: Event) -> str:
            audio = record_push_to_talk(config.stt, stop_ev)
            result = _get_stt().transcribe(audio, sample_rate=config.stt.sample_rate)
            return "" if result.is_silence else result.text

        def _speak_reply(text: str) -> None:
            if not muted_state["muted"] and text:
                _get_tts().speak(text, wait=True)

        def _stop_speak() -> None:
            tts_obj = voice_holders["tts"]
            if tts_obj is not None:
                tts_obj.stop()  # type: ignore[attr-defined]

        def _toggle_mute() -> bool:
            muted_state["muted"] = not muted_state["muted"]
            if muted_state["muted"]:
                _stop_speak()
            return muted_state["muted"]

        def _on_gui_ready(confirm_fn, notify_fn) -> None:
            permissions.set_confirm_fn(confirm_fn)
            monitor = ReminderMonitor(
                scheduler,
                on_due=lambda due: [
                    notify_fn(f"{r.message}{' (missed)' if r.missed else ''}") for r in due
                ],
            )
            monitor_holder["monitor"] = monitor
            monitor.start()

        def _on_gui_close() -> None:
            mon = monitor_holder["monitor"]
            if mon is not None:
                mon.stop()
            tts_obj = voice_holders["tts"]
            if tts_obj is not None:
                tts_obj.close()  # type: ignore[attr-defined]
            browser_session.close()
            executor.close()
            db.close()

        engine_label = config.llm.model.replace(":", " ").title()
        voice_label = "Kokoro" if "kokoro" in config.tts.provider.lower() else config.tts.provider
        mode_label = "Offline" if not config.privacy.cloud_fallback else "Hybrid"

        return launch_desktop_ui(
            assistant_name=config.assistant.name,
            engine_label=engine_label,
            voice_label=voice_label,
            mode_label=mode_label,
            on_send_message=lambda msg: orchestrator.handle_turn(msg).text,
            on_toggle_mute=_toggle_mute,
            on_voice_capture=_voice_capture,
            on_speak=_speak_reply,
            on_stop_speak=_stop_speak,
            on_ready=_on_gui_ready,
            on_close=_on_gui_close,
        )

    parser.print_help()
    return 0
