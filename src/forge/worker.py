import logging
import signal
import time

from .db import connect
from .queue import claim_job
from .generate import run_generation
from .qa import check
from .learn import update_priors
from .observability import Counters, LoggingNotifier, get_logger, log_event
# OJO: publish NO se cablea acá a propósito. Es una acción cara/irreversible (gasta dinero y
# toca la tienda viva) y requiere aprobación humana. El worker autónomo corre hasta JUSTO
# antes de publicar y se detiene (gate en approval.py / scripts/review.py).

# Tras agotar los intentos, el job va a dead-letter (no se pierde, queda para inspección).
MAX_ATTEMPTS = 5
# Backoff exponencial entre reintentos: 2, 4, 8, 16 s ... con tope.
BACKOFF_BASE_SECONDS = 2
BACKOFF_CAP_SECONDS = 300

log = get_logger("worker")
counters = Counters()
# Notifier enchufable: por defecto "grita" por el log. Reemplazable por Slack/PagerDuty.
notifier = LoggingNotifier()

# Flag de apagado limpio (lo setea el handler de señal).
_shutdown = False


def request_shutdown(signum, frame):
    """Handler de SIGINT/SIGTERM: pide una parada limpia. No interrumpe el job en curso;
    lo deja terminar y corta el loop en la próxima vuelta, así no quedan jobs huérfanos."""
    global _shutdown
    _shutdown = True
    log_event(log, logging.INFO, "worker.shutdown_requested")


def _backoff_seconds(attempts: int) -> int:
    return min(BACKOFF_BASE_SECONDS * (2 ** (attempts - 1)), BACKOFF_CAP_SECONDS)


def process(job_id):
    """Procesa un job: genera, QA, aprende, deja el item esperando aprobación y cierra.
    Ante un fallo no lo marca 'done': lo reintenta con backoff o lo manda a dead-letter."""
    with connect() as conn:
        job = conn.execute("SELECT * FROM jobs WHERE id = %s", (job_id,)).fetchone()
        brief = conn.execute(
            "SELECT * FROM briefs WHERE id = %s", (job["brief_id"],)
        ).fetchone()
    try:
        gen = run_generation(brief, job_id)
        qa_ok = check({"score": gen["self_confidence"]})
        if not qa_ok:
            log_event(log, logging.WARNING, "qa.weak", job_id=job_id, score=gen["self_confidence"])
        # APRENDIZAJE: actualizamos los priors con el resultado del QA (señal externa).
        update_priors(brief["niche"], gen["variant"], qa_ok)
        # GATE HUMANO: el item queda esperando aprobación. El worker no publica.
        _await_approval(gen["item_id"])
        _finish(job_id, "done")
        counters.processed += 1
        log_event(
            log, logging.INFO, "job.done",
            job_id=job_id, item_id=gen["item_id"], variant=gen["variant"],
        )
    except Exception as e:
        _handle_failure(job_id, job["attempts"], e)


def _handle_failure(job_id, attempts, err):
    counters.failed += 1
    if attempts >= MAX_ATTEMPTS:
        _dead_letter(job_id, err)
        counters.dead_letter += 1
        log_event(
            log, logging.ERROR, "job.dead_letter",
            job_id=job_id, attempts=attempts, error=str(err),
        )
        # El sistema "grita": un job se perdió de forma permanente y alguien debe mirarlo.
        notifier.alert(
            f"job {job_id} a dead-letter tras {attempts} intentos",
            job_id=job_id, error=str(err),
        )
    else:
        delay = _backoff_seconds(attempts)
        _retry_later(job_id, delay, err)
        counters.retried += 1
        log_event(
            log, logging.WARNING, "job.retry",
            job_id=job_id, attempt=attempts, max=MAX_ATTEMPTS, delay_s=delay, error=str(err),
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
    global _shutdown, counters
    _shutdown = False
    counters = Counters()
    try:
        signal.signal(signal.SIGINT, request_shutdown)
        signal.signal(signal.SIGTERM, request_shutdown)
    except ValueError:
        pass  # fuera del hilo principal (algunos tests): seguimos sin handlers de señal
    log_event(log, logging.INFO, "worker.started")
    while not _shutdown:
        job_id = claim_job()
        if job_id is None:
            _interruptible_sleep(poll_interval)
            continue
        log_event(log, logging.INFO, "job.processing", job_id=job_id)
        process(job_id)
    log_event(log, logging.INFO, "worker.stopped", **counters.as_dict())


def _interruptible_sleep(seconds: float):
    """Duerme en tramos cortos para reaccionar rápido a una señal de apagado."""
    step = 0.1
    waited = 0.0
    while waited < seconds and not _shutdown:
        time.sleep(step)
        waited += step
