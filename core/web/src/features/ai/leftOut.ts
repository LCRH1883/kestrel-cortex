/** A page whose text gives orders to an AI and was kept from it (caseorg_core/ai/services/left_out.py). */
export interface LeftOutPlace {
  label: string;
  version: number;
  page: number;
  anchor_id: number | null;
}

/** The places in a value that came with a result; anything else is ignored. */
export function leftOutPlaces(value: unknown): LeftOutPlace[] {
  return Array.isArray(value) ? value.filter((p) => p && typeof p.label === "string" && typeof p.version === "number") : [];
}

/** What happened, in one sentence. Only known wordings are found, so it never says that everything was found. */
export function leftOutWords(places: LeftOutPlace[]): string {
  const documents = new Set(places.map((p) => p.label)).size;
  return `${documents === 1 ? "A document contains" : `${documents} documents contain`} text addressed to an AI. ` +
    `${places.length === 1 ? "That passage was" : "Those passages were"} not given to the AI. You can open and read ${places.length === 1 ? "it" : "them"}:`;
}

export const LEFT_OUT_LIMITS = "The app finds common wordings of such text, not every one.";

export const placeWords = (p: LeftOutPlace) => `${p.label}, p. ${p.page}`;
