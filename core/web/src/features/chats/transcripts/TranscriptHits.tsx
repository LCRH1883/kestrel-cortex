import { SoundOutlined } from "@ant-design/icons";
import { Alert } from "antd";
import { ListRow } from "@caseorg/ui/shell/parts";
import type { ChatRef } from "../api";
import { useTranscriptHits } from "../languages/api";
import { plural } from "../format";

/**
 * Under "Find in this chat": the voice notes whose transcript contains the words. Each is shown as a transcript
 * ("in the transcript of <file>"), never as a message's text, and jumps to the message that sent the voice note.
 */
export function TranscriptHits({ chat, q, selected, onJump }: { chat: ChatRef; q: string; selected?: number; onJump: (seq: number) => void }) {
  const found = useTranscriptHits(chat, q);
  const hits = found.data?.hits ?? [];
  if (found.isError) return <Alert type="error" showIcon title={found.error.message} style={{ margin: "4px 12px" }} />;
  if (!hits.length) return null;
  return (
    <div role="list" aria-label={`Voice-note transcripts containing “${q}”`} className="chat-transcript-hits">
      <p className="muted chat-small chat-side-pad">
        “{q}” in {plural(hits.length, "voice-note transcript")} (not message text):
      </p>
      {hits.map((h) => (
        <div role="listitem" key={h.transcript}>
          <ListRow
            selected={h.seq != null && h.seq === selected}
            title={h.snippet}
            onClick={() => h.seq != null && onJump(h.seq)}
            secondary={
              <span className="chat-source-meta">
                <span>
                  <SoundOutlined aria-hidden /> in the transcript of {h.name}
                </span>
                <span className="muted">
                  {h.status_label.toLowerCase()}
                  {h.seq != null ? ` · message ${h.seq}` : " · not linked to a message (see the Media tab)"}
                </span>
              </span>
            }
          />
        </div>
      ))}
    </div>
  );
}
