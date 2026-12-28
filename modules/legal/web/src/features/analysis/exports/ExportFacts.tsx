import { formatDate } from "@caseorg/ui/time/zoneTime";
import { useQuery } from "@tanstack/react-query";
import { Button } from "antd";
import { useState, type ReactNode } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import { CheckList } from "@caseorg/ui/shell/CheckList";
import type { CheckItem } from "@caseorg/ui/shell/checkItems";
import { exApi, exKeys } from "./api";
import {
  includedLine, leftOutLine, leftOutText, noPlaceLine, noPlaceText, sourcesLine, toCheckLine, toCheckText,
} from "./checkWords";
import type { CheckedPassage, ExportCheckResult, ExportRequest } from "./types";
import { OPENS_NEW } from "@caseorg/core-web/features/settings/newWindow";

const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/; // an event with a plain day carries it as stored

/** Step 3: what this copy would hold and leave out, asked of the server now. Information only: Create never waits for it. */
export function ExportFacts({ code, body }: { code: string; body: ExportRequest }) {
  const check = useQuery({
    queryKey: exKeys.check(code, body),
    meta: { dependsOnEvidenceAccess: true },
    queryFn: ({ signal }) => exApi.check(code, body, signal),
    gcTime: 0,
    staleTime: 0,
    retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 1,
  });
  if (check.isPending) return <p className="ex-facts-note" role="status">Checking what will be included…</p>;
  if (check.isError) {
    return (
      <p className="ex-facts-note" role="status">
        Couldn’t check what will be included or left out. You can still create the copy.{" "}
        <Button type="link" size="small" onClick={() => check.refetch()}>Try again</Button>
      </p>
    );
  }
  return <Facts code={code} body={body} found={check.data} />;
}

function Facts({ code, body, found }: { code: string; body: ExportRequest; found: ExportCheckResult }) {
  const [open, setOpen] = useState<string | null>(null);
  const seeThem = (key: string, name: string, rows: ReactNode[]): Pick<CheckItem, "link" | "details"> => ({
    link: { label: open === key ? "Hide" : "See them", open: open === key, onClick: () => setOpen(open === key ? null : key) },
    details: <ul className="ex-facts-list" aria-label={name} tabIndex={0}>{rows}</ul>,
  });
  const passages = (rows: CheckedPassage[]) => rows.map((r) => (
    <li key={r.anchor}>
      <RefLink newTab to={readerUrl(code, r.label, r.version, r.page, { anchor: r.anchor })} title={OPENS_NEW}>
        <span className="id">{r.label}</span>{r.where && ` ${r.where}`}
      </RefLink>{" "}
      {r.title}
    </li>
  ));

  const look: CheckItem[] = [];
  const { included, left_out: leftOut, no_paper_place: noPlace, to_check: toCheck } = found;
  if (included.count === 0) look.push({ key: "none", state: "look", title: includedLine(included), text: sourcesLine(included.sources) });
  if (leftOut > 0) {
    const more = leftOut - found.left_out_rows.length;
    look.push({
      key: "left", state: "look", title: leftOutLine(leftOut), text: leftOutText(leftOut, body.audience),
      ...seeThem("left", "Left out", [
        ...found.left_out_rows.map((r, i) => (
          <li key={i}>
            <span className="ex-facts-kind">{r.what}</span>{" "}
            <RefLink newTab to={r.url} title={OPENS_NEW}>{[ISO_DAY.test(r.label) ? formatDate(r.label) : r.label, r.title].filter(Boolean).join(" · ")}</RefLink>
          </li>
        )),
        ...(more > 0 ? [<li key="more">And {more} more.</li>] : []),
      ]),
    });
  }
  if (noPlace.length) {
    look.push({ key: "paper", state: "look", title: noPlaceLine(noPlace.length), text: noPlaceText(noPlace.length),
      ...seeThem("paper", "No place in the binder edition", passages(noPlace)) });
  }
  if (toCheck.length) {
    look.push({ key: "read", state: "check", title: toCheckLine(toCheck.length), text: toCheckText(toCheck),
      ...seeThem("read", "Passages to check", passages(toCheck)) });
  }
  const ready: CheckItem[] = [];
  if (included.count > 0) ready.push({ key: "in", state: "ready", title: includedLine(included), text: sourcesLine(included.sources) });
  if (body.audience === "shareable") {
    ready.push({ key: "private", state: "ready", title: "Your private work is left out",
      text: "Notes, explanations, gaps, review prompts and task text." });
  }
  return (
    <>
      {look.length > 0 && <><h3>Look at these <span className="num">{look.length}</span></h3><CheckList label="Look at these" items={look} /></>}
      {ready.length > 0 && <><h3>Ready</h3><CheckList label="Ready" items={ready} /></>}
      {/* Always said, so that it never hints at one. */}
      <p className="ex-facts-note">Records that rest on a sealed or withdrawn source are always left out, and are not counted here.</p>
    </>
  );
}
