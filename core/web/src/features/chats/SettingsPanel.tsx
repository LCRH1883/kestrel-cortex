import { EditOutlined, EyeOutlined, SaveOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Checkbox, Input, Select, Space, Spin } from "antd";
import { useEffect, useMemo, useState } from "react";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { usePreview, useSaveSettings, type ChatRef } from "./api";
import { DATE_ORDER_OPTIONS, KindMarkers, localFull, plural } from "./format";
import { AssistModal } from "./profiles/AssistModal";
import { PeopleSection } from "./profiles/PeopleSection";
import { ProfileEditor } from "./profiles/ProfileEditor";
import { TimezoneHintModal } from "./profiles/TimezoneHintModal";
import type { ChatDetail, ChatSettings, DateOrder } from "./types";
import type { SettingsJob } from "./ChatAiJobs";

function timeZones(): string[] {
  try {
    const zones = Intl.supportedValuesOf("timeZone");
    return zones.includes("UTC") ? zones : ["UTC", ...zones];
  } catch {
    return ["UTC"];
  }
}

const fromDetail = (d: ChatDetail): ChatSettings => ({
  timezone: d.timezone || "UTC",
  timezone_confirmed: d.timezone_confirmed,
  date_order: d.date_order,
  self_name: d.self_name,
  profile_key: d.profile_key,
  member_name: d.member_name,
  title: d.title,
});

/**
 * Right panel, Settings tab. Settings never edit a parse: Save queues a new generation and the
 * detail polls until it is read. Preview parses a sample with the changed settings, saving nothing.
 * Remount (key) when the source changes.
 */
/**
 * A chat's reading settings. The AI helpers for them (how to read this chat, which time zone) start from the ✦ AI
 * view as `job`; their answer fills this form, which you then save.
 */
export function SettingsPanel({
  chat,
  detail,
  job,
  onJobTaken,
}: {
  chat: ChatRef;
  detail: ChatDetail;
  job?: SettingsJob | null;
  onJobTaken?: () => void;
}) {
  const saved = useMemo(() => fromDetail(detail), [detail]);
  const [form, setForm] = useState<ChatSettings>(saved);
  const set = (patch: Partial<ChatSettings>) => setForm((f) => ({ ...f, ...patch }));
  const zones = useMemo(() => timeZones().map((z) => ({ value: z, label: z })), []);
  const save = useSaveSettings(chat);
  const preview = usePreview(chat);
  const [editing, setEditing] = useState<string | false>(false);
  const [asking, setAsking] = useState(false);
  const [tzHint, setTzHint] = useState(false);

  // Only changed fields are sent: any parse setting in the request queues a re-parse.
  const changes = useMemo(() => {
    const out: Partial<ChatSettings> = {};
    (Object.keys(form) as (keyof ChatSettings)[]).forEach((k) => {
      if (form[k] !== saved[k]) (out as Record<string, unknown>)[k] = form[k];
    });
    return out;
  }, [form, saved]);
  const dirty = Object.keys(changes).length > 0;

  // ✦ AI → "How to read this chat…" or "Work out the time zone…". A format change waits for unsaved changes.
  const jobSeq = job?.seq;
  useEffect(() => {
    if (!job) return;
    if (job.kind === "timezone") setTzHint(true);
    else if (!dirty) setAsking(true);
    onJobTaken?.();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobSeq]);

  const owners = useMemo(() => {
    const names = detail.participants.map((p) => p.name).filter(Boolean);
    if (form.self_name && !names.includes(form.self_name)) names.unshift(form.self_name);
    return [{ value: "", label: "Not set" }, ...Array.from(new Set(names)).map((n) => ({ value: n, label: n }))];
  }, [detail.participants, form.self_name]);
  const profiles = [
    { value: "", label: "Detect" },
    ...detail.profiles.map((p) => ({ value: p.key, label: p.built_in ? p.label : `${p.label} (your copy)` })),
  ];
  const others = detail.stats?.other_text_members ?? [];
  const members = Array.from(new Set([detail.member_name, ...others].filter(Boolean)));

  return (
    <>
      <PanelSection title="How this chat is read">
        <div className="chat-form">
          {detail.pending && (
            <Alert
              type="info"
              showIcon
              icon={<span className="dot m-running" aria-hidden />}
              title="Reading the chat with the saved settings. The messages reload when it is done."
            />
          )}
          <label htmlFor="chat-title">Title</label>
          <Input id="chat-title" value={form.title} onChange={(e) => set({ title: e.target.value })} />

          <label htmlFor="chat-tz">Timezone of the device</label>
          <Select
            id="chat-tz"
            showSearch
            value={form.timezone}
            options={zones}
            onChange={(timezone) => set({ timezone })}
          />
          <Checkbox checked={form.timezone_confirmed} onChange={(e) => set({ timezone_confirmed: e.target.checked })}>
            Timezone confirmed
          </Checkbox>
          <p className="muted chat-small">
            Times in the export are the exporting phone's clock. Until you confirm the zone, times are marked
            “assumed”. <span aria-hidden>✦ </span>AI → Work out the time zone can suggest one.
          </p>

          <label htmlFor="chat-order">Date order</label>
          <Select
            id="chat-order"
            value={form.date_order}
            options={DATE_ORDER_OPTIONS}
            onChange={(date_order: DateOrder) => set({ date_order })}
          />
          {detail.stats?.date_reason && <p className="muted chat-small">Last read: {detail.stats.date_reason}</p>}

          <label htmlFor="chat-owner">Who is the phone owner</label>
          <Select id="chat-owner" showSearch value={form.self_name} options={owners} onChange={(self_name) => set({ self_name })} />

          <label htmlFor="chat-profile">Format</label>
          <Select id="chat-profile" value={form.profile_key} options={profiles} onChange={(profile_key) => set({ profile_key })} />
          <Space size={8} wrap>
            <Button size="small" icon={<EditOutlined />} onClick={() => setEditing("")} disabled={dirty}>
              See or change the format…
            </Button>
          </Space>
          {dirty && <p className="muted chat-small">Save or undo your changes above before changing the format.</p>}

          {others.length > 0 && (
            <>
              <label htmlFor="chat-member">Chat file in the zip</label>
              <Select
                id="chat-member"
                value={form.member_name}
                options={members.map((m) => ({ value: m, label: m }))}
                onChange={(member_name) => set({ member_name })}
              />
            </>
          )}

          <Space size={8} wrap>
            <Button icon={<EyeOutlined />} loading={preview.isPending} onClick={() => preview.mutate(form)}>
              Preview
            </Button>
            <Button
              type="primary"
              icon={<SaveOutlined />}
              disabled={!dirty || detail.pending}
              loading={save.isPending}
              onClick={() => save.mutate(changes)}
            >
              Save and re-read
            </Button>
            {dirty && (
              <Button type="text" onClick={() => setForm(saved)}>
                Undo changes
              </Button>
            )}
          </Space>
          {save.isError && <Alert type="error" showIcon title={save.error.message} />}
          <p className="muted chat-small">
            Saving never changes the original or an earlier parse; it makes a new generation. Older generations stay
            available under Source.
          </p>
        </div>
      </PanelSection>
      {(preview.data || preview.isError || preview.isPending) && <PreviewSection preview={preview} />}
      <PeopleSection chat={chat} />
      {editing !== false && (
        <ProfileEditor chat={chat} detail={detail} initialKey={editing || undefined} onClose={() => setEditing(false)} />
      )}
      {tzHint && (
        <TimezoneHintModal
          chat={chat}
          current={form.timezone}
          onClose={() => setTzHint(false)}
          onUse={(timezone) => {
            set({ timezone });
            setTzHint(false);
          }}
        />
      )}
      {asking && (
        <AssistModal
          chat={chat}
          detail={detail}
          onClose={() => setAsking(false)}
          onEdit={(key) => {
            setAsking(false);
            setEditing(key);
          }}
        />
      )}
    </>
  );
}

