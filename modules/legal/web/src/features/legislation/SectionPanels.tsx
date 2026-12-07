import { DeleteOutlined, EditOutlined, ExportOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Form, Input, Popconfirm, Select, Tooltip, type GetRef } from "antd";
import { useEffect, useRef, useState } from "react";
import { api, type ClaimRow } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { argumentUrl, claimUrl } from "@caseorg/ui/links/urls";
import { PanelSection, Prop, PropertyList } from "@caseorg/ui/shell/parts";
import type { ArgumentRow } from "../claims/legalApi";
import {
  addNote,
  addUse,
  deleteNote,
  deleteUse,
  roleLabel,
  SECTION_ROLES,
  updateNote,
  type SectionContext,
  type SectionDetail,
  type SectionNote,
  type SectionRole,
  type SectionUse,
} from "./api";
import { formatDate, formatDateTime } from "@caseorg/ui/time/zoneTime";

export const contextKey = (code: string, sectionId: number) => ["legislation-context", code, sectionId];

export function sectionTitle(s: { label: string; heading?: string }) {
  return `s. ${s.label}${s.heading ? ` — ${s.heading}` : ""}`;
}

/** The section's identity and the Official version link. */
export function SectionFacts({ section }: { section: SectionDetail }) {
  return (
    <>
      <div className="au-detail-head">
        <div style={{ fontWeight: 600 }}>
          {section.instrument.short_title} <span className="mono">s. {section.label}</span>
        </div>
        {section.heading && <div>{section.heading}</div>}
        <div className="mono muted">{section.instrument.citation}</div>
      </div>
      <div className="chr-actions">
        {section.instrument.official_url && (
          <Button
            size="small"
            type="text"
            icon={<ExportOutlined />}
            href={section.instrument.official_url}
            target="_blank"
            rel="noopener noreferrer"
            title={section.instrument.official_url}
          >
            Official version
          </Button>
        )}
      </div>
      <PanelSection title="Section">
        <PropertyList>
          <Prop label="Instrument">
            <span className="mono">{section.instrument.code}</span>
          </Prop>
          <Prop label="Section">
            <span className="mono">{section.label}</span>
          </Prop>
          <Prop label="Part">{section.path || null}</Prop>
          {section.repealed && (
            <Prop label="Status">
              <span className="u5-flag">
                <span className="dot m-ring" aria-hidden />
                Repealed
              </span>
            </Prop>
          )}
        </PropertyList>
      </PanelSection>
    </>
  );
}

function argumentOf(u: SectionUse): { id: number; title?: string } | null {
  if (u.argument == null) return null;
  return typeof u.argument === "number" ? { id: u.argument } : u.argument;
}

/** Where this section is pinned in this proceeding. */
export function SectionUses({ code, sectionId, context }: { code: string; sectionId: number; context?: SectionContext }) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const remove = useMutation({
    mutationFn: (id: number) => deleteUse(code, id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: contextKey(code, sectionId) });
      qc.invalidateQueries({ queryKey: ["brief", code] });
      message.success("Pin removed");
    },
    onError: (e: Error) => message.error(e.message),
  });
  const uses = context?.uses ?? [];
  return (
    <PanelSection title={`Used in ${code}`} count={uses.length}>
      {uses.length === 0 && <p className="u5-hint" style={{ padding: "0 0 4px" }}>Not pinned in {code} yet.</p>}
      {uses.map((u) => {
        const arg = argumentOf(u);
        return (
          <div key={u.id} className="au-note">
            <div className="au-note-head">
              <span className="u5-flag">
                <span className={`dot au-dot-${u.role}`} aria-hidden />
                {roleLabel(u.role)}
              </span>
              <span className="lg-use-target">
                {u.claim && (
                  <RefLink to={`${claimUrl(code, u.claim)}?tab=${arg ? "arguments" : "authorities"}`} title="Open the allegation">
                    <span className="mono">{u.claim}</span>
                  </RefLink>
                )}
                {arg && (
                  <>
                    {u.claim && " · "}
                    <RefLink to={argumentUrl(code, arg.id)} title="Open the argument">
                      {arg.title || `Argument ${arg.id}`}
                    </RefLink>
                  </>
                )}
                {!arg && u.claim && <span className="muted"> · allegation</span>}
              </span>
              <span className="au-note-actions">
                <Popconfirm
                  title="Remove this pin?"
                  placement="topRight"
                  okText="Remove"
                  okButtonProps={{ danger: true }}
                  onConfirm={() => remove.mutate(u.id)}
                >
                  <Button size="small" type="text" danger aria-label="Remove pin" title="Remove pin" icon={<DeleteOutlined />} />
                </Popconfirm>
              </span>
            </div>
            <div>{u.proposition}</div>
            {u.note && <div className="muted">{u.note}</div>}
            {u.changed_since_pinned && (
              <div className="lg-changed">
                <span className="u5-flag">
                  <span className="dot warn" aria-hidden />
                  Changed since pinned
                </span>
                <span className="muted"> — the section text differs from when it was pinned; re-read it.</span>
              </div>
            )}
          </div>
        );
      })}
    </PanelSection>
  );
}

