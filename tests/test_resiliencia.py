"""Tests de la FASE 2 — resiliencia de cola y worker."""
from forge import worker
from forge.db import connect
from forge.queue import claim_job
from forge.testkit import enqueue_all


def _job(job_id):
    with connect() as conn:
        return conn.execute("SELECT * FROM jobs WHERE id = %s", (job_id,)).fetchone()


def _items_de(job_id):
    with connect() as conn:
        return conn.execute(
            "SELECT count(*) AS n FROM items WHERE job_id = %s", (job_id,)
        ).fetchone()["n"]


def _dejar_un_solo_job():
    """Aísla un único job para que el claim sea determinista en los tests."""
    enqueue_all()
    with connect() as conn:
        conn.execute("DELETE FROM jobs WHERE id <> (SELECT min(id) FROM jobs)")
        conn.commit()


def _ok(prompt, model="big", seed=None):
    return {"content": "contenido", "self_confidence": 0.9, "cost_usd": 0.0}


def _boom(prompt, model="big", seed=None):
    raise RuntimeError("modelo caído")


def test_idempotencia_no_duplica_items(seeded_db, monkeypatch):
    monkeypatch.setattr("forge.generate.llm_generate", _ok)
    _dejar_un_solo_job()
    job_id = claim_job()
    worker.process(job_id)
    worker.process(job_id)  # reproceso del MISMO job (simula crash tras insertar el item)
    assert _items_de(job_id) == 1


def test_fallo_transitorio_se_reintenta_con_backoff(seeded_db, monkeypatch):
    monkeypatch.setattr("forge.generate.llm_generate", _boom)
    _dejar_un_solo_job()
    job_id = claim_job()       # attempts -> 1
    worker.process(job_id)     # falla -> se reprograma, NO queda 'done'
    j = _job(job_id)
    assert j["status"] == "pending"
    assert j["attempts"] == 1
    assert j["last_error"] is not None
    assert _items_de(job_id) == 0
    # quedó programado a futuro (backoff): no está disponible para un claim inmediato
    with connect() as conn:
        futuro = conn.execute(
            "SELECT available_at > now() AS f FROM jobs WHERE id = %s", (job_id,)
        ).fetchone()["f"]
    assert futuro is True
    assert claim_job() is None


def test_fallo_permanente_va_a_dead_letter(seeded_db, monkeypatch):
    monkeypatch.setattr("forge.generate.llm_generate", _boom)
    monkeypatch.setattr(worker, "MAX_ATTEMPTS", 3)
    monkeypatch.setattr(worker, "BACKOFF_BASE_SECONDS", 0)  # sin espera: reclama enseguida
    monkeypatch.setattr(worker, "BACKOFF_CAP_SECONDS", 0)
    _dejar_un_solo_job()
    job_id = None
    for _ in range(worker.MAX_ATTEMPTS):
        job_id = claim_job()           # siempre el mismo job (es el único)
        assert job_id is not None
        worker.process(job_id)
    j = _job(job_id)
    assert j["status"] == "dead_letter"
    assert j["attempts"] == worker.MAX_ATTEMPTS
    assert _items_de(job_id) == 0
    # ya no es elegible: no se reclama más
    assert claim_job() is None


def test_lease_vencido_se_reclama(seeded_db):
    _dejar_un_solo_job()
    job_id = claim_job()               # running, lease 60s, attempts=1
    assert job_id is not None
    assert claim_job() is None         # lease vigente: nadie más lo toma
    # simulamos que el worker murió: vencemos el lease a mano
    with connect() as conn:
        conn.execute(
            "UPDATE jobs SET lease_expires_at = now() - interval '1 second' WHERE id = %s",
            (job_id,),
        )
        conn.commit()
    reclamado = claim_job()            # otro worker lo reclama
    assert reclamado == job_id
    assert _job(job_id)["attempts"] == 2


def test_graceful_shutdown_termina_job_en_curso(monkeypatch):
    """La señal de apagado llega mientras se procesa un job: ese job termina y el worker
    NO toma otro (no quedan jobs huérfanos)."""
    calls = {"claim": 0, "processed": []}

    def fake_claim():
        calls["claim"] += 1
        return 7 if calls["claim"] == 1 else None

    def fake_process(job_id):
        calls["processed"].append(job_id)
        worker.request_shutdown(None, None)  # la señal llega durante el procesamiento

    monkeypatch.setattr(worker, "claim_job", fake_claim)
    monkeypatch.setattr(worker, "process", fake_process)
    worker.main(poll_interval=0)
    assert calls["processed"] == [7]   # terminó el job en curso...
    assert calls["claim"] == 1         # ...y no tomó otro tras el apagado
