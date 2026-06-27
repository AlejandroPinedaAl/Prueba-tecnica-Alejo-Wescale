# Estrategia de Git

Documenta el flujo de trabajo de control de versiones elegido para esta prueba y **por qué**.
El criterio de flujo de equipo se evalúa igual que el código.

## Estrategia de branching elegida

**Una sola feature branch + commits pequeños y temáticos + un Pull Request contra `main`.**

- Rama de trabajo: `feat/forge-production-ready-and-learning` (creada desde `main`).
- Todo el trabajo vive en esa rama, con commits lógicos y atómicos (uno por unidad de cambio
  con sentido propio).
- Entrega final: **un PR de la feature branch contra `main`**, tal como pide el enunciado.

```
main
  └── feat/forge-production-ready-and-learning   ← todo el trabajo, commits temáticos
                                                  → PR contra main
```

## Por qué es la correcta para este alcance

Es una prueba de ~3-4 horas, un solo autor, alcance acotado. El flujo más simple que da
trazabilidad y permite un review limpio es **trunk-based con una rama de feature**:

- **Un PR = una unidad de review.** El reviewer ve la historia completa (resiliencia → gate
  humano → observabilidad → aprendizaje) en un solo lugar, con commits que cuentan la historia.
- **Commits pequeños** permiten leer el razonamiento paso a paso y revertir con granularidad.
- **Cero overhead de coordinación**: no hay otros colaboradores con quienes sincronizar ramas.

### Alternativa descartada: una rama por fase

Podría haber abierto una rama (y un PR) por cada fase —`feat/resiliencia`, `feat/gate-humano`,
`feat/observabilidad`, `feat/aprendizaje`— al estilo de un equipo grande con feature flags y
despliegues independientes. **Lo descarté a propósito**: para una sola persona en 3-4 horas
sería *overhead* puro (4 PRs que se revisan entre sí, rebases encadenados, conflictos
artificiales) sin ningún beneficio real de aislamiento ni despliegue. A este alcance, varias
ramas serían sobre-ingeniería de proceso, el mismo error que el enunciado pide evitar en el
código. Si esto fuera un equipo de varias personas tocando el pipeline en paralelo, sí
separaría por fase.

## Convención de commits

[Conventional Commits](https://www.conventionalcommits.org/), con el **mensaje en español**
(coherencia con el repo y el enunciado, que están en español). Los prefijos se mantienen en su
forma estándar:

| Prefijo  | Uso                                            |
|----------|------------------------------------------------|
| `feat:`  | nueva funcionalidad                            |
| `fix:`   | corrección de un bug                           |
| `test:`  | agregar o ajustar tests                        |
| `docs:`  | documentación (DESIGN.md, ANALYSIS.md, etc.)   |
| `chore:` | tareas de mantenimiento / configuración        |

Ejemplos:

```
feat: agrega visibility timeout para que un job no se pierda si el worker muere
fix: deja de marcar como done los jobs que fallan; ahora reintenta con backoff
test: prueba que ningún item se publica sin aprobación humana
docs: documenta el loop de aprendizaje y las decisiones de no-construir
```

Regla de oro: **un commit, una idea.** Cada commit deja `make test` en verde.

## Plan de Pull Request

**Título:**

```
feat: Forge production-ready + loop de aprendizaje (resiliencia, gate humano, observabilidad)
```

**Esqueleto de la descripción** (se completa en la FASE 6):

```markdown
## Qué hice y por qué
- Resiliencia de cola/worker: lease/visibility timeout, reintentos con backoff,
  dead-letter, idempotencia, graceful shutdown. (Objetivo 1: correr sin supervisión.)
- Gate de aprobación humana: estado pending_approval + CLI para aprobar/rechazar +
  audit trail. El worker se detiene ANTES de cualquier acción cara/irreversible.
  (Invariante de negocio: nada se publica/gasta sin un humano.)
- Observabilidad: logging estructurado, contadores, notifier enchufable que "grita"
  cuando algo se rompe. (Invariante de negocio: enterarnos cuando algo falla.)
- Loop de aprendizaje: generate.py LEE los priors y elige variante con epsilon-greedy;
  learn.py los actualiza con el resultado del QA; persistido en DB. (Objetivo 2.)

## Qué dejé fuera a propósito (ver DESIGN.md)
- Cola distribuida real, autoscaling, Kafka/Celery, Prometheus/Grafana, PagerDuty,
  UI de aprobación, bandit contextual. A ~1.000 items/día (≈1 cada 86 s) son
  sobre-ingeniería; migraría a eso si el volumen sube ~100x.

## Cómo correrlo y probarlo
- make setup && make seed && make test   (en Windows sin make: ver README/CLAUDE.md)
- Comandos del gate humano y demo del loop de aprendizaje: ver DESIGN.md.
```

## Nota de entorno (esta máquina)

El repositorio real está en `Prueba-tecnica-Alejo-Wescale/`. En Windows **no hay `make`**, así
que los targets del Makefile se ejecutan como comandos directos de Python + `docker compose`
(ver CLAUDE.md → "Comandos"). El puerto 5432 estaba ocupado por un PostgreSQL nativo de Windows;
se liberó deteniendo ese servicio (ver ANALYSIS.md → "Notas de entorno"). El entregable
(`docker-compose.yml`) se mantiene en 5432 sin cambios.
