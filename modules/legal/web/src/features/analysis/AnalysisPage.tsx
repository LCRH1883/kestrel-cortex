import { RecordLinks } from "@caseorg/core-web/features/links/RecordLinks";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { claimUrl } from "@caseorg/ui/links/urls";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Popover, Result, Skeleton } from "antd";
import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, type ClaimRow, type Proceeding } from "@caseorg/api-client/api";
import { PlusOutlined, PrinterOutlined } from "@caseorg/ui/icons";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";
import { PageHeader } from "@caseorg/ui/shell/PageHeader";
import { LeftPanelLead, Workspace } from "@caseorg/ui/shell/Workspace";
import { SourcePane, useSourceParams } from "@caseorg/viewers/SourcePane";
import { ClaimList } from "../claims/ClaimList";
import { TextAction } from "../claims/ui";
import { usePresentHref } from "./AnalysisLayout";
import { analysisApi, matrixQuery } from "./api";
import "./analysis.css";
import { UnlinkedProposition } from "./matrix/UnlinkedProposition";
import { Inspector, type Mode } from "./matrix/Inspector";
import { IssueMatrix, type Selection } from "./matrix/IssueMatrix";
import { findLink } from "./matrix/matrixFind";
import type { MatrixRequest } from "./matrix/matrixMenus";

type RightTab = "details" | "source";

const LIMITS = { left: { def: 204, max: 480 }, right: { def: 300, min: 300, max: 900 } };

const HOW_TO_READ = (
  <div className="mx-help">
    <p>Supports and Contradicts count passages. A copy of the same document is not new corroboration; the count's hover says how
      many originals and origins stand behind it.</p>
    <p>An empty Supports column is a coverage gap, not a finding that the proposition is false. Select a label to open the
      passage at its page.</p>
    <p>This is a review aid: nothing here is a finding, an admissibility ruling, or a measure of strength. The elements are your
      own checklist until reviewed against current law.</p>
  </div>
);

/**
 * Analysis workspace: the claim-element evidence matrix.
 * Left: allegations · centre: the selected allegation's matrix · right: selected row details, or the source.
 * URL: /c/:code/analysis/matrix?claim=A12&proposition=P1 (plus the reader's ?source=&v=&page=&anchor=).
 */
