import random

from .db import connect

# Variantes (estrategias de generación) entre las que el sistema aprende a elegir.
# A este volumen, un conjunto chico y fijo es más que suficiente.
VARIANTS = ["directo", "narrativo", "minimal"]

# Epsilon-greedy: probabilidad de EXPLORAR (probar una variante al azar) en vez de EXPLOTAR
# la mejor conocida. 20% evita quedar atrapado en un óptimo local sin dejar de aprovechar
# lo que ya funciona.
EPSILON = 0.2


def _success_rates(niche):
    """Tasa de éxito del QA por variante para un niche, suavizada (estilo Beta(1,1)/Laplace):
    una variante sin datos vale 0.5, así la exploración puede descubrirla y el estimador
    converge sin saltos bruscos."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT variant, successes, trials FROM priors WHERE niche = %s", (niche,)
        ).fetchall()
    return {r["variant"]: (r["successes"] + 1) / (r["trials"] + 2) for r in rows}


def choose_variant(niche, epsilon=EPSILON, rng=random):
    """Elige una variante con epsilon-greedy leyendo los priors: con prob. epsilon explora al
    azar; si no, explota la variante con mayor tasa de éxito del QA para ese niche."""
    if rng.random() < epsilon:
        return rng.choice(VARIANTS)
    rates = _success_rates(niche)
    return max(VARIANTS, key=lambda v: rates.get(v, 0.5))


def update_priors(niche, variant, success):
    """Actualiza el prior (niche, variant) con el resultado del QA. La señal es el QA
    (externo), no la auto-confianza del modelo. Persistido en DB para sobrevivir reinicios."""
    inc = 1 if success else 0
    with connect() as conn:
        conn.execute(
            "INSERT INTO priors (niche, variant, successes, trials) VALUES (%s, %s, %s, 1) "
            "ON CONFLICT (niche, variant) DO UPDATE SET "
            "successes = priors.successes + %s, trials = priors.trials + 1, updated_at = now()",
            (niche, variant, inc, inc),
        )
        conn.commit()
