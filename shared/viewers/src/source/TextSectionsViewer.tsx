import { Tooltip, Typography } from "antd";
import { useCallback, useState } from "react";
import type { EvidenceUse } from "../pdf/types";
import type { TextFocus } from "./readerPins";
import { BlockTextPane, type PaneSelection } from "./BlockTextPane";
import { PassageBar } from "./PassageBar";
import type { ReaderModel } from "./types";
import "./source.css";

interface Props {
  code: string;
  model: ReaderModel;
  focus?: TextFocus;
  uses?: EvidenceUse[];
  defaultClaim?: string;
}

/** Cite the stored text. Only HTML has a separate, sandboxed preview. */
export function TextSectionsViewer({ code, model, focus, uses, defaultClaim }: Props) {
  const [sel, setSel] = useState<PaneSelection | null>(null);
  const [error, setError] = useState<string | null>(null);
  const onSelect = useCallback((s: PaneSelection | null, err?: string) => {
    setSel(s);
    setError(err ?? null);
  }, []);
  const html = model.kind === "html";
  const omitted = Object.entries(model.preview?.omitted ?? {});
  const total = omitted.reduce((n, [, c]) => n + c, 0);

  return (
    <div className="src-viewer">
      <PassageBar
        code={code}
        runId={model.run?.id}
        earlierGeneration={model.historical ? model.run?.generation : undefined}
        defaultClaim={defaultClaim}
        pending={sel?.pending ?? null}
        error={error}
        onClear={() => {
          setSel(null);
          setError(null);
          window.getSelection()?.removeAllRanges();
        }}
        hint={
          <>
            Select text in <b>Reading text</b> to link, or copy a citation.{html && " The preview is for looking only."}
          </>
        }
      />
      {total > 0 && (
        <div className="src-note" role="note">
          <span>
            {total} item{total === 1 ? "" : "s"} that could load from the internet or run code were left out of the
            preview: {omitted.map(([what, n]) => `${what} × ${n}`).join(", ")}
          </span>
        </div>
      )}
      <div className={html ? "src-split" : "src-single"}>
        {html && <section className="src-pane" aria-label="Sanitized preview">
          <div className="src-pane__head">
            <Tooltip title={`Rendered in a sandbox with no scripts and no network access (${model.preview?.csp ?? ""})`}>
              <span>Preview · sandboxed, nothing fetched</span>
            </Tooltip>
          </div>
          {model.preview?.url ? (
            <iframe
              className="src-frame"
              title={`Sanitized preview of ${model.label}`}
              src={model.preview.url}
              sandbox=""
              referrerPolicy="no-referrer"
              loading="lazy"
            />
          ) : (
            <div className="src-pane__body">
              <Typography.Text type="secondary">The preview is not ready yet.</Typography.Text>
            </div>
          )}
        </section>}
        <section className="src-pane" aria-label="Reading text">
          <div className="src-pane__head">
            <span>Reading text · {model.blocks.length} passages</span>
            {model.run?.details?.encoding && <span className="mono">{String(model.run.details.encoding)}</span>}
          </div>
          <div className="src-pane__body">
            <BlockTextPane
              code={code}
              label={model.label}
              version={model.version}
              blocks={model.blocks}
              uses={uses}
              focus={focus}
              currentClaim={defaultClaim}
              citable={model.citable}
              onSelect={onSelect}
              ariaLabel={html ? "Reading text of the HTML file" : "Reading text of " + model.kind_help}
              emptyText="No reading text was found in this file."
            />
          </div>
        </section>
      </div>
    </div>
  );
}
