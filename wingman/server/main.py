import os
import sys
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Query, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse

from server.config import load_config
from server.discovery import broadcaster
from server.ws.hub import hub
from server.ws.screen_hub import screen_hub
from server.routes.sessions import router as sessions_router
from server.routes.ai_chat import router as ai_router
from server.utils.network import get_local_ip

config = load_config()
if "--no-ssl" in sys.argv:
    config.server.ssl_enabled = False
elif "--ssl" in sys.argv:
    config.server.ssl_enabled = True

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: start mDNS discovery & connect DB inside worker process
    local_ip = get_local_ip()
    port = config.server.port
    scheme = "https" if config.server.ssl_enabled else "http"
    print("=" * 60)
    print(" 🔥 CRACKER — WINGMAN HUB STARTING")
    print(f" Wingman Local URL:  {scheme}://127.0.0.1:{port}")
    print(f" Wingman LAN URL:    {scheme}://{local_ip}:{port}")
    print(f" Runner Connect Host: {local_ip}:{port}")
    if scheme == "http":
        print(f" Multi-device Flag:  chrome://flags/#unsafely-treat-insecure-origin-as-secure")
    print("=" * 60)
    
    # Initialize DuckDB inside worker
    from server.db.database import db
    db._init_db()

    broadcaster.start(port)
    yield
    # Shutdown: stop mDNS discovery & close DB
    broadcaster.stop()
    db.close()
    print("[Server] Shutdown complete.")

app = FastAPI(title="CRACKER Backend", version="1.0.0", lifespan=lifespan)

# CORS configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.server.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# API Routers
app.include_router(sessions_router)
app.include_router(ai_router)

# WebSocket Endpoint
@app.websocket("/ws/{session_code}/{role}")
async def websocket_endpoint(
    websocket: WebSocket,
    session_code: str,
    role: str,
    name: str = Query(default=""),
    os_name: str = Query(default="", alias="os"),
):
    code = session_code.strip().upper()
    role_normalized = role.strip().lower()
    if role_normalized not in ["runner", "wingman", "overlay"]:
        role_normalized = "wingman"
    
    # Pass exact normalized role (runner, overlay, wingman) and OS metadata so hub tracks Runner devices
    await hub.handle_connect(websocket, code, role_normalized, name, os_name=os_name)
    try:
        while True:
            data = await websocket.receive_text()
            await hub.process_message(websocket, code, data)
    except WebSocketDisconnect:
        await hub.handle_disconnect(websocket, code)
    except Exception as e:
        print(f"[WebSocket Error] {e}")
        await hub.handle_disconnect(websocket, code)

# Dedicated High-Throughput Screen Sharing & Remote Control WebSocket Endpoint
@app.websocket("/ws/screen/{session_code}/{role}")
async def screen_websocket_endpoint(
    websocket: WebSocket,
    session_code: str,
    role: str,
    name: str = Query(default=""),
    os_name: str = Query(default="", alias="os"),
    h264: int = Query(default=0),
    auto_accept: int = Query(default=0),
    auto_control: int = Query(default=0),
):
    code = session_code.strip().upper()
    role_normalized = role.strip().lower()
    if role_normalized not in ("screen_agent", "agent", "runner", "wingman"):
        role_normalized = "wingman"

    await screen_hub.handle_connect(
        websocket,
        code,
        role_normalized,
        name=name,
        os_name=os_name,
        supports_h264=bool(h264),
        auto_accept=bool(auto_accept),
        auto_control=bool(auto_control),
    )
    try:
        while True:
            msg = await websocket.receive()
            msg_type = msg.get("type")
            if msg_type == "websocket.disconnect":
                break
            if msg.get("bytes") is not None:
                await screen_hub.process_binary_frame(websocket, code, msg["bytes"])
            elif msg.get("text") is not None:
                await screen_hub.process_text_message(websocket, code, msg["text"])
    except WebSocketDisconnect:
        pass
    except Exception as e:
        print(f"[ScreenWS Error] {e}")
    finally:
        await screen_hub.handle_disconnect(websocket, code, role_normalized)

# Static frontend assets (if web/dist exists)
dist_dir = Path(__file__).resolve().parent.parent / "web" / "dist"
if dist_dir.exists():
    app.mount("/assets", StaticFiles(directory=dist_dir / "assets"), name="assets")

    @app.get("/{full_path:path}")
    async def serve_frontend(full_path: str):
        if full_path.startswith("api/") or full_path == "api":
            raise HTTPException(status_code=404, detail="API endpoint not found")
        file_path = dist_dir / full_path
        if file_path.exists() and file_path.is_file():
            return FileResponse(file_path)
        # SPA fallback to index.html
        return FileResponse(dist_dir / "index.html")

if __name__ == "__main__":
    import uvicorn
    import sys
    should_reload = "--reload" in sys.argv
    use_ssl = ("--no-ssl" not in sys.argv) and ("--ssl" in sys.argv or config.server.ssl_enabled)

    ssl_kwargs = {}
    if use_ssl:
        from server.utils.ssl import ensure_ssl_certificates
        cert_path, key_path = ensure_ssl_certificates()
        config.server.ssl_enabled = True
        ssl_kwargs = {
            "ssl_keyfile": str(key_path),
            "ssl_certfile": str(cert_path),
        }

    uvicorn.run(
        "server.main:app",
        host=config.server.host,
        port=config.server.port,
        reload=should_reload,
        reload_dirs=["server"] if should_reload else None,
        ws_per_message_deflate=False,
        **ssl_kwargs,
    )
