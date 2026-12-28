import { DownloadOutlined, PlusOutlined, PrinterOutlined, SaveOutlined, UploadOutlined } from "@caseorg/ui/icons";
import { Button, Select } from "antd";
import { useNavigate } from "react-router-dom";
import type { ClaimRow } from "@caseorg/api-client/api";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { usePresentHref } from "../AnalysisLayout";
import type { LayoutDirection, ProofRequest } from "./api";
import { useArgdown } from "./argdown/ArgdownMenu";
import { ProofDisplay } from "./ProofDisplay";
import type { ProofViews } from "./useProofViews";

export type ProofLook = "map" | "table";

/** The proof map's header: which claim, map or table, what is drawn, and the one main button. */
export function ProofHeader({ code, claim, claims, onClaim, look, onLook, req, views, canSave, onChallenges, onDepth, onDirection, onNewStep }: {
  code: string;
  claim?: string;
  claims?: ClaimRow[];
  onClaim: (claim: string) => void;
  look: ProofLook;
  onLook: (l: ProofLook) => void;
  req: ProofRequest;
  views: ProofViews;
  canSave: boolean;
  onChallenges: (on: boolean) => void;
  onDepth: (d: number) => void;
  onDirection: (d: LayoutDirection) => void;
  onNewStep: () => void;
}) {
  const navigate = useNavigate();
  const present = usePresentHref();
  const argdown = useArgdown(code, req.scope);
  const save = {
    disabled: !canSave || views.saving,
    title: views.viewId ? "Save positions in the open proof view" : "Save positions in a new proof view",
  };
  return (
    <>
      <PageHeader
        title="Proof map"
        sub={
          <span className="pf-head-picks">
            <Select
              className="pf-claim-pick"
              showSearch={{ optionFilterProp: "label" }}
              placeholder="Choose a claim"
              aria-label="Allegation"
              value={claim ?? null}
              onChange={(v: string | null) => v && onClaim(v)}
              options={(claims ?? []).map((c) => ({ value: c.local_id, label: `${c.local_id} · ${c.title}` }))}
              popupMatchSelectWidth={360}
            />
            <PickMenu<ProofLook> label="View" outlined value={look} onChange={onLook}
              options={[{ value: "map", label: "Map" }, { value: "table", label: "Table" }]} />
          </span>
        }
        actions={
          <>
            <ProofDisplay req={req} views={views} onChallenges={onChallenges} onDepth={onDepth} onDirection={onDirection} />
            {look === "map" && (
              <Button className="pf-save" icon={<SaveOutlined />} loading={views.saving} {...save} onClick={() => views.save()}>Save layout</Button>
            )}
            <Button type="primary" icon={<PlusOutlined />} disabled={!req.scope} onClick={onNewStep}>Add reasoning step</Button>
            <MoreMenu label="More actions" items={[
              { key: "export", label: "Export as Argdown", icon: <DownloadOutlined />, disabled: !argdown.canExport,
                reason: "Choose a claim first", onSelect: argdown.exportNow },
              { key: "import", label: "Import Argdown…", icon: <UploadOutlined />, onSelect: argdown.openImport },
              ...(present ? [{ type: "divider" as const },
                { key: "present", label: "Prepare presentation", icon: <PrinterOutlined />, onSelect: () => navigate(present) }] : []),
            ]} />
          </>
        }
      />
      {argdown.dialog}
    </>
  );
}
