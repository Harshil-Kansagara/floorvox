import json
import logging

from app.core.logging import CloudJsonFormatter, LocalFormatter


def _record(fields=None) -> logging.LogRecord:
    record = logging.LogRecord(
        "floorvox", logging.INFO, __file__, 1, "Action committed", None, None
    )
    if fields is not None:
        record.fields = fields
    return record


def test_cloud_formatter_emits_json_with_severity_and_fields():
    line = CloudJsonFormatter().format(_record({"incident_id": "INC-092", "latency_ms": 812}))
    entry = json.loads(line)
    assert entry["severity"] == "INFO"
    assert entry["message"] == "Action committed"
    assert entry["incident_id"] == "INC-092"
    assert entry["latency_ms"] == 812


def test_local_formatter_is_readable_and_appends_fields():
    line = LocalFormatter().format(_record({"incident_id": "INC-092"}))
    assert "Action committed" in line
    assert "incident_id=INC-092" in line
