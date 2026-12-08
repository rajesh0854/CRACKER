import asyncio
import json
import socket
import struct
import subprocess
import sys
import time
import httpx
import websockets

TEST_PORT = 8425
SERVER_URL = f"http://127.0.0.1:{TEST_PORT}"
WS_URL = f"ws://127.0.0.1:{TEST_PORT}"


def is_port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def ensure_server_running():
    if is_port_in_use(TEST_PORT):
        return None
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "server.main:app",
            "--port",
            str(TEST_PORT),
            "--host",
            "127.0.0.1",
            "--log-level",
            "warning",
        ],
        cwd="/datadisk/CRACKER/wingman",
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(120):
        if is_port_in_use(TEST_PORT):
            time.sleep(0.4)
            return proc
        time.sleep(0.1)
    raise RuntimeError(f"Failed to start test server on port {TEST_PORT}")


async def recv_json_of_type(ws, expected_type: str, timeout: float = 5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        raw = await asyncio.wait_for(ws.recv(), timeout=max(0.1, deadline - time.time()))
        if isinstance(raw, bytes):
            continue
        msg = json.loads(raw)
        if msg.get("type") == expected_type:
            return msg
    raise AssertionError(f"Timed out waiting for message type={expected_type}")


async def test_screen_share_hub():
    server_proc = ensure_server_running()
    try:
        print("=" * 60)
        print(" 🖥️  RUNNING SCREEN SHARING & REMOTE CONTROL HUB TESTS")
        print("=" * 60)

        async with httpx.AsyncClient(timeout=15.0) as client:
            # 1. Register Runner session
            reg = await client.post(
                f"{SERVER_URL}/api/sessions/register",
                json={"runner_os": "ubuntu", "runner_name": "UbuntuRunner", "capabilities": ["screen", "control"]},
            )
            assert reg.status_code == 200
            code = reg.json()["session_code"]
            print(f"[1] Registered session {code}")

            # 2. Connect Overlay + Wingman on main WS, and Screen Agent on /ws/screen
            overlay_ws_url = f"{WS_URL}/ws/{code}/overlay?name=Runner&os=ubuntu"
            wingman_ws_url = f"{WS_URL}/ws/{code}/wingman?name=Wingman1"
            agent_ws_url = f"{WS_URL}/ws/screen/{code}/screen_agent?name=UbuntuScreen&os=ubuntu"
            viewer1_ws_url = f"{WS_URL}/ws/screen/{code}/wingman?name=Wingman1&h264=1"
            viewer2_ws_url = f"{WS_URL}/ws/screen/{code}/wingman?name=Wingman2&h264=0"

            async with websockets.connect(overlay_ws_url) as ov_ws, \
                       websockets.connect(wingman_ws_url) as wm_main_ws, \
                       websockets.connect(agent_ws_url) as ag_ws:
                _ = json.loads(await ov_ws.recv())  # welcome
                _ = json.loads(await wm_main_ws.recv())  # welcome
                ag_welcome = json.loads(await ag_ws.recv())
                assert ag_welcome["type"] == "screen_agent_welcome"

                # Agent sends screen_offer
                await ag_ws.send(json.dumps({
                    "type": "screen_offer",
                    "os": "ubuntu",
                    "name": "Ubuntu Stealth Screen",
                    "codecs": ["h264", "webp", "jpeg"],
                    "can_control": True,
                    "displays": [
                        {
                            "id": 0,
                            "name": "Primary",
                            "width": 1920,
                            "height": 1080,
                            "logical_width": 1920,
                            "logical_height": 1080,
                            "scale": 1.0,
                            "origin_x": 0,
                            "origin_y": 0,
                            "primary": True,
                        }
                    ],
                }))

                # Main WS Wingman should get screen_status(available=True, streaming=False) with display metadata
                st = await recv_json_of_type(wm_main_ws, "screen_status")
                while not st.get("displays"):
                    st = await recv_json_of_type(wm_main_ws, "screen_status")
                assert st["available"] is True and st["streaming"] is False
                assert len(st["displays"]) == 1
                print("[2] Main WS Wingman received screen_offer status (Armed Standby)")

                # /api/sessions/active should report screen_available=True
                active = (await client.get(f"{SERVER_URL}/api/sessions/active")).json()["sessions"]
                match = [s for s in active if s["session_code"] == code]
                assert match and match[0]["screen_available"] is True
                print("[3] /api/sessions/active reports screen_available=True")

                # 3. Wingman 1 connects and accepts share (supports H.264 -> negotiated h264)
                async with websockets.connect(viewer1_ws_url) as v1_ws:
                    v1_welcome = json.loads(await v1_ws.recv())
                    assert v1_welcome["type"] == "screen_welcome"
                    v1_id = v1_welcome["viewer_id"]

                    await v1_ws.send(json.dumps({"type": "accept_share", "preset": "crisp", "supports_h264": True}))
                    start_cmd = await recv_json_of_type(ag_ws, "start_stream")
                    assert start_cmd["codec"] == "h264"
                    assert start_cmd["preset"] == "crisp"
                    print("[4] Wingman 1 accepted -> Agent received start_stream(codec=h264)")

                    # 4. Binary frame relay
                    payload = b"\x00\x00\x00\x01\x67FAKE_H264_IDR_FRAME"
                    frame = struct.pack("<BBBBHHII", 0x53, 1, 0x01, 0, 1920, 1080, 1, 12345) + payload
                    await ag_ws.send(frame)
                    # Drain JSON status until binary frame arrives
                    got_bin = None
                    for _ in range(5):
                        msg = await asyncio.wait_for(v1_ws.recv(), timeout=3.0)
                        if isinstance(msg, bytes):
                            got_bin = msg
                            break
                    assert got_bin == frame
                    print("[5] Binary H.264 frame relayed end-to-end intact")

                    # 4b. ROI Focus configuration & Dirty-Tile Batch (CODEC_TILE_BATCH = 4) binary relay
                    await v1_ws.send(json.dumps({
                        "type": "configure_stream",
                        "roi": {"nx": 0.1, "ny": 0.1, "nw": 0.6, "nh": 0.7},
                    }))
                    roi_cfg = await recv_json_of_type(ag_ws, "configure_stream")
                    assert roi_cfg.get("roi") and abs(roi_cfg["roi"]["nw"] - 0.6) < 0.01
                    tile_payload = struct.pack("<HBB", 1, 2, 0) + struct.pack("<HHHHI", 128, 128, 128, 128, 4) + b"JPEG"
                    tile_frame = struct.pack("<BBBBHHII", 0x53, 4, 0x01, 0, 1440, 900, 2, 12350) + tile_payload
                    await ag_ws.send(tile_frame)
                    got_tile = None
                    for _ in range(5):
                        msg = await asyncio.wait_for(v1_ws.recv(), timeout=3.0)
                        if isinstance(msg, bytes):
                            got_tile = msg
                            break
                    assert got_tile == tile_frame
                    print("[5.5] ROI Focus config & CODEC_TILE_BATCH (4) binary frame relayed intact")

                    # 5. Take Control -> Auto-Ghost notified on Stealth Overlay + input forwarded
                    await v1_ws.send(json.dumps({"type": "take_control"}))
                    granted = await recv_json_of_type(ag_ws, "control_granted")
                    assert granted["controller_id"] == v1_id
                    ov_ghost = await recv_json_of_type(ov_ws, "remote_control_state")
                    assert ov_ghost["active"] is True
                    print("[6] Take Control granted -> Stealth Overlay received Auto-Ghost ON")

                    # Send mouse click input from Wingman 1
                    await v1_ws.send(json.dumps({
                        "type": "input",
                        "kind": "mouse_click",
                        "nx": 0.5,
                        "ny": 0.5,
                        "button": "left",
                        "action": "down",
                    }))
                    inp = await recv_json_of_type(ag_ws, "input")
                    assert inp["kind"] == "mouse_click" and inp["nx"] == 0.5
                    print("[7] Controller input event forwarded to Screen Agent")

                    # 6. Second Wingman (without H.264) joins: codec downgrades to webp, unauthorized input dropped, handoff works
                    async with websockets.connect(viewer2_ws_url) as v2_ws:
                        _ = json.loads(await v2_ws.recv())
                        await v2_ws.send(json.dumps({"type": "accept_share", "supports_h264": False}))
                        cfg_cmd = await recv_json_of_type(ag_ws, "configure_stream")
                        assert cfg_cmd["codec"] == "webp"
                        print("[8] Multi-viewer codec negotiation downgraded cleanly to webp")

                        # Unauthorized input from Wingman 2 must be ignored
                        await v2_ws.send(json.dumps({"type": "input", "kind": "key", "code": "KeyA", "action": "down"}))
                        await v1_ws.send(json.dumps({"type": "input", "kind": "key", "code": "KeyB", "action": "down"}))
                        inp2 = await recv_json_of_type(ag_ws, "input")
                        assert inp2["code"] == "KeyB", f"Expected KeyB from controller, got {inp2}"
                        print("[9] Single-controller mutex blocked non-controller input")

                        # Wingman 2 takes over control
                        await v2_ws.send(json.dumps({"type": "take_control"}))
                        rel_keys = await recv_json_of_type(ag_ws, "release_all_keys")
                        assert rel_keys["reason"] == "handoff"
                        v1_rev = await recv_json_of_type(v1_ws, "control_revoked")
                        assert "Wingman2" in v1_rev["reason"]
                        ov_handoff = await recv_json_of_type(ov_ws, "remote_control_state")
                        assert ov_handoff["active"] is True and ov_handoff["controller_name"] == "Wingman2"
                        print("[10] Atomic control handoff released held keys & notified previous controller")

                        # Ghost-Type & Clipboard Sync forwarding
                        await v2_ws.send(json.dumps({
                            "type": "ghost_type",
                            "text": "def solve(x):\n    return x * 2",
                            "delay_ms": 10,
                            "strip_leading_indent": False,
                        }))
                        gt_cmd = await recv_json_of_type(ag_ws, "ghost_type")
                        assert "def solve(x):" in gt_cmd["text"]
                        await v2_ws.send(json.dumps({
                            "type": "clipboard_set",
                            "text": "copied_snippet",
                            "auto_paste": True,
                        }))
                        cb_cmd = await recv_json_of_type(ag_ws, "clipboard_set")
                        assert cb_cmd["text"] == "copied_snippet" and cb_cmd["auto_paste"] is True
                        print("[10.5] Ghost-Type & Clipboard Sync commands routed to Screen Agent")

                        # Runner panic revoke
                        await ag_ws.send(json.dumps({"type": "runner_revoke_control"}))
                        v2_rev = await recv_json_of_type(v2_ws, "control_revoked")
                        assert v2_rev["reason"] == "revoked_by_runner"
                        ov_ghost_off = await recv_json_of_type(ov_ws, "remote_control_state")
                        assert ov_ghost_off["active"] is False
                        print("[11] Runner panic revoke released control & restored Stealth Overlay Ghost state")

                # When all viewers disconnect, agent must get stop_stream (returns to zero-CPU standby)
                stop_cmd = await recv_json_of_type(ag_ws, "stop_stream")
                assert stop_cmd["type"] == "stop_stream"
                print("[12] All viewers left -> Agent received stop_stream (Armed Standby)")

            # 7. Real Ubuntu screen_agent.py headless protocol smoke test against live Hub
            res = subprocess.run(
                [
                    sys.executable,
                    "/datadisk/CRACKER/runner/ubuntu/screen_agent.py",
                    "--host", f"127.0.0.1:{TEST_PORT}",
                    "--headless-test",
                    "--timeout", "1.5",
                ],
                capture_output=True,
                text=True,
                timeout=10,
            )
            assert res.returncode == 0, f"screen_agent.py headless test failed:\n{res.stdout}\n{res.stderr}"
            assert "[ScreenHeadlessTest] PASS" in res.stdout
            print(f"[13] Real Ubuntu screen_agent.py headless test passed: {res.stdout.strip().splitlines()[-1]}")

            # 8. Snap-to-AI endpoint input validation check
            snap_res = await client.post(
                f"{SERVER_URL}/api/ai/analyze-screen",
                json={"image_base64": "", "mode": "coding", "language": "python"},
            )
            assert snap_res.status_code == 200
            assert "error" in snap_res.json()
            print("[14] /api/ai/analyze-screen endpoint reachable & validated")

        print("=" * 60)
        print(" ✅ ALL SCREEN SHARE HUB TESTS PASSED!")
        print("=" * 60)
    finally:
        if server_proc:
            server_proc.terminate()
            server_proc.wait()


if __name__ == "__main__":
    asyncio.run(test_screen_share_hub())
