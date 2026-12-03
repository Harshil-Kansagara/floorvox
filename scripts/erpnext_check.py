"""Step 3 check: can FloorVox reach ERPNext, and what do the documents it will use look like?

Reads ERPNEXT_URL, ERPNEXT_API_KEY and ERPNEXT_API_SECRET from .env, then:
1. confirms the API key works and which user it belongs to,
2. reads the ERPNext and Frappe versions,
3. for each document type FloorVox plans to use, checks the API user can read it and records its
   required fields, choice lists (e.g. Workstation status) and whether it is submittable
   (Draft -> Submitted -> Cancelled, the basis of propose / confirm / undo).

    uv run python -m scripts.erpnext_check

Writes spike_out/erpnext_schema.json. Read-only: it never creates or changes anything.
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

import httpx

from app.core.config import Settings, get_settings

DOCTYPES = [
    "Item",
    "Warehouse",
    "Batch",
    "Bin",
    "Workstation",
    "Work Order",
    "Job Card",
    "Material Request",
    "Quality Inspection",
    "Stock Entry",
    "Maintenance Visit",
    "Quality Procedure",
    "Non Conformance",
]
NON_CONFORMANCE_FIELDS = {"subject", "procedure", "status", "details", "corrective_action"}
OUT = Path(__file__).resolve().parents[1] / "spike_out" / "erpnext_schema.json"


@dataclass
class DoctypeReport:
    doctype: str
    readable: bool = False
    error: str = ""
    submittable: bool | None = None
    required: list[str] = field(default_factory=list)
    choices: dict[str, list[str]] = field(default_factory=dict)
    links: dict[str, str] = field(default_factory=dict)
    sample_count: int | None = None
    fields: list[str] = field(default_factory=list)


class ErpNextProbe:
    def __init__(self, settings: Settings) -> None:
        key, secret = (
            settings.erpnext_api_key.get_secret_value(),
            (settings.erpnext_api_secret.get_secret_value()),
        )
        if not (settings.erpnext_url and key and secret):
            raise SystemExit(
                "Set ERPNEXT_URL, ERPNEXT_API_KEY and ERPNEXT_API_SECRET in .env first."
            )
        self._client = httpx.Client(
            base_url=settings.erpnext_url.rstrip("/"),
            headers={"Authorization": f"token {key}:{secret}", "Accept": "application/json"},
            timeout=20,
        )

    def logged_user(self) -> str:
        response = self._client.get("/api/method/frappe.auth.get_logged_user")
        response.raise_for_status()
        return response.json()["message"]

    def versions(self) -> dict:
        response = self._client.get("/api/method/frappe.utils.change_log.get_versions")
        if response.status_code != 200:
            return {}
        return {app: info.get("version") for app, info in response.json()["message"].items()}

    def doctype(self, name: str) -> DoctypeReport:
        report = DoctypeReport(doctype=name)
        listing = self._client.get(
            f"/api/resource/{name}", params={"limit_page_length": 5, "fields": '["name"]'}
        )
        if listing.status_code != 200:
            report.error = f"HTTP {listing.status_code}"
            return report
        report.readable = True
        report.sample_count = len(listing.json().get("data", []))
        meta = self._client.get(
            "/api/method/frappe.desk.form.load.getdoctype", params={"doctype": name}
        )
        if meta.status_code != 200:
            report.error = f"meta HTTP {meta.status_code}"
            return report
        doc = next(d for d in meta.json()["docs"] if d["name"] == name)
        report.submittable = bool(doc.get("is_submittable"))
        for f in doc.get("fields", []):
            fieldname, fieldtype = f.get("fieldname"), f.get("fieldtype")
            if fieldname:
                report.fields.append(fieldname)
            if f.get("reqd"):
                report.required.append(fieldname)
            if fieldtype == "Select" and f.get("options"):
                report.choices[fieldname] = [o for o in f["options"].split("\n") if o]
            if fieldtype == "Link" and f.get("reqd"):
                report.links[fieldname] = f.get("options", "")
        return report


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    probe = ErpNextProbe(get_settings())
    try:
        user = probe.logged_user()
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        raise SystemExit(f"API key rejected ({code}). Check key and secret.") from None
    versions = probe.versions()
    print(f"Connected as {user}. Versions: {versions or 'not readable'}\n")
    reports = []
    for name in DOCTYPES:
        report = probe.doctype(name)
        reports.append(report)
        status = "ok " if report.readable else "ERR"
        detail = report.error or (
            f"submittable={report.submittable}, required={report.required}, "
            f"records={report.sample_count}"
        )
        print(f"  [{status}] {name:<20} {detail}")
        if name == "Non Conformance" and report.readable:
            missing = sorted(NON_CONFORMANCE_FIELDS - set(report.fields))
            print(
                f"        FloorVox fields: {'all present' if not missing else f'MISSING {missing}'}"
            )
        if not report.readable and name in ("Quality Procedure", "Non Conformance"):
            print("        give the API user the 'Quality Manager' role")
        for fieldname in ("status", "material_request_type", "inspection_type", "purpose"):
            if fieldname in report.choices:
                print(f"        {fieldname}: {report.choices[fieldname]}")
    OUT.parent.mkdir(exist_ok=True)
    payload = {"user": user, "versions": versions, "doctypes": [asdict(r) for r in reports]}
    OUT.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved {OUT}.")


if __name__ == "__main__":
    main()
