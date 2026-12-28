# Matching sets

Made-up examples for measuring evidence matching and the chronology on ordinary wording. No real case, person or
document is in them. They are plain text so that anyone can check or correct a line; each file explains its own format.

| File | What it measures | Per language |
|---|---|---|
| `direction_{en,ko}.txt` | Does a passage support a fact, contradict it, or neither? | 50 facts, 300 passages, 151 with a direction |
| `extra_direction_{en,ko}.txt` | A second practice set with new wording; facts 41 to 70 are held back | 70 facts, about 430 passages, about 220 with a direction |
| `confirm_direction_{en,ko}.txt` | The first final check for a direction (both used, Korean on 24 December 2026) | 84 facts, about 500 passages, 252 with a direction |
| `practice_direction_{en,ko}.txt` | A third practice set, written to look like the final check | 100 and 80 facts, 700 and 560 passages |
| `final_direction_en.txt` | The second English final check (used on 24 December 2026) | 90 facts, 540 passages, 280 with a direction |
| `passages_{en,ko}.txt` | Facts that need 2 to 4 passages, and a near miss for each | 30 and 30 |
| `extra_passages_{en,ko}.txt` | A second practice set with new wording | 60 and 60 |
| `confirm_passages_{en,ko}.txt` | The first final check for several passages (used) | 59 and 59 |
| `final_passages_{en,ko}.txt` | The second final check for several passages (used on 24 December 2026) | 80 and 80 |
| `chronology_{en,ko}.txt` | Which events a passage reports, when, and how exactly | 200 passages, 61 with no event and 5 where an expected thing did not happen |
| `confirm_chronology_{en,ko}.txt` | The second final check for the chronology (used) | 200 passages, about 67 with no event |
| `extra_chronology_{en,ko}.txt` | Practice for ongoing problems, things not done yet, document dates and dates with two readings | 500 passages, 155 with no event |
| `confirm2_chronology_{en,ko}.txt` | The third final check for the chronology (used on 24 December 2026) | 200 passages |
| `layout_{en,ko}.txt` | Dates in the layout of a document: tables, diaries, lists, forms and wrapped PDF lines | 60 documents, 144 and 146 events |
| `more_layout_{en,ko}.txt` | A second practice set of such documents | 50 documents, 123 and 119 events |
| `confirm_layout_{en,ko}.txt` | The first final check for layouts (used, now practice) | 50 documents, 132 and 129 events |
| `final_layout_{en,ko}.txt` | The second final check for layouts (used on 25 December 2026) | 40 documents, 104 and 112 events |

The Korean direction and chronology files describe the same situations as the English ones, so the languages can be
compared. A situation has the same split in both.

Each heading ends in `dev` or `holdout`. Tune rules, prompts and thresholds on `dev` only. `holdout` is for a final
measurement: the runner prints its totals and never its misses. Once a holdout has been used to choose between versions
it is no longer a holdout, so write new examples.

Run a set with `tests/integration/qualify_matching_sets.py {direction,chronology}` inside the app image. The command is
at the top of that file. It makes and removes its own database. Add `--prefix` with the first part of a file name, such as
`extra_`, `practice_`, `confirm_`, `confirm2_` or `final_`, for the other sets. Several passages together are measured with
`tests/integration/qualify_combinations.py` in two steps, because the database runs in the app image and the model does not.

In the chronology files, use `missed=date` when the passage says that on one exact day a person did not come or attend, a
payment that was due was not made, or a delivery did not arrive; every other denial stays `none:negated`.
For example, "No meeting was held on March 24" stays a denial, because nothing says that a meeting was expected. A
`missed` line counts as found only when the app marks it as not having happened.

Four more labels say what a date is when it is not the day of an event. Each counts as right only when the app says the
same thing about the date:

- `ongoing=date`: a problem or situation began then and still went on when the source was written.
- `notyet=date`: something had still not happened on that day of checking.
- `document=date`: a letter or contract is named by its date.
- `ambiguous=date/date`: the written date has two readings and the source does not settle which. The app must leave the
  day open and name both.

Because of `notyet`, one practice line in each language (`ch16.10`, `ck16.10`) changed from `none:negated`.

The labels were written by an AI. On 22 December 2026 the project owner checked 50 of them: 35 right, 9 unsure, 6 wrong.
The clear corrections were applied to every matching line in both languages. Open points are listed in the plan, so treat
results as provisional until they are settled.

The confirmation set was written by an AI that had not seen the matching code, then labelled again blind by a second one.
They agreed on 1005 of 1008 lines, and the 3 disputed lines were removed before any model was run on it. Do not tune on it.
The passage and chronology confirmation sets were labelled again blind in the same way. The second labeller agreed on all 400
chronology passages and 236 of 240 passage items; two scenarios were removed and two corrected before any code was run on them.

The `final_` sets were written before the last tuning by AIs that had not seen the matching code, then labelled again blind
by another, which agreed on all 860 items. No person has checked their labels or those of `practice_direction`. Results of
the single runs on 24 December 2026:

| Set | Offered | Right | Found | Rule |
|---|---|---|---|---|
| `final_direction_en` | 160 | 160 | 57% | not passed: 60% must be found |
| `confirm_direction_ko` | 166 | 164 | 65% | not passed: none may be wrong |
| `final_passages_en` | 52 | 51 (98%) | 64% | passed: 90% right |
| `final_passages_ko` | 33 | 32 (97%) | 40% | passed: 90% right |

All of them are now used, so another round needs new examples.

`confirm2_chronology` was written before the last tuning by an AI that had not seen the chronology code, then labelled
again blind by a second one, which agreed on all 400 passages. No person has checked the labels of this set or of
`extra_chronology`. It was run once, on 24 December 2026: English 132 of 138 suggestions right (96%) and 89% found, Korean 126 of 138 (91%)
and 86% found. It is now used, so the next round needs new passages.

The runner writes letters, affidavits, reports and minutes as Word files. Before 24 December 2026 it wrote Markdown,
where "2026. 5. 9." starts a numbered list, so earlier chronology results are not exactly comparable.

## Layout sets

Each document starts with `= id format kind`, where the format is `docx` or `pdf`. `@` gives the day of the document. A line
that starts with `|` is a table row and every other line is a paragraph. `>` names one event: its day and some words that stand
in the document exactly once. Documents without a `>` line must give no suggestion. An offer is right when its day is right and
its quote holds those words. `asks` counts dates with two readings, such as 03/04/2025, that the app left open and asked about.

Run them with `tests/integration/qualify_layouts.py`, with `--prefix more_` or `confirm_` for the other practice sets. Each final
set was written by AIs that had not seen the layout code and was run once before anyone looked at it. No person has checked the
labels.

| Set | Run on | Offered | Right | Found |
|---|---|---|---|---|
| `confirm_layout_en` | 24 December 2026 | 130 | 117 (90%) | 89% |
| `confirm_layout_ko` | 24 December 2026 | 113 | 96 (85%) | 74% |
| `final_layout_en` | 25 December 2026 | 102 | 87 (85%) | 84% |
| `final_layout_ko` | 25 December 2026 | 112 | 97 (87%) | 87% |

The aim was 90% right. Neither language reached it on the last set. The rules were corrected afterwards from its misses, so the
better results it gives now say nothing about new documents. Without the layout reader, `layout_en` gave 24% right and 19% found,
and `layout_ko` 35% and 16%. Another round needs new documents.

### Paired and mixed layouts, 25 December 2026

Run `qualify_layouts.py --prefix paired_` and `qualify_layouts.py --prefix mixed_` in separate scratch databases.
These are synthetic English and Korean examples written in pairs. They share layouts across languages and have
no independent human review. Both sets are now for regression testing.

| First run | Documents | Offered | Right | Events found |
|---|---:|---:|---:|---:|
| Paired English | 12 | 20 | 20 | 20/20 |
| Paired Korean | 12 | 20 | 20 | 20/20 |
| Mixed English | 6 | 12 | 5 | 5/9 |
| Mixed Korean | 6 | 9 | 5 | 5/9 |

The mixed set requires the action itself and its date. A payment date without the amount and a meeting
date without the decisions miss that requirement. Intake and closure alone do not date the repair. This
scoring counts some correct dates with incomplete citations as errors. Across both sets the first run
gave 25/32 right in English and 25/29 in Korean, with 25/29 events found in each. Neither reached 90%.
The receipt, meeting and work log readers were changed after this run.

### Direction diagnostics, 25 December 2026

The 12 synthetic examples under `diagnostic/` cover perfect-tense receipts, a reference mismatch,
an alarm replacement, on-time rent and a similar customer name. Run the direction measurement with
`--folder tests/fixtures/matching-sets/diagnostic --ai --answers <new-file>`. With the wording rules
and local Qwen 3.5 4B, each language gave four correct answers and abstained twice. These are targeted
checks, far short of the 150 answers without error required for qualification. Leave Korean AI hints off.

### Follow-up layouts, 25 December 2026

`--prefix recheck_` uses 12 more documents with new wording in the same kinds of layout. Written by
the implementer after the initial fixes, these are a diagnostic sample. On first reading, English
gave 8/10 correct and found 8/10. Korean gave 6/6 correct and found 6/10. Across the two languages,
four sentences broke across PDF paragraphs. Two Korean table entries gave only month and day.
Their year is in the fixture metadata but absent from the rendered document. Those two misses remain
in the original score. A reader should not silently supply that year. The PDF spacing rule changed
afterward, so this sample is now used.

After the spacing change the mixed set gave 18/18 correct and found 18/18. The follow-up gave
18/18 correct and found 18/20, missing only the two entries without a visible year. These are
regression results. The 90% goal still needs an independent test on new documents.

### Contrasting cases, 25 December 2026

Run `qualify_layouts.py --prefix contrast_` for 12 made-up tables. Six per language include
contradictory date headings, impossible dates, short dates with explicit years in titles and
continuation rows. In both languages the first run found 8/8 and gave three additional dates,
two in a column with conflicting format evidence and one from day zero. Rerunning the same
tables after the fix found 16/16 combined, with no extra dates and two requests for clarification.

For direction use `--folder tests/fixtures/matching-sets/contrast --ai --answers <new-file>` with
the local Qwen 3.5 4B runtime. There are 20 examples per language across five facts, including
similar names, missing timing information and conditional plans. Before and after the changes,
English gave 9/9 correct and found 9/10. Korean gave 10/10 correct and found 10/10.
The model abstained on the English message about still waiting for delivery. The same scores
now rely on wording and explicit exclusions in more cases. These are development checks,
with no independent review of the labels. They do not qualify either language for broader use.

A separate check compared just the name, amount and timing exclusions with the original checks
at `d24cf3e1`. Of 540 previously used English pairs (`final_direction_en`) and 503 Korean pairs
(`confirm_direction_ko`), 8 English and 4 Korean pairs were newly excluded. All 12 were labelled
unclear. This comparison did not rerun the model on those pairs.

For previously used `final_passages` positives within a single thread, passing all labelled messages
directly to the window selector put every needed message together for 60/60 English examples and
57/60 Korean examples. This measures possible coverage before model review, excluding document
search and cross-document combinations. It is not a measure of suggestions shown to users.

## 25 December 2026 independent evaluation

The code was fixed before the new blind tests were written. Two authors working without the code
made `blind-dec25/` from scratch. A separate reviewer saw shuffled cases with the expected answers
removed. The direction reviewer labelled each pair as support, contradiction or unclear. The other
reviewer chose the necessary passage positions or no match and identified each event by date and
source line. Agreement before scoring was 504/504 direction pairs, 120/120 combinations and
64/64 documents. Nothing was discarded. Authors and reviewers were AI agents. There was no
independent human review. All records are synthetic. Reuse these examples only for regression.

The direction sample has 60 Korean facts and 24 English facts with six passages apiece. Each
fact has two examples of each answer. Each of the 40 Korean and 20 English passage scenarios
also has a deliberately misleading replacement. Results are correlated within facts and scenarios.
On-device model runs use Qwen 3.5 4B. Offline direction checks include document types beyond
the live English message hint. No check changes the language switches.

### Reproducing the checks

Use the existing scratch database instructions above. In the container, pass
`--folder /app/tests/fixtures/matching-sets/blind-dec25` to the layout runner with `--final`
and the combination runner with `groups --split holdout`. Save the groups outside version control.
On the Mac, use the same folder relative to the project root for the `read --split holdout` step
and the `direction --split holdout --ai` runner. Supply new, separate answer files. The Mac reads
the groups from the first step. Resume only with the same code and inputs until every item has
been measured. Keep model inputs, temporary data, group files and answers out of commits.

### Chronology

| Independent sample | Correct suggestions | Expected events found |
|---|---:|---:|
| Korean, 32 documents | 65/69 (94%) | 65/68 (96%) |
| English, 32 documents | 67/74 (91%) | 67/67 (100%) |

Half the documents in each language were PDFs. Eight of the eleven incorrect suggestions and
all three missed events came from PDFs. The 90% precision target was met on this sample.

The earlier `final_layout` regression returned 99/103 correct and 99/104 found in English,
111/120 correct and 111/112 found in Korean. On `confirm2_chronology`, English gave 132/138
correct and found 132/149. Korean gave 125/138 correct and found 125/146, one fewer correct
than the result recorded on 24 December. The separate `dec25/` folder contains paired controls
written by the implementer. All 140 events on its 100 template-based documents were found
without extra suggestions. These controls are excluded from the independent scores.

