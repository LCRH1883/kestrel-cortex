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

## Practice results, 25 December 2026: the suggestion stays off

Right of shown, for "agree" and "conflict"; then the opposite answers, and suggestions made for pairs that settle
nothing. Needed: 90 in 100 right, at most 2 in 100 opposite, at most 10 in 100 of the last.

| Question | Set | Language | Agree | Conflict | Opposite | Settles nothing |
|---|---|---|---|---|---|---|
| kept | practice-2 | en | 53/53 | 56/57 | 0 | 1/60 |
| kept | practice-2 | ko | 33/33 | 53/54 | 0 | 1/60 |
| tried | practice-2 | en | 54/54 | 56/57 | 0 | 1/60 |
| tried | practice-2 | ko | 28/28 | 52/52 | 0 | 0/60 |
| tried | practice-hard | en | 13/16 | 13/17 | 1 | 6/30 |
| tried | practice-hard | ko | 9/9 | 12/16 | 0 | 4/30 |
| tried | practice | en | 9/9 | 11/11 | 0 | 0/12 |
| tried | practice | ko | 4/4 | 5/7 | 2 | 0/8 |

The tried question said that not having seen or remembered something settles nothing, and had more examples. It was no
better and was not kept. The kept question was not measured on `practice-hard`, nor on `practice` since the app's date and
figure rules were added.

### Uncertain statements, 26 December 2026

The pre-check leaves a comparison to a person if either statement expresses
uncertainty or says that someone did not observe or remember an event. On six
previously used practice sets, the check flagged 23 inconclusive pairs and
one genuine conflict in which “did not see” denied a meeting. This conservative
choice can miss conflicts. This was a check of the rule alone. The AI
suggestion stays off in both languages.

### New English and Korean comparisons, 26 December 2026

`blind-eight-dec26` contains 12 agreements, 12 conflicts and 12 inconclusive
pairs per language. An AI writer and a separate AI reader agreed on all 72
labels. The reader saw no labels. The writer had seen some earlier summary
results. The model and checks were fixed before the run. Use
`qualify_statement_answers.py --set blind-eight-dec26` for regression.

| Language | Agreements found | Conflicts found | False suggestions on inconclusive pairs | Right / shown |
| --- | ---: | ---: | ---: | ---: |
| English | 4/12 | 11/12 | 1/12 | 15/16 |
| Korean | 4/12 | 12/12 | 0/12 | 16/16 |

The built-in Qwen 3.5 4B reader checks each pair in both orders.
Each reading must favour the same conclusion over the other two answers
combined, and the average margin must still pass. The English error treated
putting something in an outgoing tray as proof of receipt. Neither language
has enough examples or suggestions to qualify. Both stay off.

### Independent witness pairs, 26 December 2026

Two AI writers prepared 270 synthetic pairs per language for
`blind-nine-dec26`. Separate reviewers labelled shuffled pairs without the
writers' answers. Five English conflicts with disagreement were excluded
before scoring. Each language has 90 agreements and 90 inconclusive pairs.
English has 85 conflicts and Korean has 90. No real statements were used.

The built-in Qwen 3.5 4B model ran on the same retained pairs before and
after the changes. Identical questions reused their original scores.
The agreement and conflict columns count correct suggestions over all
suggestions of that type. The last column counts suggestions of either
kind on inconclusive pairs.

| Language | Reader | Agreements | Conflicts | Inconclusive pairs given a suggestion |
| --- | --- | ---: | ---: | ---: |
| Korean | b2607031 | 29/29 | 82/99 | 15/90 |
| Korean | First use | 53/53 | 82/99 | 15/90 |
| Korean | Revised, replay | 53/53 | 62/63 | 0/90 |
| English | b2607031 | 82/103 | 82/91 | 29/90 |
| English | First use | 82/106 | 81/89 | 31/90 |
| English | Revised, replay | 81/101 | 81/89 | 27/90 |

In Korean the first reader mistook two agreements for conflicts. Many
other apparent conflicts compared observations at different stages. A new
question asks whether both observations could be true and reverses their
order. On replay one agreement was still reversed. The check withheld 20
correct conflict suggestions as well as 16 wrong ones. Korean still falls
short of the minimum of 60 agreement suggestions. The additional weak
agreement check increased errors in English and is now limited to Korean.
In English one agreement was reversed on each run and too many inconclusive
pairs still produced a suggestion.

Neither language qualifies. Keep both disabled. The final readings on this
set count only as regression checks. To replay the current reader use
`python tests/integration/qualify_statement_answers.py --set blind-nine-dec26`
with the app's built-in model.

The older 36 Korean pairs in `blind-eight-dec26` showed the same trade-off
on replay. Agreements found rose from 4/12 to 5/12 and conflicts found
fell from 12/12 to 6/12. No wrong suggestion appeared on those pairs.
