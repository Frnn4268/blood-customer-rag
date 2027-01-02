# 14. Two people publish a document, and a service of its own stores it

Status: accepted

## Context

Claude reads the documents that it cites, so whoever can add one can try to steer every answer. Until now only a pull
request in this repository could. Editors need a way that is not Git. The Blood API cannot calculate vectors, and the
agents, which can, read untrusted text and call a model.

## Decision

1. An editor sends Markdown to the API, which stores the text in `kb.uploads`. Nobody can change it after that.
2. A service named `documents` inspects it with fixed rules. No model takes part.
3. Another editor reads the whole text and approves or rejects it.
4. The service calculates the vectors and publishes it, in place of an earlier document with that name.
5. Any editor can withdraw it alone. The API does that itself, without waiting for the service.

PostgreSQL enforces the steps: nobody approves their own document, and only an approved text can be published, with the
same author, reviewer, audience and fingerprint.

The service uses the image of the agents and the login of the data loader. It reaches the database and nothing else. The
agents still cannot write a policy, so a hijacked model cannot leave one for the next question.

## Consequences

- One more container. It loads the embedding model with the first document, so it stays small until then.
- Two editors who agree can publish anything, and the audit log shows who they were.
- A document takes some seconds to appear. It disappears at once.
- A new version does not keep the old one ready. To go back, send the old text again.

Considered: a pull request for every document, which asks editors to learn Git. Letting Claude judge the documents, which
a document could also try to steer.
