from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.auth.utils import create_access_token
from app.shipping_calculator.router import router


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(router, prefix="/api/shipping-calculator")
    return TestClient(app)


def test_bundle_requires_calculator_permission(client):
    path = "/api/shipping-calculator/bundle"
    assert client.get(path).status_code in (401, 403)

    token = create_access_token({"sub": "1", "permissions": ["tracking:read"]})
    assert client.get(path, headers={"Authorization": f"Bearer {token}"}).status_code == 403


def test_authorized_bundle_contains_only_calculator_files(client):
    token = create_access_token({"sub": "1", "permissions": ["tracking_calculator:read"]})
    response = client.get("/api/shipping-calculator/bundle", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    assets = Path(__file__).resolve().parents[1] / "app" / "shipping_calculator" / "assets"
    assert response.json()["data"] == {file.name: file.read_text(encoding="utf-8") for file in assets.iterdir()}
    assert "quote-bar.js" in response.json()["data"]
    assert client.get("/api/shipping-calculator/rates.js").status_code == 404
