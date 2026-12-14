import { CopyOutlined, DeleteOutlined, PlusOutlined } from "@ant-design/icons";
import { App as AntApp, Alert, Button, Checkbox, Input, Modal, Select, Space, Spin } from "antd";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { ApiError } from "@caseorg/api-client/api";
import { useDuplicateProfile, usePreview, useProfile, useSaveProfile, useSaveSettings, type ChatRef } from "../api";
import { DATE_ORDER_OPTIONS } from "../format";
import type { ChatDetail, MarkerKind, ProfileSpec } from "../types";
import { ProfileReport } from "./ProfileReport";
import "./profiles.css";

const KINDS: { value: MarkerKind; label: string }[] = [
  { value: "media", label: "Attachment" },
  { value: "media_missing", label: "Media not included" },
  { value: "deleted", label: "Deleted" },
  { value: "call", label: "Call" },
  { value: "location", label: "Location" },
  { value: "poll", label: "Poll" },
  { value: "contact", label: "Contact card" },
];
const HINTS = DATE_ORDER_OPTIONS.filter((o) => o.value).map((o) => ({
  value: o.value,
  label: o.label,
}));
const lines = (v?: string[]) => (v ?? []).join("\n");
const unlines = (v: string) =>
  v
    .split("\n")
    .map((s) => s.trim())
    .filter(Boolean);
const errorsOf = (e: unknown) => ((e instanceof ApiError ? e.data?.errors : undefined) ?? {}) as Record<string, string>;

/**
 * See and change the rules that read this chat. Built-in formats are read-only: make a copy to change one.
 * Every change re-reads the chat with the draft (nothing saved) and shows the checks; Save keeps the draft as
 * a new version of your copy; "Use for this chat" re-reads the chat with it (a new generation).
 */
