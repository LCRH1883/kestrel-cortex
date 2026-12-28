import { BookOutlined, PlusOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Skeleton } from "antd";
import { useEffect, type ReactNode } from "react";
import { ViewTabs } from "@caseorg/ui/lists/ViewTabs";
import { PageHeader, PageTabs } from "@caseorg/ui/shell/PageHeader";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { AuthorityReading } from "./AuthorityReading";
import type { CitePlace } from "./decision/citing";
import { DecisionText } from "./decision/DecisionText";
import type { NumberChecks } from "./decision/numberChecks";
import type { AuthorityDetail } from "./types";

export type CaseLawPart = "decision" | "pinpoints";

/** The tab a link asks for; else the decision when its text is saved here, else your pinpoints. */
export function partOf(params: URLSearchParams, a?: AuthorityDetail): CaseLawPart {
  const asked = params.get("part");
  if (asked === "decision" || asked === "pinpoints") return asked;
  if (params.get("pin")) return "pinpoints";
  return params.get("para") || a?.copy ? "decision" : "pinpoints";
}

/** Centre of Case law: the open decision (its text, or your pinpoints on it), or what to do when none is open. */
export function CaseLawCentre({ code, params, update, a, openId, error, caseCount, libraryCount, scope, listed, q, currentPin, checks, find, more,
  onAddPinpoint, onNew, onCite, onCiteText, onCheck, onUseFile }: {
  code: string;
  params: URLSearchParams;
  update: (next: Record<string, string | undefined>, replace?: boolean) => void;
  a?: AuthorityDetail;
  openId?: number;
  error: Error | null;
  /** Undefined until the list has loaded. */
  caseCount?: number;
  libraryCount: number;
  scope: "case" | "library";
  /** Authorities showing in the list on the left. */
  listed: number;
  q: string;
  /** The pinpoint being cited or linked to. */
  currentPin?: number;
  checks: NumberChecks;
  find: ReactNode;
  more: ReactNode;
  onAddPinpoint: () => void;
  onNew: () => void;
  onCite: (pinId: number) => void;
  onCiteText: (p: Omit<CitePlace, "id">) => void;
  onCheck: () => void;
  onUseFile: () => void;
}) {
  const part = partOf(params, a);
  const pinId = Number(params.get("pin")) || undefined;

  // A citation link (?pin=) selects one pinpoint: scroll it into view once the authority loads.
  const pinLoaded = !!a?.pinpoints.some((p) => p.id === pinId);
  useEffect(() => {
    if (!pinId || !pinLoaded || part !== "pinpoints") return;
    document.getElementById(`au-pin-${pinId}`)?.scrollIntoView({ block: "center" });
  }, [pinId, pinLoaded, part]);

  return (
    <>
      <PageHeader title="Case law" sub={caseCount === undefined ? undefined : `${caseCount} in this case`}
        actions={<>
          {find}
          {/* One main button: pin a paragraph of the open authority, or add the first one. */}
          {a
            ? <Button type="primary" icon={<PlusOutlined />} onClick={onAddPinpoint}>Add pinpoint</Button>
            : <Button type="primary" icon={<PlusOutlined />} onClick={onNew}>New authority</Button>}
          {more}
        </>} />
      {openId && !error && (
        <PageTabs>
          <ViewTabs label="Parts of this authority" active={a ? part : null} controls="case-law-part"
            onSelect={(key) => update({ part: key, pin: undefined, para: undefined })}
            tabs={[
              { key: "decision", label: "Decision", count: null },
              { key: "pinpoints", label: "Your pinpoints", count: a?.pinpoints.length },
            ]} />
        </PageTabs>
      )}
      <div className="au-scroll" id="case-law-part" key={`${openId}-${part}`}>
        {error ? (
          <div className="au-pad">
            <Alert type="error" title={openId ? "Could not load this authority" : "Could not load authorities"} description={error.message} />
          </div>
        ) : a && part === "decision" ? (
          <DecisionText code={code} a={a} para={params.get("para") ?? undefined} checks={checks} onCheck={onCheck} onCite={onCiteText} onUseFile={onUseFile}
            onPin={(id) => update({ part: "pinpoints", pin: String(id), para: undefined })} />
        ) : a ? (
          <AuthorityReading code={code} a={a} currentPin={currentPin} pinMissing={!!pinId && !pinLoaded && a.pinpoints.length > 0}
            onCite={(p) => onCite(p.id)} />
        ) : openId || caseCount === undefined ? (
          <div className="au-pad"><Skeleton active /></div>
        ) : listed || q ? (
          <EmptyState title={listed ? "Choose an authority on the left" : `No authority matches “${q}”`} />
        ) : (
          <EmptyState icon={<BookOutlined />} title="No case law in this case yet" actions={
            scope === "case" && libraryCount > 0
              ? <Button onClick={() => update({ scope: "library" })}>Browse the shared library ({libraryCount})</Button> : find}>
            Enter a decision once, then pin its paragraphs to arguments in any case.
          </EmptyState>
        )}
      </div>
    </>
  );
}
