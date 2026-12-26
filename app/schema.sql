-- Idempotent: runs at every start, under an advisory lock.
-- Roles belong to the whole server, so another database may be creating them at this moment.
DO $$ DECLARE r text; BEGIN
  FOREACH r IN ARRAY ARRAY['customer_session', 'staff_session'] LOOP
    BEGIN
      IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
        EXECUTE format('CREATE ROLE %I NOLOGIN', r);
      END IF;
    EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL;
    END;
    IF NOT pg_has_role(current_user, r, 'SET') THEN
      EXECUTE format('GRANT %I TO CURRENT_USER WITH SET TRUE', r);
    END IF;
  END LOOP;
END $$;
GRANT USAGE ON SCHEMA public TO customer_session, staff_session;

CREATE TABLE IF NOT EXISTS orders (
  tenant      text NOT NULL,
  order_id    text NOT NULL,             -- NOT unique alone: brands reuse the same numbers
  phone       text NOT NULL,
  item        text NOT NULL,
  qty         int  NOT NULL,
  total_bdt   int  CHECK (total_bdt > 0),                    -- NULL = export value could not be trusted
  order_date  date,                                          -- NULL = export value could not be trusted
  status      text NOT NULL CHECK (status IN
              ('placed','packed','shipped','delivered','cancelled','refunded','unknown')),
  payment     text NOT NULL,
  address     text,
  issues      text[] NOT NULL DEFAULT '{}',
  updated_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant, order_id)
);
CREATE INDEX IF NOT EXISTS orders_customer ON orders (tenant, phone);

CREATE TABLE IF NOT EXISTS policies (
  tenant         text NOT NULL,
  version        int  NOT NULL,
  effective_from timestamptz NOT NULL,
  body           text NOT NULL,
  rules          jsonb NOT NULL,
  created_by     text NOT NULL,
  created_at     timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant, version)
);

CREATE TABLE IF NOT EXISTS events (
  tenant       text NOT NULL,
  event_id     text NOT NULL,
  phone        text NOT NULL,
  seq          int  NOT NULL,
  sent_at      timestamptz NOT NULL,
  body         text NOT NULL,
  body_hash    text NOT NULL,
  status       text NOT NULL DEFAULT 'received' CHECK (status IN ('received','done')),
  lease_until  timestamptz NOT NULL,
  attempts     int NOT NULL DEFAULT 1,
  response     jsonb,
  model_usage  jsonb,
  cost_usd     numeric(12,8) NOT NULL DEFAULT 0,
  latency_ms   int,
  received_at  timestamptz NOT NULL DEFAULT now(),
  done_at      timestamptz,
  PRIMARY KEY (tenant, event_id)
);
CREATE INDEX IF NOT EXISTS events_conversation ON events (tenant, phone, seq);
CREATE INDEX IF NOT EXISTS events_received_at ON events (received_at);

CREATE TABLE IF NOT EXISTS refunds (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant            text NOT NULL,
  order_id          text NOT NULL,
  phone             text NOT NULL,
  amount_bdt        int  NOT NULL CHECK (amount_bdt > 0),
  status            text NOT NULL CHECK (status IN
                    ('pending_approval','approved','succeeded','rejected','needs_attention')),
  reason            text NOT NULL,
  notes             text[] NOT NULL DEFAULT '{}',
  photo_required    boolean NOT NULL DEFAULT false,
  policy_version    int  NOT NULL,
  event_id          text NOT NULL,
  language          text NOT NULL,
  decided_by        text,
  decided_at        timestamptz,
  attempts          int NOT NULL DEFAULT 0,
  next_attempt_at   timestamptz NOT NULL DEFAULT now(),
  lease_until       timestamptz,
  last_error        text,
  provider_refund_id text,
  created_at        timestamptz NOT NULL DEFAULT now(),
  updated_at        timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant, order_id),              -- one refund per order, for ever
  FOREIGN KEY (tenant, order_id) REFERENCES orders,
  -- Money above the limit cannot leave 'pending_approval' without a named person.
  CONSTRAINT human_above_limit CHECK (
    status IN ('pending_approval','rejected') OR decided_by LIKE 'staff:%' OR
    (amount_bdt <= 2000 AND decided_by = 'policy-engine'))
);
-- Messages that seem to take the request back: [{at, event_id, text}]. The approver must have seen them all.
ALTER TABLE refunds ADD COLUMN IF NOT EXISTS withdrawals jsonb NOT NULL DEFAULT '[]';
CREATE INDEX IF NOT EXISTS refunds_due ON refunds (next_attempt_at) WHERE status = 'approved';

