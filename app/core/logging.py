import json
import logging
import sys
from collections import deque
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


class RecentLogBuffer(logging.Handler):
    """Keeps the last log records in memory for the local debug report. Never used on Cloud
    Run, where Cloud Logging already has everything."""

    def __init__(self, size: int = 400) -> None:
        super().__init__(level=logging.INFO)
        self._records: deque[dict[str, Any]] = deque(maxlen=size)

    def emit(self, record: logging.LogRecord) -> None:
        entry: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        fields = getattr(record, "fields", None)
        if isinstance(fields, dict):
            entry["fields"] = {k: str(v) for k, v in fields.items()}
        if record.exc_info:
            entry["exception"] = logging.Formatter().formatException(record.exc_info)
        self._records.append(entry)

    def records(self) -> list[dict[str, Any]]:
        return list(self._records)


RECENT_LOGS = RecentLogBuffer()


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
        if self._settings.debug_report:
            # On FloorVox's own logger, not the root: a library or server that resets the root
            # handlers after start-up must not silently empty the debug report.
            floorvox = logging.getLogger("floorvox")
            if RECENT_LOGS not in floorvox.handlers:
                floorvox.addHandler(RECENT_LOGS)
            if floorvox.getEffectiveLevel() > logging.INFO:  # the report needs INFO lines
                floorvox.setLevel(logging.INFO)
        # Send uvicorn's logs through the same handler and format.
        for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
            uv_logger = logging.getLogger(name)
            uv_logger.handlers.clear()
            uv_logger.propagate = True
        # httpx logs every HTTP request at INFO; FloorVox logs the ERP actions that matter itself.
        logging.getLogger("httpx").setLevel(logging.WARNING)