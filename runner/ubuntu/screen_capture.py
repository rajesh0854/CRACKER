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
CODEC_TILE_BATCH = 4
FLAG_KEYFRAME = 0x01
FLAG_CURSOR_INCLUDED = 0x02

TILE_SIZE = 128

PRESETS: Dict[str, Dict[str, Any]] = {
    "smooth": {"max_width": 1280, "fallback_max_width": 1280, "fps": 25, "quality": 66, "bitrate": "2000k", "grayscale": False},
    "bw": {"max_width": 1366, "fallback_max_width": 1366, "fps": 25, "quality": 62, "bitrate": "950k", "grayscale": True},
    "crisp": {"max_width": 1920, "fallback_max_width": 1440, "fps": 20, "quality": 80, "bitrate": "3000k", "grayscale": False},
    "low_bw": {"max_width": 1366, "fallback_max_width": 1366, "fps": 25, "quality": 62, "bitrate": "950k", "grayscale": True},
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
        wayland_portal: Any = None,
    ):
        self.on_frame = on_frame
        self.on_stats = on_stats or (lambda _s: None)
        self.wayland_portal = wayland_portal
        self.displays: List[Dict[str, Any]] = enumerate_displays()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._ffmpeg_proc: Optional[subprocess.Popen] = None
        self._running = False
        self._seq = 0
        self._codec = "jpeg"
        self._preset = "smooth"
        self._display_idx = 0
        self._roi: Optional[Dict[str, float]] = None
        self._show_cursor: bool = True
        self._force_keyframe_event = threading.Event()
        self._activity_wake_event = threading.Event()
        self._lock = threading.Lock()

    @property
    def active(self) -> bool:
        return self._running

    @property
    def active_roi(self) -> Optional[Dict[str, float]]:
        return self._roi

    def set_show_cursor(self, show: bool) -> None:
        self._show_cursor = bool(show)

    def _effective_capture_rect(self) -> Tuple[int, int, int, int]:
        """Returns (origin_x, origin_y, width, height) accounting for active ROI if set."""
        disp = self.current_display
        ox, oy = int(disp["origin_x"]), int(disp["origin_y"])
        w, h = int(disp["width"]), int(disp["height"])
        if not self._roi:
            return ox, oy, w, h
        rx = ox + int(round(self._roi["nx"] * w))
        ry = oy + int(round(self._roi["ny"] * h))
        rw = max(64, (int(round(self._roi["nw"] * w)) // 2) * 2)
        rh = max(64, (int(round(self._roi["nh"] * h)) // 2) * 2)
        rw = min(rw, (ox + w) - rx)
        rh = min(rh, (oy + h) - ry)
        return rx, ry, max(64, (rw // 2) * 2), max(64, (rh // 2) * 2)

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

    def start(
        self,
        codec: str = "jpeg",
        preset: str = "smooth",
        display_idx: int = 0,
        roi: Optional[Dict[str, float]] = None,
    ) -> None:
        with self._lock:
            use_wayland = (
                self.wayland_portal is not None
                and (
                    os.environ.get("XDG_SESSION_TYPE", "").strip().lower() == "wayland"
                    or bool(os.environ.get("WAYLAND_DISPLAY", "").strip())
                    or not os.environ.get("DISPLAY")
                )
            )
            # If Wayland portal loop is already running, just update preset/ROI in-place
            if use_wayland and self._running and self._thread is not None and self._thread.is_alive():
                self._codec = codec.lower() if codec else "jpeg"
                self._preset = preset if preset in PRESETS else "smooth"
                self._roi = roi
                self._force_keyframe_event.set()
                self._activity_wake_event.set()
                return

            self.stop_locked()
            self.displays = enumerate_displays()
            self._codec = codec.lower() if codec else "jpeg"
            self._preset = preset if preset in PRESETS else "smooth"
            self._display_idx = max(0, min(len(self.displays) - 1, int(display_idx)))
            self._roi = roi
            self._stop_event.clear()
            self._force_keyframe_event.clear()
            self._running = True

            if use_wayland:
                target = self._run_wayland_portal_loop
            elif self._codec == "h264" and "h264" in self.supported_codecs() and not PRESETS[self._preset].get("grayscale"):
                target = self._run_h264_loop
            else:
                target = self._run_image_loop
            self._thread = threading.Thread(target=target, daemon=True)
            self._thread.start()

    def reconfigure(
        self,
        codec: Optional[str] = None,
        preset: Optional[str] = None,
        display_idx: Optional[int] = None,
        roi: Any = "__UNSET__",
    ) -> None:
        next_codec = (codec or self._codec).lower()
        next_preset = preset if (preset and preset in PRESETS) else self._preset
        next_disp = self._display_idx if display_idx is None else display_idx
        next_roi = self._roi if roi == "__UNSET__" else roi

        # Hot-swap preset / ROI in-place for image/portal loops (0ms freeze!)
        is_image_or_portal = self._running and self._ffmpeg_proc is None
        needs_h264_switch = (
            (next_codec == "h264" and not PRESETS[next_preset].get("grayscale"))
            != (self._codec == "h264" and not PRESETS[self._preset].get("grayscale"))
        )
        if is_image_or_portal and not needs_h264_switch and next_disp == self._display_idx:
            self._codec = next_codec
            self._preset = next_preset
            self._roi = next_roi
            self._force_keyframe_event.set()
            self._activity_wake_event.set()
            return

        if self._running:
            self.start(codec=next_codec, preset=next_preset, display_idx=next_disp, roi=next_roi)
        else:
            self._codec = next_codec
            self._preset = next_preset
            self._display_idx = next_disp
            self._roi = next_roi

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
        ox, oy, src_w, src_h = self._effective_capture_rect()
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
            "-x264-params", "aud=1",
            "-flush_packets", "1",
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
    # Shared High-Speed Frame Encoder (Merged Dirty Rects + True B&W Grayscale)
    # ------------------------------------------------------------------
    def _encode_and_emit_frame(
        self,
        img: Any,
        prev_tile_hashes: Dict[Tuple[int, int], int],
        prev_dims: Tuple[int, int],
        prev_gray: bool,
        cursor_drawn: bool,
        stat_state: Dict[str, Any],
    ) -> Tuple[Dict[Tuple[int, int], int], Tuple[int, int], bool]:
        from PIL import Image  # type: ignore

        cfg = PRESETS.get(self._preset, PRESETS["smooth"])
        max_w = int(cfg.get("fallback_max_width", cfg["max_width"]))
        quality = int(cfg["quality"])
        grayscale = bool(cfg.get("grayscale", False))

        # Apply ROI crop if running from full-frame source (e.g. Wayland PipeWire)
        w, h = img.size
        if grayscale:
            img = img.convert("L")

        if w > max_w and not self._roi:
            new_h = max(2, int(round(h * (max_w / w))))
            resample = Image.NEAREST if self._preset in ("smooth", "bw", "low_bw") else Image.BILINEAR
            img = img.resize((max_w, new_h), resample)
            w, h = img.size

        force_full = self._force_keyframe_event.is_set() or (w, h) != prev_dims or grayscale != prev_gray
        self._force_keyframe_event.clear()
        self._activity_wake_event.clear()

        raw_bytes = img.tobytes()
        bpp = 1 if grayscale else 3
        row_stride = w * bpp
        dirty_tiles: List[Tuple[int, int, int, int]] = []
        new_hashes: Dict[Tuple[int, int], int] = {}
        total_tiles = 0

        for ty in range(0, h, TILE_SIZE):
            th = min(TILE_SIZE, h - ty)
            for tx in range(0, w, TILE_SIZE):
                tw = min(TILE_SIZE, w - tx)
                total_tiles += 1
                txb = tx * bpp
                twb = tw * bpp
                chunks = [raw_bytes[r * row_stride + txb : r * row_stride + txb + twb] for r in range(ty, ty + th, 6)]
                thash = hash(b"".join(chunks))
                key = (tx, ty)
                new_hashes[key] = thash
                if force_full or prev_tile_hashes.get(key) != thash:
                    dirty_tiles.append((tx, ty, tw, th))

        if not force_full and not dirty_tiles:
            return prev_tile_hashes, prev_dims, prev_gray

        self._seq += 1
        ts_ms = int(time.time() * 1000) & 0xFFFFFFFF

        # Use fast libjpeg-turbo JPEG (4-6x faster than multi-tile WebP in Python)
        if force_full or len(dirty_tiles) >= max(1, int(total_tiles * 0.40)):
            out_buf = io.BytesIO()
            img.save(out_buf, format="JPEG", quality=quality, optimize=False)
            flags = FLAG_KEYFRAME | (FLAG_CURSOR_INCLUDED if cursor_drawn else 0)
            pkt = pack_frame(CODEC_JPEG, flags, self._display_idx, w, h, self._seq, ts_ms, out_buf.getvalue())
        else:
            # Merge dirty tiles into a single tight bounding box (1 fast JPEG encode + 1 createImageBitmap!)
            min_x = min(t[0] for t in dirty_tiles)
            min_y = min(t[1] for t in dirty_tiles)
            max_x = max(t[0] + t[2] for t in dirty_tiles)
            max_y = max(t[1] + t[3] for t in dirty_tiles)
            bw = max_x - min_x
            bh = max_y - min_y
            crop = img.crop((min_x, min_y, max_x, max_y))
            tbuf = io.BytesIO()
            crop.save(tbuf, format="JPEG", quality=quality, optimize=False)
            tdata = tbuf.getvalue()
            batch = bytearray()
            batch.extend(struct.pack("<HBB", 1, CODEC_JPEG, 0))
            batch.extend(struct.pack("<HHHHI", min_x, min_y, bw, bh, len(tdata)))
            batch.extend(tdata)
            flags = FLAG_CURSOR_INCLUDED if cursor_drawn else 0
            pkt = pack_frame(CODEC_TILE_BATCH, flags, self._display_idx, w, h, self._seq, ts_ms, bytes(batch))

        self.on_frame(pkt)
        if self._seq == 1:
            print(f"[ScreenCapture] First frame sent: {w}x{h}, {len(pkt)} bytes, preset={self._preset}", flush=True)

        now = time.time()
        stat_state["frames"] += 1
        stat_state["bytes"] += len(pkt)
        if now - stat_state["t0"] >= 2.0:
            dt = now - stat_state["t0"]
            codec_tag = "bw-jpeg" if grayscale else "jpeg-delta"
            self.on_stats({
                "fps": round(stat_state["frames"] / dt, 1),
                "bitrate_kbps": int((stat_state["bytes"] * 8) / (dt * 1000)),
                "codec": codec_tag,
                "width": w,
                "height": h,
            })
            stat_state["frames"] = 0
            stat_state["bytes"] = 0
            stat_state["t0"] = now

        return new_hashes, (w, h), grayscale

    # ------------------------------------------------------------------
    # Engine 2A: Native Ubuntu Wayland Capture (XDG Portal + PipeWire)
    # ------------------------------------------------------------------
    def _run_wayland_portal_loop(self) -> None:
        try:
            from PIL import Image  # type: ignore
        except Exception:
            self._running = False
            return

        portal = self.wayland_portal
        if portal is None or not portal.ensure_session(enable_remote_desktop=True):
            # Fallback to X11 image loop if portal unavailable
            if os.environ.get("DISPLAY"):
                self._run_image_loop()
            else:
                self._running = False
            return

        if not portal.start_capture_pipeline():
            self._running = False
            return

        prev_tile_hashes: Dict[Tuple[int, int], int] = {}
        prev_dims: Tuple[int, int] = (0, 0)
        prev_gray: bool = False
        stat_state: Dict[str, Any] = {"frames": 0, "bytes": 0, "t0": time.time()}

        try:
            while not self._stop_event.is_set():
                t_loop = time.time()
                cfg = PRESETS.get(self._preset, PRESETS["smooth"])
                frame_interval = 1.0 / max(1, int(cfg["fps"]))

                sample = portal.pull_frame(timeout_s=min(0.15, frame_interval))
                if sample is None:
                    continue
                raw_bytes, w, h = sample
                stride = max(w * 4, len(raw_bytes) // max(1, h))
                img = Image.frombuffer("RGB", (w, h), raw_bytes, "raw", "BGRX", stride, 1)
                if self._roi:
                    rx = max(0, int(round(self._roi["nx"] * w)))
                    ry = max(0, int(round(self._roi["ny"] * h)))
                    rw = max(64, min(w - rx, int(round(self._roi["nw"] * w))))
                    rh = max(64, min(h - ry, int(round(self._roi["nh"] * h))))
                    img = img.crop((rx, ry, rx + rw, ry + rh))

                prev_tile_hashes, prev_dims, prev_gray = self._encode_and_emit_frame(
                    img, prev_tile_hashes, prev_dims, prev_gray, True, stat_state
                )

                elapsed = time.time() - t_loop
                sleep_s = frame_interval - elapsed
                if sleep_s > 0.001:
                    self._activity_wake_event.wait(timeout=sleep_s)
                    self._activity_wake_event.clear()
        finally:
            portal.pause_capture_pipeline()
            self._running = False

    # ------------------------------------------------------------------
    # Engine 2B: Fast X11 Dirty-Rect Capture via mss + Pillow (with Black-Frame Auto-Failover)
    # ------------------------------------------------------------------
    def _run_image_loop(self) -> None:
        try:
            import mss  # type: ignore
            from PIL import Image  # type: ignore
        except Exception:
            self._running = False
            return

        cursor_reader = _XFixesCursorOverlay()
        prev_tile_hashes: Dict[Tuple[int, int], int] = {}
        prev_dims: Tuple[int, int] = (0, 0)
        prev_gray: bool = False
        stat_state: Dict[str, Any] = {"frames": 0, "bytes": 0, "t0": time.time()}
        black_frames = 0

        try:
            with mss.mss() as sct:
                while not self._stop_event.is_set():
                    t_loop = time.time()
                    cfg = PRESETS.get(self._preset, PRESETS["smooth"])
                    frame_interval = 1.0 / max(1, int(cfg["fps"]))

                    ox, oy, src_w, src_h = self._effective_capture_rect()
                    mon = {"left": ox, "top": oy, "width": src_w, "height": src_h}
                    raw = sct.grab(mon)
                    # Zero-copy BGRX -> RGB unpack (5x faster than raw.rgb)
                    img = Image.frombuffer("RGB", raw.size, raw.bgra, "raw", "BGRX", 0, 1)

                    # Detect XWayland all-black root capture and fail over to Wayland Portal automatically
                    if black_frames < 3 and self.wayland_portal is not None:
                        extrema = img.getextrema()
                        if all(lo == 0 and hi == 0 for lo, hi in extrema):
                            black_frames += 1
                            if black_frames >= 3:
                                cursor_reader.close()
                                self._run_wayland_portal_loop()
                                return
                        else:
                            black_frames = 3

                    cursor_drawn = False
                    if self._show_cursor:
                        cur_pos = cursor_reader.get_pos()
                        if cur_pos is not None:
                            rel_x = cur_pos[0] - ox
                            rel_y = cur_pos[1] - oy
                            if 0 <= rel_x < img.width and 0 <= rel_y < img.height:
                                _draw_cursor_on_image(img, rel_x, rel_y)
                                cursor_drawn = True

                    prev_tile_hashes, prev_dims, prev_gray = self._encode_and_emit_frame(
                        img, prev_tile_hashes, prev_dims, prev_gray, cursor_drawn, stat_state
                    )

                    elapsed = time.time() - t_loop
                    sleep_s = frame_interval - elapsed
                    if sleep_s > 0.001:
                        self._activity_wake_event.wait(timeout=sleep_s)
                        self._activity_wake_event.clear()
        except Exception:
            if self.wayland_portal is not None and not self._stop_event.is_set():
                cursor_reader.close()
                self._run_wayland_portal_loop()
                return
        finally:
            cursor_reader.close()
            self._running = False
