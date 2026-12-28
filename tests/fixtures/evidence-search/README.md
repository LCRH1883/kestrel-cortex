# Evidence search set

Made-up passages and questions with known answers, for measuring what evidence search finds. No real case, person or
document is in them. English and Korean describe the same situations.

- `== en-01` starts a passage. `@sealed`, `@revoked`, `@trashed`, `@inbox` and `@other-case` put it where a search in
  the case must never look. `@privileged` marks it not for court.
- `? kind | question | answers` asks a question. The answers are the passages that hold the answer, and nothing else in
  the case does.
- A passage ending in `n` is a near miss: the same subject or person, with a different fact.

| Kind | Question | Per language |
|---|---|---|
| `phrase` | Exact words in quotation marks | 15 and 14 |
| `words` | A few words from the passage | 14 |
| `name` | A person; every passage that names them is an answer | 5 |
| `date` | A date written as in the passage; the same day in the other language counts too | 4 |
| `date-other` | The same date written another way | 4 |
| `number` | A receipt or invoice number | 2 |
| `misspelled` | A misspelled word, asked with similar spelling on | 15 and 14 |
| `paraphrase` | Other words for the same thing. Word search is not expected to find these | 14 |
| `none` | Something that is only in a hidden place | 6 |
| `privileged` | Something only in a passage marked not for court | 3 |

Every answer is also copied word for word into each of the five hidden places, so any gap in access control shows up as a
wrong document. The owner's own search shows privileged passages by design. The search given to an AI service outside
this computer must not.

`tests/integration/qualify_evidence_search.py` stores each passage among ordinary sentences in a three-page document,
fills the case up to 100, 2,000 and 20,000 documents, and prints precision, recall, leaks and speed. The command is at
the top of that file. The ordinary sentences share words such as "roof" and "invoice" with the passages. They hold no
names from the set and no dates in 2026, which makes names and dates easier here than in a real case.
