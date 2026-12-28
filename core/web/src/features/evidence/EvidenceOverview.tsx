import type { ReactNode } from "react";
import {
  BookOutlined, ClockCircleOutlined, CourtIcon, EditOutlined, FileTextOutlined, LockOutlined, MailOutlined, SendOutlined,
} from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { PanelSection } from "@caseorg/ui/shell/parts";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { preview, type UseLink } from "./itemUses";
import "./overview.css";

const ICONS: Record<string, typeof BookOutlined> = {
  event: ClockCircleOutlined, argument: EditOutlined, draft: EditOutlined, note: EditOutlined, email: MailOutlined,
  letter: MailOutlined, binder: BookOutlined, production: SendOutlined, court_exhibit: CourtIcon,
  court_document: CourtIcon,
};

/** The server writes dates as 2024-05-03; show them as everywhere else. A hearing's name is someone's own words. */
export function inDateStyle(link: UseLink, text: string): string {
  if (link.kind !== "event" && link.kind !== "court_document") return text;
  return text.replace(/\b\d{4}-\d{2}-\d{2}\b/g, (day) => formatDate(day, day));
}

/** The record can no longer change: always an icon and the word. */
export function LockedMark() {
  return <span className="ev-place-locked" title="This record can no longer change"><LockOutlined aria-hidden />Locked</span>;
}

/** One record that uses the file: its name as a link, a short line beneath, and whether it is locked. */
function PlaceRow({ link }: { link: UseLink }) {
  const Icon = ICONS[link.kind] ?? FileTextOutlined;
  // An event's date is both; it is said once.
  const reference = link.reference !== link.detail ? link.reference : "";
  return (
    <div className="ev-place">
      <Icon aria-hidden />
      <div className="ev-place-text">
        <RefLink to={link.url} title={[inDateStyle(link, link.reference), link.title].filter(Boolean).join(" · ")}>
          {reference && <span className="mono">{reference} </span>}
          {link.title}
        </RefLink>
        {link.detail && <span className="ev-place-detail">{inDateStyle(link, link.detail)}</span>}
      </div>
      {link.locked && <LockedMark />}
    </div>
  );
}

export function placeRows(links: UseLink[]): { key: string; row: ReactNode }[] {
  return links.map((link) => ({ key: `${link.kind} ${link.url} ${link.title} ${link.detail}`, row: <PlaceRow link={link} /> }));
}

/** One group of places under its heading. A long group shows its first rows and "Show all". */
export function PlacesGroup({ heading, count, rows }: {
  heading: string;
  /** Records, not rows: a claim cited by two passages counts once. */
  count: number;
  rows: { key: string; row: ReactNode }[];
}) {
  const { first, rest } = preview(rows);
  return (
    <PanelSection title={heading} count={count}>
      <ul className="ev-places" aria-label={heading}>
        {first.map(({ key, row }) => <li key={key}>{row}</li>)}
      </ul>
      {rest.length > 0 && (
        <details className="ev-places-more">
          <summary>
            <span>Show all {rows.length}</span>
            <span>Show fewer</span>
          </summary>
          <ul className="ev-places" aria-label={`More ${heading.toLowerCase()}`}>
            {rest.map(({ key, row }) => <li key={key}>{row}</li>)}
          </ul>
        </details>
      )}
    </PanelSection>
  );
}
