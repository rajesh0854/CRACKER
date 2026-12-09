#!/usr/bin/env python3
"""
CRACKER Ubuntu Remote Input Injector
- Hardware-grade X11 mouse/keyboard/scroll injection via ctypes (libX11 + libXtst)
  with zero pip dependencies and sub-millisecond latency.
- Automatic /dev/uinput (evdev) fallback for Wayland sessions.
- Complete DOM KeyboardEvent.code -> X11 KeySym & Linux evdev keycode mapping.
- Smart cross-OS shortcut translation (macOS Cmd <-> Linux Ctrl when desired).
- Stuck-key watchdog (tracks all pressed keys/buttons and releases on blur/disconnect).
- Local-input priority detector (yields briefly if Runner physically moves mouse).
- Clipboard sync (xclip / xsel / wl-copy) + Ghost-Type realistic keystroke injector.
"""

import ctypes
import os
import random
import shutil
import subprocess
import threading
import time
from typing import Any, Callable, Dict, Optional, Set, Tuple

# X11 KeySym constants (standard <X11/keysymdef.h>)
DOM_CODE_TO_X11_KEYSYM: Dict[str, int] = {
    # Letters (lowercase keysyms; Shift modifier produces uppercase)
    **{f"Key{chr(c)}": c + 32 for c in range(ord("A"), ord("Z") + 1)},
    # Top-row digits
    **{f"Digit{d}": ord(str(d)) for d in range(10)},
    # Numpad
    **{f"Numpad{d}": 0xFFB0 + d for d in range(10)},
    "NumpadEnter": 0xFF8D,
    "NumpadAdd": 0xFFAB,
    "NumpadSubtract": 0xFFAD,
    "NumpadMultiply": 0xFFAA,
    "NumpadDivide": 0xFFAF,
    "NumpadDecimal": 0xFFAE,
    # Function keys
    **{f"F{n}": 0xFFBD + n for n in range(1, 13)},
    # Navigation & editing
    "Backspace": 0xFF08,
    "Tab": 0xFF09,
    "Enter": 0xFF0D,
    "Escape": 0xFF1B,
    "Space": 0x0020,
    "Delete": 0xFFFF,
    "Insert": 0xFF63,
    "Home": 0xFF50,
    "End": 0xFF57,
    "PageUp": 0xFF55,
    "PageDown": 0xFF56,
    "ArrowLeft": 0xFF51,
    "ArrowUp": 0xFF52,
    "ArrowRight": 0xFF53,
    "ArrowDown": 0xFF54,
    "PrintScreen": 0xFF61,
    "Pause": 0xFF13,
    "CapsLock": 0xFFE5,
    # Modifiers
    "ShiftLeft": 0xFFE1,
    "ShiftRight": 0xFFE2,
    "ControlLeft": 0xFFE3,
    "ControlRight": 0xFFE4,
    "AltLeft": 0xFFE9,
    "AltRight": 0xFFEA,
    "MetaLeft": 0xFFEB,
    "MetaRight": 0xFFEC,
    # Punctuation / OEM keys (US layout base keysyms)
    "Minus": 0x002D,
    "Equal": 0x003D,
    "BracketLeft": 0x005B,
    "BracketRight": 0x005D,
    "Backslash": 0x005C,
    "Semicolon": 0x003B,
    "Quote": 0x0027,
    "Backquote": 0x0060,
    "Comma": 0x002C,
    "Period": 0x002E,
    "Slash": 0x002F,
}

# Printable ASCII -> (X11 KeySym, needs_shift) for Ghost-Type direct typing
SHIFTED_ASCII: Dict[str, str] = {
    "!": "1", "@": "2", "#": "3", "$": "4", "%": "5",
    "^": "6", "&": "7", "*": "8", "(": "9", ")": "0",
    "_": "-", "+": "=", "{": "[", "}": "]", "|": "\\",
    ":": ";", '"': "'", "~": "`", "<": ",", ">": ".", "?": "/",
}

SMART_SHORTCUT_KEYS: Set[str] = {
    "KeyC", "KeyV", "KeyX", "KeyA", "KeyZ", "KeyY",
    "KeyS", "KeyF", "KeyW", "KeyT", "KeyL", "KeyR",
    "KeyP", "KeyN", "KeyO", "KeyK", "Slash",
}


