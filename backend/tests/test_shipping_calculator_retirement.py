from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers import register_routers


def test_retired_calculator_assets_are_not_mounted_on_ark():
    app = FastAPI()
    register_routers(app)
    assert not any(route.path.startswith("/api/shipping-calculator") for route in app.routes)
    with TestClient(app) as client:
        assert client.get("/api/shipping-calculator/bundle").status_code == 404
        assert client.get("/api/shipping-calculator/rates.js").status_code == 404
