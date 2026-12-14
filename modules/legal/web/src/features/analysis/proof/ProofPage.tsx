import { ExclamationCircleOutlined, ExpandOutlined, PushpinOutlined, ReloadOutlined, SaveOutlined } from "@ant-design/icons";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Result, Segmented, Skeleton } from "antd";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { api, ApiError, type Proceeding } from "@caseorg/api-client/api";
import { Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { SourcePane, useSourceParams } from "@caseorg/viewers/SourcePane";
import { lastKeys, readLast } from "../../lastOpened";
import "../analysis.css";
import { ArgdownMenu } from "./argdown/ArgdownMenu";
import {
  configParams,
  DEPTH_DEFAULT,
  DEPTH_MAX,
  proofApi,
  proofKeys,
  proofSearch,
  readRequest,
  requestConfig,
  type LayoutDirection,
  type ProofView,
  type ScopeKind,
} from "./api";
import type { LayoutMode } from "./layout";
import { KIND_WORDS } from "./nodes";
import { ProofCanvas, type ProofCanvasHandle } from "./ProofCanvas";
import { ProofInspector } from "./ProofInspector";
import { ProofScopePanel, type StepRow } from "./ProofScopePanel";
import { ProofTable } from "./ProofTable";
import { useProofMenu } from "./proofMenus";
import type { ProofNode } from "./types";
import "./proof.css";

type RightTab = "details" | "source";
type Pos = { x: number; y: number };

/**
 * Proof and argument map.
 * Left: allegation → elements, arguments, reasoning steps; display options; saved proof views.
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
  const { message } = AntApp.useApp();
  const req = useMemo(() => readRequest(params), [params]);
  const claim = params.get("claim") ?? undefined;
  const viewId = Number(params.get("view")) || undefined;
  const sel = params.get("sel") ?? null;
  const [rightTab, setRightTab] = useState<RightTab>(source.label ? "source" : "details");
  const [display, setDisplay] = useState<"map" | "table">("map");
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
  const views = useQuery({ queryKey: proofKeys.views(code), queryFn: () => proofApi.views(code), enabled: ready, retry: false });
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

  // Entered with no scope (and no saved view to read): start from the allegation last opened in the claims
  // workbench, else the first with reasoning steps, else the first. Only once per case, so clearing the scope
  // later is respected.
  const settled = useRef<string>(undefined);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  useEffect(() => {
    if (req.scope || viewId) settled.current = code;
    if (settled.current === code || !claims.data?.length) return;
    settled.current = code;
    const rows = claims.data;
    // Applied only if the user has not chosen a scope or view meanwhile (and the page is still open).
    const pick = (local: string) => {
      if (!mounted.current) return;
      setParams((prev) => (readRequest(prev).scope || prev.get("view") ? prev : withClaim(prev, local)), { replace: true });
    };
    const last = readLast(lastKeys.claim(code));
    if (last && rows.some((r) => r.local_id === last)) return pick(last);
    void (async () => {
      for (const r of rows.slice(0, 25)) {
        const found = await qc
          .fetchQuery({ queryKey: proofKeys.inferences(code, r.local_id), queryFn: () => proofApi.inferences(code, r.local_id) })
          .catch(() => []);
        if (found.length) return pick(r.local_id);
      }
      pick(rows[0].local_id);
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [req.scope, viewId, claims.data, code]);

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
    onOpenSource: (s) => openSource(s),
  });

  // Records named by the selected step's review prompts, outlined on the canvas.
  const related = useMemo(() => {
    const n = sel ? nodeMap.get(sel) : undefined;
    return new Set(n ? n.flags.flatMap((f) => f.refs) : []);
  }, [sel, nodeMap]);

  // Reader keys written in the same URL update as anything else (two setParams in one tick do not compose).
  const sourceKeys = (s: { label: string; version: number; page: number | null; anchor: number }) => ({
    source: s.label,
    v: String(s.version),
    page: String(s.page ?? 1),
    anchor: String(s.anchor),
  });
  function openSource(s: { label: string; version: number; page: number | null; anchor: number }) {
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

  // ---- saved proof views (presentation only) ----
  const saveView = useMutation({
    mutationFn: async (name?: string) => {
      const config = requestConfig(req);
      if (!config) throw new Error("Choose an allegation, element, argument or reasoning step first.");
      const positions = canvas.current?.positions() ?? [];
      const current = views.data?.find((v) => v.id === viewId);
      const view =
        name || !current
          ? await proofApi.createView(code, name || `${data?.scope.label ?? "Proof map"} · layout`, config)
          : await proofApi.updateView(code, current.id, { revision: current.revision, config });
      if (positions.length) await proofApi.savePositions(code, view.id, positions);
      return view;
    },
    onSuccess: (view) => {
      qc.invalidateQueries({ queryKey: proofKeys.views(code) });
      qc.invalidateQueries({ queryKey: proofKeys.all(code) });
      update({ view: String(view.id) });
      message.success(`Saved the layout in “${view.name}”.`);
    },
    onError: (e: Error) =>
      message.error(e instanceof ApiError && e.status === 409 ? "This view changed elsewhere. Reopen it and try again." : e.message),
  });
  const renameView = useMutation({
    mutationFn: ({ v, name }: { v: ProofView; name: string }) => proofApi.updateView(code, v.id, { revision: v.revision, name }),
    onSuccess: () => qc.invalidateQueries({ queryKey: proofKeys.views(code) }),
    onError: (e: Error) => message.error(e.message),
  });
  const deleteView = useMutation({
    mutationFn: (v: ProofView) => proofApi.deleteView(code, v.id),
    onSuccess: (_r, v) => {
      qc.invalidateQueries({ queryKey: proofKeys.views(code) });
      if (v.id === viewId) update({ view: undefined });
    },
    onError: (e: Error) => message.error(e.message),
  });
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

  if (proceedings.isSuccess && !proceeding) {
    return <Result status="404" title="Proceeding not found" subTitle={`There is no proceeding with code ${code}.`} />;
  }

  // Reasoning steps in the left panel: the list endpoint, else the steps on the map.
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
  const kinds = new Set(nodes.map((n) => n.kind));
  const summary = `Proof map${data ? ` for ${data.scope.label}` : ""}: ${nodes.length} records and ${edges.length} connections. The Table view lists the same records for keyboard and screen reader use.`;
  const errorText = proof.isError ? proofError(proof.error) : null;

  return (
    <Workspace
      id="analysis-proof"
      limits={{ left: { def: 300, max: 480 }, right: { def: 440, min: 320, max: 900 } }}
      reveal={{
        right: [source.label, source.anchor, sel, connectRequest && `${connectRequest.source}>${connectRequest.target}`]
          .filter(Boolean)
          .join("|") || undefined,
      }}
      left={{
        label: "Scope",
        title: "Scope",
        content: (
          <ProofScopePanel
            req={req}
            claim={claim}
            claims={claims.data}
            elements={elements.data}
            args={args.data}
            steps={stepRows}
            stepsNote={stepsNote}
            onMap={onMap}
            selected={sel}
            onClaim={(c) => {
              setPins({});
              update({ claim: c, element: undefined, argument: undefined, inference: undefined, sel: undefined, view: undefined });
            }}
            onScope={setScope}
            onSelectNode={(id) => select(id)}
            onChallenges={(on) => update({ challenges: on ? undefined : "0" })}
            onDepth={(d) => update({ depth: d === DEPTH_DEFAULT ? undefined : String(d) })}
            onDirection={(d: LayoutDirection) => update({ dir: d === "RIGHT" ? "right" : undefined })}
            views={views.data}
            viewId={viewId}
            saving={saveView.isPending}
            onOpenView={openView}
            onCloseView={() => update({ view: undefined })}
            onSaveView={(name) => saveView.mutate(name)}
            onRenameView={(v, name) => renameView.mutate({ v, name })}
            onDeleteView={(v) => deleteView.mutate(v)}
          />
        ),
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
                onSelect={(id) => select(id)}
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
        <Toolbar>
          <span className="an-tb-title">Proof map</span>
          {data && (
            <span className="an-tb-claim cl-meta" title={data.scope.label}>
              {scopeWords(data.scope.kind)} {data.scope.local_id ?? ""} · {data.scope.label}
            </span>
          )}
          <Segmented
            size="small"
            aria-label="Show as"
            value={display}
            onChange={(v) => setDisplay(v as "map" | "table")}
            options={[
              { value: "map", label: "Map" },
              { value: "table", label: "Table" },
            ]}
          />
          {display === "map" && (
            <>
              <Button size="small" icon={<ExpandOutlined />} onClick={() => canvas.current?.fit()}>
                Fit
              </Button>
              <Button size="small" icon={<ReloadOutlined />} onClick={() => canvas.current?.relayout()}>
                Re-layout
              </Button>
              <Segmented
                size="small"
                aria-label="Layout direction"
                value={req.direction}
                onChange={(v) => update({ dir: v === "RIGHT" ? "right" : undefined })}
                options={[
                  { value: "DOWN", label: "Down" },
                  { value: "RIGHT", label: "Right" },
                ]}
              />
              {pinCount > 0 && (
                <Button
                  size="small"
                  icon={<PushpinOutlined />}
                  title="Let the layout place every box again"
                  onClick={() => setPins(Object.fromEntries(Object.keys(pinned).map((id) => [id, null])))}
                >
                  Unpin {pinCount}
                </Button>
              )}
              <Button
                size="small"
                icon={<SaveOutlined />}
                disabled={!data || saveView.isPending}
                loading={saveView.isPending}
                title={viewId ? "Save positions in the open proof view" : "Save positions in a new proof view"}
                onClick={() => saveView.mutate(undefined)}
              >
                Save layout
              </Button>
            </>
          )}
          <ArgdownMenu code={code} scope={req.scope} />
          {data?.truncated && (
            <span className="mp-truncated" role="status">
              <ExclamationCircleOutlined aria-hidden /> Showing the closest records only. Narrow the scope or the chain depth to see the rest.
            </span>
          )}
        </Toolbar>
        <div className="an-body mp-body">
          {!req.scope ? (
            <div className="mp-empty">
              <p>Choose an allegation under Scope, then narrow it to an element, an argument or one reasoning step.</p>
              <p className="an-note">
                The proof map shows what must be established, the evidence and propositions relied on, the reasoning steps
                that connect them (with their premise groups), and how each step is challenged. It records reasoning; it
                does not decide anything.
              </p>
            </div>
          ) : proof.isPending ? (
            <Skeleton active style={{ padding: 16 }} />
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
                  <p className="mp-legend">
                    {legend(kinds)} Lines: premise groups are labelled with their letter and kind — jointly required solid,
                    any one of dashed, context dotted; concludes thick solid; challenges long-dashed with their kind;
                    sources dash-dot with their direction. Arrows point the recorded way. Drag a box to pin it; drag from a
                    box's edge handle to another box to propose a step, premise or challenge (a form opens on the right).
                    {layoutMode === "fallback" && " The simple fallback layout is in use."}
                  </p>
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

function withClaim(prev: URLSearchParams, claim: string) {
  const next = new URLSearchParams(prev);
  next.set("claim", claim);
  return next;
}

function scopeWords(kind: string) {
  return ({ claim: "Allegation", element: "Element", argument: "Argument", inference: "Reasoning step" } as Record<string, string>)[kind] ?? kind;
}

function nodeLabel(n: ProofNode | undefined, fallback: string) {
  return n ? `${KIND_WORDS[n.kind]} ${n.label.slice(0, 40)}` : fallback;
}

function legend(kinds: Set<string>) {
  const parts: string[] = [];
  if (kinds.has("use") || kinds.has("anchor")) parts.push("source passage — box with a folded corner");
  if (kinds.has("prop")) parts.push("proposition — plain box");
  if (kinds.has("inference")) parts.push("reasoning step — double outline with cut corners");
  if (kinds.has("element")) parts.push("element — thick top and bottom rules");
  if (kinds.has("claim")) parts.push("allegation — heavy outline");
  if (kinds.has("argument")) parts.push("argument — side bar (opposing: dashed)");
  if (kinds.has("challenge")) parts.push("challenge — dashed outline");
  if (kinds.has("pin")) parts.push("authority — box with a side rule");
  return parts.length ? `Boxes: ${parts.join(" · ")}. Every box also names its kind.` : "";
}

function proofError(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 501) return "The proof map service is not available yet.";
    if (e.status === 404) return "No such record in this proceeding.";
    return e.message;
  }
  return e instanceof Error ? e.message : "Could not load the proof map.";
}
