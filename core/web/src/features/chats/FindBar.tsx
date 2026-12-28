import { Button, Input } from "antd";
import { useEffect, useState, type ReactNode } from "react";
import { PickMenu } from "@caseorg/ui/menus/PickMenu";

/** Under the open chat's toolbar: words, people and language; the messages below follow. */
export function FindBar({ q, sender, language = "", languages = [], personFilter, onChange, children }: {
  q: string;
  sender: string;
  /** The language filter in force and its choices (none when no language was detected in this chat). */
  language?: string;
  languages?: { value: string; label: string }[];
  personFilter: ReactNode;
  onChange: (next: { q?: string; sender?: string; lang?: string }) => void;
  /** Hits that are not messages (words in voice-note transcripts), for the words last searched. */
  children?: (searched: string) => ReactNode;
}) {
  const [text, setText] = useState(q);
  // The words last searched for: kept when a transcript hit clears the message filter to jump to its message.
  const [searched, setSearched] = useState(q);
  useEffect(() => {
    setText(q); // Back/Forward changes ?q=
    if (q) setSearched(q);
  }, [q]);
  return (
    <div className="chat-findbar" role="search" aria-label="Find in this chat">
      <div className="chat-find">
        <Input.Search size="small" allowClear autoFocus placeholder="Words in a message or a sender" aria-label="Search this chat"
          value={text} onChange={(e) => setText(e.target.value)}
          onSearch={(v) => {
            setSearched(v.trim());
            onChange({ q: v.trim() });
          }} />
        {personFilter}
        {languages.length > 0 && <PickMenu label="Language" value={language} options={languages} onChange={(v) => onChange({ lang: v })} />}
        {(q || sender || language) && <Button type="text" size="small" onClick={() => {
          setSearched("");
          onChange({ q: "", sender: "", lang: "" });
        }}>Clear</Button>}
      </div>
      {searched && children?.(searched)}
    </div>
  );
}
