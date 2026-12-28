import { DeleteOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Popconfirm, Skeleton } from "antd";
import { useSearchParams } from "react-router-dom";
import { ApiError } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Problem } from "./Problem";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import { errorText, exApi, exKeys, exportUrl, isActive, sizeText, when } from "./api";
import { ExportStatus } from "./EarlierExports";
import { SnapshotPreview } from "./SnapshotPreview";
import { isReportKind } from "./reportsApi";

/** The binder desk with this edition shown and its hearing pack export dialog open. */
const hearingPackUrl = (code: string, editionId: number) =>
  `/c/${encodeURIComponent(code)}/binders?edition=${editionId}&export=1`;

export function omittedNote(n: number): string {
  return n === 1
    ? "1 record not cleared for this audience was left out. The files do not mention this."
    : `${n} records not cleared for this audience were left out. The files do not mention this.`;
}

/** Right panel: status, the app-only omission note, manifest, files to download and a read-only preview. */
export function ExportPane({
  code,
  localId,
  onDeleted,
}: {
  code: string;
  localId: string | null;
  onDeleted: () => void;
}) {
  const qc = useQueryClient();
  const [params] = useSearchParams();
  const detail = useQuery({
    queryKey: exKeys.detail(code, localId ?? ""),
    meta: { dependsOnEvidenceAccess: true },
    queryFn: ({ signal }) => exApi.detail(code, localId!, signal),
    enabled: !!localId,
    gcTime: 0,
    staleTime: 0,
    refetchOnWindowFocus: true,
    retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 1,
    refetchInterval: (q) => (q.state.data && isActive(q.state.data) ? 2000 : false),
  });
  const remove = useMutation({
    mutationFn: () => exApi.remove(code, localId!),
    onSuccess: () => {
      // Deselect first: removing the cached detail while it is still shown would fetch it again (404).
      onDeleted();
      qc.invalidateQueries({ queryKey: exKeys.list(code) });
    },
  });

  if (!localId) return null;
  if (detail.isPending) return <div className="ex-pad"><Skeleton active /></div>;
  if (detail.isError) return <Alert type="error" showIcon banner title={errorText(detail.error, "export")} />;
  const s = detail.data;

  return (
    <div className="ex-pane" data-export={s.local_id}>
      <ItemHead
        label={<RefLink to={exportUrl(code, s.local_id, params)}><span className="id">{s.local_id}</span></RefLink>}
        title={s.title}
        status={<span role="status"><ExportStatus row={s} /></span>}
      >
          {s.status === "failed" && s.error && (
            <Problem>{s.error}</Problem>
          )}
          {s.omitted_count > 0 && (
            <p className="ex-omitted" data-testid="omitted-note">
              {omittedNote(s.omitted_count)}
            </p>
          )}
      </ItemHead>

      <PanelSection title="Files" count={s.files.length}>
        {s.files.length === 0 ? (
          <p className="ex-pad muted">{isActive(s) ? "Files appear when the export is ready." : "No files."}</p>
        ) : (
          <ul className="ex-files" aria-label="Files">
            {s.files.map((f) => (
              <li key={f.name}>
                <span className="file-tag">{f.name.split(".").pop()?.toUpperCase()}</span>
                <a href={f.href} download className="ex-file">{f.name}</a>
                <span className="ex-file-size">
                  {sizeText(f.size)} ·{" "}
                  <span className="ex-hash" title={`SHA-256 ${f.sha256}`}>
                    {f.sha256.slice(0, 12)}…
                  </span>
                </span>
              </li>
            ))}
          </ul>
        )}
      </PanelSection>

      <PanelSection title="About this export">
          <PropertyList labelWidth={112}>
            <Prop label="What">{s.kind_label}</Prop>
            <Prop label="Audience">{s.audience_label}</Prop>
            <Prop label="Binder edition">
              {s.binder_edition ? (
                <RefLink to={`/c/${encodeURIComponent(code)}/binders?edition=${s.binder_edition.id}`} title="Open this edition">
                  {s.binder_edition.label}
                </RefLink>
              ) : (
                "No paper locations"
              )}
            </Prop>
            <Prop label="Requested">{when(s.created_at)}</Prop>
            <Prop label="Frozen">{s.frozen_at ? when(s.frozen_at) : "Not yet"}</Prop>
            {s.manifest_sha256 && <Prop label="Manifest hash"><span className="ex-hash ex-hash-full">{s.manifest_sha256}</span></Prop>}
          </PropertyList>
      </PanelSection>

      {s.status === "ready" && !isReportKind(s.kind) && (
        <PanelSection title="Hearing pack">
          <p className="ex-pad ex-pack">
            {s.binder_edition ? (
              <>
                Made against{" "}
                <RefLink to={hearingPackUrl(code, s.binder_edition.id)} title="Export this edition's hearing pack">
                  {s.binder_edition.label}
                </RefLink>
                . It can be included when that edition's hearing pack is exported from Binders
              </>
            ) : (
              "Made without a binder edition. A hearing pack takes only exports made against its own edition"
            )}
            {s.audience === "private"
              ? "; as private work product it goes only into a private pack."
              : "; as a shareable edition it may go into a private or a shareable pack."}
          </p>
        </PanelSection>
      )}

      {s.data && isReportKind(s.kind) ? (
        <PanelSection title="Preview">
          <p className="ex-pad muted">Download the file to read the report.</p>
        </PanelSection>
      ) : s.data ? (
        <SnapshotPreview code={code} editionId={s.binder_edition?.id ?? null} data={s.data} />
      ) : (
        <PanelSection title="Preview">
          <p className="ex-pad muted">{isActive(s) ? "Being prepared…" : "No frozen data."}</p>
        </PanelSection>
      )}

      <div className="ex-pad ex-delete">
        <Popconfirm
          title={`Delete ${s.local_id}?`}
          description="The export and its files are removed. Records in the analysis are not changed."
          okText="Delete"
          okButtonProps={{ danger: true }}
          onConfirm={() => remove.mutate()}
        >
          <Button size="small" danger icon={<DeleteOutlined aria-hidden />} loading={remove.isPending}>
            Delete export
          </Button>
        </Popconfirm>
        {remove.isError && (
          <Problem>{errorText(remove.error, "export")}</Problem>
        )}
      </div>
    </div>
  );
}
