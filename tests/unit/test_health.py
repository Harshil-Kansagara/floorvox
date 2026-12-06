from fastapi.testclient import TestClient

from app.core.application import FloorVoxApplication
from app.core.config import Settings


def test_health_returns_ok_and_env():
    app = FloorVoxApplication(Settings(_env_file=None, app_env="test")).build()
    response = TestClient(app).get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "floorvox", "env": "test", "debug": False}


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


def test_debug_report_exists_only_locally() -> None:
    import logging

    from app.core.logging import RECENT_LOGS
    from app.erp.memory import InMemoryErpGateway

    def client(env: str) -> TestClient:
        app = FloorVoxApplication(Settings(_env_file=None, app_env=env), erp=InMemoryErpGateway())
        return TestClient(app.build())

    assert client("test").get("/api/debug/report").status_code == 404
    local = client("local")
    assert local.get("/api/health").json()["debug"] is True
    RECENT_LOGS.emit(
        logging.LogRecord("floorvox.tools", logging.INFO, __file__, 1, "tool", None, None)
    )
    report = local.get("/api/debug/report").json()
    assert set(report) >= {"setup", "latency", "actions", "incidents", "knowledge", "logs"}
    assert report["setup"]["knowledge"] == "in-memory"
    assert report["logs"][-1]["logger"] == "floorvox.tools"


def test_debug_logs_survive_a_reset_of_the_root_handlers() -> None:
    import logging

    from app.core.config import Settings
    from app.core.logging import RECENT_LOGS, LoggingConfigurator

    LoggingConfigurator(Settings(_env_file=None, app_env="local", log_level="WARNING")).configure()
    logging.getLogger().handlers.clear()  # e.g. a server reconfiguring logging after start-up
    logging.getLogger("floorvox.debug_check").info("seen", extra={"fields": {"tool": "x"}})
    assert any(
        r["logger"] == "floorvox.debug_check" and r.get("fields") == {"tool": "x"}
        for r in RECENT_LOGS.records()
    )


def test_the_app_is_installable_as_a_pwa() -> None:
    """Every file the service worker pre-caches exists, and nothing from the API is cached."""
    import json
    import re
    from pathlib import Path

    from fastapi.testclient import TestClient

    from app.core.application import FloorVoxApplication
    from app.core.config import Settings
    from app.erp.memory import InMemoryErpGateway

    client = TestClient(
        FloorVoxApplication(
            Settings(_env_file=None, app_env="test"), erp=InMemoryErpGateway()
        ).build()
    )
    manifest = client.get("/manifest.webmanifest")
    assert manifest.headers["content-type"].startswith("application/manifest+json")
    icons = json.loads(manifest.text)["icons"]
    assert {i["sizes"] for i in icons} >= {"192x192", "512x512"}
    assert any(i["purpose"] == "maskable" for i in icons)
    for icon in icons:
        assert client.get(icon["src"]).status_code == 200

    worker = client.get("/sw.js")
    assert worker.status_code == 200 and "javascript" in worker.headers["content-type"]
    shell = re.search(r"const SHELL = \[(.*?)\];", worker.text, re.S).group(1)
    for path in re.findall(r'"([^"]+)"', shell):
        assert client.get(path).status_code == 200, path
    assert 'startsWith("/api/")' in Path("web/sw.js").read_text()
