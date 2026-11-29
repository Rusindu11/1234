CREATE TABLE settings(key text PRIMARY KEY, value jsonb NOT NULL);
CREATE TABLE users (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), email text UNIQUE NOT NULL, name text NOT NULL,
 password_hash text, google_sub text UNIQUE, role text NOT NULL DEFAULT 'user' CHECK(role IN ('user','admin')),
 otp_secret text, otp_counter bigint NOT NULL DEFAULT -1, suspended boolean NOT NULL DEFAULT false,
 deleted boolean NOT NULL DEFAULT false, theme text NOT NULL DEFAULT 'dark' CHECK(theme IN('dark','light')),
 created_at timestamptz NOT NULL DEFAULT now(), CHECK(role <> 'admin' OR (otp_secret IS NOT NULL AND password_hash IS NOT NULL))
);
CREATE TABLE sessions(token_hash text PRIMARY KEY, user_id uuid NOT NULL REFERENCES users, expires_at timestamptz NOT NULL,mfa boolean NOT NULL DEFAULT false);
CREATE INDEX session_users ON sessions(user_id);
CREATE TABLE rate_buckets(key text PRIMARY KEY, hits integer NOT NULL, ends_at timestamptz NOT NULL);
CREATE TABLE audit(id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,user_id uuid REFERENCES users,action text NOT NULL,reference text NOT NULL DEFAULT '',created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE models(id text PRIMARY KEY,name text NOT NULL,provider text NOT NULL CHECK(provider IN ('ollama','compatible','openai','search')),engine text NOT NULL,
 tools text[] NOT NULL,credits integer NOT NULL CHECK(credits BETWEEN 0 AND 100000),priority integer NOT NULL DEFAULT 10,premium boolean NOT NULL DEFAULT false,enabled boolean NOT NULL DEFAULT true,
 estimate_minor numeric(14,4) CHECK(estimate_minor>=0),currency text NOT NULL DEFAULT 'LKR' CHECK(currency IN('LKR','USD')),health text NOT NULL DEFAULT 'unprobed',checked_at timestamptz);
CREATE TABLE features(id text PRIMARY KEY,enabled boolean NOT NULL DEFAULT true);
CREATE TABLE plans(id text PRIMARY KEY,name text NOT NULL,interval text NOT NULL CHECK(interval IN ('month','year','pack')),months integer NOT NULL CHECK(months BETWEEN 0 AND 120),
 price_minor bigint NOT NULL CHECK(price_minor BETWEEN 1 AND 999999999),currency text NOT NULL CHECK(currency IN ('LKR','USD')),credits integer NOT NULL CHECK(credits BETWEEN 1 AND 100000000),
 discount integer NOT NULL DEFAULT 0 CHECK(discount BETWEEN 0 AND 95), enabled boolean NOT NULL DEFAULT true, tools text[] NOT NULL DEFAULT '{}',models text[] NOT NULL DEFAULT '{}',daily_limit integer NOT NULL DEFAULT 100 CHECK(daily_limit BETWEEN 1 AND 100000), CHECK((interval='pack')=(months=0)));
CREATE TABLE orders(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),user_id uuid NOT NULL REFERENCES users,idem text NOT NULL,plan_id text NOT NULL REFERENCES plans,name text NOT NULL,
 amount_minor bigint NOT NULL CHECK(amount_minor>0),currency text NOT NULL,credits integer NOT NULL CHECK(credits>0),interval text NOT NULL,months integer NOT NULL,tools text[] NOT NULL,models text[] NOT NULL,daily_limit integer NOT NULL,
 status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','paid','failed','cancelled','refund_pending','refunded','disputed')),
 provider_ref text UNIQUE,card_brand text,card_last4 char(4) CHECK(card_last4 ~ '^[0-9]{4}$'),created_at timestamptz NOT NULL DEFAULT now(), paid_at timestamptz,reconciled_at timestamptz, UNIQUE(user_id,idem));
CREATE INDEX orders_owner ON orders(user_id, created_at DESC);
CREATE TABLE subscriptions(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),order_id uuid UNIQUE REFERENCES orders,user_id uuid NOT NULL REFERENCES users,start_at timestamptz NOT NULL,end_at timestamptz NOT NULL,
 reminders boolean NOT NULL DEFAULT true,revoked boolean NOT NULL DEFAULT false,CHECK(end_at>start_at));
CREATE INDEX sub_active ON subscriptions(user_id,start_at,end_at);
CREATE TABLE lots(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),user_id uuid NOT NULL REFERENCES users,source text NOT NULL,ref text UNIQUE NOT NULL,order_id uuid UNIQUE REFERENCES orders,
 original integer NOT NULL CHECK(original>0), remaining integer NOT NULL, held integer NOT NULL DEFAULT 0,start_at timestamptz NOT NULL DEFAULT now(),expires_at timestamptz,
 CHECK(0<=held AND held<=remaining AND remaining<=original),CHECK(expires_at IS NULL OR expires_at>start_at));
