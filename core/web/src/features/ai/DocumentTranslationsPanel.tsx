import { api } from "@caseorg/api-client/api";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { useQuery } from "@tanstack/react-query";
import { Button } from "antd";
import { translatedByWords, translationName, translationsFor, type DocumentTranslation } from "./documentTranslations";
import { readerUrl } from "@caseorg/ui/links/urls";
import { AiMark } from "./AiMark";
import { LeftOutNote } from "./LeftOutNote";
import { MarkedText } from "./MarkedText";
import "./documentSummary.css";

/**
 * The accepted AI translations of the version being read, beside the original in the reader's right panel. Shows
 * nothing when there are none: they are suggested by an AI agent and accepted in Inbox → AI suggestions.
 */
export function DocumentTranslationsPanel({ code, label, version, page, onPage }: {
  code: string; label: string; version: number; page: number; onPage: (page: number) => void;
}) {
  const found = useQuery({
    queryKey: ["ai-translations", code, label, version],
    queryFn: () => api<{ translations: DocumentTranslation[] }>(
      `proceedings/${encodeURIComponent(code)}/ai/translations/${encodeURIComponent(label)}?version=${version}`),
  });
  const rows = found.data?.translations ?? [];
  if (rows.length === 0) return null;
  const { here, pages } = translationsFor(rows, page);
  return (
    <PanelSection title="Translation">
      <div className="dsum">
        {here.map((t) => (
          <div key={t.id}>
            <p className="dsum-mark">
              <AiMark>AI translation</AiMark> {translationName(t)}
            </p>
            <p className="dsum-text" lang={t.language}><MarkedText text={t.text} to={readerUrl(code, label, version, t.page)} /></p>
            <LeftOutNote code={code} places={t.left_out} />
            <p className="dsum-meta">
              {[translatedByWords(t), t.accepted_at && formatDateTime(t.accepted_at)].filter(Boolean).join(" · ")}
            </p>
          </div>
        ))}
        <p className="dsum-note">
          {here.length > 0 ? "Not a certified translation. The original is the record." : "This page has no translation."}
        </p>
        {pages.length > 0 && (
          <p className="dsum-note">
            Other translated pages:{" "}
            {pages.map((n) => (
              <Button key={n} type="link" size="small" aria-label={`Go to page ${n}`} onClick={() => onPage(n)}>{n}</Button>
            ))}
          </p>
        )}
      </div>
    </PanelSection>
  );
}
