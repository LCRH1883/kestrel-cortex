# Made-up set for "What might be wrong"

Used by `tests/integration/qualify_suggestion_checks.py`. Every name, place and date is made up.

One line per entry in `en.jsonl` and `ko.jsonl`: a suggestion with its date, the passage, and the codes that should
appear. Each planted fault has a twin without it (`twin`). There are 64 pairs per check and language.

| Check | Planted fault | Twin |
|---|---|---|
| `date_not_in_words` | the passage gives another date, or none | it gives the date of the suggestion |
| `date_no_year` | day and month only, some beside the year of something else | the year is there, some in another sentence |
| `date_two_ways` | day and month can change places | they cannot, or both readings are the same day |

## Evidence links

The synthetic pairs in `links-blind/` compare a fact with a passage. Each entry identifies the writer,
document type, and applicable codes. Check each language separately. A check needs at least 60 suggestions,
at least 95% correct suggestions, and at most 5% false alarms. See `suggestion_link_checks.OFF` for disabled checks.

Use these examples for regression tests. Changes to the rules require a fresh independent evaluation.
