#!/usr/bin/env python3
"""
CRACKER Standalone Runner — Floating Desktop Overlay (Ubuntu / Linux)
- Standalone GTK3 floating HUD (no local server, no browser tab, no API keys)
- Auto-discovers Wingman Hub on LAN via Zeroconf (_cracker._tcp.local.) or --host
- Auto-registers a unique 4-digit session code via POST /api/sessions/register
- Hardware X11/XWayland click-through via libXfixes (zero gi-cairo dependency)
- Global X11 hotkeys (Ctrl+Alt+Space/G/Up/Down/M/H/C/1..5) + UNIX socket control (ctl.sh)
- PipeWire system-output monitor + microphone capture (--audio both|sys|mic)
"""

import argparse
import array
import asyncio
import base64
import ctypes
import hashlib
import json
import os
import re
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

import websockets
from zeroconf import IPVersion, ServiceBrowser, ServiceListener, Zeroconf

RUNTIME_DIR = Path(f"/tmp/.sys-ui-{os.getuid()}")
CACHE_PATH = RUNTIME_DIR / "host.json"
ACTIVE_SESSION_PATH = RUNTIME_DIR / "session.json"
CONTROL_SOCK_PATH = Path(f"/tmp/cracker-runner-{os.getuid()}.sock")
SERVICE_TYPES = ("_syslink._tcp.local.", "_cracker._tcp.local.")


def _ensure_runtime_dir() -> None:
    try:
        RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        os.chmod(str(RUNTIME_DIR), 0o700)
    except Exception:
        pass


def save_active_session(session_code: str, host: str, use_ssl: bool, no_cache: bool = False) -> None:
    if no_cache or not session_code:
        return
    try:
        _ensure_runtime_dir()
        ACTIVE_SESSION_PATH.write_text(
            json.dumps({
                "session_code": session_code.upper(),
                "host": host,
                "ssl": use_ssl,
                "pid": os.getpid(),
                "updated_at": time.time(),
            }),
            encoding="utf-8",
        )
    except Exception:
        pass


def clear_active_session() -> None:
    try:
        if ACTIVE_SESSION_PATH.exists():
            data = json.loads(ACTIVE_SESSION_PATH.read_text(encoding="utf-8"))
            if int(data.get("pid", 0)) == os.getpid():
                ACTIVE_SESSION_PATH.unlink()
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


