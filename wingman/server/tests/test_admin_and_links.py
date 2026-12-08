import asyncio
import json
from fastapi.testclient import TestClient
from server.main import app
from server.config import load_config

def test_admin_and_session_flow():
    client = TestClient(app)

    print("[Test 1] Testing /api/admin/verify with wrong password...")
    res = client.post("/api/admin/verify", json={"password": "wrongpassword"})
    assert res.status_code == 401, f"Expected 401, got {res.status_code}"
    print("         Rejected invalid password as expected ✓")

    print("[Test 2] Testing /api/admin/verify with default password 'root'...")
    res = client.post("/api/admin/verify", json={"password": "root"})
    assert res.status_code == 200, f"Expected 200, got {res.status_code}"
    data = res.json()
    assert data["authenticated"] is True
    print("         Verified admin password 'root' successfully ✓")

    print("[Test 3] Creating session via /api/sessions/create...")
    res = client.post("/api/sessions/create", json={"runner_name": "TestCandidate"})
    assert res.status_code == 200, f"Expected 200, got {res.status_code}"
    session = res.json()
    code = session["session_code"]
    assert len(code) == 4, f"Expected 4-digit code, got {code}"
    assert "wingman_url" in session and session["wingman_url"].endswith("/wingman"), f"Invalid wingman_url: {session.get('wingman_url')}"
    assert session["wingman_qr"].startswith("data:image/png;base64,"), "Invalid wingman_qr format"
    print(f"         Created 4-digit code: {code}")
    print(f"         Wingman URL: {session['wingman_url']}")
    print("         Wingman QR generated successfully ✓")

    print("[Test 3b] Registering standalone Runner sessions via /api/sessions/register (macOS & Ubuntu)...")
    reg_mac = client.post("/api/sessions/register", json={"runner_os": "macos", "runner_name": "MacRunner"})
    assert reg_mac.status_code == 200, f"Expected 200, got {reg_mac.status_code}"
    mac_data = reg_mac.json()
    assert len(mac_data["session_code"]) == 4
    assert mac_data["runner_os"] == "macos"
    assert mac_data["ws_path"] == f"/ws/{mac_data['session_code']}/overlay"

    reg_ub = client.post("/api/sessions/register", json={"runner_os": "ubuntu", "runner_name": "UbuntuRunner"})
    assert reg_ub.status_code == 200, f"Expected 200, got {reg_ub.status_code}"
    ub_data = reg_ub.json()
    assert len(ub_data["session_code"]) == 4
    assert ub_data["session_code"] != mac_data["session_code"]
    assert ub_data["runner_os"] == "ubuntu"

    active_res = client.get("/api/sessions/active")
    assert active_res.status_code == 200
    active_codes = {s["session_code"]: s for s in active_res.json()["sessions"]}
    assert mac_data["session_code"] in active_codes
    assert active_codes[mac_data["session_code"]]["runner_os"] == "macos"
    assert ub_data["session_code"] in active_codes
    assert active_codes[ub_data["session_code"]]["runner_os"] == "ubuntu"
    print("         Runner registration & active session listing verified ✓")

    print("[Test 3c] Verifying legacy /api/overlay/* endpoints are removed...")
    ov_status = client.get("/api/overlay/status")
    assert ov_status.status_code == 404, f"Expected 404 for removed /api/overlay/status, got {ov_status.status_code}"
    ov_res = client.post("/api/overlay/launch", json={"session_code": mac_data["session_code"]})
    assert ov_res.status_code in (404, 405), f"Expected 404/405 for removed /api/overlay/launch, got {ov_res.status_code}"
    print("         Legacy /api/overlay/* removed as expected ✓")

    print("[Test 4] Verifying /api/sessions/{code} validation...")
    res = client.get(f"/api/sessions/{code}")
    assert res.status_code == 200, f"Expected 200, got {res.status_code}"
    session_check = res.json()
    assert session_check["exists"] is True
    assert session_check["session_code"] == code
    print("         Session validation confirmed exists in DB ✓")

    print("[Test 5] Checking non-existent session code...")
    res = client.get("/api/sessions/999999")
    assert res.status_code == 404, f"Expected 404, got {res.status_code}"
    print("         Non-existent code returns 404 as expected ✓")

    print("[Test 6] Checking SPA routes /runner and /wingman...")
    res = client.get("/runner")
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]
    res = client.get("/wingman")
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]
    print("         SPA routes /runner and /wingman serve frontend index.html cleanly ✓")

    print("[Test 7] Verifying Right/Wrong answer verdicts and Analytics aggregation...")
    from server.db.database import db
    v_code = mac_data["session_code"]
    db.log_answer("ans-1", v_code, "wingman", "Wingman 1", "Use hash map", "approach")
    db.log_answer("ans-2", v_code, "wingman", "Wingman 1", "Sort in O(n log n)", "text")

    r1 = client.patch(f"/api/sessions/{v_code}/answers/ans-1/verdict", json={"verdict": "correct"})
    assert r1.status_code == 200 and r1.json()["verdict"] == "correct"
    r2 = client.patch(f"/api/sessions/{v_code}/answers/ans-2/verdict", json={"verdict": "wrong"})
    assert r2.status_code == 200 and r2.json()["verdict"] == "wrong"
    r3 = client.post(f"/api/sessions/{v_code}/verdicts", json={"verdict": "correct", "note": "Verbal answer"})
    assert r3.status_code == 200

    # Temporarily disable live Gemini call during offline unit test analytics check
    from server.ai.gemini_client import ai_assistant, strip_comments_and_docstrings
    orig_client = ai_assistant.client
    ai_assistant.client = None
    try:
        analytics = client.get(f"/api/sessions/{v_code}/analytics")
        assert analytics.status_code == 200
        rep = analytics.json()
        assert rep["right_answers_count"] == 2, f"Expected 2 right answers, got {rep}"
        assert rep["wrong_answers_count"] == 1, f"Expected 1 wrong answer, got {rep}"
        assert rep["accuracy_percentage"] == 66.7, f"Expected 66.7%, got {rep['accuracy_percentage']}"
        assert rep["total_answers_transmitted"] == 2
        assert "total_signals_fired" in rep and "ai_executive_summary" in rep

        # Verify fallback AI schemas when unconfigured
        qa_res = client.post("/api/ai/quick-answer", json={"question": "What is Redis?"})
        assert qa_res.status_code == 200
        qa_json = qa_res.json()
        assert "short_answer" in qa_json and "detailed_explanation" in qa_json and "follow_ups" in qa_json

        code_res = client.post("/api/ai/solve-coding", json={"problem": "Two Sum", "language": "python"})
        assert code_res.status_code == 200
        code_json = code_res.json()
        assert "code" in code_json and "approach" in code_json and "complexity_points" in code_json and "follow_ups" in code_json
    finally:
        ai_assistant.client = orig_client
    print("         Right/Wrong verdicts, accuracy analytics, and AI schemas verified ✓")

    print("[Test 8] Verifying strip_comments_and_docstrings across languages...")
    py_dirty = '''
def solve(nums):
    """Docstring that must be stripped."""
    # Inline comment
    url = "http://example.com/#keep"  # trailing comment
    return url
'''
    py_clean = strip_comments_and_docstrings(py_dirty, "python")
    assert '"""' not in py_clean and "Inline comment" not in py_clean and "trailing comment" not in py_clean
    assert '"http://example.com/#keep"' in py_clean

    js_dirty = '''
// header comment
function solve(arr) {
  /* multi-line
     comment */
  const url = "https://a.com//keep"; // end comment
  return arr.length;
}
'''
    js_clean = strip_comments_and_docstrings(js_dirty, "javascript")
    assert "header comment" not in js_clean and "multi-line" not in js_clean and "end comment" not in js_clean
    assert '"https://a.com//keep"' in js_clean
    print("         Comment & docstring sanitizer verified for Python & JS/C-style ✓")

    print("\n🎉 ALL TESTS PASSED SUCCESSFULLY! 🔥")

if __name__ == "__main__":
    test_admin_and_session_flow()
