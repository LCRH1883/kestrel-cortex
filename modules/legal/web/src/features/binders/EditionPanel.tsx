import { WarningOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Checkbox, Input, InputNumber, Modal, Popconfirm, Radio, Select, Space, Table, Tooltip, Typography } from "antd";
import { useEffect, useState, type ReactNode } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api, apiUrl, csrfHeader } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { exApi, exKeys, exportUrl } from "../analysis/exports/api";
import { PackAnalysisExports } from "./PackAnalysisExports";
import { selectableRow, withMenu } from "./rows";
import {
  LEAF_KIND_LABEL,
  readerUrl,
  type BinderRow,
  type EditionDetail,
  type EditionSummary,
  type IndexRow,
  type LeafKind,
} from "./types";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";

export function useEditionRefresh(code: string, editionId: number | null) {
  const qc = useQueryClient();
  return () => {
    qc.invalidateQueries({ queryKey: ["binder-edition", code, editionId] });
    qc.invalidateQueries({ queryKey: ["binders", code] });
    qc.invalidateQueries({ queryKey: ["binder-resolve", code] });
  };
}

export function StatusDot({ frozen }: { frozen: boolean }) {
  return (
    <span className="u4-status-dot">
      <span className={`dot ${frozen ? "u4-dot-frozen" : "u4-dot-draft"}`} aria-hidden />
      {frozen ? "Frozen" : "Draft"}
    </span>
  );
}

export function location(r: { volume: number; tab: string; leaf: number }) {
  return `Vol ${r.volume} · Tab ${r.tab || "–"} · leaf ${r.leaf}`;
}

/** Centre: the edition's leaf map as a dense table. */
export function LeafMap({
  code,
  edition,
  selected,
  onSelect,
  menuFor,
}: {
  code: string;
  edition: EditionDetail;
  selected: number | null;
  onSelect: (leafId: number) => void;
  /** The context menu of one leaf (right-click, ContextMenu key or Shift+F10 on the row). */
  menuFor: (r: IndexRow) => ContextMenuItem[];
}) {
  const rowMenu = useContextMenuAt();
  return (
    <>
      <Table<IndexRow>
        className="u4-table"
        size="small"
        rowKey="leaf_id"
        dataSource={edition.leaves}
        pagination={edition.leaves.length > 100 ? { pageSize: 100, size: "small" } : false}
        aria-label={`Leaf map of edition ${edition.number}`}
        locale={{ emptyText: edition.frozen ? "No leaves." : "No leaves yet. Map them in the right panel (Add)." }}
        onRow={(r) => withMenu(selectableRow(r.leaf_id === selected, () => onSelect(r.leaf_id)), rowMenu.bind(() => menuFor(r)))}
        columns={[
          { title: "Vol", dataIndex: "volume", className: "mono", width: 48 },
          { title: "Tab", dataIndex: "tab", className: "mono", width: 48 },
          { title: "Leaf", dataIndex: "leaf", className: "mono", width: 56 },
          {
            title: "Printed",
            dataIndex: "printed_label",
            className: "mono",
            width: 68,
            render: (v: string) => v || <span className="muted">–</span>,
          },
          {
            title: "Source",
            key: "source",
            width: 180,
            ellipsis: true,
            render: (_, r) =>
              r.evidence_label ? (
                <>
                  {r.sharing_problem && (
                    <Tooltip title={`${r.sharing_problem} Freezing is refused until it is cleared or the leaf removed.`}>
                      <span className="u4-amber" aria-label={`Not cleared: ${r.sharing_problem}`}>
                        <WarningOutlined />{" "}
                      </span>
                    </Tooltip>
                  )}
                  <RefLink to={readerUrl(code, r.evidence_label, r.version, r.source_page)} title="Open this page in the reader">
                    <span className="mono">
                      {r.evidence_label} v{r.version}
                      {r.alias && <span className="muted"> · {r.alias}</span>}
                    </span>
                  </RefLink>
                </>
              ) : r.available ? (
                <span className="muted">–</span>
              ) : (
                <span className="u4-amber">Not available here</span>
              ),
          },
          {
            title: "Page",
            dataIndex: "source_page",
            className: "mono",
            width: 52,
            render: (v: number | null, r) =>
              v == null ? (
                <span className="muted">–</span>
              ) : r.evidence_label ? (
                <RefLink to={readerUrl(code, r.evidence_label, r.version, v)} title="Open this page in the reader">
                  {v}
                </RefLink>
              ) : (
                v
              ),
          },
          {
            title: "Document",
            key: "title",
            ellipsis: true,
            render: (_, r) =>
              r.kind === "source" ? (
                <>
                  {r.title && r.evidence_label ? (
                    <RefLink to={evidenceUrl(code, r.evidence_label)} title="Open the evidence details">
                      {r.title}
                    </RefLink>
                  ) : (
                    r.title
                  )}
                  {r.note && <span className="muted"> · {r.note}</span>}
                </>
              ) : (
                <span className="muted">
                  {LEAF_KIND_LABEL[r.kind]}
                  {r.note ? ` · ${r.note}` : ""}
                </span>
              ),
          },
        ]}
      />
      {rowMenu.menu}
    </>
  );
}

