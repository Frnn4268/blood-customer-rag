# 6. Search by meaning, with one vector per section

Status: accepted

## Context

The plan was the usual recipe: vector search plus word search, joined by rank fusion, then a reranker.
Each part costs time, memory and code, so each one had to prove that it helps here.

We measured on 405 questions from the Bitext dataset, 15 for each of 27 topics, over the 55 sections that
customers can read. *First* is how often the right section came first, and *top 5* how often it was among
the first five. Times are per question on an M1 laptop.

| Strategy | First | Top 5 | Time |
|---|---|---|---|
| Words only | 36% | 67% | 1 ms |
| Meaning, text with its title | 52% | 85% | 7 ms |
| Both, joined by rank fusion | 51% | 82% | 9 ms |
| Both, then reranked | 53% | 84% | 182 ms |
| A model 3 times larger | 55% | 83% | - |
| **Meaning, title averaged with text** | **63%** | **88%** | **7 ms** |
| The same, joined with words by rank fusion | 53-60% | 83-89% | - |

Customers and policies use different words: "bill" and "invoice", "pwd" and "password". Word search
rewards the wrong matches, and titles are closest to how people ask.

## Decision

Store one vector per section: the average of its title's vector and the vector of title and text. Compare
it with every section, without an index. Nothing else.

## Consequences

- On 1,080 questions that were not used for these choices, the right section came first 60% of the time and
  was in the top 5 for 89%. `Knowledge` fails in CI if these numbers drop.
- The first result is wrong 4 times out of 10, so agents must read several sections, may search again with
  other words, and must say when the evidence does not answer the question.
- The corpus is small. Measure again when it passes about 1,000 sections, when it includes product codes or
  names that only an exact word match can find, or when it is no longer in English.
