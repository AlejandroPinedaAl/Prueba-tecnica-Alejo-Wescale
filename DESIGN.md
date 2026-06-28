# Notas de diseño — Forge

Este documento explica **qué construí y por qué**, y —tan importante como eso— **qué decidí
deliberadamente NO construir y por qué**. El contexto que gobierna todas las decisiones:

> **~1.000 items/día ≈ 1 cada 86 segundos.** Es un volumen **bajísimo**. Un solo worker lo
> procesa de sobra. El enunciado **no** pide rendimiento ni escala: pide **fiabilidad/autonomía,
> gate de aprobación humana, observabilidad y un loop de aprendizaje**. Por eso la solución es
> la más simple que cumple esos cuatro objetivos, no la más "enterprise".

El detalle del estado inicial y los gaps detectados está en `ANALYSIS.md`. El flujo de git en
`GIT.md`. La memoria de proyecto en `CLAUDE.md`.

---

## Parte A — Qué construí y por qué

### 1. Resiliencia de cola y worker  *(Objetivo: correr sin supervisión)*
- **Lease / visibility timeout** + `FOR UPDATE SKIP LOCKED`: un job tomado tiene dueño y
  vencimiento; si el worker muere, otro lo reclama. Ya no queda huérfano en `running`.
- **Reintentos con backoff exponencial**: un fallo transitorio (el stub falla ~10%) se
  reprograma con espera creciente, en vez de tragarse como `done`.
- **Dead-letter**: lo que agota los reintentos va a `dead_letter` con `last_error`, no se pierde.
- **Idempotencia**: el item se ata al `job_id` (índice único); reprocesar no duplica.
- **Graceful shutdown**: SIGINT/SIGTERM terminan el job en curso y cortan limpio.

### 2. Gate de aprobación humana  *(Restricción: nada se publica/gasta sin un humano)*
- Tras el QA, el item queda en **`pending_approval`**. El worker autónomo se detiene ahí y
  **nunca** llama a `publish`.
- **CLI** (`scripts/review.py`): `list` / `approve` / `reject`, con `--by` obligatorio.
- **Audit trail** (tabla `approvals`): quién decidió qué, cuándo y con qué nota.
- `publish()` queda **gateado**: rechaza con `PermissionError` cualquier item que no esté
  `approved` (defensa en profundidad). Como el modelo es stub sin costos, la publicación real
  se simula; lo que se demuestra es el **patrón human-in-the-loop**.

### 3. Observabilidad / alerting  *(Restricción: enterarnos cuando algo se rompe)*
- **Logging estructurado JSON** (parseable) en `observability.py`; reemplaza los `print`.
- **Contadores**: procesados / fallidos / reintentados / dead-letter.
- **Notifier enchufable** (interface `Notifier` + `LoggingNotifier` que "grita" `ALERT`); se
  dispara cuando un job cae a dead-letter.
- `scripts/stats.py`: vista durable sobre la DB (conteos por estado + registro de dead-letter).

### 4. Loop de aprendizaje  *(Objetivo: mejorar con el tiempo)*
- `generate.py` **lee** los priors y elige variante con **epsilon-greedy**.
- `learn.py` aprende del **resultado del QA** (señal externa), no de la auto-confianza del
  modelo. Priors por `(niche, variante)` con éxitos/intentos, persistidos en DB.
- Un test demuestra la **convergencia** hacia la variante que el QA aprueba más; en una corrida
  real sobre el stub, p. ej. `guitar`→`directo` y `vinyl`→`minimal` concentran los intentos.

---

## Parte B — Qué decido NO construir (y por qué)

Todo lo siguiente sería **sobre-ingeniería** para ~1.000 items/día. Lo migraría si el volumen
subiera ~100x (≈100.000/día) o aparecieran requisitos nuevos.

| No construyo | Por qué no, a este volumen | Cuándo sí |
|--------------|----------------------------|-----------|
| **Cola distribuida** (Kafka, RabbitMQ, SQS, Celery) | Postgres con `SELECT ... FOR UPDATE SKIP LOCKED` es una cola perfectamente buena para 1/86s, y ya tenemos Postgres. Un broker extra es otra pieza que operar. | Múltiples workers / muy alto throughput o fan-out entre servicios. |
| **Autoscaling / múltiples workers** | Un worker procesa 1.000/día sin despeinarse. | El backlog crece más rápido de lo que un worker consume. |
| **Prometheus / Grafana / OpenTelemetry** | Contadores + logs estructurados alcanzan para "enterarse". Un stack de métricas es operación sin pagar a este tamaño. | Varios servicios, SLOs, dashboards en vivo. |
| **PagerDuty / Slack real** | El notifier es una **interface**; el stub loguea `ALERT`. Cambiarlo es implementar la interface, sin tocar el pipeline. | Hay un equipo de guardia real. |
| **UI de aprobación** | Una **CLI** demuestra el mismo patrón human-in-the-loop con una fracción del esfuerzo. | Aprobadores no técnicos / alto volumen de revisión. |
| **Bandit contextual / RL** | Epsilon-greedy sobre la tasa de éxito del QA por `(niche, variante)` es simple, explicable y suficiente. | Muchas features de contexto y señal abundante que lo justifiquen. |
| **Orquestador (Airflow/Temporal)** | El worker + la cola en Postgres cubren el flujo. | Workflows multi-etapa con dependencias complejas entre servicios. |
| **Tracking de migraciones** (Alembic) | 4 archivos `.sql` idempotentes que corren en orden alcanzan. | El esquema crece y hay varios entornos que versionar. |

---

## Supuestos y decisiones de diseño

- **"Publicar en vivo"** = la acción cara/irreversible de `publish` (gasta dinero y toca la
  tienda viva). Es el límite exacto donde el worker autónomo se detiene.
- **"Variante"**: como el `niche` ya viene fijo en el brief, introduje una pequeña dimensión de
  **estrategia de generación** (`directo` / `narrativo` / `minimal`) que `generate` sí controla.
  Los priors son por `(niche, variante)`. En el stub, la variante se pasa como `seed`, así
  influye de forma determinista en la salida (y el aprendizaje tiene señal real).
- **Items que no pasan el QA**: igual van a `pending_approval` (el humano es el gate; el QA es
  una señal, no un filtro duro). El score queda visible para que la persona decida. Si se
  quisiera, frenarlos antes del gate sería un cambio de una línea.
- **Scheduler vs worker siempre-encendido**: un worker de larga duración con graceful shutdown
  alcanza; no hace falta un scheduler externo a este volumen.
- **Señal de aprendizaje**: el QA (externo), no la auto-confianza del modelo (que es "el modelo
  calificándose a sí mismo").

---

## Cómo correrlo y probarlo

```bash
make setup    # postgres + deps + migraciones   (Windows sin make: ver CLAUDE.md)
make seed     # carga briefs y encola un job por cada uno
make worker   # corre el worker autónomo (Ctrl-C para detener; corta limpio)
make test     # 20 tests, en verde

# Gate humano (revisión):
python scripts/review.py list
python scripts/review.py approve <item_id> --by <persona> [--note "..."]
python scripts/review.py reject  <item_id> --by <persona>

# Observabilidad:
python scripts/stats.py     # conteos por estado + dead-letter
```

## Estado

Las 4 fases están implementadas, cada una con tests. `make test`: **20 passed**. Invariantes de
negocio cubiertos (nada se publica sin aprobación humana; el sistema avisa cuando algo se rompe).
