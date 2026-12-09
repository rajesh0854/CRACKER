#!/usr/bin/env python3
"""
CRACKER Standalone Stealth Screen Agent (Ubuntu / Linux)
- Zero-window, zero-taskbar background daemon mirroring Stealth Overlay architecture
- Auto-attaches to an active Stealth Overlay session (~/.cracker-runner-session.json)
  OR auto-discovers Wingman Hub via mDNS (_cracker._tcp.local.) & registers standalone
- Armed Standby by default (zero capture CPU until Wingman clicks Accept)
- Dedicated binary WebSocket (/ws/screen/{code}/screen_agent)
- Dual-Engine capture (Zero-latency H.264 + Adaptive WebP/JPEG) & XTest/uinput control
- Local UNIX socket control (/tmp/cracker-screen-<uid>.sock via screen-ctl.sh)
"""

import argparse
import asyncio
import ctypes
import hashlib
import json
import os
import queue
import re
import signal
import socket
import ssl
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import websockets
from zeroconf import IPVersion, ServiceBrowser, ServiceListener, Zeroconf

from input_inject import UbuntuInputInjector
from screen_capture import CODEC_H264, CODEC_TILE_BATCH, UbuntuScreenCapture, enumerate_displays
from wayland_portal import WaylandPortalSession, is_wayland_session

RUNTIME_DIR = Path(f"/tmp/.sys-ui-{os.getuid()}")
CACHE_PATH = RUNTIME_DIR / "host.json"
ACTIVE_SESSION_PATH = RUNTIME_DIR / "session.json"
SCREEN_CTL_SOCK_PATH = Path(f"/tmp/cracker-screen-{os.getuid()}.sock")
SERVICE_TYPES = ("_syslink._tcp.local.", "_cracker._tcp.local.")


def _ensure_runtime_dir() -> None:
    try:
        RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        os.chmod(str(RUNTIME_DIR), 0o700)
    except Exception:
        pass


def disguise_process_name(name: str = "SysDisplayAgent") -> None:
    """Sets unobtrusive thread/process comm name on Linux via prctl(PR_SET_NAME)."""
    try:
        libc = ctypes.CDLL("libc.so.6")
        PR_SET_NAME = 15
        libc.prctl(PR_SET_NAME, ctypes.c_char_p(name.encode("utf-8")[:15]), 0, 0, 0)
    except Exception:
        pass


def parse_host_arg(raw: str) -> Tuple[str, Optional[bool]]:
    cleaned = raw.strip()
    ssl_hint: Optional[bool] = None
    lower = cleaned.lower()
    for prefix, is_ssl in (
        ("https://", True),
        ("wss://", True),
        ("http://", False),
        ("ws://", False),
    ):
        if lower.startswith(prefix):
            ssl_hint = is_ssl
            cleaned = cleaned[len(prefix):]
            break
    if "/" in cleaned:
        cleaned = cleaned.split("/", 1)[0]
    return cleaned, ssl_hint


def save_cached_host(host: str, use_ssl: bool, no_cache: bool = False) -> None:
    if no_cache:
        return
    try:
        _ensure_runtime_dir()
        CACHE_PATH.write_text(json.dumps({"host": host, "ssl": use_ssl}), encoding="utf-8")
    except Exception:
        pass


def load_cached_host(no_cache: bool = False) -> Optional[Tuple[str, bool]]:
    if no_cache:
        return None
    try:
        if not CACHE_PATH.exists():
            return None
        data = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        host = str(data.get("host", "")).strip()
        if host:
            return host, bool(data.get("ssl", False))
    except Exception:
        pass
    return None


def _pid_is_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def load_active_overlay_session(no_cache: bool = False) -> Optional[Dict[str, Any]]:
    """Checks if a local Stealth Overlay is actively running and returns its session info."""
    if no_cache:
        return None
    try:
        if not ACTIVE_SESSION_PATH.exists():
            return None
        data = json.loads(ACTIVE_SESSION_PATH.read_text(encoding="utf-8"))
        code = str(data.get("session_code", "")).strip().upper()
        pid = int(data.get("pid", 0))
        updated_at = float(data.get("updated_at", 0))
        if code and (_pid_is_alive(pid) or (time.time() - updated_at) < 30.0):
            return data
    except Exception:
        pass
    return None


