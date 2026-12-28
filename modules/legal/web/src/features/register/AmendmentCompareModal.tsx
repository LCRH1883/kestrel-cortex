import { CheckOutlined, ReloadOutlined, SwapOutlined, UndoOutlined } from "@caseorg/ui/icons";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Modal, Select, Skeleton } from "antd";
import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { useMenuKit } from "../claims/menuKit";
import { AmendmentChangeRow, KIND_OPTIONS } from "./AmendmentChangeRow";
import {
  clashingAnswers,
  movesAnything,
  needsLook,
  notMoved,
  toEditable,
  toInput,
  withAll,
  withKind,
  type EditableMapping,
} from "./amendmentRows";
import { asksUser, grouped, listed, pleadedAfter } from "./amendmentSummary";
import { compareDocumentVersions, confirmParagraphComparison, undoParagraphComparison } from "./api";
import { compareRowMenu } from "./registerMenus";
import type {
  ConfirmParagraphComparisonResponse,
  ParagraphMappingKind,
  RegisterFamilyDetail,
  RegisterVersion,
} from "./types";

interface Props {
  code: string;
  family: RegisterFamilyDetail;
  open: boolean;
  onClose: () => void;
  onConfirmed?: (result: ConfirmParagraphComparisonResponse) => void;
}

function formatVersionOption(v: RegisterVersion): string {
  const parts = [`v${v.version_number}`, v.role_label || v.status_label];
  if (v.meaningful_date) parts.push(v.meaningful_date);
  if (v.is_current) parts.push("current");
  else if (v.status) parts.push(v.status_label || v.status);
  return parts.join(" · ");
}

