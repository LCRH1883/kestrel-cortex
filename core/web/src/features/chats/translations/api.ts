import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";
import { api } from "@caseorg/api-client/api";
import { chatKeys, type ChatRef } from "../api";
import { refreshChatText } from "../cache";

export type TranslationMethod = "manual" | "local_ai" | "hosted_ai";
export type TranslationStatus = "candidate" | "approved" | "edited" | "rejected";
export type JobStatus = "queued" | "running" | "done" | "failed" | "cancelled";

/**
 * `transcript`, `transcript_long`: voice notes (by file name) whose transcript got no translation.
 * `left_out`, `transcript_left_out`: translated with a marker, because a part is addressed to an AI.
 */
export type ProblemCode =
  | "missing" | "extra" | "repeated" | "empty" | "transcript" | "transcript_long" | "left_out" | "transcript_left_out";

export interface TranslationJob {
  job_id: string;
  status: JobStatus;
  status_label: string;
  done: number;
  total: number;
  cancel_requested: boolean;
  ai_profile: string;
  model: string;
  destination: "local_ai" | "hosted_ai";
  /** What the AI left out, added, doubled or left empty, by message number. Nothing was saved for those, except the two `left_out` codes. */
  problems: { code: ProblemCode; messages: (number | string)[] }[];
  /** Messages that were not sent at all (marked not for court, for a hosted AI), and why; `transcripts`: the voice notes whose transcript was not sent either. */
  skipped?: { count: number; messages: number[]; reason: string; transcripts?: string[] } | null;
  /** Messages left out because the language detector found them already written in the layer's language. */
  same_language?: number;
  error: string;
  created_at: string;
  finished_at: string | null;
}

export interface TranslationLayer {
  id: number;
  target_language: string;
  method: TranslationMethod;
  method_label: string;
  status: string;
  ai_profile: { id: number; name: string; model: string; enabled: boolean } | null;
  counts: Record<TranslationStatus, number>;
  /** Messages of the chat that can be translated. */
  total: number;
  current_reading?: boolean;
  /** Of those, the ones already written in this layer's language (the detector's finding): an AI run does not send them. */
  same_language?: number;
  /** The chat's checked voice-note transcripts, and how many have a translation in this layer. */
  transcripts?: { checked: number; translated: number; to_review: number; outdated?: number };
  job: TranslationJob | null;
  created_at: string;
  /** Set when the layer was made from an earlier translation file (stored as evidence); else null. */
  imported_from: (SourceFile & { unmatched: UnmatchedMessage[]; unmatched_count: number; imported_at: string | null }) | null;
}

/** The stored file an imported translation came from. `evidence` is its label and version ("EV-0042 v1"). */
export interface SourceFile {
  name: string;
  evidence: string;
  sha256: string;
}

/** A message of an imported file that was put on no message of the chat, and why. `n` is its number in the file. */
export interface UnmatchedMessage {
  n: number;
  message_id: string;
  sender: string;
  sent: string;
  reason: string;
  reason_label: string;
}

export interface TranslationImport {
  layer: TranslationLayer;
  matched: number;
  in_file: number;
  unmatched: UnmatchedMessage[];
  unmatched_count: number;
  file: { name: string; label: string; version: number; sha256: string; already_stored: boolean };
}

/** One message's translation in a layer; `seq` is the message's number in the reading shown. */
export interface TranslationRow {
  id: number;
  seq: number;
  text: string;
  status: TranslationStatus;
  status_label: string;
  provider: string;
  model: string;
  /** Set when this text came from an imported translation file. */
  source_file?: SourceFile | null;
  updated_at: string;
}

/** A checked voice-note transcript's translation in a layer. `stale`: the transcript was corrected after it was made. */
export interface TranscriptTranslationRow {
  id: number;
  transcript: number;
  media: number;
  text: string;
  status: TranslationStatus;
  status_label: string;
  provider: string;
  model: string;
  method_label: string;
  stale: boolean;
  updated_at: string;
}

export const METHOD_OPTIONS: { value: TranslationMethod; label: string }[] = [
  { value: "local_ai", label: "Local AI (on this computer)" },
  { value: "hosted_ai", label: "Hosted AI (outside this computer)" },
  { value: "manual", label: "Typed by hand" },
];

/**
 * The label every translated text carries, in words: "Translation · Local AI · To review". A translation no AI wrote
 * (no provider) was typed by hand, even in an AI layer, so it is never shown as the AI's.
 */
export const translationLabel = (
  layer: Pick<TranslationLayer, "method_label">,
  row: Pick<TranslationRow, "status_label" | "provider">,
) => `Translation · ${row.provider ? layer.method_label : "Typed by hand"} · ${row.status_label}`;

export const translated = (layer: TranslationLayer) =>
  layer.counts.candidate + layer.counts.approved + layer.counts.edited + layer.counts.rejected;

export const jobActive = (job: TranslationJob | null | undefined) => job?.status === "queued" || job?.status === "running";

const PAGE = 200;
const base = (r: ChatRef) => `proceedings/${r.code}/chats/${encodeURIComponent(r.label)}/translations`;
const key = (r: ChatRef) => [...chatKeys.source(r.code, r.label), "translations", r.v ?? null] as const;
const query = (r: ChatRef, extra: Record<string, number | undefined> = {}) => {
  const p = new URLSearchParams();
  for (const [k, val] of Object.entries({ v: r.v, gen: r.gen, ...extra })) if (val != null) p.set(k, String(val));
  const s = p.toString();
  return s ? `?${s}` : "";
};

