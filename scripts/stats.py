"""Vista de observabilidad sobre la DB (estado durable, sobrevive reinicios del worker).

Uso:
    python scripts/stats.py
"""
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")  # salida correcta en consolas cp1252 (Windows)
except Exception:
    pass

from forge.db import connect


def main():
    with connect() as conn:
        jobs = conn.execute(
            "SELECT status, count(*) AS n FROM jobs GROUP BY status ORDER BY status"
        ).fetchall()
        items = conn.execute(
            "SELECT status, count(*) AS n FROM items GROUP BY status ORDER BY status"
        ).fetchall()
        dlq = conn.execute(
            "SELECT id, brief_id, attempts, last_error FROM jobs "
            "WHERE status = 'dead_letter' ORDER BY id"
        ).fetchall()

    print("jobs :", {r["status"]: r["n"] for r in jobs})
    print("items:", {r["status"]: r["n"] for r in items})
    if dlq:
        print(f"dead-letter ({len(dlq)}):")
        for r in dlq:
            print(f"  job {r['id']} brief={r['brief_id']} attempts={r['attempts']} :: {r['last_error']}")
    else:
        print("dead-letter: (vacío)")


if __name__ == "__main__":
    main()
