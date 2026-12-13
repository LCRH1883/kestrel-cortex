import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/api";
import { chatKeys, type ChatRef } from "../api";
import { refreshChatText } from "../cache";
import { jobActive, type ChatTranscripts, type Transcript, type TranscriptJob, type TranscriptStatus } from "./words";

const base = (r: ChatRef) => `proceedings/${r.code}/chats/${encodeURIComponent(r.label)}/transcripts`;
const query = (r: ChatRef) => (r.v != null ? `?v=${r.v}` : "");
const key = (r: ChatRef) => [...chatKeys.source(r.code, r.label), "transcripts", r.v ?? null] as const;

/** The transcript shown for each voice note of the chat, and the newest run. Polls while a run is going. */
export function useChatTranscripts(r: ChatRef, enabled = true) {
  return useQuery({
    queryKey: key(r),
    queryFn: () => api<ChatTranscripts>(`${base(r)}${query(r)}`),
    enabled: enabled && !!r.label,
    refetchInterval: (q) => (jobActive(q.state.data?.job) ? 2500 : false),
  });
}

function useChange<Body, Out>(r: ChatRef, path: (body: Body) => string, send: (body: Body) => unknown) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: Body) => api<Out>(`${base(r)}${path(body)}${query(r)}`, { method: "POST", body: JSON.stringify(send(body) ?? {}) }),
    onSuccess: () => refreshChatText(client, r.code, r.label),
  });
}

export interface StartBody {
  /** Exactly these files; left out = every voice note without a transcript. */
  media_ids?: number[];
  /** Also the sound of videos. Never unless asked. */
  include_video?: boolean;
  /** A language code such as ko; left out = the model detects it. */
  language?: string;
  /** Ask this model again for files that already have a transcript by another model or language setting. */
  again?: boolean;
}

/** Queue a run on this computer's speech model. Running it again only does what is still missing. */
export const useStartTranscripts = (r: ChatRef) => useChange<StartBody, TranscriptJob>(r, () => "/start", (b) => b);
export const useStopTranscripts = (r: ChatRef) => useChange<void, TranscriptJob>(r, () => "/cancel", () => ({}));

/** Correct a transcript. The model's text is kept beside the correction, and the change is logged. */
export const useCorrectTranscript = (r: ChatRef) =>
  useChange<{ id: number; text: string; checked?: boolean }, Transcript>(
    r,
    (b) => `/${b.id}/text`,
    (b) => ({ text: b.text, checked: !!b.checked }),
  );

export const useDecideTranscript = (r: ChatRef) =>
  useChange<{ id: number; status: TranscriptStatus }, Transcript>(
    r,
    (b) => `/${b.id}/decide`,
    (b) => ({ status: b.status }),
  );
