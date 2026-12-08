#!/usr/bin/env python3
"""
CRACKER Ubuntu Dual-Engine Stealth Screen Capture
- Multi-monitor enumeration via mss / xrandr / X11 Display fallback.
- Engine 1 (Primary for Secure Contexts): Zero-latency FFmpeg H.264 Annex-B pipe
  (x11grab with cursor + libx264 -preset ultrafast -tune zerolatency -bf 0).
- Engine 2 (Universal Fallback / Plain HTTP LAN): High-speed mss + Pillow WebP/JPEG
  with XFixes hardware cursor compositing and idle frame-diff skipping.
- Supports dynamic presets: crisp (1920p, 24fps), smooth (1280p, 30fps), low_bw (1280p, 12fps).
- Packs frames with CRACKER's 16-byte binary header (magic=0x53 'S').
"""

import ctypes
import io
import os
import re
import shutil
import struct
import subprocess
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

SCREEN_MAGIC = 0x53  # 'S'
CODEC_H264 = 1
CODEC_JPEG = 2
CODEC_WEBP = 3
FLAG_KEYFRAME = 0x01
FLAG_CURSOR_INCLUDED = 0x02

PRESETS: Dict[str, Dict[str, Any]] = {
    "crisp": {"max_width": 1920, "fps": 24, "quality": 82, "bitrate": "3500k"},
    "smooth": {"max_width": 1280, "fps": 30, "quality": 74, "bitrate": "2500k"},
    "low_bw": {"max_width": 1280, "fps": 12, "quality": 60, "bitrate": "900k"},
}


def pack_frame(
    codec: int,
    flags: int,
    display_idx: int,
    width: int,
    height: int,
    seq: int,
    ts_ms: int,
    payload: bytes,
) -> bytes:
    header = struct.pack(
        "<BBBBHHII",
        SCREEN_MAGIC,
        codec & 0xFF,
        flags & 0xFF,
        display_idx & 0xFF,
        width & 0xFFFF,
        height & 0xFFFF,
        seq & 0xFFFFFFFF,
        ts_ms & 0xFFFFFFFF,
    )
    return header + payload


def enumerate_displays() -> List[Dict[str, Any]]:
    """Enumerates connected monitors with logical origin & size."""
    displays: List[Dict[str, Any]] = []

    # 1. Try mss first (fast & accurate)
    try:
        import mss  # type: ignore

        with mss.mss() as sct:
            mons = sct.monitors
            # mons[0] is virtual all-monitors bounding box; mons[1..] are individual monitors
            individual = mons[1:] if len(mons) > 1 else mons
            for idx, m in enumerate(individual):
                displays.append({
                    "id": idx,
                    "name": f"Display {idx + 1}",
                    "width": int(m["width"]),
                    "height": int(m["height"]),
                    "logical_width": int(m["width"]),
                    "logical_height": int(m["height"]),
                    "scale": 1.0,
                    "origin_x": int(m["left"]),
                    "origin_y": int(m["top"]),
                    "primary": idx == 0,
                })
            if displays:
                return displays
    except Exception:
        pass

    # 2. Try xrandr
    if shutil.which("xrandr") and os.environ.get("DISPLAY"):
        try:
            out = subprocess.check_output(["xrandr", "--query"], timeout=2.0, stderr=subprocess.DEVNULL).decode("utf-8", errors="ignore")
            pattern = re.compile(r"^(\S+)\s+connected\s+(primary\s+)?(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", re.MULTILINE)
            for idx, match in enumerate(pattern.finditer(out)):
                name, primary, w, h, ox, oy = match.groups()
                displays.append({
                    "id": idx,
                    "name": name,
                    "width": int(w),
                    "height": int(h),
                    "logical_width": int(w),
                    "logical_height": int(h),
                    "scale": 1.0,
                    "origin_x": int(ox),
                    "origin_y": int(oy),
                    "primary": bool(primary) or idx == 0,
                })
            if displays:
                return displays
        except Exception:
            pass

    # 3. Fallback default
    return [{
        "id": 0,
        "name": "Primary Display",
        "width": 1920,
        "height": 1080,
        "logical_width": 1920,
        "logical_height": 1080,
        "scale": 1.0,
        "origin_x": 0,
        "origin_y": 0,
        "primary": True,
    }]


