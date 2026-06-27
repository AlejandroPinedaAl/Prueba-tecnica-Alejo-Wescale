"""Observabilidad de Forge: logging estructurado, contadores y un notifier enchufable.

A ~1.000 items/día no hace falta Prometheus/Grafana: con logs estructurados (parseables),
unos contadores y un notifier que "grita" cuando algo se rompe, alcanza para enterarse.
Para producción real se reemplaza el LoggingNotifier por uno de Slack/PagerDuty implementando
la misma interface (ver DESIGN.md).
"""
import json
import logging
import sys
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass


class _JsonFormatter(logging.Formatter):
    """Emite cada log como una línea JSON (estructurada y parseable)."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
        }
        for key, value in getattr(record, "fields", {}).items():
            payload[key] = value
        if record.exc_info:
            payload["error"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


_configured = False


def get_logger(name: str = "forge") -> logging.Logger:
    """Devuelve un logger 'forge[.algo]' configurado para emitir JSON por stdout."""
    global _configured
    if not _configured:
        try:
            sys.stdout.reconfigure(encoding="utf-8")  # evita mojibake en consolas cp1252
        except Exception:
            pass
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(_JsonFormatter())
        root = logging.getLogger("forge")
        root.handlers.clear()
        root.addHandler(handler)
        root.setLevel(logging.INFO)
        root.propagate = False
        _configured = True
    full = name if name.startswith("forge") else f"forge.{name}"
    return logging.getLogger(full)


def log_event(logger: logging.Logger, level: int, event: str, **fields) -> None:
    """Loguea un evento estructurado: un nombre de evento + campos clave=valor."""
    logger.log(level, event, extra={"fields": fields})


@dataclass
class Counters:
    """Contadores en memoria del worker (procesados / fallidos / reintentados / a DLQ)."""

    processed: int = 0
    failed: int = 0
    retried: int = 0
    dead_letter: int = 0

    def as_dict(self) -> dict:
        return asdict(self)


class Notifier(ABC):
    """Interface del notifier. Implementarla para enviar alertas a donde haga falta."""

    @abstractmethod
    def alert(self, message: str, **context) -> None:  # pragma: no cover - interface
        ...


class LoggingNotifier(Notifier):
    """Notifier por defecto: "grita" por el log estructurado con nivel ERROR.

    Para producción, reemplazar por SlackNotifier/PagerDutyNotifier implementando esta misma
    interface; el worker no cambia (depende de la abstracción, no de la implementación)."""

    def __init__(self):
        self._log = get_logger("alert")

    def alert(self, message: str, **context) -> None:
        log_event(self._log, logging.ERROR, f"ALERT: {message}", **context)
