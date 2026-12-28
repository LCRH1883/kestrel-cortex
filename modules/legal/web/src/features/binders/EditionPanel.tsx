import { LockOutlined, WarningOutlined } from "@caseorg/ui/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, App, Button, Popconfirm, Tooltip, Typography } from "antd";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { EditionState, useEditionRefresh } from "./binderParts";
import { ExportPackModal } from "./ExportPackModal";
import type { BinderRow, EditionDetail, EditionSummary } from "./types";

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
      <ItemHead
        title={`${b.title} · edition ${edition.number}`}
        status={<EditionState frozen={edition.frozen} />}
      />
      <PanelSection title="About this edition">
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
              <span className="bl-warn">
                <WarningOutlined />{" "}
                <span className="num">{flagged.length}</span> leaf{flagged.length === 1 ? "" : "s"} not cleared for
                sharing
              </span>
              <div className="muted">
                Freezing is refused until each copy is cleared for sharing in {code} (in the Inbox) or its leaf is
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
            <Prop label="Checksum (SHA-256)">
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
              <Button type="primary" loading={freeze.isPending} disabled={edition.leaf_count === 0}>
                Freeze edition
              </Button>
            </Popconfirm>
          )}
          <Button
            onClick={() => window.open(`/c/${code}/binders?print=${edition.id}`, "_blank", "noopener")}
            aria-label={`Print index of edition ${edition.number}`}
          >
            Print index
          </Button>
          {edition.frozen ? (
            <Button
              type="primary"
              onClick={() => setExportOpen(true)}
              aria-label={`Export hearing pack for edition ${edition.number}`}
            >
              Export hearing pack
            </Button>
          ) : (
            <Tooltip title="Freeze this edition before exporting a disconnected hearing pack.">
              <span>
                <Button disabled aria-label={`Export hearing pack for edition ${edition.number}`}>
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
                    copy to {code} as shareable in the <RefLink to="/inbox">Inbox</RefLink>, remove the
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
              <><LockOutlined aria-hidden /> {b.audience_label}</>
            ) : (
              b.audience_label
            )}
          </Prop>
          <Prop label="Editions">
            <span className="num">{binder?.editions.length ?? ""}</span>
          </Prop>
        </PropertyList>
        <div className="u4-actions">
          <Button loading={newEdition.isPending} onClick={() => newEdition.mutate(undefined)}>
            New edition
          </Button>
          {latest && latest.leaf_count > 0 && (
            <Button loading={newEdition.isPending} onClick={() => newEdition.mutate(latest.id)}>
              Copy edition {latest.number}
            </Button>
          )}
        </div>
      </PanelSection>
    </>
  );
}
