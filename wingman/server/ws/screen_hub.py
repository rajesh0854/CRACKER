import asyncio
import json
import struct
import time
import uuid
from typing import Any, Dict, List, Optional, Set
from fastapi import WebSocket

SCREEN_MAGIC = 0x53  # 'S'
CODEC_H264 = 1
CODEC_JPEG = 2
CODEC_WEBP = 3
CODEC_TILE_BATCH = 4
FLAG_KEYFRAME = 0x01


class ViewerSession:
    """Per-viewer isolated async sender with 1-slot drop-oldest backpressure."""

    def __init__(
        self,
        ws: WebSocket,
        viewer_id: str,
        name: str,
        supports_h264: bool = False,
        accepted: bool = False,
    ):
        self.ws = ws
        self.viewer_id = viewer_id
        self.name = name or "Wingman"
        self.supports_h264 = supports_h264
        self.accepted = accepted
        self.latest_frame: Optional[bytes] = None
        self.tile_queue: List[bytes] = []
        self.needs_keyframe: bool = False
        self.frame_event = asyncio.Event()
        self.sender_task: Optional[asyncio.Task] = None
        self.frames_sent: int = 0
        self.frames_dropped: int = 0
        self.closed: bool = False

    def enqueue_frame(self, frame_bytes: bytes, codec: int, is_keyframe: bool) -> bool:
        """
        Places frame in bounded low-latency mailbox.
        Returns True if the caller should request a fresh keyframe from the agent.
        """
        if not self.accepted or self.closed:
            return False

        request_idr = False
        if codec == CODEC_H264:
            if self.needs_keyframe:
                if not is_keyframe:
                    self.frames_dropped += 1
                    return True
                self.needs_keyframe = False

            if self.latest_frame is not None:
                # Viewer is falling behind on H.264 stream — drop queued delta and demand IDR
                self.frames_dropped += 1
                if not is_keyframe:
                    self.latest_frame = None
                    self.needs_keyframe = True
                    return True
            self.tile_queue.clear()
            self.latest_frame = frame_bytes
        elif codec == CODEC_TILE_BATCH:
            # Never blackout tile batches for 400ms; buffer up to 4 deltas in order
            if len(self.tile_queue) >= 4:
                self.tile_queue.pop(0)
                self.frames_dropped += 1
                request_idr = True
            self.tile_queue.append(frame_bytes)
        else:
            # Full JPEG/WebP frame supersedes any older full frame or queued tiles
            if self.latest_frame is not None or self.tile_queue:
                self.frames_dropped += 1
            self.tile_queue.clear()
            self.latest_frame = frame_bytes

        self.frame_event.set()
        return request_idr


