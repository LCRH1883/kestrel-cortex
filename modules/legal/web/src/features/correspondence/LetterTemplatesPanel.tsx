import { DeleteOutlined, DownloadOutlined, EditOutlined, FileAddOutlined, PlusOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Drawer, Empty, Input, Popconfirm, Select, Space, Table, Tag } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useState } from "react";
import { partyGroupLabel } from "@caseorg/ui/parties/selection";
import {
  AUDIENCE_OPTIONS,
  CLASSIFICATION_OPTIONS,
  createLetterTemplate,
  deleteLetterTemplate,
  DELIVERY_OPTIONS,
  listLetterTemplates,
  templateDownloadUrl,
  updateLetterTemplate,
  type LetterTemplate,
  type RecipientDirectory,
} from "./api";

type TargetKind = "general" | "group" | "person";

const TARGET_KIND_OPTIONS = [
  { value: "general", label: "General (any recipient)" },
  { value: "group", label: "Party group (e.g. All Defendants / All Plaintiffs)" },
  { value: "person", label: "Specific party, lawyer, witness, or third party" },
];

export function LetterTemplatesPanel({
  code,
  directory,
  onUseTemplate,
}: {
  code: string;
  directory?: RecipientDirectory;
  onUseTemplate: (tpl: LetterTemplate) => void;
}) {
  const { message } = AntApp.useApp();
  const qc = useQueryClient();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [editing, setEditing] = useState<LetterTemplate | null>(null);

  const [name, setName] = useState("");
  const [audience, setAudience] = useState("general");
  const [scope, setScope] = useState<"case" | "global">("case");
  const [targetKind, setTargetKind] = useState<TargetKind>("general");
  const [targetGroupId, setTargetGroupId] = useState<number | null>(null);
  const [targetPartyId, setTargetPartyId] = useState<number | null>(null);
  const [defaultClassification, setDefaultClassification] = useState("none");
  const [defaultClassificationLabel, setDefaultClassificationLabel] = useState("");
  const [defaultDelivery, setDefaultDelivery] = useState("letter");
  const [subjectTemplate, setSubjectTemplate] = useState("");
  const [bodyTemplate, setBodyTemplate] = useState("");
  const [notes, setNotes] = useState("");

  const templatesQuery = useQuery({
    queryKey: ["letter-templates", code],
    queryFn: () => listLetterTemplates(code),
    enabled: !!code,
  });

  const personOptions = [
    ...(directory?.parties ?? []).map((p) => ({
      value: p.party_id,
      label: `${p.name} (${p.role_label})`,
    })),
    ...(directory?.people ?? []).map((p) => ({
      value: p.id,
      label: `${p.name} (${p.role_label})`,
    })),
  ].filter((opt, idx, arr) => arr.findIndex((o) => o.value === opt.value) === idx);

  function openNew() {
    setEditing(null);
    setName("");
    setAudience("general");
    setScope("case");
    setTargetKind("general");
    setTargetGroupId(null);
    setTargetPartyId(null);
    setDefaultClassification("none");
    setDefaultClassificationLabel("");
    setDefaultDelivery("letter");
    setSubjectTemplate("Re: {{case_title}} ({{court_file_number}})");
    setBodyTemplate("Dear {{recipient_name}},\n\n\nYours faithfully,\n\n{{sender_name}}");
    setNotes("");
    setDrawerOpen(true);
  }

  function openEdit(tpl: LetterTemplate) {
    setEditing(tpl);
    setName(tpl.name);
    setAudience(tpl.audience || "general");
    setScope(tpl.scope || "case");
    if (tpl.target_group) {
      setTargetKind("group");
      setTargetGroupId(tpl.target_group.id);
      setTargetPartyId(null);
    } else if (tpl.target_party) {
      setTargetKind("person");
      setTargetPartyId(tpl.target_party.id);
      setTargetGroupId(null);
    } else {
      setTargetKind("general");
      setTargetGroupId(null);
      setTargetPartyId(null);
    }
    setDefaultClassification(tpl.default_classification || "none");
    setDefaultClassificationLabel(tpl.default_classification === "other" ? tpl.default_classification_label : "");
    setDefaultDelivery(tpl.default_delivery_method || "letter");
    setSubjectTemplate(tpl.subject_template);
    setBodyTemplate(tpl.body_template);
    setNotes(tpl.notes);
    setDrawerOpen(true);
  }

  const saveMut = useMutation({
    mutationFn: () => {
      const payload: Record<string, unknown> = {
        name: name.trim(),
        audience,
        scope,
        target_group_id: targetKind === "group" ? targetGroupId : null,
        target_party_id: targetKind === "person" ? targetPartyId : null,
        default_classification: defaultClassification,
        default_classification_label: defaultClassificationLabel.trim(),
        default_delivery_method: defaultDelivery,
        subject_template: subjectTemplate.trim(),
        body_template: bodyTemplate,
        notes: notes.trim(),
      };
      return editing ? updateLetterTemplate(code, editing.id, payload) : createLetterTemplate(code, payload);
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["letter-templates", code] });
      message.success(editing ? "Letter template updated" : "Letter template saved");
      setDrawerOpen(false);
    },
    onError: (err: Error) => message.error(err.message),
  });

  const deleteMut = useMutation({
    mutationFn: (id: number) => deleteLetterTemplate(code, id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["letter-templates", code] });
      message.success("Template deleted");
    },
    onError: (err: Error) => message.error(err.message),
  });

  const columns: ColumnsType<LetterTemplate> = [
    {
      title: "Template",
      dataIndex: "name",
      render: (text, r) => (
        <div>
          <Space size={6}>
            <strong>{text}</strong>
            {r.is_system && <Tag style={{ fontSize: 11 }}>Built-in</Tag>}
          </Space>
          {r.notes && <div className="muted" style={{ fontSize: 12 }}>{r.notes}</div>}
        </div>
      ),
    },
    {
      title: "Audience / Target",
      key: "scope",
      width: 230,
      render: (_, r) => (
        <Space size={4} wrap>
          <Tag>{r.audience_label}</Tag>
          {r.target_group && <Tag color="geekblue">Group: {r.target_group.name}</Tag>}
          {r.target_party && <Tag color="purple">{r.target_party.name}</Tag>}
        </Space>
      ),
    },
    {
      title: "Default tag",
      dataIndex: "default_classification",
      width: 170,
      render: (v, r) => {
        const opt = CLASSIFICATION_OPTIONS.find((o) => o.value === v);
        return <Tag color={opt?.color}>{r.default_classification_label || opt?.label || v}</Tag>;
      },
    },
    {
      title: "Actions",
      key: "actions",
      width: 240,
      render: (_, r) => (
        <Space size={4}>
          <Button size="small" type="primary" icon={<FileAddOutlined />} onClick={() => onUseTemplate(r)}>
            New letter
          </Button>
          <Button
            size="small"
            icon={<DownloadOutlined />}
            href={templateDownloadUrl(code, r.id)}
            title="Download ready-to-edit .docx template"
          >
            .docx
          </Button>
          {!r.is_system && (
            <>
              <Button size="small" icon={<EditOutlined />} onClick={() => openEdit(r)} aria-label="Edit template" />
              <Popconfirm title="Delete this template?" onConfirm={() => deleteMut.mutate(r.id)}>
                <Button size="small" danger icon={<DeleteOutlined />} aria-label="Delete template" />
              </Popconfirm>
            </>
          )}
        </Space>
      ),
    },
  ];

  return (
    <div style={{ display: "grid", gap: 12, padding: 12 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
        <div>
          <strong>Letter templates</strong>
          <div className="muted" style={{ fontSize: 12 }}>
            Per-person, per-party, or per-group reusable letters. Download any template as a Word <code>.docx</code>{" "}
            file or start a tracked letter draft from it.
          </div>
        </div>
        <Button type="primary" icon={<PlusOutlined />} onClick={openNew}>
          New template
        </Button>
      </div>

      <Table
        rowKey="id"
        size="small"
        loading={templatesQuery.isPending}
        dataSource={templatesQuery.data ?? []}
        columns={columns}
        pagination={false}
        locale={{
          emptyText: (
            <Empty description="No letter templates yet — create one for opposing counsel, defendants, witnesses, or third parties." />
          ),
        }}
      />

      <Drawer
        title={editing ? `Edit template: ${editing.name}` : "New letter template"}
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        width={560}
        extra={
          <Space>
            <Button onClick={() => setDrawerOpen(false)}>Cancel</Button>
            <Button type="primary" loading={saveMut.isPending} disabled={!name.trim()} onClick={() => saveMut.mutate()}>
              Save template
            </Button>
          </Space>
        }
      >
        <div style={{ display: "grid", gap: 12 }}>
          <div>
            <div style={{ fontSize: 12, marginBottom: 4 }}>Template name</div>
            <Input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Template name"
            />
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
            <div>
              <div style={{ fontSize: 12, marginBottom: 4 }}>Audience</div>
              <Select style={{ width: "100%" }} value={audience} onChange={setAudience} options={[...AUDIENCE_OPTIONS]} />
            </div>
            <div>
              <div style={{ fontSize: 12, marginBottom: 4 }}>Scope</div>
              <Select
                style={{ width: "100%" }}
                value={scope}
                onChange={(v) => setScope(v as "case" | "global")}
                options={[
                  { value: "case", label: "This case only" },
                  { value: "global", label: "All cases (reusable)" },
                ]}
              />
            </div>
          </div>
          <div>
            <div style={{ fontSize: 12, marginBottom: 4 }}>Pin to recipient (optional)</div>
            <Select
              style={{ width: "100%" }}
              value={targetKind}
              onChange={(v) => setTargetKind(v as TargetKind)}
              options={TARGET_KIND_OPTIONS}
            />
          </div>
          {targetKind === "group" && (
            <div>
              <div style={{ fontSize: 12, marginBottom: 4 }}>Target party group</div>
              <Select
                style={{ width: "100%" }}
                placeholder="Choose a party group"
                value={targetGroupId}
                onChange={setTargetGroupId}
                options={(directory?.groups ?? []).map((g) => ({ value: g.id, label: partyGroupLabel(g) }))}
              />
            </div>
          )}
          {targetKind === "person" && (
            <div>
              <div style={{ fontSize: 12, marginBottom: 4 }}>Target party, lawyer, witness, or third party</div>
              <Select
                style={{ width: "100%" }}
                showSearch
                optionFilterProp="label"
                placeholder="Choose a person or party"
                value={targetPartyId}
                onChange={setTargetPartyId}
                options={personOptions}
              />
            </div>
          )}
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
            <div>
              <div style={{ fontSize: 12, marginBottom: 4 }}>Default classification</div>
              <Select
                style={{ width: "100%" }}
                value={defaultClassification}
                onChange={setDefaultClassification}
                options={CLASSIFICATION_OPTIONS.map((o) => ({ value: o.value, label: o.label }))}
              />
            </div>
            <div>
              <div style={{ fontSize: 12, marginBottom: 4 }}>Default delivery method</div>
              <Select
                style={{ width: "100%" }}
                value={defaultDelivery}
                onChange={setDefaultDelivery}
                options={[...DELIVERY_OPTIONS]}
              />
            </div>
          </div>
          {defaultClassification === "other" && (
            <div>
              <div style={{ fontSize: 12, marginBottom: 4 }}>Custom classification label</div>
              <Input
                value={defaultClassificationLabel}
                onChange={(e) => setDefaultClassificationLabel(e.target.value)}
                placeholder="Default classification label"
              />
            </div>
          )}
          <div>
            <div style={{ fontSize: 12, marginBottom: 4 }}>Subject line template</div>
            <Input
              value={subjectTemplate}
              onChange={(e) => setSubjectTemplate(e.target.value)}
              placeholder="Re: {{case_title}} ({{court_file_number}})"
            />
          </div>
          <div>
            <div style={{ fontSize: 12, marginBottom: 4 }}>
              Body (placeholders: <code>{"{{date}}"}</code>, <code>{"{{recipient_name}}"}</code>,{" "}
              <code>{"{{case_title}}"}</code>, <code>{"{{court_file_number}}"}</code>, <code>{"{{sender_name}}"}</code>)
            </div>
            <Input.TextArea
              rows={9}
              value={bodyTemplate}
              onChange={(e) => setBodyTemplate(e.target.value)}
              placeholder="Write the reusable letter body here…"
            />
          </div>
          <div>
            <div style={{ fontSize: 12, marginBottom: 4 }}>Notes (optional)</div>
            <Input
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="When to use this template"
            />
          </div>
        </div>
      </Drawer>
    </div>
  );
}
