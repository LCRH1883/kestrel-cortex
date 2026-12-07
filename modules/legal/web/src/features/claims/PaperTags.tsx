import { PaperLine } from "./ui";

/** Where the cited page sits in this proceeding's printed binders (or that it has no placement). */
export function PaperTags({ code, paper }: { code: string; paper?: Parameters<typeof PaperLine>[0]["paper"] }) {
  return <PaperLine code={code} paper={paper} />;
}