### Evidence across passages

A suggestion counts only when it cites exactly the required passages. Each positive case has
one paired negative in which a replacement passage leaves the fact unproven.

| Independent sample | Correct suggestions | Proven facts found |
|---|---:|---:|
| Korean, 80 cases | 26/32 (81%) | 26/40 (65%) |
| English, 40 cases | 13/15 (87%) | 13/20 (65%) |

Neither language met the 90% precision target. All six Korean errors came from the paired
negatives. In English one suggestion used the wrong passages and one was unsupported.
The initial search included the needed passages for 37/40 Korean facts and 20/20 English
facts. The Korean reader ultimately found 12/14 facts in adjacent passages, 9/13 in longer
conversations and 5/13 across documents.

A new author and a new reviewer then repeated the blind procedure for Korean alone.
They agreed on 95/96 cases. The disputed pair was removed before scoring, leaving 47 facts
and 47 negatives. To repeat this run use `--lang ko` and the `blind-ko-dec25` folder in
both steps. The matcher was unchanged between samples.

The second Korean sample gave 21/23 correct (91%) and 21/47 found (45%). The search included
the required passages for all 47 facts, but the reader found only 2/15 across documents,
9/16 in adjacent passages and 10/16 in longer conversations. Pooling the two Korean samples
gives 47/55 correct (85%) and 47/87 found (54%), including just 7/28 across documents.
The two samples differ in difficulty, so their difference does not measure an improvement.

Separate implementer controls gave 14/14 correct and 14/24 found in Korean and 17/17 correct
and 17/24 found in English. After the first blind run, exploratory second readings of its
Korean suggestions did not reliably remove incorrect suggestions while retaining correct
ones. Those experiments are excluded from the matcher and the reported scores.

On the previously used `final_passages` examples, the Korean search included the needed
passages for 78/80 facts, up from 72/80. Correct suggestions rose from 32/33 to 35/36,
finding 35/80 facts (44%). All three gains were in longer conversations. English stayed at
51/52 correct with 51/80 found (64%). These regression scores overstate precision on the
new examples.

### Support and contradiction

| Independent sample | Correct suggestions | Decisive pairs found |
|---|---:|---:|
| Korean, 360 pairs | 120/122 (98%) | 120/240 (50%) |
| English, 144 pairs | 57/57 (100%) | 57/96 (59%) |

Both Korean mistakes assigned a direction to unclear evidence, one chat and one email.
The reader found 54/120 supporting and 66/120 contradicting passages in Korean, 34/48 and
23/48 respectively in English. Neither sample meets the rule of zero errors in at least
150 answers and at least 60% found. The English sample could not qualify on size alone.
Keep Korean AI direction hints off.

On the earlier 1,043 pairs, Korean improved from 164/166 to 164/164 correct with 164/252
found (65%). English returned 160/160 correct with 160/280 found (57%). The earlier examples
were used during development, so these results cannot qualify a language.

On the 192 separate implementer controls, Korean gave 40/40 correct with 40/48 found and
English gave 47/47 correct with 47/48 found. These simpler examples are excluded from the
independent results.

## 25 December 2026 Korean cross-document comparison

The earlier two blind samples are now development data. On their Korean cross-document
subset the original reader found 7/28 facts with 7/9 suggestions correct. The revised
reader found 13/28 with 13/13 correct. On the older `final_passages_ko` cross-document
subset it went from 3/20 found and 3/4 correct to 4/20 found and 4/4 correct.
These are regression checks only.

For the new comparison, the reader was frozen before a new AI author wrote 48 Korean facts
with a supporting set of records and a misleading replacement for each. Twelve scenarios
also included an unrelated record. A separate AI reviewer saw 96 shuffled cases with no
labels, marked which records were necessary or that the fact was unproven, and agreed
with the author on 96/96. No exclusions. These are synthetic cases without human review.
The 96 cases are paired, not 96 independent facts.

Both readers use Qwen 3.5 4B and the same candidate passages from the scratch database.
The original reader uses the previous conversation instructions. The new one distinguishes
independent Korean records and checks some explicitly stated shares. A correct suggestion
must cite exactly the necessary records. Missed searches count against the final result.
Use the combination runner as above with `--lang ko --folder tests/fixtures/matching-sets/blind-cross-dec25`
and the corresponding absolute path in the container. The runner mirrors the document
boundaries from the database step when it reconstructs the passages. Future runs on these
examples are regression checks only.

| Same 96 cases | Correct suggestions | Proven facts found | False suggestions on 48 negatives |
|---|---:|---:|---:|
| Original | 10/12 (83%) | 10/48 (21%) | 2 |
| Revised | 18/19 (95%) | 18/48 (38%) | 1 |

Search included the required passages for 47/48 facts. The revised reader kept nine
previously correct results, added nine and lost one. It abstained on both versions of
the truck and tow arrival sequence. Both readers confused a ferry departing an island
with one bound for it. The revised reader exceeded the 90% precision goal on this small
sample, but still missed 30 facts. The result applies only to separate Korean records,
not to all Korean combinations or to classification of support and contradiction.

## 25 December 2026 Korean cross-document coverage

For independent Korean records, a borderline yes can receive a second check when both
written assessments strongly agree and select the same evidence. Both layouts must favour
yes with the selected records reversed. Existing checks for missing context, single-record
proof and monetary shares still apply. An explicit origin in place of a destination, or the
opposite, can rule out a suggestion. The changed reader uses a separate cache key.

Across 192 previously used Korean cross-document cases, the earlier reader found 35/96 facts
with 35/36 suggestions correct. The new one found 45/96 with 45/45 correct. This includes
25/48 found on `blind-cross-dec25`, up from 18/48. These cases informed development.

After the code was frozen, a separate AI author prepared 60 new scenarios, each with a
misleading alternative. Fifteen include a distractor. A different AI reviewer received
the 120 cases shuffled without labels and agreed on all 120, including citation positions.
No cases were removed. No human reviewed the synthetic records. Both versions used the same
retrieved passages and Qwen 3.5 4B. Search retrieved all required passages for 53/60 facts.
The seven search misses remain in the denominator. To repeat, follow the two-step procedure
above with `--lang ko` and the `blind-coverage-dec25` folder. Use fresh answer files for
each version. These cases are now for regression only.

| First blind sample | Correct suggestions | Proven facts found | False suggestions |
|---|---:|---:|---:|
| Previous reader | 19/20 (95%) | 19/60 (32%) | 1 |
| First reverse-order trial | 24/27 (89%) | 24/60 (40%) | 3 |

This first trial missed the 90% precision target. It retained the original false suggestion
about whether an entire order had shipped and introduced two more by confusing neighbouring
machines and confusing a parent animal with its offspring. This version was superseded.

### Narrower reverse-order check

The current reader only retries when the selected records share a reference or a written date,
or when two records state clock times without conflicting written dates. Matching document dates
alone are insufficient. This extra condition only restricts borderline suggestions. It cannot
establish a fact or create a link by itself.

On the now-used first sample, the narrower check found 23/60 facts, with 23/24 suggestions
correct. It retained four of the five gains and eliminated both added errors. This rerun
is a development result.

For independent confirmation, a new AI author and a new AI reviewer repeated the blind
procedure after the narrower check was frozen. They agreed on all 96 cases, including
the exact citations, with no exclusions. There are 48 paired scenarios and 12 include
a distractor. The comparison uses the original reader from before either trial as the
baseline. Both versions used the same retrieved records. Reproduce with the same commands
and the `blind-confirm-cross-dec25` folder. These examples are now for regression only.

| Fresh confirmation | Correct suggestions | Proven facts found | False suggestions |
|---|---:|---:|---:|
| Previous reader | 13/14 (93%) | 13/48 (27%) | 1 |
| Narrower reverse-order check | 16/17 (94%) | 16/48 (33%) | 1 |

Search retrieved the necessary passages for all 48 proven facts. All 13 correct suggestions
were retained. The additional three concerned approval authority on a given day, a membership
validity period and a delivery time window. Both readers wrongly treated a 4:10 pm broadcast
as occurring after a 4:20 pm notice. With only 17 suggestions this is limited evidence about
precision. The result does not establish the same performance on real cases.

## 25 December 2026 Korean event order and identity

The previous cross-document reader treated a 4:10 pm broadcast as occurring after a
4:20 pm notice. On its 96 previously used cases the first new check kept all 16 correct
suggestions and removed that error. The check compares explicit actions and event dates
in two records. Document dates may resolve relative words such as “yesterday” but cannot
supply an unstated event date. It also checks full names in explicit role assignments.
When comparison is inconclusive, the normal reader can still make mistakes.

In a targeted blind test, a new AI author wrote 24 event-order and 24 identity or role
scenarios, each with a misleading replacement. Twelve included a distractor. An independent
AI reviewer labelled the shuffled cases with answers removed, agreeing on all 96. All
required records were retrieved. Both readers found 17/48 facts, with 17/21 correct
suggestions (81%). Both got 7/10 suggestions right on event order and 10/11 on identity.
The first version did not improve this result.

Follow-up changes distinguished payment from settlement, a first event from a repeat,
more event descriptions and similar full names in same-person claims. On the same
`blind-order-ko-dec25` sample, now development data, all four errors disappeared and
all 17 previously correct suggestions remained. No more facts were found.

For confirmation after freezing those changes, another author and reviewer agreed on
80/80 shuffled cases in `blind-order-confirm-ko-dec25`. There are 20 pairs per topic and
10 distractors. The reviewer inferred two roles from context in rok04 and rok15. Retain
both pairs in the primary score and also check the result excluding both pairs. These are
synthetic, AI-labelled examples without human review. Run the two-step combinations check
with `--lang ko` and the indicated folder. Use the same groups and different answer files
for each reader. The baseline is the version before the event-order and role checks.

| Fresh confirmation, both versions | Correct suggestions | Proven facts found |
|---|---:|---:|
| Event order | 3/4 | 3/20 |
| Identity and roles | 2/2 | 2/20 |
| Overall | 5/6 (83%) | 5/40 (12.5%) |
| Excluding the two flagged pairs | 5/5 | 5/38 |

Search retrieved all necessary records for 38/40 facts. Both readers gave exactly the same
answers. Both incorrectly treated the 3:25 pm ticket purchase as preceding the 3:15 pm offer
in rok15.near. The targeted fixes corrected known mistakes but did not improve this blind
sample. Six suggestions give little evidence about precision. Do not compare rates between
these targeted samples and earlier general-purpose samples as if they used the same facts.
These examples have now been used and should only be used for regression.

## 25 December 2026 investigation of rejected Korean matches

The starting reader was the one after the order and role changes. On the two used sets
`blind-order-ko-dec25` and `blind-order-confirm-ko-dec25`, a local diagnostic recorded
the first return from `link_combination_reading.read` for each group. Each case had at
most one group. We compared the positions selected in the first reading against the exact
required positions, including the effect of any distractor. The reader saw no labels.

| Outcome for 88 proven facts | Cases |
|---|---:|
| No candidate group | 2 |
| First reading declined or did not supply a usable choice | 6 |
| First reading chose the wrong positions, later rejected | 5 |
| Correct positions, confidence too low | 29 |
| Correct positions, no recognised connection between records | 17 |
| Correct positions, failed reverse-order check | 7 |
| Correct suggestion shown | 22 |

The first reading selected the exact required evidence for 75 facts. In 19 of the 29
confidence losses with correct positions, the short yes/no checks on average did not favour
yes. Another six were positive but below the minimum margin. In four the written reading
was too uncertain to reconsider. The same confidence step stopped 24 of the 88 misleading
cases. A blanket reduction in the threshold would risk those protections.

The revised reader still requires two strong readings of the same evidence for a borderline
suggestion. It can use an independently computed order of two events in place of the reverse
vote when the short checks favour yes. It recognises more Korean descriptions of order,
including what had already happened at a given time. A repeated full name can qualify the
records for a reverse check. Both reverse questions must still favour yes on that path.
The earlier sole-passage, full-context and contradiction checks still apply.

On a full rerun of these 176 development cases, the revised reader kept all 22 correct
suggestions and added five event-order and two identity matches. It withdrew the one false
suggestion about the late ticket purchase. Overall, 29/29 correct and 29/88 found (33%),
up from 22/23 correct and 22/88 found (25%). These are development results.

### Fresh Korean cross-document test

The code and both baseline files were frozen before a new AI author wrote 48 scenarios,
each with a misleading replacement. A separate AI reviewer labelled 96 shuffled cases with
the answers removed and agreed on all 96, including citation positions. Each topic has
24 pairs. Twelve scenarios include a distractor. No exclusions. The records are synthetic,
with no independent human review. The paired cases are correlated.

Run the two-step combinations check with `--lang ko` and `blind-recall-ko-dec25`. Use the
same retrieved groups, separate answer files and Qwen 3.5 4B. The baseline is the order
and role reader before this investigation. A suggestion must cite exactly the required
positions. These cases are now for regression only.

