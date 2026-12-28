import { DeleteOutlined, EditOutlined, FileSearchOutlined, FileTextOutlined, HistoryOutlined, PlusOutlined, SafetyCertificateOutlined } from "@caseorg/ui/icons";
import { RecordLinks } from "@caseorg/core-web/features/links/RecordLinks";
import { useQueryClient } from "@tanstack/react-query";
import { App, Button } from "antd";
import type { ReactNode } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { correspondenceUrl, documentsUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import { MoreMenu } from "@caseorg/ui/menus/MoreMenu";
import { ItemHead } from "@caseorg/ui/shell/itemParts";
import { PanelSection, Prop, PropertyList, StatusChip } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { deleteRegisterEvent } from "./api";
import type { RegisterRowActions } from "./registerMenus";
import type { ProceduralEventRow, RegisterFamilyDetail, RegisterVersion } from "./types";

interface Props {
  code: string;
  doc: RegisterFamilyDetail;
  currentVer?: RegisterVersion;
  fileVer?: RegisterVersion;
  filers: ReactNode;
  thread: ReactNode;
  /** The Reply section (ReplyDate.tsx). */
  reply: ReactNode;
  actions: RegisterRowActions;
  onEditEvent: (event: ProceduralEventRow) => void;
}

export function DocumentDetails({
  code, doc, currentVer, fileVer, filers, thread, reply, actions, onEditEvent,
}: Props) {
  const queryClient = useQueryClient();
  const { modal } = App.useApp();
  const names = [doc.short_name && `${doc.short_name} (short name)`, ...(doc.other_names ?? [])].filter(Boolean);
  const pleading = currentVer && (doc.doc_type.is_pleading || doc.home_class === 1);

  function deleteEvent(ev: ProceduralEventRow) {
    modal.confirm({
      title: `Delete "${ev.title || ev.event_kind_label}"?`,
      content: "The event and the record of who was served are removed from this document.",
      okText: "Delete",
      okButtonProps: { danger: true },
      onOk: async () => {
        const updated = await deleteRegisterEvent(code, doc.id, ev.id);
        queryClient.setQueryData(["register-detail", code, updated.id], updated);
        void queryClient.invalidateQueries({ queryKey: ["court-timeline", code] });
      },
    });
  }

  const versionLine = currentVer
    ? [`Version ${currentVer.version_number}`, doc.ended ? "last version" : currentVer.status_label.toLowerCase(),
        currentVer.meaningful_date ? `${currentVer.date_kind_label.toLowerCase()} ${formatDate(currentVer.meaningful_date)}` : "undated"].join(" · ")
    : "No version yet";

  return (
    <div className="court-panel">
      <ItemHead
        meta={versionLine}
        title={<>{doc.display_label} <RecordLinks code={code} source={`document:${doc.id}`} /></>}
        status={doc.ended ? <StatusChip tone="warn">Not in force</StatusChip> : undefined}
        actions={pleading ? (
          <Button type="primary" icon={<FileTextOutlined aria-hidden />} onClick={() => actions.worksheet(doc.id)}>
            Paragraphs and answers
          </Button>
        ) : undefined}
      >
        {names.length > 0 && <div className="muted">Also called {names.join(" · ")}</div>}
        {doc.ended && (
          <div>
            It {doc.ended.text}.{" "}
            {doc.ended.replaced_by && <RefLink to={documentsUrl(code, doc.ended.replaced_by.id)}>Open the new document</RefLink>}
          </div>
        )}
      </ItemHead>

      {reply}

      <PanelSection title="Filing details">
        <PropertyList>
          <Prop label="Type">{doc.doc_type.name}{doc.doc_type.form_number && ` · Form ${doc.doc_type.form_number}`}</Prop>
          <Prop label="Class">{doc.home_class}. {doc.home_class_label}</Prop>
          {doc.official_title && <Prop label="Official title">{doc.official_title}</Prop>}
          <Prop label="Filed / sent by">{filers}</Prop>
          <Prop label="Branch">{doc.branch_label}</Prop>
          {fileVer?.evidence?.label && (
            <Prop label="Source file">
              <RefLink to={evidenceUrl(code, fileVer.evidence.label)} title="Open evidence details">
                <span className="mono">{fileVer.evidence.label}</span>
              </RefLink>
              {fileVer.evidence.original_name && <span className="muted"> · {fileVer.evidence.original_name}</span>}
              {fileVer !== currentVer && (
                <span className="muted"> (from v{fileVer.version_number}; current version is paper only)</span>
              )}
            </Prop>
          )}
          {currentVer?.source_correspondence && (
            <Prop label="Letter or email">
              <RefLink to={correspondenceUrl(code, currentVer.source_correspondence.label)} title="Open parent correspondence message">
                <span className="mono">{currentVer.source_correspondence.label}</span>
              </RefLink>{" "}
              <span className="muted">{currentVer.source_correspondence.title}</span>
            </Prop>
          )}
          {doc.related_family && (
            <Prop label="Related to">
              <RefLink to={documentsUrl(code, doc.related_family.id)}>{doc.related_family.display_label}</RefLink>
            </Prop>
          )}
          {doc.related_children.length > 0 && (
            <Prop label="Related documents">
              {doc.related_children.map((c, i) => (
                <span data-record-row key={c.id}>
                  {i > 0 && ", "}
                  <RefLink to={documentsUrl(code, c.id)}>{c.display_label}</RefLink>
                </span>
              ))}
            </Prop>
          )}
          {doc.notes && <Prop label="Notes">{doc.notes}</Prop>}
        </PropertyList>
      </PanelSection>

      <PanelSection title="Versions" count={doc.versions.length}>
        {thread}
        <div className="court-buttons">
          <Button size="small" onClick={() => actions.addAmended(doc.id)}>Add amended version</Button>
          {doc.versions.length >= 2 && <Button size="small" onClick={() => actions.compare(doc.id)}>Compare versions</Button>}
        </div>
      </PanelSection>

      <PanelSection title="Court events" count={doc.events.length} extra={
        <Button size="small" type="text" icon={<PlusOutlined aria-hidden />} title="Record an event or service"
          onClick={() => actions.recordEvent(doc.id)}>
          Record event
        </Button>
      }>
        {doc.events.length === 0 && <p className="muted">No court events recorded yet.</p>}
        <ul className="court-lines">
          {doc.events.map((ev) => (
            <DocumentEvent key={ev.id} code={code} event={ev} onEdit={() => onEditEvent(ev)} onDelete={() => deleteEvent(ev)} />
          ))}
        </ul>
      </PanelSection>
    </div>
  );
}

function DocumentEvent({ code, event: ev, onEdit, onDelete }: {
  code: string; event: ProceduralEventRow; onEdit: () => void; onDelete: () => void;
}) {
  const title = ev.title || ev.event_kind_label;
  return (
    <li className="court-line">
      <div className="cell2">
        <span className="cell2-plain">{title}</span>
        <span className="cell2-sub">
          <span>{formatDate(ev.event_date, "Undated")}</span>
          {ev.title && <span>{ev.event_kind_label}</span>}
          {ev.actor_label && <span>by {ev.actor_label}</span>}
          {ev.version_number != null && <span>v{ev.version_number}</span>}
          {ev.source_correspondence && (
            <span><RefLink to={correspondenceUrl(code, ev.source_correspondence.label)}>
              <span className="mono">{ev.source_correspondence.label}</span>
            </RefLink></span>
          )}
        </span>
        {ev.recipients.map((rec) => (
          <span key={rec.id} className="cell2-sub">
            <span>To {rec.recipient_name || "Recipient"}</span>
            <span>{rec.method_label}{rec.served_on ? `, ${formatDate(rec.served_on)}` : ""}</span>
            {rec.acknowledged && <span>acknowledged</span>}
          </span>
        ))}
        {ev.notes && <span className="cell2-sub">{ev.notes}</span>}
      </div>
      <MoreMenu label={`Actions for event: ${title}`} items={[
        { key: "edit", label: "Edit…", icon: <EditOutlined />, onSelect: onEdit },
        { key: "delete", label: "Delete…", icon: <DeleteOutlined />, danger: true, onSelect: onDelete },
      ]} />
    </li>
  );
}

/** The ⋯ menu of the document's panel: what is done less often than reading it. */
export function documentMenu(doc: RegisterFamilyDetail, currentVer: RegisterVersion | undefined, a: RegisterRowActions & {
  addDraft: () => void; history: () => void; reader?: () => void; remove: () => void;
}): ContextMenuItem[] {
  const evidence = currentVer?.evidence;
  const pleading = currentVer && (doc.doc_type.is_pleading || doc.home_class === 1);
  const items: (ContextMenuItem | false | undefined)[] = [
    a.reader && { key: "reader", label: "Full reader", icon: <FileSearchOutlined />, onSelect: a.reader },
    pleading && doc.versions.length >= 2 && { key: "history", label: "Pleading history", icon: <HistoryOutlined />, onSelect: a.history },
    { key: "rename", label: "Rename…", icon: <EditOutlined />, onSelect: () => a.rename(doc.id) },
    { key: "draft", label: "Add draft…", icon: <PlusOutlined />, onSelect: a.addDraft },
    !!evidence?.label && {
      key: "evidence", label: "Mark as evidence", icon: <SafetyCertificateOutlined />,
      onSelect: () => a.markAsEvidence(evidence.label!, evidence.version),
    },
    { type: "divider", key: "d-delete" },
    { key: "delete", label: "Delete document…", icon: <DeleteOutlined />, danger: true, onSelect: a.remove },
  ];
  return items.filter((item): item is ContextMenuItem => !!item);
}
