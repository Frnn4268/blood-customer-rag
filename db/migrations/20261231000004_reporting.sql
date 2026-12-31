-- migrate:up

-- Analysts see totals, never people. Groups with fewer than 5 customers are left out because a
-- small group can identify a person.
GRANT USAGE ON SCHEMA app TO reporting_owner;
GRANT SELECT ON app.customers, app.orders, app.order_items TO reporting_owner;
GRANT EXECUTE ON FUNCTION app.role() TO reporting_owner;
CREATE POLICY reporting ON app.customers FOR SELECT TO reporting_owner USING (true);
CREATE POLICY reporting ON app.orders FOR SELECT TO reporting_owner USING (true);
CREATE POLICY reporting ON app.order_items FOR SELECT TO reporting_owner USING (true);

CREATE SCHEMA reporting;
GRANT USAGE ON SCHEMA reporting TO api_access, agents_access;

CREATE VIEW reporting.sales_by_country WITH (security_barrier) AS
SELECT
    c.country,
    count(DISTINCT c.id) AS customers,
    count(DISTINCT o.id) AS orders,
    round(sum(i.quantity * i.unit_price), 2) AS revenue
FROM app.customers AS c
INNER JOIN app.orders AS o ON c.id = o.customer_id
INNER JOIN app.order_items AS i ON o.id = i.order_id
WHERE (SELECT app.role()) = 'analyst' AND NOT o.cancelled
GROUP BY c.country
HAVING count(DISTINCT c.id) >= 5;

GRANT SELECT ON reporting.sales_by_country TO api_access, agents_access;

-- From here on the view reads with reporting_owner's rights.
GRANT CREATE ON SCHEMA reporting TO reporting_owner;
ALTER VIEW reporting.sales_by_country OWNER TO reporting_owner;
REVOKE CREATE ON SCHEMA reporting FROM reporting_owner;

-- migrate:down
DROP SCHEMA reporting CASCADE;
DROP POLICY reporting ON app.order_items;
DROP POLICY reporting ON app.orders;
DROP POLICY reporting ON app.customers;
REVOKE EXECUTE ON FUNCTION app.role() FROM reporting_owner;
REVOKE SELECT ON app.customers, app.orders, app.order_items FROM reporting_owner;
REVOKE USAGE ON SCHEMA app FROM reporting_owner;