class ScreenSessionRoom:
    def __init__(self, session_code: str):
        self.session_code = session_code
        self.agent_ws: Optional[WebSocket] = None
        self.agent_id: Optional[str] = None
        self.agent_info: Dict[str, Any] = {}
        self.streaming: bool = False
        self.paused_by_runner: bool = False
        self.local_input_yield: bool = False
        self.active_codec: str = "jpeg"
        self.active_preset: str = "smooth"
        self.active_display: int = 0
        self.active_roi: Optional[Dict[str, float]] = None
        self.viewers: Dict[WebSocket, ViewerSession] = {}
        self.controller_ws: Optional[WebSocket] = None
        self.controller_id: Optional[str] = None
        self.controller_name: Optional[str] = None
        self.created_at: float = time.time()
        self.last_frame_ts: float = 0.0
        self._last_idr_req_ts: float = 0.0
        self.frames_relayed: int = 0

    @property
    def has_agent(self) -> bool:
        return self.agent_ws is not None

    @property
    def accepted_viewers(self) -> List[ViewerSession]:
        return [v for v in self.viewers.values() if v.accepted and not v.closed]

    def can_control(self) -> bool:
        return bool(self.agent_info.get("can_control", True)) and not self.paused_by_runner

    def get_status_payload(self) -> Dict[str, Any]:
        return {
            "session_code": self.session_code,
            "available": self.has_agent,
            "streaming": self.streaming and self.has_agent,
            "paused_by_runner": self.paused_by_runner,
            "local_input_yield": self.local_input_yield,
            "can_control": self.can_control() if self.has_agent else False,
            "control_reason": str(self.agent_info.get("control_reason", "")) if self.has_agent else "",
            "agent_os": self.agent_info.get("os", ""),
            "agent_name": self.agent_info.get("name", "Runner Screen"),
            "displays": self.agent_info.get("displays", []),
            "codecs": self.agent_info.get("codecs", ["jpeg"]),
            "active_codec": self.active_codec,
            "active_preset": self.active_preset,
            "active_display": self.active_display,
            "active_roi": self.active_roi,
            "viewer_count": len(self.accepted_viewers),
            "controller_id": self.controller_id,
            "controller_name": self.controller_name,
        }

    def negotiate_codec(self) -> str:
        agent_codecs = [c.lower() for c in (self.agent_info.get("codecs") or ["jpeg"])]
        accepted = self.accepted_viewers
        if (
            "h264" in agent_codecs
            and accepted
            and all(v.supports_h264 for v in accepted)
        ):
            return "h264"
        if "webp" in agent_codecs:
            return "webp"
        return "jpeg"

    async def send_to_agent(self, payload: Dict[str, Any]) -> bool:
        if self.agent_ws is None:
            return False
        try:
            await self.agent_ws.send_text(json.dumps(payload))
            return True
        except Exception:
            return False

    async def send_to_viewer(self, ws: WebSocket, payload: Dict[str, Any]) -> bool:
        try:
            await ws.send_text(json.dumps(payload))
            return True
        except Exception:
            return False

    async def broadcast_to_viewers(self, payload: Dict[str, Any], exclude: Optional[WebSocket] = None) -> None:
        raw = json.dumps(payload)
        dead: List[WebSocket] = []
        for ws in list(self.viewers.keys()):
            if ws == exclude:
                continue
            try:
                await ws.send_text(raw)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.viewers.pop(ws, None)


