import { WarningOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { LeftOutNote } from "./LeftOutNote";
import { leftOutPlaces } from "./leftOut";
import { leftOutRecords, recordsWords, SOME_LEFT_OUT } from "./leftOutText";
import "./leftOutNote.css";

/**
 * Beside an AI's result: the passages and the records it was not given. `to` opens the record they are in.
 * `some`: something was left out, said in general where this person may not see what.
 */
export function LeftOutAll({ code, places, records: value, some, to }: {
  code: string; places: unknown; records: unknown; some?: unknown; to?: { url: string; label: string };
}) {
  const records = leftOutRecords(value);
  const named = leftOutPlaces(places).length > 0;
  if (!named && !records.length && some !== true) return null;
  return (
    <>
      <LeftOutNote code={code} places={places} />
      {(records.length > 0 || !named) && (
        <div className="lon" role="note">
          <WarningOutlined aria-hidden />
          <div>
            <p><strong>Warning.</strong> {records.length ? recordsWords(records) : SOME_LEFT_OUT}</p>
            {records.length > 0 && <ul>{records.map((r) => <li key={r}>{r}</li>)}</ul>}
            {records.length > 0 && to && <p><RefLink to={to.url}>{to.label}</RefLink></p>}
          </div>
        </div>
      )}
    </>
  );
}
