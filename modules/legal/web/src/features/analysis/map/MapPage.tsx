import { ExclamationCircleOutlined, ExpandOutlined, ReloadOutlined } from "@ant-design/icons";
import { keepPreviousData, useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App as AntApp, Button, Result, Segmented, Select, Skeleton } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { api, ApiError, type Proceeding } from "@caseorg/api-client/api";
import { Toolbar } from "@caseorg/ui/shell/parts";
import { Workspace } from "@caseorg/ui/shell/Workspace";
import { SourcePane, useSourceParams } from "@caseorg/viewers/SourcePane";
import { apiDelete } from "../../claims/legalApi";
import { graphApi, graphSearch, type GraphEdge, type GraphNode, type GraphPosition, type GraphRequest, type GraphView } from "../api";
import "../analysis.css";
import { MapCanvas, type MapCanvasHandle } from "./MapCanvas";
import { MapFilters } from "./MapFilters";
import { MapInspector, type PathState } from "./MapInspector";
import { MapTable } from "./MapTable";
import { useMapMenu } from "./mapMenus";
import { configRequest, KIND_LABEL, readRequest, writeRequest } from "./model";

type RightTab = "details" | "source";
const NO_POSITIONS: Record<string, GraphPosition> = {};

/**
 * Relationship map.
 * Left: starting points, cases, filters, saved views · centre: Cytoscape map or its table · right: details or source.
 * URL: /c/:code/analysis/map?root=incident:3&compare=C2&mode=union&depth=1&family=…&review=…&rejected=1&view=…&sel=…
 * (plus the reader's ?source=&v=&page=&anchor=).
 */
