import { PlusOutlined, RobotOutlined, StopOutlined, WarningOutlined } from "@caseorg/ui/icons";
import { Alert, Button, Input, InputNumber, Popconfirm, Progress, Select, Space, Spin } from "antd";
import { useEffect, useId, useMemo, useState } from "react";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { chatUrl } from "@caseorg/ui/links/urls";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { AiModelSelector } from "../../ai/AiModelSelector";
import type { ReasoningEffort } from "../../ai/types";
import { useAiProfiles, type ChatRef } from "../api";
import { plural } from "../format";
import { LanguagesSection } from "../languages/LanguagesSection";
import { languageName, leftToTranslate } from "../languages/words";
import {
  jobActive,
  METHOD_OPTIONS,
  translated,
  useBatch,
  useCreateLayer,
  useDecideTranslations,
  useTranslationLayers,
  type TranslationJob,
  type TranslationLayer,
  type TranslationMethod,
} from "./api";
import { approveAllButton, approveAllCounts, approveAllNote, approveAllQuestion, approvedWords } from "./approveAll";
import { ImportTranslation, UnmatchedList } from "./ImportTranslation";
import "./translations.css";

const PROBLEM: Record<TranslationJob["problems"][number]["code"], string> = {
  missing: "The AI left out",
  extra: "The AI answered for messages it was not asked about:",
  repeated: "The AI answered more than once for",
  empty: "The AI gave no text for",
  left_out: "",
  transcript_left_out: "",
  transcript: "The AI gave no usable translation for the transcript of",
  transcript_long: "Too long to send in one piece, the transcript of",
};
const VOICE = (code: string) => code.startsWith("transcript");

const layerName = (x: TranslationLayer) =>
  `${x.target_language} · ${x.method_label}${x.ai_profile ? ` (${x.ai_profile.name})` : ""} · ${translated(x)} of ${x.total}`;

/**
 * Right panel, Translation tab: which translation layer is shown beside the messages, making a new one, the AI
 * batch run with its progress, and approving what the AI wrote. A layer never changes the chat itself.
 */
export function TranslationPanel({
  chat,
  platform,
  layerId,
  onLayer,
  range,
}: {
  chat: ChatRef;
  /** The chat's platform: an earlier translation file can be brought in for a Teams chat only. */
  platform?: string;
  layerId: number | undefined;
  onLayer: (id: number | null) => void;
  /** The run of messages selected in the centre, offered as the range to approve. */
  range?: { from: number; to: number };
}) {
  const fid = useId();
  const layers = useTranslationLayers(chat);
  const list = layers.data?.layers ?? [];
  const layer = list.find((x) => x.id === layerId);

  if (layers.isPending) return <Spin className="chat-side-pad" />;
  if (layers.isError) return <Alert className="chat-side-pad" type="error" showIcon title={layers.error.message} />;
  return (
    <>
      <PanelSection title="Translation shown">
        <div className="chat-form">
          <label htmlFor={`${fid}-layer`}>Beside each message</label>
          <Select
            id={`${fid}-layer`}
            value={layer?.id ?? 0}
            onChange={(id) => onLayer(id || null)}
            options={[{ value: 0, label: "No translation" }, ...list.map((x) => ({ value: x.id, label: layerName(x) }))]}
          />
          <p className="muted chat-small">
            A translation is its own layer under the original text, labelled with how it was made and whether it was
            checked. The original is always shown and never changed.
          </p>
        </div>
      </PanelSection>
      {layer && <LayerSection key={layer.id} chat={chat} layer={layer} range={range} />}
      <LanguagesSection chat={chat} />
      <NewLayer chat={chat} onCreated={onLayer} open={!list.length} />
      {platform === "teams" && <ImportTranslation chat={chat} onImported={onLayer} />}
    </>
  );
}

