import { BorderOutlined, EnvironmentOutlined, FileOutlined, TagOutlined } from "@caseorg/ui/icons";
import { kindName } from "./thingWords";

/** The icon of a place or thing's kind; the kind is always written beside it or in its details. */
export function KindIcon({ kind }: { kind: string }) {
  if (kind === "place") return <EnvironmentOutlined aria-hidden />;
  if (kind === "object") return <BorderOutlined aria-hidden />;
  if (kind === "document_not_held") return <FileOutlined aria-hidden />;
  return <TagOutlined aria-hidden />;
}

export function KindChip({ kind }: { kind: string }) {
  return <span className="chip role-chip"><KindIcon kind={kind} />{kindName(kind)}</span>;
}
