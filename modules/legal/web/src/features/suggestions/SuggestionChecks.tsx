import { useQuery } from "@tanstack/react-query";
import { Button } from "antd";
import { useState, type ReactNode } from "react";
import { api, ApiError } from "@caseorg/api-client/api";
import { InfoCircleOutlined, WarningOutlined } from "@caseorg/ui/icons";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { LEVEL_WORDS, nothingWords, numbersWords, shownChecks, type SuggestionCheck, type SuggestionChecksResponse } from "./checkWords";
import { withAiUnsure } from "./adviceWords";
import "./suggestionChecks.css";

/**
 * "What might be wrong": what the app noticed about a waiting suggestion, above its buttons. Fixed sentences from the
 * case's records and the file's words, worked out each time a panel opens; not AI, so without the AI mark. It never
 * turns a button off, and the buttons work while it is still reading.
 */
export function SuggestionChecks({ code, id, revision = 0, byAi = true, quiet = false, folding = false, aiUnsure = false }: {
  code: string;
  /** The suggestion's key in the Inbox list ("proposal:12"). */
  id: string;
  /** Goes up when the suggestion is edited, so that it is checked again. */
  revision?: number;
  byAi?: boolean;
  /** Show nothing unless there is something to point out. */
  quiet?: boolean;
  /** In a panel whose parts fold. */
  folding?: boolean;
  /** The AI on this computer read the words of this evidence link and could not tell. */
  aiUnsure?: boolean;
}) {
  const checks = useQuery({
    queryKey: ["suggestion-checks", code, id, revision],
    meta: { dependsOnEvidenceAccess: true },
    queryFn: ({ signal }) => api<SuggestionChecksResponse>(
      `proceedings/${encodeURIComponent(code)}/inbox/suggestions/checks?key=${encodeURIComponent(id)}`, { signal, cache: "no-store" }),
    staleTime: 0,
    refetchOnMount: "always",
    retry: false,
  });
  const found = withAiUnsure(checks.data?.found ?? [], aiUnsure);
  // Decided meanwhile, or a source is not available here: the panel says that itself.
  if (checks.error instanceof ApiError && checks.error.status === 404) return null;
  if (quiet && !found.length) return null;
  const count = checks.isSuccess && found.length ? found.length : undefined;
  const body = checks.isError ? (
    <p role="status">
      Could not check this one. <Button type="link" size="small" className="sgc-button" onClick={() => void checks.refetch()}>Try again</Button>
    </p>
  ) : checks.isPending ? (
    <p className="sgc-quiet" role="status">Checking…</p>
  ) : found.length ? (
    <>
      <Found found={found} />
      {numbersWords(checks.data.skipped) && <p className="sgc-quiet">{numbersWords(checks.data.skipped).replace("It", "The app")}</p>}
    </>
  ) : (
    nothingWords(checks.data.compared, byAi, checks.data.skipped).map((line) => <p key={line} className="sgc-quiet">{line}</p>)
  );
  return folding
    ? <PanelSection title="What might be wrong" count={count}><div className="sgc">{body}</div></PanelSection>
    : <Part count={count}>{body}</Part>;
}

function Part({ count, children }: { count?: number; children: ReactNode }) {
  return (
    <section className="aqd-part sgc">
      <h3 className="aqd-h">What might be wrong{count !== undefined && <span className="sgc-count num"> {count}</span>}</h3>
      {children}
    </section>
  );
}

function Found({ found }: { found: SuggestionCheck[] }) {
  const [all, setAll] = useState(false);
  const { shown, more } = shownChecks(found, all);
  return (
    <>
      <ul className="sgc-list">
        {shown.map((c) => <li key={c.code + c.text}><CheckLine level={c.level} short={c.short} text={c.text} /></li>)}
      </ul>
      {more > 0 && <Button type="link" size="small" className="sgc-button" onClick={() => setAll(true)}>Show {more} more</Button>}
    </>
  );
}

/** One thing to check: its mark, the word for it, and its two sentences. */
function CheckLine({ level, short, text }: Omit<SuggestionCheck, "code">) {
  return (
    <span className={`sgc-line sgc-line--${level}`}>
      {level === "warning" ? <WarningOutlined aria-hidden /> : <InfoCircleOutlined aria-hidden />}
      <span><span className="sr-only">{LEVEL_WORDS[level]}: </span><strong>{short}</strong> {text}</span>
    </span>
  );
}
