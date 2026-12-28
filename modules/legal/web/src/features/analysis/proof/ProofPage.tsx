import { ExclamationCircleOutlined, PushpinOutlined } from "@caseorg/ui/icons";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Result, Skeleton } from "antd";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { api, ApiError, type Proceeding } from "@caseorg/api-client/api";
import { EmptyState } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { CanvasButton, CanvasControls } from "@caseorg/ui/shell/CanvasControls";
import { SourcePane, useSourceParams } from "@caseorg/viewers/SourcePane";
import "../analysis.css";
import {
  configParams,
  DEPTH_DEFAULT,
  DEPTH_MAX,
  proofApi,
  proofKeys,
  proofSearch,
  readRequest,
  type ProofView,
  type ScopeKind,
} from "./api";
import type { LayoutMode } from "./layout";
import { KIND_WORDS } from "./nodes";
import { ProofCanvas, type ProofCanvasHandle } from "./ProofCanvas";
import { ProofHeader, type ProofLook } from "./ProofHeader";
import { ProofInspector } from "./ProofInspector";
import { ProofLegend } from "./ProofReading";
import { ProofScopeBar, type StepRow } from "./ProofScopeBar";
import { ProofTable } from "./ProofTable";
import { useProofMenu } from "./proofMenus";
import type { ProofNode } from "./types";
import { useProofStart } from "./useProofStart";
import { useProofViews } from "./useProofViews";
import "./proof.css";

type RightTab = "details" | "source";
type Pos = { x: number; y: number };

/**
 * Proof and argument map.
 * Header: the claim, map or table, Display (options and saved proof views). Bar: the whole claim or a part of it.
 * Centre: React Flow canvas (ELK layered layout in a web worker) or its table. Right: Details (ProofInspector) | Source.
 * URL: /c/:code/analysis/proof?claim=A12 | argument=<id> | element=<id> | inference=I1 (scope; the most specific wins)
 *      &sel=<node or edge id>&challenges=0&depth=1..6&dir=right&view=<proof view id> (plus ?source=&v=&page=&anchor=).
 * Nothing here writes case data: dragging and "Save layout" store positions in a proof view only; drawing a
 * connection hands it to the inspector, which turns it into a form.
 */