class ScreenConnectionHub:
    """Dedicated high-throughput binary screen relay and remote control router."""

    def __init__(self):
        self.rooms: Dict[str, ScreenSessionRoom] = {}

    def get_or_create_room(self, session_code: str) -> ScreenSessionRoom:
        code = session_code.strip().upper()
        if code not in self.rooms:
            self.rooms[code] = ScreenSessionRoom(code)
        return self.rooms[code]

    def get_room(self, session_code: str) -> Optional[ScreenSessionRoom]:
        return self.rooms.get(session_code.strip().upper())

    def get_room_status(self, session_code: str) -> Dict[str, Any]:
        room = self.get_room(session_code)
        if not room:
            return {
                "session_code": session_code.strip().upper(),
                "available": False,
                "streaming": False,
                "paused_by_runner": False,
                "local_input_yield": False,
                "can_control": False,
                "control_reason": "",
                "agent_os": "",
                "agent_name": "",
                "displays": [],
                "codecs": [],
                "active_codec": "jpeg",
                "active_preset": "smooth",
                "active_display": 0,
                "active_roi": None,
                "viewer_count": 0,
                "controller_id": None,
                "controller_name": None,
            }
        return room.get_status_payload()

    async def _notify_main_hub_status(self, room: ScreenSessionRoom) -> None:
        from server.ws.hub import hub
        status = room.get_status_payload()
        await hub.notify_screen_status(room.session_code, status)

    async def _notify_main_hub_control(self, room: ScreenSessionRoom, active: bool) -> None:
        from server.ws.hub import hub
        await hub.notify_remote_control_state(
            room.session_code,
            active=active,
            controller_name=room.controller_name or "",
        )

    async def _broadcast_status_everywhere(self, room: ScreenSessionRoom) -> None:
        status = room.get_status_payload()
        await room.broadcast_to_viewers({"type": "screen_status", **status})
        await self._notify_main_hub_status(room)

    async def _viewer_send_loop(self, room: ScreenSessionRoom, viewer: ViewerSession) -> None:
        try:
            while not viewer.closed:
                await viewer.frame_event.wait()
                viewer.frame_event.clear()
                while not viewer.closed and viewer.accepted:
                    frame: Optional[bytes] = None
                    if viewer.latest_frame is not None:
                        frame = viewer.latest_frame
                        viewer.latest_frame = None
                    elif viewer.tile_queue:
                        frame = viewer.tile_queue.pop(0)
                    else:
                        break
                    try:
                        await viewer.ws.send_bytes(frame)
                        viewer.frames_sent += 1
                    except Exception:
                        viewer.closed = True
                        break
        except asyncio.CancelledError:
            pass

    async def handle_connect(
        self,
        ws: WebSocket,
        session_code: str,
        role: str,
        name: str = "",
        os_name: str = "",
        supports_h264: bool = False,
        auto_accept: bool = False,
        auto_control: bool = False,
    ) -> None:
        await ws.accept()
        code = session_code.strip().upper()
        room = self.get_or_create_room(code)

        if role in ("screen_agent", "agent", "runner"):
            # Replace any stale screen agent cleanly
            if room.agent_ws is not None and room.agent_ws is not ws:
                try:
                    await room.agent_ws.close(code=1000, reason="Replaced by new screen agent")
                except Exception:
                    pass
            room.agent_ws = ws
            room.agent_id = str(uuid.uuid4())
            room.paused_by_runner = False
            room.local_input_yield = False
            room.agent_info = {
                "os": (os_name or "").strip().lower(),
                "name": name or "Runner Screen",
                "displays": [],
                "codecs": ["jpeg"],
                "can_control": True,
                "control_reason": "",
            }
            # Also ensure main hub room tracks runner_os for /api/sessions/active
            from server.ws.hub import hub
            main_room = hub.get_or_create_room(code)
            if os_name and not main_room.runner_os:
                main_room.runner_os = os_name.strip().lower()

            print(f"[ScreenWS] Agent connected: '{room.agent_info['name']}' ({room.agent_info['os'] or 'unknown'}) in session {code}")
            await ws.send_text(json.dumps({
                "type": "screen_agent_welcome",
                "agent_id": room.agent_id,
                "session_code": code,
                "accepted_viewers": len(room.accepted_viewers),
            }))

            # If viewers were already waiting/accepted, start stream immediately
            if room.accepted_viewers:
                room.active_codec = room.negotiate_codec()
                room.streaming = True
                await room.send_to_agent({
                    "type": "start_stream",
                    "codec": room.active_codec,
                    "preset": room.active_preset,
                    "display_idx": room.active_display,
                })

            await self._broadcast_status_everywhere(room)
        else:
            viewer_id = str(uuid.uuid4())
            viewer = ViewerSession(
                ws=ws,
                viewer_id=viewer_id,
                name=name or "Wingman",
                supports_h264=supports_h264,
                accepted=False,
            )
            room.viewers[ws] = viewer
            viewer.sender_task = asyncio.create_task(self._viewer_send_loop(room, viewer))
            print(f"[ScreenWS] Viewer connected: '{viewer.name}' (h264={supports_h264}) in session {code}")

            await ws.send_text(json.dumps({
                "type": "screen_welcome",
                "viewer_id": viewer_id,
                **room.get_status_payload(),
            }))

            if auto_accept and room.has_agent:
                await self._accept_share(room, viewer, None, None, None)
                if auto_control and room.can_control() and room.controller_ws is None:
                    await self._grant_control(room, ws, viewer)

    async def handle_disconnect(self, ws: WebSocket, session_code: str, role: str) -> None:
        room = self.get_room(session_code)
        if not room:
            return

        if ws == room.agent_ws:
            was_controlling = room.controller_ws is not None
            room.agent_ws = None
            room.streaming = False
            room.paused_by_runner = False
            room.local_input_yield = False
            room.controller_ws = None
            room.controller_id = None
            room.controller_name = None
            print(f"[ScreenWS] Agent disconnected from session {room.session_code}")
            if was_controlling:
                await self._notify_main_hub_control(room, active=False)
            await self._broadcast_status_everywhere(room)
        elif ws in room.viewers:
            viewer = room.viewers.pop(ws)
            viewer.closed = True
            viewer.frame_event.set()
            if viewer.sender_task:
                viewer.sender_task.cancel()
            print(f"[ScreenWS] Viewer disconnected: '{viewer.name}' from session {room.session_code}")

            if room.controller_ws == ws:
                await self._release_control(room, reason="controller_disconnected")

            if not room.accepted_viewers and room.streaming:
                room.streaming = False
                await room.send_to_agent({"type": "stop_stream"})
                await self._broadcast_status_everywhere(room)
            else:
                # Re-negotiate codec if remaining viewers can now upgrade to H.264
                if room.streaming and room.accepted_viewers:
                    next_codec = room.negotiate_codec()
                    if next_codec != room.active_codec:
                        room.active_codec = next_codec
                        await room.send_to_agent({
                            "type": "configure_stream",
                            "codec": room.active_codec,
                            "preset": room.active_preset,
                            "display_idx": room.active_display,
                        })
                await self._broadcast_status_everywhere(room)

        if not room.has_agent and not room.viewers:
            self.rooms.pop(room.session_code, None)
            from server.ws.hub import hub
            main_room = hub.get_room(room.session_code)
            if main_room and not main_room.participants:
                hub.rooms.pop(room.session_code, None)

    async def _accept_share(
        self,
        room: ScreenSessionRoom,
        viewer: ViewerSession,
        preset: Optional[str],
        display_idx: Optional[int],
        supports_h264: Optional[bool],
    ) -> None:
        if supports_h264 is not None:
            viewer.supports_h264 = bool(supports_h264)
        viewer.accepted = True
        viewer.needs_keyframe = True

        if preset == "low_bw":
            preset = "bw"
        if preset in ("crisp", "smooth", "bw"):
            room.active_preset = preset
        if isinstance(display_idx, int) and display_idx >= 0:
            room.active_display = display_idx

        if room.has_agent:
            next_codec = room.negotiate_codec()
            codec_changed = next_codec != room.active_codec
            room.active_codec = next_codec
            if not room.streaming:
                room.streaming = True
                await room.send_to_agent({
                    "type": "start_stream",
                    "codec": room.active_codec,
                    "preset": room.active_preset,
                    "display_idx": room.active_display,
                })
            elif codec_changed:
                await room.send_to_agent({
                    "type": "configure_stream",
                    "codec": room.active_codec,
                    "preset": room.active_preset,
                    "display_idx": room.active_display,
                })
            else:
                await room.send_to_agent({"type": "request_keyframe"})

        await self._broadcast_status_everywhere(room)

    async def _grant_control(self, room: ScreenSessionRoom, ws: WebSocket, viewer: ViewerSession) -> None:
        prev_ws = room.controller_ws
        if prev_ws is not None and prev_ws != ws:
            await room.send_to_agent({"type": "release_all_keys", "reason": "handoff"})
            await room.send_to_viewer(prev_ws, {
                "type": "control_revoked",
                "reason": f"Control taken by {viewer.name}",
            })

        room.controller_ws = ws
        room.controller_id = viewer.viewer_id
        room.controller_name = viewer.name
        await room.send_to_agent({
            "type": "control_granted",
            "controller_id": viewer.viewer_id,
            "controller_name": viewer.name,
        })
        await self._notify_main_hub_control(room, active=True)
        await self._broadcast_status_everywhere(room)

    async def _release_control(self, room: ScreenSessionRoom, reason: str = "released") -> None:
        prev_ws = room.controller_ws
        room.controller_ws = None
        room.controller_id = None
        room.controller_name = None

        await room.send_to_agent({"type": "release_all_keys", "reason": reason})
        await room.send_to_agent({"type": "control_revoked", "reason": reason})
        await self._notify_main_hub_control(room, active=False)

        if prev_ws is not None and prev_ws in room.viewers:
            await room.send_to_viewer(prev_ws, {"type": "control_revoked", "reason": reason})

        await self._broadcast_status_everywhere(room)

    async def process_binary_frame(self, ws: WebSocket, session_code: str, frame_bytes: bytes) -> None:
        room = self.get_room(session_code)
        if not room or ws != room.agent_ws:
            return
        if len(frame_bytes) < 16 or frame_bytes[0] != SCREEN_MAGIC:
            return

        codec = frame_bytes[1]
        flags = frame_bytes[2]
        is_keyframe = bool(flags & FLAG_KEYFRAME)
        room.last_frame_ts = time.time()
        room.frames_relayed += 1

        need_idr = False
        for viewer in list(room.viewers.values()):
            if viewer.enqueue_frame(frame_bytes, codec, is_keyframe):
                need_idr = True

        if need_idr and codec in (CODEC_H264, CODEC_TILE_BATCH):
            now = time.time()
            if now - room._last_idr_req_ts >= 0.4:
                room._last_idr_req_ts = now
                await room.send_to_agent({"type": "request_keyframe"})

    async def process_text_message(self, ws: WebSocket, session_code: str, raw_text: str) -> None:
        room = self.get_room(session_code)
        if not room:
            return
        try:
            data = json.loads(raw_text)
        except Exception:
            return

        msg_type = data.get("type", "")

        if msg_type == "ping":
            await ws.send_text(json.dumps({"type": "pong", "time": data.get("time")}))
            return

        # ------------------------------------------------------------------
        # Messages from Screen Agent
        # ------------------------------------------------------------------
        if ws == room.agent_ws:
            if msg_type == "screen_offer":
                if data.get("os"):
                    room.agent_info["os"] = str(data["os"]).strip().lower()
                if data.get("name"):
                    room.agent_info["name"] = str(data["name"])
                if isinstance(data.get("displays"), list):
                    room.agent_info["displays"] = data["displays"]
                if isinstance(data.get("codecs"), list) and data["codecs"]:
                    room.agent_info["codecs"] = [str(c).lower() for c in data["codecs"]]
                if "can_control" in data:
                    room.agent_info["can_control"] = bool(data["can_control"])
                if "control_reason" in data:
                    room.agent_info["control_reason"] = str(data.get("control_reason") or "")
                if isinstance(data.get("active_display"), int):
                    room.active_display = data["active_display"]

                # Keep main hub OS metadata fresh
                from server.ws.hub import hub
                main_room = hub.get_or_create_room(room.session_code)
                if room.agent_info.get("os") and not main_room.runner_os:
                    main_room.runner_os = room.agent_info["os"]

                # Re-negotiate codec if viewers are already accepted
                if room.accepted_viewers:
                    next_codec = room.negotiate_codec()
                    if next_codec != room.active_codec or not room.streaming:
                        room.active_codec = next_codec
                        room.streaming = True
                        await room.send_to_agent({
                            "type": "start_stream",
                            "codec": room.active_codec,
                            "preset": room.active_preset,
                            "display_idx": room.active_display,
                        })

                await self._broadcast_status_everywhere(room)

            elif msg_type == "agent_state":
                if "paused_by_runner" in data:
                    room.paused_by_runner = bool(data["paused_by_runner"])
                    if room.paused_by_runner and room.controller_ws is not None:
                        await self._release_control(room, reason="paused_by_runner")
                        return
                if "local_input_yield" in data:
                    room.local_input_yield = bool(data["local_input_yield"])
                if "streaming" in data:
                    room.streaming = bool(data["streaming"])
                await self._broadcast_status_everywhere(room)

            elif msg_type == "runner_revoke_control":
                if room.controller_ws is not None:
                    await self._release_control(room, reason="revoked_by_runner")

            elif msg_type == "clipboard_data":
                # Forward runner clipboard contents to active controller (or all accepted viewers)
                target = room.controller_ws
                payload = {"type": "clipboard_data", "text": str(data.get("text", ""))}
                if target is not None:
                    await room.send_to_viewer(target, payload)
                else:
                    await room.broadcast_to_viewers(payload)

            elif msg_type == "agent_stats":
                await room.broadcast_to_viewers({
                    "type": "agent_stats",
                    "fps": data.get("fps", 0),
                    "bitrate_kbps": data.get("bitrate_kbps", 0),
                    "codec": data.get("codec", room.active_codec),
                    "width": data.get("width", 0),
                    "height": data.get("height", 0),
                })
            return

        # ------------------------------------------------------------------
        # Messages from Wingman Viewer
        # ------------------------------------------------------------------
        viewer = room.viewers.get(ws)
        if viewer is None:
            return

        if msg_type == "accept_share":
            await self._accept_share(
                room,
                viewer,
                preset=data.get("preset"),
                display_idx=data.get("display_idx"),
                supports_h264=data.get("supports_h264"),
            )
            if data.get("auto_control") and room.can_control() and room.controller_ws is None:
                await self._grant_control(room, ws, viewer)

        elif msg_type == "stop_view":
            viewer.accepted = False
            viewer.latest_frame = None
            if room.controller_ws == ws:
                await self._release_control(room, reason="stopped_viewing")
            if not room.accepted_viewers and room.streaming:
                room.streaming = False
                await room.send_to_agent({"type": "stop_stream"})
            await self._broadcast_status_everywhere(room)

        elif msg_type == "take_control":
            if not room.has_agent or not room.can_control():
                await room.send_to_viewer(ws, {
                    "type": "control_denied",
                    "reason": "Runner screen control is unavailable or paused",
                })
                return

            if not viewer.accepted:
                await self._accept_share(room, viewer, None, None, None)

            await self._grant_control(room, ws, viewer)

        elif msg_type == "release_control":
            if room.controller_ws == ws:
                await self._release_control(room, reason="released_by_wingman")

        elif msg_type == "configure_stream":
            changed = False
            preset = data.get("preset")
            if preset == "low_bw":
                preset = "bw"
            if preset in ("crisp", "smooth", "bw") and preset != room.active_preset:
                room.active_preset = preset
                changed = True
            display_idx = data.get("display_idx")
            if isinstance(display_idx, int) and display_idx >= 0 and display_idx != room.active_display:
                room.active_display = display_idx
                room.active_roi = None
                changed = True
            if "roi" in data:
                roi_val = data.get("roi")
                if roi_val is None:
                    if room.active_roi is not None:
                        room.active_roi = None
                        changed = True
                elif isinstance(roi_val, dict):
                    try:
                        nx = max(0.0, min(0.95, float(roi_val.get("nx", 0.0))))
                        ny = max(0.0, min(0.95, float(roi_val.get("ny", 0.0))))
                        nw = max(0.05, min(1.0 - nx, float(roi_val.get("nw", 1.0))))
                        nh = max(0.05, min(1.0 - ny, float(roi_val.get("nh", 1.0))))
                        room.active_roi = {"nx": nx, "ny": ny, "nw": nw, "nh": nh}
                        changed = True
                    except Exception:
                        pass
            codec_force = data.get("codec")
            if codec_force in ("h264", "jpeg", "webp"):
                agent_codecs = [c.lower() for c in (room.agent_info.get("codecs") or ["jpeg"])]
                if codec_force in agent_codecs and codec_force != room.active_codec:
                    room.active_codec = codec_force
                    changed = True
            if changed and room.has_agent and room.streaming:
                for v in room.accepted_viewers:
                    v.needs_keyframe = True
                await room.send_to_agent({
                    "type": "configure_stream",
                    "codec": room.active_codec,
                    "preset": room.active_preset,
                    "display_idx": room.active_display,
                    "roi": room.active_roi,
                })
                await self._broadcast_status_everywhere(room)

        elif msg_type == "request_keyframe":
            if room.has_agent and room.streaming:
                viewer.needs_keyframe = True
                await room.send_to_agent({"type": "request_keyframe"})

        elif msg_type == "input":
            # Strict single-controller gate
            if ws != room.controller_ws or not room.can_control():
                return
            await room.send_to_agent(data)

        elif msg_type == "release_all_keys":
            if ws == room.controller_ws:
                await room.send_to_agent({"type": "release_all_keys", "reason": "viewer_blur"})

        elif msg_type in ("clipboard_set", "clipboard_get", "ghost_type"):
            # Allow controller, OR any Wingman when no other Wingman holds the lock and control is allowed
            if not room.has_agent or not room.can_control():
                return
            if room.controller_ws is not None and ws != room.controller_ws:
                return
            await room.send_to_agent(data)


def pack_screen_frame(
    codec: int,
    flags: int,
    display_idx: int,
    width: int,
    height: int,
    seq: int,
    ts_ms: int,
    payload: bytes,
) -> bytes:
    """Helper to pack a 16-byte little-endian screen frame header + payload."""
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


screen_hub = ScreenConnectionHub()
