#!/usr/bin/env python3
"""
CRACKER Ubuntu Wayland XDG Desktop Portal + PipeWire Engine
- Solves the dark/blank screen bug on Ubuntu GNOME Wayland (where X11/mss grabs black frames).
- Opens a unified org.freedesktop.portal.RemoteDesktop + ScreenCast session with persist_mode=2
  and caches the restore_token (~/.config/cracker/portal_token.json) so GNOME remembers approval.
- Streams real-time RGB frames via GStreamer pipewiresrc -> appsink (zero extra pip deps).
- Injects compositor-native Wayland mouse, scroll, and keyboard events without root or /dev/uinput.
"""

import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

PORTAL_BUS_NAME = "org.freedesktop.portal.Desktop"
PORTAL_OBJ_PATH = "/org/freedesktop/portal/desktop"
REMOTE_DESKTOP_IFACE = "org.freedesktop.portal.RemoteDesktop"
SCREENCAST_IFACE = "org.freedesktop.portal.ScreenCast"
REQUEST_IFACE = "org.freedesktop.portal.Request"
SESSION_IFACE = "org.freedesktop.portal.Session"

TOKEN_PATH = Path.home() / ".config" / "cracker" / "portal_token.json"

# Linux input-event-codes.h button codes for RemoteDesktop.NotifyPointerButton
BTN_CODES = {
    "left": 0x110,    # BTN_LEFT
    "right": 0x111,   # BTN_RIGHT
    "middle": 0x112,  # BTN_MIDDLE
}


def is_wayland_session() -> bool:
    return (
        os.environ.get("XDG_SESSION_TYPE", "").strip().lower() == "wayland"
        or bool(os.environ.get("WAYLAND_DISPLAY", "").strip())
    )


def _load_restore_token() -> str:
    try:
        if TOKEN_PATH.exists():
            data = json.loads(TOKEN_PATH.read_text(encoding="utf-8"))
            return str(data.get("restore_token", "")).strip()
    except Exception:
        pass
    return ""


def _save_restore_token(token: str) -> None:
    if not token:
        return
    try:
        TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
        TOKEN_PATH.write_text(json.dumps({"restore_token": token}), encoding="utf-8")
        os.chmod(str(TOKEN_PATH), 0o600)
    except Exception:
        pass


