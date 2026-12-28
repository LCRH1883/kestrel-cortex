# Made-up set for "What might be wrong"

Used by `tests/integration/qualify_suggestion_checks.py`. Every name, place and date is made up.

One line per entry in `en.jsonl` and `ko.jsonl`: a suggestion with its date, the passage, and the codes that should
appear. Each planted fault has a twin without it (`twin`). There are 64 pairs per check and language.

| Check | Planted fault | Twin |
|---|---|---|
| `date_not_in_words` | the passage gives another date, or none | it gives the date of the suggestion |
| `date_no_year` | day and month only, some beside the year of something else | the year is there, some in another sentence |
| `date_two_ways` | day and month can change places | they cannot, or both readings are the same day |

**How far to trust it.** An AI wrote the sentences and a script put dates in the usual written forms into them. The
codes follow from how each entry was built; nobody labelled them again. The first measurement found faults in the
checks, which were then corrected with this set in view. So it is a practice set, not a blind one: the final check needs
new entries by somebody who has not seen the code.

## The blind sets

Each was written by somebody who had not seen the code, and run once on code that had not seen it. Only that first run
counts. "Shown" is given as right of all shown; "noise" is clean entries with a wrong warning.

| Set | Written for | First run, 2026-12-25 | What followed |
|---|---|---|---|
| `blind/` | all three date checks | noise 7 of 40 en, 5 of 40 ko: failed | all three off; the reading of dates was rewritten |
| `blind-2/` | all three date checks | noise 1 of 80 en, 1 of 83 ko. `date_no_year` 64/64 en, 65/65 ko; `date_two_ways` 70/70 en, 44/44 ko; `date_not_in_words` 57/58 en, 58/59 ko | on: `date_no_year` in both, `date_two_ways` in English. The rest were shown fewer than 60 times. Letter-spaced text now counts as not run |
| `blind-3/` | `date_not_in_words` in both, `date_two_ways` in Korean | noise 1 of 60 en, 0 of 60 ko. `date_not_in_words` 106/106 en, 115/115 ko; `date_two_ways` 80/80 ko | all date checks on. A day in words without its year now settles the order of figures |
| `numbers-blind/` | `number_missing` | noise 1 of 80 in each language. English original 48/49, Korean original 30/31; missed 32 and 50 of 80: failed, shown fewer than 60 times | stays off; numbers are now compared by value |
| `numbers-blind-2/` | `number_missing` | English original: noise 3 of 120, 79/82, missed 11 of 90: passed. Korean original: noise 5 of 120, 77/82 (93.9%), missed 13 of 90: failed | on for English originals, off for Korean ones. The reading then learned rates, midnight, 할, "half a million" and ages, for both |
| `numbers-blind-3/` | `number_missing`, both directions again because the reading had changed | English original: noise 1 of 150, 94/95 (98.9%), missed 16 of 110. Korean original: noise 4 of 150, 90/94 (95.7%), missed 20 of 110: both passed | on for both |

After its first run a set is seen, and serves as practice only: it shows that nothing got worse, never that a check is good.

**The script and "at least 60".** That number is judged on the set written for a check. The script does not know which set
that is and asks 60 of every check. So on the practice set (58 shown for `date_not_in_words`), `blind/` and `blind-2/` it
exits with 1, although the checks are rightly on; on `blind-3/` it exits with 0. There, read the noise and the wrong warnings.

**`numbers/`** is for `number_missing`: an original, its translation and the language translated into (`into`). The files are
named after the language of the original. There are 64 pairs per language: a changed number in the translation, and the same
sentence with the right one. Eight more give numbers that change their form (만, "million", times, words). The writer of the
check made it, so it is a practice set. What is on follows from the sets by somebody else, in the table above.

**`numbers-blind/`** is built the same way, 80 pairs per language, by somebody who had not seen the code. The check now works out
the value on both sides (만, 억, "million", times, dates, lengths, fractions). It calls a number missing when the translation has
another number of the same unit that the original does not have, when one number is left over on each side, or when a number of
two or more digits is nowhere. "All there" needs every number of two or more digits found by its value, as often as it was there.
Out of scope, so do not count them as faults the check should find: numbers that only changed places ("23 present, 9 by proxy"
for "9 present, 23 by proxy") and numbers the translation adds. Above 500 numbers in a text the check does not run.

In Korean, a date such as `24/02/21` reads year first, so the Korean twins of `date_two_ways` give the year in full.

## Evidence links

**`links-blind/`** is for the checks that compare the words of an evidence link with its fact: `reference`, `amount`, `place`,
`person`, `date_differs`, `question`, and two that were taken out since: `timing` and `reported`. An entry has a `fact`, a `passage` of at most 200 characters, its
`writer`, the kind of `document` and all codes that are true for the pair. It asks for 90 faults for each check and language, each
with a clean twin. Its writer had not seen the code, and a second person labelled it again: the 4 entries on which they differed were
left out before the run, which leaves 1,438 for each language. Run once, 2026-12-25, on a frozen copy of the code. A check is on when
at least 60 were shown and at least 95% of them were right, with noise of at most 5% (`suggestion_link_checks.OFF` holds the rest).

| Check | English, right of shown | | Korean, right of shown | |
|---|---|---|---|---|
| `reference` | 85/85 | on | 91/91 | on |
| `amount` | 94/94 | on | 90/109 (82.6%) | off |
| `place` | 46/47, missed 45 | off: shown fewer than 60 times | 72/72, missed 19 | on |
| `person` | 71/71, missed 45 of 116 | on | 71/71, missed 43 of 114 | on |
| `date_differs` | 89/89 | on | 89/89 | on |
| `question` | 95/95 | on | 95/95 | on |
| `timing` | 25/38 | taken out | 9/14 | taken out |
| `reported` | 1/1, missed 87 of 88 | taken out | 0/0 | taken out |
| noise, clean entries | 14 of 720 (1.9%) | | 24 of 720 (3.3%) | |

All 19 wrong Korean amounts were one fault: "3만 4천 원" was not read as 34,000. The reader was corrected with this set in view
(`link_ai_direction_checks.amounts`), and now gives 91/91 here. That is practice: `amount` stays off in Korean until a new set by
somebody else has passed. An amount written only in words ("백만 원") is still not read. The script no longer counts the two codes
that were taken out.

**`amounts-ko-blind/`** is that new set: 240 Korean pairs, 90 with another amount, by a writer who had not seen the code. A second
person gave every pair the same labels. Run once, 2026-12-25, on a frozen copy (`link_ai_direction_checks.py` sha256 `87f91fcb…`):

| Check | Right of shown | Missed | Noise | Result |
|---|---|---|---|---|
| `amount`, Korean | 70/75 (93.3%) | 20 of 90 | 5 of 150 (3.3%) | needs 95%: **stays off** |

All 5 wrong ones were "22만 원대" (somewhere in the 220,000s), read as exactly 220,000. Most missed ones were written in words, or
without 원. The set is seen now and serves as practice only.

The rules behind these checks were made to hold back a direction, so they also answer when they only lack a reason. The checks
keep back such answers. That was worked out with `tests/fixtures/matching-sets/`, which therefore is practice for them.

### Korean won estimates and bounds, 26 December 2026

The amount reader now ignores estimates, open-ended bounds and price bands
while preserving separate exact amounts. On the previously seen 240 pairs,
68 warnings were correct and 22 planted differences were missed. The set is
too small to qualify the unrelated person and question checks. The broader
links regression gave 91 correct Korean amount warnings out of 91. These
are reused examples. Korean amount warnings remain off.
