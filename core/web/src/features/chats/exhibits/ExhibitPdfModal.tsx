import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, Checkbox, Input, Modal, Select } from "antd";
import { useState } from "react";
import { api, ApiError } from "@caseorg/api-client/api";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { evidenceUrl } from "@caseorg/ui/links/urls";
import { translated, useTranslationLayers } from "../translations/api";
import {
  chatsOf,
  exhibitBody,
  refusals,
  targetWords,
  transcriptTranslationsOpen,
  type ExhibitChat,
  type ExhibitTarget,
  type MadeExhibit,
} from "./exhibit";

/**
 * "Make exhibit PDF…": a fixed copy of an excerpt, or of the messages selected in one chat, saved as its own
 * evidence item. Every page states the chat, its version and sha256, the reading, the timezone and the clock
 * correction. The copy is never made again in place: making it again makes another item.
 */
export function ExhibitPdfModal({
  code,
  target,
  layers: shown = {},
  onClose,
}: {
  code: string;
  target: ExhibitTarget;
  /** The translation shown for each chat right now (chat label → layer id), offered as the starting choice. */
  layers?: Record<string, number | undefined>;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const [title, setTitle] = useState("");
  const [withTranslations, setWithTranslations] = useState(Object.values(shown).some(Boolean));
  const [layers, setLayers] = useState<Record<string, number | undefined>>(shown);
  const [withTranscripts, setWithTranscripts] = useState(false);
  const [withSpokenTranslations, setWithSpokenTranslations] = useState(false);
  const spokenOpen = transcriptTranslationsOpen(target, withTranslations, layers, withTranscripts);
  const make = useMutation({
    mutationFn: () =>
      api<MadeExhibit>(`proceedings/${code}/chat-exhibits`, {
        method: "POST",
        body: JSON.stringify({ ...exhibitBody(target, withTranslations, layers, withTranscripts, withSpokenTranslations), title }),
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["evidence"] }),
  });
  const made = make.data;
  const refused = make.error instanceof ApiError ? refusals(make.error.data) : [];
  return (
    <Modal
      open
      title="Make exhibit PDF"
      okText={made ? "Done" : "Make exhibit PDF"}
      onOk={() => (made ? onClose() : make.mutate())}
      okButtonProps={{ loading: make.isPending }}
      cancelButtonProps={{ style: made ? { display: "none" } : undefined }}
      onCancel={onClose}
      destroyOnHidden
      width={560}
    >
      <div className="chat-form">
        {!made && <label>Evidence name
          <Input value={title} maxLength={200} onChange={e => setTitle(e.target.value)} placeholder={targetWords(target)} />
        </label>}
        <p className="chat-small">
          A fixed PDF of {targetWords(target)}, saved as a new evidence item of this case. Every page states the chat, its
          version and sha256, the reading used, the timezone and the clock correction; each message keeps its line numbers
          in the original. Photos are printed small; other files are listed. The copy never changes afterwards.
        </p>
        {!made && (
          <>
            <Checkbox checked={withTranslations} onChange={(e) => setWithTranslations(e.target.checked)}>
              Print translations under the messages
            </Checkbox>
            {withTranslations &&
              chatsOf(target).map((c) => (
                <LayerPick key={c.label} code={code} chat={c} value={layers[c.label]} onChange={(id) => setLayers((v) => ({ ...v, [c.label]: id }))} />
              ))}
            {withTranslations && (
              <p className="muted chat-small">
                Each translation is labelled with how it was made and whether it was checked; an AI's says “machine
                translation, not certified”. Rejected translations are left out.
              </p>
            )}
            <Checkbox checked={withTranscripts} onChange={(e) => setWithTranscripts(e.target.checked)}>
              Print checked transcripts under voice notes and videos
            </Checkbox>
            {withTranscripts && (
              <p className="muted chat-small">
                Only a transcript someone marked checked is printed, labelled with the model that made it and who checked
                it. It is not certified; the recording stays the evidence.
              </p>
            )}
            <Checkbox
              checked={spokenOpen && withSpokenTranslations}
              disabled={!spokenOpen}
              onChange={(e) => setWithSpokenTranslations(e.target.checked)}
            >
              Also print translations of the transcripts
            </Checkbox>
            <p className="muted chat-small">
              {spokenOpen ? (
                <>
                  Only an approved translation of the transcript’s text as printed goes in, labelled with how it was made
                  and who reviewed it; it is not a certified translation. The copy’s notes say how many were left out and
                  why.
                </>
              ) : (
                "Print a translation and the transcripts to choose this."
              )}
            </p>
          </>
        )}
        {make.isError && (
          <Alert
            type="error"
            showIcon
            title={make.error.message}
            description={
              refused.length > 0 && (
                <>
                  {refused.map((r, i) => (
                    <div key={i}>{r.detail}</div>
                  ))}
                </>
              )
            }
          />
        )}
        {made && (
          <Alert
            type="success"
            showIcon
            title={
              <>
                Saved as{" "}
                {made.label ? <RefLink to={evidenceUrl(code, made.label)}>{made.label}</RefLink> : "a new evidence item"} (
                {made.pages} {made.pages === 1 ? "page" : "pages"})
              </>
            }
            description={`${made.title}. sha256 ${made.sha256}. It is private until you clear it for sharing, like any item.`}
          />
        )}
      </div>
    </Modal>
  );
}

function LayerPick({ code, chat, value, onChange }: { code: string; chat: ExhibitChat; value: number | undefined; onChange: (id: number | undefined) => void }) {
  const layers = useTranslationLayers({ code, label: chat.label, v: chat.version });
  const options = (layers.data?.layers ?? [])
    .filter((x) => x.status === "active")
    .map((x) => ({ value: x.id, label: `${x.target_language} · ${x.method_label} · ${translated(x)} translated` }));
  const id = `exhibit-layer-${chat.label}`;
  return (
    <>
      <label htmlFor={id}>Translation of {chat.title || chat.label}</label>
      <Select
        id={id}
        allowClear
        loading={layers.isPending}
        placeholder={options.length ? "No translation" : "This chat has no translation"}
        disabled={!layers.isPending && !options.length}
        options={options}
        value={value}
        onChange={(v) => onChange(v ?? undefined)}
      />
    </>
  );
}