| Fresh comparison, 96 cases | Previous correct | Revised correct | Previous found | Revised found |
|---|---:|---:|---:|---:|
| Event order | 7/8 | 7/8 | 7/24 | 7/24 |
| People and relationships | 16/18 | 17/19 | 16/24 | 17/24 |
| Overall | 23/26 (88.5%) | 24/27 (88.9%) | 23/48 (47.9%) | 24/48 (50%) |

Search included all necessary passages for 47/48 facts. Both versions retained the same
three false suggestions. One treated events on consecutive days as occurring the same
day. Two reversed family relationships or the roles of the people involved. The new
reader kept every correct match and added rec35, where two documents identified the
service requester as the user's legal representative. The incorrect alternative for that
case named the requester only as an emergency contact and was rejected. Neither version
met 90% precision. One extra correct result offers limited evidence for a general gain.

## 25 December 2026 Korean confidence assessment

The short yes/no question could give opposite answers to the same useful pair when the
fact and the records changed places. The follow-up question uses a different set of synthetic
examples about roles, actions and event times. It is limited to two passages from separate
Korean records. It runs only where the earlier confidence or connection test would have
stopped a strong initial reading. It does not reopen a failed reverse check, a known
contradiction or a failed context check.

At least one original vote must reach a log-odds margin of 0.5 for yes. Both follow-up
votes must favour yes, with a mean of at least 0.5. The sum over all four must be positive.
The second follow-up changes both the order of the records and the question layout.
The two written readings must reach 5.0 each and cite the same records. The original
full-context and single-passage checks still apply. All votes come from the same model.
Their scores are not calibrated probabilities of correctness.

### First blind comparison

A separate author created 48 synthetic Korean scenarios, each with a supporting pair
and a misleading variant. A separate reviewer saw the 96 items shuffled without
answers and independently selected the required passages or no match. Both agents
agreed on all 96 before scoring. Neither was a human reviewer. Half of the scenarios
tested event order and half tested roles. Each pair of variants shares a claim,
so the 96 decisions are not 96 independent scenarios.

The code was frozen before scoring. Both readers used Qwen 3.5 4B, the same saved
search results and separate answer files. Search returned all needed passages for
45 of 48 supported claims. The other three still count as misses. A correct suggestion
must select exactly the required passages. To repeat the current reader, use
`tests/integration/qualify_combinations.py` with `groups` then `read`, using
`--split holdout --lang ko --folder tests/fixtures/matching-sets/blind-confidence-ko-dec25`
and separate scratch database and file storage.

| Reader | Correct / offered | Found / supported | False suggestions |
| --- | ---: | ---: | ---: |
| Original | 13/17 (76%) | 13/48 (27%) | 4 |
| First follow-up | 15/20 (75%) | 15/48 (31%) | 5 |

The first follow-up added two correct timing matches and one false timing match.
It accepted a 23 h 50 min gap as at least a day. The role results stayed at 9/10
correct and 9/24 found. On the earlier 272 development items, the first follow-up
went from 53/56 to 58/61 correct, with the same three false suggestions and 136
supported claims. Those results alone would have missed the interval error.

The revised follow-up skips detected elapsed-time claims. Order alone cannot
establish a duration. This leaves the original reader in place for those claims.
Recognition is conservative and cannot cover every Korean expression.

We reran all 14 affected decisions on each of the two sets and carried forward
the unchanged decisions. The corrected reader kept the development results
(58/61 correct, 58/136 found). On the first 96 items it withheld both variants
of the interval claim and kept the valid printing-press match, giving 14/18
correct and 14/48 found. This is a development result after inspecting the error.

### Independent confirmation after the interval correction

A new author and a new blind reviewer agreed on all 64 shuffled decisions from
32 new synthetic scenarios in `blind-confverify-ko-dec25`. No exclusions.
The reader was frozen first. We repeated the comparison above with this folder,
including all misses and checking exact passage selection. Search found the
required pairs for 31 of the 32 supported claims.

| Reader | Correct / offered | Found / supported | False suggestions |
| --- | ---: | ---: | ---: |
| Original | 5/6 (83%) | 5/32 (16%) | 1 |
| Revised follow-up | 6/7 (86%) | 6/32 (19%) | 1 |

Both found 4/16 timing claims. Both accepted vrf15.near, where inspection ended
between 11:00 and 11:30 and assembly started at 11:20. Neither order is certain.
Role matches rose from 1/16 to 2/16. The added match, vrf32, connects a cover
photo to its photographer via a submission number and distinguishes the person
who submitted it. The revised reader retained all original correct matches.
Seven suggestions are too few to establish a reliable precision rate. These
agent-labelled sets are now for regression only.

## 25 December 2026 Korean time, role and confidence comparison

On the previous 64 items (`blind-confverify-ko-dec25`), tracing the 26 missed
positive cases found one retrieval miss, two failures on the first written
reading, seven weak first scores, fourteen failed connection or confidence
checks, one failed repeat reading and one failed reverse check. Those are the
first stopping points. A later check could still reject a case.

The revised reader compares explicitly assigned titles to named actors, can
request a third written role check in reverse record order, and checks for a
latest finish time overlapping the other event. It recognizes additional Korean
expressions for night and early morning. Only when separate time evidence
confirms the order and the initial mean is at least 0.5 can the first written
margin fall as low as 4 instead of 5. The second must still reach 5 and the sum
must reach 10 on this path. Detected durations are excluded from that relaxation.
These margins come from the same model and do not measure probability of truth.

On replay the previous reader found 6/32 with one false suggestion. The revision
found 7/32 with no false suggestions, recovering the overnight sequence and
withholding the ambiguous inspection finish. These are development results.
The 40 English cases in `blind-dec25` had identical selections, including
one false suggestion and one incorrect citation (13/15 correct, 13/20 found).

### Fresh comparison

Three agents independently authored 55 new synthetic Korean scenarios each for
time, roles and mixed reasoning. A different blind reviewer per group saw the
110 shuffled claims with passage numbers and no answers. All 330 labels agreed
before scoring. No human review or exclusions. Each supported claim has a
misleading variant, so these represent 165 underlying scenarios.

The comparison used the existing scratch search runner, local Qwen 3.5 4B
and a snapshot of the previous reader. Both readers saw the same retrieved
windows. Within each item, identical model requests shared their response,
including the written reasoning and scores. Different requests ran separately.
The labels were used only for scoring. An offer counts as correct only when
it selects exactly the required passages. Retrieval misses count against coverage.
For a current-reader replay, use the groups and read steps above with folder
`tests/fixtures/matching-sets/blind-three-ko-dec25`, Korean holdout split.

| Group | Supported | Search found both | Original correct / offered | Revised correct / offered | Revised coverage |
| --- | ---: | ---: | ---: | ---: | ---: |
| Timing | 55 | 48 | 3/3 | 3/3 | 5.5% |
| People and roles | 55 | 51 | 20/20 | 20/20 | 36.4% |
| Mixed reasoning | 55 | 46 | 11/11 | 11/11 | 20.0% |
| All | 165 | 145 | 34/34 | 34/34 | 20.6% |

Every decision and citation was unchanged. No false offer appeared on 165
misleading variants. Only 34 offers were observed, so this does not establish
perfect precision. There was no independent coverage gain. Of 131 missed facts,
20 lacked a complete search window and the reader rejected 111 with both passages
available. The largest group was 45 timing misses after search.

A post-run diagnostic applied the explicit title-to-actor and event-order checks
directly to each pair. No pair matched the narrow title-to-actor construction.
Only one scenario and its variant matched the order rule. Both had the same
event sequence but differed on whether work began on the second Monday after
arrival. The reader withheld both. Calendar offsets and more varied role wording
remain important gaps. This sample is now for regression only.

## Korean calendar, role and confidence evaluation, December 2026

We started with the 111 supported claims in the previous 330 decisions where
search supplied both passages but the reader offered nothing. The first stopping
points were 16 initial readings, 23 low first margins, 43 failed connection checks,
13 duration or pair eligibility checks, one single-passage check, three repeat
readings, nine reverse checks and three role reviews. These are first failures,
not a claim that removing one check would recover the match.

The new interval check compares explicit dates and clocks. It distinguishes
calendar days from elapsed minutes, inclusive from strict limits, and counts
weekdays across month changes. Incompatible distances can veto a suggestion.
A matching distance alone cannot determine direction. A role check looks for
a name, a shared role or a reference in the original text. A surname-like
prefix alone is insufficient. On an eligible uncertain pair, the reader sees
both originals in reverse order with a comparison note and must identify the
same two necessary passages, without a gap. The first written margin must
reach 4, the repeat 5 and their sum 10. This extra check cannot override a
failed context, single-passage or reverse check. These scores are correlated
and are not calibrated probabilities.

### Independent sample and scoring

Three new agents wrote 90 synthetic Korean scenarios each. For every claim the
author supplied two necessary records and a replacement for the second that
no longer established the claim. Three other agents independently labelled
shuffled items without the answers. All 540 decisions agreed, with no exclusions.
There are 270 distinct claims, not 540 independent claims. No human labelling
was involved. These synthetic pairs do not measure retrieval in a full case file.

The two readers used the same search windows and local Qwen 3.5 4B model.
Identical model requests within a decision shared the model response.
We compared the prior reader snapshot with the frozen revision and scored
the exact passage positions. All search failures count against coverage.
For a replay use the groups and read steps with the Korean holdout split and
folder `tests/fixtures/matching-sets/blind-five-ko-dec25`, in a scratch database
and empty temporary storage. The sample is now for regression only.

| Group | Supported | Search found both | Original correct / offered | Revised correct / offered | Revised coverage |
| --- | ---: | ---: | ---: | ---: | ---: |
| Time | 90 | 62 | 16/16 | 16/16 | 17.8% |
| Roles | 90 | 90 | 26/26 | 26/26 | 28.9% |
| Mixed | 90 | 78 | 40/40 | 41/41 | 45.6% |
| All | 270 | 230 | 82/82 | 83/83 | 30.7% |

The sole changed decision was mix01. The reader linked the night duty assignment
to the person who locked the north gate and withheld the variant assigning that
person to the day shift. There was no gain on the dedicated time and role groups.
No incorrect offer was observed. With only 83 offers this does not establish
perfect precision. Coverage rose from 30.4% to 30.7%, below the 50% target.
Search missed 40 complete pairs and the reader withheld 147 supported pairs.
The model helper stopped after 356 completed pairs. After a restart the comparison
resumed at the first unfinished decision. Both versions used the same local model
for each pair. The helper implementation was under concurrent development.
The reader files and sample passed checksum verification.

On the earlier Korean development set, 34/34 correct became 39/39, gaining
two timing and three role matches. We reran the 54 decisions whose hints could
change after tightening name recognition and retained the other 276 results.
All 40 English regression decisions and citations were identical (13/15 correct).

## Korean linked-record retrieval and reasoning, 26 December 2026

Of 40 earlier retrieval misses, 37 had a wording match in only one record.
When a Korean search produces no candidate group, a permitted document can
now supply an object, quoted label or reference for one additional search.
It uses at most 12 terms, six additional runs and three candidate pairs.
It stays within the current case and scope, skips chats and emails for this
extra step and never widens a request restricted to one reading. Each
candidate still passes the block permission and instruction checks.

The reader can compare a stated day limit to a completion record when the
start and weekend conventions are explicit. It checks the object, action
and dates, withholds late matches and requires two strong readings in opposite
orders plus the single-passage check. A shared location alone cannot trigger
a retry. The calculation is a review aid and does not determine a court date.

### Independent evaluation

Three authors each supplied 90 synthetic Korean claims with two necessary
records plus a misleading replacement for one record. Three separate reviewers
labelled shuffled items without the answers. They agreed on 537/540 decisions.
Before scoring we dropped both variants of each disputed claim, leaving 267
claims and 534 decisions. These are agent labels without human review.

We ran the original and revised searches separately in scratch cases. The
first baseline harness attached the test settings to the wrong module and
returned no groups. We discarded that run before scoring and applied the same
test settings to each version. Every previously retrieved window was retained.
The two readers used local Qwen 3.5 4B and shared responses only for identical
requests within an item. The model helper stopped after 303 complete decisions.
The resumed run skipped completed pairs and repeated the incomplete item.
Coverage includes retrieval misses. Correct offers require exactly the labelled
passages. These small cases do not measure retrieval among many unrelated files.

On the prior 540 Korean decisions retrieval rose from 230 to 252 of 270.
Correct offers rose from 83 to 88, six gained and one lost (mix01, night duty).
Neither reader made a false offer. The 40 English reader decisions were
unchanged, with 13 correct out of 15 offers. The earlier sets are regression
checks only.

| Group | Supported | Both found before → after | Correct / offered before → after |
| --- | ---: | ---: | ---: |
| Time | 90 | 89 → 89 | 29/31 → 29/31 |
| Roles | 88 | 77 → 84 | 16/17 → 20/21 |
| Mixed | 89 | 53 → 60 | 9/9 → 9/9 |
| Total | 267 | 219 → 233 | 54/57 → 58/61 |

