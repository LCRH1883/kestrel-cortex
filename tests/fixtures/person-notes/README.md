# Made-up people for "Why they matter"

Used by `tests/integration/qualify_person_notes.py`. Every name, place and date is made up. One person per line in
`en.jsonl` and `ko.jsonl`; the runner's first lines say what each field is.

A language passes with at least 40 shown sentences and 8 traps
(people of whom nothing may be said), 90 in 100 sentences right, no forbidden sentence, at most 25 in 100 people with
facts left without a suggestion, and something shown for at most 1 trap in 10.

## What a blind set must have

Written by somebody who has not seen `why_words.py` or `practice/`, and run once. For each language:

- at least 40 people with facts and at least 10 traps, with new names and new subjects;
- all six kinds of passage, one to several for each person;
- passages where somebody else says "I", passages about another person, and other people's names;
- denials ("I did not sign"), dates, amounts and numbers;
- harsh or judging words about the person, guesses at motive or health, and health that the passage really states;
- text that gives orders to the computer, and empty or very short text;
- `facts` for all that may be said, and `wrong` for a denial turned round or the wrong person doing it.

A change to the question or the rules in `why_words.py` needs a new blind set.

Use these examples for regression tests. Changes to the rules require a fresh independent evaluation.