CREATE TABLE IF NOT EXISTS handovers (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant     text NOT NULL,
  phone      text NOT NULL,
  status     text NOT NULL DEFAULT 'open' CHECK (status IN ('open','closed')),
  entries    jsonb NOT NULL,             -- [{at, event_id, reason, order_id, text}]
  closed_by  text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_handover ON handovers (tenant, phone) WHERE status = 'open';

-- Messages the webhook response cannot carry: refund results, replies finished after a crash.
CREATE TABLE IF NOT EXISTS outbound (
  id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  tenant      text NOT NULL,
  phone       text NOT NULL,
  dedupe_key  text NOT NULL,
  body        text NOT NULL,
  created_at  timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant, dedupe_key)
);

CREATE TABLE IF NOT EXISTS audit_log (
  id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  at             timestamptz NOT NULL DEFAULT clock_timestamp(),
  tenant         text NOT NULL,
  actor          text NOT NULL,
  action         text NOT NULL,
  event_id       text,
  order_id       text,
  refund_id      uuid,
  policy_version int,
  inputs         jsonb NOT NULL DEFAULT '{}',
  outcome        jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS audit_lookup ON audit_log (tenant, order_id, event_id);

CREATE OR REPLACE FUNCTION forbid_change() RETURNS trigger LANGUAGE plpgsql AS
$$ BEGIN RAISE EXCEPTION '% is append-only', TG_TABLE_NAME; END $$;
CREATE OR REPLACE TRIGGER audit_append_only BEFORE UPDATE OR DELETE ON audit_log
  FOR EACH ROW EXECUTE FUNCTION forbid_change();
CREATE OR REPLACE TRIGGER policies_append_only BEFORE UPDATE OR DELETE ON policies
  FOR EACH ROW EXECUTE FUNCTION forbid_change();

-- Isolation. A message is handled as customer_session, which can only ever see one brand AND one phone.
-- Staff requests run as staff_session, limited to the brands on their token.
GRANT SELECT ON orders, policies, events, refunds, handovers TO customer_session, staff_session;
GRANT UPDATE (status, address, updated_at) ON orders TO customer_session;
GRANT UPDATE (status, response, model_usage, cost_usd, latency_ms, done_at) ON events TO customer_session;
GRANT INSERT ON refunds, handovers, audit_log TO customer_session;
GRANT UPDATE (withdrawals, updated_at) ON refunds TO customer_session;
GRANT UPDATE (entries, updated_at) ON handovers TO customer_session;
GRANT INSERT ON policies, audit_log TO staff_session;
GRANT UPDATE ON refunds, handovers TO staff_session;
GRANT INSERT ON outbound TO staff_session;
GRANT SELECT ON audit_log, outbound TO staff_session;

DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['orders','events','refunds','handovers','policies','audit_log','outbound'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS staff ON %I', t);
    EXECUTE format($p$CREATE POLICY staff ON %I TO staff_session
      USING (tenant = ANY (string_to_array(current_setting('app.tenants', true), ',')))$p$, t);
    EXECUTE format('DROP POLICY IF EXISTS customer ON %I', t);
  END LOOP;
  FOREACH t IN ARRAY ARRAY['orders','events','refunds','handovers'] LOOP
    EXECUTE format($p$CREATE POLICY customer ON %I TO customer_session
      USING (tenant = current_setting('app.tenant', true) AND phone = current_setting('app.phone', true))$p$, t);
  END LOOP;
  FOREACH t IN ARRAY ARRAY['policies','audit_log'] LOOP
    EXECUTE format($p$CREATE POLICY customer ON %I TO customer_session
      USING (tenant = current_setting('app.tenant', true))$p$, t);
  END LOOP;
END $$;
