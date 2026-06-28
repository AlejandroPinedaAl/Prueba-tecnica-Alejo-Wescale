# CLAUDE.md — Memoria del proyecto Forge

Guía para desarrollo asistido por IA en este repo. Concisa a propósito.

## Qué es Forge

Pipeline que convierte *briefs* en *items* generados. Un worker toma un job de una cola
(Postgres), llama a un modelo (**stub local**, sin API keys ni costos), corre un QA rápido,
guarda el item y ajusta unos *priors* (qué está funcionando). Objetivo de la prueba: dejarlo
**production-ready para ~1.000 items/día sin supervisión** y **cerrar el loop de aprendizaje**.

## Arquitectura (paquete `src/forge/`)

| Módulo | Responsabilidad |
|--------|-----------------|
| `db.py` | conexión a Postgres (`DATABASE_URL`) |
| `queue.py` | tomar el próximo job (`claim_job`) |
| `generate.py` | llamar al modelo y guardar el `item` |
| `qa.py` | control de calidad (umbral de score) |
| `learn.py` | elegir variante (epsilon-greedy) y actualizar `priors` con el resultado del QA |
| `worker.py` | orquesta el procesamiento de un job + loop principal (resiliencia, gate, logs) |
| `publish.py` | publicar (⚠️ **gasta dinero / toca la tienda viva**); **gateado**: solo items `approved` |
| `approval.py` | gate humano: aprobar/rechazar + audit trail |
| `observability.py` | logging estructurado JSON, contadores y notifier enchufable |
| `llm_stub.py` | modelo simulado local (falla ~10%, devuelve confianza y costo) |
| `testkit.py` | helpers de seed/reset/conteo para tests y scripts |

Esquema: `migrations/0001_init … 0004_aprendizaje` (tablas `briefs`, `jobs`, `items`,
`priors` por `(niche, variant)`, `approvals`).
- Estados de **job**: `pending → running → done` · `dead_letter` (agotó reintentos).
- Estados de **item**: `new → pending_approval → approved → published` · `rejected`.

## Comandos

Targets del `Makefile` (Linux/Mac):

```bash
make setup   # docker compose up -d + pip install -e . + migraciones
make seed    # carga briefs y encola un job por cada uno
make worker  # corre el worker (Ctrl-C para detener)
make once    # procesa un solo job
make test    # pytest -q   ← debe quedar SIEMPRE en verde
make reset   # docker compose down -v
```

**En Windows (PowerShell) no hay `make`.** Equivalentes directos (desde la raíz del repo):

```powershell
$env:DATABASE_URL = "postgresql://forge:forge@localhost:5432/forge"
docker compose up -d --wait              # setup (infra)
python -m pip install -q -e . pytest     # setup (deps, una vez)
python scripts/migrate.py                # setup (migraciones)
python scripts/enqueue.py --seed         # seed
python -m pytest -q                      # test
python scripts/run_once.py               # once
python scripts/run_worker.py             # worker
docker compose down -v                   # reset

# Gate humano (revisión) y observabilidad:
python scripts/review.py list                              # items pendientes de aprobación
python scripts/review.py approve <item_id> --by <persona> # aprueba (y publica, simulado)
python scripts/review.py reject  <item_id> --by <persona> # rechaza
python scripts/stats.py                                    # conteos + dead-letter
```

> Si el `5432` está ocupado por un Postgres nativo de Windows, detené el servicio
> (`postgresql-x64-18`) o liberá el puerto. Ver `ANALYSIS.md` → "Notas de entorno".

## Invariantes de negocio (no se rompen)

1. **Nada se publica ni se gasta dinero sin que un HUMANO lo apruebe.** El worker autónomo
   corre **hasta justo antes** de cualquier acción cara/irreversible (`publish`) y se detiene.
   Los items quedan en `pending_approval`; un humano aprueba/rechaza por CLI, con audit trail.
2. **Cuando algo se rompe, el sistema avisa.** Observabilidad + un notifier que "grita"
   (`ALERT: ...`). Nada de fallos silenciosos.

## Reglas de criterio (cómo trabajar acá)

- **No sobre-ingenierizar.** 1.000 items/día ≈ 1 cada 86 s: volumen bajísimo, **un solo worker
  alcanza de sobra**. El reto es fiabilidad/autonomía, gate humano, observabilidad y
  aprendizaje — **no** rendimiento ni escala. Colas distribuidas, autoscaling, Kafka/Celery,
  Prometheus, etc. son **fallar el criterio** a este volumen → van a `DESIGN.md` como
  "qué NO construyo y por qué".
- **La solución más simple que funcione**, respetando SOLID y buenas prácticas básicas.
  Funcionando > arquitectura perfecta. Cambios mínimos y enfocados; nada de refactors masivos.
- **`make test` siempre en verde.** Agregar tests en cada fase.
- **Idioma**: todo en español (docs, comentarios relevantes, commits, PR). Excepción: los
  prefijos de Conventional Commits (`feat:`, `fix:`, `test:`, `docs:`, `chore:`).
- **Commits**: pequeños, atómicos, Conventional Commits con mensaje en español. Ver `GIT.md`.

## Documentos del repo

- `ANALYSIS.md` — estado actual, gaps y plan por fases.
- `DESIGN.md` — qué se construye y qué se decide NO construir (y por qué).
- `GIT.md` — estrategia de branching, convención de commits y plan de PR.