export function ProofPage() {
  const { code = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const source = useSourceParams();
  const qc = useQueryClient();
  const req = useMemo(() => readRequest(params), [params]);
  const claim = params.get("claim") ?? undefined;
  const viewId = Number(params.get("view")) || undefined;
  const sel = params.get("sel") ?? null;
  const form = params.get("form");
  const actionTarget = form === "rebuttal" ? params.get("inference") : form === "premise" ? sel : null;
  const action = (form === "rebuttal" || form === "premise") && actionTarget ? { kind: form, target: actionTarget } as const : undefined;
  const [rightTab, setRightTab] = useState<RightTab>(source.label ? "source" : "details");
  const [display, setDisplay] = useState<ProofLook>("map");
  const [newStep, setNewStep] = useState(0);
  const [connectRequest, setConnectRequest] = useState<{ source: string; target: string } | null>(null);
  /** Positions pinned on this page (dragged), or null = unpinned here although the view had it pinned. */
  const [pins, setPins] = useState<Record<string, Pos | null>>({});
  const [layoutMode, setLayoutMode] = useState<LayoutMode>();
  const canvas = useRef<ProofCanvasHandle>(null);

  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const proceeding = proceedings.data?.find((p) => p.code === code);
  const ready = !!proceeding;

  const claims = useQuery({ queryKey: proofKeys.claims(code), queryFn: () => proofApi.claims(code), enabled: ready });
  const elements = useQuery({
    queryKey: proofKeys.elements(code, claim ?? ""),
    queryFn: () => proofApi.elements(code, claim!),
    enabled: ready && !!claim,
  });
  const args = useQuery({
    queryKey: proofKeys.arguments(code, claim ?? ""),
    queryFn: () => proofApi.arguments(code, claim!),
    enabled: ready && !!claim,
  });
  const steps = useQuery({
    queryKey: proofKeys.inferences(code, claim ?? ""),
    queryFn: () => proofApi.inferences(code, claim!),
    enabled: ready && !!claim,
    retry: false,
  });
  // A bare ?view= link: read the view and put its scope in the URL.
  const bareView = useQuery({
    queryKey: proofKeys.view(code, viewId ?? 0),
    queryFn: () => proofApi.view(code, viewId!),
    enabled: ready && !!viewId && !req.scope,
  });
  const search = proofSearch(req, viewId);
  const proof = useQuery({
    queryKey: proofKeys.proof(code, search),
    queryFn: () => proofApi.proof(code, req, viewId),
    enabled: ready && !!req.scope,
    placeholderData: keepPreviousData,
    retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 1,
  });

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

  useEffect(() => {
    if (bareView.data && !req.scope && claims.data) update(configParams(normalise(bareView.data.config)), true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bareView.data, claims.data]);
  // Keep the allegation picker in step with an argument/element/step scope (the response names its allegation).
  const scopeClaim = proof.data?.scope.claim?.local_id;
  useEffect(() => {
    if (!claim && scopeClaim) update({ claim: scopeClaim }, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [claim, scopeClaim]);

  useProofStart({ code, scoped: !!req.scope || !!viewId, claims: claims.data, setParams });

  const data = proof.isError ? undefined : proof.data;
  const nodes = useMemo(() => data?.nodes ?? [], [data]);
  const edges = useMemo(() => data?.edges ?? [], [data]);
  const nodeMap = useMemo(() => new Map(nodes.map((n) => [n.id, n])), [nodes]);
  const onMap = useMemo(() => new Set(nodes.map((n) => n.id)), [nodes]);

  // Pinned = dragged here, else pinned in the response (saved view).
  const pinned = useMemo(() => {
    const out: Record<string, Pos> = {};
    for (const [id, p] of Object.entries(data?.positions ?? {})) if (p.pinned && onMap.has(id)) out[id] = { x: p.x, y: p.y };
    for (const [id, p] of Object.entries(pins)) {
      if (p === null) delete out[id];
      else if (onMap.has(id)) out[id] = p;
    }
    return out;
  }, [data?.positions, pins, onMap]);
  const pinCount = Object.keys(pinned).length;
  const proofMenu = useProofMenu({
    nodes: nodeMap,
    edges,
    pinned,
    onSelect: (id) => select(id),
    onUnpin: (id) => setPins((p) => ({ ...p, [id]: null })),
    onScope: setScope,
    onOpenSource: (s) => openSource(s),
  });

  // Records named by the selected step's review prompts, outlined on the canvas.
  const related = useMemo(() => {
    const n = sel ? nodeMap.get(sel) : undefined;
    return new Set(n ? n.flags.flatMap((f) => f.refs) : []);
  }, [sel, nodeMap]);

  // Reader keys written in the same URL update as anything else (two setParams in one tick do not compose).
  const sourceKeys = (s: { label: string; version: number; page: number | null; anchor: number | null }) => ({
    source: s.label,
    v: String(s.version),
    page: String(s.page ?? 1),
    anchor: s.anchor === null ? undefined : String(s.anchor),
  });
  function openSource(s: { label: string; version: number; page: number | null; anchor: number | null }) {
    update(sourceKeys(s));
    setRightTab("source");
  }

  function select(id: string | null) {
    const n = id ? nodeMap.get(id) : undefined;
    if (n?.source && (n.kind === "use" || n.kind === "anchor")) {
      update({ sel: n.id, ...sourceKeys(n.source) });
      setRightTab("source");
      return;
    }
    update({ sel: id ?? undefined });
    if (id) setRightTab("details");
  }

  const expand = useCallback(() => {
    const d = Math.min(DEPTH_MAX, req.depth + 1);
    update({ depth: d === DEPTH_DEFAULT ? undefined : String(d) });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [req.depth]);

  function setScope(kind: ScopeKind, id: string) {
    const out: Record<string, string | undefined> = { element: undefined, argument: undefined, inference: undefined, sel: undefined };
    out[kind] = id;
    setPins({});
    update(out);
  }

  /** A view whose allegation or step scope was stored by database id (older rows): use the local id the URL takes. */
  function normalise(c: ProofView["config"]): ProofView["config"] {
    const id = c.scope.id;
    if (typeof id === "number" || /^\d+$/.test(String(id))) {
      if (c.scope.kind === "claim") {
        const row = claims.data?.find((r) => r.id === Number(id));
        if (row) return { ...c, scope: { kind: "claim", id: row.local_id } };
      }
      if (c.scope.kind === "inference") {
        const row = steps.data?.find((r) => r.id === Number(id));
        if (row) return { ...c, scope: { kind: "inference", id: row.local_id } };
      }
    }
    return c;
  }
  function openView(v: ProofView) {
    setPins({});
    const c = normalise(v.config);
    update({ ...configParams(c), ...(c.scope.kind === "claim" ? { claim: String(c.scope.id) } : {}), view: String(v.id), sel: undefined });
  }

  const views = useProofViews({
    code, ready, req, viewId, canvas, label: data?.scope.label,
    onOpen: openView,
    onView: (id) => update({ view: id === undefined ? undefined : String(id) }),
  });

  if (proceedings.isSuccess && !proceeding) {
    return <Result status="404" title="Proceeding not found" subTitle={`There is no proceeding with code ${code}.`} />;
  }

  // Reasoning steps of the claim: the list endpoint, else the steps on the map.
  const stepRows: StepRow[] | undefined = steps.isSuccess
    ? steps.data.map((s) => ({ local_id: s.local_id, node: `inference:${s.id}`, text: s.reasoning, flags: s.flags.length }))
    : steps.isError
      ? nodes
          .filter((n) => n.kind === "inference")
          .map((n) => ({ local_id: n.record.local_id ?? n.id, node: n.id, text: n.label, flags: n.flags.length }))
      : undefined;
  const stepsNote = steps.isError && !stepRows?.length ? "Reasoning steps could not be listed. Those on the map appear here." : undefined;

  const cycles = data?.cycles ?? [];
  const cycleText = cycles
    .map((c) => c.map((id) => nodeMap.get(id)?.record.local_id ?? nodeLabel(nodeMap.get(id), id)).join(" → "))
    .join("; ");
  const summary = `Proof map${data ? ` for ${data.scope.label}` : ""}: ${nodes.length} records and ${edges.length} connections. The Table view lists the same records for keyboard and screen reader use.`;
  const errorText = proof.isError ? proofError(proof.error) : null;

  return (
    <Workspace
      id="proof"
      limits={{ right: { def: 348, min: 300, max: 900 } }}
      reveal={{
        right: [source.label, source.anchor, sel, actionTarget, newStep || undefined,
          connectRequest && `${connectRequest.source}>${connectRequest.target}`].filter(Boolean).join("|") || undefined,
      }}
      right={{
        label: "Details and source",
        title: "Details and source",
        tabs: [
          {
            key: "details",
            label: "Details",
            children: (
              <ProofInspector
                code={code}
                proof={data}
                selected={sel}
                action={action}
                newStep={newStep}
                onSelect={(id) => select(id)}
                onScope={setScope}
                connectRequest={connectRequest}
                onConnectHandled={() => setConnectRequest(null)}
                onOpenSource={openSource}
                onChanged={() => {
                  qc.invalidateQueries({ queryKey: proofKeys.all(code) });
                  qc.invalidateQueries({ queryKey: ["proof-inferences", code] });
                }}
              />
            ),
          },
          { key: "source", label: "Source", children: <SourcePane code={code} claim={claim} /> },
        ],
        activeTab: rightTab,
        onTabChange: (k) => setRightTab(k as RightTab),
      }}
    >
      <div className="an-centre">
        <ProofHeader
          code={code}
          claim={claim}
          claims={claims.data}
          onClaim={(c) => {
            setPins({});
            update({ claim: c, element: undefined, argument: undefined, inference: undefined, sel: undefined, view: undefined });
          }}
          look={display}
          onLook={setDisplay}
          req={req}
          views={views}
          canSave={!!data}
          onChallenges={(on) => update({ challenges: on ? undefined : "0" })}
          onDepth={(d) => update({ depth: d === DEPTH_DEFAULT ? undefined : String(d) })}
          onDirection={(d) => update({ dir: d === "RIGHT" ? "right" : undefined })}
          onNewStep={() => {
            setNewStep((n) => n + 1);
            setRightTab("details");
          }}
        />
        <ProofScopeBar
          req={req}
          claim={claim}
          elements={elements.data}
          args={args.data}
          steps={stepRows}
          stepsNote={stepsNote}
          onScope={setScope}
          onStep={(s) => (onMap.has(s.node) ? select(s.node) : setScope("inference", s.local_id))}
        />
        {data?.truncated && (
          <p className="mp-truncated pf-line" role="status">
            <ExclamationCircleOutlined aria-hidden /> Showing the closest records only. Narrow what is shown or the chain depth to see the rest.
          </p>
        )}
        <div className="an-body mp-body">
          {!req.scope ? (
            <EmptyState title="Choose a claim">
              The proof map shows what must be established, what is relied on, and the reasoning steps between them.
            </EmptyState>
          ) : proof.isPending ? (
            <Skeleton active className="pf-wait" />
          ) : errorText ? (
            <Alert type="error" showIcon banner title={errorText} />
          ) : (
            <>
              {cycles.length > 0 && (
                <Alert
                  type="warning"
                  showIcon
                  banner
                  role="status"
                  title={`This map contains a dependency loop (${cycleText}). The layout is simplified; nothing was removed.`}
                />
              )}
              {nodes.length === 0 && <Alert type="info" showIcon banner title="Nothing recorded in this scope yet." />}
              {display === "map" ? (
                <div className="mp-map">
                  <div className="cv-wrap">
                    <ProofCanvas
                      key={`${viewId ?? "none"}`}
                      ref={canvas}
                      nodes={nodes}
                      edges={edges}
                      cyclic={cycles.length > 0}
                      direction={req.direction}
                      pinned={pinned}
                      selected={sel}
                      related={related}
                      onSelect={select}
                      menu={proofMenu}
                      onMove={(id, pos) => setPins((p) => ({ ...p, [id]: pos }))}
                      onExpand={req.depth < DEPTH_MAX ? expand : undefined}
                      onConnectRequest={(c) => {
                        setConnectRequest(c);
                        setRightTab("details");
                      }}
                      onLayoutMode={setLayoutMode}
                      summary={summary}
                    />
                    <ProofLegend fallback={layoutMode === "fallback"} />
                    <CanvasControls
                      label="Proof map controls"
                      onZoomIn={() => canvas.current?.zoomIn()}
                      onZoomOut={() => canvas.current?.zoomOut()}
                      onFit={() => canvas.current?.fit()}
                      onRelayout={() => canvas.current?.relayout()}
                    >
                      {pinCount > 0 && (
                        <CanvasButton
                          label={`Unpin ${pinCount} ${pinCount === 1 ? "box" : "boxes"}: let the layout place every box again`}
                          icon={<PushpinOutlined />}
                          text={<span className="num">{pinCount}</span>}
                          onClick={() => setPins(Object.fromEntries(Object.keys(pinned).map((id) => [id, null])))}
                        />
                      )}
                    </CanvasControls>
                  </div>
                </div>
              ) : (
                <ProofTable nodes={nodes} edges={edges} byId={nodeMap} selected={sel} onSelect={(id) => select(id)} menu={proofMenu} />
              )}
            </>
          )}
        </div>
      </div>
    </Workspace>
  );
}

function nodeLabel(n: ProofNode | undefined, fallback: string) {
  return n ? `${KIND_WORDS[n.kind]} ${n.label.slice(0, 40)}` : fallback;
}

function proofError(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 501) return "The proof map service is not available yet.";
    if (e.status === 404) return "No such record in this proceeding.";
    return e.message;
  }
  return e instanceof Error ? e.message : "Could not load the proof map.";
}
