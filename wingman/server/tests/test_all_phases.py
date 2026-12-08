import asyncio
import json
import base64
import socket
import subprocess
import sys
import time
import httpx
import websockets

TEST_PORT = 8422
SERVER_URL = f"http://127.0.0.1:{TEST_PORT}"
WS_URL = f"ws://127.0.0.1:{TEST_PORT}"

def is_port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(('127.0.0.1', port)) == 0

def ensure_server_running():
    if is_port_in_use(TEST_PORT):
        return None
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "server.main:app", "--port", str(TEST_PORT), "--host", "127.0.0.1", "--log-level", "warning"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(120):
        if is_port_in_use(TEST_PORT):
            time.sleep(0.5)
            return proc
        time.sleep(0.1)
    raise RuntimeError(f"Failed to auto-start CRACKER test server on port {TEST_PORT}")

async def test_full_pipeline():
    server_proc = ensure_server_running()

    try:
        print("=" * 60)
        print(" 🧪 RUNNING COMPLETE CRACKER END-TO-END VERIFICATION")
        print("=" * 60)

        async with httpx.AsyncClient(timeout=30.0) as client:
            # Step 1: Health & Network info
            print("[1] Checking Health & Auto-Discovery Network Info...")
            res = await client.get(f"{SERVER_URL}/api/network-info")
            assert res.status_code == 200
            net = res.json()
            assert "primary_ip" in net and "http_url" in net and "https_url" in net
            print(f"    ✓ Network IP detected: {net['primary_ip']}:{net['port']} (HTTP: {net['http_url']}, HTTPS: {net['https_url']})")

            # Step 2: AI Status & API Endpoints
            print("[2] Checking AI Assistant Endpoints...")
            ai_res = await client.get(f"{SERVER_URL}/api/ai/status")
            assert ai_res.status_code == 200
            ai_data = ai_res.json()
            print(f"    ✓ AI status checked: Configured={ai_data['configured']}, Model={ai_data['model']}")

            # Test solve coding endpoint
            code_res = await client.post(
                f"{SERVER_URL}/api/ai/solve-coding",
                json={"problem": "Reverse a Linked List", "language": "python"}
            )
            assert code_res.status_code == 200
            sol = code_res.json()
            assert "approach" in sol and "code" in sol
            print("    ✓ AI solve-coding endpoint operational")

            # Test multi-turn conversational memory follow-up (alternative approach)
            followup_code_res = await client.post(
                f"{SERVER_URL}/api/ai/solve-coding",
                json={
                    "problem": "Can you write the code using a different approach?",
                    "language": "python",
                    "history": [
                        {"role": "user", "content": "Reverse a Linked List"},
                        {"role": "model", "content": "Iterative solution", "code_context": sol.get("code", "")}
                    ]
                }
            )
            assert followup_code_res.status_code == 200
            sol_alt = followup_code_res.json()
            assert "approach" in sol_alt and "code" in sol_alt
            print("    ✓ AI multi-turn memory follow-up operational (alternative approach generated)")

            # Test quick answer with conversational memory
            qa_res = await client.post(
                f"{SERVER_URL}/api/ai/quick-answer",
                json={
                    "question": "Can you give a concrete example of CAP theorem in distributed systems?",
                    "history": [
                        {"role": "user", "content": "Explain CAP theorem."},
                        {"role": "model", "content": "CAP theorem states a distributed system can only guarantee two out of Consistency, Availability, and Partition tolerance."}
                    ]
                }
            )
            assert qa_res.status_code == 200
            assert "answer" in qa_res.json()
            print("    ✓ AI multi-turn quick-answer follow-up operational")

            # Test explain code endpoint
            explain_res = await client.post(
                f"{SERVER_URL}/api/ai/explain-code",
                json={"code": sol["code"], "question": "Why did you use an iterative approach?"}
            )
            assert explain_res.status_code == 200
            assert "explanation" in explain_res.json()
            print("    ✓ AI explain-code endpoint operational")

            # Step 2.4: System Prompts Configuration API
            print("[2.4] Checking System Prompts Configuration Endpoints...")
            prompts_res = await client.get(f"{SERVER_URL}/api/ai/prompts")
            assert prompts_res.status_code == 200
            p_data = prompts_res.json()
            assert "theory" in p_data and "coding" in p_data and "coding_sections" in p_data
            assert "approach" in p_data["coding_sections"] and "code" in p_data["coding_sections"]
            save_p_res = await client.post(
                f"{SERVER_URL}/api/ai/prompts",
                json={
                    "theory_prompt": p_data["theory"],
                    "coding_prompt": p_data["coding"],
                    "coding_sections": {"approach": True, "code": True, "complexity": False, "script": False}
                }
            )
            assert save_p_res.status_code == 200
            updated_p_res = await client.get(f"{SERVER_URL}/api/ai/prompts")
            assert updated_p_res.json()["coding_sections"]["complexity"] is False
            # Restore all sections to True so subsequent operations and sessions have full capabilities
            await client.post(
                f"{SERVER_URL}/api/ai/prompts",
                json={
                    "theory_prompt": p_data["theory"],
                    "coding_prompt": p_data["coding"],
                    "coding_sections": {"approach": True, "code": True, "complexity": True, "script": True}
                }
            )
            print("    ✓ AI System Prompts configuration API operational (theory, coding & sections persisted)")

            # Step 2.5: Verify Legacy Overlay API Removed & Runner Registration Available
            print("[2.5] Verifying Decoupled Runner Registration & Legacy Overlay Removal...")
            ov_res = await client.get(f"{SERVER_URL}/api/overlay/status")
            assert ov_res.status_code == 404, f"Expected 404 for removed /api/overlay/status, got {ov_res.status_code}"
            reg_res = await client.post(
                f"{SERVER_URL}/api/sessions/register",
                json={"runner_os": "macos", "runner_name": "MacRunner"}
            )
            assert reg_res.status_code == 200
            reg_info = reg_res.json()
            code = reg_info["session_code"]
            active_res = await client.get(f"{SERVER_URL}/api/sessions/active")
            assert active_res.status_code == 200
            assert any(s["session_code"] == code and s["runner_os"] == "macos" for s in active_res.json()["sessions"])
            print(f"    ✓ Runner registered session {code} (macOS) & legacy /api/overlay/* removed")

            # Step 2.6: Custom Signals API
            print("[2.6] Checking Custom Signals Endpoints...")
            sig_res = await client.get(f"{SERVER_URL}/api/signals")
            assert sig_res.status_code == 200
            sig_data = sig_res.json()
            assert len(sig_data.get("signals", [])) >= 6
            print(f"    ✓ Custom Signals API operational ({len(sig_data['signals'])} signals loaded)")

            # Step 3 & 4: Connect Stealth Overlay Runner & Wingman WebSockets
            print("[4] Connecting Native Stealth Overlay & Wingman simultaneously...")
            wingman_ws_url = f"{WS_URL}/ws/{code}/wingman?name=WingmanLead"
            overlay_ws_url = f"{WS_URL}/ws/{code}/overlay?name=Runner&os=macos"

            async with websockets.connect(overlay_ws_url) as r_ws, \
                       websockets.connect(wingman_ws_url) as w_ws:

                r_welcome = json.loads(await r_ws.recv())
                w_welcome = json.loads(await w_ws.recv())

                assert r_welcome["type"] == "welcome"
                assert w_welcome["type"] == "welcome"
                assert any(p["role"] == "overlay" and p.get("os") == "macos" for p in w_welcome["roster"])
                print("    ✓ Stealth Overlay (macOS) & Wingman handshakes + OS roster sync completed")

                # Step 5: Audio Streaming from Overlay Runner
                print("[5] Testing Audio Streaming Pipeline...")
                dummy_pcm = b"\x00\x01\x00\x02" * 512
                audio_msg = {
                    "type": "audio_chunk",
                    "data": base64.b64encode(dummy_pcm).decode("ascii")
                }
                await r_ws.send(json.dumps(audio_msg))
                print("    ✓ Audio chunk streamed from Runner overlay mic to server")

                # Step 6: Live Audio Relay & Deepgram Transcription Delivery
                print("[6] Testing Real-time Transcription Delivery...")
                trans_msg = {
                    "type": "transcription",
                    "text": "Can you design a distributed cache?",
                    "speaker": "interviewer",
                    "is_final": True,
                }
                await r_ws.send(json.dumps(trans_msg))

                w_msg = json.loads(await asyncio.wait_for(w_ws.recv(), timeout=5.0))
                while w_msg.get("type") != "live_transcription":
                    w_msg = json.loads(await asyncio.wait_for(w_ws.recv(), timeout=5.0))
                assert "distributed cache" in w_msg["text"]
                print(f"    ✓ Wingman received live transcription: '{w_msg['text']}'")

                # Step 7: Wingman Solves & Dispatches Code to Stealth Overlay
                print("[7] Testing Coding Solution Transmission & Real-Time Word-by-Word Draft Streaming...")
                
                stream_payload = {
                    "type": "stream_draft",
                    "stream_id": "test-stream-draft-1",
                    "text": "Live spoken word",
                    "is_final": False,
                    "answer_type": "text"
                }
                await w_ws.send(json.dumps(stream_payload))

                r_draft = json.loads(await asyncio.wait_for(r_ws.recv(), timeout=5.0))
                while r_draft.get("type") != "stream_draft":
                    r_draft = json.loads(await asyncio.wait_for(r_ws.recv(), timeout=5.0))
                assert r_draft["text"] == "Live spoken word"
                print("    ✓ Stealth Overlay received real-time streaming draft word-by-word")

                code_payload = {
                    "type": "send_answer",
                    "text": "def reverseList(head):\n    prev, curr = None, head\n    while curr:\n        nxt = curr.next\n        curr.next = prev\n        prev = curr\n        curr = nxt\n    return prev",
                    "answer_type": "code"
                }
                await w_ws.send(json.dumps(code_payload))

                r_ans = json.loads(await asyncio.wait_for(r_ws.recv(), timeout=5.0))
                while r_ans.get("type") != "new_answer":
                    r_ans = json.loads(await asyncio.wait_for(r_ws.recv(), timeout=5.0))
                assert r_ans["answer_type"] == "code"
                print("    ✓ Stealth Overlay received structured code solution")

                # Step 8: Tactical Emergency Signals (DO NOT ANSWER)
                print("[8] Testing Tactical Signals (DO NOT ANSWER)...")
                signal_payload = {
                    "type": "signal",
                    "signal_type": "DONT_ANSWER",
                    "message": "Stop! Wait for the interviewer to clarify constraints."
                }
                await w_ws.send(json.dumps(signal_payload))

                r_sig = json.loads(await asyncio.wait_for(r_ws.recv(), timeout=5.0))
                while r_sig.get("type") != "signal_alert":
                    r_sig = json.loads(await asyncio.wait_for(r_ws.recv(), timeout=5.0))
                assert r_sig["signal_type"] == "DONT_ANSWER"
                print("    ✓ Stealth Overlay received flashing DO NOT ANSWER signal")

                # Step 8.5: Bidirectional Runner-to-Wingman Emergency Signaling
                print("[8.5] Testing Runner-to-Wingman Emergency Signals (CANNOT SEE TRANSCRIPTION)...")
                runner_sig = {
                    "type": "runner_signal",
                    "signal_type": "CANNOT_SEE_TRANSCRIPTION",
                    "message": "Runner cannot see transcription! Please check microphone or reload."
                }
                await r_ws.send(json.dumps(runner_sig))

                w_r_sig = json.loads(await asyncio.wait_for(w_ws.recv(), timeout=5.0))
                while w_r_sig.get("type") != "runner_signal":
                    w_r_sig = json.loads(await asyncio.wait_for(w_ws.recv(), timeout=5.0))
                assert w_r_sig["signal_type"] == "CANNOT_SEE_TRANSCRIPTION"
                assert "Runner cannot see transcription" in w_r_sig["message"]
                print("    ✓ Wingman received high-visibility Runner emergency signal")

                # Step 8.6: Question Divider Stream
                print("[8.6] Testing Question Divider Stream Injection...")
                divider_payload = {
                    "type": "stream_draft",
                    "stream_id": "test-divider-stream",
                    "text": "\n────────── [ APPROACH ] ──────────\n",
                    "is_final": True,
                    "answer_type": "text"
                }
                await w_ws.send(json.dumps(divider_payload))

                r_div = json.loads(await asyncio.wait_for(r_ws.recv(), timeout=5.0))
                while r_div.get("type") != "stream_draft":
                    r_div = json.loads(await asyncio.wait_for(r_ws.recv(), timeout=5.0))
                assert "────────── [ APPROACH ] ──────────" in r_div["text"]
                print("    ✓ Runner teleprompter received formatted Question Divider")

            # Step 9: Post-Interview Analytics & Session Report
            print("[9] Testing Session Termination & Analytics Generation...")
            end_res = await client.post(f"{SERVER_URL}/api/sessions/{code}/end")
            assert end_res.status_code == 200
            report = end_res.json()
            assert "total_answers_transmitted" in report
            assert "sentiment_stats" in report
            print(f"    ✓ Analytics report generated:")
            print(f"      - Total Answers: {report['total_answers_transmitted']}")
            print(f"      - Total Signals: {report['total_signals_fired']}")
            print(f"      - Sentiment Stats: {report['sentiment_stats']}")
            print(f"      - Executive Summary: {report['ai_executive_summary'][:80]}...")

        print("=" * 60)
        print(" 🎉 ALL STEALTH OVERLAY & DISPATCH PHASES VERIFIED & OPERATIONAL!")
        print("=" * 60)
    finally:
        if server_proc:
            server_proc.terminate()
            server_proc.wait()

if __name__ == "__main__":
    asyncio.run(test_full_pipeline())