/** Right: one leaf of the shown edition. */
export function LeafDetails({
  code,
  edition,
  leaf,
  onFindElsewhere,
  onRemoved,
}: {
  code: string;
  edition: EditionDetail;
  leaf: IndexRow;
  onFindElsewhere: (q: string) => void;
  onRemoved: () => void;
}) {
  const navigate = useNavigate();
  const { message } = App.useApp();
  const refresh = useEditionRefresh(code, edition.id);
  const remove = useMutation({
    mutationFn: () => api(`proceedings/${code}/binder-editions/${edition.id}/leaves/${leaf.leaf_id}`, { method: "DELETE" }),
    onSuccess: () => {
      refresh();
      onRemoved();
    },
    onError: (e) => message.error(String((e as Error).message)),
  });

  return (
    <>
      <div className="u4-sec-title">
        <strong className="num">Leaf {leaf.leaf}</strong>
        <span className="muted">
          {edition.binder.title} · edition <span className="num">{edition.number}</span>
        </span>
      </div>
      <PropertyList>
        <Prop label="Location">
          <span className="mono">{location(leaf)}</span>
        </Prop>
        <Prop label="Printed label">{leaf.printed_label ? <span className="mono">{leaf.printed_label}</span> : null}</Prop>
        <Prop label="Type">{LEAF_KIND_LABEL[leaf.kind]}</Prop>
        {leaf.kind === "source" && (
          <>
            <Prop label="Source">
              {leaf.evidence_label ? (
                <RefLink to={readerUrl(code, leaf.evidence_label, leaf.version, leaf.source_page)} title="Open this page in the reader">
                  <span className="mono">
                    {leaf.evidence_label} v{leaf.version}
                  </span>
                </RefLink>
              ) : leaf.available ? null : (
                <span className="u4-amber">Not available in this proceeding</span>
              )}
            </Prop>
            {leaf.alias && (
              <Prop label="Case label">
                {leaf.evidence_label ? (
                  <RefLink to={readerUrl(code, leaf.evidence_label, leaf.version, leaf.source_page)} title="Open this page in the reader">
                    <span className="mono">{leaf.alias}</span>
                  </RefLink>
                ) : (
                  <span className="mono">{leaf.alias}</span>
                )}
              </Prop>
            )}
            <Prop label="Document">
              {leaf.title && leaf.evidence_label ? (
                <RefLink to={evidenceUrl(code, leaf.evidence_label)} title="Open the evidence details">
                  {leaf.title}
                </RefLink>
              ) : (
                leaf.title || null
              )}
            </Prop>
            <Prop label="PDF page">
              {leaf.source_page != null && leaf.evidence_label ? (
                <RefLink to={readerUrl(code, leaf.evidence_label, leaf.version, leaf.source_page)} title="Open this page in the reader">
                  <span className="mono">{leaf.source_page}</span>
                </RefLink>
              ) : leaf.source_page != null ? (
                <span className="mono">{leaf.source_page}</span>
              ) : null}
            </Prop>
          </>
        )}
        {leaf.note && <Prop label="Note">{leaf.note}</Prop>}
      </PropertyList>
      <div className="u4-actions">
        {leaf.evidence_label && (
          <Button
            size="small"
            type="primary"
            onClick={() => navigate(readerUrl(code, leaf.evidence_label!, leaf.version, leaf.source_page))}
          >
            Open page
          </Button>
        )}
        {leaf.evidence_label && leaf.source_page != null && (
          <Button size="small" onClick={() => onFindElsewhere(`${leaf.evidence_label} p ${leaf.source_page}`)}>
            Find this page in other binders
          </Button>
        )}
        {!edition.frozen && (
          <Popconfirm title={`Remove leaf ${leaf.leaf}?`} okText="Remove" okButtonProps={{ danger: true }} onConfirm={() => remove.mutate()}>
            <Button size="small" danger loading={remove.isPending} aria-label={`Remove volume ${leaf.volume} leaf ${leaf.leaf}`}>
              Remove leaf
            </Button>
          </Popconfirm>
        )}
      </div>
      {edition.frozen && (
        <p className="muted u4-p">This edition is frozen: its leaf numbers never move. Changes go into a new edition.</p>
      )}
    </>
  );
}