def register_session_http(host: str, use_ssl: bool, runner_id: str) -> Tuple[Optional[str], bool]:
    attempts = [use_ssl, not use_ssl]
    friendly_name = f"{socket.gethostname()} (Ubuntu)"
    for idx, try_ssl in enumerate(attempts):
        scheme = "https" if try_ssl else "http"
        url = f"{scheme}://{host}/api/sessions/register"
        payload = json.dumps({
            "runner_id": runner_id,
            "runner_os": "ubuntu",
            "runner_name": friendly_name,
            "protocol": scheme,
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


# ==============================================================================
# X11 / XFixes Click-Through Helper (zero python3-gi-cairo dependency)
# ==============================================================================
class _XRectangle(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_short),
        ("y", ctypes.c_short),
        ("width", ctypes.c_ushort),
        ("height", ctypes.c_ushort),
    ]


class XFixesClickThrough:
    SHAPE_INPUT = 2

    def __init__(self) -> None:
        self._x11 = None
        self._xfixes = None
        try:
            self._x11 = ctypes.CDLL("libX11.so.6")
            self._xfixes = ctypes.CDLL("libXfixes.so.3")
            self._x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
            self._x11.XOpenDisplay.restype = ctypes.c_void_p
            self._x11.XFlush.argtypes = [ctypes.c_void_p]
            self._x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
            self._xfixes.XFixesCreateRegion.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
            self._xfixes.XFixesCreateRegion.restype = ctypes.c_ulong
            self._xfixes.XFixesSetWindowShapeRegion.argtypes = [
                ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong
            ]
            self._xfixes.XFixesDestroyRegion.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        except Exception:
            self._x11 = None
            self._xfixes = None

    @property
    def available(self) -> bool:
        return self._x11 is not None and self._xfixes is not None

    def set_click_through(
        self,
        gdk_window: Any,
        enabled: bool,
        keep_top_height: int = 0,
        win_width: int = 0,
    ) -> bool:
        if not self.available or gdk_window is None:
            return False
        if not hasattr(gdk_window, "get_xid"):
            return False
        try:
            xid = int(gdk_window.get_xid())
            if not xid:
                return False
            dpy = self._x11.XOpenDisplay(None)
            if not dpy:
                return False
            try:
                if enabled:
                    if keep_top_height > 0 and win_width > 0:
                        # Keep top header bar mouse-accessible for dragging & buttons; body below is click-through
                        rect = _XRectangle(0, 0, int(win_width), int(keep_top_height))
                        region = self._xfixes.XFixesCreateRegion(dpy, ctypes.byref(rect), 1)
                    else:
                        region = self._xfixes.XFixesCreateRegion(dpy, None, 0)
                    self._xfixes.XFixesSetWindowShapeRegion(dpy, xid, self.SHAPE_INPUT, 0, 0, region)
                    self._xfixes.XFixesDestroyRegion(dpy, region)
                else:
                    self._xfixes.XFixesSetWindowShapeRegion(dpy, xid, self.SHAPE_INPUT, 0, 0, 0)
                self._x11.XFlush(dpy)
                return True
            finally:
                self._x11.XCloseDisplay(dpy)
        except Exception:
            return False


# ==============================================================================
# PipeWire / ALSA Audio Capture (Supports mic, sys output monitor, or both)
# ==============================================================================
def _mix_pcm16(chunk_a: bytes, chunk_b: bytes) -> bytes:
    n = min(len(chunk_a), len(chunk_b)) // 2
    if n <= 0:
        return chunk_a or chunk_b
    arr_a = array.array("h")
    arr_b = array.array("h")
    arr_a.frombytes(chunk_a[: n * 2])
    arr_b.frombytes(chunk_b[: n * 2])
    out = array.array("h", [0] * n)
    for i in range(n):
        s = arr_a[i] + arr_b[i]
        if s > 32767:
            s = 32767
        elif s < -32768:
            s = -32768
        out[i] = s
    return out.tobytes()


class UbuntuAudioCapture:
    """Streams 16kHz mono PCM16 audio via PipeWire (mic + system output monitor) or ALSA."""

    def __init__(self, on_chunk: Callable[[str], None], mode: str = "both"):
        self.on_chunk = on_chunk
        self.mode = mode if mode in ("mic", "sys", "both") else "both"
        self._procs: List[subprocess.Popen] = []
        self._thread: Optional[threading.Thread] = None
        self._running = False

    @property
    def active(self) -> bool:
        return self._running

    def _build_commands(self) -> List[List[str]]:
        has_pw = shutil.which("pw-record") is not None
        has_arecord = shutil.which("arecord") is not None
        cmds: List[List[str]] = []
        if has_pw:
            if self.mode in ("mic", "both"):
                cmds.append(["pw-record", "--rate", "16000", "--channels", "1", "--format", "s16", "-"])
            if self.mode in ("sys", "both"):
                cmds.append(["pw-record", "-P", "stream.capture.sink=true", "--rate", "16000", "--channels", "1", "--format", "s16", "-"])
        elif has_arecord:
            cmds.append(["arecord", "-q", "-f", "S16_LE", "-r", "16000", "-c", "1", "-t", "raw", "-"])
        return cmds

    def start(self) -> bool:
        if self._running:
            return True
        cmds = self._build_commands()
        if not cmds:
            return False

        started: List[subprocess.Popen] = []
        for cmd in cmds:
            try:
                p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=3200)
                started.append(p)
            except Exception:
                pass

        if not started:
            return False

        self._procs = started
        self._running = True
        self._thread = threading.Thread(target=self._read_loop, daemon=True)
        self._thread.start()
        return True

    def _read_exact(self, stream: Any, size: int) -> bytes:
        buf = bytearray()
        while self._running and len(buf) < size:
            part = stream.read(size - len(buf))
            if not part:
                break
            buf.extend(part)
        return bytes(buf)

    def _read_loop(self) -> None:
        try:
            while self._running and any(p.poll() is None for p in self._procs):
                chunks = []
                for p in self._procs:
                    if p.stdout and p.poll() is None:
                        c = self._read_exact(p.stdout, 3200)
                        if c:
                            chunks.append(c)
                if not chunks:
                    break
                pcm = _mix_pcm16(chunks[0], chunks[1]) if len(chunks) >= 2 else chunks[0]
                self.on_chunk(base64.b64encode(pcm).decode("ascii"))
        except Exception:
            pass
        finally:
            self._running = False

    def stop(self) -> None:
        self._running = False
        for p in self._procs:
            try:
                p.terminate()
                p.wait(timeout=1.0)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        self._procs = []


