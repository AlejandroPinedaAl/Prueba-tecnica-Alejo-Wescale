-- FASE 5 — Loop de aprendizaje.
-- Los priors pasan a ser por (niche, variante) y guardan éxitos/intentos del QA.
-- Idempotente (re-ejecutable).

ALTER TABLE priors ADD COLUMN IF NOT EXISTS variant   TEXT NOT NULL DEFAULT 'default';
ALTER TABLE priors ADD COLUMN IF NOT EXISTS successes INT  NOT NULL DEFAULT 0;
ALTER TABLE priors ADD COLUMN IF NOT EXISTS trials    INT  NOT NULL DEFAULT 0;

-- 'weight' (señal vieja basada en la auto-confianza del modelo) se reemplaza por la tasa
-- de éxito del QA (successes/trials), que es una señal externa y más sólida.
ALTER TABLE priors DROP COLUMN IF EXISTS weight;

-- La PK pasa de (niche) a (niche, variant).
ALTER TABLE priors DROP CONSTRAINT IF EXISTS priors_pkey;
ALTER TABLE priors ADD PRIMARY KEY (niche, variant);

-- Trazabilidad: qué variante produjo cada item.
ALTER TABLE items ADD COLUMN IF NOT EXISTS variant TEXT;
