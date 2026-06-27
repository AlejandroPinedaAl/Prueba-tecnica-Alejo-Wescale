from .db import connect


def publish(item_id: int) -> None:
    """Publica un item: acción cara/irreversible (gasta dinero y toca la tienda viva).

    GATE DE NEGOCIO: jamás publica algo que un humano no haya aprobado. Si el item no está
    en estado 'approved', se niega. Es defensa en profundidad: aunque alguien invoque publish
    por error, el invariante "nada se publica sin aprobación humana" se sostiene acá también.

    En producción, acá iría la integración real con la tienda y el pago. Como esta es la
    prueba (modelo stub, sin costos), simulamos la publicación marcando el item como
    'published'. Lo que se demuestra es el PATRÓN human-in-the-loop, no la integración real.
    """
    with connect() as conn:
        item = conn.execute(
            "SELECT id, status FROM items WHERE id = %s", (item_id,)
        ).fetchone()
        if item is None:
            raise ValueError(f"item {item_id} no existe")
        if item["status"] != "approved":
            raise PermissionError(
                f"item {item_id} no está aprobado (status={item['status']}); "
                "un humano debe aprobarlo antes de publicar"
            )
        conn.execute("UPDATE items SET status = 'published' WHERE id = %s", (item_id,))
        conn.commit()
    print(f"item {item_id} publicado (simulado, sin costo)")
