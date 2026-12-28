import { passageText } from "@caseorg/viewers/pdf/cite";
import { CalendarOutlined, FileTextOutlined, FlagOutlined, PlusSquareOutlined } from "@caseorg/ui/icons";
import { api, type ClaimRow } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatUrl } from "@caseorg/ui/links/urls";
import { anchorWhere, readerHref, type Anchor } from "@caseorg/viewers/pdf/types";
import { PassageToolsContext, type PassageToolRequest } from "@caseorg/viewers/source/passageTools";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Modal, Skeleton } from "antd";
import { createContext, useContext, useEffect, useState, type ComponentType, type ReactNode } from "react";
import { NewEventForm } from "../chronology/EventForms";
import { ImportanceControl } from "../evidence/ImportanceControl";
import { AddPassageToEvent } from "./capture/EventCapturePanel";

export interface PropositionFromPassageProps {
  code: string;
  anchor: Anchor;
  onClose: () => void;
}

const PropositionForm = createContext<ComponentType<PropositionFromPassageProps> | null>(null);
const flag = { key: "flag", label: "Set importance", icon: <FlagOutlined /> };
const event = { key: "event", label: "New event", icon: <CalendarOutlined /> };
const existing = { key: "existing", label: "Add to existing event", icon: <PlusSquareOutlined /> };
const proposition = { key: "proposition", label: "Create proposition", icon: <FileTextOutlined /> };
// In the reader, New event and Add to existing event open in the right panel (capture/EventCapture.tsx);
// elsewhere they use this dialog.
const standard = { items: [flag, event, existing], Dialog: PassageDialog };
const withPropositions = { items: [flag, proposition, event, existing], Dialog: PassageDialog };

export function PassageToolProvider({ createProposition, children }: {
  createProposition?: ComponentType<PropositionFromPassageProps>;
  children: ReactNode;
}) {
  return (
    <PropositionForm.Provider value={createProposition ?? null}>
      <PassageToolsContext.Provider value={createProposition ? withPropositions : standard}>
        {children}
      </PassageToolsContext.Provider>
    </PropositionForm.Provider>
  );
}

function PassageDialog({ request, onClose }: { request: PassageToolRequest; onClose: () => void }) {
  const { code, tool, resolve } = request;
  const [anchor, setAnchor] = useState<Anchor>();
  const [error, setError] = useState<Error>();
  const CreateProposition = useContext(PropositionForm);
  useEffect(() => {
    let active = true;
    resolve().then(
      (passage) => { if (active) setAnchor(passage); },
      (failure: Error) => { if (active) setError(failure); },
    );
    return () => { active = false; };
  }, [resolve]);

  const title = { flag: "Set importance", event: "New event from passage", existing: "Add passage to an existing event" }[tool]
    ?? "Create factual proposition";
  return (
    <Modal open title={title} footer={null} onCancel={onClose} width={580}>
      {error && <Alert showIcon type="error" title={error.message} />}
      {!anchor && !error && <Skeleton active paragraph={{ rows: 2 }} />}
      {anchor && (
        <div style={{ display: "grid", gap: 12 }}>
          <div>
            <RefLink to={sourceHref(code, anchor)}>
              {anchor.label} v{anchor.version} · {anchorWhere(anchor)}
            </RefLink>
            <div className="quote" aria-label={anchor.words ? "Quoted passage" : "Quoted passage (as stored)"} style={{ maxHeight: 160, overflow: "auto" }}>
              {passageText(anchor)}
            </div>
          </div>
          {tool === "flag" && <ImportanceControl code={code} label={anchor.label} anchorId={anchor.id} />}
          {tool === "event" && <EventFromPassage code={code} anchor={anchor} claim={request.defaultClaim} onClose={onClose} />}
          {tool === "existing" && <AddPassageToEvent code={code} anchor={anchor} onClose={onClose} />}
          {tool === "proposition" && CreateProposition && <CreateProposition code={code} anchor={anchor} onClose={onClose} />}
        </div>
      )}
    </Modal>
  );
}

function sourceHref(code: string, anchor: Anchor) {
  if (anchor.version_kind === "chat") {
    return chatUrl(code, anchor.label, { v: anchor.version, gen: anchor.run?.generation, anchor: anchor.id });
  }
  return readerHref(code, anchor.label, anchor.version, anchor.page_start, anchor.id);
}

function EventFromPassage({ code, anchor, claim, onClose }: {
  code: string; anchor: Anchor; claim?: string; onClose: () => void;
}) {
  const qc = useQueryClient();
  const claims = useQuery({ queryKey: ["claims", code], queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`) });
  return (
    <NewEventForm
      code={code}
      claim={claim}
      claims={claims.data}
      initial={{ precision: "unknown" }}
      source={{
        anchor: async () => anchor.id,
        sourceText: `${anchor.label} v${anchor.version} · ${anchorWhere(anchor)}`,
        wording: anchor.quote || anchor.description,
      }}
      onDone={() => {
        void qc.invalidateQueries({ queryKey: ["comments", code, anchor.label, anchor.version] });
        onClose();
      }}
      onCancel={onClose}
    />
  );
}
