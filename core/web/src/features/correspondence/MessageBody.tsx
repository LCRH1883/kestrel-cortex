import { useQuery } from "@tanstack/react-query";
import { Button } from "antd";
import { Fragment, useState } from "react";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { binderLocationUrl, correspondenceUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { Prop } from "@caseorg/ui/shell/parts";
import type { BinderLocationSummary, FamilyView, TextBlock } from "./types";

/** The message as plain text; quoted earlier mail can be folded away. */
export function BodyText({ blocks }: { blocks: TextBlock[] }) {
  const [showQuotes, setShowQuotes] = useState(true);
  const body = blocks.filter((b) => b.segment !== "header");
  if (body.length === 0) return <p className="corr-none-inline">No body text.</p>;
  const hasQuote = body.some((b) => b.segment === "quote");
  return (
    <div className="corr-body-text">
      {hasQuote && (
        <Button size="small" type="link" className="corr-quote-toggle" onClick={() => setShowQuotes((s) => !s)}>
          {showQuotes ? "Hide quoted text" : "Show quoted text"}
        </Button>
      )}
      {body.map((b) =>
        b.segment === "quote" && !showQuotes ? (
          <div key={b.id} className="corr-note">
            … quoted text hidden ({b.text.length} characters)
          </div>
        ) : (
          <div key={b.id} data-block={b.id} data-segment={b.segment} className="corr-block">
            {b.text}
          </div>
        ),
      )}
    </div>
  );
}

/** Binder places grouped by tab ("Brief Ed 2 Vol 1 Tab 3, leaves 12–14 · …"), each a link to its first leaf. */
export function BinderLocations({ code, locs }: { code: string; locs: BinderLocationSummary[] }) {
  const byTab = new Map<string, BinderLocationSummary[]>();
  for (const l of locs) {
    const k = `${l.binder} Ed ${l.edition} Vol ${l.volume}${l.tab ? ` Tab ${l.tab}` : ""}`;
    const arr = byTab.get(k) ?? [];
    arr.push(l);
    byTab.set(k, arr);
  }
  return (
    <>
      {Array.from(byTab.entries()).map(([k, group], i) => {
        group.sort((a, b) => a.leaf - b.leaf);
        const first = group[0];
        const last = group[group.length - 1];
        const span = group.length === 1 ? `leaf ${first.leaf}` : `leaves ${first.leaf}–${last.leaf}`;
        return (
          <Fragment key={k}>
            {i > 0 && " · "}
            <RefLink
              to={binderLocationUrl(code, { edition: first.edition, volume: first.volume, tab: first.tab, leaf: first.leaf })}
              title="Open this place in the binder desk"
            >
              {`${k}, ${span}`}
            </RefLink>
          </Fragment>
        );
      })}
    </>
  );
}

/** What the message was attached to or extracted from. */
export function FamilyParents({ code, label }: { code: string; label: string }) {
  const family = useQuery({
    queryKey: ["correspondence", code, label, "family"],
    queryFn: () => api<FamilyView>(`proceedings/${code}/correspondence/${label}/family`),
  });
  const parents = family.data?.parents ?? [];
  if (!parents.length) return null;
  return (
    <Prop label="Came from">
      {parents.map((p) => {
        const archive = p.role === "archive_member";
        return (
          <div key={`${p.label}-${p.locator}`}>
            {archive ? "Mail archive" : "Attached to"}{" "}
            <RefLink to={archive ? evidenceUrl(code, p.label) : correspondenceUrl(code, p.label)} title={p.title}>{p.label}</RefLink>{" "}
            <span className="corr-note">{p.locator}</span>
          </div>
        );
      })}
    </Prop>
  );
}
