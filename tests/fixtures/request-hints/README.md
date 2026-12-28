# Made-up mail for "May ask for something"

Used by `tests/integration/qualify_request_hints.py`. Every name, place and date is made up. One message per line in
`en.jsonl` and `ko.jsonl`; `expect` says whether the sender wants something back.

A language passes with at least 60 messages where the rule speaks or should speak, at least 80 in 100 hints right, and
a hint on at most 10 in 100 messages that ask for nothing (noise).

| Set | Written by | Result | What followed |
|---|---|---|---|
| `practice/` | the author of the rule | English 88 of 88 right, noise 0 of 90, missed 2 of 90; Korean 60 of 60, 0 of 60, 0 of 60 | the rule was corrected with it in view, so these numbers say little |
| `blind-1/` | somebody who had not seen the rule; run once, 2026-12-25 | English 79 of 86 right (92%), noise 7 of 110, missed 11 of 90; Korean 87 of 94 right (93%), noise 7 of 110, missed 3 of 90: both passed | both switched on (`request_hints.ON`); the rule was not changed afterwards |

The blind set was run on `request_hints.py` with SHA-1 `de80a2ec9d7a08919aea0302cc0ed57ab48394bf`. Since then only `ON`
and its comment changed. A change to the wording rule needs a new blind set: this one has been used.

About half of the messages in each set ask for something. Where mail asks less often, a larger share of the hints is wrong.
