import json

from fastapi.testclient import TestClient

import server


def test_dashboard_reads_current_skill_output_on_every_request(tmp_path, monkeypatch):
    output = tmp_path / "dashboard.json"
    monkeypatch.setattr(server, "NASDAQ_SKILL_DASHBOARD", output, raising=False)
    client = TestClient(server.app)
    expected = {"meta": {"tradeDate": "2026-11-27"}, "rows": [{"premium": 20.74}],
                "sectors": {"NDX100": {}}, "monthly": {}}
    output.write_text(json.dumps(expected), encoding="utf-8")
    response = client.get("/api/nasdaq-premium/dashboard")
    assert response.status_code == 200
    assert response.json() == expected
    assert "no-store" in response.headers["cache-control"]
    expected["rows"][0]["premium"] = 21.25
    output.write_text(json.dumps(expected), encoding="utf-8")
    assert client.get("/api/nasdaq-premium/dashboard").json() == expected


def test_unavailable_skill_output_is_explicit_and_never_uses_old_database(tmp_path, monkeypatch):
    output = tmp_path / "missing.json"
    monkeypatch.setattr(server, "NASDAQ_SKILL_DASHBOARD", output, raising=False)
    client = TestClient(server.app)
    assert client.get("/api/nasdaq-premium/dashboard").status_code == 503
    for text in ("invalid json", "{}"):
        output.write_text(text, encoding="utf-8")
        assert client.get("/api/nasdaq-premium/dashboard").status_code == 503
