"""Tests for the API liveness endpoint in apps/api/src/routers/health.py"""

import pytest
from fastapi.testclient import TestClient

from src.main import app


@pytest.fixture
def client():
    # Not entering the lifespan: liveness must not depend on MongoDB or Redis.
    return TestClient(app)


def test_health_needs_no_api_key(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}


def test_other_routes_still_need_api_key(client):
    response = client.post("/scraper/getItem", params={"url": "https://example.com", "pwd": "wrong"})

    assert response.status_code == 401
