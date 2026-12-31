# Data

Nothing downloaded is stored in Git. `agents/Dockerfile` names the exact version and checksum of each file.

| Source | Used for | License |
|---|---|---|
| [Online Retail II](https://archive.ics.uci.edu/dataset/502/online+retail+ii), Chen, D. (2012) | Customers, products and orders | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| [Bitext customer support](https://huggingface.co/datasets/bitext/Bitext-customer-support-llm-chatbot-training-dataset) | Test questions only; not in any image we ship | [CDLA-Sharing-1.0](https://cdla.dev/sharing-1-0/) |
| `policies/` | What the agents may quote | Written for this project |
| [bge-small-en-v1.5](https://huggingface.co/BAAI/bge-small-en-v1.5) | Turning text into vectors | MIT |

The store in `policies/` is fictional. Customer names and email addresses are invented from the customer
number, because the sales dataset has none.

## Changes made to the sales dataset

- 1,088 invoices appear in both sheets of the workbook. They are loaded once.
- Rows without a customer number (243,007) and test products are skipped.
- 65 invoices have lines a few minutes apart. The order gets the earliest time.

`make data` loads 5,940 customers, 44,860 orders and 809,545 order lines in about a minute.

## Write a policy

One Markdown file for each subject: a `# ` title, then `## ` sections. Search finds sections by their title
first, so name them the way a customer would ask. Staff-only documents start with:

```text
---
audience: staff
---
```