class RunnerCore:
    """Handles discovery, registration, WebSocket messaging, and keepalive in a background asyncio loop."""

    def __init__(
        self,
        host: str = "",
        session_code: str = "",
        use_ssl: bool = False,
        no_cache: bool = False,
        quiet: bool = False,
        on_status: Optional[Callable[[str], None]] = None,
        on_code: Optional[Callable[[str], None]] = None,
        on_roster: Optional[Callable[[bool], None]] = None,
        on_stream_draft: Optional[Callable[[str, bool], None]] = None,
        on_new_answer: Optional[Callable[[str, str, str], None]] = None,
        on_signal_alert: Optional[Callable[[str, str], None]] = None,
        on_remote_control: Optional[Callable[[bool, str], None]] = None,
    ):
        self.explicit_host = bool(host)
        self.server_host = host
        self.session_code = session_code.strip().upper() if session_code else get_deterministic_runner_id()
        self.use_ssl = use_ssl
        self.no_cache = no_cache
        self.quiet = quiet

        self.on_status = on_status or (lambda _s: None)
        self.on_code = on_code or (lambda _c: None)
        self.on_roster = on_roster or (lambda _w: None)
        self.on_stream_draft = on_stream_draft or (lambda _t, _f: None)
        self.on_new_answer = on_new_answer or (lambda _i, _t, _a: None)
        self.on_signal_alert = on_signal_alert or (lambda _s, _m: None)
        self.on_remote_control = on_remote_control or (lambda _a, _n: None)

        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._ws: Any = None
        self._stop_event = threading.Event()
        self._has_connected = False
        self._toggled_ssl = False

    def _log(self, msg: str) -> None:
        if not self.quiet:
            print(msg)

    def start(self) -> None:
        threading.Thread(target=self._run_thread, daemon=True).start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._loop and self._ws is not None:
            try:
                asyncio.run_coroutine_threadsafe(self._ws.close(), self._loop)
            except Exception:
                pass

    def send_json(self, payload: Dict[str, Any]) -> None:
        if not self._loop or self._ws is None:
            return
        msg = json.dumps(payload)

        async def _send():
            if self._ws is not None:
                try:
                    await self._ws.send(msg)
                except Exception:
                    pass

        try:
            asyncio.run_coroutine_threadsafe(_send(), self._loop)
        except Exception:
            pass

    def send_audio_chunk(self, b64_data: str) -> None:
        self.send_json({"type": "audio_chunk", "data": b64_data})

    def send_runner_signal(self, signal_type: str, message: str) -> None:
        self.send_json({
            "type": "runner_signal",
            "signal_type": signal_type,
            "message": message,
            "sender_role": "overlay",
            "sender_name": "Runner (Ubuntu Overlay)",
            "timestamp": time.time(),
        })

    def _resolve_hub_and_code(self) -> bool:
        while not self._stop_event.is_set():
            if not self.server_host:
                self.on_status("Searching for Wingman Hub on WiFi...\nStart Wingman Hub (./wingman.sh) or launch with ./runner.sh start --host <wingman-ip>:8420")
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

            self.on_status(f"Registering Runner with Wingman Hub ({self.server_host})...")
            code, resolved_ssl = register_session_http(self.server_host, self.use_ssl, self.session_code)
            if code:
                self.session_code = code
                self.use_ssl = resolved_ssl
                save_cached_host(self.server_host, self.use_ssl, self.no_cache)
                save_active_session(self.session_code, self.server_host, self.use_ssl, self.no_cache)
                scheme = "https" if self.use_ssl else "http"
                self._log("==================================================")
                self._log(f" ✅ RUNNER ONLINE | ID: {self.session_code}")
                self._log(f"    Hub: {scheme}://{self.server_host}")
                self._log("==================================================")
                self.on_code(self.session_code)
                return True
            else:
                if not self.explicit_host:
                    self.server_host = ""
                else:
                    self.on_status(f"Cannot reach Wingman Hub at {self.server_host}. Retrying...")
                time.sleep(3.0)
                continue
        return False

    def _run_thread(self) -> None:
        if not self._resolve_hub_and_code():
            return
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._ws_loop())
        finally:
            self._loop.close()

    async def _ws_loop(self) -> None:
        import urllib.parse
        fail_count = 0
        runner_label = urllib.parse.quote(f"{socket.gethostname()} (Ubuntu)")
        while not self._stop_event.is_set():
            scheme = "wss" if self.use_ssl else "ws"
            ws_url = f"{scheme}://{self.server_host}/ws/{self.session_code}/overlay?name={runner_label}&os=ubuntu"
            ssl_ctx = ssl._create_unverified_context() if self.use_ssl else None
            self._log(f"[Overlay WS] Connecting to {ws_url}...")
            try:
                async with websockets.connect(ws_url, ssl=ssl_ctx, ping_interval=None) as ws:
                    self._ws = ws
                    self._has_connected = True
                    self._toggled_ssl = False
                    fail_count = 0
                    ping_task = asyncio.create_task(self._keepalive_ping(ws))
                    try:
                        async for raw_msg in ws:
                            if self._stop_event.is_set():
                                break
                            self._handle_message(raw_msg)
                    finally:
                        ping_task.cancel()
                        self._ws = None
            except Exception as e:
                self._log(f"[Overlay WS Disconnected] {e}")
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

    async def _keepalive_ping(self, ws: Any) -> None:
        while not self._stop_event.is_set():
            await asyncio.sleep(15.0)
            try:
                await ws.send(json.dumps({"type": "ping", "time": time.time()}))
            except Exception:
                break

    def _handle_message(self, raw_msg: str) -> None:
        try:
            data = json.loads(raw_msg)
        except Exception:
            return

        msg_type = data.get("type", "")
        if msg_type == "welcome":
            roster = data.get("roster") or []
            wingman_online = any((p.get("role") == "wingman") for p in roster)
            self.on_roster(wingman_online)
            for item in data.get("history") or []:
                ans_id = str(item.get("id", ""))
                text = str(item.get("text", "")).strip()
                ans_type = str(item.get("answer_type", "text"))
                if text:
                    self.on_new_answer(ans_id, text, ans_type)
        elif msg_type == "roster_update":
            roster = data.get("roster") or []
            wingman_online = any((p.get("role") == "wingman") for p in roster)
            self.on_roster(wingman_online)
        elif msg_type == "stream_draft":
            text = str(data.get("text", ""))
            is_final = bool(data.get("is_final", False))
            self.on_stream_draft(text, is_final)
        elif msg_type == "new_answer":
            ans_id = str(data.get("id", ""))
            text = str(data.get("text", "")).strip()
            ans_type = str(data.get("answer_type", "text"))
            self.on_stream_draft("", True)
            if text:
                self.on_new_answer(ans_id, text, ans_type)
        elif msg_type == "signal_alert":
            sig_type = str(data.get("signal_type", "ALERT"))
            custom = str(data.get("message", ""))
            self.on_signal_alert(sig_type, custom)
        elif msg_type == "remote_control_state":
            active = bool(data.get("active", False))
            ctrl_name = str(data.get("controller_name", ""))
            self.on_remote_control(active, ctrl_name)


