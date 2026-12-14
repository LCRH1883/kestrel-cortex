import { CheckOutlined, ReloadOutlined, SwapOutlined } from "@ant-design/icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Input, Modal, Select, Skeleton } from "antd";
import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { useMenuKit } from "../claims/menuKit";
import { compareDocumentVersions, confirmParagraphComparison } from "./api";
import { compareRowMenu } from "./registerMenus";
import type {
  CompareParagraphSummary,
  ConfirmParagraphComparisonResponse,
  ParagraphMappingItem,
  ParagraphMappingKind,
  RegisterFamilyDetail,
  RegisterVersion,
} from "./types";

const MAPPING_KIND_OPTIONS: Array<{
  value: ParagraphMappingKind;
  label: string;
  pillClass: string;
}> = [
  { value: "unchanged", label: "Unchanged", pillClass: "reg-pill-ok" },
  { value: "renumbered", label: "Renumbered", pillClass: "reg-pill-accent" },
  { value: "changed", label: "Changed", pillClass: "reg-pill-warn" },
  { value: "added", label: "Added", pillClass: "reg-pill-ok" },
  { value: "removed", label: "Removed", pillClass: "reg-pill-error" },
  { value: "split", label: "Split", pillClass: "reg-pill-purple" },
  { value: "merged", label: "Merged", pillClass: "reg-pill-purple" },
  { value: "uncertain", label: "Uncertain", pillClass: "reg-pill-warn" },
];

const KIND_META = Object.fromEntries(MAPPING_KIND_OPTIONS.map((k) => [k.value, k])) as Record<
  ParagraphMappingKind,
  (typeof MAPPING_KIND_OPTIONS)[number]
>;

interface EditableMapping {
  key: string;
  id?: number;
  old_paragraph_id: number | null;
  new_paragraph_id: number | null;
  old_paragraph: CompareParagraphSummary | null;
  new_paragraph: CompareParagraphSummary | null;
  kind: ParagraphMappingKind;
  carry_links: boolean;
  summary: string;
}

interface Props {
  code: string;
  family: RegisterFamilyDetail;
  open: boolean;
  onClose: () => void;
  onConfirmed?: (result: ConfirmParagraphComparisonResponse) => void;
}

function defaultCarryForKind(kind: ParagraphMappingKind): boolean {
  return kind === "unchanged" || kind === "renumbered";
}

function toEditable(items: ParagraphMappingItem[]): EditableMapping[] {
  return items.map((m, idx) => ({
    key: m.id ? `m-${m.id}` : `row-${idx}-${m.old_paragraph_id ?? "n"}-${m.new_paragraph_id ?? "n"}`,
    id: m.id,
    old_paragraph_id: m.old_paragraph_id,
    new_paragraph_id: m.new_paragraph_id,
    old_paragraph: m.old_paragraph,
    new_paragraph: m.new_paragraph,
    kind: m.kind,
    carry_links: m.status === "proposed" ? (m.carry_links ?? defaultCarryForKind(m.kind)) : m.carry_links,
    summary: m.summary ?? "",
  }));
}

function formatVersionOption(v: RegisterVersion): string {
  const parts = [`v${v.version_number}`, v.role_label || v.status_label];
  if (v.meaningful_date) parts.push(v.meaningful_date);
  if (v.is_current) parts.push("current");
  else if (v.status) parts.push(v.status_label || v.status);
  return parts.join(" · ");
}

function snippet(text: string, limit = 240): string {
  const clean = text.trim();
  if (clean.length <= limit) return clean;
  return `${clean.slice(0, limit).trimEnd()}…`;
}

