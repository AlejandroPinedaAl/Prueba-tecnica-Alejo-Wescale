---
name: forge-stage
description: Checklist para agregar o endurecer una etapa del pipeline Forge (cola, generate, qa, learn, worker, publish). Úsala al añadir un estado, reintentos, idempotencia, observabilidad o cualquier comportamiento resiliente al worker, para no olvidar migración, logging, notifier ni test, manteniendo make test en verde.
---

# Anatomía de una etapa del pipeline Forge

Cada cambio en el pipeline (FASE 2-5 de esta prueba) debería pasar por este checklist. El
objetivo es consistencia y no olvidar el "borde" (errores, idempotencia, observabilidad, test).

## Contexto mínimo

- Paquete: `src/forge/` — `db, queue, generate, qa, learn, worker, publish, llm_stub, testkit`.
- Estados de job hoy: `pending → running → done`. Cualquier estado nuevo (`failed`,
  `dead_letter`, `pending_approval`, `approved`, `rejected`) se documenta acá y en `ANALYSIS.md`.
- Estados de item: campo `items.status` (hoy solo `'new'`).
- DB: Postgres vía `DATABASE_URL`. Migraciones en `migrations/*.sql` (corren con
  `scripts/migrate.py`, son idempotentes con `IF NOT EXISTS` / `ADD COLUMN IF NOT EXISTS`).

## Checklist (en orden)

1. **Estado y esquema.** ¿Necesita un estado/columna/tabla nuevos? Agregá una migración
   `migrations/000N_*.sql` idempotente. No edites `0001_init.sql`.
2. **Transición clara.** Definí la transición de estado y dónde ocurre. Evitá que un fallo
   termine en `done` silencioso (el bug original en `worker.py`).
3. **Idempotencia.** Si el paso puede re-ejecutarse (crash/reproceso), que no duplique efectos
   (clave única, `ON CONFLICT`, chequeo de estado previo).
4. **Errores.** Distinguí fallo **transitorio** (reintentable, con backoff) de **permanente**
   (a dead-letter). Nunca tragarse la excepción sin registrar.
5. **Observabilidad.** Log estructurado del evento + actualizá contadores
   (procesados/fallidos/reintentados). Si es un fallo que requiere atención humana, disparar el
   **notifier** (`ALERT: ...`).
6. **Gate humano.** Si el paso es caro o irreversible (`publish`), NO lo ejecutes en el worker
   autónomo: dejá el item en `pending_approval` y frená. La acción real la habilita un humano.
7. **Test.** Agregá/ajustá un test que pruebe el comportamiento nuevo (incluido el camino de
   error). Corré `make test` (o `python -m pytest -q`) y dejalo en **verde**.
8. **Commit.** Conventional Commits con mensaje en español, atómico. Ver `GIT.md`.

## Anti-patrón a evitar

No sobre-ingenierizar para ~1.000 items/día (≈1 cada 86 s). Un worker basta. Colas
distribuidas, autoscaling, brokers externos o métricas tipo Prometheus van a `DESIGN.md` como
"qué NO construyo y por qué", no al código.