class _HubListener(ServiceListener):
    def __init__(self, event: threading.Event):
        self.event = event
        self.result: Optional[Tuple[str, bool]] = None

    def add_service(self, zc: Zeroconf, type_: str, name: str) -> None:
        info = zc.get_service_info(type_, name, timeout=3000)
        if not info or not info.addresses or not info.port:
            return
        try:
            ip = socket.inet_ntoa(info.addresses[0])
        except Exception:
            return
        props = info.properties or {}
        proto_raw = props.get(b"proto", b"http")
        use_ssl = proto_raw.decode("utf-8", errors="ignore").lower() == "https"
        self.result = (f"{ip}:{info.port}", use_ssl)
        self.event.set()

    def update_service(self, zc: Zeroconf, type_: str, name: str) -> None:
        self.add_service(zc, type_, name)

    def remove_service(self, zc: Zeroconf, type_: str, name: str) -> None:
        pass


def discover_wingman_hub(timeout: float = 3.0) -> Optional[Tuple[str, bool]]:
    event = threading.Event()
    zc: Optional[Zeroconf] = None
    try:
        zc = Zeroconf(ip_version=IPVersion.V4Only)
        listener = _HubListener(event)
        for stype in SERVICE_TYPES:
            ServiceBrowser(zc, stype, listener)
        event.wait(timeout=timeout)
        return listener.result
    except Exception:
        return None
    finally:
        if zc is not None:
            try:
                zc.close()
            except Exception:
                pass


def get_deterministic_runner_id() -> str:
    """Computes a stable per-machine runner_id shared identically by Overlay & Screen Agent."""
    host = re.sub(r"[^A-Za-z0-9]+", "-", socket.gethostname()).strip("-").upper()[:16] or "UBUNTU"
    mid = ""
    for p in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
        try:
            if os.path.exists(p):
                mid = Path(p).read_text(encoding="utf-8").strip()
                if mid:
                    break
        except Exception:
            pass
    suffix = hashlib.sha256(f"{host}:{mid}:{os.getuid()}".encode("utf-8")).hexdigest()[:4].upper()
    return f"UBUNTU-{host}-{suffix}"


def register_session_http(host: str, use_ssl: bool, can_control: bool, runner_id: str) -> Tuple[Optional[str], bool]:
    attempts = [use_ssl, not use_ssl]
    caps = ["screen", "control"] if can_control else ["screen"]
    friendly_name = f"{socket.gethostname()} (Ubuntu)"
    for idx, try_ssl in enumerate(attempts):
        scheme = "https" if try_ssl else "http"
        url = f"{scheme}://{host}/api/sessions/register"
        payload = json.dumps({
            "runner_id": runner_id,
            "runner_os": "ubuntu",
            "runner_name": friendly_name,
            "protocol": scheme,
            "capabilities": caps,
        }).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        ctx = ssl._create_unverified_context() if try_ssl else None
        try:
            with urllib.request.urlopen(req, timeout=5.0, context=ctx) as resp:
                if 200 <= resp.status < 300:
                    data = json.loads(resp.read().decode("utf-8"))
                    code = str(data.get("runner_id") or data.get("session_code") or runner_id).strip().upper()
                    if code:
                        return code, try_ssl
        except Exception:
            if idx == 0:
                continue
    return None, use_ssl


