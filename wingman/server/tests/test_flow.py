import asyncio
import json
import httpx
import websockets
import uvicorn
import threading
import time

SERVER_URL = "http://127.0.0.1:8420"
WS_URL = "ws://127.0.0.1:8420"

async def run_integration_test():
    print("[Test] 1. Checking /api/network-info...")
    async with httpx.AsyncClient() as client:
        res = await client.get(f"{SERVER_URL}/api/network-info")
        assert res.status_code == 200, f"Expected 200, got {res.status_code}"
        net_info = res.json()
        print(f"       Detected IP: {net_info['primary_ip']}, Port: {net_info['port']}")

        print("[Test] 2. Registering Runner session via /api/sessions/register...")
        res = await client.post(f"{SERVER_URL}/api/sessions/register", json={"runner_os": "ubuntu", "runner_name": "UbuntuRunner"})
        assert res.status_code == 200
        session_data = res.json()
        code = session_data["session_code"]
        print(f"       Registered Session Code: {code}")

    print("[Test] 3. Connecting Stealth Overlay & Wingman WebSockets...")
    runner_ws_url = f"{WS_URL}/ws/{code}/overlay?name=Runner&os=ubuntu"
    wingman_ws_url = f"{WS_URL}/ws/{code}/wingman?name=WingmanA"

    async with websockets.connect(runner_ws_url) as runner_ws, websockets.connect(wingman_ws_url) as wingman_ws:
        # Read welcome messages
        runner_welcome = json.loads(await runner_ws.recv())
        assert runner_welcome["type"] == "welcome"
        print(f"       Runner connected: {runner_welcome['role']}")

        wingman_welcome = json.loads(await wingman_ws.recv())
        assert wingman_welcome["type"] == "welcome"
        print(f"       Wingman connected: {wingman_welcome['role']}")

        # Read roster update on runner side
        roster_update = json.loads(await runner_ws.recv())
        assert roster_update["type"] == "roster_update"
        print("       Roster synced across peers ✓")

        print("[Test] 4. Wingman transmitting answer to Runner...")
        test_answer = {
            "type": "send_answer",
            "text": "For two sum, store complements in a hash map for O(N) lookup.",
            "answer_type": "approach"
        }
        await wingman_ws.send(json.dumps(test_answer))

        # Runner should receive the answer
        received_by_runner = json.loads(await runner_ws.recv())
        assert received_by_runner["type"] == "new_answer"
        assert received_by_runner["text"] == test_answer["text"]
        print(f"       Runner received answer: '{received_by_runner['text']}' ✓")

        print("[Test] 5. Wingman firing emergency signal 'DONT_ANSWER'...")
        test_signal = {
            "type": "signal",
            "signal_type": "DONT_ANSWER",
            "message": "Wait, let them finish explaining requirements!"
        }
        await wingman_ws.send(json.dumps(test_signal))

        # Runner should receive signal alert
        received_signal = json.loads(await runner_ws.recv())
        assert received_signal["type"] == "signal_alert"
        assert received_signal["signal_type"] == "DONT_ANSWER"
        print(f"       Runner received emergency signal: {received_signal['signal_type']} ✓")

    print("[Test] 6. Verifying DuckDB persistence via /api/sessions/{code}/history...")
    async with httpx.AsyncClient() as client:
        res = await client.get(f"{SERVER_URL}/api/sessions/{code}/history")
        assert res.status_code == 200
        history = res.json()
        assert len(history["answers"]) >= 1, "Answers not found in DuckDB"
        assert len(history["signals"]) >= 1, "Signals not found in DuckDB"
        print(f"       DuckDB verified: {len(history['answers'])} answers, {len(history['signals'])} signals persisted ✓")

    print("[Test] ALL INTEGRATION TESTS PASSED PERFECTLY! 🔥")

if __name__ == "__main__":
    asyncio.run(run_integration_test())