Retrieval rose from 82.0% to 87.3%, exact coverage from 20.2% to 21.7%
and precision from 94.7% to 95.1%. The four gains were rol05, rol33, rol38
and rol55. Two needed the second search and two were already retrieved.
No correct offer was lost on this fresh set. Both readers incorrectly accepted
tim26.near (date order), tim83.near (124 minutes against a 119-minute limit)
and rol85.near (the person handing over the register versus its recipient).
There were 34 retrieval misses and 175 supported claims withheld after retrieval.
The small precision change does not establish a general accuracy improvement.
Repeated wording within the synthetic groups also limits generalization.
The reader and sample checksums were verified after scoring.

For regression, run the groups and read steps for the Korean holdout split
with folder `tests/fixtures/matching-sets/blind-six-ko-dec25` in the scratch
environment described above. This sample is now for regression only.

## Korean cross-document matching, 26 December 2026

Replaying the 175 retrieved but withheld positives from blind-six with the old
reader reproduced all 175 misses. The first reading stopped 30. Short-answer
confidence and eligibility for a focused check stopped 126 (43 at the initial
gate, 45 at the duration or vote gate and 38 at the link or single-record gate).
The other 19 stopped at later verification. This locates the rejection in the
code. It does not explain the model's internal reasoning.

The reader checks combined hours and minutes, calendar due dates and explicit
handover roles. A verified sequence or two records sharing a full name can
qualify for another reading when short answers are uncertain. The recheck
requires both citations and a strong reverse reading. A retrieval hit never
accepts evidence. A follow-up can now append one pair to an existing group
list, prioritising strongly matched records and specific identifiers. Original
groups keep their order. In development with 200 background documents, the
unrestricted three-pair trial yielded 781 groups for 267 positive claims.
The final bounded version gave 382 groups and retrieved 187 pairs, versus
257 groups and 174 pairs before. An earlier baseline run with search disabled
in the isolated module was discarded and rerun before evaluation.

### Independent evaluation

A separate agent wrote 90 Korean and 30 English synthetic claims, each with
two necessary records and a misleading replacement for the second. Separate
reviewers saw shuffled variants without labels, code or model results. One
Korean item changed after masking and three English claims had a disputed
variant. Both variants of all four claims were excluded before scoring. The
remaining 232 decisions are agent-labelled, without human adjudication.

The reader and search were frozen before running blind-seven-dec26. The
baseline used the original matching modules from b159c69f. Both versions
used Qwen 3.5 4B locally with identical model requests shared only within
each decision. Coverage requires exactly the two labelled passages, counting
missed searches as misses. Retrieved means both passages appeared together
in a candidate group. The crowded run reuses the Korean claims and adds 200
other synthetic documents. It is a stress test, not a second independent sample.

| Cases | Valid claims | Retrieved before → after | Correct / offered before → after | Coverage before → after |
| --- | ---: | ---: | ---: | ---: |
| Korean, two records | 89 | 77 → 77 | 29/29 → 29/29 | 32.6% → 32.6% |
| English, two records | 27 | 19 → 19 | 11/11 → 11/11 | 40.7% → 40.7% |
| Korean, 202 records | 89 | 51 → 59 | 9/9 → 16/16 | 10.1% → 18.0% |

No earlier correct suggestion was lost. In the crowded run three gains
involved newly retrieved pairs and four involved pairs already retrieved.
Candidate groups for the 89 supported claims rose from 86 to 126. Of the 73
remaining misses, 30 lacked a retrieved pair and 43 were withheld after search.
The Korean 40% coverage target was missed. No false offers were observed,
but the sample is too small to establish 95% precision in general. The small
cases show no measurable improvement from the reader changes alone.

For regression use the groups and read commands above with the holdout split,
blind-seven-dec26 and each language. To reproduce the crowded retrieval count
in the disposable database, run from the project root

    dist/qa/t.sh python /app/tests/integration/qualify_combinations.py retrieval --split holdout --lang ko --folder /app/tests/fixtures/matching-sets/blind-seven-dec26 --background /app/tests/fixtures/matching-sets/blind-five-ko-dec25

The retrieval command measures search only. For the additional reader check
we used the same 200 passages (first two from each of 100 shuffled supported
scenarios, seed 811), indexed them after the two target passages, and ran
both positive and misleading cases. All positive windows were verified against
the retrieval run before scoring. Both source checksums and frozen sample
contents were checked after evaluation. This set is now for regression only.

## Cross-language follow-up retrieval, 26 December 2026

The search can follow reference codes, quoted labels and names in English
and Korean records. The search checks reference boundaries before limiting
results and still checks both records for permission. Each added pair needs
the existing model checks. A shared number cannot establish a claim by itself.

On the reused blind-seven-dec26 small cases the search retrieved 22/27
English pairs (previously 19) and 79/89 Korean pairs (previously 77).
No retrieved pair was lost. Only the ten decisions whose candidates changed
were replayed with the local model. The changes added three correct English
suggestions and one correct Korean suggestion, with no new false suggestions.

The reference-joins development controls use a passage in each language.
These are synthetic examples written by the implementer. Run the groups
and read steps with --split dev and --folder pointing to reference-joins.
All 12 supported pairs were retrieved. Qwen 3.5 4B suggested 9/12 with no
false suggestions on the 12 misleading variants. These examples are for
regression testing, not independent evidence of performance.

### Independent bilingual check, 26 December 2026

A separate author created 24 synthetic two-record claims that require one
Korean passage and one English passage, with a misleading second passage
for each. The records share a code, name or quoted label absent from the
claim. Four English passages quote Korean labels. A different reviewer saw
the 48 shuffled decisions without the author’s labels. Both agents agreed
on all 48 before scoring. No human reviewed the labels.

We compared cc460d41 with 038c709e in disposable copies of the same case,
with local Qwen 3.5 4B. Both versions used the same responses to identical
requests within one decision. The only change was search. A correct
suggestion must cite exactly both labelled records, and a retrieval miss
counts against coverage.

| Claim language | Valid claims | Retrieved before → after | Correct / offered before → after |
| --- | ---: | ---: | ---: |
| English | 12 | 0 → 12 | 0/0 → 6/6 |
| Korean | 12 | 12 → 12 | 5/5 → 5/5 |
| Total | 24 | 12 → 24 | 5/5 → 11/11 |

The reader withheld 13 valid pairs. No false suggestions were observed on
the 24 misleading alternatives. These are small cases with an explicit
link between the records. They do not test translation of unrelated wording,
retrieval among many files, or establish 95% precision. For regression use
the groups and read commands with --split holdout, --folder pointing to
bilingual-dec26 and each language in turn. This set is now for regression only.

### Dated letters, 26 December 2026

In `blind-eight-dec26`, an AI writer created 20 English and 20 Korean
dated letters. A separate AI reader, given the texts without the labels,
agreed on all 40. The writer had seen some earlier summary results.
The dates, labels and rules were fixed before running the chronology test.

For each language the importer and timeline found 12 of 12 events and made
one extra suggestion among eight letters without an event. That gives 12/13
precision and 12/12 recall in each language. These short synthetic letters
do not measure tables, diaries, scans or changes in accuracy on other layouts.

For regression use `qualify_matching_sets.py chronology --split holdout`
with `--folder` pointing at this set, in an isolated test database.

### Bilingual confidence checks, 26 December 2026

In a replay of `bilingual-dec26`, all 13 previously missed pairs reached the
short confidence questions after a complete first reading. For the seven
Korean claims, both answers favoured the claim five times but the average
fell below the threshold. One had a split vote and one had two negative
votes. A general second question recovered none. A broader trial accepted
a false link when two similar references were exchanged between records.

The extra check applies to two independent English and Korean records with
one shared code or quoted name. It requires a strong first reading, positive
combined votes, no strong negative vote and two more strong written
conclusions. The reverse reading must cite a reference in both records.
Neither passage can suffice by itself. The general threshold stays unchanged.

On this used set the reader went from 11 to 14 correct offers for 24 valid
claims. English went from 6 to 8 of 12 and Korean from 5 to 6 of 12. Neither
version accepted a misleading alternative. This set informed the change.
Use the fresh evaluation below to judge generalization.

### Crowded Korean search regression, 26 December 2026

With 200 Korean background documents from `blind-five-ko-dec25`, the
search retrieved both required documents together for 68/89 valid
`blind-seven-dec26` Korean claims, up from 61/89 at `d9fb6a17`. A distinctive
subject or code in exactly two permitted passages can add one more pair
within the existing limit. This includes topics ending in 은 or 는 whose
endings can also mark verbs.

Across 89 supported and 89 misleading cases the number of groups went from
259 to 275. The first groups in each case were unchanged. The local reader
accepted one correct pair and no misleading pair when given just the 16
extra groups. That check excludes earlier groups, so it cannot measure
final suggestion rates across this set.

### New cross-language evidence, 26 December 2026

An AI author wrote 48 synthetic claims in `blind-eight-dec26`, each with a
valid pair of records and a misleading variant. Each pair contains one
English and one Korean passage. A different AI reader, shown the shuffled
pairs without labels, independently agreed on all 96 labels. The model
had no access to the labels. No human adjudication was performed.

We compared the on-device Qwen 3.5 4B reader at `d9fb6a17` and the revised
reader on identical inputs. We reused identical model requests across both
versions and settings. Each passage was a separate document. The small
cases used the same grouping because the search change requires more than
two documents. The crowded cases repeated those claims with 200 unrelated
Korean documents from `blind-five-ko-dec25`, selected with seed 811.
These are two settings for the same 96 cases. We froze the reader and inputs
before the first run. A subsequent Korean topic correction and a check using
source IDs instead of quote text produced identical groups for these cases.

Both versions gave the same results. Retrieval requires both labelled
records in one group. A correct offer cites exactly the two labelled records.

| Claim language | Extra files | Valid claims | Retrieved | Correct / offered |
| --- | ---: | ---: | ---: | ---: |
| English | 0 | 24 | 10 | 3/3 |
| Korean | 0 | 24 | 6 | 2/2 |
| English | 200 | 24 | 9 | 2/2 |
| Korean | 200 | 24 | 4 | 2/2 |

The improvement on the older bilingual cases did not carry over. Neither
version made a false suggestion through search, but there were far too few
suggestions to establish precision. Combined reading requires the local Find facts setting.

For a separate diagnostic, we supplied both records directly for the 32
valid pairs and 32 misleading pairs omitted in the small setting. Both
readers accepted 7 valid pairs and one misleading pair. Of the remaining
25 valid pairs, 24 reached the short confidence check and one failed on the
first reading. The false suggestion associated a clock time for a test with
the alarm itself. These are results before the follow-up safeguard.

For regression run `qualify_combinations.py groups --split holdout` on a
scratch database with `--folder` pointing at this set. Save stdout. Run
`qualify_combinations.py read --split holdout` with the same folder,
`--groups` pointing at the saved file and `--answers` pointing at a new
file. Repeat until complete. To measure the crowded setting, pass the
same `--background` folder in both steps. The input fingerprint and source
positions protect against scoring a different set of documents.

#### Follow-up on competing times

After the evaluation, the reader gained a check for claims that one event
occurred during another. If one of two independent English and Korean
records gives an interval and the other has several possible times, the
reader can abstain. It does not decide which event happened when.
On a replay of the 64 diagnostic pairs, this withheld the one false
suggestion and kept all seven correct ones. It changed no offers in
either search setting or on the older `bilingual-dec26` set. This is a
regression check on known inputs. A new independent set is still needed.

### Distinguishing two event times, 26 December 2026

These checks supplied two records directly to the built-in Qwen 3.5 4B.
They measure the reader with the sources in hand. Search is measured
separately above. An AI author and a different AI reviewer independently
labelled the cases. Neither saw model outputs. The labels are synthetic
and have not had human review.

The general timing check found 4/16 valid claims in 32 pairs and made no
false suggestion. None involved the specific ambiguity above. In the next
24 cases, 23 had matching labels. The rule that withheld all pairs with
competing times lost two correct offers among 11 valid claims. We excluded
the disputed pair before scoring. The next trial restored those two offers
by asking for the time without showing the interval to the model.

On the first run with 40 more pairs, the reader before the safeguard
found 1/20 valid claims and the first attempt at resolving the time found
none. The writer and reviewer agreed on all 40. All 20 valid pairs passed
the first written reading, but 18 fell below the short confidence threshold.
Those cases became practice data (`bilingual-times-dec26.jsonl`).

The revised check can reconsider a weak positive combined vote on two
independent records. A strong written reading in reverse order must still
select both passages without a gap. The model then sees only the event
record and must copy its exact minute and select the corresponding option
twice, with the options reversed. Both choices must meet the usual short
answer threshold. Only one candidate may fall strictly inside the range.
This check requires two explicit, unambiguous HH:MM times per record.
On the 40 practice pairs the revised reader offered 12/20 valid claims
(5/10 English, 7/10 Korean) with no false offers. This is a replay.

The first run on `bilingual-times-check-dec26.jsonl` compared the reader
before either time safeguard (`3ac731bd`) and the revised reader. The
AI writer and blind reviewer agreed on all 24 labels. One English case
(`f6c14ca81aa5d056`) was also flagged as ambiguous. Both readers withheld
it. We retained the agreed label. Excluding it changes 8/12 to 8/11.

| Claim language | Valid claims | Correct before | Correct after | False offers before / after |
| --- | ---: | ---: | ---: | ---: |
| English | 6 | 2 | 5 | 0 / 0 |
| Korean | 6 | 0 | 3 | 0 / 0 |

