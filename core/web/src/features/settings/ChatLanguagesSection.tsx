import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Select, Skeleton, Space } from "antd";
import { useEffect, useId, useState } from "react";
import { api } from "@caseorg/api-client/api";
import {
  choiceProblem,
  inUseWords,
  languageList,
  languageOptions,
  outdatedWords,
  sameLanguages,
  type ChatLanguageSetting,
} from "../chats/languages/words";
import { Block, SectionHead } from "./SettingsParts";

const KEY = ["settings", "chat-languages"] as const;

/** The languages the chat language detector tells apart, and how many chats were read with another list. */
export function useChatLanguageSetting(enabled = true) {
  return useQuery({ queryKey: KEY, queryFn: () => api<ChatLanguageSetting>("settings/chat-languages"), enabled });
}

/**
 * Centre of Settings › Chat languages: choose the languages the detector tells apart (from the ones it can tell), go
 * back to the installation's default, and detect again in the chats already read. Nothing here changes a message.
 */
export function ChatLanguagesCentre({ data, isPending, error }: { data: ChatLanguageSetting | undefined; isPending: boolean; error: Error | null }) {
  const fid = useId();
  const client = useQueryClient();
  const [picked, setPicked] = useState<string[]>([]);
  const shown = data ? (data.is_set ? data.chosen : data.default) : [];
  const stamp = shown.join(",");
  useEffect(() => setPicked(stamp ? stamp.split(",") : []), [stamp]);
  const done = (next: ChatLanguageSetting) => {
    client.setQueryData(KEY, next);
    void client.invalidateQueries({ queryKey: ["chats"] });
  };
  const save = useMutation({
    mutationFn: (languages: string[]) => api<ChatLanguageSetting>("settings/chat-languages", { method: "PUT", body: JSON.stringify({ languages }) }),
    onSuccess: done,
  });
  const reset = useMutation({
    mutationFn: () => api<ChatLanguageSetting>("settings/chat-languages", { method: "DELETE" }),
    onSuccess: done,
  });
  const detect = useMutation({
    mutationFn: () => api<ChatLanguageSetting & { queued: number }>("settings/chat-languages/detect", { method: "POST", body: "{}" }),
    onSuccess: done,
  });
  if (error) return <Alert type="error" showIcon title={error.message} />;
  if (isPending || !data) return <Skeleton active paragraph={{ rows: 4 }} />;
  const problem = choiceProblem(picked);
  const changed = !sameLanguages(picked, shown);
  const busy = save.isPending || reset.isPending;

  return (
    <>
      <SectionHead
        title="Chat languages"
        lead="The languages the app tells apart in chat messages, worked out on this computer."
        how={<ChatLanguagesHow />}
      />
      <Block>
        {!data.available && (
          <Alert type="warning" showIcon title="Language detection is not installed on this installation, so there is nothing to choose and messages carry no language." />
        )}
        <p className="set-first" role="status">{inUseWords(data)}</p>
        {data.available && (
          <>
            <label htmlFor={`${fid}-languages`} className="settings-field-label">
              Languages to tell apart
            </label>
            <Select
              id={`${fid}-languages`}
              mode="multiple"
              className="set-languages"
              value={picked}
              onChange={setPicked}
              options={languageOptions(data.supported)}
              optionFilterProp="label"
              placeholder="Choose languages"
              disabled={busy}
            />
            {changed && problem && <p className="settings-note">{problem}</p>}
            <Space wrap className="set-gap">
              <Button type="primary" loading={save.isPending} disabled={!changed || !!problem || reset.isPending} onClick={() => save.mutate(picked)}>
                Save
              </Button>
              {changed && (
                <Button disabled={busy} onClick={() => setPicked(shown)}>
                  Undo changes
                </Button>
              )}
              <Button loading={reset.isPending} disabled={!data.is_set || save.isPending} onClick={() => reset.mutate()}>
                Use the default ({languageList(data.default)})
              </Button>
            </Space>
            <p className="settings-note">
              {data.is_set
                ? `Chosen here${data.updated_by ? ` by ${data.updated_by}` : ""}. Without a choice the default of this installation is used: ${languageList(data.default)}.`
                : `Nothing is chosen here, so the default of this installation is used: ${languageList(data.default)}.`}{" "}
              In a chat that has a translation, the language it is translated into is always told apart as well.
            </p>
          </>
        )}
        {(save.error ?? reset.error) && <Alert type="error" showIcon title={(save.error ?? reset.error)!.message} />}
      </Block>
      {data.available && (
        <Block
          title="Chats already read"
          hint="A chat keeps the language marks it has until its languages are detected again. No message is ever changed."
        >
          <p className="set-first" role="status">{outdatedWords(data)}</p>
          <Space wrap>
            <Button loading={detect.isPending} disabled={!data.chats || changed} onClick={() => detect.mutate()}>
              Detect again
            </Button>
            {changed && <span className="settings-proc-meta">Save the list first.</span>}
            {detect.isSuccess && !changed && (
              <span className="settings-proc-meta" role="status">
                Queued for {detect.data.queued} {detect.data.queued === 1 ? "chat" : "chats"}. It runs in the background; each chat&rsquo;s Translation tab
                shows how far it is.
              </span>
            )}
          </Space>
          {detect.error && <Alert type="error" showIcon title={detect.error.message} />}
        </Block>
      )}
    </>
  );
}

function ChatLanguagesHow() {
  return (
    <>
        <p>
          The language of each message is what marks and filters messages by language, and keeps a translation run from
          sending what is already in the language asked for. The detector only ever chooses among the languages listed.
        </p>
        <p>
          A language that is not in the list is never named: a message written in it is read as one of the languages that
          are in the list, or as too short to tell. Add every language your chats are written in. A short list is quicker
          and more often right on short messages, so leave out languages you do not expect.
        </p>
        <p>
          Changing the list changes nothing by itself. Detecting again works through each chat&rsquo;s messages on this
          computer and replaces the marks made with another list; the original file is not changed.
        </p>
        <p>
          Each message gets a language mark beside it, such as <strong>Korean</strong> or <strong>Korean + English</strong>. The
          message itself is never changed, and nothing is sent anywhere.
        </p>
        <p>
          A word or two, a name, a link, numbers or emoji are too little to tell: those messages are marked as too short to
          tell, never guessed.
        </p>
        <p>
          A language missing from the list is the usual reason for a wrong mark: a French message is read as English when
          French is not listed. Add the language, then choose <strong>Detect again</strong>.
        </p>
      </>
  );
}
