import { jurisdictionInfo, type SavedPageReview, type UploadForm } from "./api";
import { sectionCount } from "./lawParts";

function labels(items: string[], count: number) {
  const rest = count - items.length;
  return items.join(", ") + (rest > 0 ? ` and ${rest.toLocaleString()} more` : "");
}

/** No proceeding data belongs in this shared library. Only counts of affected sections are shown. */
export function SavedPagePreview({ review, form }: { review: SavedPageReview; form: UploadForm }) {
  const { stats, protected_updates: affected } = review;
  const missing = stats.deleted + stats.kept;
  return (
    <div className="lg-upload-review" role="region" aria-label="Section preview">
      <strong>{form.title}</strong>
      <p className="lg-small">
        {jurisdictionInfo(form.jurisdiction).name} · {form.kind === "act" ? "Act" : "Regulation"} · {form.citation}
        <br />{form.file.name}
      </p>
      <p>
        Found {sectionCount(review.section_count)}.{" "}
        {review.structured ? "Check the section numbers and text." : "The app split this page automatically. Check it against the original."}
      </p>
      {review.existing_id != null && (
        <>
          <p>
            Updating <strong>{review.previous_title}</strong>. {stats.created} new, {stats.updated} changed, {missing} missing.
          </p>
          {stats.updated > 0 && (
            <p>{stats.updated === 1 ? "Section" : "Sections"} {labels(review.changed_labels, stats.updated)} changed.</p>
          )}
          {affected > 0 && <p><strong>Check pins and notes.</strong> Changes affect {sectionCount(affected)} with pins or notes.</p>}
          {missing > 0 && (
            <p>
              <strong>Missing from this file</strong><br />
              {missing === 1 ? "Section" : "Sections"} {labels(review.missing_labels, missing)}.{" "}
              {stats.deleted > 0 && <>Saving removes {sectionCount(stats.deleted)} from the library. </>}
              {stats.kept > 0 && <>The library keeps {sectionCount(stats.kept)} with pins or notes, marked “Earlier copy”. </>}
              Check the source before saving.
            </p>
          )}
        </>
      )}
      <details className="lg-more" open>
        <summary>Sample text</summary>
        {review.samples.map((s) => (
          <p key={s.label}>
            <strong>{[s.label, s.heading].filter(Boolean).join(" · ")}</strong><br />
            {s.excerpt || "No text in this section."}
          </p>
        ))}
      </details>
    </div>
  );
}
