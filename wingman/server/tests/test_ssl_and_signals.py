import sys
from fastapi.testclient import TestClient
from server.main import app
from server.db.database import db

def test_ssl_and_signals():
    client = TestClient(app)

    print("[Test 1] Testing /api/sessions/register & /api/sessions/create with protocol='https'...")
    res = client.post("/api/sessions/register", json={"runner_os": "macos", "protocol": "https"})
    assert res.status_code == 200
    data = res.json()
    assert data["wingman_url"].startswith("https://"), f"Expected https, got {data['wingman_url']}"
    print(f"         Verified HTTPS Wingman URL (register): {data['wingman_url']}")

    res2 = client.post("/api/sessions/create", json={"runner_name": "TestCandidate", "protocol": "https"})
    assert res2.status_code == 200
    data2 = res2.json()
    assert data2["wingman_url"].startswith("https://"), f"Expected https, got {data2['wingman_url']}"
    print(f"         Verified HTTPS Wingman URL (create):   {data2['wingman_url']}")

    print("[Test 2] Testing custom signal creation and persistence...")
    # Add a custom signal
    new_sig = {
        "type": "STALL_TIME",
        "label": "Stall For Time",
        "short_label": "STALL",
        "hotkey": "8",
        "color": "amber",
        "description": "Candidate should talk slowly while Wingman prepares code."
    }
    res = client.post("/api/signals", json=new_sig)
    assert res.status_code == 200

    # Fetch signals
    res = client.get("/api/signals")
    signals = res.json()["signals"]
    types = [s["type"] for s in signals]
    assert "STALL_TIME" in types, "Created signal not found in /api/signals"
    print("         Created custom signal persisted in DB ✓")

    print("[Test 3] Testing custom signal deletion...")
    res = client.delete("/api/signals/STALL_TIME")
    assert res.status_code == 200

    # Verify deleted
    res = client.get("/api/signals")
    signals = res.json()["signals"]
    types = [s["type"] for s in signals]
    assert "STALL_TIME" not in types, "Deleted signal still present!"
    print("         Deleted custom signal successfully removed from DB ✓")

    print("[Test 4] Verifying database restart does not re-seed deleted signals...")
    # Close and re-init DB
    db.close()
    db._init_db()
    res = client.get("/api/signals")
    signals = res.json()["signals"]
    types = [s["type"] for s in signals]
    assert "STALL_TIME" not in types, "Deleted signal was resurrected on DB re-init!"
    print("         Verified DB re-init respects user deletions and does not resurrect deleted signals ✓")

    print("\n🎉 ALL HTTPS AND SIGNAL PERSISTENCE TESTS PASSED! 🔥")

if __name__ == "__main__":
    test_ssl_and_signals()
