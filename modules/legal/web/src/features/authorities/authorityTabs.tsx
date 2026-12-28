import type { ReactNode } from "react";
import { AuthorityForm } from "./AuthorityForms";
import { CiteForm } from "./decision/CiteForm";
import type { CitePlace } from "./decision/citing";
import { CheckNumberPanel } from "./decision/CheckNumberPanel";
import type { NumberChecks } from "./decision/numberChecks";
import { CitePinpointForm, NewPinpointForm } from "./PinpointForms";
import { TreatmentReviewPanel } from "./research/TreatmentReviewPanel";
import type { AuthorityDetail } from "./types";

export type RightTab = "details" | "pinpoint" | "cite" | "new" | "treatment" | "check";

const pad = (children: ReactNode) => <div className="u5-pad">{children}</div>;

/** The right-hand tabs of an authority. The treatment, number and new-authority tabs are there only while in use. */
export function authorityTabs({ code, a, openId, params, tab, onTab, details, treatment, checks, citePin, onCitePin, place, onPlace, onCreated, onOpenExisting }: {
  code: string;
  a?: AuthorityDetail;
  openId?: number;
  params: URLSearchParams;
  tab: RightTab;
  onTab: (t: RightTab) => void;
  details: ReactNode;
  treatment: boolean;
  checks: NumberChecks;
  citePin?: number;
  onCitePin: (id?: number) => void;
  /** A place in the decision waiting to be cited. */
  place: CitePlace | null;
  onPlace: (p: CitePlace | null) => void;
  onCreated: (id: number) => void;
  onOpenExisting: () => void;
}) {
  const asked = tab === "check" && a && checks.at?.scope.startsWith(`${a.id}:`) ? checks.at : null;
  const tabs = [{ key: "details", label: "Details", children: details }];
  if (treatment && openId) {
    tabs.push({ key: "treatment", label: "Treatment", children: <TreatmentReviewPanel code={code} authorityId={openId} params={params} /> });
  }
  if (a) {
    tabs.push(
      { key: "pinpoint", label: "Add pinpoint", children: pad(<NewPinpointForm key={a.id} code={code} authorityId={a.id} />) },
      {
        key: "cite", label: "Cite",
        children: pad(place?.authorityId === a.id ? (
          <CiteForm key={place.id} code={code} a={a} place={place} typed={checks.typedIn(place.scope)} onCancel={() => { onPlace(null); onTab("details"); }}
            onDone={() => { onPlace(null); onTab("details"); }} onPin={(id) => { onPlace(null); onCitePin(id); }} />
        ) : <CitePinpointForm key={a.id} code={code} authority={a} pinpointId={citePin} onPinpoint={onCitePin} onDone={() => onTab("details")} />),
      },
    );
  }
  if (asked) {
    tabs.push({
      key: "check", label: "Number",
      children: (
        <CheckNumberPanel key={`${asked.scope}-${asked.piece.key}`} code={code} at={asked}
          typed={checks.typedIn(asked.scope)[asked.piece.key] ?? ""} onType={(n) => checks.type(asked, n)}
          onByPage={() => {
            onPlace({ id: Date.now(), authorityId: a!.id, scope: asked.scope, runId: asked.runId, copy: asked.copy, from: asked.piece, to: asked.piece, kind: "page" });
            onTab("cite");
          }} />
      ),
    });
  }
  if (tab === "new") {
    tabs.push({ key: "new", label: "New authority", children: pad(<AuthorityForm code={code} onDone={onCreated} onOpenExisting={onOpenExisting} />) });
  }
  return {
    label: "Authority",
    activeTab: tabs.some((t) => t.key === tab) ? tab : "details",
    onTabChange: (k: string) => onTab(k as RightTab),
    tabs,
  };
}
