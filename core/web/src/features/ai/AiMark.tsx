import { AiIcon } from "@caseorg/ui/icons";
import type { ReactNode } from "react";
import "./aiMark.css";

/** Marks words written by AI: the teal AI icon and what it is, e.g. "AI-written", "AI translation", "AI model". */
export function AiMark({ children, plain }: { children: ReactNode; /** Without the tint, e.g. in a table cell. */ plain?: boolean }) {
  return <span className={`ai-mark${plain ? " ai-mark--plain" : ""}`}><AiIcon aria-hidden />{children}</span>;
}