/** The chat's translation layers. Polls while a batch run is queued or running. */
export function useTranslationLayers(r: ChatRef, enabled = true) {
  return useQuery({
    queryKey: [...key(r), "layers", r.gen ?? null],
    queryFn: () => api<{ layers: TranslationLayer[] }>(`${base(r)}${query(r)}`),
    enabled: enabled && !!r.label,
    refetchInterval: (q) => (q.state.data?.layers.some((x) => jobActive(x.job)) ? 2500 : false),
  });
}

/** The layer shown beside the messages (?tl=), or undefined when none is chosen or it is not this chat's. */
export function useTranslationLayer(r: ChatRef, layerId: number | undefined) {
  const layers = useTranslationLayers(r, layerId != null);
  return layerId != null && !layers.isError ? layers.data?.layers.find((x) => x.id === layerId) : undefined;
}

/**
 * The layer's translations for these messages, by message number. Loaded in fixed pages of message numbers, so
 * scrolling reuses what is already loaded; refreshed while a batch run is adding to the layer.
 */
export function useTranslations(r: ChatRef, layer: TranslationLayer | undefined, seqs: number[]): Map<number, TranslationRow> {
  const pages = useMemo(
    () => Array.from(new Set(seqs.map((s) => Math.floor((s - 1) / PAGE)))).sort((a, b) => a - b),
    [seqs.join(",")], // eslint-disable-line react-hooks/exhaustive-deps
  );
  const live = jobActive(layer?.job);
  const results = useQueries({
    queries: (layer ? pages : []).map((p) => ({
      queryKey: [...key(r), "page", layer!.id, r.gen ?? null, p],
      queryFn: () =>
        api<{ translations: TranslationRow[] }>(
          `${base(r)}/${layer!.id}/messages${query(r, { from: p * PAGE + 1, to: (p + 1) * PAGE })}`,
        ),
      refetchInterval: live ? 4000 : (false as const),
      staleTime: 30_000,
    })),
  });
  const stamp = results.map((x) => x.isError ? "error" : x.dataUpdatedAt).join(",");
  return useMemo(() => {
    const out = new Map<number, TranslationRow>();
    for (const x of results) {
      if (!x.isError) for (const t of x.data?.translations ?? []) out.set(t.seq, t);
    }
    return out;
  }, [stamp]); // eslint-disable-line react-hooks/exhaustive-deps
}

function useChange<Body, Out>(r: ChatRef, path: (body: Body) => string, send: (body: Body) => unknown = (b) => b) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: Body) =>
      api<Out>(`${base(r)}${path(body)}${query(r)}`, { method: "POST", body: JSON.stringify(send(body) ?? {}) }),
    onSuccess: () => refreshChatText(client, r.code, r.label),
  });
}

export const useCreateLayer = (r: ChatRef) =>
  useChange<{ target_language: string; method: TranslationMethod; ai_profile?: number | null }, TranslationLayer>(r, () => "");

/** Start (or go on with) the batch run of a layer, or ask it to stop. */
export const useBatch = (r: ChatRef, layerId: number) =>
  useChange<"start" | "cancel", TranslationJob>(r, (action) => `/${layerId}/${action}`, () => ({}));

/**
 * Approve or reject: no range approves every translation still to review, of messages and of voice-note transcripts
 * (`messages` and `transcripts` say how many of each); a range is of messages only.
 */
export const useDecideTranslations = (r: ChatRef, layerId: number) =>
  useChange<{ status: "approved" | "rejected"; from_seq?: number; to_seq?: number }, { decided: number; messages: number; transcripts: number }>(
    r,
    () => `/${layerId}/decide`,
  );

/** Type, paste or correct the translation of one message. */
export const useSetTranslation = (r: ChatRef, layerId: number) =>
  useChange<{ seq: number; text: string }, TranslationRow>(r, () => `/${layerId}/text`);

/**
 * Bring in an earlier translation file of a Teams chat (a Purview _trans.html): it is stored as evidence and becomes
 * a layer, matched by Teams message id. `checked` false: the translations arrive "to review" instead of approved.
 */
export function useImportTranslation(r: ChatRef) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ file, target_language, checked }: { file: File; target_language: string; checked: boolean }) => {
      const body = new FormData();
      body.append("file", file, file.name);
      body.append("target_language", target_language);
      body.append("status", checked ? "approved" : "candidate");
      return api<TranslationImport>(`${base(r)}/import${query(r)}`, { method: "POST", body });
    },
    onSuccess: () => refreshChatText(client, r.code, r.label),
  });
}

/** The layer's translations of the chat's checked voice-note transcripts. Refreshed while a batch run is going. */
export function useTranscriptTranslations(r: ChatRef, layer: TranslationLayer | undefined) {
  return useQuery({
    queryKey: [...key(r), "transcripts", layer?.id ?? null],
    queryFn: () => api<{ checked: number[]; translations: TranscriptTranslationRow[] }>(`${base(r)}/${layer!.id}/transcripts${query(r)}`),
    enabled: !!layer && !!r.label,
    refetchInterval: jobActive(layer?.job) ? 4000 : false,
    staleTime: 30_000,
  });
}

/** Type, paste or correct the translation of one checked transcript. */
export const useSetTranscriptTranslation = (r: ChatRef, layerId: number) =>
  useChange<{ transcript: number; text: string }, TranscriptTranslationRow>(
    r,
    (b) => `/${layerId}/transcripts/${b.transcript}/text`,
    (b) => ({ text: b.text }),
  );

export const useDecideTranscriptTranslation = (r: ChatRef, layerId: number) =>
  useChange<{ transcript: number; status: "approved" | "rejected" }, TranscriptTranslationRow>(
    r,
    (b) => `/${layerId}/transcripts/${b.transcript}/decide`,
    (b) => ({ status: b.status }),
  );
