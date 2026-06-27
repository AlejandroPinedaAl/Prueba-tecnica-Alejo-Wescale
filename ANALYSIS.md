# Análisis de Forge

Documento de análisis del estado actual del pipeline, los gaps reales frente a los objetivos
de la prueba y el plan de trabajo priorizado. Cada afirmación se ancla en el código real
(archivo:línea).

---

## 1. Cómo funciona HOY el pipeline (de punta a punta)

Forge convierte *briefs* en *items* generados. El flujo real, siguiendo el código:

1. **Encolado** — `scripts/enqueue.py` → `testkit.enqueue_all()` ([testkit.py:22-25](src/forge/testkit.py#L22-L25))
   inserta un `job` por cada `brief` con `status = 'pending'`.

2. **Claim** — el worker (`scripts/run_worker.py` → `worker.main()`,
   [worker.py:31-39](src/forge/worker.py#L31-L39)) corre un `while True` y llama a
   `queue.claim_job()` ([queue.py:3-16](src/forge/queue.py#L3-L16)):
   - `SELECT id FROM jobs WHERE status='pending' ORDER BY created_at LIMIT 1`
   - `UPDATE jobs SET status='running', started_at=now()`
   - devuelve el `job_id` (o `None` si no hay nada → `sleep(1)`).

3. **Procesamiento** — `worker.process(job_id)` ([worker.py:10-22](src/forge/worker.py#L10-L22)):
   1. lee el `job` y su `brief`.
   2. **Generación**: `generate.run_generation(brief)`
      ([generate.py:4-13](src/forge/generate.py#L4-L13)) llama al modelo stub
      `llm_stub.generate(prompt, model="big")` e **inserta un `item`** con `status='new'` y
      `score = self_confidence`.
   3. **QA**: `qa.check()` ([qa.py:3-4](src/forge/qa.py#L3-L4)) compara `score >= 0.5`. Si es
      débil, el worker solo imprime `"qa weak ... keeping anyway"` — **el item NO se descarta**
      ([worker.py:16-17](src/forge/worker.py#L16-L17)).
   4. **Aprendizaje**: `learn.update_priors(brief, gen)`
      ([learn.py:3-12](src/forge/learn.py#L3-L12)) ajusta los `priors`.
   5. **Cierre**: `_finish(job_id, "done")`.

4. **Publicación** — `publish.publish(item_id)` ([publish.py:1-6](src/forge/publish.py#L1-L6))
   existe pero **lanza `NotImplementedError`** y **no está cableado** al worker (el import está
   comentado, [worker.py:8](src/forge/worker.py#L8): *"TODO: wire in for full autonomy"*).

### Máquina de estados real

```
job:   pending ──claim──> running ──process──> done
                                      └─(excepción)─> done   ← ¡también termina en "done"!

item:  new   (nunca transiciona; el campo items.status existe pero no se usa)
```

> **Observación crítica**: ante **cualquier excepción**, `process()` igual marca el job como
> `done` y "sigue de largo" ([worker.py:20-22](src/forge/worker.py#L20-L22)). No hay estado
> `failed`, ni reintentos, ni `pending_approval`. El stub falla ~10% de las veces de forma
> deliberada ([llm_stub.py:15-16](src/forge/llm_stub.py#L15-L16)).

Esto lo confirma el estado real de la DB tras correr el pipeline: aparecen jobs `done` sin
`item` asociado, y la `niche` "producer" no tiene prior porque su job falló y se perdió
silenciosamente.

---

## 2. Qué son los "priors" y si se usan al generar

**Esquema** ([0001_init.sql:14-17](migrations/0001_init.sql#L14-L17)):

```sql
CREATE TABLE priors (
  niche TEXT PRIMARY KEY, weight REAL NOT NULL DEFAULT 1.0, updated_at TIMESTAMPTZ ...
);
```

Un `prior` es **un peso por `niche`** que pretende representar "qué tan bien viene funcionando
ese nicho". Se actualiza en `learn.update_priors()`
([learn.py:3-12](src/forge/learn.py#L3-L12)):

```python
delta = gen_result["self_confidence"] - 0.5        # puede ser negativo
weight = weight + delta                             # acumulativo
```

Dos problemas de fondo:

1. **El loop está ABIERTO.** `generate.py` **nunca lee los `priors`**
   ([generate.py](src/forge/generate.py) no importa ni consulta la tabla). Se escriben pero no
   influyen en ninguna generación futura → **el objetivo de aprendizaje no se cumple hoy**.
2. **La señal es la auto-confianza del modelo, no el QA.** `delta` usa `self_confidence`
   ([learn.py:5](src/forge/learn.py#L5)), que es *"el modelo calificándose a sí mismo"*
   ([llm_stub.py:17](src/forge/llm_stub.py#L17)). Aprender de una señal externa real (¿pasó el
   QA?) es mucho más sólido.

> Además, `generate` siempre usa `model="big"` (costo 0.04) aunque el propio stub avisa que
> *"el barato alcanza, pero nada en el código toma esa decisión"*
> ([llm_stub.py:6-7](src/forge/llm_stub.py#L6-L7), [generate.py:5](src/forge/generate.py#L5)).
> Elegir modelo es, en el fondo, otra palanca de aprendizaje/costo que hoy nadie toca.

---

## 3. Mapa de gaps vs. objetivos y restricciones

Los **2 objetivos** (production-ready sin supervisión · aprender) y las **2 restricciones de
negocio** (nada se publica/gasta sin humano · enterarnos cuando algo se rompe).

### 🔴 CRÍTICO

| # | Gap | Evidencia | Ataca |
|---|-----|-----------|-------|
| C1 | **Errores se tragan como `done`**: sin reintento, sin DLQ, pérdida silenciosa de datos. El stub falla ~10% → a 1.000/día son ~100 items perdidos por día. | [worker.py:20-22](src/forge/worker.py#L20-L22), [llm_stub.py:15-16](src/forge/llm_stub.py#L15-L16) | Obj.1, Restr.B |
| C2 | **Sin lease / visibility timeout**: si el worker muere con un job en `running`, queda huérfano para siempre; nadie lo reclama. | [queue.py:11-16](src/forge/queue.py#L11-L16) | Obj.1 |
| C3 | **Sin graceful shutdown**: `while True` sin manejo de señal; Ctrl-C corta a mitad de un job y lo deja en `running`. | [worker.py:31-39](src/forge/worker.py#L31-L39) | Obj.1 |
| C4 | **`publish` puede gastar dinero / tocar la tienda viva y la autonomía empuja a cablearlo, sin gate humano**: no hay `pending_approval`, ni aprobación, ni audit trail. Hoy "no publica" por omisión, no por diseño. | [publish.py:1-6](src/forge/publish.py#L1-L6), [worker.py:8](src/forge/worker.py#L8) | Restr.A |
| C5 | **Sin alerting**: los fallos solo hacen `print` y se marcan `done`. Nadie se entera. | [worker.py:21](src/forge/worker.py#L21) | Restr.B |
| C6 | **Loop de aprendizaje abierto**: los `priors` se escriben pero `generate` no los lee. | [generate.py](src/forge/generate.py), [learn.py](src/forge/learn.py) | Obj.2 |

### 🟡 ALTO

| # | Gap | Evidencia | Ataca |
|---|-----|-----------|-------|
| A1 | **Sin idempotencia**: reprocesar un job inserta un `item` duplicado (no hay clave única job→item). | [generate.py:6-12](src/forge/generate.py#L6-L12) | Obj.1 |
| A2 | **Observabilidad pobre**: solo `print` sueltos. Sin logging estructurado ni contadores (procesados/fallidos/reintentados). | [worker.py](src/forge/worker.py) | Restr.B |
| A3 | **Señal de aprendizaje débil**: usa `self_confidence` en vez del resultado del QA. | [learn.py:5](src/forge/learn.py#L5) | Obj.2 |

### 🟢 NICE-TO-HAVE / MENOR

| # | Gap | Evidencia |
|---|-----|-----------|
| N1 | `claim_job` sin `FOR UPDATE SKIP LOCKED`: race con >1 worker (a 1 worker no aplica, pero es la corrección correcta y habilita reclamar leases). | [queue.py:6-14](src/forge/queue.py#L6-L14) |
| N2 | `migrate.py` reaplica todos los `.sql` sin tabla de versiones (OK por `IF NOT EXISTS`). | [scripts/migrate.py](scripts/migrate.py) |
| N3 | Items que no pasan QA se guardan igual ("keeping anyway"); habría que decidir si frenan antes del gate. | [worker.py:16-17](src/forge/worker.py#L16-L17) |
| N4 | `generate` siempre usa el modelo caro `big`. | [generate.py:5](src/forge/generate.py#L5) |

---

## 4. Plan priorizado por fases

El orden sigue la lógica del enunciado: **primero que nada se pierda, se rompa ni se gaste de
más; después que aprenda.**

- **FASE 2 — Resiliencia de cola y worker** (C1, C2, C3, A1, N1)
  Lease/visibility timeout, reintentos con backoff, dead-letter para fallos permanentes,
  idempotencia y graceful shutdown con Ctrl-C.

- **FASE 3 — Gate de aprobación humana** (C4)
  Estado `pending_approval`, CLI para aprobar/rechazar, audit trail (quién/cuándo). El worker
  autónomo corre **hasta justo antes** de `publish` y se detiene. Demostramos el *patrón*
  human-in-the-loop (el modelo es stub sin costos).

- **FASE 4 — Observabilidad / alerting** (C5, A2)
  Logging estructurado, contadores (procesados/fallidos/reintentados), registro de fallos/DLQ y
  un **notifier enchufable** (interface + stub que loguea `ALERT: ...`). El sistema debe poder
  "gritar".

- **FASE 5 — Loop de aprendizaje** (C6, A3)
  `generate.py` **lee** los priors y elige variante con **epsilon-greedy**; `learn.py` los
  actualiza desde el resultado del **QA**; persistido en DB. Un test demuestra que la selección
  converge hacia la variante que el QA aprueba más.

Lo que **no** se construye (cola distribuida, autoscaling, Prometheus, PagerDuty, UI de
aprobación, bandit contextual, etc.) y su justificación va en `DESIGN.md`.

---

## 5. Notas de entorno (esta máquina)

- El repositorio real está en `Prueba-tecnica-Alejo-Wescale/` (subcarpeta del directorio de
  trabajo). Rama actual: `feat/forge-production-ready-and-learning`.
- En Windows **no hay `make`**; los targets se ejecutan como comandos directos (ver
  `CLAUDE.md` → "Comandos").
- **Conflicto de puerto resuelto**: el `5432` estaba ocupado por un **PostgreSQL 18 nativo de
  Windows** (servicio `postgresql-x64-18`), que devolvía *"no existe el rol forge"*. Se detuvo
  ese servicio y se puso en arranque **Manual**; el contenedor de Forge quedó en el `5432`
  estándar. El `docker-compose.yml` entregable **no se modificó**.
- Estado verificado **en verde**: `migrate` ✓, `seed` ✓, `pytest` ✓ (1 passed), `run_once` ✓
  (procesa un job).
