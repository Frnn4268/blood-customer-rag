# Documents

Answers cite policies. Some come with this repository, in `data/policies`, and a pull request is their review. Editors add
others through the API, and there a second editor is the review.

```mermaid
stateDiagram-v2
  [*] --> inspecting: one editor sends it
  inspecting --> refused: HTML, hidden characters, wrong form
  inspecting --> pending
  pending --> rejected: another editor
  pending --> approved: another editor
  approved --> published: after some seconds
  published --> replaced: a newer one with its name
  approved --> withdrawn: any editor
  published --> withdrawn: any editor
```

PostgreSQL enforces these steps, so neither the API nor the document service can skip the second person.

## Add a document

`uv run identity.py kb_editor` in `tests/` prints a token of an editor for the local environment. The
[API documentation](https://localhost:8443/docs/) has every field.

1. Write Markdown: a `# ` title, then text in up to 100 `## ` sections. No HTML, and no characters that a reviewer cannot
   see, which some emoji contain. Start with these lines if customers must not see it:

   ```text
   ---
   audience: staff
   ---
   ```

2. Send it to `POST /v1/documents` with a `name`. An earlier document with that name stays in use until the new one is
   published.
3. Another editor reads it at `GET /v1/documents/{id}`: the whole text, `audience` and `warnings`. Claude will read the same
   text. An empty list of warnings does not prove that it is safe.
4. That editor sends `{"approve": true}` to `/v1/documents/{id}/decision`.

## When something is wrong

| What you see | What to do |
|---|---|
| A published text is wrong or harmful | `POST /v1/documents/{id}/withdrawal`. It works at once, also while the document service is down. The version before it does not come back, so send it again |
| `refused` | `problem` says why. Correct the text and send it again |
| It stays in `inspecting` or `approved` | The service `documents` is down or fails. Its log says `work failed`, and the line `publishing document` before it names the document. Withdraw that one, and the others go on |
| Loading the policies of the repository fails with `duplicate key` | A new policy has the name of a published document. Withdraw that document first |

What editors sent stays in `kb.uploads`, as a record of who approved what. No service can delete it.
