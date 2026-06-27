import signal
import time

from .db import connect
from .queue import claim_job
from .generate import run_generation
from .qa import check
from .learn import update_priors
# OJO: publish NO se cablea acá a propósito. Es una acción cara/irreversible (gasta dinero y
# toca la tienda viva) y requiere aprobación humana. El worker autónomo corre hasta JUSTO
# antes de publicar y se detiene. El gate human-in-the-loop se implementa en la FASE 3.

# Tras agotar los intentos, el job va a dead-letter (no se pierde, queda para inspección).
MAX_ATTEMPTS = 5
# Backoff exponencial entre reintentos: 2, 4, 8, 16 s ... con tope.
BACKOFF_BASE_SECONDS = 2
BACKOFF_CAP_SECONDS = 300

# Flag de apagado limpio (lo setea el handler de señal).
_shutdown = False


def request_shutdown(signum, frame):
    """Handler de SIGINT/SIGTERM: pide una parada limpia. No interrumpe el job en curso;
    lo deja terminar y corta el loop en la próxima vuelta, así no quedan jobs huérfanos."""
    global _shutdown
    _shutdown = True
    print("apagado solicitado: termino el job en curso y salgo")


def _backoff_seconds(attempts: int) -> int:
    return min(BACKOFF_BASE_SECONDS * (2 ** (attempts - 1)), BACKOFF_CAP_SECONDS)


def process(job_id):
    """Procesa un job: genera, QA, aprende y cierra. Ante un fallo no lo marca 'done':
    lo reintenta con backoff o lo manda a dead-letter si agotó los intentos."""
    with connect() as conn:
        job = conn.execute("SELECT * FROM jobs WHERE id = %s", (job_id,)).fetchone()
        brief = conn.execute(
            "SELECT * FROM briefs WHERE id = %s", (job["brief_id"],)
        ).fetchone()
    try:
        gen = run_generation(brief, job_id)
        if not check({"score": gen["self_confidence"]}):
            print(f"  qa débil para el job {job_id} (score={gen['self_confidence']})")
        update_priors(brief, gen)
        # GATE HUMANO: el item queda esperando aprobación. El worker autónomo se detiene
        # acá; NO publica (acción cara/irreversible). Un humano aprueba/rechaza por CLI.
        _await_approval(gen["item_id"])
        _finish(job_id, "done")
    except Exception as e:
        _handle_failure(job_id, job["attempts"], e)


def _handle_failure(job_id, attempts, err):
    if attempts >= MAX_ATTEMPTS:
        _dead_letter(job_id, err)
        # TODO(FASE 4): disparar el notifier (ALERT) cuando un job cae a dead-letter.
        print(f"  job {job_id} -> DEAD-LETTER tras {attempts} intentos: {err}")
    else:
        delay = _backoff_seconds(attempts)
        _retry_later(job_id, delay, err)
        print(
            f"  job {job_id} falló (intento {attempts}/{MAX_ATTEMPTS}); "
            f"reintenta en {delay}s: {err}"
        )


def _await_approval(item_id):
    """Deja el item esperando aprobación humana. El guard `status='new'` lo hace idempotente:
    un reproceso no revierte un item ya aprobado/publicado a 'pending_approval'."""
    with connect() as conn:
        conn.execute(
            "UPDATE items SET status = 'pending_approval' "
            "WHERE id = %s AND status = 'new'",
            (item_id,),
        )
        conn.commit()


def _finish(job_id, status):
    with connect() as conn:
        conn.execute(
            "UPDATE jobs SET status = %s, finished_at = now(), lease_expires_at = NULL "
            "WHERE id = %s",
            (status, job_id),
        )
        conn.commit()


def _retry_later(job_id, delay_seconds, err):
    with connect() as conn:
        conn.execute(
            "UPDATE jobs SET status = 'pending', "
            "available_at = now() + make_interval(secs => %s), "
            "lease_expires_at = NULL, last_error = %s WHERE id = %s",
            (delay_seconds, str(err), job_id),
        )
        conn.commit()


def _dead_letter(job_id, err):
    with connect() as conn:
        conn.execute(
            "UPDATE jobs SET status = 'dead_letter', finished_at = now(), "
            "lease_expires_at = NULL, last_error = %s WHERE id = %s",
            (str(err), job_id),
        )
        conn.commit()


def main(poll_interval: float = 1.0):
    """Loop principal del worker. Toma jobs y los procesa hasta que se pide el apagado."""
    global _shutdown
    _shutdown = False
    try:
        signal.signal(signal.SIGINT, request_shutdown)
        signal.signal(signal.SIGTERM, request_shutdown)
    except ValueError:
        pass  # fuera del hilo principal (algunos tests): seguimos sin handlers de señal
    print("worker started")
    while not _shutdown:
        job_id = claim_job()
        if job_id is None:
            _interruptible_sleep(poll_interval)
            continue
        print(f"processing job {job_id}")
        process(job_id)
    print("worker detenido limpio")


def _interruptible_sleep(seconds: float):
    """Duerme en tramos cortos para reaccionar rápido a una señal de apagado."""
    step = 0.1
    waited = 0.0
    while waited < seconds and not _shutdown:
        time.sleep(step)
        waited += step