function LayerSection({ chat, layer, range }: { chat: ChatRef; layer: TranslationLayer; range?: { from: number; to: number } }) {
  const fid = useId();
  const batch = useBatch(chat, layer.id);
  const decide = useDecideTranslations(chat, layer.id);
  const [from, setFrom] = useState<number | null>(range?.from ?? null);
  const [to, setTo] = useState<number | null>(range?.to ?? null);
  useEffect(() => {
    if (range) {
      setFrom(range.from);
      setTo(range.to);
    }
  }, [range?.from, range?.to]); // eslint-disable-line react-hooks/exhaustive-deps
  const job = layer.job;
  const active = jobActive(job);
  const have = translated(layer);
  const same = layer.same_language ?? 0;
  const left = leftToTranslate(layer, have);
  const voice = layer.transcripts;
  const voiceLeft = voice ? Math.max(0, voice.checked - voice.translated) : 0;
  const c = layer.counts;
  const ranged = from != null && to != null && from <= to ? { from_seq: from, to_seq: to } : null;
  const all = approveAllCounts(layer);
  const whole = !decide.variables?.from_seq && !decide.variables?.to_seq;

  return (
    <PanelSection title={`${layer.target_language} · ${layer.method_label}`}>
      <p>
        {have} of {plural(layer.total, "message")} translated: {c.candidate} to review, {c.approved} approved, {c.edited}{" "}
        edited, {c.rejected} rejected.
      </p>
      <p className="chat-small">
        {plural(left, "message")} still to translate.
        {same > 0 &&
          ` ${plural(same, "message")} already in ${languageName(layer.target_language)} ${same === 1 ? "needs" : "need"} no translation and ${same === 1 ? "is" : "are"} not sent to an AI.`}
      </p>
      {voice && voice.checked > 0 && (
        <p className="chat-small">
          Voice notes: {voice.translated} of {plural(voice.checked, "checked transcript")} translated
          {voice.to_review ? `, ${voice.to_review} to review` : ""}. A transcript is translated once it is marked checked; its
          translation is shown and reviewed under the voice note.
        </p>
      )}
      {layer.imported_from && (
        <div className="chat-form">
          <p className="muted chat-small">
            Imported from {layer.imported_from.name}, kept unchanged as evidence {layer.imported_from.evidence}. Each
            translation was put on the message with the same Teams message id.
          </p>
          <UnmatchedList items={layer.imported_from.unmatched} count={layer.imported_from.unmatched_count} />
        </div>
      )}
      {layer.method !== "manual" && (
        <div className="chat-form">
          <p className="muted chat-small">
            {layer.ai_profile ? `${layer.ai_profile.name} (${layer.ai_profile.model})` : "Its AI profile was removed"}
            {layer.method === "hosted_ai"
              ? ": hosted, outside this computer. The messages are sent only if this chat may be shared outside."
              : ": on this computer. Nothing leaves it."}
          </p>
          {job && (
            <>
              <p className="chat-status">
                <span className={`dot ${active ? "m-running" : job.status === "done" ? "m-ok" : "m-warn"}`} aria-hidden />
                {job.cancel_requested && active
                  ? "Stopping after the messages now being translated…"
                  : `Last run: ${job.status_label.toLowerCase()}, ${job.done} of ${job.total} messages`}
              </p>
              {active && (
                <Progress
                  percent={job.total ? Math.round((100 * job.done) / job.total) : 0}
                  size="small"
                  aria-label={`${job.done} of ${job.total} messages translated`}
                />
              )}
              {job.error && <Alert type="error" showIcon title={job.error} />}
              {job.skipped && job.skipped.count > 0 && (
                <p className="chat-small">
                  <span className="dot m-privileged" aria-hidden /> {plural(job.skipped.count, "message")} not sent. {job.skipped.reason}
                </p>
              )}
              {job.skipped?.transcripts && job.skipped.transcripts.length > 0 && (
                <p className="chat-small">
                  <span className="dot m-privileged" aria-hidden /> Transcripts not sent (not for court): {job.skipped.transcripts.join(", ")}.
                </p>
              )}
              {!!job.same_language && (
                <p className="chat-small">
                  {plural(job.same_language, "message")} already in {languageName(layer.target_language)}: not sent, nothing to translate.
                </p>
              )}
              {job.problems.length > 0 && (
                <ul className="chat-warnings" aria-label="What the AI's answers left open">
                  {job.problems.map((p, i) => p.code === "left_out" || p.code === "transcript_left_out" ? (
                    <li key={i}>
                      <WarningOutlined aria-hidden />
                      <span>
                        Not translated in full, because a part is addressed to an AI and was not given to it:{" "}
                        {p.code === "transcript_left_out" ? <>the transcript of {p.messages.join(", ")}</> : (
                          <>
                            {p.messages.length === 1 ? "message " : "messages "}
                            {p.messages.slice(0, 50).map((n, at) => (
                              <span key={n}>{at > 0 && ", "}<RefLink to={chatUrl(chat.code, chat.label, { v: chat.v, msg: Number(n) })}>{n}</RefLink></span>
                            ))}
                            {p.messages.length > 50 && ` and ${p.messages.length - 50} more`}
                          </>
                        )}
                        . The rest is translated, with a marker where the part was. The app finds common wordings of such text, not every one.
                      </span>
                    </li>
                  ) : (
                    <li key={i}>
                      <span className="dot m-warn" aria-hidden />
                      <span>
                        {PROBLEM[p.code]} {p.code === "extra" || VOICE(p.code) ? "" : plural(p.messages.length, "message")}
                        {p.code === "extra" || VOICE(p.code) ? "" : ": "}
                        {p.messages.join(", ")}. Nothing was saved for {p.code === "extra" ? "those" : "them"}.
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
          {layer.current_reading === false && (
            <p className="muted chat-small">Open the current reading to start an AI translation.</p>
          )}
          <Space wrap>
            <Button
              type="primary"
              icon={<RobotOutlined />}
              loading={batch.isPending && batch.variables === "start"}
              disabled={layer.current_reading === false || active || (left === 0 && voiceLeft === 0) || !layer.ai_profile}
              onClick={() => batch.mutate("start")}
            >
              {!have ? "Translate with AI" : left ? `Translate the other ${plural(left, "message")}` : `Translate ${plural(voiceLeft, "transcript")}`}
            </Button>
            {active && (
              <Button icon={<StopOutlined />} disabled={job?.cancel_requested || batch.isPending} onClick={() => batch.mutate("cancel")}>
                Stop
              </Button>
            )}
          </Space>
          {batch.isError && <Alert type="error" showIcon title={batch.error.message} />}
        </div>
      )}
      <div className="chat-form">
        <label>Review</label>
        <p className="muted chat-small">
          What an AI wrote is only a proposal until you approve it. Approve, edit or reject one message in the Message
          tab and one transcript under its voice note, or several here. “Approve all” covers the messages and the
          voice-note transcripts of this translation.
        </p>
        <Space wrap>
          <Popconfirm
            title={approveAllQuestion(all)}
            description={<span className="chat-popconfirm-note">{approveAllNote(all)}</span>}
            okText="Approve"
            cancelText="Cancel"
            disabled={!(all.messages + all.transcripts) || decide.isPending}
            onConfirm={() => decide.mutate({ status: "approved" })}
          >
            <Button disabled={!(all.messages + all.transcripts) || decide.isPending}>{approveAllButton(all)}</Button>
          </Popconfirm>
        </Space>
        <p className="muted chat-small">
          To review: {plural(all.messages, "message")}, {plural(all.transcripts, "voice-note transcript")}
          {all.outdated > 0 &&
            `; ${plural(all.outdated, "transcript translation")} of an earlier text of ${all.outdated === 1 ? "its" : "their"} transcript ${all.outdated === 1 ? "is" : "are"} not part of “Approve all”`}
          .
        </p>
        <div className="chat-translation-range">
          <label htmlFor={`${fid}-from`}>Messages</label>
          <InputNumber id={`${fid}-from`} size="small" min={1} value={from} onChange={setFrom} aria-label="From message number" />
          <span>to</span>
          <InputNumber size="small" min={1} value={to} onChange={setTo} aria-label="To message number" />
          <Button size="small" disabled={!ranged || decide.isPending} onClick={() => ranged && decide.mutate({ status: "approved", ...ranged })}>
            Approve range
          </Button>
          <Button size="small" disabled={!ranged || decide.isPending} onClick={() => ranged && decide.mutate({ status: "rejected", ...ranged })}>
            Reject range
          </Button>
        </div>
        {decide.isSuccess && (
          <p className="muted chat-small" role="status">
            {whole ? approvedWords(decide.data) : `${plural(decide.data.decided, "translation")} changed.`}
          </p>
        )}
        {decide.isError && <Alert type="error" showIcon title={decide.error.message} />}
      </div>
    </PanelSection>
  );
}

function NewLayer({ chat, onCreated, open }: { chat: ChatRef; onCreated: (id: number) => void; open: boolean }) {
  const fid = useId();
  const profiles = useAiProfiles();
  const create = useCreateLayer(chat);
  const [language, setLanguage] = useState("en");
  const [method, setMethod] = useState<TranslationMethod>("local_ai");
  const [aiId, setAiId] = useState<number>();
  const [modelId, setModelId] = useState("");
  const [reasoningEffort, setReasoningEffort] = useState<ReasoningEffort>("");
  const [fastMode, setFastMode] = useState(false);
  const fitting = useMemo(
    () => (profiles.data ?? []).filter((p) => p.enabled && p.destination === method),
    [profiles.data, method],
  );
  const ai = fitting.find((p) => p.id === aiId) ?? fitting.find((p) => p.is_default) ?? fitting[0];
  const needsAi = method !== "manual";

  return (
    <PanelSection title="New translation" defaultOpen={open}>
      <div className="chat-form">
        <label htmlFor={`${fid}-lang`}>Language to translate into (code such as en, ko, fr-CA)</label>
        <Input id={`${fid}-lang`} value={language} onChange={(e) => setLanguage(e.target.value)} maxLength={35} />
        <label htmlFor={`${fid}-method`}>Made by</label>
        <Select id={`${fid}-method`} value={method} onChange={setMethod} options={METHOD_OPTIONS} />
        {needsAi && (
          <>
            <label>AI &amp; model</label>
            {fitting.length ? (
              <AiModelSelector
                mode="profile"
                size="small"
                profiles={fitting}
                value={{
                  profileId: ai?.id ?? null,
                  modelId,
                  reasoningEffort,
                  fastMode,
                }}
                onChange={(next) => {
                  setAiId(next.profileId ?? undefined);
                  setModelId(next.modelId);
                  setReasoningEffort(next.reasoningEffort);
                  setFastMode(Boolean(next.fastMode));
                }}
              />
            ) : (
              <Alert type="info" showIcon title={`No ${method === "local_ai" ? "local" : "hosted"} AI is set up.`} description="Add one under AI › Profiles first." />
            )}
            {method === "hosted_ai" && (
              <p className="muted chat-small">
                A hosted AI gets the messages only for chats that may be shared outside (the same check as any other
                sending); privileged or restricted chats are refused.
              </p>
            )}
          </>
        )}
        <Space>
          <Button
            icon={<PlusOutlined />}
            loading={create.isPending}
            disabled={!language.trim() || (needsAi && !ai)}
            onClick={() =>
              create.mutate(
                { target_language: language.trim(), method, ai_profile: needsAi ? ai?.id : null },
                { onSuccess: (made) => onCreated(made.id) },
              )
            }
          >
            Add translation
          </Button>
        </Space>
        {create.isError && <Alert type="error" showIcon title={create.error.message} />}
      </div>
    </PanelSection>
  );
}