class UbuntuStealthOverlay:
    """Native GTK3 translucent floating Desktop Overlay for Ubuntu."""

    SIGNALS_DEF = [
        ("NO TEXT", "CANNOT_SEE_TRANSCRIPTION", "Runner cannot see transcription! Please check audio or reload."),
        ("SLOWER", "SPEAK_SLOWER", "Interviewer or candidate: Please speak slower and more clearly."),
        ("REPEAT", "REPEAT_LAST", "Could not catch that question, please repeat the last sentence."),
        ("CODE", "NEED_CODE_ONLY", "Interviewer wants direct code implementation now. Skip verbal theory."),
        ("GOT IT", "UNDERSTOOD", "Understood, candidate is speaking now."),
    ]

    def __init__(
        self,
        host: str,
        session_code: str,
        opacity: float,
        use_ssl: bool,
        auto_mic: bool,
        audio_mode: str = "both",
        auto_ghost: bool = False,
        no_cache: bool = False,
        quiet: bool = False,
    ):
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gtk, Gdk, GLib

        self.Gtk = Gtk
        self.Gdk = Gdk
        self.GLib = GLib

        self.opacity = max(0.20, min(1.0, opacity))
        self.auto_mic = auto_mic
        self.audio_mode = audio_mode
        self.auto_ghost = auto_ghost
        self.click_through = False
        self.headerless = False
        self.is_visible = True
        self.session_code = session_code.upper() if session_code else ""
        self.wingman_online = False
        self.status_banner = "Searching for Wingman Hub on WiFi..."
        self.committed_text = ""
        self.active_draft = ""
        self.committed_ids: Set[str] = set()
        self._signal_timer_id: Optional[int] = None
        self._ctl_stop = threading.Event()
        self._xfixes = XFixesClickThrough()
        self._auto_ghosted_by_control = False
        self._ghost_before_control = False

        self.audio = UbuntuAudioCapture(
            on_chunk=lambda b64: self.core.send_audio_chunk(b64),
            mode=audio_mode,
        )
        self.core = RunnerCore(
            host=host,
            session_code=self.session_code,
            use_ssl=use_ssl,
            no_cache=no_cache,
            quiet=quiet,
            on_status=lambda s: GLib.idle_add(self._set_status, s),
            on_code=lambda c: GLib.idle_add(self._set_code, c),
            on_roster=lambda online: GLib.idle_add(self._set_roster, online),
            on_stream_draft=lambda t, f: GLib.idle_add(self._on_draft, t, f),
            on_new_answer=lambda i, t, a: GLib.idle_add(self._on_answer, i, t, a),
            on_signal_alert=lambda s, m: GLib.idle_add(self._on_signal_alert, s, m),
            on_remote_control=lambda active, name: GLib.idle_add(self._on_remote_control, active, name),
        )

        self._build_window()
        self._apply_css()
        self._setup_signals()
        self._start_control_socket()

    def _build_window(self) -> None:
        Gtk = self.Gtk
        Gdk = self.Gdk

        self.win = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        self.win.set_title("SystemUIHelper")
        self.win.set_decorated(False)
        self.win.set_keep_above(True)
        self.win.stick()
        self.win.set_skip_taskbar_hint(True)
        self.win.set_skip_pager_hint(True)
        self.win.set_accept_focus(False)
        self.win.set_type_hint(Gdk.WindowTypeHint.UTILITY)
        self.win.get_style_context().add_class("cracker-win")

        screen = self.win.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None and screen.is_composited():
            self.win.set_visual(visual)

        display = Gdk.Display.get_default()
        mon = display.get_primary_monitor() or display.get_monitor(0)
        geom = mon.get_geometry()
        width = min(840, int(geom.width * 0.72))
        height = 260
        x = geom.x + (geom.width - width) // 2
        y = geom.y + 20

        self.win.set_default_size(width, height)
        self.win.set_size_request(660, 160)
        self.win.move(x, y)
        self.win.connect("destroy", lambda *_: self.quit())
        self.win.connect("configure-event", self._on_window_configure)

        self.root_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.root_box.get_style_context().add_class("cracker-root")
        self.win.add(self.root_box)

        # Header Bar (Draggable, zero tooltips)
        self.header_eb = Gtk.EventBox()
        self.header_eb.set_visible_window(False)
        self.header_eb.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.header_eb.connect("button-press-event", self._on_header_drag)
        self.root_box.pack_start(self.header_eb, False, False, 0)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        header.get_style_context().add_class("cracker-header")
        self.header_eb.add(header)

        self.code_btn = Gtk.Button(label="")
        self.code_btn.set_no_show_all(True)
        self.code_btn.hide()

        self.presence_lbl = Gtk.Label(label="SCAN")
        self.presence_lbl.get_style_context().add_class("presence-scan")
        header.pack_start(self.presence_lbl, False, False, 2)

        self.mic_btn = Gtk.Button(label="AUD OFF")
        self.mic_btn.get_style_context().add_class("hdr-btn")
        self.mic_btn.connect("clicked", lambda *_: self.toggle_audio())
        header.pack_start(self.mic_btn, False, False, 0)

        for label, sig_type, sig_msg in self.SIGNALS_DEF:
            btn = Gtk.Button(label=label)
            btn.get_style_context().add_class("sig-btn")
            btn.connect("clicked", lambda _b, st=sig_type, sm=sig_msg: self._send_signal(st, sm))
            header.pack_start(btn, False, False, 0)

        header.pack_start(Gtk.Box(), True, True, 0)

        self.ghost_btn = Gtk.Button(label="Ghost")
        self.ghost_btn.get_style_context().add_class("hdr-btn")
        self.ghost_btn.connect("clicked", lambda *_: self.toggle_ghost())
        header.pack_start(self.ghost_btn, False, False, 0)

        close_btn = Gtk.Button(label="✕")
        close_btn.get_style_context().add_class("close-btn")
        close_btn.connect("clicked", lambda *_: self.quit())
        header.pack_start(close_btn, False, False, 0)

        # Incoming Wingman Signal Banner
        self.signal_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self.signal_box.get_style_context().add_class("alert-blue")
        self.signal_lbl = Gtk.Label(label="")
        self.signal_lbl.set_line_wrap(True)
        self.signal_lbl.set_xalign(0.5)
        self.signal_box.pack_start(self.signal_lbl, True, True, 8)
        self.signal_box.set_no_show_all(True)
        self.root_box.pack_start(self.signal_box, False, False, 4)

        # Scrollable TextView (scrollbar hidden via PolicyType.EXTERNAL; supports wheel + ctl.sh scroll)
        self.scrolled = Gtk.ScrolledWindow()
        self.scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.EXTERNAL)
        self.scrolled.set_margin_top(6)
        self.root_box.pack_start(self.scrolled, True, True, 0)

        self.text_view = Gtk.TextView()
        self.text_view.set_editable(False)
        self.text_view.set_cursor_visible(False)
        self.text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.text_view.set_left_margin(6)
        self.text_view.set_right_margin(6)
        self.text_view.get_style_context().add_class("cracker-text")
        self.text_buf = self.text_view.get_buffer()
        self.end_mark = self.text_buf.create_mark("end", self.text_buf.get_end_iter(), False)
        self.scrolled.add(self.text_view)

        # Bottom Row with Corner Resize Grip
        self.bottom_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self.bottom_row.pack_start(Gtk.Box(), True, True, 0)

        grip_eb = Gtk.EventBox()
        grip_eb.set_visible_window(False)
        grip_eb.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        grip_eb.connect("button-press-event", self._on_resize_press)
        grip_lbl = Gtk.Label(label="◢")
        grip_lbl.get_style_context().add_class("resize-grip")
        grip_eb.add(grip_lbl)
        self.bottom_row.pack_end(grip_eb, False, False, 0)
        self.root_box.pack_start(self.bottom_row, False, False, 0)

        self._refresh_text()

    def _apply_css(self) -> None:
        Gtk = self.Gtk
        Gdk = self.Gdk
        bg_alpha = f"{self.opacity:.2f}"
        css = f"""
        window.cracker-win {{
            background-color: transparent;
            background-image: none;
        }}
        .cracker-root {{
            background-color: rgba(11, 17, 32, {bg_alpha});
            border: 1px solid rgba(255, 255, 255, 0.16);
            border-radius: 14px;
            padding: 6px 10px 4px 10px;
        }}
        .cracker-root.ghost-bg {{
            background-color: rgba(11, 17, 32, 0.42);
        }}
        scrolledwindow, viewport, textview, textview text {{
            background-color: transparent;
            background-image: none;
            color: #f8fafc;
        }}
        .resize-grip {{
            color: rgba(255, 255, 255, 0.30);
            font-size: 11px;
            padding: 0 2px;
        }}
        .cracker-header {{
            padding: 2px 0 4px 0;
        }}
        .code-btn {{
            background: rgba(16, 185, 129, 0.18);
            border: 1px solid rgba(16, 185, 129, 0.55);
            border-radius: 6px;
            color: #34d399;
            font-family: monospace;
            font-weight: bold;
            font-size: 11px;
            padding: 2px 8px;
            min-height: 20px;
        }}
        .presence-scan {{
            color: #93c5fd;
            font-family: monospace;
            font-weight: bold;
            font-size: 10px;
        }}
        .presence-wait {{
            color: #fbbf24;
            font-family: monospace;
            font-weight: bold;
            font-size: 10px;
        }}
        .presence-live {{
            color: #34d399;
            font-family: monospace;
            font-weight: bold;
            font-size: 10px;
        }}
        .hdr-btn, .sig-btn, .close-btn {{
            background: rgba(255, 255, 255, 0.10);
            border: 1px solid rgba(255, 255, 255, 0.18);
            border-radius: 6px;
            color: #e2e8f0;
            font-size: 10px;
            font-weight: bold;
            padding: 2px 7px;
            min-height: 20px;
        }}
        .hdr-btn:hover, .sig-btn:hover {{
            background: rgba(255, 255, 255, 0.22);
        }}
        .mic-on {{
            background: rgba(16, 185, 129, 0.26);
            border-color: rgba(52, 211, 153, 0.8);
            color: #6ee7b7;
        }}
        .ghost-on {{
            background: rgba(245, 158, 11, 0.28);
            border-color: rgba(251, 191, 36, 0.8);
            color: #fde68a;
        }}
        .close-btn:hover {{
            background: rgba(239, 68, 68, 0.45);
        }}
        .cracker-text {{
            font-family: Sans;
            font-size: 15px;
        }}
        .alert-red {{
            background: rgba(220, 38, 38, 0.92);
            border: 1px solid rgba(248, 113, 113, 0.9);
            border-radius: 8px;
            padding: 4px 10px;
            color: #ffffff;
            font-weight: bold;
            font-size: 12px;
        }}
        .alert-amber {{
            background: rgba(217, 119, 6, 0.92);
            border: 1px solid rgba(251, 191, 36, 0.9);
            border-radius: 8px;
            padding: 4px 10px;
            color: #ffffff;
            font-weight: bold;
            font-size: 12px;
        }}
        .alert-blue {{
            background: rgba(37, 99, 235, 0.92);
            border: 1px solid rgba(96, 165, 250, 0.9);
            border-radius: 8px;
            padding: 4px 10px;
            color: #ffffff;
            font-weight: bold;
            font-size: 12px;
        }}
        """.encode("utf-8")
        provider = Gtk.CssProvider()
        provider.load_from_data(css)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(),
            provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

    def _setup_signals(self) -> None:
        try:
            signal.signal(signal.SIGUSR1, lambda *_: self.GLib.idle_add(self.toggle_ghost))
            signal.signal(signal.SIGUSR2, lambda *_: self.GLib.idle_add(self.toggle_visibility))
        except Exception:
            pass

    def _start_control_socket(self) -> None:
        """Local UNIX socket so ctl.sh / GNOME custom keyboard shortcuts work with accept_focus=False."""
        def _serve() -> None:
            try:
                if CONTROL_SOCK_PATH.exists():
                    CONTROL_SOCK_PATH.unlink()
                srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                srv.bind(str(CONTROL_SOCK_PATH))
                os.chmod(str(CONTROL_SOCK_PATH), 0o600)
                srv.listen(4)
                srv.settimeout(0.5)
            except Exception:
                return
            try:
                while not self._ctl_stop.is_set():
                    try:
                        conn, _ = srv.accept()
                    except socket.timeout:
                        continue
                    except Exception:
                        break
                    with conn:
                        raw = conn.recv(256).decode("utf-8", errors="ignore").strip()
                        if raw:
                            self.GLib.idle_add(self._handle_control_cmd, raw)
                            try:
                                conn.sendall(b"OK\n")
                            except Exception:
                                pass
            finally:
                srv.close()
                try:
                    if CONTROL_SOCK_PATH.exists():
                        CONTROL_SOCK_PATH.unlink()
                except Exception:
                    pass

        threading.Thread(target=_serve, daemon=True).start()

    def _handle_control_cmd(self, cmd: str) -> bool:
        parts = cmd.strip().lower().split()
        if not parts:
            return False
        action = parts[0]
        if action in ("hide", "toggle-hide", "visibility"):
            self.toggle_visibility()
        elif action in ("ghost", "toggle-ghost"):
            self.toggle_ghost()
        elif action in ("header", "toggle-header", "minimal"):
            self.toggle_headerless()
        elif action in ("audio", "mic", "toggle-audio"):
            self.toggle_audio()
        elif action == "scroll-up":
            self.scroll_by(-120)
        elif action == "scroll-down":
            self.scroll_by(120)
        elif action == "clear":
            self.clear_visible_text()
        elif action == "signal" and len(parts) >= 2:
            try:
                idx = int(parts[1]) - 1
                if 0 <= idx < len(self.SIGNALS_DEF):
                    _, st, sm = self.SIGNALS_DEF[idx]
                    self._send_signal(st, sm)
            except ValueError:
                pass
        elif action == "quit":
            self.quit()
        return False

    def _on_header_drag(self, _widget: Any, event: Any) -> bool:
        if event.button == 1:
            self.win.begin_move_drag(event.button, int(event.x_root), int(event.y_root), event.time)
            return True
        return False

    def _on_resize_press(self, _widget: Any, event: Any) -> bool:
        if event.button == 1:
            self.win.begin_resize_drag(
                self.Gdk.WindowEdge.SOUTH_EAST,
                event.button,
                int(event.x_root),
                int(event.y_root),
                event.time,
            )
            return True
        return False

    def _on_copy_code(self, _btn: Any) -> None:
        if not self.session_code:
            return
        cb = self.Gtk.Clipboard.get(self.Gdk.SELECTION_CLIPBOARD)
        cb.set_text(self.session_code, -1)
        self.code_btn.set_label("COPIED!")
        self.GLib.timeout_add(1500, lambda: (self.code_btn.set_label(f"CODE: {self.session_code}"), False)[1])

    def _send_signal(self, sig_type: str, message: str) -> None:
        self.core.send_runner_signal(sig_type, message)
        self.presence_lbl.set_label("SENT")
        self.GLib.timeout_add(1500, lambda: (self._update_presence_label(), False)[1])

    def toggle_audio(self) -> None:
        ctx = self.mic_btn.get_style_context()
        if self.audio.active:
            self.audio.stop()
            self.mic_btn.set_label("AUD OFF")
            ctx.remove_class("mic-on")
        else:
            if self.audio.start():
                lbl = "SYS+MIC" if self.audio_mode == "both" else ("SYS ON" if self.audio_mode == "sys" else "MIC ON")
                self.mic_btn.set_label(lbl)
                ctx.add_class("mic-on")
            else:
                self.mic_btn.set_label("NO AUD")

    def _apply_ghost_input_shape(self) -> None:
        if not self.click_through:
            self._xfixes.set_click_through(self.win.get_window(), False)
            return
        win_w, _ = self.win.get_size()
        if self.headerless:
            self._xfixes.set_click_through(self.win.get_window(), True, keep_top_height=0, win_width=0)
        else:
            hdr_h = max(38, self.header_eb.get_allocated_height() + 10)
            self._xfixes.set_click_through(self.win.get_window(), True, keep_top_height=hdr_h, win_width=max(200, win_w))

    def _on_window_configure(self, _widget: Any, _event: Any) -> bool:
        if self.click_through:
            self._apply_ghost_input_shape()
        return False

    def toggle_ghost(self) -> None:
        self.click_through = not self.click_through
        ctx = self.ghost_btn.get_style_context()
        root_ctx = self.root_box.get_style_context()
        if self.click_through:
            self.ghost_btn.set_label("Ghost ON")
            ctx.add_class("ghost-on")
            root_ctx.add_class("ghost-bg")
        else:
            self.ghost_btn.set_label("Ghost")
            ctx.remove_class("ghost-on")
            root_ctx.remove_class("ghost-bg")
        self._apply_ghost_input_shape()

    def toggle_headerless(self) -> None:
        self.headerless = not self.headerless
        if self.headerless:
            self.header_eb.hide()
            self.bottom_row.hide()
        else:
            self.header_eb.show_all()
            self.bottom_row.show_all()
        if self.click_through:
            self._apply_ghost_input_shape()

    def scroll_by(self, delta: float) -> None:
        adj = self.scrolled.get_vadjustment()
        if adj is None:
            return
        new_val = max(adj.get_lower(), min(adj.get_upper() - adj.get_page_size(), adj.get_value() + delta))
        adj.set_value(new_val)

    def clear_visible_text(self) -> None:
        self.committed_text = ""
        self.active_draft = ""
        self._refresh_text()

    def toggle_visibility(self) -> None:
        if self.is_visible:
            self.win.hide()
            self.is_visible = False
        else:
            self.win.show_all()
            if self.headerless:
                self.header_eb.hide()
                self.bottom_row.hide()
            self.win.set_keep_above(True)
            if self.click_through:
                self._apply_ghost_input_shape()
            self.is_visible = True

    def _update_presence_label(self) -> None:
        ctx = self.presence_lbl.get_style_context()
        for cls in ("presence-scan", "presence-wait", "presence-live"):
            ctx.remove_class(cls)
        if self.wingman_online:
            self.presence_lbl.set_label("LIVE")
            ctx.add_class("presence-live")
        elif self.session_code:
            self.presence_lbl.set_label("WAIT")
            ctx.add_class("presence-wait")
        else:
            self.presence_lbl.set_label("SCAN")
            ctx.add_class("presence-scan")

    def _set_status(self, status: str) -> bool:
        self.status_banner = status
        self._refresh_text()
        return False

    def _set_code(self, code: str) -> bool:
        self.session_code = code
        self.code_btn.set_label(f"CODE: {code}")
        self._update_presence_label()
        self._refresh_text()
        return False

    def _set_roster(self, online: bool) -> bool:
        was_online = self.wingman_online
        self.wingman_online = online
        self._update_presence_label()
        self._refresh_text()
        if not was_online and online and self.auto_ghost and not self.click_through:
            self.toggle_ghost()
        return False

    def _on_draft(self, text: str, is_final: bool) -> bool:
        self.active_draft = "" if (is_final or not text.strip()) else text
        self._refresh_text()
        return False

    def _on_answer(self, ans_id: str, text: str, ans_type: str) -> bool:
        if ans_id and ans_id in self.committed_ids:
            return False
        if ans_id:
            self.committed_ids.add(ans_id)
        prefix = "[CODE]:\n" if ans_type == "code" else ("[APPROACH]:\n" if ans_type == "approach" else "")
        if self.committed_text and not self.committed_text.endswith("\n"):
            self.committed_text += "\n\n"
        self.committed_text += prefix + text + "\n\n"
        self._refresh_text()
        return False

    def _on_signal_alert(self, sig_type: str, custom_msg: str) -> bool:
        clean = sig_type.replace("_", " ")
        display_txt = f"[ALERT] {clean}: {custom_msg}" if custom_msg else f"[ALERT] {clean}"
        self.signal_lbl.set_text(display_txt)

        ctx = self.signal_box.get_style_context()
        for cls in ("alert-red", "alert-amber", "alert-blue"):
            ctx.remove_class(cls)
        if sig_type in ("DONT_ANSWER", "DANGER_WRONG_TRACK"):
            ctx.add_class("alert-red")
        elif "CLARIF" in sig_type:
            ctx.add_class("alert-amber")
        else:
            ctx.add_class("alert-blue")

        self.signal_box.show_all()
        if self._signal_timer_id is not None:
            self.GLib.source_remove(self._signal_timer_id)
        self._signal_timer_id = self.GLib.timeout_add(8000, self._hide_signal_banner)
        return False

    def _on_remote_control(self, active: bool, _ctrl_name: str) -> bool:
        """Auto-enables Ghost (click-through) mode while Wingman holds remote control."""
        if active:
            if not self._auto_ghosted_by_control:
                self._ghost_before_control = self.click_through
                self._auto_ghosted_by_control = True
            if not self.click_through:
                self.toggle_ghost()
        else:
            if self._auto_ghosted_by_control:
                self._auto_ghosted_by_control = False
                if self.click_through != self._ghost_before_control:
                    self.toggle_ghost()
        return False

    def _hide_signal_banner(self) -> bool:
        self.signal_box.hide()
        self._signal_timer_id = None
        return False

    def _refresh_text(self) -> None:
        if self.committed_text or self.active_draft:
            full = self.committed_text
            if self.active_draft:
                if full and not full.endswith("\n"):
                    full += "\n\n"
                full += f"[LIVE] {self.active_draft} █"
        elif not self.session_code:
            full = self.status_banner
        elif not self.wingman_online:
            full = (
                "Overlay ready. Waiting for Wingman to connect...\n"
                "Click this Runner in Wingman Hub to start."
            )
        else:
            full = "Wingman connected! Live answers will stream here."

        self.text_buf.set_text(full)
        self.text_view.scroll_to_mark(self.end_mark, 0.0, False, 0.0, 1.0)

    def run(self) -> None:
        self.win.show_all()
        if self.auto_mic:
            self.toggle_audio()
        self.core.start()
        self.Gtk.main()

    def quit(self) -> None:
        self._ctl_stop.set()
        clear_active_session()
        self.audio.stop()
        self.core.stop()
        try:
            self.Gtk.main_quit()
        except Exception:
            pass


