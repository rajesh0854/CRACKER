import sys
import random
import uuid
import json
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from typing import List, Optional
from server.config import load_config
from server.utils.network import get_local_ip, get_all_interfaces, generate_qr_base64
from server.db.database import db
from server.db.analytics import analytics_engine
from server.ws.hub import hub
from server.ws.screen_hub import screen_hub

router = APIRouter(prefix="/api", tags=["sessions"])

class CreateSessionRequest(BaseModel):
    custom_code: Optional[str] = None
    runner_name: Optional[str] = "Candidate"
    admin_password: Optional[str] = None
    protocol: Optional[str] = None

class RegisterRunnerSessionRequest(BaseModel):
    runner_id: Optional[str] = None
    runner_os: str = "unknown"
    runner_name: Optional[str] = None
    custom_code: Optional[str] = None
    protocol: Optional[str] = None
    capabilities: Optional[List[str]] = None

def _is_ssl_request(request: Request, protocol_override: Optional[str] = None) -> bool:
    config = load_config()
    return (
        protocol_override == "https"
        or request.url.scheme == "https"
        or request.headers.get("x-forwarded-proto") == "https"
        or "--ssl" in sys.argv
        or config.server.ssl_enabled
    )

def _generate_unique_code() -> str:
    """Generates a collision-safe 4-digit session code checking active rooms and DuckDB."""
    for _ in range(100):
        candidate = str(random.randint(1000, 9999))
        if hub.get_room(candidate) is not None:
            continue
        if db.conn:
            try:
                existing = db.conn.execute(
                    "SELECT 1 FROM sessions WHERE session_code = ?",
                    [candidate]
                ).fetchone()
                if existing:
                    continue
            except Exception:
                pass
        return candidate
    return str(random.randint(1000, 9999))

class AdminVerifyRequest(BaseModel):
    password: str

class CustomSignalRequest(BaseModel):
    id: Optional[str] = None
    type: str
    label: str
    short_label: Optional[str] = None
    hotkey: Optional[str] = None
    color: Optional[str] = "#3b82f6"
    description: Optional[str] = None

class VerdictUpdateRequest(BaseModel):
    verdict: Optional[str] = None

class ManualVerdictRequest(BaseModel):
    verdict: str
    note: Optional[str] = ""

@router.get("/health")
def health_check():
    return {"status": "ok", "service": "synchub", "version": "1.0.0"}

@router.get("/network-info")
def get_network_info(request: Request):
    config = load_config()
    local_ip = get_local_ip()
    port = config.server.port
    interfaces = get_all_interfaces()

    is_ssl = (
        request.url.scheme == "https"
        or request.headers.get("x-forwarded-proto") == "https"
        or "--ssl" in sys.argv
        or config.server.ssl_enabled
    )
    protocol = "https" if is_ssl else "http"
    base_url = f"{protocol}://{local_ip}:{port}"
    http_url = f"http://{local_ip}:{port}"
    https_url = f"https://{local_ip}:{port}"
    qr_code = generate_qr_base64(base_url)

    return {
        "primary_ip": local_ip,
        "port": port,
        "base_url": base_url,
        "http_url": http_url,
        "https_url": https_url,
        "ssl_enabled": is_ssl,
        "interfaces": interfaces,
        "qr_code": qr_code,
    }

@router.post("/admin/verify")
def verify_admin(req: AdminVerifyRequest):
    config = load_config(force_reload=True)
    expected_password = config.admin.password if hasattr(config, "admin") else "root"
    if req.password == expected_password:
        return {"status": "ok", "authenticated": True}
    raise HTTPException(status_code=401, detail="Invalid admin password")