class WaylandPortalSession:
    """
    Manages a persistent XDG Desktop Portal RemoteDesktop + ScreenCast session on Wayland,
    providing both live PipeWire RGB frames and compositor-native input injection.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._bus: Any = None
        self._GLib: Any = None
        self._Gio: Any = None
        self._Gst: Any = None
        self._session_handle: str = ""
        self._node_id: int = 0
        self._pw_fd: int = -1
        self._logical_width: int = 0
        self._logical_height: int = 0
        self._stream_width: int = 1920
        self._stream_height: int = 1080
        self._can_input: bool = False
        self._ready: bool = False
        self._last_error: str = ""

        # GStreamer pipeline state
        self._pipeline: Any = None
        self._appsink: Any = None
        self._capturing: bool = False
        self._first_frame_logged: bool = False
        self._latest_frame: Optional[Tuple[bytes, int, int]] = None
        self._cached_frame: Optional[Tuple[bytes, int, int]] = None
        self._frame_event = threading.Event()
        self._frame_lock = threading.Lock()

        # Dedicated GLib MainLoop for D-Bus signal reception
        self._mainloop: Any = None
        self._mainloop_thread: Optional[threading.Thread] = None

    @property
    def ready(self) -> bool:
        return self._ready and self._node_id > 0 and self._pw_fd >= 0

    @property
    def can_input(self) -> bool:
        return self._ready and self._can_input and bool(self._session_handle)

    @property
    def stream_size(self) -> Tuple[int, int]:
        return self._stream_width, self._stream_height

    @property
    def last_error(self) -> str:
        return self._last_error

    def _init_gi(self) -> bool:
        if self._bus is not None:
            return True
        try:
            import gi  # type: ignore

            gi.require_version("Gio", "2.0")
            gi.require_version("GLib", "2.0")
            gi.require_version("Gst", "1.0")
            from gi.repository import Gio, GLib, Gst  # type: ignore

            Gst.init(None)
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            self._Gio = Gio
            self._GLib = GLib
            self._Gst = Gst
            self._bus = bus

            # Background GLib loop so D-Bus Request.Response signals fire reliably
            self._mainloop = GLib.MainLoop()
            self._mainloop_thread = threading.Thread(target=self._mainloop.run, daemon=True)
            self._mainloop_thread.start()
            return True
        except Exception as e:
            self._last_error = f"GI/GStreamer/DBus init failed: {e}"
            return False

    def _call_portal_request(
        self,
        iface: str,
        method: str,
        params_variant: Any,
        token: str,
        timeout_s: float = 60.0,
    ) -> Tuple[int, Dict[str, Any]]:
        """Calls a portal method returning a Request object path and waits for Response(u, a{sv})."""
        GLib = self._GLib
        Gio = self._Gio

        sender = self._bus.get_unique_name().lstrip(":").replace(".", "_")
        expected_path = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"

        done_ev = threading.Event()
        result_holder: Dict[str, Any] = {"code": 2, "results": {}}

        def _on_response(_conn, _sender_name, _obj_path, _iface_name, _sig_name, parameters):
            try:
                code, results = parameters.unpack()
                result_holder["code"] = int(code)
                result_holder["results"] = dict(results) if results else {}
            except Exception:
                pass
            done_ev.set()

        sub_id = self._bus.signal_subscribe(
            PORTAL_BUS_NAME,
            REQUEST_IFACE,
            "Response",
            expected_path,
            None,
            Gio.DBusSignalFlags.NO_MATCH_RULE,
            _on_response,
        )
        try:
            self._bus.call_sync(
                PORTAL_BUS_NAME,
                PORTAL_OBJ_PATH,
                iface,
                method,
                params_variant,
                None,
                Gio.DBusCallFlags.NONE,
                10000,
                None,
            )
            if not done_ev.wait(timeout=timeout_s):
                return 2, {}
            return result_holder["code"], result_holder["results"]
        except Exception as e:
            self._last_error = f"{iface}.{method} failed: {e}"
            print(f"[WaylandPortal] {self._last_error}", flush=True)
            return 2, {"_error": str(e)}
        finally:
            try:
                self._bus.signal_unsubscribe(sub_id)
            except Exception:
                pass

    def ensure_session(self, enable_remote_desktop: bool = True, timeout_s: float = 45.0) -> bool:
        """
        Ensures an active Wayland ScreenCast (+ RemoteDesktop) portal session and PipeWire FD.
        Safe to call multiple times; reuses existing session once established.
        """
        with self._lock:
            if self.ready:
                return True
            if not self._init_gi():
                return False

            GLib = self._GLib
            Gio = self._Gio
            restore_token = _load_restore_token()

            # 1. CreateSession (RemoteDesktop if requested, else ScreenCast)
            primary_iface = REMOTE_DESKTOP_IFACE if enable_remote_desktop else SCREENCAST_IFACE
            req_tok = f"cracker_req_{uuid.uuid4().hex[:10]}"
            sess_tok = f"cracker_sess_{uuid.uuid4().hex[:10]}"
            opts = {
                "handle_token": GLib.Variant("s", req_tok),
                "session_handle_token": GLib.Variant("s", sess_tok),
            }
            code, res = self._call_portal_request(
                primary_iface,
                "CreateSession",
                GLib.Variant("(a{sv})", (opts,)),
                req_tok,
                timeout_s=10.0,
            )
            if code != 0 or "session_handle" not in res:
                if enable_remote_desktop:
                    # Fallback to ScreenCast-only if RemoteDesktop portal is unavailable
                    return self._ensure_screencast_only(restore_token, timeout_s)
                self._last_error = f"CreateSession failed (code={code})"
                return False

            session_handle = str(res["session_handle"])
            self._session_handle = session_handle

            # 2. SelectDevices (Keyboard + Pointer) on RemoteDesktop
            if enable_remote_desktop:
                dev_tok = f"cracker_dev_{uuid.uuid4().hex[:10]}"
                dev_opts: Dict[str, Any] = {
                    "handle_token": GLib.Variant("s", dev_tok),
                    "types": GLib.Variant("u", 3),        # 1=Keyboard | 2=Pointer
                    "persist_mode": GLib.Variant("u", 2), # Persist until explicitly revoked (portal v2)
                }
                if restore_token:
                    dev_opts["restore_token"] = GLib.Variant("s", restore_token)
                dcode, _ = self._call_portal_request(
                    REMOTE_DESKTOP_IFACE,
                    "SelectDevices",
                    GLib.Variant("(oa{sv})", (session_handle, dev_opts)),
                    dev_tok,
                    timeout_s=10.0,
                )
                if dcode != 0:
                    # Fallback for xdg-desktop-portal v1 where RemoteDesktop.SelectDevices has no persist_mode
                    dev_tok2 = f"cracker_dev_{uuid.uuid4().hex[:10]}"
                    dev_opts2: Dict[str, Any] = {
                        "handle_token": GLib.Variant("s", dev_tok2),
                        "types": GLib.Variant("u", 3),
                    }
                    dcode, _ = self._call_portal_request(
                        REMOTE_DESKTOP_IFACE,
                        "SelectDevices",
                        GLib.Variant("(oa{sv})", (session_handle, dev_opts2)),
                        dev_tok2,
                        timeout_s=10.0,
                    )
                self._can_input = (dcode == 0)

            # 3. SelectSources (Monitor screen capture)
            # IMPORTANT: XDG Desktop Portal forbids persist_mode/restore_token on ScreenCast.SelectSources
            # when combined with a RemoteDesktop session!
            src_tok = f"cracker_src_{uuid.uuid4().hex[:10]}"
            src_opts: Dict[str, Any] = {
                "handle_token": GLib.Variant("s", src_tok),
                "types": GLib.Variant("u", 1),        # 1=Monitor
                "multiple": GLib.Variant("b", False),
                "cursor_mode": GLib.Variant("u", 2),  # 2=Embedded cursor
            }
            if not enable_remote_desktop:
                src_opts["persist_mode"] = GLib.Variant("u", 2)
                if restore_token:
                    src_opts["restore_token"] = GLib.Variant("s", restore_token)
            scode, _ = self._call_portal_request(
                SCREENCAST_IFACE,
                "SelectSources",
                GLib.Variant("(oa{sv})", (session_handle, src_opts)),
                src_tok,
                timeout_s=10.0,
            )
            if scode != 0:
                self._last_error = f"SelectSources failed (code={scode})"
                return False

            # 4. Start session (prompts GNOME dialog once if no valid restore_token)
            start_tok = f"cracker_start_{uuid.uuid4().hex[:10]}"
            start_opts = {"handle_token": GLib.Variant("s", start_tok)}
            st_code, st_res = self._call_portal_request(
                primary_iface,
                "Start",
                GLib.Variant("(osa{sv})", (session_handle, "", start_opts)),
                start_tok,
                timeout_s=timeout_s,
            )
            if st_code != 0:
                self._last_error = f"Portal Start denied or cancelled (code={st_code})"
                return False

            new_token = str(st_res.get("restore_token", "")).strip()
            if new_token:
                _save_restore_token(new_token)

            if enable_remote_desktop:
                granted_devices = int(st_res.get("devices", 0) or 0)
                self._can_input = bool(granted_devices & 3)

            streams = st_res.get("streams") or []
            if not streams:
                self._last_error = "Portal returned no PipeWire streams"
                return False

            node_id, stream_props = streams[0]
            self._node_id = int(node_id)
            if isinstance(stream_props, dict) and "size" in stream_props:
                sz = stream_props["size"]
                if isinstance(sz, (tuple, list)) and len(sz) == 2:
                    self._logical_width = max(64, int(sz[0]))
                    self._logical_height = max(64, int(sz[1]))
                    self._stream_width = self._logical_width
                    self._stream_height = self._logical_height

            # 5. OpenPipeWireRemote -> duplicate Unix FD so GC of fd_list cannot close it!
            try:
                res_var, fd_list = self._bus.call_with_unix_fd_list_sync(
                    PORTAL_BUS_NAME,
                    PORTAL_OBJ_PATH,
                    SCREENCAST_IFACE,
                    "OpenPipeWireRemote",
                    GLib.Variant("(oa{sv})", (session_handle, {})),
                    GLib.VariantType("(h)"),
                    Gio.DBusCallFlags.NONE,
                    10000,
                    None,
                    None,
                )
                fd_idx = int(res_var.unpack()[0])
                raw_fd = int(fd_list.get(fd_idx))
                self._pw_fd = os.dup(raw_fd)
            except Exception as e:
                self._last_error = f"OpenPipeWireRemote failed: {e}"
                print(f"[WaylandPortal] {self._last_error}", flush=True)
                return False

            self._ready = True
            self._last_error = ""
            print(
                f"[WaylandPortal] Session ready! node_id={self._node_id} size={self._logical_width}x{self._logical_height} can_input={self._can_input}",
                flush=True,
            )
            return True

    def _ensure_screencast_only(self, restore_token: str, timeout_s: float) -> bool:
        self._can_input = False
        return self.ensure_session(enable_remote_desktop=False, timeout_s=timeout_s)

    # ------------------------------------------------------------------
    # GStreamer PipeWire Frame Pipeline
    # ------------------------------------------------------------------
    def _build_pipeline(self, use_gl: bool = False) -> bool:
        Gst = self._Gst
        dup_fd = os.dup(self._pw_fd)
        if use_gl:
            pipe_desc = (
                f"pipewiresrc fd={dup_fd} path={self._node_id} do-timestamp=true keepalive-time=1000 ! "
                f"glupload ! glcolorconvert ! gldownload ! video/x-raw,format=BGRx ! "
                f"appsink name=sink emit-signals=true max-buffers=1 drop=true sync=false"
            )
        else:
            pipe_desc = (
                f"pipewiresrc fd={dup_fd} path={self._node_id} do-timestamp=true keepalive-time=1000 ! "
                f"video/x-raw ! videoconvert ! video/x-raw,format=BGRx ! "
                f"appsink name=sink emit-signals=true max-buffers=1 drop=true sync=false"
            )
        try:
            print(f"[WaylandPortal] Launching GStreamer pipeline (gl={use_gl}, node={self._node_id}, fd={dup_fd})...", flush=True)
            pipeline = Gst.parse_launch(pipe_desc)
            sink = pipeline.get_by_name("sink")
            sink.connect("new-sample", self._on_new_sample)

            bus = pipeline.get_bus()
            bus.add_signal_watch()

            def _on_bus_err(_bus, msg):
                err, dbg = msg.parse_error()
                print(f"[WaylandPortal] GStreamer ERROR (gl={use_gl}): {err} | {dbg}", flush=True)
                if not use_gl and self._pipeline is pipeline:
                    try:
                        pipeline.set_state(Gst.State.NULL)
                    except Exception:
                        pass
                    self._pipeline = None
                    self._appsink = None
                    self._build_pipeline(use_gl=True)

            def _on_bus_warn(_bus, msg):
                warn, dbg = msg.parse_warning()
                print(f"[WaylandPortal] GStreamer WARN: {warn} | {dbg}", flush=True)

            bus.connect("message::error", _on_bus_err)
            bus.connect("message::warning", _on_bus_warn)

            ret = pipeline.set_state(Gst.State.PLAYING)
            if ret == Gst.StateChangeReturn.FAILURE:
                print(f"[WaylandPortal] Pipeline set_state(PLAYING) FAILED (gl={use_gl})", flush=True)
                pipeline.set_state(Gst.State.NULL)
                return False

            self._pipeline = pipeline
            self._appsink = sink
            return True
        except Exception as e:
            self._last_error = f"GStreamer pipeline failed: {e}"
            print(f"[WaylandPortal] {self._last_error}", flush=True)
            try:
                os.close(dup_fd)
            except Exception:
                pass
            return False

    def start_capture_pipeline(self) -> bool:
        if not self.ready:
            return False
        self._capturing = True
        with self._frame_lock:
            if self._cached_frame is not None and self._latest_frame is None:
                self._latest_frame = self._cached_frame
                self._frame_event.set()
        if self._pipeline is not None:
            return True
        if self._build_pipeline(use_gl=False):
            return True
        return self._build_pipeline(use_gl=True)

    def pause_capture_pipeline(self) -> None:
        # Never put pipewiresrc into PAUSED (breaks PipeWire portal streams);
        # simply drop incoming callbacks at 0% copy overhead while keeping stream warm!
        self._capturing = False

    def _on_new_sample(self, sink: Any) -> Any:
        Gst = self._Gst
        sample = sink.emit("pull-sample")
        if sample is None:
            return Gst.FlowReturn.OK
        if not self._capturing:
            return Gst.FlowReturn.OK
        caps = sample.get_caps()
        buf = sample.get_buffer()
        if not caps or not buf:
            return Gst.FlowReturn.OK
        struct = caps.get_structure(0)
        ok_w, w = struct.get_int("width")
        ok_h, h = struct.get_int("height")
        if not ok_w or not ok_h or w <= 0 or h <= 0:
            return Gst.FlowReturn.OK
        mapped, map_info = buf.map(Gst.MapFlags.READ)
        if not mapped:
            return Gst.FlowReturn.OK
        try:
            raw = bytes(map_info.data)
        finally:
            buf.unmap(map_info)

        self._stream_width = w
        self._stream_height = h
        if not self._first_frame_logged:
            self._first_frame_logged = True
            print(f"[WaylandPortal] First live frame received: {w}x{h} ({len(raw)} bytes)", flush=True)
        with self._frame_lock:
            self._latest_frame = (raw, w, h)
            self._cached_frame = (raw, w, h)
        self._frame_event.set()
        return Gst.FlowReturn.OK

    def pull_frame(self, timeout_s: float = 0.1) -> Optional[Tuple[bytes, int, int]]:
        """Returns latest (rgb_bytes, width, height) or None if no new frame arrived."""
        if not self._frame_event.wait(timeout=timeout_s):
            return None
        self._frame_event.clear()
        with self._frame_lock:
            frame = self._latest_frame
            self._latest_frame = None
        return frame

    # ------------------------------------------------------------------
    # Wayland RemoteDesktop Compositor Input Injection
    # ------------------------------------------------------------------
    def _call_rd(self, method: str, variant: Any) -> None:
        if not self.can_input or not self._bus:
            return
        try:
            self._bus.call(
                PORTAL_BUS_NAME,
                PORTAL_OBJ_PATH,
                REMOTE_DESKTOP_IFACE,
                method,
                variant,
                None,
                self._Gio.DBusCallFlags.NONE,
                1000,
                None,
                None,
            )
        except Exception:
            pass

    def move_pointer_abs(self, nx: float, ny: float) -> None:
        if not self.can_input:
            return
        w = self._logical_width if self._logical_width > 0 else self._stream_width
        h = self._logical_height if self._logical_height > 0 else self._stream_height
        x = max(0.0, min(1.0, float(nx))) * float(max(1, w))
        y = max(0.0, min(1.0, float(ny))) * float(max(1, h))
        self._call_rd(
            "NotifyPointerMotionAbsolute",
            self._GLib.Variant("(oa{sv}udd)", (self._session_handle, {}, self._node_id, x, y)),
        )

    def mouse_button(self, button_name: str, is_down: bool) -> None:
        if not self.can_input:
            return
        code = BTN_CODES.get(button_name.lower(), BTN_CODES["left"])
        self._call_rd(
            "NotifyPointerButton",
            self._GLib.Variant("(oa{sv}iu)", (self._session_handle, {}, code, 1 if is_down else 0)),
        )

    def scroll(self, steps_x: int, steps_y: int) -> None:
        if not self.can_input:
            return
        if steps_y != 0:
            self._call_rd(
                "NotifyPointerAxisDiscrete",
                self._GLib.Variant("(oa{sv}ui)", (self._session_handle, {}, 0, int(steps_y))),
            )
        if steps_x != 0:
            self._call_rd(
                "NotifyPointerAxisDiscrete",
                self._GLib.Variant("(oa{sv}ui)", (self._session_handle, {}, 1, int(steps_x))),
            )

    def key_keysym(self, keysym: int, is_down: bool) -> None:
        if not self.can_input or not keysym:
            return
        self._call_rd(
            "NotifyKeyboardKeysym",
            self._GLib.Variant("(oa{sv}iu)", (self._session_handle, {}, int(keysym), 1 if is_down else 0)),
        )

    def close(self) -> None:
        with self._lock:
            self._ready = False
            if self._pipeline is not None and self._Gst is not None:
                try:
                    self._pipeline.set_state(self._Gst.State.NULL)
                except Exception:
                    pass
                self._pipeline = None
                self._appsink = None
            if self._pw_fd >= 0:
                try:
                    os.close(self._pw_fd)
                except Exception:
                    pass
                self._pw_fd = -1
            if self._session_handle and self._bus is not None:
                try:
                    self._bus.call_sync(
                        PORTAL_BUS_NAME,
                        self._session_handle,
                        SESSION_IFACE,
                        "Close",
                        None,
                        None,
                        self._Gio.DBusCallFlags.NONE,
                        1000,
                        None,
                    )
                except Exception:
                    pass
                self._session_handle = ""
            if self._mainloop is not None:
                try:
                    self._mainloop.quit()
                except Exception:
                    pass
                self._mainloop = None
