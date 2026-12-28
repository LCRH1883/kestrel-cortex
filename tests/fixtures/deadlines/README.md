# Made-up Korean mail and letters for "Find deadlines"

Used by `tests/integration/qualify_deadlines.py`. Every name, place, number and date is made up. One message per file,
with its attachments.

## Limits, fixed on 2026-12-26 before the code was written

| What | Limit |
|---|---|
| Words that are not in the message word for word | none |
| A wrong date (the sentence gives another day, or the app counted it wrongly) | none |
| A wrong time. Left empty is allowed and counted apart | none |
| Suggestions that are a court date or something to do by a date | at least 85 in 100 |
| Court dates and deadlines that are suggested | at least 80 in 100 |
| Messages without a court date or deadline that get a suggestion | at most 1 in 10 |

A result counts only with at least 60 dates to find and 30 messages that have none. Korean is switched on only after a
set by somebody who has not seen the code passes, run once.

## The file

    sent 2031-03-04
    message
    (the text of the email, as it stands)
    attachment
    (the text of an attached letter, as it stands)
    expect
    2031-04-02 | 14:00 | 변론기일
    2031-03-18 | - | 발송일로부터 14일

`expect` has a line for each date to find: the day; the time (`-` when none is written, `?` when the hour can be read two
ways, such as "2시" without 오전 or 오후); and a few words copied from the sentence that gives it.

## What is a date to find

- A hearing or other court date, or a day by which somebody must do something in the matter: file, send, pay, answer,
  hand over, appear. Also when the day has passed, as long as the sentence announces it or asks for it.
- The day is written in full (year, month, day), or it is counted in days or weeks from a day written in full in the same
  sentence, or from the sending of this very message ("이 메일 발송일로부터 7일 이내", "오늘부터 2주 이내"). The day after is
  day 1: 14 days from 4 March is 18 March.
- The same day for the same thing, said twice, is one line. One sentence with two such days is two lines.

- Settled while the first blind set was written, before anything was run on it: a session outside a court (mediation,
  arbitration, a tribunal, an interview, a disciplinary hearing, a site inspection) is one to find, because somebody must
  appear; a seminar or social event is not. A written promise to pay or file by a day is one to find. A deadline inside a
  quoted earlier message is one to find. Of a time range the first time is given. A clock time such as 10:20 is read on the
  24-hour clock. "Today" is the day of `sent`. A counted day that falls on a weekend is not moved.

## What is not

- A day without a year ("3월 12일까지"), and a day counted from something the sentence does not give a full date for
  ("송달받은 날부터 14일 이내"), or counted in months, working days, or backwards from an event.
- What has happened: a hearing that was held, a paper that was filed, a letter's own date, the header of a quoted message.
- A date that was cancelled or replaced. The new date, when it is written, is one to find.
- Dates of ordinary life: a delivery, a holiday, an invoice period, opening hours, a contract's term.

| Set | Written by | Result | What followed |
|---|---|---|---|
| `practice-ko`, 36 messages | the author of the code | 26 Dec 2026, `qwen3.5:4b-q4_K_M`: 34 suggested, 34 right; 34 of 34 found | It says little: the author wrote both. The first rules, tried on the next set, found only 64 of 106. |
| `practice-ko-2`, 90 messages | an AI writer that had not seen the code | 26 Dec 2026, last run before the blind set: 104 suggested, 101 right; 101 of 106 found; no wrong date or time; 2 of the 31 messages with nothing to find got a suggestion | The rules were changed with this set in view, so it is no proof. They now rule out only what is certain and leave the rest to the AI. |
| `blind-ko`, 100 messages | an AI writer that had not seen the code or the other sets; a second one labelled the messages again and agreed on all 104 dates | 26 Dec 2026, run once, `qwen3.5:4b-q4_K_M` in a local Ollama: 92 suggested, 91 right (99%); 91 of 104 found (87%); no wrong date, time or word; 1 of the 38 messages with nothing to find got a suggestion | **Passed: switched on (`deadline_reading.KOREAN`), the rules not changed afterwards.** The one wrong suggestion was a hearing that "will not be held". The set has been used: another change needs a new one. |

SHA-1 of the rules as measured: `deadline_words_ko.py` `5d83991585d0c49bcbd2089a9a95e72e3f201d47`, `deadline_dates_ko.py` `4eab6d8635310d9bda3076153d3abb26a5d48119`.
What the set does not test: "tomorrow", "next Friday", midnight, and a hosted AI service.
