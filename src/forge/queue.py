from .db import connect

# Visibility timeout: cuánto "posee" un job el worker que lo tomó. Si el worker muere,
# pasado este tiempo otro worker puede reclamarlo (el job no queda perdido en 'running').
LEASE_SECONDS = 60


def claim_job(lease_seconds: int = LEASE_SECONDS):
    """Toma el próximo job disponible de forma atómica y le pone un lease.

    Es elegible un job que esté:
      - 'pending' y cuyo available_at ya pasó (respeta el backoff de reintentos), o
      - 'running' con el lease vencido (su worker murió → se reclama).

    Usa FOR UPDATE SKIP LOCKED para ser correcto incluso con varios workers, e incrementa
    `attempts` al tomarlo: así un job "veneno" que mata al worker no se reclama para siempre
    (termina en dead-letter al agotar intentos).
    """
    with connect() as conn:
        row = conn.execute(
            """
            UPDATE jobs
               SET status = 'running',
                   started_at = now(),
                   lease_expires_at = now() + make_interval(secs => %s),
                   attempts = attempts + 1
             WHERE id = (
                   SELECT id FROM jobs
                    WHERE (status = 'pending' AND available_at <= now())
                       OR (status = 'running' AND lease_expires_at < now())
                    ORDER BY created_at
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
             )
            RETURNING id
            """,
            (lease_seconds,),
        ).fetchone()
        conn.commit()
        return row["id"] if row else None