/** Notes on a section that belong to this proceeding only. */
export function SectionNotes({
  code,
  sectionId,
  context,
  focusNew,
  onFocused,
}: {
  code: string;
  sectionId: number;
  context?: SectionContext;
  /** Put the cursor in the new-note box (from "Add note…" in a context menu). */
  focusNew?: boolean;
  onFocused?: () => void;
}) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [draft, setDraft] = useState("");
  const [editId, setEditId] = useState<number | null>(null);
  const [editText, setEditText] = useState("");
  const newNote = useRef<GetRef<typeof Input.TextArea>>(null);
  useEffect(() => {
    if (!focusNew) return;
    const el = newNote.current?.resizableTextArea?.textArea;
    el?.scrollIntoView({ block: "center" });
    el?.focus({ preventScroll: true });
    onFocused?.();
  }, [focusNew, onFocused]);
  const saved = (c: SectionContext) => qc.setQueryData(contextKey(code, sectionId), c);
  const onError = (e: Error) => message.error(e.message);

  const add = useMutation({
    mutationFn: (body: string) => addNote(code, sectionId, body),
    onSuccess: (c) => {
      saved(c);
      setDraft("");
    },
    onError,
  });
  const edit = useMutation({
    mutationFn: ({ id, body }: { id: number; body: string }) => updateNote(code, id, body),
    onSuccess: (c) => {
      saved(c);
      setEditId(null);
    },
    onError,
  });
  const remove = useMutation({
    mutationFn: (id: number) => deleteNote(code, id),
    onSuccess: (c) => {
      saved(c);
      message.success("Note deleted");
    },
    onError,
  });

  function startEdit(n: SectionNote) {
    setEditId(n.id);
    setEditText(n.body);
  }

  const notes = context?.notes ?? [];
  return (
    <PanelSection title="Notes for this case" count={notes.length}>
      <div className="au-sub">
        Only visible in <span className="mono">{code}</span>; not shown to AI
      </div>
      {notes.length === 0 && <p className="u5-hint" style={{ margin: "4px 0", padding: 0 }}>No notes for {code} yet.</p>}
      {notes.map((n) => (
        <div key={n.id} className="au-note">
          <div className="au-note-head">
            <span>{n.author}</span>
            <span className="num muted" title={n.updated_at !== n.created_at ? `Edited ${formatDateTime(n.updated_at)}` : undefined}>
              {formatDate(n.created_at)}
              {n.updated_at.slice(0, 19) !== n.created_at.slice(0, 19) && " · edited"}
            </span>
            {editId !== n.id && (
              <span className="au-note-actions">
                <Tooltip title="Edit note">
                  <Button size="small" type="text" aria-label="Edit note" icon={<EditOutlined />} onClick={() => startEdit(n)} />
                </Tooltip>
                <Popconfirm
                  title="Delete this note?"
                  placement="topRight"
                  okText="Delete"
                  okButtonProps={{ danger: true }}
                  onConfirm={() => remove.mutate(n.id)}
                >
                  <Button size="small" type="text" danger aria-label="Delete note" title="Delete note" icon={<DeleteOutlined />} />
                </Popconfirm>
              </span>
            )}
          </div>
          {editId === n.id ? (
            <div className="au-note-edit">
              <Input.TextArea
                aria-label="Edit note"
                autoSize={{ minRows: 2, maxRows: 10 }}
                maxLength={20000}
                value={editText}
                onChange={(e) => setEditText(e.target.value)}
              />
              <div className="u5-form-actions">
                <Button
                  size="small"
                  type="primary"
                  disabled={!editText.trim()}
                  loading={edit.isPending}
                  onClick={() => edit.mutate({ id: n.id, body: editText.trim() })}
                >
                  Save
                </Button>
                <Button size="small" onClick={() => setEditId(null)}>
                  Cancel
                </Button>
              </div>
            </div>
          ) : (
            <div className="au-text">{n.body}</div>
          )}
        </div>
      ))}
      <div className="au-note-edit">
        <Input.TextArea
          ref={newNote}
          aria-label={`New note for ${code}`}
          placeholder={`A note only ${code} will see`}
          autoSize={{ minRows: 2, maxRows: 10 }}
          maxLength={20000}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
        />
        <div className="u5-form-actions">
          <Button size="small" disabled={!draft.trim()} loading={add.isPending} onClick={() => add.mutate(draft.trim())}>
            Add note
          </Button>
        </div>
      </div>
    </PanelSection>
  );
}