def run_headless_test(host: str, session_code: str, use_ssl: bool, timeout_sec: float) -> int:
    done = threading.Event()
    state: Dict[str, Any] = {"code": session_code, "events": []}

    def on_code(c: str) -> None:
        state["code"] = c
        print(f"[HeadlessTest] Registered session_code={c}")

    def on_roster(online: bool) -> None:
        state["events"].append(("roster", online))
        print(f"[HeadlessTest] Roster wingman_online={online}")

    def on_draft(text: str, is_final: bool) -> None:
        state["events"].append(("draft", text, is_final))
        print(f"[HeadlessTest] Received stream_draft: {text!r} (final={is_final})")

    def on_answer(ans_id: str, text: str, ans_type: str) -> None:
        state["events"].append(("answer", ans_id, text, ans_type))
        print(f"[HeadlessTest] Received new_answer ({ans_type}): {text!r}")
        done.set()

    def on_signal(sig_type: str, msg: str) -> None:
        state["events"].append(("signal", sig_type, msg))
        print(f"[HeadlessTest] Received signal_alert: {sig_type} ({msg})")

    core = RunnerCore(
        host=host,
        session_code=session_code,
        use_ssl=use_ssl,
        on_code=on_code,
        on_roster=on_roster,
        on_stream_draft=on_draft,
        on_new_answer=on_answer,
        on_signal_alert=on_signal,
    )
    core.start()
    done.wait(timeout=timeout_sec)
    core.stop()
    if state["code"]:
        print(f"[HeadlessTest] PASS code={state['code']} events={len(state['events'])}")
        return 0
    print("[HeadlessTest] FAIL: did not register or receive code")
    return 1


