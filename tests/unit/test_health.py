from fastapi.testclient import TestClient

from app.core.application import FloorVoxApplication
from app.core.config import Settings


def test_health_returns_ok_and_env():
    app = FloorVoxApplication(Settings(_env_file=None, app_env="test")).build()
    response = TestClient(app).get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "floorvox", "env": "test"}


def test_erp_health_reports_backend():
    from app.erp.memory import InMemoryErpGateway

    app = FloorVoxApplication(
        Settings(_env_file=None, app_env="test"), erp=InMemoryErpGateway()
    ).build()
    body = TestClient(app).get("/api/health/erp").json()
    assert body["connected"] is True and body["backend"] == "in-memory"


def test_factory_picks_erpnext_only_when_configured():
    from app.erp.erpnext import ErpNextGateway
    from app.erp.factory import ErpGatewayFactory
    from app.erp.memory import InMemoryErpGateway

    configured = Settings(
        _env_file=None,
        app_env="test",
        erpnext_url="https://erp.test",
        erpnext_api_key="k",
        erpnext_api_secret="s",
    )
    assert isinstance(ErpGatewayFactory(configured).build(), ErpNextGateway)
    empty = Settings(_env_file=None, app_env="test", erpnext_url="", erpnext_api_key="")
    assert isinstance(ErpGatewayFactory(empty).build(), InMemoryErpGateway)
