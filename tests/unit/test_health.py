from fastapi.testclient import TestClient

from app.core.application import FloorVoxApplication
from app.core.config import Settings

def test_health_ok_and_env():
    app = FloorVoxApplication(Settings(app_env="test")).build()
    response = TestClient(app).get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "floorvox", "env": "test"}