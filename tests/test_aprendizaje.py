"""Tests de la FASE 5 — loop de aprendizaje (priors + epsilon-greedy)."""
import random

from forge import learn, worker
from forge.db import connect
from forge.generate import run_generation
from forge.queue import claim_job
from forge.testkit import enqueue_all


def _priors(niche):
    with connect() as conn:
        rows = conn.execute(
            "SELECT variant, successes, trials FROM priors WHERE niche = %s", (niche,)
        ).fetchall()
    return {r["variant"]: (r["successes"], r["trials"]) for r in rows}


def test_update_priors_persiste_exitos_y_trials(seeded_db):
    learn.update_priors("guitar", "directo", True)
    learn.update_priors("guitar", "directo", False)
    learn.update_priors("guitar", "directo", True)
    assert _priors("guitar")["directo"] == (2, 3)  # 2 éxitos / 3 intentos


def test_choose_variant_explota_la_mejor(seeded_db):
    for _ in range(10):
        learn.update_priors("vinyl", "narrativo", True)
    for _ in range(10):
        learn.update_priors("vinyl", "directo", False)
    # sin exploración, elige la de mejor tasa de éxito
    assert learn.choose_variant("vinyl", epsilon=0.0) == "narrativo"


def test_aprendizaje_converge_a_la_mejor_variante(seeded_db):
    """Dada una variante que el QA aprueba más, los priors empujan la selección hacia ella."""
    ganadora = "minimal"
    niche = "drums"
    rng = random.Random(7)
    for _ in range(300):
        v = learn.choose_variant(niche, epsilon=0.2, rng=rng)
        learn.update_priors(niche, v, success=(v == ganadora))

    rates = learn._success_rates(niche)
    assert max(rates, key=rates.get) == ganadora          # quedó como la mejor
    assert learn.choose_variant(niche, epsilon=0.0) == ganadora  # el exploit la elige
    # en elecciones nuevas (con algo de exploración) la ganadora domina ampliamente
    choices = [learn.choose_variant(niche, epsilon=0.2, rng=rng) for _ in range(200)]
    assert choices.count(ganadora) > 130                  # ~87% esperado, margen amplio


def test_generate_usa_variante_de_los_priors_y_la_guarda(seeded_db, monkeypatch):
    monkeypatch.setattr("forge.generate.choose_variant", lambda niche: "minimal")
    seen = {}

    def fake_llm(prompt, model="big", seed=None):
        seen["seed"] = seed
        return {"content": "c", "self_confidence": 0.9, "cost_usd": 0.0}

    monkeypatch.setattr("forge.generate.llm_generate", fake_llm)
    enqueue_all()
    job_id = claim_job()
    with connect() as conn:
        brief = conn.execute(
            "SELECT b.* FROM briefs b JOIN jobs j ON j.brief_id = b.id WHERE j.id = %s",
            (job_id,),
        ).fetchone()

    res = run_generation(brief, job_id)
    assert res["variant"] == "minimal"
    assert seen["seed"] == "minimal"  # la variante se pasó al modelo como seed
    with connect() as conn:
        v = conn.execute(
            "SELECT variant FROM items WHERE id = %s", (res["item_id"],)
        ).fetchone()["variant"]
    assert v == "minimal"  # y quedó guardada en el item


def test_worker_aprende_del_qa(seeded_db, monkeypatch):
    monkeypatch.setattr(
        "forge.generate.llm_generate",
        lambda p, model="big", seed=None: {"content": "c", "self_confidence": 0.9, "cost_usd": 0.0},
    )
    enqueue_all()
    job_id = claim_job()
    with connect() as conn:
        niche = conn.execute(
            "SELECT b.niche FROM briefs b JOIN jobs j ON j.brief_id = b.id WHERE j.id = %s",
            (job_id,),
        ).fetchone()["niche"]

    worker.process(job_id)
    pr = _priors(niche)
    assert sum(t for (_, t) in pr.values()) == 1  # un intento registrado
    assert sum(s for (s, _) in pr.values()) == 1  # y exitoso (QA pasó, score 0.9)