class _XFixesCursorOverlay:
    """Optional X11 hardware cursor position reader to composite cursor onto mss captures."""

    def __init__(self) -> None:
        self._x11 = None
        self._dpy = None
        if not os.environ.get("DISPLAY"):
            return
        try:
            x11 = ctypes.CDLL("libX11.so.6")
            x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
            x11.XOpenDisplay.restype = ctypes.c_void_p
            x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
            x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
            x11.XDefaultRootWindow.restype = ctypes.c_ulong
            x11.XQueryPointer.argtypes = [
                ctypes.c_void_p, ctypes.c_ulong,
                ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
                ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
                ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
                ctypes.POINTER(ctypes.c_uint),
            ]
            x11.XQueryPointer.restype = ctypes.c_int
            dpy = x11.XOpenDisplay(None)
            if dpy:
                self._x11 = x11
                self._dpy = dpy
        except Exception:
            self._x11 = None
            self._dpy = None

    def get_pos(self) -> Optional[Tuple[int, int]]:
        if not self._dpy:
            return None
        try:
            root = self._x11.XDefaultRootWindow(self._dpy)
            rr, cr = ctypes.c_ulong(), ctypes.c_ulong()
            rx, ry, wx, wy = ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
            mask = ctypes.c_uint()
            if self._x11.XQueryPointer(
                self._dpy, root,
                ctypes.byref(rr), ctypes.byref(cr),
                ctypes.byref(rx), ctypes.byref(ry),
                ctypes.byref(wx), ctypes.byref(wy),
                ctypes.byref(mask),
            ):
                return int(rx.value), int(ry.value)
        except Exception:
            pass
        return None

    def close(self) -> None:
        if self._dpy and self._x11:
            try:
                self._x11.XCloseDisplay(self._dpy)
            except Exception:
                pass
            self._dpy = None


def _draw_cursor_on_image(img: Any, cx: int, cy: int) -> None:
    """Draws a crisp high-contrast arrow cursor at (cx, cy) on a PIL Image."""
    try:
        from PIL import ImageDraw  # type: ignore

        draw = ImageDraw.Draw(img)
        pts = [
            (cx, cy),
            (cx, cy + 16),
            (cx + 4, cy + 12),
            (cx + 8, cy + 18),
            (cx + 10, cy + 17),
            (cx + 6, cy + 11),
            (cx + 12, cy + 11),
        ]
        draw.polygon(pts, fill=(255, 255, 255), outline=(15, 23, 42))
    except Exception:
        pass


