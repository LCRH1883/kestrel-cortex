# Made-up orders for "Find in the order"

Used by `tests/integration/qualify_order_terms.py`. Every name, place and date is made up. One order per file.

## Acceptance criteria

| What | Limit |
|---|---|
| Words that are not in the order word for word, on the page given | none |
| A wrong date (one the order does not give for that duty, or one counted from another day) | none |
| A wrong person | none. Left empty is allowed and counted apart |
| Suggestions that are something the order requires | at least 85 in 100 |
| Things the order requires that are suggested | at least 80 in 100 |
| Dates written in the order that come with their suggestion | at least 90 in 100 |
| Orders that require nothing but get a suggestion | at most 1 in 10 |
| The short sentence says something else than the order (read by a person) | at most 5 in 100 |

A result counts only with at least 60 things required and 60 paragraphs that require nothing.

## The file

    parties
    Pat Lee | Lee | plaintiff
    page
    (the text of page 1)
    page
    (the text of page 2)
    expect
    1 | 2026-11-20 | Pat Lee
    2(a) | - | -

`expect` has a line for each thing the order requires, in order: paragraph (`-` when it has no number); the date
(`-` when none is written, `?` when a person must choose, because it has no year or there are two);
and who must do it (`-` when the order names nobody, several people, or a name that is no party).
A date counted from something else ("within 14 days of service") is `-`.

Use these examples for regression tests. Changes to the rules require a fresh independent evaluation.
