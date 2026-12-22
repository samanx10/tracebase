ALTER TABLE approvals ADD COLUMN expires_at timestamptz;
UPDATE approvals SET expires_at = requested_at + interval '24 hours';
ALTER TABLE approvals ALTER COLUMN expires_at SET NOT NULL,
    ALTER COLUMN expires_at SET DEFAULT now() + interval '24 hours';
ALTER TABLE approvals DROP CONSTRAINT approvals_decision_check,
    ADD CHECK (decision IN ('pending','approved','denied','cancelled','expired'));
CREATE INDEX approvals_expiry_idx ON approvals (expires_at) WHERE decision='pending';