interface BlockedExportItem {
  label: string;
  version: number | null;
  reason_code: string;
  reason: string;
  analysis_export?: string; // set when the source is cited by an analysis export in the pack
}

interface ExportPackError {
  status: number;
  detail: string;
  blocked_items?: BlockedExportItem[];
}

function ExportPackModal({
  open,
  code,
  edition,
  onClose,
}: {
  open: boolean;
  code: string;
  edition: EditionDetail;
  onClose: () => void;
}) {
  const { message } = App.useApp();
  const binderShareable = edition.binder.audience === "shareable";
  const [audience, setAudience] = useState<"private" | "shareable">("private");
  const [analysis, setAnalysis] = useState<string[]>([]);
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState<ExportPackError | null>(null);
  const exportsList = useQuery({ queryKey: exKeys.list(code), queryFn: () => exApi.list(code), enabled: open });

  // A private export never goes into a shareable pack: whatever was ticked is dropped from the request.
  const sendable = analysis.filter((id) => {
    const e = exportsList.data?.find((x) => x.local_id === id);
    return e && e.status === "ready" && e.binder_edition?.id === edition.id && (audience === "private" || e.audience === "shareable");
  });

  async function handleExport() {
    setExporting(true);
    setError(null);
    try {
      const res = await fetch(apiUrl(`proceedings/${code}/binder-editions/${edition.id}/export`), {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfHeader(),
        },
        body: JSON.stringify({ audience, analysis_snapshots: sendable }),
      });
      if (!res.ok) {
        let payload: ExportPackError = { status: res.status, detail: res.statusText || "Export failed." };
        try {
          const parsed = await res.json();
          payload = {
            status: res.status,
            detail: typeof parsed.detail === "string" ? parsed.detail : fieldErrors(parsed) || payload.detail,
            blocked_items: Array.isArray(parsed.blocked_items) ? parsed.blocked_items : undefined,
          };
        } catch {
          /* non-JSON error body */
        }
        setError(payload);
        return;
      }

      const blob = await res.blob();
      const cd = res.headers.get("Content-Disposition") ?? "";
      const match = cd.match(/filename="([^"]+)"/);
      const filename = match ? match[1] : `hearing-pack-${code}-ed${edition.number}-${audience}.zip`;
      const sha = res.headers.get("X-Pack-Manifest-Sha256") ?? "";

      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);

      const extra = sendable.length ? ` with ${sendable.length} analysis export${sendable.length === 1 ? "" : "s"}` : "";
      message.success(
        sha
          ? `Exported ${filename}${extra} (manifest ${sha.slice(0, 12)}…)`
          : `Exported ${filename}${extra}`,
      );
      onClose();
    } catch (err) {
      setError({ status: 0, detail: String((err as Error).message || err) });
    } finally {
      setExporting(false);
    }
  }

  return (
    <Modal
      open={open}
      title={`Export hearing pack · edition ${edition.number}`}
      okText={exporting ? "Building pack…" : "Download ZIP"}
      okButtonProps={{ loading: exporting }}
      cancelButtonProps={{ disabled: exporting }}
      onOk={handleExport}
      onCancel={() => {
        if (!exporting) {
          setError(null);
          onClose();
        }
      }}
      width={640}
      destroyOnHidden
    >
      <p style={{ marginTop: 0 }}>
        Builds a self-contained offline ZIP with pinned PDFs, SHA-256 manifest, integrity verifier (
        <span className="mono">verify_pack.py</span>), SQLite FTS5 search index, printable reverse index (HTML &amp; PDF),
        and localhost offline reader (<span className="mono">open_reader.py</span>).
      </p>
      <Radio.Group
        value={audience}
        onChange={(e) => {
          setAudience(e.target.value);
          setError(null);
        }}
        style={{ width: "100%", marginBottom: 12 }}
        aria-label="Pack audience"
      >
        <Space orientation="vertical" style={{ width: "100%" }}>
          <Radio value="private">
            <strong>Private hearing pack</strong> (default)
            <div className="muted" style={{ fontSize: 12 }}>
              Includes private leaf notes, aliases, and linked claims. Stamped PRIVATE — DO NOT DISTRIBUTE.
            </div>
          </Radio>
          <Radio value="shareable" disabled={!binderShareable}>
            <strong>Shareable court edition</strong>
            <div className="muted" style={{ fontSize: 12 }}>
              {binderShareable
                ? "Zero private notes, drafts, or privileged items. Every item is rechecked against shareable policy."
                : "Unavailable: this binder's audience is Private work product."}
            </div>
          </Radio>
        </Space>
      </Radio.Group>
      <PackAnalysisExports
        code={code}
        editionId={edition.id}
        audience={audience}
        selected={analysis}
        onChange={(next) => {
          setAnalysis(next);
          setError(null);
        }}
      />
      {error && <ExportProblem code={code} error={error} />}
    </Modal>
  );
}

