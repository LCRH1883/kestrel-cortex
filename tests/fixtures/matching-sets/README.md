# Matching sets

Made-up examples for measuring evidence matching and the chronology on ordinary wording. No real case, person or
document is in them. They are plain text so that anyone can check or correct a line; each file explains its own format.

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

## Layout sets

Each document starts with `= id format kind`, where the format is `docx` or `pdf`. `@` gives the day of the document. A line
that starts with `|` is a table row and every other line is a paragraph. `>` names one event: its day and some words that stand
in the document exactly once. Documents without a `>` line must give no suggestion. An offer is right when its day is right and
its quote holds those words. `asks` counts dates with two readings, such as 03/04/2025, that the app left open and asked about.

Run the layout checks with `tests/integration/qualify_layouts.py`. The labels include AI-generated examples
and may contain mistakes. Use previously evaluated sets for regression testing only.
