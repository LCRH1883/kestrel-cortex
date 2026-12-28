import {
  ClaimsIcon, CommentOutlined, FlagOutlined, ReadOutlined, SafetyCertificateOutlined, UserOutlined,
} from "@caseorg/ui/icons";

/** What someone is in the case, as an icon and the word. Our side is tinted and the other side outlined; Side says it in words. */
export function RoleChip({ role, label, side, title }: { role: string; label: string; side?: string; title?: string }) {
  const party = !["witness", "lawyer", "expert", "custodian", "professional", "mentioned", "other"].includes(role);
  const Icon = role === "witness" ? CommentOutlined : role === "expert" ? ReadOutlined : role === "lawyer" ? ClaimsIcon
    : !party ? UserOutlined : side === "opposing" ? SafetyCertificateOutlined : FlagOutlined;
  const tone = party && (side === "ours" || side === "opposing") ? ` role-chip--${side}` : "";
  return <span className={`chip role-chip${tone}`} title={title}><Icon aria-hidden />{label}</span>;
}
