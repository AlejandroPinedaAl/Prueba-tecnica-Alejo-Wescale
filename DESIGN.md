# Notas de diseño — Forge

> **Estado: BORRADOR** (se finaliza en la fase de cierre, cuando el código esté implementado).

Este documento explica **qué construí y por qué**, y —tan importante como eso— **qué decidí
deliberadamente NO construir y por qué**. El contexto que gobierna todas las decisiones:

> **~1.000 items/día ≈ 1 cada 86 segundos.** Es un volumen **bajísimo**. Un solo worker lo
> procesa de sobra. El enunciado **no** pide rendimiento ni escala: pide **fiabilidad/autonomía,
> gate de aprobación humana, observabilidad y un loop de aprendizaje**. Por eso la solución es
> la más simple que cumple esos cuatro objetivos, no la más "enterprise".

---

## Parte A — Qué voy a construir y por qué

### 1. Resiliencia de cola y worker (Objetivo: correr sin supervisión)
- **Lease / visibility timeout**: un job tomado (`running`) tiene un dueño y un vencimiento; si
  el worker muere, otro lo puede reclamar pasado el timeout. Hoy un job en `running` queda
  huérfano para siempre.
- **Reintentos con backoff**: los fallos transitorios (el stub falla ~10%) se reintentan unas
  pocas veces con espera creciente, en vez de tragarse como `done`.
- **Dead-letter**: lo que falla de forma permanente (agotó reintentos) va a un estado
  `dead_letter` para inspección, no se pierde.
- **Idempotencia**: reprocesar un job no duplica items.
- **Graceful shutdown**: Ctrl-C termina el job en curso (o lo libera) y corta limpio.
- *Por qué*: es el corazón de "autónomo de punta a punta sin que el equipo lo vigile".

### 2. Gate de aprobación humana (Restricción: nada se publica/gasta sin un humano)
- Tras un QA OK, el item queda en **`pending_approval`** (no se publica solo).
- **CLI** para que un humano **apruebe** o **rechace**, con **audit trail** (quién/cuándo/decisión).
- El worker autónomo corre **hasta justo antes** de `publish` (acción cara/irreversible) y se
  **detiene**. Como el modelo es un stub sin costos, lo que demuestro es el **patrón**
  human-in-the-loop, no una integración real de pago.
- *Por qué*: es un invariante de negocio explícito y no negociable.

### 3. Observabilidad / alerting (Restricción: enterarnos cuando algo se rompe)
- **Logging estructurado** y **contadores** (procesados / fallidos / reintentados).
- Registro de fallos / DLQ consultable.
- **Notifier enchufable** (interface + stub que loguea `ALERT: ...`). El sistema puede "gritar".
- *Por qué*: hoy los fallos solo hacen `print` y nadie se entera.

### 4. Loop de aprendizaje (Objetivo: que mejore con el tiempo)
- `generate.py` **lee** los priors y **elige variante** con **epsilon-greedy** (explora a veces,
  explota lo que funciona el resto).
- `learn.py` actualiza los priors con el **resultado del QA** (señal externa real), no con la
  auto-confianza del modelo.
- Persistido en DB (sobrevive reinicios) y observable.
- Un **test** demuestra que, dada una variante que el QA aprueba más, la selección converge
  hacia ella.
- *Por qué*: hoy el loop está **abierto** (los priors se escriben pero no se usan).

---

## Parte B — Qué decido NO construir (y por qué)

Todo lo siguiente sería **sobre-ingeniería** para ~1.000 items/día. Lo migraría si el volumen
subiera ~100x (≈100.000/día) o aparecieran requisitos nuevos.

| No construyo | Por qué no, a este volumen | Cuándo sí |
|--------------|----------------------------|-----------|
| **Cola distribuida** (Kafka, RabbitMQ, SQS, Celery) | Postgres `SELECT ... FOR UPDATE SKIP LOCKED` es una cola perfectamente buena para 1/86s y ya tenemos Postgres. Un broker extra es otra pieza que operar y monitorear. | Múltiples workers/altísimo throughput o fan-out entre servicios. |
| **Autoscaling / múltiples workers** | Un worker procesa 1.000/día con la mano en el bolsillo. | El backlog crece más rápido de lo que un worker consume. |
| **Prometheus / Grafana / OpenTelemetry** | Contadores en DB + logs estructurados alcanzan para "enterarse". Un stack de métricas es operación sin pago a este tamaño. | Varios servicios, SLOs, dashboards en vivo. |
| **PagerDuty / Slack real** | El notifier es una **interface**; el stub loguea `ALERT:`. Cambiarlo por Slack/PagerDuty es implementar la interface, sin tocar el pipeline. | Hay un equipo de guardia real. |
| **UI de aprobación** | Una **CLI** demuestra el mismo patrón human-in-the-loop con una fracción del esfuerzo. | Aprobadores no técnicos / volumen de revisión alto. |
| **Bandit contextual / RL** | Epsilon-greedy sobre tasa de éxito del QA por (niche, variante) es simple, explicable y suficiente para sesgar la generación. | Muchas features de contexto y señal abundante que justifiquen el modelo. |
| **Orquestador (Airflow/Temporal)** | El worker + la cola en Postgres cubren el flujo. Un orquestador es infraestructura para DAGs complejos. | Workflows multi-etapa con dependencias y reintentos sofisticados entre servicios. |

---

## Supuestos y decisiones de alto impacto (a confirmar/registrar)

- **"Publicar en vivo"** = la acción cara/irreversible de `publish` (gasta dinero y toca la
  tienda viva). Es el límite exacto donde el worker autónomo se detiene.
- **"Variante"** para el aprendizaje: como el brief ya fija el `niche`, introduzco una pequeña
  dimensión de **estrategia de generación** que `generate` sí controla, con priors por
  `(niche, variante)`. (Detalle final en FASE 5.)
- **Scheduler vs worker siempre-encendido**: un worker de larga duración (`run_worker.py`) con
  graceful shutdown alcanza; no hace falta un scheduler externo a este volumen.
- **Items débiles de QA**: decidir si frenan antes del gate o pasan a `pending_approval`
  marcados como débiles (se define en FASE 3).