export function ProfileEditor({
  chat,
  detail,
  initialKey,
  onClose,
}: {
  chat: ChatRef;
  detail: ChatDetail;
  initialKey?: string;
  onClose: () => void;
}) {
  const { message } = AntApp.useApp();
  const [key, setKey] = useState(initialKey || detail.profile_key || detail.parse?.settings?.profile_key || "");
  const profile = useProfile(key);
  const [draft, setDraft] = useState<ProfileSpec | null>(null);
  const [label, setLabel] = useState("");
  const [note, setNote] = useState("");
  const duplicate = useDuplicateProfile();
  const save = useSaveProfile(key);
  const use = useSaveSettings(chat);
  const preview = usePreview(chat);
  const fid = useId();

  // Load the profile's rules whenever another profile is opened (or a copy is made).
  const loaded = profile.data;
  useEffect(() => {
    if (loaded) {
      setDraft(structuredClone(loaded.spec));
      setLabel(loaded.label);
    }
  }, [loaded?.key]); // eslint-disable-line react-hooks/exhaustive-deps

  // Live preview: re-read the chat with the draft shortly after each change.
  const settings = {
    timezone: detail.timezone,
    date_order: detail.date_order,
    self_name: detail.self_name,
    member_name: detail.member_name,
  };
  const timer = useRef<number | undefined>(undefined);
  const json = JSON.stringify(draft);
  useEffect(() => {
    if (!draft) return;
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(
      () =>
        preview.mutate(
          draft.layout === "lines" || draft.layout === "blocks"
            ? { ...settings, spec: draft, full: true }
            : { ...settings, profile_key: key, full: true },
        ),
      450,
    );
    return () => window.clearTimeout(timer.current);
  }, [json]); // eslint-disable-line react-hooks/exhaustive-deps

  const readOnly = !loaded || loaded.built_in;
  const editable = !draft || draft.layout === "lines" || draft.layout === "blocks";
  const errors = { ...errorsOf(preview.error), ...errorsOf(save.error) };
  const dirty = !!loaded && !!draft && (JSON.stringify(loaded.spec) !== json || label.trim() !== loaded.label);
  const set = (patch: Partial<ProfileSpec>) => setDraft((d) => (d ? { ...d, ...patch } : d));
  const options = useMemo(
    () =>
      detail.profiles.map((p) => ({
        value: p.key,
        label: p.built_in ? `${p.label} (built-in)` : p.label,
      })),
    [detail.profiles],
  );

  const saveDraft = async () => {
    if (!draft || readOnly || !dirty) return true;
    try {
      const out = await save.mutateAsync({
        spec: draft,
        label: label.trim(),
        note: note.trim(),
      });
      message.success(`Saved as version ${out.versions[0]?.number ?? 1}`);
      setNote("");
      return true;
    } catch {
      return false;
    }
  };
  const useForChat = async () => {
    if (!(await saveDraft())) return;
    const body = key === detail.profile_key ? { reread: true } : { profile_key: key };
    use.mutate(body, {
      onSuccess: () => {
        message.success("Re-reading the chat. Source › Parses › What changed compares it with the reading before.");
        onClose();
      },
    });
  };

  const field = (name: string) => `${fid}-${name}`;
  const err = (name: string) =>
    errors[name] ? (
      <p className="chat-prof-err" role="alert" id={field(`${name}-err`)}>
        {errors[name]}
      </p>
    ) : null;

  return (
    <Modal
      open
      title="Format: how this chat is read"
      width={1120}
      onCancel={onClose}
      destroyOnHidden
      footer={
        <Space wrap>
          <Button onClick={onClose}>Close</Button>
          {!readOnly && (
            <Button disabled={!dirty} loading={save.isPending} onClick={() => void saveDraft()}>
              Save version
            </Button>
          )}
          {!(readOnly && key === detail.profile_key) && (
            <Button
              type="primary"
              disabled={!loaded || detail.pending}
              loading={use.isPending}
              onClick={() => void useForChat()}
            >
              {key === detail.profile_key ? "Re-read this chat with it" : "Use for this chat and re-read"}
            </Button>
          )}
        </Space>
      }
    >
      <div className="chat-prof">
        <div className="chat-form chat-prof-form">
          <label htmlFor={field("profile")}>Format</label>
          <Select
            id={field("profile")}
            value={key || undefined}
            placeholder="Choose a format"
            options={options}
            onChange={setKey}
          />
          {profile.isPending && key && <Spin />}
          {loaded && !editable && (
            <Alert
              type="info"
              showIcon
              title="This format reads HTML transcripts. Its rules can't be shown or changed yet."
              description="The preview shows what it makes of this chat."
            />
          )}
          {loaded?.built_in && editable && (
            <Alert
              type="info"
              showIcon
              title="Built-in formats can't be changed."
              description="Make a copy and change that. The copy keeps a link to this format."
              action={
                <Button
                  size="small"
                  icon={<CopyOutlined />}
                  loading={duplicate.isPending}
                  onClick={() => duplicate.mutate({ source: key }, { onSuccess: (p) => setKey(p.key) })}
                >
                  Make a copy
                </Button>
              }
            />
          )}
          {loaded && !loaded.built_in && (
            <>
              <label htmlFor={field("label")}>Name of your copy</label>
              <Input id={field("label")} maxLength={120} value={label} onChange={(e) => setLabel(e.target.value)} />
              <p className="muted chat-small">
                {loaded.derived_from && <>Copied from {loaded.derived_from}. </>}
                Version {loaded.versions[0]?.number ?? 1}
                {loaded.versions[0]?.used ? ", used by a reading (kept as it is; saving adds a version)." : "."}
              </p>
            </>
          )}
          {draft && editable && (
            <fieldset className="chat-prof-fields" disabled={readOnly}>
              {draft.layout === "lines" ? (
                <>
                  <label htmlFor={field("start")}>A message starts with</label>
                  <Input
                    id={field("start")}
                    className="mono"
                    value={draft.start}
                    status={errors.start ? "error" : undefined}
                    aria-describedby={errors.start ? field("start-err") : undefined}
                    onChange={(e) => set({ start: e.target.value })}
                  />
                  {err("start")}
                  <p className="muted chat-small">
                    Pieces: {"{date}"}, {"{time}"} and {"{rest}"} (sender and text), or {"{sender}"} and {"{body}"}{" "}
                    when the sender is marked off (as in “[{"{sender}"}] [{"{time}"}] {"{body}"}”). Other text must
                    match exactly; a space also matches a no-break space.
                  </p>
                  <label htmlFor={field("day")}>Day line that gives the date (optional)</label>
                  <Input
                    id={field("day")}
                    className="mono"
                    value={draft.day_line ?? ""}
                    status={errors.day_line ? "error" : undefined}
                    placeholder="e.g. {rule} {weekday}, {month} {day}, {year} {rule}"
                    onChange={(e) => set({ day_line: e.target.value || undefined })}
                  />
                  {err("day_line")}
                  <p className="muted chat-small">
                    For exports that write the date once a day (KakaoTalk): then a message needs only {"{time}"}.
                    Pieces: {"{year}"}, {"{month}"} (number or English name), {"{day}"}, {"{weekday}"}, {"{rule}"} (a
                    run of dashes).
                  </p>
                  <Checkbox checked={!!draft.title_line} onChange={(e) => set({ title_line: e.target.checked || undefined })}>
                    The first line is the chat's title
                  </Checkbox>
                  <label htmlFor={field("pre-l")}>File header lines (one pattern a line)</label>
                  <Input.TextArea
                    id={field("pre-l")}
                    className="mono"
                    autoSize={{ minRows: 1, maxRows: 4 }}
                    key={`pre-l-${loaded?.key}`}
                    defaultValue={(draft.preamble ?? []).map((p) => p.match).join("\n")}
                    onBlur={(e) => set({ preamble: unlines(e.target.value).map((match) => ({ match })) })}
                  />
                  <label htmlFor={field("sep")}>Between the sender and the text</label>
                  <Input
                    id={field("sep")}
                    className="mono"
                    value={draft.sender_sep}
                    onChange={(e) => set({ sender_sep: e.target.value })}
                  />
                  {err("sender_sep")}
                  <label htmlFor={field("system")}>System lines (one pattern a line)</label>
                  <Input.TextArea
                    id={field("system")}
                    className="mono"
                    autoSize={{ minRows: 3, maxRows: 8 }}
                    defaultValue={lines(draft.system)}
                    key={`system-${loaded?.key}`}
                    onBlur={(e) => set({ system: unlines(e.target.value) })}
                  />
                  {Object.keys(errors)
                    .filter((k) => k.startsWith("system."))
                    .map((k) => (
                      <p key={k} className="chat-prof-err" role="alert">
                        Line {Number(k.split(".")[1]) + 1}: {errors[k]}
                      </p>
                    ))}
                </>
              ) : (
                <>
                  <label htmlFor={field("header")}>A message starts with</label>
                  <Input
                    id={field("header")}
                    className="mono"
                    value={draft.header}
                    status={errors.header ? "error" : undefined}
                    onChange={(e) => set({ header: e.target.value })}
                  />
                  {err("header")}
                  <p className="muted chat-small">
                    Pieces: {"{direction}"}, {"{sender}"}, {"{phone}"}, {"{date}"} and {"{time}"}.
                  </p>
                  <span className="chat-prof-label">Direction words</span>
                  {Object.entries(draft.directions ?? {}).map(([word, dir], i) => (
                    <div className="chat-prof-row" key={i}>
                      <Input
                        aria-label={`Direction word ${i + 1}`}
                        value={word}
                        onChange={(e) => {
                          const next = Object.entries(draft.directions ?? {});
                          next[i] = [e.target.value, dir];
                          set({ directions: Object.fromEntries(next) });
                        }}
                      />
                      <Select
                        aria-label={`Meaning of “${word}”`}
                        value={dir}
                        options={[
                          { value: "sent", label: "sent by the owner" },
                          {
                            value: "received",
                            label: "received by the owner",
                          },
                        ]}
                        onChange={(v) =>
                          set({
                            directions: { ...draft.directions, [word]: v },
                          })
                        }
                      />
                    </div>
                  ))}
                  {err("directions")}
                  <Checkbox
                    checked={!!draft.body_after_blank}
                    onChange={(e) => set({ body_after_blank: e.target.checked })}
                  >
                    The text starts after a blank line
                  </Checkbox>
                  <label htmlFor={field("sep2")}>Line that ends a message (pattern)</label>
                  <Input
                    id={field("sep2")}
                    className="mono"
                    value={draft.separator}
                    onChange={(e) => set({ separator: e.target.value })}
                  />
                  {err("separator")}
                  <label htmlFor={field("pre")}>File header lines (one pattern a line)</label>
                  <Input.TextArea
                    id={field("pre")}
                    className="mono"
                    autoSize={{ minRows: 2, maxRows: 6 }}
                    key={`pre-${loaded?.key}`}
                    defaultValue={(draft.preamble ?? []).map((p) => p.match).join("\n")}
                    onBlur={(e) =>
                      set({
                        preamble: unlines(e.target.value).map((match) => ({
                          match,
                        })),
                      })
                    }
                  />
                  <p className="muted chat-small">A named group stated_count is checked against the messages found.</p>
                </>
              )}

              <label htmlFor={field("hint")}>Date order when the file can't tell</label>
              <Select
                id={field("hint")}
                value={draft.date_hint}
                options={HINTS}
                onChange={(date_hint) => set({ date_hint })}
              />

              <label htmlFor={field("edited")}>Marker for an edited message</label>
              <Input
                id={field("edited")}
                value={draft.edited_marker ?? ""}
                onChange={(e) => set({ edited_marker: e.target.value })}
              />

              <span className="chat-prof-label">Special messages (pattern → kind)</span>
              {draft.markers.map((mk, i) => (
                <div className="chat-prof-row" key={i}>
                  <Input
                    className="mono"
                    aria-label={`Special message pattern ${i + 1}`}
                    status={errors[`markers.${i}`] ? "error" : undefined}
                    value={mk.match}
                    onChange={(e) =>
                      set({
                        markers: draft.markers.map((m, j) => (j === i ? { ...m, match: e.target.value } : m)),
                      })
                    }
                  />
                  <Select
                    aria-label={`Kind for pattern ${i + 1}`}
                    value={mk.kind}
                    options={KINDS}
                    onChange={(kind) =>
                      set({
                        markers: draft.markers.map((m, j) => (j === i ? { ...m, kind } : m)),
                      })
                    }
                  />
                  <Button
                    type="text"
                    icon={<DeleteOutlined />}
                    aria-label={`Remove pattern ${i + 1}`}
                    onClick={() => set({ markers: draft.markers.filter((_, j) => j !== i) })}
                  />
                  {errors[`markers.${i}`] && (
                    <p className="chat-prof-err" role="alert">
                      {errors[`markers.${i}`]}
                    </p>
                  )}
                </div>
              ))}
              <Button
                size="small"
                icon={<PlusOutlined />}
                onClick={() =>
                  set({
                    markers: [...draft.markers, { match: "", kind: "media" }],
                  })
                }
              >
                Add a special message
              </Button>

              {!readOnly && (
                <>
                  <label htmlFor={field("note")}>What changed (optional, kept with the version)</label>
                  <Input id={field("note")} maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} />
                </>
              )}
            </fieldset>
          )}
          {save.isError && !Object.keys(errorsOf(save.error)).length && (
            <Alert type="error" showIcon title={save.error.message} />
          )}
          {use.isError && <Alert type="error" showIcon title={use.error.message} />}
        </div>
        <section className="chat-prof-preview" aria-label="What these rules make of this chat">
          <h3 className="chat-prof-h">What these rules make of this chat</h3>
          <ProfileReport
            result={preview.data}
            pending={preview.isPending}
            error={
              preview.isError
                ? Object.keys(errorsOf(preview.error)).length
                  ? "Fix the rules marked on the left."
                  : preview.error.message
                : undefined
            }
          />
        </section>
      </div>
    </Modal>
  );
}
