import { CloseOutlined, LeftOutlined } from "@caseorg/ui/icons";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Tooltip } from "antd";
import { Navigate, useSearchParams } from "react-router-dom";
import { api, type EvidenceDetail } from "@caseorg/api-client/api";
import { readerUrl } from "@caseorg/ui/links/urls";
import { InlineForms } from "./pdf/inline";
import "./pdf/sourceHeader.css";
import { SourceHeader } from "./pdf/SourceHeader";
import { SourceViewer, viewerWhere } from "./source/SourceViewer";

/** URL contract: ?source=LABEL&v=N&page=P&anchor=ID opens the reader. */
export function useSourceParams() {
  const [params, setParams] = useSearchParams();
  const label = params.get("source") ?? undefined;
  const v = Number(params.get("v")) || undefined;
  const page = Number(params.get("page")) || 1;
  const anchor = Number(params.get("anchor")) || undefined;

  function update(changes: Record<string, string | number | undefined>, replace = false) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        for (const [k, val] of Object.entries(changes)) {
          if (val === undefined || val === "") next.delete(k);
          else next.set(k, String(val));
        }
        return next;
      },
      { replace },
    );
  }
  return {
    label,
    v,
    page,
    anchor,
    open: (o: { label: string; v: number; page: number; anchor?: number }) =>
      update({ source: o.label, v: o.v, page: o.page, anchor: o.anchor }),
    setPage: (p: number) => update({ page: p }, true),
    close: () => update({ source: undefined, v: undefined, page: undefined, anchor: undefined }),
  };
}

interface Props {
  code: string;
  /** Allegation pre-selected when linking a passage. */
  claim?: string;
  /** Narrow screens: the reader is full width and offers "Back to claim". */
  narrow?: boolean;
}

/** Right-hand reader in the claim workbench. Its passage tools (link form, passages) dock in the panel. */
export function SourcePane({ code, claim, narrow }: Props) {
  const src = useSourceParams();
  const detail = useQuery({
    queryKey: ["evidence", code, src.label],
    queryFn: () => api<EvidenceDetail>(`proceedings/${code}/evidence/${src.label}`),
    enabled: !!src.label,
  });

  if (!src.label) {
    return (
      <p className="src-empty">
        No source open. Choose <b>Open at p. N</b> on a linked passage in the Evidence tab; the source opens here at
        that page, with its case label and binder location above it.
      </p>
    );
  }

  const versions = detail.data?.versions ?? [];
  const v = src.v ?? versions[versions.length - 1]?.number ?? 1;
  const kind = versions.find((x) => x.number === v)?.kind;
  if (kind === "chat") {
    return <Navigate to={readerUrl(code, src.label, v, undefined, { anchor: src.anchor })} replace />;
  }
  return (
    <InlineForms.Provider value>
      <div className="src-panel">
        {narrow && (
          <div className="src-panel__back">
            <Button size="small" type="text" icon={<LeftOutlined />} onClick={src.close}>
              Back to claim{claim ? ` ${claim}` : ""}
            </Button>
          </div>
        )}
        <SourceHeader
          linkLabel
          code={code}
          label={src.label}
          version={v}
          page={src.page}
          title={detail.data?.title}
          where={viewerWhere(kind, src.page)}
          extra={
            !narrow && (
              <Tooltip title="Close the source">
                <Button
                  size="small"
                  type="text"
                  icon={<CloseOutlined />}
                  aria-label="Close the source"
                  onClick={src.close}
                />
              </Tooltip>
            )
          }
        />
        {detail.isError ? (
          <Alert type="warning" showIcon banner title={`${src.label} is not available in ${code}.`} />
        ) : !kind ? null : (
          <div style={{ flex: 1, minHeight: 0 }}>
            <SourceViewer
              key={`${src.label}:${v}`}
              code={code}
              label={src.label}
              version={v}
              kind={kind}
              page={src.page}
              anchorId={src.anchor}
              onPageChange={src.setPage}
              defaultClaim={claim}
            />
          </div>
        )}
      </div>
    </InlineForms.Provider>
  );
}
