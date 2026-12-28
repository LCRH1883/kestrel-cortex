// A ruling's place in the court's document, as the forms hold it. The server checks it (applications/pinpoints.py).

export interface PinpointDraft {
  source_version_id: number | null;
  source_page: string;
  source_paragraph: string;
  scope: string;
}

export interface PinpointBody {
  source_version_id: number | null;
  source_page: string | null;
  source_paragraph: string;
  scope: string;
}

export const EMPTY_PINPOINT: PinpointDraft = { source_version_id: null, source_page: "", source_paragraph: "", scope: "" };

export function pinpointDraft(t: {
  source_version_id?: number | null;
  source_page?: number | null;
  source_paragraph?: string;
  scope?: string;
}): PinpointDraft {
  return {
    source_version_id: t.source_version_id ?? null,
    source_page: t.source_page ? String(t.source_page) : "",
    source_paragraph: t.source_paragraph ?? "",
    scope: t.scope ?? "",
  };
}

export const pinpointBody = (d: PinpointDraft): PinpointBody => ({
  source_version_id: d.source_version_id,
  source_page: d.source_page.trim() || null,
  source_paragraph: d.source_paragraph.trim(),
  scope: d.scope.trim(),
});

/** Nothing filled in: a term may still be recorded without its place, for tracking. */
export const pinpointEmpty = (d: PinpointDraft) =>
  d.source_version_id === null && !d.source_page.trim() && !d.source_paragraph.trim() && !d.scope.trim();

/** Enough to show the ruling on a proof map. */
export const pinpointReady = (d: PinpointDraft) =>
  d.source_version_id !== null && (!!d.source_page.trim() || !!d.source_paragraph.trim()) && !!d.scope.trim();
