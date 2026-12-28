# Made-up mail for "May ask for something"

Used by `tests/integration/qualify_request_hints.py`. Every name, place and date is made up. One message per line in
`en.jsonl` and `ko.jsonl`; `expect` says whether the sender wants something back.

A language passes with at least 60 messages where the rule speaks or should speak, at least 80 in 100 hints right, and
a hint on at most 10 in 100 messages that ask for nothing (noise).

About half of the messages in each set ask for something. Where mail asks less often, a larger share of the hints is wrong.

Use these examples for regression tests. Changes to the rules require a fresh independent evaluation.