export function MapPage() {
  const { code = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const source = useSourceParams();
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const req = useMemo(() => readRequest(params), [params]);
  const viewId = Number(params.get("view")) || undefined;
  const sel = params.get("sel") ?? undefined;
  const [rightTab, setRightTab] = useState<RightTab>(source.label ? "source" : "details");
  const [display, setDisplay] = useState<"map" | "table">("map");
  const [path, setPath] = useState<PathState>();
  const [pathFrom, setPathFrom] = useState<string>();
  const [pathTo, setPathTo] = useState<string>();
  const [pins, setPins] = useState<Record<string, boolean>>({});
  const canvas = useRef<MapCanvasHandle>(null);

  const proceedings = useQuery({ queryKey: ["proceedings"], queryFn: () => api<Proceeding[]>("proceedings") });
  const proceeding = proceedings.data?.find((p) => p.code === code);
  const incidents = useQuery({
    queryKey: ["incidents", code],
    queryFn: () => graphApi.incidents(code),
    enabled: !!proceeding,
  });
  // Incidents of compared cases (an incident belongs to one case), for starting points and path targets.
  const compareIncidents = useQueries({
    queries: req.compare.map((c) => ({
      queryKey: ["incidents", c],
      queryFn: () => graphApi.incidents(c),
      enabled: !!proceeding,
    })),
  });
  const incidentChoices = [
    ...(incidents.data ?? []).map((i) => ({ value: `incident:${i.id}`, label: `${i.local_id} · ${i.label}` })),
    ...compareIncidents.flatMap((q, k) =>
      (q.data ?? []).map((i) => ({ value: `incident:${i.id}`, label: `${req.compare[k]} ${i.local_id} · ${i.label}` })),
    ),
  ];
  const views = useQuery({ queryKey: ["graph-views", code], queryFn: () => graphApi.views(code), enabled: !!proceeding });
  const graph = useQuery({
    queryKey: ["graph", code, graphSearch(req, viewId)],
    queryFn: () => graphApi.graph(code, req, viewId),
    enabled: !!proceeding && (req.roots.length > 0 || !!viewId),
    placeholderData: keepPreviousData,
  });

  useEffect(() => {
    if (source.label) setRightTab("source");
  }, [source.label, source.anchor]);

  // No starting point and no saved view: start from the first incident, as if added under Starting points. Only
  // once per case, so removing every starting point later leaves the map empty as chosen.
  const settled = useRef<string>(undefined);
  useEffect(() => {
    if (req.roots.length || viewId) settled.current = code;
    if (settled.current === code || !incidents.data?.length) return;
    settled.current = code;
    const first = `incident:${incidents.data[0].id}`;
    setParams((prev) => (prev.getAll("root").length || prev.get("view") ? prev : writeRequest(prev, { ...readRequest(prev), roots: [first] })), {
      replace: true,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [req.roots.length, viewId, incidents.data, code]);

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
  function setRequest(next: GraphRequest, extra: Record<string, string | undefined> = {}) {
    setParams((prev) => {
      const out = writeRequest(prev, next);
      for (const [k, v] of Object.entries(extra)) {
        if (v === undefined) out.delete(k);
        else out.set(k, v);
      }
      return out;
    });
  }
  function select(id: string | undefined) {
    update({ sel: id });
    if (id) setRightTab("details");
  }

  // What is drawn: the neighbourhood plus any path found (paths may reach beyond it).
  const { nodes, edges, nodeMap, edgeMap } = useMemo(() => {
    const nodeMap = new Map<string, GraphNode>();
    const edgeMap = new Map<string, GraphEdge>();
    for (const n of [...(graph.data?.nodes ?? []), ...(path?.result?.nodes ?? [])]) if (!nodeMap.has(n.id)) nodeMap.set(n.id, n);
    for (const e of [...(graph.data?.edges ?? []), ...(path?.result?.edges ?? [])])
      if (!edgeMap.has(e.id) && nodeMap.has(e.source) && nodeMap.has(e.target)) edgeMap.set(e.id, e);
    return { nodes: [...nodeMap.values()], edges: [...edgeMap.values()], nodeMap, edgeMap };
  }, [graph.data, path?.result]);

  const savedPositions = graph.data?.positions ?? NO_POSITIONS;
  const pinned = useMemo(
    () => new Set(nodes.filter((n) => pins[n.id] ?? savedPositions[n.id]?.pinned).map((n) => n.id)),
    [nodes, pins, savedPositions],
  );
  const activePath = path?.result?.paths[path.active];
  const pathIds = useMemo(
    () => new Set(activePath ? [...activePath.nodes, ...activePath.hops.map((h) => h.edge)] : []),
    [activePath],
  );
  const showCases = (graph.data?.cases.length ?? 0) > 1 || req.compare.length > 0;

  const findPath = useMutation({
    mutationFn: ({ from, to }: { from: string; to: string }) => graphApi.paths(code, from, to, req),
    onMutate: ({ from, to }) => {
      setPath({ from, to, active: 0 });
      setRightTab("details");
    },
    onSuccess: (result, { from, to }) => setPath({ from, to, result, active: 0 }),
    onError: (e: Error, { from, to }) =>
      setPath({ from, to, active: 0, error: e instanceof ApiError && e.status === 404 ? e.message : `Could not search: ${e.message}` }),
  });

  // ---- saved views ----
  const saveView = useMutation({
    mutationFn: async (name?: string) => {
      const config = req;
      const positions = canvas.current?.positions() ?? [];
      const current = views.data?.find((v) => v.id === viewId);
      const view =
        name || !current
          ? await graphApi.createView(code, name || "Untitled view", config)
          : await graphApi.updateView(code, current.id, { revision: current.revision, config });
      await graphApi.savePositions(code, view.id, positions);
      return view;
    },
    onSuccess: (view) => {
      qc.invalidateQueries({ queryKey: ["graph-views", code] });
      qc.invalidateQueries({ queryKey: ["graph", code] });
      update({ view: String(view.id) });
      message.success(`Saved “${view.name}”.`);
    },
    onError: (e: Error) =>
      message.error(e instanceof ApiError && e.status === 409 ? "This view changed elsewhere. Reopen it and try again." : e.message),
  });
  const renameView = useMutation({
    mutationFn: ({ v, name }: { v: GraphView; name: string }) => graphApi.updateView(code, v.id, { revision: v.revision, name }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["graph-views", code] }),
    onError: (e: Error) => message.error(e.message),
  });
  const deleteView = useMutation({
    mutationFn: (v: GraphView) => apiDelete(`proceedings/${code}/analysis/graph-views/${v.id}`),
    onSuccess: (_r, v) => {
      qc.invalidateQueries({ queryKey: ["graph-views", code] });
      if (v.id === viewId) update({ view: undefined });
    },
    onError: (e: Error) => message.error(e.message),
  });
  function openView(v: GraphView) {
    setPins({});
    setPath(undefined);
    setRequest(configRequest(v.config), { view: String(v.id), sel: undefined });
  }

  const nodeActions = {
    onExpand: (id: string) => setRequest({ ...req, roots: [...req.roots, id] }),
    onRemoveRoot: (id: string) => setRequest({ ...req, roots: req.roots.filter((r) => r !== id) }),
    onFindFrom: (id: string) => {
      setPathFrom(id);
      setPathTo(undefined);
    },
    onUnpin: (id: string) => setPins((p) => ({ ...p, [id]: false })),
  };
  const mapMenu = useMapMenu({ nodes: nodeMap, edges: edgeMap, roots: req.roots, pinned, onSelect: select, ...nodeActions });

  if (proceedings.isSuccess && !proceeding) {
    return <Result status="404" title="Proceeding not found" subTitle={`There is no proceeding with code ${code}.`} />;
  }

  const hasRoots = req.roots.length > 0 || !!viewId;
  const selectedNode = sel ? nodeMap.get(sel) : undefined;
  const summary = `Relationship map: ${nodes.length} records and ${edges.length} connections. The Table view lists the same records for keyboard and screen reader use.`;
  const targetOptions = [
    ...nodes.filter((n) => n.id !== pathFrom).map((n) => ({ value: n.id, label: `${KIND_LABEL[n.kind]}: ${n.label}` })),
    ...incidentChoices
      .filter((i) => !nodeMap.has(i.value))
      .map((i) => ({ value: i.value, label: `Incident: ${i.label}` })),
  ];

  return (
    <Workspace
      id="analysis-map"
      limits={{ left: { def: 300, max: 480 }, right: { def: 420, min: 320, max: 900 } }}
      reveal={{ right: [source.label, source.anchor, sel, path?.to].filter(Boolean).join("|") || undefined }}
      left={{
        label: "Filters",
        title: "Filters",
        content: (
          <MapFilters
            req={req}
            onChange={(next) => setRequest(next)}
            nodes={nodeMap}
            selected={sel}
            onSelectNode={(id) => select(id)}
            incidents={incidentChoices}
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
              <MapInspector
                code={code}
                selected={sel}
                nodes={nodeMap}
                edges={edgeMap}
                visibleEdges={edges}
                roots={req.roots}
                pinned={pinned}
                path={path}
                onSelect={select}
                {...nodeActions}
                onPathActive={(i) => setPath((p) => (p ? { ...p, active: i } : p))}
                onClearPath={() => setPath(undefined)}
              />
            ),
          },
          { key: "source", label: "Source", children: <SourcePane code={code} /> },
        ],
        activeTab: rightTab,
        onTabChange: (k) => setRightTab(k as RightTab),
      }}
    >
      <div className="an-centre">
        <Toolbar>
          <span className="an-tb-title">Relationship map</span>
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
            </>
          )}
          {pathFrom ? (
            <span className="mp-pathbar">
              <span className="cl-meta">Path from</span>
              <span className="mp-pathfrom" title={nodeMap.get(pathFrom)?.label ?? pathFrom}>
                {nodeMap.get(pathFrom)?.label ?? pathFrom}
              </span>
              <span className="cl-meta">to</span>
              <Select
                size="small"
                showSearch
                optionFilterProp="label"
                placeholder="Choose a record"
                aria-label="Find path to"
                style={{ width: 220 }}
                value={pathTo}
                onChange={(v: string) => setPathTo(v)}
                options={targetOptions}
              />
              <Button
                size="small"
                type="primary"
                disabled={!pathTo}
                loading={findPath.isPending}
                onClick={() => pathTo && findPath.mutate({ from: pathFrom, to: pathTo })}
              >
                Find
              </Button>
              <Button size="small" type="text" onClick={() => setPathFrom(undefined)}>
                Cancel
              </Button>
            </span>
          ) : (
            <Button
              size="small"
              disabled={!selectedNode}
              title={selectedNode ? undefined : "Select a record first"}
              onClick={() => selectedNode && setPathFrom(selectedNode.id)}
            >
              Find path
            </Button>
          )}
          {graph.data?.truncated && (
            <span className="mp-truncated" role="status">
              <ExclamationCircleOutlined aria-hidden /> Showing the closest records only. Narrow the filters to see the rest.
            </span>
          )}
        </Toolbar>
        <div className="an-body mp-body">
          {!hasRoots ? (
            <div className="mp-empty">
              <p>Choose a starting point: add an incident under Filters, or open a saved view.</p>
              <p className="an-note">The map starts small and grows one step at a time; select a record and choose Expand.</p>
            </div>
          ) : graph.isPending ? (
            <Skeleton active style={{ padding: 16 }} />
          ) : graph.isError ? (
            <Alert type="error" showIcon banner title={(graph.error as Error).message} />
          ) : (
            <>
              {nodes.length === 0 && (
                <Alert type="info" showIcon banner title="Nothing to show within these filters." />
              )}
              <div className="mp-map" hidden={display !== "map"}>
                <MapCanvas
                  key={viewId ?? "none"}
                  ref={canvas}
                  nodes={nodes}
                  edges={edges}
                  positions={savedPositions}
                  pinned={pinned}
                  selected={sel}
                  path={pathIds}
                  showCases={showCases}
                  onSelect={select}
                  onMove={(id) => setPins((p) => ({ ...p, [id]: true }))}
                  summary={summary}
                  menu={mapMenu}
                />
                <p className="mp-legend">
                  Shapes: incident rounded box · event circle · source passage tag · evidence use slanted box · allegation
                  hexagon · element barrel · proposition box · party octagon · authority star. Double border: starting
                  point. Lines: solid reviewed or recorded · dashed proposed · dotted rejected; arrows point the recorded
                  way. Thick outline: on the selected path. Drag a record to pin it.
                </p>
              </div>
              {display === "table" && (
                <MapTable nodes={nodes} edges={edges} byId={nodeMap} selected={sel} path={pathIds} onSelect={select} menu={mapMenu} />
              )}
            </>
          )}
        </div>
        {mapMenu.menu}
      </div>
    </Workspace>
  );
}
