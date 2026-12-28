import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { correspondenceUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { HeaderActionsInto } from "@caseorg/ui/shell/PageHeader";
import { usePopTitle, type PopItem } from "@caseorg/ui/popout/popOut";
import "../correspondence/correspondence.css";
import { MessageDetail, useMessage } from "../correspondence/MessageDetail";
import { PopProblem } from "./PopProblem";
import "./popContents.css";
import "./popPanels.css";

/** A case email in a window of its own: the same message as the Correspondence screen. `id` is its label (COR-0004). */
export default function EmailPop({ item: { code, id: label } }: { item: PopItem }) {
  const navigate = useNavigate();
  const [actions, setActions] = useState<HTMLElement | null>(null);
  const mail = useMessage(code, label);
  const d = mail.data;
  usePopTitle(d && {
    label: <RefLink className="id" to={correspondenceUrl(code, d.label)}>{d.label}</RefLink>,
    labelText: d.label,
    title: d.subject || "(no subject)",
  });
  if (mail.isError && !d) return <PopProblem missing={`${label} is not in ${code}.`} error={mail.error} onRetry={() => void mail.refetch()} />;
  return (
    <div className="pop-email">
      <div className="pop-actions" ref={setActions} />
      <HeaderActionsInto actions={actions}>
        <MessageDetail code={code} label={label} onOpenEvidence={(ev) => navigate(evidenceUrl(code, ev))} />
      </HeaderActionsInto>
    </div>
  );
}
