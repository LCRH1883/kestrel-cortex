# Made-up orders for "Find in the order"

Used by `tests/integration/qualify_order_terms.py`. Every name, place and date is made up. One order per file.

## Limits, fixed on 2026-12-25 before the first run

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

| Set | Written by | Result | What followed |
|---|---|---|---|
| `practice`, 14 orders | the author of the code | 25 Dec 2026, `qwen3.5:4b-q4_K_M`, fourth run (code c0b66d8): 43 suggested, 42 right; 42 of 47 found; 26 of 26 dates; no wrong date, person or word | Within the limits, but it says little: the author wrote both, the wording was improved after the first run, and there are fewer than 60 of each. A blind set is needed. |
| `practice`, 14 orders | the author of the code | 25 Dec 2026, the same model built into the app (code c0b66d8), now what the script asks by default: 44 suggested, 43 right; 43 of 47 found; 26 of 26 dates; no wrong date, person or word | Within the limits, one more found than through Ollama. It says as little as the row above. |
| `blind`, 49 orders, 9 of them scans | an AI writer that had not seen the code; a second one labelled the orders again and agreed on all 140 | 25 Dec 2026, run once, the built-in model (code c0b66d8): 104 suggested, 92 right (88%); **92 of 140 found (66%, needs 80)**; 40 of 44 dates; no wrong date, person or word; **3 of the 15 orders that require nothing got a suggestion (needs 1 in 10)** | **Not passed, so it stays off.** In eight orders nothing at all was found. The set has now been seen, so it is for practice; another try needs a new set. |
| `practice`, 14 orders | the author of the code | 25 Dec 2026, the built-in model, after the reading rules were widened (code 1441095): 44 suggested, 44 right; 44 of 47 found; 25 of 25 dates; no wrong date, person or word | Within the limits. |
| `blind`, 49 orders, **now practice** | as above | 25 Dec 2026, the built-in model, second run after the change (code 1441095): 143 suggested, 137 right; 137 of 140 found; 57 of 60 dates; no wrong date, person or word; 1 of the 15 orders that require nothing got a suggestion | Within the limits, but **it is no proof**: the rules and the question were changed after reading these very orders. 44 of the 48 things missed before had never been put to AI, because the rules only knew "shall", "must" and the like. It stays off until a new set, by a writer who has not seen the code, passes. |
| `blind-2`, 65 orders, 13 of them scans | an AI writer that had not seen the code or the first set; a second one labelled the orders again: 137 of 144 the same, the rest settled by the written rules before the run | 25 Dec 2026, run once, the built-in model (code 1441095): 132 suggested, 116 right (88%); 116 of 144 found (81%); **40 of 50 dates (80%, needs 90)**; **one wrong date** (the date of a phone log taken as the day to act by); 1 of the 30 orders that require nothing got a suggestion; no wrong word. The script counts three wrong persons, but all three were right: in an order without numbers it compared them with the wrong line | **Not passed. The feature stays off and work on it has stopped.** Nothing was found in one order of four duties, three duties of a scan were filed under no number, and one suggestion was a sentence of an order that quotes text written for a computer. The set has been seen, so it is for practice now. |

### Date parser regression, 26 December 2026

On 46 dates matched to unambiguous paragraph labels in the used second set,
the parser recovered 43, up from 34. It no longer proposed the two false dates
in this check. This tests the date rules in isolation. It does not measure which
paragraphs the model would choose. Order suggestions remain off pending a fresh
blind evaluation of the entire process.

### Short English orders, 26 December 2026

An AI writer created `blind-eight-dec26` and labelled the duties, dates
and responsible parties. A second AI reader independently identified the
same 63 duty paragraphs and date labels across 28 orders. The second reader
did not check the party labels. The writer had seen some earlier summary
results. These are synthetic texts, with no scan or layout extraction.

The first run of `qualify_order_terms.py` with the built-in Qwen 3.5 4B
found 63/63 duties and made 63 suggestions. It supplied all 33 explicit
dates, left one party blank and marked four dates for review. It supplied
no incorrect dates or parties. No suggestion appeared on any of the seven
orders with no duties. There were 63 paragraphs without a duty.

All automated checks passed on this set. The short descriptions still
need human review. Order suggestions remain off. The order text must also
pass the app's check for instructions addressed to AI before activation.
Treat this set as regression data from now on.

Separately, on the two old blind sets, 96/96 explicit dates matched the
expected day, up from 92/96. This comparison only covers expected duties
with a unique paragraph label and one matching extracted unit. It excludes
other dates and does not measure which duties the model selects.

### Independent synthetic orders, 26 December 2026

For `blind-nine-dec26` an independent AI author and a separate reviewer who
did not see the expected answers agreed on 50 fictional orders. There are
110 duties, 147 non-duty paragraphs and 16 orders with no duties. The
built-in Qwen 3.5 4B reader produced the following results.

| Run | Correct / suggested | Duties found | Explicit dates supplied | Party left blank | Pages screened in part |
| --- | ---: | ---: | ---: | ---: | ---: |
| First use | 109/109 | 109/110 | 44/50 | 39 | 0 |
| After fixes, same orders | 110/110 | 110/110 | 49/50 | 39 | 5 |

The first run missed the date target (88%). A quoted request to an AI was
still reaching the reader in five orders. The replay excludes these passages,
recognises a prohibition and handles more date wording. The ambiguous date
04/12/2026 still requires a decision. Neither run supplied a wrong person,
date or source passage, or suggested a duty on an empty order.

Only the first run was independent. Neither run establishes the accuracy
of the descriptions. That needs a person to compare them with the passages.
Suggestions remain disabled. For the offline worksheet, run the integration
script with the built-in model and the synthetic folder.

    python tests/integration/qualify_order_terms.py tests/fixtures/order-terms/blind-nine-dec26 --review worksheet.html

Save a copy to keep review decisions and reopen the saved file to continue.
