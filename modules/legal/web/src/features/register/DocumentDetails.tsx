import {
  CalendarOutlined, DeleteOutlined, DiffOutlined, FileTextOutlined, PlusOutlined, SafetyCertificateOutlined,
} from "@ant-design/icons";
import { useQueryClient } from "@tanstack/react-query";
import { App, Button } from "antd";
import type { ReactNode } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { correspondenceUrl, documentsUrl, evidenceUrl } from "@caseorg/ui/links/urls";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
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
  actions: RegisterRowActions;
  onAddDraft: () => void;
  onEditEvent: (event: ProceduralEventRow) => void;
  onDelete: () => void;
}

export function DocumentDetails({
  code, doc, currentVer, fileVer, filers, thread, actions, onAddDraft, onEditEvent, onDelete,
}: Props) {
  const queryClient = useQueryClient();
  const { modal } = App.useApp();
  const names = [doc.short_name && `${doc.short_name} (short name)`, ...(doc.other_names ?? [])].filter(Boolean);
  const pleading = currentVer && (doc.doc_type.is_pleading || doc.home_class === 1);
  const evidence = currentVer?.evidence;
  const label = evidence?.label;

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

  return (
    <div className="reg-inspector">
      <header className="reg-summary">
        <div className="reg-summary-title">
          <h2>{doc.display_label}</h2>
          <Button type="link" size="small" onClick={() => actions.rename(doc.id)}>Rename…</Button>
        </div>
        {names.length > 0 && <div className="muted">Also called {names.join(" · ")}</div>}
        <PropertyList labelWidth={112}>
          <Prop label="Current version">
            {currentVer ? (
              <span>
                v{currentVer.version_number} · {currentVer.status_label} (
                {currentVer.meaningful_date
                  ? `${currentVer.meaningful_date} · ${currentVer.date_kind_label}`
                  : "Undated"}
                )
              </span>
            ) : (
              "—"
            )}
          </Prop>
          {fileVer?.evidence?.label && (
            <Prop label="Source file">
              <RefLink to={evidenceUrl(code, fileVer.evidence.label)} title="Open evidence details">
                <span className="mono">{fileVer.evidence.label}</span>
              </RefLink>
              {fileVer.evidence.original_name && (
                <span className="muted"> · {fileVer.evidence.original_name}</span>
              )}
              {fileVer !== currentVer && (
                <span className="muted"> (from v{fileVer.version_number}; current version is paper only)</span>
              )}
            </Prop>
          )}
        </PropertyList>
        {(pleading || label) && (
          <div className="reg-actions-bar" role="group" aria-label="Current version actions">
            {pleading && (
              <Button icon={<FileTextOutlined aria-hidden />} onClick={() => actions.worksheet(doc.id)}>
                Paragraphs &amp; claims
              </Button>
            )}
            {label && (
              <Button icon={<SafetyCertificateOutlined aria-hidden />} onClick={() => actions.markAsEvidence(label, evidence.version)}>
                Mark as evidence
              </Button>
            )}
          </div>
        )}
      </header>

      <PanelSection title="Filing details">
        <PropertyList labelWidth={112}>
          <Prop label="Class">
            {doc.home_class}. {doc.home_class_label}
          </Prop>
          <Prop label="Type">
            {doc.doc_type.name}
            {doc.doc_type.form_number && (
              <span className="mono muted"> · Form {doc.doc_type.form_number}</span>
            )}
          </Prop>
          {doc.official_title && (
            <Prop label="Official title">{doc.official_title}</Prop>
          )}
          <Prop label="Filed / sent by">{filers}</Prop>
          <Prop label="Branch">{doc.branch_label}</Prop>
          {currentVer?.source_correspondence && (
            <Prop label="Correspondence">
              <RefLink
                to={correspondenceUrl(code, currentVer.source_correspondence.label)}
                title="Open parent correspondence message"
              >
                <span className="mono">{currentVer.source_correspondence.label}</span>
              </RefLink>{" "}
              <span className="muted">{currentVer.source_correspondence.title}</span>
            </Prop>
          )}
          {doc.related_family && (
            <Prop label="Related to">
              <RefLink to={documentsUrl(code, doc.related_family.id)}>
                {doc.related_family.display_label}
              </RefLink>
            </Prop>
          )}
          {doc.related_children.length > 0 && (
            <Prop label="Related documents">
              {doc.related_children.map((c, i) => (
                <span key={c.id}>
                  {i > 0 && ", "}
                  <RefLink to={documentsUrl(code, c.id)}>{c.display_label}</RefLink>
                </span>
              ))}
            </Prop>
          )}
          {doc.notes && <Prop label="Notes">{doc.notes}</Prop>}
        </PropertyList>
      </PanelSection>

      <PanelSection title="Versions, drafts and files" count={doc.versions.length}>
        <div className="reg-actions-bar">
          <Button type="primary" icon={<PlusOutlined aria-hidden />} onClick={() => actions.addAmended(doc.id)}>
            Add amended version
          </Button>
          <Button icon={<PlusOutlined aria-hidden />} onClick={onAddDraft}>Add draft</Button>
          {doc.versions.length >= 2 && (
            <Button icon={<DiffOutlined aria-hidden />} onClick={() => actions.compare(doc.id)}>Compare versions</Button>
          )}
        </div>
        {thread}
      </PanelSection>

      <PanelSection title="Procedural events" count={doc.events.length}>
        <div className="reg-actions-bar">
          <Button icon={<CalendarOutlined aria-hidden />} onClick={() => actions.recordEvent(doc.id)}>
            Record event / service
          </Button>
        </div>
        {doc.events.length === 0 && <p className="muted">No procedural events recorded yet.</p>}
        {doc.events.map((ev) => {
          const title = ev.title || ev.event_kind_label;
          return (
            <div key={ev.id} className="reg-event-row">
              <div className="reg-version-head">
                <strong>{title}</strong>
                <span className="num muted">{ev.event_date ?? "Undated"}</span>
              </div>
              <div className="reg-badges">
                <span className="reg-pill">{ev.event_kind_label}</span>
                {ev.actor_label && <span className="muted">by {ev.actor_label}</span>}
                {ev.source_correspondence && (
                  <RefLink to={correspondenceUrl(code, ev.source_correspondence.label)}>
                    Via <span className="mono">{ev.source_correspondence.label}</span>
                  </RefLink>
                )}
              </div>
              {ev.recipients.length > 0 && (
                <ul className="reg-recip-list">
                  {ev.recipients.map((rec) => (
                    <li key={rec.id}>
                      {rec.recipient_name || "Recipient"} — {rec.method_label}
                      {rec.served_on ? ` on ${rec.served_on}` : ""}
                      {rec.acknowledged ? " (acknowledged)" : ""}
                    </li>
                  ))}
                </ul>
              )}
              {ev.notes && <div className="muted">{ev.notes}</div>}
              <div className="reg-card-actions">
                {ev.version_number != null && <span className="muted">For v{ev.version_number}</span>}
                <Button size="small" type="link" aria-label={`Edit event: ${title}`} onClick={() => onEditEvent(ev)}>
                  Edit…
                </Button>
                <Button size="small" type="link" danger aria-label={`Delete event: ${title}`} onClick={() => deleteEvent(ev)}>
                  Delete
                </Button>
              </div>
            </div>
          );
        })}
      </PanelSection>

      <footer className="reg-delete">
        <Button danger icon={<DeleteOutlined aria-hidden />} onClick={onDelete}>Delete document…</Button>
      </footer>
    </div>
  );
}