CREATE INDEX credit_owner ON lots(user_id,expires_at);
CREATE TABLE credit_events(id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,user_id uuid NOT NULL REFERENCES users,ref text UNIQUE NOT NULL,kind text NOT NULL,delta integer NOT NULL,created_at timestamptz NOT NULL DEFAULT now());
-- Each immutable journal is exactly two equal, opposite postings, in one currency.
CREATE TABLE journals(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),event_key text UNIQUE NOT NULL,user_id uuid REFERENCES users,reference text NOT NULL,category text NOT NULL,
 debit text NOT NULL,credit text NOT NULL,amount_minor bigint NOT NULL CHECK(amount_minor>0),currency text NOT NULL CHECK(currency IN('LKR','USD')),created_at timestamptz NOT NULL DEFAULT now(),CHECK(debit<>credit));
CREATE INDEX journals_period ON journals(currency,created_at);
CREATE VIEW ledger_lines AS SELECT id,created_at,currency,debit AS account, amount_minor AS signed_minor FROM journals UNION ALL SELECT id,created_at,currency,credit,-amount_minor FROM journals;
CREATE FUNCTION immutable_entry() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'append-only record'; END $$;
CREATE TRIGGER protect_journals BEFORE UPDATE OR DELETE ON journals FOR EACH ROW EXECUTE FUNCTION immutable_entry();
CREATE TRIGGER protect_movements BEFORE UPDATE OR DELETE ON credit_events FOR EACH ROW EXECUTE FUNCTION immutable_entry();
CREATE TRIGGER protect_audit BEFORE UPDATE OR DELETE ON audit FOR EACH ROW EXECUTE FUNCTION immutable_entry();
CREATE TABLE files(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),user_id uuid NOT NULL REFERENCES users,name text NOT NULL,mime text NOT NULL,bytes bytea NOT NULL CHECK(octet_length(bytes)<=33554432),created_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX files_owner ON files(user_id);
CREATE TABLE threads(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),user_id uuid NOT NULL REFERENCES users,title text NOT NULL,tool text NOT NULL,saved boolean NOT NULL DEFAULT false,updated_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX recent_threads ON threads(user_id,updated_at DESC);
CREATE TABLE jobs(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),user_id uuid NOT NULL REFERENCES users,thread_id uuid REFERENCES threads ON DELETE SET NULL,idem text NOT NULL,fingerprint text NOT NULL,tool text NOT NULL,prompt text NOT NULL,
 attachment_id uuid REFERENCES files ON DELETE SET NULL,route jsonb NOT NULL,quote integer NOT NULL CHECK(quote>=0),status text NOT NULL DEFAULT 'queued' CHECK(status IN('queued','running','failed','succeeded')),error text,
 created_at timestamptz NOT NULL DEFAULT now(),started_at timestamptz,finished_at timestamptz, UNIQUE(user_id,idem));
CREATE INDEX queue_claim ON jobs(created_at) WHERE status='queued';
CREATE UNIQUE INDEX one_active_per_thread ON jobs(thread_id) WHERE status IN ('queued','running');
CREATE INDEX job_owner ON jobs(user_id,created_at);
CREATE TABLE holds(job_id uuid REFERENCES jobs,lot_id uuid REFERENCES lots,units integer NOT NULL CHECK(units>0),PRIMARY KEY(job_id,lot_id));
CREATE TABLE messages(id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,thread_id uuid REFERENCES threads ON DELETE CASCADE,role text NOT NULL CHECK(role IN('assistant','user')),content text NOT NULL,file_id uuid REFERENCES files ON DELETE SET NULL,created_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX thread_messages ON messages(thread_id,id);
CREATE TABLE usage(id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,job_id uuid REFERENCES jobs,user_id uuid REFERENCES users,model_id text NOT NULL,provider text NOT NULL,tool text NOT NULL,status text NOT NULL,
 quantity integer NOT NULL,unit text NOT NULL,credits integer NOT NULL DEFAULT 0,estimated_cost_minor numeric(14,4),actual_cost_minor bigint CHECK(actual_cost_minor>=0),currency text NOT NULL,revenue_estimates jsonb NOT NULL DEFAULT '{}',created_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX usage_period ON usage(currency,created_at);
CREATE TABLE notices(id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,user_id uuid REFERENCES users,title text NOT NULL,body text NOT NULL,ref text UNIQUE NOT NULL,is_read boolean NOT NULL DEFAULT false,created_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX inbox ON notices(user_id,created_at DESC);
CREATE TABLE admin_ops(idem text PRIMARY KEY,fingerprint text NOT NULL,admin_id uuid NOT NULL REFERENCES users);
