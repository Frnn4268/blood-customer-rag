# Personal data

Where it is, how long it stays, and how to delete it. The owner decides the periods for production, with legal advice.

| Where | What | How long |
|---|---|---|
| `app.customers` | Name, email address, country | Until somebody deletes it |
| `app.orders` | What a customer number bought | Until somebody deletes it |
| `chat.questions`, `chat.requests` | Questions, answers, and who asked | 90 days. The agents delete older ones |
| `kb.uploads` | Which account sent or decided on a document, and its text | Until somebody decides otherwise. No service can delete it |
| `audit.events` | Which account read or decided what | Until somebody decides otherwise. No service can delete it |
| Logs of the gateway | Address and account of each request | 7 days locally |
| Backups in AWS | Everything in the database | 35 days in production |
| Anthropic | Questions, orders and policies of a question, with contact data masked | 30 days, required for Opus 5.6 |
| Sign-in server | Name, email address, password | Until the account is deleted there |

The product graph, the metrics and the reports for Metabase hold no names, texts or accounts. One of those reports has the
cost of each customer number.

## Delete the data of a customer who asks for it

1. Check that the person is who they say.
2. Delete the account in the sign-in server, so that nobody can ask in that name again.
3. Run this. Only the login `migrator` and the administrator of the database may do it, and no service. Locally:

   ```sh
   docker compose exec db psql -U postgres -d app -c \
     "BEGIN; SELECT set_config('app.subject', 'your name', true); SELECT app.forget_customer(12347); COMMIT;"
   ```

It replaces the name and the email address, and deletes questions, answers, requests and assignments. Orders stay
without a name, because accounting usually needs them, and so does the cost of the answers. The audit log records who did
it and for which customer number.

**What stays for a while:** backups, logs and the copy at Anthropic, until their time is over. After restoring a backup,
delete again everyone who was deleted since then. The audit log of the **old** database lists them, as
`customers.forget`. The backup does not know.
