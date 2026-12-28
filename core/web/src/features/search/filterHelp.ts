/** The filters a person can type in search (search.operators on the server), in plain words. */
export interface FilterHelp {
  example: string;
  meaning: string;
}

export const FILTER_HELP: FilterHelp[] = [
  { example: 'person:"Example Company"', meaning: "What a person or organisation took part in. A short name or alias works too." },
  { example: "date:2025-03", meaning: "That day, month or year. For a range: date:2025-03..2025-05" },
  { example: "after:2025-03-01 before:2025-03-31", meaning: "From one date to another. Both dates are included." },
  { example: "date:statement after:2025-03", meaning: "By when an account was given. date:occurrence goes by when the event happened." },
  { example: "claim:A1", meaning: "An allegation and what is linked to it." },
  { example: "element:causation", meaning: "What is linked to an element of an allegation. Any words of its name work." },
  { example: "claim:A1 relation:contradicts", meaning: "What is recorded as contradicting A1. Also supports, context, precedes, causes and others." },
  { example: "pattern:PAT-1", meaning: "A pattern's instances and counterexamples." },
  { example: "incident:INC-1", meaning: "An incident and its events." },
  { example: "event:12", meaning: "One event, by its number." },
  { example: "has:gap", meaning: "Where something is still missing. Add element: for the gaps of one element." },
  { example: "has:shared-source", meaning: "Evidence recorded as coming from the same source as other evidence. Suggestions nobody accepted are left out." },
  { example: "review:proposed", meaning: "Still to be reviewed. review:reviewed for what is done." },
  { example: 'binder:"Trial binder" page:143', meaning: "What is on that page of a paper binder. Without page:, everything in the binder." },
  { example: "kind:event", meaning: "Only one kind of result." },
];
