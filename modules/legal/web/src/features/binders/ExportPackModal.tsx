import { useQuery } from "@tanstack/react-query";
import { App, Modal, Radio, Space } from "antd";
import { useState } from "react";
import { apiUrl, csrfHeader } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { exApi, exKeys, exportUrl } from "../analysis/exports/api";
import { PackAnalysisExports } from "./PackAnalysisExports";
import type { EditionDetail } from "./types";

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

/** The hearing pack of a frozen edition: who it is for, and which analysis exports go in. */
export function ExportPackModal({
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
      <p className="bl-pack-lead">One ZIP that opens without the internet: the PDFs, a printable index and a search page.</p>
      <details className="bl-more">
        <summary>What is in the ZIP</summary>
        <p>
          Pinned PDFs, a SHA-256 manifest and its checker (<span className="mono">verify_pack.py</span>), a SQLite FTS5 search
          index, the reverse index as HTML and PDF, and an offline reader (<span className="mono">open_reader.py</span>).
        </p>
      </details>
      <Radio.Group
        value={audience}
        onChange={(e) => {
          setAudience(e.target.value);
          setError(null);
        }}
        className="bl-pack-audience"
        aria-label="Pack audience"
      >
        <Space orientation="vertical">
          <Radio value="private">
            <strong>Private hearing pack</strong> (default)
            <div className="muted">
              Includes private leaf notes, aliases, and linked claims. Stamped PRIVATE — DO NOT DISTRIBUTE.
            </div>
          </Radio>
          <Radio value="shareable" disabled={!binderShareable}>
            <strong>Shareable court edition</strong>
            <div className="muted">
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