def main() -> None:
    parser = argparse.ArgumentParser(description="CRACKER Standalone Ubuntu Runner")
    parser.add_argument("--host", default="", help="Optional Wingman Hub host:port or URL")
    parser.add_argument("--runner-id", dest="session", default="", help="Optional deterministic runner ID")
    parser.add_argument("--session", dest="session", default="", help="Alias for --runner-id")
    parser.add_argument("--opacity", type=float, default=0.88, help="Overlay opacity (0.20 to 1.0)")
    parser.add_argument("--mic", action="store_true", help="Auto-start audio streaming on launch")
    parser.add_argument("--audio", choices=["both", "sys", "mic"], default="both", help="Audio source: both (system+mic), sys (output monitor), or mic")
    parser.add_argument("--auto-ghost", action="store_true", help="Automatically enable click-through when Wingman connects")
    parser.add_argument("--quiet", action="store_true", help="Suppress stdout logs")
    parser.add_argument("--no-cache", action="store_true", help="Do not read/write runtime host cache")
    parser.add_argument("--ssl", action="store_true", default=True, help="Use HTTPS/WSS connection (default)")
    parser.add_argument("--no-ssl", action="store_true", help="Disable HTTPS/WSS")
    parser.add_argument("--headless-test", action="store_true", help="Run headless protocol smoke test without GUI")
    parser.add_argument("--timeout", type=float, default=5.0, help="Timeout seconds for --headless-test")
    args = parser.parse_args()

    parsed_host = ""
    use_ssl = not args.no_ssl
    if args.host:
        parsed_host, ssl_hint = parse_host_arg(args.host)
        if ssl_hint is not None:
            use_ssl = ssl_hint

    if args.headless_test:
        sys.exit(run_headless_test(parsed_host, args.session, use_ssl, args.timeout))

    app = UbuntuStealthOverlay(
        host=parsed_host,
        session_code=args.session,
        opacity=args.opacity,
        use_ssl=use_ssl,
        auto_mic=args.mic,
        audio_mode=args.audio,
        auto_ghost=args.auto_ghost,
        no_cache=args.no_cache,
        quiet=args.quiet,
    )
    app.run()


if __name__ == "__main__":
    main()