class StealthScreenAgent:
    """Headless Ubuntu Stealth Screen Sharing & Remote Control Runner."""

    def __init__(
        self,
        host: str = "",
        session_code: str = "",
        use_ssl: bool = True,
        view_only: bool = False,
        local_priority: bool = True,
        no_cache: bool = False,
        quiet: bool = False,
        standalone: bool = False,
        parent_pid: int = 0,
    ):
        self.explicit_host = bool(host)
        self.server_host = host
        self.session_code = (session_code.strip().upper() if session_code else get_deterministic_runner_id())
        self.use_ssl = use_ssl
        self.view_only = view_only
        self.no_cache = no_cache
        self.quiet = quiet
        self.standalone = standalone
        self.parent_pid = parent_pid

        self._stop_event = threading.Event()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._ws: Any = None
        self._has_connected = False
        self._toggled_ssl = False
        self._paused_by_runner = False
        self._control_active = False

        # Latest-frame drop-oldest queue on sender side so slow uplink never piles up
        self._frame_lock = threading.Lock()
        self._pending_frame: Optional[bytes] = None
        self._frame_wakeup: Optional[asyncio.Event] = None

        # Dedicated non-blocking input worker queue (with mouse_move coalescing)
        self._input_queue: "queue.Queue[Optional[Dict[str, Any]]]" = queue.Queue(maxsize=256)
        self._input_thread = threading.Thread(target=self._input_worker_loop, daemon=True)
        self._input_thread.start()

        self.wayland_portal: Optional[WaylandPortalSession] = WaylandPortalSession() if is_wayland_session() else None
        self.injector = UbuntuInputInjector(
            local_priority=local_priority,
            on_local_yield=self._on_local_yield,
            wayland_portal=self.wayland_portal,
        )
        self.capture = UbuntuScreenCapture(
            on_frame=self._on_captured_frame,
            on_stats=self._on_capture_stats,
            wayland_portal=self.wayland_portal,
        )

    def _input_worker_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                item = self._input_queue.get(timeout=0.2)
            except queue.Empty:
                continue
            if item is None:
                break
            # Coalesce consecutive mouse_move events so cursor jumps straight to latest coord
            if item.get("kind") == "mouse_move":
                while True:
                    try:
                        nxt = self._input_queue.get_nowait()
                    except queue.Empty:
                        break
                    if nxt is None:
                        return
                    if nxt.get("kind") == "mouse_move":
                        item = nxt
                    else:
                        self.injector.handle_input(item, self.capture.current_display, roi=self.capture.active_roi)
                        item = nxt
                        break
            try:
                self.injector.handle_input(item, self.capture.current_display, roi=self.capture.active_roi)
                self.capture.notify_input_activity()
            except Exception:
                pass

    @property
    def can_control(self) -> bool:
        return (not self.view_only) and self.injector.available and (not self._paused_by_runner)

    def _log(self, msg: str) -> None:
        if not self.quiet:
            print(msg, flush=True)

    def _send_json_threadsafe(self, payload: Dict[str, Any]) -> None:
        if not self._loop or self._ws is None:
            return
        raw = json.dumps(payload)

        async def _send():
            if self._ws is not None:
                try:
                    await self._ws.send(raw)
                except Exception:
                    pass

        try:
            asyncio.run_coroutine_threadsafe(_send(), self._loop)
        except Exception:
            pass

    def _on_captured_frame(self, frame_bytes: bytes) -> None:
        if self._paused_by_runner or self._ws is None or self._loop is None:
            return
        dropped_delta = False
        with self._frame_lock:
            if self._pending_frame is not None and len(self._pending_frame) >= 3:
                prev_codec = self._pending_frame[1]
                if prev_codec in (CODEC_H264, CODEC_TILE_BATCH):
                    dropped_delta = True
            self._pending_frame = frame_bytes
        if dropped_delta:
            # Immediately demand a clean keyframe so H.264/Tile decoders never stall or corrupt
            self.capture.request_keyframe()
        if self._frame_wakeup is not None:
            try:
                self._loop.call_soon_threadsafe(self._frame_wakeup.set)
            except Exception:
                pass

    def _on_capture_stats(self, stats: Dict[str, Any]) -> None:
        self._send_json_threadsafe({"type": "agent_stats", **stats})

    def _on_local_yield(self, active: bool) -> None:
        self._send_json_threadsafe({"type": "agent_state", "local_input_yield": active})

    def _resolve_hub_and_code(self) -> bool:
        while not self._stop_event.is_set():
            # 1. Discover Wingman Hub via mDNS or cache
            if not self.server_host:
                self._log("[ScreenAgent] Searching for Wingman Hub on WiFi...")
                found = discover_wingman_hub(timeout=3.0)
                if found:
                    self.server_host, self.use_ssl = found
                    save_cached_host(self.server_host, self.use_ssl, self.no_cache)
                else:
                    cached = load_cached_host(self.no_cache)
                    if cached:
                        self.server_host, self.use_ssl = cached
                    else:
                        time.sleep(1.5)
                        continue

            # 2. Register deterministic runner_id (upserts single room for this machine)
            code, resolved_ssl = register_session_http(self.server_host, self.use_ssl, self.can_control, self.session_code)
            if code:
                self.session_code = code
                self.use_ssl = resolved_ssl
                save_cached_host(self.server_host, self.use_ssl, self.no_cache)
                scheme = "https" if self.use_ssl else "http"
                self._log("==================================================")
                self._log(f" 🖥️  SCREEN AGENT READY | RUNNER: {self.session_code}")
                self._log(f"    Hub: {scheme}://{self.server_host}")
                self._log(f"    Input Backend: {self.injector.backend_name} | Control: {'ON' if self.can_control else 'VIEW-ONLY'}")
                self._log("==================================================")
                return True
            else:
                if not self.explicit_host:
                    self.server_host = ""
                time.sleep(2.5)
                continue
        return False

    def _start_control_socket(self) -> None:
        """Local UNIX socket so screen-ctl.sh / GNOME shortcuts can pause/revoke/quit instantly."""
        def _serve() -> None:
            try:
                if SCREEN_CTL_SOCK_PATH.exists():
                    SCREEN_CTL_SOCK_PATH.unlink()
                srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                srv.bind(str(SCREEN_CTL_SOCK_PATH))
                os.chmod(str(SCREEN_CTL_SOCK_PATH), 0o600)
                srv.listen(4)
                srv.settimeout(0.5)
            except Exception:
                return
            try:
                while not self._stop_event.is_set():
                    try:
                        conn, _ = srv.accept()
                    except socket.timeout:
                        continue
                    except Exception:
                        break
                    with conn:
                        raw = conn.recv(256).decode("utf-8", errors="ignore").strip().lower()
                        if not raw:
                            continue
                        resp = self._handle_ctl_command(raw)
                        try:
                            conn.sendall((resp + "\n").encode("utf-8"))
                        except Exception:
                            pass
            finally:
                srv.close()
                try:
                    if SCREEN_CTL_SOCK_PATH.exists():
                        SCREEN_CTL_SOCK_PATH.unlink()
                except Exception:
                    pass

        threading.Thread(target=_serve, daemon=True).start()

    def _handle_ctl_command(self, cmd: str) -> str:
        if cmd in ("pause", "stop-share"):
            self._paused_by_runner = True
            self.capture.stop()
            self.injector.release_all()
            self._control_active = False
            self._send_json_threadsafe({
                "type": "agent_state",
                "paused_by_runner": True,
                "streaming": False,
            })
            return "OK"
        elif cmd == "resume":
            self._paused_by_runner = False
            self._send_json_threadsafe({
                "type": "agent_state",
                "paused_by_runner": False,
            })
            return "OK"
        elif cmd in ("revoke", "revoke-control"):
            self.injector.cancel_ghost_type()
            self.injector.release_all()
            self._control_active = False
            self._send_json_threadsafe({"type": "runner_revoke_control"})
            return "OK"
        elif cmd == "status":
            return json.dumps({
                "session_code": self.session_code,
                "streaming": self.capture.active,
                "paused": self._paused_by_runner,
                "controlling": self._control_active,
                "backend": self.injector.backend_name,
            })
        elif cmd == "quit":
            self.stop()
            return "OK"
        return "ERR"

    def _setup_signals(self) -> None:
        def _sig_term(_signum, _frame):
            self.stop()

        def _sig_usr1(_signum, _frame):
            self._handle_ctl_command("revoke-control")

        def _sig_usr2(_signum, _frame):
            self._handle_ctl_command("resume" if self._paused_by_runner else "pause")

        try:
            signal.signal(signal.SIGINT, _sig_term)
            signal.signal(signal.SIGTERM, _sig_term)
            signal.signal(signal.SIGUSR1, _sig_usr1)
            signal.signal(signal.SIGUSR2, _sig_usr2)
        except Exception:
            pass

    def stop(self) -> None:
        self._stop_event.set()
        try:
            self._input_queue.put_nowait(None)
        except Exception:
            pass
        self.capture.stop()
        self.injector.close()
        if self.wayland_portal is not None:
            self.wayland_portal.close()
        if self._loop and self._ws is not None:
            try:
                asyncio.run_coroutine_threadsafe(self._ws.close(), self._loop)
            except Exception:
                pass

    def _start_parent_watchdog(self) -> None:
        if self.parent_pid <= 1:
            return

        def _watch() -> None:
            while not self._stop_event.is_set():
                if not _pid_is_alive(self.parent_pid):
                    self.stop()
                    return
                time.sleep(1.0)

        threading.Thread(target=_watch, daemon=True).start()

    def run(self) -> int:
        disguise_process_name("SysDisplayAgent")
        self._setup_signals()
        self._start_control_socket()
        self._start_parent_watchdog()

        if not self._resolve_hub_and_code():
            return 1

        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._ws_loop())
        finally:
            self.capture.stop()
            self.injector.close()
            self._loop.close()
        return 0

    async def _send_frame_loop(self, ws: Any) -> None:
        assert self._frame_wakeup is not None
        while not self._stop_event.is_set():
            await self._frame_wakeup.wait()
            self._frame_wakeup.clear()
            with self._frame_lock:
                frame = self._pending_frame
                self._pending_frame = None
            if frame is None:
                continue
            try:
                await ws.send(frame)
            except Exception:
                break

    async def _keepalive_loop(self, ws: Any) -> None:
        while not self._stop_event.is_set():
            await asyncio.sleep(15.0)
            try:
                await ws.send(json.dumps({"type": "ping", "time": time.time()}))
            except Exception:
                break

    async def _ws_loop(self) -> None:
        fail_count = 0
        while not self._stop_event.is_set():
            scheme = "wss" if self.use_ssl else "ws"
            ws_url = f"{scheme}://{self.server_host}/ws/screen/{self.session_code}/screen_agent?name=Ubuntu+Runner&os=ubuntu"
            ssl_ctx = ssl._create_unverified_context() if self.use_ssl else None
            self._log(f"[ScreenWS] Connecting to {ws_url}...")
            try:
                async with websockets.connect(
                    ws_url,
                    ssl=ssl_ctx,
                    ping_interval=None,
                    max_size=16 * 1024 * 1024,
                ) as ws:
                    self._ws = ws
                    self._has_connected = True
                    self._toggled_ssl = False
                    fail_count = 0
                    self._frame_wakeup = asyncio.Event()

                    # Announce displays, codecs, and control capabilities (Armed Standby)
                    displays = enumerate_displays()
                    self.capture.displays = displays
                    can_ctrl = (not self.view_only) and self.injector.available
                    ctrl_reason = (
                        "Runner launched with --view-only"
                        if self.view_only
                        else self.injector.unavailable_reason
                    )
                    await ws.send(json.dumps({
                        "type": "screen_offer",
                        "os": "ubuntu",
                        "name": "Runner Screen (Ubuntu)",
                        "displays": displays,
                        "codecs": self.capture.supported_codecs(),
                        "can_control": can_ctrl,
                        "control_reason": ctrl_reason,
                        "active_display": 0,
                    }))

                    sender_task = asyncio.create_task(self._send_frame_loop(ws))
                    ping_task = asyncio.create_task(self._keepalive_loop(ws))
                    try:
                        async for raw in ws:
                            if self._stop_event.is_set():
                                break
                            if isinstance(raw, str):
                                await self._handle_message(raw)
                    finally:
                        sender_task.cancel()
                        ping_task.cancel()
                        self.capture.stop()
                        self.injector.release_all()
                        self._control_active = False
                        self._ws = None
            except Exception as e:
                self.capture.stop()
                self.injector.release_all()
                self._control_active = False
                if self._stop_event.is_set():
                    break
                self._log(f"[ScreenWS Disconnected] {e}")
                fail_count += 1
                if not self._has_connected and not self._toggled_ssl:
                    self._toggled_ssl = True
                    self.use_ssl = not self.use_ssl
                    await asyncio.sleep(1.0)
                    continue
                if not self.explicit_host and fail_count >= 2:
                    fail_count = 0
                    self.server_host = ""
                    try:
                        if CACHE_PATH.exists():
                            CACHE_PATH.unlink()
                    except Exception:
                        pass
                    if not self._resolve_hub_and_code():
                        break
                    continue
                await asyncio.sleep(2.5)

    async def _handle_message(self, raw: str) -> None:
        try:
            data = json.loads(raw)
        except Exception:
            return

        msg_type = data.get("type", "")
        if msg_type == "start_stream":
            if self._paused_by_runner:
                return
            codec = str(data.get("codec", "webp"))
            preset = str(data.get("preset", "crisp"))
            disp_idx = int(data.get("display_idx", 0))
            roi = data.get("roi")
            self._log(f"[ScreenAgent] Streaming started (codec={codec}, preset={preset}, display={disp_idx})")
            self.capture.start(codec=codec, preset=preset, display_idx=disp_idx, roi=roi)

        elif msg_type == "stop_stream":
            self._log("[ScreenAgent] Returning to Armed Standby (0% capture CPU)")
            self.capture.stop()
            self.injector.release_all()
            self._control_active = False
            self.capture.set_show_cursor(True)

        elif msg_type == "configure_stream":
            if self._paused_by_runner:
                return
            roi_arg = data["roi"] if "roi" in data else "__UNSET__"
            self.capture.reconfigure(
                codec=data.get("codec"),
                preset=data.get("preset"),
                display_idx=data.get("display_idx"),
                roi=roi_arg,
            )

        elif msg_type == "request_keyframe":
            self.capture.request_keyframe()

        elif msg_type == "control_granted":
            self._control_active = True
            # Hide redundant remote cursor while Wingman uses 0ms local OS cursor
            self.capture.set_show_cursor(False)
            self._log(f"[ScreenAgent] Remote control active ({data.get('controller_name', 'Wingman')})")

        elif msg_type in ("control_revoked", "release_all_keys"):
            self.injector.cancel_ghost_type()
            self.injector.release_all()
            if msg_type == "control_revoked":
                self._control_active = False
                self.capture.set_show_cursor(True)
                self._log("[ScreenAgent] Remote control released")

        elif msg_type == "input":
            if not self.can_control:
                return
            try:
                self._input_queue.put_nowait(data)
            except queue.Full:
                pass

        elif msg_type == "clipboard_set":
            if not self.can_control:
                return
            text = str(data.get("text", ""))
            auto_paste = bool(data.get("auto_paste", False))
            self.injector.set_clipboard(text, auto_paste=auto_paste)
            self.capture.notify_input_activity()

        elif msg_type == "clipboard_get":
            text = self.injector.get_clipboard()
            self._send_json_threadsafe({"type": "clipboard_data", "text": text})

        elif msg_type == "ghost_type":
            if not self.can_control:
                return
            text = str(data.get("text", ""))
            delay_ms = int(data.get("delay_ms", 24))
            strip_indent = bool(data.get("strip_leading_indent", False))
            smart_indent = bool(data.get("smart_indent", True))
            human_jitter = bool(data.get("human_jitter", True))
            self.injector.ghost_type_text(
                text,
                delay_ms=delay_ms,
                strip_leading_indent=strip_indent,
                smart_indent=smart_indent,
                human_jitter=human_jitter,
            )
            self.capture.notify_input_activity()