This small, targeted test has only 12 misleading alternatives and all
times are in one day. It cannot establish general accuracy. Run
`tests/integration/qualify_event_times.py` with the local model to
replay both sets. English and Korean combined reading is available when local Find facts is enabled and the model is installed.

### Search and cross-document reasoning, 26 December 2026

Two separate AI authors wrote 128 synthetic claims, each with a supporting
pair and a misleading alternative. Two other AI reviewers labelled shuffled
examples without the authors' answers. Each reviewer saw only one version
of each claim. Four disagreements removed the entire claim and its alternative
before testing. The remaining 124 supported and 124 misleading cases are
in `blind-nine-dec26`. Each case had 200 unrelated Korean documents from
`blind-five-ko-dec25`. The background is shared, so this does not measure
performance among 200 unrelated English documents or on real case files.

The first run used the built-in Qwen 3.5 4B. Each reader saw the original
passages only. A correct suggestion had to identify both labelled source
positions exactly. A retrieval hit means both positions appeared together
in a candidate group. The earlier search omitted the extra bilingual query.
It produced 287 groups, all preserved in order among the new search's 579.
The comparison reader was frozen at `b2607031`. Identical model requests
reused their scores.

| Claim and records | Supported cases | Retrieved before / after | Correct before / after | False offers before / after |
| --- | ---: | ---: | ---: | ---: |
| English claim, mixed records | 38 | 1 / 20 | 0 / 3 | 0 / 0 |
| Korean claim, mixed records | 39 | 0 / 35 | 0 / 7 | 0 / 0 |
| Korean claim and records | 47 | 45 / 47 | 9 / 10 | 0 / 1 |
| Total | 124 | 46 / 102 | 9 / 20 | 0 / 1 |

The first revised reader was right on 20/21 suggestions (95%) but found
only 20/124 supported claims (16%). It missed 82 despite retrieving both
sources. The three English suggestions are too few to estimate reliability.
In a separate replay the earlier reader with the new candidate groups
produced 16 correct suggestions (2, 4 and 10 by row) and no false offers.

The error was a comparison of finish times. Ten fewer minutes of active
play did not offset a fifteen-minute break. The subsequent safeguard leaves
comparisons with multiple durations and an interruption for a person.
Replaying the same 248 cases removed the error and withheld the matching
positive case as well, leaving 19 correct suggestions and no false ones.
This replay is regression evidence only. The revised safeguard still needs
an independent evaluation. Cross-document suggestions remain read-only.

To replay with `tests/integration/qualify_combinations.py`, use
`--split holdout --folder tests/fixtures/matching-sets/blind-nine-dec26`
in all three steps. Run `terms --terms words.jsonl` with the built-in
model. Run `groups --terms words.jsonl` on an isolated scratch database
and save stdout to `groups.txt`. Use `--terms -` for standard input. Run
`read --groups groups.txt --answers answers.jsonl` with the local model
until complete. For both groups and read, also supply
`--background tests/fixtures/matching-sets/blind-five-ko-dec25`.
Omit terms from groups to measure the conventional search separately.
Use separate group and answer files for each run.

### Rechecking split decisions for Korean claims, 27 December 2026

The earlier model sometimes selected both necessary passages and found no gap
in its written reading, then disagreed with itself in two short checks.
For eligible Korean claims the new check reverses the original documents,
compares roles and events, and requires another strong written reading with
a distinct excerpt from each original. The extra check cannot supply missing
passages or override a failed date or role check. It leaves time offsets
for review. The generated explanation never becomes a citation.

One AI author produced 48 fresh claims for `blind-ten-dec27`, each with
two synthetic documents and a misleading alternative. Two other AI reviewers
independently classified shuffled versions without the author's labels.
Each reviewer saw one version per claim. Nine whole claims were excluded
before scoring because at least one version lacked agreement. This is
agreement with the author, not human validation.

Both readers received the same two records directly, with no retrieval
step. The baseline was the reader at `718463b7` (unchanged since
`a8f42695`). Identical requests reused the built-in Qwen 3.5 4B scores.
A correct offer had to select both required records. Each row has as
many misleading alternatives as supported claims.

| Records for Korean claims | Supported | Correct before | Correct after | False offers before / after |
| --- | ---: | ---: | ---: | ---: |
| Both Korean | 19 | 3 | 3 | 0 / 0 |
| English and Korean | 20 | 3 | 5 | 0 / 0 |
| All | 39 | 6 | 8 | 0 / 0 |

All six earlier correct suggestions were retained. Eight suggestions are
too few to establish general accuracy. The reader still missed 31 of 39
supported claims even when given both records. This set is now regression
data. To replay it with the built-in model, repeat the following command
until all pairs are measured.

    python tests/integration/qualify_combinations.py reader --lang ko --split holdout --folder tests/fixtures/matching-sets/blind-ten-dec27 --answers reader.jsonl

On the earlier 248 cases from `blind-nine-dec26`, using the same 579
candidate groups as the previous search, correct suggestions increased
from 19 to 24. Korean-only pairs improved from 9 to 10, mixed pairs with
Korean claims from 7 to 11 and English claims stayed at 3. Neither reader
offered a false pair. These are development results. During development
an intermediate reader confused the positions of two paintings. A separate
test also exposed an incorrect weekday calculation despite accurate quotes.

## 27 December 2026 — Korean evidence and completed events

All documents here are synthetic. Separate agents wrote and labelled the
examples. Reviewers saw the claim and two records in shuffled order, without
the answer or the alternative record. Each reviewer saw just one variant of
each claim. Each date reviewer saw only document text. The expected days and
the authors' literal anchors were checked before scoring. These are model
reviews, with no independent human validation. All examples were retained.
The sets are now regression data.

### Chronology

In `blind-eleven-dec27`, each line of the three JSONL files is a separate
Markdown import in a scratch case. The test exercises extraction and discovery,
simulates acceptance and checks the citation and timeline placement. A hit
requires an exact day, no end date and a cited passage containing the expected
words. The test counts additional suggestions even on otherwise correct days.
Explicit “Did not happen” entries are reported separately. The first scorer
counted those entries among the extras, so both counts are shown below.

| File, first use | Completed events found | Other suggestions | Of those, explicitly did not happen |
| --- | ---: | ---: | ---: |
| events.jsonl | 29/30 | 2 | 0 |
| confirmation.jsonl, after the first fixes | 43/44 | 7 | 3 |
| fresh.jsonl, after the second fixes | 39/40 | 5 | 1 |

The last unseen set had 40 documents per language. English found 20/20
with four extra plan dates and one explicit non-occurrence. Korean found
19/20 with no extras. Markdown had consumed a dotted date as list markers.
These short texts do not measure OCR, complex layouts or the accuracy of
all non-occurrence labels.

In a disposable test environment run once for each filename above.

    python tests/integration/qualify_completed_events.py tests/fixtures/matching-sets/blind-eleven-dec27/fresh.jsonl --details

After the fixes, replay found all 114 completed events in 220 documents,
with four explicit non-occurrences and no other extra event suggestions.
That result is a development check on previously seen documents.

### Cross-document evidence

Tracing the 31 misses on `blind-ten-dec27` found two rejected passage
selections, eleven pairs without a positive short vote, twelve split votes
and six withheld at later checks. A strong score alone could still be wrong.
The revised reader requires fresh source quotations in the new review paths.
On development replays, correct offers went from 8 to 11 of 39 on that set
and stayed at 24 of 124 on `blind-nine-dec26` with its previous 579 groups.
Neither replay offered an incorrect pair.

The new set has 40 Korean claims, each with a supporting pair and a misleading
variant. Half join two Korean documents and half join English and Korean.
We ran the original and revised readers with the same on-device Qwen 3.5 4B
model. Identical calls reused their model outputs, including across versions.
The search used the same claim-only terms with 200 unrelated synthetic records
per case. A retrieval hit means that at least one group contained both required
sources. A correct offer requires exactly those sources. A single wrong
suggestion on either variant counts as an error.

| Mode on blind-eleven-dec27 | Retrieved | Correct offers | Incorrect offers |
| --- | ---: | ---: | ---: |
| Previous reader, both sources supplied | supplied | 24/40 | 2 |
| First revised reader, both supplied | supplied | 25/40 | 2 |
| Previous search and reader, with background | 39/40 | 25/40 | 2 |
| First revised search and reader, with background | 40/40 | 26/40 | 2 |
| After time checks, both supplied, replay | supplied | 25/40 | 0 |
| After time checks, with background, replay | 40/40 | 26/40 | 0 |

The extra correct offer was the same claim in both modes. The additional
retrieval hit did not itself lead to an offer. Both original errors concerned
time. The reader used an intake day for completion and confused which party
arrived first. Additional date and actor checks blocked both mistakes on
replay without losing an earlier correct pair.

A separate stress test, `blind-eleven-time-dec27`, was written and labelled
blind after those checks were designed. Both readers received both sources.
Each found just 3 of 20 supported claims and made one incorrect offer across
20 misleading alternatives. The false offer ranked three times around noon.
A further guard withholds superlatives with more than two clock readings in
one record. Replay kept 3 correct and removed that error. This guard trades
potential coverage for caution. The final guard has no fresh score. Neither
test establishes safe general use. The experimental reader stays gated.

To reproduce, use the isolated database and on-device runtime described in
`tests/integration/qualify_combinations.py`. Use a new answers file for each
mode. Repeat the reader step until all cases are scored. Run the direct mode
again with the time folder to check the stress test.

    base=tests/fixtures/matching-sets
    folder=$base/blind-eleven-dec27
    background=$base/blind-five-ko-dec25
    runner=tests/integration/qualify_combinations.py
    python "$runner" reader --folder "$folder" --lang ko --split holdout --answers direct.jsonl
    python "$runner" terms --folder "$folder" --lang ko --split holdout --terms words.jsonl
    python "$runner" groups --folder "$folder" --lang ko --split holdout --terms words.jsonl --background "$background" > groups.txt
    python "$runner" read --folder "$folder" --lang ko --split holdout --background "$background" --groups groups.txt --answers crowded.jsonl

## Korean temporal reasoning and deadlines, 27 December 2026

The author of `blind-twelve-dec27` supplied 40 synthetic claims, each with
two Korean records and a misleading replacement for one record. Two other
agents saw shuffled versions with author labels removed. Each judged one
variant per claim. One deadline claim was excluded before scoring because
the labels were disputed or ambiguous. The remaining 20 time comparisons
and 19 deadline claims were scored in both variants. This is independent
AI labelling without human validation.

Both versions received both sources directly. This isolates the reader from
retrieval. The baseline was `98696682`. Both runs used the same local Qwen
3.5 4B model, reusing model responses only for identical inputs. A correct
offer needs exactly the two supporting passages. Any offer on a misleading
variant is wrong.

| First set | Time ranking | Deadlines | Wrong offers |
| --- | ---: | ---: | ---: |
| Previous reader | 2/20 | 3/19 | 2 |
| First blind run | 4/20 | 3/19 | 2 |
| Replay after fixes | 6/20 | 5/19 | 0 |

The first blind run still misassigned an attribute to a speaker identified
by one letter. It also accepted an incorrect tenth-day deadline. We added
checks for initials and periods written in Korean words, including cases
where the rule and the starting event are in separate records.

The follow-up set `blind-twelve-end-dec27` has 12 new ranking claims and
12 new claims stating a calculated deadline. Each again has a misleading
alternative. The new independent labellers agreed with the author on all
48 variants. This is narrower than the first set, which also tested actual
acts against a deadline. Compare the readers within each set.

| Follow-up set | Time ranking | Calculated deadlines | Wrong offers |
| --- | ---: | ---: | ---: |
| Previous reader | 0/12 | 2/12 | 1 |
| First blind run | 4/12 | 1/12 | 1 |
| Replay after fixes | 4/12 | 2/12 | 0 |

The follow-up exposed a missed correct date and a false offer where the rule
excluded the trigger day and counted the fourth weekday. The final reader
recognises written weekday ordinals and preserves the existing checks for
confident pairs. The calculations can withhold a contradiction. They cannot
make an offer by themselves.

On the earlier `blind-eleven-time-dec27` development set, correct offers went
from 3 to 9 of 20. The other replays retained all previous correct suggestions
on sets nine, ten and eleven, including the crowded search on eleven. No
incorrect suggestions appeared on the final replays. The final changes
have no unseen score. Deadline coverage remains low.

Use the local model environment described in `tests/integration/qualify_combinations.py`.
Repeat until each set is complete, with separate answers files.

    python tests/integration/qualify_combinations.py reader --folder tests/fixtures/matching-sets/blind-twelve-dec27 --lang ko --split holdout --answers time.jsonl
    python tests/integration/qualify_combinations.py reader --folder tests/fixtures/matching-sets/blind-twelve-end-dec27 --lang ko --split holdout --answers end.jsonl

## Korean deadlines with several dated actions, 27 December 2026

In `blind-thirteen-dec27`, one document gives the rule and another reports
several events. The first 20 claims state a due date. The next 20 state
whether the required action was timely or late. Each has a supporting pair
and a second variant where one record changes. Both records are supplied
directly. The test measures reading and calculation, without search.

