import json
import uuid
import time
import asyncio
from typing import Dict, List, Set, Any, Optional
from fastapi import WebSocket
from server.db.database import db
from server.audio.deepgram_client import DeepgramLiveSession

class SessionRoom:
    def __init__(self, session_code: str):
        self.session_code = session_code
        self.runners: Set[WebSocket] = set()
        self.wingmen: Set[WebSocket] = set()
        self.overlays: Set[WebSocket] = set()
        self.audio_listeners: Set[WebSocket] = set()
        self.participants: Dict[WebSocket, Dict[str, str]] = {} # ws -> {role, name, id, os}
        self.runner_os: str = ""
        self.runner_name: str = ""
        self.created_at: float = time.time()
        self.message_history: List[Dict[str, Any]] = []
        self.transcription_log: List[Dict[str, Any]] = []
        self.deepgram_session: Optional[DeepgramLiveSession] = None
        self._init_deepgram()
        self._hydrate_from_db()

    def _hydrate_from_db(self):
        """Restore all past answers and dividers from DuckDB so sessions are immune to disconnects."""
        try:
            if db.conn:
                rows = db.conn.execute(
                    "SELECT id, answer_text, answer_type, sender_role, sender_name, epoch(created_at) * 1000, verdict FROM answers_sent WHERE session_code = ? AND COALESCE(answer_type, 'text') != 'verdict' ORDER BY created_at ASC",
                    [self.session_code]
                ).fetchall()
                if rows:
                    self.message_history = [
                        {
                            "type": "new_answer",
                            "id": r[0],
                            "text": r[1],
                            "answer_type": r[2] or "text",
                            "sender_role": r[3] or "wingman",
                            "sender_name": r[4] or "Wingman",
                            "timestamp": r[5] or 0,
                            "verdict": r[6],
                        }
                        for r in rows
                    ]
        except Exception as e:
            print(f"[SessionRoom Hydration Warning] {e}")

    def _init_deepgram(self):
        def handle_transcript(text: str, speaker: str, is_final: bool):
            asyncio.create_task(self.on_live_transcription(text, speaker, is_final))

        self.deepgram_session = DeepgramLiveSession(on_transcript=handle_transcript)

    async def start_deepgram(self):
        if self.deepgram_session and not self.deepgram_session.is_connected:
            await self.deepgram_session.connect()

    async def on_live_transcription(self, text: str, speaker: str, is_final: bool):
        entry = {
            "type": "live_transcription",
            "speaker": speaker,
            "text": text,
            "is_final": is_final,
            "timestamp": asyncio.get_event_loop().time(),
        }
        if is_final:
            self.transcription_log.append(entry)
            # Log to DuckDB
            if db.conn:
                log_id = str(uuid.uuid4())
                db.conn.execute(
                    "INSERT INTO conversation_log (id, session_code, speaker, transcription) VALUES (?, ?, ?, ?)",
                    [log_id, self.session_code, speaker, text]
                )
        # Broadcast to all Wingmen
        await self.send_to_wingmen(entry)

    def add_participant(self, ws: WebSocket, role: str, name: str, os_name: str = "") -> str:
        participant_id = str(uuid.uuid4())
        clean_os = (os_name or "").strip().lower()
        self.participants[ws] = {
            "id": participant_id,
            "role": role,
            "name": name or ("Runner" if role in ["runner", "overlay"] else "Wingman"),
            "os": clean_os,
        }
        if role == "runner":
            self.runners.add(ws)
            if clean_os:
                self.runner_os = clean_os
            if name:
                self.runner_name = name
        elif role == "overlay":
            self.overlays.add(ws)
            self.runners.add(ws) # Overlay behaves as a runner display
            if clean_os:
                self.runner_os = clean_os
            if name:
                self.runner_name = name
        else:
            self.wingmen.add(ws)
        return participant_id

    def remove_participant(self, ws: WebSocket) -> Optional[Dict[str, str]]:
        info = self.participants.pop(ws, None)
        self.runners.discard(ws)
        self.overlays.discard(ws)
        self.wingmen.discard(ws)
        self.audio_listeners.discard(ws)
        return info

    def get_roster(self) -> List[Dict[str, str]]:
        return list(self.participants.values())

    async def broadcast(self, message: dict, exclude: Optional[WebSocket] = None):
        """Broadcasts to all participants in this session."""
        payload = json.dumps(message)
        dead = []
        for ws in list(self.participants.keys()):
            if ws != exclude:
                try:
                    await ws.send_text(payload)
                except Exception:
                    dead.append(ws)
        for ws in dead:
            self.remove_participant(ws)

    async def send_to_runners(self, message: dict):
        """Sends specifically to Runner device(s) and Overlay."""
        payload = json.dumps(message)
        dead = []
        for ws in list(self.runners):
            try:
                await ws.send_text(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.remove_participant(ws)

    async def send_to_wingmen(self, message: dict, exclude: Optional[WebSocket] = None):
        """Sends specifically to Wingman helper(s)."""
        payload = json.dumps(message)
        dead = []
        for ws in list(self.wingmen):
            if ws != exclude:
                try:
                    await ws.send_text(payload)
                except Exception:
                    dead.append(ws)
        for ws in dead:
            self.remove_participant(ws)

    async def relay_audio_to_listeners(self, audio_data: str, exclude: Optional[WebSocket] = None):
        """Relays raw audio chunks to Wingmen who are actively listening."""
        payload = json.dumps({"type": "audio_relay", "audio": audio_data})
        dead = []
        for ws in list(self.audio_listeners):
            if ws != exclude:
                try:
                    await ws.send_text(payload)
                except Exception:
                    dead.append(ws)
        for ws in dead:
            self.audio_listeners.discard(ws)


class ConnectionHub:
    def __init__(self):
        self.rooms: Dict[str, SessionRoom] = {}

    def get_or_create_room(self, session_code: str) -> SessionRoom:
        if session_code not in self.rooms:
            self.rooms[session_code] = SessionRoom(session_code)
        return self.rooms[session_code]

    def get_room(self, session_code: str) -> Optional[SessionRoom]:
        return self.rooms.get(session_code)

    async def handle_connect(self, ws: WebSocket, session_code: str, role: str, name: str, os_name: str = ""):
        await ws.accept()
        room = self.get_or_create_room(session_code)

        # Replace any stale overlay socket for the same runner_id so restarts never duplicate runners
        if role == "overlay":
            for old_ws in list(room.overlays):
                if old_ws is not ws:
                    room.remove_participant(old_ws)
                    try:
                        await old_ws.close(code=1000, reason="Replaced by new overlay connection")
                    except Exception:
                        pass

        pid = room.add_participant(ws, role, name, os_name=os_name)
        
        print(f"[WebSocket] Connected: {role} '{name}' ({os_name or 'unknown'}) in session {session_code}")

        # Send welcome & state back to newly connected client
        from server.ws.screen_hub import screen_hub
        await ws.send_text(json.dumps({
            "type": "welcome",
            "participant_id": pid,
            "session_code": session_code,
            "role": role,
            "roster": room.get_roster(),
            "history": room.message_history[-100:], # Send last 100 messages for full session catchup
            "screen_status": screen_hub.get_room_status(session_code),
        }))

        # Notify others about new participant
        await room.broadcast({
            "type": "roster_update",
            "roster": room.get_roster(),
            "event": f"{name or role} joined",
        }, exclude=ws)

    async def handle_disconnect(self, ws: WebSocket, session_code: str):
        room = self.get_room(session_code)
        if room:
            info = room.remove_participant(ws)
            if info:
                print(f"[WebSocket] Disconnected: {info['role']} '{info['name']}' from session {session_code}")
                await room.broadcast({
                    "type": "roster_update",
                    "roster": room.get_roster(),
                    "event": f"{info['name']} left",
                })
            # Retain empty room with a 30-minute grace period to prevent data loss on brief network disconnects
            if not room.participants:
                asyncio.create_task(self._schedule_room_cleanup(session_code, grace_seconds=1800))

    async def _schedule_room_cleanup(self, session_code: str, grace_seconds: int = 1800):
        await asyncio.sleep(grace_seconds)
        room = self.rooms.get(session_code)
        if room and not room.participants:
            if room.deepgram_session:
                await room.deepgram_session.close()
            self.rooms.pop(session_code, None)
            print(f"[WebSocket] Cleaned up inactive session room after grace period: {session_code}")

    async def process_message(self, ws: WebSocket, session_code: str, raw_data: str):
        room = self.get_room(session_code)
        if not room:
            return

        sender_info = room.participants.get(ws, {"role": "unknown", "name": "Anonymous"})
        
        try:
            data = json.loads(raw_data)
        except Exception:
            return

        msg_type = data.get("type")

        # 1. Real-Time Streaming Draft (Word-by-word voice dictation or live typing)
        if msg_type == "stream_draft":
            stream_id = data.get("stream_id") or str(uuid.uuid4())
            text = data.get("text", "")
            is_final = bool(data.get("is_final", False))
            answer_type = data.get("answer_type", "text")

            draft_payload = {
                "type": "stream_draft",
                "stream_id": stream_id,
                "text": text,
                "is_final": is_final,
                "answer_type": answer_type,
                "sender_role": sender_info["role"],
                "sender_name": sender_info["name"],
                "timestamp": data.get("timestamp", asyncio.get_event_loop().time()),
            }

            # Forward word-by-word to Runner and Native Overlay immediately
            await room.send_to_runners(draft_payload)
            # Echo to other wingmen
            await room.send_to_wingmen(draft_payload, exclude=ws)

            # If marked final, persist to DB and history
            if is_final and text.strip():
                db.log_answer(stream_id, session_code, sender_info["role"], sender_info["name"], text.strip(), answer_type)
                final_answer = {
                    "type": "new_answer",
                    "id": stream_id,
                    "text": text.strip(),
                    "answer_type": answer_type,
                    "sender_role": sender_info["role"],
                    "sender_name": sender_info["name"],
                    "timestamp": asyncio.get_event_loop().time(),
                }
                room.message_history.append(final_answer)
                await room.send_to_runners(final_answer)
                await room.send_to_wingmen(final_answer)

        # 1b. Commit stream or finalized answer
        elif msg_type == "commit_answer":
            stream_id = data.get("stream_id") or str(uuid.uuid4())
            text = data.get("text", "").strip()
            answer_type = data.get("answer_type", "text")
            if text:
                db.log_answer(stream_id, session_code, sender_info["role"], sender_info["name"], text, answer_type)
                answer_payload = {
                    "type": "new_answer",
                    "id": stream_id,
                    "text": text,
                    "answer_type": answer_type,
                    "sender_role": sender_info["role"],
                    "sender_name": sender_info["name"],
                    "timestamp": asyncio.get_event_loop().time(),
                }
                room.message_history.append(answer_payload)
                await room.send_to_runners(answer_payload)
                await room.send_to_wingmen(answer_payload)

        # 1c. Wingman sends direct answer (text, code, or approach)
        elif msg_type == "send_answer":
            answer_text = data.get("text", "").strip()
            answer_type = data.get("answer_type", "text") # text, code, approach
            if not answer_text:
                return

            msg_id = str(uuid.uuid4())
            answer_payload = {
                "type": "new_answer",
                "id": msg_id,
                "text": answer_text,
                "answer_type": answer_type,
                "sender_role": sender_info["role"],
                "sender_name": sender_info["name"],
                "timestamp": data.get("timestamp", asyncio.get_event_loop().time()),
            }

            room.message_history.append(answer_payload)
            # Log in database
            db.log_answer(msg_id, session_code, sender_info["role"], sender_info["name"], answer_text, answer_type)

            # Send to Runner(s) immediately
            await room.send_to_runners(answer_payload)
            # Echo to Wingmen so other helpers see what was sent
            await room.send_to_wingmen(answer_payload)

        # 2. Emergency Signals (from Wingman to Runner, OR Runner to Wingman)
        elif msg_type in ["signal", "runner_signal"]:
            signal_type = data.get("signal_type") # e.g. DONT_ANSWER, NO_TRANSCRIPTION
            custom_msg = data.get("message", "")
            is_from_runner = (msg_type == "runner_signal" or sender_info["role"] in ["runner", "overlay"])
            
            signal_id = str(uuid.uuid4())
            signal_payload = {
                "type": "runner_signal" if is_from_runner else "signal_alert",
                "id": signal_id,
                "signal_type": signal_type,
                "message": custom_msg,
                "sender_name": sender_info["name"],
                "sender_role": sender_info["role"],
                "timestamp": asyncio.get_event_loop().time(),
            }

            # Log to DB
            db.log_signal(signal_id, session_code, sender_info["name"], signal_type, custom_msg)

            if is_from_runner:
                # Runner signals go directly to all Wingmen!
                await room.send_to_wingmen(signal_payload)
            else:
                # Wingman signals go to Runners and other Wingmen
                await room.send_to_runners(signal_payload)
                await room.send_to_wingmen(signal_payload)

        # 3. Live transcription of Interviewer/Candidate speech
        elif msg_type == "transcription":
            transcription_text = data.get("text", "")
            speaker = data.get("speaker", "interviewer") # "interviewer" or "runner"
            is_final = data.get("is_final", True)

            feed_payload = {
                "type": "live_transcription",
                "speaker": speaker,
                "text": transcription_text,
                "is_final": is_final,
                "timestamp": asyncio.get_event_loop().time(),
            }

            # Wingmen need to see what the interviewer is asking!
            await room.send_to_wingmen(feed_payload)

        # 4. Audio Chunk Streaming from Runner's mic
        elif msg_type == "audio_chunk":
            audio_base64 = data.get("data", "")
            if audio_base64:
                import base64
                try:
                    raw_bytes = base64.b64decode(audio_base64)
                    # Forward to Deepgram for real-time STT
                    if room.deepgram_session:
                        if not room.deepgram_session.is_connected:
                            await room.start_deepgram()
                        await room.deepgram_session.send_audio(raw_bytes)
                    # Relay to Wingmen listening
                    await room.relay_audio_to_listeners(audio_base64, exclude=ws)
                except Exception as e:
                    print(f"[Audio Chunk Error] {e}")

        # 5. Wingman toggles audio listen stream
        elif msg_type == "toggle_audio_listen":
            enabled = bool(data.get("enabled", True))
            if enabled:
                room.audio_listeners.add(ws)
            else:
                room.audio_listeners.discard(ws)

        # 6. Structured Code Snippet Transmit
        elif msg_type == "send_code":
            code_text = data.get("code", "")
            language = data.get("language", "python")
            approach = data.get("approach", "")
            complexity = data.get("complexity", "")

            code_id = str(uuid.uuid4())
            if db.conn:
                db.conn.execute(
                    "INSERT INTO code_snippets (id, session_code, language, code, approach, complexity) VALUES (?, ?, ?, ?, ?, ?)",
                    [code_id, session_code, language, code_text, approach, complexity]
                )

            # Transmit to Runner
            code_payload = {
                "type": "new_answer",
                "id": code_id,
                "text": code_text,
                "answer_type": "code",
                "language": language,
                "approach": approach,
                "complexity": complexity,
                "sender_role": sender_info["role"],
                "sender_name": sender_info["name"],
                "timestamp": asyncio.get_event_loop().time(),
            }
            room.message_history.append(code_payload)
            await room.send_to_runners(code_payload)
            await room.send_to_wingmen(code_payload)

        # 7. Ping/Pong for keepalive & latency check
        elif msg_type == "ping":
            await ws.send_text(json.dumps({"type": "pong", "time": data.get("time")}))

    async def notify_screen_status(self, session_code: str, status: Dict[str, Any]) -> None:
        """Broadcasts screen-share availability & control status to Wingmen on the main WS."""
        room = self.get_room(session_code.strip().upper())
        if room:
            await room.send_to_wingmen({"type": "screen_status", **status})

    async def notify_remote_control_state(self, session_code: str, active: bool, controller_name: str = "") -> None:
        """Notifies Stealth Overlay(s) when Wingman remote control starts/stops (for Auto-Ghost coordination)."""
        room = self.get_room(session_code.strip().upper())
        if room:
            await room.send_to_runners({
                "type": "remote_control_state",
                "active": active,
                "controller_name": controller_name,
            })

hub = ConnectionHub()
