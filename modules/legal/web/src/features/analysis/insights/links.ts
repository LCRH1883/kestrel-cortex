// URL helpers for analysis routes that shared/links/urls.ts does not cover yet.

/** An incident on the incidents page: /c/:code/analysis/incidents/:localId (INC-1). */
export const incidentUrl = (code: string, localId: string) =>
  `/c/${code}/analysis/incidents/${encodeURIComponent(localId)}`;