One agent wrote the synthetic examples. Two separate agents independently
labelled shuffled claims without the author’s answers. Each reviewer saw one
variant per claim, with record order randomised. All 80 labels agreed with
the author. There was no independent human review. The original reader
from `dcdbfdc4` and the revised reader used the same on-device Qwen 3.5 4B
model. Only identical model requests reused outputs. The revised code was
frozen before scoring and before inspecting the cases.

The first blind run found **0 of 40** supported claims with either reader.
Neither reader offered any of the 40 misleading pairs. After this result,
the first set became development data. Many rules referred to a quoted
event in a log. The reader now distinguishes that event from earlier steps,
checks the first counted day and compares the last day with the recorded
action. Both readings of the original pair must still support the claim.

A separate author supplied 24 new claims in `blind-thirteen-end-dec27`,
using more varied prose and date formats. The same blind procedure gave
48 agreements across 48 variants. The revised reader was frozen again
before opening this set. It found **2 of 24** supported claims, up from
**1 of 24** for the original reader. It found one due date and one timing
claim. Neither reader offered any of the 24 misleading pairs.

After inspecting the second set, we expanded recognition of dotted and
slash dates, first-day wording and weekend rules. In both fixture files
the loader reads literal `\n` in a combined passage as a line break.
The calculation alone agreed with 39 of 40 supported claims on the first
set and 19 of 24 on the second. These counts describe an intermediate
check on seen examples. They do not measure how often a person sees a
suggestion.

| Full reader replay | Due dates | On time or late | Incorrect offers |
| --- | --- | --- | --- |
| First set | 10/20 | 9/20 | 0 |
| Follow-up | 9/12 | 1/12 | 0 |

The final changes have no unseen score. In particular, identifying the
starting day often leaves the model uncertain about whether the records
establish that someone performed the required action on time. Keep the
originals available for human review.

Seven earlier replays retained every previously correct suggestion and
produced no incorrect offers. On `blind-twelve-end-dec27` the reader found
9 of 24 supported claims, up from 6. Counts on the other six were unchanged.

Use the isolated local model environment described above with fresh answer files.

    python tests/integration/qualify_combinations.py reader --folder tests/fixtures/matching-sets/blind-thirteen-dec27 --lang ko --split holdout --answers triggers.jsonl
    python tests/integration/qualify_combinations.py reader --folder tests/fixtures/matching-sets/blind-thirteen-end-dec27 --lang ko --split holdout --answers followup.jsonl

## Korean completed actions and deadlines, 27 December 2026

`blind-fourteen-dec27` contains 32 synthetic claims about whether a required
action took place on time or late. Each has two supporting records and a
variant in which one record changes. A separate agent wrote the examples.
Two other agents each labelled 32 shuffled pairs without the answers.
Each reviewer saw just one variant per claim. All 64 decisions agreed
with the author. No human independently verified the labels.

The reader from `79d393dc` and the updated reader used the same on-device
Qwen 3.5 4B model, with both records supplied directly and identical model
requests cached. This measures reading, not retrieval. The updated code
was frozen before inspecting the new examples or their scores.

On the blind run the reader found **2 of 32** supported claims, up from
**1 of 32**. Neither reader offered any of the 32 misleading variants.
The new reader kept the one previously correct match. Many logs used
short dates and several used different verbs for the same action.

After scoring, we added checks for named groups and shortened log dates,
expanded the action vocabulary and kept the earlier numeric comparison
for late actions with an explicitly quoted trigger. On the first replay
of the older sets the new prompt had dropped two previously correct
matches in that category. The checks still require two strong readings
in opposite orders and withhold the suggestion if one record suffices.

| Seen examples, completed actions only | Previous | Final replay |
| --- | --- | --- |
| blind-fourteen-dec27 | 1/32 | 11/32 |
| blind-thirteen-dec27 | 9/20 | 14/20 |
| blind-thirteen-end-dec27 | 1/12 | 6/12 |

The two earlier deadline sets also retained 10/20 and 9/12 due dates
respectively. Across all ten replays, including the seven older regression
sets, the final reader kept every previously correct suggestion and made
no incorrect offers. The final reader still missed 21 of the 32 supported claims
in the new set. The replay used examples inspected during development.
It gives no independent estimate for the final changes.

Repeat in the isolated local model environment with a new answers file.

    python tests/integration/qualify_combinations.py reader --folder tests/fixtures/matching-sets/blind-fourteen-dec27 --lang ko --split holdout --answers completed.jsonl

## Equivalent Korean expressions in deadline claims, 27 December 2026

In `blind-fifteen-dec27`, a rule and an activity record describe the same
action in different terms. Each of the 32 synthetic claims has a supporting
pair and a near miss made by replacing one record. An agent wrote the
examples. Two other agents labelled shuffled pairs without seeing the
author’s answers, each seeing one variant of every claim. All 64 labels
agreed with the author. There was no human review.

The reader from `1726106d` and the revised reader used the same local
Qwen 3.5 4B model. The code and examples were frozen before inspecting
the examples or results. Only identical model calls reused cached answers.
Both passages were provided directly, so this evaluates reading and
deadline verification without testing retrieval.

Both readers found **2 of 32** supported claims on the blind run, with
no incorrect suggestions on 32 misleading pairs. The new expression
checks made no difference on this set. All 32 rules defined a reference
day separately and then used that term to start a count. The reader
could not connect the definition with the later sentence.

After inspecting the set we added a check for an explicit reference day,
two distinct dated events and a corresponding action. The calculation
is supplied to the model for comparison with the originals. It cannot
establish support by itself. Both reading orders must still pass.

On replay, the final reader found **6 of 32**, including both earlier
matches. It made no incorrect suggestions. All ten previous evaluations
retained the same correct matches without incorrect offers. Coverage
remains low. The replay is development evidence, and the final changes
have no unseen score.

Repeat in the isolated local model environment using a new answers file.

    python tests/integration/qualify_combinations.py reader --folder tests/fixtures/matching-sets/blind-fifteen-dec27 --lang ko --split holdout --answers expressions.jsonl

## Korean object and action wording, 27 December 2026

An agent wrote 32 synthetic deadline scenarios. Each included a claim,
a supporting pair of records and a variant where one record changed.
Two other agents independently labelled shuffled pairs without the
author’s answers. Each saw one variant of every claim. One scenario
failed the agreement check. Both variants were excluded before scoring,
leaving 31 supported and 31 misleading pairs in `blind-sixteen-dec27`.
No human independently verified the labels.

The reader from `16767529` and the revised reader used the same local
Qwen 3.5 4B model. The revised code and examples were frozen before
inspecting examples or scores. Only identical model calls reused answers.
The reader received both passages directly, so these results measure
reading and deadline verification without retrieval.

**Blind result.** Both readers offered 1 of 31 supported pairs and 1 of
31 misleading pairs. In the latter, the record said only audio was uploaded
while the claim concerned video. The two strong model readings agreed
with each other and were wrong. The initial noun changes left the
decisions on this set unchanged. On an earlier set, two correct offers
were lost when extra comparison text was supplied unnecessarily.

**After inspecting the examples.** The reader checks for an explicit
audio-only record, compares versions and recipients, and distinguishes
permission to act from performance. For two dated events it can compare
the object and action in each passage with the claim before asking the
model to verify the originals. The confidence thresholds remain the same.

**Final replay.** The reader found 3 of 31 supported pairs and offered
none of the 31 misleading pairs. It retained the original correct match.
The 11 older replays retained all previously correct offers, including
the two initially lost. The earlier wording set went from 6 to 7 of 32.
No incorrect suggestions appeared in those replays. Coverage remains
low. The replay used examples seen during development, so the final
revision has no unseen score.

Repeat in the isolated local model environment using a fresh answers file.

    python tests/integration/qualify_combinations.py reader --folder tests/fixtures/matching-sets/blind-sixteen-dec27 --lang ko --split holdout --answers objects.jsonl

## Korean deadline reasoning without a shared action vocabulary, 27 December 2026

A separate agent wrote 32 synthetic Korean scenarios. Each had a supported
claim and a misleading variant with one document replaced. Two other
agents labelled shuffled pairs without the author’s answers. Each saw one
variant per claim. All 64 labels agreed with the author. There was no
independent human review.

The reader from `8cdd2d6e` and the revised reader used the same local
Qwen 3.5 4B model. The code and cases were frozen before inspecting the
examples or scores. Only identical model requests reused cached answers.
The reader received both passages directly. This measures interpretation
and deadline calculation without testing search.

**Blind result.** Both readers found 0 of 32 supported pairs and offered
none of the 32 misleading pairs. No offer means the accuracy of offered
matches could not be estimated. The new check reached eight supported
claims after the existing rules. Other cases were screened out earlier.
On the reverse reading the model sometimes quoted dates with spaces
before Korean date units and sometimes expressed insufficient confidence
even when it had identified both passages.

We then distinguished absent vocabulary from a repeated or contradictory
event. The reader can ask about unfamiliar wording when a rule supplies
a usable counting convention and a log has two distinct dated clauses.
It checks whether the earlier act triggers the rule and the later one
fulfils it. It checks excerpts against the originals and requires an
excerpt from the later act. The model must still give two strong answers
with both sources required. The date check alone cannot offer a link.

An intermediate replay found five supported pairs but accepted an
internal meeting document as a public announcement. On older cases it
also mistook packaging for delivery and adjusting piano key height for
tuning. A separate check now compares the rule with the later event
without seeing the claim, event date or calculated deadline. It can
veto a match. Internal preparation alone cannot establish publication.

**Second blind result.** A new author and two new reviewers followed the
same procedure for 16 scenarios. All 32 labels agreed. Both the baseline
and the revision with the extra check found 0 of 16 supported pairs and
offered none of the 16 misleading pairs. The model often rejected the
action because the date had been deliberately withheld. We clarified
that time is verified separately and illustrated the action comparison
with rules that include deadlines.

**Development replays after that change.** The final reader found 2 of
32 and 2 of 16 supported pairs on those two sets, with no incorrect
offers. The 12 older runs retained all 175 previously correct offers and
added three on the wording set (7 to 10 of 32). No incorrect offers
appeared in the 970 older decisions. Some runs reuse the same claims
with different retrieval conditions. These are regression checks.

**Final blind result.** A third author supplied 12 fresh scenarios with
explicit calendar days including weekends. Two further reviewers agreed
with all 24 labels. The baseline found 1 of 12 supported pairs. The
final reader found 4 of 12. Neither offered any of the 12 misleading
pairs. All four matches were new. The final reader withheld the previous
match about posting an access notice at a cave entrance (t2107) during
the second reading. This is a small synthetic test of paired passages.
Eight valid pairs were missed. It cannot establish general accuracy.

Repeat each set in the isolated local model environment with fresh
answers files. Only the third set was unseen by the final revision.

    python tests/integration/qualify_combinations.py reader --folder tests/fixtures/matching-sets/blind-seventeen-dec27 --lang ko --split holdout --answers semantic.jsonl
    python tests/integration/qualify_combinations.py reader --folder tests/fixtures/matching-sets/blind-seventeen-end-dec27 --lang ko --split holdout --answers action.jsonl
    python tests/integration/qualify_combinations.py reader --folder tests/fixtures/matching-sets/blind-seventeen-last-dec27 --lang ko --split holdout --answers final-action.jsonl

## Korean secondary verification, 27 December 2026

A separate agent authored 20 synthetic Korean claims, each with two
supporting passages and a misleading alternative replacing one passage.
Two other agents judged shuffled pairs without seeing the author's
labels, one variant of each claim per reviewer. All 40 labels agreed.
There was no human adjudication. Each rule specified calendar days
including weekends. Both readers received the two passages directly
using local Qwen 3.5 4B. This tests interpretation without retrieval.
The baseline was `88f5251a`. The code and cases were fixed before
inspecting blind results. Only identical model calls reused answers.

A verified quotation can include both events. The reader checks the
later action within that quote and compares the earlier event separately
with the trigger. An intermediate replay accepted a final performance
when the rule concerned a first rehearsal. The separate trigger check
rejected that pair. If the action comparison reports only missing time
information, the reader can ask once more with the verified duty excerpt
and the full rule. A mismatch about the recipient or action cannot
trigger that retry. The two strong readings and date checks still apply.

**First blind run.** The baseline offered 3 of 20 valid pairs and 2 of
20 misleading pairs. The first revision offered 5 valid and 3 misleading
pairs. The extra error confused a germination rate with the amount of
seed in stock. Both readers confused an audio recording with a transcript
and attributed a driver's entry to a keeper.

**After inspection.** The reader now checks for explicit mismatches
between rates and amounts, recordings and transcripts, and a limited
set of occupational titles. A broader check also mistook a venue and its
employee for different performers, so we narrowed the role check. On
replay it offered 5 valid pairs and no misleading ones. In 15 previous
runs covering 1,090 decisions, it retained all 186 correct suggestions
and added 7 with no incorrect suggestions. Some runs reuse claims.
These development results include the previously missed cave notice.

**Final blind run, 28 December.** A different author supplied 12 fresh
scenarios. Two more agents agreed with all 24 labels using the same
masked procedure. Both readers offered the same 3 of 12 valid pairs and
none of the 12 misleading pairs. Nine valid pairs were missed. This
small set showed no improvement in coverage and no new errors.

