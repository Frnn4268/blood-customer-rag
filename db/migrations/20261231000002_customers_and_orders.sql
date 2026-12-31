-- migrate:up

CREATE TABLE app.customers (
    id bigint PRIMARY KEY,
    full_name text NOT NULL CHECK (length(full_name) BETWEEN 1 AND 200),
    email text NOT NULL UNIQUE CHECK (length(email) BETWEEN 3 AND 254),
    country text NOT NULL CHECK (length(country) BETWEEN 1 AND 80)
);

CREATE TABLE app.support_assignments (
    support_subject text NOT NULL,
    customer_id bigint NOT NULL REFERENCES app.customers ON DELETE CASCADE,
    PRIMARY KEY (support_subject, customer_id)
);
CREATE INDEX ON app.support_assignments (customer_id);

CREATE TABLE app.products (
    code text PRIMARY KEY CHECK (length(code) BETWEEN 1 AND 40),
    description text NOT NULL
);

CREATE TABLE app.orders (
    id text PRIMARY KEY CHECK (length(id) BETWEEN 1 AND 40),
    customer_id bigint NOT NULL REFERENCES app.customers ON DELETE CASCADE,
    placed_at timestamptz NOT NULL,
    cancelled boolean NOT NULL DEFAULT false
);
CREATE INDEX ON app.orders (customer_id, placed_at DESC);

CREATE TABLE app.order_items (
    order_id text NOT NULL REFERENCES app.orders ON DELETE CASCADE,
    line integer NOT NULL CHECK (line > 0),
    product_code text NOT NULL REFERENCES app.products,
    quantity integer NOT NULL CHECK (quantity <> 0),
    unit_price numeric(12, 4) NOT NULL,
    PRIMARY KEY (order_id, line)
);
CREATE INDEX ON app.order_items (product_code);

-- FORCE applies the policies to the table owner too. Only superusers bypass them.
ALTER TABLE app.customers ENABLE ROW LEVEL SECURITY;
ALTER TABLE app.customers FORCE ROW LEVEL SECURITY;
ALTER TABLE app.support_assignments ENABLE ROW LEVEL SECURITY;
ALTER TABLE app.support_assignments FORCE ROW LEVEL SECURITY;
ALTER TABLE app.products ENABLE ROW LEVEL SECURITY;
ALTER TABLE app.products FORCE ROW LEVEL SECURITY;
ALTER TABLE app.orders ENABLE ROW LEVEL SECURITY;
ALTER TABLE app.orders FORCE ROW LEVEL SECURITY;
ALTER TABLE app.order_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE app.order_items FORCE ROW LEVEL SECURITY;

-- The subselects let PostgreSQL read the context once per query instead of once per row.
CREATE POLICY own_assignments ON app.support_assignments FOR SELECT TO api_access, agents_access
USING ((SELECT app.role()) = 'support' AND support_subject = (SELECT app.subject()));

CREATE POLICY own_or_assigned ON app.customers FOR SELECT TO api_access, agents_access
USING (
    ((SELECT app.role()) = 'customer' AND id = (SELECT app.customer_id()))
    OR ((SELECT app.role()) = 'support' AND id IN (SELECT customer_id FROM app.support_assignments))
);

-- Orders and their lines are visible exactly when their parent is.
CREATE POLICY through_customer ON app.orders FOR SELECT TO api_access, agents_access
USING (customer_id IN (SELECT id FROM app.customers));

CREATE POLICY through_order ON app.order_items FOR SELECT TO api_access, agents_access
USING (order_id IN (SELECT id FROM app.orders));

CREATE POLICY catalog ON app.products FOR SELECT TO api_access, agents_access
USING ((SELECT app.role()) IN ('customer', 'support', 'analyst'));

GRANT SELECT ON app.customers, app.support_assignments, app.products, app.orders, app.order_items
TO api_access, agents_access;

-- Ingestion loads data and can read back what it loaded. It cannot delete.
CREATE POLICY ingest ON app.customers TO ingest_access USING (true) WITH CHECK (true);
CREATE POLICY ingest ON app.support_assignments TO ingest_access USING (true) WITH CHECK (true);
CREATE POLICY ingest ON app.products TO ingest_access USING (true) WITH CHECK (true);
CREATE POLICY ingest ON app.orders TO ingest_access USING (true) WITH CHECK (true);
CREATE POLICY ingest ON app.order_items TO ingest_access USING (true) WITH CHECK (true);
GRANT SELECT, INSERT, UPDATE ON app.customers, app.support_assignments, app.products, app.orders, app.order_items
TO ingest_access;

-- migrate:down
DROP TABLE app.order_items, app.orders, app.products, app.support_assignments, app.customers;
