import { CheckSquareOutlined, LeftOutlined, PartitionOutlined, RightOutlined, SearchOutlined, TableIcon } from "@caseorg/ui/icons";
import { Button, Tooltip } from "antd";
import { useNavigate } from "react-router-dom";
import type { ClaimRow } from "@caseorg/api-client/api";
import { RecordLinks } from "@caseorg/core-web/features/links/RecordLinks";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl } from "@caseorg/ui/links/urls";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { StanceChip } from "./ui";

/** The claim's header row: its ID and title, who brings it, the claims either side, and what can be done with it. */
export function ClaimHead({ code, localId, title, by, byTitle, admitted, claims, go, onTask, onFind }: {
  code: string;
  localId: string;
  title: string;
  /** "Brought by Lee"; `byTitle` adds who it is against, on hover. */
  by?: string;
  byTitle?: string;
  admitted?: boolean;
  claims?: ClaimRow[];
  go: (localId: string) => void;
  onTask?: () => void;
  onFind?: () => void;
}) {
  const navigate = useNavigate();
  const index = claims?.findIndex((c) => c.local_id === localId) ?? -1;
  const prev = index > 0 ? claims![index - 1] : undefined;
  const next = claims && index >= 0 && index < claims.length - 1 ? claims[index + 1] : undefined;
  const view = (name: string) => navigate(`/c/${code}/analysis/${name}?claim=${encodeURIComponent(localId)}`);
  return (
    <PageHeader
      title={title}
      name={title}
      lead={
        <>
          <RefLink to={claimUrl(code, localId)}><span className="id">{localId}</span></RefLink>
          <RecordLinks code={code} source={`claim:${localId}`} />
        </>
      }
      sub={by || admitted ? <><span className="cl-head-by" title={byTitle}>{by}</span>{admitted && <> <StanceChip stance="admits" /></>}</> : undefined}
      actions={
        <>
          <span className="cl-step">
            <Tooltip title={prev ? `${prev.local_id} · ${prev.title}` : undefined}>
              <Button type="text" icon={<LeftOutlined />} disabled={!prev} onClick={() => prev && go(prev.local_id)}
                aria-label={prev ? `Previous allegation ${prev.local_id}` : "No previous allegation"}>
                {prev && <span className="cl-step-id">{prev.local_id}</span>}
              </Button>
            </Tooltip>
            <Tooltip title={next ? `${next.local_id} · ${next.title}` : undefined}>
              <Button type="text" icon={<RightOutlined />} iconPlacement="end" disabled={!next} onClick={() => next && go(next.local_id)}
                aria-label={next ? `Next allegation ${next.local_id}` : "No next allegation"}>
                {next && <span className="cl-step-id">{next.local_id}</span>}
              </Button>
            </Tooltip>
          </span>
          <span className="cl-head-sep" aria-hidden />
          <Button type="text" className="cl-head-act" icon={<CheckSquareOutlined />} title="Turn this claim into a task" onClick={onTask}
            disabled={!onTask}>
            <span>Task</span>
          </Button>
          <Button type="text" className="cl-head-act" icon={<TableIcon />} onClick={() => view("matrix")}
            title="Elements, propositions and both sides' sources in the issue matrix">
            <span>Matrix</span>
          </Button>
          <Button type="text" className="cl-head-act" icon={<PartitionOutlined />} onClick={() => view("proof")}
            title="Reasoning steps, grouped premises and challenges on this allegation">
            <span>Proof</span>
          </Button>
          <Button type="primary" icon={<SearchOutlined />} onClick={onFind} disabled={!onFind}>Find evidence</Button>
        </>
      }
    />
  );
}