@router.post("/sessions/register")
def register_runner_session(req: RegisterRunnerSessionRequest, request: Request):
    """Zero-prompt deterministic registration endpoint for OS-native Runner overlays (macOS / Ubuntu)."""
    config = load_config(force_reload=True)
    local_ip = get_local_ip()
    port = config.server.port
    protocol = "https" if _is_ssl_request(request, req.protocol) else "http"

    raw_id = (req.runner_id or req.custom_code or "").strip()
    if raw_id:
        code = raw_id.upper()
    else:
        code = _generate_unique_code()

    clean_os = (req.runner_os or "unknown").strip().lower()
    clean_name = (req.runner_name or f"Runner ({clean_os})").strip()
    session_id = str(uuid.uuid4())
    network_info = json.dumps({
        "ip": local_ip,
        "port": port,
        "protocol": protocol,
        "runner_os": clean_os,
        "runner_name": clean_name,
    })
    db.record_session(session_id, code, network_info)

    room = hub.get_or_create_room(code)
    if clean_os and clean_os != "unknown":
        room.runner_os = clean_os
    if clean_name:
        room.runner_name = clean_name

    wingman_url = f"{protocol}://{local_ip}:{port}/wingman?session={code}"

    return {
        "session_id": session_id,
        "runner_id": code,
        "session_code": code,
        "runner_os": clean_os,
        "runner_name": clean_name,
        "ws_path": f"/ws/{code}/overlay",
        "wingman_url": wingman_url,
        "local_ip": local_ip,
        "port": port,
        "protocol": protocol,
    }

@router.get("/sessions/active")
def list_active_sessions():
    """Returns ONLY live, currently connected Runner sessions (overlay and/or screen agent) for 1-click Wingman connect."""
    all_codes = set(hub.rooms.keys()) | set(screen_hub.rooms.keys())
    sessions = []
    for code in all_codes:
        room = hub.rooms.get(code)
        sroom = screen_hub.rooms.get(code)
        overlay_connected = bool(room and (room.overlays or room.runners))
        screen_available = bool(sroom and sroom.has_agent)
        runner_connected = overlay_connected or screen_available

        # Strict live-presence filter: never show disconnected/zombie sessions
        if not runner_connected:
            continue

        wingmen_count = len(room.wingmen) if room else 0
        screen_streaming = bool(sroom and sroom.has_agent and sroom.streaming)
        screen_controlling = bool(sroom and sroom.controller_ws is not None)
        runner_os = (
            (room.runner_os if room and room.runner_os else "")
            or (sroom.agent_info.get("os", "") if sroom else "")
            or "unknown"
        )
        runner_name = (
            (room.runner_name if room and getattr(room, "runner_name", "") else "")
            or (sroom.agent_info.get("name", "") if sroom else "")
            or f"Runner ({runner_os})"
        )
        created_at = room.created_at if room else (sroom.created_at if sroom else 0)
        sessions.append({
            "runner_id": code,
            "session_code": code,
            "runner_name": runner_name,
            "runner_os": runner_os,
            "overlay_connected": overlay_connected,
            "runner_connected": True,
            "wingmen_count": wingmen_count,
            "participants_count": (len(room.participants) if room else 0),
            "screen_available": screen_available,
            "screen_streaming": screen_streaming,
            "screen_controlling": screen_controlling,
            "created_at": created_at,
        })
    sessions.sort(key=lambda s: -s["created_at"])
    return {"sessions": sessions}

@router.post("/sessions/create")
def create_session(req: CreateSessionRequest, request: Request):
    config = load_config(force_reload=True)
    expected_password = config.admin.password if hasattr(config, "admin") else "root"
    if req.admin_password is not None and req.admin_password != expected_password:
        raise HTTPException(status_code=401, detail="Unauthorized: Invalid admin password")

    local_ip = get_local_ip()
    port = config.server.port
    protocol = "https" if _is_ssl_request(request, req.protocol) else "http"

    if req.custom_code and req.custom_code.strip():
        code = req.custom_code.strip().upper()
    else:
        code = _generate_unique_code()

    session_id = str(uuid.uuid4())
    network_info = json.dumps({"ip": local_ip, "port": port, "protocol": protocol})
    db.record_session(session_id, code, network_info)

    wingman_url = f"{protocol}://{local_ip}:{port}/wingman"
    wingman_qr = generate_qr_base64(wingman_url)

    return {
        "session_id": session_id,
        "session_code": code,
        "wingman_url": wingman_url,
        "wingman_qr": wingman_qr,
        "local_ip": local_ip,
        "port": port,
        "protocol": protocol,
    }

@router.get("/signals")
def get_signals():
    signals = db.get_custom_signals()
    return {"signals": signals}

@router.post("/signals")
def create_or_update_signal(req: CustomSignalRequest):
    sig = db.add_custom_signal(
        sig_type=req.type,
        label=req.label,
        short_label=req.short_label or req.label,
        hotkey=req.hotkey or "",
        color=req.color or "#3b82f6",
        description=req.description or "",
        sig_id=req.id,
    )
    return {"status": "ok", "signal": sig}

