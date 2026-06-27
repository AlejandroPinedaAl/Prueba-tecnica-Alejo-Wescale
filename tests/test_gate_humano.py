"""Tests de la FASE 3 — gate de aprobación humana.

Lo central: NADA se publica sin que un humano lo apruebe, y queda registrado quién/cuándo.
"""
import pytest

from forge import approval, worker
from forge.db import connect
from forge.publish import publish
from forge.queue import claim_job
from forge.testkit import enqueue_all


def _ok(prompt, model="big", seed=None):
    return {"content": "diseño", "self_confidence": 0.9, "cost_usd": 0.0}


def _item(item_id):
    with connect() as conn:
        return conn.execute("SELECT * FROM items WHERE id = %s", (item_id,)).fetchone()


def _procesar_un_item(monkeypatch):
    monkeypatch.setattr("forge.generate.llm_generate", _ok)
    enqueue_all()
    job_id = claim_job()
    worker.process(job_id)
    with connect() as conn:
        return conn.execute("SELECT id FROM items ORDER BY id LIMIT 1").fetchone()["id"]


def test_worker_deja_pending_approval_y_no_publica(seeded_db, monkeypatch):
    item_id = _procesar_un_item(monkeypatch)
    # el worker autónomo se detiene en el gate: ni 'approved' ni 'published'
    assert _item(item_id)["status"] == "pending_approval"


def test_publish_rechaza_item_no_aprobado(seeded_db, monkeypatch):
    item_id = _procesar_un_item(monkeypatch)
    with pytest.raises(PermissionError):
        publish(item_id)
    assert _item(item_id)["status"] == "pending_approval"  # sigue sin publicarse


def test_aprobar_publica_y_registra_audit(seeded_db, monkeypatch):
    item_id = _procesar_un_item(monkeypatch)
    approval.approve(item_id, "alejandro", note="se ve bien")
    assert _item(item_id)["status"] == "approved"
    h = approval.history(item_id)
    assert len(h) == 1
    assert h[0]["decision"] == "approved"
    assert h[0]["actor"] == "alejandro"
    publish(item_id)  # autorizado por el humano
    assert _item(item_id)["status"] == "published"


def test_rechazar_registra_audit_y_no_publica(seeded_db, monkeypatch):
    item_id = _procesar_un_item(monkeypatch)
    approval.reject(item_id, "alejandro", note="fuera de marca")
    assert _item(item_id)["status"] == "rejected"
    assert approval.history(item_id)[0]["decision"] == "rejected"
    with pytest.raises(PermissionError):
        publish(item_id)


def test_no_se_puede_decidir_dos_veces(seeded_db, monkeypatch):
    item_id = _procesar_un_item(monkeypatch)
    approval.approve(item_id, "alejandro")
    with pytest.raises(ValueError):
        approval.approve(item_id, "otro")  # ya no está pendiente


def test_audit_requiere_actor(seeded_db, monkeypatch):
    item_id = _procesar_un_item(monkeypatch)
    with pytest.raises(ValueError):
        approval.approve(item_id, "")  # sin actor no hay audit trail válido