export function AnalysisPage() {
  const { code = "" } = useParams();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const source = useSourceParams();
  const claimId = params.get("claim") ?? undefined;
  const propId = params.get("proposition") ?? undefined;
  const elementId = Number(params.get("element")) || undefined;
  const [rightTab, setRightTab] = useState<RightTab>(source.label ? "source" : "details");
  const [emphasis, setEmphasis] = useState("all");
  const [request, setRequest] = useState<MatrixRequest>();
  const present = usePresentHref();

  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const proceeding = proceedings.data?.find((p) => p.code === code);
  const claims = useQuery({
    queryKey: ["claims", code],
    queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`),
    enabled: !!proceeding,
  });
  const matrix = useQuery({ ...matrixQuery(code, claimId), enabled: !!proceeding && !!claimId });

  // Older passage links can include a fallback claim unrelated to the proposition.
  const row = matrix.data?.claims[0];
  const lookup = !!propId && (!claimId || (matrix.isSuccess && (!row || !findLink(row, propId))));
  const propLookup = useQuery({
    queryKey: ["proposition", code, propId],
    queryFn: () => analysisApi.proposition(code, propId!),
    enabled: lookup,
  });
  useEffect(() => {
    const target = propId ? (lookup && !propLookup.isFetching && propLookup.data?.links[0]?.claim) : claims.data?.[0]?.local_id;
    if ((!claimId || lookup) && target && target !== claimId) update({ claim: target }, true);
  }, [claimId, propId, lookup, propLookup.data, propLookup.isFetching, claims.data]);

  useEffect(() => {
    if (source.label) setRightTab("source");
  }, [source.label, source.anchor]);

  function update(changes: Record<string, string | undefined>, replace = false) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        for (const [k, v] of Object.entries(changes)) {
          if (v === undefined) next.delete(k);
          else next.set(k, v);
        }
        return next;
      },
      { replace },
    );
  }

  const selected: Selection = useMemo(
    () =>
      propId ? { kind: "proposition", localId: propId } : elementId ? { kind: "element", id: elementId } : { kind: "claim" },
    [propId, elementId],
  );
  function select(s: Selection) {
    update({
      proposition: s.kind === "proposition" ? s.localId : undefined,
      element: s.kind === "element" ? String(s.id) : undefined,
    });
    setRightTab("details");
  }

  if (proceedings.isSuccess && !proceeding) {
    return <Result status="404" title="Proceeding not found" subTitle={`There is no proceeding with code ${code}.`} />;
  }

  const claim = lookup ? undefined : row;
  const parties = matrix.data?.parties ?? [];
  const ask = (sel: Selection, mode: Mode) => setRequest((r) => ({ sel, mode, n: (r?.n ?? 0) + 1 }));
  /** The header's own forms: on the claim, or on the element that is selected. */
  const add = (mode: Mode) => {
    const at: Selection = mode.kind === "add-proposition" && mode.elementId ? { kind: "element", id: mode.elementId } : { kind: "claim" };
    select(at);
    ask(at, mode);
  };

  return (
    <LeftPanelLead.Provider value={null}>
    <Workspace
      id="matrix"
      limits={LIMITS}
      reveal={{ right: [source.label, source.anchor, propId, elementId].filter(Boolean).join("|") || undefined }}
      left={{
        label: "Claims",
        title: <>Claims {claims.data && <span className="view-tab-count">{claims.data.length}</span>}</>,
        content: (
          <ClaimList
            compact
            proceeding={proceeding}
            claims={claims.data}
            loading={claims.isPending}
            selected={claimId}
            onSelect={(id) => navigate(`/c/${code}/analysis/matrix?claim=${encodeURIComponent(id)}`)}
          />
        ),
      }}
      right={lookup ? undefined : {
        label: "Details and source",
        title: "Details and source",
        tabs: [
          {
            key: "details",
            label: "Details",
            children:
              claim && matrix.data ? (
                <Inspector code={code} matrix={matrix.data} claim={claim} selected={selected} onSelect={select} request={request} />
              ) : null,
          },
          { key: "source", label: "Source", children: <SourcePane code={code} claim={claimId} /> },
        ],
        activeTab: rightTab,
        onTabChange: (k) => setRightTab(k as RightTab),
      }}
    >
      <div className="an-centre">
        <PageHeader
          title="Issue matrix"
          sub={claim && (
            <span className="mx-head-claim" title={claim.title}>
              <RefLink to={claimUrl(code, claim.local_id)} title="Open the claim"><span className="id">{claim.local_id}</span></RefLink>
              {propId && <RecordLinks code={code} source={`proposition:${propId}`} />}
              <span className="mx-head-title">{claim.title}</span>
            </span>
          )}
          actions={claim && (
            <>
              <PickMenu label="Emphasise" outlined value={emphasis} onChange={setEmphasis}
                options={[
                  { value: "all", label: "All" },
                  ...parties
                    .filter((p) => p.role !== "witness")
                    .map((p) => ({ value: String(p.id), label: p.short_name || p.name })),
                ]} />
              <Button className="mx-open" onClick={() => navigate(claimUrl(code, claim.local_id))}>Open claim</Button>
              <Button type="primary" icon={<PlusOutlined />}
                onClick={() => add({ kind: "add-proposition", elementId: elementId ?? null })}>
                Add proposition
              </Button>
              <MoreMenu label="More actions" items={[
                { key: "claim", label: "Open claim", onSelect: () => navigate(claimUrl(code, claim.local_id)) },
                { key: "element", label: "Add element…", icon: <PlusOutlined />, onSelect: () => add({ kind: "add-element", parentId: null }) },
                ...(present ? [{ type: "divider" as const },
                  { key: "present", label: "Prepare presentation", icon: <PrinterOutlined />, onSelect: () => navigate(present) }] : []),
              ]} />
            </>
          )}
        />
        <div className="an-body">
          {claims.isError || (lookup && propLookup.isError) ? (
            <Alert type="error" showIcon banner title={claims.error?.message ?? propLookup.error?.message} />
          ) : lookup && propLookup.data && !propLookup.data.links.length && claims.data ? (
            <UnlinkedProposition key={`${code}:${propId}`} code={code} proposition={propLookup.data} claims={claims.data}
              onLinked={(id) => update({ claim: id, element: undefined }, true)} />
          ) : !propId && claims.data?.length === 0 ? (
            <Alert type="info" banner title="Add an allegation to start the evidence matrix." />
          ) : lookup || !claimId || matrix.isPending ? (
            <Skeleton active className="mx-wait" />
          ) : matrix.isError ? (
            <Alert type="error" showIcon banner title={(matrix.error as Error).message} />
          ) : claim ? (
            <IssueMatrix
              key={claim.local_id}
              claim={claim}
              onAsk={ask}
              hasBinders={matrix.data.has_binders}
              selected={selected}
              onSelect={select}
              emphasis={emphasis === "all" ? undefined : Number(emphasis)}
            />
          ) : null}
          <p className="an-foot">
            Rows show what is recorded, not what is proved.{" "}
            <Popover trigger="click" title="How to read the matrix" content={HOW_TO_READ}>
              <TextAction className="cl-link">How to read the matrix</TextAction>
            </Popover>
          </p>
        </div>
      </div>
    </Workspace>
    </LeftPanelLead.Provider>
  );
}
