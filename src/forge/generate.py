from .db import connect
from .llm_stub import generate as llm_generate


def run_generation(brief, job_id):
    """Genera el item de un job y lo guarda. Idempotente: si el job ya produjo un item
    (p. ej. el worker murió tras insertarlo pero antes de cerrar el job), lo reutiliza en
    lugar de duplicar."""
    with connect() as conn:
        existing = conn.execute(
            "SELECT id, content, score FROM items WHERE job_id = %s", (job_id,)
        ).fetchone()
    if existing:
        return {
            "item_id": existing["id"],
            "content": existing["content"],
            "self_confidence": existing["score"],
            "cost_usd": 0.0,
            "reused": True,
        }

    out = llm_generate(brief["prompt"], model="big")
    with connect() as conn:
        row = conn.execute(
            "INSERT INTO items (brief_id, job_id, content, score, status) "
            "VALUES (%s, %s, %s, %s, 'new') "
            "ON CONFLICT (job_id) DO NOTHING RETURNING id",
            (brief["id"], job_id, out["content"], out["self_confidence"]),
        ).fetchone()
        if row is None:  # carrera: otro worker insertó entre el SELECT y el INSERT
            row = conn.execute(
                "SELECT id FROM items WHERE job_id = %s", (job_id,)
            ).fetchone()
        conn.commit()
    return {"item_id": row["id"], **out}