Repeat each run in the isolated local model environment with a new
answers file. Only the second set was unseen by the final revision.

    python tests/integration/qualify_combinations.py reader --folder tests/fixtures/matching-sets/blind-eighteen-dec27 --lang ko --split holdout --answers secondary.jsonl
    python tests/integration/qualify_combinations.py reader --folder tests/fixtures/matching-sets/blind-eighteen-end-dec27 --lang ko --split holdout --answers secondary-final.jsonl

## Full Korean deadline quotations, 28 December 2026

**Diagnosis.** In the previous unseen set (blind-eighteen-end-dec27)
the reader missed nine of twelve supported claims. In four cases both
readings agreed strongly. The action comparison then reported missing
time information. The second check skipped its retry because the
verified quotation included the deadline. Two other claims had low
initial confidence, one had a shortened quotation with an omission, one
trigger check expected the later action in the first event and one
pair was rejected before the model ran.

**Change.** When the only objection concerns missing timing, a verified
quotation covering the whole rule can now be checked again. The reader
extracts the action following a single explicit duration, shows the
entire rule alongside it and requires a strong match with no remaining
gap. An incomplete quotation containing the duration cannot trigger
this check. Existing date and confidence requirements still apply.

**Method.** A separate agent wrote 20 fresh synthetic Korean scenarios
with explicit calendar-day rules, two dated events and one misleading
alternative per scenario. Two other agents independently labelled
shuffled pairs without the author's answers, one variant per reviewer.
They agreed with all 40 labels. No human reviewed the labels. The
baseline used the reader from `13de1c63`. Both readers used local Qwen
3.5 4B and were given the passage pairs directly. Only identical model
requests reused answers. This evaluates interpretation without retrieval.

**First blind run.** Both readers found 2 of 20 supported pairs and
accepted 1 of 20 misleading pairs. Both mistook agreement on inspection
costs for agreement on the inspection date.

**Further corrections and replays.** Removing a date from the middle of
a sentence could leave a particle suggesting the wrong actor. The action
check now handles that particle and preserves the grammar of sentences
ending in a date. In intermediate tests, correcting the wording exposed
two false matches involving different starting events. The reader now
checks the trigger separately when the action precedes or has a subject
before the date. It distinguishes price from date agreements and does
not infer receipt of notice merely from the return of an item.

The first set then yielded 4 of 20 supported pairs and no false matches.
Across 17 older runs (1,154 decisions, including repeated claims), the
final revision retained all 201 correct suggestions and added five with
no false matches. The previous 12-scenario set rose from 3 to 5 correct.
An intermediate version reached 7 there but the subsequent checks for
incorrect triggers withheld two of those gains.

**Final blind run.** A new author and two new reviewers followed the same
procedure for 12 scenarios. All 24 labels agreed. The baseline found 4
of 12 supported pairs. The frozen revision retained those four and added
one. Neither offered any of the 12 misleading pairs. Seven valid pairs
were missed. A difference of one match on synthetic passages gives
limited evidence of improvement on other records.

Repeat in the isolated model environment using fresh answers files.
Only the second set was unseen by the final revision.

    python tests/integration/qualify_combinations.py reader --folder tests/fixtures/matching-sets/blind-nineteen-dec28 --lang ko --split holdout --answers full-rule.jsonl
    python tests/integration/qualify_combinations.py reader --folder tests/fixtures/matching-sets/blind-nineteen-end-dec28 --lang ko --split holdout --answers full-rule-final.jsonl

## Korean uncertainty and incomplete quotations, 28 December 2026

On the previous 12-scenario set the reader missed seven valid pairs.
Two stopped before model selection, one had a positive but uncertain
initial reading, one attributed both excerpts to the opposite source
and three failed the action comparison. These counts describe that
particular set.

The reader can ask once for a separate assessment of the trigger and
completion if both passages were selected without a gap but the initial
confidence was below the required level. Very weak, negative and
contradictory decisions remain excluded. A retry must meet the original
confidence threshold and pass a strong reverse reading with verified
excerpts. When a strong assessment quotes the opposite sources or
omits text between verified fragments, the reader can request new
quotations. It never accepts the fragments themselves. The two retry
paths cannot be combined on one pair.

An intermediate replay incorrectly treated a reproduction as the
returned artwork. The reader now withholds a return suggestion if
the record names a replica or copy and neither the rule nor the
claim does.

A separate agent authored 20 fresh Korean scenarios, each with a
supported pair and a misleading substitution. Two other agents judged
shuffled pairs without the author's labels, one variant per reviewer.
All 40 labels agreed. No human reviewed the labels. The baseline
was `9f008902`. Both revisions used local Qwen 3.5 4B on the same
passage pairs with no retrieval. Only identical requests reused
cached responses. The revised code was frozen before scoring it.

**First blind run.** Both readers found the same 4 of 20 valid pairs
and offered none of the 20 misleading ones. Seven valid pairs were
excluded before selection. Among the other misses, the second assessment
of a late disposal remained below threshold. A fresh copy could still
repeat the wrong passage order.

**Further work.** A replay on older cases showed that an omission
could conceal the distinction between closing an exhibition and
dismantling it. For a skipped span the reader now checks the trigger
separately after the new excerpts pass. A teardown requirement cannot
be established by a record of closure alone.

**Second blind run.** A different author and two new reviewers used
the same procedure. All 24 labels agreed. Both readers found 3 of 12
valid pairs and offered 1 of 12 misleading pairs. Both treated starting
an inspection as completing it. There was no blind coverage gain on
either set. These are small synthetic evaluations.

After reviewing that error we added a check for an explicit conflict
between starting and completing the same activity, including when
the deadline wording was unclassified. Results after this change
are development replays.

**Final replay.** On the two fresh sets the final revision found 4
of 20 and 3 of 12 valid pairs, respectively, with no false matches.
Across 19 older runs with 1,218 decisions it retained all 215 correct
suggestions and added three, with no incorrect suggestions. Some
runs reuse claims. The earlier refund case (t2502) now passes after
a fresh copy. The shop-sign case (t1813) passes after reassessment.
The book return (t2511) still lacks a strong reverse reading. These
results cannot establish a coverage gain on unseen material.

Repeat with fresh answers files in the isolated local model environment.

    python tests/integration/qualify_combinations.py reader --folder tests/fixtures/matching-sets/blind-twenty-dec28 --lang ko --split holdout --answers uncertain.jsonl
    python tests/integration/qualify_combinations.py reader --folder tests/fixtures/matching-sets/blind-twenty-end-dec28 --lang ko --split holdout --answers uncertain-final.jsonl

## Korean event comparison, 28 December 2026

This is an offline experiment with the installed Qwen 3.5 4B. The app continues
to use its existing reader. No link is created by the experiment.

### Diagnostic examples and decision rule

Two agents independently reviewed disjoint, shuffled versions of 32 previously
used scenarios from blind-twenty and blind-twenty-end. Each saw only one
version of each scenario. All 64 judgments agreed with the original key.
The four locations in `diagnostic-ko-dec28.jsonl` are the required trigger,
required duty, recorded start and recorded action. Each triple gives the
zero-based passage index and Python string offsets [start, stop). Every
selected excerpt was unique within its passage. The conflict labels are
for audit only. Agent judgments have not been reviewed by a Korean expert.

The reader proposes event roles from an explicit rule and two dated sentences.
It takes verbatim excerpts from the supplied strings. For comparison it removes
the dates and masks common timing expressions in the claim. It separately
checks trigger against start, duty against performance and claim against
performance. A failed comparison prevents calculation. Only after these checks
does the existing calendar function determine whether the claimed timing
agrees. Contradiction here means incompatible timing given the selected events.
An uncertain reading does not establish the opposite of a claim.

The diagnostic scenarios and the 32 from blind-nineteen and blind-nineteen-end
are development data. On these 64 pairs, requiring all three Y minus N log
scores above 0 found 35 valid examples. Floors of 0.5, 1 and 1.5 found 26,
21 and 9. None accepted a misleading version. We froze the highest-coverage
setting before scoring new examples. These are operating thresholds, not
probabilities of correctness.

All 256 reviewed excerpts fell inside the corresponding automatic spans.
Replacing those spans with narrower reviewed excerpts, while retaining the
date parser, changed valid offers from 21/32 to 20/32. One was gained, two
were lost and neither run accepted a misleading example. This comparison
cannot isolate missed dates or layouts the parser cannot read.

### Independent comparison

Two other agents authored 32 new scenarios each. Two new reviewers each
saw one randomized version per scenario with document order shuffled.
We excluded one whole scenario before scoring because the blind checks
did not agree. The 63 retained scenarios each have one supported and one
misleading version. The reader saw both documents separately for each
decision. A solved pair requires accepting only the supported version.

| Reader | Valid found | Misleading accepted | Solved pairs | Precision |
|---|---:|---:|---:|---:|
| Existing at `66e54380` | 28/63 | 10/63 | 21/63 | 28/38 |
| Separate event comparisons | 44/63 | 1/63 | 43/63 | 44/45 |

Both found 25 valid matches. The experiment gained 19 and lost three.
The existing reader found 20 and eight valid matches across the two
author groups and accepted seven and three misleading examples respectively.
Median elapsed time per decision was 7.08 seconds for the existing reader
and 0.86 seconds for the experiment. These timings include contention for
the local model and the existing reader reused identical model calls.
They are not controlled speed measurements.

The two author groups cover sport, tourism, arts and education (25/32 valid,
one false) and transport, industry, business and environment (19/31 valid,
zero false) for the experimental reader. These groups confound author style
and domain. Coverage was 69.8% and precision 97.8%. Approximate 95% Wilson
intervals are 57.6–79.8% and 88.4–99.6% respectively, assuming independent
scenarios. Synthetic examples from two authors may be more similar than
that assumption allows.

The experiment rejected all ten false suggestions made by the existing
reader. Its one new false suggestion survived a change between artwork
and lighting.
Of 19 missed valid examples, eight lacked a recognised counting marker before
the duration, four failed the claim comparison, three stopped at the
incomplete-action filter, two failed the duty comparison and two had
unresolved timing. Keep this set for regression checks only. A new blind
comparison is needed after changes.

Search separately retrieved both required passages for 63/63 supported
claims with 200 unrelated synthetic documents, returning 119 candidate
groups. This does not measure final decisions across all retrieved groups,
scanned documents, or real cases.

### Repeating the checks

In the isolated local Python environment with the existing model, run
`python tests/integration/qualify_korean_events.py MODE` once for each
of `calibrate`, `automatic`, `reviewed`, `baseline` and `candidate`. The first
three use previously seen examples. The last two use the same fresh set.
The script writes decisions by synthetic ID to standard output and counts
to standard error. For search, run the following in a scratch test database
from the repository root.

    python tests/integration/qualify_combinations.py retrieval --folder tests/fixtures/matching-sets/blind-twenty-one-dec28 --lang ko --split holdout --background tests/fixtures/matching-sets/blind-five-ko-dec25

## Follow-up Korean deadline experiments, 28 December 2026

We compared the offline reader at `199c7c53` with revisions using the same
installed Qwen 3.5 4B. The production reader and human review workflow are
unchanged. Both versions require positive margins for all three semantic
questions. The new reader handles counting expressions that include the
trigger day and weekends together, cancellation as the trigger for a later
duty, date-final sentences and additional late-performance expressions.
It checks specific objects across the claim, rule and record, including
cases where the record describes completion with a noun plus a verb.

Each round used two new authors and two separate reviewers. Each author
supplied 36 synthetic Korean scenarios with one valid and one misleading
version. Reviewers each saw one version per scenario with shuffled documents,
without the author key or the paired alternative. We excluded entire pairs
on disagreement or ambiguity before scoring. These checks used agents,
not independent human experts. Every pair was supplied directly to the
readers. Identical model requests reused answers keyed by model, complete
messages and answer choices. A solved pair requires accepting only the valid
version.

### Development history

On round 21, the final revision retained all 44 original valid offers,
added 13 and removed the artwork versus lighting false suggestion.
On round 22 we retained 68/72 scenarios. The first blind comparison fell
from 32 to 28 valid matches with no false suggestions for either reader.
An overly strict noun check rejected paraphrases, including a record
that described completing a registration. We revised the check, separated
date wording from event descriptions and recognised more expressions of
late completion. The resulting replay found 56/68 valid matches, retaining
all 32 original matches, with no false suggestions. These two rounds are
development results. A separate search test on round 22 retrieved both
required documents for 68/68 supported claims in 95 candidate groups
with 200 unrelated records.

### Final independent check, round 23

All 72 new scenarios passed the blind review. We froze the revised reader
before scoring them. None of their claims duplicated a round 21 or 22 claim.

| Offline reader | Valid found | Misleading accepted | Pairs solved | Precision |
|---|---:|---:|---:|---:|
| Previous experiment at `199c7c53` | 38/72 | 1/72 | 37/72 | 38/39 |
| Revised experiment | 44/72 | 1/72 | 43/72 | 44/45 |