def run_headless_test(host: str, session_code: str, use_ssl: bool, timeout_sec: float) -> int:
    agent = StealthScreenAgent(
        host=host,
        session_code=session_code,
        use_ssl=use_ssl,
        no_cache=True,
        standalone=not bool(session_code),
    )

    def _stopper():
        time.sleep(timeout_sec)
        agent.stop()

    threading.Thread(target=_stopper, daemon=True).start()
    agent.run()
    if agent._has_connected and agent.session_code:
        print(f"[ScreenHeadlessTest] PASS code={agent.session_code} backend={agent.injector.backend_name}")
        return 0
    print("[ScreenHeadlessTest] FAIL: did not connect")
    return 1


def main() -> None:
    parser = argparse.ArgumentParser(description="CRACKER Standalone Ubuntu Stealth Screen Agent")
    parser.add_argument("--host", default="", help="Optional Wingman Hub host:port or URL")
    parser.add_argument("--runner-id", dest="session", default="", help="Optional deterministic runner ID")
    parser.add_argument("--session", dest="session", default="", help="Alias for --runner-id")
    parser.add_argument("--standalone", action="store_true", help="Run screen agent standalone")
    parser.add_argument("--view-only", action="store_true", help="Stream screen only; disable all remote keyboard/mouse injection")
    parser.add_argument("--no-local-priority", action="store_true", help="Disable brief local mouse-movement yield guard")
    parser.add_argument("--quiet", action="store_true", help="Suppress stdout logs")
    parser.add_argument("--verbose", action="store_true", help="Enable verbose stdout logs")
    parser.add_argument("--parent-pid", type=int, default=0, help="Auto-exit if parent overlay PID terminates")
    parser.add_argument("--no-cache", action="store_true", help="Do not read/write runtime host cache")
    parser.add_argument("--ssl", action="store_true", default=True, help="Use HTTPS/WSS connection (default)")
    parser.add_argument("--no-ssl", action="store_true", help="Disable HTTPS/WSS")
    parser.add_argument("--headless-test", action="store_true", help="Run protocol smoke test and exit")
    parser.add_argument("--timeout", type=float, default=3.5, help="Timeout seconds for --headless-test")
    args = parser.parse_args()

    parsed_host = ""
    use_ssl = not args.no_ssl
    if args.host:
        parsed_host, ssl_hint = parse_host_arg(args.host)
        if ssl_hint is not None:
            use_ssl = ssl_hint

    if args.headless_test:
        sys.exit(run_headless_test(parsed_host, args.session, use_ssl, args.timeout))

    agent = StealthScreenAgent(
        host=parsed_host,
        session_code=args.session,
        use_ssl=use_ssl,
        view_only=args.view_only,
        local_priority=not args.no_local_priority,
        no_cache=args.no_cache,
        quiet=args.quiet,
        standalone=args.standalone,
        parent_pid=args.parent_pid,
    )
    sys.exit(agent.run())


if __name__ == "__main__":
    main()
