"""Tests de la FASE 4 — observabilidad y alerting."""
import json
import logging

from forge import worker
from forge.observability import Counters, Notifier, _JsonFormatter
from forge.queue import claim_job
from forge.db import connect
from forge.testkit import enqueue_all


def _ok(prompt, model="big", seed=None):
    return {"content": "ok", "self_confidence": 0.9, "cost_usd": 0.0}


def _boom(prompt, model="big", seed=None):
    raise RuntimeError("modelo caído")


def _dejar_un_solo_job():
    enqueue_all()
    with connect() as conn:
        conn.execute("DELETE FROM jobs WHERE id <> (SELECT min(id) FROM jobs)")
        conn.commit()


def test_json_formatter_emite_evento_estructurado():
    rec = logging.LogRecord("forge.test", logging.INFO, "x", 0, "mi.evento", None, None)
    rec.fields = {"job_id": 5, "score": 0.9}
    data = json.loads(_JsonFormatter().format(rec))
    assert data["event"] == "mi.evento"
    assert data["level"] == "INFO"
    assert data["job_id"] == 5
    assert data["score"] == 0.9


def test_contador_procesado(seeded_db, monkeypatch):
    monkeypatch.setattr(worker, "counters", Counters())
    monkeypatch.setattr("forge.generate.llm_generate", _ok)
    _dejar_un_solo_job()
    worker.process(claim_job())
    assert worker.counters.processed == 1
    assert worker.counters.failed == 0


def test_dead_letter_dispara_alerta_y_cuenta(seeded_db, monkeypatch):
    alerts = []

    class FakeNotifier(Notifier):
        def alert(self, message, **context):
            alerts.append((message, context))

    monkeypatch.setattr(worker, "notifier", FakeNotifier())
    monkeypatch.setattr(worker, "counters", Counters())
    monkeypatch.setattr(worker, "MAX_ATTEMPTS", 2)
    monkeypatch.setattr(worker, "BACKOFF_BASE_SECONDS", 0)
    monkeypatch.setattr(worker, "BACKOFF_CAP_SECONDS", 0)
    monkeypatch.setattr("forge.generate.llm_generate", _boom)

    _dejar_un_solo_job()
    for _ in range(worker.MAX_ATTEMPTS):
        worker.process(claim_job())

    assert worker.counters.retried == 1
    assert worker.counters.dead_letter == 1
    assert worker.counters.failed == 2
    assert len(alerts) == 1
    assert alerts[0][1]["job_id"] is not None