The revision gained six valid matches and lost none. The two author groups
improved from 24 to 25 and 14 to 19 valid matches out of 36 each. The same
wrong organisation passed in the second group for both readers. Neither
the earlier development results nor this small synthetic study establishes
accuracy on Korean case files. The revision missed 28 valid pairs. Fourteen
stopped at the trigger comparison, seven at the claim, four at timing,
two at the incomplete-action filter and one at the duty comparison.

A separate search run retrieved both documents for 72/72 supported claims
in 112 candidate groups among 200 unrelated documents. This is a retrieval
check only. It does not test decisions across competing groups.

To repeat the revised reader in the isolated local model environment, run
`python tests/integration/qualify_korean_events.py candidate --round 23`.
Rounds 21 and 22 are available for regression checks. The script's
`baseline` mode evaluates the production reader. The previous experiment
in this table used the frozen event reader from `199c7c53` with the same
round 23 inputs. All three sets have now been used.

## Organisation and trigger checks, 28 December 2026

The offline experiment now checks the organisation in the claim, the rule
and the performance record separately from the party supplying the starting
event. Korean rules can name the responsible party before the condition
or after the interval. An application for an approval cannot establish the
approval itself. The reader masks weekend wording when locating the start
of counting, preserving the original character positions.

A second trigger question is available only when the claim and duty checks
passed, the first trigger comparison failed, and the text identifies the
responsible party and a shared event. The check rejects conflicting stages
and requires a positive model answer before calculating the deadline.
The app's live reader is unchanged.

Each round used two new authors and two separate reviewers. Authors created
40 synthetic Korean scenarios each in rounds 24–25 and 36 each in round 26. Reviewers saw one shuffled variant per
scenario without the author key. The misleading versions deliberately
emphasise wrong organisations and wrong triggers. The files named
`mismatch.json` record each negative variant's reviewer category. No labels
were supplied to Qwen 3.5 4B. Identical model requests reused cached answers.
Agent review does not establish accuracy on real cases.

### First comparison and revisions

All 80 scenarios passed blind review in round 24. Both the previous offline
reader at `7b123732` and the first revision found the same 60 valid pairs.
False suggestions fell from 11 to four, all involving organisations.
The misses exposed names after an interval and names without familiar
suffixes. We also addressed completed approvals in passive sentences and
duration words inside organisation names. On replay, the final revision
found 66 valid matches and no misleading matches. Search separately found
both sources for 80/80 supported claims in 148 candidate groups among 200
unrelated documents.

Across earlier rounds 21–23 the revision kept all 157 valid matches,
gained ten and removed the records-office versus publicity-office error.
These rounds and the round 24 replay are development checks.

### Broader paraphrases

Round 25 retained 77/80 scenarios. Both readers found only 12 valid
matches. The previous reader made two false suggestions and the second
revision made one. Both stopped 37 valid examples at the object check,
all in the same author's group. Some sentences used awkward particles.
The check treated the action noun in expressions like “complete report
submission” as the item submitted. We changed it to recognise a matching
object in the recorded action and still require semantic confirmation.
We also added checks for possessive claims, omitted performers and names
that contain a duration word. The final revision found 45/77 valid matches
on replay without accepting a misleading pair. Retrieval found both sources
for 77/77 claims across 127 groups with 200 distractors. These replay
results cannot be treated as a fresh test of paraphrase handling.

### Final independent comparison

Round 26 retained all 72 new scenarios. Authors held the object and duty
wording consistent to isolate actor and trigger errors. This is a narrower
test than round 25. Both frozen readers saw the same 144 passage pairs.

| Offline reader | Valid found | Wrong organisation accepted | Wrong trigger accepted | Pairs solved |
|---|---:|---:|---:|---:|
| Previous at `7b123732` | 46/72 | 3/36 | 0/36 | 43/72 |
| Revised | 46/72 | 0/36 | 0/36 | 46/72 |

The same valid matches passed both readers, 22/36 and 24/36 in the two
author groups. Observed precision rose from 46/49 to 46/46. The revised
reader explicitly flagged all 36 wrong organisations. Both versions
rejected all 36 wrong triggers, so this test does not demonstrate better
trigger coverage. The revised reader missed 26 valid examples, including
21 at claim comparison, three at incomplete-action screening and two at
duty comparison. Zero observed false offers does not guarantee future
precision or establish performance on broader paraphrases.

To repeat the revised offline comparison in the isolated model environment,
run `python tests/integration/qualify_korean_events.py candidate --round 26`.
Rounds 24 and 25 use the same command with the corresponding round number.
The previous reader in the table used the event module from `7b123732`
with these same fixtures. The script's baseline mode remains the live
reader. Each set has now been used.

Search independently retrieved both required documents for all 72
supported scenarios in 144 candidate groups with 200 unrelated documents.
The reported reader scores use the supplied pair, not the full search output.

## Korean semantic claim checks, 28 December 2026

The offline event reader now removes complete Korean date particles before
comparing a claim. It can reuse an explicit topic from the first dated
sentence for a short continuation without its own subject. The organisation
must agree with the claim and the rule. The source text and citation offsets
stay unchanged. A separate model question can recheck an uncertain action
when the trigger and duty passed and the two descriptions share an actor
and object. The calendar still runs after the semantic checks. The reader
also checks for unsupported recipients, quantities, versions, methods and
words added to an otherwise matching action.

These are synthetic tests of the offline reader, not the live app. The
comparison uses the event module from `83fecf2f` and the same installed
Qwen 3.5 4B. Identical prompts reuse locally cached responses. Authors and
reviewers were separate agents. For each batch, two reviewers received
shuffled documents and one version each, without the answer key. The two
versions had to agree with the author key, with neither marked ambiguous.
All scenarios passed that check. No human expert reviewed the labels.

### Development and first blind comparison

In round 26 the 21 valid examples that stopped at claim comparison all
used a second sentence starting with a date followed by 에는. The previous
date removal left 는 in the input and the organisation was implicit.
The revision found 69/72 valid matches there, up from 46. Across rounds
21–26 it retained all 324 valid matches, added 34 and accepted none of
the 432 misleading examples. These examples were used for development.

The first blind comparison used two authors for round 27 and a third
for round 28. In round 27, swapping a passage, valid matches fell from
36 to 32 of 80 with no false suggestions. A separate search test found
both sources for all 80 supported cases in 153 groups with 200 additional
documents. In round 28 the two documents stayed fixed while the claim
changed. Valid matches rose from 31 to 33 of 40 but false suggestions
rose from 14 to 15. This exposed unsupported details that were easy to
miss even when the rest of the claim was copied accurately.

After changes to qualification checks, wording and counting conventions,
the replay found 60/80 and 33/40 with zero false suggestions. Neither
replay measures performance on unseen examples.

### Final blind comparison

Two new authors each created 20 passage swaps and 20 claim swaps.
Two new reviewers labelled shuffled versions. We froze the revision before
scoring. Neither reader saw labels or the paired alternative. The previous
reader and the revision received exactly the same examples.

| Test | Previous valid | Revised valid | Previous false | Revised false |
|---|---:|---:|---:|---:|
| Round 29, passage changed | 18/40 | 19/40 | 0/40 | 0/40 |
| Round 30, claim changed | 26/40 | 27/40 | 7/40 | 3/40 |
| Total | 44/80 | 46/80 | 7/80 | 3/80 |

The revised reader retained every correct offer. It solved both variants
in 43/80 scenarios compared with 37/80 previously. Observed precision
rose from 44/51 (86.3%) to 46/49 (93.9%). The remaining three false
suggestions involved adding interest, introducing a modification and
substituting video for photographs. Of 34 valid cases missed, 15 stopped
at extraction, 10 at claim comparison, six at organisation checks, two
at timing and one at trigger comparison. The limited synthetic sample
does not establish real-world accuracy or a reliable increase in coverage.

Run `python tests/integration/qualify_korean_events.py candidate --round 29`
and repeat with `--round 30` in the isolated local model environment.
Rounds 27 and 28 are also available. In rounds 28 and 30 each
`claims_ko.jsonl` row holds two unchanged sources and two claims. The
`near` field is the unsupported claim. The script's baseline mode still
selects the live reader. For this comparison the previous offline reader
was the event module from `83fecf2f`. Replaying all ten sets through the
qualification script with the saved model responses reproduced the
revised decisions. Use fresh scenarios for further independent comparisons.

## Korean dated logs and added details, December 28

This offline comparison uses local Qwen 3.5 4B with both passages supplied.
The previous reader is the event and claim code from `91ff4225`. The
revision keeps source offsets for compact logs and allows a later action
to appear first when an explicit earlier event name matches the rule.
It checks additional details against the recorded action. Neither reader
creates evidence links. Retrieval is separate. On round 31 the retrieval
check found 33/37 pairs among 200 extra documents.

Separate agents authored synthetic pairs and reviewed shuffled individual
variants. Each reviewer saw one variant per pair without its expected label,
with the other reviewer assessing the opposite variant. We excluded the
whole pair on disagreement with the author or ambiguity. Three of the
first 80 pairs were excluded. Odd rounds change a passage and even rounds
change the claim. Both readers receive the same inputs. Identical model
requests reuse saved scores keyed by model, messages and answer choices.

### Development results

| Rounds | Valid found previously | Valid found on replay | False previously | False on replay |
|---|---:|---:|---:|---:|
| 21–30 | 497/632 | 510/632 | 3 | 0 |
| 31–32 | 4/77 | 25/77 | 0 | 0 |
| 33–34 | 3/32 | 26/32 | 0 | 0 |

The previous scores and log layouts in rounds 31–32 informed development.
An intermediate reader made seven false suggestions there, including an
unsupported amount and a restricted deadline. After tightening checks the
next version found zero valid claims in rounds 33–34. It lost context from
organisation headings and rule introductions. We revised those checks and
replayed all 14 rounds. The final replay retained every previously correct
suggestion. None of these replays measures performance on unseen examples.

### Independent comparison after freezing the reader

A new author prepared 32 pairs and two new reviewers labelled them blind.
All 32 pairs passed review. No examples or scores from this set were used
to revise the evaluated code.

| Round | Previous valid | Revised valid | Previous false | Revised false |
|---|---:|---:|---:|---:|
| 35, passage changed | 3/16 | 5/16 | 0/16 | 0/16 |
| 36, claim changed | 2/16 | 4/16 | 0/16 | 0/16 |
| Combined | 5/32 | 9/32 | 0/32 | 0/32 |

All five previously correct suggestions were retained. Observed coverage
rose from 15.6% to 28.1%. Nine correct offers are too few to establish
reliable precision. Of 23 missed valid cases, 16 stopped at extraction,
including alternative rule introductions in reverse-order reports and
middle-dot separators. Three stopped at additional details, two at claim
comparison, one at completion and one at object comparison.

Use `python tests/integration/qualify_korean_events.py candidate --round 35`
and repeat with `--round 36` in the isolated model environment. Rounds
31–34 are available for development. Replaying the saved responses through
the qualification script reproduced the revised decisions for rounds 21–36.
These scenarios are now known and should not be used as a fresh test.

## Korean rule introductions and event boundaries, December 28

The offline reader now recognises more policy introductions when the
completed action appears before a named, dated trigger. It retains the
original attribution in the source and the model question. A middle dot
or arrow can separate dated entries without splitting compound nouns.
Two date-final entries can use a comma. A standalone affirmative weekend
counting note stays in the calendar calculation and outside the duty
quotation. A date alone cannot supply an event.

On the 773 development pairs from rounds 21–36, extraction misses fell
from 53 to 19. Correct suggestions rose from 570 to 587 with none lost
and zero false suggestions for either reader. All 16 extraction misses in
rounds 35–36 reached verification and eight became correct suggestions.
These are replay results.

### Independent rounds 37 and 38

Two agents wrote 24 new synthetic scenarios each, including reverse-order
dates, compact logs and ordinary prose. Four scenarios used a vertical
bar, converted to its full-width equivalent before review to avoid the
fixture delimiter. Two other agents independently labelled shuffled
variants without the authors' answers. Each saw one variant of each pair,
with the other seeing the opposite variant. All 48 pairs passed review.

We froze the revision before scoring both readers with local Qwen 3.5 4B.
The previous event reader came from `2a63df3f`. Both received the supplied
passages for each example. The comparison excludes retrieval and live
cases. Identical model requests reuse responses keyed by model, messages
and answer choices.

| Test | Previous valid | Revised valid | Previous false | Revised false |
|---|---:|---:|---:|---:|
| 37, passage changed | 4/24 | 9/24 | 0/24 | 0/24 |
| 38, claim changed | 5/24 | 8/24 | 0/24 | 0/24 |
| Combined | 9/48 | 17/48 | 0/48 | 0/48 |

Extraction succeeded on 26/48 valid examples, up from 16/48. All nine
previously correct suggestions were retained. Coverage rose from 18.8%
to 35.4%. Zero observed false suggestions does not establish precision
on real evidence. Of 31 missed valid cases, 22 stopped at extraction,
four at organisation checks, three at trigger verification and two
at additional detail checks. Extraction gaps include separate introductory
sentences, date labels such as 일자는 and verb phrases ending in 한 일은.

Run `python tests/integration/qualify_korean_events.py candidate --round 37`
and repeat with `--round 38` in the isolated local model environment.
Replaying saved responses through the qualification script reproduced
the revised decisions for rounds 21–38. Use new pairs for future blind tests.
