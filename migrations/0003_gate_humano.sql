-- FASE 3 — Gate de aprobación humana.
-- Idempotente (re-ejecutable).

-- Audit trail: quién decidió qué sobre cada item y cuándo.
CREATE TABLE IF NOT EXISTS approvals (
  id         BIGSERIAL PRIMARY KEY,
  item_id    BIGINT NOT NULL REFERENCES items(id),
  decision   TEXT NOT NULL CHECK (decision IN ('approved', 'rejected')),
  actor      TEXT NOT NULL,
  note       TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS approvals_item_idx ON approvals (item_id);

-- Índice para listar rápido lo que está esperando aprobación.
CREATE INDEX IF NOT EXISTS items_status_idx ON items (status);

-- Estados de item usados por el gate (items.status es TEXT libre):
--   'new'              recién generado
--   'pending_approval' espera decisión humana (el worker se detiene acá)
--   'approved'         un humano lo aprobó (habilita publish)
--   'rejected'         un humano lo rechazó (nunca se publica)
--   'published'        publicado (en la prueba, simulado sin costo)
