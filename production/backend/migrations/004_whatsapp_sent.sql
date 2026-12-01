-- WhatsApp sends that must go out once per phone per template ("WhatsApp by CP city" rule action).
-- Claimed before the send, deleted again if Interakt refuses it. Idempotent: safe to re-run.
CREATE TABLE IF NOT EXISTS whatsapp_sent (
  phone text NOT NULL,
  template text NOT NULL,
  call_id text,
  sent_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (phone, template)
);