function PreviewSection({ preview }: { preview: ReturnType<typeof usePreview> }) {
  if (preview.isPending) return <Spin className="chat-side-pad" />;
  if (preview.isError)
    return (
      <PanelSection title="Preview">
        <Alert type="error" showIcon title={preview.error.message} />
      </PanelSection>
    );
  const p = preview.data;
  if (!p) return null;
  const senders = Object.entries(p.senders).sort((a, b) => b[1] - a[1]);
  return (
    <PanelSection title="Preview" count={p.messages.length}>
      <p className="chat-small">
        Format <b>{p.profile_key}</b> · {p.encoding} · date order{" "}
        {DATE_ORDER_OPTIONS.find((o) => o.value === p.date_order)?.label ?? (p.date_order || "not decided")}
        {p.date_ambiguous && (
          <span className="chat-status">
            {" "}
            <span className="dot m-warn" aria-hidden /> ambiguous
          </span>
        )}
      </p>
      {p.date_reason && <p className="muted chat-small">{p.date_reason}</p>}
      {p.warnings.length > 0 && (
        <ul className="chat-warnings">
          {p.warnings.map((w, i) => (
            <li key={i}>
              <span className="dot m-warn" aria-hidden />
              <span>{w.message}</span>
            </li>
          ))}
        </ul>
      )}
      {senders.length > 0 && (
        <p className="chat-small">
          Senders in the sample: {senders.map(([n, c]) => `${n} (${c})`).join(", ")}
        </p>
      )}
      <ol className="chat-preview">
        {p.messages.slice(0, 30).map((m) => (
          <li key={m.seq}>
            <div className="chat-preview-head">
              <span className="num">{localFull(m.sent_local) ?? <span className="muted">{m.sent_raw}</span>}</span>
              <b>{m.sender || "—"}</b>
              <span className="muted">line {m.lines[0]}</span>
            </div>
            {m.body && <div className="chat-text">{m.body}</div>}
            <KindMarkers m={{ kind: m.kind, media: [], edited: false }} />
          </li>
        ))}
      </ol>
      {p.messages.length > 30 && <p className="muted chat-small">{plural(p.messages.length - 30, "more message")} in the sample.</p>}
    </PanelSection>
  );
}
