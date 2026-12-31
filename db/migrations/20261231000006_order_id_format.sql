-- migrate:up

-- The API accepts only this format, so any other id would be impossible to read.
ALTER TABLE app.orders ADD CONSTRAINT orders_id_format CHECK (id ~ '^[A-Za-z0-9-]{1,40}$');

-- migrate:down
ALTER TABLE app.orders DROP CONSTRAINT orders_id_format;
