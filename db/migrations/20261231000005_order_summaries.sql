-- migrate:up

-- security_invoker keeps the caller's policies. Without it, the view would read as its owner.
CREATE VIEW app.order_summaries WITH (security_invoker) AS
SELECT
    o.id,
    o.customer_id,
    o.placed_at,
    o.cancelled,
    COALESCE((
        SELECT round(sum(i.quantity * i.unit_price), 2) FROM app.order_items AS i WHERE i.order_id = o.id
    ), 0) AS total
FROM app.orders AS o;
GRANT SELECT ON app.order_summaries TO api_access, agents_access;

-- migrate:down
DROP VIEW app.order_summaries;