class UbuntuScreenCapture:
    """
    Captures the selected display and streams packed binary frames via `on_frame(bytes)`.
    Supports live codec / preset / display reconfiguration and Armed Standby stop/start.
    """

    def __init__(
        self,
        on_frame: Callable[[bytes], None],
        on_stats: Optional[Callable[[Dict[str, Any]], None]] = None,
    ):
        self.on_frame = on_frame
        self.on_stats = on_stats or (lambda _s: None)
        self.displays: List[Dict[str, Any]] = enumerate_displays()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._ffmpeg_proc: Optional[subprocess.Popen] = None
        self._running = False
        self._seq = 0
        self._codec = "webp"
        self._preset = "crisp"
        self._display_idx = 0
        self._force_keyframe_event = threading.Event()
        self._activity_wake_event = threading.Event()
        self._lock = threading.Lock()

    @property
    def active(self) -> bool:
        return self._running

    @property
    def current_display(self) -> Dict[str, Any]:
        if not self.displays:
            self.displays = enumerate_displays()
        idx = max(0, min(len(self.displays) - 1, self._display_idx))
        return self.displays[idx]

    def supported_codecs(self) -> List[str]:
        codecs: List[str] = []
        if shutil.which("ffmpeg") and os.environ.get("DISPLAY") and os.environ.get("XDG_SESSION_TYPE", "").lower() != "wayland":
            codecs.append("h264")
        try:
            from PIL import features  # type: ignore

            if features.check("webp"):
                codecs.append("webp")
        except Exception:
            pass
        codecs.append("jpeg")
        return codecs

    def notify_input_activity(self) -> None:
        """Wakes idle frame-skipper immediately on Wingman mouse/keyboard input."""
        self._activity_wake_event.set()

    def request_keyframe(self) -> None:
        self._force_keyframe_event.set()

    def start(self, codec: str = "webp", preset: str = "crisp", display_idx: int = 0) -> None:
        with self._lock:
            self.stop_locked()
            self.displays = enumerate_displays()
            self._codec = codec.lower() if codec else "jpeg"
            self._preset = preset if preset in PRESETS else "crisp"
            self._display_idx = max(0, min(len(self.displays) - 1, int(display_idx)))
            self._stop_event.clear()
            self._force_keyframe_event.clear()
            self._running = True

            target = self._run_h264_loop if (self._codec == "h264" and "h264" in self.supported_codecs()) else self._run_image_loop
            self._thread = threading.Thread(target=target, daemon=True)
            self._thread.start()

    def reconfigure(self, codec: Optional[str] = None, preset: Optional[str] = None, display_idx: Optional[int] = None) -> None:
        next_codec = codec or self._codec
        next_preset = preset or self._preset
        next_disp = self._display_idx if display_idx is None else display_idx
        if self._running:
            self.start(codec=next_codec, preset=next_preset, display_idx=next_disp)
        else:
            self._codec = next_codec
            self._preset = next_preset
            self._display_idx = next_disp

    def stop(self) -> None:
        with self._lock:
            self.stop_locked()

    def stop_locked(self) -> None:
        self._running = False
        self._stop_event.set()
        self._activity_wake_event.set()
        if self._ffmpeg_proc is not None:
            try:
                self._ffmpeg_proc.terminate()
                self._ffmpeg_proc.wait(timeout=1.0)
            except Exception:
                try:
                    self._ffmpeg_proc.kill()
                except Exception:
                    pass
            self._ffmpeg_proc = None
        if self._thread is not None and self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout=1.5)
        self._thread = None

    # ------------------------------------------------------------------
    # Engine 1: Zero-Latency H.264 Annex-B via FFmpeg x11grab
    # ------------------------------------------------------------------
    def _run_h264_loop(self) -> None:
        cfg = PRESETS[self._preset]
        disp = self.current_display
        src_w, src_h = int(disp["width"]), int(disp["height"])
        ox, oy = int(disp["origin_x"]), int(disp["origin_y"])
        max_w = int(cfg["max_width"])
        fps = int(cfg["fps"])
        bitrate = str(cfg["bitrate"])

        if src_w > max_w:
            out_w = (max_w // 2) * 2
            out_h = (int(round(src_h * (out_w / src_w))) // 2) * 2
        else:
            out_w = (src_w // 2) * 2
            out_h = (src_h // 2) * 2

        display_env = os.environ.get("DISPLAY", ":0")
        vf = f"scale={out_w}:{out_h}:flags=lanczos"

        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel", "error",
            "-f", "x11grab",
            "-framerate", str(fps),
            "-draw_mouse", "1",
            "-video_size", f"{src_w}x{src_h}",
            "-i", f"{display_env}+{ox},{oy}",
            "-vf", vf,
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-tune", "zerolatency",
            "-profile:v", "baseline",
            "-pix_fmt", "yuv420p",
            "-bf", "0",
            "-g", str(fps * 2),
            "-keyint_min", str(fps),
            "-b:v", bitrate,
            "-maxrate", bitrate,
            "-bufsize", bitrate,
            "-f", "h264",
            "pipe:1",
        ]

        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
            self._ffmpeg_proc = proc
        except Exception:
            self._run_image_loop()
            return

        buf = bytearray()
        sps_nal = b""
        pps_nal = b""
        stat_frames = 0
        stat_bytes = 0
        stat_t0 = time.time()
        start_code = b"\x00\x00\x00\x01"

        try:
            while not self._stop_event.is_set() and proc.poll() is None and proc.stdout:
                chunk = proc.stdout.read(32768)
                if not chunk:
                    break
                buf.extend(chunk)

                # Extract complete Annex-B NAL units
                while True:
                    first = buf.find(start_code)
                    if first < 0:
                        break
                    second = buf.find(start_code, first + 4)
                    if second < 0:
                        break
                    nal = bytes(buf[first:second])
                    del buf[:second]
                    if len(nal) < 5:
                        continue
                    nal_type = nal[4] & 0x1F
                    if nal_type == 7:
                        sps_nal = nal
                        continue
                    if nal_type == 8:
                        pps_nal = nal
                        continue
                    if nal_type in (1, 5):
                        is_idr = (nal_type == 5)
                        au = (sps_nal + pps_nal + nal) if (is_idr and sps_nal and pps_nal) else nal
                        self._seq += 1
                        ts_ms = int(time.time() * 1000) & 0xFFFFFFFF
                        flags = FLAG_CURSOR_INCLUDED | (FLAG_KEYFRAME if is_idr else 0)
                        pkt = pack_frame(CODEC_H264, flags, self._display_idx, out_w, out_h, self._seq, ts_ms, au)
                        self.on_frame(pkt)
                        stat_frames += 1
                        stat_bytes += len(pkt)

                now = time.time()
                if now - stat_t0 >= 2.0:
                    dt = now - stat_t0
                    self.on_stats({
                        "fps": round(stat_frames / dt, 1),
                        "bitrate_kbps": int((stat_bytes * 8) / (dt * 1000)),
                        "codec": "h264",
                        "width": out_w,
                        "height": out_h,
                    })
                    stat_frames = 0
                    stat_bytes = 0
                    stat_t0 = now
        finally:
            if proc.poll() is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
            if not self._stop_event.is_set():
                # Fallback gracefully if ffmpeg exited unexpectedly
                self._run_image_loop()

    # ------------------------------------------------------------------
    # Engine 2: Universal Adaptive WebP / JPEG via mss + Pillow
    # ------------------------------------------------------------------
    def _run_image_loop(self) -> None:
        try:
            import mss  # type: ignore
            from PIL import Image  # type: ignore
        except Exception:
            self._running = False
            return

        cfg = PRESETS[self._preset]
        max_w = int(cfg["max_width"])
        target_fps = int(cfg["fps"])
        quality = int(cfg["quality"])
        frame_interval = 1.0 / max(1, target_fps)

        use_webp = (self._codec == "webp")
        codec_id = CODEC_WEBP if use_webp else CODEC_JPEG
        pil_format = "WEBP" if use_webp else "JPEG"

        cursor_reader = _XFixesCursorOverlay()
        prev_sample: Optional[bytes] = None
        prev_cursor: Optional[Tuple[int, int]] = None
        last_sent_ts = 0.0
        stat_frames = 0
        stat_bytes = 0
        stat_t0 = time.time()

        try:
            with mss.mss() as sct:
                while not self._stop_event.is_set():
                    t_loop = time.time()
                    disp = self.current_display
                    mon = {
                        "left": int(disp["origin_x"]),
                        "top": int(disp["origin_y"]),
                        "width": int(disp["width"]),
                        "height": int(disp["height"]),
                    }
                    raw = sct.grab(mon)
                    raw_bytes = raw.rgb

                    # Fast O(1) strided pixel sample for idle screen detection (~600 samples)
                    step = max(1, len(raw_bytes) // 1800)
                    sample = raw_bytes[::step]
                    cur_pos = cursor_reader.get_pos()

                    force_send = (
                        self._force_keyframe_event.is_set()
                        or self._activity_wake_event.is_set()
                        or (t_loop - last_sent_ts) >= 1.0
                    )
                    if not force_send and sample == prev_sample and cur_pos == prev_cursor:
                        self._activity_wake_event.wait(timeout=frame_interval)
                        self._activity_wake_event.clear()
                        continue

                    self._force_keyframe_event.clear()
                    self._activity_wake_event.clear()
                    prev_sample = sample
                    prev_cursor = cur_pos

                    img = Image.frombytes("RGB", raw.size, raw_bytes)
                    w, h = img.size

                    # Composite cursor onto captured image so Wingman sees real cursor feedback
                    cursor_drawn = False
                    if cur_pos is not None:
                        rel_x = cur_pos[0] - mon["left"]
                        rel_y = cur_pos[1] - mon["top"]
                        if 0 <= rel_x < w and 0 <= rel_y < h:
                            _draw_cursor_on_image(img, rel_x, rel_y)
                            cursor_drawn = True

                    if w > max_w:
                        new_h = max(2, int(round(h * (max_w / w))))
                        img = img.resize((max_w, new_h), Image.BILINEAR)
                        w, h = img.size

                    out_buf = io.BytesIO()
                    if use_webp:
                        img.save(out_buf, format=pil_format, quality=quality, method=0)
                    else:
                        img.save(out_buf, format=pil_format, quality=quality, optimize=False)
                    payload = out_buf.getvalue()

                    self._seq += 1
                    ts_ms = int(time.time() * 1000) & 0xFFFFFFFF
                    flags = FLAG_KEYFRAME | (FLAG_CURSOR_INCLUDED if cursor_drawn else 0)
                    pkt = pack_frame(codec_id, flags, self._display_idx, w, h, self._seq, ts_ms, payload)
                    self.on_frame(pkt)

                    last_sent_ts = time.time()
                    stat_frames += 1
                    stat_bytes += len(pkt)

                    if last_sent_ts - stat_t0 >= 2.0:
                        dt = last_sent_ts - stat_t0
                        self.on_stats({
                            "fps": round(stat_frames / dt, 1),
                            "bitrate_kbps": int((stat_bytes * 8) / (dt * 1000)),
                            "codec": "webp" if use_webp else "jpeg",
                            "width": w,
                            "height": h,
                        })
                        stat_frames = 0
                        stat_bytes = 0
                        stat_t0 = last_sent_ts

                    elapsed = time.time() - t_loop
                    sleep_s = frame_interval - elapsed
                    if sleep_s > 0.001:
                        self._activity_wake_event.wait(timeout=sleep_s)
                        self._activity_wake_event.clear()
        finally:
            cursor_reader.close()
            self._running = False
