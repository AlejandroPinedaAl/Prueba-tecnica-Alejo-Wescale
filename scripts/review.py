"""CLI de revisión humana (gate de aprobación).

Uso:
    python scripts/review.py list
    python scripts/review.py approve <item_id> --by <persona> [--note "..."]
    python scripts/review.py reject  <item_id> --by <persona> [--note "..."]

Aprobar publica el item (en la prueba, simulado sin costo). Nada se publica sin pasar por acá.
"""
import argparse
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")  # salida correcta en consolas cp1252 (Windows)
except Exception:
    pass

from forge import approval
from forge.publish import publish


def main():
    ap = argparse.ArgumentParser(description="Revisión humana de items (gate de aprobación)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="lista los items pendientes de aprobación")

    pa = sub.add_parser("approve", help="aprueba (y publica) un item")
    pa.add_argument("item_id", type=int)
    pa.add_argument("--by", required=True, help="quién aprueba (para el audit trail)")
    pa.add_argument("--note", default=None)

    pr = sub.add_parser("reject", help="rechaza un item")
    pr.add_argument("item_id", type=int)
    pr.add_argument("--by", required=True, help="quién rechaza (para el audit trail)")
    pr.add_argument("--note", default=None)

    args = ap.parse_args()

    if args.cmd == "list":
        rows = approval.list_pending()
        if not rows:
            print("no hay items pendientes de aprobación")
            return
        for r in rows:
            print(f"#{r['id']}  brief={r['brief_id']}  score={r['score']}  :: {r['content']}")

    elif args.cmd == "approve":
        approval.approve(args.item_id, args.by, args.note)
        publish(args.item_id)  # acción explícitamente autorizada por el humano
        print(f"item {args.item_id} aprobado por {args.by}")

    elif args.cmd == "reject":
        approval.reject(args.item_id, args.by, args.note)
        print(f"item {args.item_id} rechazado por {args.by}")


if __name__ == "__main__":
    main()
