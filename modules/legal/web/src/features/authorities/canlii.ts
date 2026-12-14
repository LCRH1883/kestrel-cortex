// CanLII links built in the browser. The app never fetches CanLII: these open in the user's own browser.

/**
 * A CanLII full-text search for `query`.
 * The URL pattern is unverified against the live site; it mirrors server/authorities/canlii_links.py
 * (keep the two in step).
 */
export function canliiSearchUrl(query: string, lang: "en" | "fr" | string = "en"): string {
  const l = lang === "fr" ? "fr" : "en";
  return `https://www.canlii.org/${l}/#search/text=${encodeURIComponent(query)}`;
}
