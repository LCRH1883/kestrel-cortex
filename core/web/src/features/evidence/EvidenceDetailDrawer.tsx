import { useQueryClient } from "@tanstack/react-query";
import { Drawer, Tabs } from "antd";
import { useState } from "react";
import type { PanelTab } from "@caseorg/ui/shell/Workspace";
import { useEvidenceDetail, type DetailQuery } from "./evidenceDetail";
import { EvidenceDetailsTab } from "./EvidenceDetailsTab";
import { useEvidenceDetailExtra } from "./evidenceExtras";
import { DetailState, EvidenceHead, latestVersion } from "./EvidenceHead";
import { EvidencePreview } from "./EvidencePreview";
import { EvidenceUsesTab } from "./EvidenceUsesTab";
import { FilingHistory } from "./FilingHistory";
import { canRead } from "./kinds";
import { LinkedCasesTab } from "./LinkedCasesTab";
import { RelatedEvidence } from "./RelatedEvidence";
import { ReviewPanel } from "./review/ReviewPanel";
import { VersionFiles } from "./VersionFiles";
import "./dense.css";
import "./itemPanel.css";

function PreviewTab({ code, label, detail, onLink }: {
  code: string; label: string; detail: DetailQuery; onLink?: (label: string) => void;
}) {
  const item = detail.data;
  if (!item || detail.isError) return <DetailState code={code} label={label} detail={detail} />;
  const latest = latestVersion(item);
  return <>
    <EvidenceHead code={code} item={item} />
    <div className="ev-preview-tab">
      <EvidencePreview code={code} label={item.label} version={latest} />
      {latest && !canRead(latest) && <VersionFiles code={code} label={item.label} version={latest} />}
    </div>
    {!item.area && <RelatedEvidence key={item.label} code={code} item={item} onLink={onLink} />}
  </>;
}

/** The parts of one evidence item (right panel or drawer). `open` shows another part, e.g. Review from Details. */
export function useEvidenceTabs(
  code: string, label: string | undefined, onRemoved: (label: string) => void, onLink?: (label: string) => void,
  open?: (tab: string) => void,
): { tabs: PanelTab[]; detail: DetailQuery } {
  const detail = useEvidenceDetail(code, label);
  const Extra = useEvidenceDetailExtra(); // a product's own section under Details (legal: production status)
  if (!label) return { tabs: [], detail };
  const item = detail.isError ? undefined : detail.data;
  const state = <DetailState code={code} label={label} detail={detail} />;
  return {
    detail,
    tabs: [
      {
        key: "details", label: "Details",
        children: <>
          <EvidenceDetailsTab key={label} code={code} label={label} detail={detail} onRemoved={onRemoved} onLink={onLink}
            openReview={open && (() => open("review"))} />
          {Extra && item && <Extra key={`extra:${item.label}`} code={code} label={item.label} />}
        </>,
      },
      {
        key: "preview", label: "Preview", destroyOnHidden: true,
        children: <PreviewTab code={code} label={label} detail={detail} onLink={onLink} />,
      },
      {
        key: "review", label: "Review",
        children: item ? <>
          <EvidenceHead code={code} item={item} note="Your private review. Notes here are never exported." />
          <ReviewPanel key={item.label} label={item.label} proceeding={code} headed importance={!item.area} />
        </> : state,
      },
      { key: "uses", label: "Uses", children: <EvidenceUsesTab code={code} label={label} detail={detail} /> },
      { key: "linked-cases", label: "Copies & links", children: item ? <LinkedCasesTab code={code} label={item.label} /> : state },
    ],
  };
}

/** Drawer form of the evidence details, for screens that open an item over their own content. */
export function EvidenceDetailDrawer({ code, label, onClose }: { code: string; label?: string; onClose: () => void }) {
  const qc = useQueryClient();
  const [tab, setTab] = useState("details");
  const { tabs, detail } = useEvidenceTabs(code, label, (id) => {
    onClose();
    qc.removeQueries({ queryKey: ["evidence", code, id] });
    qc.removeQueries({ queryKey: ["uses", code, id] });
    void qc.invalidateQueries({ queryKey: ["evidence", code], refetchType: "none" });
  }, undefined, setTab);
  // Correspondence opens this drawer for a message's filing history, so it is in the first part here too.
  const shown = tabs.map((t) => t.key === "details" && detail.isSuccess
    ? { ...t, children: <>{t.children}<FilingHistory code={code} item={detail.data} /></> } : t);
  return (
    <Drawer open={!!label} onClose={onClose} size={460} classNames={{ body: "ev-drawer" }}
      title={<><span className="mono">{label}</span>{detail.isSuccess ? ` · ${detail.data.title}` : ""}</>}>
      <Tabs className="ws-tabs ws-inspector" size="small" activeKey={tab} onChange={setTab} items={shown} />
    </Drawer>
  );
}
