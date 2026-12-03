import httpx

from app.core.config import Settings
from scripts import erpnext_check as ec

META = {
    "docs": [
        {
            "name": "Workstation",
            "is_submittable": 0,
            "fields": [
                {"fieldname": "workstation_name", "fieldtype": "Data", "reqd": 1},
                {"fieldname": "status", "fieldtype": "Select", "options": "\nProduction\nOff"},
            ],
        }
    ]
}


def handler(request: httpx.Request) -> httpx.Response:
    assert request.headers["Authorization"] == "token k:s"
    path = request.url.path
    if path.endswith("get_logged_user"):
        return httpx.Response(200, json={"message": "floorvox-api@example.com"})
    if path == "/api/resource/Workstation":
        return httpx.Response(200, json={"data": [{"name": "CNC-3"}]})
    if path.endswith("getdoctype"):
        return httpx.Response(200, json=META)
    return httpx.Response(403, json={})


def make_probe() -> ec.ErpNextProbe:
    settings = Settings(
        _env_file=None,
        app_env="test",
        erpnext_url="https://erp.test",
        erpnext_api_key="k",
        erpnext_api_secret="s",
    )
    probe = ec.ErpNextProbe(settings)
    probe._client = httpx.Client(
        base_url="https://erp.test",
        headers={"Authorization": "token k:s"},
        transport=httpx.MockTransport(handler),
    )
    return probe


def test_reads_schema_without_changing_anything() -> None:
    probe = make_probe()
    assert probe.logged_user() == "floorvox-api@example.com"
    report = probe.doctype("Workstation")
    assert report.readable and report.submittable is False
    assert report.required == ["workstation_name"]
    assert report.choices["status"] == ["Production", "Off"]


def test_reports_missing_permission() -> None:
    report = make_probe().doctype("Quality Inspection")
    assert not report.readable and report.error == "HTTP 403"


def test_secrets_are_not_printed_in_settings() -> None:
    settings = Settings(_env_file=None, app_env="test", erpnext_api_secret="top-secret")
    assert "top-secret" not in repr(settings)