class _X11Backend:
    """Zero-dependency ctypes wrapper around libX11 + libXtst."""

    def __init__(self) -> None:
        self._x11 = None
        self._xtst = None
        self._dpy = None
        self._lock = threading.Lock()
        self._init_libs()

    def _init_libs(self) -> None:
        display_candidates = []
        env_disp = os.environ.get("DISPLAY", "").strip()
        if env_disp:
            display_candidates.append(env_disp.encode("utf-8"))
        else:
            # Probe local X11 sockets if DISPLAY was not exported
            try:
                for entry in sorted(os.listdir("/tmp/.X11-unix")):
                    if entry.startswith("X") and entry[1:].isdigit():
                        display_candidates.append(f":{entry[1:]}".encode("utf-8"))
            except Exception:
                pass
        if not display_candidates:
            return
        try:
            x11 = ctypes.CDLL("libX11.so.6")
            xtst = ctypes.CDLL("libXtst.so.6")

            x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
            x11.XOpenDisplay.restype = ctypes.c_void_p
            x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
            x11.XFlush.argtypes = [ctypes.c_void_p]
            x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
            x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
            x11.XKeysymToKeycode.restype = ctypes.c_uint
            x11.XStringToKeysym.argtypes = [ctypes.c_char_p]
            x11.XStringToKeysym.restype = ctypes.c_ulong
            x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
            x11.XDefaultRootWindow.restype = ctypes.c_ulong
            x11.XQueryPointer.argtypes = [
                ctypes.c_void_p,
                ctypes.c_ulong,
                ctypes.POINTER(ctypes.c_ulong),
                ctypes.POINTER(ctypes.c_ulong),
                ctypes.POINTER(ctypes.c_int),
                ctypes.POINTER(ctypes.c_int),
                ctypes.POINTER(ctypes.c_int),
                ctypes.POINTER(ctypes.c_int),
                ctypes.POINTER(ctypes.c_uint),
            ]
            x11.XQueryPointer.restype = ctypes.c_int

            xtst.XTestFakeMotionEvent.argtypes = [
                ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong
            ]
            xtst.XTestFakeButtonEvent.argtypes = [
                ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong
            ]
            xtst.XTestFakeKeyEvent.argtypes = [
                ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong
            ]

            dpy = None
            for cand in display_candidates:
                dpy = x11.XOpenDisplay(cand)
                if dpy:
                    break
            if not dpy:
                return

            self._x11 = x11
            self._xtst = xtst
            self._dpy = dpy
        except Exception:
            self._x11 = None
            self._xtst = None
            self._dpy = None

    @property
    def available(self) -> bool:
        return self._dpy is not None

    def close(self) -> None:
        with self._lock:
            if self._dpy and self._x11:
                try:
                    self._x11.XCloseDisplay(self._dpy)
                except Exception:
                    pass
                self._dpy = None

    def get_pointer_pos(self) -> Optional[Tuple[int, int]]:
        if not self._dpy:
            return None
        with self._lock:
            try:
                root = self._x11.XDefaultRootWindow(self._dpy)
                root_ret = ctypes.c_ulong()
                child_ret = ctypes.c_ulong()
                rx = ctypes.c_int()
                ry = ctypes.c_int()
                wx = ctypes.c_int()
                wy = ctypes.c_int()
                mask = ctypes.c_uint()
                ok = self._x11.XQueryPointer(
                    self._dpy, root,
                    ctypes.byref(root_ret), ctypes.byref(child_ret),
                    ctypes.byref(rx), ctypes.byref(ry),
                    ctypes.byref(wx), ctypes.byref(wy),
                    ctypes.byref(mask),
                )
                if ok:
                    return int(rx.value), int(ry.value)
            except Exception:
                pass
        return None

    def move_mouse(self, x: int, y: int) -> None:
        if not self._dpy:
            return
        with self._lock:
            self._xtst.XTestFakeMotionEvent(self._dpy, -1, int(x), int(y), 0)
            self._x11.XFlush(self._dpy)

    def mouse_button(self, button_num: int, is_down: bool) -> None:
        if not self._dpy:
            return
        with self._lock:
            self._xtst.XTestFakeButtonEvent(self._dpy, int(button_num), 1 if is_down else 0, 0)
            self._x11.XFlush(self._dpy)

    def keysym_to_keycode(self, keysym: int) -> int:
        if not self._dpy or not keysym:
            return 0
        with self._lock:
            return int(self._x11.XKeysymToKeycode(self._dpy, int(keysym)))

    def key_event(self, keycode: int, is_down: bool) -> None:
        if not self._dpy or not keycode:
            return
        with self._lock:
            self._xtst.XTestFakeKeyEvent(self._dpy, int(keycode), 1 if is_down else 0, 0)
            self._x11.XFlush(self._dpy)

    def string_to_keysym(self, name: str) -> int:
        if not self._dpy:
            return 0
        with self._lock:
            return int(self._x11.XStringToKeysym(name.encode("utf-8")))


