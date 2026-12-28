// The choices in "Add document to register", and what choosing a document type fills in.

export const DOCUMENT_CLASSES = [
  { value: "pleadings", label: "1. Pleadings and originating documents" },
  { value: "applications", label: "2. Applications and hearing arrangements" },
  { value: "evidence", label: "3. Evidence and discovery" },
  { value: "management", label: "4. Case management, service and registry" },
  { value: "argument", label: "5. Written argument and legal authorities" },
  { value: "records", label: "6. Trial and hearing records" },
  { value: "decisions", label: "7. Decisions, orders and directions" },
  { value: "resolution", label: "8. Resolution, costs and post-judgment" },
];

export const DATE_KINDS = [
  { value: "filed", label: "Filed" },
  { value: "served", label: "Served" },
  { value: "sworn", label: "Sworn / affirmed" },
  { value: "received", label: "Received (correspondence / delivery)" },
  { value: "issued", label: "Issued" },
  { value: "pronounced", label: "Pronounced" },
  { value: "entered", label: "Entered" },
  { value: "dated", label: "Dated" },
];

export const VERSION_STATUSES = [
  { value: "active", label: "Current" },
  { value: "draft", label: "Draft" },
  { value: "proposed", label: "Proposed" },
  { value: "returned", label: "Returned by registry" },
  { value: "superseded", label: "Superseded" },
  { value: "historical", label: "Historical" },
  { value: "withdrawn", label: "Withdrawn" },
];

export const BRANCHES = [
  { value: "main", label: "Main action" },
  { value: "counterclaim", label: "Counterclaim" },
  { value: "third_party", label: "Third-party claim" },
  { value: "petition", label: "Petition" },
  { value: "application", label: "Application" },
  { value: "appeal", label: "Appeal / review" },
  { value: "other", label: "Other" },
];

/** Which pleadings each response type answers, for preselecting "Related document". */
export const ANSWERS: Record<string, string[]> = {
  response_civil_claim: ["nocc"],
  response_counterclaim: ["counterclaim"],
  response_third_party: ["third_party_notice"],
  reply_pleading: ["response_civil_claim", "response_counterclaim", "response_third_party"],
  response_petition: ["petition"],
  application_response: ["notice_of_application"],
};

/** The branch each of these can only belong to; picking the type fills it in (still changeable). */
export const BRANCH_OF: Record<string, string> = {
  counterclaim: "counterclaim", response_counterclaim: "counterclaim",
  third_party_notice: "third_party", response_third_party: "third_party",
  petition: "petition", response_petition: "petition",
};
