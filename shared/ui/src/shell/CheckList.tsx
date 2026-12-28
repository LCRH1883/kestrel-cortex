import { useId } from "react";
import { CheckCircleOutlined, EyeOutlined, WarningOutlined } from "../icons";
import { RefLink } from "../links/RefLink";
import { CHECK_WORDS, showsDetails, type CheckItem, type CheckState } from "./checkItems";
import "./checkList.css";

const MARK: Record<CheckState, typeof EyeOutlined> = { look: WarningOutlined, check: EyeOutlined, ready: CheckCircleOutlined };

/** Facts to look at before something is made: a mark, a sentence and at most one link on each line. */
export function CheckList({ label, items }: { label: string; items: CheckItem[] }) {
  return (
    <ul className="check-list" aria-label={label}>
      {items.map((item) => <CheckLine key={item.key} item={item} />)}
    </ul>
  );
}

function CheckLine({ item }: { item: CheckItem }) {
  const id = useId();
  const Mark = MARK[item.state];
  const { link } = item;
  const open = showsDetails(item);
  return (
    <li>
      <span className={`check-mark check-mark--${item.state}`} title={CHECK_WORDS[item.state]}>
        <Mark aria-hidden />
        <span className="sr-only">{CHECK_WORDS[item.state]}: </span>
      </span>
      <div className="check-words">
        <div id={`${id}-title`}>{item.title}</div>
        {item.text && <div className="check-text">{item.text}</div>}
      </div>
      {link && ("to" in link ? (
        <span className="check-link"><RefLink to={link.to} newTab={link.newTab}>{link.label}</RefLink></span>
      ) : (
        <button type="button" className="check-link" aria-describedby={`${id}-title`} aria-expanded={link.open}
          aria-controls={open ? `${id}-more` : undefined} onClick={link.onClick}>{link.label}</button>
      ))}
      {open && <div className="check-details" id={`${id}-more`}>{item.details}</div>}
    </li>
  );
}
