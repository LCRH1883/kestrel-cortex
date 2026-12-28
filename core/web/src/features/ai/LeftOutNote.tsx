import { WarningOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import { leftOutPlaces, leftOutWords, LEFT_OUT_LIMITS, placeWords } from "./leftOut";
import "./leftOutNote.css";

/** Under an AI's answer, summary or suggestion: which passages it was not given, each with a link to read it. */
export function LeftOutNote({ code, places: value }: { code: string; places: unknown }) {
  const places = leftOutPlaces(value);
  if (!places.length) return null;
  return (
    <div className="lon" role="note">
      <WarningOutlined aria-hidden />
      <div>
        <p><strong>Warning.</strong> {leftOutWords(places)}</p>
        <ul>
          {places.map((p) => (
            <li key={`${p.label}-${p.version}-${p.page}`}>
              <RefLink to={readerUrl(code, p.label, p.version, p.page, { anchor: p.anchor_id })}>{placeWords(p)}</RefLink>
            </li>
          ))}
        </ul>
        <p className="lon-limits">{LEFT_OUT_LIMITS}</p>
      </div>
    </div>
  );
}
