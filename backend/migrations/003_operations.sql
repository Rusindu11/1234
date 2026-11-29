ALTER TABLE sessions ADD COLUMN created_at timestamptz NOT NULL DEFAULT now();
CREATE TABLE worker_status(id text PRIMARY KEY,last_seen timestamptz NOT NULL DEFAULT now());
CREATE TABLE funding(job_id uuid NOT NULL REFERENCES jobs,lot_id uuid NOT NULL REFERENCES lots,units integer NOT NULL CHECK(units>0),attributed_minor numeric(18,4) NOT NULL CHECK(attributed_minor>=0),currency text NOT NULL,PRIMARY KEY(job_id,lot_id));
CREATE INDEX finance_reference ON journals(reference);
CREATE INDEX payments_status ON orders(status,created_at);
