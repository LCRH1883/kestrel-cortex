import { WarningOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { markedParts } from "./leftOutText";
import "./leftOutNote.css";

/** A translation's text. Where a part was not translated, an icon and words stand out, with a link to the original. */
export function MarkedText({ text, to }: { text: string; to?: string }) {
  const parts = markedParts(text);
  if (!parts.includes(null)) return <>{text}</>;
  return (
    <>
      {parts.map((part, i) => part ?? (
        <span key={i} className="lon-mark" role="note" lang="en">
          <WarningOutlined aria-hidden /> Not translated: this part is addressed to an AI.{" "}
          {to ? <RefLink to={to}>Read the original</RefLink> : "Read the original."}
        </span>
      ))}
    </>
  );
}
