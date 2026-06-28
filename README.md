# Forge — pipeline de generación (prueba técnica)

Forge convierte *briefs* en *items* generados. Un worker toma un job de la cola, llama a
nuestro modelo, corre un control de calidad rápido, lo guarda, y ajusta nuestros *priors*
(nuestra idea de qué está funcionando). Hoy funciona y el smoke test pasa.

Estamos por subir el volumen a ~1.000 items/día y queremos que Forge corra de forma
autónoma de punta a punta, sin que el equipo lo tenga que vigilar. También queremos que
aprenda con el tiempo. Como empresa, nunca gastamos dinero ni publicamos nada en vivo sin
que una persona lo apruebe, y cuando algo se rompe, queremos enterarnos.

## Tu tarea (unas 3-4 horas)
1. Dejarlo listo para producción a ~1.000 items/día corriendo sin supervisión.
2. Construir el paso de aprendizaje: convertir los resultados en mejores generaciones futuras.
3. Lo que decidas **no** construir, anótalo en `DESIGN.md` (qué harías y por qué). Valoramos
   el criterio sobre qué priorizar tanto como el código.

Abre un **pull request** contra `main` con tus commits y una breve explicación. Completa `DESIGN.md`.

## Expectativas de implementación
Elegí la implementación más simple que funcione, respetando SOLID y buenas prácticas
básicas. Esto no es código enterprise: priorizá tener una solución funcionando lo antes
posible por sobre una arquitectura perfecta.

## Cómo correrlo
```bash
make setup   # postgres + dependencias + migraciones
make seed    # carga los briefs y encola un job por cada uno
make worker  # corre un worker autónomo (Ctrl-C para detener; corta limpio)
make once    # procesa un solo job
make test    # corre los tests (en verde)
make reset   # baja todo
```
Necesitas Docker y Python 3.10+. El modelo es un *stub* local (`src/forge/llm_stub.py`),
así que no hay API keys ni costos.

**En Windows (PowerShell) no hay `make`**: los equivalentes directos están en `CLAUDE.md`.

### Gate de aprobación humana
El worker autónomo corre hasta JUSTO antes de publicar (acción cara/irreversible) y se detiene:
deja los items en `pending_approval`. Un humano decide:
```bash
python scripts/review.py list                                  # qué espera aprobación
python scripts/review.py approve <item_id> --by <persona>      # aprueba (y publica, simulado)
python scripts/review.py reject  <item_id> --by <persona>      # rechaza
```

### Observabilidad
```bash
python scripts/stats.py    # conteos por estado de jobs/items + registro de la dead-letter
```
El worker emite logs estructurados en JSON y "grita" (ALERT) cuando un job cae a dead-letter.

## Qué hay acá
```
src/forge/        el pipeline (db, queue, generate, qa, learn, worker, publish,
                  approval, observability, llm_stub)
migrations/       el esquema (0001_init … 0004_aprendizaje)
seed/             briefs de ejemplo
scripts/          migrate, enqueue, run_worker, run_once, review, stats
tests/            smoke + resiliencia + gate humano + observabilidad + aprendizaje
```

## Documentos
- `ANALYSIS.md` — estado inicial, gaps y plan por fases.
- `DESIGN.md` — qué se construyó y qué se decidió NO construir (y por qué).
- `GIT.md` — estrategia de branching, convención de commits y plan de PR.
- `CLAUDE.md` — memoria de proyecto / guía para desarrollo asistido por IA.
