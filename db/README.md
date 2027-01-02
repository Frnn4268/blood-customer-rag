# Database

PostgreSQL 17 decides which rows each caller may see. This holds even if the API or an agent asks
for the wrong customer.

## How a request is restricted

Each service has its own login. At the start of a transaction it sets who is asking, taken from the
verified token:

```sql
SELECT set_config('app.role', 'customer', true),
       set_config('app.subject', 'token-subject', true),
       set_config('app.customer_id', '42', true);
```

Row-level security policies read those values. They disappear when the transaction ends, so a pooled
connection cannot pass one caller's identity to the next. Missing values match no row.

| Role | Customers and orders | Sales totals | Tokens and cost | Audit log | Documents sent |
|---|---|---|---|---|---|
| customer | own | - | - | - | - |
| support | assigned | - | - | - | - |
| analyst | - | groups of 5 customers or more | read | - | - |
| auditor | - | - | read | read | - |
| admin | - | - | read | - | - |
| kb_editor | - | - | - | - | send, decide on those of others, withdraw |

**Limit:** PostgreSQL trusts the service to set these values correctly. A fully compromised service
could claim to be any customer. That is why only the gateway can reach the API, and why a
language model never chooses these values.

## Logins

| Login | Can |
|---|---|
| `api` | Read what the caller may see, add questions and audit events, cancel an order after approval, store and decide on documents |
| `agents` | Read what the caller may see, answer waiting questions, record their cost, write down requests |
| `ingest` | Load and update customers, products and orders, but not delete them. Inspect documents, and publish those that a person approved |
| `reports` | Read the views in `reporting`, for dashboards: totals, and the cost of each customer by number. No tables, no texts |
| `migrator` | Own the tables. Cannot read customer rows or manage roles. Can [delete the data of a customer](../docs/operations/personal-data.md) |

`bootstrap.sh` creates the logins once, with passwords from files. Everything else is a migration in
`migrations/`, applied with [dbmate](https://github.com/amacneil/dbmate). A new login needs a new database:
`docker compose down --volumes` deletes the local one, with its data.

## Test

`make test-db` starts a disposable PostgreSQL, applies the migrations and checks every role against
every table.
