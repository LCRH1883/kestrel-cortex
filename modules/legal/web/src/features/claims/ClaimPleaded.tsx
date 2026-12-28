import { useState } from "react";
import { useNavigate } from "react-router-dom";
import type { ParagraphRef } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { documentsUrl, readerUrl } from "@caseorg/ui/links/urls";
import { useContextMenuAt } from "@caseorg/ui/menus/useContextMenuAt";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { pleadingHistoryUrl } from "../register/historyText";
import { ClaimSection } from "./ClaimSection";
import type { LegalBrief, RegisterPleaded } from "./legalApi";
import { copyItem, newTabItem, tidy, useMenuKit } from "./menuKit";
import { TextAction } from "./ui";

/** The words as pleaded, with their source; earlier filed wording stays one click away. */
export function ClaimPleaded({ code, brief }: { code: string; brief: LegalBrief }) {
  const [open, setOpen] = useState(false);
  const allegations = brief.pleaded.filter((p) => p.is_current && p.doc_type !== "Response to civil claim");
  const earlier = brief.pleaded.filter((p) => !p.is_current);
  const register = brief.register_pleaded ?? [];
  const current = register.filter((p) => p.is_current);
  const replaced = register.filter((p) => !p.is_current);
  const older = earlier.length + replaced.length;
  const none = allegations.length + current.length === 0;
  return (
    <ClaimSection
      title="Pleaded"
      count={allegations.length + current.length > 1 ? allegations.length + current.length : undefined}
      extra={older > 0 && (
        <TextAction className="cl-link" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? "Hide earlier wording" : `Earlier wording${older > 1 ? ` (${older})` : ""}`}
        </TextAction>
      )}
    >
      {none && <p className="muted">No current pleaded paragraph.</p>}
      {allegations.map((p) => <PleadedParagraph key={p.id} p={p} />)}
      {current.map((p) => <RegisterParagraph key={`r${p.id}`} p={p} code={code} />)}
      {open && earlier.map((p) => <PleadedParagraph key={p.id} p={p} />)}
      {open && replaced.map((p) => <RegisterParagraph key={`r${p.id}`} p={p} code={code} />)}
    </ClaimSection>
  );
}

function PleadedParagraph({ p }: { p: ParagraphRef }) {
  const kit = useMenuKit();
  const { bind, menu } = useContextMenuAt();
  return (
    <div
      className="cl-para"
      {...bind(() => [
        copyItem(kit, "copy-text", "Copy paragraph text", p.text),
        copyItem(kit, "copy-cite", "Copy citation", `${p.version_title} ¶ ${p.label}`),
      ])}
    >
      {menu}
      <div className={`quote cl-pleaded${p.is_current ? "" : " superseded"}`}>{p.text}</div>
      <div className="cl-source">
        {[`${p.version_title} ¶${p.label}`, p.filed_on && `filed ${formatDate(p.filed_on)}`, !p.is_current && "replaced"]
          .filter(Boolean).join(" · ")}
      </div>
    </div>
  );
}

/** A paragraph from an imported pleading in the document register, with links to the document and its page. */
function RegisterParagraph({ p, code }: { p: RegisterPleaded; code: string }) {
  const navigate = useNavigate();
  const kit = useMenuKit();
  const { bind, menu } = useContextMenuAt();
  const where = [p.part, `¶${p.label}`].filter(Boolean).join(" ");
  const page =
    p.evidence_label && p.evidence_version != null
      ? readerUrl(code, p.evidence_label, p.evidence_version, p.page ?? 1)
      : null;
  const history = pleadingHistoryUrl(code, p.family_id, { paragraph: p.id });
  return (
    <div
      className="cl-para"
      {...bind(() =>
        tidy([
          !!page && { key: "page", label: p.page ? `Open page ${p.page}` : "Open the file", onSelect: () => navigate(page) },
          !!page && newTabItem(kit, page),
          { key: "doc", label: `Open ${p.family_title} in documents`, onSelect: () => navigate(documentsUrl(code, p.family_id)) },
          { key: "history", label: "What changed since…", onSelect: () => navigate(history) },
          { type: "divider" },
          copyItem(kit, "copy-text", "Copy paragraph text", p.text),
          copyItem(kit, "copy-cite", "Copy citation", `${p.family_title} ${where}`),
        ]),
      )}
    >
      {menu}
      <div className={`quote cl-pleaded${p.is_current ? "" : " superseded"}`}>{p.text}</div>
      <div className="cl-source">
        <RefLink to={documentsUrl(code, p.family_id)} title="Open in court documents">{p.family_title} {where}</RefLink>
        {p.filed_on && ` · filed ${formatDate(p.filed_on)}`}
        {p.role !== "material_fact" && ` · ${p.role_label}`}
        {!p.is_current && ` · version ${p.version_number}: ${p.standing_label.toLowerCase()}`}
        {page && <> · <RefLink to={page}>{p.page ? `page ${p.page}` : "open"}</RefLink></>}
        {p.in_force && (
          <> · <RefLink to={history}>version {p.in_force.version_number} is in force now: see what changed</RefLink></>
        )}
      </div>
    </div>
  );
}
