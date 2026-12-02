import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any

from app.core.config import Settings


class CloudJsonFormatter(logging.Formatter):
    """Formats a record as structured JSON for Cloud Logging."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "severity": record.levelname,
            "message": record.getMessage(),
            "logger": record.name,
            "time": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
        }
        fields = getattr(record, "fields", None)
        if isinstance(fields, dict):
            entry.update(fields)
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False, default=str)

class LocalFormatter(logging.Formatter):
    """Readable single-line format for the terminal, with any structured fields appended."""
    
    def __init__(self) -> None:
        super().__init__("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%H:%M:%S")
        
    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record)
        fields = getattr(record, "fields", None)
        if isinstance(fields, dict) and fields:
            line += "  " + " ".join(f"{k}={v}" for k, v in fields.items())
        return line

class LoggingConfigurator:
    """Configures the root logger once, based on the environment."""
    
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        
    def configure(self) -> None:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(CloudJsonFormatter() if self._settings.is_cloud else LocalFormatter())
        root = logging.getLogger()
        root.handlers[:] = [handler]
        root.setLevel(self._settings.log_level)
        for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
            uv_logger = logging.getLogger(name)
            uv_logger.handlers.clear()
            uv_logger.propagate = True
        # httpx logs every HTTP request at INFO; FloorVox logs the ERP actions that matter itself.
        logging.getLogger("httpx").setLevel(logging.WARNING)