/** Pin the section to an allegation or one of its arguments in this proceeding. */
export function PinSectionForm({ code, section, onDone }: { code: string; section: SectionDetail; onDone?: () => void }) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [claim, setClaim] = useState<string | undefined>();
  const [argument, setArgument] = useState<number | undefined>();
  const [role, setRole] = useState<SectionRole>("supporting");
  const [proposition, setProposition] = useState("");
  const [note, setNote] = useState("");
  const [tried, setTried] = useState(false);
  const claims = useQuery({
    queryKey: ["claims", code],
    queryFn: () => api<ClaimRow[]>(`proceedings/${code}/claims`),
  });
  const args = useQuery({
    queryKey: ["arguments", code, claim],
    queryFn: () => api<ArgumentRow[]>(`proceedings/${code}/arguments?claim=${claim}`),
    enabled: !!claim,
  });
  const save = useMutation({
    mutationFn: () =>
      addUse(code, section.id, {
        role,
        proposition: proposition.trim(),
        note: note.trim() || undefined,
        ...(argument ? { argument_id: argument } : { claim }),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: contextKey(code, section.id) });
      qc.invalidateQueries({ queryKey: ["brief", code] });
      message.success(`Pinned s. ${section.label}`);
      setProposition("");
      setNote("");
      setTried(false);
      onDone?.();
    },
    onError: (e: Error) => message.error(e.message),
  });
  const missingProp = !proposition.trim();
  return (
    <Form
      layout="vertical"
      className="u5-form"
      onFinish={() => {
        setTried(true);
        if (claim && !missingProp) save.mutate();
      }}
    >
      <div className="au-sub">
        {section.instrument.short_title} <span className="mono">s. {section.label}</span>
      </div>
      <Form.Item label="Allegation" required>
        <Select
          showSearch
          aria-label="Allegation"
          optionFilterProp="label"
          placeholder="Choose an allegation"
          value={claim}
          onChange={(v) => {
            setClaim(v);
            setArgument(undefined);
          }}
          options={(claims.data ?? []).map((c) => ({ value: c.local_id, label: `${c.local_id} · ${c.title}` }))}
        />
      </Form.Item>
      <Form.Item label="Argument (optional: otherwise the allegation itself)">
        <Select
          allowClear
          aria-label="Argument"
          disabled={!claim}
          value={argument}
          onChange={setArgument}
          options={(args.data ?? []).map((a) => ({ value: a.id, label: `${a.side_label}: ${a.title}` }))}
        />
      </Form.Item>
      <Form.Item label="Role">
        <Select aria-label="Role" value={role} onChange={setRole} options={SECTION_ROLES} style={{ width: 180 }} />
      </Form.Item>
      <Form.Item
        label="What it stands for, in your own words"
        required
        validateStatus={tried && missingProp ? "error" : undefined}
        help={tried && missingProp ? "State the proposition" : undefined}
      >
        <Input.TextArea aria-label="Proposition" rows={3} value={proposition} onChange={(e) => setProposition(e.target.value)} />
      </Form.Item>
      <Form.Item label="Note (optional)">
        <Input.TextArea aria-label="Note" rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
      </Form.Item>
      <div className="u5-form-actions">
        <Button type="primary" htmlType="submit" disabled={!claim} loading={save.isPending}>
          Pin in {code}
        </Button>
      </div>
    </Form>
  );
}