class _UInputBackend:
    """Optional Linux /dev/uinput backend via evdev for pure Wayland sessions."""

    def __init__(self) -> None:
        self._ui = None
        self._ecodes = None
        self._lock = threading.Lock()
        try:
            import evdev  # type: ignore
            from evdev import UInput, ecodes, AbsInfo  # type: ignore

            caps = {
                ecodes.EV_KEY: list(range(1, 249)) + [
                    ecodes.BTN_LEFT, ecodes.BTN_RIGHT, ecodes.BTN_MIDDLE,
                ],
                ecodes.EV_ABS: [
                    (ecodes.ABS_X, AbsInfo(value=0, min=0, max=65535, fuzz=0, flat=0, resolution=0)),
                    (ecodes.ABS_Y, AbsInfo(value=0, min=0, max=65535, fuzz=0, flat=0, resolution=0)),
                ],
                ecodes.EV_REL: [ecodes.REL_WHEEL, ecodes.REL_HWHEEL],
            }
            self._ui = UInput(caps, name="SystemHIDVirtualInput")
            self._ecodes = ecodes
        except Exception:
            self._ui = None
            self._ecodes = None

    @property
    def available(self) -> bool:
        return self._ui is not None

    def close(self) -> None:
        with self._lock:
            if self._ui is not None:
                try:
                    self._ui.close()
                except Exception:
                    pass
                self._ui = None

    def move_abs_normalized(self, nx: float, ny: float) -> None:
        if not self._ui or not self._ecodes:
            return
        ax = max(0, min(65535, int(nx * 65535)))
        ay = max(0, min(65535, int(ny * 65535)))
        with self._lock:
            self._ui.write(self._ecodes.EV_ABS, self._ecodes.ABS_X, ax)
            self._ui.write(self._ecodes.EV_ABS, self._ecodes.ABS_Y, ay)
            self._ui.syn()

    def mouse_button(self, button_name: str, is_down: bool) -> None:
        if not self._ui or not self._ecodes:
            return
        btn_map = {
            "left": self._ecodes.BTN_LEFT,
            "right": self._ecodes.BTN_RIGHT,
            "middle": self._ecodes.BTN_MIDDLE,
        }
        code = btn_map.get(button_name, self._ecodes.BTN_LEFT)
        with self._lock:
            self._ui.write(self._ecodes.EV_KEY, code, 1 if is_down else 0)
            self._ui.syn()

    def scroll(self, dx: int, dy: int) -> None:
        if not self._ui or not self._ecodes:
            return
        with self._lock:
            if dy:
                self._ui.write(self._ecodes.EV_REL, self._ecodes.REL_WHEEL, dy)
            if dx:
                self._ui.write(self._ecodes.EV_REL, self._ecodes.REL_HWHEEL, dx)
            self._ui.syn()

    def dom_code_to_evdev(self, dom_code: str) -> Optional[int]:
        if not self._ecodes:
            return None
        ec = self._ecodes
        if dom_code.startswith("Key") and len(dom_code) == 4:
            return getattr(ec, f"KEY_{dom_code[3]}", None)
        if dom_code.startswith("Digit") and len(dom_code) == 6:
            return getattr(ec, f"KEY_{dom_code[5]}", None)
        if dom_code.startswith("F") and dom_code[1:].isdigit():
            return getattr(ec, f"KEY_{dom_code}", None)
        mapping = {
            "Backspace": ec.KEY_BACKSPACE,
            "Tab": ec.KEY_TAB,
            "Enter": ec.KEY_ENTER,
            "Escape": ec.KEY_ESC,
            "Space": ec.KEY_SPACE,
            "Delete": ec.KEY_DELETE,
            "Insert": ec.KEY_INSERT,
            "Home": ec.KEY_HOME,
            "End": ec.KEY_END,
            "PageUp": ec.KEY_PAGEUP,
            "PageDown": ec.KEY_PAGEDOWN,
            "ArrowLeft": ec.KEY_LEFT,
            "ArrowUp": ec.KEY_UP,
            "ArrowRight": ec.KEY_RIGHT,
            "ArrowDown": ec.KEY_DOWN,
            "ShiftLeft": ec.KEY_LEFTSHIFT,
            "ShiftRight": ec.KEY_RIGHTSHIFT,
            "ControlLeft": ec.KEY_LEFTCTRL,
            "ControlRight": ec.KEY_RIGHTCTRL,
            "AltLeft": ec.KEY_LEFTALT,
            "AltRight": ec.KEY_RIGHTALT,
            "MetaLeft": ec.KEY_LEFTMETA,
            "MetaRight": ec.KEY_RIGHTMETA,
            "Minus": ec.KEY_MINUS,
            "Equal": ec.KEY_EQUAL,
            "BracketLeft": ec.KEY_LEFTBRACE,
            "BracketRight": ec.KEY_RIGHTBRACE,
            "Backslash": ec.KEY_BACKSLASH,
            "Semicolon": ec.KEY_SEMICOLON,
            "Quote": ec.KEY_APOSTROPHE,
            "Backquote": ec.KEY_GRAVE,
            "Comma": ec.KEY_COMMA,
            "Period": ec.KEY_DOT,
            "Slash": ec.KEY_SLASH,
            "CapsLock": ec.KEY_CAPSLOCK,
        }
        return mapping.get(dom_code)

    def key_event(self, ev_code: int, is_down: bool) -> None:
        if not self._ui or not self._ecodes:
            return
        with self._lock:
            self._ui.write(self._ecodes.EV_KEY, ev_code, 1 if is_down else 0)
            self._ui.syn()


