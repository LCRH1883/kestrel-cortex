import { Tag } from "antd";
import type { Stance } from "@caseorg/api-client/api";

// Every stance has a text label; colour is a secondary cue only.
const STANCE: Record<Stance, { label: string; color: string }> = {
  alleges: { label: "Alleges", color: "geekblue" },
  admits: { label: "Admits", color: "blue" },
  denies: { label: "Denies", color: "volcano" },
  partly: { label: "Admits in part", color: "gold" },
  no_knowledge: { label: "Outside knowledge", color: "default" },
  not_answered: { label: "Not answered", color: "purple" },
};

export function StanceTag({ stance, party }: { stance: Stance; party?: string }) {
  const s = STANCE[stance];
  return (
    <Tag color={s.color} style={{ marginInlineEnd: 4 }}>
      {party ? `${party}: ` : ""}
      {s.label}
    </Tag>
  );
}