export function AmendmentCompareModal({ code, family, open, onClose, onConfirmed }: Props) {
  const queryClient = useQueryClient();

  const sortedVersions = useMemo(
    () => [...family.versions].sort((a, b) => a.version_number - b.version_number),
    [family.versions],
  );

  const [fromVersionId, setFromVersionId] = useState<number | null>(null);
  const [toVersionId, setToVersionId] = useState<number | null>(null);
  const [rows, setRows] = useState<EditableMapping[]>([]);
  const [activateVersion, setActivateVersion] = useState(false);
  const [recomputing, setRecomputing] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    const latest = sortedVersions[sortedVersions.length - 1] ?? null;
    const pred =
      (latest?.predecessor_id && sortedVersions.find((v) => v.id === latest.predecessor_id)) ||
      sortedVersions[sortedVersions.length - 2] ||
      null;
    setFromVersionId(pred?.id ?? null);
    setToVersionId(latest?.id ?? null);
    setActivateVersion(false);
    setError(null);
  }, [open, family.id, sortedVersions]);

  const canCompare = Boolean(open && fromVersionId && toVersionId && fromVersionId !== toVersionId);

  const compareQuery = useQuery({
    queryKey: ["register-compare", code, family.id, fromVersionId, toVersionId],
    queryFn: () =>
      compareDocumentVersions(code, family.id, {
        fromVersionId: fromVersionId!,
        toVersionId: toVersionId!,
        recompute: false,
      }),
    enabled: canCompare,
  });

  // Re-seed on every opening too: the modal stays mounted, so unconfirmed edits from a
  // cancelled session would otherwise reappear over cached data.
  useEffect(() => {
    if (open && compareQuery.data) {
      setRows(toEditable(compareQuery.data.mappings));
    } else if (!open) {
      setRows([]);
    }
  }, [compareQuery.data, open]);

  const targetVersionStatus =
    compareQuery.data?.to_version?.status ??
    sortedVersions.find((v) => v.id === toVersionId)?.status ??
    "";
  const canPromote = targetVersionStatus === "proposed" || targetVersionStatus === "draft";

  const kindCounts = useMemo(() => {
    const counts: Partial<Record<ParagraphMappingKind, number>> = {};
    for (const r of rows) {
      counts[r.kind] = (counts[r.kind] ?? 0) + 1;
    }
    return counts;
  }, [rows]);

  const navigate = useNavigate();
  const rowMenu = useContextMenuAt();
  const kit = useMenuKit();

  function updateRow(key: string, patch: Partial<EditableMapping>) {
    setRows((prev) => prev.map((r) => (r.key === key ? { ...r, ...patch } : r)));
  }

  function handleKindChange(key: string, nextKind: ParagraphMappingKind) {
    setRows((prev) =>
      prev.map((r) =>
        r.key === key
          ? { ...r, kind: nextKind, carry_links: defaultCarryForKind(nextKind) }
          : r,
      ),
    );
  }

  async function handleRecompute() {
    if (!fromVersionId || !toVersionId || fromVersionId === toVersionId) return;
    setError(null);
    setRecomputing(true);
    try {
      const fresh = await compareDocumentVersions(code, family.id, {
        fromVersionId,
        toVersionId,
        recompute: true,
      });
      queryClient.setQueryData(["register-compare", code, family.id, fromVersionId, toVersionId], fresh);
      setRows(toEditable(fresh.mappings));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setRecomputing(false);
    }
  }

  async function handleConfirm() {
    if (!fromVersionId || !toVersionId || fromVersionId === toVersionId) return;
    setError(null);
    setSubmitting(true);
    try {
      const result = await confirmParagraphComparison(code, family.id, {
        from_version_id: fromVersionId,
        to_version_id: toVersionId,
        activate_version: canPromote ? activateVersion : undefined,
        mappings: rows.map((r) => ({
          id: r.id,
          old_paragraph_id: r.old_paragraph_id,
          new_paragraph_id: r.new_paragraph_id,
          kind: r.kind,
          carry_links: r.carry_links,
          summary: r.summary.trim(),
        })),
      });
      queryClient.setQueryData(["register-detail", code, family.id], result.family);
      queryClient.invalidateQueries({ queryKey: ["register", code] });
      queryClient.invalidateQueries({ queryKey: ["review-queue", code] });
      queryClient.invalidateQueries({ queryKey: ["register-compare", code, family.id] });
      onConfirmed?.(result);
      onClose();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  const versionOptions = sortedVersions.map((v) => ({
    value: v.id,
    label: formatVersionOption(v),
  }));

  return (
    <Modal
      open={open}
      onCancel={onClose}
      footer={null}
      width="92vw"
      style={{ top: 24, maxWidth: 1260 }}
      title={`Compare versions — ${family.display_label}`}
      destroyOnHidden
    >
      <div className="reg-cmp-controls">
        <label className="reg-cmp-ver-pick">
          <span>From</span>
          <Select
            size="small"
            style={{ minWidth: 230 }}
            value={fromVersionId ?? undefined}
            onChange={(v) => setFromVersionId(v)}
            options={versionOptions}
            placeholder="Earlier version…"
          />
        </label>
        <SwapOutlined className="muted" />
        <label className="reg-cmp-ver-pick">
          <span>To</span>
          <Select
            size="small"
            style={{ minWidth: 230 }}
            value={toVersionId ?? undefined}
            onChange={(v) => setToVersionId(v)}
            options={versionOptions}
            placeholder="Amended version…"
          />
        </label>
        <span style={{ flex: 1 }} />
        <Button
          size="small"
          icon={<ReloadOutlined />}
          disabled={!canCompare || compareQuery.isFetching}
          loading={recomputing}
          onClick={handleRecompute}
        >
          Recompute
        </Button>
      </div>

      {error && <Alert type="error" showIcon title={error} style={{ marginBottom: 10 }} />}
      {fromVersionId && toVersionId && fromVersionId === toVersionId && (
        <Alert
          type="warning"
          showIcon
          title="Select two different versions to compare paragraphs."
          style={{ marginBottom: 10 }}
        />
      )}

      {rows.length > 0 && (
        <div className="reg-cmp-summary-bar">
          <span className="muted num">{rows.length} mapping row(s):</span>
          {MAPPING_KIND_OPTIONS.filter((opt) => (kindCounts[opt.value] ?? 0) > 0).map((opt) => (
            <span key={opt.value} className={`reg-pill ${opt.pillClass}`}>
              {opt.label}: <strong className="num">{kindCounts[opt.value]}</strong>
            </span>
          ))}
        </div>
      )}

      {compareQuery.isPending && canCompare ? (
        <Skeleton active style={{ padding: 12 }} />
      ) : compareQuery.isError ? (
        <Alert type="error" showIcon title={compareQuery.error.message} />
      ) : !canCompare ? null : rows.length === 0 ? (
        <div style={{ padding: 20 }} className="muted">
          No paragraphs were found in the selected versions. Add structured paragraphs to each version first, then
          recompute.
        </div>
      ) : (
        <div className="reg-cmp-list">
          <div className="reg-cmp-head">
            <span>
              Earlier version (v{compareQuery.data?.from_version.version_number ?? "—"})
            </span>
            <span>Mapping & link handling</span>
            <span>
              Target version (v{compareQuery.data?.to_version.version_number ?? "—"})
            </span>
          </div>

          {rows.map((row) => {
            const meta = KIND_META[row.kind];
            const oldP = row.old_paragraph;
            const newP = row.new_paragraph;
            const claimLinks = oldP?.claim_links ?? [];
            const respCount = oldP?.response_count ?? 0;

            return (
              <div
                key={row.key}
                className="reg-cmp-row"
                {...rowMenu.bind(() =>
                  compareRowMenu(
                    kit,
                    code,
                    (path) => {
                      onClose();
                      navigate(path);
                    },
                    row,
                    MAPPING_KIND_OPTIONS,
                    {
                      setKind: (k) => handleKindChange(row.key, k),
                      setCarry: (on) => updateRow(row.key, { carry_links: on }),
                    },
                  ),
                )}
              >
                <div className="reg-cmp-para">
                  {oldP ? (
                    <>
                      <div className="reg-cmp-para-head">
                        <strong>
                          {oldP.part ? `${oldP.part} ` : ""}¶ {oldP.paragraph_number}
                        </strong>
                        {oldP.page_label && <span className="muted">{oldP.page_label}</span>}
                        {claimLinks.map((cl) => (
                          <span key={cl.id} className="reg-pill reg-pill-accent mono" title={cl.title}>
                            {cl.local_id || cl.claim_local_id || `Claim #${cl.claim_id}`}
                          </span>
                        ))}
                        {respCount > 0 && (
                          <span className="reg-pill reg-pill-warn">
                            {respCount} {respCount === 1 ? "response" : "responses"}
                          </span>
                        )}
                      </div>
                      <div className="reg-cmp-para-text">{snippet(oldP.text) || <span className="muted">(empty)</span>}</div>
                    </>
                  ) : (
                    <span className="muted">— No prior paragraph (added)</span>
                  )}
                </div>

                <div className="reg-cmp-mid">
                  <div className="reg-cmp-kind-row">
                    <span className={`reg-pill ${meta.pillClass}`}>{meta.label}</span>
                    <Select
                      size="small"
                      style={{ flex: 1, minWidth: 118 }}
                      value={row.kind}
                      onChange={(v) => handleKindChange(row.key, v as ParagraphMappingKind)}
                      options={MAPPING_KIND_OPTIONS.map((o) => ({ value: o.value, label: o.label }))}
                    />
                  </div>
                  <Checkbox
                    checked={row.carry_links}
                    onChange={(e) => updateRow(row.key, { carry_links: e.target.checked })}
                  >
                    <span style={{ fontSize: 12 }}>Carry approved links</span>
                  </Checkbox>
                  <Input
                    size="small"
                    value={row.summary}
                    onChange={(e) => updateRow(row.key, { summary: e.target.value })}
                    placeholder="Summary note…"
                  />
                </div>

                <div className="reg-cmp-para">
                  {newP ? (
                    <>
                      <div className="reg-cmp-para-head">
                        <strong>
                          {newP.part ? `${newP.part} ` : ""}¶ {newP.paragraph_number}
                        </strong>
                        {newP.page_label && <span className="muted">{newP.page_label}</span>}
                      </div>
                      <div className="reg-cmp-para-text">{snippet(newP.text) || <span className="muted">(empty)</span>}</div>
                    </>
                  ) : (
                    <span className="muted">— Removed in target version</span>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      <div className="reg-cmp-footer">
        <div>
          {canPromote && (
            <Checkbox checked={activateVersion} onChange={(e) => setActivateVersion(e.target.checked)}>
              Promote target version to active (mark predecessor superseded)
            </Checkbox>
          )}
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <Button size="small" onClick={onClose} disabled={submitting}>
            Cancel
          </Button>
          <Button
            size="small"
            type="primary"
            icon={<CheckOutlined />}
            disabled={!canCompare || compareQuery.isPending}
            loading={submitting}
            onClick={handleConfirm}
          >
            Confirm comparison & update review queue
          </Button>
        </div>
      </div>
      {rowMenu.menu}
    </Modal>
  );
}