@router.delete("/signals/{sig_type}")
def delete_signal(sig_type: str):
    success = db.delete_custom_signal(sig_type)
    return {"status": "deleted" if success else "not_found", "type": sig_type}

@router.get("/sessions/{code}")
def get_session(code: str):
    clean_code = code.upper().strip()
    room = hub.get_room(clean_code)
    sroom = screen_hub.get_room(clean_code)

    session_row = None
    if db.conn:
        try:
            session_row = db.conn.execute(
                "SELECT id, session_code, status, started_at FROM sessions WHERE session_code = ?",
                [clean_code]
            ).fetchone()
        except Exception as e:
            print(f"[Database Error] get_session check: {e}")

    exists = (room is not None) or (sroom is not None) or (session_row is not None)
    if not exists:
        raise HTTPException(status_code=404, detail="Session not found")

    is_active = (session_row[2] == 'active') if session_row else (room is not None or sroom is not None)

    return {
        "session_code": clean_code,
        "exists": exists,
        "active": is_active,
        "participants_count": len(room.participants) if room else 0,
        "roster": room.get_roster() if room else [],
        "screen_status": screen_hub.get_room_status(clean_code),
    }

@router.get("/sessions/{code}/history")
def get_session_history(code: str):
    if not db.conn:
        return {"answers": [], "signals": []}
    
    clean_code = code.upper()
    answers = db.conn.execute(
        "SELECT id, session_code, sender_role, sender_name, answer_text, answer_type, created_at, verdict FROM answers_sent WHERE session_code = ? ORDER BY created_at ASC",
        [clean_code]
    ).fetchall()

    signals = db.conn.execute(
        "SELECT id, session_code, sender_name, signal_type, message, created_at FROM signals_sent WHERE session_code = ? ORDER BY created_at ASC",
        [clean_code]
    ).fetchall()

    return {
        "session_code": clean_code,
        "answers": [
            {
                "id": a[0],
                "session_code": a[1],
                "sender_role": a[2],
                "sender_name": a[3],
                "text": a[4],
                "answer_type": a[5],
                "created_at": str(a[6]),
                "verdict": a[7],
            }
            for a in answers
        ],
        "signals": [
            {
                "id": s[0],
                "session_code": s[1],
                "sender_name": s[2],
                "signal_type": s[3],
                "message": s[4],
                "created_at": str(s[5]),
            }
            for s in signals
        ],
    }

@router.patch("/sessions/{code}/answers/{answer_id}/verdict")
def update_answer_verdict(code: str, answer_id: str, req: VerdictUpdateRequest):
    if req.verdict not in ("correct", "wrong", None):
        raise HTTPException(status_code=400, detail="verdict must be 'correct', 'wrong', or null")
    clean_code = code.upper().strip()
    ok = db.set_answer_verdict(answer_id, clean_code, req.verdict)
    if not ok:
        raise HTTPException(status_code=500, detail="Failed to persist answer verdict")
    room = hub.get_room(clean_code)
    if room:
        for item in room.message_history:
            if item.get("id") == answer_id:
                item["verdict"] = req.verdict
                break
    return {
        "status": "ok",
        "session_code": clean_code,
        "answer_id": answer_id,
        "verdict": req.verdict,
    }

@router.post("/sessions/{code}/verdicts")
def add_manual_verdict(code: str, req: ManualVerdictRequest):
    if req.verdict not in ("correct", "wrong"):
        raise HTTPException(status_code=400, detail="verdict must be 'correct' or 'wrong'")
    clean_code = code.upper().strip()
    entry = db.log_manual_verdict(clean_code, req.verdict, req.note or "")
    if not entry:
        raise HTTPException(status_code=500, detail="Failed to log manual verdict")
    return {"status": "ok", "entry": entry}

@router.post("/sessions/{code}/end")
async def end_session(code: str):
    clean_code = code.upper()
    if db.conn:
        db.conn.execute(
            "UPDATE sessions SET status = 'ended', ended_at = CURRENT_TIMESTAMP WHERE session_code = ?",
            [clean_code]
        )
    report = await analytics_engine.generate_session_report(clean_code)
    # Broadcast session ended to all participants
    room = hub.get_room(clean_code)
    if room:
        await room.broadcast({"type": "session_ended", "report": report})
    return report

@router.get("/sessions/{code}/analytics")
async def get_session_analytics(code: str):
    clean_code = code.upper()
    report = await analytics_engine.generate_session_report(clean_code)
    return report