class UbuntuInputInjector:
    """Unified, safe, low-latency remote input injector for Ubuntu (X11 + Wayland)."""

    def __init__(
        self,
        local_priority: bool = True,
        on_local_yield: Optional[Callable[[bool], None]] = None,
        wayland_portal: Any = None,
    ):
        session_type = os.environ.get("XDG_SESSION_TYPE", "").lower()
        self._portal = wayland_portal
        self._x11 = _X11Backend()
        self._uinput: Optional[_UInputBackend] = None
        if session_type == "wayland" or not self._x11.available:
            ui = _UInputBackend()
            if ui.available:
                self._uinput = ui

        self.local_priority = local_priority
        self.on_local_yield = on_local_yield or (lambda _active: None)
        self._pressed_x11_keys: Set[int] = set()
        self._pressed_x11_buttons: Set[int] = set()
        self._pressed_uinput_keys: Set[int] = set()
        self._pressed_uinput_buttons: Set[str] = set()
        self._pressed_portal_keys: Set[int] = set()
        self._pressed_portal_buttons: Set[str] = set()

        self._last_injected_pos: Optional[Tuple[int, int]] = None
        self._last_injected_ts: float = 0.0
        self._yield_until: float = 0.0
        self._yield_active: bool = False

        self._ghost_type_cancel = threading.Event()
        self._ghost_type_thread: Optional[threading.Thread] = None

    @property
    def backend_name(self) -> str:
        if self._portal is not None and self._portal.can_input:
            return "portal"
        if self._x11.available and os.environ.get("XDG_SESSION_TYPE", "").lower() != "wayland":
            return "xtest"
        if self._uinput and self._uinput.available:
            return "uinput"
        if self._x11.available:
            return "xtest"
        if self._portal is not None and os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
            return "portal_pending"
        return "none"

    @property
    def available(self) -> bool:
        return self.backend_name != "none"

    @property
    def unavailable_reason(self) -> str:
        if self.available:
            return ""
        if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
            return "Ubuntu Wayland requires Xorg session or /dev/uinput access (sudo usermod -aG input $USER) for remote control"
        return "X11 display / libXtst not reachable on Runner machine"

    def close(self) -> None:
        self.cancel_ghost_type()
        self.release_all()
        self._x11.close()
        if self._uinput:
            self._uinput.close()

    def _check_local_priority(self) -> bool:
        """Returns True if local Runner mouse movement should briefly take priority (never during active remote sweep)."""
        if not self.local_priority or not self._x11.available or self.backend_name == "portal":
            return False
        now = time.time()
        if now < self._yield_until:
            return True
        if self._yield_active:
            self._yield_active = False
            self.on_local_yield(False)

        # Only check for local physical mouse takeover when remote input has paused >180ms
        dt = now - self._last_injected_ts
        if self._last_injected_pos and 0.18 < dt < 2.0:
            cur = self._x11.get_pointer_pos()
            if cur is not None:
                dx = abs(cur[0] - self._last_injected_pos[0])
                dy = abs(cur[1] - self._last_injected_pos[1])
                if dx > 60 or dy > 60:
                    self._yield_until = now + 0.35
                    self._yield_active = True
                    self._last_injected_pos = None
                    self.on_local_yield(True)
                    return True
        return False

    def _map_coords(
        self,
        nx: float,
        ny: float,
        display: Dict[str, Any],
        roi: Optional[Dict[str, float]] = None,
    ) -> Tuple[int, int]:
        nx = max(0.0, min(1.0, float(nx)))
        ny = max(0.0, min(1.0, float(ny)))
        if roi:
            nx = float(roi.get("nx", 0.0)) + nx * float(roi.get("nw", 1.0))
            ny = float(roi.get("ny", 0.0)) + ny * float(roi.get("nh", 1.0))
        ox = int(display.get("origin_x", 0))
        oy = int(display.get("origin_y", 0))
        w = max(1, int(display.get("logical_width") or display.get("width") or 1920))
        h = max(1, int(display.get("logical_height") or display.get("height") or 1080))
        return ox + int(round(nx * (w - 1))), oy + int(round(ny * (h - 1)))

    def handle_input(
        self,
        msg: Dict[str, Any],
        display: Dict[str, Any],
        roi: Optional[Dict[str, float]] = None,
    ) -> None:
        if not self.available:
            return

        kind = str(msg.get("kind", ""))

        if kind == "mouse_move":
            if self._check_local_priority():
                return
            nx = float(msg.get("nx", 0.0))
            ny = float(msg.get("ny", 0.0))
            if self.backend_name == "portal" and self._portal:
                if roi:
                    nx = float(roi.get("nx", 0.0)) + nx * float(roi.get("nw", 1.0))
                    ny = float(roi.get("ny", 0.0)) + ny * float(roi.get("nh", 1.0))
                self._portal.move_pointer_abs(nx, ny)
            elif self.backend_name == "uinput" and self._uinput:
                if roi:
                    nx = float(roi.get("nx", 0.0)) + nx * float(roi.get("nw", 1.0))
                    ny = float(roi.get("ny", 0.0)) + ny * float(roi.get("nh", 1.0))
                self._uinput.move_abs_normalized(nx, ny)
            else:
                x, y = self._map_coords(nx, ny, display, roi)
                self._x11.move_mouse(x, y)
                self._last_injected_pos = (x, y)
                self._last_injected_ts = time.time()

        elif kind == "mouse_click":
            nx = msg.get("nx")
            ny = msg.get("ny")
            button = str(msg.get("button", "left")).lower()
            action = str(msg.get("action", "down")).lower()
            is_down = action == "down"

            if nx is not None and ny is not None:
                if self.backend_name == "portal" and self._portal:
                    fnx, fny = float(nx), float(ny)
                    if roi:
                        fnx = float(roi.get("nx", 0.0)) + fnx * float(roi.get("nw", 1.0))
                        fny = float(roi.get("ny", 0.0)) + fny * float(roi.get("nh", 1.0))
                    self._portal.move_pointer_abs(fnx, fny)
                elif self.backend_name == "uinput" and self._uinput:
                    fnx, fny = float(nx), float(ny)
                    if roi:
                        fnx = float(roi.get("nx", 0.0)) + fnx * float(roi.get("nw", 1.0))
                        fny = float(roi.get("ny", 0.0)) + fny * float(roi.get("nh", 1.0))
                    self._uinput.move_abs_normalized(fnx, fny)
                else:
                    x, y = self._map_coords(float(nx), float(ny), display, roi)
                    self._x11.move_mouse(x, y)
                    self._last_injected_pos = (x, y)
                    self._last_injected_ts = time.time()

            if self.backend_name == "portal" and self._portal:
                self._portal.mouse_button(button, is_down)
                if is_down:
                    self._pressed_portal_buttons.add(button)
                else:
                    self._pressed_portal_buttons.discard(button)
            elif self.backend_name == "uinput" and self._uinput:
                self._uinput.mouse_button(button, is_down)
                if is_down:
                    self._pressed_uinput_buttons.add(button)
                else:
                    self._pressed_uinput_buttons.discard(button)
            else:
                btn_num = {"left": 1, "middle": 2, "right": 3}.get(button, 1)
                self._x11.mouse_button(btn_num, is_down)
                if is_down:
                    self._pressed_x11_buttons.add(btn_num)
                else:
                    self._pressed_x11_buttons.discard(btn_num)

        elif kind == "wheel":
            dx = float(msg.get("dx", 0.0))
            dy = float(msg.get("dy", 0.0))
            nx = msg.get("nx")
            ny = msg.get("ny")
            if nx is not None and ny is not None:
                if self.backend_name == "portal" and self._portal:
                    fnx, fny = float(nx), float(ny)
                    if roi:
                        fnx = float(roi.get("nx", 0.0)) + fnx * float(roi.get("nw", 1.0))
                        fny = float(roi.get("ny", 0.0)) + fny * float(roi.get("nh", 1.0))
                    self._portal.move_pointer_abs(fnx, fny)
                elif self.backend_name == "xtest":
                    x, y = self._map_coords(float(nx), float(ny), display, roi)
                    self._x11.move_mouse(x, y)
                    self._last_injected_pos = (x, y)
                    self._last_injected_ts = time.time()

            steps_y = max(-6, min(6, int(round(dy / 40.0)))) if abs(dy) >= 1 else 0
            if dy != 0 and steps_y == 0:
                steps_y = 1 if dy > 0 else -1
            steps_x = max(-6, min(6, int(round(dx / 40.0)))) if abs(dx) >= 1 else 0

            if self.backend_name == "portal" and self._portal:
                self._portal.scroll(steps_x, steps_y)
            elif self.backend_name == "uinput" and self._uinput:
                self._uinput.scroll(steps_x, -steps_y)
            else:
                # X11 buttons: 4=up, 5=down, 6=left, 7=right
                if steps_y != 0:
                    btn = 5 if steps_y > 0 else 4
                    for _ in range(abs(steps_y)):
                        self._x11.mouse_button(btn, True)
                        self._x11.mouse_button(btn, False)
                if steps_x != 0:
                    btn = 7 if steps_x > 0 else 6
                    for _ in range(abs(steps_x)):
                        self._x11.mouse_button(btn, True)
                        self._x11.mouse_button(btn, False)

        elif kind == "key":
            dom_code = str(msg.get("code", ""))
            key_str = str(msg.get("key", ""))
            action = str(msg.get("action", "down")).lower()
            is_down = action == "down"
            smart_shortcuts = bool(msg.get("smart_shortcuts", True))

            # Smart cross-OS shortcut translation: macOS Wingman Meta -> Linux Ctrl
            if smart_shortcuts and dom_code in ("MetaLeft", "MetaRight"):
                dom_code = "ControlLeft" if dom_code == "MetaLeft" else "ControlRight"

            if self.backend_name == "portal" and self._portal:
                ks = DOM_CODE_TO_X11_KEYSYM.get(dom_code, 0)
                if not ks and len(key_str) == 1:
                    ks = ord(key_str)
                if ks:
                    self._portal.key_keysym(ks, is_down)
                    if is_down:
                        self._pressed_portal_keys.add(ks)
                    else:
                        self._pressed_portal_keys.discard(ks)
            elif self.backend_name == "uinput" and self._uinput:
                ev_code = self._uinput.dom_code_to_evdev(dom_code)
                if ev_code is not None:
                    self._uinput.key_event(ev_code, is_down)
                    if is_down:
                        self._pressed_uinput_keys.add(ev_code)
                    else:
                        self._pressed_uinput_keys.discard(ev_code)
            else:
                kc = self._resolve_x11_keycode(dom_code, key_str)
                if kc:
                    self._x11.key_event(kc, is_down)
                    if is_down:
                        self._pressed_x11_keys.add(kc)
                    else:
                        self._pressed_x11_keys.discard(kc)

        elif kind == "combo":
            # Explicit special key combo e.g. ["ControlLeft", "KeyC"]
            codes = msg.get("codes") or []
            if not isinstance(codes, list) or not codes:
                return
            self._press_combo([str(c) for c in codes])

    def _resolve_x11_keycode(self, dom_code: str, key_str: str) -> int:
        keysym = DOM_CODE_TO_X11_KEYSYM.get(dom_code, 0)
        if not keysym and len(key_str) == 1:
            keysym = ord(key_str.lower())
        if not keysym and key_str:
            keysym = self._x11.string_to_keysym(key_str)
        if not keysym:
            return 0
        return self._x11.keysym_to_keycode(keysym)

    def _press_combo(self, dom_codes: list) -> None:
        if self.backend_name == "portal" and self._portal:
            ksyms = [DOM_CODE_TO_X11_KEYSYM.get(d, 0) for d in dom_codes]
            ksyms = [k for k in ksyms if k]
            for k in ksyms:
                self._portal.key_keysym(k, True)
            time.sleep(0.02)
            for k in reversed(ksyms):
                self._portal.key_keysym(k, False)
        elif self.backend_name == "uinput" and self._uinput:
            ev_codes = [c for c in (self._uinput.dom_code_to_evdev(d) for d in dom_codes) if c is not None]
            for c in ev_codes:
                self._uinput.key_event(c, True)
            time.sleep(0.02)
            for c in reversed(ev_codes):
                self._uinput.key_event(c, False)
        elif self._x11.available:
            kcs = [self._resolve_x11_keycode(d, "") for d in dom_codes]
            kcs = [k for k in kcs if k]
            for k in kcs:
                self._x11.key_event(k, True)
            time.sleep(0.02)
            for k in reversed(kcs):
                self._x11.key_event(k, False)

    def release_all(self) -> None:
        """Stuck-key safety watchdog: releases every held key and mouse button."""
        if self._portal and self._portal.can_input:
            for ks in list(self._pressed_portal_keys):
                try:
                    self._portal.key_keysym(ks, False)
                except Exception:
                    pass
            self._pressed_portal_keys.clear()
            for btn in list(self._pressed_portal_buttons):
                try:
                    self._portal.mouse_button(btn, False)
                except Exception:
                    pass
            self._pressed_portal_buttons.clear()

        for kc in list(self._pressed_x11_keys):
            try:
                self._x11.key_event(kc, False)
            except Exception:
                pass
        self._pressed_x11_keys.clear()

        for btn in list(self._pressed_x11_buttons):
            try:
                self._x11.mouse_button(btn, False)
            except Exception:
                pass
        self._pressed_x11_buttons.clear()

        if self._uinput:
            for evc in list(self._pressed_uinput_keys):
                try:
                    self._uinput.key_event(evc, False)
                except Exception:
                    pass
            self._pressed_uinput_keys.clear()
            for btn in list(self._pressed_uinput_buttons):
                try:
                    self._uinput.mouse_button(btn, False)
                except Exception:
                    pass
            self._pressed_uinput_buttons.clear()

    # ------------------------------------------------------------------
    # Clipboard Sync (Wayland + X11)
    # ------------------------------------------------------------------
    def set_clipboard(self, text: str, auto_paste: bool = False) -> bool:
        ok = False
        if shutil.which("wl-copy") and os.environ.get("WAYLAND_DISPLAY"):
            try:
                subprocess.run(["wl-copy"], input=text.encode("utf-8"), timeout=2.0, check=True)
                ok = True
            except Exception:
                pass
        if not ok and shutil.which("xclip"):
            try:
                subprocess.run(
                    ["xclip", "-selection", "clipboard"],
                    input=text.encode("utf-8"),
                    timeout=2.0,
                    check=True,
                )
                ok = True
            except Exception:
                pass
        if not ok and shutil.which("xsel"):
            try:
                subprocess.run(
                    ["xsel", "--clipboard", "--input"],
                    input=text.encode("utf-8"),
                    timeout=2.0,
                    check=True,
                )
                ok = True
            except Exception:
                pass

        if ok and auto_paste and self.available:
            time.sleep(0.05)
            self._press_combo(["ControlLeft", "KeyV"])
        return ok

    def get_clipboard(self) -> str:
        for cmd in (
            (["wl-paste", "--no-newline"] if (shutil.which("wl-paste") and os.environ.get("WAYLAND_DISPLAY")) else None),
            (["xclip", "-selection", "clipboard", "-o"] if shutil.which("xclip") else None),
            (["xsel", "--clipboard", "--output"] if shutil.which("xsel") else None),
        ):
            if not cmd:
                continue
            try:
                out = subprocess.check_output(cmd, timeout=2.0, stderr=subprocess.DEVNULL)
                return out.decode("utf-8", errors="replace")
            except Exception:
                continue
        return ""

    # ------------------------------------------------------------------
    # Ghost-Type: Direct Keystroke Code Injection
    # ------------------------------------------------------------------
    def cancel_ghost_type(self) -> None:
        self._ghost_type_cancel.set()

    def ghost_type_text(
        self,
        text: str,
        delay_ms: int = 24,
        strip_leading_indent: bool = False,
        smart_indent: bool = True,
        human_jitter: bool = True,
    ) -> None:
        """Types text with authentic physical keycodes, human cadence jitter, and IDE auto-indent safety."""
        if not self.available or not text:
            return
        self.cancel_ghost_type()
        if self._ghost_type_thread and self._ghost_type_thread.is_alive():
            self._ghost_type_thread.join(timeout=0.5)

        self._ghost_type_cancel.clear()
        base_sec = max(0.005, min(0.12, delay_ms / 1000.0))

        def _sleep_cadence(ch: str = "") -> None:
            if not human_jitter:
                time.sleep(base_sec)
                return
            jittered = base_sec * random.uniform(0.55, 1.48)
            if ch in (" ", ",", ";", "{", "}", "(", ")"):
                jittered *= 1.35
            time.sleep(jittered)

        def _worker() -> None:
            shift_kc = self._x11.keysym_to_keycode(0xFFE1) if self._x11.available else 0
            enter_kc = self._x11.keysym_to_keycode(0xFF0D) if self._x11.available else 0
            tab_kc = self._x11.keysym_to_keycode(0xFF09) if self._x11.available else 0

            lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
            for idx, raw_line in enumerate(lines):
                if self._ghost_type_cancel.is_set():
                    break
                if idx > 0 and smart_indent and not strip_leading_indent:
                    # Clear IDE auto-inserted indentation on the new line before typing exact indentation
                    self._press_combo(["ShiftLeft", "Home"])
                    time.sleep(0.012)
                    self._press_combo(["Backspace"])
                    time.sleep(0.012)
                line = raw_line.lstrip(" \t") if (strip_leading_indent and idx > 0) else raw_line
                for ch in line:
                    if self._ghost_type_cancel.is_set():
                        break
                    self._type_char(ch, shift_kc, tab_kc)
                    _sleep_cadence(ch)
                if idx < len(lines) - 1 and not self._ghost_type_cancel.is_set():
                    if self.backend_name == "portal" and self._portal:
                        self._portal.key_keysym(0xFF0D, True)
                        self._portal.key_keysym(0xFF0D, False)
                    elif self.backend_name == "uinput" and self._uinput:
                        ev = self._uinput.dom_code_to_evdev("Enter")
                        if ev is not None:
                            self._uinput.key_event(ev, True)
                            self._uinput.key_event(ev, False)
                    elif enter_kc:
                        self._x11.key_event(enter_kc, True)
                        self._x11.key_event(enter_kc, False)
                    time.sleep(base_sec * (random.uniform(1.4, 2.3) if human_jitter else 1.5))

        self._ghost_type_thread = threading.Thread(target=_worker, daemon=True)
        self._ghost_type_thread.start()

    def _type_char(self, ch: str, shift_kc: int, tab_kc: int) -> None:
        if ch == "\t":
            if self.backend_name == "portal" and self._portal:
                self._portal.key_keysym(0xFF09, True)
                self._portal.key_keysym(0xFF09, False)
            elif self.backend_name == "uinput" and self._uinput:
                ev = self._uinput.dom_code_to_evdev("Tab")
                if ev is not None:
                    self._uinput.key_event(ev, True)
                    self._uinput.key_event(ev, False)
            elif tab_kc:
                self._x11.key_event(tab_kc, True)
                self._x11.key_event(tab_kc, False)
            return

        if self.backend_name == "portal" and self._portal:
            ks = ord(ch)
            self._portal.key_keysym(ks, True)
            self._portal.key_keysym(ks, False)
            return

        needs_shift = False
        base_ch = ch
        if "A" <= ch <= "Z":
            needs_shift = True
            base_ch = ch.lower()
        elif ch in SHIFTED_ASCII:
            needs_shift = True
            base_ch = SHIFTED_ASCII[ch]

        if self.backend_name == "uinput" and self._uinput:
            dom = self._char_to_dom_code(base_ch)
            if not dom:
                return
            ev = self._uinput.dom_code_to_evdev(dom)
            shift_ev = self._uinput.dom_code_to_evdev("ShiftLeft")
            if ev is None:
                return
            if needs_shift and shift_ev is not None:
                self._uinput.key_event(shift_ev, True)
            self._uinput.key_event(ev, True)
            self._uinput.key_event(ev, False)
            if needs_shift and shift_ev is not None:
                self._uinput.key_event(shift_ev, False)
            return

        if not self._x11.available:
            return
        keysym = ord(base_ch)
        kc = self._x11.keysym_to_keycode(keysym)
        if not kc:
            return
        if needs_shift and shift_kc:
            self._x11.key_event(shift_kc, True)
        self._x11.key_event(kc, True)
        self._x11.key_event(kc, False)
        if needs_shift and shift_kc:
            self._x11.key_event(shift_kc, False)

    @staticmethod
    def _char_to_dom_code(ch: str) -> Optional[str]:
        if "a" <= ch <= "z":
            return f"Key{ch.upper()}"
        if "0" <= ch <= "9":
            return f"Digit{ch}"
        table = {
            " ": "Space", "-": "Minus", "=": "Equal", "[": "BracketLeft",
            "]": "BracketRight", "\\": "Backslash", ";": "Semicolon",
            "'": "Quote", "`": "Backquote", ",": "Comma", ".": "Period", "/": "Slash",
        }
        return table.get(ch)
