import { RefLink } from "@caseorg/ui/links/RefLink";
import { originalUrl } from "./evidenceData";
import type { LinkCitation } from "./entityData";

export function CitedOriginals({ id, citations }: { id: number; citations: LinkCitation[] }) {
  return <section className="text-section"><h2>Original evidence</h2>
    <ul className="entity-citations">{citations.map(c => <li key={c.anchor_id}>
      <RefLink to={originalUrl(id, c.original_id, c.anchor_id)}>{c.filename} · v{c.version} · {c.locator}</RefLink>
      {c.quote && <blockquote>{c.quote}</blockquote>}
      <details><summary>File fingerprint</summary><code className="sha-value">SHA-256 · {c.sha256}</code></details>
    </li>)}</ul>
  </section>;
}
