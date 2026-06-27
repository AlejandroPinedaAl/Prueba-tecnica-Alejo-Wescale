-- FASE 2 — Resiliencia de cola/worker.
-- Idempotente (re-ejecutable): usa IF NOT EXISTS en todo.

-- Cola: control de reintentos, disponibilidad (para el backoff), lease (visibility
-- timeout) y registro del último error de un job.
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS attempts          INT         NOT NULL DEFAULT 0;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS available_at      TIMESTAMPTZ NOT NULL DEFAULT now();
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS lease_expires_at  TIMESTAMPTZ;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS last_error        TEXT;

-- Índice de apoyo al claim (filtra por estado y disponibilidad).
CREATE INDEX IF NOT EXISTS jobs_claim_idx ON jobs (status, available_at);

-- Idempotencia: un job produce a lo sumo UN item. Si el worker muere tras insertar
-- el item pero antes de cerrar el job, el reproceso no duplica.
ALTER TABLE items ADD COLUMN IF NOT EXISTS job_id BIGINT REFERENCES jobs(id);
-- Índice único normal: Postgres trata los NULL como distintos, así que las filas legacy
-- sin job_id conviven, y un índice no parcial permite usar ON CONFLICT (job_id) sin repetir
-- predicado (un índice parcial obligaría a eso para inferirse).
CREATE UNIQUE INDEX IF NOT EXISTS items_job_id_uq ON items (job_id);