export function AmendmentCompareModal({ code, family, open, onClose, onConfirmed }: Props) {
  const queryClient = useQueryClient();

  const sortedVersions = useMemo(
    // A supplement adds to a version instead of replacing it, so there is nothing to compare.
    () => family.versions.filter((v) => v.role !== "supplement" || v.version_number === 1)
      .sort((a, b) => a.version_number - b.version_number),
    [family.versions],
  );

  const [fromVersionId, setFromVersionId] = useState<number | null>(null);
  const [toVersionId, setToVersionId] = useState<number | null>(null);
  const [rows, setRows] = useState<EditableMapping[]>([]);
  const [activateVersion, setActivateVersion] = useState(false);
  const [recomputing, setRecomputing] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  /** Rows whose choices are showing, rows put under "Needs your decision", and the folded same-wording rows. */
  const [openKeys, setOpenKeys] = useState<ReadonlySet<string>>(new Set());
  const [askKeys, setAskKeys] = useState<ReadonlySet<string>>(new Set());
  const [showSame, setShowSame] = useState(false);
  const [pickVersions, setPickVersions] = useState(false);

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
    setShowSame(false);
    setPickVersions(false);
  }, [open, family.id, sortedVersions]);

  /** Rows the app could not settle open with their choices showing, at the top; they stay there while edited. */
  function seed(next: EditableMapping[]) {
    const ask = new Set(next.filter(asksUser).map((r) => r.key));
    setRows(next);
    setAskKeys(ask);
    setOpenKeys(ask);
  }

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
    staleTime: 0,
    gcTime: 0,
    refetchOnWindowFocus: "always",
  });

  // Re-seed on every opening too: the modal stays mounted, so unconfirmed edits from a
  // cancelled session would otherwise reappear over cached data.
  useEffect(() => {
    if (open && compareQuery.data) {
      seed(toEditable(compareQuery.data.mappings));
    } else if (!open) {
      setRows([]);
    }
  }, [compareQuery.data, open]);

  const targetVersionStatus =
    compareQuery.data?.to_version?.status ??
    sortedVersions.find((v) => v.id === toVersionId)?.status ??
    "";
  const canPromote = targetVersionStatus === "proposed" || targetVersionStatus === "draft";

  const groups = useMemo(() => grouped(rows, askKeys), [rows, askKeys]);
  const pleaded = useMemo(() => pleadedAfter(rows), [rows]);
  const changes = groups.ask.length + groups.changed.length;
  const showPart = useMemo(
    () => new Set(rows.map((r) => (r.new_paragraph ?? r.old_paragraph)?.part ?? "")).size > 1,
    [rows],
  );
  const readFromMarks = rows.some((r) => r.new_paragraph?.marks?.struck.length || r.new_paragraph?.marks?.underlined.length);

  const navigate = useNavigate();
  const rowMenu = useContextMenuAt();
  const kit = useMenuKit();

  function updateRow(key: string, patch: Partial<EditableMapping>) {
    setRows((prev) => prev.map((r) => (r.key === key ? { ...r, ...patch } : r)));
  }

  function handleKindChange(key: string, nextKind: ParagraphMappingKind) {
    setRows((prev) => prev.map((r) => (r.key === key ? withKind(r, nextKind) : r)));
  }

  const left = useMemo(() => notMoved(rows), [rows]);
  const clashes = useMemo(() => clashingAnswers(rows), [rows]);
  const toLookAt = rows.filter(needsLook).length;

  function handleUndo() {
    if (!fromVersionId || !toVersionId) return;
    kit.confirm({
      title: "Undo this comparison?",
      content:
        "The links it moved, its document checks and your notes on them are removed, and claims it withdrew are reopened. Links you made yourself stay.",
      okText: "Undo comparison",
      onOk: async () => {
        setError(null);
        try {
          await undoParagraphComparison(code, family.id, fromVersionId, toVersionId);
          queryClient.invalidateQueries({ queryKey: ["register", code] });
          queryClient.invalidateQueries({ queryKey: ["review-queue", code] });
          queryClient.invalidateQueries({ queryKey: ["register-compare", code, family.id] });
        } catch (e) {
          setError((e as Error).message);
        }
      },
    });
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
      seed(toEditable(fresh.mappings));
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
        mappings: rows.map(toInput),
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
  const named = (id: number | null) => {
    const v = sortedVersions.find((x) => x.id === id);
    if (!v) return "";
    return `version ${v.version_number}${v.meaningful_date ? ` (${formatDate(v.meaningful_date)})` : ""}`;
  };
  const sameNumbers = groups.same.map((r) => `¶${(r.new_paragraph ?? r.old_paragraph)?.paragraph_number ?? ""}`);

  function renderRow(row: EditableMapping) {
    return (
      <AmendmentChangeRow
        key={row.key}
        code={code}
        row={row}
        left={left.get(row.old_paragraph_id ?? 0) ?? []}
        clash={!!row.new_paragraph_id && clashes.has(row.new_paragraph_id)}
        pleaded={pleaded}
        open={openKeys.has(row.key)}
        showPart={showPart}
        onToggle={() =>
          setOpenKeys((prev) => {
            const next = new Set(prev);
            if (!next.delete(row.key)) next.add(row.key);
            return next;
          })
        }
        onChange={(next) => updateRow(row.key, next)}
        onKind={(k) => handleKindChange(row.key, k)}
        menu={rowMenu.bind(() =>
          compareRowMenu(
            kit,
            code,
            (path) => {
              onClose();
              navigate(path);
            },
            { ...row, carry_links: movesAnything(row) },
            KIND_OPTIONS,
            {
              setKind: (k) => handleKindChange(row.key, k),
              setCarry: (on) => updateRow(row.key, withAll(row, on)),
            },
          ),
        )}
      />
    );
  }

  const loading = compareQuery.isFetching && canCompare;
  return (
    <Modal
      open={open}
      onCancel={onClose}
      footer={null}
      width={860}
      style={{ top: 24 }}
      title={`What changed — ${family.display_label}`}
      destroyOnHidden
    >
      <div className="reg-chg-sub">
        {canCompare && (
          <span>
            {named(toVersionId).replace(/^v/, "V")} compared with {named(fromVersionId)}.
          </span>
        )}
        {sortedVersions.length > 2 || !canCompare ? (
          <Button type="link" size="small" aria-expanded={pickVersions} onClick={() => setPickVersions((on) => !on)}>
            Compare other versions
          </Button>
        ) : (
          <Button type="link" size="small" disabled={compareQuery.isFetching} loading={recomputing} onClick={handleRecompute}>
            Compare again
          </Button>
        )}
      </div>

      {(pickVersions || !canCompare) && (
        <div className="reg-cmp-controls">
          <label className="reg-cmp-ver-pick">
            <span>Earlier</span>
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
            <span>Amended</span>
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
            Compare again
          </Button>
        </div>
      )}

      {error && <Alert type="error" showIcon title={error} style={{ marginBottom: 10 }} />}
      {fromVersionId && toVersionId && fromVersionId === toVersionId && (
        <Alert type="warning" showIcon title="Choose two different versions to compare." style={{ marginBottom: 10 }} />
      )}

      {loading ? (
        <Skeleton active style={{ padding: 12 }} />
      ) : compareQuery.isError ? (
        <Alert type="error" showIcon title={compareQuery.error.message} />
      ) : !canCompare ? null : rows.length === 0 ? (
        <div style={{ padding: 20 }} className="muted">
          No paragraphs were found in these versions. Use "Paragraphs and answers" on each version to find its
          paragraphs first, then compare again.
        </div>
      ) : (
        <>
          <div className="reg-chg-tally">
            <span>
              <strong>
                {changes === 0 ? "No paragraphs changed" : changes === 1 ? "1 paragraph changed" : `${changes} paragraphs changed`}
              </strong>
              {groups.same.length > 0 && ` · ${groups.same.length} ${groups.same.length === 1 ? "is" : "are"} the same`}
            </span>
            {readFromMarks && <span className="muted">Read from the strike-outs and underlines in the PDF</span>}
          </div>
          <div className="reg-chg-list">
            {groups.ask.length > 0 && (
              <div className="reg-chg-group" role="heading" aria-level={3}>
                Needs your decision <span className="num">{groups.ask.length}</span>
              </div>
            )}
            {groups.ask.map(renderRow)}
            {groups.ask.length > 0 && groups.changed.length > 0 && (
              <div className="reg-chg-group" role="heading" aria-level={3}>
                Other changes <span className="num">{groups.changed.length}</span>
              </div>
            )}
            {groups.changed.map(renderRow)}
            {groups.same.length > 0 && (
              <div className="reg-chg-same">
                <span>
                  {sameNumbers.length <= 8
                    ? `${listed(sameNumbers)} ${sameNumbers.length === 1 ? "is" : "are"} the same.`
                    : `${sameNumbers.length} paragraphs are the same.`}{" "}
                  Their claims and answers carry over.
                </span>
                <Button type="link" size="small" aria-expanded={showSame} onClick={() => setShowSame((on) => !on)}>
                  {showSame ? "Hide them" : "Show them"}
                </Button>
              </div>
            )}
            {showSame && groups.same.map(renderRow)}
          </div>
        </>
      )}

      <div className="reg-cmp-footer">
        <div>
          {canPromote ? (
            <Checkbox checked={activateVersion} onChange={(e) => setActivateVersion(e.target.checked)}>
              Make the amended version the current one (the earlier one becomes superseded)
            </Checkbox>
          ) : (
            <span className="muted">Nothing changes until you press Apply.</span>
          )}
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          {toLookAt > 0 && (
            <span>
              {toLookAt === 1 ? "1 removed paragraph" : `${toLookAt} removed paragraphs`} may still be pleaded. Tick "I
              checked" first.
            </span>
          )}
          {compareQuery.data?.can_undo && (
            <Button size="small" icon={<UndoOutlined />} onClick={handleUndo} disabled={submitting}>
              Undo comparison…
            </Button>
          )}
          <Button onClick={onClose} disabled={submitting}>
            Cancel
          </Button>
          <Button
            type="primary"
            icon={<CheckOutlined />}
            disabled={toLookAt > 0 || !canCompare || compareQuery.isPending || compareQuery.isFetching || compareQuery.isError}
            loading={submitting}
            onClick={handleConfirm}
          >
            {changes === 0 ? "Apply" : changes === 1 ? "Apply 1 change" : `Apply ${changes} changes`}
          </Button>
        </div>
      </div>
      {rowMenu.menu}
    </Modal>
  );
}
