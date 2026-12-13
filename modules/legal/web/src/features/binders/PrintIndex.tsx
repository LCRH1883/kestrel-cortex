import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Spin } from "antd";
import { api } from "@caseorg/api-client/api";
import { LEAF_KIND_LABEL, type EditionIndex } from "./types";
import { formatDate } from "@caseorg/ui/time/zoneTime";

// Print-friendly private index of one edition. The app header and buttons are hidden when printing.
const PRINT_CSS = `
.binder-index { font-variant-numeric: lining-nums tabular-nums; font-family: Georgia, "Noto Serif", serif; color: #111; background: #fff; padding: 24px 32px; max-width: 1100px; }
.binder-index table { border-collapse: collapse; width: 100%; font-size: 13px; }
.binder-index th, .binder-index td { border-bottom: 1px solid #ccc; padding: 4px 6px; text-align: left; vertical-align: top; }
.binder-index th { border-bottom: 2px solid #333; font-size: 12px; }
.binder-index tr.sheet td { color: #555; font-style: italic; }
.binder-index tr.tab-start td { border-top: 2px solid #999; }
@media print {
  header, .no-print { display: none !important; }
  html, body, #root, main { height: auto !important; overflow: visible !important; background: #fff !important; }
  main { position: static !important; }
  .binder-index { padding: 0; max-width: none; }
  .binder-index tr { break-inside: avoid; }
}
`;

export function PrintIndex({ code, editionId }: { code: string; editionId: number }) {
  const index = useQuery({
    queryKey: ["binder-index", code, editionId],
    queryFn: () => api<EditionIndex>(`proceedings/${code}/binder-editions/${editionId}/index`),
  });
  if (index.isPending) return <Spin />;
  if (index.isError) return <Alert type="error" title="Could not load the index" description={String(index.error)} />;
  const { proceeding, binder, edition, rows } = index.data;

  return (
    <div className="binder-index">
      <style>{PRINT_CSS}</style>
      <div className="no-print" style={{ marginBottom: 16, display: "flex", gap: 8 }}>
        <Button type="primary" onClick={() => window.print()}>
          Print
        </Button>
        <Button onClick={() => window.close()}>Close</Button>
      </div>
      <p style={{ margin: 0, fontSize: 12, letterSpacing: 1 }}>PRIVATE WORK PRODUCT · NOT FOR FILING</p>
      <h1 style={{ fontSize: 22, margin: "4px 0" }}>
        {binder.title}, edition <span className="num">{edition.number}</span>
      </h1>
      <p style={{ margin: "0 0 4px" }}>
        {[proceeding.code, proceeding.title, proceeding.court_file_number || "Not filed"].filter(Boolean).join(" · ")}
      </p>
      <p style={{ margin: "0 0 4px", fontSize: 13 }}>
        {binder.hearing && <>Hearing: {binder.hearing} · </>}
        Audience: {binder.audience_label} ·{" "}
        {edition.status === "frozen" ? (
          <>
            Frozen {formatDate(edition.frozen_at)} · manifest SHA-256{" "}
            <span className="num" style={{ fontFamily: "monospace", fontSize: 11 }}>
              {edition.manifest_sha256}
            </span>
          </>
        ) : (
          <strong>DRAFT, not frozen: the map may still change</strong>
        )}
      </p>
      <p style={{ margin: "0 0 12px", fontSize: 12 }}>
        Binder leaf = physical sheet in the volume. Printed page = number printed on the page. PDF page = page in the
        source file.
      </p>
      <table>
        <thead>
          <tr>
            <th>Volume</th>
            <th>Tab</th>
            <th>Binder leaf</th>
            <th>Printed page</th>
            <th>Evidence</th>
            <th>{proceeding.code} label</th>
            <th>Title</th>
            <th>PDF page</th>
          </tr>
        </thead>
        <tbody className="num">
          {rows.map((r, i) => {
            const prev = rows[i - 1];
            const tabStart = !prev || prev.volume !== r.volume || prev.tab !== r.tab;
            const classes = [r.kind !== "source" ? "sheet" : "", tabStart ? "tab-start" : ""].join(" ").trim();
            return (
              <tr key={r.leaf_id} className={classes || undefined}>
                <td>{r.volume}</td>
                <td>{r.tab}</td>
                <td>{r.leaf}</td>
                <td>{r.printed_label}</td>
                <td>{r.evidence_label ? `${r.evidence_label} v${r.version}` : ""}</td>
                <td>{r.alias ?? ""}</td>
                <td>
                  {r.kind === "source" ? r.title : LEAF_KIND_LABEL[r.kind]}
                  {r.note ? ` (${r.note})` : ""}
                </td>
                <td>{r.source_page ?? ""}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p style={{ fontSize: 11, marginTop: 12 }}>
        <span className="num">{rows.length}</span> leaves.
      </p>
    </div>
  );
}
