from .db import connect


def list_pending():
    """Items que esperan decisión humana."""
    with connect() as conn:
        return conn.execute(
            "SELECT id, brief_id, score, content FROM items "
            "WHERE status = 'pending_approval' ORDER BY id"
        ).fetchall()


def _decide(item_id: int, decision: str, actor: str, note=None):
    """Aplica una decisión humana sobre un item y la registra en el audit trail.

    Atómico: cambia el estado del item y escribe la fila de auditoría en la misma
    transacción. Guarda contra decisiones inválidas (item inexistente o que no está
    esperando aprobación) para no pisar estados ya resueltos."""
    if not actor:
        raise ValueError("hace falta indicar quién decide (actor) para el audit trail")
    new_status = "approved" if decision == "approved" else "rejected"
    with connect() as conn:
        item = conn.execute(
            "SELECT id, status FROM items WHERE id = %s", (item_id,)
        ).fetchone()
        if item is None:
            raise ValueError(f"item {item_id} no existe")
        if item["status"] != "pending_approval":
            raise ValueError(
                f"item {item_id} no está pendiente de aprobación "
                f"(status={item['status']})"
            )
        conn.execute(
            "UPDATE items SET status = %s WHERE id = %s", (new_status, item_id)
        )
        conn.execute(
            "INSERT INTO approvals (item_id, decision, actor, note) "
            "VALUES (%s, %s, %s, %s)",
            (item_id, decision, actor, note),
        )
        conn.commit()


def approve(item_id: int, actor: str, note=None):
    _decide(item_id, "approved", actor, note)


def reject(item_id: int, actor: str, note=None):
    _decide(item_id, "rejected", actor, note)


def history(item_id: int):
    """Audit trail de un item (quién decidió qué y cuándo)."""
    with connect() as conn:
        return conn.execute(
            "SELECT decision, actor, note, created_at FROM approvals "
            "WHERE item_id = %s ORDER BY created_at",
            (item_id,),
        ).fetchall()