/** DRF field errors ({"audience": ["…"]}) as one line. */
function fieldErrors(data: unknown): string {
  if (!data || typeof data !== "object") return "";
  return Object.entries(data as Record<string, unknown>)
    .map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(" ") : String(v)}`)
    .join(" ");
}

/** Why the pack was refused, in words: a 400 message, or (403) each blocked source and what cites it. */
function ExportProblem({ code, error }: { code: string; error: ExportPackError }) {
  const items = error.blocked_items ?? [];
  return (
    <div className="u4-pack-problem" role="alert" data-status={error.status}>
      <p className="warn-line">
        <span className="dot m-warn" aria-hidden />
        <span>
          {error.status === 403 ? "The pack was not built. " : error.status === 400 ? "The pack was not built: " : ""}
          {error.detail}
        </span>
      </p>
      {items.length > 0 && (
        <ul className="u4-plain u4-pack-blocked" aria-label="Blocked items">
          {items.map((item) => (
            <li key={`${item.analysis_export ?? ""}-${item.label}-v${item.version}`} className="warn-line">
              <span className="dot m-warn" aria-hidden />
              <span>
                <RefLink to={evidenceUrl(code, item.label)} title="Open the evidence details">
                  <span className="mono">
                    {item.label}
                    {item.version != null ? ` v${item.version}` : ""}
                  </span>
                </RefLink>
                {item.analysis_export && (
                  <>
                    {", cited by analysis export "}
                    <RefLink to={exportUrl(code, item.analysis_export)} title="Open this export">
                      <span className="id mono">{item.analysis_export}</span>
                    </RefLink>
                  </>
                )}
                : {item.reason || item.reason_code}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Right: the shown edition (manifest hash, freeze, print index) and its binder's edition actions. */
export function EditionDetails({
  code,
  edition,
  binder,
  onEditionCreated,
  exportRequested,
  onExportOpened,
}: {
  code: string;
  edition: EditionDetail;
  binder?: BinderRow;
  onEditionCreated: (editionId: number) => void;
  /** "Export hearing pack…" was chosen in a context menu for this edition. */
  exportRequested?: boolean;
  onExportOpened?: () => void;
}) {
  const { message } = App.useApp();
  const refresh = useEditionRefresh(code, edition.id);
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  // ?export=1 (from an analysis export's hearing-pack note) opens this dialog for the shown, frozen edition.
  const [exportOpen, setExportOpen] = useState(() => params.get("export") === "1");
  function closeExport() {
    setExportOpen(false);
    if (params.has("export")) {
      const p = new URLSearchParams(params);
      p.delete("export");
      setParams(p, { replace: true });
    }
  }
  useEffect(() => {
    if (!exportRequested) return;
    if (edition.frozen) setExportOpen(true);
    onExportOpened?.();
  }, [exportRequested, edition.frozen, onExportOpened]);
  // Why the last freeze of this edition was refused; kept on screen until the next try (a toast is gone too soon).
  const [freezeError, setFreezeError] = useState<{ editionId: number; message: string } | null>(null);
  const freeze = useMutation({
    mutationFn: (editionId: number) => api(`proceedings/${code}/binder-editions/${editionId}/freeze`, { method: "POST" }),
    onMutate: () => setFreezeError(null),
    onSuccess: () => {
      message.success("Edition frozen. Its map can no longer change.");
      refresh();
    },
    onError: (e, editionId) => setFreezeError({ editionId, message: (e as Error).message }),
  });
  const shownFreezeError = freezeError?.editionId === edition.id ? freezeError.message : null;
  const newEdition = useMutation({
    mutationFn: (copyFrom?: number) =>
      api<EditionSummary>(`proceedings/${code}/binders/${edition.binder.id}/editions`, {
        method: "POST",
        body: JSON.stringify({ copy_from: copyFrom ?? null }),
      }),
    onSuccess: (ed) => {
      qc.invalidateQueries({ queryKey: ["binders", code] });
      message.success(`Edition ${ed.number} created as a draft.`);
      onEditionCreated(ed.id);
    },
    onError: (e) => message.error((e as Error).message),
  });
  const latest = binder?.editions.at(-1);
  const b = edition.binder;
  const flagged = edition.leaves.filter((l) => l.sharing_problem);

  return (
    <>
      <PanelSection title="Edition">
        <div className="u4-sec-title">
          <strong>
            {b.title} · <span className="num">edition {edition.number}</span>
          </strong>
          <StatusDot frozen={edition.frozen} />
        </div>
        <PropertyList labelWidth={112}>
          <Prop label="Leaves">
            <span className="num">{edition.leaf_count}</span>
            {edition.volumes.length > 0 && (
              <span className="muted num">
                {" "}
                in volume{edition.volumes.length === 1 ? "" : "s"} {edition.volumes.join(", ")}
              </span>
            )}
          </Prop>
          {!edition.frozen && flagged.length > 0 && (
            <Prop label="Not cleared">
              <span className="u4-amber">
                <WarningOutlined />{" "}
                <span className="num">{flagged.length}</span> leaf{flagged.length === 1 ? "" : "s"} not cleared for
                sharing
              </span>
              <div className="muted">
                Freezing is refused until each copy is cleared for sharing in {code} (Evidence inbox) or its leaf is
                removed.
              </div>
            </Prop>
          )}
          <Prop label="Created">
            <span className="num">{formatDateTime(edition.created_at)}</span>
          </Prop>
          {edition.frozen && (
            <Prop label="Frozen">
              <span className="num">{formatDateTime(edition.frozen_at)}</span>
              {edition.frozen_by ? ` by ${edition.frozen_by}` : ""}
            </Prop>
          )}
          {edition.frozen && (
            <Prop label="Manifest SHA-256">
              <span className="mono u4-hash">{edition.manifest_sha256}</span>
              <Typography.Text copyable={{ text: edition.manifest_sha256, tooltips: ["Copy hash", "Copied"] }} />
            </Prop>
          )}
        </PropertyList>
        <div className="u4-actions">
          {!edition.frozen && (
            <Popconfirm
              title={`Freeze edition ${edition.number}?`}
              description="A frozen edition can't be edited. To change the map later, create a new edition."
              okText="Freeze"
              onConfirm={() => freeze.mutate(edition.id)}
            >
              <Button size="small" type="primary" loading={freeze.isPending} disabled={edition.leaf_count === 0}>
                Freeze edition
              </Button>
            </Popconfirm>
          )}
          <Button
            size="small"
            onClick={() => window.open(`/c/${code}/binders?print=${edition.id}`, "_blank", "noopener")}
            aria-label={`Print index of edition ${edition.number}`}
          >
            Print index
          </Button>
          {edition.frozen ? (
            <Button
              size="small"
              type="primary"
              onClick={() => setExportOpen(true)}
              aria-label={`Export hearing pack for edition ${edition.number}`}
            >
              Export hearing pack
            </Button>
          ) : (
            <Tooltip title="Freeze this edition before exporting a disconnected hearing pack.">
              <span>
                <Button size="small" disabled aria-label={`Export hearing pack for edition ${edition.number}`}>
                  Export hearing pack
                </Button>
              </span>
            </Tooltip>
          )}
        </div>
        {shownFreezeError && !edition.frozen && (
          <Alert
            type="error"
            showIcon
            closable
            onClose={() => setFreezeError(null)}
            title="This edition can't be frozen yet"
            description={
              <>
                {shownFreezeError}
                {/not cleared for sharing/.test(shownFreezeError) && (
                  <p className="u4-p">
                    A binder shared with the court may only print copies approved for sharing in {code}. Assign the
                    copy to {code} as shareable in the <RefLink to="/inbox">Evidence inbox</RefLink>, remove the
                    leaf, or keep this binder private.
                  </p>
                )}
              </>
            }
          />
        )}
        {edition.frozen && (
          <ExportPackModal open={exportOpen} code={code} edition={edition} onClose={closeExport} />
        )}
      </PanelSection>
      <PanelSection title="Binder">
        <PropertyList labelWidth={112}>
          <Prop label="Title">{b.title}</Prop>
          <Prop label="Purpose">{b.purpose || null}</Prop>
          <Prop label="Hearing">{b.hearing || null}</Prop>
          <Prop label="Audience">
            {b.audience === "private" ? (
              <>
                <span className="dot privileged" aria-hidden /> {b.audience_label}
              </>
            ) : (
              b.audience_label
            )}
          </Prop>
          <Prop label="Editions">
            <span className="num">{binder?.editions.length ?? "–"}</span>
          </Prop>
        </PropertyList>
        <div className="u4-actions">
          <Button size="small" loading={newEdition.isPending} onClick={() => newEdition.mutate(undefined)}>
            New edition
          </Button>
          {latest && latest.leaf_count > 0 && (
            <Button size="small" loading={newEdition.isPending} onClick={() => newEdition.mutate(latest.id)}>
              Copy edition {latest.number}
            </Button>
          )}
        </div>
      </PanelSection>
    </>
  );
}

export function Field({ label, htmlFor, children, wide }: { label: string; htmlFor: string; children: ReactNode; wide?: boolean }) {
  return (
    <div className={`u4-field${wide ? " u4-wide" : ""}`}>
      <label htmlFor={htmlFor}>{label}</label>
      {children}
    </div>
  );
}

/** Right (Add tab): map a leaf or a range of leaves of a draft edition. */
export function AddLeavesForm({ code, editionId, onAdded }: { code: string; editionId: number; onAdded: () => void }) {
  const [volume, setVolume] = useState<number | null>(1);
  const [tab, setTab] = useState("");
  const [first, setFirst] = useState<number | null>(null);
  const [last, setLast] = useState<number | null>(null);
  const [kind, setKind] = useState<LeafKind>("source");
  const [label, setLabel] = useState("");
  const [version, setVersion] = useState<number | null>(null);
  const [page, setPage] = useState<number | null>(1);
  const [printed, setPrinted] = useState("");
  const [note, setNote] = useState("");
  const [passage, setPassage] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const { message } = App.useApp();
  const add = useMutation({
    mutationFn: () =>
      api<EditionDetail>(`proceedings/${code}/binder-editions/${editionId}/leaves`, {
        method: "POST",
        body: JSON.stringify({
          volume,
          tab,
          leaf_start: first,
          leaf_end: last ?? first,
          kind,
          label: kind === "source" ? label : "",
          version: kind === "source" ? version : null,
          page_start: kind === "source" ? page : null,
          printed_label: printed,
          note,
          passage: kind === "source" && passage,
        }),
      }),
    onSuccess: (ed) => {
      setError(null);
      // Added, but flagged: this copy will stop a court-shared edition being frozen.
      const end = last ?? first;
      const problem = ed.leaves.find(
        (l) => l.volume === volume && first != null && end != null && l.leaf >= first && l.leaf <= end && l.sharing_problem,
      )?.sharing_problem;
      if (problem) message.warning(`Added and flagged: ${problem} Clear it for sharing before freezing.`, 6);
      setFirst(last ? last + 1 : first ? first + 1 : null);
      setLast(null);
      onAdded();
    },
    onError: (e) => setError((e as Error).message),
  });

  const count = first ? (last ?? first) - first + 1 : 0;
  const backwards = first != null && last != null && last < first;
  const summary =
    first && count > 0
      ? kind === "source" && label && page
        ? `Volume ${volume ?? "?"}, tab ${tab || "?"}, leaves ${first}–${last ?? first} = ${label}${version ? ` v${version}` : ""} PDF pages ${page}–${page + count - 1}`
        : `Volume ${volume ?? "?"}, tab ${tab || "?"}, leaves ${first}–${last ?? first}: ${LEAF_KIND_LABEL[kind].toLowerCase()}`
      : "";

  return (
    <form
      aria-label="Add a leaf or range"
      className="u4-form"
      onSubmit={(e) => {
        e.preventDefault();
        add.mutate();
      }}
    >
      <div className="u4-grid">
        <Field label="Volume" htmlFor="add-volume">
          <InputNumber id="add-volume" size="small" className="num" min={1} value={volume} onChange={setVolume} style={{ width: "100%" }} />
        </Field>
        <Field label="Tab" htmlFor="add-tab">
          <Input id="add-tab" size="small" className="num" value={tab} onChange={(e) => setTab(e.target.value)} />
        </Field>
        <Field label="First binder leaf" htmlFor="add-first">
          <InputNumber id="add-first" size="small" className="num" min={1} value={first} onChange={setFirst} style={{ width: "100%" }} />
        </Field>
        <Field label="Last binder leaf" htmlFor="add-last">
          <InputNumber id="add-last" size="small" className="num" min={1} value={last} onChange={setLast} placeholder="same" style={{ width: "100%" }} />
        </Field>
        <Field label="Type" htmlFor="add-kind" wide>
          <Select
            id="add-kind"
            size="small"
            value={kind}
            onChange={setKind}
            options={(Object.keys(LEAF_KIND_LABEL) as LeafKind[]).map((k) => ({ value: k, label: LEAF_KIND_LABEL[k] }))}
          />
        </Field>
        {kind === "source" && (
          <>
            <Field label="Evidence or case label" htmlFor="add-label" wide>
              <Input id="add-label" size="small" className="mono" value={label} onChange={(e) => setLabel(e.target.value)} placeholder="Evidence label" />
            </Field>
            <Field label="Version" htmlFor="add-version">
              <InputNumber id="add-version" size="small" className="num" min={1} value={version} onChange={setVersion} placeholder="latest" style={{ width: "100%" }} />
            </Field>
            <Field label="First PDF page" htmlFor="add-page">
              <InputNumber id="add-page" size="small" className="num" min={1} value={page} onChange={setPage} style={{ width: "100%" }} />
            </Field>
          </>
        )}
        <Field label="Printed label on first leaf" htmlFor="add-printed" wide>
          <Input id="add-printed" size="small" className="num" value={printed} onChange={(e) => setPrinted(e.target.value)} placeholder="e.g. 1 (counts up)" />
        </Field>
        <Field label="Note" htmlFor="add-note" wide>
          <Input id="add-note" size="small" value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
      </div>
      {kind === "source" && (
        <Checkbox checked={passage} onChange={(e) => setPassage(e.target.checked)}>
          Mark as cited passage
        </Checkbox>
      )}
      {summary && <p className="muted num u4-p">{summary}</p>}
      {backwards && <p className="muted u4-p">The last leaf comes before the first. Clear it to map one leaf.</p>}
      {error && <Alert type="error" showIcon title={error} />}
      <div>
        <Button size="small" type="primary" htmlType="submit" loading={add.isPending} disabled={!first || !volume || backwards}>
          Add {count > 1 ? `${count} leaves` : "leaf"}
        </Button>
      </div>
    </form>
  );
}
