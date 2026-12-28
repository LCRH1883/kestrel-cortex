import { FILTER_HELP } from "./filterHelp";
import "./search.css";

/** Every filter that can be typed, with an example, and how filters combine. */
export function SearchFilterHelp() {
  return (
    <div className="srch-filters">
      <dl>
        {FILTER_HELP.map((f) => (
          <div key={f.example}>
            <dt>
              <kbd>{f.example}</kbd>
            </dt>
            <dd>{f.meaning}</dd>
          </div>
        ))}
      </dl>
      <p>
        A filter on its own lists every match. Filters and words side by side must all match. Put <kbd>-</kbd> in front to
        leave something out: <kbd>-person:"Example Company"</kbd>. Put quotes around a value with spaces.
      </p>
    </div>
  );
}
