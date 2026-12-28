# Pairs of made-up statements

For `tests/integration/qualify_statement_answers.py`. Every name, date and place is made up.

- `practice/`: written together with the question the model is asked. It is for finding faults. It cannot switch a
  language on.
- `practice-2/`: 60 beginnings per language, each with a second statement that agrees, one that conflicts and one that
  settles nothing. By the same author. Three pairs share a beginning, so they are not 180 separate tries, and most are
  clear cases.
- `practice-hard/`: 15 that agree, 15 that conflict and 30 that settle nothing, all near misses. By the same author.
- A set that counts goes in a folder of its own. Somebody who has not seen the code or the practice set writes it, and it
  is used once. It needs at least 80 pairs that agree, 80 that conflict and 80 that settle nothing, in each language.

Each line is `{"first": [words, who, day], "second": [words, who, day], "expect": "agrees|conflicts|not_settled"}`.

Use these examples for regression tests. Changes to the rules require a fresh independent evaluation.
