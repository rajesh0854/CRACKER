import asyncio
import json
import urllib.parse
from typing import Callable, Optional
import websockets
from server.config import load_config

class DeepgramLiveSession:
    """Manages an active real-time streaming STT session with Deepgram."""

    def __init__(self, on_transcript: Callable[[str, str, bool], None], sample_rate: int = 16000):
        self.config = load_config()
        self.api_key = self.config.api_keys.deepgram.strip()
        self.on_transcript = on_transcript
        self.sample_rate = sample_rate
        self.ws: Optional[websockets.WebSocketClientProtocol] = None
        self._receive_task: Optional[asyncio.Task] = None
        self.is_connected = False
        self._connect_lock = asyncio.Lock()
        self._is_connecting = False

    async def connect(self) -> bool:
        if not self.api_key or self.api_key.startswith("YOUR_"):
            print("[Deepgram] No API key provided in config.yaml. Running in local simulation mode.")
            return False

        if self.is_connected:
            return True

        if self._is_connecting:
            return False

        async with self._connect_lock:
            if self.is_connected:
                return True
            self._is_connecting = True
            try:
                params = {
                    "model": self.config.deepgram.model,
                    "language": self.config.deepgram.language,
                    "smart_format": "true" if self.config.deepgram.smart_format else "false",
                    "punctuate": "true" if self.config.deepgram.punctuate else "false",
                    "diarize": "true" if self.config.deepgram.diarize else "false",
                    "interim_results": "true" if self.config.deepgram.interim_results else "false",
                    "endpointing": str(self.config.deepgram.endpointing),
                    "encoding": "linear16",
                    "sample_rate": str(self.sample_rate),
                    "channels": "1",
                }

                query_string = urllib.parse.urlencode(params)
                uri = f"wss://api.deepgram.com/v1/listen?{query_string}"
                headers = {"Authorization": f"Token {self.api_key}"}

                self.ws = await websockets.connect(uri, additional_headers=headers)
                self.is_connected = True
                self._receive_task = asyncio.create_task(self._listen_loop())
                print("[Deepgram] Real-time STT WebSocket connected successfully.")
                return True
            except Exception as e:
                print(f"[Deepgram] Connection error: {e}")
                self.is_connected = False
                return False
            finally:
                self._is_connecting = False

    async def send_audio(self, pcm_bytes: bytes):
        if self.is_connected and self.ws:
            try:
                await self.ws.send(pcm_bytes)
            except Exception as e:
                print(f"[Deepgram] Send audio error: {e}")
                self.is_connected = False

    async def _listen_loop(self):
        try:
            while self.is_connected and self.ws:
                msg = await self.ws.recv()
                if not msg:
                    continue
                data = json.loads(msg)
                if data.get("type") == "Results":
                    channel = data.get("channel", {})
                    alternatives = channel.get("alternatives", [{}])
                    if alternatives:
                        transcript = alternatives[0].get("transcript", "").strip()
                        if transcript:
                            is_final = data.get("is_final", False)
                            # Speaker diarization info
                            words = alternatives[0].get("words", [])
                            speaker = "interviewer"
                            if words and "speaker" in words[0]:
                                speaker_id = words[0]["speaker"]
                                speaker = f"speaker_{speaker_id}"
                            
                            if self.on_transcript:
                                self.on_transcript(transcript, speaker, is_final)
        except websockets.exceptions.ConnectionClosed:
            print("[Deepgram] Connection closed.")
        except Exception as e:
            print(f"[Deepgram] Listen error: {e}")
        finally:
            self.is_connected = False

    async def close(self):
        self.is_connected = False
        if self._receive_task:
            self._receive_task.cancel()
        if self.ws:
            try:
                # Tell Deepgram stream is finished
                await self.ws.send(json.dumps({"type": "CloseStream"}))
                await self.ws.close()
            except Exception:
                pass
            self.ws = None
