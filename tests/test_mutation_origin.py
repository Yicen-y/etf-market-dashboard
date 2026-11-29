"""The shared mutation guard must reject browser requests from other sites."""

import pytest
from fastapi.testclient import TestClient

from server import app


@pytest.mark.parametrize("headers", [
    {"Origin": "https://attacker.example"},
    {"Referer": "https://attacker.example/page"},
    {"Sec-Fetch-Site": "cross-site"},
    {"Origin": "http://testserver:9999"},
    {"Origin": "null"},
])
def test_browser_cross_site_mutation_is_rejected(headers):
    response = TestClient(app).post("/api/no-such-mutation", headers=headers)
    assert response.status_code == 403


def test_dns_rebinding_host_is_rejected():
    client = TestClient(app, base_url="http://attacker.example")
    assert client.post("/api/no-such-mutation").status_code == 403


@pytest.mark.parametrize("headers", [
    {},
    {"Origin": "http://testserver"},
    {"Referer": "http://testserver/web/settings.html"},
    {"Sec-Fetch-Site": "same-origin"},
])
def test_local_mutation_reaches_router(headers):
    response = TestClient(app).post("/api/no-such-mutation", headers=headers)
    assert response.status_code == 404
