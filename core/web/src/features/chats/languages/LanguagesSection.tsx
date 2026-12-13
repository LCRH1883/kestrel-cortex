import { Alert, Button } from "antd";
import { PanelSection } from "@caseorg/ui/shell/parts";
import type { ChatRef } from "../api";
import { plural } from "../format";
import { useChatLanguages, useDetectLanguages } from "./api";
import { languageName, stateWords } from "./words";

/**
 * Translation tab: how many messages are in each language, worked out on this computer. A message too short to tell
 * (a word, a name, a link) is counted as such and never guessed. Nothing here changes a message.
 */
export function LanguagesSection({ chat }: { chat: ChatRef }) {
  const languages = useChatLanguages(chat);
  const detect = useDetectLanguages(chat);
  const d = languages.data;
  if (!d) return null;
  return (
    <PanelSection title="Languages in this chat">
      <div className="chat-form">
        {d.detected > 0 && (
          <ul className="chat-language-counts" aria-label="Messages per language">
            {d.counts.map((c) => (
              <li key={c.language}>
                {languageName(c.language)}: <span className="num">{plural(c.count, "message")}</span>
              </li>
            ))}
            {d.mixed > 0 && (
              <li>
                More than one language: <span className="num">{plural(d.mixed, "message")}</span>
              </li>
            )}
            {d.unknown > 0 && (
              <li>
                Too short to tell: <span className="num">{plural(d.unknown, "message")}</span>
              </li>
            )}
          </ul>
        )}
        <p className="muted chat-small">{stateWords(d)}</p>
        {d.available && (d.pending > 0 || d.stale) && (
          <Button size="small" loading={detect.isPending} disabled={detect.isSuccess && d.pending > 0} onClick={() => detect.mutate()}>
            {d.stale && !d.pending ? "Detect again" : "Detect languages"}
          </Button>
        )}
        {detect.isSuccess && d.pending > 0 && <span className="muted chat-small"> Working through the messages…</span>}
        {detect.isError && <Alert type="error" showIcon title={detect.error.message} />}
      </div>
    </PanelSection>
  );
}
